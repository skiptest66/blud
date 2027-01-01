# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phases 2 and 3 are specified for coding. Later phases are fixed in goal and order only.

Notation: "turn" is one pass of the event loop, "slot" is one connection's index.

| Phase | What | State |
|---|---|---|
| 0 | Toolchain, rival, C floor | done |
| 1 | One worker that serves HTTP | done |
| 2 | Routes, handlers that do I/O, reply headers, idle timeout | next |
| 3 | JSON and large replies | specified |
| 4 | Several workers against several rival shards | outline |
| 5 | Handlers that wait without stalling their neighbours | outline |
| 6 | The last percent: socket path, then parser and writer | outline |
| 7 | Comfort that costs nothing | outline |

### Why this order

- **The socket path (old phase 4) waits.** Of the patterns `bench/probe.c` already has, none beat the current one by
  10% in a screening run at 64 connections: the best was 3% lower, inside the noise, and three were 17% to 62% higher
  (ARCHITECTURE.md section 1). What is left needs our own ring binding, which fetched packages cannot use.
- **The user-space path (old phase 3) waits too.** For `GET /` Blud is within about 6% of the C floor at 16
  and 64 connections, with and without pipelining. Tuning it before routes, headers and JSON exist would be done twice.
- **JSON goes first**, because that is where user-space time is. In a spike, writing a 1.1 KB object straight into the
  reply buffer took 1284 ns per request at pipeline depth 16, `std.json.encode` plus a copy 1832 ns, and `pkg/http`
  1958 ns.
- **Handler I/O moves from phase 7 to phase 2.** It turned out to cost nothing and to make the API smaller.

Phases 0 and 1 are in the code and in PROGRESS.md. Their original text is in git at `7486cef:PLAN.md`.

---

## Phase 2: routes, handlers that do I/O, lasting connections

**Goal.** A framework someone can write an application with: route table, path parameters, reply headers, state per
worker, and handlers that open files and query databases.

Do the steps in this order. Each ends with a program that runs, so each can be committed.

1. Entry point without the `App` trait. 2. Routes. 3. Reply headers. 4. Idle timeout. 5. Shared bench table, benchmark.

### Files

| File | Change |
|---|---|
| `src/app.blood` | Remove `App` and `WorkerArgs`. New `Worker`, `Worker.id`, `Worker.run`, `Worker.close`, new `serve` |
| `src/worker.blood` | Rename the internal `Worker` to `Loop`. `<A: App>` and `mut app` become a `handle` parameter |
| `src/routes.blood` | New: `Routes`, `find_route` |
| `src/req.blood` | `route`, `param`, `param_u64`. `Req` loses `@derive(Copy)`: at 80 bytes `blood lint` objects, and handlers borrow it |
| `src/res.blood` | `header`, new `send`, `Kind` becomes `priv`, `res_unmatched` |
| `src/head.blood` | `Head`, `Scan`, `scan_head`, `find_header` and the fields become `priv`: applications use `Req` |
| `src/conn.blood` | `seen` |
| `bench/table/{package.blood,table.blood}` | New: the 40 patterns both bench servers use |
| `bench/app`, `bench/rival`, `bench/rival/stage.sh`, `bench/run.sh`, `bench/accept.py` | See "Bench" |
| `examples/hello` | The example below, README.md accordingly |

### API (fixed: changing it stops for the owner)

```blood
/// What one worker thread serves with. The application's worker function gets it.
pub linear struct Worker { priv id: u64, priv listener: std.os.Fd, priv options: Options, priv routes: Routes }
pub fn Worker.id(w: Worker) -> u64
/// Serves on the calling thread. Returns only when the ring fails.
pub fn Worker.run(move w: Worker, handle: (Req, mut Res) -> ()) -> Result<(), std.sys.IoError>
    needs { std.sys.Net, std.sys.Clock }
/// For a worker function that cannot start.
pub fn Worker.close(move w: Worker) needs { std.sys.Net }

pub fn serve(options: Options, routes: Routes, worker: (move Worker) -> Result<(), std.sys.IoError>)
    needs { std.sys.Net, std.sys.Threads } fails { std.sys.IoError }

pub fn Routes.new() -> Routes
pub fn Routes.on(mut r: Routes, method: Method, pattern: str, id: u32)
pub fn Routes.get(mut r: Routes, pattern: str, id: u32)        // also post, put, delete, patch

pub fn Req.route(r: Req) -> u32
pub fn Req.param(r: Req, i: u64) -> [u8] from { r }            // not percent-decoded, empty past the last
pub fn Req.param_u64(r: Req, i: u64) -> Option<u64>            // std.bytes.parse_u64, whole parameter or .None

pub fn Res.header(mut r: Res, name: str, value: [u8])          // before the finishing call
pub fn Res.send(mut r: Res, code: u16, content_type: str, body: [u8])
```

