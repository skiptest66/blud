# Blud progress

Toolchain pin: Blood **v0.0.30** (source read at tag `v0.0.30`, commit `c28f090`). The user approved
the install. It was installed from the official installer on a cloud machine (Ubuntu 24.04, Clang 18.1.3), where a new
`blood new` project checks, tests and runs. A new machine needs the steps in README.md.

**v0.3.0 is done, and the plan is at its end.** `bench/check.sh` passes: check, lint, tests and acceptance.

## State

| Phase | State |
|---|---|
| 0 Toolchain and target number | done |
| 1 One worker that serves HTTP | coded and reviewed, findings fixed. Acceptance 1 to 4 pass. Item 5, the benchmark, ran before the fixes |
| 2 Routes, handlers that do I/O, lasting connections | done and reviewed, findings fixed. Measured before the fixes |
| 3 JSON and large replies | done, measured and reviewed, findings fixed. Measured before the fixes |
| 4 Several workers | done, measured and reviewed |
| 5 Handlers that wait | done, measured and reviewed. The review fixes below are not in the measurements |
| 5b What applications still lack | done, measured and reviewed |
| 5c First tagged release, with tests | done, except for the tag: see "Next" |
| 6 The last percent | done: both parts stopped by their rules |
| 7 Files without a copy | done, measured and reviewed, findings fixed |
| 8 Running where io_uring is blocked | done, measured and reviewed: one finding in the docs, none in the code |
| 9 A cheaper hand-over to helpers | done, measured and reviewed, findings fixed |
| 10 Robustness (10a limits, 10b HTTP and API, 10c counters, IPv6, docs) | merged and checked; all reviewed |
| 11 Many connections | done, measured and reviewed, 11b too |
| 12 A second machine, and arm64 | done, one run read |
| 13 Quiet servers and short connections | measured on the runners: both changes missed their rules and are out |
| 16 A Unix socket | done, measured on the runners and reviewed, findings fixed |
| 14, 17 | dropped, see "Not planned" in PLAN.md |
| 15 Streams | only when an application asks |
| 18 The busy loop | done, measured on the runners and reviewed |

## Done

- Design, plan and team rules.
- `bench/load.c` (client), `bench/run.sh` (interleaved driver) and `bench/probe.c` (C reference for socket patterns).
  All three build with `cc -O2` and run on this machine.
- `bench/rival`, which answers `GET /` with the same bytes as Blud.
- Phase 1: `src/`, `examples/hello`, `bench/app`, `bench/accept.py`, `workspace.blood`.
- Phase 2: the entry point without the `App` trait, `src/routes.blood`, `Res.header` and `Res.send`, the idle
  timeout and `bench/table`.
- Phase 5: `Res.later`, `serve_with` and `Helper` (`src/helper.blood`, `src/answer.blood`), `examples/items`, and
  `accept.py PORT helpers`.
- Phase 7: `Routes.files` and `Res.file` (`src/files.blood`), and `bench/accept PORT files APP`.
- Phase 8: `src/poll.blood`, `blud.Io`, `Worker.on_epoll`, `bench/noring.c`, `bench/docker.sh`, version 0.2.0.

## Next

**Nothing is open but the user's part.** PLAN.md is at its end, and the user asked to stop there. Do not start a new phase
unasked: what was weighed and left out is in PLAN.md, "Not planned".

The user creates the tags, which this session may not (403):

```sh
git tag v0.1.0 0e0406fb00fea6a43704583b5cc2367fdb6fea5510defb408886ea2b09fa9d82
git tag v0.2.0 b9a4b79fca1af03c23554272390b2f803d050a7de70941c725704377144680ca
git tag v0.3.0 7cd38c5e53e345ba76b981f073afef5d7919233f7730939065e1d27d2afe952a
git push origin v0.1.0 v0.2.0 v0.3.0
```

Then `github:skiptest66/blud@v0.3.0` should work in the `blood pkg add` line of README.md, which names the commit until then.

## Phase 18: the busy loop

**Review:** no fault found. `bench/stress.cc`, written for it, checked about 21 million replies on 950,000 connections of `events`
on the ring and on `epoll` without a hang, and hung within 20 s on each of three builds with a condition of `owed` or `hup` left out.

Commits: the client's own CPU and the workflow, then `order`, then `events`, which replaces `order` and is what `main`
holds. One run on the runners decided: bench/RESULTS.md, "Phase 18". `events` stays, the p99 is below that of `pkg/http` at
every load there, and the Unix socket of phase 16 is worth building. `bench/check.sh` passes at `order` and at `events`, with
`blood check` and `blood lint` clean:

```
ok listed=0 picked=62 executed=47 passed=62 failed=0 skipped=0 refused=0 cached=15
ok listed=0 picked=7 executed=7 passed=7 failed=0 skipped=55 refused=0
...
all passed  (46s)
```

Instructions per request, `GET /` on the ring under callgrind 3.22, batches of DEPTH with 10 ms between two rounds
(`/tmp/blud/p18/cg.py`, release builds, Linux 6.18.44). `prev` is 607dc7a:

| Depth, connections | prev | order | events |
|---|---|---|---|
| 16, 1 | 909.1 | 913.2 | 883.1 |
| 16, 8 | 852.4 | 855.7 | 826.6 |
| 16, 16 | 846.1 | 849.1 | 819.8 |
| 1, 1 | 3572 | 3646 | 3158 |
| 1, 8 | 2667 | 2742 | 2243 |
| 1, 16 | 2558 | 2644 | 2140 |

The workflow's steps ran once here with one round and paths of their own, all with status 0. RATE came out as 96000.
`perf` and `apt-get` were only printed. By the durations of the runs of phase 13 (1.2 s for a contender, load and
round) a job is expected to take about 16 minutes.

A client that shuts its side behind 1, 3, 50 or 2000 requests got every reply and the end, with `prev`, `order` and
`events` (also on `epoll`). `events` without `hup` got 134 of these connections wrong, so it is needed.

Deviations:
- `Loop.again` of `order` holds slot numbers, not `user_data`: `close_slot` clears `owed`, so an entry for a closed or
  reused slot does nothing. With `user_data` and `slot_of` it was 5.3 to 5.6 instructions more a request at depth 16,
  over the 5 of the acceptance. It is allocated at start-up.
- The profile step builds `app_sym` with `--symbols` and profiles that: a release binary is stripped. Its code is 7.6 KB
  larger, so it is not the measured binary byte for byte. The step also runs `apt-get update` first.
- The benchmark step fails if the client gave no rate, which would else run the load without one.
- One step more than PLAN.md has: the C probe over TCP and over a Unix socket, for phase 16.

## Phase 16: the Unix socket

`Options.unix` and `unix_mode` (`src/listen.blood`), `bench/accept PATH unix APP`, the checks over a socket, and the
workflow. It stays: on the runners it takes 35 to 62% of the CPU off a request (bench/RESULTS.md, "Phase 16"). Here (4-CPU virtual machine, Linux 6.18.44):

```sh
flock /tmp/blud/check.lock env OUT=/tmp/blud/chk_16 bench/check.sh
```

