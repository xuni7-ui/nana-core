"""Read-only maintenance check over a fresh portable Core and fixed standalone payload."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

TOOLS = Path(__file__).resolve().parent
CORE = "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24"
MAINTENANCE_SHA256 = "ec5234ee3a97d15391ede88e9a28d75cd699396b786ba89377aaf8cfa2765ce4"
BINDING = {"unit": "fixture-only-nana-gateway.service", "port": 18765, "host": "fixture.test", "tls": False}


def run(bundle, maintenance, original_receipt):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    assert json.loads((bundle / "runtime.json").read_text())["source_commit"] == CORE
    assert hashlib.sha256(maintenance.read_bytes()).hexdigest() == MAINTENANCE_SHA256
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.life import cloud
    from nana_core.life.live_api import auth, bridge, contracts, server, supervisor

    assert all(Path(module.__file__).resolve().is_relative_to(bundle / "src")
               for module in (cloud, auth, bridge, contracts, server, supervisor))
    initialize = runpy.run_path(str(TOOLS / "installed_gateway_probe.py"))["initialize"]
    issue_certs = runpy.run_path(str(TOOLS / "maintenance_phone_probe.py"))["issue_certs"]
    cert_helpers = runpy.run_path(str(TOOLS / "maintenance_certificate_lifecycle_probe.py"))
    topology = runpy.run_path(str(TOOLS / "maintenance_topology_probe.py"))
    http = cert_helpers["http"]
    if original_receipt is None:
        receipt = json.dumps({"attempt_id": "f" * 32, "binding": BINDING}).encode()
    else:
        receipt = original_receipt.read_bytes()
    attempt = json.loads(receipt)
    assert attempt["binding"] == BINDING
    os.umask(0o077)

    with TemporaryDirectory(prefix="nmh.") as directory, ExitStack() as cleanup:
        work = Path(directory)
        home, host, state = work / "life", work / "host", work / "maintenance"
        host.mkdir()
        state.mkdir()
        subject, lineage = initialize(bundle, home)
        release = supervisor.Release(release_id="installed", source_commit=CORE, root=str(bundle), python=sys.executable)
        owner = supervisor.Supervisor(home, host, contracts.Binding(subject_id=subject, lineage_binding=lineage),
                                      [release], active_release=release.release_id, provider_live_authorized=False)
        cleanup.callback(owner.close)
        cleanup.callback(owner.stop)
        assert owner.start()["process_ready"]
        password = "TEST_ONLY_NOT_SECRET_portable_history"
        original_auth = auth.AuthService(host / "auth.json", password=password, roles=(contracts.Role.READER,))
        gateway = bridge.GatewayService(owner, original_auth, host)
        api = cleanup.enter_context(server.ApiServer(("127.0.0.1", BINDING["port"]), gateway,
                                                    public_origin="https://" + BINDING["host"]))
        Thread(target=api.serve_forever, daemon=True).start()
        cleanup.callback(api.shutdown)
        token, _ = original_auth.login(password)

        def bootstrap():
            status_code, envelope, _ = topology["http"](BINDING["port"], "/api/nana-space/v2/bootstrap", headers={
                "Host": BINDING["host"], "Cookie": f"{server.COOKIE}={token}",
            })
            assert status_code == 200 and envelope["subject_id"] == subject and envelope["lineage_binding"] == lineage
            current = envelope["data"]["host"]
            assert current["process_ready"] and current["owner_managed"]
            return current["owner_epoch"]

        epoch = bootstrap()
        old_receipt = state / "last-gateway.json"
        old_receipt.write_bytes(receipt)
        certs = issue_certs(work)

        def operator_context(cert, key):
            ctx = ssl.create_default_context(cafile=certs["ca"])
            ctx.load_cert_chain(certs[cert], certs[key])
            return ctx

        registered = operator_context("operatorCert", "operatorKey")
        unregistered = operator_context("siblingCert", "siblingKey")
        port = topology["free_port"]()
        log = cleanup.enter_context((work / "maintenance.log").open("wb"))
        panel = subprocess.Popen([sys.executable, "-B", "-I", maintenance, "serve",
            "--state", state, "--bundle", bundle, "--home", home, "--gateway-state", host,
            "--port", str(port), "--gateway-port", str(BINDING["port"]), "--gateway-host", BINDING["host"],
            "--gateway-unit", BINDING["unit"], "--operator-host", "127.0.0.1",
            "--operator-cert", certs["serverCert"], "--operator-key", certs["serverKey"],
            "--operator-ca", certs["ca"], "--operator-fingerprint", certs["fingerprint"]],
            stdout=log, stderr=log)
        cleanup.callback(cert_helpers["terminate_panel"], panel)

        def get(path, ctx=registered):
            code, body = http(port, ctx, path)
            assert code == 200
            return body

        status = topology["wait_for"](lambda: json.loads(get("/status")), lambda row: row["runtime"] == "READY")
        assert http(port, unregistered, "/")[0] == 403

        def panel_page(facts):
            html = get("/").decode()
            assert facts["gateway"] == "REACHABLE" and facts["domains"]["S4"] == "READY"
            assert not facts["model_configured"]
            assert "Core <strong>已就绪</strong>" in html and facts["observed_at"] in html
            assert "历史恢复回执" in html and attempt["attempt_id"] in html
            assert '<button disabled>提交一次网关恢复</button>' in html
            return html

        assert "最近一次网关与 Core 均有明确观测的历史记录" in panel_page(status)
        # A directory in place of the rotated file makes the history read fail.
        (state / "incidents.previous.jsonl").mkdir()
        assert "近期事故记录暂时无法读取，历史确认时间待核实。" in panel_page(json.loads(get("/status")))
        assert old_receipt.read_bytes() == receipt and not (state / "pending-gateway.json").exists()
        assert bootstrap() == epoch

    return {
        "core_source": CORE, "maintenance_sha256": MAINTENANCE_SHA256, "loopback_only": True,
        "registered_https_page_and_status": 200, "trusted_but_unregistered_cert": 403,
        "receipt_source": "prior_isolated_verified_fixture" if original_receipt else "synthetic_fixture",
        "same_receipt_bytes": True, "history_unreadable_reported": True,
        "current_core_and_gateway_before_and_after": ["READY", "REACHABLE"],
        "same_subject_and_owner_epoch": True, "recovery_posts": 0, "model_calls": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--maintenance", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, help="Optional old receipt from the registered isolation fixture only")
    args = parser.parse_args()
    print(json.dumps(run(args.bundle.resolve(strict=True), args.maintenance.resolve(strict=True), args.receipt), indent=2))
