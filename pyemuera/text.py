from __future__ import annotations
from pathlib import Path
from functools import lru_cache
import re
from .errors import EraError


def read_text(path: Path, encoding: str = "auto") -> tuple[str, str]:
    data = path.read_bytes()
    if encoding != "auto":
        try:
            return data.decode(encoding).lstrip("\ufeff"), encoding
        except (UnicodeError, LookupError) as e:
            raise EraError(
                f"Cannot decode {path} as {encoding}: {e}", code="E_ENCODING"
            ) from e
    from .source_encoding import decode_source

    return decode_source(data)


def active_comment_marker(text: str, offset=0, *, debug=False) -> bool:
    return text.startswith(';!;', offset) or (debug and text.startswith(';#;', offset))


def strip_comment(text: str, *, debug=False) -> str:
    """Apply Emuera's comment rules outside quoted text."""
    if ';' not in text:
        return text
    indentation = len(text) - len(text.lstrip())
    pieces = []
    i = start = 0
    quoted = escaped = False
    while i < len(text):
        c = text[i]
        if escaped:
            escaped = False
        elif c == '\\':
            escaped = True
        elif c == '"':
            quoted = not quoted
        elif c == ';' and not quoted:
            if not active_comment_marker(text, i, debug=debug):
                break
            pieces.append(text[start:i])
            # The marker separates tokens, even when it touches both of them.
            if i != indentation:
                pieces.append(' ')
            i += 3
            start = i
            continue
        i += 1
    pieces.append(text[start:i])
    return ''.join(pieces)


def quoted_end(text: str, start: int, formatted=False, level=0) -> int:
    """Return the end *after* a quoted token, respecting expressions in FORM."""
    if level > 64:
        raise EraError('String nesting limit', code='E_LIMIT')
    i = start + (2 if formatted else 1)
    while i < len(text):
        if formatted and text.startswith('\\@', i):
            i = conditional_end(text, i, level + 1)
            continue
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == '"':
            return i + 1
        if formatted and text[i] in '{%':
            i = (
                placeholder_end(text, i + 1, '}' if text[i] == '{' else '%', level + 1)
                + 1
            )
            continue
        i += 1
    raise EraError('Unclosed quoted string', code='E_SYNTAX', diagnostic_message='"が閉じられていません')


def placeholder_end(text: str, start: int, close: str, level=0) -> int:
    if level > 64:
        raise EraError('String nesting limit', code='E_LIMIT')
    i = start
    depth = 0
    while i < len(text):
        if text.startswith('@"', i):
            i = quoted_end(text, i, True, level + 1)
            continue
        if text[i] == '"':
            i = quoted_end(text, i, False, level + 1)
            continue
        if text.startswith('\\@', i):
            i = conditional_end(text, i, level + 1)
            continue
        c = text[i]
        if c == '\\':
            i += 2
            continue
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        elif c == close and depth == 0:
            return i
        i += 1
    raise unclosed_placeholder(close)


def unclosed_placeholder(close):
    opening = '{' if close == '}' else '%'
    return EraError(f"'{opening}'が使われましたが対応する'{close}'が見つかりません", code='E_FORMAT')


def conditional_end(text: str, start: int, level=0) -> int:
    # A YenAt in a condition is another expression. In either output arm it
    # ends that arm. In the true arm the missing hash is then a warning.
    if level > 64:
        raise EraError('String nesting limit', code='E_LIMIT')
    i = start + 2
    expected = '?'
    parentheses = brackets = 0
    while i < len(text):
        if text.startswith('\\@', i):
            if expected != '?':
                return i + 2
            i = conditional_end(text, i, level + 1)
            continue
        c = text[i]
        if c == '\\':
            i += 2
            continue
        if expected == '?':
            if text.startswith('@"', i):
                i = quoted_end(text, i, True, level + 1)
                continue
            if c == '"':
                i = quoted_end(text, i, False, level + 1)
                continue
            if c == '(':
                parentheses += 1
            elif c == ')':
                parentheses -= 1
            elif c == '[':
                brackets += 1
            elif c == ']':
                brackets -= 1
            elif c == '?' and parentheses == brackets == 0:
                expected = '#'
        elif c in '{%':
            i = placeholder_end(text, i + 1, '}' if c == '{' else '%', level + 1) + 1
            continue
        elif c == '#' and expected == '#':
            expected = '@'
        i += 1
    for count, opening, closing in ((parentheses, '(', ')'), (brackets, '[', ']')):
        if count:
            if count < 0:
                opening, closing = closing, opening
            message = f"字句解析中に対応する'{closing}'のない'{opening}'を発見しました"
            raise EraError('Unclosed FORM conditional', code='E_FORMAT', diagnostic_message=message)
    message = {
        '?': r"'\@'が使われましたが対応する'?'が見つかりません",
        '#': r"'\@','?'が使われましたが対応する'#'が見つかりません",
        '@': r"'\@','?','#'が使われましたが対応する'\@'が見つかりません",
    }[expected]
    raise EraError('Unclosed FORM conditional', code='E_FORMAT', diagnostic_message=message)


