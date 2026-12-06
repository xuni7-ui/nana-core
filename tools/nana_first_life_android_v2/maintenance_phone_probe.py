"""Isolated phone-sized rescue -> original Nana Space chat qualification."""

import argparse
import base64
from contextlib import ExitStack
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import runpy
import signal
import sqlite3
import ssl
import subprocess
import sys
from uuid import uuid4

SCRIPTS = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
UNIT = "nana-test-only-gateway.service"
PASSWORD = "TEST_ONLY_NOT_SECRET_rescue_password"
SCHEDULE = "synthetic.phone-rescue.pending"
PREFIX = "/api/nana-space/v2/"


def issue_certs(work):
    def openssl(*args, **kwargs):
        return subprocess.check_output(["openssl", *map(str, args)], stderr=subprocess.DEVNULL, **kwargs)

    def issue(name, usage, extensions):
        key = work / f"{name}.key"
        cert = work / f"{name}.pem"
        csr = work / "fixture.csr"
        cfg = work / "fixture.ext"
        cfg.write_text("extendedKeyUsage=" + usage + "\n" + extensions)
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr,
                "-subj", f"/CN={name}")
        openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial",
                "-out", cert, "-days", 1, "-extfile", cfg)
        return str(cert), str(key)

    ca, ca_key = work / "ca.pem", work / "ca.key"
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", 1, "-keyout", ca_key,
            "-out", ca, "-subj", "/CN=Owned rescue rehearsal", "-addext", "basicConstraints=critical,CA:TRUE")
    server, server_key = issue(LOOPBACK, "serverAuth", "subjectAltName=IP:127.0.0.1\n")
    client, client_key = issue("authorized", "clientAuth", "")
    sibling, sibling_key = issue("unregistered", "clientAuth", "")
    key_der = openssl("pkey", "-pubin", "-outform", "DER", input=openssl("x509", "-in", server, "-pubkey", "-noout"))
    return {"ca": str(ca), "serverCert": server, "serverKey": server_key, "operatorCert": client,
            "operatorKey": client_key, "siblingCert": sibling, "siblingKey": sibling_key,
            "fingerprint": hashlib.sha256(openssl("x509", "-in", client, "-outform", "DER")).hexdigest(),
            "spki": base64.b64encode(hashlib.sha256(key_der).digest()).decode("ascii")}


def panel_child(config_path):
    """Only the test process substitutes the registered unit and low-space signal."""
    d = json.loads(config_path.read_text())
    work = config_path.parent
    maintain = Path(d["bundle"]) / "maintenance/maintain.py"
    main = runpy.run_path(str(maintain))["main"]
    original_core = main.__globals__["core"]

    def systemctl(unit, verb):
        assert unit == UNIT
        if verb == "state":
            return (work / "unit-state").read_text()
        with (work / "unit-dispatches").open("a") as stream:
            stream.write("start\n")
        raise subprocess.TimeoutExpired("OWNED_FIXTURE_ONLY_LOST_ACK", 0)

    def core(args):
        facts = original_core(args)
        if (work / "fixture-low-space").exists():
            facts["disk_low"] = True
        return facts

    main.__globals__.update(systemctl=systemctl, core=core)
    sys.argv = [str(maintain), "serve", "--state", str(work / "maintenance"),
        "--port", str(d["panelPort"]), "--gateway-port", str(d["gatewayPort"]),
        "--gateway-host", f"{LOOPBACK}:{d['spacePort']}", "--ingress-port", str(d["spacePort"]),
        "--ingress-ca", d["ca"], "--gateway-state", str(work / "host"), "--gateway-unit", UNIT,
        "--bundle", d["bundle"], "--home", str(work / "life"), "--operator-host", LOOPBACK,
        "--operator-cert", d["serverCert"], "--operator-key", d["serverKey"],
        "--operator-ca", d["ca"], "--operator-fingerprint", d["fingerprint"]]
    main()


def add_pending(home):
    from nana_core.continuity.subject.contracts import SubjectInput
    from nana_core.life.application import LifeApplication
    from nana_core.presence.contracts import Cause, RuntimeEvent, ScheduleSpec

    with LifeApplication(home, bootstrap_grant=False) as app:
        runtime = app.runtime
        due = runtime.clock.utc_now_us() + 86_400_000_000
        item = SubjectInput(source_key=SCHEDULE, kind="WAKE", origin="SELF_WAKE", scope="project-work",
                            entity_id="project-user", observed_at_us=due, privacy_class="PROJECT")
        event = RuntimeEvent(event_type="TIME_EVENT", trigger="TIME_TRIGGER", due_at_us=due, input=item,
                             causes=(Cause(kind="CANONICAL_SELF", reference_id=runtime.identity_id),))
        runtime.scheduler.add(ScheduleSpec(dedupe_key=SCHEDULE, kind="ONE_SHOT", due_at_us=due, event=event))


