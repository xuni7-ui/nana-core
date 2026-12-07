"""One authorized loopback fixture for the paired Space memory and learning smoke."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import signal
import ssl
import subprocess
import threading

from nana_core.continuity.learning import ExperienceService
from nana_core.life.application import LifeApplication
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Supervisor
from nana_core.life.memory_notes import save
from tests.first_life_android_v2.test_continuous_inputs import running_owner
from tests.first_life_android_v2.test_http_integration import PW
from tests.first_life_android_v2.test_supervisor import owned
from tests.person_self.test_learning import record

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--work", required=True, type=Path)
parser.add_argument("--web-root", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
parser.add_argument("--package-src", required=True, type=Path)
args = parser.parse_args()
work = args.work.resolve()
work.mkdir(mode=0o700)

from nana_core.life import application, inspector
from nana_core.life.live_api import bridge, server

package = args.package_src.resolve()
assert all(Path(module.__file__).resolve().is_relative_to(package)
           for module in (application, inspector, bridge, server))
home, binding, release = owned(work)
assert release.source_commit == "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24"
with LifeApplication(home) as app:
    app.pause()
    original = save(app, text="SYNTHETIC OBSERVATION-TEST meeting on Wednesday",
                    privacy="PROJECT", request_id="paired-original")
    for i in range(32):
        save(app, text=f"SYNTHETIC bounded view filler {i}", privacy="PROJECT",
             request_id=f"paired-filler-{i}")
    _, experience = record(app, 1)
    runtime = app.runtime
    lesson = ExperienceService(runtime.store, runtime.authority).derive_lesson(experience)
    assert runtime.store.one("lessons", lesson)["state"] == "CANDIDATE"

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
    supervisor = Supervisor(home, work / "host", binding, [release], active_release=release.release_id)
    cleanup.callback(supervisor.close)
    cleanup.enter_context(running_owner(home, None))
    auth = AuthService(work / "auth.json", password=PW, roles=(Role.READER, Role.CONVERSATION, Role.MANAGER))
    gateway = GatewayService(supervisor, auth, work / "host")
    origin = f"https://127.0.0.1:{args.port}"
    api = ApiServer(("127.0.0.1", args.port), gateway, public_origin=origin,
                    web_root=args.web_root.resolve(), tls_context=tls)
    cleanup.callback(api.server_close)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=api.shutdown, daemon=True).start())
    (work / "target.json").write_text(json.dumps({
        "realm": "OWNED_DEVELOPMENT_ONLY", "origin": origin, "subject_id": binding.subject_id,
        "source_commit": release.source_commit, "lesson_id": lesson, "original_note_id": original["memory_id"],
    }) + "\n")
    api.serve_forever()
