# Blud progress

Toolchain pin: Blood **v0.0.30** (source read at tag `v0.0.30`, commit `c28f090`). The user approved
the install. It was installed from the official installer on a cloud machine (Ubuntu 24.04, Clang 18.1.3), where a new
`blood new` project checks, tests and runs. A new machine needs the steps in README.md.

Phases 1 to 3 and 5 are written: `blood check` passes, `blood lint` has no findings and the release binaries build.

## State

| Phase | State |
|---|---|
| 0 Toolchain and target number | done |
| 1 One worker that serves HTTP | coded and reviewed, findings fixed. Acceptance 1 to 4 pass. Item 5, the benchmark, ran before the fixes |
| 2 Routes, handlers that do I/O, lasting connections | done and reviewed, findings fixed. Measured before the fixes |
| 3 JSON and large replies | done, measured and reviewed, findings fixed. Measured before the fixes |
| 4 Several workers | tools committed (`f143d70`), measurement not recorded yet |
| 5 Handlers that wait | coded, functional acceptance passes. Not reviewed, not measured |
| 5b, 6, 7 | outlined in PLAN.md |

## Done

- Design, plan and team rules.
- `bench/load.c` (client), `bench/run.sh` (interleaved driver) and `bench/probe.c` (C reference for socket patterns).
  All three build with `cc -O2` and run on this machine.
- `bench/rival`, which answers `GET /` with the same bytes as Blud.
- Phase 1: `src/`, `examples/hello`, `bench/app`, `bench/accept.py`, `workspace.blood`.
- Phase 2: the entry point without the `App` trait, `src/routes.blood`, `Res.header` and `Res.send`, the idle
  timeout and `bench/table`.
- Phase 5: `Res.later`, `serve_with` and `Helper` (`src/helper.blood`, `src/answer.blood`), `examples/items`, and
  `accept.py PORT helpers`.

## Next

1. Measure phase 4 and the three tables of phase 5, and `/` and `/big` again after the phase 3 review fixes (the
   rival got faster on `/big`).
2. Review phase 5, then phase 5b.

## UNVERIFIED items of ARCHITECTURE.md section 12

Blood 0.0.30. Items 2 to 6 and 9 of phase 1 were tried in throwaway programs first, and the library now relies on them.

| # | Result |
|---|---|
| 2 | Held in phase 1. Since phase 2 no generic function is the thread entry |
| 3 | Holds. The listener (`std.os.Fd`) and `Options` move into the thread |
| 4 | Held in phase 1. The trait is gone |
| 5 | Holds. `Req` borrows `rx` while `res` is written and the worker's locals are mutated in one call |
| 6 | Holds, with a catch: `Vec<Conn>` takes `push` and `std.mem.replace`, but it is linear and must end in `drain_with`. `if x is .Some(f)` borrows, `match move x` consumes |
| 9 | Holds. `.` is a workspace member beside nested members |
| 10 | Holds (`strace`): `io_uring_enter` with `GETEVENTS` and no `EXT_ARG`, no `fcntl` after an empty `recv` |
| 11 | Holds: `/allocs` rose by 0 over 100,000 requests on 8 warm connections |
| 1, 7, 8 | Not checked (they need the assembly) |
| 12 | Holds for `GET /` with one worker, weakly at 256 connections. See "Measured numbers" |

## Phase 5 acceptance

Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, uncommitted tree on `f143d70`.
Build: `blood build bench_app.main --release -o /tmp/blud/app`.

```text
$ app 38441 1 1 4; accept.py 38441 helpers
ok  /slow/5, then / on the same connection; beside /slow/200 another gets / in 0.1 ms
ok  /, /slow/5, a parameter route, /slow/5 and / written at once come back in order
ok  100 KB replies before a handed request, and a handed request with a 100 KB body
ok  /slow/5 with Connection: close, HEAD, a byte at a time, and before a shutdown of the sender
ok  /slow/3000 answered after 3.0 s with an idle timeout of 1 s
ok  250 clients that leave while parked, half with a reset: the server still answers
ok  1300 connections ask for /slow/5 at once: 1051 get 200, 249 get 503
ok  /allocs rose by 0 over 20000 /pass
exit 0
```

