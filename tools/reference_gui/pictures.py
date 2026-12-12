"""Render RGBA8 views of immutable wire assets, including sprite crops."""
from collections import OrderedDict
from tkinter import PhotoImage, TclError
from .tk_host import rgba_image


class ByteCache:
    """LRU for immutable data. The displayed frame owns its references separately."""
    def __init__(self, limit):
        self.limit = limit
        self.bytes = 0
        self.items = OrderedDict()

    def get(self, key):
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key][0]
        return None

    def put(self, key, value, cost):
        old = self.items.pop(key, None)
        if old:
            self.bytes -= old[1]
        if cost <= self.limit:
            while self.bytes + cost > self.limit:
                _, (_, removed) = self.items.popitem(last=False)
                self.bytes -= removed
            self.items[key] = value, cost
            self.bytes += cost

    def clear(self):
        self.items.clear()
        self.bytes = 0


class PhotoCache(ByteCache):
    """Own Tk photos until both the LRU and the displayed frame release them."""

    def __init__(self, limit, max_entries=256):
        super().__init__(limit)
        self.max_entries = max_entries
        self.owned = set()

    def put(self, key, photo, cost, *, retain=True):
        self.owned.add(photo)
        if retain:
            super().put(key, photo, cost)
            while len(self.items) > self.max_entries:
                _, (_, removed) = self.items.popitem(last=False)
                self.bytes -= removed

    def release_unused(self, displayed=()):
        unused = self.owned.difference(displayed)
        unused.difference_update(photo for photo, _ in self.items.values())
        for photo in unused:
            try:
                photo.tk.call("image", "delete", photo.name)
            except TclError:
                # Tk may already be tearing down the window.
                pass
            # PyPy can finalize Python objects on a pipe worker thread.
            photo.name = None
        self.owned.difference_update(unused)

    def clear(self):
        super().clear()
        self.release_unused()


def key(ref):
    return ref["asset_id"], ref["asset_revision"]


def file_cache_key(meta):
    digest = meta.get("source_sha256")
    asset_id = meta.get("asset_id", "")
    if digest and asset_id.startswith("resource:"):
        return asset_id, digest, meta["width"], meta["height"]
    return None


def frame_source(sprite):
    if not sprite:
        return None
    if "frames" not in sprite:
        return sprite
    # The runtime samples animation on presentation, including input-timer and resize paints.
    index = sprite["current_frame"]
    if index is None:
        return None
    return sprite["frames"][index]


