"""Original managed backup readback and actual file compaction, DEV only."""
from pathlib import Path
import json,sqlite3
from contextlib import closing
import pytest
from nana_core.actions import OperatorAuthority
from nana_core.contracts import CoreError
from nana_core.continuity.cold_history import ColdHistoryService
from nana_core.continuity.memory import MemoryService
from .test_dream_recall import source


def test_managed_cold_readback_compacts_only_copy_keeps_source_and_original_withdrawal(app,tmp_path):
    mid=source(app,'cold-source','SYNTHETIC source at an old event time, no private history')
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    source_events=list(app.runtime.store.db.execute('SELECT event_id,data_json FROM events ORDER BY seq'))
    result=service.create(tmp_path/'cold'/'history.sqlite',authority=app.runtime.authority)
    assert result['file_bytes']<result['initial_file_bytes'] and result['removed_rebuildable_indexes']
    assert not result['main_history_evicted']
    view=service.open(result['path'],scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    recalled=view.memory(mid)
    assert recalled['text'].startswith('SYNTHETIC source') and recalled['current_authority']=='LIVE_STORE'
    assert recalled['event_time_us']==11 and recalled['event_cutoff']==result['cutoff']
    assert list(app.runtime.store.db.execute('SELECT event_id,data_json FROM events ORDER BY seq'))==source_events
    with closing(sqlite3.connect(result['path'],isolation_level=None)) as db:
        assert db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()[0]=='true'
        assert not db.execute('PRAGMA foreign_key_check').fetchone()
    app.forget(mid)
    with pytest.raises(CoreError,match='SOURCE_UNAVAILABLE'):view.memory(mid)
    with closing(sqlite3.connect(result['path'],isolation_level=None)) as db:
        assert db.execute('SELECT lifecycle FROM memories WHERE memory_id=?',(mid,)).fetchone()[0]=='DELETED'
        assert not db.execute("SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),'SYNTHETIC source at an old event time')>0").fetchone()
    with pytest.raises(CoreError,match='CHANGED_RECREATE'):service.open(result['path'],scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))


