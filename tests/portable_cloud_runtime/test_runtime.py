import json,os,sqlite3,shutil
from pathlib import Path
from types import SimpleNamespace as A
from uuid import uuid4
import pytest
from nana_core.contracts import CoreError
from nana_core.life.portable_runtime import initialize,preflight,execute,secret
from nana_core.life.application import LifeApplication
from nana_core.life.inspector import inspect
from nana_core.continuity.project_work.service import capture
from nana_core.continuity.subject import SubjectInput
from nana_core.continuity.subject.opportunities import ConcernCue
from nana_core.continuity.autonomy.private_intent import candidates
from tools.nana_portable_cloud.build import DEPENDENCIES
R=Path(__file__).resolve().parents[2]
BASE='024e22649365560ef57e0f3fa82e41383d95d315'

@pytest.fixture
def root(tmp_path):
 r=tmp_path/'standalone host';r.mkdir();shutil.copytree(R/'packaging/portable/materials',r/'materials')
 (r/'runtime.json').write_text(json.dumps({'source_commit':BASE,'dependencies':DEPENDENCIES}));return r

def test_fresh_is_explicit_and_preflight_read_only(root,tmp_path):
 h=tmp_path/'new';assert preflight(root,h)['state']=='PREFLIGHT_PASS' and not h.exists()
 out=initialize(root,h);assert out['state']=='NEW SUBJECT CREATED' and not out['history_inherited']
 assert preflight(root,h,starting=True)['state']=='PREFLIGHT_PASS'
 with pytest.raises(CoreError):initialize(root,h)
 assert initialize(root,tmp_path/'another')['identity_id']!=out['identity_id']
 old=(h/'life.json').read_bytes();(h/'life.json').write_text('{broken')
 with pytest.raises(CoreError):preflight(root,h)
 (h/'life.json').write_bytes(old)
 (h/'control.sock').write_text('foreign file');assert preflight(root,h,starting=True)['state']=='START_BLOCKED'


def test_lawful_migration_keeps_private_intent_and_fences_old(root,tmp_path):
 a=tmp_path/'a';b=tmp_path/'b';identity=initialize(root,a)['identity_id']
 with LifeApplication(a) as app:
  r=app.runtime;cue=ConcernCue(cue_kind='OPEN_LOOP',topic_key='portable-creative',motivation_source='CREATIVE_INTEREST',possible_behaviors=('CREATE','REST'),resource_class='ORDINARY')
  mid=capture(r,'portable.seed',cue.model_dump(mode='json'),predicate='concern.portable-creative')
  r.subject.run(SubjectInput(domain='DEVELOPMENT_MATERIAL',source_key='development.portable.creative',scope='project-work',entity_id='project-user',privacy_class='PROJECT',kind='WAKE',origin='SELF_WAKE',source_memory_ids=(mid,),observed_at_us=r.clock.utc_now_us()))
  private=candidates(r.store,'project-work',('PUBLIC','PROJECT'));assert private
  private_id=private[0][1].intent_id;summary=private[0][1].content_summary
 dest=str(uuid4());package=tmp_path/'subject.zip'
 result=execute(root,A(command='export',home=a,retire_source=True,output=package,destination_id=dest,pending_effects=False))
 assert result['source_retired']
 with pytest.raises(CoreError):LifeApplication(a)
 assert preflight(root,a,starting=True)['state']=='START_BLOCKED'
 with pytest.raises(CoreError):execute(root,A(command='restore',home=b,package=package,sha256='0'*64,destination_id=dest))
 assert not b.exists()
 restored=execute(root,A(command='restore',home=b,package=package,sha256=result['sha256'],destination_id=dest))
 assert restored['identity_id']==identity and restored['old_host_grants']==0
 snapshot=inspect(b,scope='project-work',entity_id='project-user');assert snapshot.private_activity=='PRESENT_CONTENT_WITHHELD' and summary not in snapshot.model_dump_json()
 with LifeApplication(b) as app:
  assert app.runtime.identity_id==identity
  assert candidates(app.runtime.store,'project-work',('PUBLIC','PROJECT'))[0][1].intent_id==private_id
  assert not app.runtime.store.all('actions') and all(g['revoked'] for g in app.runtime.store.all('grants'))
  app.forget(mid);assert not candidates(app.runtime.store,'project-work',('PUBLIC','PROJECT'))
 with pytest.raises(CoreError):execute(root,A(command='restore',home=b,package=package,sha256=result['sha256'],destination_id=dest))
 backed=execute(root,A(command='backup',home=b,output=tmp_path/'review.db'))
 assert not backed['runnable'] and len(backed['sha256'])==64
 with sqlite3.connect(tmp_path/'review.db') as db:assert db.execute("select value_json from core_meta where key='recovery_quarantine'").fetchone()[0]=='true'


