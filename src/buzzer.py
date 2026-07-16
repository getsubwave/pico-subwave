"""Async buzzer control for Pimoroni Pico Explorer Base."""
import asyncio
import config

_buzzer = None


def _init_buzzer():
    """Lazy-init buzzer on first use."""
    global _buzzer
    if _buzzer is None:
        from pimoroni import Buzzer
        _buzzer = Buzzer(config.BUZZER_PIN)
    return _buzzer


async def beep(freq=None, duration=None):
    """Play a single tone. Non-blocking."""
    if freq is None:
        freq = config.DEFAULT_BEEP_FREQ
    if duration is None:
        duration = config.DEFAULT_BEEP_DURATION
    freq = int(freq)
    duration = int(duration)
    if freq < 100 or freq > 10000:
        return "Error: frequency must be 100-10000 Hz"
    if duration < 50 or duration > 5000:
        return "Error: duration must be 50-5000 ms"
    b = _init_buzzer()
    b.set_tone(freq)
    await asyncio.sleep_ms(duration)
    b.set_tone(-1)
    return "Beeped at {} Hz for {} ms".format(freq, duration)


async def melody(notes):
    """Play a sequence of notes. Non-blocking."""
    if not notes or not isinstance(notes, list):
        return "Error: notes array required"
    if len(notes) > config.MAX_MELODY_NOTES:
        return "Error: max {} notes".format(config.MAX_MELODY_NOTES)
    b = _init_buzzer()
    played = 0
    for note in notes:
        freq = int(note.get("frequency", 440))
        duration = int(note.get("duration", 200))
        if freq < 0 or freq > 10000:
            continue
        if duration < 10 or duration > 2000:
            duration = 200
        if freq == 0:
            b.set_tone(-1)
        else:
            b.set_tone(freq)
        await asyncio.sleep_ms(duration)
        played += 1
    b.set_tone(-1)
    return "Played {} notes".format(played)
