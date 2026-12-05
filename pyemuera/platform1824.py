"""Explicit platform adapter, not simulated global keyboard state.

Windows classic console: foreground check/GetKeyState/client pixels. A hidden
ConPTY window, redirected streams or POSIX has no compatible GUI key state and
raises E_PLATFORM. Single-key INPUT uses its separate terminal reader everywhere.
No hooks, background polling, event collection, or recording of inactive keys.
"""

import os
from .expr import integer, evaluate
from .config1824 import BY_NAME
from .errors import EraError, Unsupported
from .html1824 import shape_tag, write_display_element


def unavailable(what):
    return EraError(
        what
        + ' requires a visible classic Windows console; no invented host state is returned',
        code='E_PLATFORM',
    )


class WindowsHost:
    def __init__(self, console):
        if os.name != 'nt' or not console.is_terminal():
            raise unavailable('Window/key API')
        import ctypes
        from ctypes import wintypes

        self.c = ctypes
        self.w = wintypes
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel.GetConsoleWindow.restype = wintypes.HWND
        self.user.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user.IsWindowVisible.restype = wintypes.BOOL
        self.user.GetForegroundWindow.restype = wintypes.HWND
        self.user.GetKeyState.argtypes = [ctypes.c_int]
        self.user.GetKeyState.restype = ctypes.c_short
        self.user.GetClientRect.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.RECT),
        ]
        self.user.GetClientRect.restype = wintypes.BOOL
        self.hwnd = self.kernel.GetConsoleWindow()
        if not self.hwnd or not self.user.IsWindowVisible(self.hwnd):
            raise unavailable('ConPTY/hidden console window')

    def active(self):
        return self.user.GetForegroundWindow() == self.hwnd

    def key_state(self, key):
        return int(self.user.GetKeyState(key))

    def client_size(self):
        rect = self.w.RECT()
        if not self.user.GetClientRect(self.hwnd, self.c.byref(rect)):
            raise unavailable('GetClientRect')
        return rect.right - rect.left, rect.bottom - rect.top

    def clear_input(self):
        # The line reader has no persistent edit box. Clear pending terminal
        # input events, not display history or unrelated process input.
        self.kernel.GetStdHandle.argtypes = [self.w.DWORD]
        self.kernel.GetStdHandle.restype = self.w.HANDLE
        self.kernel.FlushConsoleInputBuffer.argtypes = [self.w.HANDLE]
        self.kernel.FlushConsoleInputBuffer.restype = self.w.BOOL
        if not self.kernel.FlushConsoleInputBuffer(self.kernel.GetStdHandle(-10)):
            raise unavailable('FlushConsoleInputBuffer')


def host(vm):
    if not hasattr(vm, 'host_adapter'):
        vm.host_adapter = WindowsHost(vm.console)
    return vm.host_adapter


def function(vm, name, nodes):
    if name in _CLI_GRAPHICS:
        from .expression_arguments import restructure_runtime

        return graphics_boundary(vm, name, restructure_runtime(vm, nodes, name))
    if name == 'CBGREMOVERANGE':
        from .expression_arguments import restructure_runtime

        lo, hi = (integer(evaluate(node, vm)) for node in restructure_runtime(vm, nodes, name))
        if getattr(vm, 'graphics_enabled', False):
            from .graphics_scene import scene
            lo, hi = ((v + 2**31) % 2**32 - 2**31 for v in (lo, hi))
            layers = scene(vm).layers
            layers[:] = [layer for layer in layers if not lo <= layer.depth <= hi]
        # Native CBG_ClearRange only removes layers that already exist.
        # The CLI has no background layers, so the call returns 1 after evaluation.
        return 1
    if name in ('MOUSEX', 'MOUSEY'):
        if getattr(vm, 'graphics_enabled', False):
            return integer(vm.host_adapter.mouse_position()[0 if name == 'MOUSEX' else 1])
        raise Unsupported(f'{name} requires the Emuera GUI viewport')
    h = host(vm)
    if name == 'ISACTIVE':
        return int(h.active())
    if name in ('CLIENTWIDTH', 'CLIENTHEIGHT'):
        return integer(h.client_size()[0 if name == 'CLIENTWIDTH' else 1])
    # Reference checks focus before evaluating the key argument.
    if not h.active():
        return 0
    key = integer(evaluate(nodes[0], vm))
    if not 0 <= key <= 255:
        return 0
    value = h.key_state(key)
    if not hasattr(vm, 'key_toggles'):
        vm.key_toggles = {}
    # src1824 GetKeyStateMethod updates this shared history on *both* reads,
    # including key-up reads. A host focus transition clears sampled states
    # independently of this ERB-visible latch.
    previous = vm.key_toggles.get(key, 0)
    current = (value & 1) + 1
    vm.key_toggles[key] = current
    return int(value < 0 and (name == 'GETKEY' or previous != current))


