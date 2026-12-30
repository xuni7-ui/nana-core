"""Actual owned subprocess lifecycle and original single-writer fence."""

import importlib.util
import subprocess
import sys
from pathlib import Path
import pytest
from nana_core.life.live_api.contracts import ApiError, Binding, Realm
from nana_core.life.live_api.supervisor import Supervisor, Release, existing_identity
from nana_core.life.live_api.ledger import OperationLedger
from nana_core.life.live_api.contracts import Completion

ROOT = Path(__file__).resolve().parents[2]


def owned(tmp_path):
    spec = importlib.util.spec_from_file_location("owned_v1_setup", ROOT / "apps/nana-space/gateway/dev_instance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    home = tmp_path / "home"
    module.initialize(home)
    identity, lineage, unknown = existing_identity(home)
    binding = Binding(subject_id=identity, lineage_binding=lineage)
    release = Release(
        release_id="qualified",
        root=str(ROOT),
        python=sys.executable,
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
    )
    return home, binding, release


def cleanup(supervisor):
    try:
        supervisor.stop()
    finally:
        if supervisor.child and supervisor.child.poll() is None:
            supervisor.child.kill()
            supervisor.child.wait(timeout=5)
        supervisor.close()


def test_actual_start_pause_stop_restart_and_sigkill(tmp_path):
    home, binding, release = owned(tmp_path)
    s = Supervisor(home, tmp_path / "host", binding, [release], active_release="qualified")
    try:
        first = s.start()
        assert first["process_ready"] and first["owner_managed"]
        with pytest.raises(ApiError, match="CORE_ALREADY_OWNED"):
            s.start()
        from nana_core.life.control import request

        capability=request(home,{'operation':'view','view':'status'})['result']['conversation_continuation']
        assert capability=={'schema_version':1,'max_pending':1,'retained_coalescing':False,'enabled':True}
        assert request(home, {"operation": "control", "command": "pause"})["ok"]
        assert request(home, {"operation": "control", "command": "resume"})["ok"]
        stopped = s.stop()
        assert stopped["stop_latch"] and not stopped["runtime_active"]
        second = s.start()
        assert second["owner_epoch"] > first["owner_epoch"] and second["subject_id"] == binding.subject_id
        s.child.kill()
        s.child.wait(timeout=5)
        recovered = s.monitor_once()
        assert recovered["process_ready"] and recovered["owner_epoch"] > second["owner_epoch"]
        assert recovered["subject_id"] == binding.subject_id and recovered["lineage_binding"] == binding.lineage_binding
        s.stop()
        assert not s.monitor_once()["runtime_active"]
    finally:
        cleanup(s)


@pytest.mark.parametrize('peer', [None, False, True])
def test_managed_readiness_requires_current_control_peer(tmp_path, monkeypatch, peer):
    home, binding, release = owned(tmp_path)
    s = Supervisor(home, tmp_path/'host', binding, [release], active_release='qualified')
    raw = {'runtime': {'runtime_active': True, 'lease': {}}, 'process_ready': True,
           'control_ready': peer, 'storage_status': 'OBSERVING', 'disk_pressure': 'AVAILABLE'}
    monkeypatch.setattr('nana_core.life.live_api.supervisor.health', lambda unused: raw)
    try:
        assert s.status()['process_ready'] is (peer is True)
    finally:
        s.close()


def test_wrong_identity_and_production_activation_rejected(tmp_path):
    home, binding, release = owned(tmp_path)
    with pytest.raises(ApiError, match="INVALID_IDENTITY"):
        Supervisor(
            home,
            tmp_path / "wrong",
            binding.model_copy(update={"subject_id": "not-that-subject"}),
            [release],
            active_release="qualified",
        )
    with pytest.raises(ApiError, match="PRODUCTION_ACTIVATION_REQUIRED"):
        Supervisor(
            home,
            tmp_path / "prod",
            binding.model_copy(update={"realm": Realm.PRODUCTION}),
            [release],
            active_release="qualified",
        )
    s = Supervisor(home, tmp_path / "valid", binding, [release], active_release="qualified")
    try:
        with pytest.raises(ApiError, match="SUPERVISOR_ALREADY_OWNED"):
            Supervisor(home, tmp_path / "valid", binding, [release], active_release="qualified")
    finally:
        s.close()


def test_durable_unknown_receipt_never_replays_and_never_keeps_wording(tmp_path):
    path = tmp_path / "ops.json"
    l = OperationLedger(path)
    payload = {"text": "SYNTHETIC PROJECT BODY NOT HOST STATE"}
    l.reserve("key", "device.a", payload, "MESSAGE", 0, "request")
    l.transition("key", Completion.RUNNING, dispatched=True)
    assert payload["text"] not in path.read_text()
    reopened = OperationLedger(path)
    receipt = reopened.prior("key", "device.a", payload)
    assert receipt.state == Completion.UNKNOWN and receipt.no_retry and receipt.dispatch_happened
    with pytest.raises(ApiError, match="IDEMPOTENCY_COLLISION"):
        reopened.prior("key", "device.a", {"text": "different"})
    with pytest.raises(ApiError, match="RECEIPT_NOT_FOUND"):
        reopened.read("key", "device.b")


def test_status_releases_the_read_snapshot_on_return(tmp_path, monkeypatch):
    import sqlite3
    from nana_core.presence.cli import status

    home, _, _ = owned(tmp_path)
    connect = sqlite3.connect
    readers = []

    def track(*args, **kwargs):
        db = connect(*args, **kwargs)
        readers.append(db)
        return db

    monkeypatch.setattr(sqlite3, 'connect', track)
    status(home / 'subject/self.db')
    reader, = readers
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        reader.execute('SELECT 1')


def test_controlled_release_switch_and_stop_latch_survives_reopen(tmp_path):
    home, binding, release = owned(tmp_path)
    next_release = release.model_copy(update={"release_id": "next-qualified"})
    supervisor = Supervisor(
        home, tmp_path / "host", binding, [release, next_release], active_release=release.release_id
    )
    try:
        first = supervisor.start()
        after = supervisor.change_release(next_release.release_id)
        assert after["subject_id"] == first["subject_id"] and after["owner_epoch"] > first["owner_epoch"]
        assert after["release_id"] == next_release.release_id
        old = supervisor.change_release(release.release_id, rollback=True)
        assert old["lineage_binding"] == first["lineage_binding"]
        supervisor.stop()
    finally:
        cleanup(supervisor)
    reopened = Supervisor(home, tmp_path / "host", binding, [release, next_release], active_release=release.release_id)
    try:
        assert reopened.status()["stop_latch"] and not reopened.monitor_once()["runtime_active"]
    finally:
        reopened.close()


def test_release_rechecks_outstanding_work_after_owner_stops(tmp_path, monkeypatch):
    home, binding, release = owned(tmp_path)
    candidate = release.model_copy(update={'release_id': 'candidate'})
    supervisor = Supervisor(home, tmp_path/'host', binding, [release, candidate], active_release=release.release_id)
    try:
        checks = iter((0, 1))
        monkeypatch.setattr(supervisor, 'verify_binding', lambda: next(checks))
        stopped = []
        monkeypatch.setattr(supervisor, 'stop', lambda: stopped.append(True))
        with pytest.raises(ApiError, match='PENDING_UNKNOWN_REQUIRES_REVIEW'):
            supervisor.change_release('candidate')
        assert stopped == [True]
        assert supervisor.state.read()['active_release'] == release.release_id
    finally:
        supervisor.close()


@pytest.mark.parametrize('compact', (False, True))
def test_release_rejects_legacy_writer_for_active_cold_layout_before_stopping(tmp_path, monkeypatch, compact):
    import json
    from nana_core.actions import OperatorAuthority
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.cold_history import ColdHistoryService
    from nana_core.life.application import LifeApplication
    from nana_core.life.memory_notes import save

    home, binding, release = owned(tmp_path)
    legacy = tmp_path / 'legacy'
    entry = legacy / 'src/nana_core/life/__main__.py'
    entry.parent.mkdir(parents=True)
    entry.touch()
    manifest = {'source_commit': '1' * 40, 'active_cold_contract': 1 if compact else 0}
    (legacy / 'runtime.json').write_text(json.dumps(manifest))
    older = release.model_copy(update={'release_id': 'legacy', 'root': str(legacy), 'source_commit': '1' * 40})
    with LifeApplication(home) as app:
        mid = save(app, text='SYNTHETIC original retained note', privacy='PROJECT',
                   request_id='release.cold-layout')['memory_id']
    authority = OperatorAuthority()
    with ContinuityStore(home / 'subject/self.db', schema_target=13) as store:
        history = ColdHistoryService(store, authority)
        archive = tmp_path / 'archive' / 'cold.db'
        detach = history.detach_compact_main_bodies if compact else history.detach_main_bodies
        if not compact:
            history.create(archive, authority=authority)
        detach(archive, (mid,), scopes=('project-work',), privacy_classes=('PROJECT',),
               entity_ids=('project-user',), authority=authority)
    supervisor = Supervisor(home, tmp_path / 'host', binding, [release, older], active_release=release.release_id)
    stopped = []
    monkeypatch.setattr(supervisor, 'stop', lambda: stopped.append(True))
    try:
        supervisor._require_memory_ingress_contract(release)
        with pytest.raises(ApiError, match='INCOMPATIBLE_ACTIVE_COLD_LAYOUT'):
            supervisor.change_release(older.release_id, rollback=True)
        assert not stopped and supervisor.state.read()['active_release'] == release.release_id
    finally:
        supervisor.close()


@pytest.mark.parametrize('location', ['schedule', 'queue', 'late-schedule', 'retired'])
def test_release_preserves_pending_method_until_a_compatible_owner_can_read_it(tmp_path, monkeypatch, location):
    from nana_core.continuity.subject.contracts import SubjectInput
    from nana_core.life.application import LifeApplication
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import Cause, RuntimeEvent, ScheduleSpec

    home, binding, release = owned(tmp_path)
    legacy_root = tmp_path / 'legacy'
    old_source = legacy_root / 'src/nana_core/continuity/subject/contracts.py'
    old_source.parent.mkdir(parents=True)
    old_source.write_text('class SubjectInput(DTO):\n    private_thought_ref: str | None = None\n')
    life_root = legacy_root / 'src/nana_core/life'
    life_root.mkdir()
    (life_root / '__main__.py').touch()
    (legacy_root / 'runtime.json').write_text('{"source_commit":"' + '1' * 40 + '"}')
    old = release.model_copy(update={'release_id': 'legacy', 'root': str(legacy_root), 'source_commit': '1' * 40})
    supervisor = Supervisor(home, tmp_path/'host', binding, [release, old], active_release=release.release_id)

    def persist_method():
        clock = VirtualClock()
        with LifeApplication(home, clock=clock) as app:
            runtime = app.runtime
            due = clock.utc_now_us() + 10_000_000
            event = RuntimeEvent(
                event_type='TIME_EVENT', trigger='TIME_TRIGGER', due_at_us=due,
                causes=(Cause(kind='CANONICAL_SELF', reference_id=runtime.identity_id),),
                input=SubjectInput(
                    source_key='synthetic.release.pending-method', kind='WAKE', origin='SELF_WAKE',
                    scope=runtime.config.scopes[0], entity_id=runtime.config.entity_id,
                    observed_at_us=clock.utc_now_us(), privacy_class='PROJECT',
                    task_class='interaction.method.consider', communication_method_record_id='synthetic.method',
                ),
            )
            if location == 'queue':
                runtime.submit(event)
                return
            schedule = runtime.scheduler.add(ScheduleSpec(
                dedupe_key=event.input.source_key, kind='ONE_SHOT', due_at_us=due, event=event,
            ))
            if location == 'retired':
                runtime.scheduler.cancel(schedule)

    stopped = []
    def stop():
        stopped.append(True)
        if location == 'late-schedule':
            persist_method()

    monkeypatch.setattr(supervisor, 'stop', stop)
    monkeypatch.setattr(supervisor, 'start', lambda: supervisor.state.read()['active_release'])
    try:
        if location != 'late-schedule':
            persist_method()
        if location == 'retired':
            assert supervisor.change_release(old.release_id, rollback=True) == old.release_id
            assert stopped == [True]
        else:
            with pytest.raises(ApiError, match='INCOMPATIBLE_PENDING_METHOD_CONTRACT'):
                supervisor.change_release(old.release_id, rollback=True)
            assert stopped == ([True] if location == 'late-schedule' else [])
            assert supervisor.state.read()['active_release'] == release.release_id
            if location != 'late-schedule':
                assert supervisor.change_release(release.release_id) == release.release_id
                assert stopped == [True]
    finally:
        supervisor.close()


def test_manual_start_cannot_bypass_outstanding_work(tmp_path, monkeypatch):
    home, binding, release = owned(tmp_path)
    supervisor = Supervisor(home, tmp_path/'host', binding, [release], active_release=release.release_id)
    try:
        monkeypatch.setattr(supervisor, 'verify_binding', lambda: 1)
        monkeypatch.setattr(supervisor, 'status', lambda: {'runtime_active': False})
        with pytest.raises(ApiError, match='PENDING_UNKNOWN_REQUIRES_REVIEW'):
            supervisor.start()
        assert supervisor.child is None
    finally:
        supervisor.close()
