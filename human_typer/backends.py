"""Where the keystrokes go: the OS keyboard, or a recorder for tests."""

from __future__ import annotations

import sys
import time


class InputError(RuntimeError):
    """The keystroke could not be delivered."""


class KeyboardBackend:
    """Interface. `key` names: enter, shift+enter, tab, backspace."""

    name = "base"
    supports_focus = False  # can tell which window has the keyboard focus

    def set_input_method(self, method: str) -> None:
        pass

    def type_text(self, text: str, hold: float) -> None:
        raise NotImplementedError

    def press_key(self, key: str, hold: float) -> None:
        raise NotImplementedError

    def release_all(self) -> None:
        pass

    def foreground_window(self) -> int | None:
        return None

    def is_own_window(self, hwnd: int | None) -> bool:
        return False

    def same_window(self, a: int | None, b: int | None) -> bool:
        return a == b

    def window_title(self, hwnd: int | None) -> str:
        return ""

    def modifiers_down(self) -> bool:
        return False

    # background typing (keep typing in the chosen field while the user works elsewhere)
    supports_background = False

    def window_exists(self, hwnd: int | None) -> bool:
        return True

    def screen_locked(self) -> bool:
        return False

    def title_key(self, hwnd: int | None) -> str:
        """What the window shows, ignoring counters and marks: "(3) Inbox" == "Inbox", "*notes" == "notes".
        A browser's title is its current tab's, so a different key means another tab or page."""
        return "".join(ch for ch in self.window_title(hwnd).casefold() if ch.isalpha())

    def background_target(self, hwnd: int) -> BackgroundTarget | None:
        return None


class BackgroundTarget:
    """The field typing started in, reachable while its window is not in front.

    kind: "browser" (Chromium: Chrome, Edge, Electron apps...), "textbox" (standard Windows
    text controls) or None (this app only takes typing while it's in front).
    """

    kind: str | None = None

    def remember_focus(self) -> None:
        """Called while the target is in front: note which control has the keyboard focus."""

    def problem(self, foreground: int | None, locked: bool = False) -> str | None:
        """Why typing can't go there right now: "unsupported", "minimized", "same_app",
        "covered", "locked" or None."""
        return "unsupported"

    def ready(self) -> bool:
        """True if keys sent now will land (browsers must believe they are active)."""
        return True

    def activate(self) -> bool:
        return True

    def type_text(self, text: str) -> None:
        raise NotImplementedError

    def press_key(self, key: str) -> None:
        raise NotImplementedError


class BackgroundBlocked(InputError):
    """The app refuses typing from outside (for example it runs as administrator)."""