`Options` gains `idle_secs: i64 = 60`. `Res.text`, `html`, `json`, `bytes` and `status` stay as they are.

```blood
const HOME: u32 = 0
const USER: u32 = 1
const HOST: u32 = 2

priv fn host(mut res: blud.Res) needs { std.sys.Fs } {
    match (try std.sys.Fs.read("/etc/hostname")) {
        .Ok(name) => res.text(name)
        .Err(_) => res.status(500)
    }
}

/// Runs on each worker's thread. Its locals are the worker's own state.
priv fn worker(move w: blud.Worker) -> Result<(), std.sys.IoError>
    needs { std.sys.Net, std.sys.Clock, std.sys.Fs }
{
    let hits: u64 = 0
    w.run() { req, mut res =>
        hits += 1
        match req.route() {
            HOME => res.text("hello, request $hits")
            USER => match req.param_u64(0) { .Some(id) => res.text("user $id"), .None => res.status(400) }
            HOST => host(mut res)
            _ => res.status(404)
        }
    }
}

// in main, inside `provide { std.sys.Host, std.sys.Threads.Live }`:
let routes = blud.Routes.new()
routes.get("/", HOME)
routes.get("/users/{id}", USER)
routes.get("/host", HOST)
blud.serve(blud.Options {}, routes, worker)?
```

### Step 1: entry point

- `handle` is passed down `run`, `polled`, `sent`, `pump` and `answer_all` as a parameter. A closure may not be stored
  in a field.
- `serve` must give `worker` itself to `std.sys.Thread.spawn(move Worker { .. }, worker)`. Wrapping it in
  `{ move w => worker(move w) }` is refused: a thread entry captures nothing, callbacks included.
- `serve` checks the routes before it binds (`routes.bad`), and gives each worker `routes.clone()`. The join loop keeps
  the first `.Err`.
- `blood lint` wants `std.sys.Clock` out of the `needs` of `serve`: only `Worker.run` uses it.

### Step 2: routes

**Patterns.** Literal segments, `{name}` for one non-empty segment, and `*name` as the last segment for the rest of the
path, which may be empty. At most 8 parameters. This is `pkg/http`'s syntax, so both bench servers read one table.
Names are documentation, parameters are numbered from 0. A pattern is refused when it does not start with `/`, has an
unfinished brace, more than 8 parameters, a `*name` before the end, or a method and place already taken. `on` keeps
the first refused pattern in `bad: Option<str>`, and `serve` fails with
`std.sys.IoError { kind: .Invalid, path: pattern.clone() }`.

**Dispatch.** The worker answers 404 and 405 itself and keeps the connection open. An application that wants its own
404 registers `/*rest`. `HEAD` uses the `GET` route. A literal segment beats a parameter, which beats the rest, and the
path decides before the method: `DELETE /users/me` is 405 when only `GET /users/me` exists, even if
`DELETE /users/{id}` does.

**Structure.** One tree of segments in flat arrays. Every child except the rest is found through one hash table.

```blood
@derive(Copy)
priv struct Node {        // index 0 is the root, so 0 also means "no child"
    key: u64 = 0          // first 8 bytes of a literal segment, zero-filled
    parent: u32 = 0
    len: u32 = 0          // u32.MAX for a `{name}` node: no real segment has it
    off: u32 = 0          // where the segment is in `text`
    param: u32 = 0        // child for `{name}`
    rest: u32 = 0         // leaf of `*name`
    leaf: u32 = 0         // leaf of a pattern that ends here
}
pub struct Routes { nodes: Vec<Node>, slots: Vec<u32>, ids: Vec<u32>, text: std.bytes.Bytes, bad: Option<str> = .None }
```

- `slots` is open addressing over node numbers, 0 empty, linear probing, length a power of two and at least 4 times
  `nodes.len()`. When it gets too small, allocate double and insert all nodes again.
