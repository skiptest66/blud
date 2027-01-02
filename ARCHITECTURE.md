# Blud architecture

Written against Blood v0.0.30 and checked with it. Phases 1 to 12, 16 and 18 are in the code and measured
(bench/RESULTS.md).
What is still open is marked **UNVERIFIED** and listed at the end.
Paths without a prefix are in the Blood repository.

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

**Phase 1 against it** (another machine: 2.30 GHz Xeon, commit `dda2bfb`, 14 rounds, table in bench/RESULTS.md). For
`GET /` Blud takes about half the CPU of `pkg/http` at 64 connections, with and without pipelining, 17% less at 16 and
11% less at 256, where the ranges overlap. It is within about 6% of the C floor at 16 and 64 connections.

**On GitHub's runners the lead is much smaller,** because the kernel is most of a request and both pay it. Blud /
`pkg/http`, one worker, `82020fc`, 10 rounds of 0.7 s, medians (phase 18):

| | 16 conns | 64 conns | 256 conns | 64 conns at 60% of the capacity | 64 conns, 16 pipelined |
|---|---|---|---|---|---|
| EPYC 9V45, CPU ns per request | 6411 / 7439 | 6405 / 7055 | 6618 / 6980 | 8260 / 9241 | 477 / 582 |
| p99, us | 116 / 143 | 441 / 696 | 1778 / 2132 | 116 / 128 | 551 / 884 |
| Neoverse-V3, CPU ns per request | 3896 / 4466 | 3673 / 4052 | 3487 / 3778 | 4535 / 5248 | 308 / 411 |
| p99, us | 70 / 83 | 252 / 395 | 923 / 1118 | 59 / 68 | 370 / 568 |

In the first three columns the client was full (0.98 to 1.00 cores), so the last two say more.

**Where a request's time goes there** (`perf`, 64 connections, about 5000 samples each, shares of the server's CPU):

| | EPYC 9V45 | Neoverse-V3 |
|---|---|---|
| TCP below `send`, with the client's receiving side and its wake-up | 75% | 80% |
| `recv` | 12% | under 12% |
| The ring around the `SEND`s | 6% | 6% |
| Blud, `std` and libc | 5% | 3% |

**Over a Unix socket** the kernel's TCP is gone. GitHub's runners again, `53c1615`, one worker, 10 rounds of 0.7 s, medians
(phase 16). CPU ns per request; the C floor is `reread` of `bench/probe.c`:

| | 16 conns | 64 conns | 256 conns | 64 conns at 60% of the capacity | 64 conns, 16 pipelined |
|---|---|---|---|---|---|
| Xeon 6975P-C, Blud over TCP | 4059 | 3981 | 4178 | 4890 | 313 |
| Over the socket: Blud / `pkg/http` / C floor | 1803 / 2306 / 1574 | 1665 / 2046 / 1474 | 1595 / 1902 / 1436 | 3157 / 4061 / 2644 | 162 / 279 / 140 |
| Neoverse-N2, Blud over TCP | 5302 | 5215 | 5522 | 6429 | 449 |
| Over the socket: Blud / `pkg/http` / C floor | 2683 / 3000 / 2232 | 2208 / 2626 / 1908 | 2607 / 2996 / 2236 | 3609 / 4808 / 3216 | 242 / 383 / 182 |

On the Xeon one of the two client threads ran on the second thread of the server's core, on the Neoverse-N2 none did.
There `perf` (4115 samples, 64 connections) finds 87% in the kernel: `recv` 45%, `io_uring_enter` with the `SEND`s 45%,
answering the requests 5%, the rest of Blud and `std` 5%. On the Xeon it recorded nothing.

**Other patterns, screened on that machine** (8 rounds of 0.5 s, so a direction only, CPU ns per request):

| Pattern | 64 conns | 256 conns |
|---|---|---|
| `reread` (ours) | 3408 [3125-3742] | 4571 [2928-10098] |
| `reread-off`: one-shot poll only while idle | 3301 [2828-7426] | 5777 [2745-10082] |
| `ep-batch`: edge-triggered `epoll` in phases | 3976 [3345-5812] | 4672 [3152-11131] |
| `mshot-skip`: `mshot` without send completions | 5077 [4820-5459] | 4228 [3938-6381] |
| `poll-sys`: poll, `recv`, `send` | 5520 [5284-5808] | 4404 [4148-6732] |

On the runners (C, 6 rounds, phase 18) `mshot`, `poll-sys` and an edge-triggered `epoll` lie between 5% below `reread`
and 4% above it. None is 5% below at 16 and at 64 connections.

What this means:

- **For small fixed replies over TCP the work is done.** What remains is the kernel's TCP path. Phase 6 tried ten changes
  to our pattern in C (registered descriptors, `SEND` without a completion, `recv` through the ring, multishot accept and
  others; the promising ones in 14 rounds, bench/RESULTS.md). None was 10% cheaper at two loads.
- **The way around it is no TCP.** Over a Unix socket Blud takes 35 to 62% less CPU, and nginx in front serves 16 to 20%
  more requests. That helps where a proxy on the same machine is the client (section 2).
- **Over the socket the work is done too.** What lies between Blud and the C floor is parsing, routing and bookkeeping in
  many small pieces (PLAN.md, "Not planned"), and no other pattern is 5% below `reread` at 16 and at 64 connections on
  both machines.
- **The gains were in other replies.** Phase 3 took those in replies that take work to make: about 30% below `pkg/http`
  for JSON at depth 16 and 14 to 21% for 100 KB bodies. Phase 5 took the one in handlers that wait (section 7). What is
  left is in large bodies that exist already (files, section 8) and in the hand-over to helpers.