_GRAPHICS_DESTINATION_FIRST = frozenset({
    'CBGSETBMAPG', 'CBGSETG', 'GCLEAR', 'GCREATE', 'GCREATED', 'GCREATEFROMFILE',
    'GDISPOSE', 'GDRAWG', 'GDRAWGWITHMASK',
    'GDRAWSPRITE', 'GFILLRECTANGLE', 'GGETCOLOR', 'GHEIGHT', 'GLOAD',
    'GSAVE', 'GSETBRUSH', 'GSETCOLOR', 'GSETFONT', 'GSETPEN', 'GWIDTH',
})
_CLI_GRAPHICS = frozenset({
    'CBGSETBUTTONSPRITE', 'GCLEAR', 'GCREATE', 'GCREATED', 'GCREATEFROMFILE',
    'GDISPOSE', 'GGETCOLOR', 'GHEIGHT', 'GLOAD', 'GSAVE', 'GSETCOLOR',
    'GWIDTH', 'SETANIMETIMER',
})
# These methods check the destination before executing any drawing steps.
_UNCREATED_BITMAP_ZERO = frozenset({
    'CBGSETBMAPG', 'CBGSETG', 'GCLEAR', 'GCREATED', 'GDISPOSE', 'GDRAWG', 'GDRAWGWITHMASK',
    'GDRAWSPRITE', 'GFILLRECTANGLE', 'GHEIGHT', 'GSAVE', 'GSETBRUSH',
    'GSETCOLOR', 'GSETFONT', 'GSETPEN', 'GWIDTH',
})
_SPRITE_EMPTY_NAME = frozenset({'SPRITECREATE', 'SPRITEANIMECREATE', 'SPRITEANIMEADDFRAME'})


def _check_drawing_interface(vm, name):
    alias, canonical, _, default = BY_NAME['TextDrawingMode']
    mode = vm.data.config.get(canonical, vm.data.config.get(alias, default))
    if mode == 'WINAPI':
        raise EraError(
            f'{name}関数:描画オプションがWINAPIの時には使用できません',
            code='E_ARGUMENT',
        )


def _read_coordinate(vm, name, nodes, index, *, nonzero=False):
    value = integer(evaluate(nodes[index], vm))
    if not -(1 << 31) <= value < (1 << 31) or (nonzero and value == 0):
        raise EraError(
            f'{name}関数:第{index + 1}引数に不適切な値({value})が指定されました',
            code='E_ARGUMENT',
        )
    return value


def read_graphics_position(vm, name, nodes, start, *, depth=False):
    """Read Point in source order, followed by a nonzero depth when present."""
    x = _read_coordinate(vm, name, nodes, start)
    y = _read_coordinate(vm, name, nodes, start + 1)
    if depth:
        _read_coordinate(vm, name, nodes, start + 2, nonzero=True)
    return x, y


def _read_graphics_id(vm, name, node):
    target = integer(evaluate(node, vm))
    if target < 0:
        raise EraError(
            f'{name}関数:GraphicsIDに負の値({target})が指定されました',
            code='E_ARGUMENT',
        )
    if target > 0x7FFFFFFF:
        raise EraError(
            f'{name}関数:GraphicsIDの値({target})が大きすぎます',
            code='E_ARGUMENT',
        )
    return target


def _read_bitmap_size(vm, name, nodes):
    width, height = read_graphics_position(vm, name, nodes, 1)
    for dimension, extent in (('Width', width), ('Height', height)):
        if extent <= 0:
            raise EraError(f'{name}関数:Graphicsの{dimension}に0以下の値({extent})が指定されました',
                           code='E_ARGUMENT')
        if extent > 8192:
            raise EraError(f'{name}関数:Graphicsの{dimension}に8192以上の値({extent})が指定されました',
                           code='E_ARGUMENT')
    return width, height


def _register_animation(vm, name, nodes, sprite_name):
    from .resources1824 import register_animation

    width, height = _read_bitmap_size(vm, name, nodes)
    register_animation(vm, sprite_name, width, height)
    return 1


def _read_graphics_color(vm, name, node):
    color = integer(evaluate(node, vm))
    if not 0 <= color <= 0xFFFFFFFF:
        raise EraError(
            f'{name}関数:ColorARGB引数に不適切な値(0x{color & 0xFFFFFFFFFFFFFFFF:08X})が指定されました',
            code='E_ARGUMENT',
        )
    return color


