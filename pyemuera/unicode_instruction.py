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
    codes = [scalar_from_units(code_units, index) for index in range(count)]
    for i, v in enumerate([count] + codes):
        result.set((i,), v)
    return True
