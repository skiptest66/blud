# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phases 0 to 2 are specified for coding. Later phases are fixed in goal and order only,
because their details depend on what phases 1 and 2 measure.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index.

---

## Phase 0: toolchain and target number

**Goal.** Know what has to be beaten, before tuning anything.

1. Install the toolchain (README.md), then `blood check` the package. Copy `blood --version` into PROGRESS.md.
2. Write `bench/rival/main.blood`, `bench/rival/package.blood` and `bench/rival/stage.sh`.
   - The app is `http.App` on `http.serve_on`: `GET /` answers `http.Response.text(200, "ok")`. Copy the shape
     of `App.Ok` and `serve_http_fd` in `bench/io-uring/src/server.blood` of the Blood repo. It takes the port
     as its first argument. One shard only, no `PoolTasks`.
   - `stage.sh BLOOD_CHECKOUT OUT` copies `pkg/{html,schedule,tls,http,verify}` of the checkout and the rival
     into a fresh temporary workspace with members `pkg/html`, `pkg/schedule`, `pkg/tls`, `pkg/tls/io`,
     `pkg/http`, `pkg/verify`, `rival`, and builds the release binary to OUT. It needs no network, and it
     mirrors `apps/bdev/bench/io_uring/stage.blood`.
3. Measure the rival against the C floor with the commands under "Benchmark plan". Record both.

**Acceptance.** PROGRESS.md has CPU ns per request for `rival` and `floor` at all four loads.

**Decision it feeds.** `gap = rival - floor` is the most that Blud can win at that load. If the gap at
`3 64 1` is under 15% of the rival, unpipelined requests per second cannot improve much by any user-space
work, and the owner moves phase 4 (socket path) ahead of phase 3 (user-space path).

---

## Phase 1: one worker that serves HTTP

**Goal.** The smallest server that answers real HTTP/1.1 on a socket through the final public handler API
and the final I/O pattern. No router, one fixed thread count per process, no idle timeout.

### Files

| File | Holds |
|---|---|
| `workspace.blood` | `Workspace { members: [".", "examples/hello", "bench/app"], toolchain: "0.0.30" }` |
| `package.blood` | exists |
| `src/app.blood` | `App`, `Options`, `serve` |
| `src/head.blood` | `Method`, `Head`, `Scan`, `scan_head`, `find_header` |
| `src/req.blood` | `Req` |
| `src/res.blood` | `Res`, the head templates, the `Date` line |
| `src/conn.blood` | `Conn`, `user_data` packing, slot allocation |
| `src/worker.blood` | the event loop |
| `examples/hello/{package.blood,main.blood}` | the smallest useful app |
| `bench/app/{package.blood,main.blood}` | the benchmark app |

Everything in `src/` is `namespace blud`. If a member list with `"."` is refused, drop `workspace.blood`,
move the library to `blud/` and list that.

### Public API (fixed: changing it stops for the owner)

```blood
pub trait App {
    /// Builds this worker's own state, on the worker's thread.
    fn start(worker: u64) -> Self from {}
    /// Answers one request by calling one finishing method of `res`.
    fn handle(mut app: Self, req: Req, mut res: Res)
}

@derive(Copy)
pub struct Options {
    pub addr: u32 = 2130706433          // 127.0.0.1
    pub port: u16 = 8080
    pub workers: u64 = 1
    pub max_conns: u64 = 16_384         // per worker
    pub max_body: u64 = 1_048_576
}

pub fn serve<A: App + std.Storable>(options: Options)
    needs { std.sys.Net, std.sys.Clock, std.sys.Threads } fails { std.sys.IoError }
```

`Req` (`@derive(Copy)`, holds `priv buf: [u8]`, `priv head: Head`, `priv body_at: u64`):
`method() -> Method`, `path() -> [u8] from { r }`, `query() -> [u8] from { r }` (after `?`, or empty),
`header(name: str) -> Option<[u8]> from { r }`, `body() -> [u8] from { r }`.

