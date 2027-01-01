"""`stop`: what a server does on SIGTERM and SIGINT. Starts the app itself, once per case."""
import os
import select
import signal
import socket
import subprocess
import threading
import time

from client import GET, OK, PORT, dial, reply


class Server:
    """`app PORT WORKERS IDLE_SECS HELPERS [DIR]`, on a port of its own."""
    last = PORT
    started = []

    def __init__(self, app, workers=1, helpers=0, port=None, idle=60, directory=(), descriptors=None, env={}):
        if port is None:
            Server.last += 1
            port = Server.last
        self.port = port
        limit = ["prlimit", f"--nofile={descriptors}"] if descriptors else []
        command = [*limit, *app.split(), str(port), str(workers), str(idle), str(helpers), *directory]
        self.process = subprocess.Popen(command, stderr=subprocess.PIPE, env={**os.environ, **env})
        Server.started.append(self.process)

    def ready(self):
        for _ in range(500):
            assert self.process.poll() is None, self.process.stderr.read()
            try:
                dial(self.port).close()
                return self
            except OSError:
                time.sleep(0.01)
        raise AssertionError(f"nothing listens on {self.port}")

    def dial(self):
        return dial(self.port)

    def signal(self, sig=signal.SIGTERM):
        self.process.send_signal(sig)
        return time.monotonic()

    def end(self, since, status=0):
        """Waits for the exit with `status` and gives the seconds it took."""
        got = self.process.wait(20)
        assert got == status, (got, self.process.stderr.read())
        return time.monotonic() - since


def until_closed(s):
    """Everything up to the close."""
    s.settimeout(15)
    got = b""
    while True:
        data = s.recv(65536)
        if not data:
            return got
        got += data


def check_backlog(app):
    """A full backlog drops a SYN, and that client waits a second for its next try."""
    server = Server(app).ready()
    conns, worst = [], 0
    for _ in range(4000):
        start = time.monotonic()
        conns.append(dial(server.port))
        worst = max(worst, time.monotonic() - start)
    for s in conns:
        s.close()
    assert worst < 0.9, f"one of 4000 connections took {worst:.2f} s"
    server.end(server.signal())
    print(f"ok  4000 connections in a row to a fresh server: the slowest takes {worst * 1000:.0f} ms")


