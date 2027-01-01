# Blud architecture

Written against Blood v0.0.30 source. No Blood code has been compiled yet. Everything that depends on the
compiler is marked **UNVERIFIED** and listed at the end with the way to check it. Paths without a prefix are in
the Blood repository.

## 1. What we are up against

`pkg/http` is not slow by accident. It already has an io_uring reactor, a SIMD head parser, a zero-allocation
router and a cached `Date`. Beating it means doing less, not doing the same thing more cleverly.

### What `pkg/http` does per request (read from the source, not measured)

Path: `serve_on` -> `pkg/http/server/uring_reactor.blood` -> `received_dispatch_mode` in
`pkg/http/server/app_service.blood`.

| Work | Where | Blud |
|---|---|---|
| `recv`, `SEND` through the ring, then a second `recv` attempt | `ur_drain_slot`, `ur_after_phase_change` | the same pattern, see section 3 |
| Each of these looks the descriptor up by number in a `Map<i32, u64>` inside a claimed `std.hot` box | `ur_recv_spare`, `ur_push_send_retry_slot`, `ur_push_poll_slot` | the fd sits in the connection slot |
| The route is matched twice: once for the body policy, once for the handler | `match_head_target`, then `populate_request_match` | once |
| Every header byte is classified twice (name token set, value set) and every header name length is tested | `walk_head`, `pkg/http/http.blood:1231` | one compare per 32 bytes, three names looked at |
| The receive buffer is moved out of the connection into a `Request` and back | `received_dispatch_mode` | the handler borrows it |
| The handler returns a `Response` with three owned `str`/body fields, which is then serialized | `App.handle`, `write_response_conn` | the handler writes the wire bytes directly |
| The finished reply is read back to check that it is not a 101 | `answer_is_101` | the writer cannot produce one |
| The deadline is pushed through a timer heap on each phase change | `ur_sync_timer` | one timestamp store, swept once a second |
| Per turn: at least three clock reads, and a ring `TIMEOUT` entry that any completion ends, so it is re-armed each turn | `wait_uring_turn` | one clock read, no timeout entry |
| When sharded with `fork`: an empty `recv` costs an extra `fcntl`, ring waits are sliced and timed | `net_try_then_wait`, `std/sys/net.blood:634`; `submit_and_wait_loop`, `std/sys/uring.blood` | dedicated threads, no pool or scope |

Each row is small. Together they are what there is to win, next to what the kernel costs anyway.

### What the kernel costs anyway (measured)

`bench/probe.c` is a C server with a fixed 103-byte reply and no parsing. It shows the socket pattern's cost alone.

Machine: Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44, loopback. Server on CPU 0, client on CPUs 1-3.
Command: `bench/run.sh 12 0.7 "3 16 1;3 64 1;3 256 1;3 64 16"` with the five modes, interleaved. CPU ns per
request, median [min-max] of 12 rounds. Uncommitted tree, `cc -O2`.

| Pattern | 16 conns | 64 conns | 256 conns | 64 conns, 16 pipelined |
|---|---|---|---|---|
| `poll`: poll, `recv`, ring `SEND`, `recv` again (as `pkg/http`) | 10062 [7487-13263] | 5645 [5030-10205] | 7938 [5045-16947] | 460 [402-883] |
| `reread`: the same without timeout entry and clock reads | 10182 [8676-12256] | 5880 [5283-14564] | 8873 [6570-18521] | 442 [397-654] |
| `mshot`: multishot receive into provided buffers, ring `SEND` | 12458 [10632-14907] | 8356 [7902-10380] | 7392 [6790-10633] | 632 [592-724] |
| `mshot-n`: the same, waiting for more completions | 11487 [9547-15564] | 8220 [7484-9420] | 8316 [7498-9060] | 586 [555-724] |
| `epoll`: `epoll_wait`, `recv`, `send` | 11232 [8950-16779] | 7994 [6339-20847] | 11792 [7650-22198] | 587 [520-734] |