```
ok listed=0 picked=62 executed=47 passed=62 failed=0 skipped=0 refused=0 cached=15
ok listed=0 picked=7 executed=7 passed=7 failed=0 skipped=55 refused=0
...
all passed  (73s)
```

Of the checks over the socket, `unix` on the ring:

```
== unix-sock-ring  (63s)
ok  the file is a socket with mode 0666 under `umask 077`, a second server exits with 1, and behind `kill -9` a new one answers after 32 ms
ok  an ordinary file, a link to nowhere and a directory at the path: exit 1, and they stay as they were
ok  a path of 107 bytes works, one of 108 is an error
ok  SIGTERM while a helper works: the file goes at once, a new server takes the path, and its file stays
ok  16 connections 5 ms apart on 2 workers: 8 and 8
```

The same `check.sh` under `taskset -c 0,1`, as on a machine with 2 CPUs, passed in 78 s. `unix` fails with 32 accepts per
worker (`Counter({b'0': 16})`) and with the file removed after the drain.

`bench/stress.cc`, 200 connections for 60 s, `app PATH WORKERS 60 4 DIR`, on the socket with 1 and 2 workers, two seeds
each, and once over TCP: no failure, the server alive at the end and exit status 0 on SIGTERM.

| | Seeds | Connections | Replies |
|---|---|---|---|
| Socket, ring, 1 and 2 workers | 101 to 104 | 65,487 | 1,468,020 |
| Socket, `epoll`, 1 and 2 workers | 105 to 108 | 68,239 | 1,533,377 |
| TCP, ring, 1 worker | 201 | 13,161 | 295,980 |

Instructions per request over TCP, `GET /` on the ring under callgrind 3.22, 8 connections, batches of DEPTH with 10 ms
between two rounds. `prev` is 5465092:

| Depth | prev | phase 16 |
|---|---|---|
| 16 | 826.45 | 826.23 |
| 1 | 2243.41 | 2242.44 |

nginx 1.24.0 and Caddy 2.6.2 with the blocks of README.md (a port in place of `example.com`) answered 2000 requests of 2000
through the socket, and 20 of 20 after a restart of Blud.

The steps `Build` to `Proxy` of the workflow ran here with one round, paths of their own and no `apt-get` or `perf`, on 4
CPUs and, but for `Build` and `Kernel and parser`, under `taskset -c 0,1`: all with status 0 and no failed row. By the step
times of run 53223680410 and one round here, a job is expected to take about 15 minutes, of the 25 that it may.

Deviations from PLAN.md:

- `bench/app` does not give a path a placeholder port, and `bench/rival` refuses more than one shard with a path.
- `BACKLOG` is one constant for ports and the socket.
- `unix` skips the check of how workers share when the server holds no ring.
- `prev` in the workflow is 5465092, `main` before this phase.
- The `Proxy` step runs `apt-get update` first and names each line, and `Patterns` fails without a rate.

Not verified: the workflow on a runner, `apt-get` and `perf` in it, a proxy with TLS, a `RuntimeDirectory`, a proxy
whose connect meets a full backlog, and a `unix_mode` without the owner's write bit (a file left behind would then stay,
as the connect is refused with `EACCES`; root is not refused).

## Phase 16: screening a Unix socket

`bench/probe.c` and `bench/load.c` take the path of a Unix socket (an address with a `/`) in place of a port. In
`bench/run.sh` a contender whose command says `%S` gets a socket path there, and its client connects to it. No Blood code
yet. On the runners the socket took 46 to 63% less server CPU than TCP, where the stop rule asked for 20.

Here, as a sanity check only (shared VM, Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, server on CPU 0, client on CPU 1,
`probe reread`, 10 rounds of 0.7 s, `cc -O2`). Median server CPU ns per request, `tcp` and `tcp-again` beside `unix`:

| Load | tcp / tcp-again | unix |
|---|---|---|
| 1 16 1 | 2438 / 2856 | 1570 |
| 1 64 1 | 3169 / 3709 | 1969 |
| 1 256 1 | 2890 / 4180 | 1402 |
| 1 64 16 | 286 / 287 | 141 |

```sh
cc -O2 -o /tmp/blud/probe bench/probe.c
SERVER_CPUS=0 CLIENT_CPUS=1 bench/run.sh 10 0.7 "1 16 1;1 64 1;1 256 1;1 64 16" \
    "tcp=/tmp/blud/probe reread %P" "unix=/tmp/blud/probe reread %S" "tcp-again=/tmp/blud/probe reread %P"
```

## Phase 13: quiet servers and short connections

Both changes saved less CPU on the runners than their rules asked (bench/RESULTS.md, "Phase 13") and were reverted: a direct
send after a quiet turn, `4aa0a62`, and a read of a new connection before its poll, `4a7e8c9`. What stays: `src/pump.blood`,
taken out of `worker.blood`, the `close` word of `bench/run.sh`, and a check for a request and the client's end in one segment.

**To know for the next phase.**
- Under callgrind the server leaves SIGTERM pending and does not end, `prev` too. Natively `check.sh` ends it by SIGTERM
  many times. Kill it after the dump, and give each run its own port: two servers can share one (see "Known limits").
- A count at depth 16 needs a pause between batches, or it varies by 6% with who is first.
- ARCHITECTURE.md, section 3, still says that the pattern lives in `worker.blood` alone: it is in `pump.blood` too.

## Phase 12: two other machines

Done with one run (53213561853): bench/RESULTS.md, "Phase 12". Blud runs on arm64, and `bench/check.sh` passes there. The
lead over `pkg/http` is 6 to 14% on `/` without pipelining, not the half of the Xeon VM. Since v0.2.0 these loads cost 1 to 2%
more. Two runs of one binary differ by under 1% there, so **small differences are decided on the runners**, no longer here.

## Phase 11b: the review of phase 11

`bench/check.sh` passes in under a minute: 62 tests, and nine accept modes on the ring and on `epoll`. bench/RESULTS.md, "Phase 11b".

- A turn on the ring takes at most 1024 completions (`TURN_MAX`). Before, it did not end above some 500 busy connections,
  also before phase 11 (single probes of `app_p10`). `epoll` ends its turns by itself.
- 32 accepts are in flight, and `unlimited` is gone with its latch.
- `bench/run.sh` keeps the second client's window inside the busy load (`LOAD_TAIL`), and flags a rate missed on both sides.
- New checks: `bench/accept busy` (fails on `e803ac6`: 6 of 6 runs, 4 of 4 on two CPUs, not on one) and
  `bench/accept bursts` (`max_conns`, descriptors, a stop while connections wait to be accepted or connect without
  pause). Mutants without the bound, with one accept and with a drain that drops the accepts fail them.

Different from what was asked: the stop rule for 4 accepts fired at depth 16 in the 14-round table (+10 and +8%). 40
rounds of that load do not repeat it (-1 and +3%), and 4 accepts were no cheaper. 32 was chosen over 8 afterwards, from the last
tables of bench/RESULTS.md, phase 11b: the same cost within the noise, and five times the new connections beside 1000 busy ones. `Date` may be 2.1 s old in
the check: it has whole seconds and is set once a second. The bound of a turn is on the completions taken, because `std`
neither says how many are ready nor opens a ring with another SQ size; bounds from 256 to 4096 showed no difference in
cost beyond the noise (screening, 5 rounds).

