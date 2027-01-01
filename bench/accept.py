#!/usr/bin/env python3
"""Acceptance checks of phases 1 to 5 against a running bench app.

    python3 bench/accept.py PORT           against `app PORT 1`
    python3 bench/accept.py PORT workers   against `app PORT 2`: both workers serve
    python3 bench/accept.py PORT idle      against `app PORT 1 2`: quiet connections are closed
    python3 bench/accept.py PORT helpers   against `app PORT 1 1 4`: handlers that wait
    python3 bench/accept.py PORT rival P2  `/json` has the same bytes as the rival on port P2
"""
import json
import pathlib
import re
import select
import socket
import sys
import time

PORT = int(sys.argv[1])
GET = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"
DATE = rb"Date: \w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT"
OK = re.compile(rb"HTTP/1\.1 200 OK\r\n" + DATE + rb"\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")


def dial(port=PORT):
    return socket.create_connection(("127.0.0.1", port), 5)


def reply(f, head_only=False):
    """One whole reply from a buffered reader: (status, bytes)."""
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        assert line, f"closed inside a reply: {head!r}"
        head += line
    length = int(re.search(rb"Content-Length: +(\d+)", head)[1])
    return int(head.split()[1]), head if head_only else head + f.read(length)


def expect_ok(chunks, count):
    """Writes `chunks` one by one and expects exactly `count` replies of `GET /`."""
    with dial() as s, s.makefile("rb") as f:
        for chunk in chunks:
            s.sendall(chunk)
        for _ in range(count):
            got = reply(f)[1]
            assert OK.fullmatch(got), got
        s.shutdown(socket.SHUT_WR)
        assert f.read() == b"", "more bytes than expected"


def expect_refused(request, status):
    with dial() as s, s.makefile("rb") as f:
        s.sendall(request)
        got, text = reply(f)
        assert got == status and b"Connection: close" in text, text
        try:
            assert f.read() == b"", "bytes after the refusal"
        except ConnectionResetError:
            pass  # closed with unread request bytes


def allocs(s, f):
    s.sendall(b"GET /allocs HTTP/1.1\r\n\r\n")
    return int(reply(f)[1].rsplit(b"\r\n", 1)[1])


def ask(s, f, method, target, body=b""):
    """One request on an open connection: (status, head, body)."""
    length = b"Content-Length: %d\r\n" % len(body) if body else b""
    s.sendall(b"%s %s HTTP/1.1\r\nHost: x\r\n%s\r\n%s" % (method.encode(), target.encode(), length, body))
    status, whole = reply(f)
    head, _, text = whole.partition(b"\r\n\r\n")
    return status, head, text


def check_workers():
    seen = set()
    for _ in range(50):
        with dial() as s, s.makefile("rb") as f:
            seen.add(ask(s, f, "GET", "/worker")[2])
    assert seen == {b"0", b"1"}, seen
    print("ok  /worker shows workers 0 and 1 over 50 connections")


def check_burst(name, before):
    """100 warm connections, `before`, one request on each: all must be answered."""
    conns = [dial() for _ in range(100)]
    files = [s.makefile("rb") for s in conns]
    for s, f in zip(conns, files):
        assert ask(s, f, "GET", "/")[2] == b"ok"
    before()
    for s in conns:
        try:
            s.sendall(GET)
        except ConnectionError:
            pass  # counted below as unanswered
    answered = 0
    for s, f in zip(conns, files):
        s.settimeout(10)
        try:
            answered += reply(f)[0] == 200
        except (AssertionError, ConnectionError):
            pass
        f.close()
        s.close()
    assert answered == 100, f"{name}: {answered} of 100 answered"
    print(f"ok  {name}: {answered} of 100 answered")


def check_idle():
    """With `idle_secs` 2: a silent connection and a half-sent request go, a busy one stays. A request
    that has arrived is answered, however late the server gets to it."""
    with dial() as s, s.makefile("rb") as f:
        assert ask(s, f, "GET", "/")[2] == b"ok"
        time.sleep(5)
        assert ask(s, f, "GET", "/")[2] == b"ok"
    print("ok  a lone client's request after 5 s of silence is answered")

    for _ in range(3):
        check_burst("100 connections quiet for 5 s, then all send", lambda: time.sleep(5))
    with dial() as slow:
        def block():
            slow.sendall(b"POST /?sleep HTTP/1.1\r\n\r\n")
            time.sleep(0.5)  # the handler is blocking the worker by now

        check_burst("100 connections that send while a handler blocks for 5 s", block)
    with dial() as idle, dial() as half, dial() as busy, busy.makefile("rb") as f:
        half.sendall(GET[:20])
        start = time.monotonic()
        closed = {}
        while len(closed) < 2 and time.monotonic() - start < 4:
            assert ask(busy, f, "GET", "/")[2] == b"ok"
            for s in select.select([x for x in (idle, half) if x not in closed], [], [], 0.1)[0]:
                assert s.recv(100) == b"", "bytes on a quiet connection"
                closed[s] = time.monotonic() - start
        assert len(closed) == 2, f"{2 - len(closed)} quiet connections still open after 4 s"
        assert ask(busy, f, "GET", "/")[2] == b"ok"
    print(f"ok  idle connection closed after {closed[idle]:.1f} s, half-sent request after {closed[half]:.1f} s")


