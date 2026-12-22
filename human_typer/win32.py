"""Windows API bindings: keyboard input, windows and global hotkeys (ctypes only)."""

from __future__ import annotations

import ctypes
import functools
import os
from ctypes import wintypes
from typing import NamedTuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
EXTRA_INFO = 0x48545950  # "HTYP": marks keystrokes sent by this app

VK_BACK, VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU = 0x08, 0x09, 0x0D, 0x10, 0x11, 0x12
VK_CAPITAL, VK_ESCAPE, VK_LWIN, VK_RWIN = 0x14, 0x1B, 0x5B, 0x5C
MAPVK_VK_TO_VSC = 0
GA_ROOTOWNER = 3

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT, WM_USER = 0x0312, 0x0012, 0x0400


class MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    )


class KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    )


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = (("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD))


class _INPUTUNION(ctypes.Union):
    _fields_ = (("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT))


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = (("type", wintypes.DWORD), ("u", _INPUTUNION))


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.VkKeyScanExW.argtypes = (wintypes.WCHAR, wintypes.HKL)
user32.VkKeyScanExW.restype = ctypes.c_short
user32.MapVirtualKeyExW.argtypes = (wintypes.UINT, wintypes.UINT, wintypes.HKL)
user32.MapVirtualKeyExW.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.ToUnicodeEx.argtypes = (
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
    wintypes.LPWSTR, ctypes.c_int, wintypes.UINT, wintypes.HKL,
)
user32.ToUnicodeEx.restype = ctypes.c_int
user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
user32.GetKeyboardLayout.restype = wintypes.HKL
user32.GetForegroundWindow.argtypes = ()
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyState.argtypes = (ctypes.c_int,)
user32.GetKeyState.restype = ctypes.c_short
user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = (
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
)
user32.PeekMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostThreadMessageW.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.argtypes = ()
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


LONG_PTR = ctypes.c_ssize_t
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_MINIMIZEBOX, WS_SYSMENU = 0x00020000, 0x00080000
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
SW_MINIMIZE, SW_SHOWNOACTIVATE, SW_RESTORE = 6, 4, 9
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = LONG_PTR
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, LONG_PTR)
user32.SetWindowLongPtrW.restype = LONG_PTR
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.ShowWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int


class InputBlocked(RuntimeError):
    """Windows refused to inject the keystrokes."""


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(vk, scan, flags, 0, EXTRA_INFO)
    return inp


def unicode_event(code_unit: int, up: bool) -> INPUT:
    return _key(0, code_unit, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0))


def vk_event(vk: int, scan: int, up: bool, extended: bool = False) -> INPUT:
    return _key(vk, scan, (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0))


def send(events: list[INPUT]) -> None:
    array = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(INPUT))
    if sent != len(events):
        err = ctypes.get_last_error()
        raise InputBlocked(
            f"Windows refused the keystrokes (error {err}). The screen may be locked, "
            "or the target app is running as administrator."
        )


def utf16_units(text: str) -> list[int]:
    data = text.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]


def scan_code(vk: int) -> int:
    return user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)


def foreground_window() -> int | None:
    return user32.GetForegroundWindow() or None


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_own_window(hwnd: int | None) -> bool:
    return bool(hwnd) and window_pid(hwnd) == os.getpid()


def root_owner(hwnd: int | None) -> int | None:
    if not hwnd:
        return None
    return user32.GetAncestor(hwnd, GA_ROOTOWNER) or hwnd


def window_title(hwnd: int | None) -> str:
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def foreground_layout() -> int:
    hwnd = user32.GetForegroundWindow()
    thread = user32.GetWindowThreadProcessId(hwnd, None) if hwnd else 0
    return user32.GetKeyboardLayout(thread) or 0


def thread_layout(thread: int) -> int:
    """The keyboard layout a window's thread uses (each app can have its own)."""
    return user32.GetKeyboardLayout(thread) or 0


def caps_lock_on() -> bool:
    return bool(user32.GetKeyState(VK_CAPITAL) & 1)


def modifiers_down() -> bool:
    return any(
        user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)
    )


