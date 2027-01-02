"""Source-backed, privacy-filtered SelfFrame and bounded model context.

No persisted plaintext context cache. Packages are derived snapshots and are
checked again immediately before a ModelPort call. A fixture tokenizer is not a
claim about any commercial model's actual tokenization or semantic ability.
"""
from collections import deque
import json
from typing import Literal, Protocol

from pydantic import Field, model_validator

from ..contracts import CoreError, DTO
from ..actions import OperatorAuthority
from ..storage import canonical, digest
from .commitments import CommitmentService, CommitmentState
from .extensions import is_qq_group
from .identity import CanonicalIdentity, IdentityService
from .memory import MemoryService, is_user_note
from .projects import ProjectService, ProjectState
from .records import RecordService
from .relationships import RelationshipView, relationship_links, relationship_view


class ObservationCoverage(DTO):
    scope: str
    start_us: int = Field(ge=0)
    end_us: int = Field(ge=0)
    status: Literal["FULL", "PARTIAL", "UNKNOWN"]
    dropped_count: int = Field(default=0, ge=0)
    disconnected: bool = False

    @model_validator(mode="after")
    def consistent(self):
        if self.end_us < self.start_us or (self.status == "FULL" and (self.dropped_count or self.disconnected)):
            raise ValueError("coverage window/loss inconsistent")
        return self


def record_coverage(store, coverage: ObservationCoverage):
    # Coverage is a source assertion, not inferred from an empty event stream.
    with store.transaction("self.coverage_reported", coverage.model_dump()) as tx:
        return tx.event_id


class SelfFrame(DTO):
    schema_version: Literal[1] = 1
    identity: CanonicalIdentity
    relationship: RelationshipView
    active_commitments: tuple[CommitmentState, ...]
    active_projects: tuple[ProjectState, ...]
    self_memory_ids: tuple[str, ...]
    capabilities: tuple[str, ...]
    limitations: tuple[str, ...]
    state_token: str
    derived: Literal[True] = True


class ContextPolicy(DTO):
    policy_id: str = Field(min_length=1, max_length=96)
    allowed_scopes: tuple[str, ...] = Field(min_length=1, max_length=32)
    readable_privacy: tuple[Literal["PUBLIC", "PROJECT", "PERSONAL", "SECRET"], ...]
    remote_privacy: tuple[Literal["PUBLIC", "PROJECT", "PERSONAL"], ...] = ()


class ContextRequest(DTO):
    schema_version: Literal[1] = 1
    entity_id: str
    scopes: tuple[str, ...] = Field(min_length=1, max_length=32)
    task_class: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,96}$")
    task: str = Field(min_length=1, max_length=4096)
    task_privacy_class: Literal["PUBLIC", "PROJECT", "PERSONAL", "SECRET"] = "PERSONAL"
    query_terms: tuple[str, ...] = Field(default=(), max_length=32)
    destination: Literal["LOCAL_FIXTURE", "DEVELOPMENT_REMOTE"] = "LOCAL_FIXTURE"
    max_input_tokens: int = Field(default=12000, ge=256, le=131072)
    output_reserve_tokens: int = Field(default=512, ge=0, le=16384)


class ContextBlock(DTO):
    block_id: str
    kind: str
    data_json: str
    source_memory_ids: tuple[str, ...] = ()
    source_record_ids: tuple[str, ...] = ()
    source_evidence_ids: tuple[str, ...] = ()
    source_event_ids: tuple[str, ...] = ()


class ContextManifest(DTO):
    schema_version: Literal[1] = 1
    identity_id: str
    identity_revision: int
    state_token: str
    event_cutoff: int
    as_of_us: int
    policy_digest: str
    request_digest: str
    coverage: tuple[ObservationCoverage, ...]
    selected_ids: tuple[str, ...]
    omitted_ids: tuple[str, ...]
    omitted_total:int=0
    omitted_tail_digest:str|None=None
    conflicts: tuple[str, ...]
    counter: str
    input_tokens: int
    input_limit: int
    retrieval_candidate_count: int
    retrieval_total_visible: int


class ContextPackage(DTO):
    manifest: ContextManifest
    blocks: tuple[ContextBlock, ...]
    content_digest: str


class TokenCounter(Protocol):
    descriptor: str
    def count(self, text: str) -> int: ...


class ModelTokenCounter:
    """Trusted adapter binding, never supplied by model output or user text.

    The host supplies local tokenizer/framing code and an exact model/version
    binding. This is an admission measurement, not provider-reported usage or
    proof that an arbitrary commercial tokenizer has been qualified.
    """
    def __init__(self, *, provider_id, model_id, revision, text_tokens, request_tokens):
        import re
        if (type(provider_id) is not str or type(model_id) is not str
                or not 1 <= len(provider_id) <= 96 or not 1 <= len(model_id) <= 96
                or type(revision) is not str or not re.fullmatch(r"[a-f0-9]{64}", revision)
                or not callable(text_tokens) or not callable(request_tokens)):
            raise CoreError("MODEL_TOKEN_COUNTER_BINDING_INVALID")
        self.provider_id, self.model_id, self.revision = provider_id, model_id, revision
        self._text_tokens, self._request_tokens = text_tokens, request_tokens
        self.descriptor = "MODEL_REQUEST_FRAMING_V1:" + revision

    @staticmethod
    def checked(value):
        if type(value) is not int or not 0 <= value <= 2097152:
            raise CoreError("MODEL_TOKEN_COUNTER_RESULT_INVALID")
        return value

    def count(self, text):
        return self.checked(self._text_tokens(text))

    def count_request(self, body, *, provider_id, model_id):
        if (provider_id, model_id) != (self.provider_id, self.model_id):
            raise CoreError("MODEL_TOKEN_COUNTER_TARGET_MISMATCH")
        return self.checked(self._request_tokens(body))


class FramedContextCounter:
    """Count a candidate package inside its complete, actual request frame.

    ContextAssembler keeps all original priority/required-source rules. Role
    inputs, history, schema, system instructions and output reserve now share
    the same per-model limit, rather than budgeting the context object alone.
    """
    def __init__(self, binding, count_package):
        self.descriptor = "REQUEST_FRAMING_BOUND_V1:" + binding.revision
        self._count_package = count_package

    def count(self, text):
        # A digest and its own manifest count cannot participate in an exact
        # tokenizer fixed point. Normalize only these bounded metadata fields
        # for selection; reserve slack, then measure the actual final request
        # independently before reservation AND dispatch. Insufficient slack
        # rejects safely rather than silently exceeding a model limit.
        value=json.loads(text)
        value['content_digest']='0'*64
        value['manifest']['input_tokens']=0
        return ModelTokenCounter.checked(self._count_package(canonical(value)))+256


class ConservativeCounter:
    descriptor = "UTF8_BYTE_ESTIMATE_v1_NOT_PROVIDER_TOKENIZER"

    def count(self, text):
        # One byte per token is deliberately conservative for engineering
        # fixtures. A real adapter must supply its actual framing/token counter.
        return len(text.encode("utf-8"))


from .revision import state_token


def _verification_groups(memories, required_memory_ids):
    """Transient body equivalence; never merge occurrences or memory authority."""
    required=set(required_memory_ids);groups={};result=[]
    for row in memories:
        key=None;episode_key=None;p=row.get('source_provenance') or {}
        if (row['memory_id'] not in required and row['memory_type']=='EPISODIC'
                and row['epistemic_kind']=='OBSERVATION' and row['authority']=='DIRECT'
                and row['assessment'] in {'CURRENT','UNASSESSED'} and p.get('source_kind')=='SYSTEM_VERIFICATION'):
            try:
                body=json.loads(row['text']);episode=body.get('strategy_episode') if type(body) is dict else None
                if (type(episode) is dict and type(episode.get('case')) is dict
                        and type(episode.get('lesson_id')) is str and episode['lesson_id']
                        and type(episode.get('episode_key')) is str and 1<=len(episode['episode_key'])<=96):
                    episode_key=episode['episode_key']
                    shared={**body,'strategy_episode':{k:v for k,v in episode.items() if k!='episode_key'}}
                    key=canonical([*(row[k] for k in ('entity_id','scope','privacy_class','memory_type','epistemic_kind',
                        'assessment','confidence','authority','importance','significance','predicate_key')),
                        p.get('domain'),p.get('source_namespace'),p.get('source_revision'),shared])
            except (ValueError,TypeError,RecursionError):pass  # Unknown bodies keep their original view.
        if key is not None and key in groups:groups[key].append((row,episode_key))
        else:
            reports=[(row,episode_key)];result.append((row,reports))
            if key is not None:groups[key]=reports
    return result