def body_of(port, target):
    with dial(port) as s, s.makefile("rb") as f:
        status, _, body = ask(s, f, "GET", target)
        assert status == 200, (port, status)
        return body


def check_helpers():
    """With `idle_secs` 1 and 4 helpers: requests that are handed over."""
    slow = b"GET /slow/5 HTTP/1.1\r\n\r\n"
    with dial() as s, s.makefile("rb") as f:
        assert ask(s, f, "GET", "/slow/5")[2] == b"ok"
        assert ask(s, f, "GET", "/")[2] == b"ok"
    with dial() as a, a.makefile("rb") as fa, dial() as b, b.makefile("rb") as fb:
        a.sendall(b"GET /slow/200 HTTP/1.1\r\n\r\n")
        time.sleep(0.01)
        start = time.monotonic()
        assert ask(b, fb, "GET", "/")[2] == b"ok"
        took = time.monotonic() - start
        assert took < 0.05 and not select.select([a], [], [], 0)[0], took
        a.sendall(GET)  # arrives while `a` is parked
        assert OK.fullmatch(reply(fa)[1]) and OK.fullmatch(reply(fa)[1])
    print(f"ok  /slow/5, then / on the same connection; beside /slow/200 another gets / in {took * 1000:.1f} ms")

    with dial() as s, s.makefile("rb") as f:
        targets = [b"/", b"/slow/5", b"/users/1/posts/7", b"/slow/5", b"/"]
        s.sendall(b"".join(b"GET %s HTTP/1.1\r\n\r\n" % target for target in targets))
        bodies = [reply(f)[1].partition(b"\r\n\r\n")[2] for _ in targets]
        assert bodies == [b"ok", b"ok", b"7", b"ok", b"ok"], bodies
    print("ok  /, /slow/5, a parameter route, /slow/5 and / written at once come back in order")

    with dial() as s, s.makefile("rb") as f:
        big = b"GET /big HTTP/1.1\r\n\r\n"
        body = b"GET /slow/5 HTTP/1.1\r\nContent-Length: 102400\r\n\r\n" + b"x" * 102400
        s.sendall(big + big + slow + big + big + big + body + GET)
        sizes = [len(reply(f)[1].partition(b"\r\n\r\n")[2]) for _ in range(8)]
        assert sizes == [102400, 102400, 2, 102400, 102400, 102400, 2, 2], sizes
    print("ok  100 KB replies before a handed request, and a handed request with a 100 KB body")

    with dial() as s, s.makefile("rb") as f:
        s.sendall(b"GET /slow/5 HTTP/1.1\r\nConnection: close\r\n\r\n")
        status, whole = reply(f)
        assert status == 200 and b"Connection: close" in whole and f.read() == b"", whole
    with dial() as s, s.makefile("rb") as f:
        s.sendall(b"HEAD /slow/5 HTTP/1.1\r\n\r\n")
        status, head = reply(f, head_only=True)
        assert status == 200 and b"Content-Length: 2\r\n" in head, head
        assert OK.fullmatch((s.sendall(GET), reply(f)[1])[1])
    with dial() as s, s.makefile("rb") as f:
        for i in range(len(slow)):
            s.sendall(slow[i:i + 1])
        assert OK.fullmatch(reply(f)[1])
    with dial() as s, s.makefile("rb") as f:
        s.sendall(slow)
        s.shutdown(socket.SHUT_WR)
        assert OK.fullmatch(reply(f)[1]) and f.read() == b""
    print("ok  /slow/5 with Connection: close, HEAD, a byte at a time, and before a shutdown of the sender")

    with dial() as s, s.makefile("rb") as f, dial() as busy, busy.makefile("rb") as g:
        start = time.monotonic()
        s.sendall(b"GET /slow/3000 HTTP/1.1\r\n\r\n")
        while not select.select([s], [], [], 0.1)[0]:
            assert time.monotonic() - start < 5
            assert ask(busy, g, "GET", "/")[2] == b"ok"
        assert OK.fullmatch(reply(f)[1])
    print(f"ok  /slow/3000 answered after {time.monotonic() - start:.1f} s with an idle timeout of 1 s")

    for i in range(250):
        with dial() as s:
            if i % 2:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
                s.sendall(slow + GET)
            else:
                s.sendall(slow)
    with dial() as s, s.makefile("rb") as f:
        assert ask(s, f, "GET", "/")[2] == b"ok"
        assert ask(s, f, "GET", "/slow/5")[2] == b"ok"
    print("ok  250 clients that leave while parked, half with a reset: the server still answers")

    conns = [dial() for _ in range(1300)]
    for s in conns:
        s.sendall(slow)
    got = {}
    for s in conns:
        with s, s.makefile("rb") as f:
            status = reply(f)[0]
            got[status] = got.get(status, 0) + 1
    assert set(got) <= {200, 503} and sum(got.values()) == 1300, got
    print(f"ok  1300 connections ask for /slow/5 at once: {got.get(200, 0)} get 200, {got.get(503, 0)} get 503")

    conns = [dial() for _ in range(8)]
    files = [s.makefile("rb") for s in conns]

    def passes(n):
        for _ in range(n):
            for s in conns:
                s.sendall(b"GET /pass HTTP/1.1\r\n\r\n")
            for f in files:
                assert reply(f)[0] == 200

    passes(63)
    allocs(conns[0], files[0])
    before = allocs(conns[0], files[0])
    passes(2500)
    grew = allocs(conns[0], files[0]) - before
    assert grew == 0, f"/allocs rose by {grew}"
    print("ok  /allocs rose by 0 over 20000 /pass")


