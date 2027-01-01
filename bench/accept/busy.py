"""`busy`: what a server answers beside 1000 connections that ask without pause, which `bench/load.c`
keeps up. Starts both itself.

On one CPU the load cannot outrun the server, and a turn that does not end for that does not show."""
import email.utils
import resource
import subprocess
import time

from client import ask, field
from stop import Server


def timed(s, f, target):
    """The seconds one request took, and the head of its reply."""
    start = time.monotonic()
    status, head, _ = ask(s, f, "GET", target)
    assert status == 200, status
    return time.monotonic() - start, head


def new_connection(server):
    start = time.monotonic()
    with server.dial() as s, s.makefile("rb") as f:
        head = timed(s, f, "/")[1]
    return time.monotonic() - start, head


def probe(server, s, f):
    """`/pass`, which a helper answers, on a connection that is there, then `/` on a new one."""
    waited = timed(s, f, "/pass")[0]
    connected, head = new_connection(server)
    date = email.utils.parsedate_to_datetime(field(head, b"Date").decode())
    return waited, connected, time.time() - date.timestamp()


def run(app, load):
    # The server and the load hold 1000 descriptors each, and inherit this.
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, min(hard, 4096)), hard))
    server = Server(app, helpers=1).ready()
    clients = None
    try:
        with server.dial() as s, s.makefile("rb") as f:
            timed(s, f, "/pass")
            command = [load, str(server.port), str(server.process.pid), "2", "1000", "1", "60"]
            clients = subprocess.Popen(command, stdout=subprocess.DEVNULL)
            # The 1000 are taken a few at a time, and until then a new connection queues behind them.
            time.sleep(1.5)
            seen = []
            until = time.monotonic() + 1.5
            while time.monotonic() < until:
                try:
                    seen.append(probe(server, s, f))
                except TimeoutError:
                    raise AssertionError("no reply for 5 s beside 1000 busy connections") from None
                waited, connected, late = seen[-1]
                assert waited < 0.3, f"/pass took {waited * 1000:.0f} ms beside 1000 busy connections"
                assert connected < 0.3, f"a new connection took {connected * 1000:.0f} ms beside 1000 busy ones"
                # `Date` has whole seconds and is set once a second.
                assert late < 2.1, f"`Date` is {late:.1f} s old beside 1000 busy connections"
                time.sleep(0.05)
            assert clients.poll() is None, "the load ended"
        print(f"ok  beside 1000 connections that ask without pause, {len(seen)} times: /pass within "
              f"{max(a for a, _, _ in seen) * 1000:.0f} ms, a new connection within "
              f"{max(b for _, b, _ in seen) * 1000:.0f} ms, `Date` at most a second late")
    finally:
        for process in [clients, server.process]:
            if process and process.poll() is None:
                process.kill()
                process.wait()