- `slot_hash(key, parent, len)`: `h = (key ^ parent << 32 ^ len) * 0x9e37_79b9_7f4a_7c15`, then `h ^ (h >> 32)`, masked.
  `@overflow(wrap)`: only the product wraps.
- `segment_key(buf, at, len)`: `std.bytes.load_u64_le(buf, at)`, masked to `len * 8` bits when `len < 8`. The 32 zero
  bytes after the received bytes make that safe. In `text`, push 8 zero bytes after each pattern for the same reason.
- `child(r, parent, buf, at, len)` compares `key`, `parent` and `len`, and past 8 bytes the whole segment with
  `std.bytes.eq` on `text.view_of()[a..b]`.
- `ids` holds 6 ids per leaf, one per method with `HEAD` mapped to `GET`, and `u32.MAX` for none. Leaf 0 is a dummy
  full of `u32.MAX`, so an unmatched path needs no extra branch. `u32.MAX` is refused as a route id.
- `walk(r, buf, node, at, end, mut params, n) -> (u32, u64)` returns leaf and parameter count, and calls itself for the
  next segment. The segment ends at the next `/` (`(std.simd.u8x32.load(buf, p) == 47u8).bitmask()`) or at `end`. Try
  the literal child, then `param` if the segment is not empty, then `rest`. Each node is entered at most once per
  request, and the depth is that of the longest pattern.

`answer_all` owns `params: [std.bytes.Span; 8]` once per call. `Req` gets `priv route: u32` and
`priv params: [std.bytes.Span]` (the slice `params[0..n]`), so nothing is cleared per request.

`res_unmatched(mut r, routes, leaf)` is `@cold`: leaf 0 gives 404, any other 405 with `Allow` built from the ids
(`GET` adds `HEAD`).

### Step 3: reply headers

`Res.extra: Bytes` holds finished lines `name: value\r\n`. Without `header` there is no redirect, cookie or CORS.

- 200 from a template: after the length, `if r.extra.is_empty()` push `\r\n\r\n` as today, else `\r\n`, `extra`, `\r\n`,
  then clear it. `write_other` does the same. One predictable branch per request, and `extra` is empty at every
  `res_begin`.
- Bytes below 32 except tab, and 127, become a space in a value, so a value from a client cannot add a header.
- `header` ignores a name that is empty or has a byte `is_name_byte` refuses, and `Content-Length` and
  `Transfer-Encoding`, because framing is the writer's job. Say so in its doc comment.
- `send` takes the content type as text, cleaned like a value. Any code and any type other than the four templates go
  through `write_other`.

### Step 4: idle timeout

- `Conn.seen: i64` is `w.res.second`, set when a slot is opened and when a `SEND` completes. So `idle_secs` limits both
  silence and the time one request may take to arrive.
- When `res_tick` says the second changed, scan the slots: open, not closing and `second - seen > idle_secs`. Not busy:
  `start_close`. Busy: `ring.shutdown_rdwr`, and the failed `SEND` closes it.
- No ring timer. A worker without any event sleeps and sweeps at its next one.

### Bench

- **The 40-route table lives in `bench/table/table.blood`**: package `table`, `pub fn patterns() -> Vec<str>`, one
  literal per line, the index is the route id, all `GET`. `bench/app` depends on it as a workspace member. `stage.sh` copies
  `bench/table` into its workspace beside the rival. `accept.py` reads the literals out of the file with a regular
  expression. So no list exists twice.
- Ids 0 to 3 are `/`, `/users/{id}/posts/{post}`, `/allocs`, `/worker`. The other 36 look like a REST API: 27 more static
  ones and 9 with parameters. They include `/users/me` beside `/users/{id}`, one `*path`, and two literals of equal
  length that differ only after the 8th byte.
- Both servers answer id 0 with `ok` and id 1 with parameter 1. `bench/app` answers `/allocs` and `/worker` (the worker
  id) with numbers, and every other id with `ID P0 P1 ..`; the rival answers `ok` to those. `bench/app` also registers
  `POST /` as id 0 for `accept.py`.
- `run.sh` passes `LOAD_PATH` (default `/`) to `load`, which already takes a path.

### Acceptance