An earlier run of 14 rounds agreed: `poll` and `reread` had the two lowest medians at 16 and 64 connections and
with pipelining, and `mshot` had the lowest at 256. At 256 the ranges overlap widely, and `poll` has the lowest minimum.

What this means:

- **Without pipelining the kernel takes about 5 to 10 microseconds per request.** With this socket pattern no
  framework goes below that, so the gain to win there is the user-space part of `pkg/http`, which is unmeasured.
  Expect a modest ratio.
- **With 16 pipelined requests the kernel takes under 0.5 microseconds per request.** There our own code is most
  of the cost, and a large ratio over `pkg/http` is possible.
- Multishot receive, the usual "fast io_uring" advice and the first draft of this design, lost at three of four
  loads. It may be the better choice for many connections, so phase 4 tries it again in the real server.

## 2. Threads: one shared-nothing worker per core

`serve` opens one `SO_REUSEPORT` listener per worker (`std.sys.ListenOptions { reuse_port: true }`,
`std/sys/net.blood`) and starts each worker with `std.sys.Thread.spawn` (`std/sys/thread.blood`):

```blood
pub fn Thread.spawn<A: ?Discard + std.Portable, T: ?Discard + std.Portable>(
    move arg: A, options: Thread.Options = Thread.Options {}, entry: (move A) -> T,
) -> std.Result<Thread<T>, Thread.SpawnError<A>> needs { Threads }
```

A worker owns its ring, connections, buffers, router, `Date` and application state. Nothing is shared and there
is no atomic on the request path.

| Alternative | Why it loses |
|---|---|
| `fork` on `std.tasks.PoolTasks` (what `pkg/grpc` and sharded `pkg/http` do) | Inside a live task scope every ring wait is sliced, with two more clock reads, and an empty `recv` costs an extra `fcntl`. Dedicated threads take the short path in both functions. |
| One acceptor handing sockets to workers | A cross-thread hand-over per connection and a shared queue. It balances better with few connections. Phase 6 looks at that. |
| One reactor plus a worker pool | Two thread hops per request. |

The ring must be opened on the thread that uses it: `std.sys.Uring.open` sets `IORING_SETUP_SINGLE_ISSUER`.

Limits that follow from `Thread.spawn`: `entry` captures nothing and may only use shareable, stateless services.
So the application is a type parameter and builds its own state on the worker.

## 3. Event loop and I/O pattern

Ring: `std.sys.Uring` (`std/sys/uring.blood`), 512 submission and 2048 completion entries, opened with
`SINGLE_ISSUER | DEFER_TASKRUN`. Those flags and the buffer ring work on this kernel (checked with a C probe).

```blood
pub fn std.sys.Uring.open(listener: std.sys.NativeSocketFd) -> std.Option<std.sys.Uring> needs { std.sys.Net }
pub fn std.sys.Uring.push_accept(mut u, listen_fd: NativeSocketFd, user_data: u64) -> bool needs { std.sys.Net }
pub fn std.sys.Uring.push_poll_mshot(mut u, fd: NativeSocketFd, user_data: u64) -> bool needs { std.sys.Net }
pub fn std.sys.Uring.push_send(mut u, fd: NativeSocketFd, move tx: std.bytes.Bytes, from: u64, user_data: u64) -> std.sys.UringSendPush needs { std.sys.Net }
pub fn std.sys.Uring.push_cancel_raw(mut u, target_user_data: u64, user_data: u64) -> bool
pub fn std.sys.Uring.submit_and_wait(mut u, min_complete: u32) -> i32
pub fn std.sys.Uring.pop_cqe(mut u) -> std.sys.UringCqe
pub fn std.sys.Uring.take_send_buf(mut u) -> std.bytes.Bytes
pub fn std.sys.Uring.take_accepted_fd(mut u) -> std.Option<std.os.Fd>
pub fn std.sys.Net.recv_upto(fd: std.os.Fd, mut into: std.bytes.Bytes, max_bytes: u64) -> u64 fails { std.sys.IoError }
pub fn std.sys.Net.native_fd_borrowed(fd: std.os.BorrowedFd) -> std.Option<std.sys.NativeSocketFd> needs { std.sys.Net }
```

