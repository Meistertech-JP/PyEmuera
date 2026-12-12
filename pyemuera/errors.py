from __future__ import annotations
from dataclasses import dataclass
import traceback
from pathlib import Path


@dataclass(frozen=True)
class Location:
    path: str
    line: int

    def __str__(self) -> str:
        return f"{self.path}:{self.line}"


class EraError(Exception):
    def __init__(
        self,
        message: str,
        location: Location | None = None,
        code: str = "E_RUNTIME",
        *,
        diagnostic_message: str | None = None,
    ):
        super().__init__(message)
        self.message, self.location, self.code = message, location, code
        self.diagnostic_message = diagnostic_message
        self.era_stack: list[dict] = []

    def __str__(self) -> str:
        pos = f"{self.location}: " if self.location else ""
        from .diagnostic_format import reference_message

        return f"{pos}{self.code}: {(self.diagnostic_message if self.diagnostic_message is not None else reference_message(self.message,self.code))}"

    def as_dict(self) -> dict:
        from .diagnostic_format import reference_message

        result = {
            "code": self.code,
            "message": self.message,
            "diagnostic_message": (
                self.diagnostic_message
                if self.diagnostic_message is not None
                else reference_message(self.message, self.code)
            ),
            "internal_message": self.message,
            "file": self.location.path if self.location else None,
            "line": self.location.line if self.location else None,
            "stack": self.era_stack,
        }
        from .fatal_presentation import describe

        presentation = describe(self)
        if presentation is not None:
            result['diagnostic_message'] = presentation['message']
            result['diagnostic_presentation'] = presentation
        return result


class HeaderDeclarationError(EraError):
    """A native header diagnostic that ends loading before script execution."""


class CharacterSaveDeclarationError(HeaderDeclarationError):
    """A character SAVEDATA declaration rejected in nonbinary mode."""

    additional_locations: tuple[Location, ...] = ()


class ReferenceDeclarationError(EraError):
    """An invalid private REF declaration reported by the ERB loader."""


class LocalPersistenceDeclarationError(EraError):
    """A local declaration cannot use a persistence keyword."""

    def __init__(self, flag):
        super().__init__(f'ローカル変数の宣言に{flag}キーワードは指定できません', code='E_DECLARATION')


class SpriteAnimationTargetError(EraError):
    """Native SPRITEANIMEADDFRAME fails before reading the bitmap ID."""


class GraphicsPenWidthReadError(EraError):
    """Native GSETPEN reads a third argument from a two-argument array."""

    def __init__(self):
        super().__init__(
            'GSETPEN pen width argument index is out of range', code='E_INTERNAL',
            diagnostic_message='System.IndexOutOfRangeException:インデックスが配列の境界外です。',
        )


class Utf16ScalarError(EraError):
    """Native UTF-16 conversion cannot read a scalar at this code-unit index."""

    def __init__(self, index, *, high=False):
        if high:
            internal = 'Unpaired UTF-16 high surrogate'
            reason = ('下位サロゲートを後ろに伴わない上位サロゲート文字が見つかりました。'
                      '入力がこのエンコードにないか、または')
        else:
            internal = 'Index points at a UTF-16 low surrogate'
            reason = ('上位サロゲートに先導されない下位サロゲート文字が見つかりました。'
                      '入力がこのエンコードにないか、')
        super().__init__(
            internal, code='E_ARGUMENT',
            diagnostic_message=(
                f'System.ArgumentException:インデックス: {index} で、{reason}'
                '有効な Unicode (UTF-16) 文字が含まれていません。\nパラメーター名:s'
            ),
        )


class UnicodeByteIndexError(EraError):
    """Native UNICODEBYTE reads a 32-bit value from an empty UTF-32 buffer."""

    def __init__(self):
        super().__init__(
            'UNICODEBYTE requires a nonempty string', code='E_ARGUMENT',
            diagnostic_message=(
                'System.ArgumentOutOfRangeException:インデックスが範囲を超えています。'
                '負でない値で、コレクションのサイズよりも小さくなければなりません。'
                '\nパラメーター名:startIndex'
            ),
        )


class VarSizeMacroReadError(EraError):
    """Native VARSIZE's identifier reader dereferences a missing macro IDWord."""

    def __init__(self, name):
        super().__init__(
            f'VARSIZE cannot read macro {name} as an identifier', code='E_MACRO',
            diagnostic_message='System.NullReferenceException:オブジェクト参照がオブジェクト インスタンスに設定されていません。',
        )


class VarSizeDimensionReadError(EraError):
    """A negative VARSIZE axis reaches the native array dimension read."""

    def __init__(self):
        super().__init__(
            'VARSIZE axis outside rank', code='E_INDEX',
            diagnostic_message='System.IndexOutOfRangeException:インデックスが配列の境界外です。',
        )


class Unsupported(EraError):
    def __init__(self, message: str, location: Location | None = None):
        super().__init__(message, location, "E_UNSUPPORTED")


@dataclass(frozen=True)
class LoadDiagnostic:
    severity: int
    category: str
    location: Location
    source_text: str
    reference_message: str
    display_order: int
    phase: str = 'load-time'
    internal_message: str | None = None
    reference_stack: tuple[str, ...] = ()

    def as_dict(self):
        result = {
            'kind': 'warning',
            'severity': self.severity,
            'category': self.category,
            'file': self.location.path,
            'line': self.location.line,
            'source_text': self.source_text,
            'diagnostic_phase': self.phase,
            'reference_message': self.reference_message,
            'display_order': self.display_order,
            'internal_message': self.internal_message,
        }
        if self.reference_stack:
            result['reference_stack'] = list(self.reference_stack)
        return result


class InternalError(EraError):
    """Unexpected Python fault, with bounded developer diagnostics.

    Do not echo arbitrary exception text, source contents or local values into
    ERB reports. The original exception remains available through __cause__.
    """

    def __init__(self, cause: Exception, location: Location | None = None):
        self.python_exception_type = type(cause).__name__
        self.developer_frames = [
            {'file': Path(f.filename).name, 'line': f.lineno, 'function': f.name}
            for f in traceback.extract_tb(cause.__traceback__)[-16:]
        ]
        super().__init__(
            'Unexpected Python '
            + self.python_exception_type
            + '; engine diagnostic required',
            location,
            'E_INTERNAL',
        )

    def as_dict(self):
        result = super().as_dict()
        result['internal_diagnostic'] = {
            'python_exception_type': self.python_exception_type,
            'frames': self.developer_frames,
            'source_and_locals_included': False,
        }
        return result


class FlowSignal(Exception):
    def __init__(self, state: str):
        self.state = state.upper()


class QuitSignal(Exception):
    pass


class TrainRequest(Exception):
    """A DOTRAIN transfer abandons script frames, but does not BEGIN TRAIN again."""

    def __init__(self, command: int):
        self.command = command
