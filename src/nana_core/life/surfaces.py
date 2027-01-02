"""Host-bound development surfaces into the same LifeApplication/SubjectLoop.

Shadow adapters and explicit platform adapters enter the same SubjectLoop.
Personal retention requires a trusted binding and a named consent reference.
There is no transport, controller token, Grant, or second conversation database.
"""
import json
import re
from typing import Literal
from pydantic import Field
from ..contracts import DTO,CoreError
from ..storage import canonical,digest
from ..continuity.extensions import SurfaceEnvelope,NAME_PATTERN,is_qq_group
from ..continuity.contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
from ..continuity.memory import MemoryService,PRIVACY_RANK
from ..continuity.records import RecordService
from ..continuity.surfaces import ContinuityViews,source_key


class SurfaceBinding(DTO):
    binding_id:str=Field(pattern=NAME_PATTERN)
    platform:str=Field(pattern=NAME_PATTERN)
    surface:str=Field(pattern=NAME_PATTERN)
    adapter:str=Field(pattern=NAME_PATTERN)
    entity_id:str='project-user'
    scope:str='project-work'
    enabled:bool=True
    mode:Literal['DEVELOPMENT_SHADOW_NO_SEND','PLATFORM_ADAPTER_NO_SEND']='DEVELOPMENT_SHADOW_NO_SEND'
    permitted_privacy:tuple[Literal['PUBLIC','PROJECT','PERSONAL'],...]=('PUBLIC','PROJECT')
    allow_personal_retention:bool=False
    personal_retention_consent_ref:str|None=Field(default=None,pattern=r'^[A-Za-z0-9._:-]{1,128}$')


    def retention_classes(self):
        if not self.enabled:
            return ()
        return tuple(p for p in self.permitted_privacy if p != 'PERSONAL'
                     or (self.allow_personal_retention and self.personal_retention_consent_ref))


class SurfaceObservation(DTO):
    binding_id:str=Field(pattern=NAME_PATTERN)
    event_id:str=Field(pattern=r'^[A-Za-z0-9._:-]{1,96}$')
    thread_id:str=Field(default='daily',pattern=r'^[A-Za-z0-9._:-]{1,96}$')
    topic:str=Field(default='daily',pattern=r'^[a-z][a-z0-9._-]{0,63}$')
    text:str=Field(min_length=1,max_length=2048)
    privacy_class:Literal['PUBLIC','PROJECT','PERSONAL']='PROJECT'
    origin:Literal['DEVELOPMENT_SHADOW','SYNTHETIC_LOOPBACK','AUTHENTICATED_PLATFORM','ACCOUNT_API_UNATTESTED']='DEVELOPMENT_SHADOW'
    occurred_at_us:int|None=Field(default=None,ge=0,le=9223372036854775807)
    retain_shared_life:bool=False
    approved_summary:str|None=Field(default=None,min_length=1,max_length=512)
    summary_authorization:Literal['NONE','EXPLICIT_PROJECT_SUMMARY','EXPLICIT_PERSONAL_SUMMARY']='NONE'
    summary_owner_ref:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')
    space_receipt_ref:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')
    summary_correction_of:str|None=Field(default=None,pattern=r'^[A-Za-z0-9._:-]{1,96}$')
    shared_video_candidate_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9._:-]{1,96}$')


SUMMARY_WINDOW = 8


def recent_sources(app,topic,privacy,limit=SUMMARY_WINDOW,*,literal_focus=None,related_terms=()):
    return tuple(mid for mid, _ in recent_summaries(app, topic, privacy, limit,
        literal_focus=literal_focus, related_terms=related_terms))


def single_work_title(fragments):
    """Use a whole title in the current request. Never join partial names."""
    from ..continuity.open_agency.world import nfkc_casefold
    titles = set()
    for fragment in fragments:
        if '《' not in fragment and '》' not in fragment:
            continue
        match = re.fullmatch(r'[^《》]*《([^《》\n]{1,64})》[^《》]*', fragment)
        if not match or not match[1].strip():
            return None
        titles.add(nfkc_casefold(match[1].strip()))
    return next(iter(titles)) if len(titles) == 1 else None


_EDIT_START = r'^\s*(?:(?:我?说错了|更正一下)\s*[,，:：]?\s*(?:是|改成)?|改成)\s*'
_WORK_EDIT = re.compile(_EDIT_START + r'(?=《)')
_SHORT_LABEL = re.compile(r'(?:' + _EDIT_START + r')?([^\W_]{2})的?')


_OWNER_CHANGE = re.compile(
    r'(?:' + _EDIT_START + r'|^不是[^\W\d_]{2,8}的\s*,\s*(?:而?是|改成)\s*)'
    r'([^\W\d_]{2,8})的'
)


def corrected_summary_label(fragments):
    """The latest explicit, complete label in this question can narrow its sources."""
    from ..continuity.open_agency.world import nfkc_casefold
    if (not fragments or not fragments[0].rstrip().endswith(('？', '?'))
            or sum(map(len, fragments)) > 128):
        return None
    question = nfkc_casefold(fragments[0].strip())
    inline = _OWNER_CHANGE.match(question)
    if inline and re.fullmatch(r'[:,]\s*[^!?。,:]+[?]', question[inline.end():]):
        return inline[1]
    if len(fragments) > 1 and not (inline or re.match(_EDIT_START, question) or question.startswith('不是')):
        previous = nfkc_casefold(fragments[1].strip())
        edit = _OWNER_CHANGE.fullmatch(previous) or re.fullmatch(_EDIT_START + r'([^\W\d_]{2})', previous)
        if edit:
            return edit[1]
    return None


