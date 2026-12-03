"""GDI+ bitmap and sprite operations used by a graphical VM.

The portable raster_stdlib module is the unmodified C.pyz member from the
TouhouSpellRPG_v0.1.11_BC_HNE experimental PyEmuera distribution (derived GUI
from EreamCast ERINA), under the project MIT license, Copyright 2026 Meistertech-JP.
The archive records its GUI changes in TOUHOU_GUI_NOTES.md and its upstream base
in runtime/PYEMUERA_UPSTREAM_PROVENANCE.json. See this project LICENSE.
Member SHA-256: 1f8a2ed850a9d0fdf97d9ee81c4796e9d9715084a484afceb7c1662e07755ef7.
"""
import os

from .errors import EraError, Unsupported
from .expr import evaluate, integer
from .graphics_memory import Bitmap, bitmap_slots
from .graphics_scene import add_layer, scene
from .resources1824 import Sprite, _lookup, add_frame, source_bitmap, sprite_frame


def rectangle(vm, name, nodes, start):
    from .platform1824 import _read_coordinate
    return tuple(_read_coordinate(vm, name, nodes, start+i, nonzero=i >= 2) for i in range(4))


def matrix_values(vm, name, node):
    ref = vm.ref_node(node)
    var, key = ref.variable, ref.key
    if var.character and len(var.dims) == 3:
        raise Unsupported('ColorMatrix from a three-dimensional character array')
    y, x = key[-2:]
    if y + 5 > var.dims[-2] or x + 5 > var.dims[-1]:
        raise EraError(f'{name}関数:ColorMatrixの指定された要素({y}, {x})が不適切であるか5x5に足りていません',
                       code='E_INDEX')
    return [[var.get(key[:-2] + (y+i, x+j)) for j in range(5)] for i in range(5)]


def draw(dest, src, target, crop, matrix=None):
    if not target[2] or not target[3]:
        return
    if os.name == 'nt':
        from .raster_windows import draw as native_draw
        native_draw(dest, src, target, crop, matrix)
        return
    draw_portable(dest, src, target, crop, matrix)


