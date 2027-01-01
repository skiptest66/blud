# Blud plan

Read ARCHITECTURE.md first: it holds the reasons. This file says what to build, in which order, and how to
tell that it is done. Phase 7 is specified for coding. Later phases are fixed in goal and order only.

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
| 7 | Files without a copy | next, specified, prototype ran |
| 8 | Running where io_uring is blocked | outline |
| 9 | A cheaper hand-over to helpers | outline |

### Why this order

For short replies nothing worth a phase is left: on `/` Blud is close to a C server that does not parse, and phase 6
ended by its stop rules. What is left is in the other kinds of reply.

- **Files** are the largest gain that a prototype showed. At 100 KB it took 32% less CPU per request than copying the
  same bytes from memory, at 240 KB 54% less (screening, see phase 7). An application has no good way to send a file
  today: reading it in the handler blocks the worker and copies it twice.
- **io_uring is blocked** by Docker's default seccomp profile (its documentation says so, not tried here), and there
  `serve` fails at start. That is worth more to some applications than any speed, but it makes nothing faster, and
  whoever controls the container can allow three system calls. So it comes second.
- **The hand-over** is about 6 us of CPU in every request that waits. With PostgreSQL in the helpers a request took about
  17 us in all (one run of 1 s).

---

## Phases 1 to 6: done

Acceptance output is in PROGRESS.md, numbers in bench/RESULTS.md, the reasons in ARCHITECTURE.md, the original text in
git (phase 1 at `7486cef:PLAN.md`, phases 2 and 3 at `26e7ac7:PLAN.md`, phases 4 and 5 at `2f29aba:PLAN.md`, phases 5b to
6 at `c74b442:PLAN.md`). What still explains the code:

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

---

## Phase 7: files without a copy

**Goal.** `res.file(req, name)` sends a file of a directory with less CPU than anything an application can write itself,
and a request that sends no file pays nothing for it.

A prototype ran: `/tmp/blud/owner7/files.patch` applies to `c74b442` with `patch -p1`, while that machine lives (the
sources are in `/tmp/blud/owner7/files-proto`). It has the large and the small files, without helpers, compressed
variants or tests. Take the code from it; where it differs from this text, the text wins. It answered pipelined files and
small replies in order, survived 300 clients that left in the middle of 100 MB, and 50 that never read. While one client
fetched 100 MB, another got `/` in 1.2 ms at worst.

Screening, CPU ns per request, 64 connections, 6 rounds of 0.5 s, Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, server on
CPU 0. "Copy" is `res.text` of the same bytes in memory, measured twice:

| Size | Copy | File |
|---|---|---|
| 16 KB | 7284 / 7407 | 6732 |
| 32 KB | 10674 / 9259 | 10886 |
| 64 KB | 15588 / 15998 | 13094 |
| 100 KB | 22384 / 23204 | 15370 |
| 240 KB | 53250 / 52664 | 24508 |

**Stop rule.** If at 100 KB the file is not 20% below the copy in 14 rounds, commit 2 is dropped and every file is kept in
memory.

### API

```blood
/// Lets `Res.file` send the files below `dir`, as they are when the server starts: a file added later
/// is not found. Names that begin with a dot and links to directories are left out. `serve` fails if
/// the directory cannot be read.
pub fn Routes.files(mut r: Routes, dir: str)
/// Replies with the file called `name`, a path below the directory of `Routes.files` without a leading
/// slash. 404 if there is none, 304 if `req` says that the client has it. Headers such as
/// `Cache-Control` are added before, with `header`.
pub fn Res.file(mut r: Res, req: Req, name: [u8])
```

In an application: `routes.files("public")`, `routes.get("/static/*path", STATIC)` and
`STATIC => res.file(req, req.param(0))`. `name` is compared as it is, so for names with escapes the application passes
`req.param_str(0) ?? ""`.

