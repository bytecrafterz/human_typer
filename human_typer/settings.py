"""User settings, stored as JSON next to the log file."""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .hotkeys import DEFAULTS as HOTKEY_DEFAULTS
from .planner import TextOptions, TypingProfile

log = logging.getLogger(__name__)

CHOICES = {
    "input_method": ("unicode", "keys"),
    "newline_mode": ("enter", "shift_enter", "ctrl_enter"),
    "tab_mode": ("tab", "spaces"),
    "away_mode": ("keep", "pause"),
}

# (min, max) for numeric settings; values are clamped on load
LIMITS = {
    "wpm": (10, 250),
    "variation_pct": (0, 100),
    "drift_pct": (0, 100),
    "word_pause_ms": (0, 600),
    "comma_pause_ms": (0, 1500),
    "sentence_pause_ms": (0, 3000),
    "paragraph_pause_ms": (0, 5000),
    "thinking_pct": (0, 15),
    "thinking_max_s": (0.5, 8),
    "typo_pct": (0.5, 8),
    "start_delay_s": (0, 10),
}


@dataclass
class Settings:
    wpm: int = 65
    variation_pct: int = 40
    drift_pct: int = 35
    word_pause_ms: int = 90
    comma_pause_ms: int = 300
    sentence_pause_ms: int = 700
    paragraph_pause_ms: int = 1400
    thinking_pct: float = 3.0
    thinking_max_s: float = 2.5
    typos: bool = False
    typo_pct: float = 2.0
    input_method: str = "keys"    # real key presses; "unicode" sends the characters only
    newline_mode: str = "enter"
    tab_mode: str = "tab"
    skip_indent: bool = False
    enter_at_end: bool = False    # press Enter after the last character
    start_delay_s: int = 3
    away_mode: str = "keep"       # when you switch windows: keep typing into the field, or pause
    minimize_on_start: bool = False
    always_on_top: bool = False   # the pin button
    compact: bool = False         # only the gauges and the controls
    hotkey_start: str = HOTKEY_DEFAULTS["start"]
    hotkey_pause: str = HOTKEY_DEFAULTS["pause"]
    hotkey_stop: str = HOTKEY_DEFAULTS["stop"]
    geometry: str = ""
    settings_format: int = 2      # 1 (no field): saved when Unicode was the default

    def hotkeys(self) -> dict[str, str]:
        return {"start": self.hotkey_start, "pause": self.hotkey_pause, "stop": self.hotkey_stop}

    def profile(self) -> TypingProfile:
        return TypingProfile(
            wpm=self.wpm,
            variability=self.variation_pct / 100.0,
            rhythm_drift=self.drift_pct / 100.0,
            word_pause_ms=self.word_pause_ms,
            punctuation_pause_ms=self.comma_pause_ms,
            sentence_pause_ms=self.sentence_pause_ms,
            paragraph_pause_ms=self.paragraph_pause_ms,
            thinking_chance=self.thinking_pct / 100.0,
            thinking_max_s=self.thinking_max_s,
            typos_enabled=self.typos,
            typo_rate=self.typo_pct / 100.0,
        )

    def text_options(self) -> TextOptions:
        return TextOptions(
            newline_mode=self.newline_mode,
            tab_mode=self.tab_mode,
            skip_indent=self.skip_indent,
            enter_at_end=self.enter_at_end,
        )


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "HumanTyper"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "HumanTyper"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "human-typer"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def coerce(name: str, value, default):
    """Convert a stored or widget value to the setting's type, within limits."""
    kind = type(default)
    if kind is bool:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if kind in (int, float):
        number = kind(round(float(value))) if kind is int else round(float(value), 2)
        low, high = LIMITS.get(name, (None, None))
        if low is not None:
            number = kind(min(max(number, low), high))
        return number
    value = str(value)
    if name in CHOICES and value not in CHOICES[name]:
        return default
    return value


def load(path: Path | None = None) -> Settings:
    path = path or settings_path()
    settings = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return settings
    except (OSError, ValueError):
        log.warning("could not read %s, using defaults", path, exc_info=True)
        return settings
    if not isinstance(data, dict):
        return settings
    if "settings_format" not in data and data.get("input_method") == "unicode":
        # every older file stored the old default, Unicode: real key presses are the default now
        data["input_method"] = "keys"
    data.pop("settings_format", None)  # files are always saved in the current format
    for f in fields(Settings):
        if f.name in data:
            default = getattr(settings, f.name)
            try:
                setattr(settings, f.name, coerce(f.name, data[f.name], default))
            except (TypeError, ValueError):
                pass
    return settings


def save(settings: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        log.warning("could not save settings to %s", path, exc_info=True)
