"""Declarative display-command diagnostics without expression execution.

The JSON key argument_check_r13 is a historical data contract, not a module
version. StaticContext owns type inference/reduction and diagnostic collection.
Inner expression diagnostics precede outer command type diagnostics. Successful
lazy checks are cached per function/command/source text; values are never cached.
"""

from collections import Counter

from .errors import EraError
from .expr import INT, STR, parse
from .text import split_args
from .internal_state import successful_validation_cache


def check(context, op, arg, spec):
    """Validate builder arguments and append their existing reduction plans.

    Returns the historical builder label or None for unowned contracts. Emits
    warnings through context; raises EraError with the existing text and code.
    Plans are appended incrementally, including before a later argument fails.
    No script values, references or RNG are read/evaluated by this adapter.
    """
    if op == 'INPUTMOUSEKEY':
        return inputmousekey_arguments(context, arg)
    if op in ('SAVENOS', 'PRINTCPERLINE'):
        return integer_destination(context, op, arg)
    if op == 'ARRAYCOPY':
        return array_copy_arguments(context, arg)
    if op == 'SAVECHARA':
        return save_character_arguments(context, arg)
    contract = spec.get('argument_check_r13')
    if not contract:
        return None
    parts = split_args(arg) if arg.strip() else []
    minimum, maximum = contract['minimum'], contract['maximum']
    extra_policy = contract.get('extra')
    if len(parts) < minimum:
        if not parts and contract.get('omitted_zero'):
            if contract.get('omitted_warning'):
                context.warning(
                    1,
                    op + '命令:省略できない引数が省略されています。Emueraは0を補います',
                    'omitted_zero',
                )
            return 'r13_nullable_integer_builder'
        raise EraError(op + '命令:引数が足りません', code='E_ARGUMENT')
    if len(parts) > maximum:
        if extra_policy == 'void_warn_ignore':
            context.warning(1, op + '命令:引数は不要です', 'unneeded_arguments')
            return 'r13_void_builder'
        if extra_policy != 'warn_ignore':
            raise EraError(op + '命令:引数が多すぎます', code='E_ARGUMENT')
        context.warning(1, op + '命令:引数が多すぎます', 'excess_arguments')

    for index, text in enumerate(parts):
        if not text:
            raise EraError(
                op + '命令:省略できない引数が省略されています', code='E_ARGUMENT'
            )
        expanded = context.vm.program.expand(text)
        node = parse(expanded)
        actual_type = context.infer(node)
        expected_type = (
            contract['types'][index] if index < len(contract['types']) else None
        )
        if (
            expected_type is not None
            and actual_type is not None
            and actual_type != expected_type
        ):
            raise EraError(
                op + '命令:第' + str(index + 1) + '引数の型が正しくありません',
                code='E_TYPE',
            )
        context.plans.append((expanded, context.reduce(node)))
    return 'r13_known_argument_builder'


def inputmousekey_arguments(context, arg):
    """Match GetNormalArgumentBuilder("I", 0) without evaluating values."""
    parts = split_args(arg) if arg.strip() else []
    if len(parts) > 1:
        context.warning(1, '引数が多すぎます', 'excess_arguments')
        parts = parts[:1]
    if not parts:
        return 'v24_inputmousekey_arguments_checked'
    if not parts[0]:
        raise EraError('INPUTMOUSEKEY命令:第1引数を認識できません', code='E_ARGUMENT')
    context.expression(parts[0], expected=INT)
    return 'v24_inputmousekey_arguments_checked'


def lazy(vm, op, arg, spec):
    """Check once at runtime, after skip policy, caching only successful checks.

    The old _r13_command_argument_cache attribute remains stable for existing
    integrations. Failures are not cached; the next call repeats diagnostics.
    """
    if op in ('DOTRAIN', 'CALLTRAIN', 'AWAIT') and vm.frames:
        from .load_arguments import StaticContext
        from .load_builders import dispatch

        context = StaticContext(vm, vm.frames[-1].function)
        context.runtime = True
        dispatch(context, op, arg, spec)
        return
    if op in ('SAVENOS', 'PRINTCPERLINE'):
        if not vm.frames:
            return
        from .load_arguments import StaticContext

        context = StaticContext(vm, vm.frames[-1].function)
        context.runtime = True
        integer_destination(context, op, arg)
        return
    if op in ('REF', 'REFBYNAME'):
        from .errors import EraError

        raise EraError(op + '命令:書式が間違っています', code='E_ARGUMENT')
    if op == 'SAVECHARA' or spec.get('load_argument_contract', {}).get('handler') == 'character_terms':
        # Keep static parsing separate from the SP gate/value evaluation. This
        # adapter belongs to VM dispatch; commands.execute_command remains its
        # historical direct API without a synthetic caller frame.
        if not vm.frames:
            return
        key = (vm.frames[-1].function.uid, op, arg)
        cache = successful_validation_cache(vm, '_r33_character_argument_cache')
        if key not in cache:
            from .load_arguments import StaticContext
            from .load_builders import character_terms

            context = StaticContext(vm, vm.frames[-1].function)
            context.runtime = True
            if op == 'SAVECHARA':
                save_character_arguments(context, arg)
            else:
                character_terms(context, op, arg)
            cache.add(key)
        return
    if not spec.get('argument_check_r13') and op != 'ARRAYCOPY':
        return
    if vm.console.skip_print and (spec.get('skip_before_eval') or op == 'HTML_PRINT'):
        return
    key = (vm.frames[-1].function.uid, op, arg)
    cache = successful_validation_cache(vm, '_r13_command_argument_cache')
    if key in cache:
        return
    from .load_arguments import StaticContext

    context = StaticContext(vm, vm.frames[-1].function)
    context.runtime = True
    check(context, op, arg, spec)
    cache.add(key)


