"""Global hotkeys: parsing, validation and system-wide listeners.

Windows uses RegisterHotKey (no keyboard hook, nothing to slow down typing, and
the hotkey press isn't passed on to the app you're typing into). Other systems
use pynput's GlobalHotKeys.
"""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

MODIFIERS = ("Ctrl", "Alt", "Shift", "Win")
_MOD_ALIASES = {
    "ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "option": "Alt", "shift": "Shift",
    "win": "Win", "windows": "Win", "cmd": "Win", "super": "Win", "meta": "Win",
}

# canonical key name -> (Windows virtual-key code, pynput key name)
KEYS: dict[str, tuple[int, str]] = {}
for _i in range(1, 25):
    KEYS[f"F{_i}"] = (0x6F + _i, f"<f{_i}>")
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    KEYS[_c] = (ord(_c), _c.lower())
for _d in "0123456789":
    KEYS[_d] = (ord(_d), _d)
    KEYS[f"Num{_d}"] = (0x60 + int(_d), f"<{0x60 + int(_d)}>")
KEYS.update({
    "Pause": (0x13, "<pause>"),
    "ScrollLock": (0x91, "<scroll_lock>"),
    "Insert": (0x2D, "<insert>"),
    "Delete": (0x2E, "<delete>"),
    "Home": (0x24, "<home>"),
    "End": (0x23, "<end>"),
    "PageUp": (0x21, "<page_up>"),
    "PageDown": (0x22, "<page_down>"),
    "Space": (0x20, "<space>"),
    "Up": (0x26, "<up>"),
    "Down": (0x28, "<down>"),
    "Left": (0x25, "<left>"),
    "Right": (0x27, "<right>"),
})
_KEY_LOOKUP = {name.lower(): name for name in KEYS}
_KEY_LOOKUP.update({
    "pgup": "PageUp", "page_up": "PageUp", "pgdn": "PageDown", "page_down": "PageDown",
    "scroll_lock": "ScrollLock", "scrlk": "ScrollLock", "ins": "Insert", "del": "Delete",
    "break": "Pause",
})

# Keys that are fine as hotkeys on their own: they don't type anything.
SOLO_OK = frozenset({f"F{i}" for i in range(1, 25)} | {"Pause", "ScrollLock", "Insert"})

ACTIONS = ("start", "pause", "stop")
ACTION_LABELS = {"start": "Start / resume", "pause": "Pause / resume", "stop": "Stop"}
DEFAULTS = {"start": "F6", "pause": "F7", "stop": "F10"}