# ----- which keys a person presses for a character ----------------------------------------
#
# On a Spanish or Portuguese keyboard ñ and ç have their own key, á is typed as the ´ dead key
# and then a, and @ or € need AltGr. key_strokes() finds those keys on the target's layout.
# Windows' own composition table comes from the layout's DLL (KbdLayerDescriptor); ToUnicodeEx
# is only ever called with flag 4, which leaves the keyboard state alone, so a dead key the
# user has pressed is never disturbed.

SHIFT, CTRL, ALT = 1, 2, 4  # VkKeyScan's modifier bits; AltGr is CTRL | ALT
ALTGR = CTRL | ALT


class Stroke(NamedTuple):
    """One key press: the key, the modifiers held around it, and what it makes: the
    character, or for a dead key the accent it leaves pending for the next key."""

    vk: int
    scan: int
    mods: int
    char: str
    dead: bool = False


class ModifierKey(NamedTuple):
    bit: int
    vk: int          # what window messages carry (VK_SHIFT, VK_CONTROL, VK_MENU)
    input_vk: int    # what SendInput presses (AltGr is the right Alt key)
    scan: int
    extended: bool


MODIFIER_KEYS = (
    ModifierKey(SHIFT, VK_SHIFT, VK_SHIFT, 0x2A, False),
    ModifierKey(CTRL, VK_CONTROL, VK_CONTROL, 0x1D, False),   # AltGr's Ctrl is the left one
    ModifierKey(ALT, VK_MENU, 0xA5, 0x38, True),              # 0xA5 = VK_RMENU, AltGr
)


def modifier_keys(mods: int) -> tuple[ModifierKey, ...]:
    """The modifier keys to hold for `mods`, in the order they go down."""
    return tuple(m for m in MODIFIER_KEYS if mods & m.bit)


def _translate(vk: int, scan: int, mods: int, hkl: int) -> tuple[int, str]:
    """What the key makes with these modifiers: (1, char) for a character, (-1, accent)
    for a dead key, (0 or more, ...) otherwise."""
    state = (ctypes.c_ubyte * 256)()
    for m in modifier_keys(mods):
        state[m.vk] = 0x80
    buf = ctypes.create_unicode_buffer(8)
    # flag 4: leave the keyboard state alone (no dead key consumed or left pending)
    produced = user32.ToUnicodeEx(vk, scan, state, buf, len(buf), 4, hkl)
    return produced, buf[0] if produced < 0 else buf.value[:max(produced, 0)]


@functools.lru_cache(maxsize=4096)
def _direct_key(ch: str, hkl: int) -> Stroke | None:
    """The one key (maybe with Shift and/or AltGr) that types `ch`, if there is one."""
    if len(ch) != 1 or ord(ch) > 0xFFFF:
        return None  # emoji and other characters beyond one UTF-16 unit have no key
    res = user32.VkKeyScanExW(ch, hkl)
    if res == -1:
        return None
    vk = res & 0xFF
    mods = (res >> 8) & 0xFF
    if vk in (0xFF, VK_BACK, VK_TAB, VK_RETURN, VK_ESCAPE) or mods not in (0, SHIFT, ALTGR, SHIFT | ALTGR):
        return None  # Ctrl-only or Alt-only combinations are shortcuts, not characters
    scan = user32.MapVirtualKeyExW(vk, MAPVK_VK_TO_VSC, hkl)
    if _translate(vk, scan, mods, hkl) != (1, ch):
        return None  # a dead key, or the layout makes something else
    return Stroke(vk, scan, mods, ch)


class DEADKEY(ctypes.Structure):
    _fields_ = (("dwBoth", wintypes.DWORD), ("wchComposed", ctypes.c_ushort), ("uFlags", ctypes.c_ushort))