1. `accept.py` passes, extended with: all 40 routes give their id and parameters, 10 misses give 404, 5 wrong methods
   give 405 with `Allow`, and the connection survives each of them. A header value with `\r\n` in it stays one line.
   `/allocs` still rises by at most 64.
2. `examples/hello`: `/host` answers the host name. A table with `/a/*x/b` makes `serve` fail and name the pattern.
3. Two workers on CPUs 0-1: `/worker` shows both ids over 50 connections.
4. With `idle_secs: 2` an idle connection and a half-sent request are closed within 4 s of traffic on another one.
5. The benchmark plan below, 14 rounds, with `/` and `/users/42/posts/7`, against the phase 1 binary and the rival.

**Exit test.** Less CPU per request than the rival at every load, and `GET /` within the noise of phase 1. The spike cost
of the route table was 282 ns against 272 ns at depth 16 (10 rounds, ranges overlap). If the exit test fails, profile
before any other work starts.

**Cut from the earlier plan:** a second table for static paths (one structure does both, and a parameter route no longer
pays for a static miss), 8 accepts in flight (no load needs it), and the rule that an application without routes gets
everything (`/*rest` says it).

---

## Phase 3: JSON and large replies

**Goal.** Replies that applications really send. The handler's value goes into the reply buffer once: no intermediate
string, no second pass to count, no copy, no allocation.

Spike numbers, below the 14-round rule, so they give a direction and not a claim. CPU ns per request, median
[min-max] of 8 rounds of 0.5 s, Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44. A throwaway tree on top of
`dda2bfb`, release build, driven by `bench/run.sh` with a path added. Both servers build the same object of 12 items, 1151 bytes as JSON, for every request.

| Load | direct into the reply | `res.json(std.json.encode(v))` | `pkg/http` `Response.json` |
|---|---|---|---|
| `/json`, 3 64 1 | 4402 [4255-7776] | 4746 [4520-5193] | 7464 [7032-7555] |
| `/json`, 3 64 16 | 1284 [1234-1456] | 1832 [1626-1983] | 1958 [1891-2471] |
| `/big`, 100 KB text, 3 16 1 | not tried | 27023 [25157-28827] (`res.text`) | 26855 [26184-27784] |

So at depth 16 JSON without the direct path gains little over `pkg/http`, and large replies gain nothing today.

### API

```blood
pub fn Res.json_of<T: std.Json>(mut r: Res, code: u16, value: T)
/// Replies with what `body` appends to the reply buffer.
pub fn Res.write(mut r: Res, code: u16, content_type: str, body: (mut std.bytes.Bytes) -> ())
pub fn Req.json<T: std.Json>(r: Req) -> T fails { std.json.Bad }
```

### Mechanism

- `open_body` writes the head with `Content-Length: ` and 10 spaces, then the body goes right after the head, and
  `close_body` writes the length right-aligned over the spaces. Spaces before a header value are legal (RFC 9112,
  section 5), so the body never moves. `curl` accepts it (tried).
- `json_of` calls `std.Json.to_json(value, mut out.slice_mut(a, b), mut at)` itself. That method counts what does not fit
  (`std/json.blood:290`), so: resize `out` by `r.room` zero bytes, encode, and if `at > room` set `room = at + at / 8`
  and encode again. `room` keeps its size, so the second pass happens only when bodies grow. `std.json.encode` instead
  encodes everything above 256 bytes twice, allocates, checks UTF-8 and leaves a copy to us.
- `write` shows the handler the whole buffer. If it is shorter afterwards than before, the handler removed earlier
  replies: answer one 500 and close.
- `HEAD` and 204/304: encode, then truncate to the end of the head. `Req.json` runs `std.Json.from_json` on the body
  slice and refuses anything but white space after the value.

### Candidates

One change per measurement, 14 rounds, always with `blud-again`. "Noise" is the distance between the two.

| # | Change | Measured with | Dropped when |
|---|---|---|---|
| 1 | `json_of` | `/json` at `3 64 1` and `3 64 16`, against `res.json(std.json.encode(v))` and the rival | Gain at depth 16 inside the noise (the spike says 30%) |
| 2 | `KEEP_MAX` 1 MiB, with a limit of 16 MiB on what the pool holds. Today a reply above 64 KiB frees and grows its buffer every time | `/big` at `3 16 1` and `3 64 1` | Gain inside the noise |
| 3 | `write` | `/big` built in place, against `res.text` of the same text, after candidate 2 | Gain inside the noise. Then the function goes too |
| 4 | `Req.json` | `POST /json` with 1.1 KB at `3 64 16`, against `std.json.decode` of a copied `str` | Not faster: then use `std.json.decode` inside it |

