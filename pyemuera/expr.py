"""A cached Pratt parser. No Python eval/exec and no access to host objects."""

from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
import re
import math
from typing import Any
from .errors import EraError
from .ast_nodes import IncrementNode
from .text import quoted_end, conditional_end, strip_except_full_space, unresolved_rename_message

MASK = (1 << 64) - 1
INT, STR = 'Int64', 'string'
_TYPE_NAMES = {INT: '数値型', STR: '文字列型'}
_STRING_COMPARISONS = frozenset(('==', '!=', '<', '>', '<=', '>='))


def binary_result_type(operator, left, right):
    """Select v24's binary method using resolved operand types."""
    if left is None or right is None:
        return None
    if left == right == INT:
        return INT
    if left == right == STR:
        if operator == '+':
            return STR
        if operator in _STRING_COMPARISONS:
            return INT
    elif operator == '*':
        return STR
    raise EraError(
        f"{_TYPE_NAMES[left]}と{_TYPE_NAMES[right]}の演算に二項演算子'{operator}'は適用できません",
        code='E_TYPE',
    )


def i64(value: int) -> int:
    if type(value) is int and -(1 << 63) <= value < (1 << 63):
        return value
    value = int(value) & MASK
    return value - (1 << 64) if value >= (1 << 63) else value


def integer(value: Any) -> int:
    if not isinstance(value, int):
        raise EraError(f"Integer required, got {type(value).__name__}", code="E_TYPE")
    return value


_BASE_INTEGER = integer


