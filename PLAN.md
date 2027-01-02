# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phase 16 is specified for coding. 14 and 15 have a goal, files, a check and a stop rule.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index. A "screening" number has fewer than
14 rounds: it gives a direction, and nobody quotes it as a result.

| Phase | What | State |
|---|---|---|
| 0 to 9 | Everything in v0.2.0, and a cheaper hand-over to helpers | done |
| 10 | Robustness: 10a limits, 10b HTTP and the API, 10c what is left open | done |
| 11 | Many connections: nobody waits behind the busy ones, and a client with a fixed rate | done |
| 12 | A second machine, and arm64 | done |
| 13 | Quiet servers and short connections | stopped by its rules |
| 18 | The busy loop: whose turn it is, and no read that finds nothing | done |
| 16 | A Unix socket behind a proxy | specified, next |
| 14 | Connections spread evenly over the workers | outline |
| 15 | Replies in parts: streams and server-sent events | outline, only when an application needs it |
| 17 | Bursts of blocking jobs | dropped, see "Not planned" |

The rows are in the order of work. The numbers stay, because other documents use them.

### Why this order

On GitHub's runners Blud takes 5 to 14% less CPU than `pkg/http` with one request per connection, 11 and 14% at 60% of
the capacity, 18 and 25% at depth 16, and since phase 18 its p99 is lower at each of these loads. Three quarters of a
request are the kernel's TCP, and 3 to 5% are ours (ARCHITECTURE.md, section 1). By what a weakness costs an
application:

| # | Weakness | Real? | Phase |
|---|---|---|---|
| 1 | Three quarters of a request are TCP over loopback, also where the client is a proxy on the same machine | **Real.** The only large piece of CPU left. In C a Unix socket takes 46 to 63% less | 16 |
| 2 | With 16 connections on 4 workers the busiest has 1.5 times its share at the median, and 2 times in one set of ten | **Real** behind a proxy with a small pool. The busiest worker bounds the throughput. Fewer workers help too | 14 |
| 3 | The busy tables of the runners measure their client, at one request per connection | **Real.** It had 0.98 to 1.00 cores beside Blud. Phase 16 gives it two CPUs of their own | 16 |
| 4 | On a quiet server the ring costs up to 14% more than `epoll`, at 60% of the capacity 1 to 4% | **Real.** Phase 13 won back too little | none |
| 5 | At depth 16 the p99 is 4 and 13% higher since phase 18 | **Real,** and still a third below that of `pkg/http`. The price of taking turns | none |
| 6 | A burst of blocking jobs has a longer tail since phase 9: the p90 of a 5 ms job is 7.2 to 7.6 ms, before 6.3 to 6.5 | **Real** and small: both workers were saturated | none |
| 7 | A file that is not in the page cache blocks its worker | **Depends on the disk.** Here `/` beside a cold file of 200 MB took 2.6 and 3.3 ms at worst, beside a warm one 2.1 and 2.3 | none |
| 8 | An unfinished head is scanned again at each read | **Artefact,** see "Not planned" | none |

**From here on.** 16 comes before 14: it makes requests cheaper, 14 only spreads them, and 16 can do without 14. 15 makes
nothing faster, and optimization is the principle, so nobody starts it before an application asks. The coordinator
prepares v0.3.0 from phases 9 to 11 and 18 as soon as CI is green, without waiting for 16.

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

## Phases 12 and 13: done

Numbers in bench/RESULTS.md, the original text at `607dc7a:PLAN.md`. What still counts:

- **Blud runs on arm64,** and GitHub's two runners (x86-64 and arm64) repeat a binary's median to 1.5% or less. Small
  differences are decided there. Their CPU model changes from run to run, and so does the number of CPUs (2, and 4 in
  phase 18), so numbers compare inside one run only.