def _work_owner(fragments):
    """Keep the original name span even when the title itself contains 的."""
    if (not fragments or not fragments[0].rstrip().endswith(('？', '?'))
            or sum(map(len, fragments)) > 128):
        return None
    question = fragments[0]
    owner = re.match(r'\s*(《[^《》\n]+》\s*)?([^\W\d_的]{2,8})的', question)
    if not owner:
        return None
    # A possessive inside a marked title cannot introduce another owner.
    rest = re.sub(r'《[^《》]+》', '《》', question[owner.end():]).lstrip()
    if '的' in rest:
        return None
    if owner[1] or rest.startswith('《'):
        return owner
    if len(fragments) == 2 and re.fullmatch(r'《[^《》]+》', fragments[1].strip()):
        return owner


def work_owner_label(fragments):
    """Bind a possessive to a whole work title, without joining name fragments."""
    from ..continuity.open_agency.world import nfkc_casefold
    owner = _work_owner(fragments)
    return nfkc_casefold(owner[2]) if owner else None


_SCENE_QUOTE = re.compile(r'“[^\W_]{2,32}”|「[^\W_]{2,32}」|"[^\W_]{2,32}"')
_SCENE_EDIT = re.compile(_EDIT_START + '(' + _SCENE_QUOTE.pattern + ')')


def _scene_clue(question):
    # Ignore quotation marks inside the work title. A correction must
    # have just one possible target in the surrounding question.
    clues = list(_SCENE_QUOTE.finditer(re.sub(r'《[^《》]+》', lambda m: ' ' * len(m[0]), question)))
    return clues[0] if len(clues) == 1 else None


def standalone_work_change(text):
    from ..continuity.retrieval_growth import role_edit_clause
    return bool(_SCENE_EDIT.fullmatch(text) or role_edit_clause(text) or text.endswith(('》', '的')) and (
        _WORK_EDIT.match(text) or _OWNER_CHANGE.fullmatch(text.replace('，', ','))))


def pending_question_change(fragments):
    """A complete question and its standalone correction in one admitted sequence."""
    if len(fragments) < 2 or not standalone_work_change(fragments[0]) or not single_work_title(fragments[-1:]):
        return False
    return (fragments[-1].endswith(('?', '？')) or
            (len(fragments) >= 3 and fragments[-2].endswith(('?', '？'))
             and bool(re.fullmatch(r'《[^《》]+》', fragments[-1].strip()))))


def edited_work_question(fragments):
    """Apply the pending changes in receipt order. Never use a partial edit."""
    if not 2 <= len(fragments) <= 4 or sum(map(len, fragments)) > 128:
        return (), set()
    current = fragments[-1:]
    changes = fragments[:-1]
    if len(changes) >= 2 and re.fullmatch(r'《[^《》]+》', current[0].strip()):
        # Only a complete standalone title followed by a complete
        # possessive question. Never stitch through a name or an aside.
        question = changes[-1]
        if '《' in question or '》' in question or not _work_owner(fragments[-2:]):
            return (), set()
        current = (current[0].strip() + question,)
        changes = changes[:-1]
    from ..continuity.open_agency.world import nfkc_casefold
    previous = set()
    for change in reversed(changes):
        active = _replace_work_field(current[0], change)
        if not active:
            return (), set()
        if _SCENE_EDIT.fullmatch(change):
            previous.add(nfkc_casefold(_scene_clue(current[0])[0][1:-1]))
        previous.update((single_work_title(current), work_owner_label(current)))
        current = active
    if clue := _scene_clue(current[0]):
        previous.discard(nfkc_casefold(clue[0][1:-1]))
    previous.difference_update((single_work_title(current), work_owner_label(current), None))
    return current, previous


def _replace_work_field(question, change):
    if not single_work_title((question,)) or not question.endswith(('?', '？')):
        return ()
    left, _, rest = question.partition('《')
    old, _, right = rest.partition('》')
    # Quoted video clues remain literal constraints on the replacement.
    # A quote must not span the title, a sentence break or another quote.
    prose = rf'(?:[^\W_]| |{_SCENE_QUOTE.pattern})*'
    if not (left + right[:-1]).strip() or not all(re.fullmatch(prose, side) for side in (left, right[:-1])):
        return ()
    if left.startswith(('不是', '别用')) or any(mark in old + change for mark in '？?！!。'):
        return ()
    edit = _WORK_EDIT.match(change)
    if edit and change.endswith('》') and single_work_title((change,)):
        return (left + change[edit.end():] + right,)

    if scene := _SCENE_EDIT.fullmatch(change):
        clue = _scene_clue(question)
        if not clue:
            return ()
        return (question[:clue.start()] + scene[1] + question[clue.end():],)

    # An owner-only correction must refer to this same possessive. Keep
    # the title and question verbatim, including any quoted scene clues.
    from ..continuity.open_agency.world import nfkc_casefold
    owner = _work_owner((question,))
    wording = change.strip().replace('，', ',')
    replacement = _OWNER_CHANGE.fullmatch(wording)
    if not owner or not replacement or '的' in replacement[1]:
        return ()
    if wording.startswith('不是') and not nfkc_casefold(wording).startswith('不是' + nfkc_casefold(owner[2]) + '的'):
        return ()
    return (question[:owner.start(2)] + replacement[1] + question[owner.end(2):],)


