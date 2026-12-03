"""Render RGBA8 views of immutable wire assets, including sprite crops."""
from .tk_host import rgba_image


def key(ref):
    return ref["asset_id"], ref["asset_revision"]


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
            for x, sx in enumerate(xs):
                if 0 <= sx < sw:
                    i, j = (y*w+x)*4, (sy*sw+sx)*4
                    out[i:i+4] = pixels[j:j+4]
    return bytes(out)


class Pictures:
    def __init__(self, canvas, raw):
        self.canvas = canvas
        self.raw = raw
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
        cache_key = key(source), tuple(crop), w, h
        if cache_key not in self.images:
            self.images[cache_key] = rgba_image(self.canvas, abs(w), abs(h), crop_pixels(asset,source,w,h))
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
        self.scroll = scroll
        for draw in self.layers:
            draw()

    def release(self):
        self.layers.clear()
        self.images.clear()
