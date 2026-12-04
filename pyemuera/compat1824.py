"""Targeted source-reviewed 1824 overloads. See SOURCE_AUDIT_1824.json for residuals.

No module-level game state; all changes are per VM. Errors are not stubbed out.
"""

from __future__ import annotations
import datetime
import math
import re
from pathlib import Path
from .errors import EraError, Unsupported
from .expr import NUMBER, _number_token, integer, evaluate, i64
from .text import display_width, legacy_substring

from .registry import FUNCTION_SPECS

ARITY = {
    n: (s['min_args'], s['max_args'])
    for n, s in FUNCTION_SPECS.items()
    if s['handler'] == 'compat1824'
}


def error(message, code='E_ARGUMENT'):
    return EraError(message, code=code)


def string(value):
    if not isinstance(value, str):
        raise error('String required', 'E_TYPE')
    return value


def utf16(text):
    return string(text).encode('utf-16-le', errors='surrogatepass')


def units(text):
    raw = utf16(text)
    return [int.from_bytes(raw[i : i + 2], 'little') for i in range(0, len(raw), 2)]


def scalar_at(text, index, *, encode_to_uni=False):
    a = units(text)
    if not 0 <= index < len(a):
        if encode_to_uni:
            prefix = f'ENCOIDETOUNI関数の第２引数({index})が'
            reason = '負の値です' if index < 0 else f'第１引数の文字列({text})の文字数を超えています'
            raise error(prefix + reason, 'E_INDEX')
        raise error('UTF-16 index outside string', 'E_INDEX')
    return scalar_from_units(a, index)


def scalar_from_units(a, index):
    """Convert one in-range UTF-16 position to a scalar."""
    n = a[index]
    if 0xD800 <= n <= 0xDBFF:
        if index + 1 >= len(a) or not 0xDC00 <= a[index + 1] <= 0xDFFF:
            raise error('Unpaired UTF-16 high surrogate')
        return 0x10000 + ((n - 0xD800) << 10) + (a[index + 1] - 0xDC00)
    if 0xDC00 <= n <= 0xDFFF:
        raise error('Index points at a UTF-16 low surrogate')
    return n


