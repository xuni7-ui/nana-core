"""Read-only maintenance check over a fresh portable Core and fixed standalone payload."""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

TOOLS = Path(__file__).resolve().parent
CORE = "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24"
MAINTENANCE_SHA256 = "ec5234ee3a97d15391ede88e9a28d75cd699396b786ba89377aaf8cfa2765ce4"
STALE_PAYLOAD_SHA256 = "c1e063ef1b5532e28daa1fb1e18e5a7af6a588eceafbd39400aef917521c4b30"
BINDING = {"unit": "fixture-only-nana-gateway.service", "port": 18765, "host": "fixture.test", "tls": False}


BROWSER = r"""
import assert from "node:assert/strict";
import {createInterface} from "node:readline";
import {pathToFileURL} from "node:url";
const settings = JSON.parse(process.argv[1]);
const {chromium} = await import(pathToFileURL(settings.playwright).href);
const browser = await chromium.launch({executablePath: "/usr/bin/chromium",
  args: ["--no-sandbox", "--no-proxy-server", "--ignore-certificate-errors-spki-list=" + settings.spki]});
try {
  const context = await browser.newContext({
    viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true,
    clientCertificates: [{origin: settings.origin, certPath: settings.operatorCert, keyPath: settings.operatorKey}],
  });
  await context.route("**/*", route => route.request().method() === "GET" &&
    new URL(route.request().url()).origin === settings.origin ? route.continue() : route.abort());
  const page = await context.newPage();
  for await (const line of createInterface({input: process.stdin, crlfDelay: Infinity})) {
    assert.equal(line, "read");
    const response = page.url() === "about:blank" ? await page.goto(settings.origin) : await page.reload();
    assert.equal(response.status(), 200);
    await page.getByRole("heading", {name: "Nana 独立维护", exact: true}).waitFor();
    const body = await page.locator("body").innerText();
    console.log(JSON.stringify({http: response.status(), ready: body.includes("Core 已就绪"),
      expired: body.includes("观测已过期，当前状态待核实"),
      controlUnverified: body.includes("Core 控制待核实"),
      leaseExpired: body.includes("原运行租约已过期"),
      exited: body.includes("Core 进程已停"),
      operatorGuidance: body.includes("获准操作者按原宿主的启动流程处理"),
      sample: body.match(/(?:本次服务最近采样|最后完成采样) · ([^\n]+)/)?.[1],
      historicalReceipt: body.includes("历史恢复回执"),
      receipt: await page.locator("#recovery-receipt").innerText(),
      recoveryDisabled: await page.getByRole("button", {name: "提交一次网关恢复"}).isDisabled(),
      suggestsChat: body.includes("可在原 Nana Space 试发一条消息")}));
  }
} finally {
  await browser.close();
}
"""


