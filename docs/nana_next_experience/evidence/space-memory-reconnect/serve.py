"""Original HTTPS gateway with an isolated, temporarily unavailable memory source."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import signal
import socket
import sqlite3
import ssl
import subprocess
import threading

from nana_core.life import application, inspector
from nana_core.life.live_api import bridge, server
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.supervisor import Supervisor
from nana_core.life.memory_notes import save
from tests.first_life_android_v2.test_continuous_inputs import running_owner
from tests.first_life_android_v2.test_http_integration import PW
from tests.first_life_android_v2.test_supervisor import owned

CORE = "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24"
PUBLIC_TEXT = "SYNTHETIC public observation after reconnect"
PROJECT_TEXT = "SYNTHETIC project observation before scope reduction"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--work", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
parser.add_argument("--web-root", required=True, type=Path)
parser.add_argument("--package-src", required=True, type=Path)
args = parser.parse_args()
assert {name for _, name in socket.if_nameindex()} == {"lo"}
package = args.package_src.resolve()
assert all(Path(module.__file__).resolve().is_relative_to(package)
           for module in (application, inspector, bridge, server))
work = args.work.resolve()
work.mkdir(mode=0o700)
home, binding, release = owned(work)
assert release.source_commit == CORE
with application.LifeApplication(home) as app:
    app.pause()
    public = save(app, text=PUBLIC_TEXT, privacy="PUBLIC", request_id="fixture-reconnect-public")
    project = save(app, text=PROJECT_TEXT, privacy="PROJECT", request_id="fixture-reconnect-project")

db_path = home / "subject/self.db"
sidecar = db_path.with_suffix(".db.privacy.json")

def counts():
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                ("memories", "continuity_evidence", "actions", "cognitive_requests", "runtime_cognition_calls")}

cert, key = work / "tls.crt", work / "tls.key"
subprocess.run(
    ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
     "-keyout", str(key), "-out", str(cert), "-subj", "/CN=127.0.0.1",
     "-addext", "subjectAltName=IP:127.0.0.1"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
)
key.chmod(0o600)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(cert, key)
with ExitStack() as cleanup:
    supervisor = Supervisor(home, work / "host", binding, [release], active_release=release.release_id,
                            provider_live_authorized=False)
    cleanup.callback(supervisor.close)
    cleanup.enter_context(running_owner(home, None))
    auth = AuthService(work / "auth.json", password=PW, roles=(Role.READER,))
    gateway = bridge.GatewayService(supervisor, auth, work / "host")
    initial_counts, initial_revision = counts(), gateway.ledger.revision
    sidecar_bytes = sidecar.read_bytes()
    gate_held = False

    def delay_projection(*_):
        global gate_held
        # This is the original snapshot's read lock. Only the isolated fixture
        # delays the read; bootstrap still goes through the original gateway.
        assert not gate_held and gateway.read_lock.acquire(timeout=3)
        gate_held = True
        gateway.binding = binding.model_copy(update={"privacy": ("PUBLIC",)})
        (work / "unavailable").touch()

    def release_projection(*_):
        global gate_held
        if gate_held:
            gateway.read_lock.release()
            gate_held = False
        (work / "restored").touch()

    cleanup.callback(release_projection)
    signal.signal(signal.SIGUSR1, delay_projection)
    signal.signal(signal.SIGUSR2, release_projection)
    origin = f"https://127.0.0.1:{args.port}"
    api = server.ApiServer(("127.0.0.1", args.port), gateway, public_origin=origin,
                           web_root=args.web_root.resolve(), tls_context=tls)
    cleanup.callback(api.server_close)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=api.shutdown, daemon=True).start())
    (work / "target.json").write_text(json.dumps({
        "realm": "OWNED_DEVELOPMENT_ONLY", "origin": origin, "subject_id": binding.subject_id,
        "source_commit": CORE, "public_id": public["memory_id"], "project_id": project["memory_id"],
        "public_text": PUBLIC_TEXT, "project_text": PROJECT_TEXT,
    }) + "\n")
    api.serve_forever()
    assert sidecar.read_bytes() == sidecar_bytes
    assert counts() == initial_counts and gateway.ledger.revision == initial_revision
    print(json.dumps({"subject_records_unchanged": True, "host_operation_ledger_unchanged": True,
                      "model_calls": 0, "external_operations": 0}), flush=True)
