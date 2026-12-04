"""Implemented expression functions. Unsupported functions never return fake zeros."""

from __future__ import annotations
import datetime
import html
import math
import os
import re
import unicodedata
from .data import Ref
from .expr import evaluate, integer, i64, parse
from .errors import EraError, Unsupported
from .text import display_width, legacy_substring

from .registry import FUNCTION_SPECS
from . import compat1824

NAMES = frozenset(FUNCTION_SPECS)
GUI_ONLY = frozenset(
    name for name, spec in FUNCTION_SPECS.items() if spec['handler'] == 'unsupported_gui'
)
ARITY = {
    name: (spec['min_args'], spec['max_args']) for name, spec in FUNCTION_SPECS.items()
}
REF_FIRST = frozenset(
    name for name, spec in FUNCTION_SPECS.items() if spec['reference_first']
)


def _string(value):
    if not isinstance(value, str):
        raise EraError('String required', code='E_TYPE')
    return value


def validate_call_arguments(vm, name, nodes):
    """Method signature only, before METHOD builder constant restructuring."""
    from .expression_arguments import validate_runtime

    validate_runtime(vm, name, nodes)
    minimum, maximum = ARITY[name]
    if not minimum <= len(nodes) <= maximum:
        raise EraError(
            f'{name}: accepted argument count {minimum}..{maximum}; got {len(nodes)}',
            code='E_ARGUMENT',
        )


def call(vm, name, nodes):
    """Validate and dispatch an expression AST without eager reference reads.

    GETNUM consumes a descriptor. Declared AST-aware families own evaluation;
    only remaining handlers receive values. Do not move validation/evaluation
    into the value-handler try block: diagnostics and side effects depend on it.
    """
    if name in {'ISSKIP', 'MESSKIP', 'MOUSESKIP'}:
        if name == 'ISSKIP':
            validate_call_arguments(vm, name, nodes)
        if nodes:
            raise EraError(name + '関数の引数が多すぎます', code='E_ARGUMENT')
        return (
            int(vm.console.skip_print) if name == 'ISSKIP' else int(vm.console.message_skip)
        )
    if name not in NAMES:
        raise Unsupported(f'Expression function {name}')
    validate_call_arguments(vm, name, nodes)
    if name in (
        'ALLSAMES',
        'NOSAMES',
        'GROUPMATCH',
        'GETSPCHARA',
        'SUMARRAY',
        'SUMCARRAY',
        'MAXARRAY',
        'MAXCARRAY',
        'MINARRAY',
        'MINCARRAY',
        'STRJOIN',
    ):
        from .expression_arguments import restructure_runtime

        nodes = restructure_runtime(vm, nodes, name)
    if name == 'ALLSAMES':
        # AllsamesMethod validates all operand types, then stops at the first
        # unequal value. Static bounds were checked in Restructure; later
        # dynamic index reads, increments and RAND stay untouched.
        first = evaluate(nodes[0], vm)
        for node in nodes[1:]:
            if evaluate(node, vm) != first:
                return 0
        return 1
    if name == 'GETSPCHARA' and not vm.data.use_sp:
        # GetspcharaMethod's compatibility gate precedes its operand read.
        raise EraError(
            'SPキャラ関係の機能は標準では使用できません'
            '(互換性オプション「SPキャラを使用する」をONにしてください)',
            code='E_ARGUMENT',
        )
    if name == 'GETNUM':
        if nodes[0][0] != 'var':
            raise EraError('GETNUM requires a variable descriptor', code='E_TYPE')
        vm.lookup(nodes[0][1])
        key = _string(evaluate(nodes[1], vm))
        return vm.data.keyword_number(nodes[0][1], key)
    if FUNCTION_SPECS[name]['handler'] == 'compat1824':
        return compat1824.call(vm, name, nodes)
    if FUNCTION_SPECS[name]['handler'] == 'character':
        from .character_data import function

        return function(vm, name, nodes)
    if FUNCTION_SPECS[name]['handler'] == 'html':
        from .html1824 import function

        return function(vm, name, nodes)
    if FUNCTION_SPECS[name]['handler'] == 'unsupported_gui':
        from .platform1824 import graphics_boundary

        from .expression_arguments import restructure_runtime

        return graphics_boundary(vm, name, restructure_runtime(vm, nodes, name))
    if FUNCTION_SPECS[name]['handler'] == 'platform':
        from .platform1824 import function

        return function(vm, name, nodes)
    if FUNCTION_SPECS[name]['handler'] == 'regex1824':
        from .regex1824 import function

        return function(vm, name, nodes)
    if FUNCTION_SPECS[name]['handler'] == 'resource':
        from .resources1824 import function

        return function(vm, name, nodes)
    if name in ('FINDCHARA', 'FINDLASTCHARA'):
        return compat1824.find_character(vm, name, nodes)
    return call_value_method(vm, name, nodes)