def test_cold_view_checks_current_scope_correction_and_tamper(app,tmp_path):
    mid=source(app,'cold-first','SYNTHETIC old fact',predicate_key='cold.fact')
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    result=service.create(tmp_path/'archive'/'self.sqlite',authority=app.runtime.authority)
    kwargs=dict(scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    view=service.open(result['path'],**kwargs)
    denied=service.open(result['path'],scopes=('other',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    with pytest.raises(CoreError,match='SOURCE_UNAVAILABLE'):denied.memory(mid)
    source(app,'cold-new','SYNTHETIC corrected fact',predicate_key='cold.fact',correction_of=mid)
    with pytest.raises(CoreError,match='SOURCE_UNAVAILABLE'):view.memory(mid)
    path=Path(result['path'])
    with closing(sqlite3.connect(path,isolation_level=None)) as db:db.execute("UPDATE artifacts SET payload=? WHERE artifact_id=?",(b'SYNTHETIC tamper',app.runtime.store.one('memories',mid)['payload_artifact_id']))
    with pytest.raises(CoreError,match='CHANGED_RECREATE'):service.open(path,**kwargs)


def test_cold_body_can_use_a_new_live_confidence_without_resealing(app,tmp_path):
    mid=source(app,'cold-confidence','SYNTHETIC unchanged source text',predicate_key='cold.confidence')
    store,authority=app.runtime.store,app.runtime.authority
    service=ColdHistoryService(store,authority)
    sealed=service.create(tmp_path/'cold'/'confidence.sqlite',authority=authority)
    kwargs=dict(scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    view=service.open(sealed['path'],**kwargs)
    original=view.memory(mid)
    app.clock.advance(1_000_000)
    MemoryService(store,authority).assess_confidence(mid,0.35,authority)
    for reader in (view,service.open(sealed['path'],**kwargs)):
        current=reader.memory(mid)
        assert current['text']==original['text'] and current['confidence']==0.35
        assert current['updated_at_us']>original['updated_at_us']
        assert current['source_evidence_id']==original['source_evidence_id']
        assert current['payload_artifact_id']==original['payload_artifact_id']
    source(app,'cold-confidence-correction','SYNTHETIC corrected source text',
           predicate_key='cold.confidence',correction_of=mid)
    with pytest.raises(CoreError,match='COLD_HISTORY_SOURCE_UNAVAILABLE'):
        view.memory(mid)


def test_rehydrate_review_copy_recovers_physically_evicted_bodies_and_replays(app, tmp_path, record_property):
    from nana_core.continuity import ContinuityStore

    first = source(app, 'relocation-first', 'SYNTHETIC relocation alpha ' + 'a' * 32768)
    second = source(app, 'relocation-second', 'SYNTHETIC relocation beta ' + 'b' * 32768)
    private = source(app, 'relocation-private', 'SYNTHETIC restricted source', privacy='PERSONAL')
    live, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'history.sqlite', authority=authority)['path'])
    review = tmp_path / 'review' / 'self.sqlite'
    live.backup(review)
    original_allocation = review.stat().st_blocks * 512
    with closing(sqlite3.connect(review, isolation_level=None)) as raw:
        raw.execute('PRAGMA secure_delete=ON')
        raw.executemany(
            'UPDATE artifacts SET payload=NULL WHERE artifact_id=(SELECT payload_artifact_id FROM memories WHERE memory_id=?)',
            ((first,), (second,)),
        )
        raw.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        raw.execute('VACUUM')
        raw.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    evicted_allocation = review.stat().st_blocks * 512
    assert evicted_allocation < original_allocation
    record_property('original_review_allocated', original_allocation)
    record_property('review_allocated_without_bodies', evicted_allocation)
    replay = tmp_path / 'replay' / 'self.sqlite'
    allowed = dict(scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))
    with ContinuityStore(review, app.clock, schema_target=13) as copy:
        original_events = copy.all('events')
        memory = MemoryService(copy)
        with pytest.raises(CoreError, match='EVIDENCE_UNAVAILABLE'):
            memory.read(first)
        with pytest.raises(CoreError, match='COLD_HISTORY_SOURCE_UNAVAILABLE'):
            service.rehydrate(archive, copy, (first, private), authority=authority, **allowed)
        with pytest.raises(CoreError, match='EVIDENCE_UNAVAILABLE'):
            memory.read(first)
        second_artifact = copy.one('memories', second)['payload_artifact_id']
        checksum = copy.db.execute('SELECT sha256 FROM artifacts WHERE artifact_id=?', (second_artifact,)).fetchone()[0]
        copy.db.execute('UPDATE artifacts SET sha256=? WHERE artifact_id=?', ('f' * 64, second_artifact))
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            service.rehydrate(archive, copy, (first, second), authority=authority, **allowed)
        with pytest.raises(CoreError, match='EVIDENCE_UNAVAILABLE'):
            memory.read(first)
        copy.db.execute('UPDATE artifacts SET sha256=? WHERE artifact_id=?', (checksum, second_artifact))
        assert service.rehydrate(archive, copy, (first, second), authority=authority, **allowed) == 2
        assert service.rehydrate(archive, copy, (first, second), authority=authority, **allowed) == 0
        for memory_id in (first, second):
            assert memory.read(memory_id) == MemoryService(live).read(memory_id)
        assert copy.all('events') == original_events
        copy.replay(replay)
    record_property('review_allocated_with_bodies', review.stat().st_blocks * 512)
    with ContinuityStore(replay, app.clock, schema_target=13) as restored:
        assert MemoryService(restored).read(first) == MemoryService(live).read(first)
        assert restored.one('core_meta', 'recovery_quarantine')['value_json'] == 'true'
        assert restored.db.execute('SELECT count(*) FROM memory_terms WHERE memory_id=?', (first,)).fetchone()[0] > 0

    app.forget(first)
    for path in (archive, review, replay):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute(
                'SELECT a.payload,a.completeness FROM artifacts a JOIN memories m '
                'ON m.payload_artifact_id=a.artifact_id WHERE m.memory_id=?', (first,)
            ).fetchone() == (None, 'UNAVAILABLE')


def test_rehydrate_never_reinstates_a_source_withdrawn_after_the_archive_read(app, tmp_path, monkeypatch):
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.cold_history import ColdHistoryView

    memory_id = source(app, 'late-withdrawal', 'SYNTHETIC restricted by new withdrawal')
    live, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'history.sqlite', authority=authority)['path'])
    review = tmp_path / 'review' / 'self.sqlite'
    live.backup(review)
    original_read = ColdHistoryView.memory

    def read_then_withdraw(view, expected_id):
        remembered = original_read(view, expected_id)
        app.forget(expected_id)
        return remembered

    monkeypatch.setattr(ColdHistoryView, 'memory', read_then_withdraw)
    with ContinuityStore(review, app.clock, schema_target=13) as copy:
        with pytest.raises(CoreError, match='COLD_HISTORY_SOURCE_CHANGED'):
            service.rehydrate(archive, copy, (memory_id,), authority=authority,
                              scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))
        with pytest.raises(CoreError, match='MEMORY_UNAVAILABLE'):
            MemoryService(copy).read(memory_id)
        artifact_id = copy.one('memories', memory_id)['payload_artifact_id']
        assert copy.db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifact_id,)).fetchone()[0] is None


