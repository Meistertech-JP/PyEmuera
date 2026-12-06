"""Non-executing lexical/registration defects precede reachability analysis."""

from .errors import EraError, LoadDiagnostic
from .expr import IDENT
from .registry import command_spec, SYNTAX_SPECS
from .text import find_assignment, quoted_end


def header_delimiters(text):
    counts = {'(': 0, '[': 0}
    i = 0
    while i < len(text):
        if text.startswith('@"', i):
            i = quoted_end(text, i, True)
            continue
        if text[i] == '"':
            i = quoted_end(text, i)
            continue
        char = text[i]
        if char in counts:
            counts[char] += 1
        elif char in ')]':
            opening = '(' if char == ')' else '['
            counts[opening] -= 1
        i += 1
    for opening, closing in [('(', ')'), ('[', ']')]:
        number = counts[opening]
        if number:
            left, right = (closing, opening) if number > 0 else (opening, closing)
            raise EraError(
                "字句解析中に対応する'" + left + "'のない'" + right + "'を発見しました",
                code='E_SYNTAX',
            )


def register(program, line, error):
    error.location = error.location or line.location
    source = program.original_source[line.location.path][line.location.line - 1]
    program.lexical_diagnostics.append(
        LoadDiagnostic(
            2,
            error.code,
            line.location,
            source,
            error.as_dict()['diagnostic_message'],
            len(program.lexical_diagnostics),
            phase='lexical-registration',
        )
    )


def full_width_prefix_error(line):
    """The strict Native identifier scan rejects U+3000 before arguments."""
    text = line.text
    if not text.startswith('\u3000'):
        head = IDENT.match(text)
        if head is None or not text.startswith('\u3000', head.end()):
            return None
        name = head[0].upper()
        spec = command_spec(name)
        if name not in SYNTAX_SPECS and not (spec and spec.get('native_registered', True)):
            return None
    message = (
        '予期しない全角スペースを発見しました'
        '(この警告はシステムオプション「全角スペースをホワイトスペースに含める」により無視できます)'
    )
    return EraError(message, line.location, 'E_SYNTAX', diagnostic_message=message)


def check_lines(program):
    from .program import command

    for group in program.functions.values():
        for function in group:
            for line in function.lines:
                error = line.registration_error
                if error is None:
                    if line.text.startswith('$'):
                        continue
                    op, _ = command(line.text)
                    spec = command_spec(op)
                    if (
                        op == '_ASSIGN'
                        or (spec is not None and spec.get('native_registered', True))
                        or op in SYNTAX_SPECS
                    ):
                        continue
                    diagnostic = None
                    if line.text.startswith('(') and find_assignment(line.text, legacy=True):
                        # ReadFirstIdentifierWord fails before parsing the lvalue.
                        diagnostic = '不正な文字で行が始まっています'
                    error = EraError(
                        '解釈できない行です', line.location, 'E_SYNTAX',
                        diagnostic_message=diagnostic,
                    )
                register(program, line, error)
                for instruction in function.code:
                    if instruction.location == line.location:
                        instruction.argument_error = error


def require_executable(vm):
    first_error = next((d for d in vm.program.lexical_diagnostics if d.severity >= 2), None)
    if first_error is None:
        return
    allowed = (
        vm.program.config.get('解釈不可能な行があっても実行する', 'NO').upper() == 'YES'
    )
    if allowed:
        return
    message = 'ERBコードに解釈不可能な行があるためEmueraを終了します'
    vm.console.write(message, True)
    raise EraError(message, first_error.location, 'E_LOAD')