- **Phase 13 missed its rules and is out** (`4aa0a62`, `4a7e8c9`). It took one empty `recvfrom` and one
  `io_uring_enter` from each request of a quiet server. That gives the price of the two together: 0.9 to 1.1 us on the
  EPYC 9V74, 0.4 us at 20000 requests a second and nothing with one connection on the Neoverse-N2.
- On those quiet loads `epoll` is 13 to 14% cheaper than the ring on x86-64 and 2 to 5% on arm64. On busy ones the ring
  is level on x86-64 and 3 to 6% cheaper on arm64, and 0 to 12% cheaper at depth 16. So the ring stays: busy loads
  weigh most.

---

## Phase 18: done

The busy loop reads only what an event reported. Numbers in bench/RESULTS.md, "Phase 18", the rule and its reasons in
ARCHITECTURE.md, section 3, the original text at `82020fc:PLAN.md`. What still counts:

- **The rule is two flags.** `Conn.owed` says that the socket may hold something that no later event reports, `Conn.hup`
  that the client has shut its side. Each build with one of their conditions left out hung within 20 s under
  `bench/stress.cc`. Run that after every change to the event loop.
- **It rests on two facts:** a `recv` shorter than `RECV_MAX` has emptied the socket, and the extra waits of phase 11
  bring every connection that has something in each turn. Who touches one of them has to look at the other.
- **The extra waits go by polls and accepts,** not by all completions. A wait that submits brings 40 of them, each
  other one 20.
- **`order`** (`fd252f6`), which reads the connections just answered at the end of the turn, had the same p99 and saved
  no CPU.
- **The client was full** at one request per connection, so those loads compare the servers less than depth 16 and 60%
  of the capacity do. On the x86-64 runner CPU 1 may also be the second thread of the server's core: it has 4 CPUs
  with 2 threads per core, and which belong together is not in the log. Phase 16 measures with a client on two other CPUs.
- **Closed:** what v0.2.0 was cheaper by, 1 to 3% at depth 16. About half of it is phase 11.
- **`std.sys.Uring` cannot** (`uring_open_with_entries` and the `push_` functions): `SQPOLL` and every other setup flag,
  registered descriptors, buffers or ring, `SEND` without a completion, linked entries, a one-shot poll on a socket,
  multishot accept, a larger SQ. Socket options need `Ffi`. And `submit_and_wait` for more than one completion is out
  because one client that does not read would hold up all others.

---

## Phase 16: a Unix socket behind a proxy

**Goal.** Less CPU per request where a proxy on the same machine does TLS, which is how one gets TLS here. In C the
server takes 57 to 63% less over the socket than over loopback TCP on the x86-64 runner and 46 to 54% on arm64
(`bench/probe.c`, `reread`; RESULTS.md, phase 18). The stop rule of the outline asked for 20%. What Blud and the proxy
save is unmeasured.

**It works as described here.** A prototype passes `blood check` and `blood lint`, and over the socket `bench/accept`
with `plain`, `workers`, `helpers`, `stop`, `bursts` and `files` on the ring, and with `plain`, `workers`, `stop` and
`bursts` on `epoll`. `bench/stress.cc` checked 175,000 replies on 8000 connections on both without a fault. nginx 1.24.0
and Caddy 2.6.2 kept one connection to it for 2000 requests, and nginx carried on after a restart of Blud. On TCP it
takes as many instructions as before (at depth 16 828 a request, before 828, at depth 1 2276, before 2295, 8 connections).
**Its speed is not measured.** It is in `/tmp/blud/owner16/unix.patch`, which applies to `254029f` with `patch -p1`. If
that is gone, the text below is enough.

### Decisions