(`mut u` is `mut u: std.sys.Uring` throughout.)

**Pattern (`reread`).** One multishot poll per connection for its whole life. When it reports, `recv` into the
worker's buffer, answer everything complete, queue one `SEND`. When the `SEND` completes, `recv` again at once
instead of waiting for the poll. One `io_uring_enter` submits a whole turn's replies.

- It is the cheapest or equal cheapest at three of four measured loads.
- At most one operation besides the poll is pending per connection, so replies cannot overtake each other, and a
  peer that does not read is not read from. Backpressure needs no code.
- `recv` writes straight into our buffer.

| Alternative | Why it loses |
|---|---|
| Multishot receive with provided buffers | Measured slower at 3 of 4 loads. `std` offers only `copy_buf_into`, a second copy. 128 buffers per ring fail with `ENOBUFS` under bursts. Backpressure needs cancel and re-arm. |
| `std.sys.Poll` (`epoll`) with `send` | One more syscall per reply, slower in the table at every load. Planned as a fallback where io_uring is blocked. |
| Our own ring binding | It could drop the completion of each `SEND`, poll only idle sockets and use fixed files. It needs `std.Unsafe`, which Blood refuses in fetched packages, so applications could not depend on Blud normally. Phase 4, only if the C probe shows over 10%. |
| `SQPOLL` | Burns a core per ring. |

The pattern lives in `worker.blood` alone. Parser, router and writer see only bytes, so it can be replaced.

**Waiting.** `submit_and_wait(1)`. No `TIMEOUT` entries: `push_timeout` completes on any other completion, so it
would have to be queued again every turn.

## 4. Connections and buffers

- **Slots.** `Vec<Conn>` indexed by slot, free list, generation counter. `user_data` carries op, generation and
  slot, so a completion reaches its connection with one index. `std.SlotMap` loses: it is dense, so removal moves
  another connection, whose slot number is inside pending ring operations.
- **Receive: one buffer per worker, not per connection.** Requests usually arrive whole, are answered from the
  worker's 64 KiB buffer and leave nothing behind. That buffer stays in L1/L2, and an idle connection holds no
  memory beyond its slot. Only an unfinished request moves into the connection's own `tail`, by swapping the
  buffers (`std.mem.swap`), so a growing body is not copied on each read.
- **Padding.** 32 zero bytes follow the received bytes before parsing. Loads near the end stay in bounds without a
  tail case, and the zero is a control byte that stops every scan.
- **Send: a pool of `Bytes` per worker.** The ring takes the reply buffer by `move` and gives it back with the
  completion. `std.bytes.Bytes` is a 24-byte owner, so both moves are cheap.

## 5. Parser

One pass, offsets only (`std.bytes.Span`), no allocation. The idea: in a valid head the only bytes below 32 are
the line ends (and rare tabs). So a single compare, `(std.simd.u8x32.load(buf, p) < 32u8).bitmask()`, finds the
line end and refuses bare LF, NUL and every other control byte at the same time.

Only headers whose first four bytes are `conn`, `cont` or `tran` are looked at. Everything else is skipped and can be
found later with `Req.header(name)`, which costs only the handlers that ask.

Strict where it matters: two lengths, a length with `Transfer-Encoding`, a space before the colon, a folded line, a
bare LF or a wrong version are refused and the connection closes. Loose where framing is not affected: `Host` is not
required, other header names and values are not validated.

| Alternative | Why it loses |
|---|---|
| Reuse the `pkg/http` parser | It classifies every byte with table lookups and depends on a package that brings TLS with it. |
| Index all headers into an array | Work for every header on every request, mostly unread. |
| 64-byte vectors | `docs/guide/perf.md` advises two `u8x32` on the default `x86-64-v3` target. |
| A table-driven state machine | One branch per byte. |

## 6. Router (phase 2)

