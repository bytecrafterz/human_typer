"""Turn text into a timed list of keystrokes that reads like a person typing.

The whole run is planned before the first key is pressed. That gives an exact
time estimate and keeps the typing thread simple: it only waits and presses.

Timing model, in short:
* Every key gets a base interval from the WPM setting (1 word = 5 characters).
* That interval is shaped by what is typed: common letter pairs and alternating
  hands are quicker, the same finger twice, Shift, digits and symbols slower.
* Random variation is log-normal (always positive, with an occasional long gap),
  plus a slow "rhythm drift" so the speed wanders over time like a real typist.
* Extra pauses come before the next word: short after a space, longer after
  commas, sentences and paragraphs, and now and then a longer "thinking" pause.
* Optional typos: a neighbouring key, swapped letters or a doubled letter,
  noticed a few keys later and fixed with Backspace.
* Finally the key intervals are scaled so the whole run, pauses included,
  comes out at the chosen WPM (within limits, so pauses can't make keys absurdly fast).
"""

from __future__ import annotations

import math
import random
import unicodedata
from dataclasses import dataclass

from .text_units import iter_graphemes

CHARS_PER_WORD = 5
TEXT, KEY = "text", "key"

MIN_SCALE, MAX_SCALE = 0.45, 1.8  # how far key intervals may be stretched to hit the WPM
MIN_DELAY = 0.012                 # never press two keys closer than this (seconds)

SENTENCE_END = frozenset(".!?…。！？")
CLAUSE_END = frozenset(",;:、，；：—–")
CLOSERS = frozenset("\"')]}»”’›")
LINE_BREAKS = frozenset({"\r\n", "\r", "\n", " ", " ", "\x85", "\x0b", "\x0c"})

_UNSHIFTED = dict(zip("~!@#$%^&*()_+{}|:\"<>?", "`1234567890-=[]\\;',./"))
_SHIFTED_SYMBOLS = frozenset(_UNSHIFTED)
_FINGER_KEYS = {
    0: "`1qaz", 1: "2wsx", 2: "3edc", 3: "45rtfgvb",       # left hand
    6: "67yuhjnm", 7: "8ik,", 8: "9ol.", 9: "0p;/-=[]'\\",  # right hand
}
FINGER = {key: finger for finger, keys in _FINGER_KEYS.items() for key in keys}
COMMON_BIGRAMS = frozenset(
    "th he in er an re on at en nd ti es or te of ed is it al ar st to nt ng se ha as ou "
    "io le ve co me de hi ri ro ic ne ea ra ce li ch ll be ma si om ur qu ue os do da la el".split()
)
NEIGHBORS = {
    "q": "wa", "w": "qeas", "e": "wrsd", "r": "etdf", "t": "ryfg", "y": "tugh", "u": "yihj",
    "i": "uojk", "o": "ipkl", "p": "ol", "a": "qwsz", "s": "awedxz", "d": "serfcx",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujnb", "j": "huikmn", "k": "jiolm", "l": "kop",
    "z": "asx", "x": "zsdc", "c": "xdfv", "v": "cfgb", "b": "vghn", "n": "bhjm", "m": "njk",
}


@dataclass
class TypingProfile:
    """How the person types. Fractions are 0..1, pauses in milliseconds."""

    wpm: float = 65.0
    variability: float = 0.4
    rhythm_drift: float = 0.35
    word_pause_ms: float = 90.0
    punctuation_pause_ms: float = 300.0
    sentence_pause_ms: float = 700.0
    paragraph_pause_ms: float = 1400.0
    thinking_chance: float = 0.03   # chance per word of a longer pause
    thinking_max_s: float = 2.5
    typos_enabled: bool = False
    typo_rate: float = 0.02         # chance per letter


NEWLINE_KEYS = {"enter": "enter", "shift_enter": "shift+enter", "ctrl_enter": "ctrl+enter"}


@dataclass
class TextOptions:
    """How special characters are sent."""

    newline_mode: str = "enter"   # "enter", "shift_enter" or "ctrl_enter" (chat apps where Enter sends)
    tab_mode: str = "tab"         # "tab" or "spaces"
    tab_width: int = 4
    skip_indent: bool = False     # drop indentation after line breaks (editors that auto-indent)
    enter_at_end: bool = False    # press Enter once the text is typed (to send a chat message)


@dataclass(frozen=True, slots=True)
class Unit:
    """One character as typed, and where it ends in the original text."""

    text: str
    src_end: int


