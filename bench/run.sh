#!/bin/bash
# Interleaved benchmark. Every round runs every contender once per load, each in a fresh process.
#   bench/run.sh ROUNDS SECONDS "CLIENT_THREADS CONNS PIPELINE [RATE [close]][;...]" NAME[@PATH]=COMMAND...
# A load with a RATE is asked that many requests a second (LOAD_RATE of load.c), without one as fast as it answers.
# With `close` each of them has a connection of its own (LOAD_CLOSE), and CONNS bounds those open at once.
# In COMMAND, %P becomes the port. %S becomes the path of a Unix socket instead, and the clients of that
# contender connect to it, so TCP and the socket can run interleaved.
# A contender with @PATH is asked for that path instead of LOAD_PATH; the
# path may not hold a `=`. SERVER_CPUS (default 0) and CLIENT_CPUS (default 1-3) set the pinning,
# LOAD_PATH (default /) the path that is requested, LOAD_BODY (unset by default) a JSON body to POST there.
# LOAD_HEADERS (unset by default) names a file whose lines replace the three default request headers:
# bench/headers.txt holds what a browser sends.
# LOAD_ALSO="CONNS PATH [RATE [close]]" runs a second client beside the first: one thread, no pipelining, pinned to
# ALSO_CPUS (default CLIENT_CPUS: a client with a rate spins and wants a CPU of its own). It starts first, and the
# first client keeps its load up for 0.5 s past its own window (LOAD_TAIL), so that the second one's lies inside.
# With `close` each request has a connection of its own. Its row is NAME+, without CPU per request: the server's
# CPU belongs to both.
#   bench/run.sh 14 0.7 "3 64 1;3 64 16" "floor=/tmp/blud/probe poll %P" "blud=/tmp/blud/bench %P 1"
# Prints machine, then median [min-max] of CPU ns per request and requests/s, median p99, median busy server
# cores (below the number of server CPUs, the client was the bottleneck), median `client` and the reply size, then
# median p50, the range of p99, median p99.9 and median steal (percent of one CPU). `client` is the busy cores of the
# load generator: near 1 a thread, it and not the server sets requests/s. With a rate it spins and is always there.
# Below, for each contender and load with a rate: in how many rounds the replies differed from the requests due by
# over 2%, more being a backlog answered late, or the p99 of the client's lag was over 200 us. Such a round says
# nothing about latency.
set -u
ROUNDS=$1 SECS=$2; IFS=';' read -ra LOADS <<< "$3"; shift 3
SERVER_CPUS=${SERVER_CPUS:-0} CLIENT_CPUS=${CLIENT_CPUS:-1-3} PORT=${PORT:-$((20000 + RANDOM % 8000))}
LOAD_PATH=${LOAD_PATH:-/}
read -r ALSO_CONNS ALSO_PATH ALSO_RATE ALSO_CLOSE <<< "${LOAD_ALSO:-}"
ALSO_CPUS=${ALSO_CPUS:-$CLIENT_CPUS}
case $ALSO_CLOSE in '' | close) ;; *) echo "LOAD_ALSO: \"$ALSO_CLOSE\" is not close" >&2; exit 2 ;; esac
for load in "${LOADS[@]}"; do
    read -r _ _ _ rate close <<< "$load"
    case $rate:$close in
        close:*) echo "load \"$load\": close needs a rate" >&2; exit 2 ;;
        *: | *:close) ;;
        *) echo "load \"$load\": \"$close\" is not close" >&2; exit 2 ;;
    esac