- Multishot receive, the usual "fast io_uring" advice and the first draft of this design, lost at three of four
  loads. At 256 connections every pattern lies inside the others' ranges.
- **These tables have three blind spots.** The client asks again at once, which favours a read right after the `SEND`:
  whoever was just answered is then answered again before the others (section 3). The kernel brings at most 20 polls per
  wait, which punishes patterns that depend on them. And with one request per connection the client is as busy as the
  server, so a cheaper server takes smaller turns and its CPU per request hardly falls. A fixed rate below the capacity
  and depth 16 are free of the last one.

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
| `fork` on `std.tasks.PoolTasks` (what `pkg/grpc` and sharded `pkg/http` do) | Inside a live task scope every ring wait is sliced, with two more clock reads, and an empty `recv` costs an extra `fcntl` (read from the source). Dedicated threads take the short path in both functions. For `pkg/http` itself the choice made no difference that six rounds could show. |
| One acceptor handing sockets to workers | A cross-thread hand-over per connection and a shared queue, for a balance that the kernel nearly gives already (next table). |
| One listener that all workers accept from, on a port | No more even than the hash. With 16 connections on 4 rings the busiest had 1.75 times its share while idle and 1.50 when each accept was followed by 50 us of work (C, 60 sets each), against 1.50 below. |
| One reactor plus a worker pool for every request | Two thread hops per request, about 3 us of CPU under load and far more on an idle server, when a whole request for `/` costs 3.6. Only requests that wait take that way (section 7). |

**How even `SO_REUSEPORT` is.** The connections of the busiest worker over its fair share, 60 sets of connections
each, counted through the `/worker` route of `bench/app` (median, and what 9 of 10 sets stay below):

| Workers | 16 connections | 64 connections | 256 connections |
|---|---|---|---|
| 2 | 1.12, 1.50 | 1.09, 1.22 | 1.05, 1.12 |
| 4 | 1.50, 2.00 | 1.25, 1.44 | 1.14, 1.20 |

That is what a random hash gives. It is poor only for a few connections on many workers, such as a proxy with a small
pool in front: then the answer is fewer workers or more connections in that pool. Passing a new connection on to the
worker that has the fewest was planned as phase 14 and dropped (PLAN.md, "Not planned").

**A Unix socket has one listener for all workers,** because `SO_REUSEPORT` is for ports. It is a
`std.sync.Shared<std.os.Fd>` that each worker holds, and a port's listener is the same type with one holder, so there
is one path through the code and nothing of it on the path of a request. With several workers each keeps one accept in
flight and not 32: with 32 one worker took all of 16 connections. On the ring, connections that come 1 ms apart then
spread evenly. In a burst the busiest worker has, as in the table above (30 sets, prototype), 1.4 and 1.8 times its
share for 16 connections on 2 workers, 2.0 and 3.0 for 16 on 4, and 1.4 and 2.0 for 64 on 4. On `epoll` a new
connection wakes all workers, and the busiest has 1.25 to 2.75 times its share at the median. Behind a proxy one
worker goes far: with small replies nginx on a full core used 0.38 to 0.48 cores of Blud on the Xeon and 0.23 to 0.24
on the Neoverse-N2.

The file of the socket (`listen.blood`): it is bound beside its path with the final mode and renamed, which `std` does. At
the first signal `serve` removes it, lets go of its own reference and only then tells the workers to drain, so nobody
new can come, who waits is still answered, and a new server can start while the old one drains.

| Alternative | Why it loses |
|---|---|
| A port and a socket at once | A second kind of listener in each worker, with accepts and an end of its own. Nobody asked, and `curl --unix-socket` does a health check. |
| One socket per worker, for the proxy to choose from | Even, with 32 accepts each, but the proxy's configuration then depends on the number of workers. An application can have it with one process for each. |
| A file left by a killed server recognised by a `flock` beside it, not by a refused connect | One more file, and a server without the lock is not noticed. |
| The mode of the `umask`, not 0666 | The proxy runs as another user and needs the right to write. 127.0.0.1 is open to all local users too. |
| Sockets from systemd, names without a file (`@name`) | `std` can neither take over a descriptor without `Ffi` nor bind such a name. |

**What a second core costs.** With 16 pipelined requests, where the CPU is ours, two workers need about 14% more CPU per
request than one (270 and 278 against 241 ns, `fa488bb`). Nothing is shared between them, so the cause is not known.
At 64 connections without pipelining they are equal within the noise. Two workers need 19 to 25% less than two shards of
`pkg/http` without pipelining, and about 37% less with it.

The ring must be opened on the thread that uses it: `std.sys.Uring.open` sets `IORING_SETUP_SINGLE_ISSUER`.

Limits that follow from `Thread.spawn`: `entry` captures nothing, not even a callback, and may only use shareable
services with stateless layers. So `serve` forwards the application's own worker function as the entry, and that
function builds the worker's state (section 7). The helper threads start the same way.

**Stopping.** On SIGTERM or SIGINT the workers finish what has started and `serve` returns. The thread that
called `serve` has nothing else to do, so it waits for the signal and passes it on through the atomic and the eventfd
that each worker shares with the helpers. A worker that is not told anything pays one compare per turn.

| Alternative | Why it loses |
|---|---|
| Each worker polls the `signalfd` in its ring | Needs no third party, but `std.sys.Signals` is not `shareable`, so a thread cannot use it, and the ring takes only sockets by contract. |
| A thread that only waits for signals | The calling thread is free. |
| A public stop handle for applications | Nobody asked for one yet. It would use the same atomic. |
| Closing quiet connections at once | Under load nearly every active client had its next request on the way and lost it (34 to 40 of 40). A second of grace, with `Connection: close` in the reply, lost none. |

