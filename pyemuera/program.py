"""ERH/ERB preprocessing, function loading, and structured-control compilation."""

from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import re
from functools import lru_cache
from .errors import EraError, HeaderDeclarationError, LoadDiagnostic, Location, Unsupported
from .text import read_text, strip_comment, split_args, find_assignment, load_config
from .source_lines import source_lines
from .expr import IDENT
from .registry import command_spec, SYNTAX_SPECS


_MACRO_LIMIT_MESSAGE = 'マクロの展開数が1文あたりの上限100を超えました(自己参照・循環参照のおそれ)'


# IdentifierDictionary.IsEventLabelName in Emuera1824+v24.
EVENT_LABELS_V24 = frozenset({
    'EVENTFIRST', 'EVENTTRAIN', 'EVENTSHOP', 'EVENTBUY', 'EVENTCOM',
    'EVENTTURNEND', 'EVENTCOMEND', 'EVENTEND', 'EVENTLOAD',
})


@dataclass
class SourceLine:
    text: str
    location: Location
    registration_error: EraError | None = None


@dataclass
class Instruction:
    op: str
    arg: str
    location: Location
    jump: int = -1
    data: object = None
    evidence_id: int = -1
    argument_plan: tuple = ()
    argument_error: EraError | None = None


@dataclass
class Function:
    name: str
    parameters: list[str]
    location: Location
    attributes: set[str] = field(default_factory=set)
    declarations: list[SourceLine] = field(default_factory=list)
    lines: list[SourceLine] = field(default_factory=list)
    code: list[Instruction] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    local_size: str = ''
    locals_size: str = ''
    uid: int = 0
    entry_error: EraError | None = None
    parameter_error: str | None = None
    structure_diagnostics: list = field(default_factory=list)


@lru_cache(maxsize=65536)
def command(text: str) -> tuple[str, str]:
    # Emuera consumes exactly one separator character after an instruction name.
    # Any following spaces are part of raw-string arguments.  This matters for
    # constructs such as `PRINT 　`: the ASCII space separates PRINT from its
    # argument, while the following U+3000 ideographic space must be printed.
    m = re.match(r'([^\s]+)', text)
    if not m:
        return '', ''
    first = m.group(1)
    pos = m.end()
    if pos < len(text):
        if text[pos] not in ' \t\u3000':
            return '', ''
        rest = text[pos + 1 :]
    else:
        rest = ''
    # Raw-text command arguments may begin/end with assignment operators.
    if first.upper() in {
        'CUSTOMDRAWLINE',
        'DRAWLINEFORM',
        'REUSELASTLINE',
        'PUTFORM',
        'THROW',
        'DATA',
        'DATAFORM',
    } or (command_spec(first.upper()) or {}).get('family') in ('print', 'text_length'):
        return first.upper(), rest
    if command_spec(first.upper()) is not None or first.upper() in SYNTAX_SPECS:
        return first.upper(), rest
    # Prefix increment/decrement is a complete assignment statement in src1824.
    if text.startswith(('++', '--')):
        from .expr import parse

        # Validate the prefix target now. SP_SET reports extra top-level
        # arguments when the statement is reached (including after PRINT).
        prefix = split_args(text)[0] if ',' in text else text
        node = parse(prefix)
        if node[0] == 'inc' and not node[3]:
            return '_ASSIGN', text
    # When no space separates a variable and '=', inspect its leading identifier.
    lead = IDENT.match(text)
    if lead:
        after = text[lead.end() :].lstrip()
        if (
            after.startswith(
                (
                    ':',
                    '=',
                    "'=",
                    '+=',
                    '-=',
                    '*=',
                    '/=',
                    '%=',
                    '&=',
                    '|=',
                    '^=',
                    '<<=',
                    '>>=',
                )
            )
            and find_assignment(text, legacy=True) is not None
        ):
            return '_ASSIGN', text
    if text.rstrip().endswith(('++', '--')):
        lhs = text.rstrip()[:-2].strip()
        try:
            from .expr import parse

            if parse(lhs)[0] == 'var':
                return '_ASSIGN', text
        except EraError:
            pass
    return first.upper(), rest


class FunctionSubnameError(EraError):
    def __init__(self, name, cause):
        super().__init__(cause.message, code=cause.code)
        self.name = name


def parse_signature(text: str):
    # ParseLabelLine removes one @, then LexicalAnalyzer skips ERB whitespace.
    text = text.strip(' \t\u3000')
    if text.startswith('@'):
        text = text[1:].lstrip(' \t\u3000')
    m = re.match(r'([^\s,(\[]+)\s*(.*)$', text)
    if not m:
        raise EraError('Invalid function header', code='E_SYNTAX')
    name, tail = m.group(1).upper(), m.group(2).strip()
    if not IDENT.fullmatch(name) or '@' in name:
        raise EraError('Invalid function header', code='E_SYNTAX',
                       diagnostic_message='関数名が不正であるか存在しません')
    if tail.startswith('['):
        # ErbLoader.cs:453–474 and 513–527. The label survives lexing and
        # the argument pass marks it as failed when a subname terminator fails.
        from .call_syntax import SubnameTerminatorError, parse_call

        try:
            parse_call(name + tail)
        except SubnameTerminatorError as error:
            raise FunctionSubnameError(name, error) from error
        except EraError:
            pass
        raise EraError('Invalid function header', code='E_SYNTAX',
                       diagnostic_message='関数名が不正であるか存在しません')
    if tail.startswith('('):
        if not tail.endswith(')'):
            raise EraError('Unclosed parameter list', code='E_SYNTAX')
        tail = tail[1:-1]
    elif tail.startswith(','):
        tail = tail[1:]
    elif tail:
        raise EraError(
            'Expected comma or parentheses after function name', code='E_SYNTAX'
        )
    return name, split_args(tail) if tail.strip() else []


