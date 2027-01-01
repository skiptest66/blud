# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phase 5b is specified for coding. Later phases are fixed in goal and order only.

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
| 5b | What applications still lack | next, specified, prototype ran |
| 5c | First tagged release, with tests | outline |
| 6 | The last percent: socket path, then parser and writer | outline |
| 7 | Comfort that costs nothing | outline |

### Why this order

**The release goes before phase 6.** For `/` Blud sits within about 6% of a C server that does not parse at all, and no
socket pattern in `bench/probe.c` beats ours by 10%, so phase 6 can win a few percent, part of it only with a ring
of our own that applications could not fetch. Without a tag `blood pkg add` refuses Blud, and without tests the next
speed-up could break the parser, the chunk decoder or the stop unseen. So 5b, then 5c, and phase 6 with the tests as its
net.

---

## Phases 1 to 5: done

Acceptance output is in PROGRESS.md, numbers in bench/RESULTS.md, the reasons in ARCHITECTURE.md, the original text in
git (phase 1 at `7486cef:PLAN.md`, phases 2 and 3 at `26e7ac7:PLAN.md`, phases 4 and 5 at `2f29aba:PLAN.md`). What
still explains the code:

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

---

## Phase 5b: what applications still lack

**Goal.** The five gaps that keep people from using Blud, without a cost for a request that does not use them.

All five ran together in a prototype: apply `/tmp/blud/owner5b/p5b.patch` to `52c595f`, while that machine lives. Take
the code from it, commit by commit. Where it differs from this text, the text wins. It answered 1257 randomly chunked
and split requests like a reference encoder, refused the 33 malformed ones below, and a stop under load lost none of
the requests of 40 clients. `accept.py` passed on it without a mode, with `helpers` and with `idle`.

One commit each, in this order:

| # | Commit | Files in `src/` |
|---|---|---|
| 0 | Split `bench/accept.py` (see "Acceptance"). Move `arm_accept` and `accepted` to their own file, because `worker.blood` would pass 400 lines. `backlog: 4096` instead of 1024 | `accept.blood` (new), `worker.blood`, `app.blood` |
| 1 | Decoded parameters, and cookies | `req.blood` |
| 2 | `Expect: 100-continue` | `incoming.blood` (new), `answer.blood` (one constant), `conn.blood`, `worker.blood` |
| 3 | Chunked request bodies | `incoming.blood`, `head.blood`, `worker.blood` |
| 4 | Graceful stop | `app.blood`, `helper.blood`, `accept.blood`, `worker.blood`, `answer.blood`, `res.blood`, and every `package.blood` |

**The backlog.** On a fresh server a burst of over 1024 connections fills the queue before the worker has accepted
them. The kernel drops a SYN, and that client waits a second. 4000 connections in a row took 1.1 and 2.1 s with
1024, and 0.06 s with 4096, which is also the kernel's own limit (`somaxconn`).

