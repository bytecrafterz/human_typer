"""Keep typing into the chosen field while the user works in other windows (engine routing)."""

import sys
import threading
import time
from typing import NamedTuple

import pytest

from human_typer.backends import (BackgroundBlocked, BackgroundTarget, KeyboardBackend, WindowsBackend,
                                  WindowsBackgroundTarget)
from human_typer.engine import DONE, ERROR, HOLD_MESSAGES, PAUSED, TYPING, WAITING, TypingEngine
from human_typer.planner import TextOptions, TypingProfile

OWN, TARGET, OTHER, SAME_APP_WINDOW = 1, 100, 200, 101
FAST = TypingProfile(wpm=600, variability=0.2, word_pause_ms=0, punctuation_pause_ms=0,
                     sentence_pause_ms=0, paragraph_pause_ms=0, thinking_chance=0)
TEXT_TO_TYPE = "Background typing keeps going into the field you chose.\nSecond line, still the same field! 👍"


class SimWindows(KeyboardBackend):
    """A pretend desktop: which window is in front, and what each window received."""

    supports_focus = True
    supports_background = True

    def __init__(self) -> None:
        self.fg = TARGET
        self.received: dict[int, list[str]] = {TARGET: [], OTHER: [], SAME_APP_WINDOW: []}
        self.routes: list[str] = []
        self.titles = {TARGET: "Google Translate - Browser", OTHER: "Something else", SAME_APP_WINDOW: "Other tab"}
        self.closed: set[int] = set()
        self.minimized = False
        self.covered = False
        self.locked = False
        self.supported = True
        self.blocked = False
        self.locally_active = True
        self.activations = 0
        self.lock = threading.Lock()

    # --- where real keystrokes go: the foreground window ---
    def _apply(self, window: int, key_or_text: str, is_key: bool) -> None:
        with self.lock:
            screen = self.received.setdefault(window, [])
            if is_key and key_or_text == "backspace":
                if screen:
                    screen.pop()
            elif is_key:
                screen.append({"enter": "\n", "shift+enter": "\n", "ctrl+enter": "\n", "tab": "\t"}[key_or_text])
            else:
                screen.append(key_or_text)

    def type_text(self, text, hold):
        self.routes.append("front")
        self._apply(self.fg, text, False)

    def press_key(self, key, hold):
        self.routes.append("front")
        self._apply(self.fg, key, True)

    def foreground_window(self):
        return self.fg

    def is_own_window(self, hwnd):
        return hwnd == OWN

    def window_title(self, hwnd):
        return self.titles.get(hwnd, "")

    def window_exists(self, hwnd):
        return hwnd not in self.closed

    def screen_locked(self):
        return self.locked

    def background_target(self, hwnd):
        return SimTarget(self, hwnd)

    def switch_to(self, window: int) -> None:
        """The user clicks another window: the target's app stops believing it is active."""
        self.fg = window
        if window != TARGET:
            self.locally_active = False

    def text(self, window: int) -> str:
        return "".join(self.received[window])


class SimTarget(BackgroundTarget):
    kind = "browser"

    def __init__(self, sim: SimWindows, hwnd: int) -> None:
        self.sim, self.hwnd = sim, hwnd

    def problem(self, foreground, locked=False):
        if not self.sim.supported:
            return "unsupported"
        if self.sim.minimized:
            return "minimized"
        if foreground == SAME_APP_WINDOW:
            return "same_app"
        if locked:
            return "locked"
        if self.sim.covered:
            return "covered"
        return None

    def ready(self):
        return self.sim.locally_active

    def activate(self):
        self.sim.activations += 1
        self.sim.locally_active = True
        return True

    def type_text(self, text, hold=0.0):
        if self.sim.blocked:
            raise BackgroundBlocked("no")
        assert self.sim.locally_active, "typed into a browser that wasn't woken up"
        self.sim.routes.append("background")
        self.sim._apply(self.hwnd, text, False)

    def press_key(self, key, hold=0.0):
        if self.sim.blocked:
            raise BackgroundBlocked("no")
        self.sim.routes.append("background")
        self.sim._apply(self.hwnd, key, True)


