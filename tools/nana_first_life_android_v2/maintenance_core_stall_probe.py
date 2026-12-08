"""Verify independent stall evidence and the original authorized recovery path."""

import argparse
from contextlib import ExitStack
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import runpy
import signal
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode
from uuid import uuid4

SCRIPTS = Path(__file__).resolve().parent
MAINTAIN = SCRIPTS.parents[1] / "packaging/portable/maintenance/maintain.py"
UNIT = "nana-stall-fixture-gateway.service"
GATEWAY_ORIGIN = "https://stall.test"
RUNTIME = "af8c525c36f62f381b839d19066d8877beef04cc"


def serve_fixture_panel():
    """Substitute the registered unit status, leaving all HTTPS and probes real."""
    globals_ = runpy.run_path(sys.argv[2])["main"].__globals__
    marker = Path(sys.argv[3])
    def systemctl(unit, verb):
        assert unit == UNIT and verb == "state", "fixture must never start the gateway"
        marker.touch()
        # Even this status may not override an actual reachable gateway.
        return "failed"

    globals_["systemctl"] = systemctl
    sys.argv = [sys.argv[2], *sys.argv[4:]]
    globals_["main"]()


def close(child):
    if child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(timeout=6)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=6)


def run(bundle, maintenance, work):
    if work.exists() or os.getuid() == 0:
        raise ValueError("FRESH_OWNED_NONROOT_FIXTURE_REQUIRED")
    source = json.loads((bundle / "runtime.json").read_text())["source_commit"]
    if source != RUNTIME:
        raise ValueError("USE_PINNED_PHONE_RESCUE_INSTALL")
    work.mkdir(mode=0o700)
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.contracts import CoreError
    from nana_core.life.control import request
    from nana_core.life.live_api.auth import AuthService
    from nana_core.life.live_api.contracts import Role
    from nana_core.life.live_api.supervisor import process_identity

    helper = runpy.run_path(str(SCRIPTS / "maintenance_topology_probe.py"))
    fixture = runpy.run_path(str(SCRIPTS / "maintenance_phone_probe.py"))
    initialize = runpy.run_path(str(SCRIPTS / "installed_gateway_probe.py"))["initialize"]
    home, host = work / "life", work / "host"
    host.mkdir(mode=0o700)
    subject, lineage = initialize(bundle, home)
    fixture["add_pending"](home)
    schedule = fixture["pending"](home)
    assert schedule and schedule[1] == "ACTIVE"
    panel_port, gateway_port = helper["free_port"](), helper["free_port"]()
    assert panel_port != gateway_port
    cert = fixture["issue_certs"](work)
    scope = ssl.create_default_context(cafile=cert["ca"])
    scope.load_cert_chain(cert["operatorCert"], cert["operatorKey"])
    roles = (Role.READER, Role.CONVERSATION, Role.MANAGER, Role.HOST_ADMIN)
    password = fixture["PASSWORD"]
    AuthService(host / "auth.json", password=password, roles=roles)
    config = work / "host.json"
    config.write_text(json.dumps({"home": str(home), "host_state": str(host), "port": gateway_port,
        "binding": {"subject_id": subject, "lineage_binding": lineage}, "public_origin": GATEWAY_ORIGIN,
        "releases": [{"release_id": "installed", "source_commit": source, "root": str(bundle),
                      "python": sys.executable}], "active_release": "installed",
        "web_root": str(work / "unused-web-root"), "roles": [role.value for role in roles]}))
    headers = {"Host": "stall.test", "Origin": GATEWAY_ORIGIN, "Content-Type": "application/json"}
    origin = f"https://127.0.0.1:{panel_port}"
    state = work / "maintenance"
    manager_read = work / "unit-status-read"

    def gateway(path, method="GET", body=None):
        return helper["http"](gateway_port, "/api/nana-space/v2/" + path, method, body, headers)

    def bootstrap():
        status, row, _ = gateway("bootstrap")
        assert status == 200 and row["subject_id"] == subject and row["lineage_binding"] == lineage
        return row

    def commands(operation):
        current = bootstrap()
        status, confirm, _ = gateway("host/confirmations", "POST",
            {"operation": operation, "expected_revision": current["revision"]})
        assert status == 200
        key = operation.lower() + "." + uuid4().hex
        status, row, _ = gateway("host/operations", "POST", {
            "operation": operation, "client_request_id": key, "idempotency_key": key,
            "confirmation_id": confirm["data"]["confirmation_id"], "expected_revision": current["revision"],
            "run_generation": current["run_generation"], "owner_epoch": current["owner_epoch"]})
        assert status == 200
        return key, row["data"]

    def receipt(key):
        status, row, _ = gateway("receipts/" + key)
        assert status == 200 and row["data"]["receipt_id"] == key
        return row["data"]

    def panel(path, method="GET", body=None):
        connection = HTTPSConnection("127.0.0.1", panel_port, context=scope, timeout=8)
        try:
            headers = {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"} if body else {}
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode()
        finally:
            connection.close()

    def facts():
        code, text = panel("/status")
        assert code == 200
        return json.loads(text)

    def current_owner():
        return json.loads((host / "supervisor.json").read_text())["owner"]

    def cleanup_core():
        try:
            request(home, {"operation": "control", "command": "stop"}, timeout=2)
        except (OSError, CoreError):
            pass

    with ExitStack() as cleanup:
        def launch(name, argv):
            log = cleanup.enter_context((work / f"{name}.log").open("ab"))
            child = subprocess.Popen(argv, cwd=work, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            cleanup.callback(close, child)
            return child

        bff = launch("gateway", [sys.executable, "-B", "-I", bundle / "host_gateway.py", "--config", config])
        helper["wait_for"](lambda: gateway("bootstrap")[0], lambda code: code == 401)
        status, session, cookie = gateway("session", "POST", {"subject_id": subject, "password": password})
        assert status == 200
        headers.update({"Cookie": cookie.split(";")[0], "X-Nana-CSRF": session["data"]["csrf"]})
        cleanup.callback(cleanup_core)
        _, initial = commands("START")
        assert initial["state"] == "VERIFIED"
        before = bootstrap()
        owner = current_owner()
        pid = owner["pid"]
        start_identity = owner["process_start"], owner["boot_id"]
        launch("maintenance", [sys.executable, "-B", "-I", Path(__file__).resolve(), "--panel-child", maintenance,
            manager_read, "serve", "--state", state, "--port", str(panel_port), "--gateway-port", str(gateway_port),
            "--gateway-host", "stall.test", "--gateway-unit", UNIT, "--gateway-state", host, "--bundle", bundle,
            "--home", home, "--operator-host", "127.0.0.1", "--operator-cert", cert["serverCert"],
            "--operator-key", cert["serverKey"], "--operator-ca", cert["ca"], "--operator-fingerprint", cert["fingerprint"]])
        helper["wait_for"](facts, lambda row: row["gateway"] == "REACHABLE" and row["runtime"] == "READY")
        assert process_identity(pid) == start_identity
        with os.fdopen(os.pidfd_open(pid), "rb") as pidfd:
            assert process_identity(pid) == start_identity
            signal.pidfd_send_signal(pidfd.fileno(), signal.SIGSTOP)
            try:
                stalled = helper["wait_for"](facts, lambda row: row["runtime"] == "LIVE_CONTROL_UNVERIFIED")
                assert stalled["gateway"] == "REACHABLE" and stalled["stop_latch"] is False
                assert re.search(r"^State:\s+T", Path(f"/proc/{pid}/status").read_text(), re.M)
                assert bootstrap()["owner_epoch"] == before["owner_epoch"] and bff.poll() is None
                code, page = panel("/")
                assert code == 200 and "Core 控制待核实" in page and "等待新的观测确认 Core 就绪" in page
                assert "确认旧进程已退出后" not in page
                assert "<button disabled>提交一次网关恢复</button>" in page
                confirm = re.search(r'name="confirmation" value="([A-Za-z0-9_-]+)"', page)[1]
                assert panel("/recover", "POST", urlencode({"confirmation": confirm}))[0] == 303
                assert "网关未满足启动条件" in panel("/")[1] and manager_read.is_file()
                assert not (state / "pending-gateway.json").exists()
                restart_id, restarting = commands("RESTART")
                assert restarting["state"] == "UNKNOWN" and restarting["error"] == "UNKNOWN_NEEDS_RECONCILIATION"
                assert receipt(restart_id)["state"] == "UNKNOWN"
                assert current_owner() == owner and bootstrap()["owner_epoch"] == before["owner_epoch"]
            finally:
                # Reverse only the signal introduced by this isolated fixture.
                signal.pidfd_send_signal(pidfd.fileno(), signal.SIGCONT)

        def owner_exited():
            try:
                return process_identity(pid) != start_identity
            except (OSError, ValueError):
                return True

        def live_control():
            try:
                return request(home, {"operation": "view", "view": "status"}, timeout=1)["ok"] is True
            except (OSError, CoreError):
                return False

        helper["wait_for"](lambda: owner_exited() or live_control(), bool, timeout=20)
        time.sleep(5.2)  # Observe at least one original Supervisor monitor interval.
        observed = bootstrap()["data"]["host"]
        assert observed["stop_latch"] and fixture["pending"](home) == schedule
        assert receipt(restart_id)["state"] == "UNKNOWN"
        if owner_exited():
            assert not observed["runtime_active"]
            start_id, recovered = commands("START")
            assert recovered["state"] == "VERIFIED" and receipt(start_id)["state"] == "VERIFIED"
            outcome = "ORIGINAL_DEFERRED_STOP_OBSERVED_THEN_SEPARATELY_CONFIRMED_START"
            assert current_owner() != owner and bootstrap()["owner_epoch"] > before["owner_epoch"]
        else:
            assert live_control() and observed["runtime_active"]
            assert current_owner() == owner and observed["owner_epoch"] == before["owner_epoch"]
            outcome = "SAME_OWNER_RESPONDED_NO_ADDITIONAL_HOST_OPERATION"
        after = bootstrap()
        assert bff.poll() is None
        assert receipt(restart_id)["state"] == "UNKNOWN"
        helper["wait_for"](facts, lambda row: row["gateway"] == "REACHABLE" and row["runtime"] == "READY")
        assert "Core 控制待核实" not in panel("/")[1]

        key = "synthetic.stall.chat"
        status, result, _ = gateway("messages", "POST", {
            "text": "先不聊这个话题", "privacy_class": "PROJECT", "client_request_id": key,
            "idempotency_key": key, "expected_revision": after["revision"], "run_generation": after["run_generation"],
            "owner_epoch": after["owner_epoch"]})
        assert status == 200 and result["data"]["state"] == "VERIFIED"
        assert result["data"]["result"]["text"] == "这个话题先停在这里。"
        assert result["data"]["result"]["external_delivery"] is False and receipt(key)["state"] == "VERIFIED"
        assert fixture["pending"](home) == schedule

    return {
        "core_runtime_commit": source, "maintenance_sha256": hashlib.sha256(maintenance.read_bytes()).hexdigest(),
        "independent_mtls_observation": {"gateway": "REACHABLE", "runtime": "LIVE_CONTROL_UNVERIFIED"},
        "process_stall": "ACTUAL_OWNED_CORE_SIGSTOP", "authenticated_original_gateway_200_during_stall": True,
        "gateway_recovery_disabled_in_view": True, "stale_submit_refused": True, "gateway_start_attempts": 0,
        "unit_status": "READ_ONLY_FIXTURE_REPORTS_FAILED", "original_restart_while_stalled": "UNKNOWN_NO_REPLAY",
        "after_fixture_thaw": outcome, "earlier_restart_receipt": "STILL_UNKNOWN",
        "same_subject_lineage_and_pending_schedule": True,
        "original_authenticated_chat": "VERIFIED_OFFLINE_REPLY", "model_calls": 0,
        "browser_or_target_host": "NOT_RUN_THIS_SCOPE",
    }


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) > 4 and sys.argv[1] == "--panel-child":
        serve_fixture_panel()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--bundle", required=True, type=Path)
        parser.add_argument("--work", required=True, type=Path)
        parser.add_argument("--maintenance", type=Path, default=MAINTAIN)
        args = parser.parse_args()
        print(json.dumps(run(args.bundle.resolve(strict=True), args.maintenance.resolve(strict=True),
                             args.work.absolute()), indent=2))
