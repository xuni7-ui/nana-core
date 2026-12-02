import json
from pathlib import Path
import sqlite3
from uuid import uuid4
import zipfile
import pytest
from nana_core.actions import OperatorAuthority
from nana_core.contracts import CoreError
from nana_core.continuity import ContinuityStore, IdentityService
from nana_core.continuity.memory import MemoryService
from nana_core.continuity.commitments import CommitmentService, CommitmentCandidate
from nana_core.continuity.subject import SubjectLoop, SubjectInput
from nana_core.continuity.relational.bootstrap import SubjectBootstrapService, SubjectBootstrapAuthority, primary_user_view
from nana_core.continuity.relational.contracts import RelationalAnchorSpec
from nana_core.continuity.portable import SubjectPackageService, PortableTransferAuthority, verify_package
from nana_core.presence.authority import RuntimeLease,VirtualClock
from nana_core.presence.contracts import RuntimeConfig
from nana_core.storage import canonical, digest

BASE='e26288e8ffcc1697b1a1f86b55f304b76d9b04ed'


def populated(store,operator):
    clock=store.clock
    result=SubjectLoop(store,scopes=('lab',)).run(SubjectInput(source_key='synthetic.portable.history',kind='INTERACTION',origin='USER',entity_id='person-a',scope='lab',text='A fictional ongoing project and promise',significance='HIGH',observed_at_us=clock.utc_now_us()))
    mid=store.all('subject_events')[-1]['memory_id']
    service=CommitmentService(store,operator)
    cid=service.propose(CommitmentCandidate(entity_id='person-a',scope='lab',description='Continue a fictional project',support_memory_ids=(mid,)))
    service.transition(cid,'ADOPTED',expected_revision=1,authority=operator)
    boot=SubjectBootstrapAuthority()
    SubjectBootstrapService(store,boot).install(RelationalAnchorSpec(identity_id=store.identity['identity_id'],anchor_id='primary',entity_id='person-a',role_kind='PRIMARY_USER',role_label='companion',scope='lab',revision=1,effective_from_us=clock.utc_now_us()),boot)
    from nana_core.continuity.projects import ProjectService,ProjectContent
    ProjectService(store,operator).save(project_id='synthetic-project',entity_id='person-a',scope='lab',content=ProjectContent(goal='Maintain a fictional shared project',current_state='Synthetic development',next_actions=('Review the fictional milestone',)),source_memory_ids=(mid,),expected_revision=0,authority=operator)
    return cid,mid


def test_export_import_same_subject_retired_source_fresh_epoch(subject,tmp_path):
    store,operator=subject;cid,mid=populated(store,operator)
    lease=RuntimeLease(store,RuntimeConfig(schema_target=10,scopes=('lab',),entity_id='person-a'))
    old_epoch=lease.acquire();lease.release();store._runtime_guard=None
    authority=PortableTransferAuthority();target=str(uuid4())
    result=SubjectPackageService(store,authority).export(tmp_path/'subject.zip',destination_id=target,source_commit=BASE,authority=authority)
    manifest,files=verify_package(result['path'],expected_sha256=result['sha256'])
    assert set(files)=={'manifest.json','privacy.json','subject.sqlite'}
    assert 'backups' not in json.loads(files['privacy.json'])
    assert str(tmp_path).encode() not in files['subject.sqlite']
    with pytest.raises(CoreError,match='SOURCE_RETIRED'):
        MemoryService(store).entity('cannot-write','PERSON')
    with pytest.raises(CoreError,match='SOURCE_RETIRED'):
        RuntimeLease(store,RuntimeConfig(schema_target=10,scopes=('lab',),entity_id='person-a')).acquire()
    destination_authority=PortableTransferAuthority(destination_id=target,destination_root=tmp_path/'machine-b')
    destination=SubjectPackageService.import_quarantined(result['path'],tmp_path/'machine-b',expected_sha256=result['sha256'],destination_id=target,authority=destination_authority)
    with ContinuityStore(destination,VirtualClock(),schema_target=10) as restored:
        assert restored.identity==store.identity
        assert restored.all('subject_cycles')==store.all('subject_cycles')
        assert restored.all('projects')==store.all('projects')
        assert restored.all('runtime_lease')==[]
        assert CommitmentService(restored,operator).get(cid).state=='ADOPTED'
        assert primary_user_view(restored,scope='lab',privacy_classes=('PERSONAL',)).spec.entity_id=='person-a'
        with pytest.raises(CoreError,match='QUARANTINED'):
            MemoryService(restored).entity('cannot-yet-write','PERSON')
        SubjectPackageService(restored,destination_authority).activate(transfer_id=manifest.transfer_id,destination_id=target,authority=destination_authority)
        newlease=RuntimeLease(restored,RuntimeConfig(schema_target=10,scopes=('lab',),entity_id='person-a'))
        assert newlease.acquire()>old_epoch
        assert MemoryService(restored).read(mid)['text']=='A fictional ongoing project and promise'
        newlease.release()
    with pytest.raises(CoreError,match='CLEAN_DESTINATION'):
        SubjectPackageService.import_quarantined(result['path'],tmp_path/'machine-b',expected_sha256=result['sha256'],destination_id=target,authority=destination_authority)