def wait_until(predicate, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def start(sim, keep=True, text=TEXT_TO_TYPE, options=None):
    engine = TypingEngine(sim)
    assert engine.start(text, FAST, options or TextOptions(), countdown=0, keep_target=keep, seed=3)
    wait_until(lambda: engine.snapshot().state == TYPING)
    return engine


def typed_some(engine, n):
    wait_until(lambda: engine.snapshot().pos >= n)


def test_keeps_typing_into_the_field_while_you_work_elsewhere():
    sim = SimWindows()
    engine = start(sim)
    typed_some(engine, 10)
    sim.switch_to(OTHER)                       # the user goes to do something else
    wait_until(lambda: engine.snapshot().state in (DONE, ERROR))
    snap = engine.snapshot()
    assert snap.state == DONE, snap.message
    assert sim.text(TARGET) == TEXT_TO_TYPE    # everything landed in the chosen field
    assert sim.text(OTHER) == ""               # nothing in the window the user works in
    assert "front" in sim.routes and "background" in sim.routes
    assert sim.activations >= 1


def test_final_enter_goes_into_the_chosen_field_too():
    sim = SimWindows()
    engine = start(sim, options=TextOptions(newline_mode="shift_enter", enter_at_end=True))
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().state in (DONE, ERROR))
    assert engine.snapshot().state == DONE
    assert sim.text(TARGET) == TEXT_TO_TYPE + "\n"   # sent in the chosen field
    assert sim.text(OTHER) == ""
    assert sim.routes[-1] == "background"


def test_shows_background_typing_in_the_status():
    sim = SimWindows()
    engine = start(sim, text=TEXT_TO_TYPE * 3)
    typed_some(engine, 5)
    sim.switch_to(OTHER)
    wait_until(lambda: "in the background" in engine.snapshot().message)
    sim.switch_to(TARGET)                      # back in front: real keystrokes again
    wait_until(lambda: engine.snapshot().message.endswith("”") or engine.snapshot().state == DONE)
    engine.stop()


def test_pause_mode_still_pauses_when_you_switch():
    sim = SimWindows()
    engine = start(sim, keep=False)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().state == PAUSED)
    done = len(sim.text(TARGET))
    time.sleep(0.4)
    assert len(sim.text(TARGET)) == done and sim.text(OTHER) == ""
    assert "another window" in engine.snapshot().message
    engine.stop()


def test_app_without_background_typing_waits_and_goes_on_when_you_are_back():
    sim = SimWindows()
    sim.supported = False
    engine = start(sim)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().state == WAITING)
    assert engine.snapshot().message == HOLD_MESSAGES["away"]
    done = len(sim.text(TARGET))
    time.sleep(0.4)
    assert len(sim.text(TARGET)) == done and sim.text(OTHER) == ""
    sim.switch_to(TARGET)                      # the user comes back: it continues by itself
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE


def test_another_tab_in_the_target_window_holds_until_you_switch_back():
    sim = SimWindows()
    engine = start(sim)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    sim.titles[TARGET] = "(2) Some other tab - Browser"    # the user switched tabs in the target window
    wait_until(lambda: engine.snapshot().state == WAITING)
    assert engine.snapshot().message == HOLD_MESSAGES["changed"]
    done = len(sim.text(TARGET))
    time.sleep(0.4)
    assert len(sim.text(TARGET)) == done
    sim.titles[TARGET] = "(3) Google Translate - Browser"  # back on the tab; a counter doesn't matter
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE and sim.text(OTHER) == ""


def test_minimized_and_same_app_holds_go_on_by_themselves():
    sim = SimWindows()
    engine = start(sim, text=TEXT_TO_TYPE * 2)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    sim.minimized = True
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["minimized"])
    sim.minimized = False
    wait_until(lambda: engine.snapshot().state == TYPING)
    sim.switch_to(SAME_APP_WINDOW)              # another window of the same browser
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["same_app"])
    done = len(sim.text(TARGET))
    time.sleep(0.3)
    assert len(sim.text(TARGET)) == done and sim.text(SAME_APP_WINDOW) == ""
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE * 2


