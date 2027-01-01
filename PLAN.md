# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phases 4 and 5 are specified for coding. Later phases are fixed in goal and order only.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index. A "screening" number has fewer than
14 rounds: it gives a direction, and nobody quotes it as a result.

| Phase | What | State |
|---|---|---|
| 0 | Toolchain, rival, C floor | done |
| 1 | One worker that serves HTTP | done |
| 2 | Routes, handlers that do I/O, reply headers, idle timeout | done |
| 3 | JSON and large replies | done |
| 4 | Several workers against several rival shards | next, specified |
| 5 | Handlers that wait without stalling their neighbours | specified, prototype ran |
| 5b | What applications still lack | outline |
| 6 | The last percent: socket path, then parser and writer | outline |
| 7 | Comfort that costs nothing | outline |

### Why this order

- **Phase 4 is small, mostly measuring,** and shows whether the lead holds the way servers really run.
- **Phase 5 has the largest gain left.** One slow route beside a fast one costs the fast one 99% of its throughput
  with 4 workers, and about 70% more CPU per request with 16. With helper threads it keeps about 90% of its throughput
  at about the same CPU per request (screening, phase 5).
- **Phase 5b goes before phase 6**, because its gaps keep people from using Blud at all, while phase 6 can win a few
  percent: for small replies Blud is within about 6% of the C floor at 16 and 64 connections, and of the socket patterns
  in `bench/probe.c` none beat ours by 10% (ARCHITECTURE.md section 1).

---

## Phases 1 to 3: done

Acceptance output and numbers are in PROGRESS.md, the reasons in ARCHITECTURE.md, the original text in git (phase 1 at
`7486cef:PLAN.md`, phases 2 and 3 at `26e7ac7:PLAN.md`). What still explains the code:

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

---

## Phase 4: several workers

**Goal.** Know what a request costs when Blud runs on several cores, next to `pkg/http` sharded the way Blood's own
benchmark shards it. This phase measures. It changes `src/` only if the stop rule below asks for it.

### Settled before coding

- **Balance: `SO_REUSEPORT` stays, no acceptor is built.** The busiest worker had 1.09 times its share of 64
  connections with 2 workers and 1.25 times with 4 (medians of 60 sets, counted through `/worker`; table in
  ARCHITECTURE.md section 2). That is what spreading by a random hash gives. Perfect balance is
  expected to win about that much p99 at best, and it would cost a hand-over between threads for each connection.
- **CPU of all threads** needs no change in `load.c`: `/proc/PID/stat` counts every thread of the process.
- **1 and 2 workers only.** The machine has 4 CPUs, each its own core. Two serve and two drive. With three workers one
  CPU is left for the client, which then measures itself.

### Changes

| File | Change |
|---|---|
| `bench/rival/main.blood` | `rival PORT [SHARDS]`, default 1 |
| `bench/run.sh` | One more column, `cores`: the median of `server_cores`, which `load` already prints. Below the number of server CPUs, the client was the bottleneck |
| `README.md` | The new argument, and that `workers` is best the number of cores the server may use |

**The rival with shards** copies `run_http_shards` (`bench/io-uring/src/server.blood:291` in the Blood repository):
one listener per shard with `ListenOptions { reuse_port: true, backlog: 1024 }`, `provide { std.tasks.PoolTasks }` in
`main`, the first shard on the calling thread and each other one in a `fork`, all inside one `scope`. A `fork` cannot
take a captured `Fd`, so the listeners go through a `std.sync.Channel<std.os.Fd>`. Tasks are linear: keep them in a
`Vec` and end with `drain_with { move t => std.tasks.Task.join_ok(move t) }`. With one shard call `http.serve_on` as
today, outside any scope.

It was also tried with each shard on its own `std.sys.Thread`, as Blud runs its workers. That was not cheaper
(screening: 5539 against 5022 ns at 64 connections, 652 against 554 at depth 16), so the rival runs the way its
authors do.

