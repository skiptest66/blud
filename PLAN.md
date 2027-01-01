# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phase 8 is specified for coding. Later phases are fixed in goal and order only.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index. A "screening" number has fewer than
14 rounds: it gives a direction, and nobody quotes it as a result.

| Phase | What | State |
|---|---|---|
| 0 | Toolchain, rival, C floor | done |
| 1 | One worker that serves HTTP | done |
| 2 | Routes, handlers that do I/O, reply headers, idle timeout | done |
| 3 | JSON and large replies | done |
| 4 | Several workers against several rival shards | done |
| 5 | Handlers that wait without stalling their neighbours | done |
| 5b | What applications still lacked | done |
| 5c | First tagged release, with tests | done, except that the user has to create the tag |
| 6 | The last percent: socket path, then parser and writer | done, both parts ended by their stop rules |
| 7 | Files without a copy | done |
| 8 | Running where io_uring is blocked | done |
| 9 | A cheaper hand-over to helpers | done |

### Why this order

For short replies nothing worth a phase is left: on `/` Blud is close to a C server that does not parse, and phase 6
ended by its stop rules. Phase 7 took the largest gain that was left, in files.

- **io_uring is blocked** by Docker's default seccomp profile (its documentation says so, not tried here), and there
  `serve` fails at start. That makes nothing faster, but an application that does not start gains nothing from speed.
- **The hand-over** was about 6 us of CPU in every request that waits before phase 9, and is about 3 under load since.
  With PostgreSQL in the helpers a request took about 17 us in all (one run of 1 s, before phase 9).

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

---

## Phase 8: running where io_uring is blocked

**Goal.** Where the ring cannot be opened, Blud runs on `epoll` with the same behaviour, and with less CPU than `pkg/http`
takes there. Where it can, nothing gets slower.

**Today** (reproduced with a seccomp filter; there is no Docker daemon here): with `EPERM`, which containers give, and
with `ENOSYS`, `serve` ends after 9 ms with exit 1 and `io_uring is unavailable: Function not implemented`. `pkg/http`
falls back to `epoll` and serves.

**Why not two lines of README and a clear error.** It would be enough for whoever controls the container. Who runs on a
platform that sets the profile cannot change it, and there Blud does not start at all. `std.sys.Uring` also needs Linux
6.0, so older distributions are shut out too. The fallback turned out to be one file of 166 lines and 85 more
elsewhere, and the ring does not pay for it.

A prototype ran: `/tmp/blud/owner8/epoll.patch` applies to `145f634` with `patch -p1`, while that machine lives (sources
in `/tmp/blud/owner8/proto5`). It has everything below except the README, the CHANGELOG, the version and the notice in
`examples/hello`. `blood check`, `blood lint` and its own `bench/check.sh` pass. Take the code from it; where it differs
from this text, the text wins.

Screening, CPU ns per request for `/`, 8 rounds of 0.5 s, Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, server on CPU 0:

| | 16 conns | 64 conns | 256 conns | 64 conns, 16 pipelined |
|---|---|---|---|---|
| `prev` (`145f634`) | 6522 | 3960 | 5715 | 292 |
| prototype on the ring | 6488 | 3826 | 4950 | 307 |
| prototype on `epoll` | 7227 | 5100 | 4040 | 432 |
| `pkg/http` on `epoll` | 8463 | 5938 | 6253 | 712 |

At depth 16 in 14 rounds, each binary three times: `prev` 306, 296 and 288, the prototype 305, 287 and 299.

### API

```blood
/// The services a worker function needs. One that Blud starts to use is added here, so that
/// `needs { blud.Io }` stays true.
pub layer Io = { std.sys.Net, std.sys.Clock, std.sys.Fs, std.sys.Poll }
/// Whether io_uring is blocked here, so that the worker runs on `epoll` and takes more CPU per request.
pub fn Worker.on_epoll(w: Worker) -> bool
pub fn Worker.run(move w: Worker, handle: (Req, mut Res) -> ()) -> Result<(), std.sys.IoError> needs { Io }
pub fn Worker.close(move w: Worker) needs { std.sys.Net, std.sys.Poll }
// serve and serve_with: needs { Io, std.sys.Threads, std.sys.Signals }
```