def pending_work_edit(earlier, last):
    if pending_question_change((last, *reversed(earlier))):
        return True
    return ('《' in ''.join(earlier) and last.rstrip().endswith(('?', '？'))
            and any(_WORK_EDIT.match(t) for t in (*earlier[1:], last)))


def work_request_fragments(fragments):
    """Keep only the active wording for lookup. Newest fragment comes first."""
    # Do not interpret a multi-title summary as a correction, or turn
    # comparison, negation alone or an incomplete title into a new name.
    for index, part in enumerate(fragments):
        if '《' not in part and '》' not in part:
            continue
        from ..continuity.person_self import inline_work_replacement
        replacement = inline_work_replacement(part)
        if replacement:
            return (*fragments[:index], replacement)
        edit = _WORK_EDIT.match(part)
        if index + 1 < len(fragments) and edit and single_work_title((part,)):
            return (*fragments[:index], part[edit.end():])
        break
    return fragments


def _alias_target(summary, title):
    """Only a complete equivalence statement can link two titles."""
    from ..continuity.open_agency.world import nfkc_casefold
    match = re.fullmatch(r'《([^《》\n]{1,64})》\s*(?:又名|也叫|别名是|简称)\s*《([^《》\n]{1,64})》[。.]?',
                         nfkc_casefold(summary.strip()))
    if match and match[2].strip() == title and match[1].strip() != title:
        return match[1].strip() or None


def linked_work_summaries(app, topic, privacy, title, *, query_fragments, corrected_label, related_terms):
    """One distinct live target and one fact, or no association. Never chain."""
    links = recent_summaries(app, topic, privacy, limit=2, alias_for=title)
    if not links:
        return None
    if len(links) != 1:
        return ()
    target = _alias_target(links[0][1], title)
    facts = recent_summaries(app, topic, privacy, limit=1, work_title=target, query_fragments=query_fragments,
                             corrected_label=corrected_label, related_terms=related_terms)
    if not facts or single_work_title((facts[0][1],)) != target:
        return ()
    return links + facts