def check_drain(app, workers, sig):
    """Quiet, half-sent and parked requests at the signal."""
    server = Server(app, workers, helpers=4).ready()
    quiet = [dial(server.port) for _ in range(300)]
    for s in quiet:
        s.sendall(GET)
    for s in quiet:
        assert OK.fullmatch(s.recv(4096))
    half = dial(server.port)
    half.sendall(GET[:10])
    slow = [dial(server.port) for _ in range(4)]
    for s in slow:
        s.sendall(b"GET /slow/500 HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(0.05)
    since = server.signal(sig)
    time.sleep(0.05)
    for _ in range(8):
        try:
            dial(server.port).close()
            raise AssertionError("a new connection was accepted while stopping")
        except ConnectionRefusedError:
            pass
    for s in quiet:
        assert until_closed(s) == b"", "bytes on a quiet connection"
    closed = time.monotonic() - since
    assert closed < 3, f"quiet connections closed after {closed:.1f} s"
    half.sendall(GET[10:])
    got = until_closed(half)
    assert b"Connection: close" in got and got.endswith(b"ok"), got
    for s in slow:
        got = until_closed(s)
        assert got.startswith(b"HTTP/1.1 200") and got.endswith(b"ok"), got
    took = server.end(since)
    for s in [half, *quiet, *slow]:
        s.close()
    print(f"ok  {sig.name}, {workers} workers: 300 quiet connections closed after {closed:.1f} s, a half-sent and "
          f"4 parked requests answered, new ones refused, exit 0 after {took:.1f} s")


def hammer(port, depth, counts, stop):
    """Sends `depth` requests at a time until a reply announces the close."""
    try:
        s = socket.create_connection(("127.0.0.1", port), 5)
    except OSError:
        counts.append((0, "refused"))
        return
    answered = 0
    end = "told to stop"
    with s, s.makefile("rb") as f:
        try:
            told = False
            while not told and not stop.is_set():
                s.sendall(GET * depth)
                for _ in range(depth):
                    got = reply(f)[1]
                    answered += 1
                    told = b"Connection: close" in got
                    if told:
                        break
            if not told:
                end = "still open"
        except (AssertionError, OSError) as error:
            end = f"lost: {error!r}"
    counts.append((answered, end))


def check_load(app, workers, depth):
    server = Server(app, workers).ready()
    counts = []
    stop = threading.Event()
    clients = [threading.Thread(target=hammer, args=(server.port, depth, counts, stop)) for _ in range(40)]
    for t in clients:
        t.start()
    time.sleep(0.5)
    took = server.end(server.signal())
    stop.set()
    for t in clients:
        t.join()
    ends = {end for _, end in counts}
    assert len(counts) == 40 and ends == {"told to stop"}, ends
    answered = sum(n for n, _ in counts)
    print(f"ok  40 clients, {workers} workers, {depth} at a time: {answered} replies, each connection "
          f"ends after `Connection: close`, exit 0 after {took:.2f} s")


def pipeline(port, counts):
    """Keeps 4 `GET /big` in flight until a reply announces the close. Then the end must be clean."""
    big = b"GET /big HTTP/1.1\r\nHost: x\r\n\r\n"
    answered = 0
    told = False
    try:
        with socket.create_connection(("127.0.0.1", port), 5) as s, s.makefile("rb") as f:
            s.sendall(big * 4)
            while not told:
                got = reply(f)[1]
                assert len(got) > 102400, len(got)
                answered += 1
                told = b"Connection: close" in got[:200]
                if not told:
                    try:
                        s.sendall(big)
                    except OSError:
                        pass  # the replies that were sent must still arrive
            assert f.read() == b"", "bytes after the last reply"
        end = "clean"
    except (AssertionError, OSError) as error:
        end = f"{'reset after' if told else 'cut before'} the last reply: {type(error).__name__}"
    counts.append((answered, end))


def check_pipeline(app):
    """The close must not cut the last reply of a client that is still sending."""
    counts = []
    for _ in range(3):
        server = Server(app).ready()
        clients = [threading.Thread(target=pipeline, args=(server.port, counts)) for _ in range(30)]
        for t in clients:
            t.start()
        time.sleep(0.5)
        server.end(server.signal())
        for t in clients:
            t.join()
    bad = [end for _, end in counts if end != "clean"]
    kinds = {kind: bad.count(kind) for kind in set(bad)}
    assert len(counts) == 90 and not bad, f"{len(bad)} of {len(counts)} clients: {kinds}"
    print(f"ok  3 stops under 30 clients with 4 `GET /big` in flight: {sum(n for n, _ in counts)} replies, "
          f"every last one whole and no reset")


def check_rebind(app):
    old = Server(app, helpers=1).ready()
    s = dial(old.port)
    s.sendall(b"GET /slow/1000 HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(0.05)
    since = old.signal()
    time.sleep(0.05)
    new = Server(app, port=old.port).ready()
    with dial(new.port) as c, c.makefile("rb") as f:
        c.sendall(GET)
        assert OK.fullmatch(reply(f)[1])
    assert old.process.poll() is None, "the old server ended before its request"
    assert until_closed(s).endswith(b"ok")
    s.close()
    old.end(since)
    new.end(new.signal())
    again = Server(app, port=old.port).ready()
    again.end(again.signal())
    print("ok  a second server binds the port while the first answers /slow/1000, and right after an end")


def half_sent(app, **kwargs):
    server = Server(app, **kwargs).ready()
    s = dial(server.port)
    s.sendall(GET[:10])
    time.sleep(0.05)
    return server, s


def check_forced(app):
    server, s = half_sent(app)
    took = server.end(server.signal())
    assert 9 < took < 12, took
    print(f"ok  a half-sent request and nothing else: exit 0 after {took:.1f} s")
    s.close()

    server, s = half_sent(app)
    server.signal()
    time.sleep(0.2)
    took = server.end(server.signal())
    assert took < 0.5, took
    print(f"ok  a second signal ends it in {took * 1000:.0f} ms")
    s.close()

    server = Server(app, helpers=1).ready()
    s = dial(server.port)
    s.sendall(b"GET /slow/3000 HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(0.05)
    server.signal()
    time.sleep(0.2)
    server.signal()
    time.sleep(0.2)
    assert server.process.poll() is None, "ended before the helper did"
    took = server.end(server.signal(), status=-signal.SIGTERM)
    assert took < 0.5, took
    print(f"ok  with a helper in /slow/3000 a third signal kills the process, in {took * 1000:.0f} ms")
    s.close()


def check_descriptors(app):
    """Without a free descriptor the rest waits in the backlog, and costs nothing."""
    server = Server(app, descriptors=64).ready()
    conns = [dial(server.port) for _ in range(150)]
    for s in conns:
        s.sendall(GET)
    time.sleep(0.5)
    ready = select.select(conns, [], [], 0)[0]
    assert 40 < len(ready) < 64, len(ready)
    before = cpu(server.process.pid)
    time.sleep(1)
    spent = cpu(server.process.pid) - before
    assert spent <= 2, f"{spent} ticks of CPU in an idle second"
    for s in ready:
        assert OK.fullmatch(s.recv(4096))
        s.close()
        conns.remove(s)
    for s in conns[:40]:
        s.settimeout(3)
        assert OK.fullmatch(s.recv(4096))
    for s in conns:
        s.close()
    server.end(server.signal())
    print(f"ok  with 64 descriptors {len(ready)} of 150 connections are answered, the rest once those leave")


def cpu(pid):
    fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def run(app):
    try:
        check_descriptors(app)
        check_backlog(app)
        check_drain(app, 1, signal.SIGTERM)
        check_drain(app, 2, signal.SIGINT)
        for workers, depth in [(1, 1), (2, 1), (1, 8), (2, 8)]:
            check_load(app, workers, depth)
        check_pipeline(app)
        check_rebind(app)
        check_forced(app)
    finally:
        for process in Server.started:
            if process.poll() is None:
                process.kill()
                process.wait()