def test_detached_notes_survive_reopening_exact_recall_backup_replay_and_withdrawal(app, tmp_path, record_property):
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.context import search_saved_notes
    from nana_core.life.memory_notes import save
    from nana_core.presence.authority import RuntimeLease

    live, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(live, authority)

    def save_notes(indices):
        return tuple(save(app, text='SYNTHETIC sakura ' + chr(0x4E00 + i) * 1900, privacy='PROJECT',
                          request_id=f'detached.note.{i}')['memory_id'] for i in indices)

    early = save_notes(range(4))
    older = Path(service.create(tmp_path / 'cold' / 'older.db', authority=authority)['path'])
    later = save_notes(range(4, 8))
    newer = Path(service.create(tmp_path / 'cold' / 'newer.db', authority=authority)['path'])
    ids = early + later
    artifact_id = live.one('memories', ids[0])['payload_artifact_id']
    review, copy_path, replay_path = (tmp_path / 'copies' / name for name in ('review.db', 'backup.db', 'replay.db'))
    live.backup(review)
    allowed = dict(scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))
    query = {**allowed, 'terms': ('sakura',), 'limit': 4}
    with ContinuityStore(review, app.clock, schema_target=13) as target:
        rows = target.all('events')
        expected = MemoryService(target).literal_notes(**query)
        target.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        before = review.stat().st_blocks * 512
        assert service.detach_review_bodies(older, target, early, authority=authority, **allowed) == len(early)
        assert service.detach_review_bodies(newer, target, later, authority=authority, **allowed) == len(later)
        assert service.detach_review_bodies(newer, target, later, authority=authority, **allowed) == 0
        assert target.db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifact_id,)).fetchone()[0] is None
        assert target.all('events') == rows
        target.db.execute('VACUUM')
        target.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        after = review.stat().st_blocks * 512
        assert after < before
        record_property('review_allocated_before_detach', before)
        record_property('review_allocated_after_detach', after)
    with ContinuityStore(review, app.clock, schema_target=13) as reopened:
        with pytest.raises(CoreError, match='RUNTIME_RESTORE_QUARANTINED'):
            RuntimeLease(reopened, app.runtime.config).acquire()
        memory = MemoryService(reopened)
        memory.rebuild_index()
        assert memory.read(ids[0]) == MemoryService(live).read(ids[0])
        assert memory.read(ids[-1]) == MemoryService(live).read(ids[-1])
        assert memory.literal_notes(**query) == expected
        assert memory.literal_notes(**{**query, 'terms': ('sa',)}) == expected
        assert search_saved_notes(reopened, authority, 'project-user', ('project-work',), ('PROJECT',), ('sakura',)) == (
            expected, (), None,
        )
        assert not memory.literal_notes(**{**query, 'privacy_classes': ('PUBLIC',)})
        reopened.backup(copy_path)
        reopened.replay(replay_path)
        assert service.rehydrate(newer, reopened, (ids[-1],), authority=authority, **allowed) == 1
        restored_artifact = reopened.one('memories', ids[-1])['payload_artifact_id']
        assert not reopened.one('core_meta', 'storage.cold-body.' + restored_artifact)
    for path in (copy_path, replay_path):
        with ContinuityStore(path, app.clock, schema_target=13) as restored:
            assert restored.db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifact_id,)).fetchone()[0]
            assert not restored.db.execute("SELECT 1 FROM core_meta WHERE key GLOB 'storage.cold-body.*'").fetchone()
            assert MemoryService(restored).read(ids[0]) == MemoryService(live).read(ids[0])
            assert MemoryService(restored).read(ids[-1]) == MemoryService(live).read(ids[-1])
    app.forget(ids[0])
    with ContinuityStore(review, app.clock, schema_target=13) as reopened:
        with pytest.raises(CoreError, match='MEMORY_UNAVAILABLE'):
            MemoryService(reopened).read(ids[0])
        assert not reopened.one('core_meta', 'storage.cold-body.' + artifact_id)
        assert MemoryService(reopened).read(ids[1]) == MemoryService(live).read(ids[1])
    for archive in (older, newer):
        with closing(sqlite3.connect(archive)) as db:
            assert db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifact_id,)).fetchone() == (None,)