def call_value_method(vm, name, nodes):
    """Evaluate operands and dispatch a value method whose signature was checked."""
    if name == 'VARSIZE':
        return _varsize(vm, nodes)
    if name in {'MATCH', 'CMATCH'}:
        return _call_match_method(vm, name, nodes)
    values = _evaluate_arguments(vm, name, nodes)
    return _call_with_values(vm, name, values)


def _varsize(vm, nodes):
    # VarsizeMethod.GetIntValue resolves the name before reading the axis.
    # Its unknown-name diagnostic also evaluates the name expression again.
    name = _string(evaluate(nodes[0], vm))
    try:
        var = vm.lookup(name.upper())
    except EraError as exc:
        if exc.code != 'E_VARIABLE':
            raise
        reported = _string(evaluate(nodes[0], vm))
        raise EraError(
            exc.message, code=exc.code,
            diagnostic_message=f'VARSIZEの1番目の引数("{reported}")が変数名ではありません',
        ) from exc
    reference = isinstance(var, Ref)
    if reference:
        var = var.variable
    axis = 0
    if len(nodes) == 2 and nodes[1][0] != 'missing':
        axis = integer(evaluate(nodes[1], vm))
    from .variable_sizes import varsize_length

    return varsize_length(name.upper(), var, axis, reference=reference)


def _call_match_method(vm, name, nodes):
    """Keep MatchMethod's bound, reference, validation, target evaluation order."""
    from .reference_functions import validate_match_range, function

    start = (
        integer(evaluate(nodes[2], vm))
        if len(nodes) > 2 and nodes[2][0] != 'missing'
        else 0
    )
    if len(nodes) > 3 and nodes[3][0] != 'missing':
        end = integer(evaluate(nodes[3], vm))
    elif name == 'CMATCH':
        # MatchMethod captures CHARANUM after evaluating start and before
        # resolving the character-variable reference.
        end = vm.data.character_count
    else:
        # GetLength is descriptor metadata; resolving the reference here would
        # evaluate its indices too early.
        variable = vm.lookup(nodes[0][1])
        end = variable.dims[-1] if variable.dims else 1

    reference = vm.ref_node(
        nodes[0], allow_character_descriptor=(name == 'CMATCH')
    )
    validate_match_range(vm, name, reference, start, end)
    target = evaluate(nodes[1], vm)
    return function(
        vm,
        name,
        [reference, target, start, end],
        match_range_validated=True,
    )


