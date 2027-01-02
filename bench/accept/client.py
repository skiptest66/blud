"""The HTTP client the checks share. `PORT` is the server's port, or the path of its Unix socket, from the command
line."""
import re
import socket
import sys

PORT = int(sys.argv[1]) if sys.argv[1].isdigit() else sys.argv[1]
GONE = (ConnectionRefusedError, FileNotFoundError)
GET = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"
DATE = rb"Date: \w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT"
OK = re.compile(rb"HTTP/1\.1 200 OK\r\n" + DATE + rb"\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")


def at(n):
    """The `n`th address after the one on the command line."""
    return PORT + n if isinstance(PORT, int) else f"{PORT}.{n}"


def dial(port=PORT):
    if isinstance(port, int):
        return socket.create_connection(("127.0.0.1", port), 5)
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(5)
    s.connect(port)
    return s


def reply(f, head_only=False):
    """One reply from a buffered reader: (status, bytes). An interim reply is (100, head)."""
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        assert line, f"closed inside a reply: {head!r}"
        head += line
    status = int(head.split()[1])
    if status in (100, 304):
        return status, head
    length = int(re.search(rb"Content-Length: +(\d+)", head)[1])
    return status, head if head_only else head + f.read(length)


def get(s, f, target, headers=b"", method=b"GET"):
    """One request on an open connection: (status, head, body)."""
    s.sendall(b"%s %s HTTP/1.1\r\nHost: x\r\n%s\r\n" % (method, target, headers))
    status, whole = reply(f, head_only=method == b"HEAD")
    head, _, body = whole.partition(b"\r\n\r\n")
    return status, head + b"\r\n", body


def field(head, name):
    """The value of the header `name` in a reply head, or None."""
    found = re.search(rb"\r\n%s: +([^\r]*)\r\n" % name, head)
    return found and found[1]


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
        assert got == status and b"Connection: close" in text, (request[:80], text)
        try:
            assert f.read() == b"", "bytes after the refusal"
        except ConnectionResetError:
            pass  # closed with unread request bytes


def allocs(s, f):
    s.sendall(b"GET /allocs HTTP/1.1\r\nHost: x\r\n\r\n")
    return int(reply(f)[1].rsplit(b"\r\n", 1)[1])


def ask(s, f, method, target, body=b""):
    """One request on an open connection: (status, head, body)."""
    length = b"Content-Length: %d\r\n" % len(body) if body else b""
    s.sendall(b"%s %s HTTP/1.1\r\nHost: x\r\n%s\r\n%s" % (method.encode(), target.encode(), length, body))
    status, whole = reply(f)
    head, _, text = whole.partition(b"\r\n\r\n")
    return status, head, text


def body_of(port, target):
    with dial(port) as s, s.makefile("rb") as f:
        status, _, body = ask(s, f, "GET", target)
        assert status == 200, (port, status)
        return body
