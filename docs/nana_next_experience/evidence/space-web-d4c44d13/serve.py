"""Start an isolated original HTTPS gateway for one archived model-configuration flow."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import socket
import signal
import ssl
import subprocess
import threading
from unittest.mock import patch

from nana_core.continuity.provider_config import ProviderConfigService, ProviderConfigurationAuthority
from nana_core.continuity.provider_routing import CapabilityRouter, RuntimeProviderFactory, RoutingPolicy
from nana_core.life.config import load_config, update_config
from nana_core.life.live_api import provider_models
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Supervisor
from nana_core.life.secret_binding import MemorySecretResolver
from tests.first_life_android_v2.test_continuous_inputs import running_owner, setup
from tests.first_life_android_v2.test_http_integration import PW
from tests.first_life_android_v2.test_supervisor import owned
from tests.independent_life.test_dialogue import relay

parser = argparse.ArgumentParser()
parser.add_argument("--work", required=True, type=Path)
parser.add_argument("--web-root", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
parser.add_argument("--package-src", required=True, type=Path)
args = parser.parse_args()
assert {name for _, name in socket.if_nameindex()} == {"lo"}
from nana_core.life.live_api import bridge, server
assert all(Path(module.__file__).resolve().is_relative_to(args.package_src.resolve(strict=True))
           for module in (bridge, server))
work = args.work.resolve()
work.mkdir(mode=0o700)
home, binding, release = owned(work)
assert release.source_commit == "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24"
setup(home)
life = load_config(home)
update_config(home, life.model_copy(update={"revision": life.revision + 1,
    "provider_hosts": ("catalog.example",), "provider_cost_ceiling_micro": 1000, "provider_total_reserved_cost_micro": 8000, "remote_privacy": ("PUBLIC", "PROJECT")}),
    expected_revision=life.revision)
assert load_config(home).provider_background_cognition is False

cert, key = work / "tls.crt", work / "tls.key"
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
    "-keyout", str(key), "-out", str(cert), "-subj", "/CN=127.0.0.1",
    "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
key.chmod(0o600)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(cert, key)
catalog_requests = []

def synthetic_catalog(profile, _credential):
    assert profile.base_url == "https://catalog.example/v1"
    catalog_requests.append(profile.provider_profile_id)
    return {"models": ["fixture-activation-candidate"], "truncated": False}

with ExitStack() as stack:
    fixture, model_requests = stack.enter_context(relay(home, "CHAT", remote_model_id="fixture-working-default"))
    shutil.copyfile(home / "test-providers.json", home / "providers.json")
    config = ProviderConfigService(home / "providers.json", ProviderConfigurationAuthority())
    resolver = MemorySecretResolver()
    factory = RuntimeProviderFactory(fixture.factory.registry, resolver,
        RoutingPolicy(allow_synthetic_loopback=True, allow_remote=True, allowed_remote_hosts=("catalog.example",)))
    router = CapabilityRouter(config, factory)
    supervisor = Supervisor(home, work / "host", binding, [release], active_release=release.release_id,
                            provider_live_authorized=False)
    stack.callback(supervisor.close)
    stack.enter_context(running_owner(home, router))
    stack.enter_context(patch.object(provider_models, "read_catalog", synthetic_catalog))
    auth = AuthService(work / "auth.json", password=PW, roles=(Role.READER, Role.CONVERSATION, Role.HOST_ADMIN))
    service = GatewayService(supervisor, auth, work / "host", allow_provider_configuration=True,
                             credential_resolver=resolver)
    origin = f"https://127.0.0.1:{args.port}"
    gateway = stack.enter_context(ApiServer(("127.0.0.1", args.port), service, public_origin=origin,
        web_root=args.web_root.resolve(strict=True), tls_context=tls))
    def stop(*_):
        threading.Thread(target=gateway.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    (work / "target.json").write_text(json.dumps({"origin": origin, "subject_id": binding.subject_id,
        "realm": "OWNED_DEVELOPMENT_ONLY", "source_commit": release.source_commit})+"\n")
    print("OWNED_DEVELOPMENT_CONFIRM_RACE_READY", flush=True)
    gateway.serve_forever()
    assert len(model_requests) == 0
(work / "provider-result.json").write_text(json.dumps({"catalogFixtureCalls": len(catalog_requests),
    "loopbackInferenceCalls": len(model_requests), "externalProviderCalls": 0})+"\n")