## 3. Event loop and I/O pattern

Ring: `std.sys.Uring` (`std/sys/uring.blood`), 512 submission and 2048 completion entries, opened with
`SINGLE_ISSUER | DEFER_TASKRUN`. Those flags and the buffer ring work on this kernel (checked with a C probe).

```blood
pub fn std.sys.Uring.open(listener: std.sys.NativeSocketFd) -> std.Option<std.sys.Uring> needs { std.sys.Net }
pub fn std.sys.Uring.push_accept(mut u, listen_fd: NativeSocketFd, user_data: u64) -> bool needs { std.sys.Net }
pub fn std.sys.Uring.push_poll_mshot(mut u, fd: NativeSocketFd, user_data: u64) -> bool needs { std.sys.Net }
pub fn std.sys.Uring.push_send(mut u, fd: NativeSocketFd, move tx: std.bytes.Bytes, from: u64, user_data: u64) -> std.sys.UringSendPush needs { std.sys.Net }
pub fn std.sys.Uring.push_cancel_raw(mut u, target_user_data: u64, user_data: u64) -> bool
pub fn std.sys.Uring.push_cancel_accept(mut u, target_user_data: u64, user_data: u64) -> bool
pub fn std.sys.Uring.push_poll_wake(mut u, w: std.sys.UringWake, user_data: u64) -> bool
pub fn std.sys.Uring.submit_and_wait(mut u, min_complete: u32) -> i32
pub fn std.sys.Uring.pop_cqe(mut u) -> std.sys.UringCqe
pub fn std.sys.Uring.take_send_buf(mut u) -> std.bytes.Bytes
pub fn std.sys.Uring.take_accepted_fd(mut u) -> std.Option<std.os.Fd>
pub fn std.sys.Net.recv_upto(fd: std.os.Fd, mut into: std.bytes.Bytes, max_bytes: u64) -> u64 fails { std.sys.IoError }
pub fn std.sys.Net.native_fd_borrowed(fd: std.os.BorrowedFd) -> std.Option<std.sys.NativeSocketFd> needs { std.sys.Net }
```

(`mut u` is `mut u: std.sys.Uring` throughout.)

**Pattern (`events`, phase 18).** One multishot poll per connection for its whole life. When it reports, `recv` into the
worker's buffer, answer everything complete, queue one `SEND`. When the `SEND` completes, read again **only if the socket
may hold something that no later event reports.** One `io_uring_enter` submits a whole turn's replies.

- At most one operation besides the poll is pending per connection, so replies cannot overtake each other, and a
  peer that does not read is not read from. Backpressure needs no code.
- `recv` writes straight into our buffer.
- A `recv` that returns less than it asked for has emptied the socket, so what comes later is a new event.
  `Conn.owed` is set where that does not hold: the last read was full, a request is left in the buffer, the poll
  reported while the slot was busy, or the client has shut its side (`Conn.hup`), which is reported once.
- On `epoll` a level-triggered registration reports again by itself, and a completed send reads at once as before.

Until phase 18 each completed `SEND` was followed by a `recv` in the hope of the next request (`reread`). One
`io_uring_enter` puts the completions of its `SEND`s in front of the polls, so a connection that had just been answered
and had asked again was served before those whose requests came earlier. Whoever was overtaken waited a turn longer.
Against that, on the runners (10 rounds, two runs of the new binary):

| | 16 conns | 64 conns | 256 conns | 64 conns at 60% of the capacity | 64 conns, 16 pipelined |
|---|---|---|---|---|---|
| p99, x86-64 and arm64 | -40%, -41% | -45%, -45% | +2%, -45% | +5%, +1% | +4%, +13% |
| CPU per request | -2%, -2% | -2%, 0% | +1%, -1% | -4%, -5% | -1%, 0% |

The price is the p50 at 16 connections, 101 us for 91 and 62 for 55, because nobody goes first any more, and the p99 at
depth 16.

| Alternative | Why it loses |
|---|---|
| A read behind each `SEND`, at once (`reread`) or at the end of the turn (`order`) | `reread` is the table above. `order` has the same p99 as `events` and saves no CPU: it still reads where nothing is. |
| Multishot receive with provided buffers | Measured slower at 3 of 4 loads on the VM, on the runners within 5%. `std` offers only `copy_buf_into`, a second copy. 128 buffers per ring fail with `ENOBUFS` under bursts. Backpressure needs cancel and re-arm. |
| `std.sys.Poll` (`epoll`) with `send` | One more syscall per reply, slower in the table at every load. On the runners 1 to 8% dearer at depth 1 and 1 and 15% at depth 16, but 1 to 4% cheaper at 60% of the capacity, 6 and 9% over a Unix socket. It is the fallback where io_uring is blocked, see below. |
| Our own ring binding | It could drop the completion of each `SEND`, poll only idle sockets and use fixed files. It needs `std.Unsafe`, which Blood refuses in fetched packages, so applications could not depend on Blud normally. Phase 6 measured in C what it would bring: at most 5 to 9% at 16 connections and nothing elsewhere. |
| `SQPOLL` | Burns a core per ring. |

The pattern lives in `worker.blood` and `pump.blood`. Parser, router and writer see only bytes, so it can be replaced.
A mistake in it shows as a connection that hangs: `bench/stress.cc` finds those.

**Waiting.** `submit_and_wait(1)`. No `TIMEOUT` entries: `push_timeout` completes on any other completion, so it
would have to be queued again every turn. The exceptions are turns in which nothing else might wake the worker in time:
not all its accepts are in flight (no descriptors left, or a stop), it put a sweep off, or it has no poll on its eventfd.

