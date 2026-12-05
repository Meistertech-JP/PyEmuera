"""Roster mutations, separate from template queries and character file I/O.

commands.execute_command delegates here at its historical branch position.
Argument expressions are evaluated before mutation; conversion timing differs
between addition and indexed operations and is intentionally preserved. Data
owns storage/reordering, while these commands own role-variable bookkeeping.
No transactional rollback is added: an error can retain earlier additions.
"""

from .errors import EraError, Unsupported
from .expr import integer, parse
from .text import split_args

COMMANDS = frozenset(
    {
        'SORTCHARA',
        'ADDCHARA',
        'ADDSPCHARA',
        'ADDDEFCHARA',
        'ADDVOIDCHARA',
        'DELCHARA',
        'DELALLCHARA',
        'PICKUPCHARA',
        'SWAPCHARA',
        'COPYCHARA',
        'ADDCOPYCHARA',
    }
)
ROLE_NAMES = ('TARGET', 'MASTER', 'ASSI')


def _expect(values, minimum: int, maximum: int, name: str) -> None:
    if not minimum <= len(values) <= maximum:
        raise EraError(
            f'{name}: expected {minimum}..{maximum} arguments, got {len(values)}',
            code='E_ARGUMENT',
        )


def execute(vm, name: str, argument: str, *, direct: bool = False) -> bool:
    """Apply one roster command without changing the legacy dispatch contract."""
    if name == 'SORTCHARA':
        _sort(vm, argument, direct=direct)
    elif name in {'ADDCHARA', 'ADDSPCHARA', 'ADDDEFCHARA', 'ADDVOIDCHARA'}:
        _add(vm, name, argument)
    elif name == 'ADDCOPYCHARA':
        # v24 INT_ANY builds the terms first; DoInstruction evaluates one
        # index and appends its copy before evaluating the next index.
        parts = split_args(argument) if argument.strip() else []
        if parts and not parts[-1]:
            parts.pop()
        if not parts:
            raise EraError('ADDCOPYCHARA命令:引数が設定されていません', code='E_ARGUMENT')
        for position, part in enumerate(parts, 1):
            if not part:
                raise EraError(f'ADDCOPYCHARA命令:第{position}引数を認識できません', code='E_ARGUMENT')
        for part in parts:
            source = integer(vm.eval(part))
            if not 0 <= source < vm.data.character_count:
                raise EraError(
                    'Invalid character index', code='E_CHARACTER',
                    diagnostic_message='コピー元のキャラクタが存在しません',
                )
            destination = vm.data.add_character(-1, void=True)
            _copy_character(vm.data, source, destination)
    elif name == 'PICKUPCHARA' and direct:
        # The direct Python adapter historically accepts negative indices.
        indices = [integer(value) for value in vm.args(argument)]
        _pickup(vm, indices, vm.data.character_count)
    elif name in COMMANDS:
        _indexed(vm, name, argument)
    else:
        raise Unsupported(f'Character command {name}')
    return True


def _sort(vm, argument: str, *, direct: bool) -> None:
    """Sort around a pinned MASTER, then remap TARGET/MASTER/ASSI only.

    Validate the variable descriptor before evaluating key indices. Stable
    sorting and role writes follow the original order; PLAYER stays numeric.
    """
    parts = split_args(argument) if argument.strip() else []
    _expect(parts, 0, 2, 'SORTCHARA')
    target = parts[0] if parts else 'NO'
    order = parts[1].upper() if len(parts) > 1 else 'FORWARD'
    if target.upper() in ('BACK', 'FORWARD') and len(parts) == 1:
        order = target.upper()
        target = 'NO'
    if order not in ('BACK', 'FORWARD'):
        raise EraError('Invalid SORTCHARA order', code='E_ARGUMENT')
    node = parse(vm.program.expand(target or 'NO'))
    # SP_SORTCHARA rejects a non-character token while building the argument.
    # The direct Python adapter retains the historical reference-first path.
    if not direct and node[0] == 'var' and not vm.lookup(node[1]).character:
        raise EraError(
            'SORTCHARA needs character variable', code='E_TYPE',
            diagnostic_message='SORTCHARA命令:第１引数はキャラクタ変数でなければなりません',
        )
    reference = vm.ref_node(node, allow_character_descriptor=True)
    if not reference.variable.character:
        raise EraError('SORTCHARA needs character variable', code='E_TYPE')

    master = vm.get('MASTER')
    indices = list(range(vm.data.character_count))
    remaining = [index for index in indices if index != master]
    remaining.sort(
        key=lambda index: reference.variable.get((index,) + reference.key[1:]),
        reverse=order == 'BACK',
    )
    if 0 <= master < len(indices):
        remaining.insert(master, master)
    old_roles = {name: vm.get(name) for name in ROLE_NAMES}
    vm.data.reorder_characters(remaining, remap_roles=False)
    mapping = {old: new for new, old in enumerate(remaining)}
    for name, value in old_roles.items():
        if value in mapping:
            vm.set(name, mapping[value])