def _evaluate_arguments(vm, name, nodes):
    """Evaluate each method's operands in its registered source order.

    The first array/character argument is a Ref, not a scalar read, including
    empty character arrays. Resolution precedes later side effects/RNG draws.
    Aggregate/join methods first evaluate their optional scalar operands, as
    their source resolves the fixed descriptor afterwards. This phase stays
    outside the value-handler exception translation boundary.
    """
    if name == 'GETCHARA' and len(nodes) > 1:
        number = evaluate(nodes[0], vm)
        # GetcharaMethod reads the SP flag only when compatibility mode is on.
        if vm.data.use_sp and nodes[1][0] != 'missing':
            return [number, evaluate(nodes[1], vm)]
        return [number]
    if name in REF_FIRST:
        if not nodes:
            raise EraError(f'{name} needs a reference', code='E_ARGUMENT')
        from .reference_functions import CHARACTER_FUNCTIONS, RANGE_FUNCTIONS
        from .expression_arguments import ARRAY_METHODS

        if name in ARRAY_METHODS or name in RANGE_FUNCTIONS:
            # These methods read their scalar arguments before GetFixedVariableTerm.
            # Descriptor syntax/type was checked without evaluating its index.
            values = [evaluate(node, vm) for node in nodes[1:]]
            reference = vm.ref_node(
                nodes[0],
                allow_character_descriptor=name in CHARACTER_FUNCTIONS,
            )
            return [reference] + values
        reference = vm.ref_node(
            nodes[0],
            allow_character_descriptor=name in CHARACTER_FUNCTIONS,
        )
        return [reference] + [evaluate(node, vm) for node in nodes[1:]]
    return [evaluate(node, vm) for node in nodes]