# Only commas can separate fields when the text contains no quoting or nesting.
_ARGUMENT_SYNTAX = re.compile(r'["\\()\[\]{}]')
_OTHER_WHITESPACE_EDGES = re.compile(r'\A[^\S\u3000]+|[^\S\u3000]+\Z')


def strip_except_full_space(text: str) -> str:
    """Leave U+3000 in strict expression operands so the lexer can reject it."""
    return _OTHER_WHITESPACE_EDGES.sub('', text)


def unresolved_rename_message(text, start, rename_enabled):
    if not rename_enabled:
        return '字句解析中に予期しない文字"[["を発見しました'
    end = text.find(']]', start + 2)
    if end < 0:
        return '対応する"]]"のない"[["です'
    if end == start + 2:
        return '空の[[]]です'
    return f'字句解析中に置換(rename)できない符号{text[start : end + 2]}を発見しました'


def split_args(text: str, sep: str = ',', *, allow_full_space=True, rename_enabled=None) -> list[str]:
    """Split expression arguments, retaining nested quoted FORM tokens."""
    trim = str.strip if allow_full_space else strip_except_full_space
    if sep == ',' and not _ARGUMENT_SYNTAX.search(text):
        return [trim(field) for field in text.split(',')]
    out = []
    start = 0
    openings = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == '@' and text.startswith('@"', i):
            i = quoted_end(text, i, True)
            continue
        if c == '"':
            i = quoted_end(text, i)
            continue
        if c == '\\':
            i = conditional_end(text, i) if text.startswith('\\@', i) else i + 2
            continue
        if c == '[' and rename_enabled is not None and text.startswith('[[', i):
            raise EraError(
                f'Unresolved rename marker at column {i+1}: {text}', code='E_SYNTAX',
                diagnostic_message=unresolved_rename_message(text, i, rename_enabled),
            )
        if c in '({[':
            openings.append(c)
        elif c in ')}]':
            if not openings:
                expected = {')': '(', ']': '['}.get(c)
                message = (
                    f"字句解析中に対応する'{expected}'のない'{c}'を発見しました" if expected else None
                )
                raise EraError('Unbalanced delimiters: ' + text, code='E_SYNTAX',
                               diagnostic_message=message)
            openings.pop()
        elif c == sep and not openings:
            out.append(trim(text[start:i]))
            start = i + 1
        i += 1
    if openings:
        messages = {
            '(': "字句解析中に対応する')'のない'('を発見しました",
            '[': "字句解析中に対応する']'のない'['を発見しました",
        }
        message = next((value for mark, value in messages.items() if mark in openings), None)
        raise EraError('Unclosed delimiter: ' + text, code='E_SYNTAX', diagnostic_message=message)
    out.append(trim(text[start:]))
    return out


def split_assignment_values(text: str, *, allow_full_space=True, rename_enabled=None) -> list[str]:
    """Split SP_SET expression operands, allowing a final list terminator."""
    values = split_args(text, allow_full_space=allow_full_space, rename_enabled=rename_enabled)
    if len(values) > 1 and values[-1] == '':
        values.pop()
    return values


def split_form_args(text: str) -> list[str]:
    out, start, depth, percent, quote, escape = [], 0, 0, False, False, False
    for i, c in enumerate(text):
        if escape:
            escape = False
            continue
        if c == '\\':
            escape = True
            continue
        if c == '"':
            quote = not quote
        if quote:
            continue
        if c in '({':
            depth += 1
        elif c in ')}':
            depth -= 1
        elif c == '%' and not depth:
            percent = not percent
        elif c == ',' and depth == 0 and not percent:
            out.append(text[start:i].strip())
            start = i + 1
    out.append(text[start:].strip())
    return out