def pending(home):
    with sqlite3.connect((home / "subject/self.db").as_uri() + "?mode=ro", uri=True) as db:
        return db.execute("SELECT schedule_id,state,due_at_us,occurrence FROM runtime_schedules WHERE dedupe_key=?",
                          (SCHEDULE,)).fetchone()


def run(args):
    work, bundle = args.work.absolute(), args.bundle.resolve(strict=True)
    if work.exists() or os.getuid() == 0 or not (args.web_root / "index.html").is_file():
        raise ValueError("FRESH_OWNED_NONROOT_WITH_COMPILED_WEB_REQUIRED")
    work.mkdir(mode=0o700)
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.contracts import CoreError
    from nana_core.life.control import request
    from nana_core.life.live_api.auth import AuthService
    from nana_core.life.live_api.contracts import Role

    helpers = runpy.run_path(str(SCRIPTS / "maintenance_topology_probe.py"))
    wait_for, free_port, http = (helpers[key] for key in ("wait_for", "free_port", "http"))
    initialize = runpy.run_path(str(SCRIPTS / "installed_gateway_probe.py"))["initialize"]
    home, host = work / "life", work / "host"
    host.mkdir(mode=0o700)
    subject, lineage = initialize(bundle, home)
    add_pending(home)
    original_job = pending(home)
    assert original_job and original_job[1] == "ACTIVE"
    gateway_port, panel_port, space_port = free_port(), free_port(), free_port()
    assert len({gateway_port, panel_port, space_port}) == 3
    origin = f"https://{LOOPBACK}:{space_port}"
    headers = {"Host": f"{LOOPBACK}:{space_port}", "Origin": origin, "Content-Type": "application/json"}
    source = json.loads((bundle / "runtime.json").read_text())["source_commit"]
    roles = (Role.READER, Role.CONVERSATION, Role.MANAGER, Role.HOST_ADMIN)
    AuthService(host / "auth.json", password=PASSWORD, roles=roles)
    host_path = work / "host.json"
    host_path.write_text(json.dumps({"home": str(home), "host_state": str(host), "port": gateway_port,
        "binding": {"subject_id": subject, "lineage_binding": lineage}, "public_origin": origin,
        "releases": [{"release_id": "installed", "source_commit": source, "root": str(bundle),
                      "python": sys.executable}], "active_release": "installed",
        "web_root": str(args.web_root.resolve()), "roles": [role.value for role in roles]}))
    config_path = work / "browser.json"
    config = dict(issue_certs(work), subject=subject, password=PASSWORD, bundle=str(bundle),
                  gatewayPort=gateway_port, panelPort=panel_port, spacePort=space_port,
                  chromium=str(args.chromium), playwright=str(args.playwright.resolve(strict=True)))
    config_path.write_text(json.dumps(config))
    unit = work / "unit-state"
    dispatches = work / "unit-dispatches"
    browser_command = ["node", str(SCRIPTS / "maintenance_phone_browser.mjs")]

    def browser(scenario, label=""):
        line = subprocess.check_output([*browser_command, scenario, config_path, label], cwd=work, timeout=65,
                                       env={**os.environ, "NODE_EXTRA_CA_CERTS": config["ca"]})
        return json.loads(line)

    def panel(method="GET", path="/status", credentials="operator", origin=None, body=None):
        context = ssl.create_default_context(cafile=config["ca"])
        if credentials:
            context.load_cert_chain(config[credentials + "Cert"], config[credentials + "Key"])
        conn = HTTPSConnection(LOOPBACK, panel_port, context=context, timeout=6)
        try:
            extra = {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"} if origin else {}
            conn.request(method, path, body=body, headers=extra)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def evidence():
        status, raw = panel()
        return json.loads(raw) if status == 200 else {}

    def save_session():
        headers.pop("Cookie", None)
        headers.pop("X-Nana-CSRF", None)
        status, login, cookie = api("session", "POST", {"subject_id": subject, "password": PASSWORD})
        assert status == 200
        headers.update({"Cookie": cookie.split(";")[0], "X-Nana-CSRF": login["data"]["csrf"]})

    def api(path, method="GET", body=None):
        return http(gateway_port, PREFIX + path, method, body, headers)

    def hostop(operation):
        status, current, _ = api("bootstrap")
        assert status == 200
        status, confirmation, _ = api("host/confirmations", "POST",
                                     {"operation": operation, "expected_revision": current["revision"]})
        assert status == 200
        key = operation.lower() + "." + uuid4().hex
        status, receipt, _ = api("host/operations", "POST", {
            "operation": operation, "client_request_id": key, "idempotency_key": key,
            "confirmation_id": confirmation["data"]["confirmation_id"], "expected_revision": current["revision"],
            "run_generation": current["run_generation"], "owner_epoch": current["owner_epoch"]})
        assert status == 200 and receipt["data"]["state"] == "VERIFIED", (status, receipt["data"].get("state"))
        return key

    def terminate(process):
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)

    def cleanup_core():
        try:
            request(home, {"operation": "control", "command": "stop"}, timeout=2)
        except (OSError, CoreError):
            pass

    with ExitStack() as clean:
        clean.callback(cleanup_core)

        def spawn(name, argv):
            log = clean.enter_context((work / f"{name}.log").open("ab"))
            proc = subprocess.Popen(argv, cwd=work, start_new_session=False, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=log)
            clean.callback(terminate, proc)
            return proc

        def launch_gateway():
            proc = spawn("gateway", [sys.executable, "-B", "-I", bundle / "host_gateway.py", "--config", host_path])
            def listening():
                if proc.poll() is not None:
                    raise RuntimeError("GATEWAY_EXITED_CHECK_OWNED_LOG")
                return http(gateway_port, PREFIX + "bootstrap", headers={
                    "Host": headers["Host"], "Origin": origin})[0] == 401
            wait_for(listening, bool)
            unit.write_text("active")
            return proc

        def launch_panel():
            proc = spawn("maintenance", [sys.executable, "-B", "-I", Path(__file__).resolve(), "--panel-child", config_path])
            wait_for(evidence, lambda facts: facts.get("runtime") == "READY")
            return proc

        original_gateway = launch_gateway()
        save_session()
        start_receipt = hostop("START")
        original_epoch = api("bootstrap")[1]["owner_epoch"]
        owner = json.loads((host / "supervisor.json").read_text())["owner"]
        maintenance = launch_panel()
        try:
            panel(credentials=None)
        except (OSError, ssl.SSLError):
            pass
        else:
            raise AssertionError("UNAUTHENTICATED_TLS_EXPOSED")
        assert panel(credentials="sibling")[0] == 403
        panel_origin = f"https://{LOOPBACK}:{panel_port}"
        assert panel("POST", "/recover", origin="https://foreign.test", body="confirmation=bad")[0] == 403
        assert panel("POST", "/recover", origin=panel_origin, body="confirmation=bad")[0] == 403
        assert evidence()["ingress"] == "UNREACHABLE"
        assert not browser("stale-start", "网关未满足启动条件")["receipt"]
        assert not dispatches.exists()

        original_gateway.kill()
        original_gateway.wait(timeout=5)
        unit.write_text("failed")
        wait_for(evidence, lambda facts: facts.get("gateway") == "UNREACHABLE"
                 and facts.get("runtime") == "READY")
        (work / "fixture-low-space").touch()
        assert not browser("stale-start", "磁盘空间不足或待核实")["receipt"]
        (work / "fixture-low-space").unlink()
        assert not dispatches.exists()
        wait_for(evidence, lambda facts: facts.get("disk_low") is False)
        receipt = browser("start", "恢复结果待核验")["receipt"]
        assert len(receipt) == 32
        assert browser("stale-start", "已有尝试，请查询同一回执")["receipt"] == receipt
        assert dispatches.read_text().splitlines() == ["start"]
        wait_for(lambda: helpers["listener_bindable"](gateway_port), bool, timeout=85)

        launch_gateway()
        assert browser("verify", "原网关监听已核实，聊天仍需独立确认")["receipt"] == receipt
        save_session()
        status, earlier, _ = api("receipts/" + start_receipt)
        assert status == 200 and earlier["data"]["state"] == "VERIFIED"
        assert (earlier["subject_id"], earlier["lineage_binding"], earlier["owner_epoch"]) == (
            subject, lineage, original_epoch)
        assert pending(home) == original_job

        spawn("space-proxy", [*browser_command, "relay", config_path])
        wait_for(evidence, lambda facts: facts.get("ingress") == "REACHABLE")
        chat = browser("chat")
        assert json.loads((host / "supervisor.json").read_text())["owner"] == owner
        assert pending(home) == original_job

        terminate(maintenance)
        launch_panel()
        assert browser("history")["receipt"] == receipt
        assert browser("verify", "原网关监听已核实，聊天仍需独立确认")["receipt"] == receipt
        save_session()
        hostop("STOP")
        wait_for(evidence, lambda facts: facts.get("runtime") == "STOPPED_OR_CRASHED" and facts.get("stop_latch") is True)
        assert browser("stale-start", "网关未满足启动条件")["receipt"] == receipt
        assert dispatches.read_text().splitlines() == ["start"]

    return {"source_commit": source, "mobile_viewport": 390, "same_host_https_mtls": True,
            "no_client_cert_rejected": True, "other_client_cert_rejected": True, "origin_and_confirmation_rejected": True,
            "real_gateway_exit_and_original_core": True, "synthetic_unit_manager_and_disk_signal": True,
            "ingress_only_and_operator_stop_no_start": True, "gateway_start_count": 1, "same_receipt_after_restart": True,
            "incident_history_after_restart": True, "subject_lineage_owner_and_pending_schedule_preserved": True,
            "original_space_chat": chat, "model_calls": 0, "production_changes": 0}


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "--panel-child":
        panel_child(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        for name in ("bundle", "web-root", "work", "chromium", "playwright"):
            parser.add_argument("--" + name, required=True, type=Path)
        print(json.dumps(run(parser.parse_args()), indent=2))
