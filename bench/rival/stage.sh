#!/bin/bash
# Builds the rival, `pkg/http` of a Blood checkout, in a temporary workspace. Needs no network.
#   bench/rival/stage.sh BLOOD_CHECKOUT OUT [BUILD_FLAGS...]
# BUILD_FLAGS go to `blood build`. Give the same ones, and the same BLOOD_CPU, to both servers.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 BLOOD_CHECKOUT OUT [BUILD_FLAGS...]" >&2; exit 2; }
checkout=$(cd "$1" && pwd)
out=$(realpath -m "$2")
shift 2
here=$(cd "$(dirname "$0")" && pwd)
ws=$(mktemp -d)
trap 'rm -rf "$ws"' EXIT
mkdir -p "$ws/pkg" "$ws/rival" "$ws/table" "$(dirname "$out")"
for p in html schedule tls http verify; do cp -r "$checkout/pkg/$p" "$ws/pkg/$p"; done
cp "$here/main.blood" "$here/package.blood" "$ws/rival/"
cp "$here/../table/table.blood" "$here/../table/package.blood" "$ws/table/"
cat > "$ws/workspace.blood" <<'W'
Workspace {
    members: ["pkg/html", "pkg/schedule", "pkg/tls", "pkg/tls/io", "pkg/http", "pkg/verify", "rival", "table"]
}
W
cd "$ws"
blood --db "$ws/db" build rival.main --release --offline "$@" -o "$out"
