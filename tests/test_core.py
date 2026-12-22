import random
import statistics
import sys
import time

import pytest

from human_typer import hotkeys as hk
from human_typer import settings as settings_mod
from human_typer.backends import RecordingBackend
from human_typer.engine import DONE, PAUSED, STOPPED, TYPING, TypingEngine
from human_typer.planner import (
    KEY, TEXT, TextOptions, TypingProfile, build_plan, estimate, prepare_units,
)
from human_typer.text_units import split_graphemes

SAMPLE = (
    "Hello, world! The quick brown fox jumps over the lazy dog.\n\n"
    "Ação, naïve café, é, Ünïcödé, 中文, 日本語, 한국어, ✓ 😀 👍🏽 🇧🇷 👨‍👩‍👧 1️⃣\n"
    "\tIndented line with a tab; numbers 3.14 and (parentheses) \"quotes\" — dashes.\r\n"
    "Last line? Yes!"
)


def replay(plan) -> str:
    """Apply the plan's keystrokes to a list, like a text field would."""
    screen: list[str] = []
    for step in plan.steps:
        if step.kind == TEXT:
            screen.append(step.value)
        elif step.value == "backspace":
            screen.pop()
        elif step.value in ("enter", "shift+enter", "ctrl+enter"):
            screen.append("\n")
        elif step.value == "tab":
            screen.append("\t")
    return "".join(screen)


# ----- grapheme clusters ---------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("abc", ["a", "b", "c"]),
        ("éx", ["é", "x"]),
        ("🇧🇷🇦🇷", ["🇧🇷", "🇦🇷"]),
        ("👨‍👩‍👧!", ["👨‍👩‍👧", "!"]),
        ("👍🏽", ["👍🏽"]),
        ("1️⃣", ["1️⃣"]),
        ("a\r\nb", ["a", "\r\n", "b"]),
        ("각", ["각"]),  # Hangul jamo -> one syllable
        ("🏴󠁧󠁢󠁥󠁮󠁧󠁿x", ["🏴󠁧󠁢󠁥󠁮󠁧󠁿", "x"]),
    ],
)
def test_graphemes(text, expected):
    assert split_graphemes(text) == expected
    assert "".join(split_graphemes(text)) == text


def test_prepare_units_options():
    units = prepare_units("a\r\n\tb\x07c﻿", TextOptions(tab_mode="spaces"))
    assert [u.text for u in units] == ["a", "\n", " ", " ", " ", " ", "b", "c"]
    units = prepare_units("x\n    y\n\tz", TextOptions(skip_indent=True))
    assert "".join(u.text for u in units) == "x\ny\nz"
    # src_end points back into the original text
    text = "ab😀c"
    units = prepare_units(text)
    assert [text[: u.src_end] for u in units] == ["a", "ab", "ab😀", "ab😀c"]


# ----- the plan ---------------------------------------------------------------------------

@pytest.mark.parametrize("typos", [False, True])
@pytest.mark.parametrize("seed", range(8))
def test_plan_reproduces_text(typos, seed):
    profile = TypingProfile(wpm=70, typos_enabled=typos, typo_rate=0.08)
    plan = build_plan(SAMPLE, profile, TextOptions(), random.Random(seed))
    expected = "".join(u.text for u in plan.units)
    assert replay(plan) == expected
    assert plan.steps[0].delay == 0
    positions = [s.pos for s in plan.steps]
    assert positions == sorted(positions), "progress never goes backwards"
    assert positions[-1] == len(plan.units)
    for a, b in zip(plan.steps, plan.steps[1:]):
        assert a.hold < b.delay, "a key is released before the next one is pressed"
    if typos:
        assert any(s.value == "backspace" for s in plan.steps)


def test_typos_only_erase_simple_characters():
    profile = TypingProfile(typos_enabled=True, typo_rate=0.3)
    for seed in range(20):
        plan = build_plan(SAMPLE, profile, TextOptions(), random.Random(seed))
        screen: list[str] = []
        for step in plan.steps:
            if step.value == "backspace":
                removed = screen.pop()
                assert len(removed) == 1 and ord(removed) < 0x2000 and not removed.isspace()
            elif step.kind == TEXT:
                screen.append(step.value)
            else:
                screen.append("\n" if "enter" in step.value else "\t")