The other modes, each without and with helpers (`app PORT 1` and `app PORT 1 60 4`, `2` and `2 60 4`, `1 2` and
`1 2 4`): every line `ok`, exit 0 for all eight. In short: `accept.py PORT` 22 lines, `workers` shows both workers,
`idle` answers 100 of 100 after each quiet spell and blocking handler and closes quiet connections after 2.5 s,
`rival` finds the same 1151 bytes of `/json`. The two `/allocs` growth checks over 100,000 requests mostly read 0;
in some runs one of them read 1, once also without helpers (a single allocation, cause not looked up).

`examples/items` (`blood build items.main --release -o /tmp/blud/items`), by `curl`:

```text
POST /items {"name":"first"}     201 {"id":1,"name":"first"}
GET /items/1                     200 {"id":1,"name":"first"}
GET /items/999999                404
POST /items {"nam":1}            400
GET /items/abc                   400
GET /items/18446744073709551615  404
200 POSTs at once                200 times 201
integrity_check of SQLite        ok, 201 rows
```

With a throwaway copy whose helper opens a file that is not a database: `items: cannot write /tmp/blud/items.db`,
`POST` 503 twice, `GET /items/1` 200.

Also tried: an idle server with 2 workers and 4 helpers used no CPU tick in 3 s after 80 handed requests; an
application outside the workspace, with Blud as a Git dependency on a local copy of this tree, builds; the helper
snippet of README.md builds and answers both routes.

## Phase 3 acceptance

Run by the coder after the phase 3 review fixes, on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on an
uncommitted tree. Build: `blood build bench_app.main --release -o /tmp/blud/app`, and
`bench/rival/stage.sh /tmp/blood /tmp/blud/rival`.

```text
$ app 32301 1; rival 32302
$ accept.py 32301
ok  one request
ok  two pipelined requests in one write
ok  one request, a byte at a time
ok  POST of 100 KB in 1 KB writes, then a GET
ok  bare LF: 400 and close
ok  two Content-Length: 400 and close
ok  Content-Length : 5: 400 and close
ok  Transfer-Encoding;: 400 and close
ok  Transfer-Encoding\xa0: 400 and close
ok  20 KB header: 431 and close
ok  still answers /
ok  all 40 routes give their id and parameters
ok  10 misses give 404 and keep the connection
ok  5 wrong methods give 405 with Allow and keep the connection
ok  a header value with CR LF stays one line, Content-Length cannot be set
ok  /allocs rose by 0 over 100000 requests
ok  /allocs rose by 0 over 100000 requests with parameters, 404 and 405
ok  /allocs rose by 0 over 2000 /big requests
ok  /allocs rose by 1500001 over 100000 /json requests, 1500000 over 100000 that only build the object
ok  HEAD /json has the length of GET and no body
ok  30 pipelined /, /json and /big come back whole and in order
ok  POST /json takes the object, refuses bad JSON and bad UTF-8, and keeps the connection
exit 0
$ accept.py 32301 rival 32302
ok  /json equals the rival's body, 1151 bytes
exit 0
$ taskset -c 0,1 app 32303 2; accept.py 32303 workers
ok  /worker shows workers 0 and 1 over 50 connections
exit 0
$ app 32304 1 2; accept.py 32304 idle PID
ok  a lone client's request after 5 s of silence is answered
ok  100 connections quiet for 5 s whose requests have arrived when the server wakes: 100 of 100 answered
ok  100 connections that send while a handler blocks for 5 s: 100 of 100 answered
ok  idle connection closed after 2.9 s, half-sent request after 2.9 s
exit 0
```

