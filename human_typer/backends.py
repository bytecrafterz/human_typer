"""Where the keystrokes go: the OS keyboard, or a recorder for tests."""

from __future__ import annotations

import sys
import time
import unicodedata


def between_keys(hold: float) -> float:
    """Pause between the two keys of one character: the dead key (´), then the letter."""
    return 0.02 + hold * 0.9


class InputError(RuntimeError):
    """The keystroke could not be delivered."""


class KeyboardBackend:
    """Interface. `key` names: enter, shift+enter, ctrl+enter, tab, backspace."""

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

    def type_text(self, text: str, hold: float = 0.0) -> None:
        raise NotImplementedError

    def press_key(self, key: str, hold: float = 0.0) -> None:
        raise NotImplementedError


class BackgroundBlocked(InputError):
    """The app refuses typing from outside (for example it runs as administrator)."""


class WindowsBackgroundTarget(BackgroundTarget):
    # key, and the character Windows makes of it (Ctrl+Enter gives a line feed, not a carriage return)
    _KEYS = {"enter": (0x0D, "\r"), "shift+enter": (0x0D, "\r"), "ctrl+enter": (0x0D, "\n"),
             "tab": (0x09, "\t"), "backspace": (0x08, "\b")}

    def __init__(self, w, top: int, real_keys: bool = True) -> None:
        self.w = w
        self.top = top
        self.thread = w.window_thread(top)
        self.control: int | None = None
        self.kind = None
        self.real_keys = real_keys  # "Send characters as: Real keys"
        self._key_cache: dict[tuple[int, str], tuple | None] = {}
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

    def type_text(self, text: str, hold: float = 0.0) -> None:
        strokes = self._layout_keys(text) if self.real_keys else None
        if strokes:
            for i, stroke in enumerate(strokes):
                if i:
                    time.sleep(between_keys(hold))
                self._stroke(stroke, hold)
            return
        # Unicode, or a character no key of the layout makes (emoji...): the character alone
        for unit in self.w.utf16_units(text):
            self._send(self.w.WM_CHAR, unit, 1)
        time.sleep(hold)

    def press_key(self, key: str, hold: float = 0.0) -> None:
        vk, char = self._KEYS[key]
        modifier = key.split("+")[0] if "+" in key else ""
        mods = {"": 0, "shift": self.w.SHIFT, "ctrl": self.w.CTRL}[modifier]
        self._stroke(self.w.Stroke(vk, self.w.scan_code(vk), mods, char), hold)

    def _layout_keys(self, text: str) -> tuple | None:
        ch = unicodedata.normalize("NFC", text)  # é typed as e + accent is still one key press
        hkl = self.w.thread_layout(self.thread)
        key = (hkl, ch)
        if key not in self._key_cache:
            self._key_cache[key] = self.w.key_strokes(ch, hkl)
        return self._key_cache[key]

    def _stroke(self, stroke, hold: float) -> None:
        """What a real key press delivers: its modifiers down (Shift, Ctrl, or for AltGr the
        left Ctrl and right Alt together), key down, the character it makes (for a dead key the
        accent it leaves pending), key up after `hold` seconds, then the modifiers up."""
        w = self.w
        lead = min(0.03, max(0.006, hold * 0.4))
        mods = w.modifier_keys(stroke.mods)
        alt = bool(stroke.mods & w.ALT)
        with w.held_in(self.thread) as state:
            down = 0
            for m in mods:
                down |= m.bit
                state.hold(down)
                self._send(w.WM_KEYDOWN, m.vk, w.key_lparam(m.vk, False, m.scan, m.extended, bool(down & w.ALT)))
            if mods:
                time.sleep(lead)
            lparam = w.key_lparam(stroke.vk, False, stroke.scan, alt=alt)
            self._send(w.WM_KEYDOWN, stroke.vk, lparam)
            self._send(w.WM_DEADCHAR if stroke.dead else w.WM_CHAR, ord(stroke.char), lparam)
            time.sleep(hold)
            self._send(w.WM_KEYUP, stroke.vk, w.key_lparam(stroke.vk, True, stroke.scan, alt=alt))
            if mods:
                time.sleep(lead * 0.6)
            for m in reversed(mods):
                down &= ~m.bit
                state.hold(down)
                self._send(w.WM_KEYUP, m.vk, w.key_lparam(m.vk, True, m.scan, m.extended, bool(down & w.ALT)))


