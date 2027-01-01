# Blud

An HTTP/1.1 server framework for [Blood](https://github.com/anomalyco/blood). One goal: fewer CPU nanoseconds per
request than Blood's own `pkg/http`.

**State: phase 1. One worker serves HTTP/1.1. There is no router and no idle timeout, and no speed comparison
with `pkg/http` has been measured.** See [PROGRESS.md](PROGRESS.md).

| File | Holds |
|---|---|
| [TEAM_RULES.md](TEAM_RULES.md) | How the owner, coder and reviewer agents work |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The design, its alternatives, and what is still unverified |
| [PLAN.md](PLAN.md) | The phases, the public API, and the benchmark plan |
| [PROGRESS.md](PROGRESS.md) | What is done, what is next, measured numbers |
| `src/` | The library |
| `examples/hello/` | The smallest application |
| `bench/` | `app/` measured server, `rival/` the same on `pkg/http`, `accept.py` checks, `load.c` client, `run.sh` driver, `probe.c` C reference server |

## Build and run

From the repository root, with the toolchain below on `PATH`:

```sh
mkdir -p /tmp/blud
blood check

# hello: GET / on 127.0.0.1:8080 answers "hello"
blood build hello.main --release -o /tmp/blud/hello
/tmp/blud/hello

# the benchmark app: app PORT WORKERS
blood build bench_app.main --release -o /tmp/blud/app
/tmp/blud/app 8080 1

# against a running bench app with one worker, from another shell
python3 -I bench/accept.py 8080

# the server it is compared with: rival PORT
bench/rival/stage.sh /tmp/blood /tmp/blud/rival
/tmp/blud/rival 8081
```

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