| Question | Decision | Why |
|---|---|---|
| The option | `pub unix: Option<str> = .None` and `pub unix_mode: u32 = 0o666` in `Options`. It loses `@derive(Copy)`, because `str` is not `Copy` | A third `serve` function for a path would double the two there are. Who copied an `Options` now writes `.clone()` |
| With `addr` and `port` | Either, or: `unix` wins, and the others are not used | Both would be a second kind of listener in each worker, its own accepts and a second end of a drain. Nobody asked. `curl --unix-socket` does a health check |
| The mode | 0666, whatever the `umask` is, with `std.sys.Unix.listen_with_mode` | The proxy runs as another user, and to connect needs the right to write. 127.0.0.1 is open to all local users too. Who wants less sets 0600 or 0660, or closes the directory |
| A file left by a killed server | Connect. If that is refused **and** the file is a socket, remove it and bind | To connect to an ordinary file or a directory is refused as well (tried), and those must stay |
| A second server on the path | `EADDRINUSE` after a second of trying, as on a port | A server killed with `-9` holds its listener on the ring for a moment longer |
| The end | At the first signal `serve` removes the file, lets go of its own listener and only then tells the workers to drain | Nobody new can come, who waits is still answered, and a new server can start while the old one drains. The other way round the old server would remove the file of the new one |
| Several workers | One listener in a `std.sync.Shared<std.os.Fd>`, one accept in flight for each worker. 32 as today for one worker, and on ports | `SO_REUSEPORT` is for ports, and `std` has no `dup`. With 32 accepts each, one worker got all of 16 connections |
| The read rule of phase 18 | Stays as it is | A short read emptied a Unix socket in 3000 of 3000 random cases. Two exceptions, below |
| The fallback | The same code. `accept_nonblocking` of `std.sys.Net` takes Unix listeners | On `epoll` each new connection wakes all workers. Only connects pay for that |
| `needs` | `std.sys.Unix` goes into the `needs` of `serve` and `serve_with`, not into `blud.Io` | It is not `shareable`, so a worker thread may not have it (tried: refused). Workers do not need it |

**What it costs existing applications.** Nothing for a `main` with `provide { std.sys.Host, std.sys.Threads.Live }`:
`Host` has the layer, `caps` stay, and both examples compile unchanged. A function of the application's own that calls
`serve` and lists its `needs` gets `std.sys.Unix` added. That and the lost `Copy` go into CHANGELOG.md.

### The code

`src/listen.blood` (new) takes `bind_all` and `close_listeners` out of `app.blood`, which is at its limit of lines:

```blood
/// The file of the Unix socket, and a reference to its listener: while that is held the path answers, and no
/// other server takes the file for one that was left behind.
priv linear struct Door {
    path: str
    listener: std.sync.Shared<std.os.Fd>
}

/// Removes the socket file, and then lets go of the listener. Who waits to be accepted still is, and nobody
/// new can connect.
priv fn close_door(move door: Option<Door>) needs { std.sys.Fs, std.sys.Net } {
    if move door is .Some(d) {
        let Door { path, listener } = move d
        let _ = (try std.sys.Fs.remove(path)).is_ok()
        release_listener(move listener)
    }
}

/// Whether `path` is a socket on which nobody listens, as a killed server leaves it. To connect to any other
/// file fails the same way, so the kind decides too.
priv fn left_behind(path: str, e: std.sys.IoError) -> bool needs { std.sys.Fs } {
    let refused = match e.kind { .Other { code } => code == std.os.ECONNREFUSED, _ => false }
    if !refused { return false }
    match (try std.sys.Fs.stat(path)) { .Ok(st) => (st.mode & 0xf000) == 0xc000, .Err(_) => false }
}

priv fn bind_unix(path: str, mode: u32) -> std.os.Fd
    needs { std.sys.Unix, std.sys.Fs, std.sys.Net, std.sys.Clock } fails { std.sys.IoError }
{
    for _ in 0..40 {
        match (try std.sys.Unix.connect(path)) {
            .Ok(fd) => std.sys.Net.close_quiet(move fd)
            .Err(e) => {
                if left_behind(path, e) { std.sys.Fs.remove(path)? }
                break
            }
        }
        std.sys.Clock.sleep(std.time.millis(25))
    }
    std.sys.Unix.listen_with_mode(path, 4096, mode)?
}
```

