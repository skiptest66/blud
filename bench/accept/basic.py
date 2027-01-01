"""What runs against one worker without a mode, and the modes `workers` and `rival`."""
import json
import pathlib
import re
import socket
import time

import bodies
from client import GET, OK, PORT, allocs, ask, body_of, dial, expect_ok, expect_refused, reply

TABLE = pathlib.Path(__file__).parent.parent / "table" / "table.blood"
PATTERNS = re.findall(r'^\s*"(/[^"]*)",?$', TABLE.read_text(), re.M)
assert len(PATTERNS) == 40, len(PATTERNS)
MISSES = ["/nope", "/users/", "/users/42/nope", "/users/42/posts/7/x", "/health/", "/healthz",
          "/api/v1", "/api/v1/orders/", "/static", "/reports/download-zip"]
WRONG = [("DELETE", "/", b"GET, HEAD, POST"), ("POST", "/health", b"GET, HEAD"),
         ("PUT", "/users/me", b"GET, HEAD"), ("PATCH", "/users/42", b"GET, HEAD"),
         ("DELETE", "/static/a/b", b"GET, HEAD")]


def check_workers():
    seen = set()
    for _ in range(50):
        with dial() as s, s.makefile("rb") as f:
            seen.add(ask(s, f, "GET", "/worker")[2])
    assert seen == {b"0", b"1"}, seen
    print("ok  /worker shows workers 0 and 1 over 50 connections")


def check_rival(port):
    ours, theirs = body_of(PORT, "/json"), body_of(port, "/json")
    assert ours == theirs, (ours, theirs)
    print(f"ok  /json equals the rival's body, {len(ours)} bytes")


def check_framing():
    """Requests whole, pipelined and in pieces, and the heads that are refused."""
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
        ("two Content-Length", b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx", 400),
        ("Content-Length : 5", b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length : 5\r\n\r\nhello", 400),
        ("Transfer-Encoding;", b"POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding;: chunked\r\n\r\n", 400),
        ("Transfer-Encoding\\xa0", b"POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding\xa0: chunked\r\n\r\n", 400),
        ("20 KB header", b"GET / HTTP/1.1\r\nHost: x\r\nX-Big: " + b"a" * 20480 + b"\r\n\r\n", 431),
    ]:
        expect_refused(request, status)
        print(f"ok  {name}: {status} and close")
    expect_ok([GET], 1)
    print("ok  still answers /")


def check_end_with_request():
    """A request and the end of the client in one segment: the reply, then the end."""
    for answered in [False, True] * 20:
        with dial() as s, s.makefile("rb") as f:
            if answered:
                s.sendall(GET)
                assert OK.fullmatch(reply(f)[1])
                time.sleep(0.02)
            s.settimeout(1)
            assert s.send(GET, socket.MSG_MORE) == len(GET)
            s.shutdown(socket.SHUT_WR)
            assert OK.fullmatch(reply(f)[1])
            assert f.read() == b"", "more bytes than expected"
    print("ok  a request with the client's end in one segment: reply and close, on 20 new and 20 used connections")


def check_table():
    """Every route of the table with its parameters."""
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


def check_unmatched():
    """404, 405 and the headers a handler may set."""
    with dial() as s, s.makefile("rb") as f:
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


def rounds(conns, files, n, requests):
    for i in range(n):
        method, target, want = requests[i % len(requests)]
        for s in conns:
            s.sendall(b"%s %s HTTP/1.1\r\nHost: x\r\n\r\n" % (method, target))
        for f in files:
            assert reply(f)[0] == want


def growth(conns, files, requests, times=12500):
    """How much /allocs rises over `times` requests on each of the 8 warm connections."""
    rounds(conns, files, 1000, requests)
    allocs(conns[0], files[0])
    before = allocs(conns[0], files[0])
    rounds(conns, files, times, requests)
    return allocs(conns[0], files[0]) - before


def grown(conns, files, name, requests, times=12500):
    grew = growth(conns, files, requests, times)
    assert grew <= 64, f"/allocs rose by {grew}"
    print(f"ok  /allocs rose by {grew} over {8 * times} {name}")


def check_allocs():
    """No allocation per request on 8 warm connections."""
    conns = [dial() for _ in range(8)]
    files = [s.makefile("rb") for s in conns]
    grown(conns, files, "requests", [(b"GET", b"/", 200)])
    grown(conns, files, "requests with parameters, 404 and 405", [
        (b"GET", b"/users/42/posts/7", 200), (b"GET", b"/posts/5/comments/6", 200),
        (b"GET", b"/nope", 404), (b"DELETE", b"/", 405)])
    grown(conns, files, "/big requests", [(b"GET", b"/big", 200)], 250)
    built = growth(conns, files, [(b"POST", b"/?build", 200)])
    written = growth(conns, files, [(b"GET", b"/json", 200)])
    assert abs(written - built) <= 64, f"/json: {written}, building the object alone: {built}"
    print(f"ok  /allocs rose by {written} over 100000 /json requests, {built} over 100000 that only build the object")


def check_large():
    """JSON in and out, and large replies."""
    with dial() as s, s.makefile("rb") as f:
        want = {b"/": b"ok", b"/json": ask(s, f, "GET", "/json")[2], b"/big": b"x" * 102400}
        s.sendall(b"HEAD /json HTTP/1.1\r\nHost: x\r\n\r\n")
        status, head = reply(f, head_only=True)
        assert status == 200 and int(re.search(rb"Content-Length: +(\d+)", head)[1]) == len(want[b"/json"]), head
        assert ask(s, f, "GET", "/")[2] == b"ok"
        print("ok  HEAD /json has the length of GET and no body")
        mix = [b"/", b"/json", b"/big", b"/json", b"/", b"/big", b"/big", b"/big", b"/json", b"/"] * 3
        s.sendall(b"".join(b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % target for target in mix))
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


def check_forms():
    """`Host`, the other forms of a request line, and `OPTIONS *`."""
    with dial() as s, s.makefile("rb") as f:
        post = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\nhi\r\n"
        for request in [post + GET, b"\r\n" + GET, b"GET http://h:1/ HTTP/1.1\r\nHost: h\r\n\r\n"]:
            s.sendall(request)
            for _ in range(1 + request.startswith(b"POST")):
                got = reply(f)[1]
                assert OK.fullmatch(got), (request, got)
        s.sendall(post)
        assert OK.fullmatch(reply(f)[1])
        time.sleep(0.05)
        s.sendall(GET)
        assert OK.fullmatch(reply(f)[1])
        s.sendall(b"OPTIONS * HTTP/1.1\r\nHost: x\r\n\r\n" + GET)
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += f.readline()
        assert head.startswith(b"HTTP/1.1 204 ") and b"\r\nAllow: GET, HEAD, POST, OPTIONS\r\n" in head, head
        assert OK.fullmatch(reply(f)[1])
    for request in [b"GET / HTTP/1.1\r\n\r\n", b"GET / HTTP/1.1\r\nHost: a\r\nHost: a\r\n\r\n"]:
        expect_refused(request, 400)
    print("ok  one CR LF before a request, absolute-form and OPTIONS * answer and keep the connection; no Host or two: 400")


def run():
    check_framing()
    check_end_with_request()
    check_forms()
    check_table()
    check_unmatched()
    check_allocs()
    check_large()
    bodies.check_decoded()
    bodies.check_expect([b"/echo"])
    bodies.check_chunks([b"/echo"])
    bodies.check_refused_chunks()
    bodies.check_chunk_edges()
    bodies.check_refused_large()
    bodies.check_close_is_bounded()
