# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phases 12 and 13 are specified for coding. Later ones have a goal, files, a check and a stop rule.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index. A "screening" number has fewer than
14 rounds: it gives a direction, and nobody quotes it as a result.

| Phase | What | State |
|---|---|---|
| 0 to 9 | Everything in v0.2.0, and a cheaper hand-over to helpers | done |
| 10 | Robustness: 10a limits, 10b HTTP and the API, 10c what is left open | done |
| 11 | Many connections: nobody waits behind the busy ones, and a client with a fixed rate | done |
| 12 | A second machine, and arm64 | specified, at the same time as 13 |
| 13 | Quiet servers and short connections | specified, at the same time as 12 |
| 14 | Connections spread evenly over the workers | outline |
| 16 | A Unix socket behind a proxy | outline |
| 17 | Bursts of blocking jobs | outline |
| 15 | Replies in parts: streams and server-sent events | outline, last |

The rows are in the order of work. The numbers stay, because other documents use them.

### Why this order

Every table so far has one shape: some connections that ask again at once, one saturated server, one machine. There, short
requests are close to a C server that does not parse. What is left to win lies outside that shape. By what it costs an
application:

| # | Weakness | Real? | Phase |
|---|---|---|---|
| 1 | Beside 256 busy connections a new one waited 17 to 61 ms for its reply in 7 of 8 short runs, on `epoll` 2 to 3 | **Real**, near saturation. No table shows it, a probe did. It also costs about a fifth of the CPU at 256 connections | 11 |
| 2 | With 16 connections on 4 workers the busiest has 1.5 times its share at the median, and 2 times in one set of ten | **Real** behind a proxy with a small pool, which is how one gets TLS here. The busiest worker bounds the throughput | 14 |
| 3 | A connection with one request takes 4 waits of the ring, and nobody has measured what it costs | **Real**, size unknown. A proxy that does not keep its connections works like this | 13 |
| 4 | On a quiet server a request takes 4 system calls on the ring and 3 on `epoll` | **Real**, about 10% of the CPU in a screening. Small, but most servers are quiet most of the time | 13 |
| 5 | One VM, one kernel, and never more than two workers under load | **Real** as an unknown: number 1 may depend on the kernel | 12 |
| 6 | p99 at 256 connections on two cores: 743 and 934 us against 657 for `pkg/http` | **Undecided.** In a closed loop the faster server gets a quarter more requests, and the client has a queue too. Number 1 is a likely cause. Only an equal rate decides | 11 |
| 7 | A burst of blocking jobs has a longer tail since phase 9: the p90 of a 5 ms job is 7.2 to 7.6 ms, before 6.3 to 6.5 | **Real** and small: both workers were saturated | 17 |
| 8 | Two runs of one binary differ by 20 to 25% at 256 connections | **Mostly an artefact:** the C server spreads as far (2820 to 10315 ns). Number 1 probably adds to it | 11 |
| 9 | A file that is not in the page cache blocks its worker | **Depends on the disk.** Here `/` beside a cold file of 200 MB took 2.6 and 3.3 ms at worst, beside a warm one 2.1 and 2.3 | none |
| 10 | An unfinished head is scanned again at each read | **Artefact,** see "Not planned" | none |

Numbers 1, 3, 4 and 9 come from short probes on `71e00cf`, with other work on the machine. They are screening.

**From here on.** 12 and 13 go at the same time: 12 runs on GitHub and changes no file in `src/`, 13 needs this machine. 14
comes next, because the busiest worker bounds the throughput, and 16 needs it. 17 is small. 15 goes last: it is the
only one that makes nothing faster, and optimization is the principle. An application that needs streams would move it up.
The coordinator prepares v0.3.0 from phases 9 to 11 as soon as CI is green again (phase 12, step 1).

---

## Phases 1 to 7: done

Acceptance output is in PROGRESS.md, numbers in bench/RESULTS.md, the reasons in ARCHITECTURE.md, the original text in
git (phase 1 at `7486cef:PLAN.md`, phases 2 and 3 at `26e7ac7:PLAN.md`, phases 4 and 5 at `2f29aba:PLAN.md`, phases 5b to
6 at `c74b442:PLAN.md`, phase 7 at `145f634:PLAN.md`). What still explains the code:

- **Handler.** `handle` goes down the whole call chain as a parameter, because a closure may not be stored in a field.
  `serve` gives the application's function itself to `std.sys.Thread.spawn`: a thread entry captures nothing, callbacks
  included.
- **Patterns** have literal segments, `{name}` for one non-empty segment, and `*name` as the last segment for the rest,
  which may be empty. At most 8 parameters, numbered from 0. This is `pkg/http`'s syntax, so both bench servers read one
  table. `Routes.on` keeps the first refused pattern, and `serve` fails with it before it binds.
- **Matching.** A literal segment beats a parameter, which beats the rest, and the path decides before the method:
  `DELETE /users/me` is 405 when only `GET /users/me` exists, even if `DELETE /users/{id}` does. Blud answers 404 and
  405 itself and keeps the connection. An application that wants its own 404 registers `/*rest`. `HEAD` uses the `GET`
  route.
- **Route table.** One tree of segments in flat arrays, every literal child in one open-addressing table.
  `segment_key` loads whole words past the end of a path, which the 32 zero bytes after the received bytes allow. Leaf
  0 is a dummy, so an unmatched path needs no extra branch.
- **Framing is the writer's.** `header` ignores `Content-Length` and `Transfer-Encoding`, and turns control bytes in a
  value into spaces, so a value from a client cannot add a header.
- **Idle time** runs from `Conn.seen`, in whole seconds. It limits both silence and the time one request may take to
  arrive. There is no ring timer: a worker without any event sweeps at its next one.