- **`std.sys.Poll` breaks every application once more.** Blud cannot provide it to itself (tried, as with `Fs`).
  `needs` takes a group of services, so this is the last break of this kind: a worker function says
  `needs { blud.Io }`, and what Blud needs later is added to the group. It also works from a fetched package (tried with a
  local Git repository). The `caps` stay as they are: `.Net` covers `Poll`.
- **No option and no environment variable.** `bench/noring.c` forces the fallback, in the same way a container does. An
  environment variable would put `std.sys.Env` into the `needs` of everybody.
- **The operator** sees it through `on_epoll`, because Blud itself may not print: that would take `std.sys.Stdio`.
  `bench/app` and `examples/hello` print one line to stderr from worker 0:
  `app: io_uring is blocked here, so it runs on epoll and takes more CPU`. Their worker functions get
  `needs { blud.Io, std.sys.Stdio }`.

### Selection

`start_workers` asks once, before the first worker: `ring_works(listeners[0])` opens a ring and closes it. All workers
then do the same. Without a ring, `wake_new` opens the `Poller` of each worker and takes its `Waker`, both on the calling
thread, because `serve` and the helpers need the waker; the poller travels in `Worker.poller`. A ring that fails in a
worker after that is an error, as today. The start took 1.98 ms to the first reply instead of 1.95 (40 starts).

### One loop

```blood
priv linear struct Loop {
    /// The ring, or else `epoll`: one of the two has one element, the other none.
    ring: Vec<std.sys.Uring>
    epoll: Vec<Epoll>
    // the rest as it is
}
priv struct Epoll {
    poller: std.sys.Poller
    events: Vec<std.sys.PollEvent>        // capacity 512, what one wait returns at most
    event: u64 = 0                        // the next one of `events`
    due: Vec<u64> = []                    // what the next turn starts with, as `user_data`
    now: Vec<u64> = []                    // what this turn started with
    at: u64 = 0                           // the next one of `now`
    held: Vec<std.bytes.Bytes> = []       // replies that were not sent whole, by slot
    taken: Option<std.os.Fd> = .None      // the connection of the last accept
}
```

`poll.blood` plays the ring: `poll_wait` stands for `submit_and_wait`, and `poll_next` returns a `std.sys.UringCqe` as
`pop_cqe` does. `run`, `polled`, `sent`, `resumed`, `accepted`, `pump` and `settle` stay the only copies. The places that
touch the ring ask `w.ring.is_empty()` first. In the prototype those are 17.

- **A `Vec` with one element,** because 0.0.30 cannot borrow the inside of an `Option` or an enum for writing, so the ring
  would be moved at each call. The index costs about 15 instructions per `SEND`.
- **Not two loops over the same functions.** That was the first prototype. With a second caller the compiler no longer
  inlines `polled`, `sent` and `settle`: 200 to 300 more instructions per `SEND`, and at depth 16 299, 300 and 304 ns
  against 289, 288 and 281 for `prev` (14 rounds).
- **Every function of `poll.blood` that the shared code calls is `@cold`.** Without it `push_send` is no longer inlined
  into `push_reply`.

