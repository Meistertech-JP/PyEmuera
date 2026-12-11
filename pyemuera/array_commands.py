"""Array command family, isolated from console/save dispatch.

Source-reviewed fixes: CVARSET name indices, full VARSIZE dimension output,
SPLIT destination-token semantics/truncation, and reversed VARSET ranges.
"""

from .errors import EraError, Unsupported, VarSizeMacroReadError
from .expr import IDENT, integer, parse
from .text import split_args


def check_varsize_macro(program, arg):
    """Apply the Native identifier reader used by the VARSIZE command."""
    if not program.macros or (token := IDENT.match(arg.lstrip())) is None:
        return
    name = token[0].upper()
    replacement = program.macros.get(name)
    if replacement is None:
        return
    # ReadSingleIdentifierWord in v24 has the IDWord test reversed.
    if IDENT.fullmatch(replacement):
        raise EraError(
            f'マクロ{name}はこの文脈では使用できません(1単語に置き換えるマクロのみが使用できます)',
            code='E_MACRO',
        )
    raise VarSizeMacroReadError(name)


def _bulk_modules():
    """Bind bulk helpers at command time, after argument validation.

    Keep the two imports together and in source order. A direct-API caller can
    replace sys.modules or inject an import failure between calls; eager global
    binding would change that behavior and the failure precedence.
    """
    import itertools
    import math

    return itertools, math


def expect(args, lo, hi, name):
    if not lo <= len(args) <= hi:
        raise EraError(name + ' argument count', code='E_ARGUMENT')


def _check_swap_types(left, right):
    if left is not None and right is not None and left != right:
        raise EraError(
            'SWAP type mismatch', code='E_TYPE',
            diagnostic_message='SWAP命令:引数の型が異なります',
        )


def _int32(value):
    return ((integer(value) + (1 << 31)) & 0xffffffff) - (1 << 31)


def _range(vm, ref, parts, startpos):
    # The shipped v24 VARSET evaluates end before start, then swaps reversed
    # bounds (DoInstruction IL_0069..006d).
    end = (
        integer(vm.eval(parts[startpos + 1]))
        if len(parts) > startpos + 1 and parts[startpos + 1]
        else ref.size()
    )
    start = (
        integer(vm.eval(parts[startpos]))
        if len(parts) > startpos and parts[startpos]
        else 0
    )
    if start > end:
        start, end = end, start
    if not 0 <= start <= end <= ref.size():
        raise EraError('Array range outside bounds', code='E_INDEX')
    return start, end


def _set_variable(vm, arg):
    """Resolve destination, range (end first), then value before writing.

    Validation order and partial writes are part of the command contract.
    """
    op = 'VARSET'
    p = split_args(arg)
    expect(p, 1, 4, op)
    from .array_diagnostics import MissingElementIndices

    try:
        ref = vm.ref(p[0])
    except MissingElementIndices:
        destination = vm.expression_node(p[0])
        if destination[2]:
            raise
        if len(p) > 2:
            raise EraError(
                f'対象となる変数{destination[1]}の要素を省略する場合には第3引数以降を設定できません',
                code='E_ARGUMENT',
            ) from None
        ref = vm.ref_node(destination, allow_whole_array=True)
    var = ref.variable
    if var.readonly:
        raise EraError('VARSET read-only variable', code='E_READONLY')
    selected_range = _range(vm, ref, p, 2) if len(var.dims) == 1 else None
    value = vm.eval(p[1]) if len(p) > 1 and p[1] else '' if var.string else 0
    if isinstance(value, str) != var.string:
        raise EraError('VARSET value type mismatch', code='E_TYPE')
    if var.character:
        if len(var.dims) > 1 and len(p) > 2:
            raise Unsupported('VARSET range on multidimensional character arrays')
        if not var.dims:
            ref.set(value)
        else:
            start, end = selected_range if len(var.dims) == 1 else (0, 0)
            if len(var.dims) == 1:
                for i in range(start, end):
                    var.set((ref.key[0], i), value)
            else:
                itertools, math = _bulk_modules()

                if math.prod(var.dims) > 1_000_000:
                    raise EraError('Bulk assignment budget exceeded', code='E_LIMIT')
                for key in itertools.product(*(range(n) for n in var.dims)):
                    var.set((ref.key[0],) + key, value)
    elif len(var.dims) == 1:
        start, end = selected_range
        if start == 0 and end == var.dims[0] and value == var.default:
            var.values.clear()
        else:
            for i in range(start, end):
                var.set((i,), value)
    elif value == var.default:
        var.values.clear()
    else:
        itertools, math = _bulk_modules()

        if math.prod(var.dims) > 1_000_000:
            raise EraError('Bulk assignment budget exceeded', code='E_LIMIT')
        for key in itertools.product(*(range(n) for n in var.dims)):
            var.set(key, value)
    return True