**What changes for every application.** A library cannot provide a system layer itself (the compiler refuses it, tried), so
`std.sys.Fs` joins the `needs` of `Worker.run`, `serve` and `serve_with`, and `.Fs` joins the `caps` of Blud and of
every `Dep` for it, also where no file is sent. A second entry point would spare those applications one word and cost two
paths through the event loop. Few applications exist yet, so the break is cheapest now.

### The table

`serve_with` reads the directory before it binds. Each worker and helper gets its own copy of the table, as with the
routes, and the descriptors are shared by all: `sendfile` takes an offset, so nothing in them changes.

```blood
/// Up to this size a file is kept in memory and copied into the reply.
priv const SMALL_FILE: u64 = 49_152
priv struct File {
    name: str
    etag: str
    /// The header lines from `Content-Type` to `Content-Length` and `ETag`, each with its line end.
    lines: std.bytes.Bytes
    len: u64
    /// The whole file if it is small, else empty.
    body: std.bytes.Bytes
    /// The place of the descriptor in `Opened`, `NO_FILE` for a small file.
    fd: u32
}
/// The open files, shared by all workers.
priv struct Opened { fds: Vec<std.os.Fd> }
/// What is still to be sent of a file, behind the reply bytes before it.
@derive(Copy)
priv struct Part { fd: u32 = NO_FILE, at: u64 = 0, end: u64 = 0 }
```

- **Scan:** `std.sys.Fs.list`, recursively into real directories. `std.sys.Fs.stat_follow_os` decides what a link is, so a
  link to a file counts. Anything but a regular file is skipped. Then `sort_by` with `std.bytes.cmp` on the name.
- **Lookup:** binary search by name. A request path never reaches the file system, so `..`, links and devices need no
  check.
- **Content type:** `std.mime.from_path`, otherwise `application/octet-stream`. `text/*` gets `; charset=utf-8`.
- **ETag:** the length and the modification time in ns, `"1234-1798804920936717571"`, in quotes.
- **Limits, for the README:** a file that is not in the page cache is read from the disk by the worker, up to 1 MiB at a
  time, and its other connections wait for that. Each file over 48 KiB holds a descriptor. The small ones are in memory once per worker and
  helper. A file must be replaced by renaming, and the server restarted to see it. Writing into one that is being sent
  changes what the client gets, and truncating it ends the connection. There are no ranges: a `Range` header is
  ignored, which HTTP allows, but a browser cannot seek in a video.

### The reply

`Res` gains `files: Vec<File>`, `part: Part` and `ends: bool`. In order:

1. Nothing if `done`. No such file: `extra.clear()`, then 404.
2. If `If-None-Match` is `*` or contains the ETag with its quotes: 304 with the `ETag` line. That also covers lists and
   `W/`, which a proxy adds when it compresses.
3. `HTTP/1.1 200 OK`, `Date`, `lines`, `Connection: close` if `close`, the handler's own lines, the blank line. For a
   small file the body follows and nothing else is special, also when pipelined. `HEAD` stops at the blank line.
4. A large file sets `part`, keeps `close` in `ends` and then sets `close`. That is the branch in `answer_all` that
   `later` already uses, so the loop has no new check. There it returns `(next, res.ends, next < to)`.

No step allocates.

### Sending

`Conn` gains `part: Part`, which `close_slot` resets. `settle` tests `res.part` only when it has something to send, and
calls:

```blood
/// Sends `out` and the file behind it, as far as the socket takes them now. True when both are out and
/// the connection goes on. What is left goes through the ring, and its completion calls `send_part`.
priv fn send_with_file(mut w: Loop, slot: u64, move out: std.bytes.Bytes) -> bool needs { std.sys.Net, std.sys.Fs }
/// Moves the next piece of the file of `slot` into the socket. True when the file is out. Otherwise a
/// `SEND` is queued that comes back here, or the slot is closing.
priv fn send_part(mut w: Loop, slot: u64) -> bool needs { std.sys.Net, std.sys.Fs }
// what they call:
fn std.sys.Net.send_from(fd: std.os.Fd, tx: std.bytes.Bytes, from: u64) -> u64 fails { std.sys.IoError }
fn std.sys.Net.try_sendfile_os(fd: std.os.Fd, file: std.sys.NativeFileFd, offset: u64, len: u64) -> Option<u64> fails { std.sys.IoError }
fn std.sys.Fs.native_fd(fd: std.os.Fd) -> std.Option<std.sys.NativeFileFd> from { fd }
fn std.sys.Fs.read_at(fd: std.os.Fd, at: u64, len: u64, mut into: std.bytes.Bytes) -> u64 fails { std.sys.IoError }
```