def _layout_file(hkl: int) -> str | None:
    """Path of the keyboard layout's DLL (KBDSP.DLL for Spanish...)."""
    import winreg

    device = (hkl >> 16) & 0xFFFF
    base = r"SYSTEM\CurrentControlSet\Control\Keyboard Layouts"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            klid = f"{device:08X}"
            if device & 0xF000 == 0xF000:  # a layout variant: look its "Layout Id" up
                klid, i = None, 0
                while klid is None:
                    name = winreg.EnumKey(root, i)
                    i += 1
                    with winreg.OpenKey(root, name) as key:
                        try:
                            if int(winreg.QueryValueEx(key, "Layout Id")[0], 16) == device & 0x0FFF:
                                klid = name
                        except (OSError, ValueError):
                            pass
            with winreg.OpenKey(root, klid) as key:
                file = winreg.QueryValueEx(key, "Layout File")[0]
    except OSError:
        return None
    path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", file)
    return path if os.path.isfile(path) else None


@functools.lru_cache(maxsize=16)
def _compositions(hkl: int) -> dict[str, tuple[str, str]]:
    """composed character -> (accent, base) from the layout's dead-key table: "á" -> ("´", "a")."""
    path = _layout_file(hkl)
    if not path or ctypes.sizeof(ctypes.c_void_p) != 8:
        return {}
    try:
        descriptor = ctypes.WinDLL(path).KbdLayerDescriptor
    except (OSError, AttributeError):
        return {}
    descriptor.argtypes = ()
    descriptor.restype = ctypes.c_void_p
    tables = descriptor()
    if not tables:
        return {}
    entry = ctypes.c_void_p.from_address(tables + 16).value  # KBDTABLES.pDeadKey
    found: dict[str, tuple[str, str]] = {}
    while entry:
        dead = DEADKEY.from_address(entry)
        if not dead.dwBoth:
            break
        if not dead.uFlags & 1:  # DKF_DEAD: the result is itself a dead key, never typed
            found.setdefault(chr(dead.wchComposed), (chr(dead.dwBoth >> 16), chr(dead.dwBoth & 0xFFFF)))
        entry += ctypes.sizeof(DEADKEY)
    return found


@functools.lru_cache(maxsize=16)
def _dead_keys(hkl: int) -> dict[str, Stroke]:
    """accent -> the dead key that leaves it pending (the one with fewest modifiers)."""
    found: dict[str, Stroke] = {}
    for mods in (0, SHIFT, ALTGR, SHIFT | ALTGR):
        for vk in range(1, 255):
            scan = user32.MapVirtualKeyExW(vk, MAPVK_VK_TO_VSC, hkl)
            if not scan:
                continue
            produced, accent = _translate(vk, scan, mods, hkl)
            if produced < 0 and accent not in found:
                found[accent] = Stroke(vk, scan, mods, accent, dead=True)
    return found


def key_strokes(ch: str, hkl: int) -> tuple[Stroke, ...] | None:
    """The keys a person presses on this layout to type `ch`: one key, maybe with Shift or
    AltGr, or a dead key and then a key (á = ´ then a; ~ alone = ~ then Space).
    None if no key of the layout makes it (emoji, a letter of another alphabet...)."""
    direct = _direct_key(ch, hkl)
    if direct:
        return (direct,)
    pair = _compositions(hkl).get(ch)
    if pair:
        accent, base = pair
        dead = _dead_keys(hkl).get(accent)
        base_key = _direct_key(base, hkl)
        if dead and base_key:
            return dead, base_key._replace(char=ch)
    return None


# ----- borderless window helpers --------------------------------------------------------

def make_app_window(hwnd: int) -> None:
    """Give a borderless (override-redirect) window a taskbar button and minimize support."""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | WS_MINIMIZEBOX | WS_SYSMENU)


def square_dwm_corners(hwnd: int) -> None:
    """Ask Windows 11 not to round (and outline) the window: it draws its own corners.
    Silently does nothing on older systems."""
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        preference = ctypes.c_int(1)  # DWMWCP_DONOTROUND
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(preference), ctypes.sizeof(preference))
    except OSError:
        pass


def minimize(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_MINIMIZE)


