"""Retained non-text display elements; terminal is NOT a bitmap backend.

Shapes/images are validated and retained with geometry, resource provenance and
reference log tags. Cell reservations are explicitly approximate. Tooltip
configuration is retained; there is no pointer/hover surface on CLI.
"""

from .errors import EraError
from .expr import integer
from .html1824 import shape_tag, write_display_element
from .resources1824 import image_resource
from .text import split_args


def execute(vm, spec, arg):
    n = spec['name']
    con = vm.console
    if n.startswith('PRINT_') and con.skip_print:
        return True
    if n == 'PRINT_RECT':
        vals = []
        parts = split_args(arg) if arg.strip() else []
        for index, part in enumerate(parts, 1):
            value = vm.eval(part) if part else None
            value = integer(value)
            if value < 0:
                raise EraError(
                    f'PRINT_RECTの第{index}引数に負の値({value})が指定されました',
                    code='E_ARGUMENT',
                )
            if value > 0x7FFFFFFF:
                raise EraError(
                    f'PRINT_RECTの第{index}引数の値({value})が大きすぎます',
                    code='E_ARGUMENT',
                )
            vals.append(value)
        valid = (len(vals) == 1 and vals[0] > 0) or (
            len(vals) == 4 and vals[0] >= 0 and vals[2] > 0 and vals[3] > 0
        )
        tag = shape_tag(vm, 'rect', vals)
        extent = (
            vals[0] if len(vals) == 1 else vals[0] + vals[2] if len(vals) == 4 else 0
        )
        element = dict(
            kind='rect',
            param=vals,
            valid_geometry=valid,
            line=con.line_count,
            unit='font-em/100',
            color=vm.ui['color'],
            background=vm.ui['bgcolor'],
            pixel_rendered=False,
        )
        con.display_elements.append(element)
        con.warning(
            'graphics-backend',
            'Rectangle/image model is retained; terminal bitmap drawing is unsupported.',
        )
        text = ' ' * min(10000, max(0, extent) // 50) if valid else tag
        write_display_element(con, text, tag)
        return True
    a = vm.args(arg)
    if n.startswith('TOOLTIP_'):
        expected = 2 if n == 'TOOLTIP_SETCOLOR' else 1
        if len(a) != expected:
            raise EraError(
                '引数が設定されていません' if len(a) < expected else '引数が多すぎます',
                code='E_ARGUMENT',
            )
        vals = [integer(v) for v in a]
        tip = vm.ui.setdefault('tooltip', {})
        if n == 'TOOLTIP_SETCOLOR':
            for i, v in enumerate(vals):
                if not 0 <= v <= 0xFFFFFF:
                    raise EraError(
                        ('第１' if i == 0 else '第２')
                        + '引数が色を表す整数の範囲外です',
                        code='E_ARGUMENT',
                    )
            tip['foreground'], tip['background'] = vals
        else:
            v = vals[0]
            if not 0 <= v <= 0x7FFFFFFF:
                raise EraError('引数の値が適切な範囲外です', code='E_ARGUMENT')
            tip['delay' if n.endswith('DELAY') else 'duration'] = (
                v if n.endswith('DELAY') else min(v, 32767)
            )
        if not getattr(con, 'gui_html', False):
            con.warning(
                'tooltip-backend',
                'Tooltip settings are retained; terminal hover popup is unsupported.',
            )
        return True
    if n == 'PRINT_IMG':
        if len(a) != 1 or not isinstance(a[0], str):
            raise EraError('PRINT_IMG requires one string expression', code='E_TYPE')
        name = a[0]
        res = image_resource(vm, name)
        if getattr(con, 'gui_html', False):
            from .v2_elements import DisplayTag
            tag = DisplayTag("img", {"src": name})
        else:
            tag = "<img src='" + name + "'>"
        con.display_elements.append(
            dict(
                kind='image',
                resource_name=name,
                resource=res,
                line=con.line_count,
                pixel_rendered=False,
            )
        )
        con.warning(
            'graphics-backend',
            'Rectangle/image model is retained; terminal bitmap drawing is unsupported.',
        )
        # Missing resource is the reference's visible error element. A valid
        # bitmap reserves cells only; no invented ASCII image or fake pixels.
        text = ' ' * min(10000, max(0, res['crop'][2]) // 8) if res else tag
        write_display_element(con, text, tag)
        return True
    return False