### Measurement

```sh
LOAD_PATH=/ SERVER_CPUS=0-1 CLIENT_CPUS=2-3 bench/run.sh 14 0.7 "2 16 1;2 64 1;2 256 1;2 64 16" \
    "blud2=/tmp/blud/app %P 2" "blud2-again=/tmp/blud/app %P 2" "blud1=/tmp/blud/app %P 1" "rival2=/tmp/blud/rival %P 2"
```

About five minutes. Screening with 6 rounds of 0.5 s (Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, `26e7ac7`): 3592
[3126-5197] against 5022 [4538-6291] ns at 64 connections, 336 [312-370] against 554 [475-632] at depth 16.

**Exit test.** `blud2` needs less CPU per request than `rival2` at every load, by more than the distance between
`blud2` and `blud2-again`.

**Stop rule.** Compare `blud2` with `blud1` at `2 64 16`, where the CPU is ours. If two workers cost over 20% more per
request, spend one hour with `blood profile` looking for something they share, fix it if it is one change, and record
it otherwise. At depth 1 two workers may cost more: each has half the connections, so a turn carries fewer replies.
Nothing else is tuned here.

**Acceptance.** `accept.py PORT workers` still passes, `rival PORT 2` holds two `anon_inode:[io_uring]` in
`/proc/PID/fd`, and the table is in PROGRESS.md.

---

## Phase 5: handlers that wait

**Goal.** A handler that waits for a disk, a database or another server stops nobody else, and a request that does not
wait pays nothing for it.

### Why more workers than cores is not the answer

Screening with a prototype of this phase, 5 rounds of 0.6 s, Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, uncommitted
tree on `26e7ac7`, server on CPUs 0-1, client on 2-3. 64 connections request `/` while 16 others request a route that
takes 5 ms.

| Server | CPU ns per `/` | `/` per second | p99 of `/`, us | slow replies per second |
|---|---|---|---|---|
| 2 workers, nobody slow | 4089 [3807-4506] | 484768 | 262 | |
| 4 workers that block | 15748 [13414-18824] | 4232 | 36362 | 774 |
| 16 workers that block | 7064 [6791-7518] | 278223 | 5197 | 1723 |
| 64 workers that block | 8117 [7990-10754] | 243909 | 5252 | 2734 |
| 2 workers, 16 helpers | 4226 [3936-5084] | 437681 | 414 | 2911 |

Many workers lose twice: a connection that shares a worker with a slow one waits for it, and a worker with few
connections sends few replies per turn. So this phase is built, without another measurement first.

### API (fixed: changing it stops for the owner)

```blood
// Options gains:
    /// Threads that answer what handlers pass on with `Res.later`, for all workers together.
    pub helpers: u64 = 0

/// Hands the request to a helper thread, which answers it. The next request of this connection waits for
/// the reply, the other connections do not. Without helpers, and in a helper, this does nothing.
pub fn Res.later(mut r: Res)

/// What one helper thread serves with. The application's helper function gets it.
pub linear struct Helper { priv jobs: std.sync.Receiver<Job>, priv routes: Routes }
/// Answers requests passed on with `Res.later`, on the calling thread. Returns when every worker has ended.
pub fn Helper.run(move h: Helper, handle: (Req, mut Res) -> ()) needs { std.sys.Clock }
/// For a helper function that cannot start.
pub fn Helper.close(move h: Helper)

/// `serve` with a function for the helper threads.
pub fn serve_with(
    options: Options,
    routes: Routes,
    worker: (move Worker) -> Result<(), std.sys.IoError>,
    helper: (move Helper) -> Result<(), std.sys.IoError>,
) needs { std.sys.Net, std.sys.Threads } fails { std.sys.IoError }
```

A helper function has the shape of a worker function: it opens what the thread needs, for example a database
connection, and calls `run` with a handler of the same type. The request arrives there whole, with its route and
parameters. `serve` keeps its signature and calls `serve_with` with `helpers` set to 0 and a private function that
only closes. It cannot be a default argument: 0.0.30 refuses a default for a callback.