def _set_character_range(vm, arg):
    """Resolve descriptor, index, character range, then value before writes.

    Validation order and partial writes are part of the command contract.
    """
    op = 'CVARSET'
    p = split_args(arg)
    expect(p, 1, 5, op)
    descriptor = vm.ref_node(
        parse(vm.program.expand(p[0])), allow_character_descriptor=True, allow_whole_array=True
    )
    var = descriptor.variable
    if not var.character or len(var.dims) > 1:
        raise Unsupported(
            'CVARSET supports character scalar/1D arrays as in the source setter'
        )
    if var.readonly:
        raise EraError('CVARSET read-only variable', code='E_READONLY')
    key = vm.eval_get_value(p[1]) if len(p) > 1 else 0
    char_count = vm.data.character_count
    start = 0
    if len(p) > 3 and p[3]:
        start = _int32(vm.eval(p[3]))
        if not 0 <= start < char_count:
            raise EraError(
                f'命令CVARSETの第４引数({start})がキャラクタの範囲外です', code='E_INDEX'
            )
    end = _int32(vm.eval(p[4])) if len(p) > 4 and p[4] else char_count
    if not 0 <= end <= char_count:
        raise EraError(
            f'命令CVARSETの第５引数({end})がキャラクタの範囲外です', code='E_INDEX'
        )
    if start > end:
        start, end = end, start
    index = (
        vm.data.index_of(var.name, key)
        if isinstance(key, str) and var.dims
        else integer(key) if not isinstance(key, str) else 0
    )
    value = vm.eval(p[2]) if len(p) > 2 and p[2] else '' if var.string else 0
    if isinstance(value, str) != var.string:
        raise EraError('CVARSET value type mismatch', code='E_TYPE')
    if var.dims and vm.data.character_count:
        var.validate((0, index))
    for i in range(start, end):
        var.set((i, index) if var.dims else (i,), value)
    return True


def _split_into_array(vm, arg):
    """Evaluate strings before destination; write count before pieces.

    Validation order and partial writes are part of the command contract.
    """
    op = 'SPLIT'
    p = split_args(arg)
    expect(p, 3, 4, op)
    value, delim = vm.eval(p[0]), vm.eval(p[1])
    node = parse(vm.program.expand(p[2]))
    if not isinstance(value, str) or not isinstance(delim, str) or node[0] != 'var':
        raise EraError(
            'SPLIT expects string, string, writable string array', code='E_TYPE'
        )
    var = vm.lookup(node[1])
    if not var.string or var.readonly or not var.dims:
        raise EraError('SPLIT destination must be writable string array', code='E_TYPE')
    count = vm.ref(p[3]) if len(p) > 3 else vm.ref('RESULT')
    if count.variable.string or count.variable.readonly:
        raise EraError('SPLIT count must be writable integer', code='E_TYPE')
    # String.Split(string[] { "" }, None) does not split into characters.
    pieces = value.split(delim) if delim else [value]
    keep = pieces[: var.dims[0]]
    # Source uses zero base indices independent of the destination syntax.
    prefix = (0,) * (len(var.dims) + (1 if var.character else 0) - 1)
    keys = [prefix + (i,) for i in range(len(keep))]
    for key in keys:
        var.validate(key)
    if var.character and vm.data.character_count == 0:
        raise EraError(
            'SPLIT character destination has no character', code='E_CHARACTER'
        )
    count.set(len(pieces))
    for key, value in zip(keys, keep):
        var.set(key, value)
    return True


