set -euo pipefail
trial=$1
web_root=$2
app=$3
core=$4
package_src=$5
py=$6
scripts=$7
test "$(git -C "$core" rev-parse HEAD)" = e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
unshare -Urn bash -s -- "$trial" "$web_root" "$app" "$core" "$package_src" "$py" "$scripts" <<'ISOLATED'
set -euo pipefail
umask 077
ip link set lo up
test "$(ip -o link show | wc -l)" = 1
trial=$1
web_root=$2
app=$3
core=$4
package_src=$5
py=$6
scripts=$7
work=$(mktemp -d /tmp/nmr.XXXXXX)
cd "$core"
export PYTHONPATH="$package_src:$PWD" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
"$py" -B "$scripts/serve.py" --work "$work/local" --port 14379 --web-root "$web_root" --package-src "$package_src" >"$trial/gateway.log" 2>&1 &
gateway=$!
trap 'kill -TERM "$gateway" 2>/dev/null || true; wait "$gateway" || true' EXIT
for _ in $(seq 1 150); do
  test -s "$work/local/target.json" && break
  kill -0 "$gateway" 2>/dev/null || { tail -24 "$trial/gateway.log"; exit 1; }
  sleep .1
done
test -s "$work/local/target.json"
NANA_ARCHIVE_WEB_ROOT="$web_root" node "$scripts/browser.mjs" "$work/local/target.json" "$app" - "$gateway" | tee "$trial/browser.json"
kill -TERM "$gateway"
wait "$gateway"
trap - EXIT
tail -1 "$trial/gateway.log" | tee "$trial/core.json"
ISOLATED