def test_secret_memory_fd_and_missing_dependency_fail_closed(root,tmp_path):
 fd=os.open(root/'runtime.json',os.O_RDONLY)
 try:
  with pytest.raises(CoreError,match='MEMORY_FD'):secret('test.ref',fd)
 finally:os.close(fd)
 a,b=os.pipe();os.write(b,b'TEST_ONLY_NOT_SECRET');os.close(b)
 try:resolver=secret('test.ref',a)
 finally:os.close(a)
 assert resolver.available('test.ref') and 'TEST_ONLY_NOT_SECRET' not in repr(resolver)
 resolver.clear();assert not resolver.available('test.ref')
 d=json.loads((root/'runtime.json').read_text());d['dependencies']['pydantic']='0.0.0';(root/'runtime.json').write_text(json.dumps(d))
 assert preflight(root,tmp_path/'new')['state']=='START_BLOCKED'
 with pytest.raises(CoreError):execute(root,A(command='start',home=tmp_path/'absent',seconds=1,live=False,secret_fd=None,secret_ref=None))


def test_home_symlink_and_host_config_cas(root,tmp_path):
 h=tmp_path/'a';initialize(root,h);(tmp_path/'link').symlink_to(h,target_is_directory=True)
 with pytest.raises(CoreError):preflight(root,tmp_path/'link')
 cfg=json.loads((h/'life.json').read_text());cfg['revision']+=1;p=tmp_path/'host.json';p.write_text(json.dumps(cfg));p.chmod(0o600)
 assert execute(root,A(command='config',home=h,document=p))['revision']==2
 with pytest.raises(CoreError):execute(root,A(command='config',home=h,document=p))


def test_life_config_permission_preflight_is_explicit_and_does_not_rewrite(root,tmp_path):
 from nana_core.life.config import load_config
 home=tmp_path/'home';initialize(root,home)
 path=home/'life.json';before=path.read_bytes();path.chmod(0o644)
 with pytest.raises(CoreError,match='LIFE_CONFIG_PRIVATE_MODE_REQUIRED'):
  load_config(home)
 assert path.read_bytes()==before and path.stat().st_mode&0o777==0o644
 path.chmod(0o600)
 assert load_config(home).revision>=1 and path.read_bytes()==before


@pytest.mark.parametrize('cold',[False,True])
def test_portable_backup_uses_a_bounded_digest_and_stays_quarantined(root,tmp_path,monkeypatch,cold):
 from hashlib import file_digest
 home=tmp_path/'backup-source';identity=initialize(root,home)['identity_id']
 destination=tmp_path/'cold'/'history.sqlite'
 original=Path.read_bytes
 def read_bytes(path):
  if path==destination:
   pytest.fail('Loaded the entire backup into memory to calculate its checksum')
  return original(path)
 monkeypatch.setattr(Path,'read_bytes',read_bytes)
 result=execute(root,A(command='backup',home=home,output=destination,cold=cold))
 assert result['state']==('QUARANTINED_COLD_REVIEW_COPY' if cold else 'QUARANTINED_REVIEW_COPY')
 assert result['identity_id']==identity and result['runnable'] is False
 with destination.open('rb') as archive:
  assert result['sha256']==file_digest(archive,'sha256').hexdigest()
 receipt=json.loads(destination.with_name(destination.name+'.json').read_text())
 assert receipt['sha256']==result['sha256']
 if cold:
  assert result['main_history_evicted'] is False
  seal=json.loads(destination.with_name(destination.name+'.cold.json').read_text())
  assert seal['sha256']==result['sha256']
 assert destination.with_name(destination.name+'.privacy.json').exists()
 with sqlite3.connect(destination) as db:
  assert db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()[0]=='true'
  assert not db.execute('PRAGMA foreign_key_check').fetchone()


