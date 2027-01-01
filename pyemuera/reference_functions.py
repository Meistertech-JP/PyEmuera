"""Array expressions after argument evaluation and reference resolution.

The caller resolves the first AST as a Ref before evaluating remaining terms.
This module consumes those values; it never evaluates an expression, resolves a
new reference, writes a variable, or consumes RNG. Bounds/type checks precede
array reads in the same order as the former builtins.call implementation.
"""

from .errors import EraError, Unsupported
from .expr import integer, i64
from .data import Variable


CHARACTER_FUNCTIONS = frozenset(
    {
        'SUMCARRAY',
        'MAXCARRAY',
        'MINCARRAY',
        'CMATCH',
        'INRANGECARRAY',
        'FINDCHARA',
        'FINDLASTCHARA',
    }
)
MATCH_FUNCTIONS = frozenset(
    {
        'MATCH',
        'CMATCH',
        'FINDELEMENT',
        'FINDLASTELEMENT',
        'FINDCHARA',
        'FINDLASTCHARA',
    }
)
RANGE_FUNCTIONS = frozenset({'INRANGEARRAY', 'INRANGECARRAY'})


def _join(ref, variable, values):
    """Join a last-axis slice; the fourth argument is a count, not an end."""
    delimiter = values[1] if len(values) > 1 and values[1] is not None else ','
    if not isinstance(delimiter, str):
        raise EraError('String required', code='E_TYPE')
    start = integer(values[2]) if len(values) > 2 and values[2] is not None else 0
    count = (
        integer(values[3])
        if len(values) > 3 and values[3] is not None
        else ref.size() - start
    )
    if count < 0:
        raise EraError('STRJOIN range', code='E_INDEX',
                           diagnostic_message=f'STRJOINの第4引数({count})が負の値になっています')
    end = i64(start + count)
    size = ref.size()
    for position, bound in ((2, start), (3, end)):
        if bound < 0 or bound > size:
            raise EraError(
                'STRJOIN range', code='E_INDEX',
                diagnostic_message=f'STRJOIN命令の第{position}引数({bound})は配列{variable.name}の範囲外です',
            )
    return delimiter.join(
        str(variable.get(ref.key[:-1] + (index,))) for index in range(start, end)
    )


def validate_match_range(vm, name, ref, start, end):
    """Apply the bounds used by Creator.Method.cs MatchMethod."""
    variable = ref.variable
    if name == 'MATCH':
        size = ref.size()
        if start < 0 or start > size:
            raise EraError(
                f'MATCH命令の第3引数({start})は配列{variable.name}の範囲外です',
                code='E_INDEX',
            )
        if end < 0 or end > size:
            raise EraError(
                f'MATCH命令の第4引数({end})は配列{variable.name}の範囲外です',
                code='E_INDEX',
            )
        return

    character_count = vm.data.character_count
    if (
        start >= character_count
        or start < 0
        or end > character_count
        or end < 0
    ):
        raise EraError(
            'CMATCH関数の範囲指定がキャラクタ配列の範囲を超えています('
            + str(start)
            + '～'
            + str(end)
            + ')',
            code='E_INDEX',
        )


