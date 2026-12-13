"""Iterative ERB VM. ERB text is never passed to Python eval/exec.

This is an explicit, fail-closed subset, not a claim of complete Emuera compatibility.
"""

from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import copy
import math
import random
import re
import os
from . import builtins
from .config1824 import boolean, packed_color
from .console import Console
from .data import GameData, Variable, Ref
from .array_diagnostics import (
    MissingElementIndices,
    PartialArrayIndices,
    check_multidimensional_indices,
    require_rand_index,
    too_many_indices_message,
)
from .errors import (
    CharacterSaveDeclarationError,
    EraError,
    HeaderDeclarationError,
    InternalError,
    LocalPersistenceDeclarationError,
    ReferenceDeclarationError,
    Unsupported,
    FlowSignal,
    QuitSignal,
    TrainRequest,
    Location,
)
from .expr import (
    parse,
    UnexpectedFullWidthSpace,
    indexed_variable_terms,
    parse_case_condition,
    check_increment_target,
    evaluate,
    integer,
    i64,
    apply_binary,
    case_range_le,
    IDENT,
)
from .formatting import render
from .program import Program, Function, Instruction
from .text import (
    split_args, split_assignment_values, split_form_args, split_dynamic_call,
    find_assignment, strip_except_full_space,
    strip_comment,
)
from .persistence import Saves

from .registry import COMMAND_SPECS, SYNTAX_SPECS
from .select_flow import skip_search_error, exit_target, case_match
from .internal_state import clear_syntax_caches, clear_validation_caches

CALL_OPS = frozenset(n for n, s in COMMAND_SPECS.items() if s['family'] == 'call')
DISPLAY_OPS = frozenset(n for n, s in COMMAND_SPECS.items() if s['family'] == 'display')
COMMANDS = frozenset(COMMAND_SPECS)
INTERNAL_OPS = frozenset(
    '_ASSIGN _IF _JMP _FOR _REPEAT _STEP _BREAK _DO _LOOP _LOOP_TEST _SELECT _CASE _ENDSELECT _DATA _TRYLIST'.split()
)

_LOOKUP_MISSING = object()

_DECLARATION_CONFLICTS = {
    'GLOBAL': ('CHARADATA', 'REF', 'CONST'),
    'CHARADATA': ('REF', 'CONST', 'GLOBAL'),
    'CONST': ('CHARADATA', 'GLOBAL', 'SAVEDATA', 'REF', 'DYNAMIC'),
    'REF': ('STATIC', 'CHARADATA', 'GLOBAL', 'SAVEDATA', 'CONST'),
}

_SPECIAL_NAMES = frozenset(
    (
        'CHARANUM',
        'LINECOUNT',
        '__INT_MAX__',
        '__INT_MIN__',
        '__LINE__',
        '__FILE__',
        '__FUNCTION__',
        'PRINTCPERLINE',
        'PRINTCLENGTH',
    )
)


def supported_command(op):
    return op in COMMAND_SPECS or op in INTERNAL_OPS


@dataclass
class Declaration:
    name: str
    dims: tuple[int, ...]
    string: bool
    flags: set[str]
    values: list[int | str]

    def make(self):
        var = Variable(
            self.name,
            self.dims,
            self.string,
            'CHARADATA' in self.flags,
            'CONST' in self.flags,
            'SAVEDATA' in self.flags,
            'GLOBAL' in self.flags,
            script_declared=True,
        )
        for i, v in enumerate(self.values):
            var.set((i,), v, True)
        return var


@dataclass
class Frame:
    function: Function
    scope: dict[str, Variable | Ref | None]
    pc: int = 0
    loops: dict = field(default_factory=dict)
    selects: dict = field(default_factory=dict)
    select_searches: set = field(default_factory=set)
    result: int | str = 0
    finished: bool = False
    entry_checked: bool = False
    method: bool = False
    call_site_location: Location | None = None
    instruction_location: Location | None = None


