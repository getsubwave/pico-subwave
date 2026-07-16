# pico-subwave configuration constants

VERSION = "0.1.0"

# --- Subwave API ---------------------------------------------------------
# One knob. The public deployment uses the Caddy topology, so routes live
# under /api. A LAN/byo install serves them at the root on :7701 instead —
# in that case use e.g. "http://192.168.1.101:7701" with no /api suffix.
API_BASE = "https://radio.klair.co/api"

POLL_S = 5          # /now-playing poll interval; server data only refreshes
                    # every 1.5s, so faster buys nothing
HTTP_TIMEOUT_S = 15
STALE_AFTER_MISSES = 3   # consecutive poll failures before marking stale

# --- Display -------------------------------------------------------------
WIDTH = 240
HEIGHT = 240
STATUS_H = 24
PAD = 4
SCALE = 2
RENDER_S = 1        # redraw cadence, so the progress bar ticks between polls

# --- Buttons (Pico Explorer Base) ----------------------------------------
# pico-hook's mapping, which matches the Pimoroni pinout.
# pico-robot's CLAUDE.md disagrees (it swaps B and X) and is wrong.
BTN_A = 12
BTN_B = 13
BTN_X = 14
BTN_Y = 15

BTN_POLL_MS = 20      # debounce tick
BTN_DEBOUNCE_MS = 40
BTN_LONG_MS = 1000    # hold duration that arms a skip

# --- Buzzer (GP0 on Pico Explorer, via jumper) ---------------------------
BUZZER_PIN = 0
DEFAULT_BEEP_FREQ = 800
DEFAULT_BEEP_DURATION = 150
MAX_MELODY_NOTES = 32

# --- Tones ---------------------------------------------------------------
TONE_SKIP_OK = ({"frequency": 880, "duration": 90}, {"frequency": 1318, "duration": 140})
TONE_ERROR = ({"frequency": 220, "duration": 260},)
TONE_ARMED = ({"frequency": 660, "duration": 60},)
