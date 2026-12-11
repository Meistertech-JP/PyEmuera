"""Translate portable Tk keyboard events into Emuera's virtual keys."""

_KEYS = {
    "BackSpace": 0x08, "Tab": 0x09, "ISO_Left_Tab": 0x09,
    "Clear": 0x0C, "Return": 0x0D, "Pause": 0x13, "Caps_Lock": 0x14,
    "Escape": 0x1B, "space": 0x20, "Prior": 0x21, "Next": 0x22,
    "End": 0x23, "Home": 0x24, "Left": 0x25, "Up": 0x26,
    "Right": 0x27, "Down": 0x28, "Print": 0x2C, "Insert": 0x2D, "Delete": 0x2E,
    "Super_L": 0x5B, "Super_R": 0x5C, "Menu": 0x5D,
    "Num_Lock": 0x90, "Scroll_Lock": 0x91,
    "Shift_L": 0xA0, "Shift_R": 0xA1, "Control_L": 0xA2, "Control_R": 0xA3,
    "Alt_L": 0xA4, "Alt_R": 0xA5, "Meta_L": 0xA4, "Meta_R": 0xA5,
    "KP_Enter": 0x0D, "KP_Multiply": 0x6A, "KP_Add": 0x6B,
    "KP_Separator": 0x6C, "KP_Subtract": 0x6D, "KP_Decimal": 0x6E, "KP_Divide": 0x6F,
    "KP_Insert": 0x2D, "KP_End": 0x23, "KP_Down": 0x28, "KP_Next": 0x22,
    "KP_Left": 0x25, "KP_Begin": 0x0C, "KP_Right": 0x27, "KP_Home": 0x24,
    "KP_Up": 0x26, "KP_Prior": 0x21, "KP_Delete": 0x2E,
    "semicolon": 0xBA, "colon": 0xBA, "equal": 0xBB, "plus": 0xBB,
    "comma": 0xBC, "less": 0xBC, "minus": 0xBD, "underscore": 0xBD,
    "period": 0xBE, "greater": 0xBE, "slash": 0xBF, "question": 0xBF,
    "grave": 0xC0, "asciitilde": 0xC0, "bracketleft": 0xDB, "braceleft": 0xDB,
    "backslash": 0xDC, "bar": 0xDC, "bracketright": 0xDD, "braceright": 0xDD,
    "apostrophe": 0xDE, "quotedbl": 0xDE,
}
_KEYS.update((f"F{n}", 0x6F + n) for n in range(1, 25))
_KEYS.update((f"KP_{n}", 0x60 + n) for n in range(10))
_KEYS.update((symbol, ord(digit)) for symbol, digit in zip(
    ("parenright", "exclam", "at", "numbersign", "dollar", "percent", "asciicircum",
     "ampersand", "asterisk", "parenleft"), "0123456789"))
_MODIFIERS = {0x10: (0xA0, 0xA1), 0x11: (0xA2, 0xA3), 0x12: (0xA4, 0xA5)}
_LOCK_KEYS = {0x14, 0x90, 0x91}


class VirtualKeys:
    def __init__(self):
        self.pressed = {}
        self.locks = set()

    def event(self, event, down):
        # Track the physical key across modifier changes during the same press.
        if event.keycode in self.pressed:
            code = self.pressed[event.keycode] if down else self.pressed.pop(event.keycode)
        else:
            symbol = event.keysym
            code = (ord(symbol.upper()) if len(symbol) == 1 and symbol.isascii() and symbol.isalnum()
                    else _KEYS.get(symbol))
            if code is not None and down:
                self.pressed[event.keycode] = code
                if code in _LOCK_KEYS:
                    self.locks.symmetric_difference_update((code,))
        if code is not None:
            # WinForms KeyCode uses the common VK for sided modifiers; explicit
            # GetKeyState queries still distinguish the physical sides.
            return next((common for common, sides in _MODIFIERS.items() if code in sides), code)
        return None

    def state(self, code):
        down = any(pressed in _MODIFIERS.get(code, (code,)) for pressed in self.pressed.values())
        return (-32768 if down else 0) + (code in self.locks)

    def snapshot(self):
        keys = bytearray(256)
        for code in self.locks:
            keys[code] |= 1
        for code in self.pressed.values():
            keys[code] |= 0x80
        for common, (left, right) in _MODIFIERS.items():
            keys[common] = (keys[left] | keys[right]) & 0x80
        return keys.hex()