def test_pausing_during_a_hold_is_a_real_pause():
    sim = SimWindows()
    sim.supported = False
    engine = start(sim)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().state == WAITING)
    assert engine.toggle_pause("hotkey")        # F7 during a hold pauses...
    wait_until(lambda: engine.snapshot().state == PAUSED)
    sim.switch_to(TARGET)
    time.sleep(1.0)
    assert engine.snapshot().state == PAUSED    # ...and it doesn't go on by itself
    assert engine.toggle_pause("hotkey")        # F7 again resumes in the window in front
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE


def test_refused_background_typing_waits_for_you():
    sim = SimWindows()
    sim.blocked = True
    engine = start(sim)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["blocked"])
    sim.switch_to(TARGET)
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE and sim.text(OTHER) == ""


def test_closed_target_window_ends_the_run():
    sim = SimWindows()
    engine = start(sim, text=TEXT_TO_TYPE * 3)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    sim.closed.add(TARGET)
    wait_until(lambda: engine.snapshot().state == ERROR)
    assert "closed" in engine.snapshot().message
    assert sim.text(OTHER) == ""


def test_covered_browser_and_locked_screen_wait_then_go_on():
    sim = SimWindows()
    engine = start(sim, text=TEXT_TO_TYPE * 2)
    typed_some(engine, 10)
    sim.switch_to(OTHER)
    sim.covered = True                          # the user's other window hides the browser completely
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["covered"])
    done = len(sim.text(TARGET))
    time.sleep(0.4)
    assert len(sim.text(TARGET)) == done
    sim.covered = False
    wait_until(lambda: engine.snapshot().state == TYPING)
    sim.locked = True                           # the user locks the screen and walks away
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["locked"])
    done = len(sim.text(TARGET))
    time.sleep(0.4)
    assert len(sim.text(TARGET)) == done
    sim.locked = False
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE * 2 and sim.text(OTHER) == ""


def test_locked_screen_with_the_target_in_front_does_not_use_real_keys():
    sim = SimWindows()
    engine = start(sim, text=TEXT_TO_TYPE * 2)
    typed_some(engine, 10)
    sim.locked = True                           # locked while the browser was in front
    wait_until(lambda: engine.snapshot().message == HOLD_MESSAGES["locked"])
    front = sim.routes.count("front")
    time.sleep(0.3)
    assert sim.routes.count("front") == front
    sim.locked = False
    wait_until(lambda: engine.snapshot().state == DONE)
    assert sim.text(TARGET) == TEXT_TO_TYPE * 2


# ----- the window messages a background key press is made of ------------------------------------

class Stroke(NamedTuple):
    vk: int
    scan: int
    mods: int
    char: str
    dead: bool = False


class Mod(NamedTuple):
    bit: int
    vk: int
    input_vk: int
    scan: int
    extended: bool


