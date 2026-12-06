"""Isolated gateway outage rehearsal with the installed original Core and BFF.

Only the systemd service-state/activation control plane is simulated here.
No user units, system host services, real accounts or production data are used.
"""
import argparse
from contextlib import ExitStack
import errno
from http.client import HTTPConnection, HTTPException
import importlib.util
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
from threading import Thread
import time
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
UNIT = "nana-isolated-gateway.service"
ORIGIN = "https://space.test"
PASSWORD = "TEST_ONLY_NOT_A_REAL_ACCOUNT_maintenance_probe"


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def listener_bindable(port):
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                return False
            raise
    return True


def wait_for(read, predicate, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            item = read()
            if predicate(item):
                return item
        except (OSError, HTTPException):
            pass
        time.sleep(0.1)
    raise RuntimeError("ISOLATED_PROBE_TIMEOUT")


def http(port, path, method="GET", body=None, headers=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request(method, path, None if body is None else json.dumps(body), headers or {})
        response = conn.getresponse()
        return response.status, json.loads(response.read()), response.getheader("Set-Cookie")
    finally:
        conn.close()


def load_helper(bundle):
    spec = importlib.util.spec_from_file_location("nana_maintenance_rehearsal", bundle / "maintenance/maintain.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def run(bundle, work):
    if work.exists() or os.getuid() == 0:
        raise ValueError("FRESH_OWNED_NONROOT_PROBE_REQUIRED")
    work.mkdir(mode=0o700)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.contracts import CoreError
    from nana_core.life.control import request
    from nana_core.life.live_api.auth import AuthService
    from nana_core.life.live_api.contracts import Role

    initialize = runpy.run_path(str(Path(__file__).with_name("installed_gateway_probe.py")))["initialize"]
    relay_class = runpy.run_path(str(ROOT / "deployment/first-life-v2/docker/loopback_relay.py"))["FixedRelay"]
    home = work / "life"
    subject, lineage = initialize(bundle, home)
    gateway_port, panel_port = free_port(), free_port()
    host = work / "host"
    host.mkdir(mode=0o700)
    roles = (Role.READER, Role.CONVERSATION, Role.MANAGER, Role.HOST_ADMIN)
    AuthService(host / "auth.json", password=PASSWORD, roles=roles)
    revision = json.loads((bundle / "runtime.json").read_text())["source_commit"]
    config = work / "host.json"
    config.write_text(json.dumps({"home":str(home), "host_state":str(host),
        "binding":{"subject_id":subject,"lineage_binding":lineage},
        "releases":[{"release_id":"installed", "source_commit":revision, "root":str(bundle), "python":sys.executable}],
        "active_release":"installed", "public_origin":ORIGIN, "web_root":str(work / "no-web-build"),
        "port":gateway_port, "roles":[role.value for role in roles]}))
    config.chmod(0o600)
    state = work / "maintenance"
    state.mkdir(mode=0o700)
    headers = {"Host":"space.test", "Origin":ORIGIN}
    authentication = {}
    prefix = "/api/nana-space/v2/"
    start_count = 0
    current_gateway = None
    manually_stopped = False

    def api(route, method="GET", body=None):
        return http(gateway_port, prefix + route, method, body,
                    {**headers, **authentication, "Content-Type":"application/json"})

    def login():
        authentication.clear()
        status, value, cookie = api("session", "POST", {"subject_id":subject,"password":PASSWORD})
        assert status == 200
        authentication.update({"Cookie":cookie.split(";")[0],"X-Nana-CSRF":value["data"]["csrf"]})

    def host_operation(operation):
        status, current, _ = api("bootstrap")
        assert status == 200
        status, confirmed, _ = api("host/confirmations", "POST",
                                   {"operation":operation,"expected_revision":current["revision"]})
        assert status == 200
        key = operation.lower() + "." + uuid4().hex
        status, value, _ = api("host/operations", "POST", {"operation":operation,
            "confirmation_id":confirmed["data"]["confirmation_id"], "client_request_id":key,
            "idempotency_key":key, "expected_revision":current["revision"],
            "run_generation":current["run_generation"], "owner_epoch":current["owner_epoch"]})
        assert status == 200 and value["data"]["state"] == "VERIFIED"
        return key, value["data"]["result"]

    def stop_process(child):
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=10)

    with ExitStack() as cleanup:
        def start(name, argv):
            log = cleanup.enter_context((work / (name + ".log")).open("ab"))
            child = subprocess.Popen(argv, cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            cleanup.callback(stop_process, child)
            return child

        def launch_gateway():
            nonlocal current_gateway
            current_gateway = start("gateway", [sys.executable, "-B", "-I", bundle / "host_gateway.py",
                                                "--config", config])
            def ready():
                if current_gateway.poll() is not None:
                    raise RuntimeError("ORIGINAL_GATEWAY_EXITED_SEE_PRIVATE_LOG")
                return http(gateway_port, prefix + "bootstrap", headers=headers)[0] == 401
            wait_for(ready, bool)

        def stop_fixture_core():
            try:
                request(home, {"operation":"control","command":"stop"}, timeout=2)
            except (OSError, CoreError):
                pass

        cleanup.callback(stop_fixture_core)
        launch_gateway()
        login()
        original_id, original = host_operation("START")
        owner_before = json.loads((host / "supervisor.json").read_text())["owner"]
        relay = relay_class(("127.0.0.1", 0), ("127.0.0.1", gateway_port))
        cleanup.callback(relay.close)
        ingress_port = relay.address[1]
        Thread(target=relay.serve, daemon=True).start()

        start("maintenance", [sys.executable, "-B", "-I", bundle / "maintenance/maintain.py", "serve",
            "--port", str(panel_port), "--state", state, "--gateway-port", str(gateway_port),
            "--gateway-host", "space.test", "--ingress-port", str(ingress_port), "--gateway-state", host,
            "--bundle", bundle, "--home", home, "--scope", "project-work", "--entity", "project-user"])

        def panel():
            return http(panel_port, "/status")[1]
        wait_for(panel, lambda row: row["gateway"] == row["ingress"] == "REACHABLE"
                 and row["runtime"] == "READY" and row["stop_latch"] is False)
        helper = load_helper(bundle)
        args = SimpleNamespace(state=state, gateway_unit=UNIT, gateway_port=gateway_port,
                               gateway_host="space.test", gateway_tls=None)

        def simulated_systemctl(unit, verb):
            nonlocal start_count
            if unit != UNIT:
                raise AssertionError("UNREGISTERED_FIXTURE_UNIT")
            if verb == "state":
                return "active" if current_gateway.poll() is None else "inactive" if manually_stopped else "failed"
            start_count += 1
            # The fake manager accepts the start. Its completion is driven below.
            raise subprocess.TimeoutExpired("TEST_ONLY_GATEWAY_ACK", 0)

        helper.systemctl = simulated_systemctl
        relay.close()
        wait_for(panel, lambda row: row["ingress"] == "UNREACHABLE" and row["gateway"] == "REACHABLE")
        assert helper.recover(args)["state"] == "START_NOT_ADMITTED"
        assert api("bootstrap")[1]["owner_epoch"] == original["owner_epoch"]
        assert start_count == 0

        current_gateway.kill()
        current_gateway.wait(timeout=5)
        down = wait_for(panel, lambda row: row["gateway"] == "UNREACHABLE")
        assert down["runtime"] == "READY"
        receipt = helper.recover(args)
        assert receipt["state"] == "UNKNOWN"
        assert helper.recover(args)["state"] == "VERIFY_ORIGINAL_ATTEMPT"
        assert helper.recover(args, verify=True) == receipt
        rebind_blocked = not listener_bindable(gateway_port)
        # The original listener can retain TCP TIME_WAIT entries. Leave its
        # bind policy untouched and complete the already-recorded attempt once.
        wait_for(lambda: listener_bindable(gateway_port), bool, timeout=85)
        launch_gateway()
        check = helper.recover(args, verify=True)
        assert check == {"state":"GATEWAY_START_VERIFIED","attempt_id":receipt["attempt_id"]}
        assert helper.recover(args, verify=True) == check and start_count == 1
        wait_for(panel, lambda row: row["gateway"] == "REACHABLE" and row["runtime"] == "READY")
        login()
        status, saved, _ = api("receipts/" + original_id)
        assert status == 200 and saved["data"]["receipt_id"] == original_id and saved["data"]["state"] == "VERIFIED"
        assert (saved["subject_id"], saved["lineage_binding"], saved["owner_epoch"]) == (subject, lineage, original["owner_epoch"])
        assert json.loads((host / "supervisor.json").read_text())["owner"] == owner_before

        stop_id, result = host_operation("STOP")
        assert result["stop_latch"] and not result["runtime_active"]
        stop_process(current_gateway)
        manually_stopped = True
        wait_for(panel, lambda row: row["gateway"] == "UNREACHABLE" and row["runtime"] == "STOPPED_OR_CRASHED")
        assert helper.recover(args)["state"] == "START_NOT_ADMITTED"
        assert helper.recover(args, verify=True) == check and start_count == 1
        wait_for(lambda: listener_bindable(gateway_port), bool, timeout=85)
        launch_gateway()
        login()
        status, saved_stop, _ = api("receipts/" + stop_id)
        assert status == 200 and saved_stop["data"]["receipt_id"] == stop_id and saved_stop["data"]["state"] == "VERIFIED"
        time.sleep(5.2)  # Includes one original BFF monitor interval after re-opening.
        stopped = json.loads((host / "supervisor.json").read_text())
        assert stopped["stop_latch"] and stopped["last_state"] == "STOP_LATCHED"
        wait_for(panel, lambda row: row["gateway"] == "REACHABLE" and row["runtime"] == "STOPPED_OR_CRASHED"
                 and row["stop_latch"] is True)

    return {"source_commit":revision, "gateway_core_and_panel":"REAL_INSTALLED_PROCESSES",
            "ingress":"ORIGINAL_RELAY_LOOPBACK_ONLY", "systemd":"CONTROL_PLANE_SIMULATED_NO_BOOT_CLAIM",
            "ingress_only_no_restart":True, "gateway_failure_panel_survived":True,
            "gateway_recovery_attempts":start_count, "same_recovery_receipt_no_replay":True,
            "original_listener_rebind_temporarily_blocked":rebind_blocked,
            "original_start_and_stop_receipts_survived":True, "same_subject_and_core_owner":True,
            "operator_stop_persisted":True, "real_provider_calls":0, "production_changes":0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(run(args.bundle.resolve(strict=True), args.work.absolute()), indent=2))
