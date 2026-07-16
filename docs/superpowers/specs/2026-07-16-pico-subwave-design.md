# pico-subwave — design

Date: 2026-07-16
Status: approved (pending spec review)

## Overview

A desk mini player for [SUB/WAVE](https://radio.klair.co) running MicroPython on a
Raspberry Pi Pico 2 W in a Pimoroni Pico Explorer Base. It polls the station for
now-playing metadata, renders it on the built-in 240x240 LCD, and lets the operator
skip the current track from a physical button.

Subwave is a single shared broadcast: **skip affects every listener**, not just this
device. The Pico is an operator console, not a personal remote. This is a deliberate
constraint of the platform, not an oversight — the web player and native app omit
skip from OS media controls for exactly this reason.

## Verified facts

Everything below was confirmed against real hardware and the live API on 2026-07-16.
Where the Subwave docs disagree, the observed behaviour wins.

### Hardware

| Property | Value |
|---|---|
| Board | Raspberry Pi Pico 2 W (RP2350) |
| Firmware | MicroPython 1.27.0-preview, build `pico2_w_2025_09_19` |
| Pimoroni modules | `picographics` and `pimoroni` present; `DISPLAY_PICO_EXPLORER` available |
| Free RAM at rest | ~436 KB |
| Serial | `/dev/ttyACM0`, driven by `mpremote` |

### Network topology

The Pico cannot reach the Subwave host on the LAN, and this is load-bearing.

| | Network | Gateway |
|---|---|---|
| Subwave host (wired) | `192.168.1.x` | `192.168.1.1` (inner router) |
| Pico (WiFi, upstream router) | `192.168.2.x` | `192.168.2.1` (upstream hub) |

The inner router sits behind the upstream hub and NATs. Traffic flows **one way
only**: host → Pico works; **Pico → the host's LAN address times out**. The inner
router's own SSIDs are not visible to the Pico — it failed with status `-2` (no such
AP) on each, and a full 2.4 GHz scan shows no BSSID for it. The Pico W radio is
2.4 GHz-only, so if that router is 5 GHz-only it can never join.

**Consequence:** the device talks to the public deployment at `https://radio.klair.co`
over the internet. This also rules out Subwave's outbound webhooks — they could never
reach the Pico behind the upstream NAT — so **polling is the only viable transport**,
not merely the simpler one.

### API

The public deployment uses the **Caddy topology with the `/api` prefix**. (The local
`docker-compose.byo.yml` install serves routes at the root on `:7701`; that install is
a different deployment and is currently broken. Do not follow its paths.)

```
GET  https://radio.klair.co/api/now-playing   # public, no auth, 2.3 KB
POST https://radio.klair.co/api/dj/skip       # Basic auth, no body -> {"ok":true}
GET  https://radio.klair.co/api/state         # public, no auth, 22 KB
```

Measured from the Pico itself:

| Metric | Value |
|---|---|
| TLS handshake to Cloudflare | 633 ms |
| Full `GET /api/now-playing` | 701 ms |
| RAM consumed by one fetch | ~9 KB (435 → 426 KB free) |
| Transfer encoding | **chunked** |
| TLS | TLS 1.3, HTTP/1.1 (no ALPN offered, so Cloudflare does not force h2) |

**`Transfer-Encoding: chunked` is the critical finding.** pico-hook's `ntfy.py:_http_get`
returns everything after the header break with no de-chunking. Against Cloudflare it
yields `8c1\r\n{...}\r\n0\r\n\r\n` and `json.loads` fails. ntfy.sh happens not to chunk,
which is why the bug has never surfaced. **`http.py` must decode chunked bodies.**

### Payload shape

`/api/now-playing` (2.3 KB), fields we consume:

```json
{
  "nowPlaying": {
    "title": "Who Detached Us (feat. Steve Jobs)",
    "artist": "Nipsey Hussle",
    "album": "TMC (Acapellas)",
    "subsonic_id": "MPlyV4rcbMmokNX6dA66II",
    "timestamp": 1784213802,
    "duration": 280,
    "genre": "Hip-Hop",
    "bpm": 86.1,
    "musicalKey": "8A",
    "moods": ["reflective", "focus"],
    "energy": "low",
    "year": 2013
  },
  "dj": { "name": "Jagga", "tagline": "...", "avatar": "...", "station": "SUB/WAVE" },
  "listeners": { "current": 1, "peak": 1 },
  "streamOnline": true
}
```

Gotchas, all of which are normal states rather than errors:

- **`listeners` is an object `{current, peak}`, not the bare integer the docs show.**
  Confirmed against the live API. Rendering the raw value puts
  `{'current': 1, 'peak': 1}` through a 14-character status bar. `parse_listeners()`
  accepts both shapes.
