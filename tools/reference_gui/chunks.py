"""Receive one immutable snapshot or asset without partially publishing it."""
import base64
import binascii
import zlib


CHUNK = 192 * 1024


def restore_delta(meta, delta, assets):
    """Return complete immutable pixels or fall back to reading the pinned revision."""
    try:
        aid = meta["asset_id"]
        if not aid.startswith("g:") or delta["asset_revision"] != meta["asset_revision"]:
            return None
        old, pixels = assets[aid, delta["base_revision"]]
        if (any(old[k] != meta[k] for k in ("width", "height", "format", "stride", "alpha"))
                or len(pixels) != meta["total_bytes"]):
            return None
        spans = delta["spans"]
        if not isinstance(spans, list) or len(spans) > 2048 or len(delta["data"]) > 87384:
            return None
        data = base64.b64decode(delta["data"], validate=True)
        if "solid" in delta:
            if delta["solid"] is not True or spans or len(data) != 4:
                return None
            output = data * (len(pixels) // 4)
            return output if binascii.crc32(output) == delta["crc32"] else None
        if len(data) > 65536:
            return None
        pos = end = 0
        # Join slices directly into the next immutable buffer. Avoid allocating
        # a second full-size mutable copy of a potentially large background.
        source = memoryview(pixels)
        pieces = []
        for start, size in spans:
            if (type(start) is not int or type(size) is not int or start < end or size <= 0
                    or start % 4 or size % 4 or start + size > len(pixels) or pos + size > len(data)):
                return None
            pieces.extend((source[end:start], data[pos:pos + size]))
            end = start + size
            pos += size
        pieces.append(source[end:])
        output = b"".join(pieces) if spans else pixels
        if pos == len(data) and binascii.crc32(output) == delta["crc32"]:
            return output
    except (KeyError, TypeError, ValueError, binascii.Error):
        pass
    return None


def fetch(request, method, identity, byte_limit, done, *, size=None, failed=None):
    if size is not None:
        fetch_known_size(request, method, identity, size, byte_limit, done, failed=failed)
        return
    received = bytearray()
    total = None

    def next_chunk():
        offset = len(received)
        request(method, dict(identity, offset=offset, length=CHUNK), consume)

    def consume(answer):
        nonlocal total
        if any(answer.get(k) != v for k, v in identity.items()):
            raise ValueError("Received a chunk of a different revision")
        size = answer["total_bytes"]
        if type(size) is not int or not 0 < size <= byte_limit or (total is not None and total != size):
            raise ValueError("Invalid or changing transfer size")
        total = size
        data = base64.b64decode(answer["data"], validate=True)
        if (answer["offset"] != len(received) or answer["length"] != len(data)
                or not 0 < len(data) <= CHUNK or len(received) + len(data) > size):
            raise ValueError("Invalid chunk range")
        received.extend(data)
        if len(received) == total:
            if answer.get("next_offset") is not None:
                raise ValueError("Unexpected continuation at end of transfer")
            done(bytes(received))
        else:
            if answer.get("next_offset", len(received)) != len(received):
                raise ValueError("Chunk continuation does not match offset")
            next_chunk()

    next_chunk()


def fetch_known_size(request, method, identity, size, byte_limit, done, *, failed=None):
    """Reassemble an immutable asset with at most four requests outstanding."""
    if type(size) is not int or not 0 < size <= byte_limit:
        raise ValueError("Invalid transfer size")
    window = 4
    data = bytearray(size)
    pending = {}
    offset = 0
    settled = False

    def fail(error):
        nonlocal settled
        if settled:
            return
        settled = True
        pending.clear()
        data.clear()
        if failed is not None:
            failed(error)
        else:
            raise error

    def fill():
        nonlocal offset
        while not settled and len(pending) < window and offset < size:
            start = offset
            length = min(CHUNK, size - offset)
            offset += length
            pending[start] = length
            try:
                request(method, dict(identity, offset=start, length=length),
                        lambda answer, start=start: consume(start, answer), fail)
            except Exception as exc:
                fail(exc)

    def consume(start, answer):
        nonlocal settled
        if settled:
            return
        try:
            if any(answer.get(k) != v for k, v in identity.items()) or answer.get("total_bytes") != size:
                raise ValueError("Received a chunk of a different revision or size")
            length = pending.pop(start, None)
            if (length is None or answer.get("offset") != start or answer.get("length") != length
                    or len(answer["data"]) > 4 * ((length + 2) // 3)):
                raise ValueError("Invalid, duplicate or unexpected chunk range")
            encoding = answer.get("encoding", "base64")
            raw = base64.b64decode(answer["data"], validate=True)
            if encoding == "zlib+base64" and method == "asset.read":
                stream = zlib.decompressobj()
                raw = stream.decompress(raw, length + 1)
                if not stream.eof or stream.unused_data or stream.unconsumed_tail:
                    raise ValueError("Incomplete, trailing or oversized zlib data")
            elif encoding != "base64":
                raise ValueError("Unexpected chunk encoding")
            if len(raw) != length:
                raise ValueError("Invalid chunk size")
            data[start:start + length] = raw
            if not pending and offset == size:
                settled = True
                done(bytes(data))
            else:
                fill()
        except Exception as exc:
            if settled:
                raise
            fail(exc)

    fill()
