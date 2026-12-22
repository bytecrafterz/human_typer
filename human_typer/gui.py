"""Human Typer's window: a compact dark widget with gauge tabs (CustomTkinter)."""

from __future__ import annotations

import bisect
import functools
import logging
import math
import os
import queue
import re
import sys
import time
import tkinter as tk
from logging.handlers import RotatingFileHandler
from tkinter import filedialog

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

from . import __version__
from . import hotkeys as hk
from . import settings as settings_mod
from .backends import create_backend
from .engine import BUSY_STATES, DONE, ERROR, IDLE, PAUSED, PREPARING, STOPPED, TYPING, TypingEngine
from .planner import estimate
from .util import fmt_clock, fmt_duration, fmt_ms

log = logging.getLogger(__name__)

APP_NAME = "Human Typer"
IS_WINDOWS = sys.platform == "win32"
FONT = "Segoe UI" if IS_WINDOWS else None

# palette
BG = "#1C2039"          # window, title bar, tab strip, toolbar
PANEL = "#262B4C"       # active tab and the content panel
FIELD = "#1F2341"       # text box, dropdowns, inputs
LINE = "#363C66"        # borders and separators
HOVER = "#323966"
TEXT = "#E4E8F5"
MUTED = "#98A0BF"
FAINT = "#6B7394"
ACCENT = "#5B9BF5"
ACCENT_DARK = "#3F7DE0"
TRACK = "#3A4170"
GREEN = "#3CC47C"
AMBER = "#F2A93B"
RED = "#F0625F"
OFF_BG = "#343A60"
OFF_TEXT = "#7A82A6"
TIP_BG = "#0F1226"
# Colour keys for the see-through rounded corners (Windows draws key-coloured pixels as transparent).
# Each is one blue step below the darkest colour around it, so no blend of the palette can hit it.
KEY = "#1C2038"
TIP_KEY = "#0F1225"

STATUS_COLORS = {TYPING: GREEN, PAUSED: AMBER, DONE: ACCENT, ERROR: RED, STOPPED: FAINT, IDLE: FAINT}

# Segoe MDL2 / Fluent icon glyphs
G_LOGO, G_PIN, G_PINNED = "\ue92e", "\ue840", "\ue842"
G_MIN, G_CLOSE, G_UP, G_DOWN = "\ue921", "\ue8bb", "\ue70e", "\ue70d"
G_PASTE, G_OPEN, G_CLEAR, G_SETTINGS = "\ue77f", "\ue8e5", "\ue75c", "\ue713"
G_PLAY, G_PAUSE = "\uf5b0", "\uf8ae"
G_CHEV_OPEN, G_CHEV_CLOSED = "\ue96e", "\ue970"
G_RETURN = "\ue751"

PRESETS = (("Slow", 35), ("Average", 55), ("Fast", 80), ("Expert", 110))
ESTIMATE_KEYS = frozenset({
    "wpm", "variation_pct", "drift_pct", "word_pause_ms", "comma_pause_ms", "sentence_pause_ms",
    "paragraph_pause_ms", "thinking_pct", "thinking_max_s", "typos", "typo_pct",
    "newline_mode", "tab_mode", "skip_indent", "enter_at_end",
})
TEXT_FILETYPES = [
    ("Text files", "*.txt *.md *.csv *.json *.html *.htm *.xml *.yml *.yaml *.ini *.log *.py *.js *.ts "
                   "*.java *.c *.cpp *.cs *.go *.rs *.rb *.php *.sql *.sh *.css"),
    ("All files", "*.*"),
]
MAX_FILE_CHARS = 2_000_000
TAB_W, TAB_H, RING = 78, 84, 48   # gauge tabs and their rings
PAGE_W, PAGE_H = 318, 222          # content of the rounded panel
PAD = 12                           # window edge to content
R_WINDOW, R_PANEL = 16, 14         # corner radii
HINT_W = PAGE_W - 40               # wrap width of hints (room for the scrollbar)
SS = 4  # supersampling for drawn images

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")


# ----- drawn images ------------------------------------------------------------------------

@functools.lru_cache(maxsize=32)
def _font(names: tuple[str, ...], size: int):
    for name in names:
        for path in (os.path.join(FONT_DIR, name), name):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return None


def _icon_font(size: int):
    return _font(("SegoeIcons.ttf", "segmdl2.ttf"), size)


def _text_font(size: int):
    return _font(("seguisb.ttf", "segoeui.ttf", "DejaVuSans-Bold.ttf", "Arial.ttf"), size) or ImageFont.load_default(size)


def _draw_centered(draw: ImageDraw.ImageDraw, box_size: int, text: str, font, fill: str, dy: float = 0) -> None:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    x = (box_size - (right - left)) / 2 - left
    y = (box_size - (bottom - top)) / 2 - top + dy
    draw.text((x, y), text, font=font, fill=fill)


@functools.lru_cache(maxsize=128)
def glyph_png(glyph: str, color: str, px: int) -> Image.Image:
    size = px * SS
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _icon_font(int(size * 0.9))
    if font is None:  # no Segoe icon font (not Windows): a dot will do
        r = size * 0.18
        draw.ellipse((size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r), fill=color)
    else:
        _draw_centered(draw, size, glyph, font, color)
    return img


@functools.lru_cache(maxsize=256)
def button_png(px: int, fill: str | None, ring: str | None, kind: str, value: str, color: str,
               icon_px: int) -> Image.Image:
    """A round button: optional filled circle and outline, with a glyph or a stop square in the middle."""
    size = px * SS
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if fill or ring:
        draw.ellipse((0, 0, size - 1, size - 1), fill=fill, outline=ring, width=SS if ring else 0)
    if kind == "square":
        half, center = icon_px * SS * 0.28, size / 2
        draw.rounded_rectangle((center - half, center - half, center + half, center + half),
                               radius=icon_px * SS * 0.08, fill=color)
    else:
        font = _icon_font(int(icon_px * SS * 0.9))
        if font is not None:
            _draw_centered(draw, size, value, font, color)
    return img


@functools.lru_cache(maxsize=4)
def logo_png(px: int) -> Image.Image:
    size = px * SS
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, size - 1, size - 1), fill=ACCENT)
    font = _icon_font(int(size * 0.58))
    if font is not None:
        _draw_centered(draw, size, G_LOGO, font, "#FFFFFF")
    return img


@functools.lru_cache(maxsize=512)
def ring_png(per_mille: int, text: str, glyph: str, color: str, px: int = RING) -> Image.Image:
    size = px * SS
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    width = int(3.0 * SS)
    pad = SS * 2
    box = (pad, pad, size - pad, size - pad)
    draw.ellipse(box, outline=TRACK, width=width)
    fraction = max(0.0, min(1.0, per_mille / 1000))
    if fraction > 0:
        start, end = -90.0, -90.0 + 360.0 * fraction
        draw.arc(box, start, end, fill=color, width=width)
        if fraction < 1:  # round caps
            radius = (size - 2 * pad) / 2 - width / 2
            center = size / 2
            for angle in (start, end):
                a = math.radians(angle)
                cx, cy = center + radius * math.cos(a), center + radius * math.sin(a)
                draw.ellipse((cx - width / 2, cy - width / 2, cx + width / 2, cy + width / 2), fill=color)
    if glyph:
        font = _icon_font(int(size * 0.34))
        if font is not None:
            _draw_centered(draw, size, glyph, font, TEXT)
    else:
        font_size = 0.24 if len(text) <= 4 else 0.19
        _draw_centered(draw, size, text, _text_font(int(size * font_size)), TEXT, dy=-SS * 0.5)
    return img