The 1,500,000 allocations over 100,000 `/json` requests are the object's own, 15 per request: `json_of` adds none.
Also tried once on a throwaway copy of the app: `write` with 404, 204 and `HEAD`, and closures that clear the buffer,
or clear it and append more than was there (one 500, then close), and 800 KB JSON replies between 3-byte ones.
`blood lint` has no findings.

## Phase 3 review

- The idle sweep still closed connections whose request had arrived but whose poll completion had not. It now reads
  an expired connection before it closes it, and closes it only if that finds no request (`sweep` in `worker.blood`).
  An empty read does not count as traffic.
- That alone left a race: the first request after a silence woke the worker, which swept the others before their
  requests arrived (100, 1, 1, 38 and 26 of 100 answered in five runs). A tick after a gap of more than a second now
  puts the sweep off to the next tick (`late` in `worker.blood`).
- `json_of` drops `room` to what the last value needed, once that is under a quarter of it, not to half.
- `write` also answers 500 when the buffer comes back without its first reply or without the end of the head.
- `bench/rival` sends `/big` as bytes, which skips a UTF-8 check. Its reply bytes are the same.
- `bench/load.c` reports p99 above 4 ms, in steps of 256 us up to 1 s. Earlier tables cap it at 4095.

## Phase 3 candidates

One binary per step in `/tmp/blud`, each with its patch (`c1.patch` to `c4.patch`). `c0` is phase 2's library with
the new bench (`/json` through `std.json.encode`, `/big` through `res.text`). The numbers are under "Measured
numbers". They were taken with these commands:

```sh
B=/tmp/blud
run() { bench/run.sh 14 0.7 "$1" "blud=$B/$2 %P 1" "blud-again=$B/$2 %P 1" "prev=$B/$3 %P 1" "rival=$B/rival %P"; }
LOAD_PATH=/json run "3 64 1;3 64 16" c1 c0
LOAD_PATH=/big run "3 16 1;3 64 1" c2 c1
LOAD_PATH=/big run "3 16 1;3 64 1" c3 c2
curl -s http://127.0.0.1:PORT/json > $B/body.json   # from any running bench app
LOAD_PATH=/json LOAD_BODY="$(cat $B/body.json)" run "3 64 16" c4 c4base
```

## Phase 2 acceptance

Run by the coder on Intel Xeon 2.30 GHz, 4 virtual CPUs, Linux 6.18.44, on an uncommitted tree.
Build: `blood build bench_app.main --release -o /tmp/blud/app`.

Item 1, `/tmp/blud/app 18321 1`, then `python3 -I bench/accept.py 18321`:

```text
ok  one request
ok  two pipelined requests in one write
ok  one request, a byte at a time
ok  POST of 100 KB in 1 KB writes, then a GET
ok  bare LF: 400 and close
ok  two Content-Length: 400 and close
ok  Content-Length : 5: 400 and close
ok  Transfer-Encoding;: 400 and close
ok  Transfer-Encoding\xa0: 400 and close
ok  20 KB header: 431 and close
ok  still answers /
ok  all 40 routes give their id and parameters
ok  10 misses give 404 and keep the connection
ok  5 wrong methods give 405 with Allow and keep the connection
ok  a header value with CR LF stays one line, Content-Length cannot be set
ok  /allocs rose by 0 over 100000 requests
ok  /allocs rose by 0 over 100000 requests with parameters, 404 and 405
```

Item 2, `blood build hello.main --release -o /tmp/blud/hello`, `/tmp/blud/hello`:

```text
$ curl -sS -i http://127.0.0.1:8080/host
HTTP/1.1 200 OK
Date: Fri, 01 Jan 2027 08:00:59 GMT
Content-Type: text/plain
Content-Length: 3

vm
$ hostname
vm
```

A copy of the tree with `routes.get("/a/*x/b", HOST)` added to `hello`:

```text
hello: /a/*x/b: Invalid argument
exit 1
```

Item 3, `taskset -c 0,1 /tmp/blud/app 18322 2`, then `python3 -I bench/accept.py 18322 workers`:

```text
ok  /worker shows workers 0 and 1 over 50 connections
```

Item 4, `/tmp/blud/app 18323 1 2`, then `python3 -I bench/accept.py 18323 idle`:

```text
ok  idle connection closed after 2.9 s, half-sent request after 2.9 s
```

Item 5 is not run. Only checked that the driver completes: 2 rounds of 0.7 s of `blud` and `rival`, at the four
loads, for `/` (reply 103 bytes for both) and `/users/42/posts/7` (102 for both). Two rounds are no result.
`curl` shows the same bytes but `Date` for both paths.

Also tried once with throwaway programs outside the repository:

- 20 clients that send 1 MiB echo requests and never read, `idle_secs` 2: all 20 were closed within 3 s, each
  through `shutdown` (`strace`), the server kept answering and then used no CPU.
- `blood test` in a copy: the refused patterns, and matching with backtracking, long segments, the rest at the
  root and 500 more routes.

## Phase 1 acceptance

Items 1 to 4 passed (`curl`, `bench/accept.py`, `/allocs` rose by 0 over 100,000 requests, and under load 1.0
`recvfrom` and 0.02 `io_uring_enter` per request by `strace`). The full output is in git at `4980563:PROGRESS.md`.
Also tried then, without a crash: pipelining up to the 256 KiB reply limit, resets during a send, 3,000 mutated
requests, 2,000 connections at once, a 1 MiB body, running out of descriptors (`ulimit -n`, accepting resumes),
and the `shutdown` fallback of `start_close`. Not run: the "io_uring is unavailable" exit and a failing
`Thread.spawn`.

## Measured numbers

### Phase 3 candidates, commit 657565c

Each table compares one change (`blud`, and again as `blud-again`) with the tree before it (`prev`). Table 5 is the
final tree against phase 2. Release defaults. The binaries of tables 1 to 4 lack the phase 2 review fixes.

```text
## 1 json_of
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /json
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 1     blud         14  5122 [4222-7529]         196654 [134630-233418]           569     1267
3 64 1     blud-again   14  4978 [4483-9073]         199401 [110194-223020]           621     1267
3 64 1     prev         14  5330 [4815-8037]         187600 [124405-207647]           612     1261
3 64 1     rival        14  7427 [6899-9768]         134268 [103818-143347]           905     1261
3 64 16    blud         14  1392 [1249-1593]         717755 [618604-800649]           2151    1267
3 64 16    blud-again   14  1414 [1215-1973]         707362 [506694-822716]           2048    1267
3 64 16    prev         14  1808 [1657-2749]         549456 [368825-603484]           2735    1261
3 64 16    rival        14  2019 [1931-2814]         493533 [355316-513368]           2899    1261
## 2 pool
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /big
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  25038 [23592-28605]      39591 [34951-42054]              604     102506
3 16 1     blud-again   14  25134 [22563-28350]      39212 [35265-43674]              620     102506
3 16 1     prev         14  26576 [23514-41187]      37351 [23925-41911]              647     102506
3 16 1     rival        14  28312 [26721-32222]      34776 [30586-36430]              680     102506
3 64 1     blud         14  25485 [21808-34065]      38334 [28510-45842]              2234    102506
3 64 1     blud-again   14  26738 [20950-31461]      36322 [28602-46356]              2347    102506
3 64 1     prev         14  26626 [23965-29030]      36445 [32467-41121]              2402    102506
3 64 1     rival        14  28001 [26458-36438]      34485 [26651-36252]              2834    102506
## 3 write
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /big
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  23574 [21181-27473]      41500 [35346-46528]              548     102510
3 16 1     blud-again   14  22941 [20955-29088]      43186 [33384-47021]              578     102510
3 16 1     prev         14  24829 [23323-31186]      39688 [31596-42251]              606     102506
3 16 1     rival        14  30184 [27568-44663]      32654 [21744-35551]              696     102506
3 64 1     blud         14  23127 [20139-26810]      41988 [34625-48927]              1951    102510
3 64 1     blud-again   14  23726 [20570-31967]      40330 [29936-47904]              1950    102510
3 64 1     prev         14  26214 [23147-40210]      36314 [23443-41951]              2098    102506
3 64 1     rival        14  28792 [27130-32797]      33882 [29175-35585]              2837    102506
## 4 Req.json
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /json
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 16    blud         14  1554 [1406-2724]         638908 [361811-711157]           2488    103
3 64 16    blud-again   14  1587 [1417-2703]         633910 [369868-695443]           2414    103
3 64 16    prev         14  1605 [1427-2453]         622482 [407598-700374]           2395    103
3 64 16    rival        14  4057 [3457-5657]         242173 [174198-289174]           4095    103
## 5 GET / regression
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 1     blud         14  3802 [3483-5658]         264846 [176723-287043]           408     103
3 64 1     blud-again   14  3940 [3459-6278]         253800 [161542-293222]           372     103
3 64 1     prev         14  3850 [3405-7738]         261880 [129209-293616]           390     103
3 64 16    blud         14  297 [258-704]            3387448 [1399905-3826724]        494     103
3 64 16    blud-again   14  283 [251-608]            3513540 [1620218-3976987]        462     103
3 64 16    prev         14  292 [259-401]            3371430 [2491821-3865437]        499     103
```

