#!/usr/bin/env python3
"""Phase 1 acceptance, items 2 and 3, against a running bench app.

    python3 bench/accept.py PORT
"""
import re
import socket
import sys

PORT = int(sys.argv[1])
GET = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"
DATE = rb"Date: \w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT"
OK = re.compile(rb"HTTP/1\.1 200 OK\r\n" + DATE + rb"\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")


def dial():
    return socket.create_connection(("127.0.0.1", PORT), 5)


def reply(f):
    """One whole reply from a buffered reader: (status, bytes)."""
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        assert line, f"closed inside a reply: {head!r}"
        head += line
    length = int(re.search(rb"Content-Length: (\d+)", head)[1])
    return int(head.split()[1]), head + f.read(length)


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

conns = [dial() for _ in range(8)]
files = [s.makefile("rb") for s in conns]


def rounds(n):
    for _ in range(n):
        for s in conns:
            s.sendall(GET)
        for f in files:
            assert reply(f)[0] == 200


rounds(1000)
allocs(conns[0], files[0])
before = allocs(conns[0], files[0])
rounds(12500)
grew = allocs(conns[0], files[0]) - before
assert grew <= 64, f"/allocs rose by {grew}"
print(f"ok  /allocs rose by {grew} over 100000 requests")
