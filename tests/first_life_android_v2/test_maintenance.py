"""Independent maintenance reuses probes and never grants model control."""
import importlib.util
from pathlib import Path
import subprocess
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


def test_unreachable_core_does_not_report_all_domains_down(maintenance, monkeypatch):
    args = SimpleNamespace(model=None, gateway_state=None)
    monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
    monkeypatch.setattr(maintenance, "core", lambda _: {"runtime": "STOPPED_OR_CRASHED", "sections": ["skills"]})
    value = maintenance.snapshot(args)
    assert value["domains"]["S4"] == "STOPPED_OR_CRASHED"
    assert value["domains"]["S9"] == "PUBLIC_EVIDENCE_SEEN"
    assert value["domains"]["S8"] == "NO_PUBLIC_EVIDENCE"
    assert value["domains"]["S10"] == "NO_PROBE"


def test_inspector_placeholders_and_ids_do_not_become_maintenance_evidence(maintenance):
    from nana_core.life.inspector import InspectorItem

    placeholder = InspectorItem(category="COVERAGE", reference="none", state="UNKNOWN")
    public_attempt = InspectorItem(category="COGNITION_ATTEMPT", reference="private-marker-attempt-id",
                                   state="FAILED", record_id="private-marker-record-id")
    public_lesson = InspectorItem(category="METHOD_LESSON", reference="private-marker-lesson-id",
                                  state="ACTIVE", record_id="private-marker-lesson-record")
    action = InspectorItem(category="ACTION", reference="private-marker-action-id", state="UNKNOWN")
    count = InspectorItem(category="ACTION_COUNT", reference="2", state="UNKNOWN")
    view = SimpleNamespace(sections={"world": (placeholder,), "skills": (placeholder,),
                                     "learning": (placeholder,), "unknown": (placeholder,)})
    assert maintenance.project_inspector(view) == {"sections": [], "domain_signals": {
        "last_public_cognition": None, "local_unknown_actions": 0, "active_public_lessons_observed": 0}}
    view.sections.update(provider=(public_attempt,), learning=(public_lesson,), authority=(action,), unknown=(count,))
    projected = maintenance.project_inspector(view)
    assert projected == {"sections": ["learning", "provider"], "domain_signals": {
        "last_public_cognition": "FAILED", "local_unknown_actions": 2, "active_public_lessons_observed": 1}}
    assert "private-marker" not in str(projected)


def test_status_reads_only_model_inventory_and_analysis_is_explicit(maintenance, monkeypatch):
    args = SimpleNamespace(model="local-maintenance:latest", model_port=11435, gateway_state=None)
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
        args = SimpleNamespace(model=None, gateway_state=None)
        monkeypatch.setattr(maintenance, "gateway", lambda _: "UNREACHABLE")
        monkeypatch.setattr(maintenance, "core", lambda _: {"sections": [],
                            "domain_signals":{"public_learning_queue":maintenance.learning_queue(home, scope)}})
        assert maintenance.snapshot(args)["domains"]["S8"] == "PUBLIC_EVIDENCE_SEEN"
        app.forget(withdrawn)
        assert maintenance.learning_queue(home, scope) == {**expected, "due":0}


def test_gateway_start_requires_exact_failed_unit_and_refused_connection(maintenance, monkeypatch, tmp_path):
    args = SimpleNamespace(state=tmp_path, gateway_unit="nana-gateway.service")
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
    args = SimpleNamespace(state=tmp_path, gateway_unit="nana-gateway.service")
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
    assert maintenance.recover(args, verify=True) == {
        "state": "GATEWAY_START_VERIFIED", "attempt_id": result["attempt_id"]
    }
    assert data["starts"] == 1
