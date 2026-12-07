"""Run the original packaged Gateway against a fresh local Space subject."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import signal
import ssl
import subprocess
import threading

from nana_core.continuity.provider_config import ProviderConfigService, ProviderConfigurationAuthority
from nana_core.continuity.provider_routing import CapabilityRouter
from nana_core.life.config import load_config
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Supervisor
from tests.first_life_android_v2.test_continuous_inputs import running_owner, setup
from tests.first_life_android_v2.test_http_integration import PW
from tests.first_life_android_v2.test_supervisor import owned
from tests.independent_life.test_dialogue import relay

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--work", required=True, type=Path)
parser.add_argument("--web-root", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
args = parser.parse_args()
work = args.work.resolve()
work.mkdir(mode=0o700)
web = args.web_root.resolve()
assert (web / "index.html").is_file()

home, binding, release = owned(work)
setup(home)
assert not load_config(home).provider_hosts
assert not load_config(home).provider_background_cognition
assert not load_config(home).max_autonomous_materials
assert release.source_commit == os.environ["NANA_PAIR_SOURCE_COMMIT"]
from nana_core.life import application as installed_life
from nana_core.life.live_api import server as installed_gateway
package = Path(os.environ["NANA_PAIR_PACKAGE_SRC"]).resolve()
for module in (installed_life, installed_gateway):
    assert Path(module.__file__).resolve().is_relative_to(package)

certificate, key = work / "tls.crt", work / "tls.key"
subprocess.run(
    ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
     "-keyout", str(key), "-out", str(certificate), "-subj", "/CN=127.0.0.1",
     "-addext", "subjectAltName=IP:127.0.0.1"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
)
key.chmod(0o600)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(certificate, key)
with ExitStack() as stack:
    fixture, requests = stack.enter_context(relay(
        home, "CHAT", remote_model_id="fixture-route-old",
    ))
    shutil.copyfile(home / "test-providers.json", home / "providers.json")
    authority = ProviderConfigurationAuthority()
    config = ProviderConfigService(home / "providers.json", authority)
    assert all(p.protocol == "SYNTHETIC_LOOPBACK" and
               p.base_url.startswith("http://127.0.0.1:") and p.secret_ref is None
               for p in config.load().providers)
    router = CapabilityRouter(config, fixture.factory)
    assert not router.factory.policy.allow_remote
    supervisor = Supervisor(home, work / "host", binding, [release], active_release=release.release_id)
    stack.callback(supervisor.close)
    stack.enter_context(running_owner(home, router))
    auth = AuthService(work / "auth.json", password=PW,
                       roles=(Role.READER, Role.CONVERSATION, Role.HOST_ADMIN))
    service = GatewayService(supervisor, auth, work / "host", allow_provider_configuration=True)
    origin = f"https://127.0.0.1:{args.port}"
    server = ApiServer(("127.0.0.1", args.port), service, public_origin=origin,
                       web_root=web, tls_context=tls)
    stack.callback(server.server_close)
    (work / "target.json").write_text(json.dumps({
        "origin": origin, "subject_id": binding.subject_id, "lineage_binding": binding.lineage_binding,
        "source_commit": release.source_commit, "realm": "OWNED_DEVELOPMENT_ONLY",
    }) + "\n")
    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print("OWNED_DEVELOPMENT_READY", flush=True)
    server.serve_forever()
    assert not requests, "Model calls must be zero for configuration recovery"
print(json.dumps({"model_calls": len(requests)}), flush=True)
