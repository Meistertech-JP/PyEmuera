"""Japanese and English reference GUI translation controls."""
STRINGS = {
    "menu": ("翻訳", "Translation"),
    "layout_error": ("翻訳欄の表示設定を保存できませんでした", "Could not save translation pane preferences"),
    "appearance_error": ("フォント名と文字サイズ（6～48）を確認してください", "Check the font name and size (6–48)"),
    "show": ("翻訳欄を表示", "Show translation pane"),
    "hide": ("翻訳欄を非表示", "Hide translation pane"),
    "detach": ("翻訳欄を分離", "Detach translation pane"),
    "reattach": ("翻訳欄を再結合", "Reattach translation pane"),
    "appearance": ("翻訳表示の設定…", "Translation appearance…"),
    "font": ("フォント", "Font"),
    "font_size": ("文字サイズ", "Text size"),
    "foreground": ("文字色", "Text color"),
    "background": ("背景色", "Background color"),
    "apply": ("適用", "Apply"),
    "cancel": ("キャンセル", "Cancel"),
    "position_reset": ("翻訳ウィンドウの位置を戻す", "Restore translation window position"),
    "settings": ("翻訳設定…", "Translation settings…"),
    "title": ("翻訳設定", "Translation settings"),
    "engine": ("翻訳エンジン", "Translation engine"),
    "deepl_free": ("DeepL Free", "DeepL Free"),
    "deepl_pro": ("DeepL Pro", "DeepL Pro"),
    "openai": ("OpenAI", "OpenAI"),
    "plamo": ("LM Studio（PLaMo Translate）", "LM Studio (PLaMo Translate)"),
    "lm_studio": ("LM Studio（その他のLLM）", "LM Studio (other LLMs)"),
    "compatible": ("その他のOpenAI互換API", "Other OpenAI-compatible API"),
    "source": ("翻訳元言語", "Source language"),
    "target": ("翻訳先言語", "Target language"),
    "url": ("接続先URL", "Endpoint URL"),
    "model": ("モデル（選択または入力）", "Model (select or enter)"),
    "format": ("通信形式", "Request format"),
    "variant": ("PLaMoの種類", "PLaMo version"),
    "chat": ("Chat Completions", "Chat Completions"),
    "raw2": ("PLaMo 2 Translate", "PLaMo 2 Translate"),
    "raw3": ("PLaMo 3 Translate", "PLaMo 3 Translate"),
    "prompt": ("翻訳指示（空欄で標準）", "Prompt (blank for default)"),
    "start": ("接続確認時、停止中なら lms でサーバーを起動", "Start the server with lms on probe if stopped"),
    "auth": ("APIキー", "API key"),
    "none": ("認証なし", "No key"),
    "keep": ("既存キーを使用", "Use existing key"),
    "once": ("今回だけ使用", "Use temporarily"),
    "store": ("設定保存時にキーも保存", "Store key when saving settings"),
    "first_store_windows": ("この接続先のキーをWindowsのユーザー環境変数に保存しますか？", "Store this key in your Windows user environment?"),
    "first_store_file": ("この接続先のキーをPyEmueraのユーザー専用ファイルに保存しますか？", "Store this key in PyEmuera’s private user file?"),
    "replace": ("保存先の現在のキーを上書きしますか？", "Replace the key at this destination?"),
    "import": ("JSONを読み込む…", "Import JSON…"),
    "export": ("JSONを書き出す…", "Export JSON…"),
    "probe": ("接続確認・モデル取得", "Test connection / list models"),
    "save": ("設定を保存", "Save settings"),
    "enable": ("翻訳を有効にする", "Enable translation"),
    "disable": ("翻訳を停止", "Stop translation"),
    "close": ("閉じる", "Close"),
    "enabled": ("翻訳を有効にしました。", "Translation enabled."),
    "disabled": ("翻訳を停止しました。", "Translation stopped."),
    "saved": ("設定を保存しました。", "Settings saved."),
    "exported": ("JSONを書き出しました。", "Profile exported."),
    "imported": ("プロファイルを読み込みました。", "Profile loaded."),
    "checking": ("確認中…", "Checking…"),
    "connected": ("接続できました。選択したモデルを一覧で確認しました。", "Connected. The selected model is listed."),
    "languages": ("接続できました。利用可能な翻訳言語を取得しました。", "Connected. Available languages retrieved."),
    "missing": ("接続できました。モデルを一覧から選ぶか、モデルIDを確認してください。", "Connected. Select a listed model or check the model ID."),
    "server_off": ("lms はサーバーの停止を報告しました。", "lms reports that the server is stopped."),
    "server_on": ("lms はサーバーの起動を確認しました。", "lms reports that the server is running."),
    "invalid_profile": ("プロファイルの設定値、接続先URL、モデルIDを確認してください。", "Check the profile settings, endpoint URL and model ID."),
    "connection": ("接続できません。接続先URLとサーバーの起動状態を確認してください。", "Cannot connect. Check the endpoint URL and whether the server is running."),
    "auth_error": ("認証できません。選択した接続先のAPIキーを確認してください。", "Authentication failed. Check the API key for this endpoint."),
    "insecure_auth": ("APIキーの送信には HTTPS またはループバック接続が必要です。", "Use HTTPS or a loopback endpoint to send an API key."),
    "not_found": ("一覧を取得できません。接続先URLを確認するか、モデルIDを直接入力してください。", "Listing unavailable. Check the endpoint URL or enter a model ID directly."),
    "unsupported_model": ("指定のモデルが利用できません。モデルIDと準備状態を確認してください。", "The model is unavailable. Check the model ID and that it is ready."),
    "timeout": ("応答がタイムアウトしました。", "The request timed out."),
    "file_error": ("設定ファイルを読み書きできません。", "Could not read or write the settings file."),
    "truncated": ("翻訳の応答が出力上限に達しました。プロファイルの出力上限を上げるか、翻訳対象を短くしてください。",
                  "The translation hit the output limit. Increase the profile's output limit or translate a shorter selection."),
    "failed": ("翻訳サービスでエラーが発生しました。", "Translation service error."),
    "restore_error": ("保存した設定を読み込めません。設定を確認してください。", "Could not load the saved settings. Check the profile."),
    "lang_unavailable": ("接続できました。対応言語を一覧から選んでください。", "Connected. Choose a supported language from the list."),
}


def label(language, key):
    return STRINGS[key][int(language == "en")]


def error_text(language, code):
    known = {"invalid_profile", "connection", "auth", "insecure_auth", "not_found", "unsupported_model", "timeout", "truncated"}
    if not isinstance(code, str):
        return label(language, "failed")
    text = label(language, "auth_error" if code == "auth" else code if code in known else "failed")
    # Service error codes are stable identifiers. Do not display arbitrary remote messages.
    if code in known or code in {"empty_output", "quota", "rate_limit", "transport", "cancelled"}:
        return f"{text} ({code})"
    return text