def function(vm, name, values, *, match_range_validated=False):
    """Read an ordinary last axis or a character axis from an existing Ref.

    Returns an Int64-compatible aggregate/index/count or a joined string.
    Raises the existing EraError/Unsupported diagnostics without translating
    Python exceptions: builtins owns that translation boundary. Empty ranges
    are accepted for sums/counts/joins, but min/max require a value.
    """
    ref = values[0]
    variable = ref.variable
    character_axis = name in CHARACTER_FUNCTIONS
    matching = name in MATCH_FUNCTIONS
    in_range = name in RANGE_FUNCTIONS
    if name == 'STRJOIN':
        return _join(ref, variable, values)

    if name in ('MATCH', 'CMATCH'):
        start = (
            integer(values[2])
            if len(values) > 2 and values[2] is not None
            else 0
        )
        end = (
            integer(values[3])
            if len(values) > 3 and values[3] is not None
            else vm.data.character_count if name == 'CMATCH' else ref.size()
        )
        if not match_range_validated:
            validate_match_range(vm, name, ref, start, end)
        if name == 'CMATCH' and not variable.character:
            raise EraError('Character variable required', code='E_TYPE')
        if variable.string != isinstance(values[1], str):
            raise EraError(name + ': target type differs from array type', code='E_TYPE')
        if len(variable.dims) > 1:
            raise Unsupported(name + ' multidimensional matching')
        items = [
            variable.get(
                (index,) + ref.key[1:]
                if name == 'CMATCH'
                else ref.key[:-1] + (index,)
            )
            for index in range(start, end)
        ]
        return sum(value == values[1] for value in items)

    offset = 3 if in_range else 2 if matching else 1
    size = vm.data.character_count if character_axis else ref.size()
    start = (
        integer(values[offset])
        if len(values) > offset and values[offset] is not None
        else 0
    )
    end = (
        integer(values[offset + 1])
        if len(values) > offset + 1 and values[offset + 1] is not None
        else size
    )
    aggregate = name in ('SUMARRAY', 'SUMCARRAY', 'MAXARRAY', 'MAXCARRAY', 'MINARRAY', 'MINCARRAY')
    if not character_axis and (aggregate or in_range):
        # IsArrayRangeValid identifies the first invalid endpoint by argument.
        for position, bound in enumerate((start, end), start=offset + 1):
            if not 0 <= bound <= size:
                raise EraError(
                    f'{name}: invalid range {start}:{end}', code='E_INDEX',
                    diagnostic_message=f'{name}命令の第{position}引数({bound})は配列{variable.name}の範囲外です',
                )
    elif in_range:
        if not (0 <= start < size and 0 <= end <= size):
            raise EraError(
                f'{name}: invalid range {start}:{end}', code='E_INDEX',
                diagnostic_message=f'{name}関数の範囲指定がキャラクタ配列の範囲を超えています({start}～{end})',
            )
    elif not (0 <= start <= size and 0 <= end <= size) or (start > end and not aggregate):
        raise EraError(
            f'{name}: invalid range {start}:{end}', code='E_INDEX',
            diagnostic_message=(
                f'{name}関数の範囲指定がキャラクタ配列の範囲を超えています({start}～{end})'
                if character_axis and aggregate else None
            ),
        )
    if character_axis and not variable.character:
        raise EraError('Character variable required', code='E_TYPE')
    if character_axis and start >= size:
        raise EraError(
            name + ': start must select an existing character', code='E_CHARACTER'
        )
    if matching and variable.string != isinstance(values[1], str):
        raise EraError(name + ': target type differs from array type', code='E_TYPE')
    if name in ('MATCH', 'CMATCH') and len(variable.dims) > 1:
        raise Unsupported(name + ' multidimensional matching')
    if not matching and variable.string:
        raise EraError(name + ': numeric array required', code='E_TYPE')
    if in_range:
        integer(values[1])
        integer(values[2])

    # Materialize once before reducing. Do not short-circuit matching or make
    # these reads lazy: doing so would change the observable read/error order.
    # GetMaxArray/GetMinArray seed the result with the element at start,
    # including an empty or reversed interval. Read that element only once.
    if aggregate and start >= end and not name.startswith('SUM'):
        key = (start,) + ref.key[1:] if character_axis else ref.key[:-1] + (start,)
        return variable.get(key)
    # For a plain one-dimensional slice, the validated endpoints cover every
    # element. Keep the ordered reads, including absent sparse entries. A
    # descriptor with custom accessors must still see each individual call.
    if (not character_axis and type(variable) is Variable and not variable.character
            and len(variable.dims) == len(ref.key) == 1 and 0 <= start <= end <= variable.dims[0]
            and type(variable.values) is dict and 'get' not in vars(variable)
            and 'validate' not in vars(variable)):
        get, default = variable.values.get, variable.default
        elements = [get((index,), default) for index in range(start, end)]
    else:
        elements = [
            variable.get((index,) + ref.key[1:] if character_axis else ref.key[:-1] + (index,))
            for index in range(start, end)
        ]
    if matching:
        hits = [index for index, value in enumerate(elements, start) if value == values[1]]
        if not hits:
            return -1
        return hits[-1] if 'LAST' in name else hits[0]
    if in_range:
        return sum(values[1] <= value < values[2] for value in elements)

    if name.startswith('SUM'):
        return i64(sum(elements))
    if not elements:
        raise EraError('Empty array range', code='E_ARGUMENT')
    return (max if name.startswith('MAX') else min)(elements)