- **The head does not wait for the ring.** `send_with_file` sends it with `send_from` and the file right behind it. Queued
  in the ring, with the file sent at its completion, it cost 17928 ns at 100 KB instead of 15370, and at 32 KB more
  than the copy.
- **Not all of `out` fits:** `Conn.sent = n` and `push_reply(out, n)`. `sent` then calls `send_part` when the reply is
  out and `part` is set, before it looks at `last`.
- **One `sendfile` per call, 1 MiB at most.** If something is left, the next 16 KiB are read into a pool buffer and queued
  as a `SEND`. The ring waits for room in the socket, which `std.sys.Uring` cannot poll for, and the other connections
  get their turn meanwhile. Its completion continues with `sendfile`.
- 0 bytes moved, or an error other than `.WouldBlock`, closes the connection, because its `Content-Length` can no longer
  be kept.
- **Reading on.** After a direct send no completion follows that would read the next request, and the multishot poll does
  not repeat an event. So `pump` becomes a loop of at most `READS_MAX` rounds over what it does today (`pump_once`),
  which goes on while `settle` returns true, and ends in `resume_later`.

`worker.blood` would pass 400 lines: move `start_close` and `finish_close` to `conn.blood` first.

### Helpers

`Helper` gets the table, so `file` works there too, for a download that needs a database lookup first. `Done` gains
`part: Part`, and `job_finish` takes it. `finished` stores it in the connection and queues the reply with `push_reply`
as today, so `sent` continues with the file. That is the slower way through the ring, which a helper's reply takes
anyway.

### Compressed variants

If `app.js.br` or `app.js.gz` lies beside `app.js`, a client that accepts it gets that one: fewer bytes are cheaper than
any way of sending them. After the sort each plain row is linked to its variants, which stay files of their own:

```blood
/// The file that replaces a plain one for a client that accepts its coding.
priv struct Variant {
    /// Its row in the table, or `NO_FILE`.
    row: u32
    /// As in `File`, but with the type of the plain file, and with `Content-Encoding` and `Vary`.
    lines: std.bytes.Bytes
}
// File gains `br: Variant` and `gz: Variant`.
```

- `br` is taken before `gzip`, and either only if `Accept-Encoding` has it as a whole token, in any case, without a `q` of
  zero. `*` counts for neither.
- The reply is the `lines` of the variant and the length, ETag and body of its row.
- Every reply for a name that has a variant carries `Vary: Accept-Encoding`, also the plain one, whose own `lines` get it
  when they are linked, and the 304.
- `app.js.gz` asked for by that name is sent as the gzip file it is.

### Commits

| # | Commit | Files |
|---|---|---|
| 1 | Small and large files from memory, 304, `HEAD`, `.Fs` everywhere, the mode `files` of `bench/accept` | `files.blood` (new), `files_tests.blood` (new), `routes.blood`, `res.blood`, `app.blood`, `worker.blood`, `conn.blood`, every `package.blood`, `bench/` |
| 2 | Large files with `sendfile` | `files.blood`, `answer.blood`, `worker.blood`, `linger.blood`, `conn.blood` |
| 3 | Files from helpers | `helper.blood`, `app.blood` |
| 4 | Compressed variants | `files.blood` |
| 5 | README, CHANGELOG | |