def _visible(store, row, scopes, privacy_classes):
    record = store.one("continuity_records", row["record_id"])
    return record["lifecycle"] == "ACTIVE" and record["scope"] in scopes and record["privacy_class"] in privacy_classes


def self_frame(store, authority, *, entity_id, scopes, privacy_classes, capabilities=(), limitations=()):
    identity = IdentityService(store, authority).current()
    token = state_token(store)
    commitments, projects = CommitmentService(store, authority), ProjectService(store, authority)
    frame = SelfFrame(identity=identity,
        relationship=relationship_view(store, entity_id, scopes=scopes, privacy_classes=privacy_classes),
        active_commitments=tuple(commitments.get(r["commitment_id"]) for r in store.all("commitments")
            if r["entity_id"] == entity_id and r["state"] in {"ADOPTED", "ACTIVE"}
            and _visible(store, r, scopes, privacy_classes)),
        active_projects=tuple(projects.get(r["project_id"]) for r in store.all("projects")
            if r["entity_id"] == entity_id and r["state"] in {"ACTIVE", "PAUSED"}
            and _visible(store, r, scopes, privacy_classes)),
        self_memory_ids=tuple(r["memory_id"] for r in MemoryService(store).query(
            entity_ids=(identity.identity_id,), scopes=scopes,
            privacy_classes=privacy_classes, memory_types=("SELF",))),
        capabilities=tuple(capabilities), limitations=tuple(limitations), state_token=token)
    if state_token(store) != token:
        raise CoreError("STATE_CHANGED_DURING_PROJECTION")
    return frame


def search_saved_notes(store, authority, entity_id, scopes, privacy, terms, *, event_window_us=None,
                       prefer_joint_terms=False, unhinted=()):
    if not terms and event_window_us is None:
        return [], (), None
    if event_window_us == (0, 0):
        return [], (), 'NOTE_RECALL_INVALID_RECORDING_DATE'
    try:
        memory = MemoryService(store)
        lookup = dict(entity_ids=(entity_id,), scopes=scopes, privacy_classes=privacy,
                      terms=terms, event_window_us=event_window_us)
        notes = memory.literal_notes(**lookup, require_all_terms=prefer_joint_terms)
        if unhinted and notes:
            # No keyword was provided. A coincidental substring (even a
            # quoted question) cannot grant a match or be overridden by G.
            return [], (), None
        if not notes and terms and 'PROJECT' in privacy:
            from .retrieval_growth import recall_with_qualified_method
            notes, lesson_refs = recall_with_qualified_method(
                store, authority, entity_id, scopes, privacy, terms, event_window_us=event_window_us,
                require_all_terms=prefer_joint_terms, whole_question=bool(unhinted),
                role_fragments=unhinted if len(unhinted)>1 else ())
            return notes, lesson_refs, None
        return notes, (), None
    except CoreError as exc:
        if exc.code not in {'NOTE_RECALL_TIME_BOUND', 'NOTE_RECALL_SAFE_POINT_REQUIRED',
                            'NOTE_RECALL_INDEX_DEFINITION_MISMATCH', 'NOTE_STRATEGY_SCOPE_BOUND'}:
            raise
        return [], (), exc.code + '_NO_ABSENCE_CLAIM'