if sys.argv[2:3] == ["rival"]:
    ours, theirs = body_of(PORT, "/json"), body_of(int(sys.argv[3]), "/json")
    assert ours == theirs, (ours, theirs)
    print(f"ok  /json equals the rival's body, {len(ours)} bytes")
    sys.exit()
if sys.argv[2:] == ["workers"]:
    check_workers()
    sys.exit()
if sys.argv[2:] == ["helpers"]:
    check_helpers()
    sys.exit()
if sys.argv[2:3] == ["idle"]:
    check_idle()
    sys.exit()

expect_ok([GET], 1)
print("ok  one request")
expect_ok([GET + GET], 2)
print("ok  two pipelined requests in one write")
expect_ok([GET[i:i + 1] for i in range(len(GET))], 1)
print("ok  one request, a byte at a time")
post = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 102400\r\n\r\n" + b"x" * 102400
expect_ok([post[i:i + 1024] for i in range(0, len(post), 1024)] + [GET], 2)
print("ok  POST of 100 KB in 1 KB writes, then a GET")

for name, request, status in [
    ("bare LF", b"GET / HTTP/1.1\nHost: x\n\n" + GET, 400),
    ("two Content-Length", b"POST / HTTP/1.1\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx", 400),
    ("Content-Length : 5", b"POST / HTTP/1.1\r\nContent-Length : 5\r\n\r\nhello", 400),
    ("Transfer-Encoding;", b"POST / HTTP/1.1\r\nTransfer-Encoding;: chunked\r\n\r\n", 400),
    ("Transfer-Encoding\\xa0", b"POST / HTTP/1.1\r\nTransfer-Encoding\xa0: chunked\r\n\r\n", 400),
    ("20 KB header", b"GET / HTTP/1.1\r\nX-Big: " + b"a" * 20480 + b"\r\n\r\n", 431),
]:
    expect_refused(request, status)
    print(f"ok  {name}: {status} and close")
expect_ok([GET], 1)
print("ok  still answers /")

TABLE = pathlib.Path(__file__).parent / "table" / "table.blood"
PATTERNS = re.findall(r'^\s*"(/[^"]*)",?$', TABLE.read_text(), re.M)
assert len(PATTERNS) == 40, len(PATTERNS)
MISSES = ["/nope", "/users/", "/users/42/nope", "/users/42/posts/7/x", "/health/", "/healthz",
          "/api/v1", "/api/v1/orders/", "/static", "/reports/download-zip"]
WRONG = [("DELETE", "/", b"GET, HEAD, POST"), ("POST", "/health", b"GET, HEAD"),
         ("PUT", "/users/me", b"GET, HEAD"), ("PATCH", "/users/42", b"GET, HEAD"),
         ("DELETE", "/static/a/b", b"GET, HEAD")]

