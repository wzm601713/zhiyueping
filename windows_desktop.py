from collections import deque
import ctypes
from ctypes import wintypes as win
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
import winreg


TITLE = "PhonePad"
APP_ID = "PhonePad.LocalMouse"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOW_PROPERTY = f"{APP_ID}.Window"


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, APP_ID)[0])
    except FileNotFoundError:
        return False


def set_startup(enabled):
    if enabled:
        executable = Path(sys.executable)
        argv = [str(executable)]
        if not getattr(sys, "frozen", False):
            windowed = executable.with_name("pythonw.exe")
            if windowed.is_file():
                argv[0] = str(windowed)
            argv.append(str(Path(__file__).with_name("main.py")))
        command = subprocess.list2cmdline([*argv, "--tray"])
        if len(command.encode("utf-16-le")) > 520:
            raise OSError("程序路径太长，请将程序移动到较短的路径后再开启自启。")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, APP_ID)
        except FileNotFoundError:
            pass


def bind(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments
    return function


user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

window_enum = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
subclass_proc = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM, ctypes.c_size_t, ctypes.c_size_t
)
register_message = bind(user32, "RegisterWindowMessageW", win.UINT, win.LPCWSTR)
show_message = register_message(f"{APP_ID}.Show")
taskbar_created = register_message("TaskbarCreated")
post_message = bind(user32, "PostMessageW", win.BOOL, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
set_foreground = bind(user32, "SetForegroundWindow", win.BOOL, win.HWND)
allow_foreground = bind(user32, "AllowSetForegroundWindow", win.BOOL, win.DWORD)
get_window_pid = bind(user32, "GetWindowThreadProcessId", win.DWORD, win.HWND, ctypes.POINTER(win.DWORD))
get_ancestor = bind(user32, "GetAncestor", win.HWND, win.HWND, win.UINT)
enum_windows = bind(user32, "EnumWindows", win.BOOL, window_enum, win.LPARAM)
get_prop = bind(user32, "GetPropW", win.HANDLE, win.HWND, win.LPCWSTR)
set_prop = bind(user32, "SetPropW", win.BOOL, win.HWND, win.LPCWSTR, win.HANDLE)
remove_prop = bind(user32, "RemovePropW", win.HANDLE, win.HWND, win.LPCWSTR)
create_mutex = bind(kernel32, "CreateMutexW", win.HANDLE, ctypes.c_void_p, win.BOOL, win.LPCWSTR)
close_handle = bind(kernel32, "CloseHandle", win.BOOL, win.HANDLE)


def take_instance(show_existing=True):
    ctypes.set_last_error(0)
    mutex = create_mutex(None, False, f"Local\\{APP_ID}")
    error = ctypes.get_last_error()
    if not mutex:
        raise ctypes.WinError(error)
    if error != 183:  # ERROR_ALREADY_EXISTS
        return mutex
    close_handle(mutex)
    if not show_existing:
        return None

    @window_enum
    def reveal(window, _unused):
        if not get_prop(window, WINDOW_PROPERTY):
            return True
        pid = win.DWORD()
        get_window_pid(window, ctypes.byref(pid))
        allow_foreground(pid.value)
        post_message(window, show_message, 0, 0)
        return False

    deadline = monotonic() + 2
    while monotonic() < deadline and enum_windows(reveal, 0):
        sleep(0.05)
    return None


class NotifyIconData(ctypes.Structure):
    _fields_ = [
        ("size", win.DWORD), ("window", win.HWND), ("id", win.UINT),
        ("flags", win.UINT), ("message", win.UINT), ("icon", win.HICON),
        ("tip", win.WCHAR * 128), ("state", win.DWORD), ("state_mask", win.DWORD),
        ("info", win.WCHAR * 256), ("version", win.UINT), ("info_title", win.WCHAR * 64),
        ("info_flags", win.DWORD), ("guid", ctypes.c_ubyte * 16), ("balloon_icon", win.HICON),
    ]


notify = bind(shell32, "Shell_NotifyIconW", win.BOOL, win.DWORD, ctypes.POINTER(NotifyIconData))
subclass = bind(comctl32, "SetWindowSubclass", win.BOOL, win.HWND, subclass_proc, ctypes.c_size_t, ctypes.c_size_t)
remove_subclass = bind(comctl32, "RemoveWindowSubclass", win.BOOL, win.HWND, subclass_proc, ctypes.c_size_t)
forward = bind(comctl32, "DefSubclassProc", ctypes.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
load_image = bind(user32, "LoadImageW", win.HANDLE, win.HINSTANCE, win.LPCWSTR, win.UINT,
                  ctypes.c_int, ctypes.c_int, win.UINT)
load_icon = bind(user32, "LoadIconW", win.HICON, win.HINSTANCE, ctypes.c_void_p)
destroy_icon = bind(user32, "DestroyIcon", win.BOOL, win.HICON)
create_menu = bind(user32, "CreatePopupMenu", win.HMENU)
append_menu = bind(user32, "AppendMenuW", win.BOOL, win.HMENU, win.UINT, ctypes.c_size_t, win.LPCWSTR)
track_menu = bind(user32, "TrackPopupMenu", win.BOOL, win.HMENU, win.UINT, ctypes.c_int,
                  ctypes.c_int, ctypes.c_int, win.HWND, ctypes.POINTER(win.RECT))
destroy_menu = bind(user32, "DestroyMenu", win.BOOL, win.HMENU)
get_cursor = bind(user32, "GetCursorPos", win.BOOL, ctypes.POINTER(win.POINT))


class TrayIcon:
    CALLBACK_MESSAGE = 0x8001
    NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = 0, 1, 2, 3, 4
    OPEN, EXIT, STOP_SHARING, STARTUP, UPDATE = 1, 2, 3, 4, 5

    def __init__(self, root, icon_path, on_show, on_exit, on_stop_sharing, is_sharing,
                 on_startup, on_update):
        self.root = root
        self.on_show = on_show
        self.on_exit = on_exit
        self.on_stop_sharing = on_stop_sharing
        self.is_sharing = is_sharing
        self.on_startup = on_startup
        self.on_update = on_update
        self.update_status = ""
        self.sharing = False
        self.stop_sharing_label = "停止屏幕共享"
        self.available = False
        self.version_four = False
        self.events = deque()
        root.update_idletasks()
        self.window = get_ancestor(root.winfo_id(), 2)  # GA_ROOT
        self.window_proc = subclass_proc(self.on_message)
        if not self.window or not subclass(self.window, self.window_proc, 1, 0):
            raise OSError("无法初始化系统托盘。")
        set_prop(self.window, WINDOW_PROPERTY, 1)
        self.custom_icon = load_image(None, str(icon_path), 1, 0, 0, 0x0050)
        self.data = NotifyIconData()
        self.data.size = ctypes.sizeof(NotifyIconData)
        self.data.window = self.window
        self.data.id = 1
        self.data.flags = 0x0087  # NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
        self.data.message = self.CALLBACK_MESSAGE
        self.data.icon = self.custom_icon or load_icon(None, 32512)
        self.data.tip = TITLE
        self.add()
        self.timer = root.after(50, self.poll)

    def add(self):
        self.available = bool(notify(self.NIM_ADD, ctypes.byref(self.data)))
        if self.available:
            self.data.version = 4
            self.version_four = bool(notify(self.NIM_SETVERSION, ctypes.byref(self.data)))
        return self.available

    def set_sharing(self, enabled, *, stop_label="停止屏幕共享"):
        self.stop_sharing_label = stop_label
        if self.sharing != enabled:
            self.sharing = enabled
            self.data.tip = f"{TITLE} · 屏幕共享已开启" if enabled else TITLE
            if self.available:
                notify(self.NIM_MODIFY, ctypes.byref(self.data))

    def on_message(self, window, message, wparam, lparam, _id, _data):
        if message == self.CALLBACK_MESSAGE:
            event = lparam & 0xffff
            if event in (0x007b, 0x0205):  # WM_CONTEXTMENU or WM_RBUTTONUP
                position = None
                if self.version_four:
                    position = (ctypes.c_short(wparam & 0xffff).value,
                                ctypes.c_short((wparam >> 16) & 0xffff).value)
                self.events.append((self.show_menu, (position,)))
            elif event in (0x0202, 0x0203, 0x0400, 0x0401):
                # Mouse selection, NIN_SELECT, or keyboard activation.
                self.events.append((self.on_show, ()))
            return 0
        if message == show_message:
            self.events.append((self.on_show, ()))
            return 0
        if message == taskbar_created and not self.add():
            self.events.append((self.on_show, ()))
        if message == 0x0016 and wparam:  # WM_ENDSESSION
            self.events.append((self.on_exit, ()))
            return 0
        return forward(window, message, wparam, lparam)

    def poll(self):
        # Tk dispatches native messages while Tcl is active. Run UI callbacks
        # from a Tk timer so the window procedure never reenters Tcl.
        self.timer = self.root.after(50, self.poll)
        while self.events:
            callback, args = self.events.popleft()
            callback(*args)

    def show_menu(self, position=None):
        if position is None or position == (-1, -1):
            point = win.POINT()
            if not get_cursor(ctypes.byref(point)):
                return
            position = (point.x, point.y)
        menu = create_menu()
        if not menu:
            return
        try:
            append_menu(menu, 0, self.OPEN, "打开 PhonePad")
            if self.is_sharing():
                append_menu(menu, 0, self.STOP_SHARING, self.stop_sharing_label)
            append_menu(menu, 0x0800, 0, None)
            try:
                flags = 0x0008 if startup_enabled() else 0  # MF_CHECKED
            except OSError:
                flags = 0x0001  # MF_GRAYED
            append_menu(menu, flags, self.STARTUP, "开机自启")
            append_menu(menu, 0x0001 if self.update_status else 0,
                        self.UPDATE, self.update_status or "检查更新")
            append_menu(menu, 0x0800, 0, None)  # MF_SEPARATOR
            append_menu(menu, 0, self.EXIT, "退出程序")
            set_foreground(self.window)
            # TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            selected = track_menu(menu, 0x0182, *position, 0, self.window, None)
            post_message(self.window, 0, 0, 0)
        finally:
            destroy_menu(menu)
        if selected == self.OPEN:
            self.on_show()
        elif selected == self.EXIT:
            self.on_exit()
        elif selected == self.STOP_SHARING:
            self.on_stop_sharing()
        elif selected == self.STARTUP:
            self.on_startup()
        elif selected == self.UPDATE:
            self.on_update()
        else:
            notify(self.NIM_SETFOCUS, ctypes.byref(self.data))

    def close(self):
        self.root.after_cancel(self.timer)
        self.events.clear()
        if self.available:
            notify(self.NIM_DELETE, ctypes.byref(self.data))
            self.available = False
        remove_prop(self.window, WINDOW_PROPERTY)
        remove_subclass(self.window, self.window_proc, 1)
        if self.custom_icon:
            destroy_icon(self.custom_icon)
