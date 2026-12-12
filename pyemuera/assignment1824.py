"""SP_SET constant-add routing, derived from v24 Restructure contracts.

Never use a runtime result to classify a mutable expression as SingleTerm.
This helper folds only source-certified constant nodes; scopes are resolved
afresh, so same-text statements in different functions cannot share values.
"""

import json
from importlib.resources import files
from .expr import apply_binary, integer
from .errors import EraError
from .data import Ref

CONTRACTS = json.loads(
    files('pyemuera')
    .joinpath('specs/assignment_constant_methods.json')
    .read_text(encoding='utf-8')
)
CONSTANT_METHODS = frozenset(CONTRACTS['eligible_methods'])

COMPOUND_MULTIPLE_VALUES = '複合代入演算では右辺に複数の値を含めることはできません'
INVALID_STRING_OPERATOR = '代入式に使用できない演算子が使われました'


def rhs_omission_error(first):
    return EraError(
        'Expected expression at column 1: ', code='E_SYNTAX',
        diagnostic_message=(
            '代入文の右辺の読み取りに失敗しました' if first else '代入式の右辺の値は省略できません'
        ),
    )


def rhs_type_diagnostic(string_target):
    return '文字列変数に数値型は代入できません' if string_target else '数値型変数に文字列は代入できません'


def restructure(node, vm):
    kind = node[0]
    if kind == 'lit':
        return node
    if kind == 'var':
        if node[1] in ('__INT_MAX__', '__INT_MIN__') and not node[2]:
            return ('lit', vm.read_node(node))
        # ReferenceToken.CanRestructure=false, even if a binding points at
        # immutable storage. Do not turn a runtime REF binding into a constant.
        if vm.frames and isinstance(vm.frames[-1].scope.get(node[1]), Ref):
            return node
        try:
            var = vm.lookup(node[1])
        except EraError:
            # RAND and virtual variables are handled by read_node, not lookup.
            # An unbound/missing variable is also NOT a constant: defer its
            # failure to evaluation of the binary source, after any LHS read.
            return node
        if not var.readonly or var.character:
            return node
        indices = tuple(restructure(x, vm) for x in node[2])
        if all(x[0] == 'lit' for x in indices):
            return ('lit', vm.read_node(('var', node[1], indices)))
        return node
    if kind == 'unary':
        child = restructure(node[2], vm)
        if child[0] != 'lit':
            if (type(node) is tuple and len(node) == 3
                    and type(kind) is str and child is node[2]):
                return node
            return ('unary', node[1], child)
        # Preserve existing v24 unary-minus MinValue warning semantics.
        return ('lit', vm.eval_node(('unary', node[1], child)))
    if kind == 'binary':
        left = restructure(node[2], vm)
        right = restructure(node[3], vm)
        if left[0] == right[0] == 'lit':
            return ('lit', apply_binary(node[1], left[1], right[1]))
        if (type(node) is tuple and len(node) == 4 and type(kind) is str
                and left is node[2] and right is node[3]):
            return node
        return ('binary', node[1], left, right)
    if kind == 'ternary':
        children = tuple(restructure(x, vm) for x in node[1:])
        if all(x[0] == 'lit' for x in children):
            return children[1] if integer(children[0][1]) else children[2]
        if (type(node) is tuple and len(node) == 4 and type(kind) is str
                and all(child is node[i + 1]
                        for i, child in enumerate(children))):
            return node
        return ('ternary',) + children
    if (
        kind == 'call'
        and node[1] not in vm.program.functions
        and node[1] in CONTRACTS['unique_methods']
    ):
        # GetnumMethod.UniqueRestructure folds only its keyword. The first
        # argument is a descriptor; its dynamic indices must never be read.
        if len(node[2]) == 2 and node[2][0][0] == 'var':
            keyword = restructure(node[2][1], vm)
            if keyword[0] == 'lit':
                return ('lit', vm.call_expr(node[1], (node[2][0], keyword)))
        return node
    if (
        kind == 'call'
        and node[1] in CONSTANT_METHODS
        and node[1] not in vm.program.functions
    ):
        args = tuple(restructure(x, vm) for x in node[2])
        if all(x[0] in ('lit', 'missing') for x in args):
            return ('lit', vm.call_expr(node[1], args))
        if (type(node) is tuple and len(node) == 3 and type(kind) is str
                and type(node[2]) is tuple
                and all(arg is node[2][i] for i, arg in enumerate(args))):
            return node
        return ('call', node[1], args)
    return node