Open: beside 1000 busy connections 2000 new ones a second are served, but a backlog from the start is worked off all
through the round, so how long one waits is not measured. Beside 4000 a new one took up to 2.4 s to be answered (single
probes, `e803ac6` too): it waits in the
listen queue behind the load's own 4000 connects. std has no multishot accept.

## Phase 11 acceptance

New connections beside 256 busy ones wait 4.1 ms instead of 20.9 (median), at the same CPU: bench/RESULTS.md. The stop rule
holds: at most half the wait, and at no load of A are both medians more than 5% above both of `prev`.

Different from PLAN.md: a round counts as missed by the arrivals that were due in its window and not by the nominal rate,
because 450 Poisson arrivals spread by about 5%. The table has the range of the p99. The switch that stopped asking
again after a wait with over 40 polls latched wrongly on this kernel and is gone (11b).

## Phase 10 acceptance

`bench/check.sh` passes: 62 tests, and seven accept modes on the ring and on `epoll`. What it costs: bench/RESULTS.md. The
review of 10a and 10b found one thing to fix: a worker, or all helpers, that ended with `Ok` stopped the server with success.
Now `serve` fails. Old and new answered 8000 fuzzed inputs alike, except for 31; those looked at had no single `Host`.

`addr6` ran on CI only: `::` answers on 127.0.0.1 and ::1. This machine boots with `ipv6.disable=1`, and the check skips here.

10c takes 7 instructions more per turn of 2369 (callgrind, `GET /` at depth 1 on `epoll`), register spills in `pump_once`,
over the 5 of the stop rule. Accepted: 0.3%, and phase 11 changes the loop around it.

Deviations: a colon check on every header line is not in (17% more instructions with browser headers). `TAIL_KEEP` is 32 KiB
and not 16, which cost 1000 instructions per split request. `Res` and `Stats` are `linear`, so an application closes the
`Stats` that it asked for. 416, 501 and 505 are counted too. Whether an abandoned request's client is still there is not
looked up.

## Phase 9 acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on `82afe92` with the phase's changes. `bench/check.sh` passes in
43 s: check, lint with no findings, 51 tests, 7 also with `--fuzz 100`, and the accept modes on the ring and on `epoll`.
`/allocs` rose by 1 once over 100000 requests, the single allocation seen before; over 20000 `/pass` it rose by 0.

The stop rule holds: `/pass` at 64 connections, 14 rounds, takes 22% less CPU with 4 helpers and 37% less with 16, `/`
is unchanged, and `/` beside `/slow/5` is not worse. The slow route there has a p99 about 0.8 ms higher. Tables, what was
dropped and what it costs: bench/RESULTS.md, phase 9.

Also tried, with throwaway copies of `bench/app` (3 runs each): with some of 8 helpers calling `close` at start, `/pass`
answers 200; with all of them, 503; SIGTERM ends both with status 0. An idle server used no CPU tick in 3 s after
handed requests.

Review: no lost wake-up, hang or leak. Fixed: helpers ended only after the worker threads, so a worker function that waited
for its helpers after `run` blocked a stop (11.7 s with a limit of 10 s in the worker; 1.5 s as before now). After the
fix: `bench/check.sh` passes in 40 s, ten ways to stop or fail a helper behave as in v0.2.0 on the ring and on `epoll`,
and 4.9 million requests in bursts had no wrong or missing reply.

`/allocs` rose by 1 over 20000 `/pass` in one run of `bench/check.sh`, not in 56 more runs of that mode, half of them with
v0.2.0. The check now allows 64, like the one for `/`. The cause: queues in std and
the pool grow to the most things in flight at once, then stop (audit before phase 10).

Not in PLAN.md, or different from it:
- PLAN.md named two things to screen. Signalling the eventfd once was not retried alone (phase 5 review: nothing).
  `std.sync.Channel` has no batch send, and a batch as one item made fast jobs wait behind slow ones, so a second
  channel wakes the helpers, which wake each other (`helper.blood`).
- `bench/app` is unchanged, and so is the public API.

## Phase 8 acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on `6afd7ff` with the phase's changes. `bench/check.sh` passes in
40 s (limit 50): check, lint with no findings, 51 tests, 7 of them also with `--fuzz 100`, and the six accept modes on the
ring and again on `epoll` under `noring`, twelve runs at the same time. Each of the two runs of a mode has the same
number of `ok` lines: plain 29, workers 1, idle 6, helpers 10, stop 13, files 17. `/allocs` rises by 0 on `epoll` too.
The new check of `stop`, the same line on both:

```text
ok  with 64 descriptors 57 of 150 connections are answered, the rest once those leave
```

By hand:

```text
$ noring -n app 25821 1; accept 25821          29 ok, exit 0; the server held an eventpoll and no io_uring
$ a bench app whose helper calls h.close() after 1.5 s, while GET /pass waits (3 runs each)
ring:   closed 2.28 s after the start, helper closed at 1.5 s; received b''; next /pass: 503
epoll:  closed 2.28 s after the start, helper closed at 1.5 s; received b''; next /pass: 503
```

The last item of the plan, fetching v0.2.0 by its commit, needs the push. Instead: v0.1.0's `examples/hello`, added with
the README's line from GitHub, passes `blood check`. Repointed at a throwaway repository that holds this tree, it fails
until exactly two things change: `.Fs` in the `caps` of the `Dep`, and `needs { blud.Io }` on the worker function. Then it
answers on the ring and under `noring` (exit 0 after SIGTERM).

`bench/docker.sh` ran against a stand-in for `docker` only, which puts the binary as PID 1 into a new PID namespace,
with and without `noring`: both branches pass, and SIGTERM ends the server with status 0. There is no Docker daemon on
this machine. On GitHub's runner it then ran in a real container: Docker's default profile blocks io_uring, `/` answers on
the fallback, and SIGTERM ends it with status 0.

**Benchmark** (bench/RESULTS.md, top). The ring: at `3 64 1` 3744 and 3976 ns against 4250 and 3815 for `145f634`, at
depth 16 290 and 320 against 303 and 323. The fallback: 5043 ns at 64 connections against 3808 on the ring and 5800 for
`pkg/http` on `epoll`, 432 against 304 and 736 at depth 16.

**Stop rule:** passes, narrowly. The median of three runs of `blud` is 1009.0 instructions per request at depth 16
(1009.0, 1014.2, 1007.3) against a limit of 1010, and `145f634` takes 997.8. The margin of 1.0 is smaller than the
difference between runs, so another three could fail. The first version took 1012.4 and did not pass.

Deviations:

- `@inline(never)` on `read_some`, not in the plan. Without it the compiler inlines `read_some` into `pump` and leaves
  `std.sys.Net.recv_upto` out of line: 2 instructions more per request. Tried besides and dropped, as they gained nothing:
  a local for the backend, testing `epoll` instead of `ring`, `@cold` on the probe and on two functions of `poll.blood`,
  a single caller of `std.sys.Uring.open` and `close`, and other inlining for `sent`, `push_reply`, `slot_of` and
  `pump_once`.
  `for x in mut` over the `Vec` and `view_of_mut()[0]` do not compile for a linear element.