### How a request is parked

All of it is in the new `src/helper.blood`, except where a file is named.

```blood
/// Requests that may wait for a helper, over all workers. One more gets a 503.
priv const JOBS_MAX: u64 = 1_024

/// Where a worker gets finished jobs back. Each job it has out holds a reference.
priv struct Port { done: std.sync.Channel<Done>, wake: std.sys.UringWake }
/// One whole request, and the buffer its reply is appended to, behind the replies that go before it.
priv linear struct Job { slot: u64, req: std.bytes.Bytes, out: std.bytes.Bytes, port: std.sync.Shared<Port> }
priv struct Done { slot: u64, req: std.bytes.Bytes, out: std.bytes.Bytes, close: bool }
```

1. **`Res.later`** (`res.blood`) returns at once if `done` or not `helped`. Otherwise it clears `extra` and sets
   `done`, `close` and `later`. `Res` gains `helped: bool` (an argument of `res_new`: true in a worker with helpers),
   `later: bool` and `parked: Bytes`.
2. **`answer_all`** already stops after a reply when `res.close` is set. Inside that branch, if `later`: copy
   `buf[at..next]` into `res.parked` and return `(next, true, next < to)`. The third value becomes `ready`, so what
   was pipelined behind the request is parsed after its reply.
3. **`pump`** leaves its loop on `last || !out.is_empty()`. At its end, `if w.res.later { park(mut w, slot) }` comes
   before the branch that sends.
4. **`park`** (`@cold`) swaps two pool buffers for `res.parked` and `res.out`, and calls `jobs.try_send`. Then
   `busy = true` and `seen = std.i64.MAX`. Refused (`.Full`, or `.Closed` when no helper is left): append a 503 to the
   job's `out` with `res_reject`, set `last`, send.
5. **`Helper.run`** loops on `jobs.recv()`: `res_tick`, move `out` into its own `Res`, append 32 zero bytes to `req`,
   and call the same **`answer_all`** on it, with `std.u64.MAX` as `max_body`. Scanning and routing the request again
   costs little beside a wait, and it means that no offset, no `Head` and no second dispatcher crosses the threads.
   Then `Done` goes into `port.done` with the blocking `send`, and `port.wake.signal()`.
6. **The worker** gets a completion with the new `OP_WAKE`. `finished` (`@cold`) calls `wake.drain()` first, then
   empties the channel with `try_recv`: `req` back to the pool, `busy = false`, `seen = second`, `last = close`,
   `push_reply`. Last it queues `push_poll_wake` again, which is one-shot. In this order no signal is lost.

Signatures, from `std/sys/uring.blood`, `std/sync/channel.blood` and `std/sync/shared.blood` (after the first
`Channel` line the bounds on `T` are left out):

```blood
pub fn std.sys.UringWake.open(listener: std.sys.NativeSocketFd) -> std.Option<std.sys.UringWake> needs { std.sys.Net }
pub fn std.sys.UringWake.signal(w: std.sys.UringWake)          // also drain(w), close(move w)
pub fn std.sys.Uring.push_poll_wake(mut u: std.sys.Uring, w: std.sys.UringWake, user_data: u64) -> bool
pub fn Channel.new<T: ?Discard + std.Portable>(cap: u64) -> Channel<T>
pub fn Channel.sink<T>(ch: Channel<T>) -> Sink<T>              // also Sink.share, Sink.release
pub fn Channel.with_receiver<T, R>(ch: Channel<T>, body: |Receiver<T>| -> R) -> R    // Receiver.share, .release
pub fn Channel.close_drain<T>(move ch: Channel<T>, drop_item: |move T| -> ())
pub fn Shared.release_with<T>(move s: Shared<T>, drop_value: |move T| -> ())         // T is not discardable: UringWake
```

