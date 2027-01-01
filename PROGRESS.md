# Blud progress

Toolchain pin: Blood **v0.0.30** (source read at tag `v0.0.30`, commit `c28f090`). The user approved
the install. It was installed from the official installer on a cloud machine (Ubuntu 24.04, Clang 18.1.3), where a new
`blood new` project checks, tests and runs. A new machine needs the steps in README.md.

Phase 1 is written: `blood check` passes, `blood lint` has no findings and the release binaries build.

## State

| Phase | State |
|---|---|
| 0 Toolchain and target number | done |
| 1 One worker that serves HTTP | coded and reviewed, findings fixed. Acceptance 1 to 4 pass. Item 5, the benchmark, ran before the fixes |
| 2 Routes, handlers that do I/O, lasting connections | in progress |
| 3 JSON and large replies | specified |
| 4 to 7 | outlined in PLAN.md |

## Done

- Design, plan and team rules.
- `bench/load.c` (client), `bench/run.sh` (interleaved driver) and `bench/probe.c` (C reference for socket patterns).
  All three build with `cc -O2` and run on this machine.
- `bench/rival`, which answers `GET /` with the same bytes as Blud.
- Phase 1: `src/`, `examples/hello`, `bench/app`, `bench/accept.py`, `workspace.blood`.

## Next

1. Coder: phase 2, in the step order of PLAN.md. Then review, fixes and the benchmark against the phase 1 binary.
2. Phase 3.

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
| 12 | Holds for `GET /` with one worker, weakly at 256 connections. See "Measured numbers" |

## Phase 1 acceptance

Run by the coder on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44. This is not the machine of the C probe
numbers below, so the two cannot be compared. `curl` and item 4 ran before the review fixes, `bench/accept.py` after.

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
ok  Transfer-Encoding;: 400 and close
ok  Transfer-Encoding\xa0: 400 and close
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

Item 5: see "Measured numbers".

Also tried once by hand with throwaway scripts outside the repository, all without a crash: 200,000 pipelined
requests read slowly; 2,000 replies of 100 KB pipelined, in order (this reaches the 256 KiB reply limit); resets
during a send; 3,000 mutated requests; 2,000 connections at once; a 1 MiB body; `ulimit -n 24` (accepting pauses
without spinning and resumes after closes); every `Req` and `Res` method; `GET /` compared with the rival for
`GET`, `HEAD` and HTTP/1.0 (same bytes).

Review fixes, also with throwaway scripts:

- Accepting after `EMFILE`: `ulimit -n 14; app PORT 3`, 60 connections opened and closed, then 40 requests one after
  another. Before the fix 27 or 28 were served in two of three runs. After it 40 of 40 in three runs each at
  `ulimit -n` 14, 13 and 12, and a starved worker used 0 CPU ticks in 3 s.
- The `shutdown` fallback of `start_close`, in a copy that fails the first cancel of every connection: 850
  connections, no descriptor left open. In a copy where the retried cancel fails too, the connections stay open:
  this needs a ring that is still full after it was just submitted.
- `status(101)` is answered 500. A framing name followed by `;`, `.`, `@` or byte `0xA0` is answered 400, a longer
  name is ignored.

Not run: the "io_uring is unavailable" exit and a failing `Thread.spawn`.

## Measured numbers

### Phase 1 against `pkg/http`, commit dda2bfb

Blood 0.0.30, `blood build` release defaults for both servers, no extra flags. `blud-again` is the same binary under a
second name: the distance between the two rows is noise. Every reply is 103 bytes.

```text
$ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "floor=/tmp/blud/probe poll %P" \
    "blud=/tmp/blud/app_p1 %P 1" "blud-again=/tmp/blud/app_p1 %P 1" "rival=/tmp/blud/rival %P"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s
load       name          n  cpu ns/request           requests/s                       p99 us
3 16 1     floor        14  5812 [5114-6798]         172010 [149173-195500]           151
3 16 1     blud         14  5622 [5395-7239]         178294 [138125-182897]           154
3 16 1     blud-again   14  5720 [5344-5997]         174020 [166722-187090]           152
3 16 1     rival        14  6886 [6445-8289]         144212 [120619-155132]           172
3 256 1    floor        14  4282 [2908-6492]         233728 [151988-343775]           1798
3 256 1    blud         14  5206 [3080-6468]         192710 [152468-329261]           1898
3 256 1    blud-again   14  5136 [2869-11056]        190470 [89142-343508]            1868
3 256 1    rival        14  5822 [5614-6536]         170793 [150781-176465]           2076
3 64 1     floor        14  3446 [3062-8666]         290128 [115379-326531]           328
3 64 1     blud         14  3610 [3154-6219]         273195 [160776-312459]           418
3 64 1     blud-again   14  3418 [3226-4081]         291546 [241509-309889]           297
3 64 1     rival        14  6574 [6215-6988]         151374 [141024-158565]           690
3 64 16    floor        14  255 [231-332]            3914066 [3056490-4332556]        399
3 64 16    blud         14  270 [235-352]            3698398 [2843532-4196099]        451
3 64 16    blud-again   14  273 [243-374]            3635604 [2638390-4108054]        396
3 64 16    rival        14  536 [470-574]            1846812 [1757646-2095124]        882
```

- Median CPU per request, Blud against the rival: about half at 64 connections, with and without pipelining, and 17%
  less at 16 connections.
- At 256 connections the median is 11% lower, but the ranges overlap widely. Treat that one as weak.
- Blud is within about 6% of the C floor except at 256 connections. There is little user-space time left to win with
  this reply, so the socket pattern is now most of the cost.

### C probe, earlier machine

A reference for what the kernel costs. Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44,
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
- A worker that stopped accepting queues a one second `TIMEOUT` before each wait, although ARCHITECTURE.md has no
  ring timer: without connections nothing else would wake it (`run` in `worker.blood`).
- A framing header name followed by anything but `:`, a letter, a digit, `-`, `_` or the line end gets 400
  (`note_header` in `head.blood`).
- `status` and `send` answer 500 for a 1xx code (`res.blood`).

## Known limits

- With more than one worker the listeners use `SO_REUSEPORT`, so a second server on the same port starts and
  shares the connections instead of failing.
- A worker that cannot open its ring says nothing while the others live: `serve` reports it when all have ended.
- A refused request is closed at once. With request bytes still unread the kernel sends a reset, and the client can
  lose the error reply, also on loopback: a Python client that was sending 2 MB got `ConnectionResetError` in five of
  five tries, for the 431 and for the 413.
- Each `recv` scans an unfinished request again from its first byte, as far as its head goes (at most 16 KiB).
  Measured by the reviewer: 6.2 us per 1-byte packet with a small head, 30.9 us with a 16 KB head of 4-byte lines.
- `Expect: 100-continue` is not answered: a client that waits for it sends the body after its own timeout.
- No idle timeout until phase 2.

## Open questions

- A handler that blocks stalls its whole worker until phase 5. Does `pg` work inside a worker?
- The items marked UNVERIFIED in ARCHITECTURE.md section 12.
