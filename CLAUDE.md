# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

pico-subwave is a desk mini player for the SUB/WAVE AI radio station, running MicroPython
on a Raspberry Pi Pico 2 W in a Pimoroni Pico Explorer Base. It polls the station's public
API for now-playing metadata, renders it on the 240x240 LCD, and skips the current track
on a long-press of button A.

SUB/WAVE is a single shared broadcast. **Skip affects every listener**, so it's an
operator override, gated behind a deliberate 1s hold. There is no listener-facing skip by
design, and no pause/play/previous/volume exists at all — it's a live stream and the Pico
isn't playing the audio.

## Development Commands

```bash
./push.sh                          # deploy to device (refuses if config files are missing)
python3 -m pytest tests/ -q        # host tests for parsing + layout
mpremote repl                      # watch the device log
mpremote cp src/main.py :main.py   # single file
mpremote reset
```

## Architecture

### Async tasks

Three concurrent asyncio tasks from `main.py`:

1. `poll_loop()` — `GET /api/now-playing` every `POLL_S` (5s)
2. `render_loop()` — redraw every `RENDER_S` (1s), so the progress bar ticks between polls
3. `Buttons.loop()` — 20ms debounce tick

`_poll_now` is an `asyncio.Event` that forces an immediate poll after a successful skip
rather than waiting out the interval.

### Module boundaries

`subwave.py` fetches and returns dicts; it never touches the display. `screens.py` renders
dicts; it never does I/O. Keep this split — it's what makes the parsing and layout logic
testable under CPython against captured fixtures.

| Module | Purpose |
|---|---|
| `main.py` | Boot, WiFi, task orchestration, button dispatch |
| `config.py` | `API_BASE`, pins, timings, tones |
| `net.py` | HTTP/HTTPS client, chunked decoding |
| `subwave.py` | API client, pure parsers, skip auth latch |
| `screens.py` | LCD rendering, pure layout helpers |
| `buttons.py` | Debounced A/B/X/Y, short vs long press |
| `wifi.py`, `buzzer.py` | copied verbatim from pico-hook |

## Hard-won constraints

These are all verified against real hardware and the live API. Don't regress them.

- **Cloudflare returns `Transfer-Encoding: chunked`.** pico-hook's `ntfy.py:_http_get`
  does not de-chunk; it only works against ntfy.sh because ntfy doesn't chunk. `net.py`
  handles it. Never copy the old helper into this project.
- **The module is `net.py`, not `http.py`.** `http` shadows a CPython stdlib package and
  breaks host test collection.
- **NTP sync is mandatory.** The API has no `elapsed` field — it's derived as
  `now - timestamp` against the *server's* clock. `timestamp` is unix **seconds**; the
  rest of the API uses epoch **milliseconds**. `elapsed_s()` returns `None` rather than a
  wrong number when the clock is unsynced, and the bar is suppressed.
- **The 10-attempt lockout is the sharpest edge here.** Subwave allows 10 failed admin
  attempts per IP, then 429s that IP for 15 minutes. The Pico shares a public IP with the
  developer's machine, so a retry loop locks the human out of Subwave admin. On 401,
  `subwave.py` **latches** and refuses further skips until reboot. Never add a retry on
  401. Never attach credentials to `/now-playing` — it's public.
- **`API_BASE` is one knob.** The public deployment uses the Caddy topology with an `/api`
  prefix. A local `docker-compose.byo.yml` install serves routes at the *root* on `:7701`.
  Don't hardcode paths assuming either.
- **Fields that are normal to be missing:** `nowPlaying` (null when off air or on a torn
  read), `duration` (absent when neither queue nor library knows it), and all analyzer
  fields (`bpm`, `musicalKey`, `moods`, `genre`, `energy`, `year`). These are states, not
  errors.
- **Button pins:** GP12=A, GP13=B, GP14=X, GP15=Y. pico-robot's CLAUDE.md swaps B and X
  and is wrong; pico-hook matches the Pimoroni pinout.
- **The screen is narrow.** bitmap8 at `SCALE=2` gives 14 chars per line. Titles routinely
  exceed this, so wrapping and truncation are load-bearing.
- **TLS is unvalidated.** MicroPython performs no certificate validation by default, so
  admin credentials cross the internet encrypted but unauthenticated. Pinning with
  `ssl.wrap_socket(cert_reqs=CERT_REQUIRED, cadata=...)` **hard-wedges this firmware
  build** (requires physical replug) — attempted with the cert both inline and as a file.
  A retry should use `ssl.SSLContext` + `load_verify_locations()` with the clock synced
  first.

## Network topology note

The Pico cannot reach the LAN Subwave host: it sits on the upstream router's WiFi subnet
(192.168.2.x) while the Subwave machine is behind a second router on 192.168.1.x that
NATs. Traffic flows host → Pico only. Hence the public `radio.klair.co` endpoint, and
hence polling — Subwave's outbound webhooks could never reach the device.

## Blocking I/O caveat

`net.py` uses blocking sockets, so each poll stalls the event loop for ~700ms (633ms of
that is the TLS handshake). Acceptable on a USB-powered desk device; if it ever matters,
move to `asyncio` streams rather than adding threads.

## Firmware Requirements

Pimoroni MicroPython firmware (provides `picographics`, `pimoroni`). Verified on
MicroPython 1.27.0-preview, build `pico2_w_2025_09_19`, on a Pico 2 W (RP2350).