- **`nowPlaying` can be `null`** — station off air, or a torn read of the shared file.
- **There is no `elapsed` field.** Derive it as `now − timestamp`. `timestamp` is unix
  **seconds** on the *server's* clock (everything else in the API is epoch ms). This
  makes NTP sync mandatory, not optional.
- **`duration` (seconds) may be absent** — Liquidsoap's annotate metadata carries no
  duration and the backfill from the queue/library DB can miss. Degrade to elapsed-only.
- **`bpm` / `musicalKey` / `moods` / `genre` / `energy` / `year` appear only once the
  analyzer has tagged the track.** Render `—` when missing.
- `context.time` is an **object** (`{period, mood, vibe, show}`), not the string the
  Subsonic docs suggest. We don't consume it, but don't assume otherwise.

`/api/state` is **22 KB**, dominated by `djLog`, and `upcoming` typically holds only
1–2 entries. Items are `{subsonic_id, title, artist, album, requestedBy, queuedAt, sent}`.
Fetched **on demand only** (never polled) — a 22 KB read peaks well inside our headroom.

### Auth and the lockout hazard

```
Authorization: Basic base64(ADMIN_USER + ":" + ADMIN_PASS)
```

`requireAdmin` allows **10 failed attempts per IP, then 429s that IP for 15 minutes**
with a `Retry-After` header. The Pico and the developer machine egress through the same
public IP, so a device stuck in a retry loop locks the human out of Subwave admin too.
This shapes the error handling below and is the single most important operational
constraint in this design.

## Architecture

New project at `/home/klair/Projects/pico/pico-subwave`, following pico-hook's house
style: async tasks, lazy imports, `gc.collect()` at boot stages, hand-rolled socket HTTP
(no `urequests`), secrets in a gitignored config module.

| Module | Purpose | Origin |
|---|---|---|
| `main.py` | Boot, WiFi, NTP, task orchestration | adapted from pico-hook |
| `config.py` | Base URL, pins, timings, colours | adapted |
| `wifi.py` | STA connect + NTP sync | **copied verbatim** |
| `buzzer.py` | Skip confirm / error tones | **copied verbatim** |
| `http.py` | `get()` / `post()`, TLS, headers, **chunked decode** | generalised from `ntfy.py` |
| `subwave.py` | `now_playing()`, `state()`, `skip()`; parsing | new |
| `buttons.py` | Debounced A/B/X/Y, short vs long press | new |
| `screens.py` | Screen renderers + backlight | new |
| `subwave_config.py` | Host + admin credentials — **gitignored** | new |

Each module has one job and a narrow interface. `subwave.py` returns plain dicts and
never touches the display; `screens.py` renders dicts and never does I/O. That split is
what makes the logic testable off-device.

### Async tasks

Three concurrent tasks, mirroring pico-hook's pattern:

1. `poll_loop()` — every 5 s, fetch `/api/now-playing`, update shared state.
2. `button_loop()` — ~20 ms tick, debounce, dispatch events.
3. `render_loop()` — every 1 s, redraw so the progress bar ticks between polls.

A fresh TCP+TLS connection per poll (701 ms), as measured. Keep-alive would cut this to
~70 ms but needs stale-socket detection and reconnect logic, and Cloudflare drops idle
connections anyway. On a USB-powered desk device the handshake cost buys nothing back;
reconnecting is simpler and self-heals after WiFi drops.

### Pin mapping (Pico Explorer Base)

| Function | Pin |
|---|---|
| Display | built-in, `DISPLAY_PICO_EXPLORER` |
| Button A / B / X / Y | GP12 / GP13 / GP14 / GP15 |
| Buzzer | GP0 (passive buzzer via jumper) |

Note pico-robot's CLAUDE.md lists `GP13=X, GP14=B`; pico-hook lists `GP13=B, GP14=X`.
pico-hook matches the Pimoroni pinout and is correct. **Verify on-device before relying
on it** — it is one `Button(n).read()` call to check.

## Screens

Status bar reuses pico-hook's look (dark bar, green text): DJ name, listener count, and
a poll-health indicator. Body uses `bitmap8`. At `SCALE = 2` a line holds
`BODY_W / (8 * SCALE)` = `232 / 16` = **14 characters** — narrow, so titles wrap to two
lines and truncate with `…` beyond that.

- **A — Now Playing** (default): title (scale 2, white, up to 2 lines), artist (scale 2,
  cyan), album (scale 1, dim), progress bar with `1:23 / 4:40`. No `duration` → elapsed
  only, no bar. `nowPlaying: null` → **OFF AIR**.
- **B — Up Next**: on-demand `GET /api/state`, lists `upcoming` (usually 1–2 items).
  Empty → "nothing queued".
- **X — Detail**: BPM, key, mood, genre, energy, year. `—` for fields the analyzer
  hasn't filled.