`Res` finishing methods, each `mut r: Res`: `text(body: [u8])`, `html(body: [u8])`, `json(body: [u8])`
(body already encoded), `bytes(body: [u8])`, `send(status: u16, kind: Kind, body: [u8])`,
`status(code: u16)` (empty body). `Kind` is `@derive(Copy, Eq) enum { Text, Html, Json, Bytes }`.
A second finishing call for the same request does nothing. A handler that calls none gets a 500.

### `head.blood`

```blood
@derive(Copy, Eq)
pub enum Method { Get, Head, Post, Put, Delete, Patch, Options }

/// One parsed request head, as offsets into the receive buffer.
@derive(Copy)
pub struct Head {
    pub method: Method
    pub minor: u8                       // 0 or 1
    pub keep_alive: bool
    pub target: std.bytes.Span
    pub path_len: u32                   // target bytes before '?'
    pub headers: std.bytes.Span         // first header line up to the blank line
    pub body_len: u64
}

@derive(Copy)
pub enum Scan { Done { head: Head, end: u64 }, More, Bad { status: u16 } }

/// Parses the head at `buf[at..to]`. The caller guarantees 32 zero bytes at `buf[to..to + 32]`.
pub fn scan_head(buf: [u8], at: u64, to: u64, max_body: u64) -> Scan requires at <= to && to + 32 <= buf.len()
```

The zero padding is what makes this fast and safe: 32-byte and 8-byte loads at any offset below `to` stay
inside the slice, and a zero is a control byte, so every scan stops at `to` by itself.

1. `to - at < 18` is `More` (the shortest request is `GET / HTTP/1.1\r\n\r\n`).
2. Method: `std.bytes.load_u32_le(buf, at)` against `0x2054_4547` `GET `, `0x5453_4f50` `POST`, `0x2054_5550`
   `PUT `, `0x4441_4548` `HEAD`, `0x454c_4544` `DELE`, `0x4354_4150` `PATC`, `0x4954_504f` `OPTI`, then the
   remaining letters and the space, as in `parse_method_fast` (`pkg/http/http.blood:552`). Else `Bad 501`.
3. Target: the next byte must be `/`, else `Bad 400`. Scan 32 bytes at a time with
   `v = std.simd.u8x32.load(buf, p)`, `stop = (v < 33u8).bitmask()`, `q = (v == 63u8).bitmask()`, and take
   `trailing_zeros()` of `stop`. The first `?` below the stop sets `path_len`. Stop at or past `to` is
   `More`. A stop byte other than space is `Bad 400`.
4. Version: fewer than 11 bytes left after the space is `More`. `std.bytes.load_u64_le` must equal
   `0x312e_312f_5054_5448` (`HTTP/1.1`, minor 1) or `0x302e_312f_5054_5448` (`HTTP/1.0`, minor 0), else
   `Bad 505`. Then `\r\n`, else `Bad 400`.
5. Header lines, starting at `line`:
   - `e = line_end(buf, line, to)`: the first byte below 32 that is not a tab. `e >= to` is `More`.
   - `buf[e]` must be `\r`, `e + 1 < to` else `More`, and `buf[e + 1]` must be `\n`, else `Bad 400`. So a bare
     LF, a NUL and any other control byte are refused by the same compare that finds the line end.
   - `e == line` is the blank line: done, `end = e + 2`.
   - A first byte of space or tab is a folded line: `Bad 400`.
   - `std.bytes.load_u32_le(buf, line) | 0x2020_2020` equal to `0x6e6e_6f63` (`conn`), `0x746e_6f63` (`cont`)
     or `0x6e61_7274` (`tran`) calls `note_header` (out of line). Every other header is skipped unread.
   - `line = e + 2`.
6. `note_header` compares the whole name with `std.bytes.eq_ignore_ascii_case` and needs `:` right after it. A
   space or tab there is `Bad 400`.
   - `content-length`: 1 to 19 digits after trimming, else `Bad 400`. A second one is `Bad 400`. Above
     `max_body` is `Bad 413`.
   - `transfer-encoding`: `Bad 501`, or `Bad 400` if a length was seen too, in either order.
   - `connection`: a `close` token clears `keep_alive`.
7. HTTP/1.0 always sets `keep_alive = false`.

