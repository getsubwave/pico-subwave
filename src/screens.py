"""LCD rendering for the Pico Explorer Base 240x240 IPS.

Renders state dicts and does no I/O -- subwave.py fetches, this draws. The
layout helpers (wrap, truncate, fmt_mmss) are pure and unit-tested on the
host; picographics is imported lazily inside init() so the module stays
importable under CPython.

bitmap8 is 8px per character at scale 1, so a full-width line holds
232 // (8 * scale) characters -- only 14 at scale 2. Titles are long and the
screen is narrow, which drives most of the layout decisions here.
"""

import time

import config

NOW = "now"
NEXT = "next"
DETAIL = "detail"

_display = None
_backlight_on = True

_pen = {}

BODY_W = config.WIDTH - config.PAD * 2


# --- pure layout helpers -------------------------------------------------

def chars_per_line(scale):
    return BODY_W // (8 * scale)


def truncate(text, limit):
    """Shorten to `limit` chars, marking elision with a trailing period."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return "."
    return text[:limit - 1] + "."


def wrap(text, scale, max_lines):
    """Word-wrap into at most max_lines lines, truncating the last if needed."""
    limit = chars_per_line(scale)
    if limit <= 0 or not text:
        return []
    words = text.split()
    lines = []
    current = ""
    for word in words:
        candidate = word if not current else current + " " + word
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        if len(lines) >= max_lines:
            break
        while len(word) > limit:
            lines.append(word[:limit])
            word = word[limit:]
            if len(lines) >= max_lines:
                break
        current = word
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    if lines and len(" ".join(words)) > sum(len(l) for l in lines) + len(lines) - 1:
        lines[-1] = truncate(lines[-1], limit)
    return lines


def fmt_mmss(seconds):
    if seconds is None or seconds < 0:
        return "--:--"
    m = seconds // 60
    s = seconds % 60
    return "%d:%02d" % (m, s)


# --- display plumbing ----------------------------------------------------

def init():
    global _display, _pen
    from picographics import PicoGraphics, DISPLAY_PICO_EXPLORER

    _display = PicoGraphics(display=DISPLAY_PICO_EXPLORER)
    _pen = {
        "white": _display.create_pen(255, 255, 255),
        "cyan": _display.create_pen(79, 195, 247),
        "green": _display.create_pen(80, 200, 120),
        "amber": _display.create_pen(240, 180, 60),
        "red": _display.create_pen(230, 80, 80),
        "dim": _display.create_pen(110, 110, 120),
        "bar": _display.create_pen(60, 60, 80),
        "status_bg": _display.create_pen(20, 20, 45),
        "body_bg": _display.create_pen(10, 10, 25),
    }
    set_backlight(True)


def set_backlight(on):
    global _backlight_on
    _backlight_on = on
    if _display:
        _display.set_backlight(1.0 if on else 0.0)


def toggle_backlight():
    set_backlight(not _backlight_on)
    return _backlight_on


def backlight_on():
    return _backlight_on


def _text(s, x, y, scale, colour="white"):
    _display.set_pen(_pen[colour])
    _display.text(s, x, y, config.WIDTH, scale)


def _centre(s, y, scale, colour="white"):
    w = len(s) * 8 * scale
    _text(s, max(0, (config.WIDTH - w) // 2), y, scale, colour)


def boot(message):
    """Pre-WiFi splash, before any state exists."""
    if not _display:
        return
    _display.set_pen(_pen["body_bg"])
    _display.clear()
    _centre("SUB/WAVE", 90, 3, "cyan")
    _centre(message, 130, 2, "dim")
    _display.update()


# --- screens -------------------------------------------------------------

def _status_bar(state):
    _display.set_pen(_pen["status_bg"])
    _display.rectangle(0, 0, config.WIDTH, config.STATUS_H)

    feed = state.get("feed")
    dj = (feed or {}).get("dj") or "SUB/WAVE"
    listeners = (feed or {}).get("listeners")
    label = dj
    if listeners is not None:
        label = "%s  %s" % (dj, listeners)
    _text(truncate(label, chars_per_line(config.SCALE) - 1), config.PAD, 4, config.SCALE, "green")

    # Health dot, right-aligned: red = no wifi, amber = stale, green = fresh
    if not state.get("wifi", True):
        colour = "red"
    elif state.get("stale"):
        colour = "amber"
    else:
        colour = "green"
    _display.set_pen(_pen[colour])
    _display.circle(config.WIDTH - 12, config.STATUS_H // 2, 4)


def _now_screen(state):
    feed = state.get("feed")
    track = (feed or {}).get("track")

    if feed is None:
        _centre("CONNECTING", 100, 2, "dim")
        return
    if not track:
        _centre("OFF AIR", 95, 3, "red")
        _centre("nothing playing", 135, 1, "dim")
        return

    y = 34
    for line in wrap(track["title"], 2, 2):
        _text(line, config.PAD, y, 2, "white")
        y += 20

    y = 82
    if track["artist"]:
        for line in wrap(track["artist"], 2, 1):
            _text(line, config.PAD, y, 2, "cyan")
        y += 22
    if track["album"]:
        for line in wrap(track["album"], 1, 1):
            _text(line, config.PAD, y, 1, "dim")

    _progress(track, state)


def _progress(track, state):
    elapsed = state.get("elapsed")
    duration = track.get("duration")
    bar_y = 200

    if elapsed is None:
        # Clock unsynced or timestamp missing -- a wrong bar is worse than none.
        _text("--:--", config.PAD, 176, 2, "dim")
        return

    if not duration:
        # Best-effort field; absent for tracks unknown to queue and library.
        _text(fmt_mmss(elapsed), config.PAD, 176, 2, "white")
        return

    _text("%s / %s" % (fmt_mmss(elapsed), fmt_mmss(duration)), config.PAD, 176, 2, "white")

    _display.set_pen(_pen["bar"])
    _display.rectangle(config.PAD, bar_y, BODY_W, 8)
    frac = elapsed / duration
    if frac > 1:
        frac = 1
    if frac < 0:
        frac = 0
    _display.set_pen(_pen["cyan"])
    _display.rectangle(config.PAD, bar_y, int(BODY_W * frac), 8)


def _next_screen(state):
    _text("UP NEXT", config.PAD, 32, 2, "amber")
    items = state.get("upcoming")
    if items is None:
        _text("loading...", config.PAD, 70, 2, "dim")
        return
    if not items:
        _text("nothing queued", config.PAD, 70, 1, "dim")
        return
    y = 64
    for item in items:
        for line in wrap(item["title"], 2, 1):
            _text(line, config.PAD, y, 2, "white")
        y += 18
        if item["artist"]:
            for line in wrap(item["artist"], 1, 1):
                _text(line, config.PAD, y, 1, "dim")
            y += 14
        y += 6
        if y > config.HEIGHT - 20:
            break


def _detail_screen(state):
    feed = state.get("feed")
    track = (feed or {}).get("track")
    _text("TRACK INFO", config.PAD, 32, 2, "amber")
    if not track:
        _text("off air", config.PAD, 70, 2, "dim")
        return

    def fmt(value):
        # Analyzer fields only appear once a track has been tagged.
        if value is None or value == "" or value == []:
            return "-"
        if isinstance(value, list):
            return ", ".join(str(v) for v in value)
        if isinstance(value, float):
            return "%.0f" % value
        return str(value)

    rows = (
        ("BPM", fmt(track.get("bpm"))),
        ("KEY", fmt(track.get("key"))),
        ("MOOD", fmt(track.get("moods"))),
        ("GENRE", fmt(track.get("genre"))),
        ("ENERGY", fmt(track.get("energy"))),
        ("YEAR", fmt(track.get("year"))),
    )
    y = 64
    for label, value in rows:
        _text(label, config.PAD, y, 1, "dim")
        _text(truncate(value, 18), config.PAD + 58, y - 2, 2, "white")
        y += 26


def _toast(state):
    toast = state.get("toast")
    if not toast:
        return
    text, until = toast
    if time.ticks_diff(until, time.ticks_ms()) <= 0:
        return
    _display.set_pen(_pen["status_bg"])
    _display.rectangle(0, config.HEIGHT - 26, config.WIDTH, 26)
    _centre(truncate(text, chars_per_line(2)), config.HEIGHT - 20, 2, "amber")


def render(state):
    if not _display:
        return
    _display.set_pen(_pen["body_bg"])
    _display.clear()
    _status_bar(state)

    screen = state.get("screen", NOW)
    if screen == NEXT:
        _next_screen(state)
    elif screen == DETAIL:
        _detail_screen(state)
    else:
        _now_screen(state)

    _toast(state)
    _display.update()
