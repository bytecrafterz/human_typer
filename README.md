# Human Typer

A desktop app that types your text into whatever field has the cursor (any app: browser,
Word, chat, code editor), one key at a time, with the rhythm of a real person.

## Start

* **Double-click `Human Typer.bat`** (uses `.venv`; no console window), or
* **`dist\HumanTyper.exe`**: a single file that runs on any Windows PC without Python.

First time on another PC with Python: run `setup.bat` (creates `.venv`, installs
`requirements.txt`). To rebuild the exe: `build_exe.bat`.

## The window

A small dark widget (about 355 x 470) with rounded corners and its own title bar. The corners are
drawn by the app itself, so they are round on every Windows version, also on servers and virtual
machines where Windows draws square windows.

* **Title bar**: drag it to move the window. On the right, round buttons:
  * **collapse** hides the panel and leaves only the gauges and the controls;
  * the **pin** keeps Human Typer on top of other windows (blue when on);
  * minimize and close.
  Position, pin and collapsed state are remembered.
* **Four gauge tabs**, each also a live readout:

  | Tab | Gauge shows |
  | --- | --- |
  | **Text** | progress of the current run (green when done) |
  | **Speed** | target WPM; live WPM while typing; achieved WPM when done |
  | **Timing** | estimated time; time left while typing; actual typing time when done |
  | **Settings** | gear icon |

* **Panel** (a rounded card) for the selected tab. On the Text tab its header holds the
  character count and the **paste**, **open a text file** and **clear** buttons; the other tabs
  have collapsible groups (click a group's header).
* **Status line**: state and message, with progress (or the hotkeys when idle; hover them for
  what each does).
* **Controls**: the **Enter** switch on the left (blue when on: press Enter after the last
  character), the round **Stop** and the main **Start / Pause / Resume** button on the right.
  Hover any button for a tooltip.

## Use

1. Paste, type or open a text file in the **Text** tab.
2. Either click **Start**: a countdown runs (3 s by default) while you click into the target
   field; if you're still in Human Typer when it ends, it waits until you click somewhere else.
3. Or put the cursor in the target field and press **F6**: it starts right away.
4. **F7** pauses and resumes, **F10** stops. These hotkeys work in every app while Human Typer
   is open, and can be changed under *Settings → Hotkeys* (click, then press the new combination).

While it types, the text greys out what's done and highlights the next character, and the
gauges count along. Collapsed and pinned, it makes a small always-visible control strip.

To send what it typed (a chat message, a search, a form), turn on the **Enter** button at the
bottom left before you start. After the last character it waits a moment, as if reading the text over, and
presses plain Enter in the same field, even with *Line breaks: Shift+Enter* or *Ctrl+Enter* and even while you work
in another window. Spaces and line breaks at the very end of the text are left out, so it never
sends an empty line first.

## Working in other windows while it types

By default (*Settings → When I switch windows: Keep typing*) you can leave the field once
typing has started and do other things: the text keeps going into **the field you started in**,
never into the window you're using. The status line says *"Typing into … in the background"*.

* Works with **Chromium browsers and Electron apps** and **standard Windows text boxes**.
  Tested with Chrome, Edge and Notepad; other Chromium-based browsers (Brave, Opera, Vivaldi…), Electron
  apps (VS Code, Slack…) and Edit / RichEdit / Scintilla text boxes use the same mechanism.
* It **waits**, and carries on by itself once the reason is gone, when:
  * the target app only takes typing while it's in front (Firefox, Word, Java and Qt apps…):
    it continues when you click back into it;
  * the target window is **minimized**, or (browsers) **completely covered** by other windows,
    or the screen is **locked**. A partly visible browser is fine; side-by-side windows are ideal;
  * the target window now shows **another tab or page** (its title changed): it continues when
    you switch back to the tab. To type into the new page instead, click into its field and
    press **F7** twice;
  * you're using **another window of the same app** (for example another window of the same
    browser profile).
* Press **F7** during a wait to turn it into a normal pause.
* *Send characters as* applies in the background too: with *Real keys* (the default) every key
  arrives as key down, character and key up, with Shift or Ctrl pressed and released around it,
  so web pages see the same keyboard events as when you type yourself.

Choose *Pause* to get the old behaviour: typing pauses as soon as another window becomes active.

## Settings

| Tab | Setting | What it does |
| --- | --- | --- |
| Speed | Words per minute | Overall speed **including** pauses and corrections (1 word = 5 characters). Presets 35 / 55 / 80 / 110. |
| | Rhythm: natural variation | How uneven the gaps between keys are (log-normal, with rare hesitations). |
| | Rhythm: speed drift | Slow speeding up and slowing down over time. |
| Timing | Pauses before the next word | Between words / after commas / after sentences / new paragraph; each varies randomly around its value. |
| | Thinking pauses | Chance per word of stopping to think, and the longest such pause. |
| | Mistakes | Off by default. Hits a neighbouring key, swaps two letters or doubles one, notices a few keys later, backspaces and fixes it. Letters a-z only. |
| Settings | Send characters as | **Real keys** (default) presses the actual keys of the target window's keyboard layout the way a person does: Shift, AltGr (`@`, `€` on Spanish or Portuguese keyboards) and accent keys (á = ´ then a, ã = ~ then a). Apps and web pages get key down, the character and key up, with the right `key` and `code` (`KeyA`, `Digit1`, `Dead`, `AltGraph`…), in front and in the background. Characters the layout can't type (emoji; accented letters on a US layout) go as Unicode; in front also letters while Caps Lock is on. **Unicode** sends only the characters (a web page sees no key down or key up for letters): any language, and the one to use with Chinese or Japanese input. |
| | Line breaks | Enter, Shift+Enter or Ctrl+Enter: whichever starts a new line in your app (Shift+ or Ctrl+Enter for chat apps where Enter sends). Ctrl+Enter only works where the app uses it, the same as when you press it yourself: plain browser text boxes ignore it, Gmail and Outlook send, Word adds a page break. |
| | Tab characters | Tab key, or 4 spaces (in browsers Tab jumps to the next field). |
| | Skip indentation | Drops leading spaces/tabs after line breaks, for editors that auto-indent. |
| | Press Enter when done | Off by default. One plain Enter after the last character (to send a chat message); same as the **Enter** button at the bottom left. Its short pause doesn't count toward the WPM. |
| | Countdown after Start | Seconds to click into the target after pressing Start (0–10). |
| | When I switch windows | **Keep typing** (default): the text keeps going into the field you started in while you work elsewhere (see above). **Pause**: typing pauses as soon as another window becomes active. |
| | Minimize while typing / keep on top | Window behaviour; *keep on top* is the same as the pin. |
| | Hotkeys | Start, pause/resume, stop; Reset restores F6 / F7 / F10. |

