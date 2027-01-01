# Blud progress

Toolchain pin: Blood **v0.0.30** (source read at tag `v0.0.30`, commit `c28f090`). The user approved
the install. It was installed from the official installer on a cloud machine (Ubuntu 24.04, Clang 18.1.3), where a new
`blood new` project checks, tests and runs. A new machine needs the steps in README.md.

Phase 1 is written: `blood check` passes, `blood lint` has no findings and the release binaries build.

## State

| Phase | State |
|---|---|
| 0 Toolchain and target number | toolchain works, `bench/rival` is written and builds. The real measurement is still to come |
| 1 One worker that serves HTTP | coded, acceptance 1 to 4 pass. Not reviewed. Item 5, the benchmark, is still to run |
| 2 Routes, workers, lasting connections | specified |
| 3 to 7 | outlined in PLAN.md |

## Done

- Design, plan and team rules.
- `bench/load.c` (client), `bench/run.sh` (interleaved driver) and `bench/probe.c` (C reference for socket patterns).
  All three build with `cc -O2` and run on this machine.
- `bench/rival`, which answers `GET /` with the same bytes as Blud.
- Phase 1: `src/`, `examples/hello`, `bench/app`, `bench/accept.py`, `workspace.blood`.

## Next

1. Reviewer: phase 1.
2. Coordinator, on a quiet machine, the benchmark plan of PLAN.md: `floor`, `blud` and `rival` at the four loads.
   It closes phase 0 and item 5 of phase 1.
3. Owner: detail phase 2 from those numbers.

## UNVERIFIED items of ARCHITECTURE.md section 12

Blood 0.0.30. Items 2 to 6 and 9 were tried in throwaway programs first, and the library now relies on them.

| # | Result |
|---|---|
| 2 | Holds. `worker_main<A>(move a)` inside a `Thread.spawn` entry checks and runs |
| 3 | Holds. The listener (`std.os.Fd`) and `Options` move into the thread |
| 4 | Holds. `App.start<A>(id)` |
| 5 | Holds. `Req` borrows `rx` while `res` is written and `app` is mutated in one call |
| 6 | Holds, with a catch: `Vec<Conn>` takes `push` and `std.mem.replace`, but it is linear and must end in `drain_with`. `if x is .Some(f)` borrows, `match move x` consumes |
| 9 | Holds. `.` is a workspace member beside nested members |
| 10 | Holds (`strace`): `io_uring_enter` with `GETEVENTS` and no `EXT_ARG`, no `fcntl` after an empty `recv` |
| 11 | Holds: `/allocs` rose by 0 over 100,000 requests on 8 warm connections |
| 1, 7, 8 | Not checked (they need the assembly) |
| 12 | Not measured |

## Phase 1 acceptance

Run by the coder on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44. This is not the machine of the C probe
numbers below, so the two cannot be compared. Uncommitted tree.

Build: `blood build bench_app.main --release -o /tmp/blud/app`. Server: `/tmp/blud/app 8936 1`.

Items 1, 2 and 3:

```text
$ curl -sS -i http://127.0.0.1:8936/
HTTP/1.1 200 OK
Date: Fri, 01 Jan 2027 07:30:23 GMT
Content-Type: text/plain
Content-Length: 2

ok
$ curl -sS -I http://127.0.0.1:8936/
HTTP/1.1 200 OK
Date: Fri, 01 Jan 2027 07:30:23 GMT
Content-Type: text/plain
Content-Length: 2

$ python3 -I bench/accept.py 8936
ok  one request
ok  two pipelined requests in one write
ok  one request, a byte at a time
ok  POST of 100 KB in 1 KB writes, then a GET
ok  bare LF: 400 and close
ok  two Content-Length: 400 and close
ok  Content-Length : 5: 400 and close
ok  20 KB header: 431 and close
ok  still answers /
ok  /allocs rose by 0 over 100000 requests
```

Item 4, `strace -f -c -p PID`. First 10,000 requests sent one at a time on one connection, then
`load PORT PID 3 64 1 2` (`bench/load.c`, about 41,000 requests under `strace`):

```text
one connection:   io_uring_enter 10009   recvfrom 10028 (27 errors)
64 connections:   io_uring_enter   681   recvfrom 41049 (63 errors)
```

So 1.0 and 1.0 per request on one connection, and under load 1.0 `recvfrom` and 0.02 `io_uring_enter`.

Item 5 was only checked to complete. Two rounds are not a result, so no number is recorded:
`bench/run.sh 2 0.7 "3 64 1;3 64 16" "blud=/tmp/blud/app %P 1"` exits 0 with a row for both loads.

Also tried once by hand with throwaway scripts outside the repository, all without a crash: 200,000 pipelined
requests read slowly; 2,000 replies of 100 KB pipelined, in order (this reaches the 256 KiB reply limit); resets
during a send; 3,000 mutated requests; 2,000 connections at once; a 1 MiB body; `ulimit -n 24` (accepting pauses
without spinning and resumes after closes); every `Req` and `Res` method; `GET /` compared with the rival for
`GET`, `HEAD` and HTTP/1.0 (same bytes).

Not run: the "io_uring is unavailable" exit and a failing `Thread.spawn`.

## Measured numbers

Blud: none. `pkg/http`: none.

C probe only, as a reference for what the kernel costs. Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44,
loopback, server on CPU 0, client on CPUs 1-3, `cc -O2`, before the first commit, 12 interleaved rounds of 0.7 s:
pattern `reread` takes 5880 ns CPU per request [5283-14564] at 64 connections and 442 ns [397-654] with 16 pipelined.
Full table and command: ARCHITECTURE.md section 1.

Spread between rounds is up to 2-3x on this shared machine. Treat any single run as noise.

## Deviations from the plan

- `Kind.Text` is `text/plain` without a charset, because that is what `pkg/http` 0.0.30 sends (`res.blood`;
  PLAN.md is corrected).
- `Connection: close` is written before `Content-Length`, not after, to keep the header order of `pkg/http`
  (`res.blood`).
- A head over 16 KiB gets 431 also when it is complete, not only while it is still arriving: a 20 KB head that
  comes in two reads would otherwise be accepted (`answer_all` in `worker.blood`).
- The helpers that cross files are `priv` functions (`res_new`, `res_tick`, `res_begin`, `res_finish`,
  `res_reject`), not `Res` methods: a `priv` method is visible only in its own file and a bare one is public.
- `Transfer-Encoding` is refused at the end of the head, so that a `Content-Length` after it still gives 400
  (`head.blood`).
- A `POLL` completion with an error closes the connection. A poll that ended while a `SEND` was in flight is armed
  again when the send completes (`worker.blood`).
- If a thread cannot be spawned, `serve` starts no more, waits for the started ones and then fails, so the error
  shows only when they end (`app.blood`).
- `bench/accept.py` also checks item 3.

## Known limits

- With more than one worker the listeners use `SO_REUSEPORT`, so a second server on the same port starts and
  shares the connections instead of failing.
- A refused request is closed at once. With request bytes still unread the kernel sends a reset, which can cost a
  remote client the error reply (not observed on loopback).
- `Expect: 100-continue` is not answered: a client that waits for it sends the body after its own timeout.
- No idle timeout until phase 2.

## Open questions

- How large is the user-space share of `pkg/http`? It decides whether phase 3 or phase 4 comes first (phase 0).
- Handlers cannot do I/O, because Blood trait methods cannot declare `needs`. Phase 7 plans a second entry point.
  Should it come earlier?
- The items marked UNVERIFIED in ARCHITECTURE.md section 12.