class WindowsBackend(KeyboardBackend):
    """SendInput. "keys" presses the real keys of the target's layout, as a person would:
    Shift, AltGr and dead keys (á = ´ then a) included; anything no key makes goes as
    unicode. "unicode" sends the characters only and works with any layout or IME."""

    name = "windows"
    supports_focus = True

    _NAMED_KEYS = {"enter": 0x0D, "tab": 0x09, "backspace": 0x08}

    def __init__(self) -> None:
        from . import win32

        self.w = win32
        self.input_method = "unicode"
        self._held: list = []  # modifier keys this backend pressed and hasn't released yet
        self._key_cache: dict[tuple[int, str], tuple | None] = {}

    def set_input_method(self, method: str) -> None:
        self.input_method = "keys" if method == "keys" else "unicode"

    def _send(self, events) -> None:
        try:
            self.w.send(events)
        except self.w.InputBlocked as exc:
            raise InputError(str(exc)) from None

    def type_text(self, text: str, hold: float) -> None:
        strokes = self._layout_keys(text) if self.input_method == "keys" else None
        if strokes:
            for i, stroke in enumerate(strokes):
                if i:
                    time.sleep(between_keys(hold))
                self._tap_vk(stroke.vk, stroke.scan, stroke.mods, hold=hold)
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
        modifier, _, name = key.rpartition("+")
        vk = self._NAMED_KEYS[name]
        mods = {"": 0, "shift": self.w.SHIFT, "ctrl": self.w.CTRL}[modifier]
        self._tap_vk(vk, self.w.scan_code(vk), mods, hold=hold)

    def _layout_keys(self, text: str) -> tuple | None:
        ch = unicodedata.normalize("NFC", text)  # é typed as e + accent is still one key press
        if any(c.isalpha() for c in ch) and self.w.caps_lock_on():
            return None  # Caps Lock would flip the case of real letter keys
        hkl = self.w.foreground_layout()
        key = (hkl, ch)
        if key not in self._key_cache:
            self._key_cache[key] = self.w.key_strokes(ch, hkl)
        return self._key_cache[key]

    def _tap_vk(self, vk: int, scan: int, mods: int, hold: float) -> None:
        """Tap a key with the modifiers `mods` held around it (SHIFT, CTRL, ALTGR bits; AltGr is
        pressed as left Ctrl + right Alt, like the AltGr key itself)."""
        w = self.w
        lead = min(0.03, max(0.006, hold * 0.4))
        keys = w.modifier_keys(mods)
        if keys:
            self._held = list(keys)  # first, so release_all also undoes a half-sent press
            self._send([w.vk_event(m.input_vk, m.scan, False, m.extended) for m in keys])
            time.sleep(lead)
        try:
            self._send([w.vk_event(vk, scan, False)])
            time.sleep(hold)
            self._send([w.vk_event(vk, scan, True)])
        finally:
            if keys:
                time.sleep(lead * 0.6)
                self.release_all()

    def release_all(self) -> None:
        if self._held:
            keys, self._held = self._held, []
            w = self.w
            try:
                w.send([w.vk_event(m.input_vk, m.scan, True, m.extended) for m in reversed(keys)])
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
        return WindowsBackgroundTarget(self.w, hwnd, real_keys=self.input_method == "keys") if hwnd else None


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
        modifier, _, name = key.rpartition("+")
        target = {"enter": K.enter, "tab": K.tab, "backspace": K.backspace}[name]
        held = {"": None, "shift": K.shift, "ctrl": K.ctrl}[modifier]
        if held:
            self._kb.press(held)
        try:
            self._kb.press(target)
            time.sleep(hold)
            self._kb.release(target)
        finally:
            if held:
                self._kb.release(held)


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
        elif key in ("enter", "shift+enter", "ctrl+enter"):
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