def test_detached_body_corruption_fails_normal_and_exact_note_reads(app, tmp_path):
    from nana_core.continuity import ContinuityStore
    from nana_core.life.memory_notes import save

    live, authority = app.runtime.store, app.runtime.authority
    note = save(app, text='SYNTHETIC archive contract', privacy='PROJECT', request_id='cold.integrity')['memory_id']
    non_note = source(app, 'not-a-note', 'SYNTHETIC independent observation')
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'history.db', authority=authority)['path'])
    review = tmp_path / 'copies' / 'review.db'
    live.backup(review)
    allowed = dict(scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))
    with ContinuityStore(review, app.clock, schema_target=13) as target:
        with pytest.raises(CoreError, match='COLD_HISTORY_DETACH_NOTE_REQUIRED'):
            service.detach_review_bodies(archive, target, (note, non_note), authority=authority, **allowed)
        assert not target.has_cold_bodies()
        service.detach_review_bodies(archive, target, (note,), authority=authority, **allowed)
        artifact_id = target.one('memories', note)['payload_artifact_id']
        with closing(sqlite3.connect(archive, isolation_level=None)) as db:
            original_body = db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifact_id,)).fetchone()[0]
            db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (b'wrong archived body', artifact_id))
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            MemoryService(target).read(note)
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            MemoryService(target).literal_notes(**allowed, terms=('archive',))
        event_time = target.one('memories', note)['event_time_us']
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            MemoryService(target).literal_notes(**allowed, terms=(), event_window_us=(event_time, event_time + 1))
        backup = review.with_name('backup.db')
        replay = review.with_name('replay.db')
        for copy, destination in ((target.backup, backup), (target.replay, replay)):
            with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
                copy(destination)
            assert not destination.exists()
        with closing(sqlite3.connect(archive, isolation_level=None)) as db:
            db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (original_body, artifact_id))
        target.backup(backup)
        target.replay(replay)
        for destination in (backup, replay):
            with ContinuityStore(destination, app.clock, schema_target=13) as restored:
                assert MemoryService(restored).read(note) == MemoryService(live).read(note)


def test_readonly_gateway_search_uses_only_authorized_detached_bodies(app, tmp_path):
    from types import SimpleNamespace
    from nana_core.continuity import ContinuityStore
    from nana_core.life.live_api.bridge import GatewayService
    from nana_core.life.live_api.contracts import ApiError
    from nana_core.life.memory_notes import save

    live, authority = app.runtime.store, app.runtime.authority
    privacy_classes = ('PUBLIC', 'PROJECT')
    ids = {privacy: save(app, text='SYNTHETIC shared term ' + privacy, privacy=privacy,
                         request_id='gateway.cold.' + privacy)['memory_id'] for privacy in privacy_classes}
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'bodies.db', authority=authority)['path'])
    home = tmp_path / 'readonly'
    review = home / 'subject' / 'self.db'
    live.backup(review)
    gateway = object.__new__(GatewayService)
    gateway.supervisor = SimpleNamespace(home=home)
    gateway.binding = SimpleNamespace(entity_id='project-user', scope='project-work', privacy=privacy_classes)
    expected = gateway._memories()
    assert set(ids.values()) <= {row['memory_id'] for row in expected}
    with ContinuityStore(review, app.clock, schema_target=13) as copy:
        service.detach_review_bodies(archive, copy, tuple(ids.values()), authority=authority,
                                     scopes=('project-work',), privacy_classes=privacy_classes, entity_ids=('project-user',))

    before = review.read_bytes()
    assert [row['memory_id'] for row in gateway._memories(query='shared term')] == list(reversed(ids.values()))
    assert gateway._memories() == expected
    assert review.read_bytes() == before

    artifact = live.one('memories', ids['PROJECT'])['payload_artifact_id']
    with closing(sqlite3.connect(archive, isolation_level=None)) as db:
        db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (b'corrupt project body', artifact))
    gateway.binding.privacy = ('PUBLIC',)
    assert [row['memory_id'] for row in gateway._memories(query='shared term')] == [ids['PUBLIC']]
    gateway.binding.privacy = privacy_classes
    with pytest.raises(ApiError, match='MEMORY_ARCHIVE_UNAVAILABLE'):
        gateway._memories(query='shared term')
    with pytest.raises(ApiError, match='MEMORY_ARCHIVE_UNAVAILABLE'):
        gateway._memories()
    app.forget(ids['PROJECT'])
    assert [row['memory_id'] for row in gateway._memories(query='shared term')] == [ids['PUBLIC']]