def restore(hwnd: int, activate: bool = True) -> None:
    user32.ShowWindow(hwnd, SW_RESTORE if activate else SW_SHOWNOACTIVATE)


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, width, height) of all monitors together."""
    m = user32.GetSystemMetrics
    return m(SM_XVIRTUALSCREEN), m(SM_YVIRTUALSCREEN), m(SM_CXVIRTUALSCREEN), m(SM_CYVIRTUALSCREEN)


# ----- typing into a window that is not in front ----------------------------------------
#
# Windows sends real keystrokes only to the active window. To keep typing into a field after
# the user has switched to another app, the characters go to that field's window as messages.
# Chromium apps (Chrome, Edge, Electron...) ignore keys while they believe they are inactive,
# so they are first made the active window of their *own* thread: the foreground window, the
# one the user is working in, does not change.

WM_ACTIVATE, WM_SETFOCUS, WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0006, 0x0007, 0x0100, 0x0101, 0x0102
WM_DEADCHAR = 0x0103
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5
SMTO_ABORTIFHUNG = 0x0002
ERROR_ACCESS_DENIED, ERROR_TIMEOUT = 5, 1460


class GUITHREADINFO(ctypes.Structure):
    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    )


user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
    ctypes.POINTER(ULONG_PTR),
)
user32.SendMessageTimeoutW.restype = LONG_PTR
user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.AttachThreadInput.restype = wintypes.BOOL
user32.SetActiveWindow.argtypes = (wintypes.HWND,)
user32.SetActiveWindow.restype = wintypes.HWND
user32.SetFocus.argtypes = (wintypes.HWND,)
user32.SetFocus.restype = wintypes.HWND
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL
user32.IsChild.argtypes = (wintypes.HWND, wintypes.HWND)
user32.IsChild.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClassNameW.restype = ctypes.c_int
user32.GetKeyboardState.argtypes = (ctypes.POINTER(ctypes.c_ubyte),)
user32.GetKeyboardState.restype = wintypes.BOOL
user32.SetKeyboardState.argtypes = (ctypes.POINTER(ctypes.c_ubyte),)
user32.SetKeyboardState.restype = wintypes.BOOL


class MessageBlocked(RuntimeError):
    """Windows refused to deliver the message (the target runs as administrator)."""


def window_thread(hwnd: int | None) -> int:
    return user32.GetWindowThreadProcessId(hwnd, None) if hwnd else 0


def is_window(hwnd: int | None) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def is_child(parent: int, hwnd: int) -> bool:
    return bool(user32.IsChild(parent, hwnd))


def class_name(hwnd: int | None) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def thread_focus(thread: int) -> tuple[int | None, int | None]:
    """(active window, focused window) of a GUI thread; (None, None) if it has none."""
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if not thread or not user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
        return None, None
    return info.hwndActive or None, info.hwndFocus or None


def send_message(hwnd: int, msg: int, wparam: int, lparam: int, timeout_ms: int = 2000) -> None:
    """SendMessage that can't hang us: synchronous, so keys arrive in order."""
    result = ULONG_PTR()
    if user32.SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(result)):
        return
    err = ctypes.get_last_error()
    if err == ERROR_ACCESS_DENIED:
        raise MessageBlocked(err)
    # ERROR_TIMEOUT / a hung app: the message stays queued and is handled once the app catches up


def key_lparam(vk: int, up: bool, scan: int | None = None, extended: bool = False, alt: bool = False) -> int:
    """The lParam Windows gives a key message: repeat count 1, the key's scan code (browsers
    turn it into KeyboardEvent.code: "KeyA", "ShiftLeft"...), the extended-key flag (right
    Alt is "AltRight") and whether Alt (here: AltGr) is down."""
    lparam = 1 | ((scan_code(vk) if scan is None else scan) << 16)
    if extended:
        lparam |= 1 << 24
    if alt:
        lparam |= 1 << 29
    return lparam | (0xC0000000 if up else 0)