class FakeWin32:
    """Stands in for human_typer.win32 with a small Spanish-like layout: records each message
    (or SendInput event) and which modifiers the target's thread believes are held."""

    WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_DEADCHAR = 0x100, 0x101, 0x102, 0x103
    SHIFT, CTRL, ALT = 1, 2, 4
    ALTGR = CTRL | ALT
    Stroke = Stroke
    MODS = (Mod(1, 0x10, 0x10, 0x2A, False), Mod(2, 0x11, 0x11, 0x1D, False), Mod(4, 0x12, 0xA5, 0x38, True))
    LAYOUT = {
        "a": (Stroke(0x41, 0x1E, 0, "a"),),
        "B": (Stroke(0x42, 0x30, 1, "B"),),
        "á": (Stroke(0xDE, 0x28, 0, "´", dead=True), Stroke(0x41, 0x1E, 0, "á")),
        "@": (Stroke(0x32, 0x03, 6, "@"),),
    }

    class MessageBlocked(Exception):
        pass

    class InputBlocked(Exception):
        pass

    def __init__(self) -> None:
        self.sent: list[tuple] = []
        self.held = 0

    def window_thread(self, hwnd): return 7
    def thread_focus(self, thread): return TARGET, None
    def is_child(self, parent, hwnd): return False
    def class_name(self, hwnd): return "Chrome_WidgetWin_1"
    def is_window(self, hwnd): return True
    def thread_layout(self, thread): return 0x40A
    def foreground_layout(self): return 0x40A
    def caps_lock_on(self): return False
    def key_strokes(self, ch, hkl): return self.LAYOUT.get(ch)
    def modifier_keys(self, mods): return tuple(m for m in self.MODS if mods & m.bit)
    def scan_code(self, vk): return {0x0D: 0x1C, 0x10: 0x2A, 0x11: 0x1D}.get(vk, 0)

    def key_lparam(self, vk, up, scan=None, extended=False, alt=False):
        return (self.scan_code(vk) if scan is None else scan), up, extended, alt

    def utf16_units(self, text):
        data = text.encode("utf-16-le", "surrogatepass")
        return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]

    def send_message(self, hwnd, msg, wparam, lparam):
        kind = {self.WM_KEYDOWN: "down", self.WM_KEYUP: "up", self.WM_CHAR: "char", self.WM_DEADCHAR: "dead"}[msg]
        self.sent.append((kind, chr(wparam) if kind in ("char", "dead") else wparam, lparam, self.held))

    # the front route (SendInput)
    def vk_event(self, vk, scan, up, extended=False): return ("up" if up else "down", vk, scan, extended)
    def unicode_event(self, unit, up): return ("up" if up else "down", "unicode", chr(unit))
    def send(self, events): self.sent.extend(events)

    def held_in(self, thread, mods=0):
        fake = self

        class Held:
            def __enter__(self):
                fake.held = mods
                return self

            def hold(self, other):
                fake.held = other

            def __exit__(self, *exc):
                fake.held = 0

        return Held()


def lp(scan, up=False, extended=False, alt=False):
    return scan, up, extended, alt


def test_real_keys_in_the_background_are_full_key_presses():
    w = FakeWin32()
    target = WindowsBackgroundTarget(w, TARGET)
    target.type_text("a")
    target.type_text("B")
    target.type_text("👍")            # no key makes it: the character alone
    target.press_key("ctrl+enter")
    assert w.sent == [
        ("down", 0x41, lp(0x1E), 0), ("char", "a", lp(0x1E), 0), ("up", 0x41, lp(0x1E, True), 0),
        ("down", 0x10, lp(0x2A), 1),
        ("down", 0x42, lp(0x30), 1), ("char", "B", lp(0x30), 1), ("up", 0x42, lp(0x30, True), 1),
        ("up", 0x10, lp(0x2A, True), 0),
        ("char", "\ud83d", 1, 0), ("char", "\udc4d", 1, 0),
        ("down", 0x11, lp(0x1D), 2),
        ("down", 0x0D, lp(0x1C), 2), ("char", "\n", lp(0x1C), 2), ("up", 0x0D, lp(0x1C, True), 2),
        ("up", 0x11, lp(0x1D, True), 0),
    ]


def test_dead_keys_and_altgr_in_the_background():
    w = FakeWin32()
    target = WindowsBackgroundTarget(w, TARGET)
    target.type_text("á")       # á written as a + combining accent: still the same two keys
    target.type_text("@")
    assert w.sent == [
        # the ´ dead key: key down, the accent left pending (WM_DEADCHAR), key up
        ("down", 0xDE, lp(0x28), 0), ("dead", "´", lp(0x28), 0), ("up", 0xDE, lp(0x28, True), 0),
        # then a, which makes á
        ("down", 0x41, lp(0x1E), 0), ("char", "á", lp(0x1E), 0), ("up", 0x41, lp(0x1E, True), 0),
        # AltGr = left Ctrl + right Alt (extended), held around the 2 key
        ("down", 0x11, lp(0x1D), 2), ("down", 0x12, lp(0x38, extended=True, alt=True), 6),
        ("down", 0x32, lp(0x03, alt=True), 6), ("char", "@", lp(0x03, alt=True), 6),
        ("up", 0x32, lp(0x03, True, alt=True), 6),
        ("up", 0x12, lp(0x38, True, extended=True), 2), ("up", 0x11, lp(0x1D, True), 0),
    ]


