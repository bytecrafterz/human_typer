"""Runs a typing plan on a worker thread, with start / pause / resume / stop.

Safety rules:
* It never types into Human Typer's own window: after the countdown it waits
  until another window has the focus.
* It types only into the window that was in front when it started (the target):
  - keep_target off: it pauses the moment a different window becomes active;
  - keep_target on: while the user works in other windows it keeps typing into the
    target's field in the background where the app allows it, and otherwise waits
    (target minimized, another tab showing, another window of the same app in use,
    or an app that only takes typing while in front) and goes on by itself when
    that's over. Text never goes to the window the user is working in.
* It waits while Ctrl / Alt / Shift / Win are physically held, so characters
  can't turn into shortcuts (for example right after a Ctrl+Alt hotkey); that only
  matters while the target is in front.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import random
import threading
import time
from dataclasses import dataclass

from .backends import BackgroundBlocked, InputError, KeyboardBackend
from .planner import TEXT, Plan, TextOptions, TypingProfile, build_plan
from .util import fmt_duration

log = logging.getLogger(__name__)

IDLE, PREPARING, COUNTDOWN, WAITING, TYPING, PAUSED, DONE, STOPPED, ERROR = (
    "idle", "preparing", "countdown", "waiting", "typing", "paused", "done", "stopped", "error",
)
BUSY_STATES = frozenset({PREPARING, COUNTDOWN, WAITING, TYPING, PAUSED})

FRONT, BACKGROUND = "front", "background"

# Holds: typing waits and goes on by itself once the reason is over (keep_target only).
HOLD_MESSAGES = {
    "away": "Waiting: this app only takes typing in front. Continues when you click back into it.",
    "blocked": "Waiting: this app refuses background typing. Continues when you click back into it.",
    "minimized": "Waiting: the target window is minimized. Continues when you restore it.",
    "same_app": "Waiting while you use another window of the same app.",
    "changed": "Waiting: the target window shows another tab or page. Continues when you switch back.",
    "covered": "Waiting: other windows cover the browser completely. Leave part of it visible.",
    "locked": "Waiting: the screen is locked. Continues when you unlock it.",
}
# how long the all-clear must last before typing goes on (browsers need a moment to show the page)
HOLD_SETTLE = {"away": 0.6, "blocked": 0.6, "minimized": 1.0, "same_app": 0.3, "changed": 0.5,
               "covered": 1.0, "locked": 1.5}
FOCUS_MESSAGE = "Paused: another window became active. Click back into the field, then resume."


@dataclass
class Snapshot:
    state: str = IDLE
    message: str = "Ready"
    pos: int = 0                # characters of the text typed so far
    total_units: int = 0
    steps_done: int = 0
    total_steps: int = 0
    active_seconds: float = 0.0  # time spent typing, pauses excluded
    typed_seconds: float = 0.0   # active time when the last character went in (0 until then)
    remaining_seconds: float = 0.0
    countdown: int = 0
    target_title: str = ""
    run_id: int = 0

    @property
    def busy(self) -> bool:
        return self.state in BUSY_STATES

    @property
    def live_wpm(self) -> float:
        seconds = self.typed_seconds or self.active_seconds  # not slowed by the final Enter's pause
        if seconds < 2.0:
            return 0.0
        return self.pos / 5.0 / (seconds / 60.0)


class _Stop(Exception):
    pass


class _Pause(Exception):
    pass


class TypingEngine:
    def __init__(self, backend: KeyboardBackend) -> None:
        self.backend = backend
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._pause_evt = threading.Event()
        self._resume_evt = threading.Event()
        self._resume_source = "hotkey"
        self._pause_reason = "user"
        self._plan: Plan | None = None
        self._snap = Snapshot()
        self._active_since: float | None = None
        self._active_total = 0.0
        self._typing_message = ""
        # the window being typed into, and how to reach it from the background
        self._target: int | None = None
        self._bg = None
        self._no_bg = "unsupported"
        self._lock_key = ""

    # ----- control (any thread) -------------------------------------------------

    @property
    def plan(self) -> Plan | None:
        return self._plan

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._snap.state in BUSY_STATES

    def start(
        self,
        text: str,
        profile: TypingProfile,
        options: TextOptions,
        *,
        countdown: float = 3.0,
        focus_guard: bool = True,
        keep_target: bool = False,
        input_method: str = "keys",
        require_target: int | None = None,
        seed: int | None = None,
    ) -> bool:
        """keep_target: keep typing into the chosen field while the user works elsewhere
        (needs focus_guard and a backend that supports it); otherwise pause."""
        with self._lock:
            if self._snap.state in BUSY_STATES:
                return False
            run_id = self._snap.run_id + 1
            self._stop_evt.clear()
            self._pause_evt.clear()
            self._resume_evt.clear()
            self._pause_reason = "user"
            self._plan = None
            self._active_since = None
            self._active_total = 0.0
            self._snap = Snapshot(state=PREPARING, message="Preparing…", run_id=run_id)
        self._thread = threading.Thread(
            target=self._run,
            args=(text, profile, options, countdown, focus_guard, keep_target, input_method, require_target, seed),
            name="typing-engine",
            daemon=True,
        )
        self._thread.start()
        return True

    def pause(self) -> bool:
        with self._lock:
            if self._snap.state not in BUSY_STATES:
                return False
            if self._pause_evt.is_set():
                if self._pause_reason in HOLD_MESSAGES:
                    self._pause_reason = "user"  # a hold becomes a real pause: no going on by itself
                    return True
                return False
            self._pause_reason = "user"
            self._pause_evt.set()
            return True

    def resume(self, source: str = "hotkey") -> bool:
        with self._lock:
            if not self._pause_evt.is_set() or self._snap.state not in BUSY_STATES:
                return False
            self._resume_source = source
            self._resume_evt.set()
            return True

    def toggle_pause(self, source: str = "hotkey") -> bool:
        with self._lock:
            holding = self._pause_evt.is_set() and self._pause_reason in HOLD_MESSAGES
        if self._pause_evt.is_set() and not holding:
            return self.resume(source)
        return self.pause()

    def stop(self) -> None:
        self._stop_evt.set()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def snapshot(self) -> Snapshot:
        with self._lock:
            snap = dataclasses.replace(self._snap)
            snap.active_seconds = self._active_seconds()
            return snap

    # ----- worker thread ---------------------------------------------------------

    def _active_seconds(self) -> float:
        extra = time.perf_counter() - self._active_since if self._active_since is not None else 0.0
        return self._active_total + extra

    def _update(self, **fields) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(self._snap, key, value)

    def _check(self) -> None:
        if self._stop_evt.is_set():
            raise _Stop
        if self._pause_evt.is_set():
            raise _Pause

    def _sleep(self, seconds: float) -> None:
        """Interruptible sleep."""
        self._wait_until(time.perf_counter() + seconds)

    def _wait_until(self, due: float) -> None:
        while True:
            self._check()
            remaining = due - time.perf_counter()
            if remaining <= 0:
                return
            if remaining > 0.05:
                # coarse, interruptible wait; Windows may oversleep it by ~16 ms, so stop early
                self._stop_evt.wait(min(remaining - 0.035, 0.05))
            else:
                time.sleep(remaining)  # high-resolution for the last few milliseconds
                return

    def _begin_active(self) -> None:
        with self._lock:
            if self._active_since is None:
                self._active_since = time.perf_counter()

    def _end_active(self) -> None:
        with self._lock:
            if self._active_since is not None:
                self._active_total += time.perf_counter() - self._active_since
                self._active_since = None

    def _countdown(self, seconds: float) -> None:
        if seconds <= 0:
            return
        end = time.perf_counter() + seconds
        while True:
            self._check()
            remaining = end - time.perf_counter()
            if remaining <= 0:
                return
            n = math.ceil(remaining)
            self._update(
                state=COUNTDOWN,
                countdown=n,
                message=f"Starting in {n}… click into the target field.",
            )
            self._stop_evt.wait(min(0.05, remaining))

    def _acquire_target(self, require: int | None) -> int | None:
        backend = self.backend
        if not backend.supports_focus:
            self._sleep(0.15)
            self._wait_modifiers()
            return None
        waited = False
        while True:
            self._check()
            fg = backend.foreground_window()
            if require is not None:
                ok = fg == require
            else:
                ok = fg is not None and not backend.is_own_window(fg)
            if ok:
                if waited:
                    self._sleep(0.6)  # let the click that switched windows land
                    if not backend.same_window(backend.foreground_window(), fg):
                        continue
                self._wait_modifiers()
                return fg
            if not waited:
                self._update(
                    state=WAITING,
                    countdown=0,
                    message="Click into the field where the text should go…",
                )
                waited = True
            self._stop_evt.wait(0.05)

    def _wait_modifiers(self) -> bool:
        """Wait while the user holds Ctrl / Alt / Shift / Win. True if it had to wait."""
        if not self.backend.modifiers_down():
            return False
        with self._lock:
            previous = self._snap.message
            self._snap.message = "Let go of Ctrl / Alt / Shift / Win to continue…"
        while self.backend.modifiers_down():
            self._check()
            self._stop_evt.wait(0.02)
        self._update(message=previous)
        self._sleep(0.12)
        return True

    def _hold(self, reason: str) -> None:
        """Stop typing for now; HOLD_MESSAGES reasons go on by themselves (_hold_over)."""
        with self._lock:
            self._pause_reason = reason
            self._pause_evt.set()
        raise _Pause

    def _hold_over(self, reason: str) -> bool:
        backend, target, bg = self.backend, self._target, self._bg
        if target is None or not backend.window_exists(target):
            return True  # the typing loop reports the closed window
        if reason == "changed":
            return backend.title_key(target) == self._lock_key
        locked = backend.screen_locked()
        if reason == "locked":
            return not locked
        foreground = backend.foreground_window()
        if not locked and backend.same_window(foreground, target):
            return True  # the user is back in the target window
        if reason in ("minimized", "same_app", "covered") and bg is not None:
            return bg.problem(foreground, locked) != reason
        return False

    def _choose_route(self, focus_guard: bool, keep: bool) -> str:
        """Where the next key goes: FRONT (real keystrokes), BACKGROUND, or hold / pause."""
        backend, target = self.backend, self._target
        if not focus_guard or target is None:
            return FRONT
        for attempt in range(3):
            if not backend.window_exists(target):
                raise InputError("The window you were typing into was closed.")
            if keep and self._lock_key and backend.title_key(target) != self._lock_key:
                self._hold("changed")
            foreground = backend.foreground_window()
            locked = keep and backend.screen_locked()
            if not locked and backend.same_window(foreground, target):
                return FRONT
            if not keep:
                self._hold("focus")
            bg = self._bg
            if bg is None:
                problem = "locked" if locked else self._no_bg
            else:
                problem = bg.problem(foreground, locked)
            if problem:
                self._hold("away" if problem == "unsupported" else problem)
            if bg.ready():
                return BACKGROUND
            if attempt == 2 or not bg.activate():
                self._hold("away")
            self._sleep(0.5)  # a browser needs a moment to give the page the keyboard focus again
        self._hold("away")

    def _wait_while_paused(self) -> str:
        """Returns how it ended: "auto" (a hold is over), or the resume source."""
        reason = self._pause_reason
        holding = reason in HOLD_MESSAGES
        if holding:
            self._update(state=WAITING, countdown=0, message=HOLD_MESSAGES[reason])
        else:
            self._update(state=PAUSED, countdown=0, message=FOCUS_MESSAGE if reason == "focus" else "Paused.")
        since = None
        while True:
            if self._stop_evt.is_set():
                raise _Stop
            if self._resume_evt.wait(0.05):
                with self._lock:
                    self._resume_evt.clear()
                    self._pause_evt.clear()
                    self._pause_reason = "user"
                    return self._resume_source
            if not holding:
                continue
            with self._lock:
                reason = self._pause_reason
            if reason not in HOLD_MESSAGES:  # the user pressed pause during the hold
                holding = False
                self._update(state=PAUSED, message="Paused.")
                continue
            if not self._hold_over(reason):
                since = None
                continue
            since = since or time.perf_counter()
            if time.perf_counter() - since >= HOLD_SETTLE[reason]:
                with self._lock:
                    if self._pause_reason != reason:
                        continue
                    self._pause_evt.clear()
                    self._pause_reason = "user"
                return "auto"

    def _run(self, text, profile, options, countdown, focus_guard, keep_target, input_method, require_target, seed):
        backend = self.backend
        keep = bool(keep_target and focus_guard and backend.supports_focus)
        self._target, self._bg, self._no_bg, self._lock_key = None, None, "unsupported", ""
        try:
            plan = build_plan(text, profile, options, random.Random(seed))
            with self._lock:
                self._plan = plan
                self._snap.total_units = len(plan.units)
                self._snap.total_steps = len(plan.steps)
                self._snap.remaining_seconds = plan.total_time
            if not plan.steps:
                self._update(state=DONE, message="Nothing to type.")
                return
            backend.set_input_method(input_method)
            steps = plan.steps
            idx = 0
            need_target = True
            restart = False
            first_delay = countdown
            route = None
            last_press = last_due = 0.0
            while idx < len(steps):
                try:
                    if need_target:
                        self._countdown(first_delay)
                        target = self._acquire_target(require_target)
                        self._target = target
                        self._bg = backend.background_target(target) if keep and target else None
                        self._no_bg = "unsupported"
                        self._lock_key = backend.title_key(target) if target else ""
                        title = backend.window_title(target) if target else ""
                        if len(title) > 38:
                            title = title[:37] + "…"
                        self._typing_message = f"Typing into “{title}”" if title else "Typing…"
                        self._update(target_title=title)
                        need_target, restart = False, True
                    if restart:  # (re)starting: count the time, go now instead of catching up
                        self._begin_active()
                        self._update(state=TYPING, countdown=0, message=self._typing_message)
                        route = None
                        last_press = last_due = time.perf_counter() - steps[idx].delay
                        restart = False
                    step = steps[idx]
                    # Follow the plan's own timeline so small oversleeps don't add up; after a
                    # late key, catch up gently (no gap shorter than half the planned one).
                    due = max(last_due + step.delay, last_press + 0.5 * step.delay)
                    self._wait_until(due)
                    new_route = self._choose_route(focus_guard, keep)
                    if new_route == FRONT:
                        if self._wait_modifiers():
                            continue  # that took a while: check where the key should go again
                        if self._bg is not None:
                            self._bg.remember_focus()  # the field to keep typing into later
                    if new_route != route:
                        route = new_route
                        where = " in the background" if route == BACKGROUND else ""
                        self._update(state=TYPING, countdown=0, message=self._typing_message + where)
                    last_press = time.perf_counter()
                    # a long hold-up (modifier keys held) restarts the timeline instead of rushing
                    last_due = last_press if last_press - due > 0.25 else due
                    if route == BACKGROUND:
                        try:
                            if step.kind == TEXT:
                                self._bg.type_text(step.value, step.hold)
                            else:
                                self._bg.press_key(step.value, step.hold)
                        except BackgroundBlocked:
                            log.info("background typing refused by %r", self._typing_message)
                            self._bg, self._no_bg = None, "blocked"
                            continue  # not typed: the next round holds until the user is back
                    elif step.kind == TEXT:
                        backend.type_text(step.value, step.hold)
                    else:
                        backend.press_key(step.value, step.hold)
                    idx += 1
                    with self._lock:
                        self._snap.pos = step.pos
                        self._snap.steps_done = idx
                        self._snap.remaining_seconds = plan.remaining_after(idx)
                        if idx == plan.text_steps:
                            self._snap.typed_seconds = self._active_seconds()
                except _Pause:
                    self._end_active()
                    backend.release_all()
                    source = self._wait_while_paused()
                    if source == "auto":
                        restart = True
                    else:
                        first_delay = countdown if source == "button" else 0.0
                        need_target = True
            self._end_active()
            active = self._snap.typed_seconds or self._active_seconds()
            wpm = len(plan.units) / 5.0 / (active / 60.0) if active > 0 else 0.0
            sent = ", then Enter" if plan.final_enter else ""
            self._update(
                state=DONE,
                remaining_seconds=0.0,
                message=f"Done: {len(plan.units):,} characters in {fmt_duration(active)} ({wpm:.0f} WPM){sent}.",
            )
        except _Stop:
            self._end_active()
            self._update(state=STOPPED, countdown=0, message="Stopped.")
        except InputError as exc:
            self._end_active()
            self._update(state=ERROR, countdown=0, message=str(exc))
        except Exception as exc:  # keep the app alive and tell the user
            log.exception("typing failed")
            self._end_active()
            self._update(state=ERROR, countdown=0, message=f"Unexpected error: {exc}")
        finally:
            backend.release_all()