| # | Change | Result | Decision |
|---|---|---|---|
| 1 | `json_of` | 1392 and 1414 against 1808 ns at depth 16. Inside the overlap at depth 1 | kept |
| 2 | 1 MiB reply buffers kept | about 6% less at 16 connections, inside the noise at 64. `/big` no longer allocates per request | kept, mainly for rule 6 |
| 3 | `write` | lower at both loads, 5 to 8% at 16 connections and 9 to 12% at 64 | kept |
| 4 | `Req.json` on the body slice | inside the noise against decoding a copy | kept as the simpler code, no speed claim |
| 5 | `GET /` against phase 2 | inside the noise | no regression |

Against `pkg/http`, median CPU per request: JSON replies about 30% less at depth 16, 100 KB replies about 20% less with
`write`, and `POST /json` with 1.1 KB about 60% less at depth 16. Every `/json` and `write` reply of Blud is up to 6
bytes longer, because its length is padded.

### Phase 2 against phase 1 and `pkg/http`, commit d4be1f4

Release defaults for all Blood servers. `prev` is the phase 1 binary after its review fixes (4980563). `blud-again` is
`blud` under a second name. Both Blood servers hold the same 40-route table. Command: PLAN.md, "Benchmark plan".

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     floor        14  5842 [5441-7515]         170194 [133032-184014]           167     103
3 16 1     blud         14  5845 [5397-6091]         172279 [163604-185248]           156     103
3 16 1     blud-again   14  5791 [5356-6597]         172636 [151554-189313]           158     103
3 16 1     prev         14  5870 [5309-6651]         171612 [150318-185635]           166     103
3 16 1     rival        14  7230 [6601-9591]         138323 [104249-151475]           180     103
3 256 1    floor        14  4294 [2820-10315]        229566 [94159-349417]            1962    103
3 256 1    blud         14  4680 [2889-6945]         210545 [141903-341082]           1854    103
3 256 1    blud-again   14  3850 [3012-9435]         260469 [104460-327199]           1896    103
3 256 1    prev         14  4076 [3013-13175]        247088 [74804-331880]            1679    103
3 256 1    rival        14  5964 [5625-7656]         167646 [130553-178595]           2167    103
3 64 1     floor        14  3483 [3096-5249]         287048 [187769-322895]           324     103
3 64 1     blud         14  3498 [3234-4781]         281680 [209120-309162]           354     103
3 64 1     blud-again   14  3576 [3119-4285]         277592 [233343-319193]           329     103
3 64 1     prev         14  3533 [3106-5550]         285180 [180146-317255]           344     103
3 64 1     rival        14  6675 [6466-8934]         149786 [111907-154627]           738     103
3 64 16    floor        14  276 [248-615]            3631673 [1625764-4037642]        436     103
3 64 16    blud         14  271 [255-475]            3673560 [2106134-3955354]        444     103
3 64 16    blud-again   14  296 [251-466]            3375054 [2113347-3924997]        477     103
3 64 16    prev         14  266 [253-379]            3753654 [2637498-3945041]        446     103
3 64 16    rival        14  548 [504-751]            1835542 [1311930-1954105]        894     103
--- LOAD_PATH=/users/42/posts/7
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /users/42/posts/7
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  5724 [5204-6571]         173866 [152156-192100]           148     102
3 16 1     blud-again   14  5750 [5370-6316]         173544 [158303-188850]           148     102
3 16 1     rival        14  7444 [6721-10015]        133698 [99829-148757]            187     102
3 256 1    blud         14  5124 [3014-9274]         195115 [106273-331669]           1915    102
3 256 1    blud-again   14  5312 [2944-7860]         188373 [127202-339613]           1901    102
3 256 1    rival        14  6198 [5496-7968]         162078 [123680-179320]           2109    102
3 64 1     blud         14  3718 [3123-6005]         269031 [166472-320117]           346     102
3 64 1     blud-again   14  3556 [3256-5502]         281170 [179124-307027]           312     102
3 64 1     rival        14  6872 [6592-8162]         145540 [122488-151655]           728     102
3 64 16    blud         14  302 [277-388]            3312645 [2580078-3604339]        454     102
3 64 16    blud-again   14  306 [276-467]            3264449 [2110284-3622153]        450     102
3 64 16    rival        14  663 [616-746]            1500006 [1340817-1600524]        1001    102
```

- The exit test holds: lower median CPU per request than the rival at every load and on both paths, and `GET /` is
  within the noise of phase 1.
- At 256 connections the ranges overlap and two runs of the same binary differ by 20% on `/`. No ratio is quoted there.

### Phase 1 against `pkg/http`, commit dda2bfb

Blood 0.0.30, `blood build` release defaults for both servers, no extra flags. `blud-again` is the same binary under a
second name: the distance between the two rows is noise. Every reply is 103 bytes.

```text
$ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "floor=/tmp/blud/probe poll %P" \
    "blud=/tmp/blud/app_p1 %P 1" "blud-again=/tmp/blud/app_p1 %P 1" "rival=/tmp/blud/rival %P"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s