@pytest.mark.parametrize('copy_kind', ('backup', 'replay'))
def test_quarantined_review_copies_are_not_portable_migration_sources(subject, tmp_path, copy_kind):
    store, operator = subject
    _, memory_id = populated(store, operator)
    path = tmp_path / 'review' / 'self.db'
    getattr(store, copy_kind)(path)
    authority = PortableTransferAuthority()
    target = str(uuid4())
    package = tmp_path / 'review.zip'
    with ContinuityStore(path, store.clock, schema_target=store.schema_target) as review:
        assert MemoryService(review).read(memory_id) == MemoryService(store).read(memory_id)
        with pytest.raises(CoreError, match='PORTABLE_SOURCE_QUARANTINED'):
            SubjectPackageService(review, authority).export(
                package, destination_id=target, source_commit=BASE, authority=authority,
            )
        assert review.one('core_meta', 'portable.retired') is None
    assert not package.exists()
    assert store.one('core_meta', 'portable.retired') is None


def test_package_tamper_unknown_machine_metadata_and_target_rejected(subject,tmp_path):
    store,_=subject;authority=PortableTransferAuthority();target=str(uuid4())
    # Unknown host configuration is rejected, not filtered out of immutable history.
    store._put('core_meta',{'key':'provider.configuration','value_json':canonical({'credential_ref':'not-a-secret'})})
    service=SubjectPackageService(store,authority)
    with pytest.raises(CoreError,match='UNSUPPORTED_MACHINE_METADATA'):
        service.export(tmp_path/'blocked.zip',destination_id=target,source_commit=BASE,authority=authority)
    store.db.execute("DELETE FROM core_meta WHERE key='provider.configuration'")
    result=service.export(tmp_path/'subject.zip',destination_id=target,source_commit=BASE,authority=authority)
    with pytest.raises(CoreError,match='DESTINATION_MISMATCH'):
        SubjectPackageService.import_quarantined(result['path'],tmp_path/'bad',expected_sha256=result['sha256'],destination_id=str(uuid4()),authority=authority)
    data=bytearray((tmp_path/'subject.zip').read_bytes());data[-5]^=1
    (tmp_path/'bad.zip').write_bytes(data)
    with pytest.raises(CoreError,match='INTEGRITY'):
        verify_package(tmp_path/'bad.zip',expected_sha256=result['sha256'])