class WindowsBackgroundTarget(BackgroundTarget):
    _KEYS = {"enter": (0x0D, "\r"), "shift+enter": (0x0D, "\r"), "tab": (0x09, "\t"), "backspace": (0x08, "\b")}

    def __init__(self, w, top: int) -> None:
        self.w = w
        self.top = top
        self.thread = w.window_thread(top)
        self.control: int | None = None
        self.kind = None
        self.remember_focus()

    @staticmethod
    def classify(class_name: str) -> str | None:
        if class_name.startswith(("Chrome_WidgetWin_", "Chrome_RenderWidgetHostHWND")):
            return "browser"
        lowered = class_name.lower()
        if "edit" in lowered or class_name in ("Scintilla", "TMemo"):
            return "textbox"  # Edit, RichEdit, WinForms/Delphi text boxes, Notepad++, ...
        return None

    def remember_focus(self) -> None:
        _active, focus = self.w.thread_focus(self.thread)
        if focus and (focus == self.top or self.w.is_child(self.top, focus)):
            self.control = focus
        self.kind = self.classify(self.w.class_name(self.control or self.top))

    def problem(self, foreground: int | None, locked: bool = False) -> str | None:
        if self.kind is None:
            return "unsupported"
        if self.w.is_minimized(self.top):
            return "minimized"  # a minimized window has no keyboard focus to type into
        if foreground and self.w.window_thread(foreground) == self.thread:
            return "same_app"  # waking the target would switch the window the user is in
        if self.kind == "browser":
            # Chromium treats a hidden window's page as hidden, and a hidden page drops keys
            if locked:
                return "locked"
            if self.w.is_covered(self.top):
                return "covered"
        return None

    def ready(self) -> bool:
        if self.kind != "browser":
            return True
        active, focus = self.w.thread_focus(self.thread)
        return active == self.top and focus is not None

    def activate(self) -> bool:
        if self.kind != "browser":
            return True
        target = self.control if self.w.is_window(self.control) else self.top
        return self.w.activate_in_thread(self.top, target)

    def _dest(self) -> int:
        return self.control if self.w.is_window(self.control) else self.top

    def _send(self, msg: int, wparam: int, lparam: int) -> None:
        try:
            self.w.send_message(self._dest(), msg, wparam, lparam)
        except self.w.MessageBlocked:
            raise BackgroundBlocked("This app doesn't accept typing from outside while in the background.") from None

    def type_text(self, text: str) -> None:
        for unit in self.w.utf16_units(text):
            self._send(self.w.WM_CHAR, unit, 1)

    def press_key(self, key: str) -> None:
        vk, char = self._KEYS[key]
        w = self.w
        if key == "shift+enter":
            with w.shift_held_in(self.thread):
                self._key(vk, char)
        else:
            self._key(vk, char)

    def _key(self, vk: int, char: str) -> None:
        # what a real key press delivers: key down, the character it makes, key up
        w = self.w
        self._send(w.WM_KEYDOWN, vk, w.key_lparam(vk, False))
        self._send(w.WM_CHAR, ord(char), w.key_lparam(vk, False))
        self._send(w.WM_KEYUP, vk, w.key_lparam(vk, True))


class WindowsBackend(KeyboardBackend):
    """SendInput. "unicode" sends characters directly and works with any keyboard
    layout; "keys" presses the real keys of the target's layout where it can (some
    games, remote desktops and key-event-driven web apps prefer that) and falls
    back to unicode for everything else."""

    name = "windows"
    supports_focus = True

    _NAMED_KEYS = {"enter": 0x0D, "tab": 0x09, "backspace": 0x08}

    def __init__(self) -> None:
        from . import win32

        self.w = win32
        self.input_method = "unicode"
        self._shift_down = False
        self._vk_cache: dict[tuple[int, str], tuple[int, int, bool] | None] = {}

    def set_input_method(self, method: str) -> None:
        self.input_method = "keys" if method == "keys" else "unicode"

    def _send(self, events) -> None:
        try:
            self.w.send(events)
        except self.w.InputBlocked as exc:
            raise InputError(str(exc)) from None

    def type_text(self, text: str, hold: float) -> None:
        if self.input_method == "keys" and len(text) == 1 and ord(text) <= 0xFFFF:
            mapping = self._layout_key(text)
            if mapping:
                self._tap_vk(*mapping, hold=hold)
                return
        units = self.w.utf16_units(text)
        if len(units) == 1:
            self._send([self.w.unicode_event(units[0], False)])
            time.sleep(hold)
            self._send([self.w.unicode_event(units[0], True)])
            return
        events = []
        for unit in units:  # surrogate pairs and multi-part characters go in one batch
            events += [self.w.unicode_event(unit, False), self.w.unicode_event(unit, True)]
        self._send(events)
        time.sleep(hold)

    def press_key(self, key: str, hold: float) -> None:
        if key == "shift+enter":
            vk, shift = self._NAMED_KEYS["enter"], True
        else:
            vk, shift = self._NAMED_KEYS[key], False
        self._tap_vk(vk, self.w.scan_code(vk), shift, hold=hold)

    def _layout_key(self, ch: str) -> tuple[int, int, bool] | None:
        if ch.isalpha() and self.w.caps_lock_on():
            return None  # Caps Lock would flip the case of real letter keys
        hkl = self.w.foreground_layout()
        key = (hkl, ch)
        if key not in self._vk_cache:
            self._vk_cache[key] = self.w.vk_for_char(ch, hkl)
        return self._vk_cache[key]

    def _tap_vk(self, vk: int, scan: int, shift: bool, hold: float) -> None:
        w = self.w
        lead = min(0.03, max(0.006, hold * 0.4))
        if shift:
            self._send([w.vk_event(w.VK_SHIFT, w.scan_code(w.VK_SHIFT), False)])
            self._shift_down = True
            time.sleep(lead)
        try:
            self._send([w.vk_event(vk, scan, False)])
            time.sleep(hold)
            self._send([w.vk_event(vk, scan, True)])
        finally:
            if shift:
                time.sleep(lead * 0.6)
                self.release_all()

    def release_all(self) -> None:
        if self._shift_down:
            self._shift_down = False
            w = self.w
            try:
                w.send([w.vk_event(w.VK_SHIFT, w.scan_code(w.VK_SHIFT), True)])
            except w.InputBlocked:
                pass

    def foreground_window(self) -> int | None:
        return self.w.foreground_window()

    def is_own_window(self, hwnd: int | None) -> bool:
        return self.w.is_own_window(hwnd)

    def same_window(self, a: int | None, b: int | None) -> bool:
        if not a or not b:
            return False
        return a == b or self.w.root_owner(a) == self.w.root_owner(b)

    def window_title(self, hwnd: int | None) -> str:
        return self.w.window_title(hwnd)

    def modifiers_down(self) -> bool:
        return self.w.modifiers_down()

    supports_background = True

    def window_exists(self, hwnd: int | None) -> bool:
        return self.w.is_window(hwnd)

    def screen_locked(self) -> bool:
        return self.w.screen_locked()

    def background_target(self, hwnd: int) -> BackgroundTarget | None:
        return WindowsBackgroundTarget(self.w, hwnd) if hwnd else None


