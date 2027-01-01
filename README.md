# Blud

An HTTP/1.1 server framework for [Blood](https://github.com/anomalyco/blood). One goal: fewer CPU nanoseconds per
request than Blood's own `pkg/http`.

**State: phase 7. Routes with path parameters, handlers that can do I/O, reply headers, an idle timeout, JSON in and
out, large replies, several workers, helper threads for handlers that wait, decoded parameters and cookies, chunked
request bodies, `Expect: 100-continue`, a graceful stop and files from a directory run. Measured against
`pkg/http` in [bench/RESULTS.md](bench/RESULTS.md).** See [PROGRESS.md](PROGRESS.md).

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

A pattern has literal segments, `{name}` for one non-empty segment and, as its last segment, `*name` for the rest
of the path. Parameters are read by number, from 0. Blud answers 404 and 405 itself. A handler adds headers with
`res.header(name, value)` before it replies, and `res.send(code, content_type, body)` replies with any status and type.
A handler that blocks stops its whole worker: see the next section.

`Options` has `addr` (127.0.0.1), `port` (8080), `workers` (1), `helpers` (0), `max_conns` per worker (16384),
`max_body` (1 MiB), `idle_secs` (60) and `stop_secs` (10).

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
    needs { std.sys.Net, std.sys.Clock, std.sys.Fs }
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

- Handing over costs about 6 us of CPU (measured with 16 helpers, less with fewer), so shorter work belongs in the worker.
- The helper's handler gets the whole request, with the same route and parameters, and replies as usual. It does not
  see the worker's locals, and headers added before `later` are dropped.
- At most 1024 requests wait for a helper. One more is answered 503 and closed, as are all when no helper could start.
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
- There are no ranges: a `Range` header is ignored, which HTTP allows, but a browser cannot seek in a video.
- While a file is sent the idle timeout is 8 times `idle_secs`, 8 minutes by default, and a client that takes nothing
  for that long is closed. A very slow one is closed too: the server sees it take data only when a piece of the file
  goes through its ring, on loopback about every 1.2 MB. Measured there with a 20 MB file, for two minutes each: with
  `idle_secs` 2 a reader of 100 KB/s went on and one of 75 KB/s was cut, with 3 one of 75 went on and 50 was cut, with
  10 one of 25 went on and 10 was cut. By that, the default of 60 cuts below about 3 KB/s (computed, not tried).

At 100 KB a file took 45% less CPU per request than the same bytes from memory ([bench/RESULTS.md](bench/RESULTS.md)).

**What changed for every application**, also one that sends no file: `.Fs` is in the `caps` of Blud and of every `Dep`
for it, and `std.sys.Fs` is in the `needs` of the worker function and of whoever calls `serve` or `serve_with`.

## Running in a container

io_uring is blocked by Docker's default seccomp profile, according to Docker's documentation (not tried here), and then
`serve` fails at start. Allow `io_uring_setup`, `io_uring_enter` and `io_uring_register` in the profile.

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
blood pkg add github:skiptest66/blud@0e0406fb00fea6a43704583b5cc2367fdb6fea5510defb408886ea2b09fa9d82 --caps Clock,Net,Process,Scheduler
```

Blud needs `.Process` to take over the two signals. A package that lists its own `caps` adds it there too.

This line gives v0.1.0, whose API is the one before files: no `Routes.files` and no `Res.file`, and neither `.Fs` in
`caps` nor `std.sys.Fs` in `needs`. The text above describes `main`.

Blud alone is fetched, not what the examples need. The commit is the one of v0.1.0: once the tag exists on GitHub, `@v0.1.0`
works in its place. While this repository is private,
`gh auth setup-git` is needed too.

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
| `bench/` | `app/` measured server, `rival/` the same on `pkg/http`, `table/` their 40 routes and JSON object, `accept/` checks (`accept/www.py` writes the files for them and for the benchmark), `check.sh` what CI runs, `load.c` client, `run.sh` driver, `headers.txt` browser headers for it, `micro/` `answer_all` without sockets, `probe.c` C reference server |

## Build and run

From the repository root, with the toolchain below on `PATH`:

```sh
mkdir -p /tmp/blud
blood check
bench/check.sh    # check, lint, tests and the accept modes but `rival`, as CI runs them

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

The first `blood check` on a machine fetches `bsqlite`, which `examples/items` needs, from GitHub.

## Toolchain

Linux x86-64 with AVX2, glibc 2.27+, Clang 16+ and io_uring. Blood is pinned to **v0.0.30**:

```sh
git clone --depth 1 --branch v0.0.30 https://github.com/anomalyco/blood /tmp/blood
sh /tmp/blood/tools/install/install.sh --version 0.0.30
export PATH="$HOME/.blood/bin:$PATH"
blood --version        # blood 0.0.30
```

The installer checks the archive's SHA-256. The clone is also needed later: it is the reference for `std` and
`pkg` signatures, and `bench/rival` builds `pkg/http` from it.

Licensed under the [MIT licence](LICENSE).