Two forms the compiler insists on: a closure given to `Shared.with` cannot move a captured value, so put it into an
`Option` and `std.mem.take` it inside. And `arm_wake(mut w.ring, w.port)` takes the two fields, because a closure over
`w.port` may not also borrow `w`.

### Lifetimes

| Question | Answer |
|---|---|
| Who owns the request bytes? | The job. They are copied once, out of the shared `rx`. Both buffers come from the worker's pool and return to it with `Done`, so a parked request allocates nothing (prototype: 0 over 20,000) |
| Can a reply reach the wrong connection? | No, and no generation is needed. `busy` means "someone else holds the reply", a `SEND` or a helper. A busy slot is never read, closed or reused, so `slot` stays valid until `Done` comes back |
| The client leaves meanwhile | Its poll event is ignored because the slot is busy. When the reply comes, the `SEND` or the `recv` after it fails and closes the slot. The helper's work is not cancelled |
| Replies pipelined before it | They wait in `out` and go out with its reply. So there is still at most one reply buffer under way per connection |
| Idle timeout | `seen = std.i64.MAX`: a parked connection is never idle. A helper that hangs holds its connection, so an application sets its own time limits |
| A helper cannot start | It calls `close` and returns an error. When the last `Receiver` is gone the channel closes, and `later` answers 503. `serve_with` reports the error only once the workers end, so the function prints it itself |
| All workers have ended | The last `Sink` is gone, `recv` fails, `Helper.run` returns and the application closes its connections |
| Jobs left when the helpers are gone | `serve_with` joins the helpers first, then `close_drain`s the jobs, each with `close: true`, and joins the workers last. The worker sends what was in `out` and closes |
| A worker ends with jobs out | `shut_down` closes the ring, releases its `Sink`, closes `port.done` and releases the port. A later `send` is refused, and the last job closes the eventfd |
| A trap in a helper | Ends the process, as in a worker and as in `pkg/http`. Nothing contains it |

### The direct path

It may not get slower. What changes for a request that is not parked:

- Two compares more per `pump` (step 3), which runs per batch and not per request.
- Two compares fewer per completion: number the operations `OP_POLL` 1, `OP_SEND` 2, then `OP_ACCEPT`, `OP_CANCEL`,
  `OP_TIMER`, `OP_WAKE`, and dispatch everything from `OP_ACCEPT` up in one branch, before the slot is looked at.

Screening (8 rounds of 0.5 s) showed no difference beyond the noise, with and without helpers. An idle port costs one
descriptor and one poll per worker, so it is always opened.

### Files

| File | Change |
|---|---|
| `src/helper.blood` | New: the types above, `port_new`, `port_release`, `job_finish`, `park`, `refuse`, `finished`, `arm_wake`, `Helper` |
| `src/app.blood` | `Options.helpers`, `Worker.jobs: std.sync.Sink<Job>` (`close` releases it), `serve`, `serve_with`. Helpers are spawned inside `jobs.with_receiver`, each with `receiver.share()`, before the workers |
| `src/worker.blood` | `Loop.jobs` and `Loop.port`, steps 2 and 3, the dispatch, `shut_down` |
| `src/res.blood`, `src/conn.blood` | `later` with its three fields, the operation numbers |
| `bench/app` | `app PORT WORKERS [IDLE_SECS [HELPERS]]`. `/slow/{ms}` sleeps with `std.sys.Clock.sleep` and answers `ok`, `/pass` answers `ok` from a helper. Both are registered in `main`, past the table. `/slow/{ms}` gets one id without helpers (sleep in the worker) and another with helpers (`later`), so that one path serves every contender |
| `bench/load.c` | `BUCKETS` 65536: today everything over 4 ms is one bucket |
| `bench/run.sh` | `LOAD_ALSO="CONNS PATH"`: a second `load` with one thread and no pipelining, on the client CPUs, started just before the first and 0.2 s longer. Its row is printed as `NAME+` |
| `examples/items` | New, see below |