- `bind_all(options, workers) -> (Vec<std.sync.Shared<std.os.Fd>>, Option<Door>)`. For a path it shares one listener
  `workers` times. For a port each has its own, so there is one type and one path through the code.
  `release_listener` is `Shared.release_with` and `close_quiet`.
- `Worker.listener` and `Loop.listener` become that `Shared`. The borrow goes through `Shared.with`, in functions of
  their own where the loop is changed meanwhile: `push_accept(mut ring, l) -> bool` in `accept.blood`, `watch(mut poller,
  l)` in `poll.blood` and `open_ring(l)` in `worker.blood`. None of this is on the path of a request.
- `Loop.accepts: u32` replaces the local of `run`, and `ACCEPTS` in `arm_accept` and the test for `tick`:
  `if epoll || (options.unix is .Some(_) && options.workers > 1) { 1 } else { ACCEPTS }`.
- `attend` gets `mut door: Option<Door>` and says `close_door(std.mem.replace(mut door, .None))` right before
  `tell(ports, DRAIN)`. `serve_with` calls `close_door(move door)` behind `attend`, for a start that failed, and where
  opening the signals fails.
- `tune_tcp` stays. A Unix socket refuses `TCP_NODELAY` with `EOPNOTSUPP`, which `std` ignores, once per worker.
- `bench/app` and `bench/rival` (one shard) take a path where they take the port: an argument with a `/`. `pkg/http`
  serves a Unix listener through `serve_on` unchanged (tried).

**To know.**

- The address of the listener as the kernel shows it (`ss -lx`) is that of the staging file, `.bsXXXXXXXX/s` in the same
  directory: `std` binds there and renames. So Blud's user must be able to write to the directory, whose path may have 93
  bytes and the socket's 107.
- A full backlog (4096, or `net.core.somaxconn` if that is less) does not make a proxy wait, as on TCP: its
  non-blocking `connect` fails at once with `EAGAIN` (tried in Python). For nginx that should be a 502 (not tried).
- A short read does not mean an empty socket behind an urgent byte, as on TCP, and behind a message that carries
  descriptors (`SCM_RIGHTS`). No HTTP client sends either, only its own connection waits, and the kernel closes such
  descriptors. Both go into "Known limits" of PROGRESS.md, in place of "is not checked".
- `POLLRDHUP` and `POLLHUP` come as on TCP when the client shuts its side or leaves. If it leaves with a reply unread,
  `recv` fails with `ECONNRESET`. Nothing changes in `polled`.
- Two servers that start at the same instant over a file left behind can both get through, and the first is then
  without a path. The same window exists on a port.
- How even one accept each is, on the ring (30 sets; the busiest worker over its share, median and 9 of 10 sets):
  connections 1 ms apart 1.0 and 1.0, in a burst 1.4 and 1.8 for 16 connections on 2 workers, 2.0 and 3.0 for 16 on 4,
  1.4 and 2.0 for 64 on 4. On `epoll` 1.25 to 2.75 at the median. Phase 14 is for that.

| Alternative | Why not |
|---|---|
| One socket per worker, `app.0.sock` and so on, for the proxy to choose | Even, and 32 accepts each. But the proxy's configuration then depends on the number of workers. An application can have it with one process for each |
| A `flock` beside the socket in place of the connect | One more file, and a server without the lock is not noticed |
| `unix_listen` and then `chmod` | For a moment the file has the wrong mode |
| The file's inode remembered, and the file removed only if it is still ours | Nobody takes the path while the server listens, except by hand |
| Sockets from systemd, and names without a file (`@name`) | `std` can neither take over a descriptor without `Ffi` nor bind such a name |

### Commits

