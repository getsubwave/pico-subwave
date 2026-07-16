"""Subwave API client.

Returns plain dicts and never touches the display -- screens.py renders,
this module fetches. The parse_* helpers are pure so they can be tested
off-device against the captured fixtures in tests/fixtures/.

The auth latch here is the most important thing in this file. Subwave allows
10 failed admin attempts per IP, then 429s that IP for 15 minutes. The Pico
shares a public IP with its owner's machine, so a device stuck in a retry
loop locks the human out of Subwave admin. On 401 we latch and stop trying.
"""

import gc
import json
import time

import config
import net

# Skip outcomes
OK = "ok"
AUTH_FAIL = "auth-fail"
RATE_LIMITED = "rate-limited"
ERROR = "error"

_auth_latched = False    # set by a 401; only a reboot clears it
_blocked_until = 0       # ticks_ms deadline from a 429


def _url(path):
    return config.API_BASE.rstrip("/") + path


def _basic_auth_header():
    """Build the Basic auth header, or None if credentials are absent."""
    import binascii
    try:
        import subwave_config
    except ImportError:
        return None
    user = getattr(subwave_config, "ADMIN_USER", "")
    password = getattr(subwave_config, "ADMIN_PASS", "")
    if not user or not password:
        return None
    token = binascii.b2a_base64(("%s:%s" % (user, password)).encode()).strip().decode()
    return "Basic " + token


# --- parsing (pure) ------------------------------------------------------

def parse_now_playing(data):
    """Shape /api/now-playing into what the screens need.

    `nowPlaying` is null when the station is off air or on a torn read of the
    shared file, so `track` is None in that case rather than an empty dict --
    callers must distinguish "off air" from "no data yet".
    """
    np = data.get("nowPlaying")
    track = None
    if np:
        track = {
            "title": np.get("title") or "Unknown",
            "artist": np.get("artist") or "",
            "album": np.get("album") or "",
            "subsonic_id": np.get("subsonic_id"),
            # unix SECONDS on the server clock -- everything else is epoch ms
            "timestamp": np.get("timestamp"),
            # best-effort; absent when neither queue nor library knows it
            "duration": np.get("duration"),
            "genre": np.get("genre"),
            "bpm": np.get("bpm"),
            "key": np.get("musicalKey"),
            "moods": np.get("moods") or [],
            "energy": np.get("energy"),
            "year": np.get("year"),
        }
    dj = data.get("dj") or {}
    return {
        "track": track,
        "dj": dj.get("name") or "SUB/WAVE",
        "listeners": parse_listeners(data.get("listeners")),
        "online": data.get("streamOnline", False),
    }


def parse_listeners(value):
    """Current listener count, or None.

    The live API returns {"current": N, "peak": N}, not the bare integer the
    docs show. Accept both -- rendering a dict into the status bar produces
    "{'current': 1, 'peak': 1}" across a 14-character line.
    """
    if isinstance(value, dict):
        value = value.get("current")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def parse_upcoming(data, limit=5):
    """Pull the queue out of /api/state.

    /api/state is ~22KB and mostly djLog; we want a handful of fields from
    `upcoming`, which typically holds only 1-2 entries.
    """
    items = data.get("upcoming") or []
    out = []
    for item in items[:limit]:
        out.append({
            "title": item.get("title") or "Unknown",
            "artist": item.get("artist") or "",
            "requestedBy": item.get("requestedBy"),
        })
    return out


def elapsed_s(track, now=None):
    """Seconds into the track, or None if it can't be trusted.

    There is no `elapsed` field in the API -- it's derived against the
    server's clock, so this is meaningless until NTP has synced. Returns None
    rather than a wrong number; the caller suppresses the progress bar.
    """
    if not track or not track.get("timestamp"):
        return None
    if now is None:
        now = time.time()
    # Before NTP sync the epoch is ~2021 (or 1970), which yields a wildly
    # negative delta. Treat any negative value as untrustworthy.
    delta = int(now) - int(track["timestamp"])
    if delta < 0:
        return None
    duration = track.get("duration")
    if duration and delta > duration + 60:
        return None  # stale metadata; don't show a bar past the end
    return delta


# --- fetching ------------------------------------------------------------

def now_playing():
    """GET /api/now-playing. Returns parsed dict, or None on any failure.

    Public endpoint -- never attach credentials.
    """
    gc.collect()
    status, _, body = net.get(_url("/now-playing"), timeout=config.HTTP_TIMEOUT_S)
    if status != 200 or not body:
        return None
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    finally:
        body = None
        gc.collect()
    return parse_now_playing(data)


def upcoming(limit=5):
    """GET /api/state and extract the queue. Returns a list, or None on failure."""
    gc.collect()
    status, _, body = net.get(_url("/state"), timeout=config.HTTP_TIMEOUT_S)
    if status != 200 or not body:
        return None
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    finally:
        body = None
        gc.collect()
    result = parse_upcoming(data, limit)
    data = None
    gc.collect()
    return result


def skip_blocked_reason():
    """Why a skip would be refused right now, or None if it's allowed."""
    if _auth_latched:
        return AUTH_FAIL
    if _blocked_until and time.ticks_diff(_blocked_until, time.ticks_ms()) > 0:
        return RATE_LIMITED
    return None


def blocked_seconds_left():
    if not _blocked_until:
        return 0
    left = time.ticks_diff(_blocked_until, time.ticks_ms())
    return max(0, left // 1000)


def skip():
    """POST /api/dj/skip. Returns (ok, reason).

    Skips for every listener on the shared stream -- this is an operator
    override, which is why the UI gates it behind a deliberate hold.
    """
    global _auth_latched, _blocked_until

    blocked = skip_blocked_reason()
    if blocked:
        return False, blocked

    auth = _basic_auth_header()
    if not auth:
        _auth_latched = True
        return False, AUTH_FAIL

    gc.collect()
    try:
        status, headers, _ = net.post(
            _url("/dj/skip"),
            headers={"Authorization": auth, "Content-Type": "application/json"},
            body="",
            timeout=config.HTTP_TIMEOUT_S,
        )
    except Exception as e:
        print("skip: transport error:", e)
        return False, ERROR

    if status == 200:
        return True, OK

    if status == 401:
        # Latch. Retrying burns the 10-attempt budget and locks out the IP.
        _auth_latched = True
        print("skip: 401 -- auth latched, check subwave_config.py")
        return False, AUTH_FAIL

    if status == 429:
        retry = 900
        try:
            retry = int(headers.get("retry-after", "900"))
        except (ValueError, TypeError):
            pass
        _blocked_until = time.ticks_add(time.ticks_ms(), retry * 1000)
        print("skip: 429 -- rate limited for", retry, "s")
        return False, RATE_LIMITED

    # 5xx usually means Liquidsoap is unreachable, not a bad request. Not an
    # auth failure, so it doesn't consume the budget -- allow a retry.
    print("skip: unexpected status", status)
    return False, ERROR
