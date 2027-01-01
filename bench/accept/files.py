"""`files`: what `Res.file` sends. Starts the app itself, on a directory that `www.py` writes."""
import os
import pathlib
import re
import select
import socket
import tempfile
import time
import urllib.parse

import www
from client import GET, allocs, ask, reply
from stop import Server

# The names that are served, with their content type.
TEXT = b"text/plain; charset=utf-8"
SCRIPT = b"text/javascript; charset=utf-8"
BYTES = b"application/octet-stream"
TYPES = {"zero": BYTES, "one.txt": TEXT, "small.bin": BYTES, "large.bin": BYTES, "f100.txt": TEXT,
         "big.bin": BYTES, "step.bin": BYTES, "link.txt": TEXT, "sub/dir/app.js": SCRIPT,
         "sub/dir/app.js.br": BYTES, "sub/dir/app.js.gz": b"application/gzip", "lib.js": SCRIPT,
         "lib.js.gz": b"application/gzip", "with space.txt": TEXT}


def url(name, base="/file/"):
    return (base + urllib.parse.quote(name)).encode()


def get(s, f, target, headers=b"", method=b"GET"):
    """One request on an open connection: (status, head, body)."""
    s.sendall(b"%s %s HTTP/1.1\r\nHost: x\r\n%s\r\n" % (method, target, headers))
    status, whole = reply(f, head_only=method == b"HEAD")
    head, _, body = whole.partition(b"\r\n\r\n")
    return status, head + b"\r\n", body


def field(head, name):
    found = re.search(rb"\r\n%s: +([^\r]*)\r\n" % name, head)
    return found and found[1]


def dated(head):
    """`head` without its `Date`."""
    return re.sub(rb"Date: [^\r]*\r\n", b"", head)


def check_contents(s, f, root, base="/file/"):
    for name, kind in TYPES.items():
        data = (root / name).read_bytes()
        status, head, body = get(s, f, url(name, base))
        assert status == 200 and body == data, (name, status, len(body), len(data))
        assert field(head, b"Content-Type") == kind, (name, head)
        assert field(head, b"Content-Length") == b"%d" % len(data), (name, head)
        tag = b'"%d-%d"' % (len(data), (root / name).stat().st_mtime_ns)
        assert field(head, b"ETag") == tag, (name, head)
        status, only, _ = get(s, f, url(name, base), method=b"HEAD")
        assert status == 200 and dated(only) == dated(head), (name, only, head)
    assert get(s, f, b"/")[2] == b"ok"
    print(f"ok  {len(TYPES)} files by {base}: the same bytes, length, type and ETag, and the same head for HEAD")


def check_misses(s, f):
    misses = [".secret", "../package.blood", "%2e%2e/package.blood", "sub", "sub/", "", "linked/dir/app.js",
              "broken", "nope"]
    for name in misses:
        status, _, body = get(s, f, b"/file/" + name.encode())
        assert status == 404 and not body, (name, status, body[:100])
        assert get(s, f, b"/")[2] == b"ok"
    print(f"ok  {len(misses)} names that are not served give 404 and keep the connection")


def check_known(s, f):
    tag = field(get(s, f, b"/file/one.txt")[1], b"ETag")
    for given in [tag, b'"x", ' + tag + b', "y"', b"W/" + tag, b"*"]:
        status, head, body = get(s, f, b"/file/one.txt?cc", b"If-None-Match: %s\r\n" % given)
        assert status == 304 and not body and field(head, b"ETag") == tag, (given, status, head)
        assert field(head, b"Cache-Control") == b"max-age=60", head
        assert get(s, f, b"/")[2] == b"ok"
    for other in [b'"0-0"', tag.replace(b'"', b""), b'"1' + tag[1:]]:
        status, head, body = get(s, f, b"/file/one.txt", b"If-None-Match: %s\r\n" % other)
        assert status == 200 and len(body) == 1, (other, status, head)
    print("ok  304 with ETag and Cache-Control for the ETag alone, in a list, with W/ and for *, else 200")