**One wait does not bring all that is ready.** With `DEFER_TASKRUN` the kernel (6.18.44 here, 7.0 on the runners) runs at
most 20 deferred polls and accepts per `io_uring_enter` that waits for one completion (counted in C: 200 ready sockets
took 10 calls), and 40 if it also submits. The others queue. Beside 256 busy connections a new one therefore waited 17 to
61 ms in 7 of 8 short runs, on `epoll` about 3. Phase 11 mends it: after a turn with many polls and accepts the worker
asks again without waiting, once for every 20. The read rule above depends on it, because now every request has to be
reported: without these waits the connections at the end of the queue would be served every few turns only.

**A turn ends.** On the ring it takes at most 1024 completions and leaves the rest in the CQ, where the next wait finds
it at once. Without that bound, above some 500 busy connections the 512-entry SQ filled, `push_reply` submitted inside
the turn, and what that brought joined the same turn: 115,000 to 250,000 completions and 1 to 2 s (counted in the review
of phase 11) without a clock, a sweep or an accept. `std.sys.Uring` fixes the SQ at 512 and does not say how many
completions are ready, so neither can be the bound. The turns of `poll.blood` end by themselves.

**32 accepts are in flight,** because an accept takes one connection and is queued again a turn later. `std` has no
multishot accept. Beside 1000 busy connections a worker makes some 50 to 80 turns a second by these numbers: of 2000 new connections a second
8 accepts served 412 and 16 served 1254; 32 kept up apart from a backlog at the start (bench/RESULTS.md, phase 11b).

### Without io_uring (phase 8)

Containers often block io_uring, `kernel.io_uring_disabled` can, and `std.sys.Uring` needs Linux 6.0. `serve` finds that
out once, before the workers start, and then all of them run on `std.sys.Poll`. An application can ask with
`Worker.on_epoll`. There is no switch: `bench/noring.c` blocks the calls for tests as a container does.

**One event loop.** `poll.blood` plays the ring: what the loop queues is carried out at the next wait, and its result comes
back in the form of a completion. So every rule about busy slots, parked requests, lingering and draining exists once.
Two things differ on purpose. A reply is sent at once instead of being queued. And a connection is registered
**level-triggered**, so after an answer nobody has to read again to learn that nothing is there.

The built version is measured in bench/RESULTS.md, phase 8. The choice between the two kinds of registration was made on
the prototype, server CPU ns per request for `/` (screening: 8 rounds of 0.5 s, 2.30 GHz Xeon; the last two rows 6
rounds, another run):

| | 16 conns | 64 conns | 256 conns | 64 conns, 16 pipelined |
|---|---|---|---|---|
| On the ring | 6488 | 3826 | 4950 | 307 |
| On `epoll` | 7227 | 5100 | 4040 | 432 |
| `pkg/http` on `epoll` | 8463 | 5938 | 6253 | 712 |
| On `epoll`, level-triggered | 7226 | 5470 | 4286 | 452 |
| On `epoll`, edge-triggered | 9152 | 7226 | 5842 | 558 |

| Alternative | Why it loses |
|---|---|
| A clear error, and the three system calls to allow in the README | Helps only who controls the container. Elsewhere Blud does not start, and on kernels before 6.0 nothing helps. |
| A second event loop that calls the same functions | Built first. Functions with two callers are no longer inlined, which cost the ring 200 to 300 instructions per `SEND` and about 5% at depth 16 (14 rounds). |
| A second event loop with functions of its own | Every rule twice. |
| The ring in an `Option` or an enum | 0.0.30 cannot borrow its inside for writing, so it would be moved at each call. A `Vec` with one element can be indexed, for about 15 instructions per `SEND`. |
| A trait for both | Trait methods cannot declare `needs`. |
| `epoll` for everybody | By the table 11% more CPU at 16 connections, 33% at 64 and 41% at depth 16. Only at 256 it was not behind, where the ranges overlap. On the runners it is closer, and cheaper below capacity (above), but its p99 at 16 to 256 connections is 1.5 to 2 times that of the ring. |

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

Only headers whose first four bytes are `conn`, `cont` or `tran` are looked at, and their names are compared with 8-byte
loads. Everything else is skipped and can be
found later with `Req.header(name)`, which costs only the handlers that ask.

Strict where it matters: two lengths, a length with `Transfer-Encoding`, a space before the colon, a folded line, a
bare LF, a wrong version, and HTTP/1.1 without exactly one `Host` are refused and the connection closes. Loose where
framing is not affected: the value of `Host` and other names and values are not validated. A colon check on every line
cost 17% more instructions with browser headers (phase 10).

**Chunked bodies** are decoded in place. The data moves left over its framing, and the line
`Transfer-Encoding: chunked` in the buffer becomes a `Content-Length`. So a decoded request is an ordinary one, and the
loop over the requests, the handler and the helpers need no second path. Decoding starts where a request without its
whole body is put aside anyway, and its state in the connection makes each byte move at most once. Only `chunked` alone
is understood. Two codings, or a length beside one, are how requests are smuggled past a proxy, and they are
refused as strictly as a bare LF in a chunk line.

| Alternative | Why it loses |
|---|---|
| Reuse the `pkg/http` parser | It classifies every byte with table lookups and depends on a package that brings TLS with it. |
| Index all headers into an array | Work for every header on every request, mostly unread. |
| 64-byte vectors | `docs/guide/perf.md` advises two `u8x32` on the default `x86-64-v3` target. |
| One window of 32 or 64 bytes for several short header lines | Measured in phase 6: slower with 32 bytes, and with 64 a gain in the micro benchmark that the server did not show. |
| A table-driven state machine | One branch per byte. |
| Tell the loop over the requests where a decoded body ends | One more value and branch there cost every request 3 to 5 of its 24 ns in that loop, also when the branch is never taken. |
| Decode chunks into a second buffer | A copy of every body, and a buffer per connection. |
| Hand chunks to the handler as they arrive | A handler would have to be resumed, or to block its worker. `max_body` bounds what is kept. |

