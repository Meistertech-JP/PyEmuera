"""Narrow native fatal-diagnostic projections; internal error codes stay intact.

HeaderFileLoader catches an unclosed quote as a level-2 header warning, then
Process.Initialize stops. endNormal is instead a runtime system-flow error.
Do not infer the same phase from the error code alone or run script expressions.
"""


def describe(error):
    from .errors import (CharacterSaveDeclarationError, GraphicsPenWidthReadError,
                         HeaderDeclarationError, SpriteAnimationTargetError,
                         UnicodeByteIndexError, Utf16ScalarError, VarSizeDimensionReadError,
                         VarSizeMacroReadError)

    location = error.location
    if isinstance(error, (GraphicsPenWidthReadError, SpriteAnimationTargetError,
                          UnicodeByteIndexError, Utf16ScalarError, VarSizeDimensionReadError,
                          VarSizeMacroReadError)) and location is not None:
        filename = location.path.replace('\\', '/').rsplit('/', 1)[-1]
        message = (error.diagnostic_message or
                   'System.NullReferenceException:オブジェクト参照がオブジェクト インスタンスに設定されていません。')
        return {
            'phase': 'runtime-unexpected',
            'severity': 'error',
            'stops_execution': True,
            'file': location.path,
            'line': location.line,
            'message': message,
            'lines': [f'{filename}の{location.line}行目で予期しないエラーが発生しました:Emuera1824+v24',
                      *message.split('\n')],
        }
    if (
        (isinstance(error, HeaderDeclarationError)
         or (error.code == 'E_SYNTAX' and error.message == 'Unclosed quoted string'))
        and location is not None
        and location.path.lower().endswith('.erh')
    ):
        message = error.message if isinstance(error, HeaderDeclarationError) else '"が閉じられていません'
        additional = error.additional_locations if isinstance(error, CharacterSaveDeclarationError) else ()
        warnings = []
        for warning_location in (location, *additional):
            filename = warning_location.path.replace('\\', '/').rsplit('/', 1)[-1]
            warnings.append(f'警告Lv2:{filename}:{warning_location.line}行目:{message}')
        return {
            'phase': 'header-load',
            'severity': 2,
            'stops_execution': True,
            'file': location.path,
            'line': location.line,
            'message': message,
            'lines': [
                *warnings,
                'ERHの読み込み中にエラーが発生したため処理を終了しました',
            ],
        }
    if (
        error.code == 'E_FLOW'
        and error.message == '@SYSTEM_TITLE returned without BEGIN/LOADDATA/QUIT'
    ):
        message = '予期しないスクリプト終端です'
        return {
            'phase': 'runtime-system-flow',
            'severity': 'error',
            'stops_execution': True,
            'file': None,
            'line': None,
            'message': message,
            'lines': ['関数の終端でエラーが発生しました:Emuera1824+v24', message],
        }
    return None


def lines(error):
    presentation = describe(error)
    return presentation['lines'] if presentation is not None else [str(error)]
