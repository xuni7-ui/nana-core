"""Managed cold views and body placement under the original Store authority.

Sealed backups drop only known rebuildable indexes. Explicit stopped changes
can relocate retained note bodies while preserving the original event chain.
Source correction and the withdrawal journal take precedence over a snapshot.
"""
import fcntl
import hashlib
from contextlib import contextmanager
from itertools import zip_longest
import json
import os
from pathlib import Path
import sqlite3
import stat
import zlib

from ..actions import OperatorAuthority
from ..contracts import CoreError
from ..json_support import unique_object
from ..storage import canonical, digest
from .privacy import _atomic, _load
from ..storage.development_schema import ACTIVE_COLD_LAYOUT, COMPACT_COLD_LAYOUT, LATEST
from .store import COLD_BODY_PREFIX, ContinuityStore, REBUILDABLE_LOOKUP_INDEXES, active_cold_layout, cold_layout_contract


COMPACT_ARCHIVE_KEY = 'storage.compact-note-archive'
MAX_NOTE_BYTES = 2048 * 4

# The original PrivacyJournal, including legacy writers after a rollback,
# uses these same column names to erase its projected memory/evidence rows.
# Version zero with tables also keeps ordinary Store initialization fenced.
_COMPACT_ARCHIVE_SCHEMA = """
CREATE TABLE identities (identity_id TEXT PRIMARY KEY);
CREATE TABLE core_meta (key TEXT PRIMARY KEY,value_json TEXT NOT NULL);
CREATE TABLE artifacts (
    artifact_id TEXT PRIMARY KEY, sha256 TEXT, completeness TEXT, created_event_id TEXT, payload BLOB
);
CREATE TABLE memories (
    memory_id TEXT PRIMARY KEY, source_evidence_id TEXT, payload_artifact_id TEXT,
    lifecycle TEXT, assessment TEXT, updated_at_us INTEGER
);
CREATE TABLE continuity_evidence (evidence_id TEXT PRIMARY KEY, payload_artifact_id TEXT, state TEXT);
CREATE TABLE memory_dependencies (parent_kind TEXT,parent_id TEXT,memory_id TEXT);
CREATE TABLE memory_terms (memory_id TEXT);
CREATE TABLE events (
    event_id TEXT PRIMARY KEY, kind TEXT, schema_version INTEGER, identity_id TEXT,
    observed_at_us INTEGER, recorded_at_us INTEGER, data_json TEXT
);
"""


def _is_compact_archive(db):
    return db.execute('SELECT value_json FROM core_meta WHERE key=?', (COMPACT_ARCHIVE_KEY,)).fetchone() == ('1',)


def _unpack_note(payload):
    if not isinstance(payload, bytes) or len(payload) > MAX_NOTE_BYTES + 64:
        raise CoreError('COLD_HISTORY_INTEGRITY')
    try:
        decoder = zlib.decompressobj()
        body = decoder.decompress(payload, MAX_NOTE_BYTES + 1)
    except zlib.error:
        raise CoreError('COLD_HISTORY_INTEGRITY') from None
    if len(body) > MAX_NOTE_BYTES or not decoder.eof or decoder.unused_data:
        raise CoreError('COLD_HISTORY_INTEGRITY')
    return body