def save_character_arguments(context, arg):
    """Match SP_SAVECHARA's constant checks before any term is evaluated."""
    from .character_data import save_terms

    parts = save_terms(arg)
    if len(parts) < 3:
        raise EraError('SAVECHARA命令:引数が足りません', code='E_ARGUMENT')
    expanded = [context.vm.program.expand(part) for part in parts]
    nodes = [parse(part) if part else ('missing',) for part in expanded]
    for position, node in enumerate(nodes, 1):
        if node[0] == 'missing':
            raise EraError(f'SAVECHARA命令:第{position}引数を認識できません', code='E_ARGUMENT')
        if context.infer(node) not in (None, STR if position <= 2 else INT):
            raise EraError(f'SAVECHARA命令:第{position}引数の型が正しくありません', code='E_TYPE')
    reduced = [(text, context.reduce(node)) for text, node in zip(expanded, nodes)]
    context.plans.extend(reduced)
    constants = [node[1] for _, node in reduced[2:] if node[0] == 'lit' and type(node[1]) is int]
    counts = Counter(constants)
    for index in constants:
        if index < 0:
            raise EraError('SAVECHARA命令:キャラ登録番号は正の値でなければなりません', code='E_INDEX')
        if index > 0x7fffffff:
            raise EraError('SAVECHARA命令:キャラ登録番号が32bit符号付整数の上限を超えています', code='E_INDEX')
        if counts[index] > 1:
            context.warning(1, f'SAVECHARA命令:キャラ登録番号{index}を二度以上保存しようとしています',
                            'E_ARGUMENT')
            raise EraError('命令の引数解析中に特定できないエラーが発生', code='E_ARGUMENT')
    return 'v24_savechara_arguments_checked'


def array_copy_arguments(context, arg):
    """SP_COPY_ARRAY validates two names and restructures every supplied term."""
    parts = split_args(arg) if arg.strip() else []
    expanded = [context.vm.program.expand(p) for p in parts]
    nodes = [parse(p) if p else ('missing',) for p in expanded]
    actuals = [context.infer(node) for node in nodes]
    if len(nodes) < 2:
        raise EraError('ARRAYCOPY命令:引数が足りません', code='E_ARGUMENT')
    if len(nodes) > 2:
        context.warning(1, 'ARRAYCOPY命令:引数が多すぎます', 'excess_arguments')
    for index, (node, actual) in enumerate(zip(nodes[:2], actuals[:2]), 1):
        if node[0] == 'missing':
            raise EraError(f'ARRAYCOPY命令:第{index}引数を認識できません', code='E_ARGUMENT')
        if actual not in (None, 'string'):
            raise EraError(f'ARRAYCOPY命令:第{index}引数の型が正しくありません', code='E_TYPE')
    context.plans.extend((text, context.reduce(node)) for text, node in zip(expanded, nodes) if text)
    return 'v24_sp_copy_array'


def integer_destination(context, op, arg):
    """SP_GETINT: parse/type, restructure *all* terms, then mutable destination.

    In particular constant 1/0 fails before the non-variable diagnostic, whereas
    a postfix or RAND term is never evaluated merely to discover its shape.
    Excess terms are restructured but their runtime values are discarded.
    """
    parts = split_args(arg) if arg.strip() else []
    if not parts:
        return 'v24_sp_getint_default_result'
    nodes = [parse(context.vm.program.expand(p)) if p else ('missing',) for p in parts]
    actuals = [context.infer(node) for node in nodes]
    if len(nodes) > 1:
        context.warning(1, op + '命令:引数が多すぎます', 'E_ARGUMENT')
    if nodes[0][0] == 'missing':
        raise EraError(op + '命令:第1引数を認識できません', code='E_ARGUMENT')
    if actuals[0] not in (None, 'Int64'):
        raise EraError(op + '命令:第1引数の型が正しくありません', code='E_TYPE')
    reduced = [context.reduce(node) for node in nodes]
    first = reduced[0]
    if first[0] != 'var':
        raise EraError(
            op + '命令:第1引数に変数以外を指定することはできません', code='E_ARGUMENT'
        )
    descriptor = context.descriptor(first[1])
    if descriptor is not None and descriptor.readonly:
        raise EraError(
            op + '命令:第1引数に変更できない変数を指定することはできません',
            code='E_ARGUMENT',
        )
    context.plans.extend(
        (context.vm.program.expand(p), n) for p, n in zip(parts, reduced)
    )
    return 'v24_sp_getint_destination'
