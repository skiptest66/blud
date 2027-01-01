"""`limits`: slow and vanished clients, bounds, refusal counts, `addr6`, and how a server starts and
ends. Starts the app itself; the checks run at the same time, each against its own server."""
import email.utils
import pathlib
import resource
import socket
import tempfile
import threading
import time

from client import GET, OK, PORT, ask, reply
from stop import Server


def closed(s):
    """Whether the server has closed `s`, without waiting. What it sent before is dropped."""
    s.setblocking(False)
    try:
        while s.recv(65536):
            pass
        return True
    except BlockingIOError:
        return False
    except ConnectionError:
        return True
    finally:
        s.settimeout(5)


def steady(server, chunked):
    """900 KB at 200 KB/s: longer than `idle_secs`, and never quiet."""
    piece = b"x" * 20000
    frame = b"%x\r\n%s\r\n" % (len(piece), piece) if chunked else piece
    length = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: 900000"
    start = time.monotonic()
    with server.dial() as s, s.makefile("rb") as f:
        s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\n%s\r\n\r\n" % length)
        for _ in range(45):
            s.sendall(frame)
            time.sleep(0.1)
        if chunked:
            s.sendall(b"0\r\n\r\n")
        assert OK.fullmatch(reply(f)[1]), "the upload"
    return time.monotonic() - start


def drip(server, head, piece):
    """A body of a few bytes at a time does not keep the connection."""
    start = time.monotonic()
    with server.dial() as s:
        s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\n%s\r\n\r\n" % head)
        while not closed(s):
            assert time.monotonic() - start < 5, "a drip was not closed"
            try:
                s.sendall(piece)
            except ConnectionError:
                break
            time.sleep(0.1)
    return time.monotonic() - start


def check_upload(app, port):
    server = Server(app, port=port, idle=2).ready()
    took = {}
    cases = {
        "plain": lambda: steady(server, False),
        "chunked": lambda: steady(server, True),
        "drip": lambda: drip(server, b"Content-Length: 100000", b"x"),
        "chunk drip": lambda: drip(server, b"Transfer-Encoding: chunked", b"1\r\nx\r\n"),
    }
    together({name: lambda name=name, case=case: took.update({name: case()}) for name, case in cases.items()})
    server.end(server.signal())
    return (f"with an idle timeout of 2 s, uploads of {took['plain']:.1f} s arrive whole, plain and chunked, "
            f"and a drip is closed after {max(took['drip'], took['chunk drip']):.1f} s")


def check_reader(app, port):
    """A reply in memory, read slowly and steadily. It is larger than the socket takes at once, and the
    socket has room for more only when about a third of it is free, seconds apart at this pace."""
    server = Server(app, port=port, idle=1, env={"BENCH_MAX_BODY": "20000000"}).ready()
    body = b"x" * 12_000_000
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        s.settimeout(10)
        s.connect(("127.0.0.1", server.port))
        # A server with nothing to do closes nothing, so another client keeps it turning.
        done = threading.Event()

        def ping():
            with server.dial() as p, p.makefile("rb") as f:
                while not done.wait(0.3):
                    assert ask(p, f, "GET", "/")[2] == b"ok"

        other = threading.Thread(target=ping)
        other.start()
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
        start, got = time.monotonic(), bytearray()
        while len(got) < len(body) or not got.endswith(b"x"):
            data = s.recv(65536)
            if not data:
                done.set()
            assert data, f"cut after {len(got)} bytes and {time.monotonic() - start:.1f} s"
            got += data
            if time.monotonic() - start < 6:
                time.sleep(max(0, len(got) / 400_000 - (time.monotonic() - start)))
        took = time.monotonic() - start
        done.set()
        other.join()
    server.end(server.signal())
    assert len(got) - got.index(b"\r\n\r\n") - 4 == len(body), len(got)
    return (f"with an idle timeout of 1 s, a 12 MB reply from memory read at 400 KB/s for 6 s arrives whole, "
            f"after {took:.1f} s")


