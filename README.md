# Blud

An HTTP/1.1 server framework for [Blood](https://github.com/anomalyco/blood). One goal: fewer CPU nanoseconds per
request than Blood's own `pkg/http`.

**State: phase 5. Routes with path parameters, handlers that can do I/O, reply headers, an idle timeout, JSON in and
out, large replies, several workers and helper threads for handlers that wait run. Measured against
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
`max_body` (1 MiB) and `idle_secs` (60).

## Handlers that wait

A handler that waits for a disk, a database or another server passes the request to a helper thread with
`res.later()`. Its worker goes on with the other connections; the next request of the same connection waits for the
reply. Like a worker, a helper has a function of its own, which opens what the thread needs:

```blood
priv fn worker(move w: blud.Worker) -> Result<(), std.sys.IoError>
    needs { std.sys.Net, std.sys.Clock }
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

- Handing over costs about 6 us of CPU (measured), so shorter work belongs in the worker.
- The helper's handler gets the whole request, with the same route and parameters, and replies as usual. It does not
  see the worker's locals, and headers added before `later` are dropped.
- At most 1024 requests wait for a helper. One more is answered 503 and closed, as are all when no helper could start.
- A connection that waits for a helper is never idle, so a helper needs its own time limits.
- Handing over has a price, so quick work belongs in the worker.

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

## Using Blud from another project

There is no release tag yet, so name a commit of this repository in the application's `package.blood`:

```blood
deps: [
    Dep { name: "blud", source: .Git { url: "https://github.com/skiptest66/blud", rev: "FULL_SHA" }, caps: [.Clock, .Net, .Scheduler] }
    Dep { name: "bsqlite", source: .Blood, caps: [.Clock, .Fs, .Random, .Stdio] }    // only if you use it
]
```

Then `blood pkg lock` and `blood build`. Blud alone is fetched, not what the examples need. A private repository also
needs `gh auth setup-git`.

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

## Files

| File | Holds |
|---|---|
| [TEAM_RULES.md](TEAM_RULES.md) | How the owner, coder and reviewer agents work |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The design, its alternatives, and what is still unverified |
| [PLAN.md](PLAN.md) | The phases, the public API, and the benchmark plan |
| [PROGRESS.md](PROGRESS.md) | What is done, what is next, measured numbers |
| `src/` | The library |
| `examples/hello/` | A small application |
| `examples/items/` | A JSON API over SQLite, with a helper thread |
| `bench/` | `app/` measured server, `rival/` the same on `pkg/http`, `table/` their 40 routes and JSON object, `accept.py` checks, `load.c` client, `run.sh` driver, `probe.c` C reference server |

## Build and run

From the repository root, with the toolchain below on `PATH`:

```sh
mkdir -p /tmp/blud
blood check

# hello: on 127.0.0.1:8080, routes /, /users/{id} and /host
blood build hello.main --release -o /tmp/blud/hello
/tmp/blud/hello

# the benchmark app: app PORT WORKERS [IDLE_SECS [HELPERS]]
blood build bench_app.main --release -o /tmp/blud/app
/tmp/blud/app 8080 1

# from another shell, against a running bench app
python3 -I bench/accept.py 8080           # app PORT 1
python3 -I bench/accept.py 8080 workers   # app PORT 2
python3 -I bench/accept.py 8080 idle      # app PORT 1 2
python3 -I bench/accept.py 8080 helpers   # app PORT 1 1 4
python3 -I bench/accept.py 8080 rival 8081  # app PORT 1 and rival 8081

# the server it is compared with: rival PORT [SHARDS], 1 shard by default
bench/rival/stage.sh /tmp/blood /tmp/blud/rival
/tmp/blud/rival 8081

# 2 rounds of CPU per request for both; LOAD_PATH picks the path, LOAD_BODY is POSTed to it if set
LOAD_PATH=/users/42/posts/7 bench/run.sh 2 0.7 "3 64 1" "blud=/tmp/blud/app %P 1" "rival=/tmp/blud/rival %P"
```

`workers` is best set to the number of cores the server may use. The `cores` column of `bench/run.sh` is the median of
busy server cores: below the number of server CPUs, the client was the bottleneck. `LOAD_ALSO="16 /path"` runs a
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