def _call_with_values(vm, name, a):
    """Apply value handlers; translate only their existing Python failures.

    CHKFONT/non-BMP checks remain outside the try block. Exceptions during
    AST evaluation are deliberately not reclassified as E_ARGUMENT here.
    Remaining legacy branches stay in place until their contracts are moved.
    """
    if name == 'CHKFONT':
        font = _string(a[0])
        if os.name == 'nt':
            from .windows_fonts import installed_family_names

            try:
                return int(font in installed_family_names())
            except OSError as exc:
                raise EraError('CHKFONT could not read Windows font families', code='E_PLATFORM') from exc
        vm.console.warning(
            'font-query', 'Windows font-family queries are unavailable on this platform; CHKFONT returns 0.'
        )
        return 0
    if name == 'SAVENOS':
        from .configuration_functions import function

        return function(vm, name, a)
    if (
        name in {'STRLENSU', 'SUBSTRINGU', 'STRFINDU', 'CHARATU', 'ENCODETOUNI'}
        and a
        and isinstance(a[0], str)
        and any(ord(c) > 0xFFFF for c in a[0])
    ):
        raise Unsupported(
            name + ' with non-BMP characters (UTF-16 semantics not implemented)'
        )
    try:
        if FUNCTION_SPECS[name]['handler'] == 'scalar_numeric':
            from .scalar_numeric import function

            return function(name, a)
        if name == 'SQRT':
            return math.isqrt(integer(a[0]))
        if name == 'POWER':
            base, exponent = map(integer, a[:2])
            # Normally unreachable: bundled POWER selects compat1824 above.
            # Keep the legacy adapter consistent if that binding is inspected.
            from .numeric_instructions import power_value

            return power_value(base, exponent)
        if name == 'RAND':
            lo, hi = (
                (0, integer(a[0]))
                if len(a) == 1
                else (0 if a[0] is None else integer(a[0]), integer(a[1]))
            )
            if hi <= lo:
                raise EraError(
                    'RAND upper bound must exceed lower bound', code='E_ARGUMENT',
                    diagnostic_message=(f'RANDの最大値に0以下の値({hi})が指定されました' if lo == 0
                                        else f'RANDの最大値に最小値以下の値({hi})が指定されました'),
                )
            return vm.rng.randrange(lo, hi)
        if name == 'ISNUMERIC':
            try:
                int(_string(a[0]).strip(), 10)
                return 1
            except ValueError:
                return 0
        if name == 'TOINT':
            s = _string(a[0]).strip()
            try:
                return i64(
                    int(
                        s,
                        (
                            16
                            if s.lower().startswith('0x')
                            else 2 if s.lower().startswith('0b') else 10
                        ),
                    )
                )
            except ValueError:
                return 0
        if name in {'TOSTR', 'TOUPPER', 'TOLOWER', 'TOHALF', 'TOFULL'}:
            from .string_conversions import function

            return function(vm, name, a)
        if name == 'STRLENS':
            return display_width(_string(a[0]))
        if name == 'STRLENSU':
            return len(_string(a[0]).encode('utf-16-le')) // 2
        if name in ('SUBSTRING', 'SUBSTRINGU'):
            # Only the source-declared optional positions accept an omitted term.
            from .substring_arguments import optional_index

            s = _string(a[0])
            start = optional_index(a, 1, 0)
            n = optional_index(a, 2, -1)
            if name == 'SUBSTRING':
                return legacy_substring(s, start, n)
            start = max(0, start)
            return s[start:] if n < 0 else s[start : start + n]
        if name in ('STRFIND', 'STRFINDU'):
            s, part = _string(a[0]), _string(a[1])
            start = integer(a[2]) if len(a) > 2 else 0
            if name == 'STRFINDU':
                return s.find(part, max(0, start))
            from .substring_utf16 import find_legacy

            return find_legacy(s, part, start)
        if name == 'CHARATU':
            return _string(a[0])[integer(a[1]) : integer(a[1]) + 1]
        if name == 'STRCOUNT':
            return len(re.findall(_string(a[1]), _string(a[0])))
        if name == 'REPLACE':
            # Common .NET $1 replacement groups mapped to Python; advanced .NET constructs rejected.
            repl = re.sub(
                r'\$(\d+)', lambda m: r'\g<' + m.group(1) + '>', _string(a[2])
            )
            return re.sub(_string(a[1]), repl, _string(a[0]))
        if name == 'ESCAPE':
            return re.escape(_string(a[0]))
        if name == 'UNICODE':
            value = integer(a[0])
            if not 0 <= value <= 0xFFFF or 0xD800 <= value <= 0xDFFF:
                raise Unsupported('UNICODE outside non-surrogate BMP')
            return chr(value)
        if name == 'ENCODETOUNI':
            s = _string(a[0])
            idx = integer(a[1]) if len(a) > 1 else 0
            return ord(s[idx]) if 0 <= idx < len(s) else 0
        if name == 'STRFORM':
            template = _string(a[0])
            try:
                return vm.format(template)
            except EraError as exc:
                from .diagnostic_format import reference_message

                inner = exc.diagnostic_message
                if inner is None:
                    inner = reference_message(exc.message, exc.code)
                wrapped = EraError(
                    exc.message, exc.location, exc.code,
                    diagnostic_message=f'STRFORM関数:文字列"{template}"の展開エラー:{inner}',
                )
                wrapped.era_stack = list(exc.era_stack)
                raise wrapped from exc
        if name in ('GROUPMATCH', 'NOSAMES', 'ALLSAMES'):
            if not a or a[0] is None or any(type(x) != type(a[0]) for x in a):
                raise EraError(
                    name + ' requires same-type non-omitted arguments', code='E_TYPE'
                )
            return (
                sum(x == a[0] for x in a[1:])
                if name == 'GROUPMATCH'
                else (
                    int(len(set(a)) == len(a))
                    if name == 'NOSAMES'
                    else int(len(set(a)) <= 1)
                )
            )
        if name == 'GETNUM':
            try:
                return vm.data.index_of(_string(a[0]), _string(a[1]))
            except EraError:
                return -1
        if (
            name == 'EXISTCSV'
            or name.startswith('CSV')
            or name in {'GETCHARA', 'GETSPCHARA'}
        ):
            from .character_functions import function

            return function(vm, name, a)
        if name in REF_FIRST:
            from .reference_functions import function

            return function(vm, name, a)
        from .runtime_queries import NAMES as QUERY_NAMES, function as query_value

        if name in QUERY_NAMES:
            return query_value(vm, name, a, datetime)
        if name == 'HTML_ESCAPE':
            return html.escape(_string(a[0]))
        if name == 'HTML_TOPLAINTEXT':
            return vm.html_plain(_string(a[0]))
        if name in {
            'GETCONFIG',
            'GETCONFIGS',
            'GETPRINTCPERLINE',
            'PRINTCPERLINE',
            'GETPRINTCLENGTH',
            'PRINTCLENGTH',
        }:
            from .configuration_functions import function

            return function(vm, name, a)
    except (IndexError, TypeError, ValueError, OverflowError, re.error) as e:
        raise EraError(f'{name}: invalid arguments ({e})', code='E_ARGUMENT') from e
    raise Unsupported(f'Expression function {name}')