| On the ring | On `epoll` |
|---|---|
| Multishot `POLL` | One registration per connection, **level-triggered**, `.Readable` (`await_bytes`). `armed` says that it is in force |
| `recv` until `WouldBlock` | After an answer `pump` returns unless `ready`: what is not read yet is an event of the next turn |
| `SEND` of a reply | `settle` always takes `send_with_file`: `send_from` at once, and no completion |
| The rest of a `SEND` | `hold` keeps the buffer, `busy` is set, and `await_room` turns the registration into `.Writable` with `.Edge`. That event makes `poll_next` send the rest and report it as `OP_SEND`. `sent` arms `.Readable` again, because `armed` is false |
| A reply from a helper, a 503, 16 KB of a file | The same `hold`; not tried yet, so it is `due` in the next turn |
| Data for a `busy` slot | Level-triggered it would come again in each turn, so the first such event calls `await_room`. In the usual case there is none, and no system call |
| `resume_later` | `OP_RESUME` in `due` |
| `TIMEOUT` of 500 ms | The limit of the wait, under the same condition. 0 while something is due |
| `ACCEPT` | The listener is set to non-blocking and registered with `.Edge`. `arm_accept` puts `OP_ACCEPT` in `due`, `poll_next` takes one connection per turn until `WouldBlock`, and reports `EMFILE` and the like as the ring does |
| Cancelled accept of a stop | `WouldBlock` while draining is reported, and closes the listener. `arm_accept` must do nothing without a listener: otherwise `accepting` stays true, no limit is set, and quiet connections are never closed (`accept stop` found that) |
| `UringWake` and its poll | `Waker`, with the token `user_data(OP_WAKE, 0, 0)`. `Poll.wait` drains it, so `waking` is always true. `Port.wake` holds one of the two (`Wake`) |
| Cancel the poll, then close | `start_close` closes at once, and closing takes the descriptor out of `epoll`. `finish_close` gives the held buffer back |
| `shutdown` of an expired busy slot | `start_close`. A slot at a helper never expires |
| `sendfile` | As it is. When the socket is full, a piece of 16 KB goes through `hold`, which waits for room. Waiting for it directly would save that copy per full socket and cost a second way through `sent` |
| `max_conns`, linger, idle sweep, 8 times `idle_secs` for files | Unchanged |

`hold` with nothing left to send closes the connection: a job that no helper took comes back with an empty reply.
Events of a slot that was closed in the same turn are dropped by the generation, as on the ring (`slot_of`).

**Why level-triggered.** The outline said edge-triggered. That was built first: it has to read again after each reply, and
took 9152 / 7226 / 5842 / 558 ns where level-triggered took 7226 / 5470 / 4286 / 452 (6 rounds, the four loads above).
Leaving out that second read gained little: 8677 against 9435 at 16 connections, and nothing at the other loads.

`worker.blood` would have 422 lines: `expired` and `sweep` move to `conn.blood`, which leaves 387.

### The harness

`bench/noring.c`, next to the other C files: `noring [-n] COMMAND [ARGUMENTS...]` installs a seccomp filter that answers
the three io_uring calls with `EPERM`, or with `ENOSYS` after `-n`, and then becomes `COMMAND`. The process id stays, so
signals and `/proc` work as before. It needs no privileges, and `pkg/http` runs under it too.

`bench/check.sh` builds it and runs every mode twice at the same time: on the ring from port 24600, on `epoll` from 24700.
Each log says which (`plain-ring.log`), and `mode` fails if the line that `bench/app` prints is missing or does not
belong there, so a filter that does not work shows. `Server` in `bench/accept/stop.py` splits `APP` at blanks, so
`"$out/noring $out/app"` is an `APP`. The prototype took 41 s, against 37 before.

### Commits

| # | Commit | Files |
|---|---|---|
| 1 | `blud.Io` with the three services of today, used everywhere, and `expired` and `sweep` in `conn.blood`. Nothing else changes | `app.blood`, `conn.blood`, `worker.blood`, `examples/`, `bench/app`, the example in section 7 of ARCHITECTURE.md |
| 2 | The fallback and its checks. `Io` gets `std.sys.Poll`, and no worker function changes for it | `poll.blood` (new), `worker.blood`, `accept.blood`, `conn.blood`, `linger.blood`, `helper.blood`, `app.blood`, `bench/noring.c` (new), `bench/check.sh`, `bench/accept/stop.py`, `bench/app`, `examples/hello` |
| 3 | v0.2.0 | README, CHANGELOG, `package.blood`, `bench/RESULTS.md` |
| 4 | After the push of 3: its hash in the install line of the README | README |

**v0.2.0 carries both breaks,** `.Fs` and `Poll`. Nobody has a release with only the first. An application changes two
lines: `caps: [.Clock, .Fs, .Net, .Process, .Scheduler]` in its `Dep`, and `needs { blud.Io }` on its worker function.
"Unreleased" in the CHANGELOG becomes "v0.2.0" with these two lines first. The user creates the tag, as for v0.1.0.

