"""ENCODETOUNI statement: FORM input and staged UTF-16 conversion before RESULT writes."""

from .errors import EraError


def execute(vm, spec, arg):
    target = vm.format(arg)
    from .compat1824 import units, scalar_from_units

    code_units = units(target)
    count = len(code_units)
    result = vm.data.variables['RESULT']
    if count + 1 > result.dims[0]:
        raise EraError(
            f'ENCODETOUNIの引数が長すぎます（現在{count}文字。最大{result.dims[0] - 1}文字まで）',
            code='E_INDEX',
        )
    # ScriptProc calls ConvertToUtf32 at every UTF-16 index before writing
    # RESULT. A low surrogate is invalid even after a valid leading pair.
    codes = []
    for i, unit in enumerate(code_units):
        if 0xDC00 <= unit <= 0xDFFF:
            raise EraError(
                f'System.ArgumentException:インデックス: {i} で、上位サロゲートに先導されない'
                '下位サロゲート文字が見つかりました。入力がこのエンコードにないか、'
                '有効な Unicode (UTF-16) 文字が含まれていません。\nパラメーター名:s',
                code='E_ARGUMENT',
            )
        codes.append(scalar_from_units(code_units, i))
    for i, v in enumerate([count] + codes):
        result.set((i,), v)
    return True
