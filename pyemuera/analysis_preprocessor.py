"""The Emuera ERB preprocessor's warning and recovery rules in analysis mode."""

import re

from .errors import LoadDiagnostic, Location


# LexicalAnalyzer.ReadSingleIdentifier reads until a separator, without macro
# expansion. ErbLoader uses it for both words inside the brackets.
_WORD = re.compile(r"""[^ \t\u3000+*/%=!<>|&^~?#)}\],:({\[$\\'"@.;-]*""")
_OPENERS = {'IF', 'IF_DEBUG', 'IF_NDEBUG', 'SKIPSTART'}
_MATCHES = {
    'ELSEIF': {'ELSEIF'},
    'ELSE': {'ELSEIF'},
    'ENDIF': {'ELSEIF', 'ENDIF'},
    'SKIPEND': {'SKIPEND'},
}
_MISMATCH = {
    'ELSEIF': '不適切な[ELSEIF]です',
    'ELSE': '不適切な[ELSE]です',
    'ENDIF': '対応する[IF]のない[ENDIF]です',
    'SKIPEND': '[SKIPSTART]と対応しない[SKIPEND]です',
}


class AnalysisPreprocessor:
    def __init__(self, program, source_file):
        self.program = program
        self.source_file = source_file
        self.disabled = False
        self.done = False
        self.skipping = False
        # A mismatched closer consumes a match token, but not the saved state.
        self.matches = []
        self.saved = []

    def _warn(self, number, text, message):
        diagnostics = self.program.lexical_diagnostics
        diagnostics.append(LoadDiagnostic(
            1, 'preprocessor', Location(self.source_file, number), text,
            message, len(diagnostics), phase='lexical-registration',
        ))

    def consume(self, line, number, source):
        """Consume a directive or an inactive line. Leave ordinary code to the loader."""
        if not line.startswith('[') or line.startswith('[['):
            return self.disabled
        token = _WORD.match(line, 1)
        name = token[0]
        tail = line[token.end():].lstrip(' \t\u3000')
        argument = _WORD.match(tail)
        value = argument[0]
        tail = tail[argument.end():]
        if not name or not tail.startswith(']'):
            self._warn(number, source, '[]の使い方が不正です')
        message = self._advance(name, value)
        if message:
            self._warn(number, source, message)
        if tail[1:]:
            self._warn(number, source, f'[{name}]の後ろは無視されます。')
        return True

    def _advance(self, name, value):
        if name not in _OPENERS and name not in _MATCHES:
            return '認識できないプリプロセッサです'
        needs_value = name in ('IF', 'ELSEIF')
        if needs_value and not value:
            return f'{name}に引数がありません'
        if not needs_value and value:
            return f'{name}に余分な引数があります'
        if name in _OPENERS:
            if name == 'SKIPSTART' and self.skipping:
                return '[SKIPSTART]が重複して使用されています'
            self.saved.append((self.disabled, self.done))
            if name == 'SKIPSTART':
                self.matches.append('SKIPEND')
                self.skipping = True
                self.disabled, self.done = True, False
            else:
                self.matches.append('ELSEIF')
                active = (value.upper() in self.program.macros if name == 'IF'
                          else self.program.debug == (name == 'IF_DEBUG'))
                self.disabled, self.done = not active, active
        else:
            previous = self.matches.pop() if self.matches else None
            if previous not in _MATCHES[name]:
                return _MISMATCH[name]
            if name in ('ENDIF', 'SKIPEND'):
                self.disabled, self.done = self.saved.pop()
                if name == 'SKIPEND':
                    self.skipping = False
            elif name == 'ELSE':
                self.matches.append('ENDIF')
                self.disabled, self.done = self.done, True
            else:
                self.matches.append('ELSEIF')
                self.disabled = self.done or value.upper() not in self.program.macros
                self.done |= not self.disabled
        self.disabled |= self.skipping
        return None

    def finish(self):
        if self.matches:
            expected = self.matches[-1]
            if expected == 'ELSEIF':
                expected = 'ENDIF'
            self._warn(-1, '', f'[{expected}]がありません')
