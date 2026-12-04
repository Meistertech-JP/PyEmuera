"""Bulk assignment error presentation, preserving sequential writes/exceptions."""

from .errors import EraError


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