def find_assignment(
    text: str, *, legacy: bool = False, preserve_rhs: bool = False
):
    if '=' not in text:
        return None
    quote, escape, depth = False, False, 0
    # Native LexicalAnalyzer.ReadAssignmentOperator selects by the current
    # character before inspecting its continuation. Keep the same operator
    # lengths and rejection order; do not scan every operator at every unit.
    for i, c in enumerate(text):
        if escape:
            escape = False
            continue
        if c == '\\':
            escape = True
            continue
        if c == '"':
            quote = not quote
        if quote:
            continue
        if c in '({':
            depth += 1
        elif c in ')}':
            depth -= 1
        if depth:
            continue
        op = None
        nxt = text[i + 1] if i + 1 < len(text) else ''
        if c == '<' and text.startswith('<<=', i):
            op = '<<='
        elif c == '>' and text.startswith('>>=', i):
            op = '>>='
        elif c == "'" and nxt == '=':
            op = "'="
        elif c in '+-*/%&|^' and nxt == '=':
            op = c + '='
        elif c == '=' and legacy and nxt == '=' and not (
            text.startswith('===', i) or (i and text[i - 1] in "!<>='")
        ):
            op = '=='
        elif c == '=' and not (
            nxt == '=' or (i and text[i - 1] in "!<>=+'-*/%&|^")
        ):
            op = '='
        if op is None:
            continue
        rhs = text[i + len(op):]
        # Native raw '=' skips ASCII space/TAB, not Unicode space.
        rhs = rhs.lstrip(' \t') if preserve_rhs else rhs.lstrip()
        return text[:i].strip(), op, rhs
    return None


# Width differences between the Python CP932 codec and the Framework 932
# encoder used by LangManager.GetStrlenLang. Each supplementary scalar
# contributes two replacement bytes, one per UTF-16 code unit.
_NARROWER_932 = '\u2016\u2212\u301c'
_WIDTH_DIFFERENCES_932 = re.compile(
    '[\u00ab\u00af\u00b5\u00b7\u00b8\u00bb\u3094' + _NARROWER_932 + '\U00010000-\U0010ffff]'
)


def display_width(text: str) -> int:
    if text.isascii():
        return len(text)
    width = len(text.encode('cp932', errors='replace'))
    for match in _WIDTH_DIFFERENCES_932.finditer(text):
        width += -1 if match[0] in _NARROWER_932 else 1
    return width


def legacy_substring(text: str, start: int, length: int = -1) -> str:
    from .substring_utf16 import substring

    return substring(text, start, length)


def load_config(
    root: Path, encoding='auto', reader=None, warnings=None, *, analysis_mode=False
):
    """Native CSV default → user → CSV fixed, typed parsing and row locks."""
    from .config1824 import load

    return load(root, encoding, reader, warnings, analysis_mode=analysis_mode)


def split_printv(text: str) -> list[tuple[bool, str]]:
    """Legacy leading apostrophe is a raw field, not a quoted string."""
    result = []
    i = 0
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        literal = i < len(text) and text[i] == "'"
        if literal:
            start = i + 1
            end = text.find(',', start)
            if end < 0:
                end = len(text)
        else:
            start = i
            end = i
            quote = False
            escape = False
            depth = 0
            while end < len(text):
                c = text[end]
                if escape:
                    escape = False
                elif c == '\\':
                    escape = True
                elif c == '"':
                    quote = not quote
                elif not quote:
                    if c == '(':
                        depth += 1
                    elif c == ')':
                        depth -= 1
                    elif c == ',' and depth == 0:
                        break
                end += 1
        field = text[start:end]
        if not literal:
            field = field.strip()
        if not literal and not field:
            raise EraError('Empty PRINTV expression', code='E_SYNTAX')
        result.append((literal, field))
        i = end + 1
    return result


def split_dynamic_call(text: str) -> list[str]:
    """Separate a FORM target from expression arguments before formatting it.

    Supports both CALLFORM TARGET_{X}, expr and TARGET_{X}(expr). Parentheses
    inside {functions(...)} / %strings% belong to the name expression. Argument
    string literals must never be formatted as part of the dynamic name.
    """
    text = text.strip()
    i = 0
    while i < len(text):
        if text.startswith('\\@', i):
            i = conditional_end(text, i)
            continue
        ch = text[i]
        if ch in '{%':
            i = placeholder_end(text, i + 1, '}' if ch == '{' else '%') + 1
            continue
        if ch == '\\':
            i += 2
            continue
        if ch == ',':
            return [text[:i].strip()] + split_args(text[i + 1 :])
        if ch == '(':
            if not text.endswith(')'):
                raise EraError('Unclosed parenthesized dynamic call', code='E_SYNTAX')
            tail = text[i + 1 : -1].strip()
            return [text[:i].strip()] + (split_args(tail) if tail else [])
        i += 1
    return [text]


def split_case_args(text):
    """ExpressionParser.ReduceCaseExpressions stops after comma at EOL.

    Omitted interior CASE values remain an error; no blanket empty filtering.
    """
    return list(_case_arguments(text))


@lru_cache(maxsize=8192)
def _case_arguments(text):
    # Only immutable syntax is cached. Never retain evaluated values, variable
    # bindings or RNG results. The public splitter still returns a fresh list.
    parts = split_args(text)
    if parts and not parts[-1].strip() and text.rstrip().endswith(','):
        parts = parts[:-1]
    if not parts or any(not part.strip() for part in parts):
        raise EraError('CASEの引数は省略できません', code='E_SYNTAX')
    return tuple(parts)

