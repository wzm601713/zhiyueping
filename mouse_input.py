import ctypes
from ctypes import wintypes
import struct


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

    def __init__(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.send_input = user32.SendInput
        self.send_input.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        self.send_input.restype = wintypes.UINT

    def inject(self, events):
        inputs = (Input * len(events))(*events)
        return self.send_input(len(inputs), inputs, ctypes.sizeof(Input))

    def send(self, *events):
        if self.inject([Input(0, InputData(mouse=event)) for event in events]) != len(events):
            raise OSError("Windows did not accept the mouse input")

    def move(self, x, y):
        if x or y:
            self.send(MouseInput(dx=x, dy=y, dwFlags=self.MOVE))

    def scroll(self, x, y):
        events = []
        if y:
            events.append(MouseInput(mouseData=y, dwFlags=self.WHEEL))
        if x:
            events.append(MouseInput(mouseData=x, dwFlags=self.HWHEEL))
        if events:
            self.send(*events)

    def click(self, button):
        down, up = {
            "left": (self.LEFT_DOWN, self.LEFT_UP),
            "right": (self.RIGHT_DOWN, self.RIGHT_UP),
        }[button]
        try:
            self.send(MouseInput(dwFlags=down), MouseInput(dwFlags=up))
        except OSError:
            # SendInput can insert only part of a batch.
            self.send(MouseInput(dwFlags=up))
            raise

    def drag(self, pressed):
        self.send(MouseInput(dwFlags=self.LEFT_DOWN if pressed else self.LEFT_UP))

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