def observe_expired_lease(owner, home, status, wait_for, read_page):
    from nana_core.contracts import CoreError
    from nana_core.life.cloud import health
    from nana_core.life.control import request
    from nana_core.life.live_api.supervisor import process_identity

    child = owner.child
    owner_identity = process_identity(child.pid)
    initial_owner = owner.status()
    initial = read_page(status())
    assert initial["ready"]
    with os.fdopen(os.pidfd_open(child.pid), "rb") as pid:
        signal.pidfd_send_signal(pid.fileno(), signal.SIGSTOP)
        try:
            runtime = wait_for(lambda: health(home)["runtime"],
                lambda row: row.get("heartbeat_freshness") == "STALE", timeout=38)
            assert runtime["process_alive"] and runtime["lease"]["state"] == "ACTIVE"
            assert not runtime["runtime_active"] and process_identity(child.pid) == owner_identity
            during = owner.status()
            assert during["owner_managed"] and not during["process_ready"]
            assert not during["stop_latch"] and during["owner_epoch"] == initial_owner["owner_epoch"]
            try:
                request(home, {"operation": "view", "view": "status"}, timeout=1)
            except CoreError as exc:
                assert exc.code == "CLOUD_RUNTIME_NOT_CURRENT"
            else:
                raise AssertionError("expired owner unexpectedly accepted the control probe")
            last_observation = status()["observed_at"]
            stalled = wait_for(status, lambda row: row["runtime"] == "LIVE_LEASE_EXPIRED"
                or (row["runtime"] == "LIVE_NOT_READY" and row["observed_at"] != last_observation))
            stalled_page = read_page(stalled)
            assert not stalled_page["ready"] and not stalled_page["suggestsChat"]
        finally:
            resumed_at = time.monotonic()
            signal.pidfd_send_signal(pid.fileno(), signal.SIGCONT)

    exit_code = child.wait(timeout=20)
    assert exit_code == 2
    exited = wait_for(status, lambda row: row["runtime"] == "STOPPED_OR_CRASHED")
    exited_page = read_page(exited)
    assert exited_page["exited"] and not exited_page["ready"] and not exited_page["suggestsChat"]
    time.sleep(max(0, 35 - (time.monotonic() - resumed_at)))
    after = owner.status()
    runtime = health(home)["runtime"]
    assert owner.child is child and not runtime["process_alive"] and not after["process_ready"]
    assert after["owner_epoch"] == initial_owner["owner_epoch"] and not after["stop_latch"]
    assert status()["runtime"] == "STOPPED_OR_CRASHED"
    return {
        "viewport_width": 390,
        "same_tab_and_receipt_in_all_three_reads": True,
        "while_lease_expired": {
            "process_alive": True, "lease_state": "ACTIVE", "heartbeat_freshness": "STALE",
            "supervisor_state": during["supervisor_state"], "supervisor_process_ready": False,
            "original_control": "CLOUD_RUNTIME_NOT_CURRENT", "panel_runtime": stalled["runtime"],
            "page": stalled_page,
        },
        "after_sigcont": {
            "old_process_exit_code": exit_code, "remaining_process_alive": runtime["process_alive"],
            "lease_state": runtime["lease"]["state"], "supervisor_state": after["supervisor_state"],
            "supervisor_process_ready": False, "stop_latch": after["stop_latch"],
            "ready_within_35_seconds_observed": False,
            "panel_runtime": exited["runtime"], "page": exited_page,
        },
        "automatic_supervisor_monitor_started": False,
        "host_operations_during_observation": 0,
    }