def test_deleted_sources_remain_erased_after_package_and_official_replay(subject,tmp_path):
    store,operator=subject;_,mid=populated(store,operator)
    MemoryService(store,operator).forget(mid,operator)
    authority=PortableTransferAuthority();target=str(uuid4())
    result=SubjectPackageService(store,authority).export(tmp_path/'deleted.zip',destination_id=target,source_commit=BASE,authority=authority)
    destination_authority=PortableTransferAuthority(destination_id=target,destination_root=tmp_path/'restored')
    path=SubjectPackageService.import_quarantined(result['path'],tmp_path/'restored',expected_sha256=result['sha256'],destination_id=target,authority=destination_authority)
    with ContinuityStore(path,store.clock,schema_target=10) as restored:
        with pytest.raises(CoreError,match='UNAVAILABLE'):MemoryService(restored).read(mid)
        restored.replay(tmp_path/'replayed'/'self.db')
    with ContinuityStore(tmp_path/'replayed'/'self.db',store.clock,schema_target=10) as replayed:
        with pytest.raises(CoreError,match='UNAVAILABLE'):MemoryService(replayed).read(mid)
        assert replayed.one('core_meta','recovery_quarantine')['value_json']=='true'


def test_portable_runtime_streams_the_database_for_export_and_import(subject, tmp_path, monkeypatch):
    store, operator = subject
    _, memory_id = populated(store, operator)
    target, authority = str(uuid4()), PortableTransferAuthority()
    package_path = tmp_path / 'subject.zip'
    real_read_bytes = Path.read_bytes
    real_zip_read = zipfile.ZipFile.read

    def read_bytes(path):
        if path.name in {'subject.sqlite', 'package.zip', 'subject.zip'}:
            pytest.fail('File was materialized instead of using a streamed operation')
        return real_read_bytes(path)

    def zip_read(archive, member, *args, **kwargs):
        name = member.filename if isinstance(member, zipfile.ZipInfo) else member
        if name == 'subject.sqlite':
            pytest.fail('Database ZIP member was materialized')
        return real_zip_read(archive, member, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    monkeypatch.setattr(zipfile.ZipFile, 'read', zip_read)
    result = SubjectPackageService(store, authority).export(
        package_path, destination_id=target, source_commit=BASE, authority=authority
    )
    from nana_core.continuity.portable import inspect_package
    manifest = inspect_package(package_path, expected_sha256=result['sha256'])
    assert manifest == result['manifest']
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    destination = SubjectPackageService.import_quarantined(
        package_path, root, expected_sha256=result['sha256'], destination_id=target, authority=receiver
    )
    with ContinuityStore(destination, store.clock, schema_target=10) as restored:
        assert restored.identity == store.identity
        assert restored.one('core_meta', 'recovery_quarantine')['value_json'] == 'true'
        assert MemoryService(restored).read(memory_id)['text'] == 'A fictional ongoing project and promise'


def test_portable_import_rejects_a_changed_database_before_publishing(subject, tmp_path):
    from hashlib import file_digest

    store, operator = subject
    populated(store, operator)
    target, authority = str(uuid4()), PortableTransferAuthority()
    original = tmp_path / 'subject.zip'
    SubjectPackageService(store, authority).export(
        original, destination_id=target, source_commit=BASE, authority=authority
    )
    changed = tmp_path / 'changed.zip'
    with zipfile.ZipFile(original) as existing, zipfile.ZipFile(changed, 'w') as archive:
        for name in existing.namelist():
            body = existing.read(name)
            archive.writestr(name, body + b'changed' if name == 'subject.sqlite' else body)
    with changed.open('rb') as stream:
        checksum = file_digest(stream, 'sha256').hexdigest()
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    with pytest.raises(CoreError, match='SUBJECT_PACKAGE_INTEGRITY'):
        SubjectPackageService.import_quarantined(
            changed, root, expected_sha256=checksum, destination_id=target, authority=receiver
        )
    assert not root.exists()
    assert not list(tmp_path.glob('.subject-receive-*'))


@pytest.mark.parametrize('payload', (None, b'changed synthetic body'))
def test_portable_export_checks_local_bodies_before_source_retirement(subject, tmp_path, payload):
    store, operator = subject
    _, memory_id = populated(store, operator)
    artifact_id = store.one('memories', memory_id)['payload_artifact_id']
    store.db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (payload, artifact_id))
    authority = PortableTransferAuthority()
    output = tmp_path / 'incomplete.zip'
    with pytest.raises(CoreError, match='PORTABLE_ARTIFACT_INTEGRITY'):
        SubjectPackageService(store, authority).export(
            output, destination_id=str(uuid4()), source_commit=BASE, authority=authority,
        )
    assert not output.exists()
    assert store.one('core_meta', 'portable.retired') is None


