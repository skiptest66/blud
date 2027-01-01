"""What a handler reads from a request: bodies, decoded values and cookies."""
import random
import threading
import time

from client import GET, dial, reply

CHUNKED = b"Transfer-Encoding: chunked"
HELLO = b"5\r\nhello\r\n0\r\n\r\n"


def check_expect(paths):
    """`paths` answer a `POST` with its body. `/pass` among them needs helpers."""
    with dial() as s, s.makefile("rb") as f:
        pipelined = [GET] + [b"GET /pass HTTP/1.1\r\nHost: x\r\n\r\n"] * (b"/pass" in paths)
        for head, body in [(b"Content-Length: 5", b"hello"), (CHUNKED, HELLO)]:
            for path in paths:
                for before in [b"", *pipelined]:
                    s.sendall(before + b"POST %s HTTP/1.1\r\nHost: x\r\nExpect: 100-Continue\r\n%s\r\n\r\n" % (path, head))
                    if before:
                        assert reply(f)[1].endswith(b"ok")
                    assert reply(f) == (100, b"HTTP/1.1 100 Continue\r\n\r\n")
                    for byte in body:
                        s.sendall(bytes([byte]))
                        time.sleep(0.001)
                    status, whole = reply(f)
                    assert status == 200 and whole.endswith(b"\r\n\r\nhello"), whole
            # Part of the body came with the head: no 100.
            s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\n%s\r\n\r\n%s" % (head, body[:4]))
            time.sleep(0.01)
            s.sendall(body[4:])
            status, whole = reply(f)
            assert status == 200 and whole.endswith(b"hello"), whole
    names = b" and ".join(paths).decode()
    print(f"ok  Expect on {names}: 100 first, then the body a byte at a time; no 100 if a byte came along")


def check_decoded():
    cases = [
        (b"/decode/a%20b+c?q=a%20b+c%2B", b"a=1; sid=xyz; sid=2", b"=a b+c\n=a b c+\n=xyz"),
        (b"/decode/%zz?q=%", b"sid", b"-\n-\n-"),
        (b"/decode/a?x=100%&%71=%C3%A9&q=2", b'xsid=1;sid="q"', b'=a\n=\xc3\xa9\n="q"'),
        (b"/decode/%ff?qq=1&q", b"sid=", b"-\n=\n="),
        (b"/decode/%2e%2e%2F?q=a=b", b"", b"=../\n=a=b\n-"),
        (b"/decode/a?", b"SID=1", b"=a\n-\n-"),
        (b"/decode/\xff?q=\xff", None, b"-\n-\n-"),
        (b"/decode/a-value-longer-than-23-bytes-here?q=and+another+one+just+as+long+as+that", b" sid = x ", None),
    ]
    with dial() as s, s.makefile("rb") as f:
        for target, cookie, want in cases:
            line = b"" if cookie is None else b"Cookie: " + cookie + b"\r\n"
            s.sendall(b"GET %s HTTP/1.1\r\nHost: x\r\n%s\r\n" % (target, line))
            got = reply(f)[1].partition(b"\r\n\r\n")[2]
            want = want or b"=a-value-longer-than-23-bytes-here\n=and another one just as long as that\n-"
            assert got == want, (target, cookie, got, want)
    print(f"ok  {len(cases)} requests decode their parameter, query field and cookie, or give none")


def chunks(body, rnd):
    """`body` in chunks of random sizes, with extensions, blanks, leading zeros and trailers."""
    out = b""
    at = 0
    while at < len(body):
        part = body[at:at + rnd.choice([1, 2, 7, 31, 32, 33, 200, 5000, 20000])]
        at += len(part)
        ext = rnd.choice([b"", b"", b";a=b", b" ;x", b'  ;q="a\tb"', b" "])
        size = (b"%x" if rnd.random() < 0.5 else b"%X") % len(part)
        out += b"0" * rnd.choice([0, 0, 3]) + size + ext + b"\r\n" + part + b"\r\n"
    out += rnd.choice([b"0", b"000"]) + rnd.choice([b"", b";e"]) + b"\r\n"
    for _ in range(rnd.choice([0, 0, 1, 3])):
        out += b"X-T: " + b"v" * rnd.randrange(300) + b"\r\n"
    return out + b"\r\n"


