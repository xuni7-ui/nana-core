"""Read-only maintenance smoke across an isolated Core stop and relaunch."""

import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import runpy
import socket
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

TOOLS = Path(__file__).resolve().parent
MAINTENANCE = TOOLS.parents[1] / "packaging/portable/maintenance/maintain.py"
CORE_SOURCE = "c2681000e5f8ec6c6b5fa5aa878f5fa67761587d"
BROWSER = r"""
import assert from "node:assert/strict";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";
const settings = JSON.parse(process.argv[1]);
const { chromium } = await import(pathToFileURL(settings.playwright).href);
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
  page.setDefaultTimeout(8000);
  for await (const line of createInterface({input: process.stdin, crlfDelay: Infinity})) {
    assert.equal(line, "read");
    const response = page.url() === "about:blank" ? await page.goto(settings.origin) : await page.reload();
    assert.equal(response.status(), 200, response.ok() ? undefined : await response.text());
    const heading = page.getByRole("heading", {name: "Nana 独立维护", exact: true});
    await heading.waitFor();
    const body = await page.locator("body").innerText();
    const queue = await page.getByText("S8 公开学习队列", {exact: true}).locator("xpath=following-sibling::dd[1]").innerText();
    const s10 = await page.getByRole("row", {name: /S10/}).getByRole("cell").innerText();
    console.log(JSON.stringify({http: response.status(), queue, s10,
      stopped: body.includes("Core 进程已停"), ready: body.includes("Core 已就绪"),
      sample: body.match(/本次服务最近采样 · ([^\n]+)/)?.[1]}));
  }
} finally {
  await browser.close();
}
"""


def seed_queue(home):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.records import RecordService
    from nana_core.life.application import LifeApplication
    from nana_core.storage import uid

    job_id = uid()
    with LifeApplication(home, bootstrap_grant=False) as app:
        app.pause()
        store = app.runtime.store
        memory = MemoryService(store)
        now = store.clock.utc_now_us()
        source = memory.capture(EvidenceInput(provenance=Provenance(
            source_namespace="synthetic.maintenance-s8", source_reference=uid(),
            source_kind="DIRECT_OBSERVATION"), text="SYNTHETIC maintenance queue input",
            privacy_class="PUBLIC", observed_time_us=now))
        memory_id = memory.add(MemoryCandidate(entity_id="project-user", scope="project-work",
            memory_type=MemoryType.EPISODIC, epistemic_kind="OBSERVATION",
            text="SYNTHETIC maintenance queue input", source_evidence_id=source))
        with store.transaction("test.maintenance_learning_header") as tx:
            record_id = RecordService(store).create(tx, kind="OPEN_LEARNING", scope="project-work",
                payload={"test_only": True}, memories=(memory_id,))
            tx.put("jobs", {"job_id": job_id, "occurrence_key": uid(), "due_at_us": now, "state": "RUNNING",
                "body_json": "{}", "work_kind": "LEARNING", "record_id": record_id, "revision": 1, "cursor": 0,
                "owner_epoch": None, "updated_at_us": now})
    return job_id


