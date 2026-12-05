"""Bulk assignment error presentation, preserving sequential writes/exceptions."""

from .errors import EraError


def too_many_indices_message(name, rank, character, count, *, script_declared=False, string=False):
    """VariableParser.ReduceVariable's excess-argument diagnostic text."""
    if count > 3:
        # The fourth colon reports the internal VariableCode rather than the name.
        if script_declared and rank == 3 and not character:
            code = 'VARS3D' if string else 'VAR3D'
            return f'{code}の引数が多すぎます'
        return None
    if character:
        return f'キャラクタ変数{name}の引数が多すぎます'
    if rank == 0:
        return f'配列でない変数{name}を引数付きで呼び出しています'
    prefix = '一次元配列変数' if rank == 1 else '二次元配列'
    return f'{prefix}{name}の引数が多すぎます'


def require_rand_index(indices, compatibility):
    count = len(indices)
    if count > 1:
        message = (
            'RANDの引数が多すぎます' if count > 3
            else too_many_indices_message('RAND', 1, False, count)
        )
    elif compatibility:
        return
    elif not count:
        message = 'RANDの引数が省略されています'
    elif indices[0] == ('lit', 0):
        message = 'RANDの引数に0が与えられています'
    else:
        return
    raise EraError('RAND:n requires n > 0', code='E_ARGUMENT', diagnostic_message=message)


class PartialArrayIndices(EraError):
    """A parsed reference with some required indices absent."""


def check_multidimensional_indices(name, rank, character, count, *, require_character_index=False):
    # VariableParser accepts a bare name as a descriptor. A partially
    # indexed multidimensional term fails even in a descriptor argument.
    if rank == 1:
        if character and count == 1 and require_character_index:
            raise PartialArrayIndices(
                f'キャラクタ配列変数{name}の引数は省略できません(コンフィグにより禁止が選択されています)',
                code='E_INDEX',
            )
        return
    if 0 < count < rank + character:
        kind = 'キャラクタ二次元' if character else ('二次元' if rank == 2 else '三次元')
        raise PartialArrayIndices(f'{kind}配列変数{name}の引数は省略できません', code='E_INDEX')


class MissingElementIndices(EraError):
    # VariableNoArgTerm raises only when an operation requests an element.
    def __init__(self, name):
        super().__init__(f'変数{name}に必要な引数が不足しています', code='E_REFERENCE')


def write_many(refs, values):
    for position, (ref, value) in enumerate(zip(refs, values)):
        try:
            ref.set(value)
        except EraError as error:
            # VariableTerm.SetValue(array) first CheckElement(original index),
            # then reports element-count overflow. Successful prior writes prove
            # the original start index was valid; do not replace first-index errors.
            if position > 0 and error.code == 'E_INDEX':
                error.diagnostic_message = (
                    '配列変数'
                    + ref.variable.name
                    + 'の要素数を超えて代入しようとしました'
                )
            raise
