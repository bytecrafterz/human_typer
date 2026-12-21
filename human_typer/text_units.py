"""Split text into the characters a person sees (grapheme clusters).

Sending "é" written as e + combining accent, a flag, or a family emoji as one
keystroke stops the target app from briefly showing half-built characters.
This is a compact approximation of Unicode's extended grapheme cluster rules
(UAX #29). It covers combining marks, emoji modifiers, ZWJ sequences, flags,
keycaps, variation selectors and Hangul jamo, and needs no extra packages.
"""

from __future__ import annotations

import unicodedata
from typing import Iterator

ZWJ = "‍"

_HANGUL_NEXT = {
    "L": {"L", "V", "LV", "LVT"},
    "LV": {"V", "T"},
    "V": {"V", "T"},
    "LVT": {"T"},
    "T": {"T"},
}


def _is_extend(ch: str) -> bool:
    cp = ord(ch)
    if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:  # variation selectors
        return True
    if 0x1F3FB <= cp <= 0x1F3FF:  # skin tone modifiers
        return True
    if 0xE0020 <= cp <= 0xE007F:  # tag characters (regional flags such as England)
        return True
    return unicodedata.category(ch) in ("Mn", "Me", "Mc")


def _is_regional_indicator(ch: str) -> bool:
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def _hangul_type(ch: str) -> str | None:
    cp = ord(ch)
    if 0x1100 <= cp <= 0x115F or 0xA960 <= cp <= 0xA97C:
        return "L"
    if 0x1160 <= cp <= 0x11A7 or 0xD7B0 <= cp <= 0xD7C6:
        return "V"
    if 0x11A8 <= cp <= 0x11FF or 0xD7CB <= cp <= 0xD7FB:
        return "T"
    if 0xAC00 <= cp <= 0xD7A3:
        return "LV" if (cp - 0xAC00) % 28 == 0 else "LVT"
    return None


def _joins_after_zwj(ch: str) -> bool:
    return not ch.isspace() and unicodedata.category(ch) != "Cc"


def iter_graphemes(text: str) -> Iterator[tuple[int, str]]:
    """Yield (start_index, cluster) for each user-perceived character."""
    n = len(text)
    i = 0
    while i < n:
        start = i
        ch = text[i]
        i += 1
        if ch == "\r":
            if i < n and text[i] == "\n":
                i += 1
            yield start, text[start:i]
            continue
        if unicodedata.category(ch) == "Cc":  # \n, \t and other controls stand alone
            yield start, ch
            continue
        if _is_regional_indicator(ch):
            if i < n and _is_regional_indicator(text[i]):
                i += 1
        else:
            kind = _hangul_type(ch)
            while kind and i < n:
                nxt = _hangul_type(text[i])
                if nxt not in _HANGUL_NEXT[kind]:
                    break
                kind = nxt
                i += 1
        while i < n:
            c = text[i]
            if c == ZWJ:
                i += 1
                if i < n and _joins_after_zwj(text[i]):
                    i += 1
                continue
            if _is_extend(c):
                i += 1
                continue
            break
        yield start, text[start:i]


def split_graphemes(text: str) -> list[str]:
    return [g for _, g in iter_graphemes(text)]