def run(bundle, playwright, work):
    from nana_core.life.live_api.contracts import Binding
    from nana_core.life.live_api.supervisor import Release, Supervisor

    initialize = runpy.run_path(str(TOOLS / "installed_gateway_probe.py"))["initialize"]
    issue_certs = runpy.run_path(str(TOOLS / "maintenance_phone_probe.py"))["issue_certs"]
    tls_helpers = runpy.run_path(str(TOOLS / "maintenance_certificate_lifecycle_probe.py"))
    helpers = runpy.run_path(str(TOOLS / "maintenance_topology_probe.py"))
    home, host = work / "life", work / "host"
    host.mkdir(mode=0o700)
    identity, lineage = initialize(bundle, home)
    job_id = seed_queue(home)

    def stored_job():
        path = home / "subject/self.db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT job_id, record_id, state, revision FROM jobs WHERE job_id=?", (job_id,)).fetchone()

    original = stored_job()
    assert original and original[2] == "RUNNING"
    release = Release(release_id="installed", source_commit=CORE_SOURCE, root=str(bundle), python=sys.executable)
    supervisor = Supervisor(home, host, Binding(subject_id=identity, lineage_binding=lineage),
                            [release], active_release=release.release_id, provider_live_authorized=False)
    certs = issue_certs(work)
    context = ssl.create_default_context(cafile=certs["ca"])
    context.load_cert_chain(certs["operatorCert"], certs["operatorKey"])
    state = work / "maintenance"
    try:
        first = supervisor.start()
        assert first["process_ready"] and first["owner_managed"]
        old_owner = supervisor.child
        with socket.socket() as gateway, (work / "panel.log").open("wb") as log:
            gateway.bind(("127.0.0.1", 0))
            port = helpers["free_port"]()
            # The registered Gateway has no listener here. S10 remains unconfigured.
            panel = subprocess.Popen([sys.executable, "-B", "-I", MAINTENANCE, "serve",
                "--state", state, "--bundle", bundle, "--home", home, "--scope", "project-work",
                "--entity", "project-user", "--port", str(port), "--gateway-port", str(gateway.getsockname()[1]),
                "--operator-host", "127.0.0.1", "--operator-cert", certs["serverCert"],
                "--operator-key", certs["serverKey"], "--operator-ca", certs["ca"],
                "--operator-fingerprint", certs["fingerprint"]], cwd=work, stdout=log, stderr=log)
            try:
                def status():
                    assert panel.poll() is None
                    code, body = tls_helpers["http"](port, context)
                    assert code == 200
                    return json.loads(body)

                take = helpers["wait_for"]
                ready = take(status, lambda row: row["runtime"] == "READY", timeout=22)
                browser_args = {"origin": f"https://127.0.0.1:{port}", "playwright": str(playwright), **certs}
                with subprocess.Popen(["node", "--input-type=module", "-e", BROWSER, json.dumps(browser_args)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      env={**os.environ, "NODE_EXTRA_CA_CERTS": certs["ca"]}) as browser:
                    def read_page(facts):
                        browser.stdin.write("read\n")
                        browser.stdin.flush()
                        result = browser.stdout.readline()
                        assert result, "browser exited before reading the maintenance page"
                        page = json.loads(result)
                        assert page["sample"] == facts["observed_at"]
                        assert page["s10"] == "未配置探针" and facts["domains"]["S10"] == "NO_PROBE"
                        assert facts["domain_signals"]["public_learning_queue"]["running"] == 1
                        assert stored_job() == original
                        assert "记录标为运行中 1" in page["queue"]
                        return page

                    try:
                        initial_page = read_page(ready)
                        assert initial_page["ready"] and not initial_page["stopped"]
                        # Only the harness controls this disposable process.
                        assert supervisor.stop()["runtime_active"] is False
                        assert old_owner.poll() is not None
                        stopped = take(status, lambda row: row["runtime"] == "STOPPED_OR_CRASHED", timeout=22)
                        stopped_page = read_page(stopped)
                        assert stopped_page["stopped"] and not stopped_page["ready"]
                        assert "Core 已停，以下为保留的队列记录" in stopped_page["queue"]

                        new = supervisor.start()
                        assert new["process_ready"] and new["owner_epoch"] > first["owner_epoch"]
                        assert (new["subject_id"], new["lineage_binding"]) == (identity, lineage)
                        assert supervisor.child.pid != old_owner.pid
                        cached = status()
                        assert cached["runtime"] == "STOPPED_OR_CRASHED" and cached["observed_at"] == stopped["observed_at"]
                        cached_page = read_page(cached)
                        assert cached_page == stopped_page
                        refreshed = take(status, lambda row: row["runtime"] == "READY", timeout=22)
                        assert (datetime.fromisoformat(refreshed["observed_at"])
                                > datetime.fromisoformat(stopped["observed_at"])
                                > datetime.fromisoformat(ready["observed_at"]))
                        current_page = read_page(refreshed)
                        assert current_page["ready"] and not current_page["stopped"]
                        assert "以下为保留的队列记录" not in current_page["queue"]
                    finally:
                        browser.stdin.close()
                    assert browser.wait(timeout=10) == 0

                assert not any((state / name).exists() for name in ("pending-gateway.json", "last-gateway.json"))
                incidents = [json.loads(line)["event"] for line in (state / "incidents.jsonl").read_text().splitlines()]
                assert set(incidents) == {"OBSERVATION_CHANGED"}
                assert not refreshed["model_configured"]
            finally:
                tls_helpers["terminate_panel"](panel)
    finally:
        try:
            supervisor.stop()
        finally:
            supervisor.close()
    return {"installed_core": CORE_SOURCE, "viewport_width": 390, "access": "authorized mTLS GET",
            "initial": initial_page, "stopped": stopped_page, "after_relaunch_before_probe": cached_page,
            "after_fresh_probe": current_page, "same_core_identity": True, "same_persisted_queue_row": True,
            "same_maintenance_service_and_open_tab": True, "recovery_actions": 0, "model_calls": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--playwright", type=Path, required=True)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    assert json.loads((bundle / "runtime.json").read_text())["source_commit"] == CORE_SOURCE
    assert Path(sys.prefix).resolve() == bundle / ".venv"
    os.umask(0o077)
    sys.path.insert(0, str(bundle / "src"))
    with TemporaryDirectory(prefix="n8-") as temp:
        print(json.dumps(run(bundle, args.playwright.resolve(strict=True), Path(temp)),
                         ensure_ascii=False, indent=2))