class Program:
    def _method_attribute(self, function, attribute, source):
        from .errors import LoadDiagnostic
        from .load_reachability import is_system_label

        flags = function.attributes
        previous = next((a for a in ('FUNCTION', 'FUNCTIONS') if a in flags), None)
        if previous:
            same = previous == attribute
            message = f'関数{function.name}にはすでに#{previous}が宣言されています'
            if same:
                message += '(この行は無視されます)'
            level = 1 if same else 2
        elif is_system_label(function.name):
            message = f'システム関数に#{attribute}が指定されています'
            level = 2
        else:
            flags.difference_update(('PRI', 'LATER', 'SINGLE', 'ONLY'))
            flags.add(attribute)
            return
        self.definition_diagnostics.append(LoadDiagnostic(
            level, 'method_attribute', source.location, source.text, message,
            len(self.definition_diagnostics), phase='lexical-registration',
        ))

    def _event_attribute(self, function, attribute, source):
        from .errors import LoadDiagnostic

        def warn(message):
            self.definition_diagnostics.append(LoadDiagnostic(
                1, 'event_attribute', source.location, source.text, message,
                len(self.definition_diagnostics), phase='lexical-registration',
            ))

        flags = function.attributes
        if flags.intersection(('FUNCTION', 'FUNCTIONS')):
            warn(f'式中関数では#{attribute}は機能しません')
        elif not function.name.startswith('EVENT'):
            warn(f'イベント関数以外では#{attribute}は機能しません')
        elif attribute in flags:
            warn(f'#{attribute}が重複して使われています')
        elif 'ONLY' in flags:
            warn(f'#ONLYが指定されたイベント関数では#{attribute}は機能しません')
        else:
            if attribute == 'ONLY':
                for previous in ('PRI', 'LATER', 'SINGLE'):
                    if previous in flags:
                        warn(f'このイベント関数には#{previous}が宣言されていますが無視されます')
                        flags.remove(previous)
            elif (attribute == 'PRI' and 'LATER' in flags
                  or attribute == 'LATER' and 'PRI' in flags):
                warn('#PRIと#LATERが重複して使われています(この関数は2度呼ばれます)')
            flags.add(attribute)

    def __init__(
        self,
        root: Path,
        encoding='auto',
        debug=False,
        single_file: Path | None = None,
        analysis_mode=False,
        *,
        analysis_files=None,
        source_snapshot=None,
    ):
        self.root = root.resolve()
        self.encoding = encoding
        self.debug = debug
        self.functions: dict[str, list[Function]] = {}
        self.globals: list[SourceLine] = []
        self.macros: dict[str, str] = {}
        self.files = []
        self.function_file_batches = []
        self.enabled_line_count = 0
        self.warnings = []
        self.analysis_mode = analysis_mode
        self.analysis_driver = analysis_mode and analysis_files is not None
        self.argument_diagnostics = []
        self.definition_diagnostics = []
        self.lexical_diagnostics = []
        self.invalid_headers = []
        self.argument_coverage = []
        self.original_source = {}
        self.config = load_config(self.root, encoding, analysis_mode=analysis_mode)
        self.allow_full_space = self.config.get('SystemAllowFullSpace', 'YES') != 'NO'
        self.renames = {}
        csv = next(
            (p for p in self.root.iterdir() if p.is_dir() and p.name.upper() == 'CSV'),
            None,
        )
        if csv and self.config.get('_Rename.csvを利用する', 'NO').upper() == 'YES':
            rename = next(
                (
                    p
                    for p in csv.iterdir()
                    if p.is_file() and p.name.upper() == '_RENAME.CSV'
                ),
                None,
            )
            if rename:
                if not rename.resolve().is_relative_to(self.root):
                    raise EraError('Rename leaves root', code='E_PATH')
                for line in source_lines(read_text(rename, encoding)[0]):
                    if not line or line.startswith(';'):
                        continue
                    # Emuera treats escaped commas as part of the replacement.
                    # It splits the final fragment on ordinary commas.
                    fragments = line.split(r'\,')
                    columns = fragments[-1].split(',', 2)
                    if len(columns) >= 2:
                        fragments[-1] = columns[0]
                        self.renames[columns[1].strip()] = ','.join(fragments).strip()
        self.load_errors: list[EraError] = []
        folder = next(
            (p for p in self.root.iterdir() if p.is_dir() and p.name.upper() == 'ERB'),
            None,
        )
        if analysis_files is not None:
            if not analysis_mode:
                raise EraError(
                    'analysis_files requires analysis_mode', code='E_ARGUMENT'
                )
            erb = [Path(path).resolve() for path in analysis_files]
            from .analysis_mode import directory_files

            erh = list(directory_files(folder, self.config, '.erh')) if folder else []
        elif source_snapshot is not None:
            erb = [p for p in source_snapshot if p.suffix.upper() == '.ERB']
            erh = [p for p in source_snapshot if p.suffix.upper() == '.ERH']
        elif single_file:
            erb = [single_file.resolve()]
            erh = sorted(
                (
                    p
                    for p in single_file.parent.iterdir()
                    if p.is_file() and p.suffix.lower() == '.erh'
                ),
                key=lambda p: str(p).casefold(),
            )
        elif folder:
            allpaths = sorted(
                (p for p in folder.rglob('*') if p.is_file()),
                key=lambda p: str(p).casefold(),
            )
            erb = [p for p in allpaths if p.suffix.lower() == '.erb']
            erh = [p for p in allpaths if p.suffix.lower() == '.erh']
        else:
            raise EraError(f'ERB directory not found in {self.root}', code='E_NO_ERB')
        if not erb:
            raise EraError('No .ERB files found', code='E_NO_ERB')
        self._reload_sources = source_snapshot
        headers = []
        for path in erh:
            try:
                for line in self._lines(path):
                    headers.append(line)
                    op, arg = command(line.text)
                    if op == '#DEFINE':
                        self._define_header_macro(line, arg.strip())
            except EraError as e:
                self.load_errors.append(e)
        for line in headers:
            if command(line.text)[0] in ('#DIM', '#DIMS'):
                self.globals.append(SourceLine(self.expand(line.text), line.location))
            elif command(line.text)[0] != '#DEFINE':
                self.load_errors.append(
                    Unsupported(f'ERH directive {line.text.split()[0]}', line.location)
                )
        from .load_registration import full_width_prefix_error, register

        uid = 0
        for path in erb:
            batch = []
            self.function_file_batches.append(batch)
            self.enabled_line_count += 1  # Native trailing NullLine per ERB.
            try:
                current = None
                for raw in self._lines(path):
                    if not raw.text.startswith('#'):
                        self.enabled_line_count += 1
                    if not self.allow_full_space:
                        error = full_width_prefix_error(raw)
                        if error is not None:
                            if current is None:
                                register(self, raw, error)
                            else:
                                # Compile an invalid line, never the instruction
                                # whose name or leading space failed registration.
                                current.lines.append(SourceLine('', raw.location, error))
                            continue
                    if raw.text.startswith('@'):
                        parameter_error = None
                        try:
                            from .load_registration import header_delimiters

                            header_delimiters(self.expand(raw.text))
                            name, params = parse_signature(self.expand(raw.text))
                        except FunctionSubnameError as error:
                            name, params = error.name, []
                            parameter_error = error.message
                            source = self.original_source[raw.location.path][raw.location.line - 1]
                            self.definition_diagnostics.append(LoadDiagnostic(
                                2, 'function_arguments', raw.location, source,
                                f'関数@{name} の引数のエラー:{parameter_error}',
                                len(self.definition_diagnostics), phase='load-time',
                            ))
                        except EraError as e:
                            register(self, raw, e)
                            # InvalidLabelLine is retained for the native uncalled
                            # warning pass; it is never an executable function.
                            self.invalid_headers.append(raw)
                            current = Function('<Error>', [], raw.location, uid=uid)
                            uid += 1
                            continue
                        from .name_diagnostics import function_definition_warning

                        function_definition_warning(self, name, raw.location)
                        if (
                            self.analysis_driver
                            and name in self.functions
                            and name not in EVENT_LABELS_V24
                        ):
                            senior = self.functions[name][0]
                            message = (
                                '関数@'
                                + name
                                + 'は既に定義('
                                + senior.location.path
                                + 'の'
                                + str(senior.location.line)
                                + '行目)されています'
                            )
                            self.definition_diagnostics.append(
                                LoadDiagnostic(
                                    1,
                                    'duplicate_function',
                                    raw.location,
                                    raw.text,
                                    message,
                                    len(self.definition_diagnostics),
                                    phase='lexical-registration',
                                )
                            )
                        current = Function(name, params, raw.location, uid=uid,
                                           parameter_error=parameter_error)
                        batch.append(current)
                        uid += 1
                        self.functions.setdefault(name, []).append(current)
                    elif current is None:
                        raise EraError(
                            'Statement before first @function', raw.location, 'E_SYNTAX'
                        )
                    elif raw.text.startswith('#'):
                        line = SourceLine(self.expand(raw.text), raw.location)
                        op, arg = command(line.text)
                        if current.lines:
                            raise EraError(
                                'Function directive after executable statements',
                                raw.location,
                                'E_SYNTAX',
                            )
                        if op in ('#DIM', '#DIMS'):
                            current.declarations.append(line)
                        elif op in (
                            '#FUNCTION',
                            '#FUNCTIONS',
                            '#PRI',
                            '#LATER',
                            '#ONLY',
                            '#SINGLE',
                        ):
                            attr = op[1:]
                            if attr in {'FUNCTION', 'FUNCTIONS'}:
                                self._method_attribute(current, attr, raw)
                            else:
                                self._event_attribute(current, attr, raw)
                        elif op in ('#LOCALSIZE', '#LOCALSSIZE'):
                            if current.name in EVENT_LABELS_V24:
                                if arg.strip():
                                    diagnostics = (
                                        (1, f'イベント関数では{op}による{op[1:-4]}のサイズ指定は無視されます'),
                                        (1, '#の識別子の後に余分な文字があります'),
                                    )
                                else:
                                    diagnostics = ((2, f'{op}の後に有効な数値が指定されていません'),)
                                for level, message in diagnostics:
                                    self.definition_diagnostics.append(LoadDiagnostic(
                                        level, 'event_local_size', line.location, line.text, message,
                                        len(self.definition_diagnostics), phase='lexical-registration',
                                    ))
                            elif op == '#LOCALSIZE':
                                current.local_size = arg
                            else:
                                current.locals_size = arg
                        else:
                            raise Unsupported(f'Function directive {op}', raw.location)
                    else:
                        first = IDENT.match(raw.text)
                        if first and first.group().upper() in self.macros:
                            expanded = (
                                self.expand(first.group()) + raw.text[first.end() :]
                            )
                            raw = SourceLine(expanded, raw.location)
                        current.lines.append(raw)
            except EraError as e:
                self.load_errors.append(e)
        for name, funcs in self.functions.items():
            if len(funcs) > 1 and not name.startswith('EVENT'):
                self.warnings.append(
                    f'Duplicate non-event function @{name}; using first definition at {funcs[0].location}; later definitions retained for diagnostics.'
                )
            for func in funcs:
                compiler = Compiler(
                    func, self.warnings, self.definition_diagnostics,
                    original_source=self.original_source,
                )
                try:
                    compiler.compile()
                except EraError as e:
                    e.location = e.location or compiler.location
                    self.load_errors.append(e)
        from .load_registration import check_lines

        check_lines(self)

    def _define_header_macro(self, line, rest):
        from .errors import LoadDiagnostic

        if not rest:
            # v24 continues past a bare #DEFINE in an ERH file.
            return
        match = IDENT.match(rest)
        if not match:
            self.load_errors.append(EraError('Invalid #DEFINE', line.location, 'E_SYNTAX'))
            return
        name = match.group().upper()
        if name in self.macros:
            # HeaderFileLoader checks the name before parsing the replacement.
            self.definition_diagnostics.append(LoadDiagnostic(
                2, 'duplicate_macro', line.location, '',
                f'マクロ名{name}は既にマクロ名に使用されています',
                len(self.definition_diagnostics), phase='lexical-registration',
            ))
            return
        tail = rest[match.end():]
        if tail.startswith('('):
            # v24 checks the parameter declaration before rejecting function macros.
            parameters, close, replacement = tail[1:].partition(')')
            names = [name.strip() for name in parameters.split(',')]
            code = 'E_SYNTAX'
            if not close:
                message = "字句解析中に対応する')'のない'('を発見しました"
            elif not parameters.strip():
                message = '関数型マクロの引数を0個にすることはできません'
            elif not all(IDENT.fullmatch(name) for name in names):
                message = '置換元の引数指定の書式が間違っています'
            elif len(set(names)) != len(names):
                message = '置換元の引数に同じ文字が2回以上使われています'
            elif not replacement.strip():
                message = '置換先の式がありません'
            else:
                message = '関数型マクロは宣言できません'
                code = 'E_UNSUPPORTED'
            self.load_errors.append(HeaderDeclarationError(message, line.location, code))
            return
        self.macros[name] = tail.strip()

    def _lines(self, path):
        if not self.analysis_driver and not path.resolve().is_relative_to(self.root):
            raise EraError(f'Source leaves root: {path}', code='E_PATH')
        source_file = (
            str(path.resolve())
            if self.analysis_driver
            else path.relative_to(self.root).as_posix()
        )
        saved = self._reload_sources.get(path) if self._reload_sources is not None else None
        if saved is None:
            text, encoding = read_text(path, self.encoding)
            physical_lines = source_lines(text)
            metadata = {'file': source_file, 'encoding': encoding, 'bytes': path.stat().st_size}
        else:
            physical_lines, metadata = saved
        self.original_source[source_file] = physical_lines
        self.files.append(metadata)
        analysis_preprocessor = None
        if self.analysis_driver and path.suffix.lower() == '.erb':
            from .analysis_preprocessor import AnalysisPreprocessor

            analysis_preprocessor = AnalysisPreprocessor(self, source_file)
        full_indent = self.allow_full_space or path.suffix.lower() != '.erb'
        indentation = ' \t\u3000' if full_indent else ' \t'
        conditions = []
        skipping = 0
        continued = []
        begin = None
        for no, raw in enumerate(physical_lines, 1):
            if self.renames and '[[' in raw and ']]' in raw:
                # Apply each entry once in CSV order, on each physical line.
                for key, replacement in self.renames.items():
                    raw = raw.replace('[[' + key + ']]', replacement)
            loc = Location(source_file, no)
            joined = begin is not None
            if joined:
                # EraStreamReader appends each body line verbatim, then one space.
                boundary = raw.lstrip()
                if boundary.startswith('}'):
                    if boundary.rstrip() != '}':
                        raise EraError(
                            "行連結終端記号'}'の行に'}'以外の文字を含めることはできません",
                            loc, 'E_SYNTAX',
                        )
                    raw = ' '.join(continued) + ' ' if continued else ''
                    loc = begin
                    continued.clear()
                    begin = None
                else:
                    if boundary == '{':
                        raise EraError("予期しない行連結始端記号'{'が見つかりました", loc, 'E_SYNTAX')
                    continued.append(raw)
                    continue
            # Reference Emuera skips leading whitespace but keeps the rest of
            # the logical line intact.  Do not `.strip()` here: PRINT/PRINTFORM
            # can intentionally use trailing or full-width spaces as display data.
            raw_line = raw.lstrip(indentation)
            if raw_line.startswith(';!;'):
                raw_line = raw_line[3:].lstrip(indentation)
            raw_match = re.match(r'[A-Za-z_][A-Za-z_0-9]*', raw_line)
            raw_op = raw_match[0].upper() if raw_match else ''
            raw_spec = command_spec(raw_op) or {}
            line = (
                raw_line
                if raw_spec.get('preserve_raw_semicolons')
                else strip_comment(raw_line)
            )
            if analysis_preprocessor is not None:
                if analysis_preprocessor.consume(
                    line.rstrip(' \t\u3000'), loc.line, physical_lines[loc.line - 1],
                ):
                    continue
            else:
                up = line.rstrip(' \t\u3000').upper()
                if up == '[SKIPSTART]':
                    skipping += 1
                    continue
                if up == '[SKIPEND]':
                    if not skipping:
                        raise EraError('Unmatched SKIPEND', loc, 'E_SYNTAX')
                    skipping -= 1
                    continue
                if skipping:
                    continue
                cond = re.fullmatch(r'\[IF\s+([^\]]+)\]', up)
                if up in ('[IF_DEBUG]', '[IF_NDEBUG]') or cond:
                    active = (
                        (cond[1].strip() in self.macros)
                        if cond
                        else self.debug if up == '[IF_DEBUG]' else not self.debug
                    )
                    conditions.append([active, active, False])
                    continue
                elseif = re.fullmatch(r'\[ELSEIF\s+([^\]]+)\]', up)
                if up == '[ELSE]' or elseif:
                    if not conditions:
                        raise EraError(
                            'Unmatched preprocessor ELSE/ELSEIF', loc, 'E_SYNTAX'
                        )
                    top = conditions[-1]
                    if top[2]:
                        raise EraError('Duplicate preprocessor ELSE', loc, 'E_SYNTAX')
                    active = not top[1] and (
                        True if not elseif else elseif[1].strip() in self.macros
                    )
                    top[0] = active
                    top[1] |= active
                    top[2] = not bool(elseif)
                    continue
                if up == '[ENDIF]':
                    if not conditions:
                        raise EraError('Unmatched preprocessor ENDIF', loc, 'E_SYNTAX')
                    conditions.pop()
                    continue
                if not all(c[0] for c in conditions):
                    continue
            if not joined and raw_line.startswith('}'):
                raise EraError("予期しない行連結終端記号'}'が見つかりました", loc, 'E_SYNTAX')
            if not joined and raw_line.startswith('{'):
                if raw.strip() != '{':
                    raise EraError(
                        "行連結始端記号'{'の行に'{'以外の文字を含めることはできません",
                        loc, 'E_SYNTAX',
                    )
                begin = loc
                continue
            try:
                line_op, line_arg = command(line)
            except EraError as e:
                e.location = e.location or loc
                raise
            if line_op == '#DEFINE' and path.suffix.lower() != '.erh':
                rest = line_arg.strip()
                m = IDENT.match(rest)
                if m and not rest[m.end() :].startswith('('):
                    self.macros[m.group().upper()] = rest[m.end() :].strip()
            if not line.rstrip(indentation):
                continue
            structural = line.rstrip(' \t\u3000')
            if structural.startswith('['):
                raise Unsupported(f'Preprocessor {structural}', loc)
            yield SourceLine(line, loc)
        if begin is not None:
            raise EraError(
                "行連結始端記号'{'が使われましたが終端記号'}'が見つかりません", begin, 'E_SYNTAX',
            )
        if analysis_preprocessor is not None:
            analysis_preprocessor.finish()
        if conditions or skipping:
            raise EraError(
                'Unclosed preprocessor block',
                Location(source_file, len(physical_lines)),
                'E_SYNTAX',
            )

    def expand(self, text: str) -> str:
        """Object-like macros outside quoted strings; FORMs expand their expressions at runtime."""
        if not self.macros:
            return text
        # src1824+v24 LexicalAnalyzer.cs:1047–1078 counts expansions,
        # including substitutions expanded again, for this token sequence.
        expansion_count = 0
        while True:
            if '"' not in text and '\\' not in text:
                pieces = []
                end = 0
                for match in IDENT.finditer(text):
                    word = match.group()
                    replacement = self.macros.get(word.upper())
                    if replacement is not None:
                        expansion_count += 1
                        if expansion_count > 100:
                            raise EraError(_MACRO_LIMIT_MESSAGE, code='E_MACRO')
                        pieces.extend((text[end:match.start()], replacement))
                        end = match.end()
                if not pieces:
                    return text
                pieces.append(text[end:])
                text = ''.join(pieces)
                if len(text) > 1_000_000:
                    raise EraError('Macro expansion size limit', code='E_MACRO')
                continue
            output = []
            i = 0
            changed = False
            quote = False
            escape = False
            while i < len(text):
                c = text[i]
                if escape:
                    output.append(c)
                    escape = False
                    i += 1
                    continue
                if c == '\\':
                    output.append(c)
                    escape = True
                    i += 1
                    continue
                if c == '"':
                    quote = not quote
                    output.append(c)
                    i += 1
                    continue
                if not quote:
                    m = IDENT.match(text, i)
                    if m:
                        word = m.group()
                        replacement = self.macros.get(word.upper())
                        if replacement is None:
                            output.append(word)
                        else:
                            expansion_count += 1
                            if expansion_count > 100:
                                raise EraError(_MACRO_LIMIT_MESSAGE, code='E_MACRO')
                            output.append(replacement)
                            changed = True
                        i = m.end()
                        continue
                output.append(c)
                i += 1
            result = ''.join(output)
            if not changed:
                return result
            if len(result) > 1_000_000:
                raise EraError('Macro expansion size limit', code='E_MACRO')
            text = result

    def event_groups(self, name):
        fs = self.functions.get(name.upper(), [])
        only = [f for f in fs if 'ONLY' in f.attributes]
        if only:
            return [only[:1]]
        pri = [f for f in fs if 'PRI' in f.attributes]
        normal = [f for f in fs if not ({'PRI', 'LATER'} & f.attributes)]
        later = [f for f in fs if 'LATER' in f.attributes]
        return [group for group in (pri, normal, later) if group]

    def event_functions(self, name):
        return [f for group in self.event_groups(name) for f in group]