def test_stopped_compaction_returns_free_pages_and_preserves_the_subject(root, tmp_path, monkeypatch, record_property):
    from contextlib import closing
    from nana_core.continuity.memory import MemoryService

    home = tmp_path / 'compact'
    identity = initialize(root, home)['identity_id']
    command = A(command='compact-storage', home=home)
    with LifeApplication(home) as app:
        kept = capture(app.runtime, 'compact.kept', 'SYNTHETIC independent observation')
        erased = [capture(app.runtime, f'compact.erased.{i}', f'SYNTHETIC {i:02} ' + 'x' * 32768) for i in range(32)]
        for memory_id in erased:
            app.forget(memory_id)
        with pytest.raises(CoreError, match='STOP_FOR_STORAGE_COMPACTION'):
            execute(root, command)
    database = home / 'subject/self.db'

    def saved_rows():
        with closing(sqlite3.connect(database)) as db:
            return tuple(db.execute('SELECT * FROM events ORDER BY seq')), tuple(
                db.execute('SELECT * FROM artifacts ORDER BY artifact_id')
            )

    original = saved_rows()
    anchor = database.with_suffix('.db.privacy.json')
    original_anchor = anchor.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr('nana_core.life.durability.os.statvfs', lambda _: A(f_bavail=0, f_frsize=4096))
        with pytest.raises(CoreError, match='STORAGE_COMPACTION_DISK_HEADROOM'):
            execute(root, command)
    assert saved_rows() == original
    result = execute(root, command)
    assert result['state'] == 'STORAGE_COMPACTED'
    assert result['before']['reusable_page_bytes'] >= 1024 * 1024
    assert result['after']['reusable_page_bytes'] == 0
    assert result['allocated_bytes_reclaimed'] >= 1024 * 1024
    assert not result['history_deleted']
    record_property('before_allocated_family_bytes', result['before']['allocated_family_bytes'])
    record_property('after_allocated_family_bytes', result['after']['allocated_family_bytes'])
    record_property('allocated_bytes_reclaimed', result['allocated_bytes_reclaimed'])
    assert saved_rows() == original
    assert anchor.read_bytes() == original_anchor
    assert execute(root, command)['state'] == 'NO_REUSABLE_PAGES'
    with LifeApplication(home) as restarted:
        assert restarted.runtime.identity_id == identity
        assert MemoryService(restarted.runtime.store).read(kept)['text'] == 'SYNTHETIC independent observation'
        with pytest.raises(CoreError, match='MEMORY_UNAVAILABLE'):
            MemoryService(restarted.runtime.store).read(erased[-1])

    backup = execute(root, A(command='backup', home=home, output=tmp_path / 'review.db', cold=True))
    assert backup['identity_id'] == identity


def test_compaction_never_initializes_a_missing_store(root, tmp_path):
    from nana_core.life.config import write_config
    from nana_core.life.portable_runtime import configuration

    home = tmp_path / 'missing-store'
    write_config(home, configuration(root))
    with pytest.raises(CoreError, match='EXISTING_SUBJECT_REQUIRED_NO_AUTO_INIT'):
        execute(root, A(command='compact-storage', home=home))
    assert not (home / 'subject/self.db').exists()


def test_compaction_does_not_displace_a_pinned_reader(tmp_path):
    from contextlib import closing
    from nana_core.actions import OperatorAuthority
    from nana_core.continuity import ContinuityStore, IdentityService
    from nana_core.life.durability import compact_offline

    database = tmp_path / 'raw-store/self.db'
    with ContinuityStore(database, schema_target=13) as store, closing(sqlite3.connect(database)) as reader:
        IdentityService(store, OperatorAuthority())
        store.db.execute('PRAGMA busy_timeout=0')
        reader.execute('BEGIN')
        visible = reader.execute('SELECT count(*) FROM events').fetchone()[0]
        with store.transaction('synthetic.compaction_reader'):
            pass
        with pytest.raises(CoreError, match='STORAGE_COMPACTION_CHECKPOINT_BUSY'):
            compact_offline(store, reserve_bytes=0)
        assert reader.execute('SELECT count(*) FROM events').fetchone()[0] == visible
        reader.rollback()
        assert reader.execute('SELECT count(*) FROM events').fetchone()[0] == visible + 1