@pytest.mark.parametrize('external_reference', (False, True))
def test_portable_import_checks_local_bodies_before_publication(subject, tmp_path, external_reference):
    store, operator = subject
    _, memory_id = populated(store, operator)
    artifact_id = store.one('memories', memory_id)['payload_artifact_id']
    target, authority = str(uuid4()), PortableTransferAuthority()
    package = SubjectPackageService(store, authority).export(
        tmp_path / 'valid.zip', destination_id=target, source_commit=BASE, authority=authority,
    )
    changed = tmp_path / 'incomplete.zip'
    database = tmp_path / 'subject.sqlite'
    with zipfile.ZipFile(package['path']) as original:
        database.write_bytes(original.read('subject.sqlite'))
        manifest = json.loads(original.read('manifest.json'))
        privacy = original.read('privacy.json')
    db = sqlite3.connect(database)
    try:
        with db:
            db.execute('UPDATE artifacts SET payload=NULL WHERE artifact_id=?', (artifact_id,))
            if external_reference:
                db.execute('INSERT INTO core_meta VALUES (?,?)',
                           ('storage.cold-body.' + artifact_id, canonical('/synthetic/old-host/archive.db')))
    finally:
        db.close()
    data = database.read_bytes()
    manifest['files']['subject.sqlite'] = digest(data)
    with zipfile.ZipFile(changed, 'w') as archive:
        archive.writestr('subject.sqlite', data)
        archive.writestr('manifest.json', canonical(manifest))
        archive.writestr('privacy.json', privacy)
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    expected = 'PORTABLE_EXTERNAL_BODY_REFERENCE' if external_reference else 'PORTABLE_ARTIFACT_INTEGRITY'
    with pytest.raises(CoreError, match=expected):
        SubjectPackageService.import_quarantined(
            changed, root, expected_sha256=digest(changed.read_bytes()), destination_id=target, authority=receiver,
        )
    assert not root.exists()
    assert not list(tmp_path.glob('.subject-receive-*'))


def test_portable_activation_keeps_quarantine_when_an_imported_body_is_lost(subject, tmp_path):
    store, _ = subject
    with store.transaction('synthetic.portable_body') as tx:
        artifact_id = tx.artifact(b'A synthetic retained body outside the memory index')
    source, target = PortableTransferAuthority(), str(uuid4())
    package = SubjectPackageService(store, source).export(
        tmp_path / 'valid.zip', destination_id=target, source_commit=BASE, authority=source,
    )
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    database = SubjectPackageService.import_quarantined(
        package['path'], root, expected_sha256=package['sha256'], destination_id=target, authority=receiver,
    )
    with ContinuityStore(database, store.clock, schema_target=store.schema_target) as restored:
        restored.db.execute('UPDATE artifacts SET payload=NULL WHERE artifact_id=?', (artifact_id,))
        with pytest.raises(CoreError, match='PORTABLE_ARTIFACT_INTEGRITY'):
            SubjectPackageService(restored, receiver).activate(
                transfer_id=package['manifest'].transfer_id, destination_id=target, authority=receiver,
            )
        assert restored.one('core_meta', 'recovery_quarantine')['value_json'] == 'true'
        assert json.loads(restored.one('core_meta', 'portable.received')['value_json'])['state'] == 'QUARANTINED'