def check_variants(s, f, root, base="/file/"):
    """Which file a client gets that says what codings it takes."""
    app = "sub/dir/app.js"
    cases = [(app, b"br", "br"), (app, b"gzip", "gz"), (app, b"gzip, br", "br"), (app, b"br, gzip", "br"),
             (app, b"BR", "br"), (app, b"deflate, GZip", "gz"), (app, b"br;q=0, gzip", "gz"), (app, b"gzip;q=0", ""),
             (app, b"br;q=0.000, gzip;q=0.5", "gz"), (app, b"x-gzip", ""), (app, b"*", ""), (app, None, ""),
             ("lib.js", b"gzip, br", "gz"), ("lib.js", None, "")]
    for name, codings, suffix in cases:
        row = name + "." + suffix if suffix else name
        header = b"" if codings is None else b"Accept-Encoding: %s\r\n" % codings
        status, head, body = get(s, f, url(name, base), header)
        assert status == 200 and body == (root / row).read_bytes(), (name, codings, status, len(body))
        coding = {"br": b"br", "gz": b"gzip", "": None}[suffix]
        assert field(head, b"Content-Encoding") == coding and field(head, b"Vary") == b"Accept-Encoding", head
        assert field(head, b"Content-Type") == SCRIPT and field(head, b"Content-Length") == b"%d" % len(body), head
        tag = b'"%d-%d"' % (len(body), (root / row).stat().st_mtime_ns)
        assert field(head, b"ETag") == tag, head
        status, only, _ = get(s, f, url(name, base), header, method=b"HEAD")
        assert status == 200 and dated(only) == dated(head), (only, head)
        status, known, _ = get(s, f, url(name, base), header + b"If-None-Match: %s\r\n" % tag)
        assert status == 304 and field(known, b"ETag") == tag and field(known, b"Vary") == b"Accept-Encoding", known
    plain = field(get(s, f, url(app, base))[1], b"ETag")
    assert get(s, f, url(app, base), b"Accept-Encoding: br\r\nIf-None-Match: %s\r\n" % plain)[0] == 200
    for name in ["sub/dir/app.js.gz", "f100.txt"]:
        head = get(s, f, url(name, base), b"Accept-Encoding: br, gzip\r\n")[1]
        assert field(head, b"Content-Encoding") is None and field(head, b"Vary") is None, (name, head)
    print(f"ok  {len(cases)} requests by {base} get the variant their Accept-Encoding asks for, with Vary")


def check_pipeline(s, f, root, base="/file/"):
    """Replies with and without a file, written at once: whole, in order, then the end."""
    wants = [(b"/", b"ok"), (url("f100.txt", base), (root / "f100.txt").read_bytes()), (b"/", b"ok"),
             (url("big.bin"), (root / "big.bin").read_bytes()), (url("one.txt", base), (root / "one.txt").read_bytes()),
             (url("nope"), b""), (url("large.bin", base), (root / "large.bin").read_bytes()),
             (url("f100.txt", base), (root / "f100.txt").read_bytes())]
    last = len(wants) - 1
    s.sendall(b"".join(b"GET %s HTTP/1.1\r\n%s\r\n" % (target, b"Connection: close\r\n" if i == last else b"")
                       for i, (target, _) in enumerate(wants)))
    for i, (target, want) in enumerate(wants):
        status, whole = reply(f)
        head, _, body = whole.partition(b"\r\n\r\n")
        assert body == want and status == (404 if target == url("nope") else 200), (target, status, len(body))
        assert (b"Connection: close" in head) == (i == last), (target, head)
    assert f.read() == b"", "bytes after the last reply"
    print(f"ok  {len(wants)} requests for /, files and a miss written at once by {base}: whole, in order, then the end")


def check_many(s, f, root):
    """More files at once than one turn sends, and then the sending side shut."""
    want = (root / "large.bin").read_bytes()
    s.sendall(b"GET /file/large.bin HTTP/1.1\r\n\r\n" * 40)
    s.shutdown(socket.SHUT_WR)
    for i in range(40):
        head_of(f)
        assert f.read(len(want)) == want, i
    assert f.read() == b""
    print("ok  40 large files asked at once before a shutdown of the sender: all arrive, then the end")