`Bad` always answers and closes. Accepted deviations from RFC 9112, all outside framing: a missing `Host` is
not refused, a header line without a colon is ignored, a leading empty line is refused.

`find_header(buf, head, name) -> Option<[u8]>` walks `head.headers` line by line on demand, comparing names with
`eq_ignore_ascii_case`, and returns the trimmed value.

### `res.blood`

`Res` owns `out: std.bytes.Bytes` (the replies of this turn for one connection), four head templates,
`second: i64`, and the per-request fields `done`, `head_only`, `close`.

- A template is a `Bytes` with `HTTP/1.1 200 OK\r\nDate: <29 bytes>\r\nContent-Type: <kind>\r\nContent-Length: `.
  One per `Kind`, built at worker start. `Date` starts at the same offset in all of them.
- `Res.tick(mut r, t: std.time.Timestamp)`: when `t.ns / 1_000_000_000` changed, format the date once (port
  `http.date_header`, `pkg/http/h1/response.blood:110`) and overwrite the 29 bytes in each template with
  `Bytes.copy_from_slice`. Called once per turn.
- 200 path: `push_bytes(template)`, `push_u64(body.len())`, then `\r\n\r\n` or `\r\nConnection: close\r\n\r\n`, then
  `push_bytes(body)` unless `head_only`.
- Other statuses build the head from a status-line `match` and the same date bytes, out of line.
  204 and 304 send neither length nor body.
- The header set and bytes must equal the rival's reply, so both servers send the same number of bytes:
  for text that is `text/plain`, with no charset (`GET /` is 103 bytes). `bench/load.c` prints `reply_bytes`,
  and the benchmark is void if they differ.

### `conn.blood`

```blood
priv struct Conn {
    priv fd: Option<std.os.Fd> = .None
    priv gen: u32 = 0
    priv tail: std.bytes.Bytes = std.bytes.Bytes.new()  // received bytes of an unfinished request
    priv sent: u64 = 0        // bytes of the in-flight reply already written
    priv armed: bool = false  // a multishot POLL names this fd
    priv busy: bool = false   // a SEND names this fd
    priv ready: bool = false  // `tail` may already hold a whole request
    priv last: bool = false   // close once the reply is out
    priv closing: bool = false
}
```

`user_data` is `op << 56 | (gen & 0xff_ffff) << 32 | slot`, with ops `ACCEPT 1`, `POLL 2`, `SEND 3`, `CANCEL 4`. That
stays below `std.sys.URING_USER_DATA_MAX`. A slot is reused from `free: Vec<u32>` before the vector grows.
`gen` increases when a slot is freed. Every completion with a wrong `gen` is dropped.

Storing `Option<std.os.Fd>` in a struct inside a `Vec` follows `UnarySlot` and `ur_insert_slot` in
`pkg/grpc/reactor_server/unary.blood` and `pkg/grpc/uring_reactor.blood`.

### `worker.blood`

`serve` binds `options.workers` listeners with `std.sys.Net.listen(.., ListenOptions { reuse_port: workers > 1,
backlog: 1024 })`, then starts one `std.sys.Thread.spawn(move WorkerArgs { id, listener, options }, { move args =>
worker_main<A>(move args) })` per worker and joins them all. The first `IoError` is re-raised. Nothing runs on the
calling thread, so a caller inside a task scope cannot slow a worker down.

Each worker, on its own thread (the ring must be opened by the thread that uses it):

```text
ring = std.sys.Uring.open(native witness of listener)   .None => fail "io_uring is unavailable"
ring.tune_tcp(listener)                                 accepted sockets inherit TCP_NODELAY
app = App.start<A>(id); res = Res.new(); rx = Bytes.with_capacity(64 KiB); pool = 64 empty Bytes of 4 KiB
push ACCEPT
loop:
    rc = ring.submit_and_wait(1)            -EINTR, -EAGAIN, -EBUSY: carry on. Other negative: fail
    res.tick(std.sys.Clock.wall())
    while (c = ring.pop_cqe()).ok:  dispatch on op
    ring.commit_cq()
```