@dataclass(slots=True)
class Step:
    kind: str     # TEXT or KEY
    value: str    # the character(s), or a key name: enter, shift+enter, ctrl+enter, tab, backspace
    delay: float  # seconds from the previous key press to this one
    hold: float   # seconds the key stays down
    pos: int      # characters of the text correctly on screen after this step


@dataclass
class Plan:
    units: list[Unit]
    steps: list[Step]
    elapsed_at: list[float]  # time of each key press, from the first one
    total_time: float
    target_wpm: float
    speed_scale: float
    final_enter: bool = False  # the last step is the Enter pressed after the text (not part of it)

    @property
    def text_steps(self) -> int:
        """Steps that type the text itself, without the final Enter."""
        return len(self.steps) - (1 if self.final_enter else 0)

    @property
    def text_time(self) -> float:
        """Seconds until the last character of the text is typed (the final Enter left out)."""
        n = self.text_steps
        if n <= 0:
            return 0.0
        if n == len(self.steps):
            return self.total_time
        return self.elapsed_at[n - 1] + self.steps[n - 1].hold

    @property
    def effective_wpm(self) -> float:
        if self.text_time <= 0:
            return 0.0
        return len(self.units) / CHARS_PER_WORD / (self.text_time / 60.0)

    def remaining_after(self, steps_done: int) -> float:
        if steps_done <= 0:
            return self.total_time
        if steps_done >= len(self.steps):
            return 0.0
        return max(0.0, self.total_time - self.elapsed_at[steps_done - 1])


@dataclass
class Estimate:
    units: int
    seconds: float
    wpm: float


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def prepare_units(text: str, options: TextOptions | None = None) -> list[Unit]:
    """Split text into typeable characters, applying the newline/tab/indent options."""
    opts = options or TextOptions()
    units: list[Unit] = []
    line_start = True
    for start, g in iter_graphemes(text):
        end = start + len(g)
        if g in LINE_BREAKS:
            units.append(Unit("\n", end))
            line_start = True
            continue
        if g == "\t":
            if opts.skip_indent and line_start:
                continue
            if opts.tab_mode == "spaces":
                units.extend(Unit(" ", end) for _ in range(max(1, opts.tab_width)))
            else:
                units.append(Unit("\t", end))
            continue
        if g == " " and opts.skip_indent and line_start:
            continue
        if g[0] == "﻿" or (len(g) == 1 and unicodedata.category(g) == "Cc"):
            continue  # invisible control characters would act as shortcuts in the target app
        units.append(Unit(g, end))
        line_start = False
    if opts.enter_at_end:
        while units and units[-1].text in (" ", "\t", "\n"):
            units.pop()  # the final Enter replaces trailing line breaks; trailing spaces go too
    return units


def char_factor(prev: str, cur: str) -> float:
    """Relative effort of typing `cur` right after `prev` (1.0 = an ordinary letter)."""
    if cur == " ":
        f = 0.85
    elif cur == "\n":
        f = 1.35
    elif cur == "\t":
        f = 1.2
    elif len(cur) > 1 or ord(cur) > 0x7E:
        f = 1.3 if cur.isalpha() else 1.6  # accented letters, then emoji and other symbols
    elif cur.isalpha():
        f = (1.1 if prev.isupper() else 1.35) if cur.isupper() else 1.0
    elif cur.isdigit():
        f = 1.05 if prev.isdigit() else 1.25
    elif cur in _SHIFTED_SYMBOLS:
        f = 1.45
    else:
        f = 1.15
    if len(prev) == 1 and len(cur) == 1:
        a, b = prev.lower(), cur.lower()
        fa = FINGER.get(_UNSHIFTED.get(a, a))
        fb = FINGER.get(_UNSHIFTED.get(b, b))
        if a == b and a.isalnum():
            f *= 0.82
        elif a + b in COMMON_BIGRAMS:
            f *= 0.78
        elif fa is not None and fb is not None:
            if fa == fb:
                f *= 1.3
            elif (fa < 5) != (fb < 5):
                f *= 0.88
    return f


def _is_ascii_letter(ch: str) -> bool:
    return len(ch) == 1 and ch.lower() in NEIGHBORS


def _safe_to_erase(ch: str) -> bool:
    """Characters that one Backspace removes cleanly in every app."""
    return (
        len(ch) == 1
        and ord(ch) < 0x2000
        and not ch.isspace()
        and unicodedata.category(ch)[0] in "LNP"
    )


