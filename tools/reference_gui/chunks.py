"""Receive one immutable snapshot or asset without partially publishing it."""
import base64


CHUNK = 192 * 1024


def fetch(request, method, identity, byte_limit, done):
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
