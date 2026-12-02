"""Offline, single-lineage transfer using the existing backup/quarantine protocol.

Not a live clone/fork or distributed anti-copy authority. Source retirement is
irreversible through this API; a failed export can be retried for the SAME target.
The trusted operator must carry the one package to its configured destination.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
from typing import Literal
from uuid import UUID
import zipfile
from pydantic import Field
from ..contracts import CoreError, DTO
from ..storage import canonical, digest, uid
from ..storage.development_schema import LATEST, install
from ..json_support import unique_object
from .privacy import _atomic
from .store import ContinuityStore, active_cold_layout, has_cold_bodies

MAX_PACKAGE=64*1024*1024
_FILES={'subject.sqlite','privacy.json','manifest.json'}
_META={'recovery_quarantine','cloud.shadow_runtime','self.subject_revision','governance.registry','governance.clock',
       'auth_high_water_us','portable.retired','portable.received','runtime.epoch_floor'}
_TRANSIENT={'runtime.managed','runtime.health','runtime.life_control','runtime.routine_review'}

class PortableTransferAuthority:
    """Trusted offline application construction, not Subject/ModelPort authority."""
    def __init__(self, *, destination_id=None, destination_root=None):
        if (destination_id is None) != (destination_root is None):
            raise CoreError('PORTABLE_DESTINATION_BINDING_REQUIRED')
        self.destination_id=destination_id
        self.destination_root=Path(destination_root).absolute() if destination_root is not None else None

    def assert_destination(self, destination_id, root):
        if self.destination_id!=destination_id or self.destination_root!=Path(root).absolute():
            raise CoreError('PORTABLE_DESTINATION_BINDING_REQUIRED')

class SubjectPackageManifest(DTO):
    format: Literal['SUBJECT_PACKAGE_V1'] = 'SUBJECT_PACKAGE_V1'
    operation: Literal['OFFLINE_TRANSFER_NOT_FORK'] = 'OFFLINE_TRANSFER_NOT_FORK'
    domain: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'
    transfer_id: str
    destination_id: str
    identity_id: str
    identity_revision: int = Field(ge=1)
    source_commit: str = Field(pattern=r'^[0-9a-f]{40}$')
    source_schema: int = Field(ge=7,le=13)
    export_event_cutoff: int = Field(ge=1)
    exported_at_us: int = Field(ge=0)
    epoch_floor: int = Field(ge=0)
    schema_digest: str
    files: dict[str,str]
    pending_effects: bool = False
    excluded: tuple[str,...] = ('credentials','provider_instances','embedding_cache','runtime_lease','runtime_health','machine_paths','external_execution_authority')


class SubjectForkProposal(DTO):
    """Reserved semantic distinction; no implementation can activate a fork."""
    operation: Literal['FORK_REQUIRES_NEW_IDENTITY'] = 'FORK_REQUIRES_NEW_IDENTITY'
    source_identity_id: str
    parent_lineage_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    state: Literal['NOT_IMPLEMENTED_NOT_AUTHORITY'] = 'NOT_IMPLEMENTED_NOT_AUTHORITY'


def _schema_rows(db):
    return [tuple(row) for row in db.execute(
        "SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"
    )]


def _schema_digest(db):
    return digest(_schema_rows(db))


def _expected_schema(version):
    from ..storage import sqlite_store
    db=sqlite3.connect(':memory:',isolation_level=None)
    try:
        db.executescript(Path(sqlite_store.__file__).with_name('schema_v1.sql').read_text())
        install(db,1,version)
        return _schema_digest(db)
    finally:db.close()


def _check_export_schema(db, expected_digest, *, strip_lookup_indexes=False):
    from .store import REBUILDABLE_LOOKUP_INDEXES

    rows = []
    lookup_indexes = []
    for kind, name, sql in _schema_rows(db):
        expected = REBUILDABLE_LOOKUP_INDEXES.get(name)
        if expected is None:
            rows.append((kind, name, sql))
        elif kind == 'index' and sql == expected:
            lookup_indexes.append(name)
        else:
            raise CoreError('PORTABLE_SCHEMA_DRIFT')
    if digest(rows) != expected_digest:
        raise CoreError('PORTABLE_SCHEMA_DRIFT')
    if strip_lookup_indexes:
        for name in lookup_indexes:
            db.execute('DROP INDEX ' + name)


def _check_local_bodies(db):
    # Portable databases carry the bytes, including those needed by legacy
    # readers. Read BLOBs incrementally under the caller's private Store lock.
    if has_cold_bodies(db):
        raise CoreError('PORTABLE_EXTERNAL_BODY_REFERENCE')
    for rowid, checksum, completeness, payload_type in db.execute(
        'SELECT rowid,sha256,completeness,typeof(payload) FROM artifacts'
    ):
        if completeness == 'UNAVAILABLE' and payload_type == 'null' and checksum == '':
            continue
        if completeness != 'COMPLETE' or payload_type != 'blob':
            raise CoreError('PORTABLE_ARTIFACT_INTEGRITY')
        computed = hashlib.sha256()
        with db.blobopen('artifacts', 'payload', rowid, readonly=True) as payload:
            for block in iter(lambda: payload.read(128 * 1024), b''):
                computed.update(block)
        if computed.hexdigest() != checksum:
            raise CoreError('PORTABLE_ARTIFACT_INTEGRITY')


def _manifest(raw):
    try:
        obj=json.loads(raw,object_pairs_hook=unique_object)
        m=SubjectPackageManifest.model_validate_json(canonical(obj))
        if str(UUID(m.transfer_id))!=m.transfer_id or str(UUID(m.destination_id))!=m.destination_id or str(UUID(m.identity_id))!=m.identity_id:
            raise ValueError()
        if set(m.files)!={'subject.sqlite','privacy.json'} or any(not re.fullmatch('[0-9a-f]{64}',v) for v in m.files.values()):raise ValueError()
        return m
    except (ValueError,TypeError,KeyError):raise CoreError('SUBJECT_PACKAGE_MANIFEST_INVALID') from None


@contextmanager
def _checked_package(path, expected_sha256):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise CoreError('SUBJECT_PACKAGE_PATH_INVALID') from None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PACKAGE:
            raise CoreError('SUBJECT_PACKAGE_PATH_INVALID')
        try:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected_sha256:
                raise ValueError()
            with zipfile.ZipFile(stream) as archive:
                infos = archive.infolist()
                if (len(infos) != 3 or {entry.filename for entry in infos} != _FILES
                        or any(stat.S_ISLNK(entry.external_attr >> 16) for entry in infos)
                        or sum(entry.file_size for entry in infos) > MAX_PACKAGE):
                    raise ValueError()
                manifest_bytes = archive.read('manifest.json')
                manifest = _manifest(manifest_bytes)
                if manifest.schema_digest != _expected_schema(manifest.source_schema):
                    raise ValueError()
                yield manifest, manifest_bytes, archive
                current = os.fstat(stream.fileno())
                if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                    current.st_size, current.st_mtime_ns, current.st_ctime_ns
                ):
                    raise ValueError()
        except (ValueError, OSError, zipfile.BadZipFile, RuntimeError):
            raise CoreError('SUBJECT_PACKAGE_INTEGRITY') from None


def _check_payloads(manifest, archive, *, database=None):
    privacy = archive.read('privacy.json')
    if digest(privacy) != manifest.files['privacy.json']:
        raise CoreError('SUBJECT_PACKAGE_INTEGRITY')
    checksum = hashlib.sha256()
    with archive.open('subject.sqlite') as source:
        for block in iter(lambda: source.read(128 * 1024), b''):
            checksum.update(block)
            if database is not None:
                database.write(block)
    if checksum.hexdigest() != manifest.files['subject.sqlite']:
        raise CoreError('SUBJECT_PACKAGE_INTEGRITY')
    return privacy


def inspect_package(path, *, expected_sha256):
    """Verify a transfer using bounded database I/O and return just its manifest."""
    with _checked_package(path, expected_sha256) as (manifest, _, archive):
        _check_payloads(manifest, archive)
    return manifest


def verify_package(path, *, expected_sha256):
    """Compatibility interface for callers that explicitly need member bytes."""
    with _checked_package(path, expected_sha256) as (manifest, manifest_bytes, archive):
        files = {name: archive.read(name) for name in manifest.files}
        if any(digest(files[name]) != sha for name, sha in manifest.files.items()):
            raise CoreError('SUBJECT_PACKAGE_INTEGRITY')
    return manifest, {**files, 'manifest.json': manifest_bytes}


class SubjectPackageService:
    def __init__(self,store,authority:PortableTransferAuthority):
        if type(authority) is not PortableTransferAuthority:raise CoreError('PORTABLE_CONTROLLER_REQUIRED')
        self._store,self._authority=store,authority
    def _auth(self,authority):
        if authority is not self._authority:raise CoreError('PORTABLE_CONTROLLER_REQUIRED')
    def _offline(self, *, pending_effects=False):
        s=self._store
        if getattr(s,'_runtime_guard',None):raise CoreError('PORTABLE_STOP_RUNTIME_FIRST')
        if s.schema_target>=8:
            lease=s.one('runtime_lease',s.identity['identity_id'])
            if lease and lease['state']=='ACTIVE':raise CoreError('PORTABLE_STOP_RUNTIME_FIRST')
            if s.db.execute("SELECT 1 FROM runtime_queue WHERE state='PROCESSING'").fetchone() or s.db.execute("SELECT 1 FROM runtime_cognition_calls WHERE state='RESERVED'").fetchone():raise CoreError('PORTABLE_UNRESOLVED_COGNITION')
        if not pending_effects and (s.db.execute("SELECT 1 FROM actions WHERE state IN ('READY','DISPATCHING','PENDING_VERIFY','UNKNOWN')").fetchone() or s.db.execute("SELECT 1 FROM budgets WHERE held>0").fetchone()):
            raise CoreError('PORTABLE_UNRESOLVED_EFFECT')
        from .accounting import portable_usage_metadata
        unknown={r['key'] for r in s.all('core_meta') if r['key'] not in _META|_TRANSIENT and not portable_usage_metadata(s,r)}
        if unknown:raise CoreError('PORTABLE_UNSUPPORTED_MACHINE_METADATA')
        # Journal entries are never rewritten to strip an accidental credential.
        # Reject unsupported metadata instead of exporting it from an older event.
        for row in s.db.execute('SELECT data_json FROM events'):
            for c in json.loads(row[0])['changes']:
                if c['table']=='core_meta' and c['row']['key'] not in _META|_TRANSIENT and not portable_usage_metadata(s,c['row']):
                    raise CoreError('PORTABLE_UNSUPPORTED_MACHINE_METADATA')
                if c['table']=='runtime_lease' or (c['table']=='core_meta' and c['row']['key'] in _TRANSIENT):
                    raise CoreError('PORTABLE_HOST_METADATA_IN_HISTORY')
    def export(self,path,*,destination_id,source_commit,authority,pending_effects=False):
        self._auth(authority);s=self._store;path=Path(path)
        try:
            if str(UUID(destination_id))!=destination_id or not re.fullmatch('[0-9a-f]{40}',source_commit):raise ValueError()
        except (ValueError,TypeError):raise CoreError('PORTABLE_TRANSFER_SPEC_INVALID') from None
        if path.exists() or path.is_symlink():raise CoreError('DESTINATION_EXISTS')
        if type(pending_effects) is not bool:raise CoreError('PORTABLE_TRANSFER_SPEC_INVALID')
        source_mode = s.one('core_meta', 'recovery_quarantine')
        if source_mode is None or source_mode['value_json'] != 'false':
            raise CoreError('PORTABLE_SOURCE_QUARANTINED')
        if active_cold_layout(s.db):
            raise CoreError('PORTABLE_COLD_ROLLBACK_REQUIRED')
        self._offline(pending_effects=pending_effects);s.ensure_privacy_current()
        # These bytes occupy separate SQLite fields and survive VACUUM. Even
        # before accounting for page overhead, they must fit in the package.
        body_bytes = s.db.execute('SELECT coalesce(sum(length(payload)), 0) FROM artifacts').fetchone()[0]
        event_bytes = s.db.execute('SELECT coalesce(sum(length(CAST(data_json AS BLOB))), 0) FROM events').fetchone()[0]
        if body_bytes + event_bytes >= MAX_PACKAGE:
            raise CoreError('PORTABLE_PACKAGE_SIZE_LIMIT')
        _check_local_bodies(s.db)
        schema_sha = _expected_schema(s.schema_target)
        _check_export_schema(s.db, schema_sha)
        old=s.one('core_meta','portable.retired')
        if old:
            transfer=json.loads(old['value_json'])
            if (transfer['destination_id'],transfer['source_commit'],transfer.get('pending_effects',False))!=(destination_id,source_commit,pending_effects):raise CoreError('PORTABLE_SOURCE_ALREADY_RETIRED')
        else:
            lease=s.one('runtime_lease',s.identity['identity_id']) if s.schema_target>=8 else None
            floor=s.one('core_meta','runtime.epoch_floor')
            transfer={'transfer_id':uid(),'destination_id':destination_id,'source_commit':source_commit,
                'pending_effects':pending_effects,
                'epoch_floor':max(lease['epoch'] if lease else 0,json.loads(floor['value_json']) if floor else 0),
                'exported_at_us':s.clock.utc_now_us()}
            # Existing stopped-runtime fence is satisfied by a trusted maintenance
            # guard while exclusive Store flock remains held. No second runtime.
            prior=getattr(s,'_runtime_guard',None)
            s._runtime_guard=lambda: None
            try:
                with s.transaction('portable.source_retired',transfer) as tx:
                    tx.put('core_meta',{'key':'portable.retired','value_json':canonical(transfer)})
            finally:s._runtime_guard=prior
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.subject-package-',dir=path.parent) as name:
            root=Path(name);dbpath=root/'subject.sqlite'
            s.backup(dbpath)  # official managed, deletion-aware, quarantined backup
            db=sqlite3.connect(dbpath,isolation_level=None)
            try:
                if s.schema_target>=8:db.execute('DELETE FROM runtime_lease')
                if s.schema_target>=11:db.execute('UPDATE jobs SET owner_epoch=NULL')
                db.execute("DELETE FROM core_meta WHERE key IN ("+",".join("?" for _ in _TRANSIENT)+")",tuple(sorted(_TRANSIENT)))
                db.execute("INSERT OR REPLACE INTO core_meta VALUES('runtime.epoch_floor',?)",(canonical(transfer['epoch_floor']),))
                # Only exact, known rebuildable indexes stay behind on the host.
                _check_export_schema(db, schema_sha, strip_lookup_indexes=True)
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)');db.execute('VACUUM')
            finally:db.close()
            privacy=s.privacy.read()
            portable_privacy={'schema_version':1,'identity_id':privacy['identity_id'],'intents':privacy['intents']}
            privacy_bytes = canonical(portable_privacy).encode()
            with dbpath.open('rb') as database:
                database_checksum = hashlib.file_digest(database, 'sha256').hexdigest()
            cutoff=s.db.execute('SELECT max(seq) FROM events').fetchone()[0]
            m=SubjectPackageManifest(**transfer,identity_id=s.identity['identity_id'],identity_revision=s.identity['revision'],source_schema=s.schema_target,
                export_event_cutoff=cutoff,schema_digest=schema_sha,
                files={'subject.sqlite': database_checksum, 'privacy.json': digest(privacy_bytes)})
            metadata = {'manifest.json': m.model_dump_json().encode(), 'privacy.json': privacy_bytes}
            output=root/'package.zip'
            with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as z:
                for key in sorted(_FILES):
                    info=zipfile.ZipInfo(key,date_time=(1980,1,1,0,0,0));info.external_attr=0o100600<<16;info.compress_type=zipfile.ZIP_DEFLATED
                    if key == 'subject.sqlite':
                        info.file_size = dbpath.stat().st_size
                        with dbpath.open('rb') as database, z.open(info, 'w') as member:
                            shutil.copyfileobj(database, member, length=128 * 1024)
                    else:
                        z.writestr(info, metadata[key])
            with output.open('rb') as stream:
                sha = hashlib.file_digest(stream, 'sha256').hexdigest()
                os.fsync(stream.fileno())
            inspect_package(output, expected_sha256=sha)
            # Atomic, no overwrite; publish only a fully verified archive.
            os.link(output,path);path.chmod(0o600)
            fd=os.open(path.parent,os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        return {'path':str(path),'sha256':sha,'bytes':path.stat().st_size,'manifest':m}

    @staticmethod
    def import_quarantined(path,destination,*,expected_sha256,destination_id,authority):
        if type(authority) is not PortableTransferAuthority:raise CoreError('PORTABLE_CONTROLLER_REQUIRED')
        root=Path(destination)
        dbpath=root/'self.db'
        with tempfile.TemporaryDirectory(prefix='.subject-receive-', dir=root.parent) as scratch:
            staged = Path(scratch) / 'self.db'
            with _checked_package(path, expected_sha256) as (m, _, archive):
                if destination_id != m.destination_id:
                    raise CoreError('PORTABLE_DESTINATION_MISMATCH')
                authority.assert_destination(destination_id, destination)
                if root.exists() or root.is_symlink():
                    raise CoreError('PORTABLE_CLEAN_DESTINATION_REQUIRED')
                with staged.open('xb') as database:
                    raw_privacy = _check_payloads(m, archive, database=database)
            privacy = json.loads(raw_privacy, object_pairs_hook=unique_object)
            if not isinstance(privacy, dict) or set(privacy) != {'schema_version', 'identity_id', 'intents'} or privacy['identity_id'] != m.identity_id:
                raise CoreError('PORTABLE_PRIVACY_INVALID')
            staged.chmod(0o600)
            _qualify_import(staged, m, privacy, expected_sha256)
            staged_anchor = staged.with_suffix('.db.privacy.json')
            destination_anchor = dbpath.with_suffix('.db.privacy.json')
            _atomic(staged_anchor, {**privacy, 'backups': [str(dbpath.resolve())]})

            # Publish the verified pair without reopening the ZIP. Put its
            # withdrawal anchor in place before exposing the database.
            root.mkdir(mode=0o700)
            published = []
            try:
                for source, target in ((staged_anchor, destination_anchor), (staged, dbpath)):
                    os.link(source, target)
                    published.append(target)
                for directory in (root, root.parent):
                    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            except OSError:
                for target in reversed(published):
                    target.unlink()
                root.rmdir()
                raise
        return dbpath

    def activate(self,*,transfer_id,destination_id,authority):
        self._auth(authority);s=self._store
        row=s.one('core_meta','portable.received')
        received=json.loads(row['value_json']) if row else None
        self._offline(pending_effects=bool(received and received.get('pending_effects')))
        if not received or (received['transfer_id'],received['destination_id'])!=(transfer_id,destination_id):raise CoreError('PORTABLE_ACTIVATION_MISMATCH')
        authority.assert_destination(destination_id,s.path.parent)
        if received['state']=='ACTIVE':raise CoreError('PORTABLE_ALREADY_ACTIVATED')
        s.ensure_privacy_current()
        _check_local_bodies(s.db)
        def guard():
            current=json.loads(s.one('core_meta','portable.received')['value_json'])
            if current!=received:raise CoreError('PORTABLE_ACTIVATION_STALE')
        s._portable_activation_guard=guard
        try:
            from .memory import MemoryService
            MemoryService(s).rebuild_index()
            with s.transaction('portable.destination_activated',{'transfer_id':transfer_id,'destination_id':destination_id}) as tx:
                for grant in s.all('grants'):tx.update('grants',grant['grant_id'],revoked=1)
                # Unknown effects carry their reservations forward conservatively:
                # account held cost as spent, never refund or mint new headroom.
                for budget in s.all('budgets'):tx.update('budgets',budget['dimension'],limit_value=budget['spent']+budget['held'],spent=budget['spent']+budget['held'],held=0)
                for hold in s.all('budget_holds'):
                    if hold['status']=='HELD':tx.update('budget_holds',hold['hold_id'],status='SPENT')
                tx.put('core_meta',{'key':'recovery_quarantine','value_json':'false'})
                tx.put('core_meta',{'key':'portable.received','value_json':canonical({**received,'state':'ACTIVE'})})
        finally:del s._portable_activation_guard
        return s.identity['identity_id']


def _qualify_import(staged, manifest, privacy, package_sha256):
    db = sqlite3.connect(staged, isolation_level=None)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        if (db.execute('PRAGMA user_version').fetchone()[0] != manifest.source_schema
                or _schema_digest(db) != manifest.schema_digest
                or db.execute('PRAGMA quick_check').fetchone()[0] != 'ok'
                or db.execute('PRAGMA foreign_key_check').fetchone()):
            raise CoreError('PORTABLE_DATABASE_INVALID')
        identity = db.execute('SELECT identity_id,revision FROM identities').fetchone()
        if identity != (manifest.identity_id, manifest.identity_revision):
            raise CoreError('PORTABLE_IDENTITY_MISMATCH')
        quarantine = db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()
        retired = db.execute("SELECT value_json FROM core_meta WHERE key='portable.retired'").fetchone()
        transfer = json.loads(retired[0]) if retired else {}
        if (quarantine != ('true',) or not isinstance(transfer, dict) or transfer.get('transfer_id') != manifest.transfer_id
                or transfer.get('destination_id') != manifest.destination_id
                or transfer.get('pending_effects', False) != manifest.pending_effects
                or db.execute('SELECT max(seq) FROM events').fetchone()[0] != manifest.export_event_cutoff):
            raise CoreError('PORTABLE_LINEAGE_INVALID')
        _check_local_bodies(db)
        received = {'state': 'QUARANTINED', 'transfer_id': manifest.transfer_id,
                    'destination_id': manifest.destination_id, 'package_sha256': package_sha256,
                    'pending_effects': manifest.pending_effects}
        db.execute('BEGIN IMMEDIATE')
        db.execute("DELETE FROM core_meta WHERE key='portable.retired'")
        db.execute("INSERT OR REPLACE INTO core_meta VALUES('portable.received',?)", (canonical(received),))
        db.execute('COMMIT')
    finally:
        db.close()
    # Apply deletion intents using the original store and journal before exposure.
    _atomic(staged.with_suffix('.db.privacy.json'), {**privacy, 'backups': [str(staged.resolve())]})
    with ContinuityStore(staged, schema_target=manifest.source_schema) as store:
        store.ensure_privacy_current()