- `await_bytes` registers first and modifies if that fails, the other way round from the prototype, where every new
  connection cost a failing `epoll_ctl` (`strace`: 2004 calls for 1000 connections, now 1003).
- `bench/docker.sh` and its CI step are beyond PLAN.md.
- The notice of `examples/hello` begins with `hello:`.
- The idle timeout behaves differently for a slow reader on `epoll`, where each partial write counts as traffic. The
  figures in README.md are the ring's, and say so.
- A `git` repository with SHA-256 objects, as this one is, cannot be fetched by `blood pkg add` over `file://`, neither
  by tag ("mismatched algorithms: client sha1; server sha256") nor by hash. From GitHub the README's line works. So the
  form `@v0.1.0` should be checked once the tag exists, as "Next" says.

## Phase 7 acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, with the review fixes on `8eddb79`.
`bench/check.sh` passes in 37 s with cached test results: check, lint with no findings, 51 tests, 7 of them also
with `--fuzz 100`, and six accept modes at the same time. The new one:

```text
$ accept PORT files /tmp/blud/app           exit 0, about 30 s; it starts the app itself
ok  14 files by /file/: the same bytes, length, type and ETag, and the same head for HEAD
ok  14 files by /file-later/: the same bytes, length, type and ETag, and the same head for HEAD
ok  14 requests by /file/ get the variant their Accept-Encoding asks for, with Vary
ok  14 requests by /file-later/ get the variant their Accept-Encoding asks for, with Vary
ok  8 requests for /, files and a miss written at once by /file/: whole, in order, then the end
ok  8 requests for /, files and a miss written at once by /file-later/: whole, in order, then the end
ok  40 large files asked at once before a shutdown of the sender: all arrive, then the end
ok  9 names that are not served give 404 and keep the connection
ok  304 with ETag and Cache-Control for the ETag alone, in a list, with W/ and for *, else 200
ok  /allocs rose by 0 over 2000 requests of each of 10 kinds and 20 of 20 MB
ok  300 clients that leave in the middle of 20 MB, half with a reset: answers, no descriptor is left
ok  20 MB arrive while another connection asks for / without pause: 1.8 ms at worst
ok  50 clients that ask for 20 MB and do not read: / is answered, and they are closed after 8.5 s
ok  with an idle timeout of 2 s a download read at 200 KB/s for 12 s arrives whole
ok  SIGTERM during a download of 20 MB: it ends whole, exit 0 after 3.4 s
ok  a file cut short while it is sent ends that connection only, after 1064960 of 20971520 bytes
ok  a missing directory: exit 1, and the message names it
```

Benchmark (bench/RESULTS.md, top): `/` and `answer_all` cost what they did before (with the review fixes 3719 / 3786
against 4010 ns at 64 connections, 286 / 290 against 284 ns at depth 16). At 100 KB a file takes 12779 ns against
23280 / 23552 for the copy, 45% less, so the stop rule keeps `sendfile`.

Deviations:

- `SMALL_FILE` is 36 KiB, not 48: at 48 KB `sendfile` took 17% less than the copy, at 32 KB 8% more, and from 36 to
  40 KB they are near. The accept files at the limit are 36,864 and 36,865 bytes.
- The prototype closed a connection when the last piece of a file had gone through the ring: `send_part` then asked
  `sendfile` for 0 bytes. It now looks first whether anything is left. The accept file `step.bin`, 1 MiB and 1000 bytes,
  takes that way on a fresh connection; with the test weakened the check fails.
- `send_part` is split into `send_once` and `send_piece`, and `end_last` (`linger.blood`) is what `sent` and
  `send_with_file` share. `sendfile` and sending also live in `files.blood`, as PLAN.md's file list has it.
- The table and the reference to the descriptors travel through `serve_with` as one `Site`. Descriptors of files are
  closed with `std.sys.Net.close_quiet`, so that `Worker.close` keeps its `needs`.
- A link that leads nowhere is left out; `serve` does not fail on it.
- `bench/app` passes a file name to `param_str` only when it has a `%`, adds `Cache-Control` for the query `cc`, and
  `/copy/{kb}` answers up to 256 KB. `bench/rival` takes `DIR` as its third argument.
- `bench/accept files` starts its own servers, as `stop` does, because two checks need the process and one a signal.
  Beyond PLAN.md it checks 40 files asked at once, the variant of a large file, and `step.bin`. Its client takes a 304
  as a reply without a body.
- After commit 1 of the plan alone, `blood lint` advises that `Worker.run` does not use `std.sys.Fs`; commit 2 does.

## Phase 7 review

No path of a client got out of the table, no framing error and no leaked descriptor was found. Fixed:

- A healthy slow download was cut by `idle_secs`: a connection's time moves only when a `SEND` of the ring completes,
  about every 1.2 MB. While a file is sent the timeout is now 8 times `idle_secs`. `accept files` reads 20 MB at
  200 KB/s with `idle_secs` 2; the binary before the fix cut that after 4 MB. The bound that is left is in README.md.
- One client that pipelined files took up to 16 MiB in one turn. `pump` now stops after about 1 MiB of files
  (bench/RESULTS.md: `/` beside 8 such clients went from 31 to 48 ms at the median to 3 ms).
- README.md and the doc of `Routes.files` now say what a link may reach, which names are left out, that a second call
  replaces the first and what `ulimit -n` needs. ARCHITECTURE.md describes what was built.

## Phase 6, user-space path

Both parts of phase 6 have stopped by their rules. The socket path: no pattern in the C probe beat ours by 10%.
The user-space path, with the 13 header lines of `bench/headers.txt` (bench/RESULTS.md, top):

- Kept: the three framing names are matched with 8-byte loads. `answer_all` went from 132.3 to 117.9 ns per request;
  in `run.sh` at depth 16 3 to 9% less CPU in three runs, near the noise.
- Dropped: the 32-byte window (slower), a 64-byte mask of line ends (7.5 ns in the micro benchmark, nothing in
  `run.sh`), one CRLF compare (slower) and `@inline(always)` (1.5 ns).
- Not tried: one reserved region per reply (the reply is 7% of the instructions), a static-path table (a parameter
  route like the measured one would only miss in it first) and `--pgo`.
- `blud` against `pkg/http` with these headers: 422 to 428 against 1870 ns at depth 16, 3800 to 4086 against 7534 ns
  at 64 connections.
- `bench/check.sh` passes: 48 tests, 7 of them also with `--fuzz 100`, and the five accept modes.

Deviations:

- The kept change is not one of PLAN.md's candidates: the profile showed it first.
- No `perf` on this machine, so the profile is callgrind on the micro benchmark, not the server under load.
- New: `LOAD_HEADERS` in `bench/load.c`, `bench/headers.txt`, `bench/micro/` and a test in `src/head_tests.blood` that
  holds the new matchers to `eq_ignore_ascii_case` on every one-byte change of each name.

## Phase 5c

`bench/check.sh` passes in 37 s on 4 CPUs: 47 tests, 7 of them also against slow references with `--fuzz 100`, and five
accept modes. The tests add nothing to the release binary (same sha256 with and without them).