def observe_stall(*, owner, home, state, certs, port, playwright, status, wait_for, attempt_id, lease_test=False):
    from nana_core.contracts import CoreError
    from nana_core.life.control import request
    from nana_core.life.live_api.supervisor import process_identity

    settings = {"origin": f"https://127.0.0.1:{port}", "playwright": str(playwright), **certs}
    with subprocess.Popen(["node", "--input-type=module", "-e", BROWSER, json.dumps(settings)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                          env={**os.environ, "NODE_EXTRA_CA_CERTS": certs["ca"]}) as browser:
        def read_page(facts):
            browser.stdin.write("read\n")
            browser.stdin.flush()
            output = browser.stdout.readline()
            assert output, "browser exited before reading the original maintenance page"
            page = json.loads(output)
            assert page.pop("receipt") == attempt_id and page["historicalReceipt"]
            assert page["recoveryDisabled"]
            assert page["sample"] == facts["observed_at"]
            return page

        try:
            if lease_test:
                return observe_expired_lease(owner, home, status, wait_for, read_page)
            baseline = status()
            initial = read_page(baseline)
            assert initial["ready"] and not initial["expired"]
            child = owner.child
            identity = process_identity(child.pid)
            with (state / "incidents.lock").open("rb") as ledger_lock, os.fdopen(os.pidfd_open(child.pid), "rb") as pid:
                signal.pidfd_send_signal(pid.fileno(), signal.SIGSTOP)
                try:
                    try:
                        request(home, {"operation": "view", "view": "status"}, timeout=1)
                    except CoreError as exc:
                        assert exc.code == "CLOUD_COMPLETION_UNKNOWN_NO_RETRY"
                    else:
                        raise AssertionError("the stopped owner's original probe unexpectedly answered")
                    assert child.poll() is None and process_identity(child.pid) == identity
                    # Finish this wait within the original Core owner's 30-second lease.
                    fresh_stall = wait_for(status, lambda row: row["runtime"] == "LIVE_CONTROL_UNVERIFIED", timeout=20)
                    control = read_page(fresh_stall)
                    assert fresh_stall["gateway"] == "REACHABLE" and not fresh_stall.get("observation_stale")
                    assert control["controlUnverified"] and not control["ready"] and not control["suggestsChat"]
                    # Delay publication of the next transition, not the Core heartbeat.
                    fcntl.flock(ledger_lock, fcntl.LOCK_EX)
                finally:
                    signal.pidfd_send_signal(pid.fileno(), signal.SIGCONT)

                assert request(home, {"operation": "view", "view": "status"}, timeout=5)["ok"] is True
                assert process_identity(child.pid) == identity
                aged = wait_for(status, lambda row: row.get("observation_stale") is True, timeout=60)
                unavailable = read_page(aged)
                assert aged["observed_at"] == fresh_stall["observed_at"]
                assert aged["runtime"] == aged["domains"]["S4"] == "UNKNOWN"
                assert unavailable["expired"] and not unavailable["ready"] and not unavailable["suggestsChat"]

            fresh = wait_for(status, lambda row: row["runtime"] == "READY")
            recovered = read_page(fresh)
            assert recovered["ready"] and not recovered["expired"] and not recovered["controlUnverified"]
            assert datetime.fromisoformat(fresh["observed_at"]) > datetime.fromisoformat(fresh_stall["observed_at"])
            assert owner.child == child and process_identity(child.pid) == identity
        finally:
            browser.stdin.close()
        assert browser.wait(timeout=10) == 0
    return {"viewport_width": 390, "registered_browser_https_get": 200, "real_owner_control_timeout": True,
            "control_unverified_during_core_stall": control, "expired_while_real_audit_lock_held": unavailable,
            "ready_after_same_owner_resumed": recovered, "same_os_process": True,
            "same_tab_and_receipt_in_all_four_reads": True,
            "host_operations_during_observation": 0}


def run(bundle, maintenance, original_receipt, playwright=None, lease_sha256=None):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    assert json.loads((bundle / "runtime.json").read_text())["source_commit"] == CORE
    expected_sha256 = lease_sha256 or (STALE_PAYLOAD_SHA256 if playwright else MAINTENANCE_SHA256)
    assert hashlib.sha256(maintenance.read_bytes()).hexdigest() == expected_sha256
    if playwright and original_receipt is None:
        raise ValueError("THE_STALL_PROBE_REQUIRES_THE_PRIOR_ISOLATED_RECEIPT")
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

        def bootstrap(expect_ready=True):
            status_code, envelope, _ = topology["http"](BINDING["port"], "/api/nana-space/v2/bootstrap", headers={
                "Host": BINDING["host"], "Cookie": f"{server.COOKIE}={token}",
            })
            assert status_code == 200 and envelope["subject_id"] == subject and envelope["lineage_binding"] == lineage
            current = envelope["data"]["host"]
            assert current["process_ready"] is expect_ready and current["owner_managed"]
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
        if playwright:
            outcome = observe_stall(owner=owner, home=home, state=state, certs=certs, port=port,
                playwright=playwright, status=lambda: json.loads(get("/status")),
                wait_for=topology["wait_for"], attempt_id=attempt["attempt_id"], lease_test=bool(lease_sha256))
            assert old_receipt.read_bytes() == receipt and not (state / "pending-gateway.json").exists()
            assert bootstrap(expect_ready=not lease_sha256) == epoch
            assert {json.loads(line)["event"] for line in (state / "incidents.jsonl").read_text().splitlines()} == {
                "OBSERVATION_CHANGED"}
            return {**outcome, "core_source": CORE, "maintenance_sha256": expected_sha256,
                    "loopback_only": True, "same_subject_and_owner_epoch": True,
                    "same_receipt_bytes": True, "recovery_posts": 0, "model_calls": 0}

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
    parser.add_argument("--stall-playwright", type=Path, help="Exercise observation expiry via the installed Playwright entry")
    parser.add_argument("--lease-maintenance-sha256", help="Observe expiry of the original Core lease without auto-recovery")
    args = parser.parse_args()
    if args.lease_maintenance_sha256 and not args.stall_playwright:
        parser.error("the lease probe requires the registered browser fixture")
    playwright = args.stall_playwright.resolve(strict=True) if args.stall_playwright else None
    print(json.dumps(run(args.bundle.resolve(strict=True), args.maintenance.resolve(strict=True), args.receipt,
                         playwright, args.lease_maintenance_sha256), ensure_ascii=False, indent=2))