@pytest.mark.parametrize("mode, key", [("enter", "enter"), ("shift_enter", "shift+enter"),
                                       ("ctrl_enter", "ctrl+enter")])
def test_newline_and_tab_keys(mode, key):
    plan = build_plan("a\nb\tc", TypingProfile(), TextOptions(newline_mode=mode))
    assert [(s.kind, s.value) for s in plan.steps] == [
        (TEXT, "a"), (KEY, key), (TEXT, "b"), (KEY, "tab"), (TEXT, "c"),
    ]
    final = build_plan("a\nb", TypingProfile(), TextOptions(newline_mode=mode, enter_at_end=True))
    assert final.steps[-1].value == "enter"  # sending stays plain Enter


def test_enter_at_end():
    options = TextOptions(newline_mode="shift_enter", enter_at_end=True)
    plan = build_plan("Hi there\nsee you\n\n  ", TypingProfile(), options, random.Random(1))
    # trailing line breaks and spaces give way to one plain Enter, even with Shift+Enter line breaks
    assert "".join(u.text for u in plan.units) == "Hi there\nsee you"
    assert [(s.kind, s.value) for s in plan.steps[-2:]] == [(TEXT, "u"), (KEY, "enter")]
    assert replay(plan) == "Hi there\nsee you\n"
    assert plan.final_enter and plan.text_steps == len(plan.steps) - 1
    assert plan.steps[-1].pos == len(plan.units)
    assert plan.steps[-1].delay > 0.2              # a short look at the text before sending
    off = build_plan("Hi there\n", TypingProfile(), TextOptions(), random.Random(1))
    assert replay(off) == "Hi there\n" and not off.final_enter
    assert build_plan(" \n ", TypingProfile(), TextOptions(enter_at_end=True)).steps == []
    # the Enter comes on top of the typing speed instead of speeding the text up
    for wpm in (40, 90):
        plan = build_plan("ok, see you tomorrow at nine", TypingProfile(wpm=wpm),
                          TextOptions(enter_at_end=True), random.Random(2))
        assert plan.effective_wpm == pytest.approx(wpm, rel=0.05)
        assert plan.total_time > plan.text_time


PROSE = (
    "Most of the time we write in short bursts, stopping now and then to think about what comes "
    "next. A sentence or two flows out quickly, then the hands rest while the mind catches up. "
    "That rhythm is what makes typing look human, and it is what this program tries to copy.\n\n"
)


@pytest.mark.parametrize("wpm", [20, 45, 65, 100, 160, 220])
def test_speed_matches_wpm(wpm):
    profile = TypingProfile(wpm=wpm)
    if wpm > 200:  # very fast typists pause less; the defaults would cap the speed
        profile = TypingProfile(wpm=wpm, word_pause_ms=40, sentence_pause_ms=300, paragraph_pause_ms=600)
    plan = build_plan(PROSE * 5, profile, TextOptions(), random.Random(1))
    assert plan.effective_wpm == pytest.approx(wpm, rel=0.05)
    assert plan.speed_scale > 0.45


def test_long_pauses_cap_the_speed_instead_of_rushing_keys():
    profile = TypingProfile(wpm=200, sentence_pause_ms=3000, paragraph_pause_ms=5000, word_pause_ms=600)
    plan = build_plan(SAMPLE * 3, profile, TextOptions(), random.Random(2))
    assert plan.speed_scale == pytest.approx(0.45)
    assert plan.effective_wpm < 200
    est = estimate(SAMPLE * 3, profile, TextOptions())
    assert est.wpm < 190