load       name          n  cpu ns/request           requests/s                       p99 us
3 16 1     floor        14  5812 [5114-6798]         172010 [149173-195500]           151
3 16 1     blud         14  5622 [5395-7239]         178294 [138125-182897]           154
3 16 1     blud-again   14  5720 [5344-5997]         174020 [166722-187090]           152
3 16 1     rival        14  6886 [6445-8289]         144212 [120619-155132]           172
3 256 1    floor        14  4282 [2908-6492]         233728 [151988-343775]           1798
3 256 1    blud         14  5206 [3080-6468]         192710 [152468-329261]           1898
3 256 1    blud-again   14  5136 [2869-11056]        190470 [89142-343508]            1868
3 256 1    rival        14  5822 [5614-6536]         170793 [150781-176465]           2076
3 64 1     floor        14  3446 [3062-8666]         290128 [115379-326531]           328
3 64 1     blud         14  3610 [3154-6219]         273195 [160776-312459]           418
3 64 1     blud-again   14  3418 [3226-4081]         291546 [241509-309889]           297
3 64 1     rival        14  6574 [6215-6988]         151374 [141024-158565]           690
3 64 16    floor        14  255 [231-332]            3914066 [3056490-4332556]        399
3 64 16    blud         14  270 [235-352]            3698398 [2843532-4196099]        451
3 64 16    blud-again   14  273 [243-374]            3635604 [2638390-4108054]        396
3 64 16    rival        14  536 [470-574]            1846812 [1757646-2095124]        882
```

- Median CPU per request, Blud against the rival: about half at 64 connections, with and without pipelining, and 17%
  less at 16 connections.
- At 256 connections the median is 11% lower, but the ranges overlap widely. Treat that one as weak.
- Blud is within about 6% of the C floor except at 256 connections. There is little user-space time left to win with
  this reply, so the socket pattern is now most of the cost.

### C probe, earlier machine

A reference for what the kernel costs. Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44,
loopback, server on CPU 0, client on CPUs 1-3, `cc -O2`, before the first commit, 12 interleaved rounds of 0.7 s:
pattern `reread` takes 5880 ns CPU per request [5283-14564] at 64 connections and 442 ns [397-654] with 16 pipelined.
Full table and command: ARCHITECTURE.md section 1.

Spread between rounds is up to 2-3x on this shared machine. Treat any single run as noise.

## Deviations from the plan

- `Kind.Text` is `text/plain` without a charset, because that is what `pkg/http` 0.0.30 sends (`res.blood`;
  PLAN.md is corrected).
- `Connection: close` is written before `Content-Length`, not after, to keep the header order of `pkg/http`
  (`res.blood`).
- A head over 16 KiB gets 431 also when it is complete, not only while it is still arriving: a 20 KB head that
  comes in two reads would otherwise be accepted (`answer_all` in `worker.blood`).
- The helpers that cross files are `priv` functions (`res_new`, `res_tick`, `res_begin`, `res_finish`,
  `res_reject`), not `Res` methods: a `priv` method is visible only in its own file and a bare one is public.
- `Transfer-Encoding` is refused at the end of the head, so that a `Content-Length` after it still gives 400
  (`head.blood`).
- A `POLL` completion with an error closes the connection. A poll that ended while a `SEND` was in flight is armed
  again when the send completes (`worker.blood`).
- If a thread cannot be spawned, `serve` starts no more, waits for the started ones and then fails, so the error
  shows only when they end (`app.blood`).
- `bench/accept.py` also checks item 3.
- A worker that stopped accepting or put a sweep off queues a half second `TIMEOUT` before each wait, although ARCHITECTURE.md has no
  ring timer: without connections nothing else would wake it (`run` in `worker.blood`).
- A framing header name followed by anything but `:`, a letter, a digit, `-`, `_` or the line end gets 400
  (`note_header` in `head.blood`).
- `status` and `send` answer 500 for a 1xx code (`res.blood`).
- A segment with a brace that is not one whole `{name}` is refused, so `{name}.json` of `pkg/http` is not
  accepted. So is a `*` without a name. A `*name` counts among the 8 parameters (`routes.blood`).
- `header` does nothing after the finishing call, so a late header cannot reach the next reply (`res.blood`).
- `bench/app` takes an optional `IDLE_SECS`, and `POST /?echo` puts the body into `X-Echo` so that `accept.py` can
  send CR LF into a header value. `accept.py` takes `workers` or `idle` for items 3 and 4.
- `bench/run.sh` also prints the reply size, which PLAN.md asks to compare.
- Phase 3: `json_of` does not keep `room` for good. After a value under a quarter of it, it is what that value
  needed, at least 256 bytes, because the room is zeroed for every reply and one large value would cost every later
  one (`body.blood`).
- `json_of`, `write` and the two helpers of their heads are in `src/body.blood`, to keep `res.blood` under 400
  lines.
- `bench/accept.py idle` takes the server's process id and stops it while the 100 quiet connections send, so that
  their requests have arrived when it wakes.
- `KEEP_MAX` of 1 MiB is for reply buffers only. A connection's request buffer is still dropped above 64 KiB
  (`TAIL_KEEP`), because every connection may hold one. The pool moved to `src/pool.blood`.
- `answer_all` closes on `res.close`, which is `!head.keep_alive` unless `write` found the buffer shortened.
- `Req.json` is `std.json.decode_bytes` on the body slice, which does what PLAN.md describes.
- `bench/accept.py` takes `rival PORT2` for the byte comparison. `POST /?build` of `bench/app` only builds the
  object, so that `accept.py` can subtract its allocations. `pkg/http` needs its own id for `POST /json`.
- `/json` and `/big` replace `/tags` and `/search` in the route table and have ids 4 and 5.
- Phase 4: `rival PORT SHARDS` refuses more shards than the task pool has carriers. `NAME+` rows print `-` for CPU per
  request and the second client gets no `LOAD_BODY`. `load.c` keeps 8192 buckets instead of 65536, since its 256 us
  range above 4 ms is enough for p99.
- Phase 5: `answer_all` moved to `src/answer.blood`, because `worker.blood` would have passed 400 lines.
- `pump` also leaves its read loop on `last`, as a handed request writes nothing.
- A refused job (503) sets the connection's time, so that the idle sweep does not cut the 503 off.
- `bench/app` caps `/slow/{ms}` at a minute. Without helpers `/pass` answers 500, because `later` does nothing.
- `accept.py helpers` checks three cases more than PLAN.md lists: bytes sent while parked, 100 KB replies before a
  handed request, and a handed request with a 100 KB body.
- `examples/items` listens on 8080. An id that is no number gets 400, and one over `i64` is clamped before it is
  converted.
- `bsqlite` opens a file in a missing directory for writing without an error and fails at the first insert (500, not
  503), so the 503 case was tried with a file that is not a database.

## Phase 2 review

- The idle sweep ran before the completions of its turn and reset connections whose request had arrived, also a
  lone client's next request after a quiet spell. It now runs after them, and a request that starts or is answered
  sets the connection's time (`worker.blood`). `accept.py idle` covers the lone client. This was not enough: a
  completion can arrive after its turn, see "Phase 3 review".
- `idle_secs` of 0 or less means no timeout. Before, 0 reset live clients and `i64.MIN` trapped.
- The automatic 500 no longer carries the headers the handler added.
- Routes refuse `HEAD`, and patterns with a byte up to 32, `?` or `#`.