## 6. Router (phase 2)

One tree of path segments in flat arrays. The literal children of all nodes share one open-addressing hash table, keyed
by parent and by the first 8 bytes of the segment, so the number of siblings does not matter. Segment ends come from a
32-byte compare. A match ends in a leaf with one route id per method, so 405 costs nothing extra. The table is built
once in `main`, copied to each worker and then only read. Parameters are spans in a fixed array.

`match req.route() { HOME => .., USER => .. }` lets the compiler build a jump table and inline the handlers.

In the prototype `GET /` in a table of 39 routes took 282 ns at depth 16, against 272 ns without a router (10 rounds,
ranges overlap). For `/users/42/posts/7` the walk is about a quarter of the instructions of `answer_all` (phase 6), so
about 30 ns of the 425 that a request costs at depth 16.

| Alternative | Why it loses |
|---|---|
| A hash table for static paths in front of the tree | Saves a few lookups on long static paths, but every parameter route first pays for a miss, and it is a second structure. Not tried: the whole walk is about 30 ns. |
| A table of stored `fn(Req, mut Res)` | An indirect call per request, and no inlining. Stored functions cannot capture or declare `needs`. |
| `std.Map` | A general hash that cannot use our padding for whole-word loads. |
| Generating the table and the match with `@derive` | A deriver sees its target, the trait and the types they name. The handlers of a module do not appear in its schema (tried), and a function can carry no attribute of its own. An enum whose variants carry the patterns would work, for comfort only. |

When the best pattern has no route for the method, a second walk in that rare branch takes only patterns that have one, so
`OPTIONS /*rest` answers every preflight. Matched requests pay nothing.

## 7. Handler API

```blood
/// Runs on each worker's thread. Its locals are the worker's own state.
priv fn worker(move w: blud.Worker) -> Result<(), std.sys.IoError>
    needs { blud.Io }
{
    let hits: u64 = 0
    w.run() { req, mut res =>
        hits += 1
        match req.route() {
            HOME => res.text("hello, request $hits")
            USER => res.text(req.param(0))
            HOST => host(mut res)              // reads a file: `needs { std.sys.Fs }`
            _ => res.status(404)
        }
    }
}

// in main: routes, then
blud.serve(blud.Options { workers: 4 }, routes, worker)?
```

The application has one function per worker thread. It opens what the worker needs (a database connection, a cache, a
scratch buffer), calls `run` with the handler, and closes it afterwards. The handler is a closure over those locals,
gets a borrowed request and writes the reply into the buffer that goes to the socket. No lock, no type parameter, no
trait.

**Why this and not the trait of phase 1.** Trait methods in Blood are pure: a method of an `impl` cannot declare
`needs` (`docs/guide/effects.md`), so a handler could not read a file or query a database. A callback literal inherits
the `needs` of the function around it, so this handler can. What was checked with 0.0.30:

- **It costs nothing measurable.** `GET /` at depth 16: trait 272 and 267 ns (the same binary twice), closure 269 ns (10
  rounds). The handler becomes one well-predicted indirect call. `@inline(always)` down the chain removes the call and
  gave 271 ns, and phase 6 found 1.5 ns in the micro benchmark, so it is not used.
- **A real database works.** A prototype opened a SQLite file with `bsqlite` once per worker and answered
  `/items/{id}` from a query in the handler. `bsqlite.Database` is linear, and the compiler makes sure it is closed.
- **PostgreSQL works in a helper,** with the `pg` package against a real server (version 16, loopback, no password, no TLS,
  8 helpers with a connection each): 12,000 queries on 40 connections came back right, and the server stopped cleanly.
  The helper function lists the services it uses, `std.sys.Dns`, `Poll`, `Random`, `TlsRoots`, `crypto.Crypto` and
  `tls.Tls`, in its `needs`, and `main` provides the layers. It cannot provide them itself. The workspace has to grant
  `tls.io` its `caps`. One run of a second took 17 us of CPU per request, `/` beside it 3.6.
- **`needs` can name a group.** `pub layer blud.Io = { std.sys.Net, std.sys.Clock, std.sys.Fs, std.sys.Poll, std.sys.Stdio }` holds what a
  worker function needs, and `needs { blud.Io }` stays true when a service is added (tried, also from a fetched package).
  Phase 8 brings it, because each new service would otherwise break every application.
- **Layers with state work too**, with a `provide` around `run` inside the worker function (tried with a service of our
  own). `sql.Db` is a service of this kind. Providing one in `main` is refused, because a thread cannot reach it.

**A handler that blocks stops its worker**, and all its other connections wait. More workers than cores do not solve
that. Measured on two cores, 64 connections on `/` beside 16 on a 5 ms route (`fa488bb`, 14 rounds):

| Server | CPU ns per `/` | p99 of `/`, us | slow replies per second |
|---|---|---|---|
| 2 workers, nobody slow | 3345 [3208-3972] | 205 | |
| 16 workers that block | 6680 [5516-8483] | 5120 | 1916 |
| 64 workers that block | 7700 [7149-8848] | 4992 | 2596 |
| 2 workers, 16 helpers | 3546 [3357-4525] | 236 | 2967 |