def test_rhythm_is_human_like():
    text = "the quick brown fox jumps over the lazy dog " * 30
    plan = build_plan(text, TypingProfile(wpm=60, variability=0.4), TextOptions(), random.Random(3))
    gaps = [s.delay for s in plan.steps[1:]]
    cv = statistics.pstdev(gaps) / statistics.mean(gaps)
    assert 0.3 < cv < 1.5, cv  # neither robotic nor chaotic
    flat = build_plan(text, TypingProfile(wpm=60, variability=0, rhythm_drift=0,
                                          word_pause_ms=0), TextOptions(), random.Random(3))
    flat_gaps = [s.delay for s in flat.steps[1:]]
    assert statistics.pstdev(flat_gaps) / statistics.mean(flat_gaps) < cv
    # pauses after sentences are longer than between words
    sentence = build_plan("One. Two three. Four five. Six seven. Eight. " * 10,
                          TypingProfile(variability=0.1), TextOptions(), random.Random(4))
    units = [u.text for u in sentence.units]
    after_sentence, after_word = [], []
    for i in range(2, len(units)):
        if units[i - 1] == " " and units[i].isalpha():
            (after_sentence if units[i - 2] == "." else after_word).append(sentence.steps[i].delay)
    assert statistics.mean(after_sentence) > 2 * statistics.mean(after_word)


def test_estimate_close_to_plan():
    text = SAMPLE * 20
    est = estimate(text, TypingProfile(wpm=65), TextOptions())
    plan = build_plan(text, TypingProfile(wpm=65), TextOptions(), random.Random(9))
    assert est.units == len(plan.units)
    assert est.seconds == pytest.approx(plan.total_time, rel=0.08)


def test_empty_text():
    plan = build_plan("", TypingProfile(), TextOptions())
    assert plan.steps == [] and plan.total_time == 0
    assert estimate("   ", TypingProfile(), TextOptions()).units == 3


# ----- hotkeys --------------------------------------------------------------------------------

def test_parse_and_format_hotkeys():
    assert str(hk.parse_hotkey("ctrl + alt + f8")) == "Ctrl+Alt+F8"
    assert str(hk.parse_hotkey("Shift+Win+pgup")) == "Shift+Win+PageUp"
    assert str(hk.parse_hotkey("scroll_lock")) == "ScrollLock"
    with pytest.raises(ValueError):
        hk.parse_hotkey("Ctrl+Alt")
    with pytest.raises(ValueError):
        hk.parse_hotkey("Ctrl+Banana")
    with pytest.raises(ValueError):
        hk.parse_hotkey("A+B")


def test_hotkey_validation():
    assert hk.problem_with(hk.parse_hotkey("F6")) is None
    assert hk.problem_with(hk.parse_hotkey("Ctrl+Shift+S")) is None
    assert hk.problem_with(hk.parse_hotkey("S"))
    assert hk.problem_with(hk.parse_hotkey("Shift+S"))
    assert hk.problem_with(hk.parse_hotkey("Space"))
    problems = hk.check_bindings({"start": "F6", "pause": "f6", "stop": "Q"})
    assert set(problems) == {"pause", "stop"}
    assert hk.check_bindings(hk.DEFAULTS) == {}


def test_hotkey_conversions():
    assert hk.to_pynput(hk.parse_hotkey("Ctrl+Alt+F8")) == "<ctrl>+<alt>+<f8>"
    if sys.platform == "win32":
        assert hk.to_windows(hk.parse_hotkey("Ctrl+Alt+F8")) == (0x2 | 0x1, 0x77)
        assert hk.to_windows(hk.parse_hotkey("Win+K")) == (0x8, ord("K"))


# ----- settings ---------------------------------------------------------------------------------

def test_settings_roundtrip_and_cleanup(tmp_path):
    path = tmp_path / "settings.json"
    s = settings_mod.Settings(wpm=90, typos=True, newline_mode="ctrl_enter")
    settings_mod.save(s, path)
    assert settings_mod.load(path) == s
    path.write_text('{"wpm": 9999, "newline_mode": "bogus", "typos": "yes", "unknown": 1}', encoding="utf-8")
    loaded = settings_mod.load(path)
    assert loaded.wpm == 250 and loaded.newline_mode == "enter" and loaded.typos is True
    path.write_text("not json", encoding="utf-8")
    assert settings_mod.load(path) == settings_mod.Settings()
    assert settings_mod.Settings(enter_at_end=True).text_options().enter_at_end is True
    profile = settings_mod.Settings(variation_pct=50, typo_pct=4).profile()
    assert profile.variability == 0.5 and profile.typo_rate == 0.04


