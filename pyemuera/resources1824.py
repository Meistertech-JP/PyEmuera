"""Sprite catalog shared by ERB queries and the terminal image projection."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from .errors import EraError, Location, SpriteAnimationTargetError, Unsupported
from .expr import evaluate
from .source_lines import source_lines
from .sprite_images import bmp_rgb, dimensions
from .text import read_text


@dataclass
class Sprite:
    crop: tuple
    position: tuple = (0, 0)
    image: tuple | None = None
    disposed: bool = False


def _resource_path(directory, filename, root, location):
    relative = Path(filename.replace('\\', '/'))
    target = directory
    if relative.anchor or ':' in filename:
        raise EraError('Resource leaves game root', location, code='E_PATH')
    for part in relative.parts:
        path = target / part
        if part != '..' and not path.exists() and target.is_dir():
            matches = [p for p in target.iterdir() if p.name.upper() == part.upper()]
            if len(matches) > 1:
                raise EraError('Ambiguous resource path', location, code='E_RESOURCE')
            if matches:
                path = matches[0]
        target = path.resolve()
        if not target.is_relative_to(root):
            raise EraError('Resource leaves game root', location, code='E_PATH')
    return target


def graphics_resource_path(vm, filename):
    """Resolve a bitmap file relative to the resource directory."""
    if '\x00' in filename:
        return None
    root = vm.root.resolve()
    folder = _resource_path(root, 'resources', root, None)
    return _resource_path(folder, filename, root, None)


def _integers(tokens, count):
    result = []
    for text in tokens[:count]:
        text = text.strip()
        if not re.fullmatch(r'[+-]?[0-9]+', text) or len(text.lstrip('+-0')) > 10:
            return None
        value = int(text.lstrip('+-0') or '0') * (-1 if text.startswith('-') else 1)
        if not -(2**31) <= value < 2**31:
            return None
        result.append(value)
    return tuple(result) if len(result) == count else None


def _load_catalog(vm, root, folder):
    sprites, images = {}, {}
    for csv in sorted(folder.rglob('*')):
        if csv.suffix.lower() != '.csv' or not csv.is_file():
            continue
        if not csv.resolve().is_relative_to(root):
            raise EraError('Resource CSV leaves game root', code='E_PATH')
        animation = None
        for number, line in enumerate(source_lines(read_text(csv, vm.program.encoding)[0]), 1):
            line = line.strip()
            if not line or line.startswith(';'):
                continue
            cells = line.split(',')
            if len(cells) < 2 or not cells[0].strip() or not cells[1]:
                continue
            name, filename = cells[0].strip().upper(), cells[1]
            location = Location(csv.relative_to(root).as_posix(), number)
            if filename.upper() == 'ANIME':
                size = _integers(cells[2:], 2)
                if size and all(0 < extent <= 8192 for extent in size):
                    sprites.setdefault(name, Sprite((0, 0, *size)))
                    animation = name
                continue
            if '.' not in filename:
                continue
            path = _resource_path(csv.parent, filename, root, location)
            if not path.is_file():
                continue
            if path not in images:
                try:
                    raw = path.read_bytes()
                except OSError as exc:
                    raise EraError('Could not read sprite image', location, code='E_RESOURCE') from exc
                width, height = dimensions(raw, location)
                images[path] = path.relative_to(root).as_posix(), sha256(raw).hexdigest(), width, height
            image = images[path]
            width, height = image[2:]
            crop = _integers(cells[2:], 4) or (0, 0, width, height)
            x, y, w, h = crop
            if (w <= 0 or h <= 0 or x >= width or y >= height
                    or not 0 < x + w < 2**31 or not 0 < y + h < 2**31):
                continue
            position = _integers(cells[6:], 2) or (0, 0)
            delay = _integers(cells[8:], 1)
            if (delay and delay[0] <= 0) or animation == name:
                continue
            animation = None
            sprites.setdefault(name, Sprite(crop, position, image))
    return sprites or None


def _catalog(vm):
    if not hasattr(vm, '_resource_catalog_checked'):
        root = vm.root.resolve()
        folder = next((p for p in root.iterdir() if p.name.upper() == 'RESOURCES' and p.is_dir()), None)
        vm._resource_catalog_checked = _load_catalog(vm, root, folder) if folder else None
    return vm._resource_catalog_checked


def _lookup(vm, name):
    catalog = _catalog(vm)
    return catalog.get(name.upper()) if catalog else None


def sprite_exists(vm, name):
    return _lookup(vm, name) is not None


def register_animation(vm, name, width, height):
    # Creator.Method checks for a duplicate before evaluating the dimensions.
    catalog = _catalog(vm)
    if catalog is None:
        catalog = {}
        vm._resource_catalog_checked = catalog
    catalog[name.upper()] = Sprite((0, 0, width, height))


def validate_animation_target(vm, name):
    sprite = _lookup(vm, name)
    # Native casts the lookup to SpriteAnime and dereferences a null result.
    if sprite is None or sprite.image is not None:
        raise SpriteAnimationTargetError('SPRITEANIMEADDFRAME target is not an animation')


def image_resource(vm, name):
    sprite = _lookup(vm, name)
    if sprite is None:
        return None
    if sprite.image is None:
        return dict(crop=list(sprite.crop), animated=True)
    path, digest, width, height = sprite.image
    return dict(path=path, sha256=digest, width=width, height=height, crop=list(sprite.crop))


def _sprite_color(vm, sprite, x, y):
    if sprite.image is None:
        raise Unsupported('SPRITEGETCOLOR cannot read pixels from an animation')
    relative, expected, width, height = sprite.image
    x += sprite.crop[0]
    y += sprite.crop[1]
    if sprite.disposed or not (0 <= x < width and 0 <= y < height):
        return 0
    if not hasattr(vm, '_sprite_color_files'):
        vm._sprite_color_files = {}
    raw = vm._sprite_color_files.get(relative)
    if raw is None:
        root = vm.root.resolve()
        path = _resource_path(root, relative, root, None)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise EraError('Could not read sprite image', code='E_RESOURCE') from exc
        if sha256(raw).hexdigest() != expected:
            raise EraError('Sprite image changed after resource lookup', code='E_RESOURCE')
        vm._sprite_color_files[relative] = raw
    red, green, blue = bmp_rgb(raw, x, y)
    # Native uses three left-associative Int64 shifts. Addition binds more
    # tightly than shift, and every shift truncates to the low 64 bits.
    color = 255
    for shift in (24 + red, 16 + green, 8 + blue):
        color = (color << (shift & 63)) & 0xffffffffffffffff
    return color - (1 << 64) if color >= 1 << 63 else color


def function(vm, name, nodes):
    value = evaluate(nodes[0], vm)
    if not isinstance(value, str):
        raise EraError(name + ' requires a string', code='E_TYPE')
    sprite = _lookup(vm, value)
    if sprite is None:
        return -1 if name == 'SPRITEGETCOLOR' else 0
    if name == 'SPRITEDISPOSE':
        sprite.disposed = True
        del _catalog(vm)[value.upper()]
        return 1
    if name in ('CBGSETSPRITE', 'SPRITEGETCOLOR', 'SPRITEMOVE', 'SPRITESETPOS'):
        from .platform1824 import read_graphics_position

        position = read_graphics_position(vm, name, nodes, 1, depth=name == 'CBGSETSPRITE')
        if name == 'SPRITEGETCOLOR':
            x, y = position
            if not (0 <= x < sprite.crop[2] and 0 <= y < sprite.crop[3]):
                return -1
            return _sprite_color(vm, sprite, x, y)
        if name == 'SPRITESETPOS':
            sprite.position = position
            return 1
        if name == 'SPRITEMOVE':
            # System.Drawing.Point.Offset adds with signed Int32 wraparound.
            sprite.position = tuple((base + delta + 2**31) % 2**32 - 2**31
                                    for base, delta in zip(sprite.position, position))
            return 1
        raise Unsupported(f'{name} requires the Emuera graphics host for an existing sprite')
    return {
        'SPRITECREATED': 1, 'SPRITEWIDTH': sprite.crop[2], 'SPRITEHEIGHT': sprite.crop[3],
        'SPRITEPOSX': sprite.position[0], 'SPRITEPOSY': sprite.position[1],
    }[name]