done
PATHS=
for c in "$@"; do label=${c%%=*}; if [[ $label == *@* ]]; then PATHS="$PATHS ${label%%@*}=${label#*@}"; fi; done
HERE=$(cd "$(dirname "$0")" && pwd); BIN=$(mktemp -d); OUT=$BIN/out
trap 'rm -rf "$BIN"' EXIT
cc -O2 -pthread -o "$BIN/load" "$HERE/load.c" -lm || exit 1
echo "$(lscpu | sed -n 's/^ *Model name: *//p' | head -1), $(nproc) cpus, Linux $(uname -r), server cpus $SERVER_CPUS, client cpus $CLIENT_CPUS, $ROUNDS rounds of ${SECS}s, path $LOAD_PATH${PATHS:+, paths$PATHS}${LOAD_HEADERS:+, headers $LOAD_HEADERS}${LOAD_ALSO:+, also $LOAD_ALSO on cpus $ALSO_CPUS}"
for _ in $(seq "$ROUNDS"); do for load in "${LOADS[@]}"; do for c in "$@"; do
    PORT=$((PORT + 1)); label=${c%%=*}; cmd=${c#*=}; name=${label%%@*}
    path=$LOAD_PATH; if [[ $label == *@* ]]; then path=${label#*@}; fi
    at=$PORT; if [[ $cmd == *%S* ]]; then at=$BIN/$PORT.sock; cmd=${cmd//%S/$at}; fi
    taskset -c "$SERVER_CPUS" ${cmd//%P/$PORT} > /dev/null 2>&1 & pid=$!
    sleep 0.2
    if [ -n "$ALSO_CONNS" ]; then
        env -u LOAD_BODY -u LOAD_RATE -u LOAD_CLOSE -u LOAD_TAIL ${ALSO_RATE:+LOAD_RATE=$ALSO_RATE} ${ALSO_CLOSE:+LOAD_CLOSE=1} \
            taskset -c "$ALSO_CPUS" "$BIN/load" "$at" "$pid" 1 "$ALSO_CONNS" 1 "$SECS" "$ALSO_PATH" > "$BIN/also" 2>&1 & also=$!
        sleep 0.05
    fi
    read -r threads conns depth rate close <<< "$load"
    row=$(env -u LOAD_RATE -u LOAD_CLOSE -u LOAD_TAIL ${rate:+LOAD_RATE=$rate} ${close:+LOAD_CLOSE=1} ${ALSO_CONNS:+LOAD_TAIL=0.5} \
        taskset -c "$CLIENT_CPUS" "$BIN/load" "$at" "$pid" "$threads" "$conns" "$depth" "$SECS" "$path" 2>&1)
    echo "$load|$name|$rate|$row" >> "$OUT"
    if [ -n "$ALSO_CONNS" ]; then wait "$also"; echo "$load|$name+|$ALSO_RATE|$(cat "$BIN/also")" >> "$OUT"; fi
    kill "$pid" 2> /dev/null; wait "$pid" 2> /dev/null
done; done; done
python3 -I - "$OUT" << 'P'
import statistics as st, sys
runs, bad, rated = {}, {}, {}
for line in open(sys.argv[1]):
    load, name, rate, row = line.rstrip("\n").split("|", 3)
    f = dict(x.split("=") for x in row.split() if "=" in x)
    if "rps" in f:
        r = {k: float(v) for k, v in f.items()}
        runs.setdefault((load, name), []).append(r)
        if rate: rated.setdefault((load, name), []).append(r)
    else: bad.setdefault((load, name), []).append(row)
def span(v, k): x = [r[k] for r in v]; return f"{st.median(x):.0f} [{min(x):.0f}-{max(x):.0f}]"
def mid(v, k): return st.median(r[k] for r in v)
def first(kv): return kv[0][0]
wide = max([10] + [len(load) for load, _ in runs])
print(f"{'load':<{wide}} {'name':<12} {'n':>2}  {'cpu ns/request':<24} {'requests/s':<32} {'p99 us':<7} {'cores':<5} {'client':<6} {'reply bytes':<11} {'p50 us':<7} {'p99 min-max':<15} {'p99.9 us':<8} steal %")
for (load, name), v in sorted(runs.items(), key=first):
    size = "/".join(sorted({f"{r['reply_bytes']:.0f}" for r in v}))
    p99 = [r["p99_us"] for r in v]
    print(f"{load:<{wide}} {name:<12} {len(v):>2}  {'-' if name.endswith('+') else span(v, 'cpu_ns_per_req'):<24} {span(v, 'rps'):<32} {mid(v, 'p99_us'):<7.0f} {mid(v, 'server_cores'):<5.2f} {mid(v, 'client_cores'):<6.2f} {size:<11} {mid(v, 'p50_us'):<7.0f} {f'{min(p99):.0f}-{max(p99):.0f}':<15} {mid(v, 'p999_us'):<8.0f} {mid(v, 'steal_pct'):.1f}")
for (load, name), v in sorted(rated.items(), key=first):
    missed, late = sum(abs(r["rps"] - r["due_rps"]) > 0.02 * r["due_rps"] for r in v), sum(r["lag99_us"] > 200 for r in v)
    print(f"{load:<{wide}} {name:<12} rate missed by over 2% in {missed} of {len(v)} rounds, lag p99 over 200 us in {late}")
for key, rows in bad.items(): print("FAILED", *key, len(rows), "runs, first:", rows[0][:200])
P