## Known limits

- With more than one worker the listeners use `SO_REUSEPORT`, so a second server on the same port starts and
  shares the connections instead of failing.
- A worker that cannot open its ring says nothing while the others live: `serve` reports it when all have ended.
- A refused request is closed at once. With request bytes still unread the kernel sends a reset, and the client can
  lose the error reply, also on loopback: a Python client that was sending 2 MB got `ConnectionResetError` in five of
  five tries, for the 431 and for the 413.
- Each `recv` scans an unfinished request again from its first byte, as far as its head goes (at most 16 KiB).
  Measured by the reviewer: 6.2 us per 1-byte packet with a small head, 30.9 us with a 16 KB head of 4-byte lines.
- `Expect: 100-continue` is not answered: a client that waits for it sends the body after its own timeout.
- The idle timeout also closes a connection whose request takes longer than `idle_secs` to arrive, and one whose
  client takes that long to read one `SEND`.
- Idle time is wall-clock time: a forward step of the clock closes quiet connections, a backward step delays the
  timeout.
- A quiet server closes expired connections about a second after its next event, not on time.
- `json_of` and `write` pad `Content-Length` with up to 9 spaces. `write` trusts its closure to only append: it
  notices a buffer that came back shorter, without its first reply or without the end of the head, and no other
  overwrite of earlier bytes.
- `header` does not filter `Content-Type`, `Date` or `Connection`: setting one writes a second line, and
  `Connection: close` set this way does not close. Use `send` for the content type and not these two.

- The helper's handler runs after the worker's: what the first one did before `later`, apart from headers, stays done.
- A helper that hangs holds its connection for good, and a client that leaves does not cancel the helper's work.
- Not run: a helper or worker thread that cannot be spawned, and the end of `serve_with` with jobs still queued
  (workers end only when their ring fails).

## Open questions

- Does `pg` work inside a worker or a helper?
- The items marked UNVERIFIED in ARCHITECTURE.md section 12.