- **ACCEPT** `res >= 0`: `take_accepted_fd()`. Over `max_conns`: close it. Otherwise fill a slot and push
  `push_poll_mshot`. Push the next ACCEPT either way. On `-EMFILE`, `-ENFILE`, `-ENOMEM` or `-ENOBUFS`, leave
  ACCEPT unarmed and push it again when a connection closes or the second changes. Other errors: push again.
- **POLL** `busy` or `closing`: only note a missing `URING_CQE_F_MORE`. Otherwise `pump(slot)`. Without `MORE`
  the poll is gone: when closing, finish the close, else arm it again.
- **SEND** `buf = ring.take_send_buf()` first. `res <= 0`: recycle `buf`, `busy = false`, `start_close`. Short
  write: add to `sent` and push the same buffer again from `sent`. Done: recycle `buf`, `busy = false`, then
  `start_close` if `last`, else `pump(slot)` at once, because the next request is usually already there.
- **CANCEL** nothing.

```text
pump(slot):                                  never called while busy or closing
    had = tail.len() > 0
    if had: std.mem.swap(tail, rx)   else: rx.clear()
    loop:
        if !ready:
            n = std.sys.Net.recv_upto(fd, mut rx, 16 KiB)
            WouldBlock: break            0 or other error: close = true, break
        ready = false
        to = rx.len(); rx.push_bytes(32 zero bytes)
        (used, last, ready) = answer_all(app, rx.view_of(), to, res)
        rx.truncate(to)
        keep rx[used..to] as the unfinished request
        if res.out.len() > 0: break
    put the unfinished bytes back into tail (swap back if had, else push_bytes)
    if res.out.len() > 0: push SEND of res.out, busy = true, and give res an empty buffer from the pool
    else if close or last: start_close(slot)

answer_all(app, buf, to, res) -> (used, last, ready):
    at = 0
    while at < to:
        if res.out.len() >= 256 KiB: return (at, false, true)
        match scan_head(buf, at, to, max_body):
            More: if to - at > 16 KiB without a complete head, answer 431 and return (to, true, false); stop
            Bad: answer status with Connection: close; return (to, true, false)
            Done: need = end + body_len. If need > to: stop, the body is incomplete
                  res.begin(head); app.handle(Req { .. }, mut res); res.finish()
                  at = need; if !keep_alive: return (at, true, false)
    return (at, false, false)
```

Reading until `WouldBlock` is required: a multishot poll reports a new event, not remaining data. One `SEND` per
connection at a time keeps replies in order and stops reading from a peer that does not read.

`start_close`: set `closing`. If `armed`, `ring.push_cancel_raw(poll user_data, CANCEL user_data)` and wait for
the POLL completion without `MORE`. Then close the fd with `std.sys.Net.close_quiet`, drop `tail`, bump `gen`
and free the slot. An fd is never closed while a POLL or SEND names it.

Every `push_*` that reports a full queue is retried once after `ring.submit_and_wait(0)`.

`tail` buffers above 64 KiB are dropped instead of kept. `pool` holds at most 256 buffers of at most 64 KiB.

### `bench/app`

`GET /` answers `ok` as text. `GET /allocs` answers `std.perf.heap_allocs()` in decimal. Arguments: port, workers.

### Acceptance

1. `curl -i http://127.0.0.1:PORT/` gives 200, `Content-Length: 2`, body `ok`. `curl -I` gives no body.
2. A Python script sends, and checks the exact replies for: two pipelined requests in one write, one request
   written a byte at a time, a POST with a 100 KB body in 1 KB writes, and each of: a bare LF, two
   `Content-Length` headers, `Content-Length : 5`, a 20 KB header. The last four get 4xx and a closed connection.
   The server still answers `/` afterwards.
3. `/allocs` rises by at most 64 between two reads with 100,000 requests in between on warm connections.
4. `strace -f -c` over 10,000 requests on one busy connection: at most 2 `recvfrom`/`read` and 2
   `io_uring_enter` per request. Under load with 64 connections: about 1 and far below 1.
5. `bench/run.sh` completes at the four loads, and its table is in PROGRESS.md next to `floor` and `rival`.

---

## Phase 2: routes, several workers, lasting connections

**Goal.** A framework someone can write an application with, and the first honest comparison with `pkg/http`.

### Files