def recent_summaries(app, topic, privacy, limit=SUMMARY_WINDOW, *, literal_focus=None, related_terms=(),
                     after_ordinal=0, query_fragments=(), work_title=None, corrected_label=None, alias_for=None):
    """Select explicitly approved summaries for this topic before ranking."""
    store=app.runtime.store
    store.ensure_privacy_current()
    allowed=tuple(p for p in app.policy.readable_privacy if PRIVACY_RANK[p]<=PRIVACY_RANK[privacy])
    if not allowed:return ()
    marks=','.join('?' for _ in allowed)
    focus_order = "instr(lower(json_extract(CAST(a.payload AS TEXT),'$.summary')),lower(?))>0 DESC," if literal_focus else ''
    focus_args = (literal_focus,) if literal_focus else ()
    # INTERPRET can suggest alternate wording, never a topic or an authorization.
    from ..continuity.open_agency.world import nfkc_casefold
    hints = {nfkc_casefold(t.strip()) for t in related_terms[:8] if 2 <= len(t.strip()) <= 64}
    title_filter = ''
    if work_title or alias_for:
        # A person's name can be common to several works. Remove explicit
        # mismatches before LIMIT, keeping unmarked summaries as weaker clues.
        def title_rank(summary):
            if not isinstance(summary, str):
                return -1
            if alias_for:
                return _alias_target(summary, alias_for)
            if '《' not in summary and '》' not in summary:
                return 0
            return 1 if single_work_title((summary,)) == work_title else -1

        title_score = "nana_summary_title(json_extract(CAST(a.payload AS TEXT),'$.summary'))"
        if alias_for:
            title_filter = f"AND {title_score} IS NOT NULL"
        else:
            title_filter = f"AND {title_score}>=0"
            focus_order += f"{title_score} DESC,"
    # Use the same lexical clues as group dialogue for short questions.
    # Rank each fragment before older ones, even when INTERPRET kept
    # only a superseded name. Never join words across message boundaries.
    from ..continuity.person_self import dialogue_fragments

    def strong(words):
        return len(words) > 1 or any(len(w) >= 4 for w in words)

    short_question = (query_fragments and query_fragments[0].rstrip().endswith(('?', '？'))
                      and sum(map(len, query_fragments)) <= 128)
    tiers = []
    has_question_clue = False
    for index, fragment in enumerate(query_fragments[:4]):
        wording = nfkc_casefold(fragment)
        direct = {term for term in hints if term in wording}
        hints -= direct
        words = dialogue_fragments(wording) if short_question else set()
        # A short name in a separate message can distinguish summaries
        # already about the question. Require a whole label in the summary.
        if index == 0:
            has_question_clue = short_question and (bool(direct) or strong(words))
        label = _SHORT_LABEL.fullmatch(wording.strip()) if index and has_question_clue else None
        if direct or strong(words) or label:
            tiers.append((direct, words if strong(words) else set(), label[1] if label else None))
    if hints:
        tiers.append((hints, set(), None))
    if tiers or corrected_label:
        use_words = any(words for _, words, _ in tiers)

        def hits(summary):
            folded = nfkc_casefold(summary)
            if corrected_label and not any(word == corrected_label or word.startswith(corrected_label + '的')
                                           for word in re.findall(r'[^\W_]+', folded)):
                return -1
            tokens = dialogue_fragments(folded) if use_words else set()
            score = 0
            question_match = False
            for index, (terms, words, label) in enumerate(tiers):
                score = score * (len(terms) + 1) + sum(term in folded for term in terms)
                if words:
                    common = words & tokens
                    # Reserve a digit per fragment. A lone bigram is weak.
                    score = score * 9 + (min(len(common), 8) if strong(common) else 0)
                if not index:
                    question_match = score > 0
                if label:
                    exact = question_match and label in re.findall(r'[^\W_]+', folded)
                    score = score * 2 + exact
            return score

        score_sql = "nana_summary_hits(json_extract(CAST(a.payload AS TEXT),'$.summary'))"
        if corrected_label:
            title_filter += f" AND {score_sql}>=0"
        focus_order += f"{score_sql} DESC,"
    order = f"{focus_order} m.topic_time_us DESC,m.created_at_us DESC,m.ordinal DESC"
    selection = "m.memory_id"
    if alias_for:
        # Keep the newest live proof per canonical work before LIMIT. Repeated
        # confirmations must neither create nor conceal a second target.
        selection += f""",m.topic_time_us,m.created_at_us,m.ordinal,
            row_number() OVER (PARTITION BY {title_score} ORDER BY {order}) AS proof_number"""
    sql = f"""WITH eligible AS MATERIALIZED (
            SELECT m.memory_id,m.payload_artifact_id,m.created_at_us,m.rowid AS ordinal,
                   coalesce(m.event_time_us,m.observed_time_us,m.created_at_us) AS topic_time_us
              FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
             WHERE m.rowid>? AND m.entity_id=? AND m.scope=? AND m.privacy_class IN ({marks})
               AND m.lifecycle='ACTIVE' AND m.assessment IN ('CURRENT','UNASSESSED')
               AND m.memory_type='EPISODIC' AND m.epistemic_kind='STATEMENT' AND m.authority='DIRECT'
               AND e.state='AVAILABLE' AND e.source_kind='USER_STATEMENT'
               AND json_extract(e.provenance_json,'$.coverage')='SUMMARY'
               AND ((e.source_namespace='recorded.project.surface-summary' AND e.source_reference GLOB 'summary:*')
                 OR (e.source_namespace='recorded.conversation.input' AND e.source_reference GLOB 'input:surface-summary:*'))
        )
        SELECT {selection} FROM eligible m JOIN artifacts a ON a.artifact_id=m.payload_artifact_id
        WHERE CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN
            json_extract(CAST(a.payload AS TEXT),'$.topic')=?
            AND json_type(CAST(a.payload AS TEXT),'$.summary')='text' {title_filter} ELSE 0 END"""
    if alias_for:
        sql = f"""SELECT memory_id FROM ({sql}) WHERE proof_number=1
                  ORDER BY topic_time_us DESC,created_at_us DESC,ordinal DESC LIMIT ?"""
    else:
        sql += f" ORDER BY {order} LIMIT ?"
    args = (after_ordinal,app.runtime.config.entity_id,app.runtime.config.scopes[0],*allowed,topic,*focus_args,limit)
    try:
        if work_title or alias_for:
            store.db.create_function('nana_summary_title', 1, title_rank, deterministic=True)
        if tiers or corrected_label:
            store.db.create_function('nana_summary_hits', 1, hits, deterministic=True)
        rows = store.db.execute(sql, args).fetchall()
    finally:
        if work_title or alias_for:
            store.db.create_function('nana_summary_title', 1, None)
        if tiers or corrected_label:
            store.db.create_function('nana_summary_hits', 1, None)
    memory=MemoryService(store);out=[]
    for row in rows:
        try:
            source = memory.read(row['memory_id'])
        except CoreError:continue
        out.append((row['memory_id'], json.loads(source['text'])['summary']))
    return tuple(out)


