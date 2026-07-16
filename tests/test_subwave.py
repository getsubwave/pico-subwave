"""Tests for API parsing, against real captured payloads.

The fixtures are live captures from radio.klair.co on 2026-07-16, so these
assert against ground truth rather than against the docs (which are stale in
places -- e.g. CLAUDE.md claims no /skip endpoint exists, and context.time is
an object, not the string the docs imply).
"""

import copy

import subwave


class TestParseNowPlaying:
    def test_real_payload(self, now_playing_data):
        feed = subwave.parse_now_playing(now_playing_data)
        track = feed["track"]
        assert track["title"]
        assert track["artist"]
        assert isinstance(track["timestamp"], int)
        assert feed["dj"]

    def test_maps_musical_key_to_key(self, now_playing_data):
        # The API says musicalKey; the screens want `key`.
        feed = subwave.parse_now_playing(now_playing_data)
        assert feed["track"]["key"] == now_playing_data["nowPlaying"]["musicalKey"]

    def test_off_air_gives_none_track(self):
        # Station off air, or a torn read of the shared now-playing file.
        feed = subwave.parse_now_playing({"nowPlaying": None, "listeners": 0})
        assert feed["track"] is None
        assert feed["listeners"] == 0

    def test_listeners_from_real_payload_is_an_int(self, now_playing_data):
        # The live API sends {"current": N, "peak": N}, not the bare int the
        # docs show. A dict here renders as "{'current': 1, 'peak': 1}".
        feed = subwave.parse_now_playing(now_playing_data)
        assert isinstance(feed["listeners"], int)


class TestParseListeners:
    def test_live_object_shape(self):
        assert subwave.parse_listeners({"current": 3, "peak": 9}) == 3

    def test_documented_int_shape(self):
        assert subwave.parse_listeners(3) == 3

    def test_zero_is_preserved_not_treated_as_missing(self):
        assert subwave.parse_listeners({"current": 0, "peak": 4}) == 0

    def test_missing(self):
        assert subwave.parse_listeners(None) is None

    def test_empty_object(self):
        assert subwave.parse_listeners({}) is None

    def test_junk(self):
        assert subwave.parse_listeners("lots") is None

    def test_missing_nowplaying_key(self):
        feed = subwave.parse_now_playing({})
        assert feed["track"] is None
        assert feed["dj"] == "SUB/WAVE"

    def test_missing_duration_survives(self, now_playing_data):
        # Liquidsoap's annotate metadata carries no duration; the backfill
        # from queue/library can miss.
        data = copy.deepcopy(now_playing_data)
        del data["nowPlaying"]["duration"]
        track = subwave.parse_now_playing(data)["track"]
        assert track["duration"] is None
        assert track["title"]

    def test_missing_analyzer_fields_survive(self, now_playing_data):
        # bpm/musicalKey/moods/genre appear only once the analyzer has run.
        data = copy.deepcopy(now_playing_data)
        for field in ("bpm", "musicalKey", "moods", "genre", "energy", "year"):
            data["nowPlaying"].pop(field, None)
        track = subwave.parse_now_playing(data)["track"]
        assert track["bpm"] is None
        assert track["key"] is None
        assert track["moods"] == []

    def test_untitled_track_gets_placeholder(self):
        feed = subwave.parse_now_playing({"nowPlaying": {"title": None}})
        assert feed["track"]["title"] == "Unknown"
        assert feed["track"]["artist"] == ""


class TestParseUpcoming:
    def test_real_state(self, state_data):
        items = subwave.parse_upcoming(state_data)
        assert isinstance(items, list)
        for item in items:
            assert "title" in item and "artist" in item

    def test_empty_queue(self):
        assert subwave.parse_upcoming({"upcoming": []}) == []

    def test_missing_key(self):
        assert subwave.parse_upcoming({}) == []

    def test_respects_limit(self):
        data = {"upcoming": [{"title": "t%d" % i} for i in range(10)]}
        assert len(subwave.parse_upcoming(data, limit=3)) == 3


class TestElapsed:
    def test_basic(self):
        track = {"timestamp": 1000, "duration": 300}
        assert subwave.elapsed_s(track, now=1120) == 120

    def test_no_track(self):
        assert subwave.elapsed_s(None) is None

    def test_no_timestamp(self):
        assert subwave.elapsed_s({"duration": 300}) is None

    def test_unsynced_clock_returns_none(self):
        # Before NTP the Pico thinks it's 2021, so now < timestamp. A wrong
        # bar is worse than no bar.
        track = {"timestamp": 1784213802, "duration": 280}
        assert subwave.elapsed_s(track, now=1600000000) is None

    def test_wildly_stale_metadata_returns_none(self):
        track = {"timestamp": 1000, "duration": 100}
        assert subwave.elapsed_s(track, now=1400) is None

    def test_slightly_over_duration_still_reports(self):
        # Small overruns are normal between track change and the next poll.
        track = {"timestamp": 1000, "duration": 100}
        assert subwave.elapsed_s(track, now=1130) == 130

    def test_no_duration_still_reports_elapsed(self):
        assert subwave.elapsed_s({"timestamp": 1000}, now=1090) == 90