`src/routes.blood` (new), changes in `app.blood`, `req.blood`, `worker.blood`, `bench/app`, `bench/rival`,
`examples/hello`.

### API

```blood
pub trait App {
    /// Declares the routes, once per worker at start.
    fn routes(mut r: Routes)
    fn start(worker: u64) -> Self from {}
    fn handle(mut app: Self, req: Req, mut res: Res)
}

pub fn Routes.on(mut r: Routes, method: Method, pattern: str, id: u32)
pub fn Routes.get(mut r: Routes, pattern: str, id: u32)       // also post, put, delete, patch
pub fn Req.route(r: Req) -> u32
pub fn Req.param(r: Req, i: u64) -> [u8] from { r }           // empty past the last parameter
```

Handlers `match req.route() { HOME => .., USER => .., _ => res.status(404) }` on `const` ids. The worker answers 404
and 405 (with `Allow`) itself, so `handle` only sees routes the application declared. An application that
declares no route gets every request with `route() == 0`.

Patterns: literal segments, `{name}` for one segment, and a last `{name...}` for the rest. At most 8 parameters.
A malformed pattern, a duplicate, or two parameter names at the same place fails at start with `IoKind.Invalid`
and the pattern as the path.

### Router

Built once per worker, then only read. Two structures, tried in this order:

1. **Static table**, for patterns without parameters. Open addressing over `keys: Vec<u64>` and
   `slots: Vec<u32>`, size the power of two at or above 4 times the entries, linear probing, key 0 empty.
   `path_key(buf, off, len) -> u64`: for `len <= 16` two `load_u64_le` at `off` and `off + 8`, each masked to the
   bytes inside the path (safe because of the 32 padding bytes), otherwise 8 bytes at a time; fold each word with
   `h = (h ^ w) * 0x9e37_79b9_7f4a_7c15`, then `h ^ (h >> 32)`, mix `len` in, and force it non-zero. A hit
   compares the full path with `std.bytes.eq`.
2. **Segment tree**, only when a pattern has parameters. Flat arrays: `Node { edge_from: u32, edge_count: u16,
   param: u32, rest: u32, leaf: u32 }` and `Edge { key: u64, len: u32, lit: std.bytes.Span, node: u32 }`, where
   `key` is the first 8 bytes of the segment masked to its length. Per segment: find `/` with a 32-byte scan,
   scan the node's edges comparing `key` and `len` (and the bytes past 8), else take `param` and record a `Span`,
   else `rest`. A literal beats a parameter. On a dead end, go back to the last node that also had `param`,
   kept in a fixed `[u32; 8]` stack.

Both end at a leaf: `Leaf { ids: [u32; 7], allow: Bytes }`, indexed by method, `u32.MAX` for none. `HEAD` uses the
`GET` id. Parameters go into a `[std.bytes.Span; 8]` in `Req`, written only for tree matches. Nothing allocates.
Percent-decoding stays with the application.

### Worker changes

- `workers > 1`: nothing but tests, since phase 1 already binds one `SO_REUSEPORT` listener per worker.
- Keep 8 ACCEPTs in flight with distinct `user_data`, so a burst of connections needs fewer turns.
- Idle sweep: `Conn.seen: i64` is set to the current second when a request is answered. On the first turn of a
  new second, scan the slots. One idle for `Options.idle_secs` (default 60) gets `ring.shutdown_rdwr`, which
  makes a stuck SEND or the POLL complete, and the normal close path runs. There is no timer in the ring: a
  worker with no traffic stays asleep and reaps on its next event.
- `ENOBUFS`, `EMFILE` recovery from phase 1 also retries on a new second.

### Acceptance

1. A route table of 40 patterns (30 static, 10 with parameters) answers 200 with the right id and parameters for
   all of them, 404 for 10 misses and 405 with `Allow` for 5 wrong methods. Checked by script.
2. Phase 1 acceptance still passes, now with `/allocs` as a route.
3. With 2 workers on CPUs 0-1, both workers serve (`/worker` answers the worker id) and the load runs clean.
4. The full benchmark plan below ran, 14 rounds, with `GET /` and `GET /users/42/posts/7` on both servers with
   the same 40-route table. Results in PROGRESS.md.

