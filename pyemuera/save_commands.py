"""Script save commands, separate from codecs and interactive save menus.

The store owns serialization and original-file protection. These adapters own
RESULT/RESULTS and the LOADDATAEND control transfer, not the save format.
"""

from .errors import EraError, Unsupported, FlowSignal
from .expr import integer
from .text import split_args


def _expect(values, minimum, maximum, name):
    if not minimum <= len(values) <= maximum:
        raise EraError(
            f'{name}: expected {minimum}..{maximum} arguments, got {len(values)}',
            code='E_ARGUMENT',
        )


def _global(vm, name, arg):
    """A global load error becomes a warning and RESULT=0, not a transfer."""
    _expect(vm.args(arg), 0, 0, name)
    if name == 'SAVEGLOBAL':
        vm.saves.write('global')
        # Native 1824+v24 SAVEGLOBAL_Instruction only calls SaveGlobal() and
        # leaves RESULT untouched (Instraction.Child.cs). Observed difference
        # GLOBALSAVE205: Native preserved RESULT=703 while public wrote 1.
        return
    try:
        loaded = vm.saves.load('global')
    except EraError as exc:
        vm.console.warning('global-load', str(exc))
        loaded = 0
    vm.set('RESULT', int(loaded))


def _slot(vm, name, arg):
    """CHKDATA only reports; a successful LOADDATA transfers to LOADDATAEND.

    A failed load sets RESULT=0. A successful load raises FlowSignal immediately
    after restoration, leaving RESULT as restored by the store. Store exceptions
    propagate; this differs deliberately from LOADGLOBAL's warning policy.
    """
    if name == 'SAVEDATA':
        parts = split_args(arg) if arg.strip() else []
        if not 1 <= len(parts) <= 2:
            _expect(vm.args(arg), 1, 2, name)
        slot = integer(vm.eval(parts[0]) if parts[0] else None)
        # Process.ScriptProc.cs checks the target before evaluating the caption.
        if slot < 0:
            raise EraError(f'SAVEDATAの引数に負の値({slot})が指定されました', code='E_SAVE')
        if slot > 2147483647:
            raise EraError(f'SAVEDATAの引数({slot})が大きすぎます', code='E_SAVE')
        description = ''
        if len(parts) == 2:
            description = vm.eval(parts[1]) if parts[1] else None
        if not isinstance(description, str):
            raise EraError('Save description must be string', code='E_TYPE')
        if '\n' in description:
            raise EraError('SAVEDATAのセーブテキストに改行文字が与えられました（セーブデータが破損するため改行文字は使えません）', code='E_SAVE')
        # Native SAVEDATA does not overwrite RESULT after argument evaluation.
        # Native VariableEvaluator.SaveTo catches I/O exceptions and returns
        # false; the caller prints an error and continues. Observed difference
        # SAVEIO204_save_directory_collision: Native AFTER=[True, True] while the
        # public build stopped with E_SAVE_IO before the after-marker.
        try:
            vm.saves.write(slot, description)
        except EraError as exc:
            if exc.code == 'E_SAVE_IO':
                vm.console.warning('savedata-io', 'SAVEDATA命令によるセーブ中に予期しないエラーが発生しました')
            else:
                raise
        return
    values = vm.args(arg)
    _expect(values, 1, 1, name)
    slot = integer(values[0])
    if name == 'CHKDATA':
        status, message = vm.saves.check(slot)
        vm.set('RESULT', status)
        vm.set('RESULTS', message)
    elif not vm.saves.load(slot):
        # Native Process.ScriptProc.cs line 786-787: CheckData non-OK throws
        # CodeEE "不正なデータをロードしようとしました" stopping execution.
        raise EraError(
            '不正なデータをロードしようとしました', code='E_SAVE'
        )
    else:
        raise FlowSignal('LOADDATAEND')


