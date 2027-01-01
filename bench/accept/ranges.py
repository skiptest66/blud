"""`files`, ranges: what `Res.file` sends for a `Range`, from memory and with `sendfile`."""
from client import field, get, reply

# In memory, just over what is kept there, and more than the socket takes at once.
NAMES = ["small.bin", "large.bin", "big.bin"]


def check_ranges(s, f, root, base="/file/"):
    checked = 0
    for name in NAMES:
        data = (root / name).read_bytes()
        n = len(data)
        target = (base + name).encode()
        head = get(s, f, target)[1]
        assert field(head, b"Accept-Ranges") == b"bytes", head
        tag = field(head, b"ETag")
        for given, a, b in [(b"bytes=0-0", 0, 1), (b"bytes=5-99", 5, 100), (b"bytes=100-", 100, n), (b"bytes=-100", n - 100, n),
                            (b"bytes=0-", 0, n), (b"bytes=1000-%d" % (n + 5), 1000, n), (b"bytes=%d-" % (n - 1), n - 1, n),
                            (b"bytes=3000-%d" % (n - 3000), 3000, n - 2999)]:
            status, head, body = get(s, f, target, b"If-Range: %s\r\nRange: %s\r\n" % (tag, given))
            assert status == 206 and body == data[a:b], (name, given, status, len(body), a, b)
            assert field(head, b"Content-Range") == b"bytes %d-%d/%d" % (a, b - 1, n), (given, head)
            assert field(head, b"ETag") == tag and field(head, b"Content-Type") == b"application/octet-stream", head
            checked += 1
        status, head, body = get(s, f, target, b"Range: bytes=%d-\r\n" % n)
        assert status == 416 and not body and field(head, b"Content-Range") == b"bytes */%d" % n, (status, head)
        for headers in [b"Range: bytes=0-1,5-6\r\n", b"Range: lines=1-2\r\n", b'Range: bytes=0-1\r\nIf-Range: "x"\r\n']:
            status, head, body = get(s, f, target, headers)
            assert status == 200 and body == data, (name, headers, status, len(body))
        status, head, _ = get(s, f, target, b"Range: bytes=0-1\r\n", method=b"HEAD")
        assert status == 200 and field(head, b"Content-Length") == b"%d" % n, head
        assert get(s, f, b"/")[2] == b"ok"

    # A variant is sent whole.
    packed = (root / "sub/dir/app.js.br").read_bytes()
    status, head, body = get(s, f, (base + "sub/dir/app.js").encode(), b"Accept-Encoding: br\r\nRange: bytes=0-1\r\n")
    assert status == 200 and body == packed and field(head, b"Accept-Ranges") is None, (status, head)

    # Written at once: whole, in order, and the connection ends behind the last.
    data = (root / "big.bin").read_bytes()
    spans = [(0, 40_000), (1, 3), (5_000_000, 15_000_000), (len(data) - 50_000, len(data))]
    last = b"GET %s HTTP/1.1\r\nHost: x\r\nRange: bytes=%d-%d\r\n%s\r\n"
    s.sendall(b"".join(last % ((base + "big.bin").encode(), a, b - 1, b"Connection: close\r\n" if b == len(data) else b"")
                       for a, b in spans))
    for a, b in spans:
        status, whole = reply(f)
        assert status == 206 and whole.partition(b"\r\n\r\n")[2] == data[a:b], (a, b, status)
    assert f.read() == b"", "bytes after the last reply"
    print(f"ok  {checked} ranges of {len(NAMES)} files by {base}: 206 with the bytes, 416, else the whole; 4 pipelined")