**Exit test.** Blud uses less CPU per request than the rival at every load, by more than the noise. If not, the
owner profiles before any other work starts.

---

## Later phases, in order of expected gain

The order is an expectation from reading the source and from the C probe. Phase 2's profile may change it.

**Phase 3: user-space path.** Goal: lowest CPU per request at pipeline depth 16, where the kernel's share is small
and our code dominates. Profile with `blood profile --lines` and read the assembly. Candidates: build flags first
(`--lto thin`, `--opt 3`, `--pgo`, `BLOOD_CPU=native`, always given to both servers); reuse one 32-byte window for
several short header lines instead of one load per line; write a whole reply in one reserved region
(`Bytes.write_spare`) instead of four appends; whole prebuilt replies for constant bodies; remove bounds checks the
prover keeps, using `requires`. Files: `head.blood`, `res.blood`. Accept each change by rule 5 of TEAM_RULES.

**Phase 4: socket path.** Goal: lowest CPU per unpipelined request. Two steps. First, with `std.sys.Uring` as it is,
try the other patterns of `bench/probe.c` inside the real server: multishot receive with provided buffers, waiting
for more than one completion, one more non-blocking turn before sleeping. Second, only if the probe shows a gain
beyond 10%, write our own ring binding with what `std` lacks: one-shot polls only while idle, replies without a
completion, multishot accept, fixed files and a registered ring descriptor. Prove each in the C probe before
writing it in Blood. An own ring needs `ffi` and `std.Unsafe`, which Blood refuses in fetched packages, so it has to
stay an optional second package.

**Phase 5: bodies and JSON.** `Res.json_of<T: std.Json>` writing straight into `out` through
`std.json.Writer.from_bytes`, with a fixed-width `Content-Length` patched afterwards so the body never moves.
Replies above 64 KiB send the application's buffer without copying it. Chunked request bodies. `Req.json<T>`.
Measured against the rival's `Response.json` on a 1 KB object and a 1 MB body.

**Phase 6: scaling.** One to three workers against one to three rival shards. Check that the cores stay
balanced with few connections (`SO_REUSEPORT` spreads by hash), and look for shared cache lines. Needs a second
machine or at least 8 cores for a result worth quoting, because client and server share this one.

**Phase 7: comfort that costs nothing.** `@derive` generating the route table and the `match` from annotated
handlers, compile-time route ids, middleware as plain inlined functions, typed parameters. Must not change a
single benchmark number. After it come the postponed items of TEAM_RULES.md: tests first, then an `epoll` fallback.

---

## Benchmark plan

One driver, one client, both in the repository and both working today: `bench/run.sh` and `bench/load.c`.

```sh
mkdir -p /tmp/blud
cc -O2 -o /tmp/blud/probe bench/probe.c
blood build bench_app.main -o /tmp/blud/app
bench/rival/stage.sh /path/to/blood /tmp/blud/rival
bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" \
    "floor=/tmp/blud/probe poll %P" "blud=/tmp/blud/app %P 1" "rival=/tmp/blud/rival %P"
```

- **Same everything.** Every round starts each server fresh, pinned to CPU 0, and drives it with the same client
  on CPUs 1-3, same path, same connections, same pipeline depth. Contenders alternate within a round.
- **Loads** are `THREADS CONNECTIONS PIPELINE`. Depth 1 at 16, 64 and 256 connections measures the kernel plus
  us. Depth 16 measures mostly us.
- **Same bytes.** `reply_bytes` must match between `blud` and `rival`.
- **Same build.** Same compiler, `BLOOD_CPU` and optimization flags for both Blood servers.
- **Same backend.** Check once per session that both servers hold an `anon_inode:[io_uring]` in `/proc/PID/fd`.
- **Report** median [min-max] CPU ns per request, requests per second, p99, and the machine line the driver
  prints. A claim of "faster" needs 14 rounds and a median gap wider than the difference between two runs of the
  same binary under two names. Measure that gap with every session.
- **`floor`** is a C server with the rival's socket pattern, no parsing and a fixed reply. It is a reference for
  the kernel's cost, not a contender.