Build flags are settled and not repeated here: `--opt 3` gives the identical binary, `--lto full` gave no gain in 8
rounds (`/` 281 against 289 ns, `/json` 1378 against 1277 ns), and `--pgo` does not link here, because
`libclang_rt.profile` is missing.

### Bench changes

- `bench/app` and `bench/rival` get `/json` and `/big` in place of two static routes of the table, with the object
  built by one function in `bench/table`.
- `load.c` must read the whole first reply (it takes one `recv` as the reply length, which fails above 64 KB) and take
  a request body from `LOAD_BODY`.
- `reply_bytes` may differ by the padding of the length, at most 9 bytes.

**Acceptance.** `/json` equals the rival's body byte for byte, `HEAD /json` has the same length and no body, a pipelined
mix of `/`, `/json` and `/big` comes back in order, `/allocs` stays flat over 100,000 `/json` requests apart from what
building the object itself allocates, and the table of the four candidates is in PROGRESS.md.

---

## Later phases

**Phase 4: several workers.** One to three workers against one to three rival shards on the same CPUs (as
`run_http_shards` in the Blood repository's `bench/io-uring/src/server.blood`). It is mostly measuring, and it is how servers
really run. In a task pool `pkg/http` pays extra `fcntl` calls and sliced waits (ARCHITECTURE.md section 2), so the
distance may grow. Also measure the balance with few connections, because `SO_REUSEPORT` spreads by hash: if the busiest
worker takes more than 1.5 times its share at 64 connections, try one acceptor that hands sockets out, and keep it only
if p99 falls and CPU does not rise. Client and server share 4 cores here, so results above 2 workers are weak.

**Phase 5: handlers that wait.** Since phase 2 a handler may block, and then its whole worker waits. Until this phase
the answer is more workers than cores. Measure first how far that goes: a route that sleeps 5 ms for 10% of the
requests, 4, 16 and 64 workers, throughput and the p99 of the cheap route. Only if the cheap route suffers: a
`res.later()` that parks the connection, and a pool of plain threads that runs the slow part and wakes the ring through
`std.sys.UringWake`. The direct path must not change by one branch. `pkg/http/server/offload.blood` is the rival. This
phase also ships the first database example, with `pg` or `bsqlite`.

**Phase 6: the last percent.** Two parts, each with its own stop rule.
Socket path: add to `bench/probe.c` what `std.sys.Uring` lacks (fixed files, `SEND` without a completion on top of the
current pattern, `RECV` through the ring instead of `recv(2)`, multishot accept) and measure at 16, 64 and 256
connections, 14 rounds. Nothing is written in Blood unless one of them is 10% below `reread` at two loads. An own ring
needs `ffi` and `std.Unsafe`, which Blood refuses in fetched packages, so it would stay an optional second package.
User-space path: at depth 16 with a request of ten headers, as browsers send, and the 40-route table. Candidates: one
32-byte window for several short header lines, one reserved region per reply instead of several appends,
`@inline(always)` on the handler chain, `--pgo`, a static-path table in front of the tree. Files: `head.blood`, `res.blood`,
`routes.blood`.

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
  on CPUs 1-3, same path, same connections, same pipeline depth. Contenders alternate within a round.
- **Loads** are `THREADS CONNECTIONS PIPELINE`. Depth 1 at 16, 64 and 256 connections measures the kernel plus
  us. Depth 16 measures mostly us.
- **Same bytes.** `reply_bytes` must match between `blud` and `rival`.
- **Same build.** Same compiler, `BLOOD_CPU` and optimization flags for both Blood servers.
- **Same backend.** Check once per session that both servers hold an `anon_inode:[io_uring]` in `/proc/PID/fd`.
- **Report** median [min-max] CPU ns per request, requests per second, p99, and the machine line the driver
  prints. A claim of "faster" needs 14 rounds and a median gap wider than the one between `blud` and `blud-again`.
- **`floor`** is a C server with our socket pattern, no parsing and a fixed 103-byte reply. It is a reference for the
  kernel's cost on `/`, not a contender.