def truncdiv(a: int, b: int) -> int:
    if b == 0:
        raise EraError("Division by zero", code="E_ARITH")
    if a == -(1 << 63) and b == -1:
        raise EraError("System.OverflowException:算術演算の結果オーバーフローが発生しました。", code="E_ARITH")
    return (-1 if (a < 0) != (b < 0) else 1) * (abs(a) // abs(b))


# ERB differs from Python/C: each of these two operator groups has ONE precedence.
BP = {
    '?': 5,
    '&&': 10,
    '||': 10,
    '^^': 10,
    '!&': 10,
    '!|': 10,
    '&': 20,
    '|': 20,
    '^': 20,
    '==': 30,
    '!=': 30,
    '<': 40,
    '>': 40,
    '<=': 40,
    '>=': 40,
    '<<': 50,
    '>>': 50,
    '+': 60,
    '-': 60,
    '*': 70,
    '/': 70,
    '%': 70,
}
# LexicalAnalyzer.ReadSingleIdentifier separator set in src1824. Punctuation
# such as U+FF0F is identifier data, not the ASCII division operator.
_ID_ATOM = r"[^ \t\r\n\u3000+\-*/%=!<>|&^~?#(){}\[\],:$\\'\"@.;]+"
IDENT = re.compile(r'(?![0-9])' + _ID_ATOM + r'(?:@' + _ID_ATOM + r')?')
def _number_pattern(digit, hex_digit):
    return re.compile(
        rf'0[xX][+-]?{hex_digit}*(?:[pP][+-]?{hex_digit}*)?'
        rf'|0[bB][+-]?{digit}*(?:[pPeE][+-]?{digit}*)?'
        rf'|[0-9]{digit}*(?:[pPeE][+-]?{digit}*)?'
    )


NUMBER = _number_pattern('[0-9]', '[0-9a-fA-F]')
# ReadDigits tests UTF-16 code units with Char.IsDigit. The conversion that
# follows rejects non-ASCII digits, but reports the actual consumed operand.
_BMP_DIGIT = r'(?:(?![\U00010000-\U0010ffff])\d)'
_NATIVE_NUMBER = _number_pattern(_BMP_DIGIT, rf'(?:{_BMP_DIGIT}|[a-fA-F])')


def _number_token(text):
    """LexicalAnalyzer.ReadInt64: digits bind before unary operators.

    Decimal significands are signed Int64 tokens; radix 2/16 tokens may use
    all 64 bits. Arithmetic wrapping belongs to operators, never decimal
    token acceptance. p/e scaling uses the source's Double/Int32 route.
    """
    base = 16 if text[:2].lower() == '0x' else 2 if text[:2].lower() == '0b' else 10
    digits = text[2:] if base != 10 else text
    split = re.search('[pP]' if base == 16 else '[pPeE]', digits)
    significand = digits[: split.start()] if split else digits
    exponent = digits[split.end() :] if split else None

    def fail(message):
        raise EraError(message, code='E_SYNTAX', diagnostic_message=message)

    def read(value):
        if base == 2 and any(c not in '01+-' for c in value):
            fail('二進法表記の中で使用できない文字が使われています')
        if base != 10 and value.startswith('-'):
            fail('ベースが 10 でない場合、文字列にマイナス記号を含めることはできません。')
        if not value:
            fail('数値として認識できる文字が必要です')
        if value in ('+', '-') or not value.isascii():
            fail('"' + value + '"は整数値に変換できません')
        significant = value.lstrip('+-').lstrip('0')
        limit = 19 if base == 10 else 16 if base == 16 else 64
        if len(significant) > limit:
            fail('"' + value + '"は64ビット符号付き整数の範囲を超えています')
        number = int(value, base)
        if (base == 10 and not -(1 << 63) <= number < (1 << 63)) or (
            base != 10 and not 0 <= number < (1 << 64)
        ):
            fail('"' + value + '"は64ビット符号付き整数の範囲を超えています')
        return i64(number)

    value = read(significand)
    if exponent is not None:
        power = read(exponent)
        power = ((power + (1 << 31)) % (1 << 32)) - (1 << 31)
        if power:
            try:
                scaled = float(value) * math.pow(
                    2 if split[0].lower() == 'p' else 10, power
                )
            except OverflowError:
                scaled = math.inf
            if (
                not math.isfinite(scaled)
                or scaled > float((1 << 63) - 1)
                or scaled < float(-(1 << 63))
            ):
                fail('"' + text + '"は64ビット符号付整数の範囲を超えています')
            # CLR unchecked conv.i8 at the rounded positive 2^63 boundary.
            value = -(1 << 63) if scaled >= float(1 << 63) else int(scaled)
    return value


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    pos: int


class UnexpectedFullWidthSpace(EraError):
    def __init__(self):
        message = (
            '字句解析中に予期しない全角スペースを発見しました'
            '(この警告はシステムオプション「全角スペースをホワイトスペースに含める」により無視できます)'
        )
        super().__init__(message, code='E_SYNTAX', diagnostic_message=message)


def tokenize(text: str, *, allow_full_space=True, rename_enabled=False) -> list[Token]:
    out, i = [], 0
    number_pattern = NUMBER if text.isascii() else _NATIVE_NUMBER
    while i < len(text):
        c = text[i]
        if c.isspace():
            if c == '\u3000' and not allow_full_space:
                raise UnexpectedFullWidthSpace()
            i += 1
            continue
        if text.startswith('\\@', i):
            end = conditional_end(text, i)
            out.append(Token('FORM', text[i:end], i))
            i = end
            continue
        fmt = text.startswith('@"', i)
        if fmt:
            end = quoted_end(text, i, True)
            out.append(Token('FORM', text[i + 2 : end - 1], i))
            i = end
            continue
        if c == '"':
            start = i
            end = quoted_end(text, i)
            i += 1
            chars = []
            while i < end - 1:
                if text[i] == '\\' and i + 1 < end - 1:
                    chars.append(
                        {'n': '\n', 'r': '\r', 't': '\t', 's': ' ', 'S': '　'}.get(
                            text[i + 1], text[i + 1]
                        )
                    )
                    i += 2
                else:
                    chars.append(text[i])
                    i += 1
            i = end
            out.append(Token('STR', ''.join(chars), start))
            continue
        m = number_pattern.match(text, i)
        if m:
            s = m.group()
            i = m.end()
            out.append(Token('NUM', _number_token(s), m.start()))
            continue
        m = IDENT.match(text, i)
        if m:
            out.append(Token('ID', m.group().upper(), i))
            i = m.end()
            continue
        op = text[i : i + 2]
        if op in BP or op in ('++', '--'):
            out.append(Token(op, op, i))
            i += 2
            continue
        if c in '+-*/%&|^~!<>()?:#,' or c == ':':
            out.append(Token(c, c, i))
            i += 1
            continue
        message = None
        if c == '=':
            message = "予期しない代入演算子'='を発見しました(等価比較には'=='を使用してください)"
        elif c in '\\{$':
            message = f"字句解析中に予期しない文字'{c}'を発見しました"
        elif c == '[' and text.startswith('[[', i):
            message = unresolved_rename_message(text, i, rename_enabled)
        elif out and out[-1].kind == 'ID':
            if c == '[' and ']' in text[i + 1 :]:
                message = '[]を使った機能はまだ実装されていません'
            elif c == '.':
                message = 'この機能は現バージョンでは使えません'
        raise EraError(
            f"Unexpected expression character {c!r} at column {i+1}: {text}",
            code="E_SYNTAX",
            diagnostic_message=message,
        )
    out.append(Token('EOF', '', len(text)))
    return out


# AST nodes are immutable tuples to make expression caching safe across runtimes.
class Parser:
    def __init__(self, text: str, *, allow_full_space=True, rename_enabled=False):
        self.tokens = tokenize(text, allow_full_space=allow_full_space, rename_enabled=rename_enabled)
        self.i, self.text = 0, text

    @property
    def tok(self):
        return self.tokens[self.i]

    def take(self, kind=None):
        t = self.tok
        if kind and t.kind != kind:
            message = None
            if kind == 'EOF':
                if t.kind in ('NUM', '!'):
                    message = '式が異常です'
                elif t.kind == ',':
                    message = "構文解釈中に予期しない記号','を発見しました"
            raise EraError(
                f"Expected {kind}, got {t.kind} at column {t.pos+1}: {self.text}",
                code="E_SYNTAX",
                diagnostic_message=message,
            )
        self.i += 1
        return t

    def expression(self, minimum=0, allow_index=True, allow_postfix=True):
        t = self.take()
        if t.kind in ('NUM', 'STR'):
            node = ('lit', t.value)
        elif t.kind == 'FORM':
            node = ('form', t.value)
        elif t.kind in ('+', '-', '!', '~'):
            operand = self.expression(80, allow_index)
            if operand[0] == 'lit' and isinstance(operand[1], str):
                raise EraError(f"文字列型に単項演算子'{t.kind}'は適用できません", code='E_TYPE')
            node = ('unary', t.kind, operand)
        elif t.kind in ('++', '--'):
            target = self.expression(90, allow_index, False)
            if self.tok.kind in ('++', '--'):
                raise EraError(
                    'インクリメント・デクリメントを前置・後置両方同時に使うことはできません',
                    code='E_REFERENCE',
                )
            if target[0] != 'var':
                raise EraError(
                    '変数以外をインクリメントすることはできません', code='E_REFERENCE'
                )
            node = ('inc', target, 1 if t.kind == '++' else -1, False)
        elif t.kind == '(':
            node = self.expression()
            self.take(')')
        elif t.kind == 'ID':
            if self.tok.kind == '(':
                self.take('(')
                args = []
                # ReduceArguments tests for ')' before reading the next term.
                while self.tok.kind != ')':
                    args.append(('missing',) if self.tok.kind == ',' else self.expression())
                    if self.tok.kind != ',':
                        break
                    self.take(',')
                self.take(')')
                node = ('call', t.value, tuple(args))
            else:
                indices = []
                if allow_index:
                    while self.tok.kind == ':':
                        self.take(':')
                        if self.tok.kind == 'EOF':
                            raise EraError(
                                f"Expected expression at column {self.tok.pos+1}: {self.text}",
                                code='E_SYNTAX', diagnostic_message='変数の:の後に引数がありません',
                            )
                        if self.tok.kind in ('+', '-', '!', '~', '++', '--'):
                            raise EraError(
                                '変数の引数の読み取り中に予期しない演算子を発見しました',
                                code='E_SYNTAX',
                            )
                        # Native ReduceVariableArgument consumes one primary; the
                        # following ++/-- belongs to the completed reference.
                        indices.append(self.expression(80, False, False))
                node = ('var', t.value, tuple(indices))
        else:
            raise EraError(
                f"Expected expression at column {t.pos+1}: {self.text}", code="E_SYNTAX"
            )
        if allow_postfix and self.tok.kind in ('++', '--') and minimum <= 90:
            if node[0] != 'var':
                raise EraError(
                    '変数以外をインクリメントすることはできません', code='E_REFERENCE'
                )
            op = self.take().kind
            node = ('inc', node, 1 if op == '++' else -1, True)
            if self.tok.kind in ('++', '--'):
                raise EraError('後置の単項演算子が複数存在しています', code='E_SYNTAX')
        while self.tok.kind in BP and BP[self.tok.kind] >= minimum:
            op = self.take().kind
            priority = BP[op]
            if op == '?':
                yes = self.expression()
                if self.tok.kind == 'EOF':
                    raise EraError("'?'と'#'の数が正しく対応していません", code='E_SYNTAX')
                self.take('#')
                no = self.expression(priority)
                if (node[0] == 'lit' and isinstance(node[1], str)) or (
                    yes[0] == no[0] == 'lit' and type(yes[1]) is not type(no[1])
                ):
                    raise EraError('三項演算子の使用法が不正です', code='E_TYPE')
                node = ('ternary', node, yes, no)
            else:
                right = self.expression(priority + 1)
                if node[0] == right[0] == 'lit':
                    binary_result_type(op, STR if isinstance(node[1], str) else INT,
                                       STR if isinstance(right[1], str) else INT)
                node = ('binary', op, node, right)
        return node


@lru_cache(maxsize=131072)
def parse(text: str, *, allow_full_space=True, rename_enabled=False):
    source = text.strip() if allow_full_space else strip_except_full_space(text)
    if not source:
        raise EraError(
            'Expected expression at column 1: ', code='E_SYNTAX',
            diagnostic_message='構文を式として解釈できません',
        )
    p = Parser(source, allow_full_space=allow_full_space, rename_enabled=rename_enabled)
    ast = p.expression()
    if p.tok.kind == '#':
        raise EraError("対応する'?'のない'#'です", code='E_SYNTAX')
    p.take('EOF')
    return ast


@lru_cache(maxsize=131072)
def parse_case_condition(text: str):
    """CASE uses the same tokens/Pratt parser as all expressions.

    ExpressionParser.reduceCaseExpression recognizes IdentifierWord IS/TO;
    StringWord and formatted-string tokens never act as these keywords.
    """
    p = Parser(text.strip())
    if p.tok.kind == 'ID' and p.tok.value == 'IS':
        p.take()
        op = p.take()
        if op.kind not in BP or op.kind == '?':
            raise EraError('CASE IS requires a binary operator', code='E_SYNTAX')
        rhs = p.expression()
        p.take('EOF')
        return ('is', op.kind, rhs)
    left = p.expression()
    if p.tok.kind == 'ID' and p.tok.value == 'TO':
        p.take()
        right = p.expression()
        p.take('EOF')
        return ('range', left, right)
    p.take('EOF')
    return ('value', left)


def ordinal_units(value: str) -> bytes:
    """Big-endian UTF-16 preserves StringComparison.Ordinal unit order."""
    return value.encode("utf-16-be", errors="surrogatepass")


def case_range_le(left, right):
    # CaseExpression.GetBool uses inclusive ordinal bounds for CASE ... TO.
    if isinstance(left, str) and isinstance(right, str):
        return ordinal_units(left) <= ordinal_units(right)
    return apply_binary('<=', left, right)


def apply_binary(op: str, a, b):
    # Custom operators, operand subclasses and replaced integer helpers
    # retain the complete original dispatch and its live helper lookups.
    if (type(op) is str and type(a) is int and type(b) is int
            and integer is _BASE_INTEGER):
        if op == '+':
            return i64(a + b)
        if op == '-':
            return i64(a - b)
        if op == '*':
            return i64(a * b)
    if op in ('==', '!=', '<', '>', '<=', '>='):
        if type(a) is not type(b):
            raise EraError("Cannot compare a string and an integer", code="E_TYPE")
        if isinstance(a, str):
            a, b = ordinal_units(a), ordinal_units(b)
            if op in ('>=', '<='):
                # v24 GreaterEqualStrStr and LessEqualStrStr both test c < 0.
                return int(a < b)
        if op == '==':
            return int(a == b)
        if op == '!=':
            return int(a != b)
        if op == '<':
            return int(a < b)
        if op == '>':
            return int(a > b)
        if op == '<=':
            return int(a <= b)
        return int(a >= b)
    if op == '+' and isinstance(a, str) and isinstance(b, str):
        # v24 PlusStrStr concatenates directly without an ERB size check.
        return a + b
    if op == '*' and (
        (isinstance(a, str) and isinstance(b, int))
        or (isinstance(a, int) and isinstance(b, str))
    ):
        text, count = (a, b) if isinstance(a, str) else (b, a)
        # OperatorMethod.MultStrInt checks the count even for an empty string.
        if count < 0:
            raise EraError(f"文字列に負の値({count})を乗算しようとしました", code="E_LIMIT")
        if count >= 10_000:
            raise EraError(f"文字列に10000以上の値({count})を乗算しようとしました", code="E_LIMIT")
        if len(text) * count > 10_000_000:
            raise EraError("String size limit", code="E_LIMIT")
        return text * count
    a, b = integer(a), integer(b)
    if op == '+':
        return i64(a + b)
    if op == '-':
        return i64(a - b)
    if op == '*':
        return i64(a * b)
    if op == '/':
        return truncdiv(a, b)
    if op == '%':
        return a - truncdiv(a, b) * b
    if op == '<<':
        return i64(a << (b & 63))
    if op == '>>':
        return a >> (b & 63)
    if op == '&':
        return i64(a & b)
    if op == '|':
        return i64(a | b)
    if op == '^':
        return i64(a ^ b)
    if op == '&&':
        return int(bool(a) and bool(b))
    if op == '||':
        return int(bool(a) or bool(b))
    if op == '!&':
        return int(not (bool(a) and bool(b)))
    if op == '!|':
        return int(not (bool(a) or bool(b)))
    if op == '^^':
        return int(bool(a) != bool(b))
    raise EraError(f"Unknown operator {op}")


def check_increment_target(variable, delta, postfix, *, statement=False):
    """v24 OperatorMethod and SP_SET check the descriptor before reading an index."""
    if variable.readonly:
        message = (
            '代入文の左辺に変更できない変数を指定することはできません'
            if statement else '変更できない変数をインクリメントすることはできません'
        )
        raise EraError(message, code='E_READONLY')
    if variable.string:
        if statement:
            raise EraError('代入式に使用できない演算子が使われました', code='E_TYPE')
        placement = '後置単項' if postfix else '単項'
        operator = '++' if delta == 1 else '--'
        raise EraError(f"文字列型に{placement}演算子'{operator}'は適用できません", code='E_TYPE')


@lru_cache(maxsize=4096)
def indexed_variable_terms(node):
    """Collect the syntax of possible partial multidimensional references."""
    kind = node[0]
    if kind == 'var':
        name, children = node[1:]
        here = ((name, len(children)),) if 0 < len(children) < 3 else ()
    else:
        here = ()
        if kind in ('unary', 'inc'):
            children = (node[2] if kind == 'unary' else node[1],)
        elif kind in ('binary', 'ternary'):
            children = node[2:] if kind == 'binary' else node[1:]
        elif kind == 'call':
            children = node[2]
        else:
            return ()
    return here + tuple(term for child in children for term in indexed_variable_terms(child))


def evaluate(node, vm):
    kind = node[0]
    if kind == 'var':
        return vm.read_node(node)
    if kind == 'lit':
        return node[1]
    if kind == 'binary':
        # OperatorMethod.DivIntInt/ModIntInt evaluate and validate RHS first.
        if node[1] in ('/', '%'):
            right = integer(evaluate(node[3], vm))
            if right == 0:
                raise EraError('Division by zero', code='E_ARITH')
            return apply_binary(node[1], evaluate(node[2], vm), right)
        op, a = node[1], evaluate(node[2], vm)
        if op in ('&&', '!&') and integer(a) == 0:
            return int(op == '!&')
        if op in ('||', '!|') and integer(a) != 0:
            return int(op == '||')
        return apply_binary(op, a, evaluate(node[3], vm))
    if kind == 'call':
        return vm.call_expr(node[1], node[2])
    if kind == 'form':
        return vm.format(node[1])
    if kind == 'missing':
        return None
    if kind == 'inc':
        if getattr(vm, 'initializing_declarations', False):
            raise EraError(
                'Increment is not a constant initializer', code='E_DECLARATION'
            )
        increment: IncrementNode = node
        _, target, delta, postfix = increment
        check_increment_target(vm.lookup(target[1]), delta, postfix)
        ref = vm.ref_node(target)
        old = integer(ref.get())
        new = i64(old + delta)
        ref.set(new)
        return old if postfix else new
    if kind == 'ternary':
        return evaluate(node[2] if integer(evaluate(node[1], vm)) else node[3], vm)
    if kind == 'unary':
        val = integer(evaluate(node[2], vm))
        op = node[1]
        if op == '+':
            return val
        if op == '-':
            # v24 MinusInt reads the operand again after its MinValue check.
            if val == -(1 << 63):
                vm.console.write(
                    '整数型最小値(-9223372036854775808)は-を取っても値は変化しません',
                    True,
                )
            return i64(-integer(evaluate(node[2], vm)))
        if op == '!':
            return int(not val)
        return i64(~val)
    raise EraError(f"Invalid AST node: {kind}")


# Stable original entry for optional evaluator backends and replacement hooks.
_BASE_EVALUATE = evaluate
