#!/usr/bin/env bash
# What CI runs after check.sh: its release build of bench/app in a container with Docker's default
# seccomp profile and no added privileges. It must answer, on the ring or on the `epoll` fallback,
# and SIGTERM must end it with status 0. Needs a Docker daemon and curl.
#
#     bench/docker.sh [APP]     APP defaults to the binary that check.sh built
set -euo pipefail
app=$(realpath "${1:-${OUT:-/tmp/blud/check}/app}")
port=24800
id=$(docker run --detach --network host --volume "$app:/app:ro" ubuntu:24.04 /app "$port" 1)
trap 'docker logs "$id"; docker rm --force "$id" >/dev/null' EXIT
[ "$(curl --silent --show-error --retry 10 --retry-delay 1 --retry-connrefused "http://127.0.0.1:$port/")" = ok ]
# The line that the app prints and the descriptor it holds must agree.
log=$(docker logs "$id" 2>&1)
fds=$(docker exec "$id" ls -l /proc/1/fd)
if [[ $log == *"runs on epoll"* ]]; then
    [[ $fds == *"[eventpoll]"* && $fds != *"[io_uring]"* ]]
    echo "default seccomp profile: / answers on the epoll fallback"
else
    [[ $fds == *"[io_uring]"* ]]
    echo "default seccomp profile: / answers on the ring, the profile allows io_uring"
fi
docker kill --signal TERM "$id" >/dev/null
status=$(timeout 30 docker wait "$id")
echo "SIGTERM ended it with status $status"
[ "$status" = 0 ]