def requests(rnd, paths):
    """1 to 8 requests, chunked, with a length and `GET`: (their bytes, the reply bodies)."""
    wire = b""
    want = []
    for _ in range(rnd.choice([1, 1, 3, 8])):
        kind = rnd.randrange(5)
        if kind == 0:
            wire += GET
            want.append(b"ok")
        elif kind == 1:
            body = rnd.randbytes(rnd.choice([0, 5, 3000]))
            wire += b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body
            want.append(body)
        else:
            body = rnd.randbytes(rnd.choice([0, 1, 10, 1000, 40000, 300000]))
            coding = rnd.choice([b"chunked", b"Chunked", b" chunked\t"])
            head = b"POST %s HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: %s\r\n\r\n" % (rnd.choice(paths), coding)
            wire += head + chunks(body, rnd)
            want.append(body)
    return wire, want


def write_pieces(s, wire, rnd):
    """Writes `wire` whole, in random pieces or in pieces of 64 KB."""
    mode = rnd.randrange(3)
    at = 0
    while at < len(wire):
        if mode == 1:
            size = rnd.choice([1, 5, 40, 1000] if len(wire) < 20000 else [900, 20000, 70000])
        else:
            size = len(wire) if mode == 0 else 65536
        s.sendall(wire[at:at + size])
        at += size
        if mode == 1 and rnd.random() < 0.05:
            time.sleep(0.0005)


def check_chunks(paths, connections=400):
    replies = 0
    for seed in range(connections):
        rnd = random.Random(seed)
        wire, want = requests(rnd, paths)
        with dial() as s, s.makefile("rb") as f:
            sender = threading.Thread(target=write_pieces, args=(s, wire, rnd))
            sender.start()
            for body in want:
                status, whole = reply(f)
                got = whole.partition(b"\r\n\r\n")[2]
                assert status == 200 and got == body, (seed, status, len(got), len(body))
                replies += 1
            sender.join()
    print(f"ok  {replies} chunked and other requests on {connections} connections are answered, bodies echoed")


BAD_CHUNKS = [
    (b"5\nhello\r\n0\r\n\r\n", 400), (b"5;a\nb\r\nhello\r\n0\r\n\r\n", 400), (b"5\rhello\r\n0\r\n\r\n", 400),
    (b"5\r\nhello\n0\r\n\r\n", 400), (b"3\r\nhello\r\n0\r\n\r\n", 400), (b"0x5\r\nhello\r\n0\r\n\r\n", 400),
    (b"+5\r\nhello\r\n0\r\n\r\n", 400), (b"-5\r\nhello\r\n0\r\n\r\n", 400), (b" 5\r\nhello\r\n0\r\n\r\n", 400),
    (b"\r\nhello\r\n0\r\n\r\n", 400), (b"5 5\r\nhello\r\n0\r\n\r\n", 400),
    (b"1000000000000005\r\nhello\r\n0\r\n\r\n", 400), (b"5;\0\r\nhello\r\n0\r\n\r\n", 400),
    (b"0\r\nA: b\n\r\n", 400), (b"5;" + b"a" * 5000 + b"\r\n", 400),
    (b"fffffffffffffff\r\nhello\r\n0\r\n\r\n", 413), (b"100001\r\n", 413),
    (b"0\r\n" + (b"A: " + b"b" * 4000 + b"\r\n") * 5 + b"\r\n", 431),
    # one byte more behind the size digits than a request may have, as extensions and as blanks
    ((b"1;" + b"a" * 4094 + b"\r\nx\r\n") * 4 + b"1;abcd\r\nx\r\n0\r\n\r\n", 431),
    ((b"1" + b" " * 4095 + b"\r\nx\r\n") * 4 + b"1     \r\nx\r\n0\r\n\r\n", 431),
]
BAD_HEADS = [
    (CHUNKED + b"\r\nContent-Length: 5", 400), (b"Content-Length: 5\r\n" + CHUNKED, 400),
    (CHUNKED + b"\r\n" + CHUNKED, 400), (CHUNKED + b"\r\nTransfer-Encoding: identity", 400),
    (b"Transfer-Encoding: identity\r\nContent-Length: 5", 400), (b"Transfer-Encoding : chunked", 400),
    (b"Transfer-Encoding:\r\n chunked", 400), (b"Transfer-Encoding: \x0bchunked", 400),
    (b"Transfer-Encoding: identity", 501), (b"Transfer-Encoding: gzip, chunked", 501),
    (b"Transfer-Encoding: chunked, chunked", 501), (b"Transfer-Encoding: chunked;q=1", 501),
    (b"Transfer-Encoding: xchunked", 501), (b"Transfer-Encoding:", 501),
]