# Windows virtual-key code -> key name, for capturing a hotkey from a Tk key event
VK_TO_NAME = {vk: name for name, (vk, _) in KEYS.items()}
VK_TO_NAME[0x03] = "Pause"  # Ctrl+Pause arrives as VK_CANCEL
VK_MODIFIERS = {
    0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift",
    0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
    0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt",
    0x5B: "Win", 0x5C: "Win",
}
# Tk keysym -> key name, used where key codes aren't Windows virtual keys
KEYSYM_TO_NAME = {f"F{i}": f"F{i}" for i in range(1, 25)}
KEYSYM_TO_NAME.update({c.lower(): c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"})
KEYSYM_TO_NAME.update({c: c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})
KEYSYM_TO_NAME.update({
    "Pause": "Pause", "Cancel": "Pause", "Scroll_Lock": "ScrollLock", "Insert": "Insert",
    "Delete": "Delete", "Home": "Home", "End": "End", "Prior": "PageUp", "Next": "PageDown",
    "space": "Space", "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
})
KEYSYM_MODIFIERS = {
    "Shift_L": "Shift", "Shift_R": "Shift", "Control_L": "Ctrl", "Control_R": "Ctrl",
    "Alt_L": "Alt", "Alt_R": "Alt", "Super_L": "Win", "Super_R": "Win", "Win_L": "Win",
    "Win_R": "Win", "Meta_L": "Win", "Meta_R": "Win",
}


@dataclass(frozen=True)
class Hotkey:
    mods: frozenset
    key: str

    def __str__(self) -> str:
        return "+".join([m for m in MODIFIERS if m in self.mods] + [self.key])


def parse_hotkey(text: str) -> Hotkey:
    parts = [p.strip() for p in str(text).split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey.")
    mods: set[str] = set()
    key = None
    for part in parts:
        low = part.lower()
        if low in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[low])
        elif low in _KEY_LOOKUP:
            if key is not None:
                raise ValueError(f"“{text}” has more than one main key.")
            key = _KEY_LOOKUP[low]
        else:
            raise ValueError(f"Unknown key “{part}”.")
    if key is None:
        raise ValueError("A hotkey needs a main key, not only Ctrl / Alt / Shift / Win.")
    return Hotkey(frozenset(mods), key)


def problem_with(hotkey: Hotkey) -> str | None:
    """Why this hotkey is a bad idea, or None if it's fine."""
    if not (hotkey.mods - {"Shift"}) and hotkey.key not in SOLO_OK:
        return (
            f"{hotkey} would block normal typing. Use F1–F24, Pause, Scroll Lock or Insert, "
            "or add Ctrl, Alt or Win."
        )
    return None


def check_bindings(bindings: dict[str, str]) -> dict[str, str]:
    """Problems per action (bad or duplicate hotkeys)."""
    problems: dict[str, str] = {}
    seen: dict[Hotkey, str] = {}
    for action in ACTIONS:
        text = bindings.get(action, "")
        try:
            hk = parse_hotkey(text)
        except ValueError as exc:
            problems[action] = str(exc)
            continue
        issue = problem_with(hk)
        if issue:
            problems[action] = issue
        elif hk in seen:
            problems[action] = f"{hk} is already used for {ACTION_LABELS[seen[hk]].lower()}."
        else:
            seen[hk] = action
    return problems


def to_windows(hotkey: Hotkey) -> tuple[int, int]:
    from . import win32

    bits = {"Alt": win32.MOD_ALT, "Ctrl": win32.MOD_CONTROL, "Shift": win32.MOD_SHIFT, "Win": win32.MOD_WIN}
    mods = 0
    for m in hotkey.mods:
        mods |= bits[m]
    return mods, KEYS[hotkey.key][0]


def to_pynput(hotkey: Hotkey) -> str:
    names = {"Ctrl": "<ctrl>", "Alt": "<alt>", "Shift": "<shift>", "Win": "<cmd>"}
    return "+".join([names[m] for m in MODIFIERS if m in hotkey.mods] + [KEYS[hotkey.key][1]])


class WindowsHotkeyListener:
    def __init__(self, bindings: dict[str, str], callback: Callable[[str], None]) -> None:
        self._bindings = dict(bindings)
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self.failed: list[str] = []

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes

        from . import win32

        msg = wintypes.MSG()
        win32.user32.PeekMessageW(ctypes.byref(msg), None, win32.WM_USER, win32.WM_USER, 0)
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        registered: dict[int, str] = {}
        for ident, (action, text) in enumerate(self._bindings.items(), start=1):
            try:
                mods, vk = to_windows(parse_hotkey(text))
            except ValueError:
                self.failed.append(action)
                continue
            if win32.user32.RegisterHotKey(None, ident, mods | win32.MOD_NOREPEAT, vk):
                registered[ident] = action
            else:
                self.failed.append(action)
        self._ready.set()
        try:
            while True:
                result = win32.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result in (0, -1):
                    break
                if msg.message == win32.WM_HOTKEY and msg.wParam in registered:
                    try:
                        self._callback(registered[msg.wParam])
                    except Exception:
                        log.exception("hotkey callback failed")
        finally:
            for ident in registered:
                win32.user32.UnregisterHotKey(None, ident)

    def stop(self) -> None:
        from . import win32

        if self._thread_id:
            win32.user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(1.0)


class PynputHotkeyListener:
    def __init__(self, bindings: dict[str, str], callback: Callable[[str], None]) -> None:
        self._bindings = dict(bindings)
        self._callback = callback
        self._listener = None
        self.failed: list[str] = []

    def start(self) -> None:
        try:
            from pynput import keyboard
        except ImportError:
            self.failed = list(self._bindings)
            return
        mapping = {}
        for action, text in self._bindings.items():
            try:
                mapping[to_pynput(parse_hotkey(text))] = lambda a=action: self._callback(a)
            except ValueError:
                self.failed.append(action)
        self._listener = keyboard.GlobalHotKeys(mapping)
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()


def create_listener(bindings: dict[str, str], callback: Callable[[str], None]):
    if sys.platform == "win32":
        return WindowsHotkeyListener(bindings, callback)
    return PynputHotkeyListener(bindings, callback)
