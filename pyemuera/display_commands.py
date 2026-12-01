"""Display state transitions, separate from PRINT and terminal projection.

The declarative display family selects this closed handler. Background is a
console-wide state; foreground and font style belong to individual text runs.
"""

from .argument_counts import expect
from .errors import EraError
from .expr import integer
from .text import split_args


def _set_color(vm, op, value):
    if 'BG' in op:
        vm.console.set_background(value)
    else:
        vm.ui['color'] = value


def execute(vm, spec, arg):
    op = spec['name']
    console = vm.console
    if op == 'FORCEKANA':
        # ExpressionMediator.ForceKana changes text conversion only.
        value = integer(vm.eval(arg))
        if not 0 <= value <= 3:
            raise EraError('命令FORCEKANAの引数が指定可能な範囲(0～3)を超えています', code='E_ARGUMENT')
        vm.ui['kana'] = value
        return True
    console.warning(
        'style',
        'Text layout uses a logical cell grid; fonts and pixel positioning are not reproduced.',
    )
    if op in {'SETCOLOR', 'SETBGCOLOR'}:
        packed_constants = False
        parts = split_args(arg) if op == 'SETBGCOLOR' else ()
        if len(parts) == 3 and all(parts):
            from .expression_arguments import restructure_runtime

            nodes = restructure_runtime(vm, [vm.expression_node(part) for part in parts], op)
            packed_constants = all(node[0] == 'lit' for node in nodes)
            a = [vm.eval_node(node) for node in nodes]
        else:
            a = vm.args(arg)
        expect(a, 1, 3, op)
        if len(a) == 2:
            raise EraError(
                op
                + '命令:'
                + op
                + 'の引数の数が不正です('
                + op
                + 'の引数は1個もしくは3個です)',
                code='E_ARGUMENT',
            )
        for x in a:
            integer(x)
        if len(a) == 3 and not packed_constants:
            # Process.ScriptProc reports SETCOLOR for both runtime RGB commands.
            if any(x < 0 for x in a):
                raise EraError('SETCOLORの引数に0未満の値が指定されました', code='E_ARGUMENT')
            if any(x > 255 for x in a):
                raise EraError('SETCOLORの引数に255を超える値が指定されました', code='E_ARGUMENT')
        color = a[0] if len(a) == 1 else (a[0] << 16) + (a[1] << 8) + a[2]
        _set_color(vm, op, color & 0xFFFFFF)
    elif op in {'SETCOLORBYNAME', 'SETBGCOLORBYNAME'}:
        from .display_contracts import color_name

        value = color_name(vm, op, arg)
        _set_color(vm, op, value)
    elif op in {'RESETCOLOR', 'RESETBGCOLOR'}:
        _set_color(vm, op, vm.default_background if 'BG' in op else vm.default_color)
    elif op in {'FONTNAME', 'SETFONT'}:
        value = vm.eval(arg) if arg else None
        if arg and not isinstance(value, str):
            raise EraError('SETFONT needs a string', code='E_TYPE')
        if not arg or (op == 'SETFONT' and value == ''):
            value = vm.data.config.get('フォント名', 'ＭＳ ゴシック')
        vm.ui['font'] = value
    elif op == 'FONTSTYLE':
        # Process.ScriptProc.cs maps only the four low bits to FontStyle.
        vm.ui['style'] = integer(vm.eval(arg)) & 0xF if arg.strip() else 0
    elif op == 'FONTBOLD':
        vm.ui['style'] |= 1
    elif op == 'FONTITALIC':
        vm.ui['style'] |= 2
    elif op == 'FONTREGULAR':
        vm.ui['style'] = 0
    elif op == 'ALIGNMENT':
        value = arg.strip().upper()
        if not value:
            raise EraError('ALIGNMENT命令:引数が設定されていません', code='E_ARGUMENT')
        if value not in {'LEFT', 'CENTER', 'RIGHT'}:
            raise EraError(
                'ALIGNMENTのキーワード"' + value + '"は未定義です', code='E_ARGUMENT'
            )
        vm.ui['alignment'] = value
    elif op == 'REDRAW':
        vm.ui['redraw'] = integer(vm.eval(arg)) if arg.strip() else 0
        console.set_redraw(vm.ui['redraw'])
    return True