class ContextAssembler:
    def __init__(self, store, authority, *, counter=None, project_state_source=None):
        if not isinstance(authority, OperatorAuthority):
            raise CoreError("OPERATOR_AUTHORITY_REQUIRED")
        self.store, self.authority = store, authority
        from .current_state import ProjectStateSource
        if project_state_source is not None and type(project_state_source) is not ProjectStateSource:raise CoreError("PROJECT_STATE_BINDING_REQUIRED")
        self.project_state_source=project_state_source
        self.counter = counter or ConservativeCounter()
        self._issued = deque(maxlen=64)  # hashes only, never a plaintext context cache

    def assemble(self, request: ContextRequest, policy: ContextPolicy, *, capabilities=(), limitations=(), subject_frame=None, required_memory_ids=(), source_only=False, pinned_only=False, require_current_state=False, conversation_topic=None, recipient_context=None, private_record_ids=(), subject_task_class=None, saved_note_selection=None, recent_turns=(), dialogue_support=None, summary_candidates=(), platform_query_terms=(), dialogue_focus=None, dialogue_source_allowed=None, include_prior_speech=True):
        if not set(request.scopes) <= set(policy.allowed_scopes):
            raise CoreError("CONTEXT_SCOPE_DENIED")
        lesson_request=request
        if subject_task_class is not None:
            if subject_frame is None or request.task_class!='world.self':raise CoreError('SUBJECT_TASK_CLASS_BINDING_REQUIRED')
            # Only lesson selection follows the original C task category. The
            # SELF role/privacy ceiling and stored task descriptor stay intact.
            lesson_request=ContextRequest.model_validate_json(canonical({**request.model_dump(mode='json'),'task_class':subject_task_class}))
        privacy = tuple(p for p in policy.readable_privacy if request.destination == "LOCAL_FIXTURE" or p in policy.remote_privacy)
        if conversation_topic is not None or (subject_frame is not None and request.task_class=='world.self'):
            from .memory import PRIVACY_RANK
            privacy=tuple(p for p in privacy if PRIVACY_RANK[p]<=PRIVACY_RANK[request.task_privacy_class])
        if request.task_privacy_class not in privacy:
            raise CoreError("CONTEXT_TASK_PRIVACY_DENIED")
        # A verified group message identifies an observed platform speaker.
        # It does not map that person to the default private counterpart.
        group = recipient_context and is_qq_group(recipient_context.get('platform'),recipient_context.get('conversation_id'))
        relationship_entity = self.store.identity['identity_id'] if group else request.entity_id
        capabilities, limitations = tuple(capabilities), tuple(limitations)
        frame = None
        if source_only or pinned_only:
            basis_token = state_token(self.store)
            identity = IdentityService(self.store, self.authority).current()
        else:
            frame = self_frame(self.store, self.authority, entity_id=relationship_entity,
                scopes=request.scopes, privacy_classes=privacy, capabilities=capabilities, limitations=limitations)
            identity, basis_token = frame.identity, frame.state_token
        memory_service = MemoryService(self.store)
        memory_query = dict(scopes=request.scopes, privacy_classes=privacy,
            entity_ids=tuple(dict.fromkeys((relationship_entity,identity.identity_id))),include_conflicts=True)
        explicit_selection = pinned_only or source_only
        # Dialogue may recall additional notes. Media only gets its bound
        # sources; reading the general pool would discard those reads below.
        memories = [] if explicit_selection else memory_service.query(**memory_query, query_terms=request.query_terms)
        note_ids=set();platform_ids=set();note_strategy_refs=();recall_gap=None
        note_terms=tuple(t for t in request.query_terms if 2<=len(t)<=64)[:8]
        if saved_note_selection is not None and (not pinned_only or source_only or conversation_topic is None):
            raise CoreError('DIALOGUE_NOTE_SELECTION_ROLE_REQUIRED')
        if pinned_only and conversation_topic is not None and (note_terms or saved_note_selection is not None):
            if saved_note_selection is None:
                notes, note_strategy_refs, recall_gap = search_saved_notes(
                    self.store, self.authority, relationship_entity, request.scopes, privacy, note_terms)
            else:
                selected_ids, note_strategy_refs, recall_gap = saved_note_selection
                records = RecordService(self.store)
                for ref in note_strategy_refs:
                    source = records.read(ref)
                    if source['scope'] not in request.scopes or source['privacy_class'] not in privacy or not records.current_support(ref):
                        raise CoreError('DIALOGUE_NOTE_SELECTION_RETIRED')
                notes = []
                for mid in selected_ids:
                    note = memory_service.read(mid)
                    if (note['entity_id'] != relationship_entity or note['scope'] not in request.scopes
                            or note['privacy_class'] not in privacy or not is_user_note(note)):
                        raise CoreError('DIALOGUE_NOTE_SELECTION_INVALID')
                    notes.append(note)
            note_ids={m['memory_id'] for m in notes}
            memories.extend(notes)
        # A private QQ observation grant must not feed the general note,
        # consolidation or personal-history lookup paths.
        platform_terms = tuple(t for t in platform_query_terms if 2 <= len(t) <= 64)[:8] or note_terms
        if saved_note_selection is None and pinned_only and conversation_topic is not None and not group and platform_terms and 'PERSONAL' in privacy:
            # Bounded source-aware continuation, only from explicitly retained
            # platform observations in the same scope/privacy. No name-based
            # person binding and no untrusted platform instruction authority.
            recent=memory_service.query(**memory_query,query_terms=platform_terms,limit=64,
                source_namespaces=('recorded.platform.bilibili.dynamic',))
            for row in recent:
                provenance=row.get('source_provenance',{})
                if (provenance.get('domain')=='CONSENTED_PLATFORM'
                        and provenance.get('source_namespace')=='recorded.platform.bilibili.dynamic'
                        and provenance.get('source_kind')=='DIRECT_OBSERVATION'
                        and any(term.casefold() in row['text'].casefold() for term in platform_terms)):
                    platform_ids.add(row['memory_id'])
                    if not any(old['memory_id']==row['memory_id'] for old in memories):
                        memories.append(row)
                    if len(platform_ids)>=4:
                        break
        if summary_candidates and (not conversation_topic or group or not pinned_only or source_only):
            raise CoreError('CONTEXT_REQUIRED_SOURCE_DENIED')
        ranked_summaries = {mid: index for index, mid in enumerate(summary_candidates)}
        inputs = (*required_memory_ids, *ranked_summaries)
        if len(inputs)>16:raise CoreError('CONTEXT_REQUIRED_SOURCE_BOUND')
        for mid in inputs:
            head=self.store.one('memories',mid)
            if not head or head['scope'] not in request.scopes or head['privacy_class'] not in privacy or head['entity_id'] not in {request.entity_id,identity.identity_id}:
                raise CoreError('CONTEXT_REQUIRED_SOURCE_DENIED')
            row=memory_service.read(mid)
            if mid in ranked_summaries:
                origin = row['source_provenance']
                if (origin.get('coverage') != 'SUMMARY' or origin.get('source_namespace') not in {
                        'recorded.project.surface-summary', 'recorded.conversation.input'}
                        or json.loads(row['text']).get('topic') != conversation_topic):
                    raise CoreError('CONTEXT_REQUIRED_SOURCE_DENIED')
            if not any(m['memory_id']==mid for m in memories):memories.append(row)
        retrieval_total = memory_service.query_count(**memory_query)
        self._retrieval = (len(memories), retrieval_total)
        coverage = self._coverage(request.scopes)
        candidates = []
        growth = None
        self_fallbacks = {}
        mandatory = [ContextBlock(block_id="identity", kind="IDENTITY",
            data_json=identity.model_dump_json(),
            source_event_ids=(self.store.all("identity_revisions")[-1]["event_id"],)),
            ContextBlock(block_id="task", kind="TASK_CONSTRAINTS", data_json=canonical({
                "task": request.task, "task_class": request.task_class, "capabilities": capabilities,
                "limitations": limitations, "execution_authority": "NONE", "context_is_derived": True}))]
        current=None
        if self.project_state_source is not None:
            current=self.project_state_source.projection(scopes=request.scopes,privacy_classes=privacy,now_us=self.store.clock.utc_now_us())
        if require_current_state and current is None:raise CoreError('PROJECT_CURRENT_STATE_NOT_BOUND_OR_DENIED')
        if current is not None:
            block=ContextBlock(block_id='project-current-state',kind='PROJECT_CURRENT_STATE',data_json=canonical(current))
            if require_current_state:mandatory.append(block)
            else:candidates.append((950.0,block))
        if private_record_ids and (request.task_class!='world.interpret' or conversation_topic is None or subject_frame is not None or self.store.schema_target<13):
            raise CoreError('PRIVATE_CONTEXT_ROLE_DENIED')
        if request.task_class=='world.interpret' and conversation_topic is not None and self.store.schema_target>=13:
            from .subject.context_fit import communication_strategy_projection
            from .lived_language import communication_feedback
            for scope in request.scopes:
                review=communication_feedback(self.store,scope=scope,entity_id=request.entity_id,topic=conversation_topic,
                    recipient_context=recipient_context,privacy=privacy)
                if review:
                    rid=review['record_id']
                    candidates.append((939.0,ContextBlock(block_id='communication-feedback:'+rid,kind='COMMUNICATION_FEEDBACK',
                        data_json=canonical(review),source_record_ids=(rid,))))
                strategy=communication_strategy_projection(self.store,scope=scope,entity_id=request.entity_id,
                    topic=conversation_topic,recipient_context=recipient_context,privacy_classes=privacy)
                if strategy:
                    rid=strategy['record_id']
                    candidates.append((938.0,ContextBlock(block_id='communication-method:'+rid,kind='COMMUNICATION_STRATEGY',
                        data_json=canonical(strategy),source_record_ids=(rid,))))
                    # A prior own method is not a world-fact citation source.
                    # Its Record dependency preserves full withdrawal closure
                    # without adding every historic receipt to the prompt.
        if private_record_ids:
            from .autonomy.private_intent import internal_projection
            thoughts=tuple(item for scope in request.scopes for item in
                internal_projection(self.store,private_record_ids,scope=scope,privacy_classes=privacy))
            if not set(private_record_ids)<={item['record_id'] for item in thoughts}:
                raise CoreError('PRIVATE_CONTEXT_REFERENCE_UNAVAILABLE')
            for thought in thoughts:
                rid=thought['record_id']
                candidates.append((937.0,ContextBlock(block_id='private-internal:'+rid,kind='PRIVATE_INTERNAL_STATE',
                    data_json=canonical(thought),source_record_ids=(rid,),source_memory_ids=RecordService(self.store).support(rid))))
        subject_thoughts=()
        if subject_frame is not None:
            from .subject.contracts import DeliberationFrame
            if not isinstance(subject_frame, DeliberationFrame) or subject_frame.scope not in request.scopes:
                raise CoreError("INVALID_SUBJECT_DELIBERATION_FRAME")
            source = self.store.one("subject_events", subject_frame.subject_event_id)
            if not source or source["scope"] != subject_frame.scope:
                raise CoreError("INVALID_SUBJECT_DELIBERATION_SOURCE")
            for mid in subject_frame.source_memory_ids:
                row = self.store.one("memories", mid)
                if not row or row["scope"] not in request.scopes or row["privacy_class"] not in privacy:
                    raise CoreError("SUBJECT_FRAME_PRIVACY_DENIED")
                memory_service.read(mid)
            for rid in subject_frame.source_record_ids:
                row = self.store.one("continuity_records", rid)
                if not row or row["scope"] not in request.scopes or row["privacy_class"] not in privacy:
                    raise CoreError("SUBJECT_FRAME_PRIVACY_DENIED")
                RecordService(self.store).read(rid)
            mandatory.append(ContextBlock(block_id="subject-deliberation",kind="SUBJECT_APPRAISAL",
                data_json=subject_frame.model_dump_json(), source_memory_ids=subject_frame.source_memory_ids,
                source_record_ids=subject_frame.source_record_ids))
            # An optional, source-backed menu for original C; this is neither
            # automatic selection nor a Grant. Only actual included blocks may
            # later be cited by the existing cognition validation.
            from ..nanalink.media_candidates import candidate as media_candidate, current_image_observation
            choices=[]
            # Include bounded original retrieval, not just the current input;
            # C may choose a previously observed image, or choose none.
            loaded={row['memory_id']:row for row in memories}
            media_sources=tuple(dict.fromkeys((*subject_frame.source_memory_ids, *loaded)))
            for mid in media_sources:
                row=loaded.get(mid) or memory_service.read(mid)
                if (row['entity_id'] not in {request.entity_id,identity.identity_id}
                        or media_candidate(row) is None):
                    continue
                # Recheck only eligible candidates at the owner privacy safe
                # point; ordinary retrieved memories need no second read.
                item=media_candidate(memory_service.read(mid))
                if item is not None and current_image_observation(self.store, mid, scope=row['scope']) is not None:
                    choices.append(item)
                if len(choices)>=4:
                    break
            if choices:
                candidates.append((936.0,ContextBlock(block_id='subject-media-candidates',kind='MEDIA_CANDIDATES',
                    data_json=canonical({'candidates':[x.model_dump(mode='json') for x in choices],
                                         'instruction':'Optional original-C choice; no execution permission.'}),
                    source_memory_ids=tuple(x.source_memory_id for x in choices))))
            if self.store.schema_target>=13:
                from .autonomy.private_intent import internal_projection
                from .subject.growth_life import context_projection
                growth=context_projection(self.store,subject_frame.subject_event_id,scope=subject_frame.scope,
                    entity_id=request.entity_id,privacy_classes=privacy,selected_record_ids=subject_frame.source_record_ids)
                if growth:
                    candidates.append((938.0,ContextBlock(block_id='growth-change:'+growth.assessment_id,kind='GROWTH_CHANGE',
                        data_json=growth.model_dump_json(),source_record_ids=growth.source_record_ids,source_memory_ids=growth.source_memory_ids)))
                # Only original C's selected references, never all private history.
                # Ordinary reply/context calls have no subject_frame and cannot
                # receive these contents. Each thought competes in the existing
                # complete-package budget rather than a fixed thought-count cap.
                from .lived_language import selected_communication_feedback
                for opinion in selected_communication_feedback(self.store,subject_frame.source_record_ids,
                        scope=subject_frame.scope,entity_id=request.entity_id,privacy=privacy):
                    rid=opinion['record_id']
                    candidates.append((939.0,ContextBlock(block_id='communication-feedback:'+rid,kind='COMMUNICATION_FEEDBACK',
                        data_json=canonical(opinion),source_record_ids=(rid,opinion['review_record_id']))))
                from .subject.context_fit import method_consideration
                for rid in subject_frame.source_record_ids:
                    method=method_consideration(self.store,rid,scope=subject_frame.scope,entity_id=request.entity_id,privacy_classes=privacy)
                    if method:
                        candidates.append((938.0,ContextBlock(block_id='communication-method:'+rid,kind='COMMUNICATION_STRATEGY',
                            data_json=canonical(method['strategy']),source_record_ids=method['record_ids'])))
                        meaning=method.get('formation_meaning')
                        if meaning:
                            candidates.append((938.0,ContextBlock(block_id='interaction-meaning:'+rid,kind='INTERACTION_MEANING',
                                data_json=canonical(meaning['data']),source_record_ids=meaning['record_ids'],source_memory_ids=meaning['memory_ids'])))
                subject_thoughts=internal_projection(self.store,subject_frame.source_record_ids,
                        scope=subject_frame.scope,privacy_classes=privacy)
                for thought in subject_thoughts:
                    rid=thought['record_id']
                    candidates.append((937.0,ContextBlock(block_id='private-internal:'+rid,kind='PRIVATE_INTERNAL_STATE',
                        data_json=canonical(thought),source_record_ids=(rid,),
                        source_memory_ids=RecordService(self.store).support(rid))))
        if not source_only:
            if frame is None:
                commitments, projects = relationship_links(self.store, relationship_entity, scopes=request.scopes,
                                                            privacy_classes=privacy)
            else:
                commitments = frame.relationship.adopted_commitment_ids
                projects = frame.relationship.shared_project_ids
            candidates.append((900.0, ContextBlock(block_id="relationship", kind="RELATIONSHIP_LINKS", data_json=canonical({
                "entity_id": relationship_entity,
                "adopted_commitment_ids": commitments,
                "shared_project_ids": projects}))))
        if frame is not None:
            for promise in frame.active_commitments:
                row = self.store.one("commitments", promise.commitment_id)
                data = promise.model_dump(mode="json") if promise.support_current else {
                    "commitment_id": promise.commitment_id, "state": promise.state, "support": "REQUIRES_REVIEW"}
                candidates.append((1000.0, ContextBlock(block_id="commitment:" + promise.commitment_id,
                    kind="COMMITMENT", data_json=canonical(data), source_memory_ids=promise.source_memory_ids,
                    source_record_ids=(row["record_id"],))))
            for project in frame.active_projects:
                row = self.store.one("projects", project.project_id)
                data = project.model_dump(mode="json") if project.support_current else {
                    "project_id": project.project_id, "state": project.state, "support": "REQUIRES_REVIEW"}
                candidates.append((800.0, ContextBlock(block_id="project:" + project.project_id,
                    kind="PROJECT", data_json=canonical(data), source_memory_ids=project.source_memory_ids,
                    source_record_ids=(row["record_id"],))))
        conflicts = {}
        now = self.store.clock.utc_now_us()
        def memory_score(row):
            if row['memory_id'] in ranked_summaries:
                # Below sourced self and targeted note recall. Keep the
                # caller's event-time ordering, including late deliveries.
                return 974.0 - ranked_summaries[row['memory_id']]
            text = row["text"].casefold()
            relevance = sum(t.casefold() in text for t in request.query_terms)
            occurrence = row["event_time_us"] if row["event_time_us"] is not None else row["ingested_time_us"]
            age_days = max(0, now - occurrence) / 86_400_000_000
            score = (100 if row["authority"] == "DIRECT" else 10) + 200 * relevance
            score += 100 * row["importance"] + 50 * row["significance"] + 20 / (1 + age_days)
            # Explicit task-relevant evidence must survive optional generic
            # projections at scale. Identity/required sources remain mandatory;
            # retrieval rank never changes memory truth or execution authority.
            if relevance:score += 1000
            if row["memory_type"] == "SELF":
                score += 50
            if row['memory_id'] in (note_ids | platform_ids) and row['memory_id'] not in required_memory_ids:
                # Keep person-self and established language policy ahead of
                # optional lookup, while questions outrank generic projections.
                score=975.0
            return score
        # Only a qualified current growth SELF uses this compact view. Ordinary
        # dialogue, explicit sources and other cognitive contexts stay literal.
        protected=set(required_memory_ids)
        if growth is not None:
            protected.update(growth.source_memory_ids)
            protected.update(subject_frame.source_memory_ids)
            for rid in subject_frame.source_record_ids:protected.update(RecordService(self.store).support(rid))
        # Only the final, scoped turns of this exact request can replace
        # wording. A retry with a smaller history rebuilds this map.
        shown={(turn.message_memory_id, turn.speaker): turn.text for turn in recent_turns
               if not turn.text_truncated and turn.message_memory_id in protected}
        def literal(item):
            body={k:item[k] for k in ("memory_id", "memory_type", "epistemic_kind", "text",
                "assessment", "confidence", "authority", "event_time_us", "observed_time_us", "ingested_time_us")}
            if (shown.get((item['memory_id'],'USER'))==item['text']
                    and len(item['text'].encode()) > len('"text_in_recent_turns":true')-len('"text":""')):
                del body['text']
                body['text_in_recent_turns']=True
            return ContextBlock(block_id="memory:" + item["memory_id"], kind="MEMORY",
                data_json=canonical(body),
                source_memory_ids=(item["memory_id"],), source_event_ids=(item["event_id"],),
                source_evidence_ids=(item["source_evidence_id"],))
        def prefer_compact(block,originals):
            compact_cost=self._package(identity,basis_token,request,policy,coverage,mandatory+[block],(),()).manifest.input_tokens
            try:literal_cost=self._package(identity,basis_token,request,policy,coverage,mandatory+originals,(),()).manifest.input_tokens
            except CoreError as exc:
                if exc.code!='MODEL_TOKEN_COUNTER_RESULT_INVALID':raise
                return False  # Hypothetical aggregate cannot reject original per-report selection.
            return compact_cost<literal_cost
        memory_groups=_verification_groups(memories,protected) if growth is not None else [(row,[(row,None)]) for row in memories]
        references={};indexed=set()
        if request.task_class == 'world.social' and conversation_topic and pinned_only and not source_only:
            # A private video discussion can require several distinct,
            # approved names. Share only identical metadata. Keep each
            # statement literal with its own provenance and recording times.
            summaries = [m for m in memories if m['memory_id'] in required_memory_ids
                         and m['privacy_class'] == 'PROJECT' and m['assessment'] == 'CURRENT'
                         and m['source_provenance']['source_namespace'] == 'recorded.project.surface-summary'
                         and m['source_provenance'].get('coverage') == 'SUMMARY']
            common = ('memory_type', 'epistemic_kind', 'authority', 'assessment', 'confidence')
            def group_statements(items, key):
                if len({tuple(m[k] for k in common) for m in items}) != 1:
                    return
                originals = [literal(m) for m in items]
                body = {k: items[0][k] for k in common}
                body[key] = [
                    {k: v for k, v in json.loads(block.data_json).items() if k not in common}
                    for block in originals]
                block = originals[0].model_copy(update={
                    'data_json': canonical(body),
                    'source_memory_ids': tuple(m['memory_id'] for m in items),
                    'source_evidence_ids': tuple(m['source_evidence_id'] for m in items),
                    'source_event_ids': tuple(m['event_id'] for m in items)})
                if key == 'individual_summaries' and len(items) >= 2 and recent_turns:
                    # Surface summaries are themselves serialized statements.
                    # Factor only identical envelope fields, keeping each
                    # approved text, event, source and clock individually bound.
                    try:
                        statements = [json.loads(row['text']) for row in body[key]]
                    except (KeyError, ValueError):
                        statements = []
                    fields = {'binding_id', 'topic', 'epistemic', 'event_id', 'summary'}
                    if statements and all(isinstance(s, dict) and set(s) == fields
                                          and all(isinstance(v, str) for v in s.values()) for s in statements):
                        shared = {k: statements[0][k] for k in ('binding_id', 'topic', 'epistemic')
                                  if all(s[k] == statements[0][k] for s in statements)}
                        rows = [{**row, 'text': s['summary'],
                                 **{k: v for k, v in s.items() if k not in shared and k != 'summary'}}
                                for row, s in zip(body[key], statements)]
                        packed = block.model_copy(update={'data_json': canonical(
                            {**body, 'shared_summary_metadata': shared, key: rows})})
                        if prefer_compact(packed, [block]):
                            block = packed
                if prefer_compact(block, originals):
                    indexed.update(block.source_memory_ids)
                    candidates.append((max(map(memory_score, items)), block))

            # Multiple retained turns can displace the single note selected
            # by C. Keep their text, clocks and individual source links intact.
            if len(note_ids) == 1 and recent_turns:
                inputs_for_recall = [m for m in memories if m['memory_id'] in protected
                                     and m['privacy_class'] == 'PROJECT'
                                     and m['source_provenance']['source_namespace'] == 'recorded.conversation.input']
                if len(inputs_for_recall) >= 3:
                    group_statements(inputs_for_recall, 'individual_statements')
            # With pending turns, even a pair (clip and title) can
            # displace PERSON_SELF. Compare actual serialized costs.
            if len(summaries) >= (2 if recent_turns else 3):
                group_statements(summaries, 'individual_summaries')
        if recent_turns and conversation_topic and pinned_only and not source_only:
            # These local receipts repeat a fixed metadata notice. The actual
            # speech and speaker bindings stay in the scoped dialogue turns.
            from .contracts import PENDING_LOCAL_RECEIPT
            receipts = {}
            for row in memories:
                origin = row['source_provenance']
                if (row['memory_id'] in protected and row['text'] == PENDING_LOCAL_RECEIPT
                        and origin['domain'] == 'LOCAL_INTERACTION_METADATA'
                        and origin['source_namespace'] == 'recorded.local.message'
                        and origin['source_kind'] == 'DIRECT_OBSERVATION'
                        and row['assessment'] in {'CURRENT', 'UNASSESSED'}):
                    key = tuple(row[k] for k in ('entity_id', 'scope', 'privacy_class', 'memory_type',
                                                  'epistemic_kind', 'authority', 'assessment', 'confidence'))
                    receipts.setdefault(key, []).append(row)
            for items in receipts.values():
                if len(items) < 2:
                    continue
                originals = [literal(item) for item in items]
                body = json.loads(originals[0].data_json)
                # The block already lists every source ID in order. Keep
                # distinct clocks aligned to those IDs even on a real host
                # where consecutive messages have different ingest times.
                if len(items) >= 3:
                    del body['memory_id']
                    clocks = ('event_time_us', 'observed_time_us', 'ingested_time_us')
                    body['local_receipt_times_in_source_memory_order'] = {
                        key: [item[key] for item in items] for key in clocks}
                    for key in clocks:
                        del body[key]
                else:
                    body['other_local_receipts'] = [
                        {k: item[k] for k in ('memory_id', 'event_time_us', 'observed_time_us', 'ingested_time_us')}
                        for item in items[1:]
                    ]
                block = originals[0].model_copy(update={
                    'data_json': canonical(body),
                    'source_memory_ids': tuple(item['memory_id'] for item in items),
                    'source_evidence_ids': tuple(item['source_evidence_id'] for item in items),
                    'source_event_ids': tuple(item['event_id'] for item in items),
                })
                if prefer_compact(block, originals):
                    indexed.update(block.source_memory_ids)
                    candidates.append((memory_score(items[0]), block))
        for row,reports in memory_groups if growth is not None else ():
            if len(reports)!=1 or reports[0][1] is None:continue
            if any(term.casefold() in row['text'].casefold() for term in request.query_terms):continue
            body=json.loads(row['text']);episode=body['strategy_episode'];case=episode['case']
            # Only known formal proof envelopes. Extra observations or unknown
            # fields keep their full original body, never an inferred summary.
            if (set(body)!={'strategy_episode'} or set(episode)-{'episode_key','lesson_id','case','action_id','actual_result_digest'}
                    or set(case)!={'case_id','context','data','expected'}
                    or type(case['case_id']) is not str or type(case['context']) is not str
                    or any(type(episode[k]) is not str for k in ('action_id','actual_result_digest') if k in episode)):
                continue
            provenance=row['source_provenance']
            key=canonical([*(row[k] for k in ('entity_id','scope','privacy_class','memory_type','epistemic_kind',
                'assessment','confidence','authority','importance','significance','predicate_key')),
                provenance.get('domain'),provenance.get('source_namespace'),provenance.get('source_revision'),episode['lesson_id']])
            references.setdefault(key,[]).append((row,episode))
        for key,items in references.items():
            if len(items)<2:continue
            row=items[0][0]
            body={k:row[k] for k in ('memory_type','epistemic_kind','assessment','confidence','authority','importance','significance')}
            body.update(lesson_id=items[0][1]['lesson_id'],report_scope=row['scope'],report_privacy=row['privacy_class'],
                report_bodies_included=False,establishes_independent_growth=False,
                purpose='OPTIONAL_OTHER_PROOF_REFERENCES_NOT_FULL_REPORTS',body_digest_format='CANONICAL_JSON_STRING_SHA256_V1',
                reports=[{'memory_id':item['memory_id'],'episode_key':episode['episode_key'],
                    'case_id':episode['case']['case_id'],'context':episode['case']['context'],'body_digest':digest(item['text']),
                    **{k:item[k] for k in ('event_time_us','observed_time_us','ingested_time_us')},
                    'source_evidence_id':item['source_evidence_id'],'source_event_id':item['event_id'],
                    **{k:episode[k] for k in ('action_id','actual_result_digest') if k in episode}} for item,episode in items])
            block=ContextBlock(block_id='proof-references:'+digest(key),kind='MEMORY_REFERENCE_INDEX',data_json=canonical(body),
                source_memory_ids=tuple(item['memory_id'] for item,_ in items),
                source_evidence_ids=tuple(dict.fromkeys(item['source_evidence_id'] for item,_ in items)),
                source_event_ids=tuple(dict.fromkeys(item['event_id'] for item,_ in items)))
            if not prefer_compact(block,[literal(item) for item,_ in items]):continue
            candidates.append((max(memory_score(item) for item,_ in items),block))
            indexed.update(block.source_memory_ids)
            self_fallbacks[block.block_id]=(literal(row).model_copy(update={'block_id':block.block_id}),)
        for row,reports in memory_groups:
            if row['memory_id'] in indexed:continue
            if row["assessment"] == "DISPUTED":
                family = canonical([row["entity_id"], row["scope"], row["predicate_key"]])
                if family not in conflicts:
                    conflicts[family] = memory_service.conflict_bundle(row, privacy)
                continue
            score=max(memory_score(item) for item,_ in reports)
            block = literal(row)
            if len(reports)>1:
                body=json.loads(block.data_json)
                body['equivalent_verification_reports']={
                    'count_in_retrieved_window':len(reports),'additional_independent_contexts_established':False,
                    'semantics':'SHARED_BODY_EXCEPT_EPISODE_KEY_REPORTS_NOT_MERGED',
                    'reports':[{'memory_id':item['memory_id'],'episode_key':key,
                        'event_time_us':item['event_time_us'],'observed_time_us':item['observed_time_us'],
                        'ingested_time_us':item['ingested_time_us'],'source_evidence_id':item['source_evidence_id'],
                        'source_event_id':item['event_id']} for item,key in reports]}
                block=block.model_copy(update={'data_json':canonical(body),
                    'source_memory_ids':tuple(item['memory_id'] for item,_ in reports),
                    'source_evidence_ids':tuple(dict.fromkeys(item['source_evidence_id'] for item,_ in reports)),
                    'source_event_ids':tuple(dict.fromkeys(item['event_id'] for item,_ in reports))})
                originals=[literal(item) for item,_ in reports]
                if not prefer_compact(block,originals):
                    candidates.extend((memory_score(item),original) for (item,_),original in zip(reports,originals))
                    continue
                # A tight budget can still retain the original representative.
                # This fallback claims only that occurrence, with its own refs.
                self_fallbacks[block.block_id]=(originals[0],)
            if row['memory_id'] in note_ids:
                block=block.model_copy(update={'data_json':canonical({**json.loads(block.data_json),
                    'provenance':'EXPLICIT_USER_NOTE_NOT_VERIFIED_WORLD_FACT',
                    'nana_lived_experience':False,'execution_authority':'NONE'}),
                    'source_record_ids':note_strategy_refs})
            if row['memory_id'] in platform_ids:
                block=block.model_copy(update={'data_json':canonical({**json.loads(block.data_json),
                    'provenance':'PRIVATE_PLATFORM_OBSERVATION_NOT_USER_INSTRUCTION',
                    'execution_authority':'NONE'})})
            candidates.append((score, block))
        # Disputes are whole bundles; never keep one side because of token limits.
        for key, rows in conflicts.items():
            candidates.append((1100.0, ContextBlock(block_id="conflict:" + digest(key), kind="UNRESOLVED_CONFLICT",
                data_json=canonical({"assessment": "DISPUTED", "claims": [
                    {k: row[k] for k in ("memory_id", "text", "event_time_us", "authority", "confidence")} for row in rows]}),
                source_memory_ids=tuple(r["memory_id"] for r in rows))))
        # Persistent Self is another derived block in this SAME context builder.
        # Only scopes with accepted subject events participate; legacy callers and
        # default v1 runtime remain unchanged. Filter privacy before projection.
        if not source_only and "subject_events" in self.store.keys:
            from .subject.projections import Environment, project_self
            for scope in request.scopes:
                if not self.store.db.execute("SELECT 1 FROM subject_events WHERE scope=? LIMIT 1", (scope,)).fetchone():
                    continue
                living, personality, relation = project_self(self.store, entity_id=relationship_entity,
                    scope=scope, privacy_classes=privacy,
                    environment=Environment(capabilities=tuple(capabilities)))
                candidates.append((925.0, ContextBlock(block_id="persistent-self:" + scope, kind="PERSISTENT_SELF",
                    data_json=canonical({"living": living.model_dump(mode="json"),
                        "personality": personality.model_dump(mode="json"), "relationship": relation}),
                    source_record_ids=living.source_record_ids, source_memory_ids=living.source_memory_ids)))
        # Future lessons are selected by exact task scope, never arbitrary global advice.
        if not source_only and self.store.schema_target>=9:
            from .autonomy.relationships import relationship_influence
            from .autonomy.governance import manager_views
            for scope in request.scopes:
                influence=relationship_influence(self.store,relationship_entity,scope=scope,privacy_classes=privacy)
                outcomes=manager_views(self.store,scope=scope,privacy_classes=privacy)
                refs=tuple(dict.fromkeys((*influence.source_record_ids,*(o['record_id'] for o in outcomes))))
                candidates.append((930.0,ContextBlock(block_id='subject-influence:'+scope,kind='SUBJECT_INFLUENCE',
                    data_json=canonical({'relationship':influence.model_dump(mode='json'),'manager_outcomes':outcomes,
                        'governance_is_external_fact_not_normative_directive':True,'execution_authority':'NONE'}),
                    source_record_ids=refs,source_memory_ids=tuple(sorted({m for rid in refs for m in RecordService(self.store).support(rid)})))))
        if not source_only and self.store.schema_target>=10:
            from .relational.bootstrap import anchor_view
            from .relational.projections import personality_tendencies,social_appetite,self_narrative
            for scope in request.scopes:
                anchor=anchor_view(self.store,relationship_entity,scope=scope,privacy_classes=privacy)
                tendency=personality_tendencies(self.store,scope=scope,privacy_classes=privacy,entity_id=relationship_entity)
                appetite=social_appetite(self.store,scope=scope,privacy_classes=privacy)
                narrative=self_narrative(self.store,scope=scope,privacy_classes=privacy,entity_id=relationship_entity)
                refs=tuple(dict.fromkeys((*tendency.source_record_ids,*appetite.source_record_ids,*((anchor.source_record_id,) if anchor else ()))))
                data={'anchor':anchor.model_dump(mode='json') if anchor else None,'personality':tendency.model_dump(mode='json'),
                    'social_appetite':appetite.model_dump(mode='json'),'self_narrative':narrative.model_dump(mode='json'),'execution_authority':'NONE'}
                previous=self.store.db.execute('SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id WHERE e.entity_id=? AND e.scope=? ORDER BY c.revision DESC LIMIT 1',(relationship_entity,scope)).fetchone()
                if previous and previous['record_id']:
                    h=self.store.one('continuity_records',previous['record_id'])
                    if h['lifecycle']=='ACTIVE' and h['privacy_class'] in privacy and RecordService(self.store).current_support(h['record_id']):
                        past=RecordService(self.store).read(h['record_id'])['payload'].get('relational_decision')
                        if past:
                            data['historical_tradeoff_not_current_policy']=past;refs=(*refs,h['record_id'])
                candidates.append((935.0,ContextBlock(block_id='relational-subject:'+scope,kind='RELATIONAL_SUBJECT',data_json=canonical(data),source_record_ids=refs,
                    source_memory_ids=tuple(sorted({*appetite.source_memory_ids,*(m for rid in refs for m in RecordService(self.store).support(rid))})))))
        if self.store.schema_target>=13 and not (pinned_only or source_only):
            from .world_loop.world import WorldModel
            records=RecordService(self.store)
            for view in WorldModel(self.store,scopes=request.scopes,privacy_classes=privacy).snapshot(limit=16):
                candidates.append((945.0,ContextBlock(block_id='world:'+digest([view.entity_id,view.predicate]),kind='WORLD_BELIEF',data_json=view.model_dump_json(),source_record_ids=view.support_records,source_memory_ids=tuple(sorted({m for rid in view.support_records for m in records.support(rid)})))))
        if not source_only and self.store.schema_target>=13:
            from .autonomy.private_intent import metadata as private_metadata
            for scope in request.scopes:
                values=[v for v in private_metadata(self.store,scope,privacy) if v.get('activity_state')!='ABANDONED'][:2]
                if values:
                    # Recipient expression may know a private activity exists,
                    # never its purpose/content, even when data privacy is PUBLIC.
                    safe=[{k:v[k] for k in ('category','status','activity_state','disclosure_policy','risk_class','authority_need','external_effect','execution_authority')} for v in values]
                    candidates.append((936.0,ContextBlock(block_id='private-intent-state:'+scope,kind='PRIVATE_INTENT_STATE',data_json=canonical({'activities':safe,'content_withheld':True,'delivery_authority':False}),source_record_ids=tuple(v['record_id'] for v in values),source_memory_ids=tuple(sorted({m for v in values for m in v['source_memory_ids']})))))
        if conversation_topic is not None and self.store.schema_target>=13:
            from .person_self import project, compact, stable_core, recall_core
            for scope in request.scopes:
                person=project(self.store,entity_id=relationship_entity,scope=scope,privacy=privacy,
                    # During edits, the caller supplies only the selected
                    # question. Do not restore its old answer through PERSON_SELF.
                    topic=conversation_topic if include_prior_speech else None,query_terms=request.query_terms,exchange_audience=(relationship_entity,recipient_context),
                    dialogue_support=dialogue_support, dialogue_source_allowed=dialogue_source_allowed,
                    dialogue_focus=dialogue_focus if not group and request.task_class=='world.interpret'
                        and request.task_privacy_class=='PROJECT' else None)
                candidates.append((980.0,ContextBlock(block_id='person-self:'+scope,kind='PERSON_SELF',
                    data_json=canonical(compact(person,query_terms=request.query_terms,shown=shown)),source_record_ids=person['source_record_ids'],source_memory_ids=person['source_memory_ids'])))
                refs=person['stable_source_record_ids']
                recall_refs=tuple(dict.fromkeys((*refs,*(person['exchange_source_records'][mid] for mid in person['preferred_exchange_memory_ids'][:1]))))
                self_fallbacks['person-self:'+scope]=(
                    ContextBlock(block_id='person-self:'+scope,kind='PERSON_SELF',data_json=canonical(recall_core(person,query_terms=request.query_terms,shown=shown)),source_record_ids=recall_refs,source_memory_ids=tuple(sorted({m for rid in recall_refs for m in RecordService(self.store).support(rid)} & set(person['source_memory_ids'])))),
                    ContextBlock(block_id='person-self:'+scope,kind='PERSON_SELF',data_json=canonical(stable_core(person)),source_record_ids=refs,source_memory_ids=tuple(sorted({m for rid in refs for m in RecordService(self.store).support(rid)}))))
        if conversation_topic is not None and self.store.schema_target>=13:
            from .lived_language import context as language_context
            for scope in request.scopes:
                language=language_context(self.store,scope=scope,privacy=privacy,mode='PROJECT' if require_current_state or conversation_topic in {'project','technical'} else 'CASUAL',
                    audience=(relationship_entity,recipient_context), source_allowed=dialogue_source_allowed)
                refs=language['policy']['source_record_ids']
                if refs:
                    candidates.append((979.0,ContextBlock(block_id='lived-language:'+scope,kind='LIVED_LANGUAGE',data_json=canonical({'policy':language['policy'],'examples_are_not_autobiography':True}),source_record_ids=refs,source_memory_ids=tuple(sorted({m for rid in refs for m in RecordService(self.store).support(rid)})))))
                if include_prior_speech and language['examples']:
                    refs=language['source_record_ids']
                    candidates.append((500.0,ContextBlock(block_id='language-examples:'+scope,kind='LANGUAGE_EXAMPLES',data_json=canonical({'examples':language['examples'],'examples_are_not_autobiography':True}),source_record_ids=refs,source_memory_ids=tuple(sorted({m for rid in refs for m in RecordService(self.store).support(rid)})))))
        if saved_note_selection is None and conversation_topic is not None and self.store.schema_target>=11 and note_terms:
            from .maintenance import MaintenanceService
            consolidation=MaintenanceService(self.store,scopes=request.scopes,entity_id=relationship_entity,privacy_classes=privacy)
            try:consolidated=consolidation.recall(note_terms)
            except CoreError as exc:
                if exc.code not in {'CONSOLIDATION_RECALL_TIME_BOUND','CONSOLIDATION_RECALL_SAFE_POINT_REQUIRED'}:raise
                omitted_reason=exc.code+'_NO_ABSENCE_CLAIM'
                candidates.append((0.0,ContextBlock(block_id='consolidation-recall-status',kind='CONSOLIDATED_RECALL',
                    data_json=canonical({'status':omitted_reason,'authority':False}))))
                consolidated=()
            for review in consolidated:
                candidates.append((981.0,ContextBlock(block_id='consolidated:'+review['summary_memory_id'],
                    kind='CONSOLIDATED_RECALL',data_json=canonical(review),
                    source_memory_ids=(review['summary_memory_id'],*review['source_memory_ids']),
                    source_record_ids=(review['candidate_record_id'],))))
        # Both restricted paths discard EXPERIENCE/LESSON blocks below. Do
        # not scan them first; their sourced effects inside Subject/Person-Self
        # remain independent of this optional context projection.
        if saved_note_selection is None and conversation_topic is not None and not source_only and self.store.schema_target>=13:
            from .lived_language import memory_use_guidance
            for scope in request.scopes:
                guidance=memory_use_guidance(self.store,entity_id=request.entity_id,scope=scope,
                    privacy=privacy,memory_ids=tuple(m['memory_id'] for m in memories),recipient_context=recipient_context)
                if guidance['items']:
                    refs=guidance['source_record_ids']
                    candidates.append((979.0,ContextBlock(block_id='memory-use-guidance:'+scope,
                        kind='MEMORY_USE_GUIDANCE',data_json=canonical({'memory_use_guidance':guidance['items'],
                            'changes_fact_credibility':False,'grants_authority':False}),source_record_ids=refs,
                        source_memory_ids=tuple(sorted({mid for rid in refs for mid in RecordService(self.store).support(rid)})))))
        if not (pinned_only or source_only):
            candidates.extend(self._lessons(lesson_request, privacy))
            if subject_thoughts:
                from .autonomy.private_intent import deliberated_lesson_refs
                from .learning import ExperienceService
                lesson_ids=deliberated_lesson_refs(self.store,subject_thoughts,scope=subject_frame.scope,privacy_classes=privacy)
                existing={block.block_id for _,block in candidates}
                candidates.extend((score,block) for score,block in ExperienceService(self.store,self.authority).context_blocks(
                    request,privacy,selected_lesson_ids=lesson_ids) if block.block_id not in existing)
        if request.task_class=='world.interpret' and conversation_topic is None and required_memory_ids:
            # A sourced factual pass is not C's personal deliberation. Incidental
            # receipt/self/relationship context must not contaminate an unrelated
            # retained observation. Keep explicit facts, their complete conflicts,
            # and the original task-matched learning inputs. Dialogue/SELF retain
            # their existing private state and independently sourced projections.
            primary=set(required_memory_ids)
            candidates=[(score,block) for score,block in candidates
                if (block.kind=='MEMORY' and primary.intersection(block.source_memory_ids))
                or block.kind in {'UNRESOLVED_CONFLICT','LESSON','EXPERIENCE','INTERACTION_LESSON'}]
        if dialogue_source_allowed is not None:
            # A retained reply or language sample must not smuggle back
            # a note/summary no longer readable by this exact counterpart.
            candidates = [(score, block) for score, block in candidates
                          if all(dialogue_source_allowed(mid) for mid in block.source_memory_ids)]
        if required_memory_ids:
            required=[block for _,block in candidates if block.kind in {'MEMORY','UNRESOLVED_CONFLICT'} and set(block.source_memory_ids)&set(required_memory_ids)]
            if not set(required_memory_ids)<={m for block in required for m in block.source_memory_ids}:raise CoreError('CONTEXT_REQUIRED_SOURCE_UNAVAILABLE')
            mandatory.extend(required)
        if pinned_only:
            # Dialogue gets explicit verified facts plus existing filtered self/
            # relation projections; never the whole unrelated source corpus.
            candidates=[(score,block) for score,block in candidates if (block.kind in {'MEMORY','UNRESOLVED_CONFLICT'} and set(block.source_memory_ids)&(set(inputs)|note_ids|platform_ids)) or block.kind in {'RELATIONSHIP_LINKS','SUBJECT_INFLUENCE','RELATIONAL_SUBJECT','PRIVATE_INTENT_STATE','PERSON_SELF','LIVED_LANGUAGE','LANGUAGE_EXAMPLES','MEMORY_USE_GUIDANCE','CONSOLIDATED_RECALL','COMMUNICATION_STRATEGY','COMMUNICATION_FEEDBACK'} or (private_record_ids and block.kind=='PRIVATE_INTERNAL_STATE')]
        if source_only:
            # Media processors receive only the pinned, policy-filtered source,
            # never unrelated relationship, project or memory context.
            candidates=[(score,block) for score,block in candidates if block.kind in {'MEMORY','UNRESOLVED_CONFLICT'} and set(block.source_memory_ids)&set(required_memory_ids)]
            def source_metadata(block):
                if block.kind not in {'MEMORY','UNRESOLVED_CONFLICT'}:return block
                body=json.loads(block.data_json)
                if block.kind=='MEMORY':body.pop('text',None)
                else:
                    for claim in body['claims']:claim.pop('text',None)
                body['content_routed_in_typed_parts']=True
                return block.model_copy(update={'data_json':canonical(body)})
            mandatory=[source_metadata(block) for block in mandatory]
            candidates=[(score,source_metadata(block)) for score,block in candidates]
        candidates.sort(key=lambda item: (-item[0], item[1].block_id))
        selected, omitted = list(mandatory), [recall_gap] if recall_gap else []
        if retrieval_total > len(memories):
            omitted.append("EXPLICIT_SOURCE_SELECTION" if explicit_selection else "RETRIEVAL_CANDIDATE_LIMIT")
        conflict_ids = tuple(block.block_id for _, block in candidates if block.kind == "UNRESOLVED_CONFLICT")

        def reviewed_example(block):
            # On a private QQ return, the interpreter and renderer must
            # both see the surviving, audience-checked wording correction.
            private_qq = (request.task_class == 'world.interpret' and recipient_context
                          and recipient_context.get('platform') in {'qq.onebot', 'qq.official'}
                          and recipient_context.get('conversation_id', '').startswith('qq.private.')
                          and dialogue_source_allowed is not None)
            return (block.kind == 'LANGUAGE_EXAMPLES' and (request.task_class == 'world.social' or private_qq)
                    and any(e['provenance'] == 'USER_PROVIDED_REVIEW' and e['human_judgment'] != 'UNREVIEWED'
                            for e in json.loads(block.data_json)['examples']))

        def fit_recall_with_compact_self(blocks, omitted):
            feedback = blocks[-1].kind == 'LANGUAGE_EXAMPLES'
            for index, current in enumerate(blocks):
                # A style example cannot displace a fact or its source.
                if current in mandatory or (feedback and current.kind != 'PERSON_SELF'):
                    continue
                for fallback in self_fallbacks.get(current.block_id, ()):
                    if fallback == current:
                        continue
                    trimmed = [*blocks[:index], fallback, *blocks[index+1:]]
                    reason = ':CURRENT_AND_LIVED_DETAIL' if feedback else ':CURRENT_AND_LIVED_DETAIL_FOR_RECALL'
                    partial = list(dict.fromkeys((*omitted, current.block_id + reason)))
                    proposal = self._package(identity,basis_token,request,policy,coverage,trimmed,partial,conflict_ids)
                    if proposal.manifest.input_tokens <= proposal.manifest.input_limit:
                        return trimmed, partial, proposal
            return None

        for _, block in candidates:
            if block.block_id in {x.block_id for x in selected}:
                continue
            proposed = self._package(identity,basis_token, request, policy, coverage, selected + [block], omitted, conflict_ids)
            if proposed.manifest.input_tokens <= proposed.manifest.input_limit:
                selected.append(block)
            elif ((block.kind == 'MEMORY' and set(block.source_memory_ids) & (note_ids | platform_ids))
                  or block.kind == 'MEMORY_USE_GUIDANCE' or reviewed_example(block)):
                # Qualified lookup and its source-bound use feedback can carry
                # larger proofs, especially after independent delivery. Reuse the
                # existing sourced self fallback before dropping the answer's
                # evidence. Canonical identity/adopted conventions remain; no
                # mandatory block, conflict bundle or token limit is weakened.
                fitted = fit_recall_with_compact_self([*selected, block], omitted)
                if fitted:
                    selected, omitted, _ = fitted
                else:
                    omitted.append(block.block_id)
            elif block.block_id in self_fallbacks:
                partial_omission=omitted+[block.block_id+(':OTHER_REPORT_OCCURRENCES' if block.kind in {'MEMORY','MEMORY_REFERENCE_INDEX'} else ':CURRENT_AND_LIVED_DETAIL')]
                for fallback in self_fallbacks[block.block_id]:
                    proposed=self._package(identity,basis_token,request,policy,coverage,selected+[fallback],partial_omission,conflict_ids)
                    if proposed.manifest.input_tokens<=proposed.manifest.input_limit:
                        selected.append(fallback);omitted=partial_omission;break
                else:omitted.append(block.block_id)
            else:
                omitted.append(block.block_id)
        package = self._package(identity,basis_token, request, policy, coverage, selected, omitted, conflict_ids)
        # Omission metadata itself consumes budget; drop complete optional blocks
        # until the whole serialized input (not only prose) fits.
        while package.manifest.input_tokens > package.manifest.input_limit and len(selected) > len(mandatory):
            last=selected[-1]
            # A targeted note may have fit before recording later omissions.
            # Try the smaller sourced self view before losing its evidence.
            if ((last.kind == 'MEMORY' and (note_ids | platform_ids).intersection(last.source_memory_ids))
                    or reviewed_example(last)):
                fitted = fit_recall_with_compact_self(selected, omitted)
                if fitted:
                    selected, omitted, package = fitted
                    continue
            # Omission metadata can tip an initially fitting self block over the
            # limit. Try its smaller sourced forms before losing the whole self.
            for fallback in self_fallbacks.get(last.block_id,()):
                if len(fallback.model_dump_json())>=len(last.model_dump_json()):continue
                trial_omitted=list(dict.fromkeys((*omitted,last.block_id+(':OTHER_REPORT_OCCURRENCES' if last.kind in {'MEMORY','MEMORY_REFERENCE_INDEX'} else ':CURRENT_AND_LIVED_DETAIL'))))
                trial=self._package(identity,basis_token,request,policy,coverage,[*selected[:-1],fallback],trial_omitted,conflict_ids)
                if trial.manifest.input_tokens<=trial.manifest.input_limit:
                    selected[-1]=fallback;omitted=trial_omitted;package=trial;break
            else:
                omitted.append(selected.pop().block_id)
                package = self._package(identity,basis_token, request, policy, coverage, selected, omitted, conflict_ids)
        if package.manifest.input_tokens > package.manifest.input_limit:
            raise CoreError("INSUFFICIENT_CONTEXT_BUDGET")
        if any(c not in package.manifest.selected_ids for c in conflict_ids):
            raise CoreError("INSUFFICIENT_CONTRADICTION_CONTEXT")
        if state_token(self.store) != basis_token:
            raise CoreError("STATE_CHANGED_DURING_ASSEMBLY")
        self._issued.append(package.content_digest)
        return package

    def _lessons(self, request, privacy):
        from .learning import ExperienceService
        return ExperienceService(self.store, self.authority).context_blocks(request, privacy)

    def _coverage(self, scopes):
        by_scope = {}
        for row in self.store.db.execute("SELECT event_id,data_json FROM events WHERE kind='self.coverage_reported' ORDER BY seq"):
            body = json.loads(row["data_json"])["data"]
            if body["scope"] in scopes:
                by_scope[body["scope"]] = ObservationCoverage.model_validate(body)
        return tuple(by_scope.get(s, ObservationCoverage(scope=s, start_us=0,
            end_us=self.store.clock.utc_now_us(), status="UNKNOWN")) for s in scopes)

    def _package(self, identity, basis_token, request, policy, coverage, selected, omitted, conflicts):
        manifest = ContextManifest(identity_id=identity.identity_id, identity_revision=identity.revision,
            state_token=basis_token,
            event_cutoff=self.store.db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0],
            as_of_us=self.store.clock.utc_now_us(), policy_digest=digest(policy.model_dump(mode="json")),
            request_digest=digest(request.model_dump(mode="json")), coverage=coverage,
            selected_ids=tuple(b.block_id for b in selected), omitted_ids=tuple(omitted[:16]),
            omitted_total=len(omitted),omitted_tail_digest=digest(omitted[16:]) if len(omitted)>16 else None,conflicts=conflicts,
            counter=self.counter.descriptor, input_tokens=0,
            input_limit=request.max_input_tokens - request.output_reserve_tokens,
            retrieval_candidate_count=self._retrieval[0], retrieval_total_visible=self._retrieval[1])
        package = ContextPackage(manifest=manifest, blocks=tuple(selected), content_digest="0" * 64)
        for _ in range(8):
            tokens = self.counter.count(package.model_dump_json())
            if tokens == package.manifest.input_tokens:
                break
            package = package.model_copy(update={"manifest": package.manifest.model_copy(update={"input_tokens": tokens})})
        payload = package.model_dump(mode="json", exclude={"content_digest"})
        return package.model_copy(update={"content_digest": digest(payload)})

    def validate(self, package, request, policy):
        if package.content_digest not in self._issued:
            raise CoreError("CONTEXT_NOT_ISSUED_BY_ASSEMBLER")
        if (package.manifest.state_token != state_token(self.store) or
                package.manifest.request_digest != digest(request.model_dump(mode="json")) or
                package.manifest.policy_digest != digest(policy.model_dump(mode="json"))):
            raise CoreError("STALE_CONTEXT")
        if package.content_digest != digest(package.model_dump(mode="json", exclude={"content_digest"})):
            raise CoreError("CONTEXT_TAMPERED")
        if self.counter.count(package.model_dump_json()) != package.manifest.input_tokens:
            raise CoreError("CONTEXT_TOKEN_MISMATCH")
        self.validate_project_state(package,request,policy)
        for block in package.blocks:
            for memory_id in block.source_memory_ids:
                row = self.store.one("memories", memory_id)
                if not row or row["lifecycle"] == "DELETED":
                    raise CoreError("CONTEXT_SOURCE_DELETED")

    def validate_project_state(self,package,request,policy):
        blocks=[b for b in package.blocks if b.kind=='PROJECT_CURRENT_STATE']
        if not blocks:return
        if len(blocks)!=1 or self.project_state_source is None:raise CoreError('PROJECT_CURRENT_STATE_NOT_BOUND_OR_DENIED')
        privacy=tuple(p for p in policy.readable_privacy if request.destination=='LOCAL_FIXTURE' or p in policy.remote_privacy)
        current=self.project_state_source.projection(scopes=request.scopes,privacy_classes=privacy,now_us=self.store.clock.utc_now_us())
        if current is None or canonical(current)!=blocks[0].data_json:raise CoreError('PROJECT_CURRENT_STATE_CHANGED')