def _bitmap_pixel(vm, name, nodes, bitmaps, image_id):
    writing = name == 'GSETCOLOR'
    color = _read_graphics_color(vm, name, nodes[1]) if writing else None
    x, y = read_graphics_position(vm, name, nodes, 2 if writing else 1)
    # These operands can dispose or replace the same numbered bitmap.
    bitmap = bitmaps.get(image_id)
    if bitmap is None or not 0 <= x < bitmap.width or y >= bitmap.height:
        return 0 if writing else -1
    if y < 0:
        # v24 checks X twice, so a negative Y reaches the pixel accessor.
        raise EraError('Bitmap pixel Y coordinate is out of range', code='E_INTERNAL')
    if writing:
        bitmap.set_color(x, y, color)
        return 1
    return bitmap.color(x, y)


def graphics_boundary(vm, name, nodes):
    graphical = getattr(vm, 'graphics_enabled', False)
    if graphical and name in ('CBGCLEAR', 'CBGCLEARBUTTON', 'CBGREMOVEBMAP'):
        from .graphics_scene import scene
        state = scene(vm)
        state.button_map = None
        if name == 'CBGCLEAR':
            state.layers.clear()
        if name == 'CBGCLEARBUTTON':
            state.layers[:] = [layer for layer in state.layers if layer.button is None]
        return 1
    if name in _SPRITE_EMPTY_NAME:
        _check_drawing_interface(vm, name)
        sprite_name = evaluate(nodes[0], vm)
        if sprite_name == '':
            return 0
        from .resources1824 import sprite_exists, validate_animation_target

        if name == 'SPRITEANIMEADDFRAME':
            validate_animation_target(vm, sprite_name)
            gid = _read_graphics_id(vm, name, nodes[1])
        elif sprite_exists(vm, sprite_name):
            return 0
        elif name == 'SPRITEANIMECREATE':
            return _register_animation(vm, name, nodes, sprite_name)
        else:
            gid = _read_graphics_id(vm, name, nodes[1])
        if graphical:
            from .graphics_draw import sprite_create
            return sprite_create(vm, name, nodes, sprite_name, gid)
        return 0
    elif name in _GRAPHICS_DESTINATION_FIRST:
        from .graphics_memory import Bitmap, bitmap_slots

        _check_drawing_interface(vm, name)
        image_id = _read_graphics_id(vm, name, nodes[0])
        bitmaps = bitmap_slots(vm)
        if name == 'GCREATE':
            if image_id in bitmaps:
                return 0
            width, height = _read_bitmap_size(vm, name, nodes)
            bitmaps[image_id] = Bitmap(width, height)
            return 1
        if name == 'GCLEAR':
            color = _read_graphics_color(vm, name, nodes[1])
            bitmap = bitmaps.get(image_id)
            if bitmap is None:
                return 0
            bitmap.clear(color)
            return 1
        bitmap = bitmaps.get(image_id)
        if bitmap is None and name in _UNCREATED_BITMAP_ZERO:
            return 0
        if graphical and name in ('GDRAWG', 'GDRAWGWITHMASK', 'GDRAWSPRITE', 'GSETBRUSH',
                                  'GFILLRECTANGLE', 'GSETFONT', 'GSETPEN', 'CBGSETBMAPG', 'CBGSETG'):
            from .graphics_draw import draw_bitmap
            return draw_bitmap(vm, name, nodes, image_id, bitmap)
        if name in ('GGETCOLOR', 'GSETCOLOR'):
            if bitmap is None:
                return -1
            return _bitmap_pixel(vm, name, nodes, bitmaps, image_id)
        if name == 'GCREATED':
            return 1
        if name == 'GWIDTH':
            return bitmap.width
        if name == 'GHEIGHT':
            return bitmap.height
        if name == 'GDISPOSE':
            del bitmaps[image_id]
            return 1
        if name in ('GCREATEFROMFILE', 'GLOAD') and bitmap is not None:
            return 0
        if name == 'GCREATEFROMFILE':
            from .graphics_file import load_resource

            loaded = load_resource(vm, evaluate(nodes[1], vm))
            if loaded is None:
                return 0
            bitmaps[image_id] = loaded
            return 1
        if name in ('GLOAD', 'GSAVE'):
            from .graphics_file import load_slot, save_bitmap

            slot = integer(evaluate(nodes[1], vm))
            if not 0 <= slot <= 0x7FFFFFFF:
                return 0
            if name == 'GSAVE':
                return save_bitmap(vm, slot, bitmaps.get(image_id))
            loaded = load_slot(vm, slot)
            if loaded is None:
                return 0
            bitmaps[image_id] = loaded
            return 1
    elif name == 'CBGSETBUTTONSPRITE':
        _check_drawing_interface(vm, name)
        button = integer(evaluate(nodes[0], vm))
        if not 0 <= button <= 0xFFFFFF:
            return 0
        # The sprite lookups do not gate any remaining operand, including
        # when either sprite is absent.
        normal = evaluate(nodes[1], vm)
        selected = evaluate(nodes[2], vm)
        x, y = read_graphics_position(vm, name, nodes, 3)
        depth = _read_coordinate(vm, name, nodes, 5, nonzero=True)
        tip = evaluate(nodes[6], vm) if len(nodes) == 7 else ''
        if graphical:
            from .graphics_scene import add_layer
            from .resources1824 import _lookup
            return add_layer(vm, x=x, y=y, depth=depth, button=button, normal=_lookup(vm, normal),
                             selected=_lookup(vm, selected), tooltip=tip)
        # Native always accepts the layer, even when both sprite lookups miss.
        # The resulting layer is used by the GUI for painting and hit testing.
        return 1
    elif name == 'SETANIMETIMER':
        # SetAnimeTimerMethod reads the operand before checking the range
        # and calling the GUI's redraw timer.
        interval = integer(evaluate(nodes[0], vm))
        if not -(1 << 31) <= interval <= (1 << 15) - 1:
            raise EraError(
                f'{name}関数:第1引数に不適切な値({interval})が指定されました',
                code='E_ARGUMENT',
            )
        if graphical:
            from .graphics_scene import scene
            scene(vm).timer_ms = max(10, interval) if interval > 0 else 0
        # The Native timer only refreshes the window during an untimed input wait.
        return 1
    raise Unsupported(f'{name} requires the Emuera graphics host')