def test_dead_keys_and_altgr_in_front():
    w = FakeWin32()
    backend = WindowsBackend()
    backend.w = w
    backend.set_input_method("keys")
    backend.type_text("á", 0.0)
    backend.type_text("@", 0.0)
    backend.type_text("👍", 0.0)
    assert w.sent == [
        ("down", 0xDE, 0x28, False), ("up", 0xDE, 0x28, False),        # ´ (dead key)
        ("down", 0x41, 0x1E, False), ("up", 0x41, 0x1E, False),        # a: Windows makes á
        ("down", 0x11, 0x1D, False), ("down", 0xA5, 0x38, True),       # AltGr down
        ("down", 0x32, 0x03, False), ("up", 0x32, 0x03, False),
        ("up", 0xA5, 0x38, True), ("up", 0x11, 0x1D, False),           # AltGr up
        ("down", "unicode", "\ud83d"), ("up", "unicode", "\ud83d"),    # no key: Unicode
        ("down", "unicode", "\udc4d"), ("up", "unicode", "\udc4d"),
    ]
    assert backend._held == []


def test_background_keys_stay_down_for_the_planned_time():
    w = FakeWin32()
    target = WindowsBackgroundTarget(w, TARGET)
    t0 = time.perf_counter()
    target.type_text("a", hold=0.05)
    assert time.perf_counter() - t0 >= 0.05


def test_unicode_in_the_background_sends_characters_only():
    w = FakeWin32()
    target = WindowsBackgroundTarget(w, TARGET, real_keys=False)
    target.type_text("a")
    target.type_text("á")
    target.press_key("enter")         # Enter, Tab and Backspace are always key presses
    assert w.sent == [
        ("char", "a", 1, 0), ("char", "á", 1, 0),
        ("down", 0x0D, lp(0x1C), 0), ("char", "\r", lp(0x1C), 0), ("up", 0x0D, lp(0x1C, True), 0),
    ]


def installed_layout(device: int):
    """The installed keyboard layout with this layout id (0x040A Spanish...), or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.GetKeyboardLayoutList.argtypes = (ctypes.c_int, ctypes.POINTER(wintypes.HKL))
    count = user32.GetKeyboardLayoutList(0, None)
    layouts = (wintypes.HKL * count)()
    user32.GetKeyboardLayoutList(count, layouts)
    return next((h for h in layouts if h and (h >> 16) & 0xFFFF == device), None)


@pytest.mark.parametrize("device", [0x040A, 0x0816, 0x0409])
def test_keys_of_real_layouts(device):
    """Spanish, Portuguese and US layouts as Windows defines them (skipped if not installed)."""
    hkl = installed_layout(device)
    if hkl is None:
        pytest.skip("keyboard layout not installed")
    from human_typer import win32

    def keys(ch):
        strokes = win32.key_strokes(ch, hkl)
        return strokes and [(s.char, s.mods, s.dead) for s in strokes]

    S, G = win32.SHIFT, win32.ALTGR
    assert keys("a") == [("a", 0, False)] and keys("A") == [("A", S, False)]
    assert keys("👍") is None
    if device == 0x0409:              # US: no key makes an accented letter
        assert keys("á") is None and keys("ñ") is None
        return
    assert keys("á") == [("´", 0, True), ("á", 0, False)]
    assert keys("Á") == [("´", 0, True), ("Á", S, False)]
    assert keys("ç") == [("ç", 0, False)]
    assert keys("@") == [("@", G, False)] and keys("€") == [("€", G, False)]
    assert keys("â") == [("^", S, True), ("â", 0, False)]
    if device == 0x040A:              # Spanish
        assert keys("ñ") == [("ñ", 0, False)]
        assert keys("¿") == [("¿", S, False)] and keys("¡") == [("¡", 0, False)]
        assert keys("ã") == [("~", G, True), ("ã", 0, False)]
        assert keys("ü") == [("¨", S, True), ("ü", 0, False)]
    else:                             # Portuguese
        assert keys("ã") == [("~", 0, True), ("ã", 0, False)]
        assert keys("ñ") == [("~", 0, True), ("ñ", 0, False)]
        assert keys("~") == [("~", 0, True), ("~", 0, False)]  # the accent alone: ~ then Space
