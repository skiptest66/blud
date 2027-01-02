# Blud

An HTTP/1.1 server framework for [Blood](https://github.com/anomalyco/blood). One goal: fewer CPU nanoseconds per
request than Blood's own `pkg/http`.

**State: v0.3.0, before 1.0. [PLAN.md](PLAN.md) is at its end.** Routes with path parameters, handlers that can do I/O,
reply headers, an idle timeout, JSON in and out, large replies, several workers, helper threads for handlers that wait,
decoded parameters and cookies, chunked request bodies, `Expect: 100-continue`, a graceful stop, files from a directory
with ranges, limits on what clients can hold, counts of refusals and a fallback to `epoll` where io_uring is blocked
run. [CHANGELOG.md](CHANGELOG.md) lists what each version brought. Measured
against `pkg/http` in [bench/RESULTS.md](bench/RESULTS.md).

**How much less depends on the machine.** CPU per request for `/`, against `pkg/http` on its ring, one worker:

| | 16 conns | 64 conns | 256 conns | 64 conns at 60% load | 64 conns, 16 pipelined |
|---|---|---|---|---|---|
| Intel Xeon 6975P-C (GitHub runner, phase 16) | -11% | -7% | -8% | -14% | -27% |
| Neoverse-N2, arm64 (GitHub runner, phase 16) | -14% | -11% | -8% | -15% | -25% |
| The same Xeon, both over a Unix socket | -22% | -19% | -16% | -22% | -42% |
| The same Neoverse, both over a Unix socket | -11% | -16% | -13% | -25% | -37% |
| 2.3 GHz Xeon (virtual machine, phase 8) | -31% | -54% | -43% | | -44% |

On the two runners the p99 is lower as well in every column, but for one: 256 connections over a Unix socket on the Neoverse. A
Unix socket takes 35 to 62% of Blud's own CPU per request off, see "A proxy on the same machine".

## Example

`examples/hello/main.blood`, without its `main` function's error handling:

```blood
namespace hello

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
    needs { blud.Io, std.sys.Stdio }
{
    if w.id() == 0 && w.on_epoll() { std.sys.Stdio.eprintln("hello: io_uring is blocked here, so it runs on epoll and takes more CPU") }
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

A pattern has literal segments, `{name}` for one non-empty segment and, as its last segment, `*name` for the rest
of the path. Parameters are read by number, from 0. The most specific pattern that has the
method wins. Blud answers 404 and 405 itself, and `OPTIONS *` with 204 and `Allow`. A handler adds headers with
`res.header(name, value)` before it replies, and `res.send(code, content_type, body)` replies with any status and type.
A handler that blocks stops its whole worker: see "Handlers that wait".

- `res.redirect(code, url)` replies with `Location: url` and an empty body.
- `res.header`: `Content-Type` replaces the type of the reply, `Connection: close` closes after it, and `Date`,
  `Content-Length`, `Transfer-Encoding` and `Connection: keep-alive` are ignored.
- `text` sends `text/plain` without a charset. For UTF-8 text that a browser must render, set
  `res.header("Content-Type", "text/plain; charset=utf-8")`.
- `blud.answer(routes, request, handler)` returns the bytes a server would send, to test a handler without a socket.
  Bodies need `Content-Length`, `later` does nothing, `file` finds nothing, and `Date` is 1970.

`Options` has `addr` (127.0.0.1), `addr6` (none), `port` (8080), `unix` (none), `workers` (1), `helpers` (0),
`max_conns` per worker (16384), `max_body` (1 MiB), `stop_secs` (10), and:

| Option | Default | Does |
|---|---|---|
| `unix_mode` | 0666 | The permissions of the file of `unix`: who may write to it may connect |
| `idle_secs` | 75 | Closes a quiet connection. A request must arrive whole within it; a larger one also counts as traffic each 64 KiB. While a reply is sent it is 8 times this |
| `queue_max` | 1024 | Requests that may wait for a helper; one more is answered 503 and closed. At least 1 |
| `queue_secs` | 10 | A request that waited longer for a helper is answered 503 without the handler. 0 = no limit |
| `max_buffered` | 256 MiB | Bytes of unfinished request bodies per worker; a request that goes over is answered 503 and closed. One body above it gets 503 even if `max_body` allows it. 0 = no limit |

`serve` fails if something already listens on the port or on the path of `unix`, after trying for a second. It warns on stderr when `ulimit -n`
is too low for `max_conns`. A server that loses a worker, or all its helpers, drains and returns an error, also when
their functions returned `Ok`.

`addr6` is an IPv6 address and wins over `addr`: `blud.Options { addr6: .Some(std.sys.Ipv6Addr.UNSPECIFIED) }` is
`[::]`, which takes IPv4 too, on one listener (`IPV6_V6ONLY` off). It ran on GitHub's runners only, because the development
machine has no IPv6.

A worker function says `needs { blud.Io }`: the group of services that Blud uses, today `std.sys.Net`, `Clock`, `Fs`,
`Poll` and `Stdio`. What Blud needs later is added to the group, so the line stays. A function of your own that calls `serve` or
`serve_with` needs `{ blud.Io, std.sys.Unix, std.sys.Threads, std.sys.Signals }`; `main` with `provide { std.sys.Host,
std.sys.Threads.Live }` has them all.

## Running it

**Supervisor.** A trap (an index out of bounds, an overflow) in a handler ends the whole process, every worker with it:
exit status 101 and a `blood trap:` line on stderr (tried in a worker). Run Blud under something that restarts it, such
as systemd with `Restart=on-failure` or a container restart policy (neither tried). A restart right after `kill -9` works:
the kernel frees the port some hundred milliseconds late, and `serve` tries for a second.

**Client address.** Blud does not know who connected: `std.sys.Net` has no call for it, and `std.os.peer_addr` knows
IPv4 only and would put `std.os.Libc` into every application. Behind a proxy that address is the proxy's anyway. Let
the proxy set a header and read it, for example `req.header("x-real-ip")`. `header` gives the first line of a name, and
a client can send one itself: the proxy must replace the header, not add to it (not tried with a proxy).

**Load balancer.** Keep `idle_secs` (75) above the time for which the balancer or proxy keeps an idle connection to Blud,
often 60 s, so that the other side closes first. Else it can send a request on a connection that Blud is closing. Not
tried with a balancer.

**A proxy on the same machine.** Over a Unix socket Blud takes 35 to 62% less CPU per request than over 127.0.0.1, and nginx
served 16 to 20% more requests with the same CPU ([bench/RESULTS.md](bench/RESULTS.md), "Phase 16").
`blud.Options { unix: .Some("/run/app/http.sock") }` listens there and not on a port:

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
Blud's user must be able to write to that directory, and only that user should be, as in a `RuntimeDirectory` of systemd
(not tried). The path may have 107 bytes and its directory 93. A file that a killed server left is replaced, and any
other file at the path is an error. SIGTERM removes it. Use few workers: they share one
listener, so a burst of new connections spreads less evenly than over a port. Ran with nginx 1.24.0 and Caddy 2.6.2,
without TLS.

**Descriptors.** On the ring a worker holds 3, the process a few more, and then there is one per connection, one per file
over 36 KiB and what your code opens. `serve` warns when `ulimit -n` is below `workers * (max_conns + 4) + 8`, and does
not count files or yours. At the limit nothing is refused: new connections wait in the kernel's queue until one closes
(tried with `ulimit -n 24`). Raise it, or lower `max_conns`.

**Memory.** Resident memory of one worker on the ring, measured once (4-CPU virtual machine, Linux 6.18). Kernel socket
buffers come on top.

| A connection that | Holds | Bound by |
|---|---|---|
| is idle | 0.2 KB | |
| is idle after a request that arrived in parts, 15 KB head | 21 KB | 32 KiB of buffer |
| never finishes a 16 KB head | 16 KB | only `max_conns` and `idle_secs`, not `max_buffered` |
| never reads, having pipelined 100 KB replies | 316 KB | `max_conns` only, for 8 × `idle_secs` |
| has sent 900 KB of a 1 MB body | 892 KB | `max_buffered` |

So the worst case per worker is not `max_buffered`. Clients that do not read hold about 256 KiB of queued replies each,
plus one reply of any size that your handler writes: with 16384 connections and 100 KB replies that is about 5 GB
(computed from the table). Lower `max_conns` to what memory allows. `max_buffered` counts the bytes of unfinished bodies,
not buffer capacity. Requests that wait for a helper, at most `queue_max`, hold their body and the replies before them,
up to about 1.3 GiB with the defaults (computed). A worker also keeps up to 16 MiB of reply buffers for reuse, and each
worker and helper the files up to 36 KiB.

**Counting refusals.** `w.stats()` gives the counts of the whole server, for a handler's own metrics:

```blood
priv fn worker(move w: blud.Worker) -> Result<(), std.sys.IoError>
    needs { blud.Io }
{
    let stats = w.stats()
    let ended = w.run() { req, mut res =>
        match req.route() {
            METRICS => res.text("refused_404 ${stats.refused(404)}\nrefused_503 ${stats.refused(503)}\n")
            _ => res.status(404)
        }
    }
    stats.close()
    ended
}
```

`refused(code)` counts the replies with that status that Blud wrote itself since the start: 400, 413, 431, 501 and 505
for requests it does not take, 404 and 405 for routes, 404 and 416 from `res.file`, and 503 for a full or slow helper
queue, no helper and `max_buffered`. Not counted: what your handler answers, the 500 for a handler that wrote nothing,
and connections closed without a reply (over `max_conns`, idle). A helper has no `stats`, so answer such a route in the
worker. An ordinary request does not touch the counts.

## Reading a request

| API | Gives |
|---|---|
| `req.method()`, `req.header(name)`, `req.body()` | The method, the first header of that name, the whole body |
| `req.path()`, `req.query()`, `req.param(i)` | Bytes of the target as they were sent, not decoded |
| `req.param_u64(i)` | Path parameter `i` as a number |
| `req.param_str(i)` | Path parameter `i`, percent-decoded. It may hold NUL (`%00`), `/` and `..` |
| `req.query_param(name)` | The first query field of that name, percent-decoded and with `+` as a space. It may hold NUL, `/` and `..` |
| `req.cookie(name)` | The first cookie of that name, as it was sent |

`param_str` and `query_param` give an `Option<str>`, `cookie` an `Option<[u8]>`. `.None` means that there is no such
value, or, for the decoded ones, that it has a bad escape or is not UTF-8: the handler decides what to answer. Set a
cookie with `res.header("Set-Cookie", ..)`, once per cookie.

A body may come with a `Content-Length` or `chunked`; the handler sees no difference, and `max_body` limits the decoded
body. Chunk extensions and blanks behind the chunk sizes may total 16 KiB per request, more is answered 431. A chunked
request arrives with a `Content-Length` header instead of `Transfer-Encoding`. Any other transfer coding is answered 501. A client that sends `Expect: 100-continue` is told to go on before Blud waits for the body.

## Stopping

`serve` and `serve_with` take over SIGTERM and SIGINT and return when the server has stopped:

- At the first signal the listeners close, so new connections are refused and a new server can bind the port. Started
  and parked requests are finished. Every reply a worker writes from then on says `Connection: close`, and a connection
  that stays quiet for over a second is closed.
- After `stop_secs`, or at a second signal, the workers end at once and cut off what is left.
- A handler that blocks is only stopped when it returns. A third signal kills the process.

After a refusal (400, 413, 431 and the like), and after the replies of a stop, Blud shuts its sending side first and
drops what the client still sends, so that closing does not cut the reply. The connection is closed when the client
closes, or after one to two seconds, so a client that keeps its side open delays a stop by that.

Threads that the application started before `serve` do not block the two signals, and the default action then ends the
process at once.

## Handlers that wait

A handler that waits for a disk, a database or another server passes the request to a helper thread with
`res.later()`. Its worker goes on with the other connections; the next request of the same connection waits for the
reply. Like a worker, a helper has a function of its own, which opens what the thread needs:

```blood
priv fn worker(move w: blud.Worker) -> Result<(), std.sys.IoError>
    needs { blud.Io }
{
    w.run() { req, mut res =>
        match req.route() {
            HOME => res.text("ok")          // answered here
            SLOW => res.later()             // answered by a helper
            _ => res.status(404)
        }
    }
}

priv fn helper(move h: blud.Helper) -> Result<(), std.sys.IoError>
    needs { std.sys.Clock }
{
    h.run() { req, mut res =>
        std.sys.Clock.sleep(std.time.millis(5))   // blocks this helper only
        res.text("done")
    }
    .Ok(())
}

// in main:
blud.serve_with(blud.Options { workers: 2, helpers: 16 }, routes, worker, helper)?
```

| API | Does |
|---|---|
| `blud.serve_with(options, routes, worker, helper)` | `serve`, and `options.helpers` threads that run `helper`, shared by all workers |
| `res.later()` | Hands the request to a helper. Without helpers (plain `serve`) and inside a helper it does nothing, so a handler that only calls it answers 500 there |
| `h.run(handle)` | Answers handed requests on this thread; returns when every worker has ended |
| `h.close()` | For a helper function that cannot start. It should print why: `serve_with` returns the error only when the workers end |

- Handing over costs about 3 us of CPU at 64 connections, and more when there is little to do, so shorter work belongs in
  the worker. A handed request starts at the latest when the worker ends its turn.
- The helper's handler gets the whole request, with the same route and parameters, and replies as usual. It does not
  see the worker's locals, and headers added before `later` are dropped.
- At most `queue_max` requests wait for a helper. One more is answered 503 and closed, as are all when no helper could start.
- A connection that waits for a helper is never idle, so a helper needs its own time limits.

## Files

```blood
const STATIC: u32 = 3

// in main, before `serve`:
routes.files("public")
routes.get("/static/*path", STATIC)

// in the handler:
STATIC => res.file(req, req.param(0))
```

`routes.files(dir)` reads the directory when `serve` starts, before it binds, and `serve` fails if it cannot. Files
added later are not found, and a second `files` call replaces the directory of the first. Names that begin with a dot,
names that are not UTF-8 and links to directories are left out without a word. A link to a file is served, also when
its target lies outside `dir` or is hidden, so put no link there to what must stay private. `res.file(req, name)` sends
the file of that name, a path below `dir` without a leading slash. The name is only looked up in the list made at start,
so no `..` in a request reaches anything else. It is compared as it is: for names with escapes pass
`req.param_str(0) ?? ""`.

- The content type comes from the extension, with `charset=utf-8` for `text/*`, and is `application/octet-stream`
  otherwise. An unknown name is 404.
- The `ETag` is the length and the modification time. A request that names it in `If-None-Match` gets 304. `HEAD` works.
- Headers such as `Cache-Control` are added before, with `res.header`.
- If `app.js.br` or `app.js.gz` lies beside `app.js`, a client whose `Accept-Encoding` takes `br` or `gzip` gets that
  one, `br` first, and every reply for `app.js` says `Vary: Accept-Encoding`. Blud compresses nothing itself. `*` counts
  for neither, and only the first `Accept-Encoding` line is read.
- It works in a helper too, for a download that needs a database lookup first.

Limits:

- Files up to 36 KiB are read at start and kept in memory, once per worker and helper. Larger ones are sent from the
  page cache with `sendfile`, and each holds a descriptor: raise `ulimit -n` by the number of files over 36 KiB.
- A file that is not in the page cache is read from the disk by the worker, up to 1 MiB at a time, and its other
  connections wait for that.
- Replace a file by renaming another over it, and restart the server to serve the new one. Writing into a file that is
  being sent changes what the client gets, and truncating it ends the connection. A small file is served as it was at
  start.
- A `GET` with one `Range` gets 206 with those bytes, or 416 when it starts past the end. Several ranges, a malformed one,
  or an `If-Range` that is not the current ETag get the whole file. A `.br` or `.gz` variant is always sent whole.
- While a reply is sent the idle timeout is 8 times `idle_secs`, 10 minutes by default, and a client that takes nothing
  for that long is closed. A very slow one is closed too: the server sees it take data only when a piece of the file
  goes through its ring, on loopback about every 1.2 MB. Measured there with a 20 MB file, for two minutes each: with
  `idle_secs` 2 a reader of 100 KB/s went on and one of 75 KB/s was cut, with 3 one of 75 went on and 50 was cut, with
  10 one of 25 went on and 10 was cut. By that, the former default of 60 cuts below about 3 KB/s (computed, not tried). All of
  this was measured on the ring only. On `epoll` each partial write counts as traffic, and where the bound lies there
  was not measured.

At 100 KB a file took 45% less CPU per request than the same bytes from memory ([bench/RESULTS.md](bench/RESULTS.md)).

## Without io_uring

Blud runs on io_uring. Where it cannot open a ring, it runs on `epoll` with the same behaviour and takes more CPU per
request. That is the case:

- in a container with Docker's default seccomp profile,
- where the sysctl `kernel.io_uring_disabled` forbids it,
- on a kernel before 6.0, which `std.sys.Uring` needs.

Nothing has to be set, and there is no switch. `serve` finds out once, at start, and all workers do the same. Blud
prints nothing itself, because that would put `std.sys.Stdio` into every application: ask `w.on_epoll()` in the worker
function, as the example above does.

Tested here with `bench/noring.c`, which makes the three io_uring calls fail as a seccomp filter does. CI runs
the release binary in a Docker container with the default profile (`bench/docker.sh`): there it runs on the fallback.
The other two cases were not tried.

Server CPU ns per request for `/`, one worker, median of 14 rounds on one 4-CPU virtual machine
([bench/RESULTS.md](bench/RESULTS.md), phase 8). Both servers, `bench/app` and `pkg/http`, on both backends:

| | 16 conns | 64 conns | 256 conns | 64 conns, 16 pipelined |
|---|---|---|---|---|
| Blud on the ring | 6036 | 3808 | 3782 | 304 |
| Blud on `epoll` | 7362 | 5043 | 4318 | 432 |
| `pkg/http` on its ring | 8698 | 8199 | 6664 | 540 |
| `pkg/http` on `epoll` | 7734 | 5800 | 5864 | 736 |

A request that waits for a helper took 8068 ns on `epoll` against 6432 on the ring; a 100 KB reply from memory took
less on `epoll`, 21634 against 24070, and a 100 KB file the same, 12660 against 12663.

For the ring in a container, allow `io_uring_setup`, `io_uring_enter` and `io_uring_register` in the seccomp profile.

## A database

`examples/items/main.blood` is a JSON API over a SQLite file with the `bsqlite` package. Each worker opens the file
and answers `GET /items/{id}` itself; `POST /items` waits for the disk, so one helper with a writing connection
answers it.

```sh
blood build items.main --release -o /tmp/blud/items
/tmp/blud/items    # 127.0.0.1:8080, file /tmp/blud/items.db

curl -i -X POST -d '{"name":"first"}' http://127.0.0.1:8080/items    # 201 {"id":1,"name":"first"} on a new file
curl -i http://127.0.0.1:8080/items/1                                # 200
```

PostgreSQL with the `pg` package works in a helper. Its function lists the services `pg` uses in its `needs`, `main`
provides the layers, and the workspace grants `tls.io` its `caps`: see [ARCHITECTURE.md](ARCHITECTURE.md), section 7.
Tried without a password and without TLS.

## Using Blud from another project

```sh
blood pkg add github:skiptest66/blud@b9a4b79fca1af03c23554272390b2f803d050a7de70941c725704377144680ca --caps Clock,Fs,Net,Process,Scheduler,Stdio
```

Blud needs `.Process` to take over the two signals, `.Fs` for files and `.Stdio` for a warning about `ulimit -n`. A package
that lists its own `caps` adds them there.

The commit is the one of v0.2.0: once the tag exists on GitHub, `@v0.2.0` works in its place. v0.1.0 is commit
`0e0406fb00fea6a43704583b5cc2367fdb6fea5510defb408886ea2b09fa9d82`, and [CHANGELOG.md](CHANGELOG.md) has the two lines
that an application changes between them. Blud alone is fetched, not what the examples need. While this repository is
private, `gh auth setup-git` is needed too.

## JSON and large replies

For a type with `@derive(std.Json)`:

```blood
res.json_of(200, page)              // encodes straight into the reply buffer
match (try req.json<Page>()) {      // decodes the body; only white space may follow the value
    .Ok(page) => res.json_of(201, page)
    .Err(_) => res.status(400)
}
```

`res.write` appends a large reply where it is sent from, instead of building it elsewhere and copying it:

```blood
res.write(200, "text/plain") { mut out =>
    for row in rows { out.push_str(row) }
}
```

The closure must only append to `out`: if the buffer comes back shorter or without the reply's head, Blud answers 500
and closes. The length of a
`json_of` or `write` reply is written after the body, so `Content-Length` has spaces before the number, which HTTP
allows.

## Repository

| File | Holds |
|---|---|
| [TEAM_RULES.md](TEAM_RULES.md) | How the owner, coder and reviewer agents work |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The design, its alternatives, and what is still unverified |
| [PLAN.md](PLAN.md) | The phases, the public API, and the benchmark plan |
| [CHANGELOG.md](CHANGELOG.md) | What each release has, and its limits |
| `src/*_tests.blood` | Tests of the library; `blood test` runs them |
| [PROGRESS.md](PROGRESS.md) | What is done, what is next, measured numbers |
| `src/` | The library |
| `examples/hello/` | A small application |
| `examples/items/` | A JSON API over SQLite, with a helper thread |
| `bench/` | `app/` measured server, `rival/` the same on `pkg/http`, `table/` their 40 routes and JSON object, `accept/` checks (`accept/www.py` writes the files for them and for the benchmark), `check.sh` what CI runs, `noring.c` blocks io_uring for a command, `nginx.conf` the proxy that the benchmark workflow measures, `docker.sh` runs the app in a container (CI), `load.c` client, `run.sh` driver, `headers.txt` browser headers for it, `micro/` `answer_all` without sockets, `probe.c` C reference server |

## Build and run

From the repository root, with the toolchain below on `PATH`:

```sh
mkdir -p /tmp/blud
blood check
bench/check.sh    # check, lint, tests and the accept modes but `rival`, on the ring and on epoll, some on a Unix socket too, as CI

# any server without io_uring: noring [-n] COMMAND [ARGUMENTS...], with EPERM, or ENOSYS after -n
cc -O2 -o /tmp/blud/noring bench/noring.c

# hello: on 127.0.0.1:8080, routes /, /users/{id} and /host
blood build hello.main --release -o /tmp/blud/hello
/tmp/blud/hello

# the benchmark app: app PORT WORKERS [IDLE_SECS [HELPERS [DIR]]], with DIR the routes /file and /copy
blood build bench_app.main --release -o /tmp/blud/app
/tmp/blud/app 8080 1

# from another shell, against a running bench app
python3 -I bench/accept 8080              # app PORT 1
python3 -I bench/accept 8080 workers      # app PORT 2
python3 -I bench/accept 8080 idle         # app PORT 1 2
python3 -I bench/accept 8080 helpers      # app PORT 1 1 4
python3 -I bench/accept 8080 rival 8081   # app PORT 1 and rival 8081

# how the server stops, and what it does with files: both start the app themselves, on the ports after 24000
python3 -I bench/accept 24000 stop /tmp/blud/app
python3 -I bench/accept 24000 files /tmp/blud/app
python3 -I bench/accept 24000 bursts /tmp/blud/app

# on a Unix socket: a PORT with a `/` is its path, for the checks above too
python3 -I bench/accept /tmp/blud/check.sock unix /tmp/blud/app

# beside 1000 busy connections of the load client, which it starts too
cc -O2 -pthread -o /tmp/blud/load bench/load.c -lm
python3 -I bench/accept 24000 busy /tmp/blud/app /tmp/blud/load

# random traffic that checks every reply, for changes to the event loop: see the top of the file
c++ -O2 -std=c++20 -o /tmp/blud/stress bench/stress.cc

# the server it is compared with: rival PORT [SHARDS [DIR]], 1 shard by default
bench/rival/stage.sh /tmp/blood /tmp/blud/rival
/tmp/blud/rival 8081

# 2 rounds of CPU per request for both; LOAD_PATH picks the path, LOAD_BODY is POSTed to it if set
LOAD_PATH=/users/42/posts/7 bench/run.sh 2 0.7 "3 64 1" "blud=/tmp/blud/app %P 1" "rival=/tmp/blud/rival %P"
```

`workers` is best set to the number of cores the server may use. The `cores` column of `bench/run.sh` is the median of
busy server cores: below the number of server CPUs, the client was the bottleneck. `NAME@PATH=COMMAND` asks
that contender for a path of its own. `LOAD_ALSO="16 /path"` runs a
second client beside the first and prints its row as `NAME+`.

To compare latency, give every server the same rate: a load may have the requests per second as a fourth number,
`"2 256 1 200000"`, and the second client takes `LOAD_ALSO="64 / 500"`, or `"64 / 500 close"` for a connection per
request. It spins, so give it a CPU of its own with `ALSO_CPUS`. `bench/load.c` reads `LOAD_RATE`, `LOAD_CLOSE` and `LOAD_TAIL`.
Below the table a line per contender says in how many rounds the rate was missed or the client itself sent late:
those rounds say nothing about latency.

The first `blood check` on a machine fetches `bsqlite`, which `examples/items` needs, from GitHub.

## Toolchain

Linux x86-64 with AVX2, glibc 2.27+ and Clang 16+. Linux on arm64 works too, with Clang 18: `bench/check.sh` passed on a
Neoverse-V3 (phase 12), but CI only covers x86-64. `bench/check.sh` also needs io_uring, for the runs on the ring.
Blood is pinned to **v0.0.30**:

```sh
git clone --depth 1 --branch v0.0.30 https://github.com/anomalyco/blood /tmp/blood
sh /tmp/blood/tools/install/install.sh --version 0.0.30
export PATH="$HOME/.blood/bin:$PATH"
blood --version        # blood 0.0.30
```

The installer checks the archive's SHA-256. The clone is also needed later: it is the reference for `std` and
`pkg` signatures, and `bench/rival` builds `pkg/http` from it.

Licensed under the [MIT licence](LICENSE).