def activate_in_thread(hwnd: int, focus: int | None = None) -> bool:
    """Make `hwnd` the active window (and `focus` the focused one) of its own thread only.

    The user's foreground window is untouched: the target's thread just stops believing it
    is in the background. Refuses when the target's thread owns the foreground window
    (the user is in another window of that same app), since that would switch windows.
    """
    me = kernel32.GetCurrentThreadId()
    thread = window_thread(hwnd)
    if not thread or thread == me or window_thread(foreground_window()) == thread:
        return False
    if not user32.AttachThreadInput(me, thread, True):
        return False
    try:
        user32.SetActiveWindow(hwnd)
        user32.SetFocus(focus or hwnd)
    finally:
        user32.AttachThreadInput(me, thread, False)
    return True


class held_in:
    """Context manager for one key press in the background: the target thread sees exactly
    the modifiers `mods` (SHIFT, CTRL, ALTGR bits) as held, and Caps Lock off, so the key
    reads the same in key down, key up and the character (Shift+Enter, Ctrl+Enter, capitals,
    AltGr characters). Whatever the thread believed before comes back afterwards."""

    KEYS = {SHIFT: (VK_SHIFT, VK_LSHIFT), CTRL: (VK_CONTROL, VK_LCONTROL), ALT: (VK_MENU, VK_RMENU)}
    CLEARED = (VK_SHIFT, VK_LSHIFT, VK_RSHIFT, VK_CONTROL, VK_LCONTROL, VK_RCONTROL,
               VK_MENU, VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN, VK_CAPITAL)

    def __init__(self, thread: int, mods: int = 0) -> None:
        self.thread = thread
        self.mods = mods
        self.me = kernel32.GetCurrentThreadId()
        self.attached = False
        self.saved = (ctypes.c_ubyte * 256)()

    def __enter__(self) -> "held_in":
        if self.thread and self.thread != self.me:
            self.attached = bool(user32.AttachThreadInput(self.me, self.thread, True))
        if self.attached:
            user32.GetKeyboardState(self.saved)
            self.hold(self.mods)
        return self

    def hold(self, mods: int) -> None:
        """Change which modifiers the thread sees as held (0: none)."""
        if not self.attached:
            return
        state = (ctypes.c_ubyte * 256)(*self.saved)
        for vk in self.CLEARED:
            state[vk] = 0
        for bit, vks in self.KEYS.items():
            if mods & bit:
                for vk in vks:
                    state[vk] = 0x80
        user32.SetKeyboardState(state)

    def __exit__(self, *exc) -> None:
        if self.attached:
            user32.SetKeyboardState(self.saved)
            user32.AttachThreadInput(self.me, self.thread, False)


# ----- would Chromium consider the window hidden? ---------------------------------------
#
# Chrome/Edge/Electron treat a window that other windows cover completely as hidden, and a
# hidden page ignores typing. This mirrors Chromium's own test
# (NativeWindowOcclusionTrackerWin::IsWindowVisibleAndFullyOpaque) so we can wait instead
# of sending keys into the void.

gdi32 = ctypes.WinDLL("gdi32")
gdi32.CreateRectRgn.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
gdi32.CreateRectRgn.restype = wintypes.HANDLE
gdi32.CombineRgn.argtypes = (wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int)
gdi32.CombineRgn.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
gdi32.DeleteObject.restype = wintypes.BOOL
RGN_AND, RGN_OR, RGN_DIFF = 1, 2, 4
NULLREGION, COMPLEXREGION = 1, 3
WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_POPUP = 0x20, 0x80000, 0x80000000
LWA_COLORKEY, LWA_ALPHA = 0x1, 0x2
DWMWA_CLOAKED = 14
SW_SHOWMAXIMIZED = 3
MONITOR_DEFAULTTONEAREST = 2


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = (
        ("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    )


class MONITORINFO(ctypes.Structure):
    _fields_ = (("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD))


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.EnumWindows.argtypes = (_WNDENUMPROC, wintypes.LPARAM)
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumDisplayMonitors.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT), _MONITORENUMPROC, wintypes.LPARAM)
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowRgn.argtypes = (wintypes.HWND, wintypes.HANDLE)
user32.GetWindowRgn.restype = ctypes.c_int
user32.GetLayeredWindowAttributes.argtypes = (
    wintypes.HWND, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wintypes.DWORD))
user32.GetLayeredWindowAttributes.restype = wintypes.BOOL
user32.GetWindowPlacement.argtypes = (wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT))
user32.GetWindowPlacement.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MONITORINFO))
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.OpenInputDesktop.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
user32.OpenInputDesktop.restype = wintypes.HANDLE
user32.GetUserObjectInformationW.argtypes = (
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
user32.GetUserObjectInformationW.restype = wintypes.BOOL
user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
user32.CloseDesktop.restype = wintypes.BOOL
try:
    _dwmapi = ctypes.WinDLL("dwmapi")
    _dwmapi.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
except OSError:
    _dwmapi = None


def _cloaked(hwnd: int) -> bool:
    if _dwmapi is None:
        return False
    value = wintypes.DWORD()
    return _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)) == 0 \
        and value.value != 0


