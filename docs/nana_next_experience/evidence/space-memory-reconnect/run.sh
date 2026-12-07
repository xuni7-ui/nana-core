set -euo pipefail
trial=$1
app=$2
core=$3
package_src=$4
py=$5
scripts=${6:-$trial}
test "$(git -C "$core" rev-parse HEAD)" = e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
test "$(git -C "$app" rev-parse HEAD:apps/nana-space)" = "$(git -C "$app" rev-parse bd44acdc:apps/nana-space)"
unshare -Urn bash -s -- "$trial" "$app" "$core" "$package_src" "$py" "$scripts" <<'ISOLATED'
set -euo pipefail
umask 077
ip link set lo up
test "$(ip -o link show | wc -l)" = 1
trial=$1
app=$2
core=$3
package_src=$4
py=$5
scripts=$6
work=$(mktemp -d /tmp/nmr.XXXXXX)
cd "$app"
node ./node_modules/vite/bin/vite.js --mode live --host 127.0.0.1 --port 14293 --strictPort >"$trial/vite.log" 2>&1 &
vite=$!
cleanup() {
  if test -n "${gateway:-}"; then
    kill -TERM "$gateway" 2>/dev/null || true
    wait "$gateway" || true
  fi
  kill -TERM "$vite" 2>/dev/null || true
  wait "$vite" || true
}
trap cleanup EXIT
for i in $(seq 1 100); do
  if curl -fsS http://127.0.0.1:14293/index.html >/dev/null 2>&1; then break; fi
  kill -0 "$vite" 2>/dev/null || { tail -20 "$trial/vite.log"; exit 1; }
  sleep .1
done
cd "$core"
export PYTHONPATH="$package_src:$PWD" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
"$py" -B "$scripts/serve.py" --work "$work/local" --port 14379 --web-root "$app" --package-src "$package_src" >"$trial/gateway.log" 2>&1 &
gateway=$!
for i in $(seq 1 150); do
  test -s "$work/local/target.json" && break
  kill -0 "$gateway" 2>/dev/null || { tail -24 "$trial/gateway.log"; exit 1; }
  sleep .1
done
test -s "$work/local/target.json"
node "$scripts/browser.mjs" "$work/local/target.json" "$app" http://127.0.0.1:14293 "$gateway" | tee "$trial/browser.json"
kill -TERM "$gateway"
wait "$gateway"
gateway=
tail -1 "$trial/gateway.log" | tee "$trial/core.json"
ISOLATED