class _Builder:
    def __init__(self, profile: TypingProfile, options: TextOptions, rng: random.Random, nominal: float):
        self.p = profile
        self.o = options
        self.rng = rng
        self.nominal = nominal
        self.var = _clamp(profile.variability, 0.0, 1.0)
        self.sigma = 0.06 + 0.5 * self.var
        self.drift_sd = 0.035 * _clamp(profile.rhythm_drift, 0.0, 1.0)
        self.drift = 0.0
        self.kinds: list[str] = []
        self.values: list[str] = []
        self.keys: list[float] = []    # rhythm part of each interval (gets scaled)
        self.pauses: list[float] = []  # pause part of each interval (kept as is)
        self.pos: list[int] = []
        self.tail = 0                  # steps at the end left out of the speed calibration

    def vary(self, mean: float, sigma: float = 0.35) -> float:
        """Log-normal sample with the given mean."""
        return mean * math.exp(self.rng.gauss(-0.5 * sigma * sigma, sigma))

    def _noise(self) -> float:
        rng = self.rng
        m = math.exp(rng.gauss(-0.5 * self.sigma * self.sigma, self.sigma))
        if rng.random() < 0.02 * self.var:
            m *= rng.uniform(1.6, 2.8)  # a brief hesitation inside a word
        self.drift = _clamp(self.drift * 0.985 + rng.gauss(0.0, self.drift_sd), -0.5, 0.5)
        return m * math.exp(self.drift)

    def press(self, kind: str, value: str, factor: float, pause: float, pos: int) -> None:
        self.kinds.append(kind)
        self.values.append(value)
        self.keys.append(self.nominal * factor * self._noise())
        self.pauses.append(pause)
        self.pos.append(pos)

    def type_unit(self, unit: str, prev: str, pause: float, pos: int) -> None:
        factor = char_factor(prev, unit)
        if unit == "\n":
            key = NEWLINE_KEYS.get(self.o.newline_mode, "enter")
            self.press(KEY, key, factor, pause, pos)
        elif unit == "\t":
            self.press(KEY, "tab", factor, pause, pos)
        else:
            self.press(TEXT, unit, factor, pause, pos)

    def pause_before(self, units: list[Unit], i: int) -> float:
        """Extra pause before the first letter of a word, based on what came before it."""
        if units[i].text.isspace() or not units[i - 1].text.isspace():
            return 0.0
        j = i - 1
        breaks = 0
        while j >= 0 and units[j].text.isspace():
            if units[j].text == "\n":
                breaks += 1
            j -= 1
        while j >= 0 and units[j].text in CLOSERS:
            j -= 1
        last = units[j].text if j >= 0 else ""
        p = self.p
        if breaks >= 2:
            base = p.paragraph_pause_ms
        elif breaks == 1:
            base = max(p.sentence_pause_ms, 0.6 * p.paragraph_pause_ms)
        elif last in SENTENCE_END:
            base = p.sentence_pause_ms
        elif last in CLAUSE_END:
            base = p.punctuation_pause_ms
        else:
            base = p.word_pause_ms
        pause = self.vary(max(0.0, base) / 1000.0)
        if self.rng.random() < p.thinking_chance:
            pause += self.rng.uniform(0.3, 1.0) * max(0.0, p.thinking_max_s)
        return pause

    def erase(self, count: int, pos: int) -> None:
        notice = self.vary(0.22 + 0.12 * count, 0.4)
        for c in range(count):
            self.press(KEY, "backspace", 1.0 if c == 0 else 0.55, notice if c == 0 else 0.0, pos)

    def typo(self, units: list[Unit], i: int, prev: str, pause: float) -> int:
        """Type units[i] with a mistake, fix it, and return the next index to type."""
        rng = self.rng
        n = len(units)
        u = units[i].text
        nxt = units[i + 1].text if i + 1 < n else ""
        roll = rng.random()
        if roll < 0.2 and _is_ascii_letter(nxt) and nxt.lower() != u.lower():
            # swapped letters, "teh" for "the"
            self.type_unit(nxt, prev, pause, i)
            self.type_unit(u, nxt, 0.0, i)
            self.erase(2, i)
            self.type_unit(u, prev, self.vary(0.12, 0.4), i + 1)
            self.type_unit(nxt, u, 0.0, i + 2)
            return i + 2
        if roll < 0.35:
            # the key bounced and the letter came out twice
            self.type_unit(u, prev, pause, i + 1)
            self.press(TEXT, u, 0.5, 0.0, i + 1)
            self.erase(1, i + 1)
            return i + 1
        # a neighbouring key, maybe a few more letters before noticing
        options = NEIGHBORS[u.lower()]
        wrong = rng.choice(options)
        wrong = wrong.upper() if u.isupper() else wrong
        self.type_unit(wrong, prev, pause, i)
        extra = rng.choices((0, 1, 2, 3), weights=(45, 30, 17, 8))[0]
        last = wrong
        k = i + 1
        while k - i - 1 < extra and k < n and _safe_to_erase(units[k].text):
            self.type_unit(units[k].text, last, 0.0, i)
            last = units[k].text
            k += 1
        self.erase(k - i, i)
        last = prev
        for j in range(i, k):
            t = units[j].text
            self.type_unit(t, last, self.vary(0.12, 0.4) if j == i else 0.0, j + 1)
            last = t
        return k

    def finish(self, units: list[Unit], wpm: float) -> Plan:
        m = len(self.keys)
        if m == 0:
            return Plan(units, [], [], 0.0, wpm, 1.0)
        self.keys[0] = 0.0     # the first key goes as soon as typing starts
        self.pauses[0] = 0.0
        body = m - self.tail
        key_sum = sum(self.keys[:body])
        pause_sum = sum(self.pauses[:body])
        target = len(units) * self.nominal * self.rng.uniform(0.97, 1.03)
        scale = (target - pause_sum) / key_sum if key_sum > 0 else 1.0
        scale = _clamp(scale, MIN_SCALE, MAX_SCALE)
        delays = [0.0] + [
            max(MIN_DELAY, k * (scale if i < body else 1.0) + p)
            for i, (k, p) in enumerate(zip(self.keys[1:], self.pauses[1:]), start=1)
        ]
        hold_mean = 0.065 + 0.12 * min(self.nominal, 0.3)
        steps: list[Step] = []
        elapsed: list[float] = []
        t = 0.0
        for idx in range(m):
            t += delays[idx]
            nxt = delays[idx + 1] if idx + 1 < m else 0.25
            hold = max(0.008, min(self.vary(hold_mean, 0.25), 0.6 * nxt))
            steps.append(Step(self.kinds[idx], self.values[idx], delays[idx], hold, self.pos[idx]))
            elapsed.append(t)
        return Plan(units, steps, elapsed, t + steps[-1].hold, wpm, scale, final_enter=self.tail > 0)