def rule_string(vm, pattern):
    pattern = string(pattern)
    if not pattern or display_width(pattern) <= 0:
        raise error('GETLINESTR関数の引数が空文字列です')
    measure_rule = getattr(vm.console, 'gui_rule_string', None)
    if measure_rule is not None:
        return measure_rule(pattern, vm.data.config)
    width = getattr(vm.console, 'columns', 100)
    return legacy_substring(
        pattern * (width // max(1, display_width(pattern)) + 1), 0, width
    )


def digit_overflow(token):
    # LexicalAnalyzer.readDigits reports the consumed digits, without a radix prefix.
    return EraError('Int64 text overflow', code='E_ARITH',
                    diagnostic_message=f'"{token}"は64ビット符号付き整数の範囲を超えています')


def _reject_malformed_toint_number(text):
    # ReadInt64 can fail before ToIntMethod checks for trailing text.
    if not text.isascii():
        return
    start = int(text.startswith(('+', '-')))
    if start and text[1:3].lower() in ('0x', '0b'):
        return  # ReadInt64 checks for a radix prefix before consuming a sign.
    match = NUMBER.match(text, start)
    if match is None:
        return

    token = text[:match.end()]
    radix = token[:2].lower()
    scale = re.search('[pP]' if radix == '0x' else '[pPeE]', token)
    significand = token[:scale.start()] if scale else token
    if significand.lower() in ('0x', '0b'):
        return  # A radix prefix by itself takes ReadInt64's retZero route.

    missing_exponent = scale is not None and scale.end() == len(token)
    invalid_binary = radix == '0b' and any(digit in '23456789' for digit in token[2:])
    if missing_exponent or invalid_binary:
        try:
            _number_token(significand if missing_exponent else token)
        except EraError as exc:
            raise EraError(exc.message, code='E_ARITH',
                           diagnostic_message=exc.diagnostic_message) from exc
    if missing_exponent:
        reason = '数値として認識できる文字が必要です'
        raise EraError(reason, code='E_ARITH', diagnostic_message=reason)


def int_text(text):
    # Fullwidth digits, whitespace and trailing junk are not accepted by 1824.
    text = string(text)
    # ToIntMethod uses LexicalAnalyzer.ReadInt64 for e/E and p/P scaling.
    scaled = re.fullmatch(
        r'([+-]?[0-9]+[eEpP][+-]?[0-9]+|0[xX][0-9A-Fa-f]+[pP][+]?[0-9A-Fa-f]+'
        r'|0[bB][01]+[eEpP][+]?[01]+)(?:\.[0-9]*)?', text
    )
    if scaled:
        try:
            return _number_token(scaled[1])
        except EraError as exc:
            raise EraError('Int64 text overflow', code='E_ARITH',
                           diagnostic_message=exc.diagnostic_message) from exc
    if (
        re.fullmatch(r'[+-]?(?:0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+)(?:\.[0-9]*)?', text)
        is None
    ):
        _reject_malformed_toint_number(text)
        return None
    head = text.split('.', 1)[0]
    sign = -1 if head.startswith('-') else 1
    digits = head.lstrip('+-')
    base = (
        16
        if digits.lower().startswith('0x')
        else 2 if digits.lower().startswith('0b') else 10
    )
    n = sign * int(digits, base)
    if not -(1 << 63) <= n < 1 << 63:
        raise digit_overflow(head if base == 10 else digits[2:])
    return n


def text_path(vm, index, force):
    from .native_store import safe_overlay

    index = integer(index)
    if not 0 <= index <= 0x7FFFFFFF:
        return None, None
    name = f'txt{index:02d}.txt'
    use_folder = (
        bool(force)
        or vm.data.config.get('セーブデータをsavフォルダ内に作成する', 'NO').upper()
        == 'YES'
    )
    folder = 'text-sav' if use_folder else 'text-root'
    private = safe_overlay(vm.data.root, folder, name)
    original = vm.data.root / ('sav' if use_folder else '') / name
    if not original.resolve().is_relative_to(vm.data.root):
        raise error('Text input path escapes game', 'E_PATH')
    return private, original


def numeric_check(text):
    """ASCII path of v24 IsNumericMethod + NumericCheck; not TOINT.

    v24 still calls readDigits, so conversion/overflow can still raise.
    Non-ASCII/culture boundaries remain explicitly unverified in the audit.
    """
    text = string(text)
    if not text or text[0] not in '+-0123456789':
        return 0
    if text[0] in '+-' and (len(text) < 2 or text[1] not in '0123456789'):
        return 0
    base = (
        16
        if text.startswith(('0x', '0X'))
        else 2 if text.startswith(('0b', '0B')) else 10
    )
    pos = 2 if base != 10 else 0
    alphabet = '0123456789abcdefABCDEF' if base == 16 else '0123456789'
    if pos >= len(text) or text[pos] not in alphabet + '+-':
        return 0

    def digits(pos):
        start = pos
        if pos < len(text) and text[pos] in '+-':
            pos += 1
        while pos < len(text) and text[pos] in alphabet:
            if base == 2 and text[pos] not in '01':
                raise error('Invalid binary digit', 'E_ARITH')
            pos += 1
        try:
            n = int(text[start:pos], base)
        except ValueError as exc:
            raise error('Invalid numeric digits', 'E_ARITH') from exc
        if base != 10 and n < 0:
            raise error('Negative nondecimal numeric digits', 'E_ARITH')
        if base != 10 and 0 <= n < 1 << 64:
            n = i64(n)
        elif not -(1 << 63) <= n < 1 << 63:
            raise digit_overflow(text[start:pos])
        return n, pos

    significand, pos = digits(pos)
    if pos < len(text) and text[pos] in 'pPeE':
        expbase = 2 if text[pos] in 'pP' else 10
        pos += 1
        if pos >= len(text) or text[pos] not in '0123456789':
            return 0
        exponent, pos = digits(pos)
        exponent = (exponent + (1 << 31)) % (1 << 32) - (1 << 31)
        if exponent:
            try:
                value = significand * math.pow(expbase, exponent)
            except OverflowError as exc:
                raise error('Numeric exponent overflow', 'E_ARITH') from exc
            if (
                not math.isfinite(value)
                or value > float((1 << 63) - 1)
                or value < float(-(1 << 63))
            ):
                raise error('Numeric exponent overflow', 'E_ARITH')
    return int(
        pos == len(text)
        or text[pos] == '.'
        and all(c in '0123456789' for c in text[pos + 1 :])
    )


def call(vm, name, nodes):
    if name == 'ARRAYMSORT':
        return array_msort(vm, nodes)
    if name in ('FINDELEMENT', 'FINDLASTELEMENT'):
        return find_element(vm, name, nodes)
    if name == 'CONVERT':
        # ConvertIntMethod.GetStrValue validates the radix before reading the value.
        base = integer(evaluate(nodes[1], vm))
        if base not in (2, 8, 10, 16):
            raise error('CONVERT関数の第２引数は2, 8, 10, 16のいずれかでなければなりません')
        n = integer(evaluate(nodes[0], vm))
        if base == 10:
            return str(n)
        return format(n & ((1 << 64) - 1), {2: 'b', 8: 'o', 16: 'x'}[base])
    if name == 'COLOR_FROMRGB':
        rgb = 0
        for slot, node in zip('１２３', nodes):
            component = integer(evaluate(node, vm))
            if not 0 <= component <= 255:
                raise error(f'第{slot}引数が0から255の範囲外です')
            rgb = (rgb << 8) + component
        return rgb
    if name == 'GETNUMB':
        # GetnumBMethod resolves the complete name with a null subKey.
        # On a lookup miss it evaluates the name again for the diagnostic.
        variable_name = string(evaluate(nodes[0], vm))
        found = False
        if '@' not in variable_name:
            try:
                vm.lookup(variable_name.upper())
                found = True
            except EraError as exc:
                if exc.code != 'E_VARIABLE':
                    raise
        if not found:
            reported = string(evaluate(nodes[0], vm))
            raise error(f'GETNUMBの1番目の引数("{reported}")が変数名ではありません', 'E_VARIABLE')
        return vm.data.keyword_number(variable_name, string(evaluate(nodes[1], vm)))
    if name == 'ENCODETOUNI':
        # The native method returns on empty text before it reads the index.
        text = string(evaluate(nodes[0], vm))
        if not text:
            return -1
        index = 0
        if len(nodes) > 1 and nodes[1][0] != 'missing':
            index = integer(evaluate(nodes[1], vm))
        return scalar_at(text, index, encode_to_uni=True)
    if name in ('LOADTEXT', 'SAVETEXT'):
        writing = name == 'SAVETEXT'
        a = [string(evaluate(nodes[0], vm))] if writing else []
        pos = len(a)
        index = integer(evaluate(nodes[pos], vm))
        if not 0 <= index <= 0x7fffffff:
            return 0 if writing else ''
        a.append(index)
        a.extend(evaluate(node, vm) for node in nodes[pos + 1:])
    else:
        a = [evaluate(n, vm) for n in nodes]

    def optional(i, default):
        return a[i] if len(a) > i and a[i] is not None else default

    if name == 'POWER':
        from .numeric_instructions import power_value

        return power_value(*a)
    if name == 'SQRT':
        x = integer(a[0])
        if x < 0:
            raise error('SQRT関数の引数に負の値が指定されました', 'E_ARITH')
        try:
            y = math.sqrt(x)
        except (OverflowError, ValueError) as exc:
            raise error('Math domain/overflow', 'E_ARITH') from exc
        if not math.isfinite(y) or not -(1 << 63) < y < (1 << 63):
            raise error('Math overflow', 'E_ARITH')
        return int(y)
    if name == 'CBRT':
        x = integer(a[0])
        if x < 0:
            raise EraError('Math domain error', code='E_ARITH',
                           diagnostic_message='CBRT関数の引数に負の値が指定されました')
        return int(x ** (1 / 3))
    if name == 'EXPONENT':
        try:
            y = math.exp(integer(a[0]))
        except OverflowError:
            # System.Math.Exp returns positive infinity on overflow.
            y = math.inf
        if math.isinf(y):
            raise EraError('Math overflow', code='E_ARITH', diagnostic_message='計算値が無限大です')
        if y >= 1 << 63:
            raise EraError('Math overflow', code='E_ARITH',
                           diagnostic_message=f'計算結果({y:.15G})が64ビット符号付き整数の範囲外です')
        return int(y)
    if name in ('LOG', 'LOG10'):
        x = integer(a[0])
        if x <= 0:
            raise EraError('Math domain error', code='E_ARITH',
                           diagnostic_message='対数関数の引数に0以下の値が指定されました')
        return int(math.log(x) if name == 'LOG' else math.log10(x))
    if name == 'UNICODE':
        n = integer(a[0])
        if not 0 <= n <= 65535:
            raise error('UNICODE関数に範囲外の値(' + str(n) + ')が渡されました')
        if (n < 0x1F and n not in (10, 13)) or 0x7F <= n <= 0x9F:
            message = (
                'UNICODE関数に制御文字に対応する値(0x'
                + format(n, 'X')
                + ')が渡されました'
            )
            location = getattr(vm, 'location', None)
            if location is not None:
                vm.console.system_line(
                    '注意:'
                    + str(location.path).replace('\\', '/').split('/')[-1]
                    + 'の'
                    + str(location.line)
                    + '行目で'
                    + message
                )
            elif hasattr(vm, 'program'):
                vm.program.warnings.append(message)
            return ''
        return chr(n)
    if name == 'UNICODEBYTE':
        s = string(a[0])
        if not s:
            raise error('UNICODEBYTE requires a nonempty string')
        # .NET UTF32 encoder replaces an unpaired surrogate.
        try:
            return scalar_at(s, 0)
        except EraError:
            return 0xFFFD
    if name in ('STRLENU', 'STRLENSU'):
        return len(utf16(a[0])) // 2
    if name == 'SUBSTRINGU':
        from .substring_arguments import optional_index

        raw = utf16(a[0])
        start = max(0, optional_index(a, 1, 0))
        count = optional_index(a, 2, -1)
        return raw[start * 2 : None if count < 0 else (start + count) * 2].decode(
            'utf-16-le', errors='surrogatepass'
        )
    if name == 'CHARATU':
        raw = utf16(a[0])
        index = integer(a[1])
        return (
            raw[index * 2 : index * 2 + 2].decode('utf-16-le', errors='surrogatepass')
            if 0 <= index < len(raw) // 2
            else ''
        )
    if name == 'STRFINDU':
        hay, needle = units(a[0]), units(a[1])
        # StrfindMethod casts the offset to Int32 and checks it before IndexOf.
        start = ((integer(optional(2, 0)) + (1 << 31)) & 0xffffffff) - (1 << 31)
        if not 0 <= start < len(hay):
            return -1
        return next(
            (
                i
                for i in range(start, len(hay) - len(needle) + 1)
                if hay[i : i + len(needle)] == needle
            ),
            -1,
        )
    if name == 'ISNUMERIC':
        return numeric_check(a[0])
    if name == 'TOINT':
        n = int_text(a[0])
        return 0 if n is None else n
    if name == 'GETTIMES':
        return datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S')
    if name == 'GETSTYLE':
        return vm.ui['style']
    if name == 'GETFOCUSCOLOR':
        return vm.default_focus
    if name == 'CURRENTALIGN':
        return vm.ui['alignment']
    if name == 'COLOR_FROMNAME':
        from .named_colors import COLORS

        n = string(a[0]).lower()
        if n == 'transparent':
            raise error('Transparent is not a valid display color')
        return COLORS.get(n, -1)
    if name == 'CHKDATA':
        status, description = vm.saves.check(integer(a[0]))
        vm.set('RESULTS', description)
        return status
    if name == 'GETLINESTR':
        return rule_string(vm, a[0])
    if name in ('SAVETEXT', 'LOADTEXT'):
        # Deliberate isolation policy: original text files are read-only.
        # Writes use .pyemuera/text-root or text-sav, like native save overlays.
        writing = name == 'SAVETEXT'
        pos = 1 if writing else 0
        if any(x is None for x in a):
            raise error(name + ' does not allow omitted argument holes')
        force = integer(optional(pos + 1, 0))
        utf8 = integer(optional(pos + 2, 0))
        dest, original = text_path(vm, a[pos], force)
        if dest is None:
            return 0 if writing else ''
        codec = (
            'utf-8-sig'
            if utf8
            or vm.data.config.get('セーブデータをUTF-8で保存する', 'NO').upper()
            == 'YES'
            else 'cp932'
        )
        try:
            if writing:
                data = string(a[0]).encode(codec)
                if len(data) > 16 * 1024 * 1024:
                    raise error('SAVETEXT size limit', 'E_LIMIT')
                try:
                    vm.saves.atomic_write(dest, data)
                except EraError as failure:
                    if failure.code != 'E_SAVE_IO':
                        raise
                    return 0
                return 1
            p = dest if dest.is_file() else original
            if not p.is_file():
                return ''
            if p.stat().st_size > 16 * 1024 * 1024:
                raise error('LOADTEXT size limit', 'E_LIMIT')
            # LoadTextMethod uses File.ReadAllText, then removes every CR.
            from .source_encoding import decode_stream_reader

            default_codec = 'utf-8' if codec == 'utf-8-sig' else codec
            text, _ = decode_stream_reader(p.read_bytes(), default_codec)
            return text.replace('\r', '')
        except (OSError, UnicodeError):
            return 0 if writing else ''
    raise Unsupported('Source-compat function ' + name)


def find_character(vm, name, nodes):
    # FindcharaMethod.GetIntValue reads only the element axes of its first
    # operand. The character axis is supplied by VariableEvaluator.FindChara.
    _, variable_name, indices = nodes[0]
    var = vm.lookup(variable_name)
    rank = len(var.dims)
    if len(indices) > rank + 1:
        raise error(f'{variable_name}: too many array indices', 'E_INDEX')
    elements = []
    for axis, node in enumerate(indices[1:] if len(indices) > rank else indices, 1):
        try:
            value = vm.eval_node(node)
        except EraError as exc:
            if exc.code != 'E_VARIABLE' or node[0] != 'var' or node[2]:
                raise
            value = vm.data.index_of(variable_name, node[1], axis)
        if isinstance(value, str):
            value = vm.data.index_of(variable_name, value, axis)
        elements.append(integer(value))
    elements.extend([0] * (rank - len(elements)))
    if rank == 2:
        packed = i64((elements[0] << 32) + elements[1])
        elements = [packed >> 32, packed & 0x7fffffff]
    key = tuple(elements)
    end = vm.data.character_count
    start = integer(evaluate(nodes[2], vm)) if len(nodes) > 2 and nodes[2][0] != 'missing' else 0
    if len(nodes) > 3 and nodes[3][0] != 'missing':
        end = integer(evaluate(nodes[3], vm))
    size = vm.data.character_count
    if not 0 <= start < size:
        raise error(f'関数の第3引数({start})はキャラクタ位置の範囲外です', 'E_INDEX')
    if not 0 <= end <= size:
        raise error(f'関数の第4引数({end})はキャラクタ位置の範囲外です', 'E_INDEX')
    target = evaluate(nodes[1], vm)
    positions = range(start, end)
    if name == 'FINDLASTCHARA':
        positions = reversed(positions)
    for pos in positions:
        if var.get((pos,) + key) == target:
            return pos
    return -1


def find_element(vm, name, nodes):
    # FindElementMethod.GetIntValue evaluates slots 3, 4 and 5 before
    # resolving the fixed reference and checking bounds, then reads slot 2.
    def present(index):
        return len(nodes) > index and nodes[index][0] != 'missing'

    start = integer(evaluate(nodes[2], vm)) if present(2) else 0
    if present(3):
        end = integer(evaluate(nodes[3], vm))
    else:
        dims = vm.lookup(nodes[0][1]).dims
        end = dims[-1] if dims else 1
    exact = bool(integer(evaluate(nodes[4], vm))) if present(4) else False
    ref = vm.ref_node(nodes[0])
    var = ref.variable
    if len(var.dims) != 1:
        raise error('FINDELEMENT requires a one-dimensional array', 'E_TYPE')
    for slot, bound in ((3, start), (4, end)):
        if not 0 <= bound <= ref.size():
            raise error(f'{name}命令の第{slot}引数({bound})は配列{var.name}の範囲外です', 'E_INDEX')
    target = evaluate(nodes[1], vm)
    if var.string != isinstance(target, str):
        raise error('FINDELEMENT type mismatch', 'E_TYPE')
    from .regex1824 import Pattern, unit_string

    try:
        pattern = Pattern(target) if var.string else None
    except EraError as exc:
        if exc.code != 'E_REGEX':
            raise
        raise error('第2引数が正規表現として不正です', 'E_REGEX') from exc
    for i in range(end - 1, start - 1, -1) if 'LAST' in name else range(start, end):
        value = var.get(ref.key[:-1] + (i,))
        if pattern:
            match = pattern.search(value)
            hit = bool(match) and (
                not exact
                or (match.start() == 0 and match.end() == len(unit_string(value)))
            )
        else:
            hit = value == target
        if hit:
            return i
    return -1


def array_msort(vm, nodes):
    from .sort1824 import framework_list_order
    from .expression_arguments import restructure_runtime

    # GetArray reads the token, not the element denoted by its subscripts.
    # Argument type/constant-axis validation is performed before this handler.
    nodes = restructure_runtime(vm, nodes)
    vars = [vm.lookup(n[1]) for n in nodes]
    if (
        any(v.character or v.readonly or len(v.dims) not in (1, 2) for v in vars)
        or len(vars[0].dims) != 1
    ):
        raise error(
            'ARRAYMSORT requires writable non-character arrays; first must be 1D',
            'E_TYPE',
        )
    first = vars[0]
    keys = []
    for i in range(first.dims[0]):
        value = first.get((i,))
        if value == ('' if first.string else 0):
            if first.string:
                return 0
            break
        keys.append(value)
    n = len(keys)
    order = framework_list_order(keys, string=first.string)
    destinations = {}
    for new, old in enumerate(order):
        destinations.setdefault(old, []).append(new)
    for v in vars:
        if v.dims[0] < n:
            return 0
        # Clone each argument when it is reached: aliases are sorted repeatedly,
        # and a later short array returns 0 after earlier arrays have changed.
        clone = v.values
        values = {k: value for k, value in clone.items() if k[0] >= n}
        for k, value in clone.items():
            for new in destinations.get(k[0], ()):
                values[(new,) + k[1:]] = value
        v.values = values
    return 1