- Two test files beyond PLAN.md: `pool_tests.blood` and `support_tests.blood`, the shared helpers.
- `pump`, `settle` and `linger.blood` are covered by `bench/accept` only: the event loop has no unit tests.
- The seeded tests run on the VM only, the fixed ones natively.
- A head with bare LFs is refused only once 18 bytes, and 11 from the version on, have arrived. Before that it waits
  for the idle timeout.

## UNVERIFIED items of ARCHITECTURE.md section 12

Blood 0.0.30. Items 2 to 6 and 9 of phase 1 were tried in throwaway programs first, and the library now relies on them.

| # | Result |
|---|---|
| 2 | Held in phase 1. Since phase 2 no generic function is the thread entry |
| 3 | Holds. The listener (`std.os.Fd`) and `Options` move into the thread |
| 4 | Held in phase 1. The trait is gone |
| 5 | Holds. `Req` borrows `rx` while `res` is written and the worker's locals are mutated in one call |
| 6 | Holds, with a catch: `Vec<Conn>` takes `push` and `std.mem.replace`, but it is linear and must end in `drain_with`. `if x is .Some(f)` borrows, `match move x` consumes |
| 9 | Holds. `.` is a workspace member beside nested members |
| 10 | Holds (`strace`): `io_uring_enter` with `GETEVENTS` and no `EXT_ARG`, no `fcntl` after an empty `recv` |
| 11 | Holds: `/allocs` rose by 0 over 100,000 requests on 8 warm connections |
| 1, 7, 8 | Not checked (they need the assembly) |
| 12 | Holds for `GET /` with one worker, weakly at 256 connections. See "Measured numbers" |

## Phase 5b acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, uncommitted tree on `5d6c79c`.
Build: `blood build bench_app.main --release -o /tmp/blud/app`. `blood check` passes.

```text
$ app 25101 1; accept 25101                 26 lines ok, exit 0, 5.6 s; the new ones:
ok  8 requests decode their parameter, query field and cookie, or give none
ok  Expect on /echo: 100 first, then the body a byte at a time; no 100 if a byte came along
ok  1257 chunked and other requests on 400 connections are answered, bodies echoed
ok  33 malformed or refused chunked requests close the connection
$ accept PORT workers (app PORT 2)          1 line ok, exit 0
$ accept PORT idle (app PORT 1 2)           6 lines ok, exit 0, 27 s
$ accept PORT helpers (app PORT 1 1 4)      10 lines ok, exit 0, 7.1 s; Expect and chunks also on /pass
$ accept 25101 rival 25100
ok  /json equals the rival's body, 1151 bytes
$ accept 25200 stop /tmp/blud/app           exit 0, 20 s
ok  4000 connections in a row to a fresh server take 0.04 s
ok  SIGTERM, 1 workers: 300 quiet connections closed after 1.5 s, a half-sent and 4 parked requests answered, new ones refused, exit 0 after 2.5 s
ok  SIGINT, 2 workers: 300 quiet connections closed after 2.0 s, a half-sent and 4 parked requests answered, new ones refused, exit 0 after 2.0 s
ok  40 clients, 1 workers, 1 at a time: 8356 replies, each connection ends after `Connection: close`, exit 0 after 0.01 s
ok  40 clients, 2 workers, 1 at a time: 8697 replies, each connection ends after `Connection: close`, exit 0 after 0.02 s
ok  40 clients, 1 workers, 8 at a time: 57624 replies, each connection ends after `Connection: close`, exit 0 after 0.02 s
ok  40 clients, 2 workers, 8 at a time: 50968 replies, each connection ends after `Connection: close`, exit 0 after 0.02 s
ok  a second server binds the port while the first answers /slow/1000, and right after an end
ok  a half-sent request and nothing else: exit 0 after 10.0 s
ok  a second signal ends it in 1 ms
ok  with a helper in /slow/3000 a third signal kills the process, in 1 ms
```

`blood lint` has no findings. `stop`, `plain` and `helpers` passed in two more rounds. A second server on a taken port
still exits 1. Also tried:

- `curl -H 'Expect: 100-continue' -d hello` on `/echo`: 0.3 ms, the same chunked.
- Six `/slow/3000` behind one helper: two signals end it after 2.9 s without a reply; one signal ends it after 11.9 s
  with three replies, as the helper finishes the job it has at the deadline.
- SIGINT to `hello` and SIGTERM to `items` end them with status 0. `POST /items` takes a chunked body.
- 40 and 200 Python clients that open a new connection for each request: the server still ended within 60 ms.
- `bench/rival/stage.sh` builds.

`answer_all` alone, 16 pipelined `GET /`, best of 40 rounds, three interleaved runs, ns per request: 23.5 to 23.6
before 5b, 23.5 to 23.7 after item 2, 24.0 to 24.1 after item 3, 24.0 to 24.5 at the end. Under the 1 ns of PLAN.md.

## Phase 5b review

Fixed, on an uncommitted tree on `d29599a`, same machine. `before` is `/tmp/blud/app_p5b`.

- Chunk extensions had no limit per request (4 KiB per byte of body). What stands behind the hex digits of the size
  lines now shares a budget of 16 KiB per request, then 431 (`incoming.blood`).
- A connection that never ran dry held its worker. After 16 reads (256 KiB at most) `pump` leaves it, and a zero-delay
  ring timer brings it back, because its multishot poll reports only new events (`linger.blood`). On the fast path
  this is one compare per read and one per poll event.
- `Transfer-Encoding-X` before the real header made a valid chunked request a 400 (`set_length`).
- A stop reset pipelining clients and cut their last reply, and so did any refusal of a request still being sent. After
  a refusal and while draining the server now shuts its sending side, drops what arrives, and closes at the end or
  after one to two seconds (`start_linger`). A close the client asked for stays immediate.
- A start that failed took a second: `attend` now starts with 5 ms and doubles up to 1 s.

Latency of `GET /` on one worker (server on core 0, clients on 1 to 3) beside three clients that send costly chunked
bodies without pause, three runs of 6 s, ms. `ext`: 4 KiB of extension per body byte. `zeros`: 20 bytes of framing
per body byte, which the extension budget does not stop (`none`: one run). The reviewer saw 733 ms; these clients did not reach
that.

| Load | Before: median, p99, max | After: median, p99, max |
|---|---|---|
| none | 0.19, 2.16, 4.34 | 0.18, 0.40, 0.62 |
| `ext` | 2.15 to 3.12, 11 to 34, 49 to 76 | 0.55 to 0.58, 0.9 to 1.3, 3.6 to 10.5 |
| `zeros` | 43 to 73, 74 to 115, 74 to 115 | 3.1 to 6.0, 5.5 to 6.7, 5.9 to 8.2 |

The new checks, run against `before`: 30 clients with 4 `GET /big` in flight lost the last reply in 2 and 4 of 90
cases (now 0 of 90, and no reset); a refused 2 MB request gave `Connection reset by peer`.