def execute(vm, spec, arg):
    name = spec['name']
    if name == 'PRINT_SPACE':
        if vm.console.skip_print:
            return True
        args = vm.args(arg)
        if len(args) != 1:
            raise EraError('PRINT_SPACE requires one integer', code='E_ARGUMENT')
        n = integer(args[0])
        if n < 0:
            raise EraError(
                'PRINT_SPACEの第1引数に負の値(' + str(n) + ')が指定されました',
                code='E_ARGUMENT',
            )
        if n > 0x7FFFFFFF:
            raise EraError(
                'PRINT_SPACE argument outside Int32 range', code='E_ARGUMENT',
                diagnostic_message=f'PRINT_SPACEの第1引数の値({n})が大きすぎます',
            )
        if n > 50000000:
            raise EraError('PRINT_SPACE cell budget', code='E_LIMIT')
        con = vm.console
        # One em (100 units) is two legacy cells. Fractional spaces are carried
        # along a logical row; no font-size-dependent pixels are fabricated.
        prior = getattr(con, 'shape_remainder', (None, 0))
        remainder = prior[1] if prior[0] == con.line_count else 0
        cells, remainder = divmod(n + remainder, 50)
        con.shape_remainder = (con.line_count, remainder)
        con.warning(
            'print-space-cells',
            'PRINT_SPACE is quantized to logical cells (100 units = 2 cells); pixel positioning is not reproduced.',
        )
        con.display_elements.append(
            {
                'kind': 'space',
                'param': [n],
                'line': con.line_count,
                'cell_projection': cells,
                'pixel_rendered': False,
            }
        )
        tag = shape_tag(vm, 'space', [n])
        write_display_element(con, ' ' * cells, tag)
        return True
    if name == 'CLEARTEXTBOX':
        if arg.strip():
            raise EraError('CLEARTEXTBOX takes no arguments', code='E_ARGUMENT')
        vm.console.input_buffer = ''
        if hasattr(vm, 'host_adapter'):
            vm.host_adapter.clear_input()
            if getattr(vm, 'graphics_enabled', False):
                return True
        elif os.name == 'nt' and vm.console.is_terminal():
            host(vm).clear_input()
        elif vm.console.is_terminal():
            import termios, sys

            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
        vm.console.warning(
            'clear-textbox-terminal',
            'CLEARTEXTBOX clears pending terminal input; there is no retained GUI edit box.',
        )
        return True
    return False


def source_unimplemented(vm, spec, arg):
    raise EraError(
        spec['name']
        + ' is NotImplCodeEE in the supplied src1824; no fake success implementation',
        code='E_SOURCE_UNIMPLEMENTED',
    )
