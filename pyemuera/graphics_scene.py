"""Backgrounds use lower-left offsets; hit maps accept opaque RGB IDs only."""
from dataclasses import dataclass, field

from .graphics_memory import bitmap_slots


@dataclass
class Layer:
    x: int
    y: int
    depth: int
    normal: object
    selected: object = None
    button: int | None = None
    tooltip: str = ''


@dataclass
class Scene:
    layers: list = field(default_factory=list)
    button_map: int | None = None
    timer_ms: int = 0


def scene(vm):
    if not hasattr(vm, 'graphics_scene'):
        vm.graphics_scene = Scene()
    return vm.graphics_scene


def hit_test(vm, x, y, client_height):
    bitmap = bitmap_slots(vm).get(scene(vm).button_map)
    if bitmap is None:
        return -1
    row = y - client_height + bitmap.height
    if 0 <= x < bitmap.width and 0 <= row < bitmap.height:
        pixel = bitmap.color(x, row)
        if pixel >> 24 == 255:
            return pixel & 0xffffff
    return -1


def add_layer(vm, **values):
    state = scene(vm)
    state.layers.append(Layer(**values))
    state.layers.sort(key=lambda item: -item.depth)
    return 1