def plan_units(
    units: list[Unit],
    profile: TypingProfile | None = None,
    options: TextOptions | None = None,
    rng: random.Random | None = None,
) -> Plan:
    profile = profile or TypingProfile()
    options = options or TextOptions()
    rng = rng or random.Random()
    wpm = _clamp(float(profile.wpm), 1.0, 1000.0)
    builder = _Builder(profile, options, rng, 60.0 / (wpm * CHARS_PER_WORD))
    typo_rate = _clamp(profile.typo_rate, 0.0, 0.5) if profile.typos_enabled else 0.0
    prev = ""
    i = 0
    n = len(units)
    while i < n:
        u = units[i].text
        pause = builder.pause_before(units, i) if i else 0.0
        if typo_rate and i and _is_ascii_letter(u) and rng.random() < typo_rate:
            i = builder.typo(units, i, prev, pause)
        else:
            builder.type_unit(u, prev, pause, i + 1)
            i += 1
        prev = units[i - 1].text
    if options.enter_at_end and n:
        # a moment to look the text over, then plain Enter (also with Shift/Ctrl+Enter line breaks)
        look = builder.vary(max(0.35, profile.sentence_pause_ms / 1000.0))
        builder.press(KEY, "enter", char_factor(prev, "\n"), look, n)
        builder.tail = 1  # the WPM setting is about the text; this Enter comes on top
    return builder.finish(units, wpm)


def build_plan(
    text: str,
    profile: TypingProfile | None = None,
    options: TextOptions | None = None,
    rng: random.Random | None = None,
) -> Plan:
    return plan_units(prepare_units(text, options), profile, options, rng)


def estimate(
    text: str,
    profile: TypingProfile,
    options: TextOptions,
    max_chars: int = 40_000,
    max_units: int = 5_000,
) -> Estimate:
    """Quick duration estimate; long texts are sampled and extrapolated."""
    sample = text[:max_chars]
    units = prepare_units(sample, options)
    if not units:
        return Estimate(0, 0.0, 0.0)
    total = len(units)
    if len(text) > len(sample):
        total = round(len(units) * len(text) / len(sample))
    plan = plan_units(units[:max_units], profile, options, random.Random(7))
    return Estimate(total, plan.total_time * total / len(plan.units), plan.effective_wpm)