- **Bodies written in place** (`json_of`, `write`) come right after the head, whose `Content-Length` was left blank. The
  length is then written right-aligned over spaces, which are legal before a header value (RFC 9112, section 5), so the
  body never moves. `json_of` keeps the room that recent values needed, so a second encoding pass is rare.
- **The pool** keeps reply buffers up to 1 MiB each and 16 MiB together.
- **Build flags are settled:** `--opt 3` gives the identical binary, `--lto full` gave no gain in 8 rounds, and `--pgo`
  does not link here because `libclang_rt.profile` is missing.
- **Workers:** one per core that the server may use. `SO_REUSEPORT` alone spreads the connections. `bench/rival` with
  shards copies `run_http_shards` of Blood's own benchmark (`bench/io-uring/src/server.blood:291`), because that is how
  its authors run it. Dedicated threads were not cheaper for it (screening).
- **A parked request** (`Res.later`) is copied once, head and body, into a pool buffer, and the helper runs the same
  `answer_all` on it. Scanning and routing it again costs little beside a wait, and no offset crosses the threads.
  Replies queued before it travel along, so a connection still has at most one reply buffer under way.
- **`busy` means "someone else holds the reply"**, a `SEND` or a helper. A busy slot is never read, closed or reused, so
  a job needs no generation, and a client that leaves is noticed when its reply is sent. `seen = i64.MAX` keeps a
  parked connection from being idle.
- **Waking a worker:** `finished` drains the eventfd first and reads the channel after that, so no signal is lost. The
  poll on it is one-shot and queued again each time.
- **Two forms the compiler insists on:** a closure given to `Shared.with` cannot move a captured value, so it goes into
  an `Option` that is taken inside. And `serve_with` has no default helper function, because 0.0.30 refuses a default
  for a callback, so `serve` passes `no_helper`.
- **Jobs without helpers:** when the last `Receiver` is gone the channel closes and `later` answers 503. What was queued
  before goes back to its worker with `close: true`.
- **`examples/items`** has one helper, because SQLite has one writer at a time, and `main` sets WAL, without which
  readers and the writer exclude each other. Opening fails with `Busy` while another thread opens the same file, so
  `open_db` tries for up to a second. Being a workspace member it adds a `package.lock` at the root, and the first
  `blood check` on a machine fetches `bsqlite`.

From phase 5b:

- **Decoded values.** `param_str`, `query_param` and `cookie` give `.None` for bad input, and the handler decides what to
  answer. `std.url.query_param` is not used: it fails at a bad escape in any earlier field.
- **Unfinished bodies.** Any check for them inside `answer_all` cost every request 3 to 5 ns, so there only the third
  value it returns says that the head is whole and the body is not. `pump` then calls `await_body` once, which sends the
  `100 Continue` and sets `Conn.body`. A client that has sent a byte of the body gets no 100.
- **Chunked bodies.** `scan_head` returns `CHUNKED` (2^62) as the length, so `answer_all` takes the request for an
  unfinished one. `take_body` moves the data left over its framing, each byte at most once, and `set_length` turns the
  line `Transfer-Encoding: chunked` into a `Content-Length` (RFC 9112, section 7.1.3). From there on it is an ordinary
  request, also for the helpers.
- **What is refused:** 501 for any coding but a single `chunked`. 400 for two such headers, for one beside a
  `Content-Length` or in HTTP/1.0, and for a bare LF or CR in the framing. 413 over `max_body`. 431 for over 16 KiB of
  trailers, or of extensions.
- **Stopping.** The thread in `serve` waits for the signals and tells the workers through `Port.stop` and their eventfd:
  `DRAIN` at the first signal, `HALT` at the second or after `stop_secs`. While draining, each accept is cancelled right
  behind its submission, so connections that already wait are still taken, and only then the listener closes. Quiet
  connections get a second, because a client's next request may be on its way. The workers are joined before the
  helpers, because a `HALT` leaves jobs that nobody should work off.
- **Fairness.** `pump` leaves a connection after 16 reads, and a timer without delay brings it back, because its poll
  reports only new events. After a refusal or a last reply during a stop the server shuts its sending side and drops what
  arrives for one to two seconds, so that closing does not cut the reply (`linger.blood`).
- **The backlog** is 4096: with 1024 a burst lost SYNs, and those clients waited a second.

From phases 5c and 6:

- **Tests.** `src/*_tests.blood` cover everything but the event loop, which only `bench/accept` covers. `bench/check.sh`
  is what CI runs.
- **Small costs** show only in `bench/micro`, which runs `answer_all` without sockets and repeats to 0.1 ns. `bench/run.sh`
  cannot show less than about 4% at depth 16. `bench/headers.txt` is what a browser sends.
- **Framing names** are compared with 8-byte loads (`is_content_length` and its neighbours in `head.blood`), the one gain
  of phase 6: 132 to 118 ns per request with browser headers. What was tried and dropped is in bench/RESULTS.md.
- **No ring of our own:** no socket pattern in `bench/probe.c` was 10% below ours at two loads.

From phase 7 (the design is in ARCHITECTURE.md, section 8, the limits are in README.md):

- **A large file is a close to `answer_all`:** `Res.file` sets `part`, keeps `close` in `ends` and sets `close`, so the loop
  over the requests has no new check. `settle` tests `part` only when it has something to send.
- **The head goes out with `send_from`, the file right behind it.** What the socket does not take goes through the ring as a
  piece of 16 KB, and its completion calls `send_part`, which first looks whether anything is left.
- **`pump` loops over `pump_once`,** because no completion follows a direct send and the poll does not repeat an event. It
  ends after about 1 MiB of files, so that the other connections get their turn.
- **Variants** (`.br`, `.gz`) are linked to their plain file once, after the sort. Each has header lines of its own, with the
  type of the plain file.
- **`bench/run.sh` takes `NAME@PATH=COMMAND`,** for contenders that differ only in the path.

