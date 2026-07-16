"""Tests for the pure layout helpers.

The screen is 240px wide with 4px padding and bitmap8 is 8px/char at scale 1,
so a scale-2 line holds only 14 characters. Track titles are routinely longer
than that, which makes wrapping and truncation load-bearing rather than
cosmetic.
"""

import screens


class TestCharsPerLine:
    def test_scale_2_is_fourteen(self):
        assert screens.chars_per_line(2) == 14

    def test_scale_1_is_twenty_nine(self):
        assert screens.chars_per_line(1) == 29


class TestTruncate:
    def test_short_text_untouched(self):
        assert screens.truncate("hello", 10) == "hello"

    def test_exact_fit_untouched(self):
        assert screens.truncate("hello", 5) == "hello"

    def test_marks_elision(self):
        assert screens.truncate("hello world", 8) == "hello w."

    def test_never_exceeds_limit(self):
        assert len(screens.truncate("x" * 100, 14)) == 14

    def test_zero_limit(self):
        assert screens.truncate("hello", 0) == ""


class TestWrap:
    def test_short_title_one_line(self):
        assert screens.wrap("Midnight City", 2, 2) == ["Midnight City"]

    def test_breaks_on_word_boundary(self):
        lines = screens.wrap("Hurry Up We Are Dreaming", 2, 2)
        assert len(lines) == 2
        for line in lines:
            assert len(line) <= 14

    def test_respects_max_lines(self):
        lines = screens.wrap("one two three four five six seven eight", 2, 2)
        assert len(lines) <= 2

    def test_real_long_title(self):
        # From the live fixture -- 34 chars, well past a 14-char line.
        lines = screens.wrap("Who Detached Us (feat. Steve Jobs)", 2, 2)
        assert len(lines) == 2
        for line in lines:
            assert len(line) <= 14

    def test_word_longer_than_line_is_split(self):
        lines = screens.wrap("Supercalifragilisticexpialidocious", 2, 2)
        assert lines
        for line in lines:
            assert len(line) <= 14

    def test_empty_text(self):
        assert screens.wrap("", 2, 2) == []

    def test_no_line_exceeds_limit_at_scale_1(self):
        lines = screens.wrap("a fairly long album name that keeps going", 1, 1)
        for line in lines:
            assert len(line) <= 29


class TestFmtMmss:
    def test_zero(self):
        assert screens.fmt_mmss(0) == "0:00"

    def test_seconds_pad(self):
        assert screens.fmt_mmss(5) == "0:05"

    def test_minutes(self):
        assert screens.fmt_mmss(83) == "1:23"

    def test_real_duration(self):
        assert screens.fmt_mmss(280) == "4:40"

    def test_over_ten_minutes(self):
        assert screens.fmt_mmss(600) == "10:00"

    def test_none_is_placeholder(self):
        # Clock unsynced, or duration absent.
        assert screens.fmt_mmss(None) == "--:--"

    def test_negative_is_placeholder(self):
        assert screens.fmt_mmss(-5) == "--:--"