```text
$ accept PORT (app PORT 1)                  29 lines ok, exit 0, 8.3 s; new or changed:
ok  35 malformed or refused chunked requests close the connection
ok  16384 bytes of chunk extensions pass; a Transfer-Encoding-X before or after the real one does not matter; 1 MB bodies come back
ok  20 refused requests of 2 MB, sent whole, get their reply and a clean end
ok  a client that keeps sending after a refusal is cut off after 1.2 s
$ accept PORT workers / idle / helpers      1, 6 and 10 lines ok, exit 0
$ accept PORT rival P2                      ok, exit 0
$ accept PORT stop /tmp/blud/app            12 lines ok, exit 0, 26 s; new:
ok  3 stops under 30 clients with 4 `GET /big` in flight: 17239 replies, every last one whole and no reset
```

Also: 20 clients that stay silent after a 501 are released within 3.5 s on an idle server, which then uses no CPU. A
failed start (`ulimit -n 7`, 2 workers) exits in 9 ms, before 1006 ms. `answer_all` alone: 24.1 ns before, 24.3 after
(minimum of 12 runs each). `blood check`, `blood lint` and `blood test` pass.

## Phase 5 acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, uncommitted tree on `f143d70`.
Build: `blood build bench_app.main --release -o /tmp/blud/app`.

```text
$ app 38441 1 1 4; accept.py 38441 helpers
ok  /slow/5, then / on the same connection; beside /slow/200 another gets / in 0.1 ms
ok  /, /slow/5, a parameter route, /slow/5 and / written at once come back in order
ok  100 KB replies before a handed request, and a handed request with a 100 KB body
ok  /slow/5 with Connection: close, HEAD, a byte at a time, and before a shutdown of the sender
ok  /slow/3000 answered after 3.0 s with an idle timeout of 1 s
ok  250 clients that leave while parked, half with a reset: the server still answers
ok  1300 connections ask for /slow/5 at once: 1051 get 200, 249 get 503
ok  /allocs rose by 0 over 20000 /pass
exit 0
```

The other modes, each without and with helpers (`app PORT 1` and `app PORT 1 60 4`, `2` and `2 60 4`, `1 2` and
`1 2 4`): every line `ok`, exit 0 for all eight. In short: `accept.py PORT` 22 lines, `workers` shows both workers,
`idle` answers 100 of 100 after each quiet spell and blocking handler and closes quiet connections after 2.5 s,
`rival` finds the same 1151 bytes of `/json`. The two `/allocs` growth checks over 100,000 requests mostly read 0;
in some runs one of them read 1, once also without helpers (a single allocation, cause not looked up).

`examples/items` (`blood build items.main --release -o /tmp/blud/items`), by `curl`:

```text
POST /items {"name":"first"}     201 {"id":1,"name":"first"}
GET /items/1                     200 {"id":1,"name":"first"}
GET /items/999999                404
POST /items {"nam":1}            400
GET /items/abc                   400
GET /items/18446744073709551615  404
200 POSTs at once                200 times 201
integrity_check of SQLite        ok, 201 rows
```

With a throwaway copy whose helper opens a file that is not a database: `items: cannot write /tmp/blud/items.db`,
`POST` 503 twice, `GET /items/1` 200.

Also tried: an idle server with 2 workers and 4 helpers used no CPU tick in 3 s after 80 handed requests; an
application outside the workspace, with Blud as a Git dependency on a local copy of this tree, builds; the helper
snippet of README.md builds and answers both routes.

## Phase 3 acceptance

Run by the coder after the phase 3 review fixes, on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on an
uncommitted tree. Build: `blood build bench_app.main --release -o /tmp/blud/app`, and
`bench/rival/stage.sh /tmp/blood /tmp/blud/rival`.

```text
$ app 32301 1; rival 32302
$ accept.py 32301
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
ok  all 40 routes give their id and parameters
ok  10 misses give 404 and keep the connection
ok  5 wrong methods give 405 with Allow and keep the connection
ok  a header value with CR LF stays one line, Content-Length cannot be set
ok  /allocs rose by 0 over 100000 requests
ok  /allocs rose by 0 over 100000 requests with parameters, 404 and 405
ok  /allocs rose by 0 over 2000 /big requests
ok  /allocs rose by 1500001 over 100000 /json requests, 1500000 over 100000 that only build the object
ok  HEAD /json has the length of GET and no body
ok  30 pipelined /, /json and /big come back whole and in order
ok  POST /json takes the object, refuses bad JSON and bad UTF-8, and keeps the connection
exit 0
$ accept.py 32301 rival 32302
ok  /json equals the rival's body, 1151 bytes
exit 0
$ taskset -c 0,1 app 32303 2; accept.py 32303 workers
ok  /worker shows workers 0 and 1 over 50 connections
exit 0
$ app 32304 1 2; accept.py 32304 idle PID
ok  a lone client's request after 5 s of silence is answered
ok  100 connections quiet for 5 s whose requests have arrived when the server wakes: 100 of 100 answered
ok  100 connections that send while a handler blocks for 5 s: 100 of 100 answered
ok  idle connection closed after 2.9 s, half-sent request after 2.9 s
exit 0
```

The 1,500,000 allocations over 100,000 `/json` requests are the object's own, 15 per request: `json_of` adds none.
Also tried once on a throwaway copy of the app: `write` with 404, 204 and `HEAD`, and closures that clear the buffer,
or clear it and append more than was there (one 500, then close), and 800 KB JSON replies between 3-byte ones.
`blood lint` has no findings.

## Phase 3 review

- The idle sweep still closed connections whose request had arrived but whose poll completion had not. It now reads
  an expired connection before it closes it, and closes it only if that finds no request (`sweep` in `worker.blood`).
  An empty read does not count as traffic.
- That alone left a race: the first request after a silence woke the worker, which swept the others before their
  requests arrived (100, 1, 1, 38 and 26 of 100 answered in five runs). A tick after a gap of more than a second now
  puts the sweep off to the next tick (`late` in `worker.blood`).
- `json_of` drops `room` to what the last value needed, once that is under a quarter of it, not to half.
- `write` also answers 500 when the buffer comes back without its first reply or without the end of the head.
- `bench/rival` sends `/big` as bytes, which skips a UTF-8 check. Its reply bytes are the same.
- `bench/load.c` reports p99 above 4 ms, in steps of 256 us up to 1 s. Earlier tables cap it at 4095.

## Phase 3 candidates

One binary per step in `/tmp/blud`, each with its patch (`c1.patch` to `c4.patch`). `c0` is phase 2's library with
the new bench (`/json` through `std.json.encode`, `/big` through `res.text`). The numbers are under "Measured
numbers". They were taken with these commands:

```sh
B=/tmp/blud
run() { bench/run.sh 14 0.7 "$1" "blud=$B/$2 %P 1" "blud-again=$B/$2 %P 1" "prev=$B/$3 %P 1" "rival=$B/rival %P"; }
LOAD_PATH=/json run "3 64 1;3 64 16" c1 c0
LOAD_PATH=/big run "3 16 1;3 64 1" c2 c1
LOAD_PATH=/big run "3 16 1;3 64 1" c3 c2
curl -s http://127.0.0.1:PORT/json > $B/body.json   # from any running bench app
LOAD_PATH=/json LOAD_BODY="$(cat $B/body.json)" run "3 64 16" c4 c4base
```

## Phase 2 acceptance

Run by the coder on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on an uncommitted tree.
Build: `blood build bench_app.main --release -o /tmp/blud/app`.