From phases 8 and 9 (the original text is at `71e00cf:PLAN.md`, the design in ARCHITECTURE.md, sections 3 and 7):

- **One event loop.** `poll.blood` plays the ring: `poll_wait` stands for `submit_and_wait`, `poll_next` for `pop_cqe`. A
  second loop over the same functions cost the ring 200 to 300 instructions per `SEND`, because the compiler no longer
  inlined them. For the same reason every function of `poll.blood` that the shared code calls is `@cold`.
- **The ring sits in a `Vec` with one element,** because 0.0.30 cannot borrow the inside of an `Option` for writing.
- **`epoll` is level-triggered** for connections and edge-triggered for the listener. A busy slot that gets data is
  switched to wait for room instead, or it would wake the worker in each turn.
- **No option chooses the backend.** `bench/noring.c` forces the fallback as a container does. `blud.Io` is the group of
  services in `needs`, so a new one breaks no application.
- **Counting instructions** shows what `run.sh` cannot: `valgrind --tool=callgrind` runs the server with its ring, and
  `callgrind_control -z` and `-d` enclose a fixed number of requests. With one connection and one batch of 16 in flight it
  repeats to 0.05 per request.
- **Helpers sleep on a channel that holds one call,** not on the jobs. A worker calls once per turn, and a helper that takes
  a job while more are queued calls the next one.
- **The allocation that `/allocs` shows now and then** is no leak. The queues of `std`, the queue of the jobs and the pool of
  buffers double when more is in flight than ever before, so their number depends on the peak and not on the requests.
  `bench/accept` allows 64.

---

## Phase 10: robustness

The audit of `71e00cf` found no crash, no request smuggling, no way out of the directory and no header injection. What it
found is below, in short. 10a and 10b are being written at the same time, each in a worktree: where their orders say
more than this table, the orders count. 10c follows when both are in.

### 10a: limits and the life of a connection

| Problem | Decision |
|---|---|
| A steady upload is cut after `idle_secs` | Bytes of a body count as traffic. A head must still arrive whole within `idle_secs` |
| A client that reads a large reply from memory slowly is cut | Each part that it takes counts as traffic |
| Requests whose clients have given up fill the queue of the helpers | `Options.queue_secs`: what waited longer is not worked off. `Options.queue_max` in place of the fixed 1024 |
| Many slow clients can hold any amount of memory | `Options.max_buffered` per worker |
| A second server on the same port starts and silently takes a share of the connections | `serve` fails |
| A worker that ends early is not noticed while the others go on | It is reported |
| A step of the wall clock closes connections, or keeps them | Idle time runs on the monotonic clock, for one more clock read per turn at most |
| The default `idle_secs` of 60 equals the keep-alive time of common proxies, so both sides close at once | 75 |
| Running out of descriptors shows only under load | A warning that the application can print, when the limit does not cover `max_conns` |

**One thing to watch.** After `kill -9` the kernel frees a ring, and the port with it, some hundred ms late. With the check for
a second server a supervisor that restarts at once would now fail. So `EADDRINUSE` is tried again for up to a second.

### 10b: HTTP and the API

| Problem | Decision |
|---|---|
| `OPTIONS` on a path with other methods is 405, so an application cannot answer a CORS preflight | If a path lacks the method, a catch-all route that has it gets the request. That changes "Matching" above |
| `header` lets through `Content-Type`, `Connection` and `Date`, which then stand there twice | `Content-Type` and `Date` replace Blud's own, `Connection: close` closes |
| An empty line before a request, `http://host/path` and `OPTIONS *` are refused | They are accepted, as RFC 9112 asks |
| A request without a `Host`, or with two, is served | 400, if it costs at most 1% of the instructions |
| No `Range` for files | A single range. Several are answered with the whole file |
| Status lines without a reason, no redirect | Reasons for the usual codes, `Res.redirect` |
| A handler cannot be tested without a socket | `blud.answer(routes, raw, handler)` |

**Check for both.** `bench/check.sh`, with a new check for each fixed behaviour. **Stop rule.** A fix that costs an ordinary
request more than 1 ns in `bench/micro`, or 5 instructions under callgrind, goes back to the owner.

### 10c: what is left open

One short session, after the merge of 10a and 10b.

1. **Counters for refusals.** Blud answers 400, 404, 405, 413, 431 and 503 by itself, and nobody can see how often.
   `Worker.stats(w)` gives a `Stats` with `refused(code) -> u64`, one for the whole server: atomics that only a refusal
   touches. A handler reads it for its own `/metrics`. No hook: it would run application code, with its `needs`, in the
   event loop, and most often under an attack.
2. **IPv6.** `Options.addr6: Option<std.sys.Ipv6Addr> = .None`, which wins over `addr`, with `v6_only: .Some(false)`. So
   `Ipv6Addr.UNSPECIFIED` takes both families on one listener. `addr` stays, and no application changes.
3. **Documents.** README: "State" is from phase 8; `ulimit -n` against `max_conns`, workers and large files; a trap in a
   handler ends the process, so run Blud under a supervisor; the late port after `kill -9`; the client's address (below).

**Files.** `app.blood`, `res.blood`, `helper.blood`, README, CHANGELOG, `bench/accept`. **Check.** The counters rise by what
`bench/accept` provokes. `hello` on `::` answers on `127.0.0.1` and on `::1`. **Stop rule.** As above. If a listener for
both families costs an IPv4 request more than that, README says so and recommends `addr`.

---

## Phase 11: many connections

**Goal.** Beside many busy connections a new one, or one that was quiet, is served as soon as they are, and a request at 256
connections takes less CPU. The benchmark can compare two servers at an equal request rate.

### What is wrong

The ring is opened with `DEFER_TASKRUN`: the kernel puts polls and accepts off until the worker comes by, and one
`io_uring_enter` that waits for one completion then brings at most 20 of them. Counted on 6.18.44 with 200 ready sockets:

