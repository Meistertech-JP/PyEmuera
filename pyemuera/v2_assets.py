"""Epoch-local RGBA8 assets for a JSONL v2 session.

The VM owner calls capture and resolve_element. Pin the descriptors in a sent
frame or snapshot until its acknowledgement. asset.read calls may run during
that wait. Release the store on epoch change. Coordinates are physical pixels.
"""
from base64 import b64decode, b64encode
import binascii
import zlib
from threading import RLock

from .errors import EraError
from .graphics_memory import bitmap_slots
from .graphics_scene import scene
from .resources1824 import _lookup, clock_ms, current_frame, source_bitmap

CHUNK_BYTES = 192 * 1024
DELTA_BYTES = 64 * 1024


def pixel_delta(before, after, budget):
    """Find changed spans in straight RGBA8. Never rely on a drawing hint."""
    # Bound scan overhead on dense changes and JSON overhead on sparse ones.
    budget = min(budget, len(after) // 2)
    if budget < 256 or len(before) != len(after):
        return None
    spans = []
    data = bytearray()
    if before != after:
        for pos in range(0, len(after), 16384):
            end = min(pos + 16384, len(after))
            if before.startswith(after[pos:end], pos):
                continue
            for offset in range(pos, end, 128):
                block = after[offset:offset + 128]
                if before.startswith(block, offset):
                    continue
                if spans and sum(spans[-1]) == offset:
                    spans[-1][1] += len(block)
                else:
                    spans.append([offset, len(block)])
                data.extend(block)
                if len(data) + 32 * len(spans) > budget:
                    return None
    return dict(spans=spans, data=b64encode(data).decode('ascii'), crc32=binascii.crc32(after))


class AssetStore:
    def __init__(self, limit_bytes=128 * 1024 * 1024, *, viewport_only=False):
        self.limit_bytes = limit_bytes
        self.viewport_only = viewport_only
        self._lock = RLock()
        self._sequence = 0
        self._versions = {}
        self._latest = {}
        self._metadata = {}
        self._pins = {}
        self._pending_sprites = set()
        self._deltas = {}
        self._delta_budget = 0

    def begin_deltas(self):
        """Only collect replacements during a negotiated viewport build."""
        self._deltas.clear()
        self._delta_budget = DELTA_BYTES

    def take_deltas(self):
        result, self._deltas = self._deltas, {}
        self._delta_budget = 0
        return result

    def _collect(self):
        live = {(asset, row[2]['asset_revision']) for asset, row in self._latest.items()}
        for keys in self._pins.values():
            live.update(keys)
        self._versions = {k: v for k, v in self._versions.items() if k in live}
        self._metadata = {k: v for k, v in self._metadata.items() if k in live}

    def _source(self, vm, source, used):
        if source is None:
            return {}
        dynamic = isinstance(source, int)
        aid = self._asset_id(source)
        old = self._latest.get(aid)
        if not dynamic and old and old[2]['source_sha256'] == source[1]:
            # Eviction from the VM decoder cache does not change file contents.
            meta = old[2]
            used[aid] = dict(meta)
            return {'asset_id':aid, 'asset_revision':meta['asset_revision']}
        bmp = source_bitmap(vm, source)
        if bmp is None:
            return {}
        if old is None or old[0] is not bmp or old[1] != bmp.revision:
            cost = bmp.width * bmp.height * 4
            replaceable = 0
            if old:
                key = (aid, old[2]['asset_revision'])
                if not any(key in keys for keys in self._pins.values()):
                    replaceable = len(self._versions[key])
            if sum(map(len, self._versions.values())) - replaceable + cost > self.limit_bytes:
                raise EraError('Asset byte limit reached', code='E_ASSET_LIMIT')
            raw = bmp.bytes_rgba()
            self._sequence += 1
            rev = str(self._sequence)
            updated = [0, 0, bmp.width, bmp.height]
            if old and old[0] is bmp and old[1] + 1 == bmp.revision and bmp.changed_pixel is not None:
                updated = [*bmp.changed_pixel, 1, 1]
            meta = dict(asset_id=aid, asset_revision=rev, width=bmp.width, height=bmp.height,
                        format='RGBA8', source_format=bmp.source_format, stride=bmp.width*4, alpha='straight',
                        total_bytes=cost, updated_rect=updated)
            if not dynamic:
                meta['source_sha256'] = source[1]
            elif (self._delta_budget >= 256 and old and old[0] is bmp
                  and len(self._deltas) < 16):
                if bmp.is_uniform_background() and cost >= 512:
                    # Use the converted straight RGBA8 pixel, never the ERB color
                    # operand (notably different for partially transparent clears).
                    delta = dict(solid=True, spans=[], data=b64encode(raw[:4]).decode('ascii'),
                                 crc32=binascii.crc32(raw))
                else:
                    delta = pixel_delta(self._versions[key], raw, self._delta_budget)
                if delta is not None:
                    delta.update(base_revision=key[1], asset_revision=rev)
                    self._deltas[aid] = delta
                    self._delta_budget -= 128 + len(delta['data']) + 32 * len(delta['spans'])
            if replaceable:
                del self._versions[key]
                del self._metadata[key]
            self._latest[aid] = (bmp, bmp.revision, meta)
            self._versions[aid, rev] = raw
            self._metadata[aid, rev] = meta
        meta = self._latest[aid][2]
        used[aid] = dict(meta)
        return {'asset_id': aid, 'asset_revision': meta['asset_revision']}

    def bitmap_descriptor(self, vm, gid):
        """Publish a live slot for asset.read during a negotiated host drawing operation."""
        with self._lock:
            used = {}
            ref = self._source(vm, gid, used)
            if not ref:
                raise EraError('Drawing bitmap no longer exists', code='E_STALE_ASSET')
            return used[ref['asset_id']]

    def _discard_replaced_slots(self, slots):
        stale = [aid for aid, (bitmap, _, _) in self._latest.items()
                 if aid.startswith('g:') and slots.get(int(aid[2:])) is not bitmap]
        for aid in stale:
            del self._latest[aid]
        if stale:
            self._collect()  # revisions referenced by an unacknowledged frame survive
        return bool(stale)

    @staticmethod
    def _asset_id(source):
        return f'g:{source}' if isinstance(source, int) else 'resource:' + source[0]

    def _retain_only(self, ids):
        stale = self._latest.keys() - ids
        for aid in stale:
            del self._latest[aid]
        if stale:
            self._collect()
        return bool(stale)

    def draw_descriptors(self, vm, destination, source, pump):
        """Publish both host operands, pumping controls only for recoverable pin pressure."""
        slots = bitmap_slots(vm)
        while True:
            try:
                return self.bitmap_descriptor(vm, destination), self.bitmap_descriptor(vm, source)
            except EraError as exc:
                if exc.code != 'E_ASSET_LIMIT':
                    raise
                with self._lock:
                    if self._discard_replaced_slots(slots):
                        continue
                    # Minimum resident bytes with all frames acknowledged: each
                    # operand at its new size once, plus other published assets.
                    operands = {f'g:{gid}': slots.get(gid) for gid in (destination, source)}
                    if self.viewport_only and self._retain_only(operands.keys()):
                        continue
                    if any(bmp is None for bmp in operands.values()):
                        raise EraError('Drawing bitmap no longer exists', code='E_STALE_ASSET') from None
                    required = sum(bmp.width * bmp.height * 4 for bmp in operands.values())
                    required += sum(meta['total_bytes'] for aid, (_, _, meta) in self._latest.items()
                                    if aid not in operands)
                    pending = set(self._pins)
                    if not pending or required > self.limit_bytes:
                        raise
            # Only the VM owner handles ACKs. Release the store lock and keep
            # serving asset.read, frame.ack and shutdown before trying again.
            while pending.issubset(self._pins):
                pump(0.05)

    def _sprite(self, vm, sprite, used):
        if sprite is None or sprite.disposed:
            return None
        meta = dict(width=abs(sprite.crop[2]), height=abs(sprite.crop[3]), crop=list(sprite.crop),
                    position=list(sprite.position))
        if sprite.frames is None:
            source = sprite.gid if sprite.gid is not None else sprite.image
            ref = self._source(vm, source, used)
            return dict(meta, **ref) if ref else None
        now = clock_ms(vm)
        current = current_frame(sprite, now)
        frames = [dict(self._source(vm, src, used), crop=list(crop), position=list(pos), duration_ms=delay)
                  for src, crop, pos, delay in sprite.frames]
        return dict(meta, frames=frames, loop=True, clock='monotonic_ms',
                    start_ms=str(sprite.start_ms) if sprite.start_ms is not None else None,
                    current_frame=next((i for i, f in enumerate(sprite.frames)
                                        if f is current and 'asset_id' in frames[i]), None))

    def resolve_element(self, vm, tag, attrs, style=None):
        if tag.lower() != 'img':
            return {}
        with self._lock:
            name = attrs.get('src', '')
            sprite = _lookup(vm, name)
            if sprite is None or sprite.disposed:
                return {}
            if self.viewport_only:
                # Layout also measures buffered and off-screen rows. Only their
                # intrinsic dimensions are needed before viewport clipping.
                if sprite.frames is None and sprite.gid is None and sprite.image is None:
                    return {}
                meta = dict(width=abs(sprite.crop[2]), height=abs(sprite.crop[3]))
            else:
                meta = self._sprite(vm, sprite, {})
                if not meta:
                    return {}
                self._pending_sprites.add(name)
                selected = attrs.get('srcb')
                if selected:
                    self._pending_sprites.add(selected)
                    meta['selected'] = self._sprite(vm, _lookup(vm, selected), {})
                meta['sprite_position'] = meta.pop('position')
            # ConsoleImagePart measures percentages against Config.FontSize.
            font = int(vm.data.config.get('フォントサイズ', (style or {}).get('size_px', 18)))
            h = int(font * int(attrs.get('height', 0)) / 100) if int(attrs.get('height', 0)) else font
            width = (font * int(attrs['width']) / 100 if int(attrs.get('width', 0))
                     else meta['width'] * h / meta['height'])
            w = int(width)
            y = int(font * int(attrs.get('ypos', 0)) / 100)
            return dict(meta, sprite=name, visual_width=abs(w), visual_height=abs(h),
                        advance=abs(w), x_subpixel=width-w,
                        geometry=[max(0, -w), y+max(0, -h), w, h])

    def capture(self, vm, sprite_names=()):
        with self._lock:
            assets = {}
            slots = bitmap_slots(vm)
            self._discard_replaced_slots(slots)
            state = scene(vm)
            named = {name: _lookup(vm, name) for name in sorted(self._pending_sprites.union(sprite_names))}
            if self.viewport_only:
                # Drop assets that left the view before testing the next
                # allocation. Old frames keep their immutable generations.
                sources = [state.button_map]
                for item in [*named.values(), *(part for layer in state.layers
                                                for part in (layer.normal, layer.selected))]:
                    if isinstance(item, int):
                        sources.append(item)
                    elif item is not None and not item.disposed:
                        if item.frames is None:
                            sources.append(item.gid if item.gid is not None else item.image)
                        else:
                            sources.extend(frame[0] for frame in item.frames)
                self._retain_only({self._asset_id(src) for src in sources if src is not None})
            else:
                for gid in slots:
                    self._source(vm, gid, assets)
            sprites = {name: self._sprite(vm, sprite, assets) for name, sprite in named.items()}
            layers = []
            for item in state.layers:
                normal = (self._source(vm, item.normal, assets) if isinstance(item.normal, int)
                          else self._sprite(vm, item.normal, assets))
                layers.append(dict(x=item.x, y=item.y, depth=item.depth, normal=normal,
                              selected=self._sprite(vm, item.selected, assets), button=item.button, tooltip=item.tooltip))
            button_map = self._source(vm, state.button_map, assets)
            self._latest = {k: v for k,v in self._latest.items() if k in assets}
            self._collect()
            self._pending_sprites.clear()
            return dict(assets=list(assets.values()), sprites=sprites, layers=layers,
                        button_map=button_map or None, animation_timer_ms=state.timer_ms)

    def pin(self, frame_id, assets):
        with self._lock:
            keys = frozenset((a['asset_id'], a['asset_revision']) for a in assets)
            if not keys.issubset(self._versions):
                raise EraError('Frame references a stale asset', code='E_STALE_ASSET')
            if frame_id in self._pins and self._pins[frame_id] != keys:
                raise EraError('Frame already pinned', code='E_ARGUMENT')
            self._pins[frame_id] = keys

    def ack(self, frame_id):
        with self._lock:
            self._pins.pop(frame_id, None)
            self._collect()

    def describe(self, asset_id, asset_revision=None):
        with self._lock:
            if not isinstance(asset_id, str) or (asset_revision is not None and not isinstance(asset_revision, str)):
                raise EraError('Expected asset ID and decimal revision strings', code='E_ARGUMENT')
            if asset_revision is None:
                row = self._latest.get(asset_id)
                if row is not None:
                    return dict(row[2])
            else:
                meta = self._metadata.get((asset_id, asset_revision))
                if meta is not None:
                    return dict(meta)
            raise EraError('Unknown or expired asset revision', code='E_STALE_ASSET')

    def read(self, asset_id, asset_revision, offset, length, *, compress=False):
        with self._lock:
            if not isinstance(asset_id, str) or not isinstance(asset_revision, str):
                raise EraError('Expected asset ID and decimal revision strings', code='E_ARGUMENT')
            raw = self._versions.get((asset_id, asset_revision))
            if raw is None:
                raise EraError('Unknown or expired asset revision', code='E_STALE_ASSET')
            if (type(offset) is not int or type(length) is not int or not 0 <= offset <= len(raw)
                    or not 0 < length <= CHUNK_BYTES):
                raise EraError('Invalid asset chunk range', code='E_ARGUMENT')
            data = raw[offset:offset+length]
        payload = data
        encoding = 'base64'
        if compress and len(data) >= 16384:
            # Sample across the chunk; a flat first row need not represent a scene.
            step = len(data) // 8
            sample = b''.join(data[i:i+512] for i in range(0, 8 * step, step))
            if len(zlib.compress(sample, 1)) <= 1024:
                compact = zlib.compress(data, 1)
                if len(compact) * 2 <= len(data):
                    payload = compact
                    encoding = 'zlib+base64'
        return dict(asset_id=asset_id, asset_revision=asset_revision, offset=offset, length=len(data),
                    total_bytes=len(raw), encoding=encoding, data=b64encode(payload).decode('ascii'))



class PixelUpload:
    """One host reply authorized by its owner, published only by a successful commit.

    The byte budget includes the coverage map. Identical retransmissions and
    out-of-order chunks are accepted. No game storage changes while assembling.
    """
    def __init__(self, request_id, epoch, asset_id, asset_revision, width, height, total_bytes,
                 *, limit_bytes=128 * 1024 * 1024):
        if (not all(isinstance(s, str) and s for s in (request_id, epoch, asset_id, asset_revision))
                or any(type(n) is not int for n in (width, height, total_bytes))
                or not (0 < width <= 8192 and 0 < height <= 8192)
                or total_bytes != width * height * 4 or 2 * total_bytes > limit_bytes):
            raise EraError('Invalid host RGBA8 transfer declaration', code='E_UPLOAD_SIZE')
        self.request_id, self.epoch = request_id, epoch
        self.asset_id, self.asset_revision = asset_id, asset_revision
        self.total_bytes = total_bytes
        self._pixels = bytearray(total_bytes)
        self._coverage = bytearray(total_bytes)
        self._missing = total_bytes

    def _check(self, request_id, epoch):
        if self._pixels is None or (request_id, epoch) != (self.request_id, self.epoch):
            raise EraError('Inactive host image transfer', code='E_STALE_UPLOAD')

    def cancel(self):
        self._pixels = self._coverage = None

    def put(self, request_id, epoch, offset, data):
        self._check(request_id, epoch)
        if type(offset) is not int or not isinstance(data, str) or len(data) > (CHUNK_BYTES+2)//3*4:
            raise EraError('Invalid host image chunk', code='E_UPLOAD_RANGE')
        try:
            raw = b64decode(data, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise EraError('Invalid base64 for host image chunk', code='E_UPLOAD_DATA') from exc
        end = offset + len(raw)
        if not 0 < len(raw) <= CHUNK_BYTES or not 0 <= offset < end <= self.total_bytes:
            raise EraError('Host image chunk exceeds its declared extent', code='E_UPLOAD_RANGE')
        seen = self._coverage[offset:end]
        if any(seen) and any(flag and self._pixels[offset+i] != raw[i] for i, flag in enumerate(seen)):
            self.cancel()
            raise EraError('Conflicting host image bytes', code='E_UPLOAD_CONFLICT')
        self._missing -= seen.count(0)
        self._pixels[offset:end] = raw
        self._coverage[offset:end] = b'\x01' * len(raw)
        return self.total_bytes - self._missing

    def commit(self, request_id, epoch, asset_id, asset_revision):
        self._check(request_id, epoch)
        try:
            if (asset_id, asset_revision) != (self.asset_id, self.asset_revision):
                raise EraError('Host image destination changed', code='E_STALE_ASSET')
            if self._missing:
                raise EraError('Incomplete host image', code='E_UPLOAD_INCOMPLETE')
            self._coverage = None
            return bytes(self._pixels)
        finally:
            self.cancel()