def check_allocs(s, f, root):
    """No allocation per file on a warm worker."""
    kinds = [(b"/file/one.txt", b""), (b"/file/f100.txt", b""), (b"/file/large.bin", b""), (b"/file/nope", b""),
             (b"/file-later/one.txt", b""), (b"/file-later/large.bin", b""),
             (b"/file/sub/dir/app.js", b"Accept-Encoding: gzip, br\r\n"), (b"/file/lib.js", b"Accept-Encoding: gzip\r\n"),
             (b"/file/one.txt?cc", b"If-None-Match: *\r\n")]

    def run(times):
        for target, headers in kinds:
            for _ in range(times):
                get(s, f, target, headers)
        for _ in range(times):
            get(s, f, b"/file/f100.txt", method=b"HEAD")

    big = (root / "big.bin").read_bytes()

    def whole():
        # Too much for the socket buffers, so pieces of it go through the ring.
        for _ in range(20):
            assert get(s, f, b"/file/big.bin")[2] == big

    run(50)
    whole()
    allocs(s, f)
    before = allocs(s, f)
    run(2000)
    whole()
    grew = allocs(s, f) - before
    assert grew == 0, f"/allocs rose by {grew}"
    print(f"ok  /allocs rose by 0 over 2000 requests of each of {len(kinds) + 1} kinds and 20 of 20 MB")


def check_missing(app):
    server = Server(app, directory=("/no/such/dir",))
    got = server.process.wait(20)
    said = server.process.stderr.read()
    assert got == 1 and b"/no/such/dir" in said, (got, said)
    print("ok  a missing directory: exit 1, and the message names it")


def connect(server):
    s = server.dial()
    return s, s.makefile("rb")


GET_BIG = b"GET /file/big.bin HTTP/1.1\r\nHost: x\r\n\r\n"


def open_files(server):
    return len(os.listdir(f"/proc/{server.process.pid}/fd"))


def idle_files(server):
    """The descriptors the server has once their number has stopped changing."""
    count, same = open_files(server), 0
    while same < 5:
        time.sleep(0.05)
        now = open_files(server)
        count, same = now, same + 1 if now == count else 0
    return count


def settles(server, want, within, meanwhile=lambda: None):
    """Waits until the server has `want` descriptors, and gives the seconds that took."""
    start = time.monotonic()
    while open_files(server) != want:
        assert time.monotonic() - start < within, f"{open_files(server)} descriptors, not {want}"
        meanwhile()
        time.sleep(0.05)
    return time.monotonic() - start


def check_leavers(server):
    before = idle_files(server)
    for _ in range(10):
        clients = [server.dial() for _ in range(30)]
        for s in clients:
            s.sendall(GET_BIG)
        for i, s in enumerate(clients):
            assert s.recv(65536)
            if i % 2:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
            s.close()
    settles(server, before, 5)
    s, f = connect(server)
    with s, f:
        assert get(s, f, b"/")[2] == b"ok"
    settles(server, before, 5)
    print("ok  300 clients that leave in the middle of 20 MB, half with a reset: answers, no descriptor is left")


def check_neighbour(server, root):
    """A download takes the worker's turns one at a time."""
    size = (root / "big.bin").stat().st_size
    slowest, got = 0.0, 0
    s, f = connect(server)
    with s, f, server.dial() as load:
        load.sendall(GET_BIG)
        while got < size:
            s.sendall(GET)
            asked = time.monotonic()
            answered = False
            while not answered:
                for ready in select.select([load, s], [], [], 1)[0]:
                    if ready is s:
                        assert reply(f)[0] == 200
                        slowest = max(slowest, time.monotonic() - asked)
                        answered = True
                    else:
                        data = load.recv(1 << 20)
                        assert data, "the download ended early"
                        got += len(data)
    assert slowest < 0.05, f"`/` waited {slowest * 1000:.0f} ms"
    print(f"ok  20 MB arrive while another connection asks for / without pause: {slowest * 1000:.1f} ms at worst")


def check_silent(app, root):
    """With `idle_secs` 1: clients that ask and never read have 8 times that while a file is sent."""
    server = Server(app, idle=1, directory=(str(root),)).ready()
    s, f = connect(server)
    with s, f:
        assert get(s, f, b"/")[2] == b"ok"
        before = idle_files(server)
        clients = [server.dial() for _ in range(50)]
        for c in clients:
            c.sendall(GET_BIG)

        def ask_root():
            assert get(s, f, b"/")[2] == b"ok"

        ask_root()  # Idle connections are looked for when the worker has something to do.
        took = settles(server, before, 12, ask_root)
        assert took > 7.5, f"closed after {took:.1f} s"
    for c in clients:
        c.close()
    server.end(server.signal())
    print(f"ok  50 clients that ask for 20 MB and do not read: / is answered, and they are closed after {took:.1f} s")