```text
200 ready, min_complete 1:  20 20 20 20 20 20 20 20 20 20      (the same with 0)
200 ready, min_complete 64: 64 64 64 8
```

The rest stands in a queue. But a connection that has just been answered is read again right after its `SEND`, without
going through that queue. So the busiest connections are served in every turn and make each turn longer, while everyone
else moves up by 20 per turn. A new connection stands in line twice, for its accept and for its first poll.

Probes: one worker on CPU 0, 256 connections that ask again at once, and beside them one new connection after another
with one request each. Three runs of 0.8 s, in the order they ran, with other work on the machine:

| | Connect to reply, median, ms | CPU ns per request |
|---|---|---|
| `71e00cf` on the ring | 0.3, 17.4, 22.5 | 5194, 3699, 4694 |
| `71e00cf` on `epoll` | 3.0, 1.7, 3.2 | 4799, 3870, 4776 |
| On the ring with the change below | 3.4, 3.0, 4.2 | 3639, 3267, 3887 |
| With it, a direct send in quiet turns and a read at the accept (phase 13) | 2.0, 1.8, 1.5 | 4093, 4032, 3403 |

In five earlier runs the first row gave 22 to 61 ms, and `pkg/http`, which reads in the same pattern, 23 and 20 ms in two.

### The change

After the wait, ask again without waiting, as often as the last turn was large. In `run` (`worker.blood`):

```blood
/// One wait brings at most this many polls and accepts: the kernel puts them off and runs 20 at a time.
priv const WAIT_STEP: u64 = 20
/// The waits of one turn after the first.
priv const WAITS_MAX: u64 = 16

// behind `submit_and_wait(1)` and its error check; `w.handled` counts the completions of the last turn
for _ in 0..std.num.min(w.handled / WAIT_STEP, WAITS_MAX) { let _ = w.ring[0].submit_and_wait(0) }
```

The table was measured with throwaway builds that hold the same loop. `bench/draft/waits.patch` is the clean form: it
applies to `71e00cf` with `patch -p1`, before phase 10, and passed `blood lint` and `bench/accept PORT`, but was not timed.
After a turn of under 20 completions nothing new happens, so a quiet server pays one addition
per completion. A backlog grows the next turn until the queue is empty each time. On `epoll` nothing changes: one wait
brings up to 512 events there.

Screen two forms, 8 rounds of 0.5 s at `3 256 1`: `handled` as above, and polls only, which are about half as many. Keep
the cheaper one. If a turn without extra waits brings more than 40 polls, this kernel has no such limit, and the worker
stops asking again.

| Alternative | Why not |
|---|---|
| `submit_and_wait(64)` | It lifts the limit to 64, and sleeps until 64 completions are there |
| Do not read after a `SEND` unless a poll came meanwhile | Fair (5 to 7 ms), but 5711 to 8319 ns per request where the old loop took 4257 to 7509 |
| The same only after turns with 16 polls or more | 4.3 to 4.9 ms, but 5641 to 6809 ns where the old loop took 3699 to 5194 |
| `epoll` above some number of connections | By the table the ring with the change is cheaper |
| A ring without `DEFER_TASKRUN` | `std.sys.Uring.open` sets the flags |

### The client

`bench/draft/load_rate.c` is a `bench/load.c` that runs and has everything here but `LOAD_CLOSE`:

- **`LOAD_RATE=N`**: requests per second over all threads, without pipelining. Arrivals are Poisson with a fixed seed per
  thread, so every server sees the same ones. An arrival takes the connection that has been free for longest. If none is
  free it waits, and its latency runs from the time it was **due**, so a stall of the server counts for everyone it held
  up. The client spins on `epoll_wait` with a timeout of 0 and does not wake late.
- **`LOAD_CLOSE=1`**, only with a rate: each request opens a connection, sends `Connection: close` and reads to the end.
  Latency includes `connect`.
- **Lag**: how late the client itself sent, counted from when the request was due and a connection free.
- **CPU time** comes from `clock_getcpuclockid(pid)` in nanoseconds, also without a rate. `/proc/PID/stat` counts in steps of
  10 ms, and a round of 0.7 s at 5000 requests per second has about five of them.
- **Steal**: what the host took from all CPUs meanwhile, from `/proc/stat`, in percent of one CPU.
- New in the line it prints: `p999_us`, `max_us`, `lag99_us`, `steal_pct`. It needs `-lm` now.

`bench/run.sh`: a load may have a fourth number, the rate: `"2 256 1 200000"`. `LOAD_ALSO="CONNS PATH [RATE [close]]"`,
and `ALSO_CPUS` pins that second client (default `CLIENT_CPUS`), because one that spins needs a CPU of its own. The
table gets p50, p99, p99.9 and steal. Below it, one line per contender and load says in how many rounds the rate was
missed by over 2%, or the p99 of the lag was over 200 us: such a row says nothing about latency.

### Commits