def _source_only(vm, name, arg):
    """SAVEVAR/LOADVAR: Native Builder's static checks, then NotImplCodeEE.

    Native SP_SAVEVAR_ArgumentBuilder inspects each variable argument's AST
    before evaluation, and SAVEVAR/LOADVAR DoInstruction immediately throws
    NotImplCodeEE without evaluating any argument (Instraction.Child.cs
    1434-1470). Dynamic filenames, descriptions, and index expressions with
    side effects never run. This adapter mirrors that boundary: static AST
    and variable-attribute checks only, no vm.args() evaluation.
    """
    from .text import split_args

    parts = split_args(arg)
    if name == 'SAVEVAR':
        if len(parts) < 3:
            raise EraError(
                'SAVEVAR命令:引数が足りません',
                code='E_ARGUMENT',
            )
        _expect_string_expression(vm, parts[0], name, 1)
        _expect_string_expression(vm, parts[1], name, 2)
        variables = []
        for index in range(2, len(parts)):
            expr = parts[index]
            if not expr.strip():
                raise EraError(
                    f'SAVEVAR命令:第{index + 1}引数を認識できません', code='E_ARGUMENT'
                )
            try:
                node = vm.expression_node(expr)
            except Exception:
                raise EraError(
                    f'SAVEVAR: 第{index + 1}引数を変数として評価できません',
                    code='E_ARGUMENT',
                )
            if not (isinstance(node, tuple) and len(node) >= 2 and node[0] == 'var'):
                raise EraError(
                    f'SAVEVAR命令:第{index + 1}引数に変数以外を指定することはできません', code='E_ARGUMENT'
                )
            var = _resolve_savevar_variable(vm, node, index + 1)
            variables.append((node[1], var))
        check_duplicate_variables(variables)
    elif name == 'LOADVAR':
        if not arg.strip():
            raise EraError('LOADVAR命令:引数が足りません', code='E_ARGUMENT')
        if len(parts) != 1:
            raise EraError(
                f'LOADVAR: expected 1 argument, got {len(parts)}',
                code='E_ARGUMENT',
            )
        _expect_string_expression(vm, parts[0], name, 1)
    # Native DoInstruction throws NotImplCodeEE here without evaluating
    # any argument. Do not call vm.args(): that would execute dynamic
    # filenames, descriptions, and index expressions as side effects.
    raise EraError(
        name
        + ' is NotImplCodeEE in the supplied src1824; no fake success implementation',
        code='E_SOURCE_UNIMPLEMENTED',
        diagnostic_message='この機能は現バージョンでは使えません',
    )


def check_duplicate_variables(variables, warning=None):
    # SP_SAVEVAR checks all variable attributes before comparing token identity.
    # Native visits pairs by the index of their first operand.
    for index, (name, token) in enumerate(variables):
        if any(other is token for _, other in variables[index + 1:]):
            message = f'変数{name}を二度以上保存しようとしています'
            if warning is not None:
                warning(1, 'SAVEVAR命令:' + message, 'E_ARGUMENT')
            raise EraError('SAVEVAR: ' + message, code='E_ARGUMENT',
                           diagnostic_message='命令の引数解析中に特定できないエラーが発生')


def _require_save_menu_permission(vm):
    """Match the observed Native SAVEGAME/LOADGAME denial in @EVENTTRAIN."""
    if vm.train_phase != 'EVENTTRAIN':
        return
    scope = vm.frames[-1].function.name if vm.frames else ''
    raise EraError(
        f'@{scope}中でSAVEGAME/LOADGAME命令を実行することはできません',
        code='E_FLOW',
    )


def _expect_string_expression(vm, expr, name, position):
    """Reject statically-known non-string arguments without evaluation.

    Native checkArgumentType resolves the operand type at build time. This
    check covers literals and direct variable references. Calls and compound
    expressions cannot be typed without evaluation here; they proceed to
    the unimplemented boundary, preserving the no-side-effect contract.
    """
    if not expr.strip():
        raise EraError(
            f'{name}: 第{position}引数を省略できません', code='E_ARGUMENT'
        )
    node = vm.expression_node(expr)
    if node[0] == 'lit':
        if not isinstance(node[1], str):
            raise EraError(
                f'{name}命令:第{position}引数の型が正しくありません', code='E_TYPE'
            )
    elif node[0] == 'var':
        var = vm.lookup(node[1])
        if not var.string:
            raise EraError(
                f'{name}命令:第{position}引数の型が正しくありません', code='E_TYPE'
            )


