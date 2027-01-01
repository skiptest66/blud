"""`bursts`: many connects at once, at the limit of descriptors, at `max_conns` and around SIGTERM.
Starts the app itself, once per case."""
import os
import select
import signal
import threading
import time

from client import GET, OK, dial
from stop import Server, until_closed


def check_descriptors(app):
    """Without a free descriptor the rest waits in the backlog, and costs nothing."""
    server = Server(app, descriptors=64).ready()
    # Once `ready`'s own connection is gone.
    time.sleep(0.1)
    at_start = descriptors(server)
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
    # Those still waiting are taken as descriptors come free and find their client gone: nothing stays open.
    time.sleep(0.3)
    assert descriptors(server) == at_start, (at_start, descriptors(server))
    for _ in range(3):
        burst = [dial(server.port) for _ in range(40)]
        start = time.monotonic()
        for s in burst:
            s.sendall(GET)
        for s in burst:
            assert OK.fullmatch(s.recv(4096))
            s.close()
        took = time.monotonic() - start
        assert took < 0.5, f"40 connections at once after none was left: {took:.2f} s"
        time.sleep(0.1)
    server.end(server.signal())
    print(f"ok  with 64 descriptors {len(ready)} of 150 connections are answered, the rest once those leave, "
          f"then bursts of 40, and no descriptor stays open")


def descriptors(server):
    return len(os.listdir(f"/proc/{server.process.pid}/fd"))


def cpu(pid):
    fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def check_max_conns(app):
    """Bursts past `max_conns`: as many are served as it allows, the others are closed."""
    server = Server(app, env={"BENCH_MAX_CONNS": "20"}).ready()
    for burst in range(3):
        # Until the connections of before are closed.
        time.sleep(0.2)
        conns = [server.dial() for _ in range(100)]
        served = 0
        for s in conns:
            try:
                s.sendall(GET)
            except ConnectionError:
                pass
        for s in conns:
            try:
                got = s.recv(4096)
            except ConnectionError:
                got = b""
            if got:
                assert OK.fullmatch(got), got
                served += 1
        assert served == 20, (burst, served)
        for s in conns:
            s.close()
    server.end(server.signal())
    print("ok  `max_conns` 20: of 100 connections at once 20 are served and the rest closed, 3 times")


def check_waiting(app, workers, descriptors=None):
    """Connections that wait to be accepted when the signal arrives are answered. The server is held still
    while they connect, so that its accepts and the signal meet."""
    server = Server(app, workers, descriptors=descriptors).ready()
    for _ in range(2):
        server.process.send_signal(signal.SIGSTOP)
        conns = [dial(server.port) for _ in range(300)]
        for s in conns:
            s.sendall(GET)
        since = server.signal()
        server.process.send_signal(signal.SIGCONT)
        for i, s in enumerate(conns):
            got = until_closed(s)
            assert got.startswith(b"HTTP/1.1 200") and got.endswith(b"ok"), (i, got)
            s.close()
        server.end(since)
        server = Server(app, workers, port=server.port, descriptors=descriptors).ready()
    server.end(server.signal())
    print(f"ok  300 connections that wait to be accepted at SIGTERM are all answered, twice, {workers} workers"
          + (f", {descriptors} descriptors" if descriptors else ""))


def connects(port, ends):
    """Connects, asks and leaves until nobody listens. A reply is whole or not there at all."""
    answered = 0
    while True:
        got = b""
        try:
            with dial(port) as s:
                s.sendall(GET)
                while not got.endswith(b"ok"):
                    data = s.recv(4096)
                    if not data:
                        break
                    got += data
        except ConnectionRefusedError:
            ends.append((answered, b""))
            return
        except ConnectionError:
            pass  # it waited to be accepted when the listener closed
        except OSError as error:
            ends.append((answered, repr(error).encode()))
            return
        if got and not got.endswith(b"ok"):
            ends.append((answered, got))
            return
        answered += bool(got)


def check_flood(app, workers):
    server = Server(app, workers).ready()
    ends = []
    clients = [threading.Thread(target=connects, args=(server.port, ends)) for _ in range(8)]
    for t in clients:
        t.start()
    time.sleep(0.3)
    took = server.end(server.signal())
    for t in clients:
        t.join()
    assert took < 3, f"exit {took:.1f} s after SIGTERM while clients connect"
    assert len(ends) == 8 and all(bad == b"" for _, bad in ends), ends
    print(f"ok  SIGTERM while 8 clients connect without pause, {workers} workers: {sum(n for n, _ in ends)} "
          f"whole replies, no half one, exit 0 after {took:.2f} s")


def run(app):
    try:
        check_descriptors(app)
        check_max_conns(app)
        check_waiting(app, 1, descriptors=64)
        for workers in (1, 2):
            check_waiting(app, workers)
            check_flood(app, workers)
    finally:
        for process in Server.started:
            if process.poll() is None:
                process.kill()
                process.wait()
