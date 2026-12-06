#!/bin/bash
set -euo pipefail

repo=$(git rev-parse --show-toplevel)
device=$(cat "$RUNNER_TEMP/nana-ios-device")
work="$RUNNER_TEMP/nana-ios-fixture"
mkdir -m 700 "$work"

# The fixture CA is scoped to this CI simulator. The app uses normal TLS trust.
cat > "$work/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
x509_extensions = ca_ext
[dn]
[ca_ext]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
EOF
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -sha256 \
  -config "$work/ca.cnf" -subj '/CN=Nana Space UI Test CA' -keyout "$work/ca.key" -out "$work/ca.crt"
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=127.0.0.1' \
  -keyout "$work/tls.key" -out "$work/tls.csr"
cat > "$work/tls.ext" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:127.0.0.1
EOF
openssl x509 -req -in "$work/tls.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" \
  -CAcreateserial -extfile "$work/tls.ext" -days 1 -sha256 -out "$work/tls.crt"
xcrun simctl keychain "$device" add-root-cert "$work/ca.crt"

uv venv --python 3.12.14 "$work/venv"
uv pip install --python "$work/venv/bin/python" -r "$repo/requirements-core-dev.lock"
PYTHONPATH="$repo/src" "$work/venv/bin/python" "$repo/apps/nana-space/apple/UITests/bff_fixture.py" \
  --work "$work" --web "$repo/apps/nana-space/dist" > "$work/server.log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true' EXIT
for step in $(seq 1 30); do
  if curl --silent --fail --max-time 2 --cacert "$work/ca.crt" https://127.0.0.1:18445/manifest.webmanifest > /dev/null; then break; fi
  if ! kill -0 "$server"; then cat "$work/server.log"; exit 1; fi
  sleep 1
done
curl --silent --fail --max-time 2 --cacert "$work/ca.crt" https://127.0.0.1:18445/manifest.webmanifest > /dev/null
test_status=0
xcodebuild -project NanaSpace.xcodeproj -scheme NanaSpace -configuration Debug \
  -destination "platform=iOS Simulator,id=$device" -derivedDataPath "$RUNNER_TEMP/nana-sim" \
  -parallel-testing-enabled NO -resultBundlePath "$RUNNER_TEMP/nana-ios-ui.xcresult" test || test_status=$?
cat "$work/server.log"

# Verify the original ledger independently of WebKit's accessibility tree.
"$work/venv/bin/python" - "$work/state/operations.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
rows = json.loads(path.read_text())["receipts"].values() if path.is_file() else []
operations = [(row["receipt"]["operation"], row["receipt"]["state"],
               row["receipt"]["dispatch_happened"]) for row in rows]
print(f"Fixture operation ledger: {operations}")
if operations != [("RESTART", "VERIFIED", True)]:
    raise SystemExit("Expected one verified restart from the simulator")
PY
exit "$test_status"