Many workers lose twice: a connection that shares a worker with a slow one waits for it, and a worker with few
connections sends few replies per turn.

**Helper threads.** The handler decides per request: `res.later()` hands it to a helper, another function of
the application on another thread, which answers it with a handler of the same type and with state of its own, such as
a database connection.

```blood
ITEM => if cached(req) { res.json(..) } else { res.later() }
// in main: blud.serve_with(blud.Options { workers: 2, helpers: 16 }, routes, worker, helper)?
```

- The worker copies the request into a buffer of its pool and sends it through one `std.sync.Channel` that all helpers
  share, so a free helper takes the next job whichever worker it came from. The reply comes back through the worker's
  own channel, and a `std.sys.UringWake` ends its wait.
- To the event loop a parked connection looks exactly like one with a `SEND` in flight: busy, so it is not read, not
  closed and its slot not reused. That is why no new state and no generation check is needed.
- A request that is not parked pays nothing that could be measured: the branch that stops parsing for
  `Connection: close` also covers `later`. Helper threads that are started and idle cost about 2% at 64 connections (20
  rounds, inside the noise).
- Helpers do not sleep on the jobs but on a second channel that holds one call. A worker calls once at the end of a turn
  in which it handed something over, and a helper that takes a job while more are queued calls the next one. A woken
  helper takes all it finds, so a busy server has few wake-ups (0.09 context switches per request, 1.00 when each job
  woke a helper), and a handler that blocks holds up only its own job (phase 9).
  The price: when all helpers sleep, a job starts only when its worker's turn ends, and a burst of blocking jobs wakes
  the helpers one after another.
- Handing over costs about 3 us of CPU at 64 connections (`/pass` 6.8 against `/` 3.6 us), so what takes less than that
  belongs in the worker. With few requests each needs its own wake-up: a request that waits alone took 22 us of a helper.
- At most `queue_max` requests wait. One more gets a 503, as do all when no helper could start. One that waited longer
  than `queue_secs` gets a 503 without the handler: its client has likely left, and 1100 abandoned requests to a slow
  route would otherwise keep the queue full for many minutes. Whether the client is still there is not looked up: that
  needs shared state per job, and a client that only shut its sending side is still waiting.

| Alternative | Why it loses |
|---|---|
| A closure given to `later`, with what the handler already knows | A closure that captures can neither be stored nor sent to another thread. |
| A turn's jobs as one channel item | No cheaper alone, 10% with one signal per batch, but a fast job waits behind a slow one: p99 of a 50 ms route 100 to 201 ms (phase 9). |
| Helpers of each worker's own | No shared queue, but the slow requests of one worker wait while the helpers of another are idle. |
| Marking routes as slow in the route table | Less: a handler could not answer from a cache first. |
| `fork` inside the handler, or fibers | A scope joins before the handler returns, so the worker waits anyway. Native Blood has no fibers. |
| `pkg/http`'s `WorkerPool` | It moves an owned `Request` and an `Outcome` per job and needs the task pool. |

For the handler API itself:

| Alternative | Why it loses |
|---|---|
| `trait App` with the application as a type parameter (phase 1) | No I/O in handlers, and two entry points once I/O is added. Same speed. |
| `service App` with a layer, like `http.App` | It allows `needs`, but only stateless layers can enter a dedicated thread, so per-worker state would have no home. |
| Return a `Response` value | Builds owned strings and then copies them into the wire buffer. |
| Closures per route | Stored closures cannot capture, and each is an indirect call. |

## 8. Writing replies

- **Head templates.** For each content type the whole head up to `Content-Length: ` is prebuilt. A 200 reply is:
  copy about 110 bytes, print the length, copy `\r\n\r\n`, copy the body.
- **Date.** One read of the monotonic clock per turn, which idle timeouts use too. When its second changed, the wall
  clock is read, so `Date` is at most a second late, and 29 bytes are overwritten in each template.
- **One buffer, one `SEND` per turn and connection**, also for pipelined requests.
- **Framing is the writer's job.** The application passes a body and cannot set `Content-Length`. Each request gets
  exactly one reply: a second call is ignored, a missing one becomes a 500.
- **Own headers** (phase 2) are collected as finished lines in one reused buffer. Control bytes in a value become
  spaces, so a value cannot start a new header.
- **Generated bodies** (phase 3) are written straight behind the head, and the length is filled in afterwards. JSON
  goes through `std.Json.to_json` into the reply buffer. At depth 16 that took about 1400 ns per request,
  `std.json.encode` and a copy 1808 ns (14 rounds, PROGRESS.md).

| Alternative | Why it loses |
|---|---|
| One reserved region per reply instead of several appends | Not tried: writing the reply is 7% of the instructions of `answer_all`. |
| Vectored send of head and body | `std.sys.Net.send_vectored2` is a syscall per reply outside the ring, and the ring binding has no vectored send. For small bodies the copy is cheaper than a second segment. A body generated in place needs neither. |
| Format the head per request | That is the cost we remove. |
| Omit `Date` | RFC 9110 asks for it, and it costs a copy of 37 bytes. The rival sends it too. |

**Files.** The directory is read once, before the server binds, into a table sorted by name. A request is only looked up
there, so no path of a client reaches the file system, and nothing is opened or checked per request. Files up to 36 KiB
are copied from memory like any body: around that size the copy and `sendfile` cost about the same. Larger ones go from
the page cache into the socket with `sendfile`, right behind a `send` of the head. Both stay outside the ring:
`std.sys.Uring` has no operation for it, and waiting a turn for the head costs more than the system calls. Only when the
socket is full the ring takes a piece of 16 KB, because its `SEND` can wait for room. That also ends the connection's
turn. So does about 1 MiB of files sent at once on one connection: without that bound, 8 clients that pipeline files of
1 MiB kept `/` waiting 31 to 48 ms at the median, with it 3 ms.