def test_stopped_rehydrate_command_recovers_a_managed_copy(root, tmp_path):
    from contextlib import closing
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.memory import MemoryService

    home = tmp_path / 'original'
    identity = initialize(root, home)['identity_id']
    archive = tmp_path / 'copies' / 'cold.db'
    review = tmp_path / 'copies' / 'review.db'
    options = A(command='rehydrate-cold-copy', home=home, archive=archive, review_copy=review,
                scope='project-work', entity_id='project-user', privacy='PROJECT')
    with LifeApplication(home) as app:
        mid = capture(app.runtime, 'cli-rehydrate', 'SYNTHETIC portable cold recovery')
        options.memory_id = [mid]
        with pytest.raises(CoreError, match='STOP_FOR_COLD_RECOVERY'):
            execute(root, options)
    execute(root, A(command='backup', home=home, output=archive, cold=True))
    execute(root, A(command='backup', home=home, output=review))
    with closing(sqlite3.connect(review, isolation_level=None)) as db:
        db.execute(
            'UPDATE artifacts SET payload=NULL WHERE artifact_id=(SELECT payload_artifact_id FROM memories WHERE memory_id=?)',
            (mid,),
        )
    receipt = execute(root, options)
    assert receipt['identity_id'] == identity and receipt['restored_bodies'] == 1 and not receipt['runnable']
    with ContinuityStore(review, schema_target=13) as copy:
        assert copy.one('core_meta', 'recovery_quarantine')['value_json'] == 'true'
        assert MemoryService(copy).read(mid)['text'] == 'SYNTHETIC portable cold recovery'
    assert execute(root, options)['restored_bodies'] == 0

    options.review_copy = home / 'subject/self.db'
    with pytest.raises(CoreError, match='COLD_HISTORY_REHYDRATE_TARGET_INVALID'):
        execute(root, options)
    options.review_copy = archive
    before = archive.read_bytes()
    with pytest.raises(CoreError, match='COLD_HISTORY_REHYDRATE_TARGET_INVALID'):
        execute(root, options)
    assert archive.read_bytes() == before
    options.review_copy = tmp_path / 'copies' / 'absent.db'
    with pytest.raises(CoreError, match='COLD_HISTORY_REHYDRATE_TARGET_INVALID'):
        execute(root, options)
    assert not options.review_copy.exists()


def test_stopped_detach_moves_only_managed_review_note_bodies(root, tmp_path):
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.memory import MemoryService
    from nana_core.life.memory_notes import save

    home = tmp_path / 'original'
    identity = initialize(root, home)['identity_id']
    archive = tmp_path / 'copies' / 'cold.db'
    review = tmp_path / 'copies' / 'review.db'
    body = 'SYNTHETIC retained note for portable detach'
    options = A(command='detach-cold-copy', home=home, archive=archive, review_copy=review,
                scope='project-work', entity_id='project-user', privacy='PROJECT')
    with LifeApplication(home) as app:
        mid = save(app, text=body, privacy='PROJECT', request_id='cli.detached.note')['memory_id']
        options.memory_id = [mid]
        with pytest.raises(CoreError, match='STOP_FOR_COLD_RECOVERY'):
            execute(root, options)
    execute(root, A(command='backup', home=home, output=archive, cold=True))
    execute(root, A(command='backup', home=home, output=review))
    main = home / 'subject/self.db'
    options.review_copy = main
    with pytest.raises(CoreError, match='COLD_HISTORY_REHYDRATE_TARGET_INVALID'):
        execute(root, options)
    options.review_copy = review
    assert execute(root, options) == {
        'state': 'QUARANTINED_NOTE_DETACHMENT', 'identity_id': identity,
        'detached_bodies': 1, 'runnable': False,
    }
    assert execute(root, options)['detached_bodies'] == 0
    with ContinuityStore(review, schema_target=13) as copy:
        assert copy.has_cold_bodies()
        assert MemoryService(copy).read(mid)['text'] == body
    with ContinuityStore(main, schema_target=13) as original:
        assert not original.has_cold_bodies()
        assert MemoryService(original).read(mid)['text'] == body
    options.command = 'rehydrate-cold-copy'
    assert execute(root, options)['restored_bodies'] == 1
    with ContinuityStore(review, schema_target=13) as copy:
        assert not copy.has_cold_bodies()
        assert MemoryService(copy).read(mid)['text'] == body