class SurfaceSession:
    def __init__(self,app,bindings):
        self._app=app;self._bindings={x.binding_id:x for x in bindings}
        if len(self._bindings)!=len(bindings):raise CoreError('SURFACE_BINDING_DUPLICATE')
        if any(x.entity_id!=app.runtime.config.entity_id or x.scope not in app.runtime.config.scopes for x in bindings):raise CoreError('SURFACE_ENTITY_SCOPE_UNBOUND')
    def view(self,binding_id,*,tier='L1_RECENT'):
        b=self._binding(binding_id)
        return ContinuityViews(self._app.runtime.store,self._app.policy).project(tier,
            entity_id=b.entity_id,scopes=(b.scope,),limit=16)
    def _binding(self,key):
        b=self._bindings.get(key)
        if not b or not b.enabled:raise CoreError('SURFACE_DISABLED_OR_UNBOUND')
        if (b.platform == 'nana.space' and b.mode == 'DEVELOPMENT_SHADOW_NO_SEND' and b.surface == 'chat.direct'
                and self.space_binding_states().get(b.binding_id) != 'CURRENT'):
            raise CoreError('SURFACE_BINDING_NOT_CURRENT')
        return b
    def space_binding_states(self):
        """Compare the running session itself with the current local bindings."""
        from .config import load_config
        live = [b for b in self._bindings.values() if b.platform == 'nana.space'
                and b.mode == 'DEVELOPMENT_SHADOW_NO_SEND' and b.surface == 'chat.direct']
        if not live:
            return {}
        try:
            saved = {b.binding_id:b for b in load_config(self._app.home).surface_bindings}
        except (CoreError, OSError, ValueError):
            return {b.binding_id:'CONFIG_UNAVAILABLE' for b in live}
        return {b.binding_id:('OWNER_RESTART_REQUIRED' if saved.get(b.binding_id) != b
                              else 'CURRENT' if b.enabled else 'DISABLED') for b in live}

    def validate_observation(self,observation,*,reply_target=None):
        if type(observation) is not SurfaceObservation:raise CoreError('SURFACE_TYPED_OBSERVATION_REQUIRED')
        o=SurfaceObservation.model_validate_json(observation.model_dump_json());b=self._binding(o.binding_id)
        if reply_target is not None:
            from ..continuity.autonomy.contracts import RealizationTarget
            if type(reply_target) is not RealizationTarget:raise CoreError('SURFACE_TRUSTED_REPLY_TARGET_REQUIRED')
            allowed = (b.platform in {'qq.onebot','qq.official'} and reply_target.capability=='world.contact' and reply_target.operation=='CONTACT') or (
                b.platform=='bilibili.account' and reply_target.capability in {'bilibili.dm.send','bilibili.comment.send'} and reply_target.operation=='WRITE')
            if (b.mode!='PLATFORM_ADAPTER_NO_SEND'
                    or not allowed or reply_target.resource_class!='ORDINARY'):
                raise CoreError('SURFACE_TRUSTED_REPLY_TARGET_REQUIRED')
        if o.privacy_class not in b.permitted_privacy:raise CoreError('SURFACE_PRIVACY_NOT_BOUND')
        if (o.retain_shared_life or o.approved_summary is not None) and o.privacy_class not in b.retention_classes():raise CoreError('SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED')
        if b.mode=='DEVELOPMENT_SHADOW_NO_SEND' and o.origin!='DEVELOPMENT_SHADOW':raise CoreError('SURFACE_ORIGIN_BINDING_MISMATCH')
        if o.approved_summary is not None and o.summary_authorization!=('EXPLICIT_PERSONAL_SUMMARY' if o.privacy_class=='PERSONAL' else 'EXPLICIT_PROJECT_SUMMARY'):raise CoreError('SURFACE_SUMMARY_NOT_AUTHORIZED')
        if o.shared_video_candidate_id and (b.mode!='DEVELOPMENT_SHADOW_NO_SEND' or o.privacy_class!='PROJECT'
                or self._app.shared._group_binding(b) or o.approved_summary is not None):
            raise CoreError('SHARED_VIDEO_REPLY_UNAVAILABLE')
        if o.summary_correction_of and (not o.summary_owner_ref or not o.approved_summary):
            raise CoreError('SURFACE_SUMMARY_NOT_AUTHORIZED')
        return o,b

    @staticmethod
    def _summary_prefix(b, owner, thread, topic, privacy):
        scope = digest([owner, b.binding_id, thread, topic, privacy,
                        b.personal_retention_consent_ref if privacy == 'PERSONAL' else None])
        return 'surface-summary.' + scope[:32] + '.'

    @staticmethod
    def _require_summary_owner(target, b, prefix, privacy):
        if (target['lifecycle'] != 'ACTIVE' or target['entity_id'] != b.entity_id or target['scope'] != b.scope
                or target['privacy_class'] != privacy or target['authority'] != 'DIRECT'
                or target['source_provenance'].get('coverage') != 'SUMMARY'
                or not (target['predicate_key'] or '').startswith(prefix)
                or target['event_time_us'] is None):
            raise CoreError('SURFACE_SUMMARY_TARGET_DENIED')

    @staticmethod
    def summary_consent(owner, event_key, family, receipt_ref):
        # A local operation proof belongs to the evidence, never the
        # statement supplied to a model. No chat text or thread is copied.
        return 'space.summary.' + digest([owner, event_key, family, receipt_ref])

    def current_project_summary(self, b, owner, thread, topic, mid):
        """Check local ownership before an authorized platform read spends its reservation."""
        return self._current_summary(self._app.runtime.store, b, owner, thread, topic, mid)

    @classmethod
    def _current_summary(cls, store, b, owner, thread, topic, mid):
        try:
            target = MemoryService(store).metadata(mid)
        except CoreError:
            raise CoreError('SURFACE_SUMMARY_TARGET_DENIED') from None
        if target['assessment'] != 'CURRENT':
            raise CoreError('SURFACE_SUMMARY_TARGET_DENIED')
        prefix = cls._summary_prefix(b, owner, thread, topic, 'PROJECT')
        cls._require_summary_owner(target, b, prefix, 'PROJECT')
        return target

    def project_summary_receipt(self, b, owner, thread, event_id, summary):
        """Recover only the ID of an identical, still-current approved summary."""
        return self.locate_project_summary(b, owner, thread, event_id, summary.topic, expected=summary)

    def locate_project_summary(self, b, owner, thread, event_id, topic, *, expected=None):
        """Resolve the exact input under its current owner, never follow a replacement."""
        return self.project_summary_id(self._app.runtime.store, b, owner, thread, event_id, topic, expected=expected)

    @classmethod
    def project_summary_id(cls, store, b, owner, thread, event_id, topic, *, expected=None):
        reference = 'summary:' + digest([b.binding_id, event_id])
        row = store.db.execute(
            "SELECT m.memory_id FROM continuity_evidence e JOIN memories m ON m.source_evidence_id=e.evidence_id "
            "WHERE e.source_namespace='recorded.project.surface-summary' AND e.source_reference=? "
            "AND e.state='AVAILABLE' AND m.lifecycle='ACTIVE' AND m.assessment='CURRENT'",
            (reference,)).fetchone()
        if not row:
            return None
        try:
            target = cls._current_summary(store, b, owner, thread, topic, row[0])
            if expected and target['correction_of'] != expected.summary_correction_of:
                return None
            body = json.loads(MemoryService(store).read(row[0])['text'])
        except (CoreError, ValueError):
            return None
        if (body.get('event_id') == event_id and body.get('binding_id') == b.binding_id
                and body.get('topic') == topic and (not expected or body.get('summary') == expected.approved_summary)):
            return row[0]
        return None

    @classmethod
    def _summary_family(cls, memory, o, b, key, reference, namespace, when):
        # Each independent statement starts its own family. Same topic or similar
        # wording alone never gives one statement authority over another.
        if not o.summary_owner_ref:
            return None
        prefix = cls._summary_prefix(b, o.summary_owner_ref, o.thread_id, o.topic, o.privacy_class)
        if not o.summary_correction_of:
            return prefix + key[:32]
        try:
            target = memory.metadata(o.summary_correction_of, include_inactive=True)
            if target['assessment'] == 'SUPERSEDED':
                # Retry after a crash between saving the correction and C.
                prior = memory.metadata(target['superseded_by'])['source_provenance']
                if (prior['source_namespace'], prior['source_reference']) != (namespace, reference):
                    raise CoreError('SURFACE_SUMMARY_TARGET_DENIED')
            elif target['assessment'] != 'CURRENT':
                raise CoreError('SURFACE_SUMMARY_TARGET_DENIED')
        except CoreError:
            raise CoreError('SURFACE_SUMMARY_TARGET_DENIED') from None
        cls._require_summary_owner(target, b, prefix, o.privacy_class)
        if when is None or when < target['event_time_us']:
            raise CoreError('SURFACE_SUMMARY_TARGET_DENIED')
        return target['predicate_key']

    def receive(self,observation,*,reply_target=None,observed_at_us=None,_defer_render=False,_respond_to=(),_group_message=None,_qq_shared_summary=False,_qq_shared_notes=False,_qq_private_observations=False,_qq_recall_ref=None,_qq_discussion_ref=None,_qq_note_owner=None,_revision_context=None,_qq_question_record=None):
        o,b=self.validate_observation(observation,reply_target=reply_target)
        if _group_message is not None:
            from .dialogue_contracts import GroupMessage
            if (type(_group_message) is not GroupMessage or not _group_message.scope_ref
                    or b.mode!='PLATFORM_ADAPTER_NO_SEND' or not is_qq_group(b.platform,o.thread_id)):
                raise CoreError('SURFACE_GROUP_MESSAGE_UNBOUND')
        app=self._app;r=app.runtime;key=digest([b.binding_id,o.event_id]);current=r.clock.utc_now_us()
        if observed_at_us is not None and (type(observed_at_us) is not int or not 0<=observed_at_us<=current):
            raise CoreError('SURFACE_OBSERVATION_TIME_INVALID')
        now=current if observed_at_us is None else observed_at_us
        reference=('local:shadow:' if b.mode=='DEVELOPMENT_SHADOW_NO_SEND' else 'local:platform:')+key[:40]
        space_summary = (o.approved_summary is not None and o.space_receipt_ref and b.platform=='nana.space'
                         and b.surface=='chat.direct' and b.mode=='DEVELOPMENT_SHADOW_NO_SEND' and o.privacy_class=='PROJECT')
        if space_summary:
            reference+='.'+o.space_receipt_ref
        envelope=SurfaceEnvelope(domain='LOCAL_INTERACTION',subject_id=r.identity_id,
            platform=b.platform,surface=b.surface,adapter=b.adapter,entity_id=b.entity_id,
            conversation_id=o.thread_id,session_id=b.binding_id,event_kind='conversation.message',
            occurred_at_us=o.occurred_at_us,observed_at_us=now,correlation_id=o.event_id,privacy_class=o.privacy_class,
            source_reference=reference,source_event_key=key)
        canonical_key=source_key(envelope)
        prior=r.store.db.execute('SELECT * FROM subject_events WHERE source_key=?',(canonical_key,)).fetchone()
        if prior:
            # No replay of private bodies or model wording. Source closure still
            # applies to any separately requested continuity view.
            if prior['record_id']:
                try:old=RecordService(r.store).read(prior['record_id'])['payload']['input']
                except CoreError:return {'state':'ALREADY_REVIEWED_SOURCE_RETIRED','external_delivery':False}
                if old['privacy_class']!=o.privacy_class or old['surface']['conversation_id']!=o.thread_id or old['interaction_signal']['topic_key']!=o.topic:raise CoreError('SURFACE_EVENT_COLLISION')
            return {'state':'ALREADY_REVIEWED_NO_REPLAY','source_key':canonical_key,'external_delivery':False}
        discussion=()
        if o.shared_video_candidate_id:
            discussion=app.shared.video_reply_sources(b,o.topic,o.shared_video_candidate_id,o.text)
        summary=()
        if o.approved_summary is not None:
            memory=MemoryService(r.store);body=canonical({'topic':o.topic,'summary':o.approved_summary,
                'binding_id':b.binding_id,'event_id':o.event_id,'epistemic':'EXPLICIT_USER_STATEMENT_NOT_WORLD_TRUTH',
                **({'retention_consent_ref':b.personal_retention_consent_ref} if o.privacy_class=='PERSONAL' else {})})
            reference=('input:surface-summary:' if o.privacy_class=='PERSONAL' else 'summary:')+key
            namespace='recorded.conversation.input' if o.privacy_class=='PERSONAL' else 'recorded.project.surface-summary'
            old = r.store.db.execute(
                "SELECT evidence_id,observed_time_us,event_time_us FROM continuity_evidence "
                "WHERE source_namespace=? AND source_reference=?", (namespace, reference)
            ).fetchone()
            # Date an explicit Space statement at owner admission, not the
            # event it describes. Undated observations from other adapters stay undated.
            when = old['event_time_us'] if old else o.occurred_at_us
            if not old and when is None and o.summary_owner_ref:
                when = now
            family = self._summary_family(memory, o, b, key, reference, namespace, when)
            if old:
                saved = r.store.db.execute(
                    "SELECT predicate_key,correction_of FROM memories WHERE source_evidence_id=? LIMIT 1",
                    (old['evidence_id'],)).fetchone()
                if saved and tuple(saved) != (family, o.summary_correction_of):
                    raise CoreError('SURFACE_EVENT_COLLISION')
            consent = reference if o.privacy_class=='PERSONAL' else None
            if space_summary and family:
                consent = self.summary_consent(o.summary_owner_ref, key, family, o.space_receipt_ref)
            eid=memory.capture(EvidenceInput(provenance=Provenance(domain='CONSENTED_INTERACTION' if o.privacy_class=='PERSONAL' else 'DEVELOPMENT_PROJECT' if o.privacy_class=='PROJECT' else 'RECORDED_PUBLIC',
                source_namespace=namespace,source_reference=reference,source_kind='USER_STATEMENT',coverage='SUMMARY'),
                retention_consent_ref=consent,
                text=body,privacy_class=o.privacy_class,observed_time_us=old['observed_time_us'] if old else now,
                event_time_us=when))
            summary=(memory.add(MemoryCandidate(entity_id=b.entity_id,scope=b.scope,memory_type=MemoryType.EPISODIC,
                epistemic_kind='STATEMENT',source_evidence_id=eid,text=body,confidence=.8,
                predicate_key=family,correction_of=o.summary_correction_of)),)
        result=app.chat(o.text,topic=o.topic,privacy=o.privacy_class,message_id=key,
            surface=envelope,support_memory_ids=summary,source_key=canonical_key,retain_shared_life=o.retain_shared_life,
            _revision_context=_revision_context,_qq_question_record=_qq_question_record,
            reply_target=reply_target,_defer_render=_defer_render,_respond_to=_respond_to,_group_message=_group_message,
            _space_receipt_ref=(o.space_receipt_ref if b.platform=='nana.space' and b.surface=='chat.direct'
                and b.mode=='DEVELOPMENT_SHADOW_NO_SEND' and o.privacy_class=='PROJECT' and o.retain_shared_life else None),
            _qq_shared_summary=_qq_shared_summary,_qq_shared_notes=_qq_shared_notes,_qq_recall_ref=_qq_recall_ref,_qq_discussion_ref=_qq_discussion_ref,
            _qq_private_observations=_qq_private_observations,_qq_note_owner=_qq_note_owner,_shared_video=(o.shared_video_candidate_id,discussion))
        return {**result,'binding_id':b.binding_id,'source_key':canonical_key,'summary_memory_ids':summary,
            'state':'CORE_INPUT_REVIEWED_NO_REPLY' if result.get('render_state')=='C_CHOSE_SILENCE' else 'SHADOW_INPUT_REVIEWED_NO_REPLY' if result.get('render_state')=='DEFERRED_TO_CONTINUATION' else 'SHADOW_REPLY_CANDIDATE' if b.mode=='DEVELOPMENT_SHADOW_NO_SEND' else 'CORE_REPLY_CANDIDATE',
            **({'shared_video_candidate_id':o.shared_video_candidate_id} if o.shared_video_candidate_id else {}),
            **({'summary_correction_of':o.summary_correction_of} if o.summary_correction_of else {}),
            'platform_origin':o.origin,'delivered':False,'execution_authority':False}

    def receive_sequence(self,observations):
        """Already received finite inputs; each enters original C exactly once.

        Retained conversations and explicit boundaries keep individual replies.
        No batch transport acknowledges delivery, persists transient bodies or
        authorizes replay of a partially judged sequence after interruption.
        """
        if type(observations) is not tuple or not 2<=len(observations)<=4:
            raise CoreError('SURFACE_SEQUENCE_BOUND')
        checked=[self.validate_observation(o) for o in observations]
        first,binding=checked[0]
        if binding.mode!='DEVELOPMENT_SHADOW_NO_SEND':raise CoreError('SURFACE_SEQUENCE_SHADOW_REQUIRED')
        coordinates=lambda o:(o.binding_id,o.thread_id,o.topic,o.privacy_class,o.origin,o.retain_shared_life)
        if (any(coordinates(o)!=coordinates(first) for o,_ in checked)
                or len({o.event_id for o,_ in checked})!=len(checked)):
            raise CoreError('SURFACE_SEQUENCE_SCOPE_REQUIRED')
        r=self._app.runtime
        seen=[]
        for o,b in checked:
            # Existing canonical event key: no parallel idempotency journal.
            key=digest([b.binding_id,o.event_id])
            reference=('local:shadow:' if b.mode=='DEVELOPMENT_SHADOW_NO_SEND' else 'local:platform:')+key[:40]
            envelope=SurfaceEnvelope(domain='LOCAL_INTERACTION',subject_id=r.identity_id,platform=b.platform,
                surface=b.surface,adapter=b.adapter,entity_id=b.entity_id,conversation_id=o.thread_id,
                session_id=b.binding_id,event_kind='conversation.message',observed_at_us=r.clock.utc_now_us(),
                correlation_id=o.event_id,privacy_class=o.privacy_class,source_reference=reference,source_event_key=key)
            seen.append(bool(r.store.db.execute('SELECT 1 FROM subject_events WHERE source_key=?',(source_key(envelope),)).fetchone()))
        if any(seen) and not all(seen):raise CoreError('SURFACE_SEQUENCE_PARTIAL_NO_REPLAY')
        from ..continuity.dialogue_shadow.bridge import LiteralSpanInterpreter
        boundaries={'DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY'}
        # Preserve retained history/feedback semantics instead of dropping a
        # saved exchange or claiming one draft was sent for several contacts.
        ordinary=not any(seen) and all(o.approved_summary is None
            and LiteralSpanInterpreter().interpret(o.text).kind not in boundaries for o,_ in checked)
        coalesce=ordinary and not first.retain_shared_life
        # Keep retained replies independent. In an already admitted sequence
        # an explicit title or owner correction can qualify the final lookup, without
        # treating earlier replies as unanswered or replaying their speech.
        revised=editing=False
        if (ordinary and first.retain_shared_life and first.privacy_class=='PROJECT'
                and binding.platform=='nana.space' and binding.surface=='chat.direct'
                and not any(o.shared_video_candidate_id for o,_ in checked)):
            from .memory_notes import revised_note_question
            preceding=tuple(o.text for o,_ in checked[:-1])
            last = checked[-1][0].text
            # A standalone opening question may be followed by details and
            # a title-only edit. Keep the other sentence boundaries intact.
            from ..continuity.retrieval_growth import _OPENING_QUESTION
            opening_edit = (len(preceding) >= 2 and _OPENING_QUESTION.fullmatch(preceding[0])
                            and _WORK_EDIT.match(last) and last.endswith('》')
                            and '《' in preceding[-1])
            body = preceding[1:] if opening_edit else preceding
            if pending_question_change((last, *reversed(preceding))):
                # The earlier question is already superseded, even when
                # the named person in a contrast conflicts with it.
                editing=True
                revised=bool(revised_note_question(last, preceding))
            elif not any(c in ''.join(body) for c in '？?。！!'):
                revised=bool(revised_note_question(last, preceding)
                             or revised_note_question(last, preceding, dated=True))
                # Use only the adjacent, unambiguous change of owner. An
                # inline correction already scopes its own independent reply.
                if (not revised and not corrected_summary_label((last,))
                        and corrected_summary_label((last, *reversed(preceding)))):
                    revised=True
                # An ambiguous edit still invalidates the earlier title.
                # Withhold note lookup throughout this pending correction.
                editing=revised or bool(opening_edit) or pending_work_edit(preceding, last)
        results=[];unanswered=();deferred_ids=set();completed=False;observed_at_us=r.clock.utc_now_us()
        try:
            for i,(o,_) in enumerate(checked):
                if r.stop_requested:raise CoreError('SURFACE_SEQUENCE_INTERRUPTED_NO_REPLAY')
                for mid in unanswered:
                    MemoryService(r.store).read(mid)  # Withdrawal wins before a later model call.
                revision_context=None
                if editing:
                    revision_context=()
                    if revised and i==len(checked)-1 and all(row.get('exchange_record_id') for row in results):
                        revision_context=tuple(row['message_memory_id'] for row in results)
                result=self.receive(o,observed_at_us=observed_at_us,_defer_render=coalesce and i<len(checked)-1,
                    _respond_to=unanswered if coalesce else (),_revision_context=revision_context)
                result={**result,'respond_to_memory_ids':list((*unanswered,result['message_memory_id']))
                    if result.get('text') and result.get('message_memory_id') else []}
                results.append(result)
                key=result.get('message_id','')
                if r.store.db.execute("SELECT 1 FROM cognitive_requests WHERE request_key IN (?,?) AND state='UNKNOWN'",
                        ('life.interpret.'+key,'life.render.'+key)).fetchone():
                    raise CoreError('SURFACE_SEQUENCE_INCOMPLETE_NO_REPLAY')
                if result.get('render_state')=='DEFERRED_TO_CONTINUATION':
                    unanswered=(*unanswered,result['message_memory_id']);deferred_ids.add(result['message_memory_id'])
                else:
                    if (unanswered and result.get('render_state') not in {'UNVERIFIED_MODEL_WORDING','C_CHOSE_SILENCE'}
                            and result.get('mode')!='RESPECT_BOUNDARY'):
                        raise CoreError('SURFACE_SEQUENCE_INCOMPLETE_NO_REPLAY')
                    unanswered=()
            completed=True
            return {'state':'SHADOW_SEQUENCE_REVIEWED','results':results,
                'coalesced':any(x.get('render_state')=='UNVERIFIED_MODEL_WORDING'
                    and len(x['respond_to_memory_ids'])>1 for x in results),
                'delivered':False,'execution_authority':False}
        finally:
            if not completed:
                self._app._recent=[turn for turn in self._app._recent if turn.message_memory_id not in deferred_ids]