def describe_value_binding(name):
    """Describe the public AST route separately from a value-adapter fallback.

    Metadata is generated from the closed registry and owned-name sets; it never
    evaluates nodes, resolves REF, samples a clock or writes RESULT.
    """
    spec = FUNCTION_SPECS.get(name)
    if spec is None:
        return None
    if spec['handler'] == 'unsupported_gui':
        return {
            'implementation_owner': 'pyemuera.platform1824.graphics_boundary',
            'value_implementation_owner': None,
            'declared_handler': 'unsupported_gui',
            'public_AST_route': 'validate arguments and run pre-lookup operations before the GUI boundary',
            'value_adapter_delegate': None,
            'same_as_public_route': False,
        }
    from .runtime_queries import NAMES as QUERY_NAMES

    if name in {'ISSKIP', 'MESSKIP', 'MOUSESKIP', 'GETNUM'}:
        public = 'pyemuera.builtins.call special AST contract'
    elif spec['handler'] not in {'legacy', 'scalar_numeric'}:
        public = spec['handler'] + ' AST handler'
    else:
        public = 'pyemuera.builtins._evaluate_arguments -> _call_with_values'
    CONVERSION_NAMES = frozenset({'TOSTR', 'TOUPPER', 'TOLOWER', 'TOHALF', 'TOFULL'})
    if name in QUERY_NAMES:
        value_owner = 'pyemuera.runtime_queries.function'
    elif (
        name == 'EXISTCSV'
        or name.startswith('CSV')
        or name in {'GETCHARA', 'GETSPCHARA'}
    ):
        value_owner = 'pyemuera.character_functions.function'
    elif name in REF_FIRST:
        value_owner = 'pyemuera.reference_functions.function'
    elif name in CONVERSION_NAMES:
        value_owner = 'pyemuera.string_conversions.function'
    elif name in {
        'SAVENOS',
        'GETCONFIG',
        'GETCONFIGS',
        'GETPRINTCPERLINE',
        'PRINTCPERLINE',
        'GETPRINTCLENGTH',
        'PRINTCLENGTH',
    }:
        value_owner = 'pyemuera.configuration_functions.function'
    else:
        value_owner = 'pyemuera.builtins._call_with_values'
    public_owner = (
        'pyemuera.' + spec['handler'] + '.call'
        if spec['handler'] == 'compat1824'
        else (
            'pyemuera.character_data.function'
            if spec['handler'] == 'character'
            else (
                'pyemuera.'
                + {
                    'html': 'html1824',
                    'platform': 'platform1824',
                    'regex1824': 'regex1824',
                    'resource': 'resources1824',
                }[spec['handler']]
                + '.function'
                if spec['handler'] in {'html', 'platform', 'regex1824', 'resource'}
                else (
                    'pyemuera.scalar_numeric.function'
                    if spec['handler'] == 'scalar_numeric'
                    else value_owner
                )
            )
        )
    )
    if name in {'ISSKIP', 'MESSKIP', 'MOUSESKIP', 'GETNUM'}:
        public_owner = 'pyemuera.builtins.call'
    elif name in ('FINDCHARA', 'FINDLASTCHARA'):
        public_owner = 'pyemuera.compat1824.find_character'
        public = 'pyemuera.builtins.call -> ' + public_owner
    return {
        'implementation_owner': public_owner,
        'value_implementation_owner': value_owner,
        'declared_handler': spec['handler'],
        'public_AST_route': public,
        'value_adapter_delegate': (
            'pyemuera.runtime_queries.function' if name in QUERY_NAMES else None
        ),
        'same_as_public_route': (name in QUERY_NAMES and spec['handler'] == 'legacy'),
    }