def crop_pixels(asset, source, width, height):
    """Nearest-neighbour projection of the specified signed source/destination rectangle."""
    meta, pixels = asset
    sw, sh = meta["width"], meta["height"]
    left, top, cw, ch = source.get("crop", (0, 0, sw, sh))
    w, h = abs(width), abs(height)
    if (left, top, cw, ch, width, height) == (0, 0, sw, sh, sw, sh):
        return pixels
    if w*h*4 > 128*1024*1024:
        raise ValueError("Render target exceeds the pixel budget")
    out = bytearray(w*h*4)
    xs = [left + ((x if width > 0 else w-1-x) * abs(cw) // w) * (1 if cw > 0 else -1) for x in range(w)]
    for y in range(h):
        sy = top + ((y if height > 0 else h-1-y) * abs(ch) // h) * (1 if ch > 0 else -1)
        if 0 <= sy < sh:
            if width > 0 and cw == w and 0 <= left <= sw - w:
                i, j = y * w * 4, (sy * sw + left) * 4
                out[i:i + w * 4] = pixels[j:j + w * 4]
                continue
            for x, sx in enumerate(xs):
                if 0 <= sx < sw:
                    i, j = (y*w+x)*4, (sy*sw+sx)*4
                    out[i:i+4] = pixels[j:j+4]
    return bytes(out)


class FrameAssets(dict):
    """Only the deltas already validated against the current immutable frame."""
    def __init__(self):
        super().__init__()
        self.updates = {}


def stage_update(canvas, previous, w, h, delta, pixels):
    """Prepare a separate Tk image. Never modify a visible or cached photo."""
    spans = delta['spans']
    if not spans and not delta.get("solid"):
        return previous
    if delta.get("solid"):
        if pixels[3] != 255:
            return None
        image = PhotoImage(master=canvas, width=w, height=h)
        image.put('#' + pixels[:3].hex(), to=(0, 0, w, h))
        return image
    stride = w * 4
    top = spans[0][0] // stride
    bottom = (sum(spans[-1]) + stride - 1) // stride
    bands = [(top, bottom)]
    if (bottom - top) * 4 > h:
        # A large unchanged gap need not force a full RGBA conversion. Split
        # at the widest whole-row gap, with at most two temporary Tk images.
        if w * h < 65536 or len(spans) < 2:
            return None
        gap, begin, end = 0, 0, 0
        for i in range(1, len(spans)):
            start = (sum(spans[i - 1]) + stride - 1) // stride
            stop = spans[i][0] // stride
            if stop - start > gap:
                gap, begin, end = stop - start, start, stop
        if (bottom - top - gap) * 4 > h:
            return None
        bands = [(top, begin), (end, bottom)]
    # SET, including transparent pixels. Only the separate staged copy changes.
    image = PhotoImage(master=canvas)
    image.tk.call(image, "copy", previous, "-compositingrule", "set")
    for first, last in bands:
        band = rgba_image(canvas, w, last - first, pixels[first * stride:last * stride])
        try:
            image.tk.call(image, "copy", band, "-to", 0, first, "-compositingrule", "set")
        finally:
            band.tk.call("image", "delete", band.name)
            band.name = None
    return image



class Pictures:
    def __init__(self, canvas, raw, photo_cache=None, previous_images=None):
        self.canvas = canvas
        self.raw = raw
        self.photo_cache = photo_cache
        self.previous_images = previous_images
        self.images = {}
        self.layers = []
        self.map = None
        self.scroll = 0
        self.hovered = None

    def photo(self, sprite, width=None, height=None):
        source = frame_source(sprite)
        if not source:
            return None
        asset = self.raw[key(source)]
        crop = source.get("crop", (0, 0, asset[0]["width"], asset[0]["height"]))
        w = abs(crop[2]) if width is None else width
        h = abs(crop[3]) if height is None else height
        if not w or not h:
            return None
        file_key = file_cache_key(asset[0])
        cache_key = file_key or key(source), tuple(crop), w, h
        if cache_key not in self.images:
            photo = self.previous_images.get(cache_key) if self.previous_images is not None else None
            if photo is None and self.photo_cache is not None and file_key is not None:
                photo = self.photo_cache.get(cache_key)
            if photo is None:
                if (self.previous_images and isinstance(self.raw, FrameAssets)
                        and key(source) in self.raw.updates and w*h >= 16384
                        and tuple(crop) == (0, 0, w, h) and (w, h) == (asset[0]["width"], asset[0]["height"])):
                    delta = self.raw.updates[key(source)]
                    old_key = (source["asset_id"], delta["base_revision"]), tuple(crop), w, h
                    base = self.previous_images.get(old_key)
                    if base is not None:
                        photo = stage_update(self.canvas, base, w, h, delta, asset[1])
                if photo is None:
                    photo = rgba_image(self.canvas, abs(w), abs(h), crop_pixels(asset, source, w, h))
                if self.photo_cache is not None:
                    # Dynamic revisions are reusable from the previous frame.
                    # Only content-addressed resources enter the long-lived LRU.
                    self.photo_cache.put(cache_key, photo, abs(w * h) * 4, retain=file_key is not None)
            self.images[cache_key] = photo
        return self.images[cache_key]

    def inline(self, node, x, y, width, height):
        photo = self.photo(node, width, height)
        selected = self.photo(node.get("selected"), width, height)
        return self.canvas.create_image(min(x, x+width), min(y, y+height), anchor="nw",
                                        image=photo or "", activeimage=selected or "", tags=("staged",))

    def layer(self, layer, view_height, scroll):
        src = layer["normal"]
        if not src:
            return
        self.scroll = scroll
        item = self.canvas.create_image(0, 0, anchor="nw", tags=("staged",))
        def draw():
            selected = self.hovered is not None and self.hovered == layer.get("button")
            sprite = layer.get("selected") if selected and layer.get("selected") else src
            photo = self.photo(sprite)
            self.canvas.itemconfigure(item, image=photo or "")
            if photo:
                dx, dy = frame_source(sprite).get("position", (0, 0))
                self.canvas.coords(item, layer["x"] + dx,
                                   self.scroll + view_height + layer["y"] + dy - photo.height())
        self.layers.append(draw)
        draw()
        return item

    def hover(self, x, y, height):
        button = None
        if self.map:
            meta, data = self.raw[key(self.map)]
            row = y - height + meta["height"]
            if 0 <= x < meta["width"] and 0 <= row < meta["height"]:
                i = 4 * (row*meta["width"]+x)
                if data[i+3] == 255:
                    button = int.from_bytes(data[i:i+3],"big")
        if self.hovered != button:
            self.hovered = button
            for draw in self.layers:
                draw()

    def reposition(self, scroll):
        if scroll == self.scroll:
            return
        self.scroll = scroll
        for draw in self.layers:
            draw()

    def release(self):
        self.layers.clear()
        self.images.clear()