def check_steady(app, root):
    """With `idle_secs` 2: a download read at 200 KB/s. The pieces that go through the ring, which alone
    count as traffic, are some 6 s apart."""
    server = Server(app, idle=2, directory=(str(root),)).ready()
    want = (root / "big.bin").read_bytes()
    (s, f), (other, g) = connect(server), connect(server)
    with s, f, other, g:
        s.sendall(GET_BIG)
        head_of(f)
        got, start = bytearray(), time.monotonic()
        while time.monotonic() - start < 12:
            got += f.read(20_000)
            assert get(other, g, b"/")[2] == b"ok"
            time.sleep(max(0.0, start + len(got) / 200_000 - time.monotonic()))
        got += f.read(len(want) - len(got))
        assert got == want, f"cut after {len(got)} of {len(want)} bytes"
        assert get(s, f, b"/")[2] == b"ok"
    server.end(server.signal())
    print("ok  with an idle timeout of 2 s a download read at 200 KB/s for 12 s arrives whole")


def slow_read(s, f, length, every=lambda got: None):
    """The body of one reply, read at some 6 MB a second."""
    got = bytearray()
    while len(got) < length:
        data = f.read(min(65536, length - len(got)))
        if not data:
            break
        got += data
        every(len(got))
        time.sleep(0.01)
    return bytes(got)


def head_of(f):
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        assert line, head
        head += line
    return head


def check_drain(app, root):
    server = Server(app, directory=(str(root),)).ready()
    want = (root / "big.bin").read_bytes()
    s, f = connect(server)
    with s, f:
        s.sendall(GET_BIG)
        head_of(f)
        told = []

        def stop(got):
            if got > len(want) // 4 and not told:
                told.append(server.signal())

        assert slow_read(s, f, len(want), stop) == want
        assert f.read() == b""
    took = server.end(told[0])
    print(f"ok  SIGTERM during a download of 20 MB: it ends whole, exit 0 after {took:.1f} s")


def check_cut(app, root):
    """A file that becomes shorter while it is sent."""
    (root / "cut.bin").write_bytes((root / "big.bin").read_bytes())
    server = Server(app, directory=(str(root),)).ready()
    s, f = connect(server)
    with s, f:
        s.sendall(b"GET /file/cut.bin HTTP/1.1\r\n\r\n")
        head = head_of(f)
        length = int(field(head, b"Content-Length"))
        start = f.read(65536)
        os.truncate(root / "cut.bin", 100_000)
        got = len(start) + len(f.read())
        assert got < length, (got, length)
    s, f = connect(server)
    with s, f:
        assert get(s, f, b"/file/one.txt")[0] == 200
        assert get(s, f, b"/file/big.bin")[2] == (root / "big.bin").read_bytes()
    server.end(server.signal())
    print(f"ok  a file cut short while it is sent ends that connection only, after {got} of {length} bytes")


def check_serving(app, root):
    server = Server(app, helpers=4, directory=(str(root),)).ready()
    for check, base in [(check_contents, ("/file/",)), (check_contents, ("/file-later/",)),
                        (check_variants, ("/file/",)), (check_variants, ("/file-later/",)),
                        (check_pipeline, ("/file/",)), (check_pipeline, ("/file-later/",)), (check_many, ())]:
        s, f = connect(server)
        with s, f:
            check(s, f, root, *base)
    s, f = connect(server)
    with s, f:
        check_misses(s, f)
        check_known(s, f)
        check_allocs(s, f, root)
    check_leavers(server)
    check_neighbour(server, root)
    server.end(server.signal())


def run(app):
    with tempfile.TemporaryDirectory() as made:
        root = pathlib.Path(made)
        www.build(root)
        try:
            check_serving(app, root)
            check_silent(app, root)
            check_steady(app, root)
            check_drain(app, root)
            check_cut(app, root)
            check_missing(app)
        finally:
            for process in Server.started:
                if process.poll() is None:
                    process.kill()
                    process.wait()