def test_rehydrate_recovers_only_verified_survivors_after_managed_archive_withdrawal(app, tmp_path):
    from nana_core.continuity import ContinuityStore

    survivor = source(app, 'sealed-survivor', 'SYNTHETIC separately retained observation')
    withdrawn = source(app, 'sealed-withdrawal', 'SYNTHETIC later withdrawn observation')
    live, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'history.sqlite', authority=authority)['path'])
    seal_path = archive.with_suffix('.sqlite.cold.json')
    original_seal = seal_path.read_bytes()
    review = tmp_path / 'review' / 'self.sqlite'
    live.backup(review)
    survivor_artifact = live.one('memories', survivor)['payload_artifact_id']
    allowed = dict(scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))
    app.forget(withdrawn)
    with pytest.raises(CoreError, match='COLD_HISTORY_CHANGED_RECREATE_REQUIRED'):
        service.open(archive, **allowed)
    with ContinuityStore(review, app.clock, schema_target=13) as copy:
        copy.db.execute('UPDATE artifacts SET payload=NULL WHERE artifact_id=?', (survivor_artifact,))
        assert service.rehydrate(archive, copy, (survivor,), authority=authority, **allowed) == 1
        assert MemoryService(copy).read(survivor) == MemoryService(live).read(survivor)
        with pytest.raises(CoreError, match='COLD_HISTORY_SOURCE_UNAVAILABLE'):
            service.rehydrate(archive, copy, (withdrawn,), authority=authority, **allowed)
        with closing(sqlite3.connect(archive, isolation_level=None)) as db:
            db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (b'SYNTHETIC corruption', survivor_artifact))
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            service.rehydrate(archive, copy, (survivor,), authority=authority, **allowed)
        assert MemoryService(copy).read(survivor) == MemoryService(live).read(survivor)
    assert seal_path.read_bytes() == original_seal


def test_rehydrate_rejects_an_archive_with_an_unregistered_withdrawal_suffix(app, tmp_path):
    from uuid import uuid4
    from nana_core.continuity import ContinuityStore

    memory_id = source(app, 'foreign-withdrawal', 'SYNTHETIC independent source')
    live, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(live, authority)
    archive = Path(service.create(tmp_path / 'cold' / 'history.sqlite', authority=authority)['path'])
    review = tmp_path / 'review' / 'self.sqlite'
    live.backup(review)
    with closing(sqlite3.connect(archive, isolation_level=None)) as db:
        db.execute(
            "INSERT INTO events(event_id,kind,schema_version,identity_id,observed_at_us,recorded_at_us,data_json) "
            "VALUES(?,'privacy.erased',1,?,1,1,?)",
            (str(uuid4()), live.identity['identity_id'], json.dumps({'data': {'intent_id': str(uuid4())}, 'changes': []})),
        )
    with ContinuityStore(review, app.clock, schema_target=13) as copy:
        with pytest.raises(CoreError, match='COLD_HISTORY_CHANGED_RECREATE_REQUIRED'):
            service.rehydrate(archive, copy, (memory_id,), authority=authority,
                              scopes=('project-work',), privacy_classes=('PROJECT',), entity_ids=('project-user',))


def test_cold_creation_reuses_existing_owner_pause_and_authority(app,tmp_path):
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    with pytest.raises(CoreError,match='UNAUTHENTICATED_OPERATOR'):
        service.create(tmp_path/'untrusted'/'self.sqlite',authority=OperatorAuthority())
    app.pause(False)
    with pytest.raises(CoreError,match='PAUSE_FIRST'):
        service.create(tmp_path/'running'/'self.sqlite',authority=app.runtime.authority)
    assert not (tmp_path/'running'/'self.sqlite').exists()


