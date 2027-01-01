"""Quiet connections (`idle`) and handlers that wait (`helpers`)."""
import select
import socket
import time

from client import GET, OK, allocs, ask, dial, reply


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
            slow.sendall(b"POST /?sleep HTTP/1.1\r\nHost: x\r\n\r\n")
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


SLOW = b"GET /slow/5 HTTP/1.1\r\nHost: x\r\n\r\n"


def check_handed():
    """Handed requests beside, before and after direct ones."""
    with dial() as s, s.makefile("rb") as f:
        assert ask(s, f, "GET", "/slow/5")[2] == b"ok"
        assert ask(s, f, "GET", "/")[2] == b"ok"
    with dial() as a, a.makefile("rb") as fa, dial() as b, b.makefile("rb") as fb:
        a.sendall(b"GET /slow/200 HTTP/1.1\r\nHost: x\r\n\r\n")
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
        s.sendall(b"".join(b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % target for target in targets))
        bodies = [reply(f)[1].partition(b"\r\n\r\n")[2] for _ in targets]
        assert bodies == [b"ok", b"ok", b"7", b"ok", b"ok"], bodies
    print("ok  /, /slow/5, a parameter route, /slow/5 and / written at once come back in order")

    with dial() as s, s.makefile("rb") as f:
        big = b"GET /big HTTP/1.1\r\nHost: x\r\n\r\n"
        body = b"GET /slow/5 HTTP/1.1\r\nHost: x\r\nContent-Length: 102400\r\n\r\n" + b"x" * 102400
        s.sendall(big + big + SLOW + big + big + big + body + GET)
        sizes = [len(reply(f)[1].partition(b"\r\n\r\n")[2]) for _ in range(8)]
        assert sizes == [102400, 102400, 2, 102400, 102400, 102400, 2, 2], sizes
    print("ok  100 KB replies before a handed request, and a handed request with a 100 KB body")


def check_parked():
    """One handed request: its headers, its bytes and the idle timeout."""
    with dial() as s, s.makefile("rb") as f:
        s.sendall(b"GET /slow/5 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        status, whole = reply(f)
        assert status == 200 and b"Connection: close" in whole and f.read() == b"", whole
    with dial() as s, s.makefile("rb") as f:
        s.sendall(b"HEAD /slow/5 HTTP/1.1\r\nHost: x\r\n\r\n")
        status, head = reply(f, head_only=True)
        assert status == 200 and b"Content-Length: 2\r\n" in head, head
        assert OK.fullmatch((s.sendall(GET), reply(f)[1])[1])
    with dial() as s, s.makefile("rb") as f:
        for i in range(len(SLOW)):
            s.sendall(SLOW[i:i + 1])
        assert OK.fullmatch(reply(f)[1])
    with dial() as s, s.makefile("rb") as f:
        s.sendall(SLOW)
        s.shutdown(socket.SHUT_WR)
        assert OK.fullmatch(reply(f)[1]) and f.read() == b""
    print("ok  /slow/5 with Connection: close, HEAD, a byte at a time, and before a shutdown of the sender")

    with dial() as s, s.makefile("rb") as f, dial() as busy, busy.makefile("rb") as g:
        start = time.monotonic()
        s.sendall(b"GET /slow/3000 HTTP/1.1\r\nHost: x\r\n\r\n")
        while not select.select([s], [], [], 0.1)[0]:
            assert time.monotonic() - start < 5
            assert ask(busy, g, "GET", "/")[2] == b"ok"
        assert OK.fullmatch(reply(f)[1])
    print(f"ok  /slow/3000 answered after {time.monotonic() - start:.1f} s with an idle timeout of 1 s")


def check_crowd():
    """Many handed requests at once, and no allocation."""
    for i in range(250):
        with dial() as s:
            if i % 2:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
                s.sendall(SLOW + GET)
            else:
                s.sendall(SLOW)
    with dial() as s, s.makefile("rb") as f:
        assert ask(s, f, "GET", "/")[2] == b"ok"
        assert ask(s, f, "GET", "/slow/5")[2] == b"ok"
    print("ok  250 clients that leave while parked, half with a reset: the server still answers")

    # Each sends right after it connects: the idle timeout is one second.
    conns = []
    for _ in range(1300):
        conns.append(dial())
        conns[-1].sendall(SLOW)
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
                s.sendall(b"GET /pass HTTP/1.1\r\nHost: x\r\n\r\n")
            for f in files:
                assert reply(f)[0] == 200

    passes(63)
    allocs(conns[0], files[0])
    before = allocs(conns[0], files[0])
    passes(2500)
    grew = allocs(conns[0], files[0]) - before
    # One per request would be 20000. A single one turns up now and then on a busy machine.
    assert grew <= 64, f"/allocs rose by {grew}"
    print(f"ok  /allocs rose by {grew} over 20000 /pass")


def check_helpers():
    """With `idle_secs` 1 and 4 helpers: requests that are handed over."""
    check_handed()
    check_parked()
    check_crowd()
