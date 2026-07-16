import network
import ntptime
import asyncio


async def connect(ssid, password, timeout=20):
    """Connect to WiFi and sync NTP. Returns WLAN object or None."""
    print("WiFi: connecting to", ssid)
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    wlan.connect(ssid, password)

    wait = timeout
    while wait > 0:
        if wlan.isconnected():
            break
        await asyncio.sleep(1)
        wait -= 1

    if not wlan.isconnected():
        print("WiFi: connection failed")
        return None

    ip = wlan.ifconfig()[0]
    print("WiFi: connected, IP:", ip)

    # Sync NTP
    for attempt in range(3):
        try:
            ntptime.settime()
            print("WiFi: NTP synced")
            break
        except Exception as e:
            print("WiFi: NTP attempt", attempt + 1, "failed:", e)
            await asyncio.sleep(1)

    return wlan