def execute(vm, spec, arg, *, direct=False):
    op = spec['name']
    if op == 'VARSET':
        return _set_variable(vm, arg)
    if op == 'CVARSET':
        return _set_character_range(vm, arg)
    if op == 'SWAP':
        from .load_arguments import variable_descriptor

        parts = split_args(arg)
        expect(parts, 2, 2, op)
        left, right = map(vm.expression_node, parts)
        # Native rejects different variable types while building the argument,
        # before either subscript can call a function or change live state.
        if left[0] == right[0] == 'var':
            function = vm.frames[-1].function if vm.frames else None
            a_type = variable_descriptor(vm, function, left[1])
            b_type = variable_descriptor(vm, function, right[1])
            _check_swap_types(getattr(a_type, 'string', None), getattr(b_type, 'string', None))
        a, b = vm.ref_node(left), vm.ref_node(right)
        av, bv = a.get(), b.get()
        _check_swap_types(a.variable.string, b.variable.string)
        if a.variable.readonly or b.variable.readonly:
            raise EraError('SWAP read-only', code='E_READONLY')
        a.set(bv)
        b.set(av)
        return True
    if op == 'VARSIZE':
        if not direct:
            check_varsize_macro(vm.program, arg)
        p = split_args(arg)
        expect(p, 1, 1, op)
        name = p[0].strip()
        name = vm.eval(name) if name.startswith('"') else name
        not_array = 'VARSIZE命令:第１引数に配列でない変数を指定することはできません'
        # SP_VARSIZE rejects the RAND pseudo-variable even though v24 gives
        # its token an array flag. This does not fetch a random value.
        if not direct and name.upper() == 'RAND':
            raise EraError(not_array, code='E_ARGUMENT')
        var = vm.lookup(name)
        if not direct and not var.dims:
            raise EraError(not_array, code='E_ARGUMENT')
        for i, length in enumerate(var.dims or (1,)):
            vm.set('RESULT:' + str(i), length)
        return True
    if op == 'ARRAYCOPY':
        # Only the two variable-name expressions belong to SpCopyArrayArgument.
        fields = split_args(arg)
        if len(fields) > 2:
            arg = ','.join(fields[:2])
        a = vm.args(arg)
        expect(a, 2, 2, op)
        if not all(isinstance(x, str) for x in a):
            raise EraError('ARRAYCOPY uses quoted variable names', code='E_TYPE')
        src, dst = [vm.lookup(x) for x in a]
        if src.character or dst.character:
            raise Unsupported('ARRAYCOPY character arrays')
        if src.string != dst.string or len(src.dims) != len(dst.dims):
            raise EraError('ARRAYCOPY rank/type mismatch', code='E_TYPE')
        if dst.readonly:
            raise EraError('ARRAYCOPY read-only destination', code='E_READONLY')
        # Only the intersection is overwritten; destination tail is preserved.
        # Bind product before accessing dims; a direct API can mutate the
        # module during dimension access. Keep import errors command-local.
        from itertools import product
        import math

        dims = tuple(min(x, y) for x, y in zip(src.dims, dst.dims))
        if math.prod(dims) > 1_000_000:
            raise EraError('ARRAYCOPY bulk limit', code='E_LIMIT')
        copied = [(key, src.get(key)) for key in product(*(range(n) for n in dims))]
        for key, value in copied:
            dst.set(key, value)
        return True
    if op in {'ARRAYSORT', 'ARRAYSHIFT', 'ARRAYREMOVE'}:
        p = split_args(arg)
        expect(p, 1 if op == 'ARRAYSORT' else 3, 4 if op != 'ARRAYSHIFT' else 5, op)
        try:
            ref = vm.ref(p[0])
        except EraError as exc:
            if op != 'ARRAYSORT' or exc.code != 'E_REFERENCE':
                raise
            destination = vm.expression_node(p[0])
            if destination[0] != 'var':
                raise EraError('ARRAYSORT命令:第１引数に変数以外を指定することはできません', code='E_REFERENCE') from exc
            if destination[2] or len(vm.lookup(destination[1]).dims) < 2:
                raise
            ref = vm.ref_node(destination, allow_whole_array=True)
        var = ref.variable
        if var.readonly:
            raise EraError('Array is read-only', code='E_READONLY')
        if len(var.dims) != 1 or var.character:
            if op == 'ARRAYSORT' and len(var.dims) != 1:
                raise Unsupported('ARRAYSORT命令:第１引数に１次元配列もしくは配列型キャラクタ変数以外を指定することはできません')
            raise Unsupported(op + ' on multidimensional/character arrays')
        if op == 'ARRAYSORT':
            order = p[1].strip().upper() if len(p) > 1 and p[1] else 'FORWARD'
            if order not in {'FORWARD', 'BACK'}:
                raise EraError('Sort order must be FORWARD or BACK', code='E_ARGUMENT')
            # Process.ScriptProc casts each operand to Int32. Reject a
            # negative start before evaluating the count expression.
            start = _int32(vm.eval(p[2])) if len(p) > 2 and p[2] else 0
            if start < 0:
                raise EraError(f'ARRAYSORTの第３引数が負の値({start})です', code='E_INDEX')
            if len(p) > 3 and p[3]:
                count = _int32(vm.eval(p[3]))
                if count < 0:
                    # v24 interpolates start in the fourth-argument diagnostic.
                    raise EraError(f'ARRAYSORTの第４引数が負の値({start})です', code='E_INDEX')
                if count == 0:
                    return True
            else:
                count = var.dims[0] - start
            if start >= var.dims[0]:
                raise EraError(f'命令ARRAYSORTの第３引数({start})が配列{var.name}の範囲を超えています', code='E_INDEX')
            end = start + count
            if end > var.dims[0]:
                raise EraError('Sort range', code='E_INDEX')
            if var.string:
                # The native command sorts a temporary string[] with the
                # current-culture comparer. BACK reverses comparator arguments,
                # rather than reversing an already sorted result. Stage every
                # comparison before the existing writeback/type checks below.
                from .arraysort1824 import framework_array_sort

                vals = framework_array_sort(
                    [var.get((i,)) for i in range(start, end)],
                    backward=order == 'BACK',
                )
            else:
                vals = sorted(
                    [var.get((i,)) for i in range(start, end)], reverse=order == 'BACK'
                )
        elif op == 'ARRAYSHIFT':
            offset = _int32(vm.eval(p[1]))
            if offset == 0:
                return True
            start = _int32(vm.eval(p[3])) if len(p) > 3 and p[3] else 0
            if start < 0:
                raise EraError(f'ARRAYSHIFTの第４引数が負の値({start})です', code='E_INDEX')
            count = var.dims[0] - start
            if len(p) > 4 and p[4]:
                count = _int32(vm.eval(p[4]))
                if count < 0:
                    raise EraError(f'ARRAYSHIFTの第５引数が負の値({count})です', code='E_INDEX')
                if count == 0:
                    return True
            fill = vm.eval(p[2])
            if start >= var.dims[0]:
                raise EraError(f'命令ARRAYSHIFTの第４引数({start})が配列{var.name}の範囲を超えています', code='E_INDEX')
            count = min(count, var.dims[0] - start)
            end = start + count
            old = [var.get((i,)) for i in range(start, end)]
            vals = [
                old[i - offset] if 0 <= i - offset < count else fill
                for i in range(count)
            ]
        else:
            expect(p, 3, 3, op)
            # Process.ScriptProc evaluates both operands before checking either.
            start = _int32(vm.eval(p[1]))
            count = _int32(vm.eval(p[2]))
            if start < 0:
                raise EraError(f'ARRAYREMOVEの第２引数が負の値({start})です', code='E_INDEX')
            if count < 0:
                # The v24 diagnostic for count prints the start operand.
                raise EraError(f'ARRAYREMOVEの第３引数が負の値({start})です', code='E_INDEX')
            if count == 0:
                return True
            end = var.dims[0]
            if start >= end and not var.string:
                raise EraError(f'命令ARRAYREMOVEの第２引数({start})が配列{var.name}の範囲を超えています', code='E_INDEX')
            if start > end or start + count > 0x7fffffff:
                raise EraError('Remove range', code='E_INDEX')
            count = min(count, end - start)
            vals = [var.get((i,)) for i in range(start + count, end)] + [
                var.default
            ] * count
        if any(isinstance(x, str) != var.string for x in vals):
            raise EraError('Array value type mismatch', code='E_TYPE')
        for i, v in enumerate(vals, start):
            var.set((i,), v)
        return True
    if op == 'SPLIT':
        return _split_into_array(vm, arg)
    return False