def read_text_file(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw[:4096]:
        raise ValueError("This doesn't look like a text file.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def fmt_time_short(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}"
    return fmt_clock(seconds)


# ----- small widgets -------------------------------------------------------------------------

class Tooltip:
    """A small dark label under a widget after a short hover."""

    _font = None

    def __init__(self, widget, text) -> None:
        self.widget = widget
        self.text = text  # string or callable
        self.tip: tk.Toplevel | None = None
        self.job = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, _event=None) -> None:
        self._leave()
        self.job = self.widget.after(450, self._show)

    def _show(self) -> None:
        self.job = None
        text = self.text() if callable(self.text) else self.text
        if not text:
            return
        tip = tk.Toplevel(self.widget)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        if IS_WINDOWS:  # rounded: the corners around the box are see-through
            tip.configure(bg=TIP_KEY)
            tip.attributes("-transparentcolor", TIP_KEY)
            if Tooltip._font is None:
                Tooltip._font = ctk.CTkFont(family=FONT, size=11)
            box = ctk.CTkFrame(tip, fg_color=TIP_BG, bg_color=TIP_KEY, corner_radius=8, border_width=1,
                               border_color=LINE)
            box.pack()
            ctk.CTkLabel(box, text=text, font=Tooltip._font, text_color=TEXT, fg_color=TIP_BG,
                         height=18).pack(padx=10, pady=5)
        else:
            tk.Label(tip, text=text, bg=TIP_BG, fg=TEXT, font=(FONT or "TkDefaultFont", 9),
                     padx=8, pady=4, bd=0).pack()
        tip.update_idletasks()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - tip.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        tip.geometry(f"+{x}+{y}")
        self.tip = tip

    def _leave(self, _event=None) -> None:
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class RingTab(ctk.CTkFrame):
    """A tab that is a circular gauge with a name under it."""

    def __init__(self, master, app: "App", name: str, command, glyph: str = "") -> None:
        super().__init__(master, width=TAB_W, height=TAB_H, corner_radius=12, fg_color=BG)
        self.glyph = glyph
        self.active = False
        self._shown = None
        first = ring_png(0, "", glyph, ACCENT)
        self.image = ctk.CTkImage(light_image=first, dark_image=first, size=(RING, RING))
        self.ring = ctk.CTkLabel(self, text="", image=self.image, fg_color="transparent", width=RING, height=RING)
        self.ring.place(relx=0.5, y=6, anchor="n")
        self.label = ctk.CTkLabel(self, text=name, font=app.f_tab, text_color=MUTED, height=16)
        self.label.place(relx=0.5, y=RING + 9, anchor="n")
        self.bar = ctk.CTkFrame(self, width=18, height=3, corner_radius=2, fg_color=BG)
        self.bar.place(relx=0.5, y=TAB_H - 7, anchor="n")
        for widget in (self, self.ring, self.label, self.bar):
            widget.bind("<Button-1>", lambda _e: command(), add="+")
            widget.bind("<Enter>", lambda _e: self._hover(True), add="+")
            widget.bind("<Leave>", lambda _e: self._hover(False), add="+")

    def _hover(self, inside: bool) -> None:
        if not self.active:
            color = "#232849" if inside else BG
            self.configure(fg_color=color)
            self.bar.configure(fg_color=color)

    def set_active(self, active: bool) -> None:
        self.active = active
        self.configure(fg_color=PANEL if active else BG)
        self.bar.configure(fg_color=ACCENT if active else BG)
        self.label.configure(text_color=TEXT if active else MUTED)

    def set_value(self, fraction: float, text: str, color: str = ACCENT) -> None:
        key = (round(max(0.0, min(1.0, fraction)) * 1000), text, color)
        if key == self._shown:
            return
        self._shown = key
        img = ring_png(key[0], text, self.glyph, color)
        self.image.configure(light_image=img, dark_image=img)


class IconButton(ctk.CTkLabel):
    """A small round icon button drawn as one smooth image. (CTkButton pads its content by the
    corner radius, so a round CTkButton comes out wider than it is tall.) Method names stay clear
    of CTkLabel's own (_draw, _image...)."""

    def __init__(self, master, px: int, glyph: str, command, *, icon_px: int = 14, color: str = MUTED,
                 hover: str = HOVER, hover_color: str | None = None, ring: str | None = None) -> None:
        self.px = px
        self.command = command
        self.look = dict(kind="glyph", value=glyph, color=color, icon_px=icon_px, fill=None, hover=hover,
                         hover_color=hover_color, ring=ring)
        self.enabled = True
        self.inside = False
        self._icon_shown = None
        self._icon_image = ctk.CTkImage(light_image=self._look_image(), dark_image=self._look_image(), size=(px, px))
        super().__init__(master, text="", image=self._icon_image, width=px, height=px, fg_color="transparent",
                         corner_radius=0)
        self.bind("<Enter>", lambda _e: self._hover(True), add="+")
        self.bind("<Leave>", lambda _e: self._hover(False), add="+")
        self.bind("<Button-1>", self._click, add="+")

    def set_look(self, **changes) -> None:
        self.look.update(changes)
        self._repaint()

    def set_enabled(self, enabled: bool) -> None:
        if enabled != self.enabled:
            self.enabled = enabled
            self._repaint()

    def _hover(self, inside: bool) -> None:
        self.inside = inside
        self._repaint()

    def _click(self, _event=None) -> None:
        if self.enabled:
            self.command()

    def _look_image(self) -> Image.Image:
        look = self.look
        fill, color = look["fill"], look["color"]
        if not self.enabled:
            color = OFF_TEXT if look["kind"] == "glyph" else color
        elif self.inside:
            fill, color = look["hover"] or fill, look["hover_color"] or color
        return button_png(self.px, fill, look["ring"], look["kind"], look["value"], color, look["icon_px"])

    def _repaint(self) -> None:
        img = self._look_image()
        if img is not self._icon_shown:
            self._icon_shown = img
            self._icon_image.configure(light_image=img, dark_image=img)


class Group:
    """A collapsible group of rows, like 'Processes with high RAM usage ▾'."""

    def __init__(self, app: "App", parent, title: str) -> None:
        self.app = app
        self.open = True
        self.head = ctk.CTkFrame(parent, fg_color="transparent", height=26)
        self.head.pack(fill="x", padx=(8, 4), pady=(10, 0))
        self.head.grid_columnconfigure(1, weight=1)
        label = ctk.CTkLabel(self.head, text=title, font=app.f_group, text_color=TEXT, height=22)
        label.grid(row=0, column=0, sticky="w")
        line = ctk.CTkFrame(self.head, height=1, corner_radius=0, fg_color=LINE)
        line.grid(row=0, column=1, sticky="ew", padx=10)
        self.chevron = ctk.CTkLabel(self.head, text="", image=app.icon(G_CHEV_OPEN, MUTED, 10), width=16)
        self.chevron.grid(row=0, column=2)
        for widget in (self.head, label, line, self.chevron):
            widget.bind("<Button-1>", self.toggle, add="+")
        self.body = ctk.CTkFrame(parent, fg_color="transparent")
        self.body.pack(fill="x")

    def toggle(self, _event=None) -> None:
        self.open = not self.open
        if self.open:
            self.body.pack(fill="x", after=self.head)
        else:
            self.body.pack_forget()
        glyph = G_CHEV_OPEN if self.open else G_CHEV_CLOSED
        self.chevron.configure(image=self.app.icon(glyph, MUTED, 10))


# ----- the window ------------------------------------------------------------------------------

class App(ctk.CTk):
    def __init__(self) -> None:
        self.cfg = settings_mod.load()
        self._defaults = settings_mod.Settings()
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=KEY if IS_WINDOWS else BG)
        if IS_WINDOWS:  # rounded window: what lies outside the shell's corners is see-through
            self.wm_attributes("-transparentcolor", KEY)
        self.title(APP_NAME)
        self.resizable(False, False)

        self.f_title = ctk.CTkFont(family=FONT, size=12, weight="bold")
        self.f_tab = ctk.CTkFont(family=FONT, size=11)
        self.f_group = ctk.CTkFont(family=FONT, size=12, weight="bold")
        self.f_row = ctk.CTkFont(family=FONT, size=12)
        self.f_small = ctk.CTkFont(family=FONT, size=11)
        self.f_text = ctk.CTkFont(family=FONT, size=12)
        self.f_button = ctk.CTkFont(family=FONT, size=12, weight="bold")

        self.backend = create_backend()
        self.engine = TypingEngine(self.backend)
        self.events: queue.Queue[str] = queue.Queue()
        self.listener = None
        self.vars: dict[str, tk.Variable] = {}
        self._icons: dict[tuple, ctk.CTkImage] = {}
        self._save_job = None
        self._estimate_job = None
        self._estimate_seconds = 0.0
        self._last_state = None
        self._shown: dict[str, object] = {}
        self._astral: list[int] = []
        self._hl_run = -1
        self._hl_pos = -1
        self._last_see = 0.0
        self._minimized_by_us = False
        self._capture: str | None = None
        self._capture_mods: set[str] = set()
        self._capture_binds: list[tuple[str, str]] = []
        self._drag_offset: tuple[int, int] | None = None
        self._tab = "text"
        self._width_px = 0

        self._build()
        self._select_tab("text", expand=False)
        self._place_window()
        self._apply_topmost()
        self._apply_compact()
        self._register_hotkeys(startup=True)
        self._update_estimate()
        self._render(self.engine.snapshot())
        self._setup_chrome()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._tick)

    # ----- images ------------------------------------------------------------------------------

    def icon(self, glyph: str, color: str = MUTED, px: int = 16) -> ctk.CTkImage:
        key = ("glyph", glyph, color, px)
        if key not in self._icons:
            img = glyph_png(glyph, color, px)
            self._icons[key] = ctk.CTkImage(light_image=img, dark_image=img, size=(px, px))
        return self._icons[key]

    def _image(self, name: str, img: Image.Image, px: int) -> ctk.CTkImage:
        key = (name, px)
        if key not in self._icons:
            self._icons[key] = ctk.CTkImage(light_image=img, dark_image=img, size=(px, px))
        return self._icons[key]

    # ----- layout ------------------------------------------------------------------------------

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.shell = ctk.CTkFrame(self, fg_color=BG, corner_radius=R_WINDOW, border_width=1, border_color=LINE)
        self.shell.grid(row=0, column=0, sticky="nsew")
        self.shell.grid_columnconfigure(0, weight=1)
        self._build_titlebar()
        self._build_tabs()
        self._build_panel()
        self._build_status()
        self._build_toolbar()

    def _title_button(self, parent, glyph, command, tip, danger=False) -> IconButton:
        button = IconButton(parent, 26, glyph, command, icon_px=12, hover="#C4413F" if danger else HOVER,
                            hover_color="#FFFFFF" if danger else None)
        Tooltip(button, tip)
        return button

    def _build_titlebar(self) -> None:
        # inset from the shell's edge so the bar's square corners stay inside the rounded window
        bar = ctk.CTkFrame(self.shell, fg_color=BG, corner_radius=0, height=38)
        bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(5, 0))
        bar.grid_columnconfigure(2, weight=1)
        logo = ctk.CTkLabel(bar, text="", image=self._image("logo", logo_png(20), 20), width=20)
        logo.grid(row=0, column=0, padx=(4, 8), pady=6)
        title = ctk.CTkLabel(bar, text=APP_NAME, font=self.f_title, text_color=TEXT)
        title.grid(row=0, column=1, sticky="w")
        self.compact_btn = self._title_button(
            bar, G_UP, self._toggle_compact,
            lambda: "Show settings and text" if self.cfg.compact else "Compact: gauges and controls only",
        )
        self.compact_btn.grid(row=0, column=3, padx=(0, 2))
        self.pin_btn = self._title_button(
            bar, G_PIN, self._toggle_pin,
            lambda: "Unpin (stop keeping on top)" if self.cfg.always_on_top else "Pin: keep on top of other windows",
        )
        self.pin_btn.grid(row=0, column=4, padx=(0, 2))
        if IS_WINDOWS:
            self._title_button(bar, G_MIN, self._minimize, "Minimize").grid(row=0, column=5, padx=(0, 2))
            self._title_button(bar, G_CLOSE, self._on_close, "Close", danger=True).grid(row=0, column=6)
        for widget in (bar, logo, title):
            widget.bind("<ButtonPress-1>", self._drag_start, add="+")
            widget.bind("<B1-Motion>", self._drag_move, add="+")
            widget.bind("<ButtonRelease-1>", self._drag_end, add="+")

    def _build_tabs(self) -> None:
        strip = ctk.CTkFrame(self.shell, fg_color=BG, corner_radius=0)
        strip.grid(row=1, column=0, sticky="w", padx=PAD, pady=(2, 0))
        self.tabs: dict[str, RingTab] = {}
        specs = (("text", "Text", ""), ("speed", "Speed", ""), ("timing", "Timing", ""),
                 ("settings", "Settings", G_SETTINGS))
        for i, (key, name, glyph) in enumerate(specs):
            tab = RingTab(strip, self, name, lambda k=key: self._select_tab(k), glyph)
            tab.grid(row=0, column=i, padx=(0 if i == 0 else 6, 0))
            self.tabs[key] = tab
        self.tabs["settings"].set_value(0, "")

    def _build_panel(self) -> None:
        self.panel = ctk.CTkFrame(self.shell, fg_color=PANEL, corner_radius=R_PANEL)
        self.panel.grid(row=2, column=0, sticky="w", padx=PAD, pady=(8, 0))
        self.pages: dict[str, ctk.CTkFrame] = {}
        for key in ("text", "speed", "timing", "settings"):
            page = ctk.CTkFrame(self.panel, fg_color=PANEL, corner_radius=0, width=PAGE_W, height=PAGE_H)
            page.pack_propagate(False)
            self.pages[key] = page
        self._build_text_page(self.pages["text"])
        self._build_speed_page(self._scroll_page(self.pages["speed"]))
        self._build_timing_page(self._scroll_page(self.pages["timing"]))
        self._build_settings_page(self._scroll_page(self.pages["settings"]))

    def _scroll_page(self, page) -> ctk.CTkScrollableFrame:
        frame = ctk.CTkScrollableFrame(
            page, fg_color=PANEL, corner_radius=0, scrollbar_button_color="#3E4673",
            scrollbar_button_hover_color="#4D5688",
        )
        frame.pack(fill="both", expand=True)
        return frame

    def _build_text_page(self, page) -> None:
        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x", padx=(6, 0))
        head.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(head, text="Text to type", font=self.f_group, text_color=TEXT, height=28).grid(
            row=0, column=0, sticky="w")
        self.text_count = ctk.CTkLabel(head, text="0 chars", font=self.f_small, text_color=MUTED, height=28)
        self.text_count.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.tool_buttons = [
            self._tool_button(head, G_PASTE, self._paste, "Paste from the clipboard"),
            self._tool_button(head, G_OPEN, self._open_file, "Open a text file"),
            self._tool_button(head, G_CLEAR, self._clear, "Clear the text"),
        ]
        for i, button in enumerate(self.tool_buttons):
            button.grid(row=0, column=3 + i, padx=(2, 0))
        # the info line goes in first, at the bottom, so the text box can't push it out of the page
        self.info = ctk.CTkLabel(page, text="", font=self.f_small, text_color=MUTED, anchor="w",
                                 justify="left", wraplength=PAGE_W - 12, height=18)
        self.info.pack(side="bottom", fill="x", padx=6)
        self.textbox = ctk.CTkTextbox(
            page, wrap="word", font=self.f_text, undo=True, fg_color=FIELD, text_color=TEXT, height=60,
            border_width=1, border_color=LINE, corner_radius=10, scrollbar_button_color="#3E4673",
            scrollbar_button_hover_color="#4D5688",
        )
        self.textbox.pack(fill="both", expand=True, pady=(4, 4))
        self.textbox.bind("<<Modified>>", self._on_text_modified)
        self.textbox.tag_config("typed", foreground=FAINT)
        self.textbox.tag_config("next", background="#2E4E8A")

    def _build_status(self) -> None:
        bar = ctk.CTkFrame(self.shell, fg_color=BG, corner_radius=0, height=36)
        bar.grid(row=3, column=0, sticky="ew", padx=PAD + 4, pady=(6, 0))
        bar.grid_propagate(False)
        bar.grid_columnconfigure(1, weight=1)
        bar.grid_rowconfigure(0, weight=1)
        self.dot = ctk.CTkLabel(bar, text="\u25cf", font=ctk.CTkFont(family=FONT, size=11), text_color=FAINT,
                                width=12)
        self.dot.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.status = ctk.CTkLabel(bar, text="", font=self.f_small, text_color=TEXT, anchor="w",
                                   justify="left", wraplength=252)
        self.status.grid(row=0, column=1, sticky="w")
        self.stats = ctk.CTkLabel(bar, text="", font=self.f_small, text_color=MUTED, anchor="e")
        self.stats.grid(row=0, column=2, sticky="e", padx=(6, 0))
        Tooltip(self.stats, lambda: f"{self.cfg.hotkey_start} start  \u00b7  {self.cfg.hotkey_pause} pause / resume"
                                    f"  \u00b7  {self.cfg.hotkey_stop} stop (in any app)")

    def _tool_button(self, parent, glyph, command, tip) -> IconButton:
        button = IconButton(parent, 28, glyph, command, icon_px=15)
        Tooltip(button, tip)
        return button

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(self.shell, fg_color=BG, corner_radius=0)
        bar.grid(row=4, column=0, sticky="ew", padx=PAD, pady=(4, PAD))
        bar.grid_columnconfigure(1, weight=1)
        self.enter_btn = ctk.CTkButton(
            bar, text="Enter", width=84, height=36, corner_radius=18, font=self.f_row, compound="left",
            border_width=1, command=self._toggle_enter_at_end,
        )
        self.enter_btn.grid(row=0, column=0, sticky="w")
        Tooltip(self.enter_btn, self._enter_tip)
        self._refresh_enter_btn()
        self.stop_btn = IconButton(bar, 36, "", self.engine.stop, icon_px=16, hover="#4A2A3F", ring=LINE)
        self.stop_btn.set_look(kind="square", color=OFF_TEXT)
        self.stop_btn.grid(row=0, column=2, padx=(0, 8))
        Tooltip(self.stop_btn, lambda: f"Stop ({self.cfg.hotkey_stop})")
        self.main_btn = ctk.CTkButton(
            bar, text="Start", image=self.icon(G_PLAY, "#FFFFFF", 12), compound="left", width=124,
            height=36, corner_radius=18, font=self.f_button, fg_color=ACCENT, hover_color=ACCENT_DARK,
            text_color="#FFFFFF", text_color_disabled=OFF_TEXT, command=self._main_action,
        )
        self.main_btn.grid(row=0, column=3)
        Tooltip(self.main_btn, self._main_tip)

    # ----- rows ----------------------------------------------------------------------------------

    def _var(self, key: str) -> tk.Variable:
        if key in self.vars:
            return self.vars[key]
        value = getattr(self.cfg, key)
        if isinstance(value, bool):
            var: tk.Variable = tk.BooleanVar(self, value=value)
        elif isinstance(value, (int, float)):
            var = tk.DoubleVar(self, value=value)
        else:
            var = tk.StringVar(self, value=value)
        var.trace_add("write", lambda *_: self._on_var(key))
        self.vars[key] = var
        return var

    def _row(self, parent, pady=(9, 0)) -> ctk.CTkFrame:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=(10, 6), pady=pady)
        row.grid_columnconfigure(0, weight=1)
        return row

    def _hint(self, parent, text: str) -> None:
        ctk.CTkLabel(parent, text=text, font=self.f_small, text_color=MUTED, anchor="w", justify="left",
                     wraplength=HINT_W).pack(fill="x", padx=(10, 6), pady=(2, 0))

    def _slider_row(self, parent, title, key, low, high, step, fmt) -> ctk.CTkSlider:
        row = self._row(parent)
        ctk.CTkLabel(row, text=title, font=self.f_row, text_color=TEXT, anchor="w", height=22).grid(
            row=0, column=0, sticky="w")
        value = ctk.CTkLabel(row, text="", font=self.f_row, text_color=TEXT, anchor="e", width=70, height=22)
        value.grid(row=0, column=1, sticky="e")
        var = self._var(key)
        slider = ctk.CTkSlider(
            row, from_=low, to=high, number_of_steps=max(1, round((high - low) / step)), variable=var,
            height=16, fg_color=TRACK, progress_color=ACCENT, button_color=ACCENT,
            button_hover_color="#86B6F8",
        )
        slider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(3, 0))

        def refresh(*_):
            try:
                value.configure(text=fmt(float(var.get())))
            except (tk.TclError, ValueError):
                pass

        var.trace_add("write", refresh)
        refresh()
        return slider

    def _check_row(self, parent, text, key) -> ctk.CTkCheckBox:
        row = self._row(parent)
        box = ctk.CTkCheckBox(
            row, text=text, variable=self._var(key), onvalue=True, offvalue=False, font=self.f_row,
            text_color=TEXT, checkbox_width=18, checkbox_height=18, corner_radius=6, border_width=2,
            border_color="#5A6290", fg_color=ACCENT, hover_color=ACCENT_DARK, checkmark_color="#FFFFFF",
        )
        box.grid(row=0, column=0, sticky="w")
        return box

    def _option_row(self, parent, title, key, options) -> ctk.CTkOptionMenu:
        row = self._row(parent)
        ctk.CTkLabel(row, text=title, font=self.f_row, text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        labels = dict(options)
        values = {label: value for value, label in options}
        menu = ctk.CTkOptionMenu(
            row, values=[label for _, label in options], width=112, height=26, corner_radius=13,
            font=self.f_row, dropdown_font=self.f_row, fg_color=FIELD, button_color=FIELD,
            button_hover_color=HOVER, text_color=TEXT, dropdown_fg_color="#2A3052",
            dropdown_hover_color=HOVER, dropdown_text_color=TEXT,
            command=lambda label: self._set_setting(key, values[label]),
        )
        menu.set(labels.get(getattr(self.cfg, key), options[0][1]))
        menu.grid(row=0, column=1, sticky="e")
        return menu

    # ----- pages ---------------------------------------------------------------------------------

    def _build_speed_page(self, p) -> None:
        self._slider_row(p, "Words per minute", "wpm", 10, 250, 1, lambda v: f"{v:.0f} WPM")
        self.presets = ctk.CTkSegmentedButton(
            p, values=[name for name, _ in PRESETS], font=self.f_small, height=28,
            fg_color=FIELD, selected_color=ACCENT, selected_hover_color=ACCENT_DARK,
            unselected_color=FIELD, unselected_hover_color=HOVER, text_color=TEXT, corner_radius=14,
            command=self._preset,
        )
        self.presets.pack(fill="x", padx=(10, 6), pady=(10, 0))
        self._hint(p, "Presets: slow 35, average 55, fast 80, expert 110 WPM. Overall speed, pauses and "
                      "corrections included; most people type 35–60 WPM.")
        self.vars["wpm"].trace_add("write", lambda *_: self._refresh_presets())
        self._refresh_presets()
        group = Group(self, p, "Rhythm")
        pct = lambda v: f"{v:.0f}%"  # noqa: E731
        self._slider_row(group.body, "Natural variation", "variation_pct", 0, 100, 1, pct)
        self._hint(group.body, "How uneven the gaps between keys are.")
        self._slider_row(group.body, "Speed drift", "drift_pct", 0, 100, 1, pct)
        self._hint(group.body, "Slowly speeding up and slowing down over time.")

    def _build_timing_page(self, p) -> None:
        group = Group(self, p, "Pauses before the next word")
        self._slider_row(group.body, "Between words", "word_pause_ms", 0, 600, 10, fmt_ms)
        self._slider_row(group.body, "After commas ( , ; : )", "comma_pause_ms", 0, 1500, 25, fmt_ms)
        self._slider_row(group.body, "After sentences ( . ! ? )", "sentence_pause_ms", 0, 3000, 50, fmt_ms)
        self._slider_row(group.body, "New paragraph", "paragraph_pause_ms", 0, 5000, 100, fmt_ms)
        self._hint(group.body, "Each pause varies randomly around its value.")
        group = Group(self, p, "Thinking pauses")
        self._slider_row(group.body, "Chance per word", "thinking_pct", 0, 15, 0.5, lambda v: f"{v:.1f}%")
        self._slider_row(group.body, "Longest pause", "thinking_max_s", 0.5, 8, 0.5, lambda v: f"{v:.1f} s")
        group = Group(self, p, "Mistakes")
        self._check_row(group.body, "Make typos and correct them", "typos")
        self.typo_slider = self._slider_row(group.body, "Typo rate", "typo_pct", 0.5, 8, 0.5,
                                            lambda v: f"{v:.1f}%")
        self._hint(group.body, "Hits a neighbouring key, swaps or doubles a letter, then backspaces "
                               "and fixes it. Letters a-z only.")
        self._refresh_typo_state()

    def _build_settings_page(self, p) -> None:
        group = Group(self, p, "Typing")
        self._option_row(group.body, "Send characters as", "input_method",
                         (("keys", "Real keys"), ("unicode", "Unicode")))
        self._hint(group.body, "Real keys press each key like you do, accent keys and AltGr too "
                               "(á = ´ then a), with the keyboard layout of the window you type into. "
                               "Emoji and characters that layout lacks go as Unicode, which sends only "
                               "the character (use it for Chinese or Japanese input).")
        self._option_row(group.body, "Line breaks", "newline_mode",
                         (("enter", "Enter"), ("shift_enter", "Shift+Enter"), ("ctrl_enter", "Ctrl+Enter")))
        self._hint(group.body, "Pick the key that starts a new line in your app. Ctrl+Enter only works "
                               "where the app uses it: plain browser text boxes ignore it, Gmail and "
                               "Outlook send, Word adds a page break.")
        self._option_row(group.body, "Tab characters", "tab_mode", (("tab", "Tab key"), ("spaces", "4 spaces")))
        self._check_row(group.body, "Skip indentation after line breaks", "skip_indent")
        self._check_row(group.body, "Press Enter when done", "enter_at_end")
        self._hint(group.body, "One plain Enter after the last character, e.g. to send a chat message. "
                               "Also the Enter button at the bottom left.")

        group = Group(self, p, "Start and safety")
        self._slider_row(group.body, "Countdown after Start", "start_delay_s", 0, 10, 1, lambda v: f"{v:.0f} s")
        away = self._option_row(group.body, "When I switch windows", "away_mode",
                                (("keep", "Keep typing"), ("pause", "Pause")))
        if not self.backend.supports_focus:
            away.configure(state="disabled")
        self._hint(group.body, "Keep typing: the text keeps going into the field you chose while you "
                               "work in other windows (browsers, Electron apps, standard text boxes). "
                               "Other apps wait until you come back.")
        self._check_row(group.body, "Minimize while typing", "minimize_on_start")
        self._check_row(group.body, "Keep on top of other windows (pin)", "always_on_top")

        group = Group(self, p, "Hotkeys (work in any app)")
        self.hotkey_buttons: dict[str, ctk.CTkButton] = {}
        for action in hk.ACTIONS:
            row = self._row(group.body)
            ctk.CTkLabel(row, text=hk.ACTION_LABELS[action], font=self.f_row, text_color=TEXT,
                         anchor="w").grid(row=0, column=0, sticky="w")
            button = ctk.CTkButton(
                row, text="", width=104, height=26, corner_radius=13, font=self.f_button,
                fg_color=FIELD, hover_color=HOVER, border_width=1, border_color=LINE, text_color=TEXT,
                command=lambda a=action: self._begin_capture(a),
            )
            button.grid(row=0, column=1, sticky="e")
            self.hotkey_buttons[action] = button
        self.hotkey_status = ctk.CTkLabel(group.body, text="", font=self.f_small, anchor="w",
                                          justify="left", wraplength=HINT_W)
        self.hotkey_status.pack(fill="x", padx=(10, 6), pady=(8, 0))
        row = self._row(group.body, pady=(8, 12))
        ctk.CTkLabel(row, text="Click a hotkey, then press the new keys.", font=self.f_small,
                     text_color=MUTED, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            row, text="Reset", width=104, height=26, corner_radius=13, font=self.f_row,
            fg_color="transparent", hover_color=HOVER, border_width=1, border_color=LINE,
            text_color=TEXT, command=self._reset_hotkeys,
        ).grid(row=0, column=1, sticky="e")

    # ----- window chrome -----------------------------------------------------------------------

    def _hwnd(self) -> int:
        return int(self.wm_frame(), 16)

    def _setup_chrome(self) -> None:
        if not IS_WINDOWS:
            return
        self.overrideredirect(True)  # our own title bar
        self.after(30, self._finish_chrome)

    def _finish_chrome(self) -> None:
        from . import win32

        hwnd = self._hwnd()
        win32.make_app_window(hwnd)  # keep a taskbar button and Alt+Tab entry
        win32.square_dwm_corners(hwnd)  # the window draws its own, rounder corners
        self.withdraw()
        self.after(30, self._show_window)

    def _show_window(self) -> None:
        self.deiconify()
        self._apply_topmost()
        self.lift()
        self.focus_force()

    def _minimize(self) -> None:
        if IS_WINDOWS:
            from . import win32

            win32.minimize(self._hwnd())
        else:
            self.iconify()

    def _restore(self, activate: bool) -> None:
        if IS_WINDOWS:
            from . import win32

            win32.restore(self._hwnd(), activate)
        else:
            self.deiconify()

    def _drag_start(self, event) -> None:
        self._drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _drag_move(self, event) -> None:
        if self._drag_offset is None:
            return
        dx, dy = self._drag_offset
        self.wm_geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def _drag_end(self, _event) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            self.cfg.geometry = f"+{self.winfo_x()}+{self.winfo_y()}"
            self._schedule_save()

    def _place_window(self) -> None:
        self.update_idletasks()
        self._width_px = self.shell.winfo_reqwidth()
        height = self.shell.winfo_reqheight()
        match = re.search(r"\+(-?\d+)\+(-?\d+)$", self.cfg.geometry or "")
        if IS_WINDOWS:
            from . import win32

            left, top, width, total_height = win32.virtual_screen()
        else:
            left, top, width, total_height = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
        x = y = None
        if match:
            x, y = int(match.group(1)), int(match.group(2))
            if not (left - 40 <= x <= left + width - 120 and top <= y <= top + total_height - 80):
                x = y = None
        if x is None:
            x = self.winfo_screenwidth() - self._width_px - 48
            y = max(40, min(96, self.winfo_screenheight() - height - 80))
        self.wm_geometry(f"+{x}+{y}")

    def _fit_window(self) -> None:
        self.update_idletasks()
        width = self._width_px or self.shell.winfo_reqwidth()
        self.wm_geometry(f"{width}x{self.shell.winfo_reqheight()}")

    # ----- tabs, pin, compact ------------------------------------------------------------------

    def _select_tab(self, key: str, expand: bool = True) -> None:
        self._tab = key
        for name, page in self.pages.items():
            if name == key:
                page.pack(padx=6, pady=6)
            else:
                page.pack_forget()
        if expand and self.cfg.compact:
            self._set_setting("compact", False)
        else:
            self._refresh_tabs()

    def _refresh_tabs(self) -> None:
        for name, tab in self.tabs.items():
            tab.set_active(name == self._tab and not self.cfg.compact)

    def _toggle_pin(self) -> None:
        self.vars["always_on_top"].set(not self.cfg.always_on_top)

    def _apply_topmost(self) -> None:
        pinned = bool(self.cfg.always_on_top)
        self.attributes("-topmost", pinned)
        self.pin_btn.set_look(value=G_PINNED if pinned else G_PIN, color=ACCENT if pinned else MUTED,
                              fill="#28406E" if pinned else None, hover="#34508A" if pinned else HOVER)

    def _toggle_enter_at_end(self) -> None:
        self._var("enter_at_end").set(not self.cfg.enter_at_end)

    def _enter_tip(self) -> str:
        state = "ON" if self.cfg.enter_at_end else "off"
        if self.engine.busy:
            return f"Press Enter when done: {state} (change it before the next Start)"
        return f"Press Enter when done: {state} (click to switch)"

    def _refresh_enter_btn(self) -> None:
        on = self.cfg.enter_at_end
        color = "#FFFFFF" if on else MUTED
        self.enter_btn.configure(
            image=self.icon(G_RETURN, color, 14), text_color=color, text_color_disabled=color,
            fg_color="#2E4E8A" if on else "transparent", hover_color="#3A5C9C" if on else HOVER,
            border_color=ACCENT if on else LINE,
        )

    def _toggle_compact(self) -> None:
        self._set_setting("compact", not self.cfg.compact)

    def _apply_compact(self) -> None:
        if self.cfg.compact:
            self.panel.grid_remove()
        else:
            self.panel.grid()
        self.compact_btn.set_look(value=G_DOWN if self.cfg.compact else G_UP)
        self._refresh_tabs()
        self._fit_window()

    # ----- settings --------------------------------------------------------------------------------

    def _on_var(self, key: str) -> None:
        try:
            raw = self.vars[key].get()
        except tk.TclError:
            return
        try:
            value = settings_mod.coerce(key, raw, getattr(self._defaults, key))
        except (TypeError, ValueError):
            return
        if value != getattr(self.cfg, key):
            self._set_setting(key, value)

    def _set_setting(self, key: str, value) -> None:
        setattr(self.cfg, key, value)
        self._schedule_save()
        if key in ESTIMATE_KEYS:
            self._schedule_estimate()
        if key == "always_on_top":
            self._apply_topmost()
        elif key == "compact":
            self._apply_compact()
        elif key == "typos":
            self._refresh_typo_state()
        elif key == "enter_at_end":
            self._refresh_enter_btn()

    def _schedule_save(self) -> None:
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(800, self._save_now)

    def _save_now(self) -> None:
        self._save_job = None
        settings_mod.save(self.cfg)

    def _refresh_presets(self) -> None:
        try:
            wpm = int(round(float(self.vars["wpm"].get())))
        except (tk.TclError, ValueError):
            return
        self.presets.set(next((name for name, value in PRESETS if value == wpm), ""))

    def _preset(self, label: str) -> None:
        self.vars["wpm"].set(dict(PRESETS)[label])

    def _refresh_typo_state(self) -> None:
        self.typo_slider.configure(state="normal" if self.cfg.typos else "disabled",
                                   button_color=ACCENT if self.cfg.typos else FAINT,
                                   progress_color=ACCENT if self.cfg.typos else FAINT)

    # ----- text ------------------------------------------------------------------------------------

    def _on_text_modified(self, _event=None) -> None:
        if not self.textbox.edit_modified():
            return
        self.textbox.edit_modified(False)
        if not self.engine.busy:
            self._clear_highlight()
        self._schedule_estimate()

    def _schedule_estimate(self, delay: int = 300) -> None:
        if self._estimate_job:
            self.after_cancel(self._estimate_job)
        self._estimate_job = self.after(delay, self._update_estimate)

    def _update_estimate(self) -> None:
        self._estimate_job = None
        text = self.textbox.get("1.0", "end-1c")
        if not text.strip():
            self._estimate_seconds = 0.0
            self.text_count.configure(text="0 chars")
            self.info.configure(text="Paste or type your text, then press Start.")
            return
        est = estimate(text, self.cfg.profile(), self.cfg.text_options())
        self._estimate_seconds = est.seconds
        self.text_count.configure(text=f"{est.units:,} chars")
        words = len(text.split())
        timing = f"about {fmt_duration(est.seconds)} at {self.cfg.wpm} WPM"
        if est.wpm and est.wpm < self.cfg.wpm * 0.93:
            timing = f"about {fmt_duration(est.seconds)}, ≈{est.wpm:.0f} WPM (pauses too long for {self.cfg.wpm})"
        self.info.configure(text=f"{words:,} words  ·  {timing}")

    def _paste(self) -> None:
        if self.engine.busy:
            return
        try:
            data = self.clipboard_get()
        except tk.TclError:
            self._note("The clipboard has no text.")
            return
        self._select_tab("text")
        try:
            self.textbox.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        self.textbox.insert("insert", data)
        self.textbox.see("insert")
        self.textbox.focus_set()

    def _open_file(self) -> None:
        if self.engine.busy:
            return
        path = filedialog.askopenfilename(parent=self, title="Open a text file", filetypes=TEXT_FILETYPES)
        if not path:
            return
        try:
            data = read_text_file(path)
        except (OSError, ValueError) as exc:
            self._note(f"Couldn't open the file: {exc}")
            return
        if len(data) > MAX_FILE_CHARS:
            self._note("That file is too large (over 2 million characters).")
            return
        self._select_tab("text")
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", data)
        self.textbox.mark_set("insert", "1.0")
        self.textbox.see("1.0")

    def _clear(self) -> None:
        if not self.engine.busy:
            self._select_tab("text")
            self.textbox.delete("1.0", "end")
            self.textbox.focus_set()

    def _note(self, text: str) -> None:
        self.info.configure(text=text)
        self._schedule_estimate(4000)

    # ----- progress highlight ------------------------------------------------------------------

    def _tk_index(self, offset: int) -> str:
        # Tk counts characters outside the BMP (most emoji) as two
        return f"1.0 + {offset + bisect.bisect_left(self._astral, offset)} chars"

    def _clear_highlight(self) -> None:
        self.textbox.tag_remove("typed", "1.0", "end")
        self.textbox.tag_remove("next", "1.0", "end")
        self._hl_pos = -1

    def _highlight(self, pos: int) -> None:
        plan = self.engine.plan
        if plan is None or pos == self._hl_pos:
            return
        self._hl_pos = pos
        units = plan.units
        tb = self.textbox
        tb.tag_remove("typed", "1.0", "end")
        tb.tag_remove("next", "1.0", "end")
        done_end = units[pos - 1].src_end if pos > 0 else 0
        done_index = self._tk_index(done_end)
        if pos > 0:
            tb.tag_add("typed", "1.0", done_index)
        if pos < len(units):
            unit = units[pos]
            start = max(done_end, unit.src_end - len(unit.text))
            if unit.src_end > start:
                tb.tag_add("next", self._tk_index(start), self._tk_index(unit.src_end))
        now = time.monotonic()
        if now - self._last_see > 0.25:
            self._last_see = now
            tb.see(done_index)

    # ----- running ---------------------------------------------------------------------------------

    def _main_tip(self) -> str:
        snap = self.engine.snapshot()
        if snap.state == PAUSED:
            return f"Resume ({self.cfg.hotkey_pause} or {self.cfg.hotkey_start})"
        if snap.busy:
            return f"Pause ({self.cfg.hotkey_pause})"
        return f"Start ({self.cfg.hotkey_start} starts at the cursor right away)"

    def _main_action(self) -> None:
        if self.engine.busy:
            self.engine.toggle_pause("button")
        else:
            self._start("button")

    def _start(self, source: str) -> None:
        if self._capture:
            return
        snap = self.engine.snapshot()
        if snap.state == PAUSED:
            self.engine.resume(source)
            return
        if snap.busy:
            return
        text = self.textbox.get("1.0", "end-1c")
        if not text.strip():
            self._select_tab("text")
            self._note("Add some text first: paste it, type it or open a file.")
            return
        self._astral = [i for i, ch in enumerate(text) if ord(ch) > 0xFFFF]
        self._clear_highlight()
        started = self.engine.start(
            text,
            self.cfg.profile(),
            self.cfg.text_options(),
            countdown=self.cfg.start_delay_s if source == "button" else 0,
            focus_guard=True,
            keep_target=self.cfg.away_mode == "keep",
            input_method=self.cfg.input_method,
        )
        if not started:
            return
        self._hl_run = self.engine.snapshot().run_id
        self.textbox.configure(state="disabled")
        if self.cfg.minimize_on_start:
            self._minimized_by_us = True
            self._minimize()

    def _on_hotkey(self, action: str) -> None:
        """Runs on the hotkey thread: pause and stop act at once, start needs the text box."""
        if action == "pause":
            self.engine.toggle_pause("hotkey")
        elif action == "stop":
            self.engine.stop()
        self.events.put(action)

    def _tick(self) -> None:
        try:
            while True:
                if self.events.get_nowait() == "start":
                    self._start("hotkey")
        except queue.Empty:
            pass
        snap = self.engine.snapshot()
        try:
            self._render(snap)
        except Exception:
            log.exception("render failed")
        self.after(50 if snap.busy else 100, self._tick)

    def _set(self, widget, key: str, **options) -> None:
        """configure() only when something changed (CTk redraws are not free)."""
        value = tuple(sorted((k, repr(v)) for k, v in options.items()))
        if self._shown.get(key) != value:
            self._shown[key] = value
            widget.configure(**options)

    def _render(self, snap) -> None:
        state = snap.state
        if state != self._last_state:
            self._on_state_change(state)
        message = snap.message if len(snap.message) <= 90 else snap.message[:87] + "…"
        self._set(self.status, "status", text=message)
        self._set(self.dot, "dot", text_color=STATUS_COLORS.get(state, AMBER))

        this_run = snap.run_id == self._hl_run and snap.total_units
        if this_run:
            stats = f"{snap.pos:,} / {snap.total_units:,}"
        else:
            stats = f"{self.cfg.hotkey_start} · {self.cfg.hotkey_pause} · {self.cfg.hotkey_stop}"
        self._set(self.stats, "stats", text=stats)

        # gauges
        progress = snap.pos / snap.total_units if this_run else 0.0
        self.tabs["text"].set_value(progress, f"{round(progress * 100)}%", GREEN if state == DONE else ACCENT)
        # live speed once there is enough to measure; the achieved speed when done
        measured = this_run and snap.active_seconds >= 5 and snap.pos >= 25
        if measured and state in (TYPING, PAUSED):
            wpm, color = snap.live_wpm, ACCENT
        elif this_run and state == DONE and snap.active_seconds > 0:
            seconds = snap.typed_seconds or snap.active_seconds
            wpm, color = snap.pos / 5.0 / (seconds / 60.0), GREEN
        else:
            wpm, color = float(self.cfg.wpm), ACCENT
        self.tabs["speed"].set_value(wpm / 200, f"{wpm:.0f}", color)
        plan = self.engine.plan if this_run else None
        if plan is not None and snap.busy and plan.total_time > 0:
            left = snap.remaining_seconds
            self.tabs["timing"].set_value(1 - left / plan.total_time, fmt_time_short(left))
        elif plan is not None and state == DONE:
            self.tabs["timing"].set_value(1.0, fmt_time_short(snap.active_seconds), GREEN)
        else:
            seconds = self._estimate_seconds
            self.tabs["timing"].set_value(0.0, fmt_time_short(seconds) if seconds else "0:00")

        if this_run and state != PREPARING:
            self._highlight(snap.pos)

    def _on_state_change(self, state: str) -> None:
        was_busy = self._last_state in BUSY_STATES
        busy = state in BUSY_STATES
        self._last_state = state
        if state == PAUSED:
            self.main_btn.configure(text="Resume", image=self.icon(G_PLAY, "#FFFFFF", 12), state="normal",
                                    fg_color=ACCENT, hover_color=ACCENT_DARK)
        elif busy:
            ready = state != PREPARING
            self.main_btn.configure(text="Pause", image=self.icon(G_PAUSE, "#FFFFFF" if ready else OFF_TEXT, 12),
                                    state="normal" if ready else "disabled",
                                    fg_color=AMBER if ready else OFF_BG, hover_color="#D9922C")
        else:
            self.main_btn.configure(text="Start", image=self.icon(G_PLAY, "#FFFFFF", 12), state="normal",
                                    fg_color=ACCENT, hover_color=ACCENT_DARK)
        self.stop_btn.set_look(color=RED if busy else OFF_TEXT)
        self.stop_btn.set_enabled(busy)
        for button in self.tool_buttons:
            button.set_enabled(not busy)
        self.enter_btn.configure(state="disabled" if busy else "normal")
        if was_busy and not busy:
            self.textbox.configure(state="normal")
            if self._minimized_by_us:
                self._minimized_by_us = False
                self._restore(activate=False)

    # ----- hotkeys ------------------------------------------------------------------------------

    def _stop_listener(self) -> None:
        if self.listener is not None:
            self.listener.stop()
            self.listener = None

    def _register_hotkeys(self, startup: bool = False) -> None:
        self._stop_listener()
        bindings = self.cfg.hotkeys()
        problems = hk.check_bindings(bindings)
        usable = {action: key for action, key in bindings.items() if action not in problems}
        self.listener = hk.create_listener(usable, self._on_hotkey)
        self.listener.start()
        messages = list(problems.values())
        for action in self.listener.failed:
            messages.append(f"{bindings[action]} ({hk.ACTION_LABELS[action].lower()}) is taken by another "
                            "app. Click it to choose another key.")
        if messages:
            self.hotkey_status.configure(text="\n".join(messages), text_color=RED)
            if startup:
                self._select_tab("settings", expand=False)
        else:
            self.hotkey_status.configure(text="✓ Hotkeys are active.", text_color=GREEN)
        self._refresh_hotkey_texts()

    def _refresh_hotkey_texts(self) -> None:
        bindings = self.cfg.hotkeys()
        for action, button in self.hotkey_buttons.items():
            button.configure(text=bindings[action], fg_color=FIELD)
        self._shown.pop("stats", None)

    def _reset_hotkeys(self) -> None:
        if self.engine.busy:
            return
        self._end_capture(restart=False)
        for action, key in hk.DEFAULTS.items():
            setattr(self.cfg, f"hotkey_{action}", key)
        self._schedule_save()
        self._register_hotkeys()

    def _begin_capture(self, action: str) -> None:
        if self.engine.busy:
            self.hotkey_status.configure(text="Stop typing before changing hotkeys.", text_color=RED)
            return
        self._end_capture(restart=False)
        self._stop_listener()  # otherwise the current hotkeys would swallow the key press
        self._capture = action
        self._capture_mods = set()
        self.hotkey_buttons[action].configure(text="Press keys…", fg_color="#4A3A1E")
        self.hotkey_status.configure(text="Press the new key combination. Esc cancels.", text_color=MUTED)
        self._capture_binds = [
            ("<KeyPress>", self.bind("<KeyPress>", self._on_capture_press, add="+")),
            ("<KeyRelease>", self.bind("<KeyRelease>", self._on_capture_release, add="+")),
        ]
        self.focus_force()

    def _end_capture(self, restart: bool = True) -> None:
        if self._capture is None:
            return
        self._capture = None
        for sequence, funcid in self._capture_binds:
            self.unbind(sequence, funcid)
        self._capture_binds = []
        if restart:
            self._register_hotkeys()

    def _event_key(self, event) -> tuple[str | None, str | None]:
        """(key name, modifier name) for a Tk key event."""
        if IS_WINDOWS:
            return hk.VK_TO_NAME.get(event.keycode), hk.VK_MODIFIERS.get(event.keycode)
        return hk.KEYSYM_TO_NAME.get(event.keysym), hk.KEYSYM_MODIFIERS.get(event.keysym)

    def _on_capture_press(self, event):
        action = self._capture
        if action is None:
            return None
        name, modifier = self._event_key(event)
        if modifier:
            self._capture_mods.add(modifier)
            held = "+".join(m for m in hk.MODIFIERS if m in self._capture_mods)
            self.hotkey_buttons[action].configure(text=f"{held}+…")
            return "break"
        if event.keysym == "Escape":
            self._end_capture()
            return "break"
        if name is None:
            self.hotkey_status.configure(text="That key can't be used. Try F1–F24 or add Ctrl / Alt.",
                                         text_color=RED)
            return "break"
        combo = str(hk.Hotkey(frozenset(self._capture_mods), name))
        bindings = self.cfg.hotkeys()
        bindings[action] = combo
        problem = hk.check_bindings(bindings).get(action)
        if problem:
            self.hotkey_status.configure(text=problem, text_color=RED)
            self._capture_mods = set()
            self.hotkey_buttons[action].configure(text="Press keys…")
            return "break"
        setattr(self.cfg, f"hotkey_{action}", combo)
        self._schedule_save()
        self._end_capture()
        return "break"

    def _on_capture_release(self, event):
        if self._capture is None:
            return None
        _, modifier = self._event_key(event)
        if modifier:
            self._capture_mods.discard(modifier)
            if not self._capture_mods:
                self.hotkey_buttons[self._capture].configure(text="Press keys…")
        return "break"

    # ----- shutdown ------------------------------------------------------------------------------

    def report_callback_exception(self, exc, val, tb) -> None:
        log.error("UI error", exc_info=(exc, val, tb))
        try:
            self._note(f"Something went wrong: {val}")
        except tk.TclError:
            pass  # the window is already gone

    def _on_close(self) -> None:
        try:
            self.cfg.geometry = f"+{self.winfo_x()}+{self.winfo_y()}"
            # Tearing down a few hundred widgets takes a couple of seconds while visible,
            # so hide the window first: it closes at once and the rest happens unseen.
            self.withdraw()
        except tk.TclError:
            pass
        self.engine.stop()
        self.engine.join(1.5)
        self._stop_listener()
        settings_mod.save(self.cfg)
        self.destroy()


def _setup_logging() -> None:
    folder = settings_mod.config_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(
            folder / "human-typer.log", maxBytes=500_000, backupCount=1, encoding="utf-8"
        )
    except OSError:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    log.info("%s %s starting", APP_NAME, __version__)


def main() -> None:
    _setup_logging()
    app = App()
    app.mainloop()