def test_portable_import_does_not_publish_a_bundle_with_invalid_lineage(subject, tmp_path):
    from hashlib import file_digest

    store, operator = subject
    populated(store, operator)
    target, authority = str(uuid4()), PortableTransferAuthority()
    original = tmp_path / 'subject.zip'
    SubjectPackageService(store, authority).export(
        original, destination_id=target, source_commit=BASE, authority=authority
    )
    changed = tmp_path / 'wrong-cutoff.zip'
    with zipfile.ZipFile(original) as existing, zipfile.ZipFile(changed, 'w') as archive:
        for name in existing.namelist():
            body = existing.read(name)
            if name == 'manifest.json':
                manifest = json.loads(body)
                manifest['export_event_cutoff'] += 1
                body = json.dumps(manifest).encode()
            archive.writestr(name, body)
    with changed.open('rb') as stream:
        checksum = file_digest(stream, 'sha256').hexdigest()
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    with pytest.raises(CoreError, match='PORTABLE_LINEAGE_INVALID'):
        SubjectPackageService.import_quarantined(
            changed, root, expected_sha256=checksum, destination_id=target, authority=receiver
        )
    assert not root.exists()


def test_definitely_oversized_export_does_not_retire_the_source(subject, tmp_path, monkeypatch):
    from nana_core.continuity import portable

    store, _ = subject
    authority = PortableTransferAuthority()
    target = str(uuid4())
    with store.transaction('synthetic.large_body') as tx:
        tx.artifact(b'x' * (256 * 1024))
    monkeypatch.setattr(portable, 'MAX_PACKAGE', 128 * 1024)
    path = tmp_path / 'too-large.zip'
    with pytest.raises(CoreError, match='PORTABLE_PACKAGE_SIZE_LIMIT'):
        SubjectPackageService(store, authority).export(
            path, destination_id=target, source_commit=BASE, authority=authority
        )
    assert not path.exists()
    assert not store.one('core_meta', 'portable.retired')
    MemoryService(store).entity('still-writable', 'PERSON')


def test_large_multibyte_event_history_is_rejected_before_retirement(subject, tmp_path, monkeypatch):
    from nana_core.continuity import portable

    store, _ = subject
    with store.transaction('synthetic.large_event', {'text': '归' * (52 * 1024)}):
        pass
    monkeypatch.setattr(portable, 'MAX_PACKAGE', 128 * 1024)
    authority = PortableTransferAuthority()
    path = tmp_path / 'large-history.zip'
    with pytest.raises(CoreError, match='PORTABLE_PACKAGE_SIZE_LIMIT'):
        SubjectPackageService(store, authority).export(
            path, destination_id=str(uuid4()), source_commit=BASE, authority=authority,
        )
    assert not path.exists()
    assert store.one('core_meta', 'portable.retired') is None
    MemoryService(store).entity('authority-remains-available', 'PERSON')


def test_portable_import_can_retry_after_publication_failure(subject, tmp_path, monkeypatch):
    import os

    store, operator = subject
    _, memory_id = populated(store, operator)
    target, authority = str(uuid4()), PortableTransferAuthority()
    package = SubjectPackageService(store, authority).export(
        tmp_path / 'subject.zip', destination_id=target, source_commit=BASE, authority=authority
    )
    root = tmp_path / 'receiver'
    receiver = PortableTransferAuthority(destination_id=target, destination_root=root)
    link = os.link

    def fail_database_link(source, target):
        if target == root / 'self.db':
            assert (root / 'self.db.privacy.json').is_file()
            raise OSError('SYNTHETIC interrupted publication')
        return link(source, target)

    def import_package():
        return SubjectPackageService.import_quarantined(
            package['path'], root, expected_sha256=package['sha256'], destination_id=target, authority=receiver
        )

    with monkeypatch.context() as patch:
        patch.setattr(os, 'link', fail_database_link)
        with pytest.raises(OSError, match='SYNTHETIC interrupted publication'):
            import_package()
    assert not root.exists()
    with ContinuityStore(import_package(), store.clock, schema_target=10) as restored:
        assert restored.identity == store.identity
        assert restored.one('core_meta', 'recovery_quarantine')['value_json'] == 'true'
        assert MemoryService(restored).read(memory_id)['text'] == 'A fictional ongoing project and promise'


