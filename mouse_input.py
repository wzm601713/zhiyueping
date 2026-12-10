import ctypes
from ctypes import wintypes
import struct


DESKTOP_KEYS = {
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "Escape": 0x1B, "Space": 0x20,
    "PageUp": 0x21, "PageDown": 0x22, "End": 0x23, "Home": 0x24,
    "ArrowLeft": 0x25, "ArrowUp": 0x26, "ArrowRight": 0x27, "ArrowDown": 0x28,
    "Insert": 0x2D, "Delete": 0x2E, "NumpadEnter": 0x0D,
    "Semicolon": 0xBA, "Equal": 0xBB, "Comma": 0xBC, "Minus": 0xBD,
    "Period": 0xBE, "Slash": 0xBF, "Backquote": 0xC0, "BracketLeft": 0xDB,
    "Backslash": 0xDC, "BracketRight": 0xDD, "Quote": 0xDE,
    **{f"Key{letter}": ord(letter) for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{f"Digit{digit}": 0x30 + digit for digit in range(10)},
    **{f"F{key}": 0x6F + key for key in range(1, 13)},
}
EXTENDED_KEYS = {
    "PageUp", "PageDown", "End", "Home", "ArrowLeft", "ArrowUp", "ArrowRight",
    "ArrowDown", "Insert", "Delete", "NumpadEnter",
}


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class InputData(ctypes.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("data", InputData)]


class WindowsMouse:
    MOVE = 0x0001
    LEFT_DOWN, LEFT_UP = 0x0002, 0x0004
    RIGHT_DOWN, RIGHT_UP = 0x0008, 0x0010
    WHEEL, HWHEEL = 0x0800, 0x1000
    UNICODE, KEY_UP = 0x0004, 0x0002
    BUTTON_FLAGS = {
        "left": (LEFT_DOWN, LEFT_UP), "right": (RIGHT_DOWN, RIGHT_UP), "middle": (0x0020, 0x0040),
    }

    def __init__(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.send_input = user32.SendInput
        self.send_input.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        self.send_input.restype = wintypes.UINT
        self.set_cursor_pos = user32.SetCursorPos
        self.set_cursor_pos.argtypes = (ctypes.c_int, ctypes.c_int)
        self.set_cursor_pos.restype = wintypes.BOOL

    def inject(self, events):
        inputs = (Input * len(events))(*events)
        return self.send_input(len(inputs), inputs, ctypes.sizeof(Input))

    def send(self, *events):
        if self.inject([Input(0, InputData(mouse=event)) for event in events]) != len(events):
            raise OSError("Windows did not accept the mouse input")

    def move(self, x, y):
        if x or y:
            self.send(MouseInput(dx=x, dy=y, dwFlags=self.MOVE))

    def move_absolute(self, x, y, width, height):
        if not self.set_cursor_pos(round(x * (width - 1) / 65535), round(y * (height - 1) / 65535)):
            raise OSError("Windows did not accept the cursor position")

    def button(self, button, pressed):
        down, up = self.BUTTON_FLAGS[button]
        self.send(MouseInput(dwFlags=down if pressed else up))

    def scroll(self, x, y):
        events = []
        if y:
            events.append(MouseInput(mouseData=y, dwFlags=self.WHEEL))
        if x:
            events.append(MouseInput(mouseData=x, dwFlags=self.HWHEEL))
        if events:
            self.send(*events)

    def click(self, button):
        down, up = self.BUTTON_FLAGS[button]
        try:
            self.send(MouseInput(dwFlags=down), MouseInput(dwFlags=up))
        except OSError:
            # SendInput can insert only part of a batch.
            self.send(MouseInput(dwFlags=up))
            raise

    def drag(self, pressed):
        self.button("left", pressed)

    def desktop_key(self, code, modifiers):
        keys = [(key, flags) for mask, key, flags in (
            (1, 0x10, 0), (2, 0x11, 0), (4, 0x12, 0), (8, 0x5B, 0x0001),
        ) if modifiers & mask]
        keys.append((DESKTOP_KEYS[code], 0x0001 if code in EXTENDED_KEYS else 0))
        events = [Input(1, InputData(keyboard=KeyboardInput(wVk=key, dwFlags=flags))) for key, flags in keys]
        releases = [
            Input(1, InputData(keyboard=KeyboardInput(wVk=key, dwFlags=flags | self.KEY_UP)))
            for key, flags in reversed(keys)
        ]
        accepted = self.inject(events + releases)
        if accepted != len(events) + len(releases):
            held = min(accepted, len(events)) - max(0, accepted - len(events))
            if held > 0:
                self.inject(releases[-held:])
            raise OSError("Windows did not accept the keyboard shortcut")

    def type_text(self, text, backspaces=0, key=None):
        # VK_PACKET delivers UTF-16 to the foreground app independently of its keyboard layout.
        units = struct.iter_unpack("<H", text.replace("\n", "\r").encode("utf-16-le"))
        events = []
        def add_key(virtual_key=0, scan=0, flags=0):
            for state in (flags, flags | self.KEY_UP):
                packet = KeyboardInput(wVk=virtual_key, wScan=scan, dwFlags=state)
                events.append(Input(1, InputData(keyboard=packet)))

        for _ in range(backspaces):
            add_key(virtual_key=0x08)  # VK_BACK
        for (code_unit,) in units:
            add_key(scan=code_unit, flags=self.UNICODE)
        if key:
            add_key(virtual_key={"enter": 0x0D, "delete": 0x2E}[key])
        accepted = self.inject(events)
        if accepted == len(events):
            return "sent"
        if accepted % 2:
            self.inject([events[accepted]])
        return "partial" if accepted else "blocked"