Patterns without parameters go into an open-addressing hash table keyed by the path, hashed 8 bytes at a time.
Patterns with parameters go into a segment tree in flat arrays. The static table is asked first. A match ends in a
leaf with one route id per method, so 405 costs nothing extra. Everything is built once per worker at start and
parameters are spans in a fixed array.

`match req.route() { HOME => .., USER => .. }` then lets the compiler build a jump table and inline the handlers.

| Alternative | Why it loses |
|---|---|
| A table of stored `fn(Req, mut Res)` | An indirect call per request, and no inlining. Stored functions cannot capture or declare `needs`. |
| A tree for everything | A 3-segment static path costs three searches instead of one hash and one compare. |
| `std.Map` | A general hash that cannot use our padding for whole-word loads. It is simpler, so it replaces our table if the measured gain is noise. |
| Generating the match at compile time | The best end state. It needs a deriver, so it waits for phase 7. |

## 7. Handler API

```blood
namespace hello

const HOME: u32 = 0
const USER: u32 = 1

pub struct Hello {}

impl blud.App for Hello {
    fn routes(mut r: blud.Routes) {
        r.get("/", HOME)
        r.get("/users/{id}", USER)
    }
    fn start(_worker: u64) -> Self { Hello {} }
    fn handle(mut _app: Self, req: blud.Req, mut res: blud.Res) {
        match req.route() {
            HOME => res.text("hello")
            USER => res.text(req.param(0))
            _ => res.status(404)
        }
    }
}

pub fn main() -> u8 {
    provide { std.sys.Host, std.sys.Threads.Live } {
        try { blud.serve<Hello>(blud.Options { port: 8080, workers: 4 })?; 0 } catch {
            std.sys.IoError { kind, path } => { std.sys.Stdio.eprintln("blud: $path: ${kind.message()}"); 1 }
        }
    }
}
```

The application is a type parameter on a trait, as `grpc.FastUnaryHandler` is (`pkg/grpc/reactor_server.blood`). The
handler gets a borrowed request and writes the reply into the buffer that goes to the socket. `mut app` is the
worker's private state, so counters, caches and scratch buffers need no lock.

**Known cost:** Blood traits are pure. A method of an `impl` cannot declare `needs` (`docs/guide/effects.md`), so a
handler cannot open a file, query a database or call `std.sys.Clock`. It can use its own state,
`std.perf.now_ns()` and anything pure. For the first phases this is enough and keeps the hot path direct. Real
applications need I/O, so phase 7 adds a second entry point over a `shareable service`.

| Alternative | Why it loses |
|---|---|
| `service App` with a layer, like `http.App` | It allows `needs`. But only stateless layers can enter a dedicated thread, so per-worker state would have no home, and whether the call is direct is UNVERIFIED. |
| Return a `Response` value | Builds owned strings and then copies them into the wire buffer. |
| Closures per route | Stored closures cannot capture, and each is an indirect call. |

## 8. Writing replies

- **Head templates.** For each content type the whole head up to `Content-Length: ` is prebuilt. A 200 reply is:
  copy about 110 bytes, print the length, copy `\r\n\r\n`, copy the body.
- **Date.** One wall-clock read per turn. When the second changed, 29 bytes are overwritten in each template.
- **One buffer, one `SEND` per turn and connection**, also for pipelined requests.
- **Framing is the writer's job.** The application passes a body and cannot set `Content-Length`. Each request gets
  exactly one reply: a second call is ignored, a missing one becomes a 500.

| Alternative | Why it loses |
|---|---|
| Vectored send of head and body | `std.sys.Net.send_vectored2` is a syscall per reply outside the ring, and the ring binding has no vectored send. For small bodies the copy is cheaper than a second segment. Above 64 KiB it may win: phase 5. |
| Format the head per request | That is the cost we remove. |
| Omit `Date` | RFC 9110 asks for it, and it costs a copy of 37 bytes. The rival sends it too. |

## 9. Keep-alive, limits, pipelining