def test_destination_binding_and_old_grants_do_not_migrate_as_authority(subject,tmp_path):
    from nana_core.actions import ActionKernel
    from nana_core.contracts import GrantSpec
    from nana_core.continuity.autonomy.fixture_effects import OfflineEffectPort
    store,operator=subject
    kernel=ActionKernel(store,OfflineEffectPort(store.identity['identity_id'],tmp_path/'world.fixture.json'),operator)
    now=store.clock.utc_now_us()
    grant=kernel.grant(GrantSpec(capabilities=('reading.source.read',),resources=('synthetic://source/one',),not_before_us=now,expires_at_us=now+100000000),operator)
    kernel.set_budgets({'write_attempts':2,'external_requests':2,'cost_micro_units':2},operator)
    controller=PortableTransferAuthority();target=str(uuid4())
    package=SubjectPackageService(store,controller).export(tmp_path/'authority.zip',destination_id=target,source_commit=BASE,authority=controller)
    destination=PortableTransferAuthority(destination_id=target,destination_root=tmp_path/'bound')
    with pytest.raises(CoreError,match='DESTINATION_BINDING'):
        SubjectPackageService.import_quarantined(package['path'],tmp_path/'other',expected_sha256=package['sha256'],destination_id=target,authority=destination)
    path=SubjectPackageService.import_quarantined(package['path'],tmp_path/'bound',expected_sha256=package['sha256'],destination_id=target,authority=destination)
    with ContinuityStore(path,store.clock,schema_target=10) as restored:
        # This is history until explicit activation; quarantine prevents realization.
        manifest=package['manifest']
        SubjectPackageService(restored,destination).activate(transfer_id=manifest.transfer_id,destination_id=target,authority=destination)
        assert restored.one('grants',grant)['revoked']==1
        assert all(b['limit_value']==b['spent'] for b in restored.all('budgets'))
        assert restored.one('core_meta','cloud.shadow_runtime')
        with pytest.raises(CoreError,match='ALREADY_ACTIVATED'):
            SubjectPackageService(restored,destination).activate(transfer_id=manifest.transfer_id,destination_id=target,authority=destination)


@pytest.mark.parametrize('index_name',('memory_source_binding','memory_user_note_lookup'))
def test_rebuildable_index_substitution_is_not_ignored(subject, tmp_path,index_name):
    store, operator = subject
    store.db.execute('DROP INDEX '+index_name)
    store.db.execute('CREATE INDEX '+index_name+' ON memories(scope)')
    authority = PortableTransferAuthority()
    with pytest.raises(CoreError, match='PORTABLE_SCHEMA_DRIFT'):
        SubjectPackageService(store, authority).export(
            tmp_path/'bad-index.zip', destination_id=str(uuid4()), source_commit=BASE, authority=authority)
    assert store.one('core_meta', 'portable.retired') is None


def test_ordinary_sql_names_are_not_skipped_as_internal_schema(subject, tmp_path):
    store, _ = subject
    store.db.execute('CREATE TABLE sqliteLegacy (unused TEXT)')
    authority = PortableTransferAuthority()
    with pytest.raises(CoreError, match='PORTABLE_SCHEMA_DRIFT'):
        SubjectPackageService(store, authority).export(
            tmp_path / 'unrecognized-schema.zip', destination_id=str(uuid4()), source_commit=BASE, authority=authority,
        )
    assert store.one('core_meta', 'portable.retired') is None
