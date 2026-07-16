"""Tests for the HTTP client's parsing.

The chunked decoder is the reason this module exists: Cloudflare returns
Transfer-Encoding: chunked, and pico-hook's _http_get (which we generalised)
does not handle it. The live payload arrives as a SINGLE chunk, so the
multi-chunk cases below are synthetic on purpose -- single-chunk-only tests
would never exercise the loop.
"""

import pytest

import net


class TestDechunk:
    def test_single_chunk(self):
        # The shape radio.klair.co actually returns.
        assert net.dechunk(b'8\r\n{"a": 1}\r\n0\r\n\r\n') == b'{"a": 1}'

    def test_multi_chunk_reassembles_in_order(self):
        raw = b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
        assert net.dechunk(raw) == b"hello world"

    def test_hex_sizes_over_nine(self):
        payload = b"x" * 26
        raw = b"1a\r\n" + payload + b"\r\n0\r\n\r\n"
        assert net.dechunk(raw) == payload

    def test_uppercase_hex_size(self):
        payload = b"y" * 26
        raw = b"1A\r\n" + payload + b"\r\n0\r\n\r\n"
        assert net.dechunk(raw) == payload

    def test_chunk_extensions_ignored(self):
        raw = b"5;foo=bar\r\nhello\r\n0\r\n\r\n"
        assert net.dechunk(raw) == b"hello"

    def test_empty_body(self):
        assert net.dechunk(b"0\r\n\r\n") == b""

    def test_truncated_final_chunk_returns_partial(self):
        # A torn read: claims 10 bytes, delivers 5. Degrades to a JSON parse
        # failure the caller already handles, rather than raising here.
        raw = b"a\r\nhello"
        assert net.dechunk(raw) == b"hello"

    def test_garbage_size_field_stops_cleanly(self):
        assert net.dechunk(b"zz\r\nhello\r\n") == b""

    def test_chunk_containing_crlf(self):
        # Payload bytes must not be mistaken for framing.
        payload = b"a\r\nb"
        raw = b"4\r\n" + payload + b"\r\n0\r\n\r\n"
        assert net.dechunk(raw) == payload


class TestParseHead:
    def test_status_and_lowercased_headers(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked"
        status, headers = net.parse_head(head)
        assert status == 200
        assert headers["content-type"] == "application/json"
        assert headers["transfer-encoding"] == "chunked"

    def test_401(self):
        head = b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic realm="SUB/WAVE admin"'
        status, headers = net.parse_head(head)
        assert status == 401
        assert "www-authenticate" in headers

    def test_429_retry_after(self):
        head = b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: 900"
        status, headers = net.parse_head(head)
        assert status == 429
        assert headers["retry-after"] == "900"

    def test_value_containing_colon(self):
        head = b"HTTP/1.1 200 OK\r\nDate: Thu, 16 Jul 2026 14:53:48 GMT"
        _, headers = net.parse_head(head)
        assert headers["date"] == "Thu, 16 Jul 2026 14:53:48 GMT"

    def test_empty_response_raises(self):
        with pytest.raises(net.HttpError):
            net.parse_head(b"")

    def test_bad_status_raises(self):
        with pytest.raises(net.HttpError):
            net.parse_head(b"HTTP/1.1 NOTANUMBER OK")


class TestSplitUrl:
    def test_https_default_port(self):
        assert net._split_url("https://radio.klair.co/api/now-playing") == (
            True, "radio.klair.co", 443, "/api/now-playing",
        )

    def test_http_explicit_port(self):
        # The byo/LAN topology: routes at the root on :7701.
        assert net._split_url("http://192.168.1.101:7701/now-playing") == (
            False, "192.168.1.101", 7701, "/now-playing",
        )

    def test_bare_host_gets_root_path(self):
        assert net._split_url("https://example.com") == (True, "example.com", 443, "/")

    def test_bad_scheme_raises(self):
        with pytest.raises(net.HttpError):
            net._split_url("ftp://example.com/x")

    def test_no_scheme_raises(self):
        with pytest.raises(net.HttpError):
            net._split_url("radio.klair.co/api")