def refused(request, status):
    """`request` gets `status` and a close, and the `GET` behind it no reply."""
    with dial() as s, s.makefile("rb") as f:
        s.sendall(request + GET)
        got, whole = reply(f)
        try:
            rest = f.read()
        except ConnectionResetError:
            rest = b""
        assert got == status and b"Connection: close" in whole and rest == b"", (request[:80], got, rest)


def check_refused_chunks():
    post = b"POST /echo HTTP/1.1\r\nHost: x\r\n"
    for body, status in BAD_CHUNKS:
        refused(post + CHUNKED + b"\r\n\r\n" + body, status)
    for head, status in BAD_HEADS:
        refused(post + head + b"\r\n\r\n" + HELLO, status)
    refused(b"POST /echo HTTP/1.0\r\n" + CHUNKED + b"\r\n\r\n" + HELLO, 400)
    print(f"ok  {len(BAD_CHUNKS) + len(BAD_HEADS) + 1} malformed or refused chunked requests close the connection")


def echoed(head, body, want):
    with dial() as s, s.makefile("rb") as f:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\n" + head + b"\r\n\r\n" + body)
        status, whole = reply(f)
        assert status == 200 and whole.partition(b"\r\n\r\n")[2] == want, (head, status, whole[:200])


def check_chunk_edges():
    # 16384 bytes behind the size digits, which is all a request may have
    body = (b"1;" + b"a" * 4094 + b"\r\nx\r\n") * 4 + b"1;abc\r\nx\r\n0\r\n\r\n"
    echoed(CHUNKED, body, b"xxxxx")
    for head in [b"Transfer-Encoding-X: a\r\n" + CHUNKED, CHUNKED + b"\r\nTransfer-Encoding-X: a"]:
        echoed(head, HELLO, b"hello")
    # more than one turn reads from a connection, with nothing coming after it to wake the server
    large = bytes(1_000_000)
    echoed(b"Content-Length: 1000000", large, large)
    echoed(CHUNKED, b"f4240\r\n" + large + b"\r\n0\r\n\r\n", large)
    print("ok  16384 bytes of chunk extensions pass; a Transfer-Encoding-X before or after the real one does not matter; 1 MB bodies come back")


def check_refused_large():
    """A refusal reaches a client that is still sending."""
    body = b"x" * 2_000_000
    chunked = b"%x\r\n" % len(body) + body + b"\r\n0\r\n\r\n"
    cases = [
        (b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body, 413),
        (b"POST /echo HTTP/1.1\r\nHost: x\r\n" + CHUNKED + b"\r\n\r\n" + chunked, 413),
        (b"GET / HTTP/1.1\r\nHost: x\r\nX-Big: " + body + b"\r\n\r\n", 431),
        (b"BAD / HTTP/1.1\r\nHost: x\r\n\r\n" + body, 501),
    ]
    for request, status in cases * 5:
        with dial() as s, s.makefile("rb") as f:
            s.sendall(request)
            got, whole = reply(f)
            assert got == status and b"Connection: close" in whole and f.read() == b"", (status, got, whole[:200])
    print(f"ok  {len(cases) * 5} refused requests of 2 MB, sent whole, get their reply and a clean end")


def check_close_is_bounded():
    """A client that goes on sending after a refusal does not keep its connection."""
    with dial() as s:
        s.sendall(b"BAD / HTTP/1.1\r\nHost: x\r\n\r\n")
        start = time.monotonic()
        try:
            while time.monotonic() - start < 5:
                s.sendall(b"x" * 1000)
                time.sleep(0.05)
        except OSError:
            pass
        took = time.monotonic() - start
    assert 0.5 < took < 4, f"closed after {took:.1f} s"
    print(f"ok  a client that keeps sending after a refusal is cut off after {took:.1f} s")
