"""`files`: what `Res.file` sends. Starts the app itself, on a directory that `www.py` writes."""
import pathlib
import re
import subprocess
import tempfile
import urllib.parse

import www
from client import GET, allocs, ask, reply
from stop import Server

# The names that are served, with their content type.
TEXT = b"text/plain; charset=utf-8"
BYTES = b"application/octet-stream"
TYPES = {"zero": BYTES, "one.txt": TEXT, "small.bin": BYTES, "large.bin": BYTES, "f100.txt": TEXT,
         "big.bin": BYTES, "link.txt": TEXT, "sub/dir/app.js": b"text/javascript; charset=utf-8",
         "sub/dir/app.js.br": BYTES, "sub/dir/app.js.gz": b"application/gzip", "with space.txt": TEXT}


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


def check_pipeline(s, f, root, base="/file/"):
    """Replies with and without a file, written at once: whole, in order, then the end."""
    wants = [(b"/", b"ok"), (url("f100.txt", base), (root / "f100.txt").read_bytes()), (b"/", b"ok"),
             (url("big.bin"), (root / "big.bin").read_bytes()), (url("one.txt", base), (root / "one.txt").read_bytes()),
             (url("nope"), b""), (url("large.bin", base), (root / "large.bin").read_bytes()),
             (url("f100.txt"), (root / "f100.txt").read_bytes())]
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


def check_allocs(s, f, root):
    """No allocation per file on a warm worker."""
    kinds = [(b"/file/one.txt", b""), (b"/file/f100.txt", b""), (b"/file/large.bin", b""), (b"/file/nope", b""),
             (b"/file/one.txt?cc", b"If-None-Match: *\r\n")]

    def run(times):
        for target, headers in kinds:
            for _ in range(times):
                get(s, f, target, headers)
        for _ in range(times):
            get(s, f, b"/file/f100.txt", method=b"HEAD")

    run(50)
    allocs(s, f)
    before = allocs(s, f)
    run(2000)
    grew = allocs(s, f) - before
    assert grew == 0, f"/allocs rose by {grew}"
    print(f"ok  /allocs rose by 0 over 2000 requests of each of {len(kinds) + 1} kinds")


def check_missing(app):
    server = Server(app, directory=("/no/such/dir",))
    got = server.process.wait(20)
    said = server.process.stderr.read()
    assert got == 1 and b"/no/such/dir" in said, (got, said)
    print("ok  a missing directory: exit 1, and the message names it")


def connect(server):
    s = server.dial()
    return s, s.makefile("rb")


def check_serving(app, root):
    server = Server(app, idle=60, directory=(str(root),)).ready()
    for check in [check_contents, check_pipeline]:
        s, f = connect(server)
        with s, f:
            check(s, f, root)
    s, f = connect(server)
    with s, f:
        check_misses(s, f)
        check_known(s, f)
        check_allocs(s, f, root)
    server.end(server.signal())


def run(app):
    with tempfile.TemporaryDirectory() as made:
        root = pathlib.Path(made)
        www.build(root)
        try:
            check_serving(app, root)
            check_missing(app)
        finally:
            for process in Server.started:
                if process.poll() is None:
                    process.kill()
                    process.wait()
