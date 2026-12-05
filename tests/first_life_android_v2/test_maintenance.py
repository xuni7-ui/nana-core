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
    assert projected == {"sections": ["learning"], "domain_signals": {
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
