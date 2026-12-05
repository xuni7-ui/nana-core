"""Serve fixed Web assets from an installed Core on a fresh loopback-only TLS fixture."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import runpy
import signal
import ssl
import subprocess
import sys
import threading
from urllib.parse import urlsplit


class MeasuredConnectionSlots:
    def __init__(self, slots):
        self.slots = slots

    def acquire(self, *args, **kwargs):
        acquired = self.slots.acquire(*args, **kwargs)
        if not acquired:
            print('STARTUP_SLOT_REJECTED', flush=True)
        return acquired

    def release(self):
        self.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--alternate", type=Path)
    parser.add_argument("--web-root", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--port", default=18445, type=int)
    parser.add_argument("--measure-network", action="store_true")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    web_root = args.web_root.resolve(strict=True)
    if not (web_root / "index.html").is_file():
        raise ValueError("COMPILED_WEB_ASSETS_REQUIRED")
    work = args.work.absolute()
    work.mkdir(mode=0o700)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.life.live_api.auth import AuthService
    from nana_core.life.live_api.bridge import GatewayService
    from nana_core.life.live_api.contracts import Binding, Role
    from nana_core.life.live_api.server import ApiServer
    from nana_core.life.live_api.supervisor import Release, Supervisor

    initialize = runpy.run_path(str(Path(__file__).with_name("installed_gateway_probe.py")))["initialize"]
    home = work / "life"
    identity, lineage = initialize(bundle, home)
    binding = Binding(subject_id=identity, lineage_binding=lineage)
    releases = []
    for label, root in (("owned-dev", bundle), ("alternate-dev", args.alternate)):
        if root is None:
            continue
        root = root.resolve(strict=True)
        metadata = json.loads((root / "runtime.json").read_text())
        release = Release(release_id=label, source_commit=metadata["source_commit"], root=str(root),
                          python=str(root / ".venv/bin/python"))
        release.validate_local()
        releases.append(release)
    host = work / "host"
    supervisor = Supervisor(home, host, binding, releases, active_release="owned-dev", provider_live_authorized=False)
    auth = AuthService(work / "auth.json", password="TEST_ONLY_NOT_SECRET_web_password", roles=tuple(Role))
    service = GatewayService(supervisor, auth, host)
    key, cert = work / "tls.key", work / "tls.crt"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-keyout", str(key), "-out", str(cert), "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
    key.chmod(0o600)
    public_key = subprocess.check_output(["openssl", "x509", "-in", str(cert), "-pubkey", "-noout"])
    public_key_der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=public_key)
    spki_pin = base64.b64encode(hashlib.sha256(public_key_der).digest()).decode("ascii")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    origin = f"https://127.0.0.1:{args.port}"

    class MeasuredApiServer(ApiServer):
        def get_request(self):
            try:
                return super().get_request()
            except ssl.SSLError as error:
                print("STARTUP_TLS_ERROR", error.reason, flush=True)
                raise

    try:
        supervisor.start()
        server_class = MeasuredApiServer if args.measure_network else ApiServer
        with server_class(("127.0.0.1", args.port), service, public_origin=origin, web_root=web_root,
                          tls_context=tls) as server:
            if args.measure_network:
                class MeasuredHandler(server.RequestHandlerClass):
                    def log_request(self, code="-", size="-"):
                        print("STARTUP_REQUEST", code, urlsplit(self.path).path, flush=True)

                server.slots = MeasuredConnectionSlots(server.slots)
                server.RequestHandlerClass = MeasuredHandler

            def stop(*_):
                threading.Thread(target=server.shutdown, daemon=True).start()

            signal.signal(signal.SIGTERM, stop)
            (work / "tls-spki.txt").write_text(spki_pin + "\n")
            (work / "target.json").write_text(json.dumps({
                "subject_id": identity, "lineage_binding": lineage, "origin": origin,
                "realm": "OWNED_DEVELOPMENT_ONLY", "release_switch_qualification": args.alternate is not None,
            }) + "\n")
            print(json.dumps({"state": "OWNED_DEVELOPMENT_READY",
                              "sources": [release.source_commit for release in releases]}), flush=True)
            server.serve_forever()
    finally:
        try:
            supervisor.stop()
        finally:
            supervisor.close()


if __name__ == "__main__":
    main()
