#!/usr/bin/env bash
# What CI runs, and what runs the same way locally: check, lint, tests and the acceptance checks
# against fresh release builds of the bench app. Needs blood 0.0.30, clang and python3.
#
#     bench/check.sh            OUT (default /tmp/blud/check) gets the binary and the logs
#
# The acceptance modes run at the same time, each against its own server on its own port.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${OUT:-/tmp/blud/check}
mkdir -p "$out"
# `stop` opens 4000 connections.
limit=$(ulimit -n)
if [ "$limit" != unlimited ] && [ "$limit" -lt 8192 ]; then ulimit -n 8192; fi

step() {
    echo "== $*  (${SECONDS}s)"
}
for command in "blood check" "blood lint" "blood test" "blood test --fuzz 100" \
    "blood build bench_app.main --release -o $out/app"; do
    step "$command"
    $command
done

listening() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

# mode PORT NAME SERVER_ARGS...: starts `app PORT SERVER_ARGS`, runs the checks of NAME against it,
# and stops it. The server must live through them and end with status 0.
mode() {
    local port=$1 name=$2 server status=0
    shift 2
    if listening "$port"; then echo "port $port is taken"; return 1; fi
    "$out/app" "$port" "$@" &
    server=$!
    trap 'kill -9 "$server" 2>/dev/null || true' EXIT
    for _ in $(seq 500); do
        if listening "$port"; then break; fi
        sleep 0.01
    done
    local args=()
    if [ "$name" != plain ]; then args=("$name"); fi
    timeout -s INT 120 python3 -I bench/accept "$port" "${args[@]}" || status=1
    if ! kill -TERM "$server" 2>/dev/null; then echo "the server ended by itself"; status=1; fi
    wait "$server" || { echo "the server ended with status $?"; status=1; }
    trap - EXIT
    return $status
}

step "bench/accept: plain, workers, idle, helpers, stop, files"
names=(plain workers idle helpers stop files)
(mode 24611 plain 1) >"$out/plain.log" 2>&1 &
pids=($!)
(mode 24612 workers 2) >"$out/workers.log" 2>&1 &
pids+=($!)
(mode 24613 idle 1 2) >"$out/idle.log" 2>&1 &
pids+=($!)
(mode 24614 helpers 1 1 4) >"$out/helpers.log" 2>&1 &
pids+=($!)
# `stop` starts its own servers, on the ports after this one.
timeout -s INT 120 python3 -I bench/accept 24620 stop "$out/app" >"$out/stop.log" 2>&1 &
pids+=($!)
# So does `files`, with a directory that it writes and removes.
timeout -s INT 120 python3 -I bench/accept 24640 files "$out/app" >"$out/files.log" 2>&1 &
pids+=($!)

failed=()
for i in "${!names[@]}"; do
    wait "${pids[$i]}" || failed+=("${names[$i]}")
    step "${names[$i]}"
    cat "$out/${names[$i]}.log"
done
if [ ${#failed[@]} -ne 0 ]; then
    echo "FAILED: ${failed[*]}  (${SECONDS}s)"
    exit 1
fi
echo "all passed  (${SECONDS}s)"