| # | Commit | Files |
|---|---|---|
| 1 | The socket | `src/listen.blood` (new), `app.blood`, `accept.blood`, `poll.blood`, `worker.blood`, `bench/app/main.blood` |
| 2 | The checks over it | `bench/accept/client.py`, `stop.py`, `bursts.py`, `unix.py` (new), `__main__.py`, `bench/check.sh`, `bench/stress.cc` |
| 3 | The runners | `bench/rival/main.blood`, `bench/nginx.conf` (new), `.github/workflows/bench.yml` |
| 4 | The documents | README.md, CHANGELOG.md, PROGRESS.md |

**Commit 2.** `PORT` may be a path: `PORT = int(a) if a.isdigit() else a`. `dial(port)` opens `AF_UNIX` for a `str`. `at(n)`
is `PORT + n`, or `f"{PORT}.{n}"` for a path, and `Server` takes its addresses from it. `hammer` and `pipeline` use
`dial`. Where a check expects that nobody listens it catches `GONE = (ConnectionRefusedError, FileNotFoundError)`.

`bench/accept PATH unix APP`, each on a path of its own:

1. Started with `umask 077` the file is a socket with mode 0666, and the directory holds nothing else.
2. A second server exits with 1 within 2 s and names the path. The first still answers.
3. After `kill -9` the file is there, and a server started at once answers within 2 s.
4. An ordinary file, a link to nowhere and a directory at the path: exit 1, and they are still there, unchanged.
5. A path of 107 bytes works, one of 108 is an error.
6. SIGTERM while a helper works: the file is gone within 0.1 s, a new server on the path answers, and its file is
   still there when the old one has ended.
7. On the ring, 2 workers and 16 connections 5 ms apart: each worker has at least 4. With 32 accepts one had all 16.

In `check.sh` a second round follows the one on ports, so that the load on the machine stays what the checks are made
for: on the ring `plain`, `workers`, `helpers`, `stop`, `files`, `bursts` and `unix`, on `epoll` `workers`, `stop`,
`bursts` and `unix`. `listening` is `[ -S "$1" ]` for a path, and files of a run before are removed first. Expected to
add the 30 to 40 s of its longest mode (not measured).

`bench/stress.cc` takes a path in place of the port: `dial` opens `AF_UNIX`, and the `ss` call at a hang is left out.

**Commit 3.** In `bench.yml`: `RUN: 4`, and `BUILDS` is
`prev=254029f248d82101d6157e430d0e14f68086bb32d8715736aaa22902d8697bdd`, or what `main` is before commit 1. The client
gets two threads on two CPUs away from the server's core. "Benchmark" begins with

```sh
# With 4 CPUs the client gets two of its own, which share no core with the server's, so that it is not the limit.
if [ "$(nproc)" -ge 4 ]; then clients=2-3 T=2; else clients=1 T=1; fi
lscpu -e
```

and finds RATE with `$clients` and `$T` too. All three go to the later steps through `$GITHUB_ENV`. `LOADS` is
`T 16 1;T 64 1;T 256 1;T 64 1 RATE;T 64 16`, where both words are replaced. Contenders, 10 rounds of 0.7 s:

```sh
"prev=/tmp/blud/app_prev %P 1" "blud=/tmp/blud/app %P 1" "blud-again=/tmp/blud/app %P 1" "rival=/tmp/blud/rival %P" \
"unix=/tmp/blud/app %S 1" "unix-again=/tmp/blud/app %S 1" "rival-unix=/tmp/blud/rival %S" \
"floor-unix=/tmp/blud/probe reread %S" "noring-unix=/tmp/blud/noring /tmp/blud/app %S 1"
```

That is 10 minutes by the 1.3 s of a round. The steps behind it:

- **Patterns,** 6 rounds, `reread`, `mshot`, `poll-sys` and `epoll-et`: with `%P` at `T 64 1 RATE` only, because the client
  was full in phase 18, and with `%S` at 16, 64, 256 and RATE, where the system calls are a larger part of a request.
