"""Debounced button input for the Pico Explorer Base.

The Explorer's buttons are active-low with internal pull-ups. Pimoroni's
Button class has its own auto-repeat behaviour, so we drive machine.Pin
directly -- we need precise control over short-vs-long press to gate skip.

A long press fires as soon as the hold threshold is crossed, not on release,
so the user gets feedback the instant the action arms. The subsequent release
is then swallowed rather than also firing a short press.
"""

import asyncio
import time

from machine import Pin

import config

SHORT = "short"
LONG = "long"

_PINS = (
    ("A", config.BTN_A),
    ("B", config.BTN_B),
    ("X", config.BTN_X),
    ("Y", config.BTN_Y),
)


class Buttons:
    def __init__(self, on_event):
        """on_event(name, kind) -- may be a coroutine function."""
        self._on_event = on_event
        self._pins = {}
        for name, pin_no in _PINS:
            self._pins[name] = Pin(pin_no, Pin.IN, Pin.PULL_UP)
        self._down_at = {}    # name -> ticks_ms when pressed
        self._fired_long = {}  # name -> bool, long already dispatched
        self._last_change = {}
        for name, _ in _PINS:
            self._down_at[name] = 0
            self._fired_long[name] = False
            self._last_change[name] = 0

    def _pressed(self, name):
        return not self._pins[name].value()  # active low

    async def _dispatch(self, name, kind):
        try:
            result = self._on_event(name, kind)
            if hasattr(result, "send"):  # coroutine
                await result
        except Exception as e:
            print("buttons: handler error:", e)

    async def loop(self):
        while True:
            now = time.ticks_ms()
            for name, _ in _PINS:
                pressed = self._pressed(name)
                down_at = self._down_at[name]

                if pressed and not down_at:
                    # Debounce the leading edge.
                    if time.ticks_diff(now, self._last_change[name]) < config.BTN_DEBOUNCE_MS:
                        continue
                    self._down_at[name] = now
                    self._last_change[name] = now
                    self._fired_long[name] = False

                elif pressed and down_at:
                    held = time.ticks_diff(now, down_at)
                    if held >= config.BTN_LONG_MS and not self._fired_long[name]:
                        self._fired_long[name] = True
                        await self._dispatch(name, LONG)

                elif not pressed and down_at:
                    held = time.ticks_diff(now, down_at)
                    self._down_at[name] = 0
                    self._last_change[name] = now
                    if held < config.BTN_DEBOUNCE_MS:
                        continue  # bounce, not a press
                    if not self._fired_long[name]:
                        await self._dispatch(name, SHORT)

            await asyncio.sleep_ms(config.BTN_POLL_MS)