@pytest.mark.parametrize('compact', (False, True))
def test_stopped_main_layout_retains_notes_identity_and_atomic_rollback(root, tmp_path, compact, monkeypatch):
    from contextlib import closing
    from nana_core.continuity import ContinuityStore
    from nana_core.continuity.memory import MemoryService
    from nana_core.life.memory_notes import save
    from nana_core.storage.sqlite_store import Store

    home = tmp_path / 'original'
    main = home / 'subject' / 'self.db'
    archive = tmp_path / 'copies' / 'archive.db'
    identity = initialize(root, home)['identity_id']
    with LifeApplication(home) as app:
        ids = [save(app, text='SYNTHETIC cold note ' + name, privacy='PROJECT',
                    request_id='active.cold.' + name)['memory_id'] for name in ('survivor', 'another', 'withdrawal')]
        detach = A(command='detach-cold-main', home=home, archive=archive, memory_id=ids,
                   scope='project-work', privacy='PROJECT', entity_id='project-user', compact=compact)
        with pytest.raises(CoreError, match='STOP_FOR_COLD_LAYOUT_CHANGE'):
            execute(root, detach)
    version = 15 if compact else 14
    if compact:
        from nana_core.continuity.cold_history import ColdHistoryService

        original = ColdHistoryService._change_review_body

        def interrupt(self, target, row, archive_path, *, detach):
            if row['memory_id'] == ids[1]:
                raise CoreError('SYNTHETIC_INTERRUPTED_COMPACT_DETACH')
            return original(self, target, row, archive_path, detach=detach)

        with monkeypatch.context() as patch:
            patch.setattr(ColdHistoryService, '_change_review_body', interrupt)
            with pytest.raises(CoreError, match='SYNTHETIC_INTERRUPTED_COMPACT_DETACH'):
                execute(root, detach)
        with ContinuityStore(main, schema_target=13) as store:
            assert store.db.execute('PRAGMA user_version').fetchone()[0] == 13
            assert not store.has_cold_bodies() and MemoryService(store).read(ids[0])['text'].endswith('survivor')
    else:
        execute(root, A(command='backup', home=home, output=archive, cold=True))
    assert execute(root, detach)['detached_bodies'] == 3
    assert execute(root, detach)['detached_bodies'] == 0
    assert preflight(root, home, starting=True)['state'] == 'PREFLIGHT_PASS'
    with pytest.raises(CoreError, match='SCHEMA_VERSION_UNSUPPORTED'):
        Store(main, schema_target=13)
    with pytest.raises(CoreError, match='PORTABLE_COLD_ROLLBACK_REQUIRED'):
        execute(root, A(command='export', home=home, retire_source=True, output=tmp_path / 'blocked.zip',
                        destination_id=str(uuid4()), pending_effects=False))
    with LifeApplication(home) as app:
        store = app.runtime.store
        assert store.identity['identity_id'] == identity and not store.one('core_meta', 'portable.retired')
        found = MemoryService(store).literal_notes(entity_ids=('project-user',), scopes=('project-work',),
                                                   privacy_classes=('PROJECT',), terms=('survivor',))
        assert [note['memory_id'] for note in found] == ids[:1]
        artifacts = sorted(store.one('memories', mid)['payload_artifact_id'] for mid in ids[:2])
        app.forget(ids[2])
        assert store.has_cold_bodies()
    rollback = A(command='rollback-cold-main', home=home)
    missing = archive.with_suffix('.held.db')
    archive.rename(missing)
    try:
        with pytest.raises(CoreError, match='COLD_HISTORY_SOURCE_UNAVAILABLE'):
            execute(root, rollback)
        with closing(sqlite3.connect(main)) as db:
            assert db.execute('PRAGMA user_version').fetchone() == (version,)
    finally:
        missing.rename(archive)
    with closing(sqlite3.connect(archive, isolation_level=None)) as db:
        archived = db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifacts[1],)).fetchone()[0]
        db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (b'synthetic damage', artifacts[1]))
    try:
        with pytest.raises(CoreError, match='COLD_HISTORY_INTEGRITY'):
            execute(root, rollback)
        with closing(sqlite3.connect(main)) as db:
            assert db.execute('PRAGMA user_version').fetchone() == (version,)
            assert db.execute('SELECT payload FROM artifacts WHERE artifact_id=?', (artifacts[0],)).fetchone() == (None,)
    finally:
        with closing(sqlite3.connect(archive, isolation_level=None)) as db:
            db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (archived, artifacts[1]))
    for operation in ('backup', 'replay'):
        copy_path = tmp_path / 'copies' / (operation + '.db')
        with ContinuityStore(main, schema_target=13) as store:
            getattr(store, operation)(copy_path)
        with Store(copy_path, schema_target=13) as copy:
            assert copy.identity['identity_id'] == identity
            assert copy.db.execute("SELECT 1 FROM core_meta WHERE key GLOB 'storage.cold-body.*'").fetchone() is None
    assert execute(root, rollback)['restored_bodies'] == 2
    assert execute(root, rollback)['restored_bodies'] == 0
    with ContinuityStore(main, schema_target=13) as store:
        assert store.db.execute('PRAGMA user_version').fetchone()[0] == 13
        assert not store.has_cold_bodies() and store.identity['identity_id'] == identity
        assert MemoryService(store).read(ids[0])['text'] == 'SYNTHETIC cold note survivor'
        with pytest.raises(CoreError, match='MEMORY_UNAVAILABLE'):
            MemoryService(store).read(ids[2])
