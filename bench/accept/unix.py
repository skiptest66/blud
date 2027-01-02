"""`unix`: the Unix socket, its file and what else can be at the path. Starts the app itself, in a directory of its
own beside `PORT`, which is a path."""
import collections
import os
import shutil
import stat
import tempfile
import time

from client import GET, OK, PORT, dial, reply
from stop import Server, until_closed


def answers(path):
    with dial(path) as s, s.makefile("rb") as f:
        s.sendall(GET)
        assert OK.fullmatch(reply(f)[1])


def refused(app, path):
    """A server that must not start on `path`: exit 1 within 2 s, and the path in the message."""
    server = Server(app, port=path)
    assert server.process.wait(2) == 1, "a server runs on a path that is taken"
    said = server.process.stderr.read()
    assert path.encode() in said, said


def end(server):
    server.end(server.signal())
    assert not os.path.lexists(server.port), "the file is still there after SIGTERM"


def check_file(app, d):
    p = f"{d}/file"
    os.mkdir(d)
    old = os.umask(0o077)
    try:
        server = Server(app, port=p).ready()
    finally:
        os.umask(old)
    mode = os.lstat(p).st_mode
    assert stat.S_ISSOCK(mode) and stat.S_IMODE(mode) == 0o666, oct(mode)
    assert os.listdir(d) == ["file"], os.listdir(d)
    refused(app, p)
    answers(p)
    server.process.kill()
    server.process.wait()
    assert os.path.exists(p), "no file after `kill -9`"
    start = time.monotonic()
    server = Server(app, port=p).ready()
    took = time.monotonic() - start
    assert took < 2, took
    end(server)
    print(f"ok  the file is a socket with mode 0666 under `umask 077`, a second server exits with 1, and behind "
          f"`kill -9` a new one answers after {took * 1000:.0f} ms")


def check_others(app, d):
    p = f"{d}.other"
    with open(p, "w") as f:
        f.write("kept")
    refused(app, p)
    with open(p) as f:
        assert stat.S_ISREG(os.lstat(p).st_mode) and f.read() == "kept", "the file was changed"
    os.remove(p)
    os.symlink(f"{d}.nowhere", p)
    refused(app, p)
    assert os.readlink(p) == f"{d}.nowhere" and not os.path.exists(p), "the link was changed"
    os.remove(p)
    os.mkdir(p)
    refused(app, p)
    assert os.path.isdir(p) and not os.listdir(p), "the directory was changed"
    os.rmdir(p)
    print("ok  an ordinary file, a link to nowhere and a directory at the path: exit 1, and they stay as they were")


def check_length(app, d):
    p = f"{d}/" + "x" * (106 - len(d))
    assert len(p) == 107, f"{d} is too long for this check"
    os.mkdir(d)
    server = Server(app, port=p).ready()
    end(server)
    refused(app, p + "x")
    print("ok  a path of 107 bytes works, one of 108 is an error")


def check_handover(app, d):
    """A new server takes the path while the old one still answers what has started."""
    p = f"{d}.handover"
    old = Server(app, port=p, helpers=1).ready()
    s = dial(p)
    s.sendall(b"GET /slow/1000 HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(0.05)
    since = old.signal()
    while os.path.exists(p):
        assert time.monotonic() - since < 0.1, "the file is there 0.1 s after SIGTERM"
        time.sleep(0.005)
    new = Server(app, port=p).ready()
    assert old.process.poll() is None, "the old server ended before its request"
    inode = os.lstat(p).st_ino
    assert until_closed(s).endswith(b"ok")
    s.close()
    old.end(since)
    assert os.lstat(p).st_ino == inode, "the old server removed the file of the new one"
    answers(p)
    end(new)
    print("ok  SIGTERM while a helper works: the file goes at once, a new server takes the path, and its file stays")


def check_foreign(app, d):
    """A stop leaves the file alone if it is that of another server by now."""
    p = f"{d}.foreign"
    old = Server(app, port=p).ready()
    os.unlink(p)
    new = Server(app, port=p).ready()
    old.end(old.signal())
    assert os.path.exists(p), "the file of the new server is gone"
    answers(p)
    end(new)
    print("ok  a server whose file was replaced by that of another one leaves it there when it stops")


def check_spread(app, d):
    """With 32 accepts each one worker took all of them."""
    server = Server(app, workers=2, port=f"{d}.spread").ready()
    fds = f"/proc/{server.process.pid}/fd"
    if not any(os.readlink(f"{fds}/{fd}") == "anon_inode:[io_uring]" for fd in os.listdir(fds)):
        end(server)
        print("ok  how 2 workers share the connections is checked on the ring only")
        return
    conns = []
    for _ in range(16):
        conns.append(server.dial())
        time.sleep(0.005)
    workers = collections.Counter()
    for s in conns:
        with s.makefile("rb") as f:
            s.sendall(b"GET /worker HTTP/1.1\r\nHost: x\r\n\r\n")
            workers[reply(f)[1].rsplit(b"\r\n", 1)[1]] += 1
        s.close()
    assert len(workers) == 2 and min(workers.values()) >= 4, workers
    end(server)
    print(f"ok  16 connections 5 ms apart on 2 workers: {' and '.join(str(n) for n in sorted(workers.values()))}")


def run(app):
    assert isinstance(PORT, str), "`unix` takes a path in place of the port"
    d = tempfile.mkdtemp(prefix="unix-", dir=os.path.dirname(PORT) or ".")
    try:
        check_file(app, f"{d}/a")
        check_others(app, f"{d}/b")
        check_length(app, f"{d}/c")
        check_handover(app, f"{d}/d")
        check_foreign(app, f"{d}/f")
        check_spread(app, f"{d}/e")
    finally:
        for process in Server.started:
            if process.poll() is None:
                process.kill()
                process.wait()
        shutil.rmtree(d, ignore_errors=True)