def draw_portable(dest, src, target, crop, matrix=None):
    from . import raster_stdlib as raster
    x, y, w, h = crop
    dx, dy, dw, dh = target
    if (max(abs(w), abs(h), abs(dw), abs(dh)) > raster.MAX_SIDE or
            max(abs(w*h), abs(dw*dh), src.width*src.height, dest.width*dest.height) > raster.MAX_PIXELS):
        raise EraError('Raster transformation exceeds the canvas limit', code='E_LIMIT')
    image = raster.frombytes('RGBA', (src.width, src.height), src.bytes_rgba())
    patch = image.crop((min(x, x+w), min(y, y+h), max(x, x+w), max(y, y+h)))
    if (w < 0) != (dw < 0):
        patch = patch.transpose(raster.Transpose.FLIP_LEFT_RIGHT)
    if (h < 0) != (dh < 0):
        patch = patch.transpose(raster.Transpose.FLIP_TOP_BOTTOM)
    if patch.size != (abs(dw), abs(dh)):
        patch = patch.resize((abs(dw), abs(dh)), raster.Resampling.BILINEAR)
    if matrix is not None:
        patch.putdata([tuple(max(0, min(255, (sum(p[i]*matrix[i][j] for i in range(4))
                       + 255*matrix[4][j]) // 256)) for j in range(4)) for p in patch.getdata()])
    output = raster.frombytes('RGBA', (dest.width, dest.height), dest.bytes_rgba())
    output.alpha_composite(patch, (min(dx, dx+dw), min(dy, dy+dh)))
    dest.replace_rgba(output.rgba_bytes())


def draw_mask(dest, src, mask, x, y):
    if x + src.width > dest.width or y + src.height > dest.height:
        return 0
    out = bytearray(dest.bytes_rgba())
    pixels, weights = src.bytes_rgba(), mask.bytes_rgba()
    for row in range(src.height):
        for col in range(src.width):
            idx = (row*src.width + col)*4
            dst = ((y+row)*dest.width + x+col)*4
            weight = weights[idx+2]  # v24 reads the low blue byte of BGRA.
            if weight:
                if dst < 0 or dst + 4 > len(out):
                    raise EraError('Bitmap mask destination is out of range', code='E_INTERNAL')
                for c in range(4):
                    out[dst+c] = (pixels[idx+c]*(weight+1) + out[dst+c]*(255-weight)) >> 8
    dest.replace_rgba(out)
    return 1


def sprite_create(vm, name, nodes, key, gid):
    from .platform1824 import read_graphics_position
    bmp = bitmap_slots(vm).get(gid)
    if bmp is None:
        return 0
    if name == 'SPRITEANIMEADDFRAME':
        x,y,w,h = rectangle(vm, name, nodes, 2)
        if min(x,y) < 0 or min(w,h) <= 0 or x+w > bmp.width or y+h > bmp.height:
            return 0
        offset = read_graphics_position(vm, name, nodes, 6)
        delay = integer(evaluate(nodes[8], vm))
        if not 0 < delay < 2**31:
            return 0
        add_frame(_lookup(vm, key), gid, (x,y,w,h), offset, delay)
        return 1
    crop = rectangle(vm, name, nodes, 2) if len(nodes) == 6 else (0,0,bmp.width,bmp.height)
    x,y,w,h = crop
    if not (0 <= x+w <= bmp.width and 0 <= y+h <= bmp.height):
        raise EraError('Sprite source rectangle is outside the parent bitmap', code='E_ARGUMENT')
    from .resources1824 import _catalog
    _catalog(vm)
    if vm._resource_catalog_checked is None:
        vm._resource_catalog_checked = {}
    vm._resource_catalog_checked[key.upper()] = Sprite(crop, gid=gid)
    return 1


def draw_bitmap(vm, name, nodes, gid, dst):
    from .platform1824 import _read_coordinate, _read_graphics_color, _read_graphics_id, read_graphics_position
    if name == 'CBGSETBMAPG':
        scene(vm).button_map = gid
        return 1
    if name == 'CBGSETG':
        x,y = read_graphics_position(vm, name, nodes, 1)
        z = _read_coordinate(vm, name, nodes, 3, nonzero=True)
        sprite = Sprite((0, 0, dst.width, dst.height), gid=gid)
        return add_layer(vm, x=x, y=y, depth=z, normal=sprite)
    if name == 'GSETBRUSH':
        dst.brush = _read_graphics_color(vm, name, nodes[1])
        return 1
    if name == 'GSETPEN':
        _read_graphics_color(vm, name, nodes[1])
        # v24 declares two arguments but then indexes arguments[2] for the pen width.
        raise EraError('GSETPEN pen width argument index is out of range', code='E_INTERNAL')
    if name == 'GSETFONT':
        family = evaluate(nodes[1], vm)
        size = integer(evaluate(nodes[2], vm))
        if size <= 0:
            return 0
        if os.name == 'nt':
            from .raster_windows import can_create_font
            if not can_create_font(family, size):
                return 0
        dst.font = (family, size)
        return 1
    if name == 'GFILLRECTANGLE':
        x,y,w,h = rectangle(vm, name, nodes, 1)
        if w <= 0 or h <= 0:
            return 1
        color = dst.brush
        if color is None:
            color = 0xff000000 | vm.default_background
        left, top = max(0,x), max(0,y)
        right, bottom = min(dst.width,x+w), min(dst.height,y+h)
        if right > left and bottom > top:
            rect = (left,top,right-left,bottom-top)
            src = Bitmap(rect[2], rect[3], background=color)
            draw(dst, src, rect, (0,0,*rect[2:]))
        return 1
    if name == 'GDRAWSPRITE':
        sprite = _lookup(vm, evaluate(nodes[1], vm))
        if sprite is None:
            return 0
        sw, sh = map(abs, sprite.crop[2:])
        if len(nodes) >= 6:
            x,y,w,h = rectangle(vm, name, nodes, 2)
        else:
            x,y = read_graphics_position(vm, name, nodes, 2) if len(nodes) == 4 else (0,0)
            w,h = sw,sh
        matrix = matrix_values(vm, name, nodes[6]) if len(nodes) == 7 else None
        frame = sprite_frame(vm, sprite)
        if frame:
            source, crop, offset, _ = frame
            src = source_bitmap(vm, source)
            if src is not None:
                px, py = sprite.position
                # Rect overloads scale a single sprite position by its signed source extent.
                sx, sy = crop[2:] if sprite.frames is None and len(nodes) >= 6 else (sw, sh)
                x += int((px+offset[0])*w/sx)
                y += int((py+offset[1])*h/sy)
                if sprite.frames is not None:
                    w,h = int(crop[2]*w/sw), int(crop[3]*h/sh)
                draw(dst, src, (x,y,w,h), crop, matrix)
        return 1
    src_id = _read_graphics_id(vm, name, nodes[1])
    src = bitmap_slots(vm).get(src_id)
    if src is None:
        return 0
    if name == 'GDRAWGWITHMASK':
        mask = bitmap_slots(vm).get(_read_graphics_id(vm, name, nodes[2]))
        if mask is None or (mask.width,mask.height) != (src.width,src.height):
            return 0
        return draw_mask(dst, src, mask, *read_graphics_position(vm, name, nodes, 3))
    target, crop = rectangle(vm, name, nodes, 2), rectangle(vm, name, nodes, 6)
    matrix = matrix_values(vm, name, nodes[10]) if len(nodes) > 10 and nodes[10][0] != 'missing' else None
    host = getattr(vm, 'gui_session', None)
    if host and 'image.draw' in host.host_caps:
        dest_meta, src_meta = host.assets.draw_descriptors(vm, gid, src_id, host.pump)
        params = dict(destination=dest_meta, source=src_meta,
                      target=list(target), crop=list(crop), color_matrix=matrix)
        generation = dst.revision

        def current_revision():
            if bitmap_slots(vm).get(gid) is dst and dst.revision == generation:
                return dest_meta['asset_revision']
            return None

        pixels = host.host_pixels('image.draw', params, dest_meta['asset_id'], current_revision,
                                  dst.width, dst.height)
        dst.replace_rgba(pixels)
    else:
        draw(dst, src, target, crop, matrix)
    return 1