def _opaque_rect(hwnd: int) -> wintypes.RECT | None:
    """The window's rectangle if it is visible and fully opaque (so it hides what is below)."""
    if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    if ex & WS_EX_TRANSPARENT:
        return None
    taskbar = class_name(hwnd) == "Shell_TrayWnd"
    if ex & WS_EX_TOOLWINDOW and not taskbar:
        return None
    if ex & WS_EX_LAYERED:
        alpha, flags = ctypes.c_ubyte(), wintypes.DWORD()
        if not user32.GetLayeredWindowAttributes(hwnd, None, ctypes.byref(alpha), ctypes.byref(flags)):
            return None
        if (flags.value & LWA_ALPHA and alpha.value < 255) or flags.value & LWA_COLORKEY:
            return None
    region = gdi32.CreateRectRgn(0, 0, 0, 0)
    try:
        if user32.GetWindowRgn(hwnd, region) == COMPLEXREGION:
            return None
    finally:
        gdi32.DeleteObject(region)
    if _cloaked(hwnd):
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)) or rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    if user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & 0xFFFFFFFF & WS_POPUP and not taskbar:
        return None
    placement = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
    if not user32.GetWindowPlacement(hwnd, ctypes.byref(placement)):
        return None
    if placement.showCmd == SW_SHOWMAXIMIZED:  # a maximized window's border hangs off the screen
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            work = info.rcWork
            rect = wintypes.RECT(max(rect.left, work.left), max(rect.top, work.top),
                                 min(rect.right, work.right), min(rect.bottom, work.bottom))
    return rect


def is_covered(hwnd: int) -> bool:
    """True if other windows hide `hwnd` completely (or it is off-screen or cloaked)."""
    if _cloaked(hwnd):
        return True
    rect = _opaque_rect(hwnd)
    if rect is None:
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
    regions = []

    def rgn(r: wintypes.RECT):
        handle = gdi32.CreateRectRgn(r.left, r.top, r.right, r.bottom)
        regions.append(handle)
        return handle

    try:
        visible = rgn(rect)
        screens = gdi32.CreateRectRgn(0, 0, 0, 0)
        regions.append(screens)

        def add_monitor(_monitor, _hdc, r, _data):
            gdi32.CombineRgn(screens, screens, rgn(r.contents), RGN_OR)
            return True

        user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(add_monitor), 0)
        if gdi32.CombineRgn(visible, visible, screens, RGN_AND) == NULLREGION:
            return True  # off every screen
        above: list[int] = []

        def collect(h, _data):
            if h == hwnd:
                return False  # the rest is below the target
            above.append(h)
            return True

        user32.EnumWindows(_WNDENUMPROC(collect), 0)
        for h in above:
            r = _opaque_rect(h)
            if r is not None and gdi32.CombineRgn(visible, visible, rgn(r), RGN_DIFF) == NULLREGION:
                return True
        return False
    finally:
        for handle in regions:
            gdi32.DeleteObject(handle)


def screen_locked() -> bool:
    """True while the lock screen (or another secure desktop) has the keyboard."""
    desk = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not desk:
        return True
    try:
        name = ctypes.create_unicode_buffer(64)
        if not user32.GetUserObjectInformationW(desk, 2, name, ctypes.sizeof(name), None):  # UOI_NAME
            return False
        return name.value.lower() != "default"
    finally:
        user32.CloseDesktop(desk)