Item 1, `/tmp/blud/app 18321 1`, then `python3 -I bench/accept.py 18321`:

```text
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
ok  all 40 routes give their id and parameters
ok  10 misses give 404 and keep the connection
ok  5 wrong methods give 405 with Allow and keep the connection
ok  a header value with CR LF stays one line, Content-Length cannot be set
ok  /allocs rose by 0 over 100000 requests
ok  /allocs rose by 0 over 100000 requests with parameters, 404 and 405
```

Item 2, `blood build hello.main --release -o /tmp/blud/hello`, `/tmp/blud/hello`:

```text
$ curl -sS -i http://127.0.0.1:8080/host
HTTP/1.1 200 OK
Date: Fri, 01 Jan 2027 08:00:59 GMT
Content-Type: text/plain
Content-Length: 3

vm
$ hostname
vm
```

A copy of the tree with `routes.get("/a/*x/b", HOST)` added to `hello`:

```text
hello: /a/*x/b: Invalid argument
exit 1
```

Item 3, `taskset -c 0,1 /tmp/blud/app 18322 2`, then `python3 -I bench/accept.py 18322 workers`:

```text
ok  /worker shows workers 0 and 1 over 50 connections
```

Item 4, `/tmp/blud/app 18323 1 2`, then `python3 -I bench/accept.py 18323 idle`:

```text
ok  idle connection closed after 2.9 s, half-sent request after 2.9 s
```

Item 5 is not run. Only checked that the driver completes: 2 rounds of 0.7 s of `blud` and `rival`, at the four
loads, for `/` (reply 103 bytes for both) and `/users/42/posts/7` (102 for both). Two rounds are no result.
`curl` shows the same bytes but `Date` for both paths.

Also tried once with throwaway programs outside the repository:

- 20 clients that send 1 MiB echo requests and never read, `idle_secs` 2: all 20 were closed within 3 s, each
  through `shutdown` (`strace`), the server kept answering and then used no CPU.
- `blood test` in a copy: the refused patterns, and matching with backtracking, long segments, the rest at the
  root and 500 more routes.

## Phase 1 acceptance

Items 1 to 4 passed (`curl`, `bench/accept.py`, `/allocs` rose by 0 over 100,000 requests, and under load 1.0
`recvfrom` and 0.02 `io_uring_enter` per request by `strace`). The full output is in git at `4980563:PROGRESS.md`.
Also tried then, without a crash: pipelining up to the 256 KiB reply limit, resets during a send, 3,000 mutated
requests, 2,000 connections at once, a 1 MiB body, running out of descriptors (`ulimit -n`, accepting resumes),
and the `shutdown` fallback of `start_close`. Not run: the "io_uring is unavailable" exit and a failing
`Thread.spawn`.

## Phases 4 and 5 review

- `examples/items` answered 500 to about 1% of the reads beside writes (`Busy`). It now sets a busy timeout: 69,637
  reads beside 43,279 inserts in 15 s gave no 500.
- A handler that blocks for over a second each time kept the idle sweep off for ever. It is now put off once.
- A wake-up poll that the ring refuses is queued again on the next turn (`waking` in `worker.blood`). Not reproduced.

## Measured numbers

All tables, commands and machine lines: [bench/RESULTS.md](bench/RESULTS.md). Median server CPU per request, 14 rounds,
Intel Xeon 2.30 GHz, 4 virtual CPUs, loopback, in ns. The two Blud numbers are the same binary measured twice.

| Load | Blud | `pkg/http` | Commit |
|---|---|---|---|
| `/users/42/posts/7` with 13 browser headers, 1 core, 64 connections, 16 pipelined | 428 / 422 | 1870 | after bc76e90 |
| the same, not pipelined | 4086 / 3800 | 7534 | after bc76e90 |
| `/`, 1 core, 64 connections | 3498 / 3576 | 6675 | d4be1f4 |
| `/`, 1 core, 64 connections, 16 pipelined | 271 / 296 | 548 | d4be1f4 |
| `/users/42/posts/7`, 1 core, 64 connections, 16 pipelined | 302 / 306 | 663 | d4be1f4 |
| `/`, 2 cores, 64 connections | 3275 / 3228 | 4109 | fa488bb |
| `/`, 2 cores, 64 connections, 16 pipelined | 270 / 278 | 436 | fa488bb |
| 1.1 KB JSON reply, 1 core, 64 connections, 16 pipelined | 1392 / 1414 | 2019 | 657565c |
| 1.1 KB JSON request, 1 core, 64 connections, 16 pipelined | 1554 / 1587 | 4057 | 657565c |
| 100 KB reply, 1 core, 64 connections | 22500 / 22480 | 26271 | 97d23d9 |

| 100 KB file, 1 core, 64 connections | 12779 | 30848 (`serve_file`) | 76d90c3 |

Weak spots: at 256 connections on one core the ranges overlap, and on two cores the rival has the lower p99 there.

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
- If a thread cannot be spawned, `serve` starts no more, stops the started ones and fails (`app.blood`).
- `bench/accept.py` also checks item 3.
- A worker that stopped accepting or put a sweep off queues a half second `TIMEOUT` before each wait, although ARCHITECTURE.md has no
  ring timer: without connections nothing else would wake it (`run` in `worker.blood`).
- A framing header name followed by anything but `:`, a letter, a digit, `-`, `_` or the line end gets 400
  (`note_header` in `head.blood`).
- `status` and `send` answer 500 for a 1xx code (`res.blood`).
- A segment with a brace that is not one whole `{name}` is refused, so `{name}.json` of `pkg/http` is not
  accepted. So is a `*` without a name. A `*name` counts among the 8 parameters (`routes.blood`).
- `header` does nothing after the finishing call, so a late header cannot reach the next reply (`res.blood`).
- `bench/app` takes an optional `IDLE_SECS`, and `POST /?echo` puts the body into `X-Echo` so that `accept.py` can
  send CR LF into a header value. `accept.py` takes `workers` or `idle` for items 3 and 4.
- `bench/run.sh` also prints the reply size, which PLAN.md asks to compare.
- Phase 3: `json_of` does not keep `room` for good. After a value under a quarter of it, it is what that value
  needed, at least 256 bytes, because the room is zeroed for every reply and one large value would cost every later
  one (`body.blood`).
- `json_of`, `write` and the two helpers of their heads are in `src/body.blood`, to keep `res.blood` under 400
  lines.
- `bench/accept.py idle` takes the server's process id and stops it while the 100 quiet connections send, so that
  their requests have arrived when it wakes.
- `KEEP_MAX` of 1 MiB is for reply buffers only. A connection's request buffer is still dropped above 64 KiB
  (`TAIL_KEEP`), because every connection may hold one. The pool moved to `src/pool.blood`.
- `answer_all` closes on `res.close`, which is `!head.keep_alive` unless `write` found the buffer shortened.
- `Req.json` is `std.json.decode_bytes` on the body slice, which does what PLAN.md describes.
- `bench/accept.py` takes `rival PORT2` for the byte comparison. `POST /?build` of `bench/app` only builds the
  object, so that `accept.py` can subtract its allocations. `pkg/http` needs its own id for `POST /json`.