class PynputBackend(KeyboardBackend):
    """macOS / Linux (X11) through pynput. No focus tracking there."""

    name = "pynput"

    def __init__(self) -> None:
        from pynput.keyboard import Controller, Key

        self._kb = Controller()
        self._Key = Key

    def type_text(self, text: str, hold: float) -> None:
        try:
            if len(text) == 1:
                self._kb.press(text)
                time.sleep(hold)
                self._kb.release(text)
            else:
                self._kb.type(text)
                time.sleep(hold)
        except Exception as exc:  # pynput raises its own InvalidCharacterException
            raise InputError(f"Could not type {text!r}: {exc}") from None

    def press_key(self, key: str, hold: float) -> None:
        K = self._Key
        target = {"enter": K.enter, "shift+enter": K.enter, "tab": K.tab, "backspace": K.backspace}[key]
        if key == "shift+enter":
            self._kb.press(K.shift)
        try:
            self._kb.press(target)
            time.sleep(hold)
            self._kb.release(target)
        finally:
            if key == "shift+enter":
                self._kb.release(K.shift)


class RecordingBackend(KeyboardBackend):
    """Applies keystrokes to an in-memory 'screen' instead of the real keyboard."""

    name = "recording"

    def __init__(self) -> None:
        self.screen: list[str] = []
        self.events: list[tuple[float, str, str]] = []

    @property
    def text(self) -> str:
        return "".join(self.screen)

    def type_text(self, text: str, hold: float) -> None:
        self.events.append((time.perf_counter(), "text", text))
        self.screen.append(text)

    def press_key(self, key: str, hold: float) -> None:
        self.events.append((time.perf_counter(), "key", key))
        if key == "backspace":
            if self.screen:
                self.screen.pop()
        elif key in ("enter", "shift+enter"):
            self.screen.append("\n")
        elif key == "tab":
            self.screen.append("\t")


def create_backend() -> KeyboardBackend:
    if sys.platform == "win32":
        return WindowsBackend()
    try:
        return PynputBackend()
    except Exception as exc:  # pragma: no cover - depends on the desktop
        raise RuntimeError(
            "Typing needs the 'pynput' package on this system (pip install pynput). "
            f"Details: {exc}"
        ) from exc