def test_real_keys_are_the_default_also_for_older_settings(tmp_path):
    path = tmp_path / "settings.json"
    assert settings_mod.Settings().input_method == "keys"
    # older versions saved their default, Unicode, for everyone: that becomes real keys once
    path.write_text('{"wpm": 70, "input_method": "unicode"}', encoding="utf-8")
    assert settings_mod.load(path).input_method == "keys"
    # a choice saved by this version stays
    settings_mod.save(settings_mod.Settings(input_method="unicode"), path)
    assert settings_mod.load(path).input_method == "unicode"
    path.write_text("[1, 2]", encoding="utf-8")
    assert settings_mod.load(path) == settings_mod.Settings()


# ----- engine -------------------------------------------------------------------------------------

def wait_for(engine, states, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        snap = engine.snapshot()
        if snap.state in states:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"engine stuck in {engine.snapshot().state}")


def test_engine_types_everything():
    backend = RecordingBackend()
    engine = TypingEngine(backend)
    text = "Hi there! 😀 Ação.\nNew line, with typos maybe."
    profile = TypingProfile(wpm=900, typos_enabled=True, typo_rate=0.2, sentence_pause_ms=0,
                            paragraph_pause_ms=0, word_pause_ms=0, thinking_chance=0)
    assert engine.start(text, profile, TextOptions(), countdown=0, seed=5)
    snap = wait_for(engine, {DONE})
    assert backend.text == text
    assert snap.pos == snap.total_units == len(prepare_units(text))
    assert "Done" in snap.message


def test_engine_presses_enter_when_done():
    backend = RecordingBackend()
    engine = TypingEngine(backend)
    profile = TypingProfile(wpm=900, sentence_pause_ms=0, paragraph_pause_ms=0, word_pause_ms=0,
                            thinking_chance=0)
    assert engine.start("See you soon!\n", profile, TextOptions(enter_at_end=True), countdown=0, seed=5)
    snap = wait_for(engine, {DONE})
    assert backend.text == "See you soon!\n"
    assert [e[1:] for e in backend.events[-2:]] == [("text", "!"), ("key", "enter")]
    assert "then Enter" in snap.message
    assert 0 < snap.typed_seconds < snap.active_seconds


def test_engine_pause_resume_stop():
    backend = RecordingBackend()
    engine = TypingEngine(backend)
    text = "abcdefghij" * 20
    profile = TypingProfile(wpm=300, word_pause_ms=0, thinking_chance=0)
    engine.start(text, profile, TextOptions(), countdown=0, seed=1)
    wait_for(engine, {TYPING})
    time.sleep(0.2)
    assert engine.pause()
    snap = wait_for(engine, {PAUSED})
    typed = len(backend.text)
    time.sleep(0.3)
    assert len(backend.text) == typed, "nothing is typed while paused"
    assert 0 < snap.pos < len(text)
    assert engine.toggle_pause("hotkey")
    wait_for(engine, {TYPING})
    time.sleep(0.15)
    assert len(backend.text) > typed
    engine.stop()
    snap = wait_for(engine, {STOPPED})
    assert backend.text == text[: len(backend.text)]
    assert not engine.busy
    # a new run can start after stopping
    assert engine.start("ok", profile, TextOptions(), countdown=0)
    wait_for(engine, {DONE})


def test_engine_countdown_can_be_stopped():
    engine = TypingEngine(RecordingBackend())
    engine.start("text", TypingProfile(), TextOptions(), countdown=5)
    time.sleep(0.2)
    assert engine.snapshot().countdown in (4, 5)
    engine.stop()
    wait_for(engine, {STOPPED}, timeout=1)