### Measurements

1. **The direct path**, one worker on CPU 0: `"3 64 1;3 64 16"`, path `/`, 14 rounds: `blud`, `blud-again`,
   `helpers` (the same binary with 4 helpers) and `prev`. Exit: no further from `prev` than `blud` is from `blud-again`,
   at both loads. If not, `pump` is the suspect.
2. **The neighbours**, 14 rounds, `LOAD_ALSO="16 /slow/5"`, `SERVER_CPUS=0-1 CLIENT_CPUS=2-3`, load `2 64 1`: 16 and
   64 workers without helpers, and 2 workers with 16 helpers. Once more without `LOAD_ALSO` for 2 workers. Exit: the
   helpers need less CPU per request for `/` than both others, their p99 of `/` is at most 3 times the one without
   neighbours, and the slow route reaches 2500 replies per second (16 connections at 5 ms allow 3200).
3. **The price of handing over**, `/pass` against `/` at `2 64 1`, for the README. Screening: about 6.5 against 3.3 us
   of CPU. So work below about 10 us belongs in the worker.

`pkg/http`'s `WorkerPool` is not measured: it needs the `Exchange` API and about 150 more lines in the rival, and no
decision depends on the result.

### The database example: `examples/items`

A JSON API over a SQLite file with `bsqlite`. It shows both sides: `GET /items/{id}` reads on the worker from the
worker's own `bsqlite.Database.open`, because that takes microseconds. `POST /items` waits for the disk, so the
handler calls `later` and the one helper inserts through its `Database.open_rw`. One helper, because SQLite has one
writer at a time. `main` creates the table and sets `PRAGMA journal_mode=WAL`, without which readers and the writer
exclude each other. A prototype ran: 3960 inserts per second beside 237,000 reads, and `integrity_check` of the real
SQLite said `ok`.

- Opening fails with `bsqlite.Error.Busy` while another thread opens the same file, seen in 2 of 3 starts. So
  `open_db` tries for up to a second, 10 ms apart.
- It is a member of the workspace, with
  `Dep { name: "bsqlite", source: .Blood, caps: [.Clock, .Fs, .Random, .Stdio] }`. That adds a `package.lock` at the
  root, and the first `blood check` on a machine fetches the package from GitHub and takes about 8 s, later ones 0.02
  s. A package outside the workspace would avoid that, but it could not name this checkout: `.Path` must stay inside
  the workspace.
- `pg` stays unverified. It needs `crypto` and `tls` layers and a PostgreSQL server to talk to.

**An application outside this repository works today**, tried with a copy of this tree as a local Git repository:

```blood
deps: [
    Dep { name: "blud", source: .Git { url: "https://github.com/skiptest66/blud", rev: "FULL_SHA" }, caps: [.Clock, .Net, .Scheduler] }
    Dep { name: "bsqlite", source: .Blood, caps: [.Clock, .Fs, .Random, .Stdio] }
]
```

then `blood pkg lock` and `blood build`. It fetches Blud alone, not the packages of our examples. What is missing is a
release tag: until one exists, `blood pkg add github:skiptest66/blud@v0.1.0` fails and an application names a
revision. A private repository also needs `gh auth setup-git`. The README gets these lines.

### Acceptance

`accept.py PORT helpers` against `app PORT 1 1 4` (idle timeout 1 s, 4 helpers):

1. `/slow/5` answers `ok`, and the same connection then answers `/`. While one connection waits for `/slow/200`,
   another gets `/` within 50 ms.
2. `/`, `/slow/5`, `/users/1/posts/7`, `/slow/5` and `/`, written at once, come back in order.
3. `/slow/5` with `Connection: close`, with `HEAD`, sent a byte at a time, and from a client that then shuts down its
   sending side.