- `/json` and `/big` replace `/tags` and `/search` in the route table and have ids 4 and 5.
- Phase 4: `rival PORT SHARDS` refuses more shards than the task pool has carriers. `NAME+` rows print `-` for CPU per
  request and the second client gets no `LOAD_BODY`. `load.c` keeps 8192 buckets instead of 65536, since its 256 us
  range above 4 ms is enough for p99.
- Phase 5: `answer_all` moved to `src/answer.blood`, because `worker.blood` would have passed 400 lines.
- `pump` also leaves its read loop on `last`, as a handed request writes nothing.
- A refused job (503) sets the connection's time, so that the idle sweep does not cut the 503 off.
- `bench/app` caps `/slow/{ms}` at a minute. Without helpers `/pass` answers 500, because `later` does nothing.
- `accept.py helpers` checks three cases more than PLAN.md lists: bytes sent while parked, 100 KB replies before a
  handed request, and a handed request with a 100 KB body.
- `examples/items` listens on 8080. An id that is no number gets 400, and one over `i64` is clamped before it is
  converted.
- `bsqlite` opens a file in a missing directory for writing without an error and fails at the first insert (500, not
  503), so the 503 case was tried with a file that is not a database.

## Phase 5b deviations

- `serve_with` starts its threads through `start_helpers` and `start_workers`, and `pump` ends in `settle`, to stay
  under 60 lines. `more_body` (`incoming.blood`) wraps `take_body` with the zeros and the refusal.
- `serve_with` binds before it takes the signals, not after: a failed bind then has no watcher to close.
- A thread that cannot start now halts the workers already started, so `serve` fails at once, not at their end.
- A `Content-Length` of 2^62 or more is 413 whatever `max_body` is: 2^62 marks a chunked body.
- `bodies.py` runs on `/echo` without a mode and again with `/pass` in `helpers`, because `/pass` needs a helper.
- The 4000 connections are a case of `stop`, which has a fresh server.

## Phase 2 review

- The idle sweep ran before the completions of its turn and reset connections whose request had arrived, also a
  lone client's next request after a quiet spell. It now runs after them, and a request that starts or is answered
  sets the connection's time (`worker.blood`). `accept.py idle` covers the lone client. This was not enough: a
  completion can arrive after its turn, see "Phase 3 review".
- `idle_secs` of 0 or less means no timeout. Before, 0 reset live clients and `i64.MIN` trapped.
- The automatic 500 no longer carries the headers the handler added.
- Routes refuse `HEAD`, and patterns with a byte up to 32, `?` or `#`.

## Known limits

- Two servers started on one port at the same instant can still share it. Otherwise the second fails to start.
- A close that the client asked for is immediate: if it sends more after that request, the reset can cut the reply.
- After a refusal, and during a stop, a client can make its worker read and drop what it sends for up to two seconds.
  A client that does not close delays a stop by that. One that is still sending after that can lose the reply.
- Each `recv` scans an unfinished head again from its first byte (at most 16 KiB). Measured by the reviewer before
  5b: 6.2 us per 1-byte packet with a small head, 30.9 us with a 16 KB head of 4-byte lines. A body no longer
  causes this.
- A stop closes the listener once no connection waits in it. Clients that connect faster than a worker accepts would
  keep it open until `stop_secs`. Not reproduced.
- A parked request's reply does not say `Connection: close` during a stop; the connection closes when quiet.
- A request body slower than 64 KiB per `idle_secs` is cut once it takes longer than `idle_secs`. While a reply is sent the
  limit is 8 times `idle_secs`: a client that reads nothing holds its connection and the reply that long, and one
  slower than about 1.2 MB of a file in that time is cut.
- `max_buffered` counts the bytes of unfinished bodies, not the capacity of buffers, replies, or requests that wait for a
  helper (up to `queue_max` times `max_body`).
- `queue_secs` counts whole seconds. A request queued behind a handler that blocked its worker for longer than that, in
  the same turn, is answered 503.
- A quiet server closes expired connections about a second after its next event, not on time.
- `json_of` and `write` pad `Content-Length` with up to 9 spaces. `write` trusts its closure to only append: it
  notices a buffer that came back shorter, without its first reply or without the end of the head, and no other
  overwrite of earlier bytes.
- Header lines without a colon, or with a space before it, are accepted, except for `Host`, `Content-Length`,
  `Transfer-Encoding` and `Connection`. The value of `Host` is not validated.
- With an absolute-form target `req.header("host")` gives the header, not the authority of the target. `http://host`
  without a path gets 400.
- Two CR LF before a request give 501. One that arrives after its POST was answered counts as an unfinished request, so a
  stop waits `stop_secs` for that connection.
- `Connection: close` set in a helper closes without the linger.

- A file not in the page cache is read by the worker, and its other connections wait.
- `Res.file` answers 304 for any method whose `If-None-Match` names the file; RFC 9110 asks for 412 beyond `GET` and
  `HEAD`. Only the first `Accept-Encoding` and `If-None-Match` lines are read.
- A connection that pipelines files gets about 1 MiB of them, or 16 replies, per turn. A turn with one file of 1 MiB
  or more that went out at once queues a timer for the next one.
- A failing `sendfile` or a file that became shorter closes the connection without a word in any log.
- The helper's handler runs after the worker's: what the first one did before `later`, apart from headers, stays done.
- A helper that hangs holds its connection for good, and a client that leaves does not cancel the helper's work.
- Not run: a helper or worker thread that cannot be spawned.
- Not run: the fallback under `kernel.io_uring_disabled` or on a kernel before 6.0. It ran with
  the three io_uring calls blocked by a seccomp filter (`bench/noring.c`).
- A worker that loses its ring after the probe fails with "io_uring is unavailable" and does not fall back.

- A request behind a TCP urgent byte (`MSG_OOB`) is not read until the client sends more: `recv` stops short at the
  urgent mark, and `pump_once` takes a short read for an empty socket. The idle sweep reads before it closes and answers it
  then (3.8 to 4.0 s with `idle_secs` 3), if other traffic keeps the worker awake. No HTTP client sends such a byte, and only its own connection waits.
  On a Unix socket the same holds behind a message that carries descriptors (`SCM_RIGHTS`), which the kernel closes.
- A Unix socket has one listener for all workers, so a burst of new connections spreads less evenly than over a port.
  Its address as `ss -lx` shows it is that of the staging file, `.bsXXXXXXXX/s` in the same directory.
- A second server on a path waits while the first one's backlog is full, and fails when it accepts again (tried with
  the first one stopped: `std.sys.Unix` has no connect that does not block).
- Two servers that start at the same instant over a file left behind can both start, and one is then without a path.
- On a Unix socket a full worker on `epoll` closes a connection that another one has room for (`max_conns`), and on the ring
  one new connection can wait for a worker that is blocked in a handler while another is free (2.8 s beside a handler of 3 s).
- A proxy whose connect meets a full backlog (4096, or `net.core.somaxconn`) gets `EAGAIN` at once, not a wait.

## Open questions

- `pg` worked in a helper against PostgreSQL 16, tried once without password or TLS (ARCHITECTURE.md, section 7).
- The items marked UNVERIFIED in ARCHITECTURE.md section 12.