- **Y — Backlight**: toggle `set_backlight()` between full and off. Any button wakes.

## Skip

**Hold A for ~1 s**, not a tap. Two reasons: A is also the now-playing screen button, so
hold disambiguates; and skip affects every listener, so it deserves deliberate intent.

Feedback: rising two-tone beep on success, low buzz on failure. The screen shows
`SKIPPING…` until the next poll confirms a new track.

### Failure handling — the 10-attempt budget

| Response | Behaviour |
|---|---|
| `200` | success tone; force an immediate poll rather than waiting 5 s |
| `401` | **latch into failed-auth state; refuse all further skips until reboot.** Display `AUTH FAIL — check config` |
| `429` | read `Retry-After`, display the cooldown, refuse skips until it elapses |
| `5xx` / timeout | error tone, display transient error, allow retry (the mixer is unreachable — this is not an auth failure and doesn't consume the budget) |

The `401` latch is the important one. A naive retry loop burns all 10 attempts in
seconds and locks the household IP out of Subwave admin for 15 minutes. **Polling is
never affected** — `/api/now-playing` is public and the client must never attach
credentials to it.

## Error handling

Every failure degrades to a visible state rather than a crash or a blank screen:

| Condition | Behaviour |
|---|---|
| WiFi lost | status indicator red; keep retrying; keep showing last known track |
| HTTP timeout / TLS error | keep last known track; mark stale after 3 consecutive misses |
| Malformed / truncated JSON | skip that poll, leave state untouched |
| `nowPlaying: null` | **OFF AIR** screen |
| Missing `duration` | elapsed-only readout, no progress bar |
| Missing analyzer fields | `—` in the detail screen |
| Clock unsynced | elapsed is meaningless; suppress the bar rather than show a wrong one |

## Configuration

`src/config.py` — committed:

```python
API_BASE = "https://radio.klair.co/api"   # one knob; swap for LAN base if topology changes
POLL_S = 5
```

`src/subwave_config.py` — **gitignored**, with a committed `.template.py` alongside:

```python
ADMIN_USER = "admin"
ADMIN_PASS = "..."
```

The single `API_BASE` string absorbs any future topology change — moving to a LAN host
or the byo root-path layout is a one-line edit.

## Testing

`subwave.py` parsing and `screens.py` layout are pure functions over dicts, so they run
under CPython on the host against **real captured fixtures**, already saved:

- `tests/fixtures/now-playing.json` (2296 B, live capture)
- `tests/fixtures/state.json` (22885 B, live capture)

Derived fixtures to hand-author from these, covering the documented degradations:
`nowPlaying: null`, missing `duration`, missing analyzer fields, empty `upcoming`.

`http.py`'s chunked decoder gets unit tests against synthetic chunked bodies including
a multi-chunk case — the live payload arrives as a single chunk, so single-chunk-only
tests would not exercise the loop.

Hardware modules (`display`, `buttons`, `buzzer`) are verified on-device.

## Out of scope for v1

- **TLS certificate pinning.** MicroPython does no certificate validation by default, so
  admin credentials cross the internet encrypted but unauthenticated — a MITM on hostile
  WiFi could capture them. Pinning was attempted and **hard-wedged the board twice**,
  requiring physical replug: `ssl.wrap_socket(cert_reqs=ssl.CERT_REQUIRED, cadata=...)`
  hangs on this firmware, with the cert supplied both inline and as a file. Plain TLS
  works reliably. Deferred deliberately; this matches pico-hook's existing ntfy client,
  though ntfy has no credentials to steal and this does. Follow-up should try
  `ssl.SSLContext` + `load_verify_locations()` with the clock NTP-synced first, and embed
  both GTS R4 (525 B) and ISRG Root X1 (1391 B) since Cloudflare rotates issuers.
- **Album artwork.** `/api/cover/:id` returns full-size JPEG with no resize parameter;
  decoding and scaling on-device is a project of its own.
- **Webhook push.** Impossible with the current NAT topology.
- **Transport controls beyond skip.** No pause/play/previous/volume exists — it's a live
  broadcast, and the Pico isn't playing the audio.
- **Playing the stream.** The Explorer Base has a buzzer, not an audio DAC.

## Open items

1. **`ADMIN_PASS` for `radio.klair.co`** — not in this repo; the local `.env` belongs to
   a different deployment. `ADMIN_USER` is `admin`. Must be supplied before skip can be
   tested. Do not guess: wrong attempts consume the 10-attempt budget.
2. **Back up zclaw-pico before flashing.** The device currently runs zclaw-pico, and its
   on-device `wifi_config.py` has **drifted from the repo** — it is joined to a
   different SSID than the repo's copy names. Pull all files off the device before the
   first push.
