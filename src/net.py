"""Minimal HTTP/HTTPS client for MicroPython.

Generalised from pico-hook's ntfy.py:_http_get, with two additions that the
live Subwave API forces:

  * chunked transfer decoding -- Cloudflare returns
    "Transfer-Encoding: chunked", which pico-hook's helper does not handle.
    It happens never to bite ntfy.sh, but it breaks radio.klair.co outright.
  * request headers and a body, so we can send Basic auth on POST.

TLS note: MicroPython performs NO certificate validation here. Traffic is
encrypted but the peer is unauthenticated. See the design doc's "Out of
scope" section -- pinning wedges this firmware build.

The parsing helpers are pure functions so they can be unit-tested off-device
under CPython.
"""

import gc

DEFAULT_TIMEOUT = 15
_READ_CHUNK = 512


class HttpError(Exception):
    pass


def _split_url(url):
    """('https://h:443/a/b') -> (use_ssl, host, port, path)."""
    try:
        proto, rest = url.split("://", 1)
    except ValueError:
        raise HttpError("bad url: " + url)
    if proto not in ("http", "https"):
        raise HttpError("unsupported scheme: " + proto)
    use_ssl = proto == "https"
    host, _, path = rest.partition("/")
    path = "/" + path
    port = 443 if use_ssl else 80
    if ":" in host:
        host, _, port_s = host.rpartition(":")
        try:
            port = int(port_s)
        except ValueError:
            raise HttpError("bad port in url: " + url)
    if not host:
        raise HttpError("no host in url: " + url)
    return use_ssl, host, port, path


def parse_head(head):
    """Parse a raw header block (bytes) -> (status:int, headers:dict).

    Header names are lowercased. Malformed status lines raise HttpError.
    """
    lines = head.split(b"\r\n")
    if not lines or not lines[0]:
        raise HttpError("empty response")
    parts = lines[0].split(None, 2)
    if len(parts) < 2:
        raise HttpError("bad status line: " + str(lines[0]))
    try:
        status = int(parts[1])
    except ValueError:
        raise HttpError("bad status code: " + str(parts[1]))
    headers = {}
    for line in lines[1:]:
        if not line:
            continue
        name, sep, value = line.partition(b":")
        if not sep:
            continue
        headers[name.strip().lower().decode()] = value.strip().decode()
    return status, headers


def dechunk(body):
    """Decode a chunked transfer-encoded body (bytes -> bytes).

    Tolerates chunk extensions ("1a;foo=bar") and a missing terminal chunk,
    which a truncated read can produce. Returns whatever decoded cleanly
    rather than raising, so a torn read degrades to a JSON parse failure the
    caller already handles.
    """
    out = []
    i = 0
    n = len(body)
    while i < n:
        j = body.find(b"\r\n", i)
        if j < 0:
            break
        size_field = body[i:j].split(b";", 1)[0].strip()
        if not size_field:
            break
        try:
            size = int(size_field, 16)
        except ValueError:
            break
        if size == 0:
            break
        start = j + 2
        end = start + size
        if end > n:
            out.append(body[start:n])  # truncated final chunk
            break
        out.append(body[start:end])
        i = end + 2  # skip trailing CRLF
    return b"".join(out)


def request(method, url, headers=None, body=None, timeout=None):
    """Perform an HTTP(S) request.

    Returns (status:int, headers:dict, body:str). Raises HttpError / OSError
    on transport failure.
    """
    import socket

    if timeout is None:
        timeout = DEFAULT_TIMEOUT

    use_ssl, host, port, path = _split_url(url)

    lines = [
        "%s %s HTTP/1.1" % (method, path),
        "Host: %s" % host,
        "User-Agent: pico-subwave",
        "Accept: application/json",
        "Connection: close",
    ]
    payload = None
    if body is not None:
        payload = body.encode() if isinstance(body, str) else body
        lines.append("Content-Length: %d" % len(payload))
    if headers:
        for k, v in headers.items():
            lines.append("%s: %s" % (k, v))
    req = ("\r\n".join(lines) + "\r\n\r\n").encode()

    sock = None
    try:
        addr = socket.getaddrinfo(host, port)[0][-1]
        sock = socket.socket()
        sock.settimeout(timeout)
        sock.connect(addr)
        if use_ssl:
            import ssl
            sock = ssl.wrap_socket(sock, server_hostname=host)

        sock.write(req)
        if payload:
            sock.write(payload)

        chunks = []
        while True:
            c = sock.read(_READ_CHUNK)
            if not c:
                break
            chunks.append(c)
        data = b"".join(chunks)
        chunks = None
        gc.collect()
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    head, sep, raw_body = data.partition(b"\r\n\r\n")
    if not sep:
        raise HttpError("no header terminator in response")
    data = None
    gc.collect()

    status, resp_headers = parse_head(head)
    if resp_headers.get("transfer-encoding", "").lower().find("chunked") >= 0:
        raw_body = dechunk(raw_body)
    gc.collect()

    try:
        text = raw_body.decode()
    except Exception:
        text = ""
    return status, resp_headers, text


def get(url, headers=None, timeout=None):
    return request("GET", url, headers=headers, timeout=timeout)


def post(url, headers=None, body=None, timeout=None):
    return request("POST", url, headers=headers, body=body, timeout=timeout)