HTTP/1.1 stays open unless the request says `Connection: close`. HTTP/1.0 always closes. All complete requests in the
buffer are answered before the send. Once 256 KiB of replies are queued, parsing stops and resumes after the send.

Limits: head 16 KiB (431), body `max_body` 1 MiB (413), `max_conns` per worker, idle timeout from phase 2. Idle
connections are swept on the first turn of a new second. A worker with no traffic sleeps and sweeps at its next
event, which saves a timer and costs only late reaping of a server nobody uses.

## 10. Failures

- **A trap kills the process.** A standalone Blood binary aborts on a trap in any thread (`std/sys/thread.blood`).
  So nothing a client sends may reach an unchecked index, subtraction or conversion: lengths are checked once at
  the boundary and the padding covers the rest. A bug in a handler takes the server down.
- **Containing that** needs no code of ours: run several processes with one worker each and `reuse_port`, under a
  supervisor. Workers share nothing, so this should cost no speed (unmeasured). It needs one option, setting
  `reuse_port` with a single worker, to be added when someone wants it.
- **Socket errors** close one connection. Running out of descriptors pauses accepting. A failing
  `io_uring_enter` ends the worker, and `serve` returns the error once the others end.
- **No io_uring** (blocked by a container, or an old kernel): `serve` fails at start with a clear message.

## 11. Allocations in the steady state: none

Receive buffer, reply pool, templates, router and slots are allocated at start or when a connection count is
reached for the first time. `std.sys.Uring` moves our buffers and reuses its slot vectors. Checked with
`std.perf.heap_allocs()`, which counts per thread.

## 12. UNVERIFIED until a compiler is present

| # | Assumption | How to check | If it is wrong |
|---|---|---|---|
| 1 | `app.handle(..)` on a type parameter is a direct, inlinable call | `blood profile bench_app.main --fn answer_all --asm`: no call through a register | Move dispatch into the application's own loop, or use a service |
| 2 | A generic function can be called inside a `Thread.spawn` entry as `worker_main<A>(move args)` | `blood check`. Precedent: `serve_unary_shards<H>` in `pkg/grpc` calls a generic worker inside `fork`, not inside `Thread.spawn` | Spawn from the application's `main` with a concrete closure |
| 3 | `std.os.Fd` and the option struct are `std.Portable`, so a listener can move into a thread | `blood check`. `Channel<std.os.Fd>`, which needs the same bound, is used in `bench/io-uring` | Open the listeners on the workers and report errors through the join |
| 4 | Trait functions without `self` are called as `App.start<A>(id)` | `blood check`. Precedent: `std.Default.default<T>()` in `std/num_tests.blood` | Pass a `make` function pointer to `serve` |
| 5 | `req` may borrow `rx` while `res` is written and `app` is mutated in one call | `blood check`. They are separate locals, not fields of one borrowed struct | Pass offsets and the slice separately |
| 6 | `Conn` with an `Option<std.os.Fd>` works in a `Vec` with `push` and replace | `blood check`. Precedent: `UnarySlot` in `pkg/grpc` | Keep the fds in their own `Vec` |
| 7 | `requires to + 32 <= buf.len()` removes the bounds checks of the SIMD loads | `blood profile --static` and `--prove` | Accept one compare per load |
| 8 | `@overflow(wrap)` and `@inline` have the expected effect across files of one package | `--asm` on `scan_head` | Put the helpers into one file |
| 9 | `.` can be a workspace member beside nested members | `blood check` at the root | Move the library into `blud/` |
| 10 | With dedicated threads and no pool, `submit_and_wait` and `recv_upto` take their short paths | `strace -f`: no `EXT_ARG` waits, no `fcntl` after an empty `recv` | Measure what it costs. Nothing else to do without our own ring |
| 11 | No allocation per request inside `std.sys.Uring` and `recv_upto`, including the `WouldBlock` failure | `/allocs` in the benchmark app | Report it, and look at our own ring earlier |
| 12 | Blud beats `pkg/http` at all | The benchmark plan in PLAN.md | Profile, then reorder the phases |
