set -euo pipefail
logs=$1
web_root=$2
app=$3
core=$4
package_src=$5
py=$6
evidence=$(cd -- "$(dirname -- "$0")" && pwd)
test "$(git -C "$core" rev-parse HEAD)" = e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
unshare -Urn bash -s -- "$logs" "$web_root" "$app" "$core" "$package_src" "$py" "$evidence" <<'ISOLATED'
set -euo pipefail
umask 077
ip link set lo up
test "$(ip -o link show | wc -l)" = 1
logs=$1
web_root=$2
app=$3
core=$4
package_src=$5
py=$6
evidence=$7
work=$(mktemp -d /tmp/nsw.XXXXXX)
cd "$core"
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 PYTHONPATH="$package_src:$core" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
  "$py" -B "$evidence/serve.py" --work "$work/local" --port 14379 --web-root "$web_root" --package-src "$package_src" >"$logs/gateway.log" 2>&1 &
gateway=$!
trap 'kill -TERM "$gateway" 2>/dev/null || true; wait "$gateway" || true' EXIT
for _ in $(seq 1 150); do
  test -s "$work/local/target.json" && break
  kill -0 "$gateway" 2>/dev/null || { tail -24 "$logs/gateway.log"; exit 1; }
  sleep .1
done
test -s "$work/local/target.json"
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 NANA_SPACE_APP="$app" NANA_ARCHIVE_WEB_ROOT="$web_root" \
  NANA_V2_TARGET="$work/local/target.json" node "$evidence/browser.mjs" | tee "$logs/browser.json"
kill -TERM "$gateway"
wait "$gateway"
trap - EXIT
cat "$work/local/provider-result.json" | tee "$logs/core.json"
ISOLATED
