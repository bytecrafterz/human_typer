"""Keep typing into the chosen field while the user works in other windows (engine routing)."""

import threading
import time

from human_typer.backends import BackgroundBlocked, BackgroundTarget, KeyboardBackend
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
                screen.append({"enter": "\n", "shift+enter": "\n", "tab": "\t"}[key_or_text])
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

    def type_text(self, text):
        if self.sim.blocked:
            raise BackgroundBlocked("no")
        assert self.sim.locally_active, "typed into a browser that wasn't woken up"
        self.sim.routes.append("background")
        self.sim._apply(self.hwnd, text, False)

    def press_key(self, key):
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