def _signature(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise CoreError('COLD_HISTORY_PRIVATE_FILE_REQUIRED')
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def _file_digest(path):
    result=hashlib.sha256()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        for part in iter(lambda:stream.read(1<<20),b''):result.update(part)
    return result.hexdigest()


def _require_checkpointed(path):
    for suffix in ('-wal','-journal'):
        try:
            sidecar=Path(str(path)+suffix).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(sidecar.st_mode) or sidecar.st_size:
            raise CoreError('COLD_HISTORY_UNCHECKPOINTED')


def _same_body_binding(snapshot, current):
    # Confidence is assessed in the live Store. Its timestamp and value can
    # change while the archived body, provenance and read scope stay fixed.
    return dict(snapshot,confidence=current['confidence'],updated_at_us=current['updated_at_us']) == current


def _check_artifacts(snapshot, live):
    # The archive's checksum alone cannot bind its bytes to the live source.
    archived = snapshot.execute('SELECT artifact_id,sha256,completeness,payload FROM artifacts ORDER BY artifact_id')
    originals = live.execute('SELECT artifact_id,sha256,completeness FROM artifacts ORDER BY artifact_id')
    for copy, original in zip_longest(archived, originals):
        if copy is None or original is None or copy[:3] != tuple(original):
            raise CoreError('COLD_HISTORY_ARTIFACT_SOURCE_MISMATCH')
        _, checksum, completeness, payload = copy
        valid = (isinstance(payload, bytes) and digest(payload)==checksum
                 if completeness=='COMPLETE' else payload is None and checksum=='')
        if not valid:
            raise CoreError('COLD_HISTORY_ARTIFACT_INTEGRITY')


def _check_dependencies(db):
    """SQLite FK checks do not cover polymorphic source IDs."""
    for table,kind,parent,key in (
        ('memory_dependencies','MEMORY','memories','memory_id'),
        ('memory_dependencies','EVIDENCE','continuity_evidence','evidence_id'),
        ('record_dependencies','MEMORY','memories','memory_id'),
        ('record_dependencies','RECORD','continuity_records','record_id'),
    ):
        sql=('SELECT 1 FROM '+table+' d LEFT JOIN '+parent+' p ON p.'+key+'=d.parent_id '
             'WHERE d.parent_kind=? AND p.'+key+' IS NULL LIMIT 1')
        if db.execute(sql,(kind,)).fetchone():raise CoreError('COLD_HISTORY_DEPENDENCY_INTEGRITY')


def _check_withdrawal_links(snapshot, live):
    # The privacy journal walks these links inside each restored copy.
    # Valid foreign keys do not establish that an edge survived the copy.
    for query in (
        'SELECT * FROM memory_dependencies ORDER BY link_id',
        'SELECT * FROM record_dependencies ORDER BY link_id',
        'SELECT memory_id,source_evidence_id,payload_artifact_id FROM memories ORDER BY memory_id',
        'SELECT evidence_id,payload_artifact_id FROM continuity_evidence ORDER BY evidence_id',
        'SELECT record_id,payload_artifact_id FROM continuity_records ORDER BY record_id',
    ):
        for copied, original in zip_longest(snapshot.execute(query), live.execute(query)):
            if copied is None or original is None or copied != tuple(original):
                raise CoreError('COLD_HISTORY_WITHDRAWAL_LINK_MISMATCH')


def _check_event_chain(snapshot, live):
    # SQLite integrity and a matching tip leave gaps and older rewrites invisible.
    query = 'SELECT * FROM events ORDER BY seq'
    for archived, original in zip_longest(snapshot.execute(query), live.execute(query)):
        if archived is None or original is None or archived != tuple(original):
            raise CoreError('COLD_HISTORY_EVENT_SOURCE_MISMATCH')


def _has_registered_withdrawal_suffix(db, cutoff, intents):
    intent_ids = {intent['intent_id'] for intent in intents}
    present = False
    for kind, body in db.execute('SELECT kind,data_json FROM events WHERE seq>? ORDER BY seq', (cutoff,)):
        if kind != 'privacy.erased':
            return False
        try:
            intent_id = json.loads(body)['data']['intent_id']
            if intent_id not in intent_ids:
                return False
        except (KeyError, TypeError, ValueError):
            return False
        present = True
    return present


def read_located_body(store, artifact_id, *, withdrawal_fingerprint):
    locator = store.one('core_meta', COLD_BODY_PREFIX + artifact_id)
    if locator is None:
        return None
    quarantine = store.one('core_meta', 'recovery_quarantine')
    if not quarantine or (quarantine['value_json'] != 'true' and not active_cold_layout(store.db)):
        raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
    expected = store.db.execute(
        'SELECT sha256,completeness,created_event_id FROM artifacts WHERE artifact_id=?', (artifact_id,)
    ).fetchone()
    if not expected or expected['completeness'] != 'COMPLETE':
        raise CoreError('COLD_HISTORY_INTEGRITY')
    try:
        name = json.loads(locator['value_json'])
    except (ValueError, TypeError):
        raise CoreError('COLD_HISTORY_INTEGRITY') from None
    if not isinstance(name, str):
        raise CoreError('COLD_HISTORY_INTEGRITY')
    path = Path(name)
    journal = store.privacy.read()
    if (not path.is_absolute() or path.resolve() != path or name not in journal['backups']
            or withdrawal_fingerprint != digest(journal['intents'])):
        raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
    try:
        before = _signature(path)
        if path.samefile(store.path):
            raise CoreError('COLD_HISTORY_INTEGRITY')
        lock_fd = os.open(str(path) + '.lock', os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            if (_load(Path(str(path) + '.privacy.json')) != {'anchor_path': str(store.privacy.path.resolve())}
                    or _signature(path) != before):
                raise CoreError('COLD_HISTORY_INTEGRITY')
            _require_checkpointed(path)
            db = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
            try:
                identity = db.execute('SELECT identity_id FROM identities').fetchone()
                quarantine = db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()
                compact = _is_compact_archive(db)
                if compact and cold_layout_contract(store.db) < 2:
                    raise CoreError('COLD_HISTORY_INTEGRITY')
                row = db.execute(
                    'SELECT sha256,completeness,created_event_id,payload FROM artifacts WHERE artifact_id=?'
                    + (' AND length(payload)<=?' if compact else ''),
                    (artifact_id, MAX_NOTE_BYTES + 64) if compact else (artifact_id,),
                ).fetchone()
                if (identity != (journal['identity_id'],) or quarantine != ('true',)
                        or not row or row[:3] != tuple(expected)):
                    raise CoreError('COLD_HISTORY_INTEGRITY')
                if compact:
                    links = (
                        'SELECT m.memory_id,e.evidence_id,e.payload_artifact_id FROM memories m '
                        'JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id '
                        "WHERE m.payload_artifact_id=? AND e.state='AVAILABLE'"
                    )
                    original = store.db.execute(links, (artifact_id,)).fetchone()
                    if original is None or db.execute(links, (artifact_id,)).fetchone() != tuple(original):
                        raise CoreError('COLD_HISTORY_INTEGRITY')
                body = _unpack_note(row[3]) if compact else row[3]
                if not isinstance(body, bytes) or digest(body) != expected['sha256']:
                    raise CoreError('COLD_HISTORY_INTEGRITY')
            finally:
                db.close()
            _require_checkpointed(path)
            current = store.privacy.read()
            if (_signature(path) != before or name not in current['backups']
                    or digest(current['intents']) != withdrawal_fingerprint):
                raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
            return body
        finally:
            os.close(lock_fd)
    except (OSError, sqlite3.Error):
        raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE') from None


class ColdHistoryService:
    """Host maintenance adapter, not a second MemoryService or runtime owner."""
    def __init__(self,store,authority):
        if not isinstance(authority,OperatorAuthority):raise CoreError('OPERATOR_AUTHORITY_REQUIRED')
        self.store,self.authority=store,authority

    def _owner(self):
        self.store.ensure_privacy_current()
        if self.store.db.in_transaction:raise CoreError('COLD_HISTORY_SAFE_POINT_REQUIRED')
        guard=getattr(self.store,'_runtime_guard',None)
        if guard:
            guard()
            control=self.store.one('core_meta','runtime.life_control')
            if not control or not json.loads(control['value_json']).get('paused'):
                raise CoreError('COLD_HISTORY_PAUSE_FIRST')
        return guard

    def create(self,destination,*,authority):
        if authority is not self.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        guard = self._owner()
        path = self.store._private_path(Path(destination).absolute())
        seal_path = Path(str(path) + '.cold.json')
        family = tuple(Path(str(path) + suffix) for suffix in ('-wal', '-shm', '-journal', ''))
        lock_fd = os.open(str(path) + '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CoreError('COLD_HISTORY_BUSY') from None
            if any(item.exists() or item.is_symlink() for item in (*family, seal_path)):
                raise CoreError('DESTINATION_EXISTS')
            self.store.backup(path)  # original quarantine and deletion registry
            owned_file = _signature(path)[:2]
            try:
                return self._compact_and_seal(path, seal_path, guard)
            except (CoreError, sqlite3.DatabaseError):
                # A rejected copy might have lost the very links that let the
                # journal erase it later. Discard only this new file family.
                if _signature(path)[:2] == owned_file:
                    for item in family:
                        item.unlink(missing_ok=True)
                raise
        finally:
            os.close(lock_fd)

    def _compact_and_seal(self, path, seal_path, guard):
        initial=path.stat().st_size
        db=sqlite3.connect(path,isolation_level=None)
        removed=[]
        try:
            for name,expected in REBUILDABLE_LOOKUP_INDEXES.items():
                row=db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?",(name,)).fetchone()
                if row:
                    if row[0]!=expected:raise CoreError('COLD_HISTORY_INDEX_DRIFT')
                    db.execute('DROP INDEX '+name);removed.append(name)
            if db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:raise CoreError('COLD_HISTORY_CHECKPOINT_BUSY')
            db.execute('VACUUM')
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
                raise CoreError('COLD_HISTORY_INTEGRITY')
            _check_dependencies(db)
            _check_artifacts(db,self.store.db)
            _check_withdrawal_links(db,self.store.db)
            _check_event_chain(db, self.store.db)
            cutoff=db.execute('SELECT max(seq) FROM events').fetchone()[0]
            last=db.execute('SELECT event_id,data_json FROM events WHERE seq=?',(cutoff,)).fetchone()
            identity=db.execute('SELECT identity_id FROM identities').fetchone()[0]
            if identity!=self.store.identity['identity_id']:raise CoreError('COLD_HISTORY_IDENTITY_MISMATCH')
        finally:db.close()
        if guard:guard()
        seal={'format':'MANAGED_COLD_HISTORY_V1','identity_id':identity,'schema':self.store.schema_target,
            'cutoff':cutoff,'last_event_id':last[0],'last_event_data_digest':digest(last[1]),
            'sha256':_file_digest(path),'file_bytes':path.stat().st_size,
            'allocated_bytes':path.stat().st_blocks*512,'initial_file_bytes':initial,
            'removed_rebuildable_indexes':removed,'main_history_evicted':False,
            'authority':'LIVE_STORE_AND_ORIGINAL_PRIVACY_JOURNAL','activation':'QUARANTINED_NOT_A_RUNTIME'}
        _atomic(seal_path,seal)
        return {'path':str(path),**seal}

    def open(self,path,*,scopes,privacy_classes,entity_ids):
        return self._open(path, scopes, privacy_classes, entity_ids, recover_after_withdrawal=False)

    def _open(self, path, scopes, privacy_classes, entity_ids, *, recover_after_withdrawal):
        self.store.ensure_privacy_current()
        path=self.store._private_path(Path(path).absolute())
        seal_path=Path(str(path)+'.cold.json');_signature(seal_path)
        with open(seal_path,encoding='utf-8') as stream:raw=stream.read(16385)
        if len(raw)>16384:raise CoreError('COLD_HISTORY_SEAL_INVALID')
        try:seal=json.loads(raw,object_pairs_hook=unique_object)
        except ValueError:raise CoreError('COLD_HISTORY_SEAL_INVALID') from None
        if (not isinstance(seal, dict) or seal.get('format')!='MANAGED_COLD_HISTORY_V1' or seal.get('identity_id')!=self.store.identity['identity_id']
                or type(seal.get('cutoff')) is not int or seal['cutoff'] < 1
                or seal.get('schema')!=self.store.schema_target or seal.get('main_history_evicted') is not False):
            raise CoreError('COLD_HISTORY_SEAL_INVALID')
        journal = self.store.privacy.read()
        if str(path.resolve()) not in journal['backups']:raise CoreError('COLD_HISTORY_NOT_MANAGED')
        before=_signature(path)
        changed = _file_digest(path) != seal.get('sha256')
        if _signature(path) != before or (changed and not recover_after_withdrawal):
            raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
        _require_checkpointed(path)
        db=sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)
        try:
            identity=db.execute('SELECT identity_id FROM identities').fetchone()
            if changed:
                # Only exact per-memory recovery is allowed. The archive's
                # original whole-file seal remains invalid after withdrawal.
                if not _has_registered_withdrawal_suffix(db, seal['cutoff'], journal['intents']):
                    raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
                last = db.execute('SELECT seq,event_id,data_json FROM events WHERE seq=?', (seal['cutoff'],)).fetchone()
            else:
                last = db.execute('SELECT seq,event_id,data_json FROM events ORDER BY seq DESC LIMIT 1').fetchone()
            live = self.store.event(last[1]) if last else None
            quarantine=db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()
            if (not identity or identity[0]!=seal['identity_id'] or not last or not live
                    or last[0]!=seal.get('cutoff') or last[1]!=seal.get('last_event_id')
                    or digest(last[2])!=seal.get('last_event_data_digest') or last[0]!=live['seq']
                    or digest(last[2])!=digest(live['data_json']) or not quarantine or quarantine[0]!='true'):
                raise CoreError('COLD_HISTORY_EVENT_BINDING')
        finally:db.close()
        _require_checkpointed(path)
        if _signature(path)!=before:raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
        return ColdHistoryView(self.store,path,seal,before,tuple(scopes),tuple(privacy_classes),tuple(entity_ids))

    def rehydrate(self, archive, target, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        """Restore exact missing bodies into an already managed quarantine copy."""
        return self._change_review_bodies(archive, target, memory_ids, scopes, privacy_classes, entity_ids,
                                          authority=authority, detach=False)

    def detach_review_bodies(self, archive, target, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        """Qualify detached note bodies on a managed, non-runnable review copy."""
        return self._change_review_bodies(archive, target, memory_ids, scopes, privacy_classes, entity_ids,
                                          authority=authority, detach=True)

    def _require_stopped_main(self, authority):
        if authority is not self.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        store = self.store
        if store.schema_target != LATEST or store.db.in_transaction or getattr(store, '_runtime_guard', None):
            raise CoreError('STOP_FOR_COLD_LAYOUT_CHANGE')
        lease = store.one('runtime_lease', store.identity['identity_id'])
        if lease and lease['state'] == 'ACTIVE':
            raise CoreError('STOP_FOR_COLD_LAYOUT_CHANGE')
        quarantine = store.one('core_meta', 'recovery_quarantine')
        anchor = Path(str(store.path.resolve()) + '.privacy.json')
        if (not quarantine or quarantine['value_json'] != 'false' or store.one('core_meta', 'portable.retired')
                or store.privacy.path.resolve() != anchor):
            raise CoreError('COLD_LAYOUT_AUTHORITATIVE_STORE_REQUIRED')
        store.ensure_privacy_current()
        if store.has_cold_bodies() and not active_cold_layout(store.db):
            raise CoreError('COLD_HISTORY_INTEGRITY')

    @contextmanager
    def _layout_change(self):
        store = self.store
        with store.privacy._locked():
            store.privacy.ensure_current()
            store.db.execute('BEGIN IMMEDIATE')
            try:
                yield
                store.db.execute('COMMIT')
            except BaseException:
                if store.db.in_transaction:
                    store.db.execute('ROLLBACK')
                raise

    def detach_main_bodies(self, archive, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        """Move explicitly selected retained note bodies to their registered archive."""
        self._require_stopped_main(authority)
        if not 1 <= len(memory_ids) <= 64:
            raise CoreError('COLD_HISTORY_REHYDRATE_BATCH_INVALID')
        view = self._open(archive, scopes, privacy_classes, entity_ids, recover_after_withdrawal=True)
        lock_fd = os.open(str(view.path) + '.lock', os.O_RDWR | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CoreError('COLD_HISTORY_BUSY') from None
            verified = [view.memory(memory_id) for memory_id in dict.fromkeys(memory_ids)]
            with self._layout_change():
                count = sum(self._change_review_body(self.store, row, view.path, detach=True) for row in verified)
                if count:
                    _require_checkpointed(view.path)
                    if _signature(view.path) != view.signature:
                        raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
                    if not active_cold_layout(self.store.db):
                        self.store.db.execute(f'PRAGMA user_version={ACTIVE_COLD_LAYOUT}')
            return count
        finally:
            os.close(lock_fd)

    def detach_compact_main_bodies(self, archive, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        self._require_stopped_main(authority)
        if not 1 <= len(memory_ids) <= 64:
            raise CoreError('COLD_HISTORY_REHYDRATE_BATCH_INVALID')
        from .memory import MemoryService, is_user_note

        path = self.store._private_path(Path(archive).absolute())
        if path.resolve() != path or (path.exists() and path.samefile(self.store.path)):
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        memory = MemoryService(self.store)
        verified = []
        for memory_id in dict.fromkeys(memory_ids):
            head = self.store.one('memories', memory_id)
            if (not head or head['scope'] not in scopes or head['entity_id'] not in entity_ids
                    or head['privacy_class'] not in privacy_classes):
                raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
            locator = self.store.one('core_meta', COLD_BODY_PREFIX + head['payload_artifact_id'])
            if locator and locator['value_json'] != canonical(str(path)):
                raise CoreError('COLD_HISTORY_COMPACT_NOTE_ALREADY_LOCATED')
            row = memory.read(memory_id)
            if (not is_user_note(row) or len(row['text'].encode()) > MAX_NOTE_BYTES
                    or self.store.db.execute(
                        'SELECT 1 FROM memory_dependencies WHERE memory_id=? '
                        "AND (parent_kind!='EVIDENCE' OR parent_id!=?) LIMIT 1",
                        (memory_id, row['source_evidence_id']),
                    ).fetchone()):
                raise CoreError('COLD_HISTORY_COMPACT_NOTE_REQUIRED')
            verified.append(row)

        lock_fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CoreError('COLD_HISTORY_BUSY') from None
            existed = path.exists()
            sidecar = Path(str(path) + '.privacy.json')
            link = {'anchor_path': str(self.store.privacy.path.resolve())}
            if sidecar.exists() and _load(sidecar) != link:
                raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
            if existed:
                if not sidecar.exists() or str(path) not in self.store.privacy.read()['backups']:
                    raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
                _signature(path)
                _require_checkpointed(path)
            else:
                if any(Path(str(path) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')):
                    raise CoreError('COLD_HISTORY_UNCHECKPOINTED')
                self.store.privacy.register_copy(path)
            with self._layout_change():
                self._save_compact_archive(path, verified, existed=existed)
                count = sum(self._change_review_body(self.store, row, path, detach=True) for row in verified)
                if count:
                    self.store.db.execute(f'PRAGMA user_version={COMPACT_COLD_LAYOUT}')
            return count
        finally:
            os.close(lock_fd)

    def _save_compact_archive(self, path, verified, *, existed):
        store = self.store
        db = (sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) if existed
              else sqlite3.connect(path, isolation_level=None))
        complete = False
        try:
            if existed:
                if (not _is_compact_archive(db)
                        or db.execute('SELECT identity_id FROM identities').fetchone() != (store.identity['identity_id'],)
                        or db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone() != ('true',)):
                    raise CoreError('COLD_HISTORY_INTEGRITY')
            else:
                path.chmod(0o600)
                db.executescript('BEGIN IMMEDIATE;\n' + _COMPACT_ARCHIVE_SCHEMA)
                db.execute('INSERT INTO identities VALUES (?)', (store.identity['identity_id'],))
                db.executemany('INSERT INTO core_meta VALUES (?,?)',
                               ((COMPACT_ARCHIVE_KEY, '1'), ('recovery_quarantine', 'true')))
            for row in verified:
                mid, eid, aid = (row[key] for key in ('memory_id', 'source_evidence_id', 'payload_artifact_id'))
                current = store.one('memories', mid)
                evidence = store.one('continuity_evidence', eid)
                if (not current or any(current[k] != row[k] for k in current)
                        or not evidence or evidence['state'] != 'AVAILABLE'):
                    raise CoreError('COLD_HISTORY_SOURCE_CHANGED')
                header = store.db.execute('SELECT sha256,completeness,created_event_id FROM artifacts WHERE artifact_id=?',
                                          (aid,)).fetchone()
                body = row['text'].encode()
                if not header or header['sha256'] != digest(body) or header['completeness'] != 'COMPLETE':
                    raise CoreError('COLD_HISTORY_INTEGRITY')
                memory_link = (mid, eid, aid, row['lifecycle'], row['assessment'], row['updated_at_us'])
                evidence_link = (eid, evidence['payload_artifact_id'], 'AVAILABLE')
                if existed:
                    archived = db.execute(
                        'SELECT sha256,completeness,created_event_id,payload FROM artifacts '
                        'WHERE artifact_id=? AND length(payload)<=?', (aid, MAX_NOTE_BYTES + 64),
                    ).fetchone()
                    if (not archived or archived[:3] != tuple(header) or _unpack_note(archived[3]) != body
                            or db.execute('SELECT * FROM memories WHERE memory_id=?', (mid,)).fetchone() != memory_link
                            or db.execute('SELECT * FROM continuity_evidence WHERE evidence_id=?', (eid,)).fetchone() != evidence_link):
                        raise CoreError('COLD_HISTORY_INTEGRITY')
                else:
                    db.execute('INSERT INTO artifacts VALUES (?,?,?,?,?)', (aid, *header, zlib.compress(body)))
                    db.execute('INSERT INTO memories VALUES (?,?,?,?,?,?)', memory_link)
                    db.execute('INSERT OR IGNORE INTO continuity_evidence VALUES (?,?,?)', evidence_link)
            if not existed:
                db.execute('COMMIT')
            complete = True
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
        finally:
            db.close()
            if not existed and not complete:
                path.unlink(missing_ok=True)
        if not existed:
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def rollback_main_layout(self, *, authority):
        """Restore all surviving bodies before allowing the old writer to open."""
        self._require_stopped_main(authority)
        if not active_cold_layout(self.store.db):
            return 0
        with self._layout_change():
            count = self.store._restore_cold_bodies(self.store.db)
            if self.store.db.execute("SELECT 1 FROM artifacts WHERE completeness='COMPLETE' AND payload IS NULL LIMIT 1").fetchone():
                raise CoreError('COLD_HISTORY_INTEGRITY')
            self.store.db.execute(f'PRAGMA user_version={LATEST}')
        return count

    def _change_review_bodies(self, archive, target, memory_ids, scopes, privacy_classes, entity_ids, *, authority, detach):
        if authority is not self.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        guard = self._owner()
        if not 1 <= len(memory_ids) <= 64:
            raise CoreError('COLD_HISTORY_REHYDRATE_BATCH_INVALID')
        if (not isinstance(target, ContinuityStore) or target.db.in_transaction
                or getattr(target, '_runtime_guard', None)
                or target.schema_target != self.store.schema_target
                or target.identity['identity_id'] != self.store.identity['identity_id']
                or target.privacy.path.resolve() != self.store.privacy.path.resolve()
                or target.path.samefile(self.store.path)):
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        quarantine = target.one('core_meta', 'recovery_quarantine')
        if not quarantine or quarantine['value_json'] != 'true':
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')

        view = self._open(archive, scopes, privacy_classes, entity_ids, recover_after_withdrawal=True)
        if target.path.samefile(view.path):
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        verified = [view.memory(memory_id) for memory_id in dict.fromkeys(memory_ids)]
        with self.store.privacy._locked():
            # A newly recorded withdrawal must win even between archive read and
            # copy update. The normal source guard already ran during readback.
            if str(target.path.resolve()) not in self.store.privacy.read()['backups']:
                raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
            self.store.privacy.ensure_current()
            target.privacy.ensure_current()
            target.db.execute('BEGIN IMMEDIATE')
            try:
                count = 0
                for row in verified:
                    count += self._change_review_body(target, row, view.path, detach=detach)
                if guard:
                    guard()
                target.db.execute('COMMIT')
            except BaseException:
                target.db.execute('ROLLBACK')
                raise
        return count

    def rehydrate_copy(self, archive, destination, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        """Open an existing managed review file through the original writer lock."""
        return self._change_copy(archive, destination, memory_ids, scopes, privacy_classes, entity_ids,
                                 authority=authority, detach=False)

    def detach_copy(self, archive, destination, memory_ids, *, scopes, privacy_classes, entity_ids, authority):
        """Keep qualified note bodies in the archive of an existing managed review copy."""
        return self._change_copy(archive, destination, memory_ids, scopes, privacy_classes, entity_ids,
                                 authority=authority, detach=True)

    def _change_copy(self, archive, destination, memory_ids, scopes, privacy_classes, entity_ids, *, authority, detach):
        if authority is not self.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        self._owner()
        path = Path(destination).absolute()
        archive_path = Path(archive)
        if (path.is_symlink() or not path.is_file() or path.samefile(self.store.path)
                or (archive_path.is_file() and path.samefile(archive_path))
                or str(path.resolve()) not in self.store.privacy.read()['backups']):
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        path = self.store._private_path(path)
        _signature(path)
        anchor = _load(Path(str(path) + '.privacy.json'))
        if anchor != {'anchor_path': str(self.store.privacy.path.resolve())}:
            raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        # Review copies are mutable. Read their SQLite state, including WAL,
        # before acquiring the existing exclusive Store lock for recovery.
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        try:
            quarantine = db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()
            if quarantine != ('true',):
                raise CoreError('COLD_HISTORY_REHYDRATE_TARGET_INVALID')
        finally:
            db.close()
        with ContinuityStore(path, self.store.clock, schema_target=self.store.schema_target) as target:
            return self._change_review_bodies(archive, target, memory_ids, scopes, privacy_classes, entity_ids,
                                              authority=authority, detach=detach)

    def _change_review_body(self, target, verified, archive, *, detach):
        memory_id = verified['memory_id']
        current = self.store.one('memories', memory_id)
        copied = target.one('memories', memory_id)
        if (not current or not copied or any(current[key] != verified[key] for key in current)
                or not _same_body_binding(copied, current)):
            raise CoreError('COLD_HISTORY_SOURCE_CHANGED')
        evidence_id, event_id = current['source_evidence_id'], current['event_id']
        evidence = self.store.one('continuity_evidence', evidence_id)
        if (not evidence or evidence['state'] != 'AVAILABLE' or target.one('continuity_evidence', evidence_id) != evidence
                or target.event(event_id) != self.store.event(event_id)):
            raise CoreError('COLD_HISTORY_SOURCE_CHANGED')
        artifact_id = current['payload_artifact_id']
        body = verified['text'].encode()
        checksum = digest(body)
        header = target.db.execute('SELECT sha256,completeness,payload FROM artifacts WHERE artifact_id=?',
                                   (artifact_id,)).fetchone()
        if not header or (header['sha256'], header['completeness']) != (checksum, 'COMPLETE'):
            raise CoreError('COLD_HISTORY_INTEGRITY')
        locator_key = COLD_BODY_PREFIX + artifact_id
        if detach:
            from .memory import is_user_note

            if not is_user_note({**current, 'source_provenance': json.loads(evidence['provenance_json'])}):
                raise CoreError('COLD_HISTORY_DETACH_NOTE_REQUIRED')
            locator = canonical(str(archive.resolve()))
            saved = target.one('core_meta', locator_key)
            if header['payload'] is None and saved and saved['value_json'] == locator:
                return 0
            if header['payload'] != body or saved:
                raise CoreError('COLD_HISTORY_INTEGRITY')
            target.db.execute('INSERT INTO core_meta(key,value_json) VALUES(?,?)', (locator_key, locator))
            target.db.execute('UPDATE artifacts SET payload=NULL WHERE artifact_id=?', (artifact_id,))
            return 1
        if header['payload'] is not None:
            if header['payload'] != body:
                raise CoreError('COLD_HISTORY_INTEGRITY')
            return 0
        target.db.execute('UPDATE artifacts SET payload=? WHERE artifact_id=?', (body, artifact_id))
        target.db.execute('DELETE FROM core_meta WHERE key=?', (locator_key,))
        return 1


class ColdHistoryView:
    def __init__(self,store,path,seal,signature,scopes,privacy,entities):
        self.store,self.path,self.seal,self.signature=store,path,seal,signature
        self.scopes,self.privacy,self.entities=scopes,privacy,entities

    def _current(self,memory_id):
        self.store.ensure_privacy_current()
        memory=self.store.one('memories',memory_id)
        if (not memory or memory['lifecycle']!='ACTIVE' or memory['assessment'] not in {'CURRENT','UNASSESSED'}
                or memory['scope'] not in self.scopes or memory['privacy_class'] not in self.privacy
                or memory['entity_id'] not in self.entities):raise CoreError('COLD_HISTORY_SOURCE_UNAVAILABLE')
        return memory

    def memory(self,memory_id):
        live=self._current(memory_id)  # deny erased/private/stale BEFORE any cold text
        if _signature(self.path)!=self.signature:raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
        lock_fd=os.open(str(self.path)+'.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        db=None
        try:
            fcntl.flock(lock_fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            # Immutable SQLite reads ignore sidecars. The main file signature
            # alone cannot detect a journal written after the view opened.
            _require_checkpointed(self.path)
            db=sqlite3.connect(self.path.as_uri()+'?mode=ro&immutable=1',uri=True)
            db.row_factory=sqlite3.Row
            quarantine=db.execute("SELECT value_json FROM core_meta WHERE key='recovery_quarantine'").fetchone()
            if not quarantine or quarantine[0]!='true':raise CoreError('COLD_HISTORY_NOT_QUARANTINED')
            row=db.execute('SELECT * FROM memories WHERE memory_id=?',(memory_id,)).fetchone()
            if not row or not _same_body_binding(row,live):raise CoreError('COLD_HISTORY_SOURCE_CHANGED')
            artifact=db.execute('SELECT * FROM artifacts WHERE artifact_id=?',(live['payload_artifact_id'],)).fetchone()
            expected=self.store.db.execute('SELECT sha256,completeness FROM artifacts WHERE artifact_id=?',(live['payload_artifact_id'],)).fetchone()
            if (not artifact or not expected or artifact['completeness']!='COMPLETE' or expected['completeness']!='COMPLETE'
                    or digest(artifact['payload'])!=artifact['sha256'] or artifact['sha256']!=expected['sha256']):
                raise CoreError('COLD_HISTORY_INTEGRITY')
            event=db.execute('SELECT seq,event_id,data_json FROM events WHERE event_id=?',(live['event_id'],)).fetchone()
            original=self.store.event(live['event_id'])
            if (not event or event['seq']>self.seal['cutoff'] or event['seq']!=original['seq']
                    or digest(event['data_json'])!=digest(original['data_json'])):raise CoreError('COLD_HISTORY_EVENT_BINDING')
            current=self._current(memory_id)
            if not _same_body_binding(live,current):raise CoreError('COLD_HISTORY_SOURCE_CHANGED')
            _require_checkpointed(self.path)
            if _signature(self.path)!=self.signature:raise CoreError('COLD_HISTORY_CHANGED_RECREATE_REQUIRED')
            return {**current,'text':artifact['payload'].decode(),'read_from':'MANAGED_COLD_HISTORY_V1',
                'event_cutoff':self.seal['cutoff'],'current_authority':'LIVE_STORE','execution_authority':False}
        except BlockingIOError:raise CoreError('COLD_HISTORY_BUSY') from None
        finally:
            if db:db.close()
            os.close(lock_fd)