def _add(vm, name: str, argument: str) -> None:
    """Check the SP gate, then evaluate/add each term without rollback."""
    if name in {'ADDCHARA', 'ADDSPCHARA'}:
        if name == 'ADDSPCHARA' and not vm.data.use_sp:
            raise EraError(
                'SPキャラ関係の機能は標準では使用できません'
                '(互換性オプション「SPキャラを使用する」をONにしてください)',
                code='E_ARGUMENT',
            )
        parts = split_args(argument) if argument.strip() else []
        _expect(parts, 1, 100000, name)
        for part in parts:
            vm.data.add_character(integer(vm.eval(part)), sp=name == 'ADDSPCHARA')
        return
    if name == 'ADDDEFCHARA':
        # Null ParentLabelLine is the native debug/direct-API exception.
        if vm.frames and vm.frames[-1].function.name != 'SYSTEM_TITLE':
            raise EraError(
                '@SYSTEM_TITLE以外でこの命令を使うことはできません', code='E_FUNCTION'
            )
        # VOID arguments were discarded by native ArgumentBuilder, not evaluated.
        vm.data.add_default_character(0)
        if vm.get('GAMEBASE_DEFAULTCHARA') > 0:
            vm.data.add_default_character(vm.get('GAMEBASE_DEFAULTCHARA'))
        return
    # ADDVOIDCHARA is VOID: even malformed/excess text is discarded.
    vm.data.add_pseudo_character()


def _indexed(vm, name: str, argument: str) -> None:
    """Apply the command-specific evaluation and bounds checks before mutation."""
    if name == 'PICKUPCHARA':
        count = vm.data.character_count
        picks = []
        for position, term in enumerate(split_args(argument) if argument.strip() else [], 1):
            node = vm.expression_node(term) if term else None
            index = integer(vm.eval_node(node) if node else None)
            special = node is not None and node[0] == 'var' and node[1] in ROLE_NAMES
            if not special and not 0 <= index < count:
                raise EraError(
                    f'命令PICKUPCHARAの第{position}引数にキャラリストの範囲外の値({index})が与えられました',
                    code='E_CHARACTER',
                )
            picks.append(index)
        _pickup(vm, picks, count)
        return
    values = vm.args(argument)
    # COPYCHARA uses the v24 expression-list builder. A final delimiter
    # ends the list, while an omitted interior operand keeps its position.
    if name == 'COPYCHARA' and values and values[-1] is None and argument.rstrip().endswith(','):
        values.pop()
    indices = [integer(value) for value in values]
    count = vm.data.character_count
    if name == 'DELALLCHARA':
        _expect(indices, 0, 0, name)
        vm.data.reorder_characters([], remap_roles=False)
    elif name == 'DELCHARA':
        selected = set()
        for index in indices:
            if not 0 <= index < count:
                # The Native multi-argument overload formats the array object.
                value = index if len(indices) == 1 else 'System.Int64[]'
                diagnostic = f'存在しない登録キャラクタ({value})を削除しようとしました'
            elif index in selected:
                diagnostic = f'同一の登録キャラクタ番号({index})が複数回指定されました'
            else:
                selected.add(index)
                continue
            raise EraError(
                'Invalid/duplicate character index', code='E_CHARACTER',
                diagnostic_message=diagnostic,
            )
        remaining = [index for index in range(count) if index not in selected]
        vm.data.reorder_characters(remaining, remap_roles=False)
    elif name == 'SWAPCHARA':
        _expect(indices, 2, 2, name)
        _validate_indices(indices, count)
        order = list(range(count))
        order[indices[0]], order[indices[1]] = order[indices[1]], order[indices[0]]
        vm.data.reorder_characters(order, remap_roles=False)
    else:
        _expect(indices, 2, 2, name)
        source, destination = indices
        for index, role in ((source, '元'), (destination, '先')):
            if not 0 <= index < count:
                raise EraError(
                    'Invalid character index', code='E_CHARACTER',
                    diagnostic_message=f'コピー{role}のキャラクタが存在しません',
                )
        _copy_character(vm.data, source, destination)


def _validate_indices(indices: list[int], count: int) -> None:
    if any(not 0 <= index < count for index in indices):
        raise EraError('Invalid character index', code='E_CHARACTER')


def _pickup(vm, indices: list[int], count: int) -> None:
    """Preserve VariableEvaluator.PickUpChara's evolving swap-list algorithm.

    This is not direct selection by original indices. Swaps adjust later picks;
    role matching uses that adjusted list, including its historical quirks.
    Negative indices are ignored, duplicates removed, PLAYER left untouched.
    """
    picks = list(dict.fromkeys(index for index in indices if index >= 0))
    if any(index >= count for index in picks):
        raise EraError('Invalid character index', code='E_CHARACTER')
    old_roles = {name: vm.get(name) for name in ROLE_NAMES}
    roles = {name: -1 for name in old_roles}
    order = list(range(count))
    for position in range(len(picks)):
        if position != picks[position]:
            other = picks[position]
            order[position], order[other] = order[other], order[position]
            if position in picks and picks.index(position) > position:
                picks[picks.index(position)] = other
        for name, value in old_roles.items():
            if roles[name] < 0 and picks[position] == value:
                roles[name] = position
    vm.data.reorder_characters(order[: len(picks)], remap_roles=False)
    for name, value in roles.items():
        vm.set(name, value)


def _copy_character(data, source: int, destination: int) -> None:
    """Replace destination's sparse character entries, including self-copy.

    Collect source entries before removing destination entries. Preserve the
    existing variable iteration/write order and leave non-character storage
    and role variables untouched. Missing source entries erase destination.
    """
    for variable in data.variables.values():
        if variable.character:
            copied = {
                (destination,) + key[1:]: value
                for key, value in variable.values.items()
                if key[0] == source
            }
            variable.values = {
                key: value
                for key, value in variable.values.items()
                if key[0] != destination
            }
            variable.values.update(copied)
