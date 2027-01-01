#!/bin/bash
# Builds `micro.blood` against the current `src/`, in a temporary workspace. Needs no network.
#   bench/micro/build.sh OUT [BUILD_FLAGS...]
set -eu
[ $# -ge 1 ] || { echo "usage: $0 OUT [BUILD_FLAGS...]" >&2; exit 2; }
out=$(realpath -m "$1")
shift
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
ws=$(mktemp -d)
trap 'rm -rf "$ws"' EXIT
mkdir -p "$ws/src" "$ws/table" "$(dirname "$out")"
cp "$root/src/"*.blood "$here/micro.blood" "$ws/src/"
rm "$ws/src/"*_tests.blood
cp "$here/../table/"*.blood "$ws/table/"
cat > "$ws/package.blood" <<'P'
Package {
    name: "blud"
    version: "0.0.0"
    src: "src"
    entry: "blud.main"
    deps: [Dep { name: "table" }]
    caps: [.Clock, .Env, .Fs, .Net, .Process, .Scheduler, .Stdio]
}
P
cat > "$ws/workspace.blood" <<'W'
Workspace {
    members: [".", "table"]
}
W
cd "$ws"
blood --db "$ws/db" build blud.main --release --offline "$@" -o "$out"