If the pauses are too long for the chosen speed, the line under the text says so
(for example "≈128 WPM (shorten the pauses to reach 140)"): keys are never pushed faster than
about 2.2× the base rate just to make up for pauses.

Settings are saved automatically in `%APPDATA%\HumanTyper\settings.json`; errors are logged to
`human-typer.log` in the same folder.

## How the timing works

The whole run is planned before the first key (`human_typer/planner.py`):

* Base interval per key from the WPM.
* Shaped by what is typed: common letter pairs (th, he, in, qu…) and alternating hands are
  quicker; the same finger twice, capitals (Shift), digits, symbols and non-ASCII characters slower;
  the space bar quick.
* Log-normal random variation, a slow random "rhythm drift", and occasional brief hesitations.
* Pauses before the next word: word < comma < sentence < paragraph, plus random thinking pauses.
* Optional typos with realistic corrections.
* Each key is held down 60–110 ms (never overlapping the next press).
* Finally all key intervals are scaled so the total time matches the chosen WPM.

While the target is in front, keys go through `SendInput` like a real keyboard. Once you switch
away, each key goes to the remembered field as window messages (key down, character, key up, in
order, with the key's scan code; an accent key sends `WM_DEADCHAR` like Windows does), and the
field's thread is told that exactly the needed Shift, Ctrl or AltGr is held while it handles them.
Which keys make a character comes from the layout itself: `VkKeyScanEx`/`ToUnicodeEx` (always
with the flag that leaves the keyboard state alone) and the layout DLL's dead-key table
(`KbdLayerDescriptor`). Chromium apps ignore keys while they think they're
inactive, so they are first made the active window of **their own thread** (`AttachThreadInput`
+ `SetActiveWindow`); the foreground window you're working in doesn't change.

User-perceived characters are sent as one keystroke: é written as e + accent, flags,
skin-tone emoji, family emoji, keycaps, Hangul syllables.

## Safety

* Never types into Human Typer's own window.
* Types only into the window that was in front when it started: in the background while you
  work elsewhere, or (with *Pause*) not at all until you resume. Text never lands in the window
  you switched to.
* Waits while you physically hold Ctrl / Alt / Shift / Win, so characters can't turn into
  shortcuts (for example right after pressing a hotkey that uses modifiers).
* Hotkeys that would block normal typing (a bare letter, digit, Space…) are refused.

## Limits

* Windows won't let a normal program type into an app that runs **as administrator**. Run
  Human Typer as administrator too in that case.
* Editors that auto-close brackets/quotes or auto-complete words will add their own characters;
  turn that off in the editor, or use *Skip indentation* for auto-indent.
* Some games and remote-desktop clients ignore Unicode input: keep *Real keys*.
* *Real keys* can only press keys the target window's keyboard layout has. For Spanish or
  Portuguese text, switch that window to a Spanish, Portuguese or United States-International
  layout (Win+Space) before starting; on a US layout accented letters go as Unicode.
* With an IME active (Chinese/Japanese input), Unicode mode is the one to use.
* Windows itself marks keys from `SendInput` as injected. Web pages and normal apps can't see
  that mark, but low-level keyboard hooks can (anti-cheat, some exam and monitoring software).
* macOS / Linux: the code has a `pynput` path (needs `pip install pynput`; on macOS allow
  Accessibility access), but it has only been tested on Windows. Background typing and the
  window checks are Windows-only.
* Background typing into a browser needs its window at least partly visible: Chromium treats a
  fully covered window as hidden and ignores keys sent to it. Human Typer detects that and waits.

## Code

```
human_typer/
  planner.py     text -> timed keystroke plan (the human model)
  text_units.py  grapheme clusters (é, emoji, flags…) without extra packages
  engine.py      runs a plan on a worker thread: countdown, target tracking, background
                 typing, waits, pause/resume/stop
  backends.py    Windows SendInput backend + background target, pynput fallback, recorder
  win32.py       ctypes bindings (SendInput, keyboard layouts, windows, RegisterHotKey,
                 window messages, covered-window check, borderless-window support)
  hotkeys.py     hotkey parsing/validation and the global listeners
  settings.py    settings dataclass + JSON storage
  gui.py         the CustomTkinter widget window (gauge tabs, pin, collapse)
tests/test_core.py        planner, hotkeys, settings, engine
tests/test_background.py  keep typing while you work elsewhere (simulated windows)
```

Tests: `.venv\Scripts\python -m pytest -q` (70 tests: graphemes, plan reproduces the text with and
without typos, WPM calibration, rhythm statistics, Enter when done, hotkeys, settings, engine pause/resume/stop,
background typing and every wait: other app, minimized, covered, locked, other tab, same app,
closed window).