def test_preopened_cold_view_refuses_uncheckpointed_changes(app,tmp_path):
    mid=source(app,'cold-wal','SYNTHETIC original sealed text')
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    sealed=service.create(tmp_path/'cold'/'journal.sqlite',authority=app.runtime.authority)
    path=Path(sealed['path'])
    kwargs=dict(scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    with closing(sqlite3.connect(path,isolation_level=None)) as db:
        assert db.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
        assert db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]==0
        view=service.open(path,**kwargs)
        assert view.memory(mid)['text']=='SYNTHETIC original sealed text'
        mtime=path.stat().st_mtime_ns
        artifact=app.runtime.store.one('memories',mid)['payload_artifact_id']
        db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?',(b'SYNTHETIC uncheckpointed change',artifact))
        assert Path(str(path)+'-wal').stat().st_size>0
        assert path.stat().st_mtime_ns==mtime
        with pytest.raises(CoreError,match='COLD_HISTORY_UNCHECKPOINTED'):
            service.open(path,**kwargs)
        with pytest.raises(CoreError,match='COLD_HISTORY_UNCHECKPOINTED'):
            view.memory(mid)
    with pytest.raises(CoreError,match='COLD_HISTORY_CHANGED_RECREATE_REQUIRED'):
        view.memory(mid)
    assert app.runtime.store.artifact(artifact)==b'SYNTHETIC original sealed text'