class VM:
    """Execution state with explicitly owned, per-instance syntax caches.

    ``internal_state.VM_CACHE_CONTRACTS`` records the additional lazy caches
    attached by argument/FORM/resource adapters. They are intentionally not
    precreated here: absence, a created empty set and a scanned-empty catalog
    are different states. Reset/save-load restore values, not loaded metadata.
    Cached plans never retain live indices, REF bindings or evaluated values.
    """
    def __init__(
        self,
        program: Program,
        data: GameData,
        console: Console | None = None,
        seed: int | None = None,
        max_steps=0,
        max_frames=4096,
        journal=None,
        expression_backend=None,
    ):
        if program.load_errors and not getattr(program, "analysis_driver", False):
            raise program.load_errors[0]
        self.program = program
        self.data = data
        self.root = data.root
        self.console = console or Console()
        self.saved_skip_print = False
        from .random1824 import EngineRandom

        self.rng = EngineRandom(seed)
        self._compat_rand = boolean(data.config.get('CompatiRAND', 'NO'))
        program_config = getattr(program, 'config', {})
        self.allow_full_space = boolean(program_config.get('SystemAllowFullSpace', 'YES'))
        self.require_character_index = boolean(data.config.get('SystemNoTarget', 'NO'))
        self.frames: list[Frame] = []
        self.steps = 0
        self.max_steps = max_steps
        self.max_frames = max_frames
        self.method_depth = 0
        self.location = None
        self.static = {}
        self.legacy = {}
        self.declarations = {}
        self.active_init = {}
        # Per-VM syntax plans: never cache values, character indices or bindings.
        self._expression_cache = {}
        self._array_index_arities = {}
        self._assignment_cache = {}
        self._loop_cache = {}
        self.expression_backend = (
            expression_backend if expression_backend is not None
            else os.environ.get('PYEMUERA_EXPRESSION_BACKEND', 'legacy')
        )
        if self.expression_backend not in ('legacy', 'closures'):
            raise ValueError('Unknown expression evaluator backend')
        self._closure_plans = None
        # Experimental selection happens only during construction. The public
        # legacy method stays live and has no experimental dispatch or alias.
        if self.expression_backend == 'closures':
            from . import expr as expression_source

            # Select once. Preinstalled evaluator replacements use the direct
            # live legacy method; selected closures never poll evaluator hooks.
            if (evaluate is expression_source._BASE_EVALUATE
                    and expression_source.evaluate is expression_source._BASE_EVALUATE):
                from .closure_entry import eval_node

                if 'eval_node' not in self.__dict__ and type(self).eval_node is VM._LEGACY_EVAL_NODE:
                    self.eval_node = eval_node.__get__(self, type(self))
        self.default_color = packed_color(data.config, 'ForeColor')
        self.default_background = packed_color(data.config, 'BackColor')
        self.default_focus = packed_color(data.config, 'FocusColor')
        self.ui = {
            'color': self.default_color,
            'bgcolor': self.default_background,
            'font': data.config.get('フォント名', 'ＭＳ ゴシック'),
            'alignment': 'LEFT',
            'redraw': 1,
            'style': 0,
            'kana': 0,
        }
        self.console.ui = self.ui
        if isinstance(self.console, Console) and not getattr(self.console, 'gui_html', False):
            from .cli_history import CliHistoryLayout

            self.console.history_layout = CliHistoryLayout(data.config)
        self.journal = journal
        self.train_context = None
        self.train_phase = None
        self.pending_train_command = None
        self.flow_state = None
        self.pending_begin = None
        self._event_depth = 0
        self.train_queue = None
        self.train_queue_index = 0
        self.train_queue_total = 0
        self.exit_reason = None
        self.saves = Saves(self)
        self.initializing_declarations = True
        try:
            self._initialize_declarations()
        except EraError as e:
            e.location = e.location or self.location
            raise
        finally:
            self.initializing_declarations = False
        from .load_arguments import compile_arguments

        compile_arguments(self)
        self._load_diagnostics_emitted = False
        self.initial = copy.deepcopy(self.data.variables)
        self.static_initial = copy.deepcopy(self.static)
        self.legacy_initial = copy.deepcopy(self.legacy)
        if journal:
            journal.bind(self)

    def tick(self):
        self.steps += 1
        if self.max_steps and self.steps > self.max_steps:
            raise EraError(
                f'Configured instruction limit exceeded ({self.max_steps}); execution stopped by --max-steps',
                self.location,
                'E_LIMIT',
            )

    def expression_node(self, text):
        node = self._expression_cache.get(text)
        if node is None:
            node = parse(self.program.expand(text), allow_full_space=self.allow_full_space,
                         rename_enabled=getattr(self.program, 'rename_enabled', None))
            terms = self.partial_index_terms(node)
            if terms:
                self._validate_index_terms(terms)
            else:
                if len(self._expression_cache) >= 131072:
                    self._expression_cache.clear()
                self._expression_cache[text] = node
        return node

    def invalidate_execution_cache(self):
        """Recheck runtime syntax/types after an embedder changes metadata.

        A changed FORM macro can invalidate a successful type check even if
        its raw text/function UID is unchanged. Recheck all operands before
        any substitution effects, matching StrForm.FromWordToken's ordering.
        This does not reload compiled instructions or resource CSV snapshots;
        a complete reload still needs a fresh Program/GameData/VM pair.
        """
        clear_syntax_caches(self)
        clear_validation_caches(self)

    def eval(self, text):
        return self.eval_node(self.expression_node(text))

    def eval_node(self, node):
        return evaluate(node, self)

    def partial_index_terms(self, node):
        terms = indexed_variable_terms(node)
        if not terms or self.initializing_declarations:
            return terms
        arities = self._array_index_arities
        if not arities:
            for name, variable in self.data.variables.items():
                rank = len(variable.dims)
                if rank > 1 or (rank == 1 and variable.character and self.require_character_index):
                    arities[name] = rank + variable.character
            for declarations in self.declarations.values():
                for declaration in declarations:
                    rank = len(declaration.dims)
                    character = 'CHARADATA' in declaration.flags
                    if rank > 1 or (rank == 1 and character and self.require_character_index):
                        count = rank + character
                        arities[declaration.name] = max(arities.get(declaration.name, 0), count)
        # A cached AST may be shared by several functions. Cache it only
        # when the index counts are sufficient in every declaring scope.
        return tuple((name, count) for name, count in terms if count < arities.get(name, 0))

    def _validate_index_terms(self, terms):
        # Parse shape only. Variable lookup errors retain their evaluation
        # position, and no index or expression operand is evaluated here.
        for name, count in terms:
            var = self.data.variables.get(name)
            if var is None:
                try:
                    var = self.lookup(name)
                except EraError as error:
                    if error.code == 'E_REFERENCE' and self.frames:
                        function = self.frames[-1].function
                        for declaration in self.declarations.get(function.uid, ()):
                            if declaration.name == name and 'REF' in declaration.flags:
                                check_multidimensional_indices(name, len(declaration.dims), False, count)
                                break
                    continue
            if var is None or var.forbidden:
                continue
            rank = len(var.dims)
            check_multidimensional_indices(
                name, rank, var.character, count,
                require_character_index=self.require_character_index,
            )

    def eval_get_value(self, text):
        """GetValue preserves a root method's actual RETURNF payload."""
        node = self.expression_node(text)
        if node[0] == 'call' and node[1] in self.program.functions:
            return self.call_expr(node[1], node[2], preserve_actual=True)
        return self.eval(text)

    # Original public entry identity, independent of later host replacements.
    _LEGACY_EVAL_NODE = eval_node

    def format(self, text):
        return render(text, self)

    def html_plain(self, text):
        from .plain_html import html_plain

        return html_plain(text)

    def args(self, text):
        return (
            [self.eval(s) if s else None for s in split_args(text)]
            if text.strip()
            else []
        )

    def lookup(self, name):
        name = name.upper()
        if '@' in name:
            base, fn = name.split('@', 1)
            if base not in {'LOCAL', 'LOCALS', 'ARG', 'ARGS'}:
                raise Unsupported(
                    'Qualified private variables other than LOCAL/LOCALS/ARG/ARGS'
                )
            if fn not in self.legacy:
                raise EraError(f'Unknown qualified function @{fn}', code='E_VARIABLE')
            var = self.legacy[fn][base]
            if var.forbidden:
                raise EraError(
                    f'{name} is disabled by VariableSize.csv',
                    code='E_VARIABLE_FORBIDDEN',
                )
            return var
        # Native valid declarations cannot shadow a global with a private or
        # LOCAL/ARG name. Keep qualified handling above; fetch the live global
        # descriptor on every access without caching its storage or metadata.
        var = self.data.variables.get(name, _LOOKUP_MISSING)
        if var is not _LOOKUP_MISSING:
            if var.forbidden:
                raise EraError(
                    f'Variable {name} is disabled by VariableSize.csv',
                    code='E_VARIABLE_FORBIDDEN',
                )
            return var
        var = self.active_init.get(name, _LOOKUP_MISSING)
        if var is not _LOOKUP_MISSING:
            if var is not None and var.forbidden:
                raise EraError(
                    f'{name} is disabled by VariableSize.csv',
                    code='E_VARIABLE_FORBIDDEN',
                )
            return var
        if self.frames:
            v = self.frames[-1].scope.get(name, _LOOKUP_MISSING)
            if v is not _LOOKUP_MISSING:
                if v is None:
                    raise EraError(
                        f'Unbound REF variable {name}', code='E_REFERENCE',
                        diagnostic_message=f'参照型変数{name}は何も参照していません',
                    )
                var = v.variable if isinstance(v, Ref) else v
                if var.forbidden:
                    raise EraError(
                        f'{name} is disabled by VariableSize.csv',
                        code='E_VARIABLE_FORBIDDEN',
                    )
                return var
        raise EraError(f'Unknown variable {name}', code='E_VARIABLE')

    def _local_binding(self, name):
        # The parser already uppercased this name and the global probe missed.
        # Live ordinary locals need just one scope probe. Never shortcut an
        # initializer, qualified name, REF (including unbound), or diagnostic.
        if self.frames and not self.active_init and '@' not in name:
            scope = self.frames[-1].scope
            if type(scope) is dict:
                local = scope.get(name)
                if type(local) is Variable and not local.forbidden:
                    return local, None
        var = self.lookup(name)
        return var, self.frames[-1].scope.get(name) if self.frames else None

    def _resolve_ref(self, node, allow_character_descriptor=False, *, allow_whole_array=False):
        if node[0] != 'var':
            raise EraError('Expected a variable reference', code='E_REFERENCE')
        name, indices = node[1], node[2]
        var = self.data.variables.get(name)
        if var is None:
            var, alias = self._local_binding(name)
        else:
            if var.forbidden:
                raise EraError(
                    f'Variable {name} is disabled by VariableSize.csv',
                    code='E_VARIABLE_FORBIDDEN',
                )
            alias = None
        if alias is not None and isinstance(alias, Ref):
            if var.character:
                raise Unsupported('REF to a character array')
            if any(alias.key):
                raise Unsupported('REF with a nonzero base index')
        rank = len(var.dims)
        no_target = var.character and self.require_character_index
        if no_target and rank < 2:
            if not indices and (not allow_whole_array or allow_character_descriptor):
                raise MissingElementIndices(name)
            check_multidimensional_indices(name, rank, True, len(indices), require_character_index=True)
        # Ordinary scalar/literal references have no evaluated operands. Keep
        # lookup and REF-base checks above this shortcut: bindings, forbidden
        # variables and shape metadata remain live on every access. Character
        # variables use the separate bounded path below or the general path.
        if not var.character:
            if not indices:
                if rank > 1 and not allow_whole_array:
                    raise MissingElementIndices(name)
                key = (0,) * rank
                if not (rank == 1 and 0 <= key[0] < var.dims[0]) and rank < 2:
                    var.validate(key)
                return var, key
            if rank == 1 and len(indices) == 1 and indices[0][0] == 'lit':
                value = indices[0][1]
                if isinstance(value, int):
                    key = (value,)
                    if not 0 <= value < var.dims[0]:
                        var.validate(key)
                    return var, key
            if rank == 1 and len(indices) == 1:
                # The common dynamic single index needs no iterator or
                # index list. Preserve the bare-name fallback boundary.
                node_index = indices[0]
                if node_index[0] == 'lit':
                    value = node_index[1]
                elif node_index[0] == 'var' and not node_index[2]:
                    try:
                        value = self.eval_node(node_index)
                    except EraError as e:
                        if e.code != 'E_VARIABLE':
                            raise
                        value = self.data.index_of(name, node_index[1], 0)
                else:
                    value = self.eval_node(node_index)
                if isinstance(value, str):
                    value = self.data.index_of(name, value, 0)
                if type(value) is not int:
                    value = integer(value)
                key = (value,)
                if not 0 <= value < var.dims[0]:
                    var.validate(key)
                return var, key
        if (
            var.character
            and rank == 1
            and len(indices) in (1, 2)
            and indices[-1][0] == 'lit'
            and isinstance(indices[-1][1], int)
        ):
            # Only a literal element index is bypassed. Capture/evaluate the
            # character index exactly once, then share all live checks below.
            if len(indices) == 1:
                character = (
                    0 if allow_character_descriptor else self.lookup('TARGET').get((0,))
                )
            else:
                node_index = indices[0]
                if node_index[0] == 'lit':
                    character = node_index[1]
                elif node_index[0] == 'var' and not node_index[2]:
                    try:
                        character = self.eval_node(node_index)
                    except EraError as e:
                        if e.code != 'E_VARIABLE':
                            raise
                        character = self.data.index_of(name, node_index[1], 0)
                else:
                    character = self.eval_node(node_index)
                if isinstance(character, str):
                    character = self.data.index_of(name, character, 0)
                if type(character) is not int:
                    character = integer(character)
            key = (character, indices[-1][1])
        else:
            if rank > 1:
                check_multidimensional_indices(name, rank, var.character, len(indices))
                if not indices and not allow_whole_array:
                    raise MissingElementIndices(name)
            total = rank + bool(var.character)
            implicit = bool(var.character and len(indices) <= rank)
            if len(indices) + implicit > total:
                raise EraError(
                    f'{name}: too many array indices', code='E_INDEX',
                    diagnostic_message=too_many_indices_message(
                        name, rank, var.character, len(indices),
                        script_declared=var.script_declared, string=var.string,
                    ),
                )
            values = []
            if implicit:
                descriptor = allow_character_descriptor or (
                    allow_whole_array and not indices and (rank > 1 or no_target)
                )
                values.append(
                    0 if descriptor else self.lookup('TARGET').get((0,))
                )
            for position, node_index in enumerate(indices):
                axis = position + implicit
                if node_index[0] == 'lit':
                    value = node_index[1]
                elif node_index[0] == 'var' and not node_index[2]:
                    try:
                        value = self.eval_node(node_index)
                    except EraError as e:
                        if e.code != 'E_VARIABLE':
                            raise
                        value = self.data.index_of(name, node_index[1], axis)
                else:
                    value = self.eval_node(node_index)
                if isinstance(value, str):
                    value = self.data.index_of(name, value, axis)
                values.append(value if type(value) is int else integer(value))
            if len(values) < total:
                values.extend((0,) * (total - len(values)))
            key = tuple(values)
        # Native CharaInt1D/CharaStr1D getters index the live character/element.
        # Rank-1 keys here already contain two integer indices; keep failures
        # on validate, and keep the descriptor-aware character_count check below.
        if not (var.character and rank == 1 and key[0] >= 0
                and 0 <= key[1] < var.dims[0]):
            var.validate(key)
        if (
            var.character
            and not allow_character_descriptor
            and not 0 <= key[0] < self.data.character_count
        ):
            raise EraError(
                f'{name}: character index {key[0]} outside 0..{self.data.character_count-1}',
                code='E_CHARACTER',
                diagnostic_message=(
                    f'キャラクタ配列変数{name}の第１引数({key[0]})は'
                    'キャラ登録番号の範囲外です'
                ),
            )
        return var, key

    def ref_node(self, node, allow_character_descriptor=False, *, allow_whole_array=False):
        var, key = self._resolve_ref(
            node, allow_character_descriptor, allow_whole_array=allow_whole_array
        )
        return Ref(var, key)

    def ref(self, text):
        return self.ref_node(self.expression_node(text))

    def get(self, name):
        return self.ref(name).get()

    def set(self, name, value):
        self.ref(name).set(value)

    def read_node(self, node):
        name = node[1]
        indices = node[2]
        if name == 'RAND':
            require_rand_index(indices, self._compat_rand)
            bound = integer(self.eval_node(indices[0])) if indices else 0
            if self._compat_rand:
                bound = abs(bound)
                return self.rng.randrange(32768) % bound if bound else 0
            if bound <= 0:
                message = f'RANDの引数に0以下の値({bound})が指定されました'
                raise EraError('RAND:n requires n > 0', code='E_ARGUMENT', diagnostic_message=message)
            return self.rng.randrange(bound)
        if name in _SPECIAL_NAMES:
            if indices:
                raise EraError(
                    f'{name} is scalar', code='E_INDEX',
                    diagnostic_message=too_many_indices_message(name, 0, False, len(indices)),
                )
            if name == 'CHARANUM':
                return self.data.character_count
            if name == 'LINECOUNT':
                return self.console.line_count
            if name == '__INT_MAX__':
                return (1 << 63) - 1
            if name == '__INT_MIN__':
                return -(1 << 63)
            if name == '__LINE__':
                return self.location.line if self.location and self.program.debug else 0
            if name == '__FILE__':
                return (
                    self.location.path if self.location and self.program.debug else ''
                )
            if name == '__FUNCTION__':
                return (
                    self.frames[-1].function.name
                    if self.frames and self.program.debug
                    else ''
                )
            if name == 'PRINTCPERLINE':
                return max(1, int(self.data.config.get('PRINTCを並べる数', '3')))
            return max(1, int(self.data.config.get('PRINTCの文字数', '25')))
        if not indices:
            # Scalar reads need neither a Ref nor the resolver's return pair.
            # Bindings and shape stay live, including zero-base REF aliases.
            var = self.data.variables.get(name)
            if var is None:
                var, alias = self._local_binding(name)
            else:
                if var.forbidden:
                    raise EraError(
                        f'Variable {name} is disabled by VariableSize.csv',
                        code='E_VARIABLE_FORBIDDEN',
                    )
                alias = None
            if var is not None and not var.character:
                if alias is not None and isinstance(alias, Ref) and any(alias.key):
                    raise Unsupported('REF with a nonzero base index')
                rank = len(var.dims)
                # Native Int1D/Str1D getters index array[0] directly (VariableToken.cs).
                # Live rank1 and positive length make the builtin zero index valid.
                # Empty/negative dimensions and other ranks keep original validation.
                if rank == 1 and var.dims[0] > 0:
                    return var.values.get((0,), var.default)
                if rank > 1:
                    raise MissingElementIndices(name)
                key = (0,) if rank == 1 else (0,) * rank
                var.validate(key)
                return var.values.get(key, var.default)
        # A read has no Ref lifetime. Validate once, then read sparse storage.
        var, key = self._resolve_ref(node)
        return var.values.get(key, var.default)

    def _declaration(self, text, private=False):
        directive = text.split(None, 1)
        if len(directive) != 2:
            raise EraError('Missing declaration name', code='E_DECLARATION')
        string = directive[0].upper() == '#DIMS'
        rest = directive[1].strip()
        flags = set()
        known = {'CONST', 'DYNAMIC', 'STATIC', 'REF', 'SAVEDATA', 'GLOBAL', 'CHARADATA'}
        while rest.split(None, 1)[0].upper() in known:
            parts = rest.split(None, 1)
            flag = parts[0].upper()
            rest = parts[1] if len(parts) > 1 else ''
            rest = rest.lstrip()
            if flag in ('DYNAMIC', 'STATIC'):
                if not private:
                    raise EraError(f'広域変数の宣言に{flag}キーワードは指定できません', code='E_DECLARATION')
                if 'CHARADATA' in flags or (flag == 'DYNAMIC' and 'CONST' in flags):
                    previous = 'CHARADATA' if 'CHARADATA' in flags else 'CONST'
                    raise EraError(f'{flag}と{previous}キーワードは同時に指定できません', code='E_DECLARATION')
                if flag in flags:
                    raise EraError(f'{flag}キーワードが二重に指定されています', code='E_DECLARATION')
                if flags & {'DYNAMIC', 'STATIC'}:
                    raise EraError('STATICとDYNAMICキーワードは同時に指定できません', code='E_DECLARATION')
                if flag == 'STATIC' and 'REF' in flags:
                    raise EraError('STATICとREFキーワードは同時に指定できません', code='E_DECLARATION')
            if private and flag in ('CHARADATA', 'SAVEDATA'):
                raise LocalPersistenceDeclarationError(flag)
            if private and flag == 'GLOBAL':
                raise EraError(f'ローカル変数の宣言に{flag}キーワードは指定できません', code='E_DECLARATION')
            # UserDefinedVariable checks each keyword as it is read,
            # before evaluating the declaration's dimensions or initializer.
            conflicts = _DECLARATION_CONFLICTS.get(flag, ())
            for previous in conflicts:
                if previous in flags:
                    message = f'{flag}と{previous}キーワードは同時に指定できません'
                    if not private and {flag, previous} == {'REF', 'CHARADATA'}:
                        raise HeaderDeclarationError(message, code='E_DECLARATION')
                    raise EraError(message, code='E_DECLARATION')
            if flag in ('CHARADATA', 'CONST', 'REF') and flag in flags:
                if flag == 'CHARADATA':
                    raise HeaderDeclarationError('CHARADATAキーワードが二重に指定されています', code='E_DECLARATION')
                raise EraError(f'{flag}キーワードが二重に指定されています', code='E_DECLARATION')
            if not rest:
                raise EraError('Missing declaration name', code='E_DECLARATION')
            if flag == 'SAVEDATA':
                if 'REF' in flags:
                    raise EraError(
                        'SAVEDATAとREFキーワードは同時に指定できません',
                        code='E_DECLARATION',
                    )
                if 'CONST' in flags:
                    raise EraError(
                        'SAVEDATAとCONSTキーワードは同時に指定できません',
                        code='E_DECLARATION',
                    )
                if 'SAVEDATA' in flags:
                    raise HeaderDeclarationError(
                        'SAVEDATAキーワードが二重に指定されています',
                        code='E_DECLARATION',
                    )
            flags.add(flag)
        assign = find_assignment(rest)
        if assign:
            head, op, value = assign
            if op != '=':
                raise EraError(
                    'Declaration initializer requires =', code='E_DECLARATION'
                )
            # ReduceArguments stops at EOL after a final comma. Interior
            # missing operands are still rejected by UserDefinedVariable.
            initializers = []
            # UserDefinedVariable rejects a character initializer before
            # parsing its terms, after checking the explicit dimensions.
            if not flags & {'CHARADATA', 'REF'}:
                initializers = split_args(value)
                if initializers and not initializers[-1]:
                    initializers.pop()
                if not initializers or any(not x for x in initializers):
                    raise EraError(
                        'Array initializer cannot be omitted', code='E_DECLARATION'
                    )
        else:
            head = rest
            initializers = []
        parts = split_args(head)
        name = parts[0].upper()
        if not IDENT.fullmatch(name) or '@' in name:
            raise EraError(f'Invalid variable name {name}', code='E_DECLARATION')
        if not private and flags & {'DYNAMIC', 'REF'}:
            raise Unsupported('Global DYNAMIC / REF declarations')
        size_error = EraError if private else HeaderDeclarationError
        if 'REF' in flags:
            from .constant_ast import validate_declaration_constant

            for expression in parts[1:]:
                if not expression:
                    continue
                try:
                    node = self.expression_node(expression)
                    validate_declaration_constant(self, node, self.eval_node)
                    size = integer(self.eval_node(node))
                except EraError as exc:
                    raise ReferenceDeclarationError(
                        'カンマの後に有効な定数式が指定されていません', code='E_DECLARATION'
                    ) from exc
                if size != 0:
                    raise ReferenceDeclarationError(
                        '参照型変数にはサイズを指定できません(サイズを省略するか0を指定してください)',
                        code='E_DECLARATION',
                    )
            if assign:
                raise ReferenceDeclarationError(
                    'REF cannot have an initializer',
                    code='E_DECLARATION',
                    diagnostic_message='参照型変数には初期値を設定できません',
                )
            dims = (0,) * max(1, len(parts) - 1)
            if len(dims) > 3:
                raise ReferenceDeclarationError(
                    '4次元以上の配列変数を宣言することはできません', code='E_DECLARATION'
                )
        else:
            sizes = []
            for expression in parts[1:]:
                size = integer(self.eval(expression))
                if not 1 <= size <= 1_000_000:
                    raise size_error('ユーザー定義変数のサイズは1以上1000000以下でなければなりません', code='E_DECLARATION')
                sizes.append(size)
            dims = tuple(sizes) or (max(1, len(initializers)),)
            if 'CHARADATA' in flags:
                if assign:
                    if len(dims) > 1:
                        raise HeaderDeclarationError('多次元変数には初期値を設定できません', code='E_DECLARATION')
                    raise HeaderDeclarationError('キャラ型変数には初期値を設定できません', code='E_DECLARATION')
                if len(dims) > 2:
                    raise HeaderDeclarationError('3次元以上のキャラ型変数を宣言することはできません', code='E_DECLARATION')
            if not 1 <= len(dims) <= 3:
                raise EraError(
                    f'Invalid dimensions of {name}: {dims}', code='E_DECLARATION'
                )
        if initializers and len(dims) != 1:
            raise EraError('多次元変数には初期値を設定できません', code='E_DECLARATION')
        if len(initializers) > dims[0]:
            raise EraError('初期値の数が配列のサイズを超えています', code='E_DECLARATION')
        if 'CONST' in flags:
            if not initializers:
                raise EraError('CONSTキーワードが指定されていますが初期値が設定されていません', code='E_DECLARATION')
            if len(initializers) != dims[0]:
                raise EraError('定数の初期値の数が配列のサイズと一致しません', code='E_DECLARATION')
        vals = []
        for expression in initializers:
            node = self.expression_node(expression)
            if 'CONST' in flags and not self.data.analysis_mode:
                from .constant_ast import validate_declaration_constant

                validate_declaration_constant(self, node, self.eval_node)
            value = self.eval_node(node)
            if isinstance(value, str) != string:
                raise EraError('変数の型と初期値の型が一致していません', code='E_TYPE')
            vals.append(value)
        if 'REF' not in flags and math.prod(dims) > 1_000_000:
            raise size_error('ユーザー定義変数のサイズは1以上1000000以下でなければなりません', code='E_DECLARATION')
        if (
            'SAVEDATA' in flags
            and self.data.config.get('SystemSaveInBinary', 'NO').upper() != 'YES'
        ):
            if string and len(dims) > 1:
                raise HeaderDeclarationError(
                    '文字列型の多次元配列変数にSAVEDATAフラグを付ける場合には「バイナリ型セーブ」オプションが必須です',
                    code='E_DECLARATION',
                )
            if 'CHARADATA' in flags:
                raise CharacterSaveDeclarationError(
                    'キャラ型変数にSAVEDATAフラグを付ける場合には「バイナリ型セーブ」オプションが必須です',
                    code='E_DECLARATION',
                )
        return Declaration(name, dims, string, flags, vals)

    def _private_declaration(self, line):
        """Parse before registration; the analysis loader may discard a bad # line."""
        declaration = self._declaration(line.text, True)
        if (
            declaration.name in self.active_init
            or declaration.name in self.data.variables
        ):
            raise EraError(
                f'Variable collision {declaration.name}', line.location, 'E_DUPLICATE'
            )
        return declaration

    def _initialize_declarations(self):
        # Resolve declarations in stable passes so cross-header constants need not be ordered.
        pending = list(self.program.globals)
        while pending:
            later = []
            errors = []
            first_character_save_error = None
            additional_locations = []
            progress = False
            for line in pending:
                self.location = line.location
                try:
                    d = self._declaration(line.text)
                except CharacterSaveDeclarationError as error:
                    if first_character_save_error is None:
                        error.location = error.location or line.location
                        first_character_save_error = error
                    else:
                        additional_locations.append(error.location or line.location)
                    continue
                except EraError as e:
                    if e.code in {'E_VARIABLE', 'E_SYMBOL'}:
                        later.append(line)
                        errors.append(e)
                        continue
                    if first_character_save_error is not None:
                        break
                    e.location = e.location or line.location
                    raise
                if d.name in self.data.variables:
                    if first_character_save_error is not None:
                        break
                    raise EraError(
                        f'Duplicate variable {d.name}', line.location, 'E_DUPLICATE'
                    )
                self.data.variables[d.name] = d.make()
                progress = True
            if first_character_save_error is not None:
                first_character_save_error.additional_locations = tuple(additional_locations)
                raise first_character_save_error
            if later and not progress:
                errors[0].location = later[0].location
                raise errors[0]
            pending = later
        for funcs in self.program.functions.values():
            for f in funcs:
                self.location = f.location
                if f.name not in self.legacy:
                    scope = {}
                    for name, size in [
                        ('LOCAL', 1000),
                        ('LOCALS', 100),
                        ('ARG', 1000),
                        ('ARGS', 100),
                    ]:
                        dim = self.data.sizes.get(name, (size,))[0]
                        custom = (
                            f.local_size
                            if name == 'LOCAL'
                            else f.locals_size if name == 'LOCALS' else ''
                        )
                        if custom:
                            dim = integer(self.eval(custom))
                        disabled = self.data.sizes.get(name, (size,))[0] < 0
                        if disabled:
                            dim = 0
                        if not disabled and not 1 <= dim <= 1_000_000:
                            raise EraError(
                                f'Invalid {name} size', f.location, 'E_DECLARATION'
                            )
                        scope[name] = Variable(
                            name, (dim,), name in {'LOCALS', 'ARGS'}, forbidden=disabled
                        )
                    for parameter in f.parameters:
                        ass = find_assignment(parameter)
                        lhs = ass[0] if ass else parameter
                        m = re.fullmatch(r'(ARGS?)\s*:\s*(\d+)', lhs.strip(), re.I)
                        if m:
                            v = scope[m[1].upper()]
                            needed = int(m[2]) + 1
                            if needed > 1_000_000:
                                raise EraError('ARG size limit', f.location, 'E_LIMIT')
                            if not v.forbidden:
                                v.dims = (max(v.dims[0], needed),)
                    self.legacy[f.name] = scope
                self.static[f.uid] = {}
                self.declarations[f.uid] = []
                self.active_init = {**self.legacy[f.name]}
                try:
                    for line in f.declarations:
                        self.location = line.location
                        try:
                            d = self._private_declaration(line)
                        except (ReferenceDeclarationError, LocalPersistenceDeclarationError) as error:
                            from .load_registration import register

                            register(self.program, line, error)
                            continue
                        if d is None:
                            continue
                        self.declarations[f.uid].append(d)
                        if 'REF' in d.flags:
                            v = None
                        else:
                            v = d.make()
                        self.active_init[d.name] = v
                        if not d.flags & {'DYNAMIC', 'REF'}:
                            self.static[f.uid][d.name] = v
                finally:
                    self.active_init = {}
        self.location = None

    def _capture_arguments(self, f, actuals, declmap):
        """Resolve actuals left to right in caller scope, before a frame exists.

        REF parameters capture a live array descriptor; others capture values.
        A failed actual evaluation preserves prior effects and caller location.
        Defaults are deliberately deferred until the callee scope is active.
        """
        captured = []
        for position, (p, node) in enumerate(zip(f.parameters, actuals), 1):
            ass = find_assignment(p)
            lhs = ass[0] if ass else p
            target = parse(lhs)
            d = declmap.get(target[1]) if target[0] == 'var' else None
            if node is None or node[0] == 'missing':
                captured.append(None)
            elif d and 'REF' in d.flags:
                if node[0] != 'var':
                    raise EraError('Expected a variable reference', code='E_REFERENCE')
                var = self.lookup(node[1])
                if var.character:
                    raise Unsupported('REF requires a complete non-character array')
                from .function_resolution import reference_argument_mismatch

                if error := reference_argument_mismatch(f, position, var, d):
                    raise error
                if node[2] and self.frames:
                    from .load_arguments import StaticContext

                    # Native Restructure validates constant indices. The
                    # non-character transporter then takes Identifier.GetArray
                    # without evaluating the indices or applying an offset.
                    context = StaticContext(self, self.frames[-1].function)
                    context.infer(node)
                    context.reduce(node)
                captured.append(Ref(var, (0,) * len(var.dims)))
            else:
                captured.append(self.eval_node(node))
        return captured

    def _bind_parameters(self, frame, declmap, captured):
        """Bind captured actuals/defaults in the installed callee scope.

        Writes are sequential and are not rolled back on a later error. The
        owning _new_frame removes only the failed frame, not earlier writes.
        """
        f = frame.function
        scope = frame.scope
        for i, p in enumerate(f.parameters):
            ass = find_assignment(p)
            lhs = ass[0] if ass else p
            default = ass[2] if ass else None
            target = parse(lhs)
            d = declmap.get(target[1]) if target[0] == 'var' else None
            value = captured[i] if i < len(captured) else None
            if d and 'REF' in d.flags:
                if not isinstance(value, Ref):
                    raise EraError(f'Missing REF argument {d.name}', code='E_REFERENCE')
                scope[d.name] = value
                continue
            ref = self.ref_node(target)
            if value is None:
                if default is not None:
                    value = self.eval(default)
                elif (
                    target[0] == 'var' and target[1] in {'ARG', 'ARGS'}
                ) or d is not None:
                    # src1824 assigns implicit 0/"" defaults to ARG/ARGS
                    # and private-variable parameters at function-load time.
                    value = '' if ref.variable.string else 0
                elif (
                    self.program.config.get(
                        'ユーザー関数の全ての引数の省略を許可する', 'NO'
                    ).upper()
                    == 'YES'
                ):
                    value = '' if ref.variable.string else 0
                else:
                    raise EraError(
                        f'@{f.name}: argument {i+1} cannot be omitted',
                        code='E_ARGUMENT',
                    )
            if ref.variable.string and isinstance(value, int):
                if (
                    self.program.config.get(
                        'ユーザー関数の引数に自動的にTOSTRを補完する', 'NO'
                    ).upper()
                    == 'YES'
                ):
                    value = str(value)
                else:
                    raise EraError(
                        f'@{f.name}: integer argument {i+1} cannot be converted to string',
                        code='E_TYPE',
                    )
            ref.set(value)

    def _new_frame(self, f, actuals=None, method=False):
        """Capture caller arguments, install scope, bind, then notify journal.

        Frame-limit checks stay after actual evaluation and scope allocation.
        Binding failure pops this frame while keeping prior storage effects.
        """
        if f.parameter_error is not None:
            raise EraError('ロード時に解析に失敗した関数が呼び出されました', code='E_FUNCTION')
        actuals = actuals or []
        if len(actuals) > len(f.parameters):
            raise EraError(f'@{f.name}: too many arguments', code='E_ARGUMENT')
        # Capture caller values / references before switching the active frame.
        declmap = {d.name: d for d in self.declarations[f.uid]}
        captured = self._capture_arguments(f, actuals, declmap)
        scope = {**self.legacy[f.name], **self.static[f.uid]}
        for d in self.declarations[f.uid]:
            if 'DYNAMIC' in d.flags:
                scope[d.name] = d.make()
            if 'REF' in d.flags:
                scope[d.name] = None
        frame = Frame(
            f,
            scope,
            method=method,
            result='' if 'FUNCTIONS' in f.attributes else 0,
            call_site_location=self.location,
        )
        if len(self.frames) >= self.max_frames:
            raise EraError('Call-stack budget exceeded', code='E_LIMIT')
        self.frames.append(frame)
        try:
            self._bind_parameters(frame, declmap, captured)
        except BaseException:
            self.frames.pop()
            raise
        if self.journal:
            self.journal.enter(frame)
        return frame

    def _function_group(self, name, caller=None, op=None):
        return self.program.functions.get(name)

    def function(self, name):
        fs = self._function_group(name.upper())
        if not fs:
            raise EraError(f'Unknown function @{name}', code='E_FUNCTION')
        return fs[0]

    def call(self, name, values=None, optional=False):
        if name.upper() not in self.program.functions:
            if optional:
                return 0
            raise EraError(f'Unknown function @{name}', self.location, 'E_FUNCTION')
        f = self.function(name)
        depth = len(self.frames)
        frame = self._new_frame(f, [('lit', v) for v in (values or [])])
        self._run_until(depth)
        return frame.result

    def event(self, name):
        result = 0
        self._event_depth += 1
        try:
            for group in self.program.event_groups(name):
                for f in group:
                    depth = len(self.frames)
                    frame = self._new_frame(f)
                    self._run_until(depth)
                    result = frame.result
                    if 'SINGLE' in f.attributes and result == 1:
                        break
        finally:
            self._event_depth -= 1
        self.complete_begin()
        return result

    def complete_begin(self):
        # ProcessState.Return applies a pending BEGIN only at the outermost
        # return address. EVENTSHOP defers it through the autosave dispatch.
        if (
            self.pending_begin is not None
            and not self.frames
            and not self._event_depth
            and self.train_phase != 'EVENTSHOP'
        ):
            state, self.pending_begin = self.pending_begin, None
            raise FlowSignal(state)

    def call_expr(self, name, nodes, *, preserve_actual=False):
        from .function_resolution import resolve_expression_method

        f = resolve_expression_method(self.program.functions, name, builtins.NAMES)
        if f is None:
            return builtins.call(self, name, nodes)
        if self.initializing_declarations:
            raise Unsupported(
                'User-defined functions in declaration initializers; only built-in expressions are supported'
            )
        if not f.attributes & {'FUNCTION', 'FUNCTIONS'}:
            raise EraError(f'@{name} is not #FUNCTION/#FUNCTIONS', code='E_FUNCTION')
        self.method_depth += 1
        depth = len(self.frames)
        try:
            if self.method_depth > 64:
                raise EraError(
                    'Expression-function nesting budget exceeded', code='E_LIMIT'
                )
            frame = self._new_frame(f, list(nodes), method=True)
            self._run_until(depth)
            if preserve_actual:
                return frame.result
            if 'FUNCTIONS' in f.attributes:
                return frame.result if isinstance(frame.result, str) else ''
            return frame.result if isinstance(frame.result, int) else 0
        except BaseException:
            # _run_until has already captured the callee's position and stack.
            # Process.GetValue's finally releases private dynamic scope; never
            # restore the caller position on this exceptional path.
            self._unwind_frames(depth)
            raise
        finally:
            self.method_depth -= 1

    def _finish(self, values=None, method=False):
        frame = self.frames[-1]
        ismethod = bool(frame.function.attributes & {'FUNCTION', 'FUNCTIONS'})
        if method != ismethod:
            raise EraError(
                'RETURNF required in methods; RETURN required in normal functions',
                code='E_RETURN',
            )
        if method:
            value = (
                values[0]
                if values
                else '' if 'FUNCTIONS' in frame.function.attributes else 0
            )
        else:
            values = values or [0]
            for i, v in enumerate(values):
                self.data.variables['RESULT'].set((i,), integer(v))
            value = values[0]
        self._return_frame(value)

    def _return_frame(self, value):
        frame = self.frames[-1]
        frame.result = value
        frame.finished = True
        if hasattr(frame, 'tail_parent'):
            frame.tail_parent.result = value
            frame.tail_parent.finished = True
        self.frames.pop()
        # Process.State.Return/ReturnF restore the saved return address only on
        # successful return. Exceptions inside the callee keep its instruction.
        self.location = frame.call_site_location
        self.complete_begin()

    def _diagnostic_stack(self, *, internal=False):
        stack = deque(maxlen=32)
        for frame in self.frames[-32:]:
            stack.extend(getattr(frame, 'jump_sites', ()))
            pos = frame.instruction_location if internal else None
            if not internal and frame.function.code:
                index = max(0, min(frame.pc - 1, len(frame.function.code) - 1))
                current = frame.function.code[index]
                pos = current.location
                if current.op == '_LOOP_TEST':
                    # The step limit uses the original instruction line. Once evaluation
                    # begins, its caller is the reached WEND or CONTINUE.
                    pos = frame.instruction_location or pos
            pos = pos or frame.function.location
            stack.append((frame.function.name, frame.function.location.path, pos.line))
        return [dict(function=name, file=path, line=line) for name, path, line in stack]

    def _run_until(self, depth):
        """Run frames to depth, capturing ERB diagnostics before unwinding.

        Advance PC before ticking/journaling/execution. EraError uses the
        advanced PC for its stack; unexpected Python errors use the recorded
        instruction location. Restore the caller location only after success.
        """
        return_location = self.location
        try:
            while len(self.frames) > depth:
                frame = self.frames[-1]
                if not frame.entry_checked:
                    frame.entry_checked = True
                    entry_error = getattr(frame.function, 'entry_error', None)
                    if entry_error is not None:
                        raise EraError(
                            entry_error.message,
                            entry_error.location,
                            entry_error.code,
                            diagnostic_message=entry_error.diagnostic_message,
                        )
                if frame.pc >= len(frame.function.code):
                    # Source NullLine / next function label -> ReturnF(null)
                    # in a method: default 0/empty string, preserving RESULT.
                    self._finish(
                        method=bool(
                            frame.function.attributes & {'FUNCTION', 'FUNCTIONS'}
                        )
                    )
                    continue
                ins = frame.function.code[frame.pc]
                pc = frame.pc
                frame.pc += 1
                frame.instruction_location = ins.location
                self.location = ins.location
                self.tick()
                if self.journal:
                    self.journal.instruction(frame, ins)
                if ins.argument_error is not None:
                    if skip_search_error(frame, ins):
                        continue
                    # ArgumentParser marks the line, not the whole game, as
                    # erroneous.  Entering it later raises before side effects.
                    error = ins.argument_error
                    raise EraError(
                        error.message,
                        ins.location,
                        error.code,
                        diagnostic_message=error.diagnostic_message,
                    )
                self.execute(frame, ins, pc)
        except EraError as e:
            if e.location is None:
                e.location = self.location
            if not e.era_stack:
                e.era_stack = self._diagnostic_stack()
            raise
        except (FlowSignal, QuitSignal, TrainRequest):
            raise
        except Exception as e:
            err = InternalError(e, self.location)
            err.era_stack = self._diagnostic_stack(internal=True)
            raise err from e
        else:
            # Also covers host-level calls/events with no remaining caller frame.
            self.location = return_location

    def _end_loop(self, frame, start):
        loop = frame.loops.pop(start, None)
        # COUNT is the ordinary shared counter. It is not restored after a REPEAT.

    def _case(self, value, text):
        from .text import split_case_args

        for condition in split_case_args(text):
            plan = parse_case_condition(self.program.expand(condition))
            if plan[0] == 'is':
                if apply_binary(plan[1], value, self.eval_node(plan[2])):
                    return True
            elif plan[0] == 'range':
                if case_range_le(self.eval_node(plan[1]), value) and case_range_le(
                    value, self.eval_node(plan[2])
                ):
                    return True
            elif apply_binary('==', value, self.eval_node(plan[1])):
                return True
        return False

    def _call_instruction(self, frame, op, text, jump=-1):
        from .call_syntax import parse_call, is_statement_call

        form = 'FORM' in op
        expanded = text if form else self.program.expand(text)
        if is_statement_call(op):

            def bind_subname(node):
                # Only invalid identifier subnames need descriptor binding.
                # Normal CALL arguments retain their existing evaluation path.
                from .load_arguments import StaticContext

                return StaticContext(self, frame.function).infer(node)

            syntax = parse_call(expanded, form, bind_subname)
            name = (
                (self.format(syntax.target) if form else syntax.target).strip().upper()
            )
            nodes = [
                self.expression_node(term) if term else ('missing',)
                for term in syntax.arguments
            ]
        else:
            parts = split_dynamic_call(text) if form else split_args(expanded)
            if not parts:
                raise EraError('Missing call target', code='E_ARGUMENT')
            name = (self.format(parts[0]) if form else parts[0]).strip().upper()
            nodes = [
                self.expression_node(term) if term else ('missing',)
                for term in parts[1:]
            ]
        isgoto = 'GOTO' in op
        targets = None if isgoto else self._function_group(name, frame.function, op)
        exists = name in frame.function.labels if isgoto else bool(targets)
        if not exists:
            if op.startswith('TRY'):
                # GOTO_Instruction returns at an unresolved constant label.
                # Only a failed dynamic lookup transfers control to CATCH.
                if isgoto and jump >= 0:
                    if not form:
                        return False
                    from .call_syntax import constant_form_name
                    from .load_reachability import constant_resolver

                    if constant_form_name(
                        parts[0], self.program.functions,
                        constant_resolver(self.program, frame.function),
                        getattr(self.program, 'load_form_methods', None),
                        config=self.program.config,
                        debug=self.program.debug,
                    ) is not None:
                        return False
                if jump >= 0:
                    frame.pc = jump
                return False
            raise EraError(
                f'Unknown {"label $" if isgoto else "function @"}{name}',
                code='E_FUNCTION',
                diagnostic_message=(
                    f'指定されたラベル名"${name}"は現在の関数内に存在しません'
                    if isgoto
                    else ('式中関数' if op.endswith('F') else '関数')
                    + '"@'
                    + name
                    + '"が見つかりません'
                ),
            )
        if isgoto:
            if nodes:
                raise EraError('GOTO does not take arguments', code='E_ARGUMENT')
            frame.pc = frame.function.labels[name]
            return True
        iscallf = op.endswith('F')
        f = targets[0]
        ismethod = bool(f.attributes & {'FUNCTION', 'FUNCTIONS'})
        if iscallf:
            if not ismethod:
                raise EraError('CALLF requires #FUNCTION/#FUNCTIONS', code='E_FUNCTION')
            self.call_expr(name, nodes)
            return True
        self.program.check_event_call(name)
        if ismethod:
            raise EraError('Use CALLF for #FUNCTION/#FUNCTIONS', code='E_FUNCTION')
        child = self._new_frame(f, nodes)
        if 'JUMP' in op:
            # Tail call: transfer the result back to the same caller.
            frame.finished = True
            # Native retains the jump's return address for diagnostics. Transfer
            # only the bounded location history; do not retain discarded scopes.
            sites = getattr(frame, 'jump_sites', None)
            if sites is None:
                sites = deque(maxlen=31)
            pos = frame.instruction_location or frame.function.location
            sites.append((frame.function.name, pos.path, pos.line))
            child.jump_sites = sites
            del self.frames[-2]
            child.tail_parent = getattr(frame, 'tail_parent', frame)
            child.call_site_location = frame.call_site_location
        return True

    def _assignment(self, text):
        plan = self._assignment_cache.get(text)
        if plan is None:
            raw = text.rstrip()
            if raw.startswith(('++', '--')):
                if ',' in raw and len(split_args(raw)) > 1:
                    raise EraError("代入文の左辺に余分な','があります", code='E_SYNTAX')
                node = self.expression_node(raw)
                if node[0] != 'inc':
                    raise EraError('Invalid prefix assignment', code='E_SYNTAX')
                plan = ['step', node[1], node[2], None]
            elif raw.endswith(('++', '--')) and find_assignment(raw) is None:
                plan = [
                    'step',
                    self.expression_node(raw[:-2]),
                    1 if raw.endswith('++') else -1,
                    None,
                ]
            else:
                if self.allow_full_space:
                    found = find_assignment(raw)
                else:
                    # Keep U+3000 in the original RHS, including at its edges.
                    found = find_assignment(text, preserve_rhs=True)
                if not found:
                    raise EraError('Invalid assignment', code='E_SYNTAX')
                lhs, op, rhs = found
                if ';' in rhs:
                    rhs = strip_comment(rhs, debug=self.program.debug)
                # ReduceArguments accepts a final separator after the compound operand.
                if op not in ('=', "'="):
                    if not self.allow_full_space:
                        rhs = strip_except_full_space(rhs)
                    if rhs.endswith(','):
                        rhs = rhs[:-1].rstrip() if self.allow_full_space else strip_except_full_space(rhs[:-1])
                plan = [op, self.expression_node(lhs), rhs, None]
            # Keep a shared plan only if the left side also parses in every
            # scope. In particular a matching name can be 1D in one function
            # and 2D in another.
            if not self.partial_index_terms(plan[1]):
                if len(self._assignment_cache) >= 65536:
                    self._assignment_cache.clear()
                self._assignment_cache[text] = plan
        op, lhs, rhs, nodes = plan
        if op == 'step':
            if lhs[0] != 'var':
                raise EraError('代入文の左辺に変数以外を指定することはできません', code='E_REFERENCE')
            check_increment_target(self.lookup(lhs[1]), rhs, False, statement=True)
            ref = self.ref_node(lhs)
            ref.set(i64(integer(ref.get()) + rhs))
            return
        # SP_SET knows the destination's type without evaluating its indices.
        # SET_Instruction evaluates its source term before SetValue resolves LHS.
        if lhs[0] != 'var':
            raise EraError('Expected a variable reference', code='E_REFERENCE')
        variable = self.lookup(lhs[1])
        # SP_SET rejects a constant destination before touching either its indices or the RHS.
        if variable.readonly and not (self.frames and isinstance(self.frames[-1].scope.get(lhs[1]), Ref)):
            raise EraError('代入文の左辺に変更できない変数を指定することはできません', code='E_TYPE')
        if op == '=' and variable.string:
            # Rescan only a live string destination; numeric plans stay unchanged.
            # Trim boundary literal segments after decoding, not substituted values.
            rhs = find_assignment(text, preserve_rhs=True)[2]
            value = render(rhs, self, trim_edges=True)
            self.ref_node(lhs).set(value)
            return
        if op in ('=', "'="):
            if nodes is None:
                nodes = tuple(split_assignment_values(
                    rhs, allow_full_space=self.allow_full_space,
                    rename_enabled=getattr(self.program, 'rename_enabled', None),
                ))
                if '' in nodes:
                    from .assignment1824 import restructure, rhs_omission_error, rhs_type_diagnostic

                    # ReduceArguments parses the whole list before SP_SET checks
                    # for holes, without evaluating any of the operands.
                    sources = [
                        self.expression_node(expression) if expression else None
                        for expression in nodes
                    ]
                    for index, source in enumerate(sources):
                        if source is None:
                            raise rhs_omission_error(first=index == 0)
                        if source[0] == 'lit' and variable.string != isinstance(source[1], str):
                            raise EraError(
                                'Invalid assignment type/readonly destination', code='E_TYPE',
                                diagnostic_message=rhs_type_diagnostic(variable.string),
                            )
                        # A prior constant term can fault during Restructure.
                        restructure(source, self)
                plan[3] = nodes
            if len(nodes) == 1:
                value = self.eval(nodes[0])
                if variable.string != isinstance(value, str):
                    from .assignment1824 import rhs_type_diagnostic

                    raise EraError(
                        'Invalid assignment type/readonly destination', code='E_TYPE',
                        diagnostic_message=rhs_type_diagnostic(variable.string),
                    )
                ref = self.ref_node(lhs)
                # ref_node checks the live key; Ref.set retains write-time validation.
                if ref.variable.readonly or ref.variable.string != isinstance(
                    value, str
                ):
                    raise EraError(
                        'Invalid assignment type/readonly destination', code='E_TYPE'
                    )
                ref.set(value)
                return
            # A partial array term invalidates the parsed assignment. Keep
            # the prior per-value evaluation order for other syntax errors.
            try:
                for expression in nodes:
                    self.expression_node(expression)
            except (PartialArrayIndices, UnexpectedFullWidthSpace):
                raise
            except EraError:
                pass
            vals = [self.eval(x) for x in nodes]
            ref = self.ref_node(lhs)
            refs = [ref.shifted(i) if i else ref for i in range(len(vals))]
            for rr, value in zip(refs, vals):
                if rr.variable.readonly or rr.variable.string != isinstance(value, str):
                    raise EraError(
                        'Invalid assignment type/readonly destination', code='E_TYPE'
                    )
            # VariableToken.SetValue(array) writes sequentially. If a later
            # element exceeds the array, earlier writes survive the exception.
            from .array_diagnostics import write_many

            write_many(refs, vals)
        else:
            if variable.string and op not in ('+=', '*='):
                from .assignment1824 import INVALID_STRING_OPERATOR

                raise EraError(
                    'Integer required, got str', code='E_TYPE',
                    diagnostic_message=INVALID_STRING_OPERATOR,
                )
            try:
                source = self.expression_node(rhs)
            except EraError as exc:
                if not variable.string and exc.diagnostic_message == "構文解釈中に予期しない記号','を発見しました":
                    from .assignment1824 import COMPOUND_MULTIPLE_VALUES

                    # This RHS already had its optional final comma removed.
                    # Keep parser failures in the remaining operands ahead of
                    # the argument builder's count check.
                    values = split_args(
                        rhs, allow_full_space=self.allow_full_space,
                        rename_enabled=getattr(self.program, 'rename_enabled', None),
                    )
                    if len(values) > 1:
                        for expression in values[1:]:
                            if expression:
                                self.expression_node(expression)
                        exc.diagnostic_message = COMPOUND_MULTIPLE_VALUES
                raise
            if not variable.string and source[0] == 'lit' and isinstance(source[1], str):
                from .assignment1824 import rhs_type_diagnostic

                raise EraError(
                    'Integer required, got str', code='E_TYPE',
                    diagnostic_message=rhs_type_diagnostic(False),
                )
            if not variable.string and op in ('+=', '-='):
                from .assignment1824 import restructure

                source = restructure(source, self)
                if source[0] == 'lit':
                    # ArgumentBuilder AddConst -> VariableTerm.PlusValue: one
                    # index resolution shared by the read and write.
                    delta = integer(source[1])
                    delta = delta if op == '+=' else i64(-delta)
                    ref = self.ref_node(lhs)
                    ref.set(i64(integer(ref.get()) + delta))
                    return
            # All other compound paths are lowered to a binary source term.
            # Its read resolves LHS once; SetValue resolves it again afterward.
            # / and % retain OperatorMethod's RHS-first/zero-check behavior.
            # Retain syntax only; restructure and destination checks above
            # still run on every operation. Fresh folded children invalidate it.
            lowered = plan[3]
            if (lowered is None or lowered[2] is not lhs
                    or lowered[3] is not source):
                lowered = ('binary', op[:-1], lhs, source)
                plan[3] = lowered
            value = self.eval_node(lowered)
            self.ref_node(lhs).set(value)

    def _execute_loop(self, frame, ins, pc):
        """Execute compiler loop primitives; mutate counters before control PC.

        FOR stores the start value before evaluating end and step. REPEAT
        resets shared COUNT before evaluating its bound. BREAK increments the active counter;
        ending a loop does not restore COUNT. Int64 step wrapping is preserved.
        """
        op, arg = ins.op, ins.arg
        if op in {'_FOR', '_REPEAT'}:
            if op == '_FOR':
                args = self._loop_cache.get(arg)
                if args is None:
                    parts = split_args(arg)
                    if not 3 <= len(parts) <= 4:
                        raise EraError(
                            'FOR variable, start, end [,step]', code='E_ARGUMENT'
                        )
                    args = tuple(parts)
                    self._loop_cache[arg] = args
                counter = self.expression_node(args[0])
                # SP_FOR_NEXT_ArgumentBuilder requires a variable term before
                # any bound runs. Its indices still execute at SetValue time.
                if counter[0] != 'var':
                    raise EraError('Expected a variable reference', code='E_REFERENCE')
                start = integer(self.eval(args[1]))
                self.ref_node(counter).set(start)
                end = integer(self.eval(args[2]))
                step = integer(self.eval(args[3])) if len(args) > 3 else 1
            else:
                counter = self.expression_node('COUNT')
                self.ref_node(counter).set(0)
                end = integer(self.eval(arg))
                step = 1
            # REPEAT_Instruction reads the live counter after both helper calls.
            # A zero step enters neither directional branch and skips the body.
            # SingleTerm indices have no evaluation side effects in VariableTerm.
            indices = counter[2]
            fixed_key = None
            if not indices:
                fixed_key = (0,)
            elif len(indices) == 1 and indices[0][0] == 'lit' and type(indices[0][1]) is int:
                fixed_key = (indices[0][1],)
            frame.loops[pc] = {'counter': counter, 'end': end, 'step': step, 'fixed_key': fixed_key}
            if step == 0 or (step > 0 and self.ref_node(counter).get() >= end) or (
                step < 0 and self.ref_node(counter).get() <= end
            ):
                self._end_loop(frame, pc)
                frame.pc = ins.jump
            return
        if op == '_STEP':
            loop = frame.loops.get(ins.data)
            if loop is None:
                raise EraError('Jump entered an inactive loop', code='E_CONTROL')
            counter = loop['counter']
            key = loop['fixed_key']
            variable = None
            if key is not None and '@' not in counter[1]:
                # Resolve the binding anew on every iteration, including changes
                # made by the loop body. Aliases and initializer scopes stay general.
                name = counter[1]
                variable = self.data.variables.get(name)
                if variable is None and not self.active_init:
                    variable = frame.scope.get(name)
            if (type(variable) is Variable and not variable.character and not variable.forbidden
                    and variable.write_observer is None and len(variable.dims) == 1
                    and 0 <= key[0] < variable.dims[0]):
                # REND calls PlusValue then GetIntValue. No callback or index
                # expression can rebind this plain location during this write.
                variable.set(key, i64(variable.values.get(key, variable.default) + loop['step']))
                v = variable.values.get(key, variable.default)
            else:
                ref = self.ref_node(counter)
                ref.set(i64(ref.get() + loop['step']))
                v = self.ref_node(counter).get()
            if (loop['step'] > 0 and v < loop['end']) or (
                loop['step'] < 0 and v > loop['end']
            ):
                frame.pc = ins.jump
            else:
                self._end_loop(frame, ins.data)
            return
        if op == '_BREAK':
            loop = frame.loops.get(ins.data)
            if loop:
                ref = self.ref_node(loop['counter'])
                ref.set(i64(ref.get() + loop['step']))
            self._end_loop(frame, ins.data)
            frame.pc = ins.jump
            return
        if op == '_DO':
            return
        if op == '_LOOP':
            if integer(self.eval(arg)):
                frame.pc = ins.jump
            return
        if op == '_LOOP_TEST':
            end, site = ins.data
            frame.instruction_location = self.location = site
            frame.pc = ins.jump if integer(self.eval(arg)) else end
            return

    def execute(self, frame, ins, pc):
        op, arg = ins.op, ins.arg
        if frame.method:
            spec = COMMAND_SPECS.get(op)
            if spec and spec.get('method_safe') is False:
                raise EraError(
                    'This command is not method-safe in src1824 (#FUNCTION/#FUNCTIONS)',
                    code='E_METHOD_CONTEXT',
                )
            if op == '_DATA' and SYNTAX_SPECS[ins.data[0]].get('wait'):
                raise EraError(
                    'Data-print wait is not permitted inside a method',
                    code='E_METHOD_CONTEXT',
                )
        if op == '_ASSIGN':
            self._assignment(arg)
            return
        if op == '_IF':
            if not integer(self.eval(arg)):
                frame.pc = ins.jump
            return
        if op == '_JMP':
            frame.pc = exit_target(frame, ins)
            return
        if op in {'_FOR', '_REPEAT', '_STEP', '_BREAK', '_DO', '_LOOP', '_LOOP_TEST'}:
            self._execute_loop(frame, ins, pc)
            return
        if op == '_SELECT':
            frame.selects[pc] = self.eval(arg)
            frame.select_searches.add(pc)
            return
        if op == '_CASE':
            case_match(self, frame, ins, pc)
            return
        if op == '_ENDSELECT':
            frame.selects.pop(ins.data, None)
            frame.select_searches.discard(ins.data)
            return
        if op == '_DATA':
            if self.console.skip_print and ins.data[0].startswith('PRINT'):
                return
            source, alternatives = ins.data
            if not alternatives:
                return
            n = self.rng.randrange(len(alternatives))
            if arg and not source.startswith('STRDATA'):
                self.ref(arg).set(n)
            lines = [
                self.format(s) if o == 'DATAFORM' else s for o, s in alternatives[n]
            ]
            if source.startswith('STRDATA'):
                self.ref(arg or 'RESULTS').set('\n'.join(lines))
            else:
                from .printing import output_data

                output_data(self, SYNTAX_SPECS[source], lines)
            return
        if op == '_TRYLIST':
            callop = {
                'TRYCALLLIST': 'TRYCALLFORM',
                'TRYJUMPLIST': 'TRYJUMPFORM',
                'TRYGOTOLIST': 'TRYGOTOFORM',
            }[arg]
            for choice in ins.data:
                if self._call_instruction(frame, callop, choice):
                    break
            return
        if op in CALL_OPS:
            self._call_instruction(frame, op, arg, ins.jump)
            return
        if op == 'CALLEVENT':
            self.event(self.program.expand(arg).strip())
            return
        if op in {'RETURN', 'RETURNFORM', 'RETURNF'}:
            text = self.format(arg) if op == 'RETURNFORM' else arg
            if op == 'RETURNF':
                parts = split_args(text) if text.strip() else []
                values = [self.eval_get_value(parts[0])] if len(parts) == 1 and parts[0] else self.args(text)
            else:
                values = self.args(text)
            if op == 'RETURNF' and len(values) > 1:
                raise EraError('RETURNF takes one value', code='E_ARGUMENT')
            self._finish(values, op == 'RETURNF')
            return
        if op == 'RESTART':
            for k in list(frame.loops):
                self._end_loop(frame, k)
            frame.pc = 0
            frame.selects.clear()
            return
        if op == 'BEGIN':
            from .flow import request_begin

            request_begin(self, self.program.expand(arg).strip())
            return
        if op == 'QUIT':
            raise QuitSignal()
        if op == 'THROW':
            raise EraError(self.format(arg), code='E_SCRIPT')
        if op == 'ASSERT':
            if not self.program.debug:
                return
            if not integer(self.eval(arg)):
                raise EraError('ASSERT failed: ' + arg, code='E_ASSERT',
                               diagnostic_message='ASSERT文の引数が0です')
            return
        # Commands are kept separately so the VM/control layer remains auditable.
        from .dispatcher import execute

        if execute(self, op, arg):
            return
        raise Unsupported(f'Command {op}', ins.location)

    def reset(self, global_only=False):
        for name, var in self.data.variables.items():
            if var.global_save != global_only or var.readonly:
                continue
            var.values = copy.deepcopy(self.initial[name].values)
        if not global_only:
            self.data.character_count = 0
            for uid, vs in self.static.items():
                for n, v in vs.items():
                    v.values = copy.deepcopy(self.static_initial[uid][n].values)
            for fn, vs in self.legacy.items():
                for n, v in vs.items():
                    v.values = copy.deepcopy(self.legacy_initial[fn][n].values)

    def _unwind_frames(self, depth):
        del self.frames[depth:]

    def clear_frames(self):
        self._unwind_frames(0)

    def run(self, entry=None):
        from .load_arguments import display_diagnostics

        display_diagnostics(self)
        from .flow import run_flow

        self.exit_reason = 'running'
        try:
            from .load_registration import require_executable

            require_executable(self)
            if entry:
                try:
                    self.call(entry)
                except FlowSignal as signal:
                    self.clear_frames()
                    run_flow(self, signal.state)
            else:
                run_flow(self)
            self.exit_reason = 'returned'
        except QuitSignal:
            self.exit_reason = 'quit'
        except BaseException:
            self.exit_reason = 'error'
            raise
        finally:
            self.clear_frames()
