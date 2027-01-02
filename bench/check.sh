#!/usr/bin/env bash
# What CI runs, and what runs the same way locally: check, lint, tests and the acceptance checks
# against fresh release builds of the bench app. Needs blood 0.0.30, clang and python3.
#
#     bench/check.sh            OUT (default /tmp/blud/check) gets the binary and the logs
#
# The acceptance modes run at the same time, each against its own server on its own port, and all of them
# twice: on the ring, and on `epoll` under `noring`, which blocks io_uring as a container does. Then the modes
# that a Unix socket changes run again over one, so that the load on the machine stays what the checks are made
# for. `busy`, which loads the machine, runs after them.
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

step "an application in another repository"
# The examples are members of the workspace, which hides a cap that Blud's own manifest does not allow.
rm -rf "$out/outside" && mkdir -p "$out/outside/blud" "$out/outside/app"
git ls-files -z package.blood src | xargs -0 cp --parents -t "$out/outside/blud"
# `blood pkg add` cannot fetch SHA-256 objects, which this repository has, from a `file://` address.
(cd "$out/outside/blud" && git init -q --object-format=sha1 && git add . \
    && git -c user.name=check -c user.email=check@localhost commit -qm check)
cp examples/hello/main.blood "$out/outside/app/"
printf '/// From outside.\nPackage { name: "hello", version: "0.1.0", entry: "hello.main" }\n' > "$out/outside/app/package.blood"
caps=$(sed -n 's/^blood pkg add .*--caps //p' README.md)
(cd "$out/outside/app" && blood pkg add "file://$out/outside/blud" --rev "$(git -C "$out/outside/blud" rev-parse HEAD)" \
    --caps "$caps" && blood build hello.main -o "$out/outside/hello")
step "cc bench/noring.c bench/load.c"
cc -O2 -Wall -o "$out/noring" bench/noring.c
cc -O2 -Wall -pthread -o "$out/load" bench/load.c -lm

# listening PORT: whether something listens there. A PORT with a `/` is the path of a Unix socket.
listening() {
    case $1 in
        */*) [ -S "$1" ] ;;
        *) (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null ;;
    esac
}

# mode PORT NAME SERVER_ARGS...: starts `app PORT SERVER_ARGS`, runs the checks of NAME against it,
# and stops it. The server must live through them and end with status 0.
mode() {
    local port=$1 name=$2 server status=0
    shift 2
    if listening "$port"; then echo "port $port is taken"; return 1; fi
    $app "$port" "$@" 2>"$out/$name-$run.err" &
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
    cat "$out/$name-$run.err"
    # So that no run tests the other way of waiting.
    if [ "$(grep -c 'runs on epoll' "$out/$name-$run.err")" != "$epoll" ]; then echo "not on $run"; status=1; fi
    trap - EXIT
    return $status
}

step "bench/accept: plain, workers, idle, helpers, stop, files, limits, bursts, on the ring and on epoll"
names=()
pids=()
# start NAME COMMAND...: runs one mode in the background.
start() {
    local name=$1-$run
    shift
    "$@" >"$out/$name.log" 2>&1 &
    pids+=($!)
    names+=("$name")
}
for run in ring epoll; do
    if [ $run = ring ]; then app=$out/app base=24600 epoll=0; else app="$out/noring $out/app" base=24700 epoll=1; fi
    start plain mode $((base + 11)) plain 1
    start workers mode $((base + 12)) workers 2
    start idle mode $((base + 13)) idle 1 2
    start helpers mode $((base + 14)) helpers 1 1 4
    # `stop` starts its own servers, on the ports after this one.
    start stop timeout -s INT 120 python3 -I bench/accept $((base + 20)) stop "$app"
    # So does `files`, with a directory that it writes and removes.
    start files timeout -s INT 120 python3 -I bench/accept $((base + 40)) files "$app"
    start limits timeout -s INT 120 python3 -I bench/accept $((base + 60)) limits "$app"
    start bursts timeout -s INT 120 python3 -I bench/accept $((base + 80)) bursts "$app"
done

failed=()
# Waits for the modes that were started and shows what they said.
collect() {
    for i in "${!names[@]}"; do
        wait "${pids[$i]}" || failed+=("${names[$i]}")
        step "${names[$i]}"
        cat "$out/${names[$i]}.log"
    done
    names=()
    pids=()
}
collect

step "bench/accept over a Unix socket: plain, workers, helpers, stop, files, bursts and unix on the ring, and" \
    "workers, stop, bursts and unix on epoll"
# Of a run before.
rm -rf "$out/sock"
mkdir -p "$out/sock"
for run in sock-ring sock-epoll; do
    if [ $run = sock-ring ]; then app=$out/app epoll=0; else app="$out/noring $out/app" epoll=1; fi
    at=$out/sock/$run
    start workers mode "$at-workers" workers 2
    start stop timeout -s INT 120 python3 -I bench/accept "$at-stop" stop "$app"
    start bursts timeout -s INT 120 python3 -I bench/accept "$at-bursts" bursts "$app"
    start unix timeout -s INT 120 python3 -I bench/accept "$at-unix" unix "$app"
    if [ $run = sock-ring ]; then
        start plain mode "$at-plain" plain 1
        start helpers mode "$at-helpers" helpers 1 1 4
        start files timeout -s INT 120 python3 -I bench/accept "$at-files" files "$app"
    fi
done
collect

for run in ring epoll; do
    if [ $run = ring ]; then app=$out/app port=24690; else app="$out/noring $out/app" port=24790; fi
    step "busy-$run"
    timeout -s INT 120 python3 -I bench/accept $port busy "$app" "$out/load" || failed+=("busy-$run")
done
if [ ${#failed[@]} -ne 0 ]; then
    echo "FAILED: ${failed[*]}  (${SECONDS}s)"
    exit 1
fi
echo "all passed  (${SECONDS}s)"