def test_same_original_subject_reopens_cold_history_after_restart(app,tmp_path):
    from nana_core.life.application import LifeApplication
    from nana_core.continuity import ContinuityStore
    mid=source(app,'cold-restart','SYNTHETIC remembered across a restart')
    authority=app.runtime.authority
    sealed=ColdHistoryService(app.runtime.store,authority).create(tmp_path/'cold'/'restart.sqlite',authority=authority)
    home=app.home;clock=app.clock;identity=app.runtime.identity_id;app.close()
    with LifeApplication(home,clock=clock) as current:
        current.pause();reader=ColdHistoryService(current.runtime.store,current.runtime.authority)
        view=reader.open(sealed['path'],scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
        assert view.memory(mid)['text']=='SYNTHETIC remembered across a restart'
        assert current.runtime.identity_id==identity
    # Inspect a stopped, quarantined restore copy through the existing Store.
    # It recreates only the known indexes and never activates another Runtime.
    with ContinuityStore(sealed['path'],clock,schema_target=13) as restored:
        assert restored.identity['identity_id']==identity
        assert restored.one('core_meta','recovery_quarantine')['value_json']=='true'
        assert MemoryService(restored).read(mid)['text']=='SYNTHETIC remembered across a restart'
        assert not restored.db.execute('PRAGMA foreign_key_check').fetchone()



def test_cross_snapshot_sources_and_withdrawal_stay_linked(app,tmp_path):
    from .test_dream_recall import consolidate
    mid=source(app,'cross-parent','SYNTHETIC cross-snapshot parent')
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    first=service.create(tmp_path/'older'/'history.sqlite',authority=app.runtime.authority)
    _,summary,_,_=consolidate(app,mid)
    second=service.create(tmp_path/'newer'/'history.sqlite',authority=app.runtime.authority)
    kwargs=dict(scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    older=service.open(first['path'],**kwargs);newer=service.open(second['path'],**kwargs)
    assert older.memory(mid)['text']=='SYNTHETIC cross-snapshot parent'
    assert mid in newer.memory(summary)['text']
    with closing(sqlite3.connect(second['path'],isolation_level=None)) as db:
        assert db.execute("SELECT 1 FROM memory_dependencies WHERE memory_id=? AND parent_kind='MEMORY' AND parent_id=?",(summary,mid)).fetchone()
        assert db.execute('SELECT 1 FROM memories WHERE memory_id=?',(mid,)).fetchone()
    app.forget(mid)
    for view,source_id in ((older,mid),(newer,summary)):
        with pytest.raises(CoreError,match='SOURCE_UNAVAILABLE'):view.memory(source_id)


@pytest.mark.parametrize('payload,completeness',[
    (b'SYNTHETIC bytes with the old digest','COMPLETE'),
    (None,'COMPLETE'),
    (b'SYNTHETIC rejected tombstone body','UNAVAILABLE'),
])
def test_snapshot_refuses_inconsistent_artifacts_before_sealing(app,tmp_path,payload,completeness):
    mid=source(app,'bad-archive-artifact','SYNTHETIC original archive bytes')
    store,authority=app.runtime.store,app.runtime.authority
    artifact=store.one('memories',mid)['payload_artifact_id']
    store.db.execute('UPDATE artifacts SET payload=?,completeness=? WHERE artifact_id=?',
                     (payload,completeness,artifact))
    assert store.db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert not store.db.execute('PRAGMA foreign_key_check').fetchone()
    dest=tmp_path/'bad-artifact'/'history.sqlite'
    with pytest.raises(CoreError,match='COLD_HISTORY_ARTIFACT_INTEGRITY'):
        ColdHistoryService(store,authority).create(dest,authority=authority)
    assert not dest.with_name(dest.name+'.cold.json').exists()


def test_snapshot_can_seal_after_a_legitimate_source_withdrawal(app,tmp_path):
    withdrawn=source(app,'erased-before-sealing','SYNTHETIC erased material')
    retained=source(app,'retained-before-sealing','SYNTHETIC independently retained material')
    app.forget(withdrawn)
    store,authority=app.runtime.store,app.runtime.authority
    service=ColdHistoryService(store,authority)
    sealed=service.create(tmp_path/'cold'/'after-withdrawal.sqlite',authority=authority)
    with closing(sqlite3.connect(sealed['path'])) as db:
        artifact=store.one('memories',withdrawn)['payload_artifact_id']
        assert db.execute('SELECT sha256,payload,completeness FROM artifacts WHERE artifact_id=?',
                          (artifact,)).fetchone()==('',None,'UNAVAILABLE')
    view=service.open(sealed['path'],scopes=('project-work',),privacy_classes=('PROJECT',),entity_ids=('project-user',))
    assert view.memory(retained)['text']=='SYNTHETIC independently retained material'
    with pytest.raises(CoreError,match='COLD_HISTORY_SOURCE_UNAVAILABLE'):
        view.memory(withdrawn)


def test_snapshot_rejects_a_self_consistent_body_that_differs_from_live_source(app,tmp_path,monkeypatch):
    from hashlib import sha256

    original = b'SYNTHETIC original text from the live store'
    mid = source(app, 'archive-live-binding', original.decode())
    store, authority = app.runtime.store, app.runtime.authority
    artifact = store.one('memories', mid)['payload_artifact_id']
    original_backup = store.backup

    def altered_backup(destination):
        original_backup(destination)
        replacement = b'SYNTHETIC other text with a matching checksum'
        with closing(sqlite3.connect(destination, isolation_level=None)) as db:
            db.execute('UPDATE artifacts SET payload=?,sha256=? WHERE artifact_id=?',
                       (replacement, sha256(replacement).hexdigest(), artifact))
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchone()

    monkeypatch.setattr(store, 'backup', altered_backup)
    destination = tmp_path / 'cold' / 'wrong-source.sqlite'
    with pytest.raises(CoreError, match='COLD_HISTORY_ARTIFACT_SOURCE_MISMATCH'):
        ColdHistoryService(store, authority).create(destination, authority=authority)
    assert not destination.with_name(destination.name + '.cold.json').exists()
    assert store.artifact(artifact) == original


@pytest.mark.parametrize('change', ('memory_edge', 'record_edge', 'evidence_binding'))
def test_cold_copy_rejects_missing_or_redirected_withdrawal_links(app, tmp_path, monkeypatch, change):
    from .test_dream_recall import consolidate

    source_id = source(app, 'archive-withdrawal-parent', 'SYNTHETIC withdrawal source')
    other_id = source(app, 'archive-different-source', 'SYNTHETIC independent source')
    candidate, summary, _, _ = consolidate(app, source_id)
    store, authority = app.runtime.store, app.runtime.authority
    other_evidence = store.one('memories', other_id)['source_evidence_id']
    original_backup = store.backup
    service = ColdHistoryService(store, authority)
    destination = tmp_path / 'cold' / 'history.sqlite'

    def altered_backup(path):
        original_backup(path)
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            if change == 'memory_edge':
                changed = db.execute(
                    "DELETE FROM memory_dependencies WHERE memory_id=? AND parent_kind='MEMORY' AND parent_id=?",
                    (summary, source_id),
                )
            elif change == 'record_edge':
                changed = db.execute(
                    "DELETE FROM record_dependencies WHERE record_id=? AND parent_kind='MEMORY' AND parent_id=?",
                    (candidate, source_id),
                )
            else:
                changed = db.execute(
                    'UPDATE memories SET source_evidence_id=? WHERE memory_id=?', (other_evidence, source_id)
                )
            assert changed.rowcount == 1
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchone()

    with monkeypatch.context() as patched:
        patched.setattr(store, 'backup', altered_backup)
        with pytest.raises(CoreError, match='COLD_HISTORY_WITHDRAWAL_LINK_MISMATCH'):
            service.create(destination, authority=authority)
    assert all(not Path(str(destination) + suffix).exists() for suffix in ('', '-wal', '-shm', '-journal', '.cold.json'))
    assert MemoryService(store).read(source_id)['text'] == 'SYNTHETIC withdrawal source'

    service.create(destination, authority=authority)
    app.forget(source_id)
    with closing(sqlite3.connect(destination)) as db:
        for table, key, record_id in (('memories', 'memory_id', summary),
                                      ('continuity_records', 'record_id', candidate)):
            assert db.execute(
                f'SELECT r.lifecycle,a.payload,a.completeness FROM {table} r '
                f'JOIN artifacts a ON a.artifact_id=r.payload_artifact_id WHERE r.{key}=?',
                (record_id,),
            ).fetchone() == ('DELETED', None, 'UNAVAILABLE')
        assert db.execute('SELECT lifecycle FROM memories WHERE memory_id=?', (other_id,)).fetchone()[0] == 'ACTIVE'


@pytest.mark.parametrize('change', ('truncate', 'rewrite'))
def test_cold_sealing_requires_the_original_immutable_event_chain(app, tmp_path, monkeypatch, change):
    store, authority = app.runtime.store, app.runtime.authority
    with store.transaction('synthetic.archive-history', {'synthetic_outcome': 'VERIFIED'}) as event:
        event_id = event.event_id
    with store.transaction('synthetic.archive-tip') as tip:
        tip_id = tip.event_id
    original = store.event(event_id)
    backup = store.backup

    def altered_backup(path):
        backup(path)
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            if change == 'truncate':
                trigger, statement = 'events_no_delete', 'DELETE FROM events WHERE event_id=?'
            else:
                trigger, statement = 'events_no_update', "UPDATE events SET kind='synthetic.different' WHERE event_id=?"
            trigger_sql = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (trigger,)).fetchone()[0]
            db.execute('DROP TRIGGER ' + trigger)
            assert db.execute(statement, (event_id,)).rowcount == 1
            db.execute(trigger_sql)
            assert db.execute('SELECT event_id FROM events ORDER BY seq DESC LIMIT 1').fetchone()[0] == tip_id
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchone()

    with monkeypatch.context() as patched:
        patched.setattr(store, 'backup', altered_backup)
        destination = tmp_path / 'cold' / 'history.sqlite'
        with pytest.raises(CoreError, match='COLD_HISTORY_EVENT_SOURCE_MISMATCH'):
            ColdHistoryService(store, authority).create(destination, authority=authority)
    assert not destination.exists()
    assert store.event(event_id) == original


def test_cold_creation_cannot_overwrite_another_copy_or_its_journal(app, tmp_path):
    import fcntl

    store, authority = app.runtime.store, app.runtime.authority
    service = ColdHistoryService(store, authority)
    destination = tmp_path / 'cold' / 'history.sqlite'
    destination.parent.mkdir(mode=0o700)
    with destination.with_name(destination.name + '.lock').open('xb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(CoreError, match='COLD_HISTORY_BUSY'):
            service.create(destination, authority=authority)
        assert not destination.exists()
    journal = destination.with_name(destination.name + '-journal')
    journal.write_bytes(b'SYNTHETIC pre-existing journal')
    with pytest.raises(CoreError, match='DESTINATION_EXISTS'):
        service.create(destination, authority=authority)
    assert journal.read_bytes() == b'SYNTHETIC pre-existing journal'


@pytest.mark.parametrize('table,parent_kind', [('memory_dependencies','MEMORY'),('record_dependencies','RECORD')])
def test_snapshot_refuses_polymorphic_dangling_sources_even_when_sqlite_fk_passes(app,tmp_path,table,parent_kind):
    from uuid import uuid4
    from .test_dream_recall import consolidate
    mid=source(app,'dangling-source','SYNTHETIC source for invalid linkage')
    rid,summary,_,_=consolidate(app,mid)
    with app.runtime.store.transaction('synthetic.invalid_dependency') as tx:
        if table=='memory_dependencies':
            tx.put(table,{'link_id':str(uuid4()),'memory_id':summary,'parent_kind':parent_kind,'parent_id':str(uuid4())})
        else:
            tx.put(table,{'link_id':str(uuid4()),'record_id':rid,'parent_kind':parent_kind,'parent_id':str(uuid4()),'relation_kind':'SUPPORT'})
    assert not app.runtime.store.db.execute('PRAGMA foreign_key_check').fetchone()
    service=ColdHistoryService(app.runtime.store,app.runtime.authority)
    dest=tmp_path/'invalid'/'history.sqlite'
    with pytest.raises(CoreError,match='COLD_HISTORY_DEPENDENCY_INTEGRITY'):
        service.create(dest,authority=app.runtime.authority)
    assert not dest.with_name(dest.name+'.cold.json').exists()