Median server CPU ns per request as built, 64 connections (14 rounds, bench/RESULTS.md):

| File | 16 KB | 40 KB | 56 KB | 100 KB | 240 KB |
|---|---|---|---|---|---|
| Copy from memory, twice | 6844 / 6561 | 11750 / 10758 | 14064 / 14600 | 23280 / 23552 | 55728 / 52456 |
| `res.file` | 7152 | 10566 | 10630 | 12779 | 18409 |

The way was chosen in a prototype, each in Blud's own event loop (screening, 6 rounds of 0.5 s, 2.30 GHz Xeon):

| Way | 32 KB | 100 KB | 240 KB |
|---|---|---|---|
| Copy from memory, twice | 10674 / 9259 | 22384 / 23204 | 53250 / 52664 |
| `send` of the head, then `sendfile` | 10886 | 15370 | 24508 |
| Head through the ring, `sendfile` at its completion | 14270 | 17928 | 25030 |

| Alternative | Why it loses |
|---|---|
| Open and check the file for each request, as `http.serve_file` of `pkg/http` does | Several system calls per request, and every check of a path can be got wrong. |
| The first 16 KB with the head through the ring | 22303 ns at 32 KB and 22850 at 100 KB, in another run of the same kind. |
| Send head and memory by reference with `send_vectored2` | The kernel still copies. In C 7% below the copy at 100 KB and 13% at 250 KB, where `sendfile` was 37% and 48% below. |
| Keep a `dup` of each descriptor per worker | `sendfile` takes an offset, so one descriptor serves all. |
| Share one table between the workers | `std.sync.Shared` is linear, and `Res` would become so. The small files of a directory are few megabytes. |

## 9. Keep-alive, limits, pipelining

HTTP/1.1 stays open unless the request says `Connection: close`. HTTP/1.0 always closes. All complete requests in the
buffer are answered before the send. Once 256 KiB of replies are queued, parsing stops and resumes after the send.

A client that sends `Expect: 100-continue` gets its interim reply when its head is there and its body is not. That is
the same rare branch in which chunked bodies start.

Limits: head 16 KiB (431), body `max_body` 1 MiB (413), unfinished bodies `max_buffered` per worker (503), `max_conns` per
worker, idle timeout `idle_secs`. A body renews it each time it grew by 64 KiB, and a drip does not. While a
reply is sent the timeout is 8 times that: a connection's time moves when a `SEND` of the ring completes, and on loopback
`sendfile` moves about 1.2 MB between two of them.

Idle connections are swept on the first turn of a new second, after its completions: a worker with no traffic sleeps and
sweeps at its next event, and sweeping first would reset the client whose request woke it. After a silence of more than
a second the sweep waits for the next tick, woken by a half second `TIMEOUT`, because the requests that end the silence
are still arriving. An expired connection is read once more before it is closed. A connection that waits for a helper is
never idle.

**Counting refusals.** One table for the whole server, an atomic per status, in a `std.sync.Shared` that every worker
and helper holds in its `Res`. Only the branches that refuse write it, all `@cold`. `Shared` is linear, so `Res` is too,
and so is `Stats`, which `Worker.stats` hands out: the application closes it after `run`.

| Alternative | Why it loses |
|---|---|
| A hook that calls the application for each refusal | It would run application code, with its `needs`, in the event loop, most often under an attack. |
| Plain counts in each worker | A handler could not read those of the others, and which worker answers `/metrics` is chance. |
| Plain counts, added to the table once a second | `Res` would stay as it was, but a quiet worker publishes late, and the event loop needs a rule for it. |
| A `Stats` that copies the address of the table | Only `std` may use `std.rt`'s addresses, and nothing would keep the table alive. |

**IPv6.** `Options.addr6` wins over `addr` and is bound with `IPV6_V6ONLY` off, so `::` takes both families on one
listener and one per worker stays enough. A second field, not a new type of `addr`, so that no application changes.

## 10. Failures

- **A trap kills the process.** A standalone Blood binary aborts on a trap in any thread (`std/sys/thread.blood`).
  So nothing a client sends may reach an unchecked index, subtraction or conversion: lengths are checked once at
  the boundary and the padding covers the rest. A bug in a handler takes the server down, also in a helper.
- **Containing that** needs no code of ours: run several processes with one worker each and `reuse_port`, under a
  supervisor. Workers share nothing, so this should cost no speed (unmeasured). It needs one option, setting
  `reuse_port` with a single worker, to be added when someone wants it.
- **Socket errors** close one connection. Running out of descriptors pauses accepting. A failing
  `io_uring_enter` ends the worker, and `serve` returns the error once the others end.
- **A helper that cannot start** leaves the rest running: what needs it gets a 503. Its error comes out of
  `serve_with` only once the workers end, so the application's function should print it.
- **A thread that ends early**, a worker or every helper, drains the server, and `serve` returns an error even if no
  function returned one: a supervisor restarts on failure only.