README: a section "Files" with the example and the limits above, the new `caps` and `needs`, and two facts that users
need and it does not have yet. In a container with Docker's default seccomp profile io_uring is blocked, and `io_uring_setup`,
`io_uring_enter` and `io_uring_register` have to be allowed. And `pg` works in a helper: see ARCHITECTURE.md, section 7,
for what the helper function needs.

### Acceptance

`bench/accept/www.py DIR` writes the files: 0, 1, 49152 and 49153 bytes, 100 KB, 20 MB, `sub/dir/app.js` with both
variants, `with space.txt`, `.secret`, a link to a file and one to a directory. `bench/app` gains a fifth argument `DIR`,
and with it `GET /file/*name`, the same from a helper as `/file-later/*name`, and `GET /copy/{kb}`, which answers that
many KB from one buffer in memory. `bench/check.sh` runs the mode `files` too.

1. Every file by its name: the same bytes, length and type, and the same head for `HEAD`. `/file-later` the same.
2. 404, and the connection stays: `.secret`, `../package.blood`, `%2e%2e/package.blood`, `sub`, `sub/`, an empty name, a
   file behind the linked directory. `with%20space.txt` through `param_str`.
3. 304 for the ETag alone, in a list, with `W/` and for `*`, with `ETag` and `Cache-Control`. 200 for another one.
4. `/`, 100 KB, `/`, 20 MB, a small file, a 404 and 100 KB with `Connection: close`, written at once: whole, in order,
   then the end. Also with `/file-later` among them.
5. 300 clients that leave in the middle of 20 MB, half with a reset: the server answers, and `/proc/PID/fd` has as many
   entries as before.
6. 20 MB arrive whole while another connection asks for `/` without pause and never waits over 50 ms. 50 clients that
   ask for 20 MB and do not read: `/` is answered, and with an idle timeout of 2 s they are closed within 5 s.
7. SIGTERM during a download of 20 MB that takes a few seconds: it ends whole, and the exit code is 0.
8. A file truncated while it is sent ends that connection only. A missing `DIR`: exit 1, and the message names it.
9. `/allocs` rises by 0 over 2000 files of each kind.
10. Variants: `br`, `gzip`, both, `gzip;q=0`, `x-gzip`, none.

`files_tests.blood`: the lookup in tables of 0 to 20 names, the ETag and `Accept-Encoding` matches.

**Benchmark,** 14 rounds, `bench/run.sh`, one worker:

- Give `bench/run.sh` contenders with a path of their own, `NAME@PATH=COMMAND`, because these differ only in the path.
- `3 64 1` at 16, 40, 56, 100 and 240 KB (`load.c` takes replies up to 256 KB): `/copy/N` twice, `/file/..` and the
  rival. Move `SMALL_FILE` if 40 or 56 KB contradicts it.
- The rival serves `/file/*name` with `http.serve_file(std.path.OsPath.from_str(dir), name, req)`, which `pkg/http` offers
  for this. It reads the file for each request, so say that in RESULTS.md.
- **The direct path:** `/` at `3 64 1` and `3 64 16`, `prev` against `blud` twice, and `bench/micro`, where more than 1 ns
  is a finding. The prototype leaves this open: in 8 rounds its medians at `3 64 1` were 2 to 9% higher, within the ranges
  (4048 and 3849, before 3768 and 3722), and level at `3 64 16` (308 and 284, before 298 and 301). If the gap stays,
  the suspect is the loop in `pump`: let only `send_with_file` come back to it.

---

## After phase 7

**Phase 8: running where io_uring is blocked.** When `std.sys.Uring.open` gives nothing, the worker runs on
`std.sys.Poll` instead: edge-triggered, `send_from` where the ring would queue a `SEND`, and a `Waker` in place of the
eventfd. Only `worker.blood` and its neighbours know the ring, so this is a second event loop beside them, or the same
one over an enum of both, whichever leaves the numbers of the ring alone: that is the stop rule. In the C probe `epoll`
cost 10 to 36% more CPU per request than our pattern at depth 1. `std.sys.Poll` joins the `needs` like `Fs` did. First
step: try Blud in a container with the default profile.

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
