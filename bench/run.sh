#!/bin/bash
# Interleaved benchmark. Every round runs every contender once per load, each in a fresh process.
#   bench/run.sh ROUNDS SECONDS "CLIENT_THREADS CONNS PIPELINE[;...]" NAME[@PATH]=COMMAND...
# In COMMAND, %P becomes the port. A contender with @PATH is asked for that path instead of LOAD_PATH; the
# path may not hold a `=`. SERVER_CPUS (default 0) and CLIENT_CPUS (default 1-3) set the pinning,
# LOAD_PATH (default /) the path that is requested, LOAD_BODY (unset by default) a JSON body to POST there.
# LOAD_HEADERS (unset by default) names a file whose lines replace the three default request headers:
# bench/headers.txt holds what a browser sends.
# LOAD_ALSO="CONNS PATH" runs a second client beside the first: one thread, no pipelining, 0.2 s longer.
# Its row is NAME+, without CPU per request: the server's CPU belongs to both.
#   bench/run.sh 14 0.7 "3 64 1;3 64 16" "floor=/tmp/blud/probe poll %P" "blud=/tmp/blud/bench %P 1"
# Prints machine, then median [min-max] of CPU ns per request and requests/s, median p99, median busy server
# cores (below the number of server CPUs, the client was the bottleneck) and the reply size.
set -u
ROUNDS=$1 SECS=$2; IFS=';' read -ra LOADS <<< "$3"; shift 3
SERVER_CPUS=${SERVER_CPUS:-0} CLIENT_CPUS=${CLIENT_CPUS:-1-3} PORT=${PORT:-$((20000 + RANDOM % 8000))}
LOAD_PATH=${LOAD_PATH:-/}
read -r ALSO_CONNS ALSO_PATH <<< "${LOAD_ALSO:-}"
PATHS=
for c in "$@"; do label=${c%%=*}; if [[ $label == *@* ]]; then PATHS="$PATHS ${label%%@*}=${label#*@}"; fi; done
HERE=$(cd "$(dirname "$0")" && pwd); BIN=$(mktemp -d); OUT=$BIN/out
trap 'rm -rf "$BIN"' EXIT
cc -O2 -pthread -o "$BIN/load" "$HERE/load.c" || exit 1
echo "$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | xargs), $(nproc) cpus, Linux $(uname -r), server cpus $SERVER_CPUS, client cpus $CLIENT_CPUS, $ROUNDS rounds of ${SECS}s, path $LOAD_PATH${PATHS:+, paths$PATHS}${LOAD_HEADERS:+, headers $LOAD_HEADERS}${LOAD_ALSO:+, also $LOAD_ALSO}"
ALSO_SECS=$(awk -v s="$SECS" 'BEGIN { print s + 0.2 }')
for _ in $(seq "$ROUNDS"); do for load in "${LOADS[@]}"; do for c in "$@"; do
    PORT=$((PORT + 1)); label=${c%%=*}; cmd=${c#*=}; name=${label%%@*}
    path=$LOAD_PATH; if [[ $label == *@* ]]; then path=${label#*@}; fi
    taskset -c "$SERVER_CPUS" ${cmd//%P/$PORT} > /dev/null 2>&1 & pid=$!
    sleep 0.2
    if [ -n "$ALSO_CONNS" ]; then
        env -u LOAD_BODY taskset -c "$CLIENT_CPUS" "$BIN/load" "$PORT" "$pid" 1 "$ALSO_CONNS" 1 "$ALSO_SECS" "$ALSO_PATH" > "$BIN/also" 2>&1 & also=$!
    fi
    row=$(taskset -c "$CLIENT_CPUS" "$BIN/load" "$PORT" "$pid" $load "$SECS" "$path" 2>&1)
    echo "$load|$name|$row" >> "$OUT"
    if [ -n "$ALSO_CONNS" ]; then wait "$also"; echo "$load|$name+|$(cat "$BIN/also")" >> "$OUT"; fi
    kill "$pid" 2> /dev/null; wait "$pid" 2> /dev/null
done; done; done
python3 -I - "$OUT" << 'P'
import statistics as st, sys
runs, bad = {}, {}
for line in open(sys.argv[1]):
    load, name, row = line.rstrip("\n").split("|", 2)
    f = dict(x.split("=") for x in row.split() if "=" in x)
    if "rps" in f: runs.setdefault((load, name), []).append({k: float(v) for k, v in f.items()})
    else: bad.setdefault((load, name), []).append(row)
def span(v, k): x = [r[k] for r in v]; return f"{st.median(x):.0f} [{min(x):.0f}-{max(x):.0f}]"
print(f"{'load':<10} {'name':<12} {'n':>2}  {'cpu ns/request':<24} {'requests/s':<32} {'p99 us':<7} {'cores':<5} reply bytes")
for (load, name), v in sorted(runs.items(), key=lambda kv: kv[0][0]):
    print(f"{load:<10} {name:<12} {len(v):>2}  {'-' if name.endswith('+') else span(v, 'cpu_ns_per_req'):<24} {span(v, 'rps'):<32} {st.median(r['p99_us'] for r in v):<7.0f} {st.median(r['server_cores'] for r in v):<5.2f} {'/'.join(sorted({f"{r['reply_bytes']:.0f}" for r in v}))}")
for key, rows in bad.items(): print("FAILED", *key, len(rows), "runs, first:", rows[0][:200])
P
