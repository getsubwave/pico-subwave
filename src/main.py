"""pico-subwave -- a desk mini player for SUB/WAVE.

Polls radio.klair.co for now-playing metadata, renders it on the Explorer
Base LCD, and skips the current track on a long-press of A.

Skip is an operator override: it skips for EVERY listener on the shared
stream, which is why it's gated behind a deliberate hold rather than a tap.
"""

import gc
import asyncio
import time

import config

# Shared render state. Written by poll_loop and the button handler, read by
# render_loop. Single-threaded cooperative scheduling means no locking.
state = {
    "screen": "now",
    "feed": None,       # parsed /now-playing, or None before first success
    "upcoming": None,
    "elapsed": None,
    "wifi": False,
    "stale": False,
    "toast": None,
}

_misses = 0
_poll_now = None  # asyncio.Event, created in main()


def toast(text, ms=2500):
    state["toast"] = (text, time.ticks_add(time.ticks_ms(), ms))


async def poll_loop():
    """Fetch /now-playing every POLL_S. Never sends credentials."""
    global _misses
    import subwave

    while True:
        try:
            feed = subwave.now_playing()
            if feed is None:
                _misses += 1
                if _misses >= config.STALE_AFTER_MISSES:
                    state["stale"] = True
            else:
                _misses = 0
                state["stale"] = False
                state["feed"] = feed
        except Exception as e:
            # Transport error -- keep the last known track on screen.
            print("poll:", e)
            _misses += 1
            if _misses >= config.STALE_AFTER_MISSES:
                state["stale"] = True

        gc.collect()

        try:
            await asyncio.wait_for(_poll_now.wait(), config.POLL_S)
            _poll_now.clear()
        except asyncio.TimeoutError:
            pass


async def render_loop():
    """Redraw every RENDER_S so the progress bar ticks between polls."""
    import screens
    import subwave

    while True:
        feed = state["feed"]
        track = (feed or {}).get("track")
        state["elapsed"] = subwave.elapsed_s(track) if track else None
        try:
            screens.render(state)
        except Exception as e:
            print("render:", e)
        await asyncio.sleep(config.RENDER_S)


async def do_skip():
    import buzzer
    import screens
    import subwave

    blocked = subwave.skip_blocked_reason()
    if blocked == subwave.AUTH_FAIL:
        toast("AUTH FAIL", 3000)
        await buzzer.melody(list(config.TONE_ERROR))
        return
    if blocked == subwave.RATE_LIMITED:
        toast("WAIT %ds" % subwave.blocked_seconds_left(), 3000)
        await buzzer.melody(list(config.TONE_ERROR))
        return

    toast("SKIPPING...", 4000)
    screens.render(state)
    await buzzer.melody(list(config.TONE_ARMED))

    ok, reason = subwave.skip()
    if ok:
        toast("SKIPPED", 1500)
        await buzzer.melody(list(config.TONE_SKIP_OK))
        _poll_now.set()  # confirm the new track now rather than in 5s
    elif reason == subwave.AUTH_FAIL:
        toast("AUTH FAIL", 4000)
        await buzzer.melody(list(config.TONE_ERROR))
    elif reason == subwave.RATE_LIMITED:
        toast("RATE LIMITED", 4000)
        await buzzer.melody(list(config.TONE_ERROR))
    else:
        toast("SKIP FAILED", 3000)
        await buzzer.melody(list(config.TONE_ERROR))


async def fetch_upcoming():
    import subwave
    state["upcoming"] = None
    try:
        state["upcoming"] = subwave.upcoming()
    except Exception as e:
        print("upcoming:", e)
        state["upcoming"] = []


async def on_button(name, kind):
    import buttons
    import screens

    # Any press wakes the backlight rather than acting on the screen.
    if not screens.backlight_on():
        screens.set_backlight(True)
        return

    if name == "A" and kind == buttons.LONG:
        await do_skip()
    elif name == "A":
        state["screen"] = screens.NOW
    elif name == "B":
        state["screen"] = screens.NEXT
        await fetch_upcoming()
    elif name == "X":
        state["screen"] = screens.DETAIL
    elif name == "Y":
        screens.toggle_backlight()


async def main():
    global _poll_now

    print()
    print("=============================")
    print("  pico-subwave v" + config.VERSION)
    print("=============================")
    print()

    gc.collect()
    print("Free memory:", gc.mem_free() // 1024, "KB")

    _poll_now = asyncio.Event()

    import screens
    try:
        screens.init()
        screens.boot("starting")
        print("Display: ready")
    except Exception as e:
        print("Display: init failed:", e)

    try:
        import wifi_config
    except ImportError:
        print("ERROR: wifi_config.py not found (copy the template)")
        screens.boot("no wifi config")
        return

    screens.boot("wifi...")
    import wifi
    # NTP sync happens here, and it is mandatory: elapsed is derived as
    # now - timestamp against the server's clock.
    wlan = await wifi.connect(wifi_config.WIFI_SSID, wifi_config.WIFI_PASS)
    if not wlan:
        screens.boot("wifi failed")
        print("ERROR: WiFi required.")
        return

    state["wifi"] = True
    print("IP:", wlan.ifconfig()[0])
    gc.collect()

    try:
        import subwave_config  # noqa: F401
    except ImportError:
        # Only skip needs credentials; the display works without them.
        print("WARN: subwave_config.py not found -- skip disabled")
        toast("NO CREDS", 4000)

    screens.boot("connecting")

    import buttons
    btns = buttons.Buttons(on_button)

    asyncio.create_task(poll_loop())
    asyncio.create_task(render_loop())
    asyncio.create_task(btns.loop())

    gc.collect()
    print("Free memory:", gc.mem_free() // 1024, "KB")
    print("pico-subwave ready:", config.API_BASE)
    print("Hold A to skip.")
    print()

    while True:
        await asyncio.sleep(5)
        gc.collect()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Shutting down...")
    except Exception as e:
        print("Fatal error:", e)
        import sys
        sys.print_exception(e)