def _resolve_savevar_variable(vm, node, arg_number):
    """Resolve a variable for Native SP_SAVEVAR's static attribute checks.

    Returns None for scope-bound REF names, matching Native's IsReference
    rejection boundary. Raises for local variables, character data, and
    const/forbidden variables before any NotImplCodeEE is reached.
    """
    var_name = node[1]
    base = var_name.split('@', 1)[0].upper()
    if base in ('LOCAL', 'LOCALS', 'ARG', 'ARGS'):
        raise EraError(
            f'SAVEVAR命令:ローカル変数{var_name}はセーブできません', code='E_ARGUMENT'
        )
    # A function-scoped REF name is bound as None or a Ref in the live
    # frame. Native rejects IsReference before the unimplemented boundary.
    if vm.frames and var_name.upper() in vm.frames[-1].scope:
        binding = vm.frames[-1].scope[var_name.upper()]
        if binding is None or type(binding).__name__ == 'Ref':
            raise EraError(
                f'参照型変数{var_name}はセーブできません', code='E_ARGUMENT'
            )
    if base == 'CHARANUM':
        raise EraError(
            f'SAVEVAR命令:第{arg_number}引数に変更できない変数を指定することはできません',
            code='E_ARGUMENT',
        )
    var = vm.lookup(var_name)
    # Private/DYNAMIC declarations resolve through active_init or the live
    # frame scope rather than data.variables. Native rejects IsPrivate here.
    if (
        var_name.upper() in vm.active_init
        or (vm.frames and var_name.upper() in vm.frames[-1].scope)
    ):
        raise EraError(
            f'SAVEVAR命令:プライベート変数{var_name}はセーブできません', code='E_ARGUMENT'
        )
    if hasattr(var, 'character') and var.character:
        raise EraError(
            f'SAVEVAR命令:キャラクタ変数{var_name}はセーブできません'
            + '(キャラクタ変数のSAVEにはSAVECHARAを使用します)',
            code='E_ARGUMENT',
        )
    if hasattr(var, 'readonly') and var.readonly:
        # VariableTerm.Restructure folds constant subscripts before
        # getChangeableVariable distinguishes literals from immutable variables.
        from .load_arguments import StaticContext

        if vm.frames and StaticContext(vm, vm.frames[-1].function).reduce(node)[0] == 'lit':
            reason = '変数以外を指定することはできません'
        else:
            reason = '変更できない変数を指定することはできません'
        raise EraError(f'SAVEVAR命令:第{arg_number}引数に{reason}', code='E_ARGUMENT')
    if hasattr(var, 'forbidden') and var.forbidden:
        raise EraError('値を変更できない変数はセーブできません', code='E_ARGUMENT')
    # Native IsCalc covers pseudo variables that compute a value on read.
    # PyEmuera's Variable model has no calc attribute; WINDOW_TITLE is a
    # writable non-saved variable rather than readonly. This targeted set
    # covers the tokens Native classifies as calc. It supplements (not
    # replaces) the character/private/local/readonly checks above, which
    # use actual variable attributes and scope.
    if var_name.upper() in (
        'WINDOW_TITLE', 'ITEMPRICE', 'MONEYLABEL',
        'DRAWCOUNT', 'LASTDRAW_VERSION',
    ):
        raise EraError('SAVEVAR命令:疑似変数はセーブできません', code='E_ARGUMENT')
    return var


def execute(vm, spec, arg):
    """Execute a declared save operation, retaining the historical direct-API fallback.

    CHKDATA remains callable through the direct entry point; its JSON binding
    stays unchanged. DELDATA only deletes store overlays, never original saves.
    Interactive SAVEGAME/LOADGAME retain their raw-argument rejection policy.
    Non-save calls through this historical adapter still reach the direct
    binding table. The dispatcher only sends the declared save family here.
    """
    name = spec['name']
    if name == 'DELDATA':
        values = vm.args(arg)
        if len(values) != 1:
            raise EraError('DELDATA requires one slot', code='E_ARGUMENT')
        slot = integer(values[0])
        vm.saves.delete(slot)
    elif name in {'SAVEGLOBAL', 'LOADGLOBAL'}:
        _global(vm, name, arg)
    elif name in {'SAVEDATA', 'LOADDATA', 'CHKDATA'}:
        _slot(vm, name, arg)
    elif name in {'SAVEVAR', 'LOADVAR'}:
        _source_only(vm, name, arg)
    elif name in {'SAVEGAME', 'LOADGAME'}:
        if arg:
            raise Unsupported(name + ' arguments')
        _require_save_menu_permission(vm)
        from .save_menu import run_save_menu

        run_save_menu(vm, saving=name == 'SAVEGAME')
    else:
        # The historical direct-API fallback receives the clock module bound
        # at this call, including replacement and import-failure semantics.
        import datetime
        from .direct_commands import execute as execute_direct

        return execute_direct(vm, name, arg, datetime)
    return True