- **No io_uring** (an old kernel, or a container: Docker's default seccomp profile blocks it, seen in CI): Blud
  runs on `epoll` (section 3). Tried with a seccomp filter that answers `EPERM` or `ENOSYS`.

## 11. Allocations in the steady state: none

Receive buffer, reply pool, templates, router and slots are allocated at start or when a connection count is reached
for the first time. `std.sys.Uring` moves our buffers and reuses its slot vectors. Checked with
`std.perf.heap_allocs()`, which counts per thread. What `/allocs` still shows now and then are queues of `std`, the queue of
the jobs and the pool, which double when more is in flight than ever before: their number depends on the peak, not on
the requests. A parked request borrows two buffers of the pool, and both come back
with its reply. A decoded parameter is a `str` of its own, which allocates above 23 bytes.

## 12. Assumptions checked with Blood 0.0.30

| # | Assumption | Result |
|---|---|---|
| 1 | The handler call of phase 1 is direct | Holds: no call through a register after the parser in the disassembly. The closure of phase 2 is one indirect call, without a measurable cost |
| 2 | A generic function can be called inside a `Thread.spawn` entry | Holds. No longer needed |
| 3 | `std.os.Fd`, options and routes can move into a thread | Holds |
| 4 | Trait functions without `self` are called as `App.start<A>(id)` | Holds. No longer needed |
| 5 | `req` may borrow `rx` while `res` is written and worker state is mutated in one call | Holds |
| 6 | `Conn` with an `Option<std.os.Fd>` works in a `Vec` | Holds. The `Vec` is linear and ends in `drain_with` |
| 7 | `requires to + 32 <= buf.len()` removes the bounds checks of the SIMD loads | Partly: in each scan one compare before the first load and one per further 32 bytes remain |
| 8 | Inlining works across files of one package | Holds: `scan_head` is inlined into its only caller |
| 9 | `.` can be a workspace member beside nested members | Holds |
| 10 | On dedicated threads `submit_and_wait` and `recv_upto` take their short paths | Holds (`strace`) |
| 11 | No allocation per request | Holds: 0 over 100,000 requests |
| 12 | Blud beats `pkg/http` | Holds for `GET /` with one worker, also on GitHub's runners, and for JSON and 100 KB replies. Holds with two workers against two shards at all four loads, where the rival had the lower p99 at 256 connections (phase 4). With one worker the p99 is lower since phase 18 |
| 13 | More workers than cores is good enough for handlers that block | Does not hold, see section 7 |
| 14 | `Job`, with its `Shared` port and two `Bytes`, can cross threads, and `UringWake` wakes `submit_and_wait` | Holds |
| 15 | `SO_REUSEPORT` balances well enough | Holds, see section 2 |
| 16 | An application in another repository can depend on Blud and on `bsqlite` | Holds: by Git revision or tag, and with `source: .Blood`. Broken since phase 10 and mended by the release step of PLAN.md, which adds a check: every service in `blud.Io` needs its capability in Blud's own `package.blood` and in the application's `Dep`, and inside the workspace nothing checks the first |
| 17 | Helper threads cost the direct path nothing | Holds within the noise, see section 7 |
| 18 | A signal reaches the workers, and a cancelled accept still takes the connections that wait | Holds: the process ends within 20 ms under load, and no request is lost |
| 19 | `pg` works inside a helper | Holds, without a password and without TLS. `main` has to provide the layers, see section 7 |
| 20 | A socket pattern or a ring of our own could bring another 10% | Does not hold, see section 1 |
| 21 | A deriver can build the route table from the handlers of a module | Does not hold, see section 6 |
| 22 | A library can provide `std.sys.Fs` to itself | Does not hold: the compiler refuses it, so a service that Blud uses is in the `needs` of its callers |
| 23 | `sendfile` of `std` works on our non-blocking sockets and survives clients that leave | Holds: 300 clients that leave in the middle of 20 MB leave no descriptor behind (`bench/accept files`) |
| 24 | Files cost requests without a file nothing | Holds within the noise (bench/RESULTS.md, phase 7) |
| 25 | Without io_uring Blud fails cleanly at start | Held until phase 8, with `EPERM` and with `ENOSYS`. Now it runs on `epoll` with both |
| 26 | A library can provide `std.sys.Poll` to itself | Does not hold, as with `Fs`. A group in `needs` makes up for it, see section 7 |
| 27 | `epoll` is best used edge-triggered | Does not hold, see section 3 |
| 28 | One event loop can serve the ring and `epoll` at no cost to the ring | Almost. No difference in time shows at depth 16 (290 and 320 ns against 303 and 323). In instructions the ring pays 4.2 per request with one batch in flight, and the plan's count is 1009 against a limit of 1010. `read_some` had to be kept out of line. All accept modes pass on both |
| 29 | Other kernels have the limit of 20 polls per wait too | Holds on 7.0 on both runners (`bench/waits.c`) |
| 30 | `addr6` works on a kernel with IPv6 | Holds on CI's runner: `::` answers on 127.0.0.1 and ::1 |
| 31 | A `recv` shorter than asked for has emptied the socket | Holds on TCP but for an urgent byte, which no HTTP client sends. On a Unix socket in 3000 of 3000 random cases, but for an urgent byte and a message with descriptors |
| 32 | Over a Unix socket Blud saves about what the C server does, 46 to 63% of the CPU | Holds with one request per connection and a full server, 49 to 62%. At 60% of the capacity 35 and 44% |
| 33 | The advantage of `epoll` on a quiet server is its plain `send` | Does not hold: a `send` in place of the ring's `SEND` after small turns changed nothing beyond the noise (PLAN.md, "Not planned") |

Still **UNVERIFIED**:

| Assumption | How to check | If it is wrong |
|---|---|---|
| `pg` with a password (SCRAM) and with TLS, which need `crypto.awslc` and `tls.awslc` | When someone needs it | One connection thread behind a channel |
| Docker's default profile blocks io_uring and allows what the fallback calls (`epoll`, `eventfd2`, `signalfd4`, `sendfile`), and a profile with the three calls gives the ring | `docker run` with `bench/app`, on a machine with a Docker daemon | The blocked call is in the message of `serve` or in `strace`; the README names it |