def check_abandoned(app, port):
    """Requests whose clients left do not hold up those behind them."""
    server = Server(app, port=port, helpers=1, env={"BENCH_QUEUE_SECS": "1"}).ready()
    for _ in range(16):
        with server.dial() as s:
            s.sendall(b"GET /slow/500 HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(3)
    with server.dial() as s, s.makefile("rb") as f:
        start = time.monotonic()
        assert ask(s, f, "GET", "/pass")[0] == 200
        took = time.monotonic() - start
    assert took < 1.5, f"/pass behind 16 abandoned requests of 0.5 s took {took:.1f} s more"
    server.end(server.signal())
    return f"16 abandoned requests of 0.5 s with `queue_secs` 1: 3 s later /pass is answered in {took * 1000:.0f} ms"


def check_queue(app, port):
    env = {"BENCH_QUEUE_SECS": "1", "BENCH_QUEUE_MAX": "1"}
    server = Server(app, port=port, helpers=1, env=env).ready()
    a, b, c = (server.dial() for _ in range(3))
    with a, b, c, a.makefile("rb") as fa, b.makefile("rb") as fb, c.makefile("rb") as fc:
        a.sendall(b"GET /slow/2500 HTTP/1.1\r\nHost: x\r\n\r\n")
        time.sleep(0.1)
        b.sendall(b"GET /pass HTTP/1.1\r\nHost: x\r\n\r\n")
        time.sleep(0.1)
        start = time.monotonic()
        c.sendall(b"GET /pass HTTP/1.1\r\nHost: x\r\n\r\n")
        status, text = reply(fc)
        assert status == 503 and time.monotonic() - start < 0.5, ("a full queue", status)
        status, text = reply(fb)
        assert status == 503 and b"Connection: close" not in text, ("a late request", text)
        assert OK.fullmatch(reply(fa)[1])
        assert ask(b, fb, "GET", "/pass")[0] == 200
    server.end(server.signal())
    return "`queue_max` 1 refuses the second waiting request at once; after `queue_secs` 1 one is answered 503 " \
           "without the handler and its connection goes on"


def post(server, length, send):
    s = server.dial()
    s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n%s" % (length, b"x" * send))
    return s


def whole(server, length):
    with post(server, length, length) as s, s.makefile("rb") as f:
        return reply(f)[0]


def check_buffered(app, port):
    server = Server(app, port=port, env={"BENCH_MAX_BUFFERED": "300000"}).ready()
    with post(server, 250_000, 200_000) as a, a.makefile("rb") as fa:
        time.sleep(0.2)
        with post(server, 250_000, 150_000) as b, b.makefile("rb") as fb:
            status, text = reply(fb)
            assert status == 503 and b"Connection: close" in text, text
        a.sendall(b"x" * 50_000)
        assert reply(fa)[0] == 200, "the request within the bound"
    # What is done with, answered or left, counts no more.
    for _ in range(3):
        post(server, 250_000, 200_000).close()
        time.sleep(0.05)
        with post(server, 250_000, 200_000) as s, s.makefile("rb") as f:
            time.sleep(0.05)
            s.sendall(b"x" * 50_000)
            assert reply(f)[0] == 200, "after others left"
    server.end(server.signal())
    return "`max_buffered` 300000: a second body of 150 KB beside one of 200 KB is answered 503, the first 200, " \
           "and what is done with is free again"


def refused(app, port, workers):
    second = Server(app, workers, port=port)
    assert second.process.wait(10) == 1, "a second server on the port runs"
    text = second.process.stderr.read()
    assert b"Address already in use" in text, text


def up(server):
    """Waits until `server` itself answers. The listeners of a killed one take connections and reset
    them for some hundred milliseconds."""
    start = time.monotonic()
    while True:
        assert server.process.poll() is None, server.process.stderr.read()
        try:
            with server.dial() as s, s.makefile("rb") as f:
                assert ask(s, f, "GET", "/")[2] == b"ok"
            return time.monotonic() - start
        except (AssertionError, OSError):
            assert time.monotonic() - start < 3, "a restarted server does not answer"
            time.sleep(0.02)


def check_port(app, port):
    worst = 0
    for workers in (1, 2):
        server = Server(app, workers, port=port).ready()
        refused(app, port, workers)
        # Killed with a connection open, then restarted at once, as a supervisor does.
        for _ in range(3):
            with server.dial() as s, s.makefile("rb") as f:
                assert ask(s, f, "GET", "/")[2] == b"ok"
                server.process.kill()
                server.process.wait()
                server = Server(app, workers, port=port)
                worst = max(worst, up(server))
        server.end(server.signal())
    return ("a second server on a taken port exits 1, with 1 and 2 workers; restarted right after `kill -9`, "
            f"the new one answers after {worst:.2f} s")


def check_lost(app, port):
    took = []
    cases = [("worker", 2, 0, {}, b"worker"), ("helpers", 1, 2, {}, b"helper")]
    # A thread function that returns `Ok` too early, also the only worker.
    cases += [(what, workers, helpers, {"BENCH_END_OK": "1"}, b"a worker, or every helper, ended early")
              for what, workers, helpers in (("worker", 2, 0), ("only", 1, 0), ("helpers", 1, 2))]
    for what, workers, helpers, env, said in cases:
        start = time.monotonic()
        server = Server(app, workers, helpers, port=port, env={"BENCH_END": what, **env})
        assert server.process.wait(10) == 1, (what, env)
        took.append(time.monotonic() - start)
        text = server.process.stderr.read()
        assert b"app: %s: " % said in text, (what, env, text)
    return ("a worker that gives up, and helpers that all do, end the server with status 1 after "
            f"{max(took):.1f} s, whether they return an error or `Ok`")


def warning(app, port, descriptors):
    server = Server(app, port=port, descriptors=descriptors).ready()
    server.end(server.signal())
    return b"ulimit -n" in server.process.stderr.read()


def check_descriptors_warning(app, port):
    assert warning(app, port, 1024), "no warning with 1024 descriptors"
    quiet = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    if quiet == resource.RLIM_INFINITY or quiet >= 17000:
        assert not warning(app, port, 17000), "a warning with 17000 descriptors"
    return "with 1024 descriptors `serve` says that `max_conns` needs more"


def check_date(app, port):
    server = Server(app, port=port).ready()
    with server.dial() as s, s.makefile("rb") as f:
        worst = 0
        for pause in (0, 1.7, 2.4):
            time.sleep(pause)
            head = ask(s, f, "GET", "/")[1]
            date = head.split(b"Date: ")[1].split(b"\r\n")[0].decode()
            worst = max(worst, time.time() - email.utils.parsedate_to_datetime(date).timestamp())
        assert -0.1 < worst < 2.1, worst
    server.end(server.signal())
    return "`Date` is at most a second late after silence"


def once(server, request):
    """The status of the one reply to `request` on a connection of its own."""
    with server.dial() as s, s.makefile("rb") as f:
        s.sendall(request)
        return reply(f)[0]


def counts(server):
    with server.dial() as s, s.makefile("rb") as f:
        return [int(n) for n in ask(s, f, "GET", "/stats")[2].split()]


def check_stats(app, port):
    """The order of `/stats`: 400 404 405 413 416 431 501 503 505."""
    head = b"%s %s HTTP/1.1\r\nHost: x\r\n%s\r\n"
    wanted = [(400, b"GET / HTTP/1.1\r\n\r\n"), (404, head % (b"GET", b"/file/none", b"")),
              (404, head % (b"GET", b"/file-later/none", b"")), (405, head % (b"DELETE", b"/", b"")),
              (413, head % (b"POST", b"/", b"Content-Length: 2000000\r\n")),
              (416, head % (b"GET", b"/file/a", b"Range: bytes=9-\r\n")),
              (431, head % (b"GET", b"/", b"X: %s\r\n" % (b"y" * 17000))),
              (501, head % (b"BREW", b"/", b"")), (505, b"GET / HTTP/2.0\r\nHost: x\r\n\r\n")]
    with tempfile.TemporaryDirectory() as directory:
        pathlib.Path(directory, "a").write_bytes(b"12345")
        server = Server(app, 2, helpers=1, port=port, env={"BENCH_QUEUE_SECS": "1"}, directory=(directory,)).ready()
        assert counts(server) == [0] * 9, counts(server)
        # Each on a connection of its own, so both workers refuse some of them.
        for _ in range(4):
            for status, request in wanted:
                assert once(server, request) == status, request[:60]
        with server.dial() as a, server.dial() as b, a.makefile("rb") as fa, b.makefile("rb") as fb:
            a.sendall(head % (b"GET", b"/slow/2500", b""))
            time.sleep(0.1)
            b.sendall(head % (b"GET", b"/pass", b""))
            assert reply(fb)[0] == 503 and reply(fa)[0] == 200
        # 404 of `/file-later` is counted by the helper. `/users/x/y` is no pattern and never was refused.
        seen = [counts(server) for _ in range(8)]
        assert all(got == [4, 8, 4, 4, 4, 4, 4, 1, 4] for got in seen), seen
        server.end(server.signal())
    return "`/stats` counts what each of 9 statuses refused, in 2 workers and a helper, the same on any connection"


def has_ipv6():
    try:
        with socket.socket(socket.AF_INET6) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


def answers(host, port):
    try:
        with socket.create_connection((host, port), 5) as s, s.makefile("rb") as f:
            return ask(s, f, "GET", "/")[2] == b"ok"
    except ConnectionRefusedError:
        return False


def check_ipv6(app, port):
    if not has_ipv6():
        return "SKIPPED, this machine has no IPv6: `addr6` was not checked"
    v6 = {"BENCH_ADDR6": "::"}
    server = Server(app, port=port, env=v6).ready()
    assert answers("127.0.0.1", port) and answers("::1", port), "`::`"
    refused(app, port, 1)
    server.end(server.signal())
    server = Server(app, port=port).ready()
    second = Server(app, port=port, env=v6)
    assert second.process.wait(10) == 1, "`::` beside an IPv4 server on the port runs"
    server.end(server.signal())
    server = Server(app, port=port, env={"BENCH_ADDR6": "::1"})
    up_until = time.monotonic() + 5
    while not answers("::1", port):
        assert time.monotonic() < up_until, "`::1`"
        time.sleep(0.02)
    assert not answers("127.0.0.1", port), "`::1` also takes IPv4"
    server.end(server.signal())
    return "`addr6` `::` answers on 127.0.0.1 and ::1 and holds the port for both, `::1` on ::1 only"


def together(cases):
    """Runs the callables at the same time and raises the first failure."""
    failed = []

    def run(name, case):
        try:
            case()
        except BaseException as error:
            failed.append((name, error))

    threads = [threading.Thread(target=run, args=item) for item in cases.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if failed:
        print("failed:", ", ".join(name for name, _ in failed))
        raise failed[0][1]


def run(app):
    checks = [check_upload, check_reader, check_abandoned, check_queue, check_buffered, check_port, check_lost,
              check_descriptors_warning, check_date, check_stats, check_ipv6]
    said = {}
    try:
        together({check.__name__: lambda i=i, check=check: said.update({i: check(app, PORT + 1 + i)})
                  for i, check in enumerate(checks)})
    finally:
        for i in sorted(said):
            print("ok ", said[i])
        for process in Server.started:
            if process.poll() is None:
                process.kill()
                process.wait()