- **Profile:** as it is, with a path in place of the port, because the next plan starts from where that time goes.
- **Unix socket:** out, `floor-unix` is the same.
- **Proxy** (`continue-on-error`): the CPU of Blud and of nginx for one request through both. The wiring ran once
  here with a load of 300 a second.

  ```sh
  sudo apt-get install -y nginx
  for round in 1 2 3; do for up in 127.0.0.1:19100 unix:/tmp/blud/proxy.sock; do
    taskset -c 0 /tmp/blud/app "${up##*:}" 1 & app=$!
    sed "s#UPSTREAM#$up#" bench/nginx.conf > /tmp/blud/nginx.conf
    taskset -c 1 /usr/sbin/nginx -p /tmp/blud -c /tmp/blud/nginx.conf -g 'daemon off; master_process off;' & nginx=$!
    sleep 0.5
    for pid in $app $nginx; do taskset -c "$clients" /tmp/blud/load 18080 "$pid" "$T" 64 1 1; done
    kill "$nginx" "$app"; wait
  done; done
  ```

  `bench/nginx.conf`, of which a copy is beside the patch: `error_log stderr`, a `pid` and the five `_temp_path`s relative
  to `-p`, `access_log off`, `keepalive_requests 1000000`, `upstream app { server UPSTREAM; keepalive 64;
  keepalive_requests 1000000; }`, and a server on `127.0.0.1:18080` with `proxy_pass`, `proxy_http_version` and the empty
  `Connection` of the README below.

**Commit 4.** README.md, "Running it", after "Load balancer". The `location` and `reverse_proxy` blocks ran against the
prototype, over plain HTTP. They can be run again without installing anything: `apt-get download nginx`, `dpkg-deb -x`.

````markdown
**A proxy on the same machine.** Over a Unix socket a request takes Blud less CPU than over 127.0.0.1 (numbers after the
run). `blud.Options { unix: .Some("/run/app/http.sock") }` listens there and not on a port:

