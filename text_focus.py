from ctypes import byref
from ctypes.wintypes import POINT
from threading import Event, Thread
from time import monotonic

from comtypes import COMError, COINIT_MULTITHREADED, CoInitializeEx, CoUninitialize
from comtypes.client import CreateObject, GetModule

from windows_desktop import get_cursor

try:
    from comtypes.gen import UIAutomationClient as uia
except ImportError:
    uia = GetModule("UIAutomationCore.dll")


def editable(element):
    if not element or not element.CurrentIsEnabled:
        return False
    kind = element.CurrentControlType
    if kind not in (uia.UIA_EditControlTypeId, uia.UIA_DocumentControlTypeId):
        return False
    value = element.GetCurrentPattern(uia.UIA_ValuePatternId)
    if value:
        return not value.QueryInterface(uia.IUIAutomationValuePattern).CurrentIsReadOnly
    text = element.GetCurrentPattern(uia.UIA_TextPatternId)
    if text:
        pattern = text.QueryInterface(uia.IUIAutomationTextPattern)
        read_only = pattern.DocumentRange.GetAttributeValue(uia.UIA_IsReadOnlyAttributeId)
        if isinstance(read_only, (bool, int)):
            return not read_only
    return kind == uia.UIA_EditControlTypeId and bool(element.CurrentIsKeyboardFocusable)


def pointer_position():
    point = POINT()
    return (point.x, point.y) if get_cursor(byref(point)) else None


class WindowsTextFocus:
    def __init__(self):
        self.stop = Event()
        self.state = (0, False, False, None, 0)

    def start(self, active):
        Thread(target=self.monitor, args=(active,), name="Windows text focus", daemon=True).start()

    def snapshot(self):
        revision, focused, hovered, position, sampled = self.state
        recent = monotonic() - sampled < 0.7
        return {
            "revision": revision,
            "editable": bool(recent and focused),
            "hover": bool(recent and hovered and pointer_position() == position),
        }

    def monitor(self, active):
        CoInitializeEx(COINIT_MULTITHREADED)
        try:
            automation = CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
            walker = automation.ControlViewWalker
            revision = 0
            focus_id = None
            last_position = None
            next_hover_check = 0
            hovered = False
            while not self.stop.is_set():
                if not active():
                    focus_id = None
                    self.state = (revision, False, False, None, 0)
                    self.stop.wait(0.3)
                    continue
                now = monotonic()
                try:
                    focus = automation.GetFocusedElement()
                    identity = tuple(focus.GetRuntimeId() or ()) if focus else None
                    changed = identity != focus_id
                    if changed:
                        focus_id = identity
                        revision += 1
                    focused = editable(focus)
                    position = pointer_position()
                    if position != last_position or changed or now >= next_hover_check:
                        try:
                            hovered = position is not None and self.hover_editable(automation, walker, position)
                        except (COMError, OSError, TypeError, ValueError):
                            hovered = False
                        last_position = position
                        next_hover_check = now + 0.4
                    self.state = (revision, focused, hovered, position, now)
                except (COMError, OSError, TypeError, ValueError):
                    self.state = (revision, False, False, None, 0)
                self.stop.wait(0.10)
        except (COMError, OSError):
            pass
        finally:
            CoUninitialize()

    @staticmethod
    def hover_editable(automation, walker, position):
        element = automation.ElementFromPoint(POINT(*position))
        for _ in range(3):
            if not element:
                break
            if editable(element):
                return True
            element = walker.GetParentElement(element)
        return False
