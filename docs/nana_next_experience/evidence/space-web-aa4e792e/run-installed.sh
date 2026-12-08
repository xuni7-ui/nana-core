set -euo pipefail
test "$(git -C "$4" rev-parse HEAD)" = e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
evidence=$(cd -- "$(dirname -- "$0")" && pwd)
unshare -Urn bash -s -- "$@" "$evidence" <<'ISOLATED'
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
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 PYTHONPATH="$package_src:$core" PYTHONNOUSERSITE=1 \
  "$py" -B "$evidence/serve.py" "$core" "$package_src" "$work/local" "$web_root" >"$logs/gateway.log" 2>&1 &
gateway=$!
trap 'kill -TERM "$gateway" 2>/dev/null || true; wait "$gateway" || true' EXIT
for _ in $(seq 1 150); do
  test -s "$work/local/target.json" && break
  kill -0 "$gateway" 2>/dev/null || { tail -24 "$logs/gateway.log"; exit 1; }
  sleep .1
done
test -s "$work/local/target.json"
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 node "$evidence/browser.mjs" \
  "$work/local/target.json" "$web_root" "$app" | tee "$logs/browser.json"
test ! -e "$work/local/evict-receipt.fixture"
kill -TERM "$gateway"
wait "$gateway"
trap - EXIT
"$py" -I -B - "$work/local/sequence-report.json" <<'PY'
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
assert report["real_provider_calls"] == 0
assert report["counts"]["surface_events"] == 1
assert report["counts"]["identities"] == 1
print(json.dumps({
    "externalProviderCalls": report["real_provider_calls"],
    "originalCoreSurfaceEvents": report["counts"]["surface_events"],
    "originalCoreIdentities": report["counts"]["identities"],
}, indent=2))
PY
ISOLATED