```nginx
upstream app {
    server unix:/run/app/http.sock;
    keepalive 32;                       # without this nginx connects anew for every request
    keepalive_timeout 60s;              # below `idle_secs`
}
server {
    location / {
        proxy_pass http://app;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

```caddy
example.com {
    reverse_proxy unix//run/app/http.sock {
        transport http {
            keepalive 60s               # the default of 2 minutes is above `idle_secs`
        }
    }
}
```

Whoever may write to the file may connect: `unix_mode` is 0666, and the proxy's user must be able to enter the directory.
Only Blud's user should be able to write there, as in a `RuntimeDirectory` of systemd (not tried). A file that a killed
server left is replaced, and any other file at the path is an error. SIGTERM removes it. Use few workers: they share one
listener, so a burst of new connections spreads less evenly than over a port. Ran with nginx 1.24.0 and Caddy 2.6.2,
without TLS.
````

The table of options gets `unix` and `unix_mode`, and the sentence on a function that calls `serve` gets `std.sys.Unix`.

### Acceptance and stop rule

- `bench/check.sh` passes, with both rounds.
- `bench/stress.cc` over the socket finds nothing: `app PATH W 60 4 DIR`, `stress PATH 200 60 SEED`, for 1 and 2 workers on
  the ring and on `epoll`, each with two seeds. And once over TCP with one worker, for what moved.
- Over TCP at most 5 instructions more per request than `254029f` under callgrind, 8 connections, depth 1 and 16.
- One run on both runners, a second one of what decides, two at most. It counts only if **both machines agree:**

| What | Stays if |
|---|---|
| The phase | `unix` and `unix-again` take at least 20% less CPU than `blud` at 16 and 64 connections and at RATE. In C it is 46% or more, so under 35% somebody looks for the reason first |
| The shared listener type on ports | At no load both rows of `blud` are over 1.5% above `prev`. Else ports get their plain `Fd` back |
| A pattern over the socket | 5% below `reread` at 16 and 64 connections and at RATE: then it becomes a phase. Else the matter is closed for both kinds |

Not a rule, but for the README: `unix` beside `rival-unix`, the p99 (in C it was 22% higher than over TCP at depth 16 on
arm64, and lower elsewhere), and what nginx saves. Then the owner writes sections 1 and 2 of ARCHITECTURE.md.

**If it is blocked for an hour,** the cut is: one worker only with a path (an error for more), without the proxy step.

---

## Phases 14 and 15: outline

Each is for one coder and one session. The owner details a phase when the one before it is done.

### Phase 14: connections spread evenly over the workers

**Goal.** When a pool has connected, no worker has more than one connection above another. It makes no request cheaper.
It raises what several workers hold together with a small pool, where the busiest has 1.5 times its share. Fewer
workers or a larger pool do the same without code, which is why it comes second.

**How.** `Port` gets the number of connections of its worker as an atomic. A worker that accepts reads those of the
others. If one has at least two fewer, the descriptor goes there, through that worker's `Port` and its wake. Only an
accept pays, and most of it only when a connection moves.

**On the Unix socket of phase 16** all workers share one listener. There 16 connections that come one after another
spread evenly on the ring, and in a burst the busiest of 4 workers has 2.0 times its share at the median and 3.0 in one
set of ten, which is worse than the hash (30 sets, prototype of phase 16). On `epoll` it has 2.0 and 2.5 even one after
another. So it has to work there too, with the same hand-over. For ports one shared listener is no way around it: with
16 connections on 4 rings the busiest had 1.75 and 1.50 times its share (C, 60 sets each).

**Files.** `accept.blood`, `helper.blood`, `app.blood`, `bench/accept`. **Check.** Counted through `/worker`, 16
connections on 4 workers are 4 each in 9 of 10 sets, on a port and on the socket, on the ring and on `epoll`. Two
workers with 16 connections: p99 at 60% of the capacity, and the highest rate that is held, against `prev`. The runners
have 4 CPUs at most, 2 for the server and 2 for the client, so 4 workers are the VM's, with 40 rounds. **Stop rule.**
Drop it if neither improves by 10%, or if a short connection costs over 3% more.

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
| TLS, HTTP/2, compression on the fly | A proxy in front does all three. Phase 16 makes that cheaper | An application that cannot have a proxy |
| Middleware as a feature | A function called before the `match` is one already, and the compiler can inline it | A case that this cannot express |
| The route table and the `match` generated by `@derive` | A deriver sees its target, the trait and the types they name, not the functions of a module (tried), and a function takes no attribute of its own. An enum whose variants carry the patterns would work, but it is comfort: walking the routes takes about 30 of the 425 ns of a request at depth 16 | Reflection over a module in Blood, or a user who mixes up route ids |
| Looking for the end of an unfinished head only in the new bytes | A scan covers 16 KiB at most, about 2 us by the micro benchmark (computed), and the packet that causes it costs the kernel about as much. It would need a field per connection and a second scanner | A load in which it shows |
| Bursts of blocking jobs (phase 17): one call per job while handlers block, one per turn otherwise | It would take about a millisecond off the p90 of a 5 ms job, beside workers that are saturated anyway, for a rule that has to guess what a handler will do. Applications with such handlers can raise `helpers` | An application whose bursts of slow requests miss a deadline |
| Files that are not in the page cache | On this disk they delayed `/` by about a millisecond more than a warm file. `std.sys.advise_file` with `.WillNeed`, from a helper before the reply, would be the cheapest way out | A disk on which `/` beside a cold file has a p99 over 10 ms |
| Large bodies from memory without a copy | Sending them by reference saved 7 to 13% at 100 and 250 KB in C (6 rounds), because the kernel still copies | `SEND_ZC` in `std.sys.Uring` |
| The I/O pattern once more | Two searches in C (phases 0 and 6) found nothing 10% better on the VM, and on the runners nothing that `std` can do is 5% better at 16 and at 64 connections (phase 18). The client was full there, so the run of phase 16 repeats it once below capacity, and on a Unix socket | One of them is 5% below `reread` at 16 and at 64 connections and below capacity, on both machines |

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