class Compiler:
    def __init__(self, func, warnings=None, definition_diagnostics=None, *, original_source=None):
        self.warnings = warnings if warnings is not None else []
        self.definition_diagnostics = definition_diagnostics if definition_diagnostics is not None else []
        self.original_source = original_source if original_source is not None else {}
        self.func = func
        self.lines = func.lines
        self.i = 0
        self.code = func.code
        self.loops = []
        self.location = func.location
        self.label_locations: dict[str, Location] | None = None

    def emit(self, op, arg, loc, jump=-1, data=None):
        n = len(self.code)
        self.code.append(Instruction(op, arg, loc, jump, data))
        return n

    def compile(self):
        noskip = None
        invalid_noskip = {}
        for line in self.lines:
            self.location = line.location
            op, arg = command(line.text)
            if op == 'NOSKIP':
                if noskip:
                    invalid_noskip[line.location] = (
                        'NOSKIP系命令が入れ子にされています'
                    )
                else:
                    noskip = line.location
            elif op == 'ENDNOSKIP':
                if noskip is None:
                    invalid_noskip[line.location] = (
                        '対応するNOSKIP系命令のないENDNOSKIPです'
                    )
                else:
                    noskip = None
        if noskip is not None:
            invalid_noskip[noskip] = 'NOSKIPに対応するENDNOSKIPが見つかりません'
        self.invalid_noskip = invalid_noskip
        self.block(set())

    def _compile_conditional(self, line, arg):
        """Consume IF arms and patch condition/exits in their original order.

        The opening line is already consumed. Recursive block calls leave their
        stop marker unconsumed; this construct consumes it at the existing point.
        Generated code/labels and compiler position are retained on failure.
        """
        exits = []
        cond = self.emit('_IF', arg, line.location)
        opening_cond = cond
        while True:
            stop = self.block({'ELSEIF', 'ELSE', 'ENDIF'})
            if stop is None:
                self.code[cond].jump = len(self.code)
                break
            marker = self.lines[self.i]
            _, tail = command(marker.text)
            self.i += 1
            if stop == 'ENDIF':
                self.code[cond].jump = len(self.code)
                break
            exits.append(self.emit('_JMP', '', marker.location))
            self.code[cond].jump = len(self.code)
            if stop == 'ELSE':
                stop = self.block({'ENDIF'})
                if stop is None:
                    self.code[cond].jump = len(self.code)
                else:
                    self.i += 1
                break
            cond = self.emit('_IF', tail, marker.location)
        if stop is None:
            # v24 warns at load and faults at the opening IF if it is reached.
            self.func.structure_diagnostics.append((
                opening_cond, 2, 'IFに対応するENDIFが見つかりません'
            ))
        for n in exits:
            self.code[n].jump = len(self.code)

    def _compile_loop(self, line, op, arg, construct):
        """Lower loop body, then closer/step, then break and continue targets.

        The opening line is already consumed. Recursive block calls leave their
        stop marker unconsumed; this construct consumes it at the existing point.
        Generated code/labels and compiler position are retained on failure.
        """
        start = len(self.code)
        begin = self.emit(construct['primitive'], arg, line.location)
        if op == 'REPEAT':
            # ErbLoader checks every enclosing REPEAT on the nesting stack.
            for loop in self.loops:
                if loop['op'] == 'REPEAT':
                    self.func.structure_diagnostics.append((
                        begin, 1, 'REPEAT文が入れ子にされています（無限ループの恐れがあります）'
                    ))
        self.loops.append({'op': op, 'break': [], 'continue': []})
        ending = construct['closes_with']
        stop = self.block({ending})
        step = len(self.code)
        if stop is None:
            # ErbLoader warns for each opener left on the nesting stack. The
            # opener faults only when reached, before evaluating its operands.
            self.func.structure_diagnostics.append((
                begin, 2, f'{op}に対応する{ending}が見つかりません'
            ))
        else:
            endline = self.lines[self.i]
            self.i += 1
            if op == 'WHILE' or (op == 'DO' and self.loops[-1]['continue']):
                sites = [(None, endline.location)]
                sites.extend((p, self.code[p].location) for p in self.loops[-1]['continue'])
                condition = arg if op == 'WHILE' else command(endline.text)[1]
                budget_site = line.location if op == 'WHILE' else endline.location
                tests = []
                for branch, site in sites:
                    if branch is not None:
                        self.code[branch].jump = len(self.code)
                    if op == 'WHILE':
                        # WEND consumes a VM step before the repeated WHILE.
                        self.emit('_JMP', '', endline.location, len(self.code) + 1)
                    # v24 evaluates the condition at the reached closer or CONTINUE.
                    test = self.emit('_LOOP_TEST', condition, budget_site, start + 1)
                    tests.append((test, site))
                for test, site in tests:
                    self.code[test].data = (len(self.code), site)
            elif op == 'DO':
                _, test = command(endline.text)
                self.emit('_LOOP', test, endline.location, start + 1, data=start)
            else:
                self.emit('_STEP', '', endline.location, start + 1, data=start)
        end = len(self.code)
        self.code[begin].jump = end
        self.code[begin].data = step
        loop = self.loops.pop()
        for p in loop['break']:
            self.code[p].jump = end
            self.code[p].data = start
        if op not in ('WHILE', 'DO') or stop is None:
            for p in loop['continue']:
                self.code[p].jump = step

    def _compile_select(self, line, arg):
        """Build CASE search links and select-exit markers before ENDSELECT.

        The opening line is already consumed. Recursive block calls leave their
        stop marker unconsumed; this construct consumes it at the existing point.
        Generated code/labels and compiler position are retained on failure.
        """
        select = self.emit('_SELECT', arg, line.location)
        exits = []
        previous = None
        while self.i < len(self.lines):
            mark = self.lines[self.i]
            self.i += 1
            if mark.registration_error is not None:
                continue
            case, val = command(mark.text)
            if case == 'ENDSELECT':
                break
            if case not in ('CASE', 'CASEELSE'):
                raise EraError('Expected CASE', mark.location, 'E_SYNTAX')
            if previous is not None:
                self.code[previous].jump = len(self.code)
                self.code[exits[-1]].data = ('select_exit', len(self.code))
            previous = self.emit(
                '_CASE', val, mark.location, data=(select, case == 'CASEELSE')
            )
            stop = self.block({'CASE', 'CASEELSE', 'ENDSELECT'})
            if stop is not None:
                exits.append(self.emit('_JMP', '', mark.location))
        else:
            # ErbLoader marks the opener. The VM stops only if it is reached.
            self.func.structure_diagnostics.append((
                select, 2, 'SELECTCASEに対応するENDSELECTが見つかりません'
            ))
            return
        end = len(self.code)
        if previous is not None:
            self.code[previous].jump = end
        for p in exits:
            self.code[p].jump = end
        self.emit('_ENDSELECT', '', line.location, data=select)

    def _compile_data(self, line, op, arg):
        """Collect DATA alternatives/groups without evaluation or RNG consumption.

        The opening line is already consumed. Recursive block calls leave their
        stop marker unconsumed; this construct consumes it at the existing point.
        Malformed terminators become runtime faults so uncalled bodies remain
        loadable, matching src1824's reached-versus-uncalled behavior.
        """
        alternatives = []
        group = None
        nested = None
        while self.i < len(self.lines):
            d = self.lines[self.i]
            self.i += 1
            if d.registration_error is not None:
                continue
            dop, darg = command(d.text)
            if dop == 'ENDDATA':
                if nested is not None:
                    # src1824 keeps collecting after the warned inner opener,
                    # so this closer ends the outer block here.
                    break
                if group is not None:
                    # Inside a DATALIST the closer is an unusable command; the
                    # cascade still ends in an unclosed block at EOF, which
                    # faults when the opener is reached.
                    continue
                break
            if dop == 'DATALIST':
                if group is not None:
                    raise EraError('Nested DATALIST', d.location, 'E_SYNTAX')
                group = []
            elif dop == 'ENDLIST':
                if group is None:
                    raise EraError('Unmatched ENDLIST', d.location, 'E_SYNTAX')
                alternatives.append(group)
                group = None
            elif dop in ('DATA', 'DATAFORM'):
                item = (dop, darg)
                if group is None:
                    alternatives.append([item])
                else:
                    group.append(item)
            elif dop in SYNTAX_SPECS and SYNTAX_SPECS[dop].get('kind') == 'data':
                # src1824 warns and skips a nested PRINTDATA/STRDATA opener,
                # but keeps collecting the following DATA lines for the outer
                # block; the closer after them ends the outer block.
                if nested is None:
                    nested = d
            else:
                raise Unsupported(f'{dop} inside {op}', d.location)
        else:
            # EOF without a closer: src1824 loads on with a Lv2 warning and
            # faults only when the malformed block is actually reached.
            marker = self.emit('_DATA', arg, line.location, data=(op, alternatives))
            self.func.structure_diagnostics.append((
                marker, 2, f'{op}に対応するENDDATAが見つかりません'
            ))
            return
        if group is not None:
            marker = self.emit('_DATA', arg, line.location, data=(op, alternatives))
            if nested is not None:
                inner = nested.text.split()[0]
                self.func.structure_diagnostics.append((
                    marker, 1,
                    f"{op}構文に使用できない命令'{inner}'が含まれています",
                ))
            self.func.structure_diagnostics.append((
                marker, 2, f'{op}に対応するENDDATAが見つかりません'
            ))
            return
        marker = self.emit('_DATA', arg, line.location, data=(op, alternatives))
        if nested is not None:
            inner = nested.text.split()[0]
            self.func.structure_diagnostics.append((
                marker, 1,
                f"{op}構文に使用できない命令'{inner}'が含まれています",
            ))
        if not alternatives:
            # ErbLoader warns at ENDDATA for a block with no alternatives.
            self.func.structure_diagnostics.append((
                marker, 1,
                f'{op}命令に表示データがありません（この命令は無視されます）',
                d.location,
            ))

    def _compile_goto_label(self, line):
        def warn(level, category, message):
            physical_lines = self.original_source.get(line.location.path)
            source = line.text if physical_lines is None else physical_lines[line.location.line - 1]
            self.definition_diagnostics.append(LoadDiagnostic(
                level, category, line.location, source, message,
                len(self.definition_diagnostics), phase='lexical-registration',
            ))

        # LogicalLineParser.ParseLabelLine in src1824+v24, lines 288–319.
        label = line.text[1:].strip()
        match = IDENT.match(label)
        if match and match.end() < len(label):
            from .expr import tokenize
            from .load_registration import header_delimiters

            tail = label[match.end():]
            try:
                header_delimiters(tail)
                tokenize(tail)
            except EraError:
                # Keep the existing handling of malformed suffixes until the
                # full dollar-label lexical error path is supported.
                pass
            else:
                warn(1, 'goto_label_arguments', '$で始まるラベルに引数が設定されています')
                label = match[0]

        label = label.upper()
        if label in self.func.labels:
            # ErbLoader.cs:391–398 warns. LabelDictionary.cs:211–220
            # keeps the first definition in the current function.
            first = self.label_locations.get(label) if self.label_locations else None
            if first is None or not IDENT.fullmatch(label):
                raise EraError(f'Duplicate label ${label}', line.location, 'E_DUPLICATE')
            warn(
                2, 'duplicate_goto_label',
                f'ラベル名${label}は既に同じ関数内({Path(first.path).name}の{first.line}行目)で使用されています',
            )
            return
        self.func.labels[label] = len(self.code)
        if self.label_locations is None:
            self.label_locations = {}
        self.label_locations[label] = line.location

    def block(self, stops):
        """Consume source lines until an unconsumed stop marker or EOF.

        Source index advances before label/construct handling. Each lowering
        helper owns its full nested construct, code emission and jump patching.
        No ERB values are evaluated here: emitted expressions run later in VM.
        """
        while self.i < len(self.lines):
            line = self.lines[self.i]
            self.location = line.location
            op, arg = command(line.text)
            if op in stops:
                return op
            self.i += 1
            if line.text.startswith('$'):
                self._compile_goto_label(line)
                continue
            construct = SYNTAX_SPECS.get(op)
            kind = construct['kind'] if construct else None
            if kind == 'conditional':
                self._compile_conditional(line, arg)
                continue
            if kind == 'single_if':
                cond = self.emit('_IF', arg, line.location)
                if self.i >= len(self.lines):
                    self.func.structure_diagnostics.append((
                        cond, 2, 'SIF文の次の行がありません'
                    ))
                    self.code[cond].jump = len(self.code)
                    continue
                n = self.lines[self.i]
                nop, narg = command(n.text)
                if nop == 'IF' or n.text.startswith('$'):
                    # SIF_Instruction.SetJumpTo marks the SIF itself as faulty.
                    # Leave the following IF or label for ordinary lowering.
                    invalid_target = 'IF文' if nop == 'IF' else 'ラベル行'
                    self.func.structure_diagnostics.append((
                        cond, 2, f'SIF文の次の行を{invalid_target}にすることはできません'
                    ))
                    self.code[cond].jump = len(self.code)
                    continue
                self.i += 1
                if (SYNTAX_SPECS.get(nop) or {}).get('kind') in {
                    'conditional',
                    'single_if',
                    'loop',
                    'select',
                    'data',
                    'try_list',
                    'try_catch',
                    'marker',
                }:
                    raise Unsupported(
                        'Structured statement immediately after SIF', n.location
                    )
                self.simple(nop, narg, n.location)
                self.code[cond].jump = len(self.code)
                continue
            if kind == 'loop':
                self._compile_loop(line, op, arg, construct)
                continue
            if kind == 'select':
                self._compile_select(line, arg)
                continue
            if kind == 'data':
                self._compile_data(line, op, arg)
                continue
            if op in {'DATA', 'DATAFORM', 'DATALIST', 'ENDLIST'}:
                # These lines are meaningful only inside a PRINTDATA/STRDATA
                # block. Preserve them as deferred faults so uncalled bodies
                # remain loadable and reached orphans stop at their own line.
                messages = {
                    'DATA': '対応するPRINTDATA系命令のないDATAです',
                    'DATAFORM': '対応するPRINTDATA系命令のないDATAFORMです',
                    'DATALIST': '対応するPRINTDATA系命令のないDATALISTです',
                    'ENDLIST': '対応するDATALISTのないENDLISTです',
                }
                marker = self.emit(op, arg, line.location)
                self.func.structure_diagnostics.append((
                    marker, 2, messages[op]
                ))
                continue
            if op == 'ENDDATA':
                # src1824 warns at load and faults only when it is reached.
                marker = self.emit(op, arg, line.location)
                self.func.structure_diagnostics.append((
                    marker, 2, '対応するPRINTDATA系命令もしくはSTRDATAのないENDDATAです'
                ))
                continue
            if kind == 'try_catch':
                n = self.emit(op, arg, line.location)
                stop = self.block({'CATCH'})
                if stop is None:
                    raise EraError('TRYC without CATCH', line.location, 'E_SYNTAX')
                catch_location = self.lines[self.i].location
                self.i += 1
                skip = self.emit('_JMP', '', line.location)
                self.code[n].jump = len(self.code)
                if self.block({'ENDCATCH'}) is None:
                    # ErbLoader marks the unmatched CATCH itself. A failed
                    # TRYCCALL jumps past that marker into its handler.
                    self.code[skip].location = catch_location
                    self.func.structure_diagnostics.append((
                        skip, 2, 'CATCHに対応するENDCATCHが見つかりません'
                    ))
                else:
                    self.i += 1
                self.code[skip].jump = len(self.code)
                continue
            if kind == 'try_list':
                choices = []
                while self.i < len(self.lines):
                    d = self.lines[self.i]
                    self.i += 1
                    if d.registration_error is not None:
                        continue
                    dop, darg = command(d.text)
                    if dop == 'ENDFUNC':
                        break
                    if dop != 'FUNC':
                        raise EraError(
                            'Expected FUNC or ENDFUNC', d.location, 'E_SYNTAX'
                        )
                    choices.append(darg)
                else:
                    # The loader warns at the opening instruction. The VM
                    # faults there only if execution reaches the list.
                    marker = self.emit('_TRYLIST', op, line.location, data=choices)
                    self.func.structure_diagnostics.append((
                        marker, 2, f'{op}に対応するENDFUNCが見つかりません'
                    ))
                    continue
                self.emit('_TRYLIST', op, line.location, data=choices)
                continue
            if op in {'CATCH', 'ENDCATCH'}:
                # ErbLoader warns at load and faults only upon reaching it.
                marker = self.emit(op, arg, line.location)
                message = (
                    '対応するTRYC系命令がありません' if op == 'CATCH'
                    else '対応するCATCHのないENDCATCHです'
                )
                self.func.structure_diagnostics.append((marker, 2, message))
                continue
            if op in {'NOSKIP', 'ENDNOSKIP'}:
                marker = self.emit(op, arg, line.location)
                message = self.invalid_noskip.get(line.location)
                if message is not None:
                    self.func.structure_diagnostics.append((marker, 2, message))
                continue
            if op in {'WEND', 'NEXT', 'REND', 'LOOP'}:
                # A mismatched closer leaves the enclosing construct open.
                parent = {'WEND': 'WHILE', 'NEXT': 'FOR', 'REND': 'REPEAT', 'LOOP': 'DO'}[op]
                marker = self.emit(op, arg, line.location)
                self.func.structure_diagnostics.append((
                    marker, 2, f'対応する{parent}の無い{op}文です'
                ))
                continue
            if op in {'CASE', 'CASEELSE'}:
                marker = self.emit(op, arg, line.location)
                self.func.structure_diagnostics.append((
                    marker, 2, f'SELECTCASE～ENDSELECTの外で{op}文が使われました'
                ))
                continue
            if op in {
                'ELSEIF',
                'ELSE',
                'ENDIF',
                'ENDSELECT',
                'ENDFUNC',
            }:
                raise EraError(f'Unmatched {op}', line.location, 'E_SYNTAX')
            self.simple(op, arg, line.location)
        return None

    def simple(self, op, arg, loc):
        if op == '_ASSIGN':
            found = find_assignment(arg, legacy=True)
            if found and found[1] == '==':
                # Parse the destination, not an arbitrary comparison expression.
                # Only this statement category accepts the old spelling.
                from .expr import parse

                if parse(found[0])[0] != 'var':
                    raise EraError(
                        'Legacy assignment requires a variable destination',
                        loc,
                        'E_SYNTAX',
                    )
                message = '代入演算子に"=="が使われています'
                self.warnings.append(f'{loc}: {message}（eramaker互換として代入）')
                self.definition_diagnostics.append(LoadDiagnostic(
                    0, 'assignment_alias', loc, arg, message,
                    len(self.definition_diagnostics), phase='lexical-registration',
                ))
                arg = found[0] + ' = ' + found[2]
        if op in ('BREAK', 'CONTINUE'):
            if not self.loops:
                marker = self.emit(op, arg, loc)
                self.func.structure_diagnostics.append((
                    marker, 2, f'REPEAT, FOR, WHILE, DOの中以外で{op}文が使われました'
                ))
                return
            p = self.emit('_BREAK' if op == 'BREAK' else '_JMP', '', loc)
            self.loops[-1]['break' if op == 'BREAK' else 'continue'].append(p)
        else:
            self.emit(op, arg, loc)