| # | Commit | Files |
|---|---|---|
| 1 | The client and the driver | `bench/load.c`, `bench/run.sh` |
| 2 | The extra waits | `src/worker.blood` |
| 3 | The numbers | `bench/RESULTS.md`, CHANGELOG, PROGRESS.md, README (the client's options) |

### Acceptance

`bench/check.sh` passes. Then, 14 rounds of 0.7 s with nothing else on the machine. `prev` is the end of phase 10:

| | Load | Contenders |
|---|---|---|
| A | `/`, `"3 16 1;3 64 1;3 256 1;3 64 16"` | `prev`, `blud`, `prev-again`, `blud-again` |
| B | `/`, `"2 256 1"` with `LOAD_ALSO="64 / 500 close"`, `CLIENT_CPUS=1-2`, `ALSO_CPUS=3` | `prev`, `blud`, `rival`, `blud` under `noring` |
| C | as B with `LOAD_ALSO="64 / 500"`: connections that are quiet most of the time | the same |
| D | two workers, server on 0-1, client on 2-3, `"2 64 1 200000;2 256 1 200000;2 256 1 400000"` | `prev`, `blud`, `blud-again`, `rival` with 2 shards |

**Stop rule and decisions:**

- Commit 2 stays if the median of `blud+` in B is at most half of `prev+`, **and** at no load of A are both medians of
  `blud` more than 5% above both of `prev`. Less CPU at 256 connections is expected, by 10% or more. If it does not come,
  the latency alone is reason enough.
- If 16 connections or depth 16 get dearer than that, raise `WAIT_STEP` to 32 once. Else drop commit 2 and keep commit 1.
- **D settles the p99 on two cores.** If the p99 of `blud` is not above that of `rival` at 200000 and at 400000, or the
  ranges overlap, the matter is closed. If it is above, try one thing: `submit_and_wait(0)` once 64 replies are queued in a
  turn, so that the first do not wait for its end. Keep it if the p99 falls by 20% and the CPU in A rises by under 3%.
- If a server misses 400000, or the lag spoils it, take the highest rate at which neither happens, for all contenders.

Then write into ARCHITECTURE.md, sections 1 and 3, what came out. Section 1 chose the I/O pattern with that limit in force.

---

## Phase 12: a second machine, and arm64

**Goal.** Know which results are this machine's, and whether Blud runs on arm64. Nothing here makes Blud faster, so it gets
one session and at most five runs.

**What reading found** (Blood at `c28f090`, Blud at `a43af16`):

- **0.0.30 is published for Linux on arm64:** `SHA256SUMS.txt` of the release lists `blood-0.0.30-linux-arm64.tar.gz`, it
  downloads, and `tools/install/install.sh` picks it for `Linux aarch64`. So the install step of `ci.yml` serves both. It
  wants Clang 18 and a CPU like Graviton2 (`armv8.2-a`, LSE, dot product). Blood builds it on x86-64 and tries it under
  QEMU only (`docs/targets.md`), so nobody is known to have run its io_uring there.
- **Blud needs no change that reading shows.** `blood build bench_app.main --release --target linux-arm64 --emit ir` passes, for
  v0.2.0 too. `std` has both forms of what differs: `accept4` 242, futex 98, the layouts of `epoll_event` and `stat`. The io_uring
  numbers 425 to 427 and the ring's layout are the same. `bench/*.c` has nothing of x86.
- **Two things can still differ.** arm64 orders memory more weakly: `helpers` and `stop` are the modes that would show it. And
  `bitmask()` of a `u8x32` has no instruction there: the loop body of `line_end` is 22 instructions for 32 bytes, 6 on x86-64
  (clang 18). So the head parser is expected to cost more, unmeasured.
- **The runners have 2 CPUs,** as the repository is private: `ubuntu-24.04` and `ubuntu-24.04-arm` (GitHub's changelog, 29 January
  2026; its minutes count against the allowance too). So the server gets CPU 0 and the client CPU 1, and table B of phase 11
  cannot run: a client with a rate spins and needs a CPU of its own. The `busy` lines of `bench/check.sh` stand in for it.

### Steps

1. **First, and alone in a commit: CI is red on `a43af16`** (`stop-epoll`: exit after 0.007 s instead of 10). `port_free` listens
   for a moment without `SO_REUSEPORT`. On a busy machine both connections of `half_sent` land on that listener and are reset when
   it closes, and the server then has none. Reproduced with 300 ms behind the first `listen` (`strace -e inject`): the same
   0.007 s. In `bench/accept/stop.py`, `Server.ready` must not trust a connect, only a reply:

   ```python
   try:
       with dial(self.port) as s:
           s.sendall(GET)
           if s.recv(4096):
               return self
   except OSError:
       pass
   time.sleep(0.01)
   ```

   `src/` stays: a client that connects in that moment gets a reset where it would have been refused just before.
2. `bench/run.sh`, the line with the machine: `$(lscpu | sed -n 's/^ *Model name: *//p' | head -1)` in place of the `grep` in
   `/proc/cpuinfo`, which has no such line on arm64.
3. `bench/waits.c`, from `/tmp/blud/owner10/tw.c`, laid out like the other C files, with its use in a comment on top. If that file is
   gone: N socket pairs, a multishot `POLL_ADD` on each in a ring with `SINGLE_ISSUER | DEFER_TASKRUN`, one byte written to
   each, then print how many completions every `io_uring_enter(min_complete)` adds until all N are there.
4. `.github/workflows/bench.yml`:

   ```yaml
   name: bench
   # Runs when this file changes on main, or by hand, and not on other commits: a run takes some 20 minutes of the
   # account's allowance. To measure again, raise RUN and push.
   on:
     push:
       branches: [main]
       paths: [.github/workflows/bench.yml]
     workflow_dispatch:
   permissions:
     contents: read
   concurrency:
     group: bench
     cancel-in-progress: true
   env:
     RUN: 1
     BASE: b9a4b79fca1af03c23554272390b2f803d050a7de70941c725704377144680ca # v0.2.0
   jobs:
     bench:
       strategy:
         fail-fast: false
         matrix:
           os: [ubuntu-24.04, ubuntu-24.04-arm]
       runs-on: ${{ matrix.os }}
       timeout-minutes: 15
   ```

   The steps: `actions/checkout` as in `ci.yml`, plus `fetch-depth: 0`. "Install Blood 0.0.30" copied from `ci.yml`. Then, each
   with `if: ${{ !cancelled() }}`, so that one failure does not hide the rest:

   ```sh
   # Machine
   uname -a; lscpu; clang --version
   # Check, with `&& runner.arch == 'ARM64'` in its `if`: ci.yml has x86-64
   bench/check.sh
   # Build
   mkdir -p /tmp/blud && git worktree add --detach /tmp/blud/base "$BASE"
   (cd /tmp/blud/base && blood build bench_app.main --release -o /tmp/blud/app_base)
   blood build bench_app.main --release -o /tmp/blud/app
   bench/rival/stage.sh /tmp/blood /tmp/blud/rival
   bench/micro/build.sh /tmp/blud/micro
   cc -O2 -Wall -o /tmp/blud/waits bench/waits.c && cc -O2 -Wall -o /tmp/blud/noring bench/noring.c
   # Kernel and parser
   for min in 0 1 64; do /tmp/blud/waits 200 $min; done
   printf 'Host: localhost\nUser-Agent: load\nAccept: */*\n' > /tmp/blud/short.txt
   for h in /tmp/blud/short.txt bench/headers.txt; do /tmp/blud/micro $h /users/42/posts/7; done
   # Benchmark: 5 contenders, 4 loads, 14 rounds, about 1.3 s each, so 6 minutes
   SERVER_CPUS=0 CLIENT_CPUS=1 bench/run.sh 14 0.7 "1 16 1;1 64 1;1 256 1;1 64 16" \
     "base=/tmp/blud/app_base %P 1" "blud=/tmp/blud/app %P 1" "blud-again=/tmp/blud/app %P 1" \
     "rival=/tmp/blud/rival %P" "noring=/tmp/blud/noring /tmp/blud/app %P 1"
   ```

   If the arm64 image has no Clang 18, the install step gets `command -v clang-18 || sudo apt-get install -y clang-18`.
5. Before the push: every command of step 4 once on this machine, with 1 round. `bench/check.sh` and the rounds not while phase 13
   measures. The coordinator pushes and reads the result with `gh run view ID --log`.
6. `bench/RESULTS.md`: a heading of its own for each runner, with its `lscpu`, never in one table with this machine. README: arm64
   in "State" and "Toolchain", with what ran there.

**Acceptance.** CI is green. The x86-64 log has the counts per wait, `micro` and the table. The arm64 log has the same and
`all passed` from `bench/check.sh`. Each job ends within 15 minutes.

**What the numbers decide.** The coder writes them down, the owner decides: a kernel that brings more than 20 completions per wait
(then `WAIT_STEP` only costs there), `noring` 10% cheaper than the ring at two loads, `blud` not cheaper than `base` or `rival`,
or a large share of the long headers in the cost per request on arm64 (then a scanner with 16-byte vectors is a phase).

**Stop rule.** Five runs in all. If the medians of `blud` and `blud-again` differ by over 25% at two loads, the runner is good for
the checks only: write that down. If arm64 fails for one reason, fix it. For a second one, or for a fault in `std`, take the arm64
job out, and arm64 goes to "Not planned" with the log's words. An arm64 job that does not start within 15 minutes
counts as such a reason (waiting costs nothing).

---

## Phase 13: quiet servers and short connections

**Goal.** No system call without a use where few connections are active, and one wait for a connection with one request.

Counted with `strace` on one worker, 200 requests one after another, per request. The right column is a throwaway build with the
changes below. It passed `plain` (ring and `epoll`), `helpers`, `limits` and `files`, and was **not timed**:

| | `a43af16` | With both changes |
|---|---|---|
| Lasting connection, ring | 2 `io_uring_enter`, 2 `recvfrom` | 1 `io_uring_enter`, 1 `recvfrom`, 1 `sendto` |
| `Connection: close`, ring | 4 `io_uring_enter`, 1 `recvfrom`, 1 `close` | 1 `io_uring_enter`, 1 `recvfrom`, 1 `sendto`, 1 `close` |
| `Connection: close`, `epoll` | 1.0 `epoll_wait`, 1.0 `accept4`, 5 others | 0.3 `epoll_wait`, 1.2 `accept4`, 5 others |

Timed earlier, in a screening with one connection: 18171 ns as it is, 15968 to 16775 in three variants.

The read after a `SEND` stays on a busy server: there it finds the next request (37 of 1037 reads were empty, phase 6).

### Commit 1: the client, a check, and room in `worker.blood`

- `bench/run.sh`: a load takes `close` as a fifth word, `"1 64 1 5000 close"`, and sets `LOAD_CLOSE=1` for the first client, as
  `LOAD_ALSO` does for the second. Without a rate that is an error.
- `bench/accept/basic.py`, `check_end_with_request`: 20 times, on a new connection and on one that has answered a request 20 ms
  ago, `send(GET, MSG_MORE)` and then `shutdown(SHUT_WR)`, which puts the request and the end into one segment. The reply comes,
  then the end within a second. (Without `hup` below the second kind fails, tried.)
- `worker.blood` has 399 lines. `read_some`, `pump`, `pump_once` and `settle`, everything from there to its end, move unchanged to
  a new `src/pump.blood` (`/// Reading a connection, answering what it sent and sending that.`). That leaves 266 and 135 lines, and
  the binary has the same 155256 instructions. Commit it before anything else changes.

### Commit 2: a quiet turn sends at once

After a turn of at most two completions, a reply goes out with `send`, and nothing is read after it. That is safe under two
conditions. The last read was shorter than asked, so the socket was empty and later bytes are a new event. And no event has told
of the client's end: data and end can come in one event, and nothing repeats it.

- `conn.blood`: a field `hup: bool = false`, "The client has shut its side, or the connection is broken: no later event may say so
  again", reset in `close_slot`.
- `worker.blood`:

  ```blood
  /// After a turn of at most this many completions a reply is sent at once and not through the ring.
  priv const QUIET: u64 = 2
  /// `POLLRDHUP`, `POLLHUP` and `POLLERR`.
  priv const POLL_END: i32 = 0x2018

  // `polled`, before `busy` is looked at
  if result > 0 && (result & POLL_END) != 0 { w.conns[slot].hup = true }
  // `run`, in the branch `op >= OP_ACCEPT`: a timer is no sign of work
  if op == OP_TIMER { handled -= 1 }
  ```

  Without the last line the timers that `late` queues after a silence count as work, and the server stays on the ring (seen).
- `pump.blood`: in `settle` the condition becomes `w.ring.is_empty() || w.handled <= QUIET || w.res.part.fd != NO_FILE`.
  `pump` loses its test of `ring.is_empty() && !ready`, which `pump_once` now does, with a local `drained = false`:

  ```blood
  let from = w.rx.len()
  let got = read_some(w.conns, slot, mut w.rx)
  ...
  reads += 1
  drained = w.rx.len() - from < RECV_MAX
  ...
  // the end of `pump_once`
  let file = settle(mut w, slot, had, reads > 0 && !had, last, eof)
  // `epoll` is level-triggered. On the ring a short read took all there was, except for an end that came along.
  if !ready && (w.ring.is_empty() || (drained && !w.conns[slot].hup)) { return .None }
  file
  ```

### Commit 3: a new connection is read before it is polled

`accepted` (`accept.blood`) gets `handle`, needs `Io`, and calls this where it calls `arm_poll` today:

```blood
/// Reads a new connection before it is polled, because its request is usually here: one that ends with its
/// reply never needs a poll. On `epoll` the registration comes first, as `await_room` only changes it.
priv fn greet(mut w: Loop, slot: u64, handle: (Req, mut Res) -> ()) needs { Io } {
    if w.ring.is_empty() {
        arm_poll(mut w, slot)
        if !w.conns[slot].armed { return }
    }
    pump(mut w, slot, handle)
    // A busy one gets its poll when the reply is out, see `sent`.
    if w.conns[slot].fd is .Some(_) && !w.conns[slot].armed && !w.conns[slot].busy { arm_poll(mut w, slot) }
}
```

`start_close` already closes an unarmed slot without a cancel. A poll that is armed after the read reports at once what came in
between, the end included.

### Acceptance

1. `bench/check.sh` passes, `worker.blood` has under 300 lines.
2. `strace -f -c -p PID` over 1000 requests shows the right column above, for the ring within 0.05. Ask for two seconds first: for up
   to a second after a silence `late` queues a timer, which costs one more wait per request. That stays.
3. Callgrind as in "From phases 8 and 9", `GET /` at depth 16: each commit at most 5 instructions more per request.
4. Nothing else on the machine, 14 rounds of 0.7 s. `prev` is `a43af16`, `one` commit 2, `two` commit 3:

| | Loads | Contenders |
|---|---|---|
| Q | `"1 1 1;3 64 1 20000"` | `prev`, `one`, `two`, `prev-again`, `two-again`, `rival`, `noring` (`two` on `epoll`) |
| S | `"1 64 1 5000 close;1 64 1 10000 close"` | the same |
| A | `"3 16 1;3 64 1;3 256 1;3 64 16"` | `prev`, `one`, `two`, `prev-again`, `two-again` |

**Stop rules,** by the medians of CPU per request:

- Commit 2 stays if `one` is at least 8% below both `prev` at both loads of Q.
- Commit 3 stays if `two` is at least 15% below both `prev` at 5000 connections a second. At 10000 a row with a missed rate does not
  count.
- A commit goes if it is over 5% above both `prev` at a load of A. Run that load again with 40 rounds first (phase 11b: such a gap did
  not come back). If 16 connections are dearer because of commit 2, try one thing: send at once only for the first two completions
  of the turn as well, with a field that the loop sets before each completion.
- Commit 1 stays in any case.

Then RESULTS.md, CHANGELOG and PROGRESS.md. The owner changes "Pattern" and "Waiting" in ARCHITECTURE.md, section 3.

---

## Phases 14 to 17: outline

Each is for one coder and one session. The owner details a phase when the one before it is done.

### Phase 14: connections spread evenly over the workers

**Goal.** When a pool has connected, no worker has more than one connection above another.

**How.** `Port` gets the number of connections of its worker as an atomic. A worker that accepts reads those of the others. If
one has at least two fewer, the descriptor goes there, through that worker's `Port` and its wake. Only an accept pays, and
most of it only when a connection moves. One listener for all workers would be simpler, but it is no more even than the
hash: with 16 connections on 4 rings the busiest had 1.75 and 1.50 times its share (C, 60 sets each).

**Files.** `accept.blood`, `helper.blood`, `app.blood`, `bench/accept`. **Check.** Counted through `/worker`, 16 connections on 4
workers are 4 each in 9 of 10 sets, on the ring and on `epoll`. Two workers with 16 connections: p99 at 60% of the
capacity, and the highest rate that is held, against `prev`. **Stop rule.** Drop it if neither improves by 10%, or if a short
connection costs over 3% more.

### Phase 16: a Unix socket behind a proxy

**Goal.** Less kernel work per request where a proxy on the same machine does TLS. One request and its reply took 2312 to
2942 ns of CPU over loopback and 886 to 1280 over a Unix socket, both ends together and without a wait (C, three runs). A
request costs the server about 3800 ns, so 15 to 20% is expected there, unmeasured, and the proxy saves as well.

**How.** `Options.unix: Option<..>` with the path, and `std.sys.Unix` joins `blud.Io`. All workers share one listener, so the
spreading of phase 14 is needed first. **Files.** `app.blood`, `accept.blood`, `bench/load.c`, `bench/accept`, README.
**Check.** The accept modes `plain`, `helpers` and `stop` also pass over it. **Stop rule.** Screen with `bench/probe.c` before any
Blood is written, and stop if the server saves less than 12% at 16 or at 64 connections.

### Phase 17: bursts of blocking jobs

**Goal.** The tail of phase 8 for handlers that block, with the CPU of phase 9 for those that do not.

**How.** Helpers note how long handlers take. While recent ones took over 50 us, a worker calls one helper per job: those jobs
cost a context switch each in any case. Otherwise one call per turn, as now. **Files.** `helper.blood`, and a client for bursts
in `bench/`. **Check and stop rule.** 32 `/slow/5` at once beside a saturated `/`: the p90 is back under 6.7 ms, and `/pass` with
4 and with 16 helpers stays within 3%. Else drop it.

### Phase 15: replies in parts

**Goal.** A reply whose end is not known yet: server-sent events, the tokens of a language model, an export larger than
memory. An application that needs one cannot use Blud today, and no proxy can add it. `pkg/http` has it.

**How.** `Res.stream(code, content_type)` sends the head with `chunked` and gives a `Stream`, a linear value that any thread may
keep, with `send(bytes) -> bool` and `end()`. What is sent goes to the worker as the reply of a helper does, through its
`Port`. To the event loop the slot is busy, as when it waits for a helper, so nothing changes on the path of an ordinary
request, and no stream needs a thread. Open until the details: how much may be queued before `send` says no (within
`max_buffered` of 10a), how a sender in a helper waits for a slow client, how a client that leaves is noticed while
nothing is sent, and one wake for a message to many streams.

**Files.** `stream.blood` (new), `helper.blood`, `worker.blood`, `conn.blood`, `bench/app`, `bench/accept`, `examples/`, README.
**Check.** 1000 streams get 1000 messages each, whole and in order. A client that leaves frees its slot within a second. A
slow one is cut and disturbs nobody. `/allocs` stays flat. SIGTERM ends them. **Stop rule.** `/` takes at most 2 more
instructions per request under callgrind. If that cannot be held, a stream lives in a helper's handler and takes its thread.

---

## Not planned, and what would change that

| What | Why not | What would change it |
|---|---|---|
| The client's address | `std.sys.Net` has no call for it. `std.os.peer_addr` knows IPv4 only and needs `Ffi`, which every application would have to allow. Behind a proxy the address is the proxy's anyway, and `req.header("x-forwarded-for")` has the client's | A call in `std.sys.Net`. Not an extra package before someone asks |
| Multipart forms | They can be parsed from `req.body()`, and a server without forms should not carry it. Nothing in `pkg` does it either | An application that needs it: then a package of its own |
| WebSocket | Frames, masks and a second direction are a protocol of their own. Streams and a `POST` cover most of it | An application that needs it, after phase 15 |
| TLS, HTTP/2, compression on the fly | A proxy in front does all three. Phase 16 makes it cheaper | An application that cannot have a proxy |
| Middleware as a feature | A function called before the `match` is one already, and the compiler can inline it | A case that this cannot express |
| The route table and the `match` generated by `@derive` | A deriver sees its target, the trait and the types they name, not the functions of a module (tried), and a function takes no attribute of its own. An enum whose variants carry the patterns would work, but it is comfort: walking the routes takes about 30 of the 425 ns of a request at depth 16 | Reflection over a module in Blood, or a user who mixes up route ids |
| Looking for the end of an unfinished head only in the new bytes | A scan covers 16 KiB at most, about 2 us by the micro benchmark (computed), and the packet that causes it costs the kernel about as much. It would need a field per connection and a second scanner | A load in which it shows |
| Files that are not in the page cache | On this disk they delayed `/` by about a millisecond more than a warm file. `std.sys.advise_file` with `.WillNeed`, from a helper before the reply, would be the cheapest way out | A disk on which `/` beside a cold file has a p99 over 10 ms |
| Large bodies from memory without a copy | Sending them by reference saved 7 to 13% at 100 and 250 KB in C (6 rounds), because the kernel still copies | `SEND_ZC` in `std.sys.Uring` |
| The I/O pattern once more | Two searches in C (phases 0 and 6) found nothing 10% better. Both ran in a closed loop and with the limit of phase 11 | `mshot` or `park` wins at an equal rate |

---

## Benchmark plan

One driver, one client, both in the repository: `bench/run.sh` and `bench/load.c`. `app_prev` is the binary of the last
phase, built before the change.

```sh
mkdir -p /tmp/blud
cc -O2 -o /tmp/blud/probe bench/probe.c
blood build bench_app.main --release -o /tmp/blud/app
bench/rival/stage.sh /tmp/blood /tmp/blud/rival
LOAD_PATH=/ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" \
    "floor=/tmp/blud/probe reread %P" "blud=/tmp/blud/app %P 1" "blud-again=/tmp/blud/app %P 1" \
    "prev=/tmp/blud/app_prev %P 1" "rival=/tmp/blud/rival %P"
```

- **Same everything.** Every round starts each server fresh, pinned to CPU 0, and drives it with the same client
  on CPUs 1-3, same path, same connections, same pipeline depth. Contenders alternate within a round. With two workers:
  server on CPUs 0-1, client on 2-3, two client threads.
- **Loads** are `THREADS CONNECTIONS PIPELINE`, from phase 11 on with the requests per second as an optional fourth
  number. Without it the client asks again at once: that measures capacity. Compare latency at an equal rate only.
  Depth 1 at 16, 64 and 256 connections measures the kernel plus us. Depth 16 measures mostly us.
- **Same bytes.** `reply_bytes` must match between `blud` and `rival`, except for the padded length of `json_of` and
  `write` (at most 9 bytes).
- **Same build.** Same compiler, `BLOOD_CPU` and optimization flags for both Blood servers.
- **Same backend.** Check once per session that both servers hold an `anon_inode:[io_uring]` in `/proc/PID/fd`.
- **Report** median [min-max] CPU ns per request, requests per second, p99, and the machine line the driver
  prints. A claim of "faster" needs 14 rounds and a median gap wider than the one between `blud` and `blud-again`.
- **`floor`** is a C server with our socket pattern, no parsing and a fixed 103-byte reply. It is a reference for the
  kernel's cost on `/`, not a contender.
