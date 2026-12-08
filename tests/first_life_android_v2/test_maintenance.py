"""Independent maintenance reuses probes and never grants model control."""
from contextlib import closing
from http.client import HTTPConnection
import importlib.util
import json
from pathlib import Path
import subprocess
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def maintenance():
    path = Path(__file__).resolve().parents[2] / "packaging/portable/maintenance/maintain.py"
    spec = importlib.util.spec_from_file_location("nana_maintenance", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def options(**overrides):
    return SimpleNamespace(**{"model": None, "gateway_state": None, "ingress_port": None,
                              "ingress_tls": None, "gateway_port": 18765, "gateway_host":"space.test",
                              "gateway_tls": None, **overrides})


def test_unreachable_core_does_not_report_all_domains_down(maintenance, monkeypatch):
    args = options()
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    monkeypatch.setattr(maintenance, "core", lambda _: {"runtime": "STOPPED_OR_CRASHED", "sections": ["skills"]})
    value = maintenance.snapshot(args)
    assert value["domains"]["S4"] == "STOPPED_OR_CRASHED"
    assert value["domains"]["S9"] == "PUBLIC_EVIDENCE_SEEN"
    assert value["domains"]["S8"] == "NO_PUBLIC_EVIDENCE"
    assert value["domains"]["S10"] == "NO_PROBE"


def test_stop_latch_and_release_record_do_not_claim_runtime_health(maintenance, monkeypatch, tmp_path):
    args = options(gateway_state=tmp_path)
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    monkeypatch.setattr(maintenance, "core", lambda _: {})
    record = tmp_path / "supervisor.json"
    record.write_text(json.dumps({"schema_version": 1, "active_release": "installed", "stop_latch": True}))
    facts = maintenance.snapshot(args)
    assert facts["stop_latch"] is True
    assert facts["domains"]["S4"] == "UNKNOWN"
    assert facts["domains"]["S10"] == "RELEASE_SELECTION_SEEN"
    assert "原宿主要求保持停机" not in maintenance.page(facts)
    monkeypatch.setattr(maintenance, "core", lambda _: {"runtime": "STOPPED_OR_CRASHED"})
    stopped = maintenance.page(maintenance.snapshot(args))
    assert "Core <strong>进程已停，原宿主要求保持停机</strong>" in stopped
    assert "请核对原宿主 STOP 回执" in stopped
    record.write_text(json.dumps({"schema_version": 1, "active_release": "installed", "stop_latch": False}))
    unexpected = maintenance.page(maintenance.snapshot(args))
    assert "Core <strong>进程已停，原因待核实</strong>" in unexpected
    assert "原宿主要求保持停机" not in unexpected
    record.write_text(json.dumps({"schema_version": 2, "active_release": "installed", "stop_latch": False}))
    facts = maintenance.snapshot(args)
    assert facts["stop_latch"] is None
    assert facts["domains"]["S10"] == "UNKNOWN"


def test_exited_owner_start_guidance_requires_current_host_evidence(maintenance):
    facts = {"gateway": "REACHABLE", "ingress": "REACHABLE", "runtime": "LIVE_LEASE_EXPIRED",
             "disk_low": False, "stop_latch": False, "model_configured": False,
             "domains": dict.fromkeys(maintenance.DOMAINS, "UNKNOWN")}
    guide = "获准操作者按原宿主的启动流程处理"
    expired = maintenance.page(facts)
    assert "进程仍在，但原运行租约已过期" in expired
    assert guide not in expired
    facts["runtime"] = "STOPPED_OR_CRASHED"
    assert guide in maintenance.page(facts)
    for missing_or_blocked in ({"stop_latch": True}, {"stop_latch": None}, {"disk_low": True},
                               {"disk_low": None}, {"gateway": "UNKNOWN"}, {"runtime": "READY"}):
        assert guide not in maintenance.page({**facts, **missing_or_blocked})


def test_unverified_core_control_waits_for_current_evidence_before_chat_or_start(maintenance, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    facts = {"gateway": "REACHABLE", "ingress": "REACHABLE", "runtime": "LIVE_CONTROL_UNVERIFIED",
             "disk_low": False, "model_configured": False,
             "domains": dict.fromkeys(maintenance.DOMAINS, "UNKNOWN")}
    for stop in (True, False, None):
        current = {**facts, "stop_latch": stop}
        panel = maintenance.recovery_panel(args, "fixture-confirmation", None, current)
        view = maintenance.page(current, recovery=panel)
        assert "等待新的观测确认 Core 就绪" in view
        assert ("原宿主要求保持停机，请核对原 STOP 回执" in view) == (stop is True)
        assert "确认旧进程已退出后" not in view
        assert "可在原 Nana Space 试发一条消息" not in view
        assert "<button disabled>提交一次网关恢复</button>" in view


def test_inspector_placeholders_and_ids_do_not_become_maintenance_evidence(maintenance):
    from nana_core.life.inspector import InspectorItem

    placeholder = InspectorItem(category="COVERAGE", reference="none", state="UNKNOWN")
    public_attempt = InspectorItem(category="COGNITION_ATTEMPT", reference="private-marker-attempt-id",
                                   state="FAILED", record_id="private-marker-record-id", as_of_us=1_765_000_000_000_000)
    public_lesson = InspectorItem(category="METHOD_LESSON", reference="private-marker-lesson-id",
                                  state="ACTIVE", record_id="private-marker-lesson-record")
    action = InspectorItem(category="ACTION", reference="private-marker-action-id", state="UNKNOWN")
    count = InspectorItem(category="ACTION_COUNT", reference="2", state="UNKNOWN")
    view = SimpleNamespace(sections={"world": (placeholder,), "skills": (placeholder,),
                                     "learning": (placeholder,), "unknown": (placeholder,)})
    assert maintenance.project_inspector(view) == {"sections": [], "domain_signals": {
        "last_public_cognition": None, "last_public_cognition_at_us": None,
        "local_unknown_actions": 0, "active_public_lessons_observed": 0}}
    view.sections.update(provider=(public_attempt,), learning=(public_lesson,), authority=(action,), unknown=(count,))
    projected = maintenance.project_inspector(view)
    assert projected == {"sections": ["learning", "provider"], "domain_signals": {
        "last_public_cognition": "FAILED", "last_public_cognition_at_us": public_attempt.as_of_us,
        "local_unknown_actions": 2, "active_public_lessons_observed": 1}}
    assert "private-marker" not in str(projected)


@pytest.mark.parametrize(("s5", "request_state", "expected"), (
    ("UNKNOWN", None, "探针未返回数据，当前无法核实"),
    ("NO_PUBLIC_EVIDENCE", None, "本次公开观测窗口未发现认知请求"),
    ("PUBLIC_EVIDENCE_SEEN", "STALE", "历史请求记录 · 记录状态为已过期"),
    ("PUBLIC_EVIDENCE_SEEN", "FAILED", "历史请求记录 · 记录状态为已失败"),
))
def test_s5_page_distinguishes_missing_empty_and_historical_request_state(
        maintenance, s5, request_state, expected):
    facts = {
        "gateway": "UNREACHABLE", "runtime": "STOPPED_OR_CRASHED", "disk_low": None,
        "model_configured": True, "model_runtime": "SERVICE_UNVERIFIED",
        "domains": {**dict.fromkeys(maintenance.DOMAINS, "UNKNOWN"), "S5": s5},
        "domain_signals": {
            "last_public_cognition": request_state,
            "last_public_cognition_at_us": 1_765_000_000_000_000 if request_state else None,
        },
    }
    result = maintenance.page(facts)
    detail = result.split("<dt>S5 最近公开认知请求</dt><dd>", 1)[1].split("</dd>", 1)[0]
    assert detail.split(" · 创建于 ", 1)[0] == expected
    assert ("创建于" in detail) is (request_state is not None)
    assert "本地模型服务不可用或待核实" in result
    assert "连接被拒绝" in result


def test_s5_and_s6_show_persisted_evidence_as_historical_when_control_is_unverified(maintenance, monkeypatch):
    args = options()
    monkeypatch.setattr(maintenance, "gateway", lambda _: "REACHABLE")
    observed = {"runtime": "READY", "sections": ["provider", "decisions"],
                "domain_signals": {"last_public_cognition": "CALLING"}}
    monkeypatch.setattr(maintenance, "core", lambda _: observed)
    for runtime, expected in (("READY", "有公开观测证据"),
                              ("LIVE_CONTROL_UNVERIFIED", "当前待核实 · 仅有历史公开记录"),
                              ("UNKNOWN", "待核实")):
        observed["runtime"] = runtime
        if runtime == "UNKNOWN":
            observed.clear()
        page = maintenance.page(maintenance.snapshot(args))
        for title in ("S5 · 世界感知", "S6 · 判断与计划"):
            assert f"<th>{title}</th><td>{expected}</td>" in page
        assert ("历史请求记录 · 记录状态为调用中" in page) == (runtime == "LIVE_CONTROL_UNVERIFIED")


def test_stopped_core_distinguishes_stored_learning_queue_from_live_work(maintenance, monkeypatch, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    receipt = {"attempt_id": "a" * 32, "binding": maintenance.recovery_binding(args)}
    saved = tmp_path / "last-gateway.json"
    saved.write_text(json.dumps(receipt))
    original_receipt = saved.read_bytes()
    monkeypatch.setattr(maintenance, "gateway", lambda _: "REACHABLE")
    systemctl = Mock(side_effect=AssertionError("read-only status must not dispatch recovery"))
    model_request = Mock(side_effect=AssertionError("the page requires no model request"))
    monkeypatch.setattr(maintenance, "request", model_request)
    monkeypatch.setattr(maintenance, "systemctl", systemctl)

    queue = {**dict.fromkeys(maintenance.LEARNING_QUEUE_LABELS, 0), "state": "OBSERVED", "running": 1}
    observed = {"runtime": "STOPPED_OR_CRASHED", "disk_low": False, "sections": [],
                "domain_signals": {"public_learning_queue": queue}}
    monkeypatch.setattr(maintenance, "core", lambda _: observed)

    def render():
        facts = maintenance.snapshot(args)
        panel = maintenance.recovery_panel(args, "fixture-confirmation", None, facts)
        return facts, maintenance.page(facts, recovery=panel)

    facts, page = render()
    assert facts["domain_signals"]["public_learning_queue"] == queue
    assert facts["domains"]["S8"] == "PUBLIC_EVIDENCE_SEEN"
    assert facts["domains"]["S10"] == "NO_PROBE"
    assert "历史恢复回执" in page and receipt["attempt_id"] in page
    assert "进程已停，原因待核实" in page
    assert "可在原 Nana Space 试发一条消息" not in page
    assert "Core 已停，以下为保留的队列记录" in page
    assert "记录标为运行中 1" in page

    observed["runtime"] = "UNKNOWN"
    _, page = render()
    assert "Core 运行待核实，以下为队列记录" in page
    assert "记录标为运行中 1" in page

    observed.clear()
    facts, page = render()
    assert facts["domains"]["S8"] == "UNKNOWN"
    assert "学习队列探针未返回数据，当前无法核实" in page
    assert "记录标为运行中" not in page
    assert saved.read_bytes() == original_receipt
    assert not (tmp_path / "pending-gateway.json").exists()
    systemctl.assert_not_called()
    model_request.assert_not_called()



def test_recovery_receipt_remains_visible_if_audit_history_cannot_be_read(maintenance, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    receipt_id = "a" * 32
    saved = tmp_path / "last-gateway.json"
    original = json.dumps({"attempt_id": receipt_id, "binding": maintenance.recovery_binding(args)})
    saved.write_text(original)
    (tmp_path / "incidents.previous.jsonl").mkdir()
    facts = {"gateway": "REACHABLE", "ingress": "REACHABLE", "runtime": "READY", "stop_latch": False, "disk_low": False}

    page = maintenance.recovery_panel(args, "test-confirmation", None, facts)

    assert "历史恢复回执" in page and receipt_id in page
    assert "近期事故记录暂时无法读取，历史确认时间待核实。" in page
    assert "可在原 Nana Space 试发一条消息" not in page
    facts["gateway"] = "UNREACHABLE"
    assert '<button disabled>提交一次网关恢复</button>' in maintenance.recovery_panel(args, "test-confirmation", None, facts)
    assert saved.read_text() == original


def test_maintenance_entry_expires_a_stalled_sample_without_losing_original_receipt(
        maintenance, monkeypatch, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service", ingress_port=18766,
                   operator_tls=None, operator_host="127.0.0.1", listen="127.0.0.1", port=0)
    receipt_id = "a" * 32
    receipt_file = tmp_path / "last-gateway.json"
    original_receipt = json.dumps({"attempt_id": receipt_id, "binding": maintenance.recovery_binding(args)})
    receipt_file.write_text(original_receipt)
    clock = [100.]
    monkeypatch.setattr(maintenance, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    live = {"gateway": "REACHABLE", "ingress": "REACHABLE", "runtime": "READY", "stop_latch": False,
            "disk_low": False, "model_configured": False, "model_runtime": "NOT_CONFIGURED",
            "domains": {**dict.fromkeys(maintenance.DOMAINS, "UNKNOWN"),
                        "S4": "READY", "S8": "PUBLIC_EVIDENCE_SEEN", "S10": "NO_PROBE"},
            "domain_signals": {"active_public_lessons_observed": 1}}
    sampled = Event()
    stalled = Event()
    released = Event()

    def controlled_snapshot(_):
        if sampled.is_set():
            stalled.set()
            assert released.wait(timeout=5)
        sampled.set()
        return live

    monkeypatch.setattr(maintenance, "snapshot", controlled_snapshot)
    monkeypatch.setattr(maintenance, "SAMPLE_INTERVAL_SECONDS", .02)
    manager = Mock(side_effect=AssertionError("read-only status must not dispatch recovery"))
    monkeypatch.setattr(maintenance, "systemctl", manager)
    listening = Event()
    server_factory = maintenance.MaintenanceHTTPServer
    servers = []

    def bound_server(address, handler, tls):
        server = server_factory(address, handler, tls)
        args.port = server.server_port
        servers.append(server)
        listening.set()
        return server

    monkeypatch.setattr(maintenance, "MaintenanceHTTPServer", bound_server)
    worker = Thread(target=maintenance.serve, args=(args,), daemon=True)
    worker.start()
    try:
        assert listening.wait(3)
        host = "127.0.0.1:0"
        assert stalled.wait(timeout=3)
        status, current = maintenance.request(args.port, "/status", host=host)
        assert status == 200 and current["runtime"] == "READY"
        history_file = tmp_path / "incidents.jsonl"
        original_history = history_file.read_bytes()

        clock[0] += 46
        status, expired = maintenance.request(args.port, "/status", host=host)
        assert status == 200 and expired["runtime"] == "UNKNOWN"
        assert expired["observed_at"] == current["observed_at"]
        assert expired["observation_stale"] is True
        assert expired["domains"]["S8"] == "UNKNOWN" and expired["domains"]["S10"] == "NO_PROBE"
        assert "active_public_lessons_observed" not in expired["domain_signals"]
        with closing(HTTPConnection("127.0.0.1", args.port, timeout=2)) as connection:
            connection.request("GET", "/", headers={"Host": host})
            response = connection.getresponse()
            assert response.status == 200
            page = response.read().decode()
            assert "观测已过期，当前状态待核实" in page and current["observed_at"] in page
        panel = maintenance.recovery_panel(args, "fixture-confirmation", None, expired)
        assert "历史恢复回执" in panel and receipt_id in panel
        assert "可在原 Nana Space 试发一条消息" not in panel
        assert '<button disabled>提交一次网关恢复</button>' in panel
        assert receipt_file.read_text() == original_receipt and history_file.read_bytes() == original_history
        released.set()
        deadline = monotonic() + 3
        while monotonic() < deadline:
            status, current = maintenance.request(args.port, "/status", host=host)
            if current["runtime"] == "READY":
                break
            sleep(.01)
        assert status == 200 and current["runtime"] == "READY"
        assert not current.get("observation_stale")
        manager.assert_not_called()
    finally:
        released.set()
        if servers:
            servers[0].shutdown()
        worker.join(timeout=3)
    assert not worker.is_alive()


def test_status_reads_only_model_inventory_and_analysis_is_explicit(maintenance, monkeypatch):
    args = options(model="local-maintenance:latest", model_port=11435)
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    monkeypatch.setattr(maintenance, "core", lambda _: {})
    request = Mock(side_effect=[(200, {"models": [{"name": args.model}]}),
                                (200, {"done": True, "response": "SYNTHETIC local advice"})])
    monkeypatch.setattr(maintenance, "request", request)
    facts = maintenance.snapshot(args)
    request.assert_called_once_with(11435, "/api/tags")
    assert facts["model_runtime"] == "READY_TO_LOAD"
    assert maintenance.analyze(args, facts)["state"] == "ADVISORY_ONLY"
    assert request.call_args.args == (11435, "/api/generate")



def test_maintenance_advice_names_its_original_sample(maintenance):
    facts = {
        "gateway": "RESPONDED_UNVERIFIED", "runtime": "UNKNOWN", "disk_low": None,
        "domains": dict.fromkeys(maintenance.DOMAINS, "UNKNOWN"), "model_configured": True,
        "observed_at": "2026-12-07T19:45:15+00:00",
    }
    previous = "2026-12-07T19:45:00+00:00"
    result = {"advice": "SYNTHETIC", "observed_at": previous}
    current = maintenance.page(facts, {**result, "observed_at": facts["observed_at"]})
    historical = maintenance.page(facts, result)
    assert "已有更新采样" not in current
    assert f"模型分析依据的采样 · {previous}" in historical
    assert "已有更新采样，请以上方当前观测为准。" in historical
    assert f"本次服务最近采样 · {facts['observed_at']}" in historical
    assert "模型分析开始时尚无采样" in maintenance.page(facts, {"state": "MODEL_UNAVAILABLE"})
    assert 'id="advice-observation"' not in maintenance.page(facts)


def test_learning_queue_reads_due_jobs_and_excludes_withdrawn_or_nonpublic_work(maintenance, tmp_path, monkeypatch):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.records import RecordService
    from nana_core.life.application import LifeApplication
    from nana_core.storage import uid
    from .test_supervisor import owned

    home, _, _ = owned(tmp_path)
    scope = "project-work"
    with LifeApplication(home, bootstrap_grant=False) as app:
        store = app.runtime.store
        memory = MemoryService(store)
        records = RecordService(store)
        now = store.clock.utc_now_us()

        def add(state, due_at, privacy="PUBLIC", work_kind="LEARNING"):
            source = memory.capture(EvidenceInput(provenance=Provenance(
                source_namespace="synthetic.maint-learning", source_reference=uid(),
                source_kind="DIRECT_OBSERVATION"), text="TEST_ONLY_LEARNING_SOURCE", privacy_class=privacy,
                observed_time_us=now))
            mid = memory.add(MemoryCandidate(entity_id="project-user", scope=scope, memory_type=MemoryType.EPISODIC,
                epistemic_kind="OBSERVATION", text="TEST_ONLY_LEARNING_SOURCE", source_evidence_id=source))
            with store.transaction("test.maintenance_learning_header") as tx:
                record = records.create(tx, kind="OPEN_LEARNING", scope=scope, payload={"test_only": True}, memories=(mid,))
                tx.put("jobs", {"job_id":uid(), "occurrence_key":uid(), "due_at_us":due_at, "state":state,
                    "body_json":"{}", "work_kind":work_kind, "record_id":record, "revision":1, "cursor":0,
                    "owner_epoch":None, "updated_at_us":now})
            return mid

        withdrawn = add("WAITING", now - 1)
        add("WAITING", now + 86_400_000_000)
        add("PAUSED", now - 1)
        add("UNKNOWN", now - 1)
        add("RUNNING", now - 1, privacy="PROJECT")
        add("WAITING", now - 1, work_kind="MEMORY_REVIEW")
        expected = {"state":"OBSERVED", "due":1, "scheduled":1, "running":0, "paused":1, "blocked":0, "unknown":1}
        assert maintenance.learning_queue(home, scope) == expected
        args = options()
        monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
        monkeypatch.setattr(maintenance, "core", lambda _: {"sections": [],
                            "domain_signals":{"public_learning_queue":maintenance.learning_queue(home, scope)}})
        assert maintenance.snapshot(args)["domains"]["S8"] == "PUBLIC_EVIDENCE_SEEN"
        app.forget(withdrawn)
        assert maintenance.learning_queue(home, scope) == {**expected, "due":0}


def test_gateway_start_requires_exact_failed_unit_and_refused_connection(maintenance, monkeypatch, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    systemctl = Mock(return_value="inactive")
    monkeypatch.setattr(maintenance, "systemctl", systemctl)
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    assert maintenance.recover(args)["state"] == "START_NOT_ADMITTED"
    systemctl.assert_called_once_with(args.gateway_unit, "state")
    systemctl.reset_mock()
    systemctl.return_value = "failed"
    monkeypatch.setattr(maintenance, "gateway", lambda _: "RESPONDED_UNVERIFIED")
    assert maintenance.recover(args)["state"] == "START_NOT_ADMITTED"
    systemctl.assert_called_once_with(args.gateway_unit, "state")


def test_uncertain_gateway_start_is_verified_without_replay(maintenance, monkeypatch, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    data = {"unit": "failed", "gateway": "UNREACHABLE", "starts": 0}

    def systemctl(unit, verb):
        assert unit == args.gateway_unit
        if verb == "state":
            return data["unit"]
        data["starts"] += 1
        raise subprocess.TimeoutExpired(unit, 12)

    monkeypatch.setattr(maintenance, "systemctl", systemctl)
    monkeypatch.setattr(maintenance, "gateway", lambda _: data["gateway"])
    result = maintenance.recover(args)
    assert result["state"] == "UNKNOWN"
    assert maintenance.recover(args) == {"state": "VERIFY_ORIGINAL_ATTEMPT"}
    data.update(unit="active", gateway="REACHABLE")
    wrong_listener = options(state=tmp_path, gateway_unit=args.gateway_unit, gateway_port=19765)
    assert maintenance.recover(wrong_listener, verify=True)["state"] == "RECOVERY_BINDING_UNVERIFIED"
    assert maintenance.recover(args, verify=True) == {
        "state": "GATEWAY_START_VERIFIED", "attempt_id": result["attempt_id"]
    }
    data.update(unit="inactive", gateway="UNREACHABLE")
    assert maintenance.recover(args, verify=True) == {
        "state": "GATEWAY_START_VERIFIED", "attempt_id": result["attempt_id"]
    }
    assert data["starts"] == 1


def test_ingress_observation_never_admits_a_gateway_start(maintenance, monkeypatch, tmp_path):
    args = options(ingress_port=18766, state=tmp_path, gateway_unit="nana-gateway.service")
    probe = Mock(side_effect=lambda port, _host, _tls: "UNREACHABLE" if port == args.ingress_port else "REACHABLE")
    ctl = Mock(return_value="active")
    monkeypatch.setattr(maintenance, "probe_gateway_transport", probe)
    monkeypatch.setattr(maintenance, "core", lambda _: {})
    monkeypatch.setattr(maintenance, "systemctl", ctl)
    facts = maintenance.snapshot(args)
    assert (facts["gateway"], facts["ingress"]) == ("REACHABLE", "UNREACHABLE")
    assert maintenance.recover(args)["state"] == "START_NOT_ADMITTED"
    ctl.assert_called_once_with(args.gateway_unit, "state")


def test_maintenance_points_to_refused_ingress_only_with_current_core_and_gateway(maintenance, tmp_path):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    facts = {"gateway": "REACHABLE", "ingress": "UNREACHABLE", "runtime": "READY",
             "stop_latch": False, "disk_low": False}
    guidance = "本机入口代理连接被拒绝，请先检查入口代理。"
    panel = maintenance.recovery_panel(args, "fixture-confirmation", None, facts)
    assert guidance in panel
    assert "可在原 Nana Space 试发一条消息" not in panel
    assert "<button disabled>提交一次网关恢复</button>" in panel
    for uncertain in ({"runtime": "UNKNOWN"}, {"stop_latch": True}, {"ingress": "NO_PROBE"}):
        assert guidance not in maintenance.recovery_panel(args, "fixture-confirmation", None, {**facts, **uncertain})


@pytest.mark.parametrize(("stop", "runtime", "disk", "expected"), (
    (True, "STOPPED_OR_CRASHED", False, "OPERATOR_STOP_ENABLED"),
    (False, "READY", True, "DISK_PROTECTION"),
    (False, "READY", None, "DISK_PROTECTION"),
    (None, "READY", False, "CORE_NOT_VERIFIED"),
    (False, "LIVE_CONTROL_UNVERIFIED", False, "CORE_NOT_VERIFIED"),
))
def test_phone_start_keeps_original_failed_unit_idle_when_safety_facts_block(
        maintenance, monkeypatch, tmp_path, stop, runtime, disk, expected):
    args = options(state=tmp_path, gateway_unit="nana-gateway.service")
    manager = Mock(return_value="failed")
    monkeypatch.setattr(maintenance, "systemctl", manager)
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    monkeypatch.setattr(maintenance, "core", lambda _: {"runtime": runtime, "disk_low": disk})
    monkeypatch.setattr(maintenance, "supervisor_observation", lambda _: ("UNKNOWN", stop))
    assert maintenance.recover(args, admission=maintenance.phone_start_guard) == {"state": expected}
    manager.assert_called_once_with(args.gateway_unit, "state")
    assert not (tmp_path / "pending-gateway.json").exists()