**The direct path.** A request that uses none of this may not get slower. `bench/run.sh` cannot show less than about
4% at depth 16, so measure `answer_all` alone too, after each commit that touches it, `head.blood` or `res.blood`: a
throwaway `pub fn` in `src/` that runs it 20,000 times over 16 pipelined `GET /` and keeps the best of 40 rounds (the
prototype's is `/tmp/blud/owner5b/mk.sh`). Main takes 23.8 to 24.0 ns per request, the whole prototype 24.3 to 25.1.
More than 1 ns above main is a finding. At the end of the phase `bench/run.sh`, 14 rounds, `prev` against `blud`
twice, one worker, path `/`. The prototype, before its last two small changes, was inside the noise (16 rounds of 0.5
s, Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, uncommitted, CPU ns per request, each binary twice): 284 and 288
against 274 and 288 at `3 64 16`, 3601 and 3638 against 3620 and 3678 at `3 64 1`, 5370 and 5182 against 5966 and 5742
at `3 256 1`.

### 1. Decoded parameters and cookies

```blood
/// Path parameter `i` of the matched pattern, from 0, percent-decoded. None past the last one, and
/// for a bad escape or bytes that are not UTF-8. A decoded `*name` may hold `/` and `..`.
pub fn Req.param_str(r: Req, i: u64) -> Option<str>
/// The value of the first query field called `name`, percent-decoded and with `+` as a space. Empty
/// for a field without `=`. None if there is no such field, and for a bad escape or bytes that are
/// not UTF-8.
pub fn Req.query_param(r: Req, name: str) -> Option<str>
/// The value of the first cookie called `name`, as it was sent.
pub fn Req.cookie(r: Req, name: str) -> Option<[u8]> from { r }
```

- **Not `std.url.query_param`.** It wants a `str` and fails at a bad escape in any earlier field, so `?off=50%&page=2`
  would lose `page`. Walk the bytes of `Req.query` instead: `&` ends a field, the first `=` its key
  (`std.bytes.find_byte`). Compare the raw key first, and decode it only if it has `%` or `+`.
- **Decoding:** `std.bytes.to_str(raw)`, which checks UTF-8 and allocates only above 23 bytes. Without `%` (and `+` in
  the query) that is the result. Otherwise `std.url.decode_component(s, mut text)` for the query, and
  `std.url.decode_segment(s, mut text)` for the path, where `+` stays.
- **Cookies:** the first `Cookie` header, split at `;` and trimmed with `trim_ows`. Names are compared exactly. Quotes
  stay, nothing is decoded, a part without `=` is skipped. A cookie is set with `res.header("Set-Cookie", ..)`, which
  may be called more than once.
- Bad input never becomes an error reply here: the handler sees `.None` and decides. `Req.param` and `Req.query` stay
  raw.

### 2. `Expect: 100-continue`

No public API. Every form of this check that was tried inside `answer_all` cost each request 3 to 5 ns, up to a fifth of
its time in there, although only unfinished requests took the branch. So there only a constant changes, which costs
nothing: `if next > to { break }` becomes `if next > to { return (at, false, true) }`. The third value then means "the
rest may be looked at without reading more". When `answer_all` used nothing, did not close and says so, the head of the
request in the buffer is whole and its body is not, and `pump` goes on with:

```blood
/// What comes next in an unfinished body. `None` means that `await_body` has not seen the head yet.
priv enum Step { None, Length, Size, Data, Trailer }
/// What an unfinished request waits for. The request begins at 0 of its buffer.
priv struct Body {
    step: Step = .None
    at: u64 = 0       // in Length the end of the request, else the end of the decoded bytes
    left: u64 = 0     // in Data the bytes missing from the chunk, in Trailer those that trailers may still take
    room: u64 = 0     // what `max_body` still allows
}
/// Looks once at the whole head of the unfinished request `buf[0..to]`, and asks for the body if the
/// client waits for that.
@cold priv fn await_body(buf: [u8], to: u64, max_body: u64, mut out: std.bytes.Bytes) -> Body
```

- `Conn` gains `body: Body`, and `close_slot` resets it.
- It scans the head again. The result is `Length` with `at = end + body_len`, or from item 3 on `Size` with `at = end`.
  Item 2 adds only `None` and `Length`.
- It appends `HTTP/1.1 100 Continue\r\n\r\n` to `out` if `end == to`, `head.minor == 1` and the value of `Expect`
  (`find_header`) is `100-continue` in any case. Once a byte of the body is there the client has stopped waiting, and
  RFC 9110 (10.1.1) lets the server skip it. Other values are ignored.
- `step` keeps it from happening twice. In `Length`, `pump` then only compares `rx.len()` with `at` after each read, and
  calls `answer_all` when the request is whole. So a long body is no longer scanned from its head at each read.

A request refused with 413 or 431 never gets here. One without a route gets the 100, and its 404 after the body.

**`pump`** becomes, per pass of its loop:

1. Unless `ready`, read, as today. Add the 32 zero bytes.
2. If the slot waits (a local `waits`, true when `had` and `body.step` is not `None`), look at the body: in item 2 the
   compare, in item 3 `take_body`. Not enough: `ready = false`, next pass. Refused: `res_reject`, clear `rx`,
   `last = true`, leave. Whole: reset `body`, write the 32 zeros again behind the new end, and go on.
3. `answer_all`. If it used nothing and does not close: `ready = false`, and if its third value is true `await_body`,
   `waits = true` and `ready = step != .Length`, because there may be chunks already. Leave if that wrote a 100,
   otherwise next pass.
4. Otherwise consume, and leave with `ready` from the third value, as today. Because of the new `true`, what is left
   behind the replies is looked at after the `SEND`. It may be a whole chunked request, or one that waits for its 100,
   and no further event would report it.

### 3. Chunked request bodies

No public API: `Req.body`, `Req.json` and `later` work as with a `Content-Length`. `max_body` limits the decoded body.

**Which heads** (`note_header` and the end of `scan_head`). `Framing` gains `foreign: bool`.

| Head | Answer |
|---|---|
| The value is `chunked`, in any case, once, in HTTP/1.1 | decoded |
| Any other value: `gzip, chunked`, `chunked, chunked`, `identity`, `chunked;q=1`, `xchunked`, empty | 501, close |
| `Transfer-Encoding` twice, with a `Content-Length` in either order, or in HTTP/1.0 | 400, close |
| A space before the colon, a folded value, a control byte in the value | 400, close, as today |

**How it stays off the fast path.** `scan_head` returns `body_len = CHUNKED`, which is 2^62. `end + CHUNKED` is larger
than any `to` and cannot overflow, so `answer_all` takes the request for an unfinished one. `pump` decodes the body in
place, and then `set_length` turns the line `Transfer-Encoding: chunked` in the buffer into `Content-Length:`, spaces
and the number. RFC 9112 (7.1.3) describes just that. The shortest spelling of the line, 25 bytes, leaves room for 10
digits, so `room` starts as the smaller of `max_body` and 9,999,999,999. From there on the request is an ordinary one:
`answer_all`, `Req`, `later` and the helpers need no change.

```blood
/// Looks at what has arrived in `buf[0..to]`, which 32 zero bytes follow. Returns 0 when more bytes are
/// needed, 200 when the request is whole and has a length, and otherwise the status that refuses it.
/// The second value is the new `to`.
priv fn take_body(mut buf: std.bytes.Bytes, to: u64, mut c: Body) -> (u16, u64)
priv fn set_length(mut buf: std.bytes.Bytes, to: u64, body_to: u64)
```

It walks a cursor `p` from `c.at`. Data moves left over the framing, so the request ends up as head, body, and then
whatever was pipelined behind it.

1. **Size.** `line_end(buf, p)` finds the first control byte. It must be `\r\n`, so a bare LF, a bare CR or a NUL,
   also inside an extension, is 400. The line is 1 to 15 hex digits (`std.num.digit_value`, no overflow), then
   optional blanks, then nothing or `;` and an extension, which is skipped. Anything else is 400, a size over `room`
   413. A size of 0 leads to `Trailer` with `left = MAX_HEAD`.
2. **Data.** `copy_within(c.at, p, n)` for the part that is here, unless `p == c.at`. After the last byte two more must
   be `\r\n`, otherwise 400.
3. **Trailer.** Lines as above, dropped unread, until an empty one. More than 16 KiB of them is 431.
4. **A line without an end** waits for more bytes. Over 4096 bytes (`CHUNK_LINE_MAX`) it is 400.
5. At the end the unparsed rest moves down to `c.at`, so the next call starts there.

**No quadratic work:** a data byte moves at most once, in the read that brought it, and not at all in the middle of a
large chunk. What is scanned again is one unfinished framing line, and the head is scanned twice more per request, not
per read. Measured on the prototype, CPU per 1 MB body, three times 600 requests (40 for the last): 0.12 to 0.15 ms with
a length, 0.12 to 0.15 in chunks of 16 KB, 0.13 to 0.18 in chunks of 1000 bytes, 0.23 to 0.30 of 100, 13 of 1.

### 4. Graceful stop

```blood
// Options gains:
    /// After SIGTERM or SIGINT the requests that have started get this long to finish. 0 is not at all.
    pub stop_secs: u64 = 10
// serve and serve_with: `needs { std.sys.Net, std.sys.Threads, std.sys.Signals }`. Otherwise unchanged.
```

`std.sys.Host` provides `Signals`, whose capability is `.Process`. So Blud's `package.blood` adds `.Process` to its
`caps`, and every application adds it to the `caps` of its `Dep` for Blud, and to its own if it lists any. Without that
`blood check` refuses, also in the workspace (tried, also with Blud as a Git dependency).

**What happens.** The first signal: the listeners close, so new connections are refused and a new server can bind the
port. Every reply from then on says `Connection: close`. A connection ends after such a reply, or when it was quiet for
over a second. Started requests and parked ones are finished. A second signal, or `stop_secs`, ends the workers at once
and cuts off what is left. A third one has its default action and kills the process, for a handler that never returns.

**What `serve` returns.** Nothing, as a success, once all workers and helpers have ended after a signal, whether or not
something was cut off. `Worker.run` then returns `.Ok(())`, so an application's function closes its database and ends.
Errors are as before. New: when a thread cannot be started, the others are told to end at once, and `serve` fails then
instead of when they end by themselves.

**Delivery.** `std.sys.Signals.open([.Term, .Int])` blocks both signals in the calling thread and opens a `signalfd`.
It comes before the first `Thread.spawn`, because threads inherit the mask. A worker cannot use `Signals` itself (the
service is not `shareable`), so the thread in `serve` waits, and reaches the workers through what phase 5 built: an
atomic in `Port` and the worker's `UringWake`.

```blood
pub service std.sys.Signals {
    fn open(signals: std.Vec<std.sys.Signal>) -> std.sys.SignalWatcher fails { std.sys.IoError };
    fn wait(w: std.sys.SignalWatcher, timeout_ns: std.Option<u64>)
        -> std.Option<std.sys.Signal> fails { std.sys.IoError };
    fn close(move w: std.sys.SignalWatcher) fails { std.sys.IoError };   // linear: close it when binding fails, too
}
pub fn std.sys.Uring.push_cancel_accept(mut u: std.sys.Uring, target_user_data: u64, user_data: u64) -> bool
pub fn std.sys.Thread.is_finished<T>(t: std.sys.Thread<T>) -> bool
```

`Port` gains `stop: std.sync.Atomic<u32>` with `RUN` 0, `DRAIN` 1, `HALT` 2. `serve_with` creates the ports (an eventfd
has no owner thread), keeps one reference each, and `Worker` carries the other, which `Worker.close` releases.

**`serve_with` after the last spawn:**

1. `attend` loops until every worker thread `is_finished`: `Signals.wait` for a second, or for 5 ms once a stop has
   begun. The first signal stores `DRAIN` and signals every wake. A second one, or the deadline by `std.perf.now_ns`,
   stores `HALT`, and `attend` returns. In each pass, if every helper thread has finished, send back the queued jobs
   with `try_recv` and `job_finish(.., close: true, ..)`. That used to follow the join of the helpers.
2. Close the watcher, which restores the default action. Join the workers, send back the jobs left, join the helpers,
   `close_drain` the channel, release the ports. The workers come first now, because a `HALT` leaves jobs in the queue
   that the helpers should not work off.

**In the worker**, all of it reached from `OP_WAKE` or once per turn:

- `finished` loads `stop` after draining the eventfd. `stop` (`@cold`) sets `w.halt` on `HALT`, and the first time
  `res.draining` and a cancel of the pending accept.
- While draining, `arm_accept` queues the cancel right behind each accept. So connections that the kernel had already
  completed are still taken, one by one, until the accept ends with an error. Then `accepted` closes the listener
  (`Loop.listener` becomes an `Option`), instead of resetting them.
- `answer_all` reads `res.draining` (new in `Res`) once per call and passes `!head.keep_alive || draining` to
  `res_begin`.
- `expired` gains a second case: draining, not busy, empty `tail`, quiet for more than one second. `sweep` does the
  rest, and it runs on time, because a worker that does not accept has the half second `TIMEOUT`. Closing quiet
  connections at once, as the first prototype did, cut off 34 to 40 of 40 active clients: their next request was on its
  way.
- `run` returns `.Ok(())` at the end of a turn when `draining && (halt || (live == 0 && listener is .None))`.

| Left open | Until |
|---|---|
| A half-sent request, a client that reads slowly | its end, the idle timeout, or `stop_secs` |
| A parked request | its reply, then the connection closes like a quiet one. At `HALT` the reply is dropped |
| A handler that blocks | `HALT` is seen when it returns, so `serve` waits for it, and only a third signal ends it |

Threads that the application started before `serve` do not block the signals, and the default action then ends the
process. The README says so.

### Acceptance

**The split.** `bench/accept.py` becomes the directory `bench/accept/`, run as `python3 -I bench/accept PORT [MODE ..]`.
Imports between its files work with `-I` (tried). The prototype's checks for the new files are `chunk.py`, `stop.py`,
`stop2.py` and `dial.py` in `/tmp/blud/owner5b`.

| File | Holds |
|---|---|
| `__main__.py` | The usage text and the choice of the mode |
| `client.py` | `PORT`, `GET`, `OK`, `dial`, `reply`, `ask`, `expect_ok`, `expect_refused`, `allocs`, `body_of`. `reply` returns `(100, head)` for an interim reply |
| `basic.py` | What runs today without a mode, as functions, and `workers` and `rival` |
| `waiting.py` | `idle` and `helpers`. Its 1300 connections each send right after they connect. Today about one run in ten fails there: the dropped SYN costs a second, and the idle timeout is one second |
| `bodies.py` | New, items 1 to 3. Part of the run without a mode |
| `stop.py` | New. `accept PORT stop APP` starts `APP` itself for each case |

`bench/app` gains, past the table: `GET /decode/{value}`, which answers three lines for `param_str(0)`,
`query_param("q")` and `cookie("sid")`, each `=` and the value or `-`. `POST /echo`, which answers the request body. And
`POST /pass`, the same from a helper.

1. `/decode/a%20b+c?q=a%20b+c%2B` with `Cookie: a=1; sid=xyz; sid=2` gives `=a b+c`, `=a b c+`, `=xyz`.
   `/decode/%zz?q=%` with `sid` gives three `-`. `/decode/a?x=100%&%71=%C3%A9&q=2` finds `é`. Also `%ff`, `?qq=1&q`
   (empty), `sid=` (empty), `SID=1` (none), and raw bytes over 127.
2. `Expect`, with a length and with chunks, on `/echo` and `/pass`, alone and behind a pipelined `/` and `/pass`: first
   the 100, then the body a byte at a time, then one 200. No 100 if `he` of `hello` is written together with the head.
   `curl -H 'Expect: 100-continue' -d hello` takes under 0.1 s.
3. Chunks: 400 random connections with a fixed seed: 1 to 8 requests, chunked, with a length and `GET`, chunks of 1 to
   20000 bytes, extensions, blanks, leading zeros, trailers, bodies up to 300 KB, written whole or in random pieces. The
   echo is the body. Each of these gets its status, a close, and no answer to a `GET` behind it:
   - 400: `5\n`, `5;a\nb\r\n`, `5\rhello`, `hello\n`, a size of 3 for `hello`, `0x5`, `+5`, `-5`, ` 5`, an empty size,
     `5 5`, 16 digits, a NUL in an extension, a bare LF in a trailer, an extension of 5000 bytes, and the heads of the
     table above.
   - 413: `fffffffffffffff`, and `100001` (one byte over 1 MiB). 431: five trailers of 4000 bytes. 501: see the table.
4. 4000 connections in a row to a fresh server take under 0.5 s.
5. Stop, each with exit code 0, on ports below 32768 (above, a closed client connection may hold the port):
   - 300 quiet connections, a half-sent request and four `/slow/500` with 4 helpers: the quiet ones close within 3 s,
     the others get their reply, and the half-sent one's says `Connection: close`. New connections are refused
     meanwhile.
   - 40 clients that request as fast as they can, with 1 and 2 workers, pipelined and not: no request without a reply.
   - A second server with one worker binds the port while the first one still answers `/slow/1000`, and right after an
     end.
   - A half-sent request and nothing else: the end comes after 10 s, or at once with a second signal. With a helper in
     `/slow/3000` a third signal ends the process (exit by the signal).

README: the three functions, `stop_secs` and what a stop does, `.Process` in the `caps` of its example, and the new
command of `accept`. The four "Known limits" in PROGRESS.md that end here: `Expect`, a repeated scan for bodies, the
late error of a thread that cannot start, and the restart that fails to bind.

---

## After 5b

Not planned at all yet: TLS, compression and static files, which a proxy in front does today, and WebSocket and SSE,
which need a connection that outlives its request.

**Phase 5c: first tagged release, with tests.** `*_tests.blood` beside `head`, `routes`, `incoming`, `req`, `res` and
`body`: each scan split at every byte, the refusals of 5b, and `blood test --fuzz` against a slow reference for the
chunk decoder and the router. A CI run of `blood check`, `blood lint`, `blood test` and `bench/accept`. Then
`CHANGELOG`, the tag `v0.1.0`, and a check that `blood pkg add github:skiptest66/blud@v0.1.0` works from an empty
directory. The licence is the one thing the user has to choose.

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
postponed items of TEAM_RULES.md, an `epoll` fallback first.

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