with dial() as s, s.makefile("rb") as f:
    for number, pattern in enumerate(PATTERNS):
        params = []

        def fill(found):
            params.append("a/b.c" if found[0].startswith("*") else f"p{number}x{len(params)}")
            return params[-1]

        path = re.sub(r"\{\w+\}|\*\w+", fill, pattern)
        status, _, body = ask(s, f, "GET", path + "?q=1")
        assert status == 200, (path, status)
        if number == 0:
            assert body == b"ok", body
        elif number == 4:
            assert len(json.loads(body)["items"]) == 12, body
        elif number == 5:
            assert body == b"x" * 102400, len(body)
        elif number == 1:
            assert body == params[1].encode(), (path, body)
        elif number in (2, 3):
            assert body.isdigit(), (path, body)
        else:
            assert body == " ".join([str(number), *params]).encode(), (path, body)
    assert ask(s, f, "GET", "/static/")[2] == b"39"
    print("ok  all 40 routes give their id and parameters")
    for path in MISSES:
        status, _, body = ask(s, f, "GET", path)
        assert status == 404 and not body, (path, status, body)
        assert ask(s, f, "GET", "/")[2] == b"ok"
    print("ok  10 misses give 404 and keep the connection")
    for method, path, allow in WRONG:
        status, head, _ = ask(s, f, method, path)
        assert status == 405 and b"\r\nAllow: " + allow + b"\r\n" in head + b"\r\n", (method, path, head)
        assert ask(s, f, "GET", "/")[2] == b"ok"
    print("ok  5 wrong methods give 405 with Allow and keep the connection")
    status, head, body = ask(s, f, "POST", "/?echo", b"a\r\nInjected: 1\r\n\x00\x7f\tz")
    lines = head.split(b"\r\n")
    assert status == 200 and body == b"ok", (status, body)
    assert b"X-Echo: a  Injected: 1    \tz" in lines, lines
    assert len(lines) == 5 and b"Content-Length: 2" in lines, lines
    assert b"X-Echo" not in ask(s, f, "GET", "/")[1]
    print("ok  a header value with CR LF stays one line, Content-Length cannot be set")

conns = [dial() for _ in range(8)]
files = [s.makefile("rb") for s in conns]


def rounds(n, requests):
    for i in range(n):
        method, target, want = requests[i % len(requests)]
        for s in conns:
            s.sendall(b"%s %s HTTP/1.1\r\n\r\n" % (method, target))
        for f in files:
            assert reply(f)[0] == want


def growth(requests, times=12500):
    """How much /allocs rises over `times` requests on each of the 8 warm connections."""
    rounds(1000, requests)
    allocs(conns[0], files[0])
    before = allocs(conns[0], files[0])
    rounds(times, requests)
    return allocs(conns[0], files[0]) - before


def grown(name, requests, times=12500):
    grew = growth(requests, times)
    assert grew <= 64, f"/allocs rose by {grew}"
    print(f"ok  /allocs rose by {grew} over {8 * times} {name}")


grown("requests", [(b"GET", b"/", 200)])
grown("requests with parameters, 404 and 405", [
    (b"GET", b"/users/42/posts/7", 200), (b"GET", b"/posts/5/comments/6", 200),
    (b"GET", b"/nope", 404), (b"DELETE", b"/", 405)])
grown("/big requests", [(b"GET", b"/big", 200)], 250)
built = growth([(b"POST", b"/?build", 200)])
written = growth([(b"GET", b"/json", 200)])
assert abs(written - built) <= 64, f"/json: {written}, building the object alone: {built}"
print(f"ok  /allocs rose by {written} over 100000 /json requests, {built} over 100000 that only build the object")

with dial() as s, s.makefile("rb") as f:
    want = {b"/": b"ok", b"/json": ask(s, f, "GET", "/json")[2], b"/big": b"x" * 102400}
    s.sendall(b"HEAD /json HTTP/1.1\r\n\r\n")
    status, head = reply(f, head_only=True)
    assert status == 200 and int(re.search(rb"Content-Length: +(\d+)", head)[1]) == len(want[b"/json"]), head
    assert ask(s, f, "GET", "/")[2] == b"ok"
    print("ok  HEAD /json has the length of GET and no body")
    mix = [b"/", b"/json", b"/big", b"/json", b"/", b"/big", b"/big", b"/big", b"/json", b"/"] * 3
    s.sendall(b"".join(b"GET %s HTTP/1.1\r\n\r\n" % target for target in mix))
    for target in mix:
        status, whole = reply(f)
        assert status == 200 and whole.partition(b"\r\n\r\n")[2] == want[target], (target, status, whole[:200])
    assert ask(s, f, "GET", "/")[2] == b"ok"
    print(f"ok  {len(mix)} pipelined /, /json and /big come back whole and in order")
    for body, want_status in [(want[b"/json"], 200), (want[b"/json"] + b" \r\n\t", 200), (want[b"/json"] + b"x", 400),
                              (want[b"/json"][:-1], 400), (b'{"total":0,"items":[]}', 200),
                              (want[b"/json"].replace(b"normal 0", b"normal \xff"), 400), (b"", 400)]:
        assert ask(s, f, "POST", "/json", body)[0] == want_status, (body[:80], want_status)
    assert ask(s, f, "GET", "/")[2] == b"ok"
    print("ok  POST /json takes the object, refuses bad JSON and bad UTF-8, and keeps the connection")