4. `/slow/3000` is answered although the idle timeout is 1 s and another connection keeps the worker awake.
5. 250 clients that leave while they are parked, half of them with a reset. The server then still answers.
6. 1300 connections ask for `/slow/5` at once: each gets a 200 or a 503.
7. `/allocs` rises by 0 over 20,000 `/pass` after 500 to warm up.

The other modes of `accept.py` pass too, also with helpers. By hand: `examples/items` answers 201, 200, 404 and 400,
and answers 503 to `POST` but 200 to `GET` when its helper cannot open the file.

---

## Phase 5b: what applications still lack

Small, and each costs a request that does not use it nothing. In this order, one commit each. The owner fixes the
signatures when the phase starts.

| # | What | Why before phase 6 |
|---|---|---|
| 1 | `Req.query_param(name) -> Option<str>` and `Req.param_str(i) -> Option<str>`, percent-decoded, on `std.url.query_param` and `std.url.decode_segment` | Every list or search route needs it, and decoding by hand is where mistakes happen |
| 2 | `Expect: 100-continue`: when the head is whole and the body is not, look the header up once and send the interim reply | Such a client waits for its own timeout: 1.003 s per request with `curl` 8.5. The check sits where an unfinished request is put aside, off the fast path |
| 3 | Chunked request bodies, decoded in place once they are whole, within `max_body` | Answered 501 today. Clients that do not know the length beforehand send them, and HTTP/1.1 requires a server to read them |
| 4 | Graceful stop on `SIGTERM`: stop accepting, answer what has arrived, close, return from `serve` | Every deployment cuts replies off today. `Port.wake` of phase 5 reaches every worker. A server started within about 50 ms of the old one's end also fails to bind with one worker |
| 5 | `Req.cookie(name) -> Option<[u8]>` | Ten lines, and every login needs them |

Not before phase 6: TLS, compression and static files, which a proxy in front does today, and WebSocket and SSE, which
need a connection that outlives its request. `Req.param` itself stays undecoded: a handler that only compares bytes
should not pay for more.

**Phase 6: the last percent.** Two parts, each with its own stop rule.
Socket path: add to `bench/probe.c` what `std.sys.Uring` lacks (fixed files, `SEND` without a completion on top of the
current pattern, `RECV` through the ring instead of `recv(2)`, multishot accept) and measure at 16, 64 and 256
connections, 14 rounds. Nothing is written in Blood unless one of them is 10% below `reread` at two loads. An own ring
needs `ffi` and `std.Unsafe`, which Blood refuses in fetched packages, so it would stay an optional second package.
User-space path: at depth 16 with a request of ten headers, as browsers send, and the 40-route table. Candidates: one
32-byte window for several short header lines, one reserved region per reply instead of several appends,
`@inline(always)` on the handler chain, `--pgo`, a static-path table in front of the tree.

**Phase 7: comfort that costs nothing.** `@derive` generating the route table and the `match` from annotated handlers,
typed parameters, middleware as plain inlined functions. Must not change a single benchmark number. After it come the
postponed items of TEAM_RULES.md: tests first, then an `epoll` fallback.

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
- **Loads** are `THREADS CONNECTIONS PIPELINE`. Depth 1 at 16, 64 and 256 connections measures the kernel plus
  us. Depth 16 measures mostly us.
- **Same bytes.** `reply_bytes` must match between `blud` and `rival`, except for the padded length of `json_of` and
  `write` (at most 9 bytes).
- **Same build.** Same compiler, `BLOOD_CPU` and optimization flags for both Blood servers.
- **Same backend.** Check once per session that both servers hold an `anon_inode:[io_uring]` in `/proc/PID/fd`.
- **Report** median [min-max] CPU ns per request, requests per second, p99, and the machine line the driver
  prints. A claim of "faster" needs 14 rounds and a median gap wider than the one between `blud` and `blud-again`.
- **`floor`** is a C server with our socket pattern, no parsing and a fixed 103-byte reply. It is a reference for the
  kernel's cost on `/`, not a contender.