README: "Running in a container" becomes "Without io_uring": when it happens (a container, `kernel.io_uring_disabled`, a
kernel before 6.0), that nothing has to be set, what it costs (the table of the benchmark), how an application reports it
with `on_epoll`, and the three calls to allow for the ring. The examples get `needs { blud.Io }`. "Toolchain" no longer
demands io_uring. What `idle_secs` means for a slow reader of a file was measured on the ring only: say so.

### Acceptance

1. `bench/check.sh` passes with all twelve runs, in under 50 s here. `/allocs` rises by 0 on `epoll` too.
2. New in `stop`, so for both: a server with `prlimit --nofile=64` gets 150 connections. About 57 are answered, it uses at
   most 2 ticks of CPU in an idle second, and when those leave the next 40 are answered.
3. `noring -n app`: the same as `noring app` for one run of `plain`.
4. A helper function that calls `h.close()` after 1.5 s while a request waits: the connection is closed within about a
   second after that, on both. Once by hand, no new mode.
5. An application in another directory fetches v0.2.0 by its commit and runs under `noring`.

**Benchmark,** `bench/run.sh`, 14 rounds of 0.7 s, one worker:

- **The ring:** `"3 16 1;3 64 1;3 256 1;3 64 16"` on `/` with `prev=/tmp/blud/app_p7`, `blud`, `prev-again` and
  `blud-again` in this order, so that neither has the better place in a round. `bench/micro` does not see the event loop,
  so it only has to stay the same (117.8 ns for both in the prototype).
- **Stop rule.** `run.sh` cannot show 3%, instructions can: `valgrind --tool=callgrind` runs the server with its ring,
  and `callgrind_control -z` and `-d` enclose a fixed number of requests. At depth 16 `prev` took 985 to 1003 per request,
  the prototype 1003 to 1009, the two loops 1010 to 1028. Commit 2 does not go in as it is if the median of three runs of
  `blud` is over 1010, or if both its medians at `3 64 1` or at `3 64 16` are more than 5% above both of `prev`.
  `/tmp/blud/owner8/cmpfn.sh` shows the difference by function between two builds with `--symbols`.
- **The fallback:** `epoll=/tmp/blud/noring /tmp/blud/app %P 1` against `blud`, `rival` and the rival under `noring`, at the
  same loads. Then `/pass` with 4 helpers, `/copy/100` and a file of 100 KB at `3 64 1`. `pkg/http` has to be compared on
  both: here it took less CPU on `epoll` than on its ring at 64 connections (5526 against 7696, 6 rounds). If `epoll`
  takes more than the rival under `noring` at `3 64 1`, that goes to the owner; it is no reason to drop the fallback.
- Check once that under `noring` both servers hold an `anon_inode:[eventpoll]` and no `[io_uring]`.

---

## After phase 8

**Phase 9: a cheaper hand-over to helpers.** About 6 us today (`/pass` against `/`). To screen first: signal the worker's
eventfd only when nobody has since its last turn, and wake helpers once per turn for all its jobs. Stop if that does not
take 20% off `/pass` at 64 connections in 14 rounds.

**Not planned, and what would change that:**

| What | Why not | What would change it |
|---|---|---|
| The route table and the `match` generated by `@derive` | A deriver sees its target, the trait and the types they name, not the functions of a module (tried), and a function takes no attribute of its own. An enum whose variants carry the patterns would work, but it is comfort: walking the routes takes about 30 of the 425 ns of a request at depth 16 | Reflection over a module in Blood, or a user who mixes up route ids |
| Middleware as a feature | A function called before the `match` is one already, and the compiler can inline it | A case that this cannot express |
| The p99 at 256 connections on two cores | 743 and 934 against 657 us in one table, where Blud answered a quarter more requests | The same gap at an equal request rate |
| Large bodies from memory without a copy | Sending them by reference saved 7 to 13% at 100 and 250 KB in C (6 rounds), because the kernel still copies | `SEND_ZC` in `std.sys.Uring` |
| WebSocket and SSE, TLS, compression on the fly | A connection that outlives its request is another event loop. A proxy in front does the other two today | An application that needs it |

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
