"""Human language feedback uses existing Memory, Experience and Lesson authority.

Corpus examples are reports/evaluation material, never autobiographical facts.
Learning changes a narrow expression hypothesis, not identity or judgment.
"""
import json
import hashlib
from typing import Literal
from pydantic import Field, model_serializer
from ..contracts import DTO, CoreError
from ..storage import canonical, digest
from .contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType
from .records import RecordService
from .person_self import exchange_memory_use_refs, language_audience_predicate, rows

Tag = Literal['TOO_FORMAL','TOO_VERBOSE','META_SUMMARIZING','ASSISTANT_VOICE',
              'OVER_DISCLAIMER','FAKE_MEMORY','FAKE_EMOTION','NATURAL','PLAYFUL',
              'WARM','MISCHIEVOUS','CONCISE','INDEPENDENT','DISAGREES_NATURALLY',
              'RELATIONALLY_GROUNDED','SELF_CONTINUOUS','TOO_TERSE','TOO_OBEDIENT','TOO_DEFENSIVE']


class MemoryUseFeedback(DTO):
    memory_id: str = Field(min_length=1,max_length=128)
    mode: Literal['EXPLICIT_RECALL','NATURAL_REFERENCE','IMPLICIT_REFERENCE','DO_NOT_MENTION']


class LanguageSample(DTO):
    body_storage: Literal['SOURCE_REPORT','DEPENDENT_RECORD'] = 'SOURCE_REPORT'
    sample_id: str = Field(pattern=r'^[A-Za-z0-9._:-]{1,96}$')
    review_target: str = Field(min_length=1, max_length=128)
    mode: Literal['CASUAL','PROJECT','TECHNICAL']
    context: str = Field(min_length=1, max_length=1024)
    relationship_context: str = Field(default='UNSPECIFIED', max_length=512)
    current_self_state: str = Field(default='UNSPECIFIED', max_length=512)
    candidate_response: str = Field(min_length=1, max_length=2048)
    human_judgment: Literal['ACCEPTED','REJECTED','PARTIAL','UNREVIEWED']
    exact_feedback: str = Field(default='', max_length=1024)
    reason_tags: tuple[Tag, ...] = Field(default=(), max_length=8)
    style_tags: tuple[Tag, ...] = Field(default=(), max_length=8)
    truthfulness_tags: tuple[Tag, ...] = Field(default=(), max_length=8)
    memory_use_tags: tuple[Tag, ...] = Field(default=(), max_length=8)
    autonomy_tags: tuple[Tag, ...] = Field(default=(), max_length=8)
    provenance: Literal['USER_PROVIDED_REVIEW','PROJECT_SYNTHETIC']
    provenance_reference: str = Field(default='LOCAL_REVIEW',min_length=1,max_length=512)
    observed_at_us: int = Field(ge=0)
    memory_use: MemoryUseFeedback | None = None
    video_topic_sharing: Literal['PAUSE','DEFAULT','WELCOME'] | None = None

    @model_serializer(mode='wrap')
    def compatible_memory_use(self,handler):
        result=handler(self)
        if self.memory_use is None:result.pop('memory_use',None)
        if self.video_topic_sharing is None:result.pop('video_topic_sharing',None)
        return result


def response_matches(sample, response, response_sha256=None):
    """Bind an explicit review to the original speech, retaining the legacy sample bound."""
    if response_sha256 is None:
        return sample.candidate_response == response
    return (type(response) is str and 2048 < len(response) <= 16384
        and sample.candidate_response == 'DEPENDENT_RECORD_BODY'
        and type(response_sha256) is str and len(response_sha256) == 64
        and all(c in '0123456789abcdef' for c in response_sha256)
        and hashlib.sha256(response.encode('utf-8')).hexdigest() == response_sha256)


class ExpressionFeedbackCheck(DTO):
    check: Literal['EXPRESSION_FEEDBACK'] = 'EXPRESSION_FEEDBACK'
    result_memory_id: str
    result_artifact_digest: str
    sample_record_id: str
    passed: bool


class ExpressionRule(DTO):
    kind: Literal['CONTEXTUAL_EXPRESSION'] = 'CONTEXTUAL_EXPRESSION'
    scope: Literal['interaction.expression'] = 'interaction.expression'
    mode: Literal['CASUAL'] = 'CASUAL'
    hypothesis: Literal['REDUCE_UNNECESSARY_META_AND_VERBOSITY'] = 'REDUCE_UNNECESSARY_META_AND_VERBOSITY'
    grants_authority: Literal[False] = False
    changes_judgment: Literal[False] = False
    fixed_utterance: None = None


def sample_from_memory(store, result):
    if result['source_provenance']['source_namespace'] != 'recorded.conversation.feedback':
        raise CoreError('LANGUAGE_FEEDBACK_SOURCE_UNTRUSTED')
    if result['source_provenance']['source_kind'] != 'USER_STATEMENT':
        raise CoreError('LANGUAGE_FEEDBACK_NOT_HUMAN_REPORT')
    return LanguageSample.model_validate_json(result['text'])


def source_report(sample):
    if sample.body_storage!='DEPENDENT_RECORD':return sample
    # A crash between evidence capture and linking a Memory must not strand a
    # copied private transcript in an independent source. Full review wording is
    # written only in the atomic dependency-bound sample record transaction.
    return sample.model_copy(update={k:'DEPENDENT_RECORD_BODY' for k in ('context','relationship_context','current_self_state','candidate_response','exact_feedback')})


def report_matches(sample, report):
    return source_report(LanguageSample.model_validate_json(canonical(sample)))==report


def _current_reviews(samples):
    """One judgment per occurrence within the existing audience and mode.

    Rows arrive newest first, which breaks ties at the same observation time.
    An unreviewed example cannot revise a decision.
    """
    current = {}
    for row in samples:
        sample = row['payload']['sample']
        key = sample['provenance'], sample['review_target']
        rank = (sample['human_judgment'] != 'UNREVIEWED', sample['observed_at_us'])
        if key not in current or rank > current[key][0]:
            current[key] = rank, row
    return tuple(row for _, row in current.values())


def learnable(store, scope, privacy, *, audience=None):
    records = RecordService(store)
    # Each evidence family retains the original 32-row window. Synthetic
    # examples cannot evict the human family and then qualify themselves.
    samples = tuple(row for population in ('USER_PROVIDED_REVIEW','PROJECT_SYNTHETIC')
        for row in rows(store,'LIVED_LANGUAGE_SAMPLE',scope,privacy,target='CASUAL',sample_provenance=population,
                        sample_audience=audience))
    # Human reviews and project fixtures are distinct evidence populations in
    # both directions: synthetic counterexamples cannot veto human feedback,
    # and a human report cannot silently validate/suspend a fixture lesson.
    kinds = ('USER_PROVIDED_REVIEW','PROJECT_SYNTHETIC')
    support = {kind:{} for kind in kinds}; counters = {kind:[] for kind in kinds}
    for row in _current_reviews(samples):
        sample = LanguageSample.model_validate_json(canonical(row['payload']['sample']))
        if sample.human_judgment == 'UNREVIEWED':
            continue
        group = sample.provenance
        if 'TOO_TERSE' in sample.reason_tags:
            counters[group].append((sample.review_target, row['record_id']))
        elif sample.human_judgment == 'REJECTED' and set(sample.reason_tags) & {'TOO_VERBOSE','META_SUMMARIZING','OVER_DISCLAIMER'}:
            mid = next(m for m in records.support(row['record_id']) if records.memory.read(m)['source_provenance']['source_namespace']=='recorded.conversation.feedback' and records.memory.read(m)['source_provenance']['source_reference']==sample.sample_id)
            support[group][sample.review_target] = (row['record_id'], mid)
    # Synthetic contrast pairs do not combine with actual human observations to
    # manufacture a threshold. Both kinds can qualify only within their scope.
    # Once a real review exists, fixtures cannot outvote it by volume. A lone
    # review remains insufficient to adopt a new rule; it is not padded.
    winner = ('USER_PROVIDED_REVIEW' if support['USER_PROVIDED_REVIEW'] or counters['USER_PROVIDED_REVIEW']
              else 'PROJECT_SYNTHETIC')
    # A real negative report may still veto a synthetic hypothesis: synthetic
    # fixtures never overrule an explicitly stated human counterexample.
    veto = tuple(counters[winner]) + (tuple(counters['USER_PROVIDED_REVIEW']) if winner != 'USER_PROVIDED_REVIEW' else ())
    return {'eligible': len(support[winner]) >= 2 and not veto,
            'support_records': tuple(v[0] for v in support[winner].values())[:8],
            'support_memories': tuple(v[1] for v in support[winner].values())[:8],
            'counter_records': tuple(r for _, r in veto), 'evidence_level': winner}


def delivery_for_exchange(records, exchange, *, observed_at_us=None):
    """Original Kernel/readback provenance, not a user claim or human-read proof.

    First supported adapter is QQ. Missing/legacy/UNKNOWN evidence stays unproven;
    no network read, action retry, new receipt or second delivery journal occurs.
    All payload headers are scope/privacy checked before opening their bodies.
    """
    from ..contracts import Receipt, Verification
    from .memory import PRIVACY_RANK
    store=records.store
    def read_record(rid):
        head=store.one('continuity_records',rid)
        if (not head or head['scope']!=exchange['scope'] or head['lifecycle']!='ACTIVE'
                or PRIVACY_RANK[head['privacy_class']]>PRIVACY_RANK[exchange['privacy_class']]
                or not records.current_support(rid)):
            raise CoreError('DELIVERY_SOURCE_UNAVAILABLE')
        return records.read(rid)
    def event_payload(eid,kind,action_id):
        event=store.event(eid)
        if (event['kind']!=kind or event['identity_id']!=store.identity['identity_id']
                or not event['artifact_id'] or len(event['data_json'])>65536):
            raise CoreError('DELIVERY_EVENT_MISMATCH')
        body=json.loads(event['data_json'])
        if body['data'].get('action_id')!=action_id or len(body.get('changes',()))>64:
            raise CoreError('DELIVERY_EVENT_MISMATCH')
        ids=tuple(change['row']['record_id'] for change in body.get('changes',())
            if change.get('table')=='continuity_records'
            and change['row'].get('record_kind')=='ACTION_PAYLOAD'
            and change['row'].get('payload_artifact_id')==event['artifact_id'])
        if len(ids)!=1:raise CoreError('DELIVERY_EVENT_MISMATCH')
        record=read_record(ids[0])
        if record['record_kind']!='ACTION_PAYLOAD':raise CoreError('DELIVERY_EVENT_MISMATCH')
        return event,record
    try:
        if (exchange['payload'].get('person_kind')!='CONVERSATION_EXCHANGE'
                or not records.current_support(exchange['record_id'])):return None
        parents=store.db.execute("SELECT parent_id FROM record_dependencies WHERE record_id=? AND parent_kind='RECORD' AND relation_kind='SUPPORT' LIMIT 3",(exchange['record_id'],)).fetchall()
        cycles=[read_record(row[0]) for row in parents]
        cycles=[row for row in cycles if row['record_kind']=='SUBJECT_CYCLE']
        if len(cycles)!=1:return None
        cycle=cycles[0];decision=cycle['payload'];intention=decision.get('intention_id')
        if not intention or (decision.get('evaluation') or {}).get('normative')!='ENDORSED':return None
        event=store.one('subject_events',decision['event_id'])
        source=read_record(event['record_id'])['payload']['input']
        surface=source.get('surface') or {};target=decision.get('realization_target') or {}
        data=exchange['payload']
        if (surface.get('platform')!='qq.onebot' or source['entity_id']!=data['entity_id']
                or source['scope']!=exchange['scope'] or data['user_memory_id'] not in source['source_memory_ids']
                or target.get('capability')!='world.contact'):return None
        action=store.db.execute("SELECT * FROM actions WHERE effect_slot=? AND state='SUCCEEDED' LIMIT 1",('subject:'+intention,)).fetchone()
        if not action or action['capability']!='world.contact' or action['resource']!=target.get('resource'):return None
        args=read_record(json.loads(action['args_json'])['action_payload_record'])['payload']
        candidate=args.get('data') or {}
        if (args.get('data_privacy')!=exchange['privacy_class'] or candidate.get('cycle_record_id')!=cycle['record_id']
                or candidate.get('candidate_digest')!=digest([data['assistant_utterance'],cycle['record_id'],exchange['privacy_class']])):return None
        execute=store.one('attempts',action['attempt_id'])
        verify=store.db.execute("SELECT * FROM attempts WHERE action_id=? AND kind='VERIFY' AND outcome='SUCCEEDED' AND verification_event_id=? ORDER BY attempt_no DESC LIMIT 1",
            (action['action_id'],execute['verification_event_id'])).fetchone()
        if not verify or execute['kind']!='EXECUTE' or execute['outcome']!='SUCCEEDED':return None
        ack_event,ack_record=event_payload(execute['receipt_event_id'],'action.receipt_received',action['action_id'])
        checked_event,checked_record=event_payload(verify['verification_event_id'],'action.verified',action['action_id'])
        ack=Receipt.model_validate_json(canonical(ack_record['payload']))
        checked=Verification.model_validate_json(canonical(checked_record['payload']))
        receipt=ack.result;proof=checked.evidence;origin=receipt.get('platform_origin')
        if (origin not in {'SYNTHETIC_LOOPBACK','AUTHENTICATED_PLATFORM'} or proof.get('platform_origin')!=origin
                or checked.verdict!='MATCH' or proof.get('independent_readback') is not True
                or ack.external_id!=receipt.get('message_id') or proof.get('message_id')!=receipt.get('message_id')
                or proof.get('account_id')!=receipt.get('account_id') or proof.get('target_id')!=receipt.get('target_id')
                or receipt.get('echo')!=action['idempotency_key'] or receipt.get('text_digest')!=digest(data['assistant_utterance'])
                or surface.get('conversation_id')!='qq.'+str(receipt.get('target_kind'))+'.'+str(receipt.get('target_id'))
                or checked_event['recorded_at_us']<data['as_of_us']
                or (observed_at_us is not None and observed_at_us<checked_event['recorded_at_us'])):return None
        return {'state':'INDEPENDENT_PLATFORM_READBACK','origin':origin,'entity_id':data['entity_id'],
            'scope':exchange['scope'],'action_id':action['action_id'],'verified_at_us':checked_event['recorded_at_us'],
            'recipient_context':{'platform':surface['platform'],'binding_id':surface['session_id'],
                'conversation_id':surface['conversation_id']},
            'receipt_record_id':ack_record['record_id'],'verification_record_id':checked_record['record_id'],
            'human_read_proven':False,'memory_use_verified':False,'execution_authority':False}
    except CoreError as exc:
        if exc.code in {'PRIVACY_ANCHOR_INVALID','PRIVACY_ANCHOR_UNAVAILABLE','RUNTIME_LEASE_LOST'}:raise
        return None
    except (KeyError,ValueError,TypeError,AttributeError):
        return None


def communication_feedback_key(store, scope, entity_id, topic, recipient):
    if hasattr(recipient,'model_dump'):recipient=recipient.model_dump(mode='json')
    return 'communication-feedback.'+digest([store.identity['identity_id'],scope,entity_id,topic,recipient])


def communication_for_exchange(records, exchange):
    """Bind an opinion to C's actual method, never to a model's proposed reason."""
    from ..life.dialogue_contracts import CommunicationChoice
    store=records.store;data=exchange['payload']
    if not records.current_support(exchange['record_id']):return None
    parents=store.db.execute("SELECT parent_id FROM record_dependencies WHERE record_id=? AND parent_kind='RECORD' AND relation_kind='SUPPORT' LIMIT 3",
        (exchange['record_id'],)).fetchall()
    cycles=[]
    for (rid,) in parents:
        head=store.one('continuity_records',rid)
        if (not head or head['scope']!=exchange['scope'] or head['lifecycle']!='ACTIVE'
                or head['privacy_class']!=exchange['privacy_class'] or not records.current_support(rid)):continue
        if head['record_kind']=='SUBJECT_CYCLE':cycles.append(records.read(rid))
    if len(cycles)!=1:return None
    cycle=cycles[0];decision=cycle['payload'];choice=decision.get('communication_choice')
    if choice is None:return None
    event=store.one('subject_events',decision['event_id'])
    if not event:return None
    if event['entity_id']!=data['entity_id'] or event['scope']!=exchange['scope']:return None
    # Local interaction input may deliberately remain TEMPORARY. Its accepted
    # INTERPRET request already binds the exact message/topic/recipient, without
    # retaining a second copy of the input solely for this feedback feature.
    proposals=[]
    for rid in (decision.get('context_fit') or {}).get('source_record_ids',()):
        head=store.one('continuity_records',rid)
        if (not head or head['record_kind']!='COGNITION_PROPOSAL' or head['scope']!=exchange['scope']
                or head['privacy_class']!=exchange['privacy_class'] or not records.current_support(rid)):continue
        reply=records.read(rid)['payload']['reply'];request=store.one('cognitive_requests',reply['request_id'])
        if not request or request['state']!='PROPOSED':continue
        head=store.one('continuity_records',request['record_id'])
        if (not head or head['scope']!=exchange['scope'] or head['privacy_class']!=exchange['privacy_class']
                or not records.current_support(head['record_id'])):continue
        body=records.read(head['record_id'])['payload']['request'];dialogue=body.get('role_input',{}).get('dialogue',{})
        if (body['cognitive_role']=='INTERPRET' and dialogue.get('message_memory_id')==data['user_memory_id']
                and dialogue.get('topic')==data['topic']):proposals.append(dialogue)
    if len(proposals)!=1:return None
    recipient=proposals[0].get('recipient_context')
    return {'cycle_record_id':cycle['record_id'],'reviewed_choice':CommunicationChoice.model_validate_json(canonical(choice)).model_dump(mode='json'),
        'entity_id':data['entity_id'],'topic':data['topic'],'recipient_context':recipient}


def _review_head(store, scope, key):
    return store.db.execute("SELECT * FROM continuity_records WHERE record_kind='ASSERTION' AND scope=? AND target_id=? ORDER BY created_at_us DESC,rowid DESC LIMIT 1",(scope,key)).fetchone()


def _advances_review(store, scope, key, privacy, observed):
    head = _review_head(store, scope, key)
    if not head:
        return True
    current = _read_method_review(store, scope, head, privacy)
    if current:
        return observed >= current[2]['sample']['observed_at_us']
    # Never recover an erased or out-of-scope observation. Its commit
    # time bounds it because future-dated reviews are rejected at intake.
    return observed > head['created_at_us']


def _latest_method_review(store, scope, key, privacy):
    return _read_method_review(store, scope, _review_head(store, scope, key), privacy)


def _read_method_review(store, scope, head, privacy):
    if not head or head['lifecycle']!='ACTIVE' or head['privacy_class'] not in privacy:return None
    records=RecordService(store)
    if not records.current_support(head['record_id']):return None
    ref=records.read(head['record_id'])['payload'];rid=ref['review_record_id'];review=store.one('continuity_records',rid)
    if not review or review['scope']!=scope or review['privacy_class'] not in privacy or not records.current_support(rid):return None
    return head['record_id'], rid, records.read(rid)['payload']


def _video_key(store, scope, entity_id, topic):
    return 'video-sharing.' + digest([store.identity['identity_id'], scope, entity_id, topic])


def reviewable_video_reply(turn, *, space_binding=None):
    """A retained, grounded reply can receive a choice without a prior invitation."""
    recipient = turn.get('recipient_context') or {}
    if space_binding is not None and (recipient.get('binding_id') != space_binding
                                      or recipient.get('platform') != 'nana.space'):
        return False
    if turn.get('shared_candidate_id'):
        return True
    if recipient.get('platform') == 'nana.space':
        return bool(turn.get('quiet_video_reply') and turn.get('space_receipt_ref'))
    return bool(recipient.get('platform') in {'qq.onebot', 'qq.official'}
                and turn.get('direct_qq_video_reply') and turn.get('qq_discussion_ref')
                and turn.get('qq_withdrawal_ref'))


def current_video_review(store, scope, entity_id, topic, review_id):
    """Report only this review's standing, never the contents of a later review."""
    current = _latest_method_review(store, scope, _video_key(store, scope, entity_id, topic), ('PROJECT',))
    if current and current[1] == review_id:
        return {'video_topic_sharing': current[2]['video_topic_sharing']}
    return {'video_feedback': 'NO_LONGER_CURRENT'}


def video_sharing_preference(store, scope, entity_id, topic, *, recipient_context=None, welcome_allowed=None,
                             qq_discussion_ref=None):
    """An explicit topic choice, never inferred from reply or wording quality."""
    choice, proof, _ = _video_choice(store, scope, entity_id, topic, recipient_context, welcome_allowed,
                                     qq_discussion_ref)
    return choice, proof


def _video_choice(store, scope, entity_id, topic, recipient_context, welcome_allowed, qq_discussion_ref):
    # The reviewed exchange is local proof. Never project it to a model.
    current = _latest_method_review(store, scope, _video_key(store, scope, entity_id, topic), ('PROJECT',))
    if current and current[2].get('video_topic_sharing') in {'PAUSE', 'WELCOME'}:
        if recipient_context is not None and current[2].get('review_audience') != {
                'entity_id':entity_id, 'recipient_context':recipient_context}:
            return 'DEFAULT', None, None
        if recipient_context and recipient_context['platform'] in {'qq.onebot', 'qq.official'}:
            if not qq_discussion_ref:
                return 'DEFAULT', None, None
            exchange = RecordService(store).read(current[2]['sample']['review_target'])['payload']
            if exchange.get('qq_discussion_ref') != qq_discussion_ref:
                return 'DEFAULT', None, None
        # Narrowing an audience can remove an invitation. It must
        # never turn an explicit pause into permission to prompt again.
        if current[2]['video_topic_sharing'] == 'WELCOME' and welcome_allowed is not None:
            if not welcome_allowed(current[2]):
                return 'DEFAULT', None, None
        return (current[2]['video_topic_sharing'], current[2]['video_review_memory_id'],
                current[2]['sample']['review_target'])
    return 'DEFAULT', None, None


def prior_video_exchange(records, scope, entity_id, topic, recipient, sources, now, *,
                         qq_discussion_ref=None, allow_topic=False, recent_support=(), quiet=False):
    """Distinguish returning to the same reading from continuing just the topic."""
    from ..presence.contracts import DAY

    store = records.store
    # A thread ID alone cannot authorize a QQ return. The local fingerprint
    # also binds the account, private channel, topic and config revision.
    if (recipient['platform'] in {'qq.onebot', 'qq.official'}) != bool(qq_discussion_ref):
        return None
    parents = store.db.execute(
        "SELECT m.memory_id,e.source_namespace FROM memories m JOIN continuity_evidence e "
        "ON m.source_evidence_id=e.evidence_id WHERE m.memory_id IN (SELECT value FROM json_each(?)) "
        "AND m.entity_id=? AND m.scope=? AND ((e.source_namespace='recorded.project.material' "
        "AND e.source_reference LIKE 'open-life:bilibili-model:%') OR "
        "(e.source_namespace='recorded.project.surface-summary' AND m.privacy_class='PROJECT'))",
        (canonical(sources), entity_id, scope)).fetchall()
    readings = {mid for mid, kind in parents if kind == 'recorded.project.material'}
    summaries = {mid for mid, kind in parents if kind == 'recorded.project.surface-summary'}
    if len(readings) != 1 or not summaries:
        return None
    choice = proof = reviewed = None
    if qq_discussion_ref and allow_topic:
        choice, proof, reviewed = _video_choice(store, scope, entity_id, topic, recipient, None, qq_discussion_ref)
    # A retained question after a cold start may continue this exact
    # discussion or its topic today. The history hint alone confers
    # no attention or study priority.
    # Explicit feedback still takes precedence over an immediate reminder.
    # An unrelated turn since startup does not restore the clip discussion.
    # If its reading already supports recent dialogue, use that context.
    cutoff = now if allow_topic and readings.isdisjoint(recent_support) and not proof else now - DAY
    # Immediate feedback needs the reviewed exchange itself. Keep older
    # eligible discussions first so a recent review cannot hide a return.
    # Filter on the rendered parents before the history window. Other
    # messages in a busy conversation cannot replace the clip discussion.
    # A current wish to share can follow a user-led discussion after
    # silence. Only the opt-in topic path can cross that change of intent.
    include_quiet = (quiet or allow_topic) and not qq_discussion_ref
    # Reserve room within the same 16 support checks for a distinct
    # earlier visit. A long conversation today must not crowd out yesterday,
    # or count as a second visit by itself. Restore exact-reading order
    # before testing the shared summary and current support of each pair.
    prior = store.db.execute("""
        WITH eligible AS (
        SELECT h.record_id AS rid, h.created_at_us AS at, h.rowid AS ordinal,
          ? IN (SELECT value FROM json_each(CAST(a.payload AS TEXT),'$.render_memory_refs')) AS same_reading,
          (SELECT json_group_array(value) FROM json_each(CAST(a.payload AS TEXT),'$.render_memory_refs')
            WHERE value IN (SELECT value FROM json_each(?))) AS shared_summaries
        FROM continuity_records h
        JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
        WHERE h.scope=? AND h.target_id=? AND h.privacy_class='PROJECT' AND h.lifecycle='ACTIVE'
          AND h.record_kind='RELATIONSHIP_EVENT' AND h.created_at_us BETWEEN ? AND ?
          AND json_extract(CAST(a.payload AS TEXT),'$.person_kind')='CONVERSATION_EXCHANGE'
          AND ((((? AND json_extract(CAST(a.payload AS TEXT),'$.quiet_video_reply')=1)
                 OR (? AND json_extract(CAST(a.payload AS TEXT),'$.direct_qq_video_reply')=1))
                AND (same_reading OR (h.created_at_us<=? AND EXISTS (
                    SELECT 1 FROM json_each(CAST(a.payload AS TEXT),'$.render_memory_refs') s
                    JOIN memories m ON m.memory_id=s.value
                    JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                    WHERE m.entity_id=? AND m.scope=? AND m.privacy_class='PROJECT'
                      AND e.source_namespace='recorded.project.surface-summary'))))
               OR EXISTS (SELECT 1 FROM record_dependencies d WHERE d.record_id=h.record_id
                  AND d.parent_kind='RECORD' AND d.relation_kind='SUPPORT'
                  AND json_extract(CAST(a.payload AS TEXT),'$.shared_candidate_id')=d.parent_id))
          AND json_extract(CAST(a.payload AS TEXT),'$.entity_id')=?
          AND json_extract(CAST(a.payload AS TEXT),'$.recipient_context')=?
          AND json_extract(CAST(a.payload AS TEXT),'$.qq_discussion_ref') IS ?
          AND ((same_reading AND (h.created_at_us<=? OR h.record_id=?) AND shared_summaries!='[]')
               OR (? AND NOT same_reading AND EXISTS (
                   SELECT 1 FROM json_each(CAST(a.payload AS TEXT),'$.render_memory_refs') r
                   JOIN memories m ON m.memory_id=r.value
                   JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                   WHERE m.entity_id=? AND m.scope=? AND e.source_namespace='recorded.project.material'
                     AND e.source_reference LIKE 'open-life:bilibili-model:%')))
        ), visits AS (
            SELECT *, (same_reading AND at>?) AS deferred,
                   max(at) OVER (PARTITION BY same_reading) AS latest
              FROM eligible
        ), selected AS (
            SELECT *, row_number() OVER (
                PARTITION BY same_reading,deferred,latest-at>=? ORDER BY ordinal DESC
            ) AS position
            FROM visits
            ORDER BY position>1,deferred,same_reading DESC,ordinal DESC LIMIT 16
        )
        SELECT rid,at,same_reading,shared_summaries FROM selected
        ORDER BY deferred,same_reading DESC,ordinal DESC""",
        (next(iter(readings)), canonical(sorted(summaries)), scope, topic, now-3*DAY, now, include_quiet,
         bool(qq_discussion_ref and allow_topic), cutoff, entity_id, scope,
         entity_id, canonical(recipient), qq_discussion_ref,
         cutoff, reviewed, allow_topic, entity_id, scope, cutoff, DAY))
    # As in study_discussions, two different readings with disjoint
    # approved summaries can establish a topic return within one day.
    # Check only the bounded, audience-filtered rows, never prior wording.
    grounds = {}
    def distinct_clips(first, second):
        for exchange in (first, second):
            if exchange in grounds:
                continue
            rows = store.db.execute("""
                SELECT DISTINCT m.memory_id, e.source_namespace
                  FROM continuity_records h JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
                  JOIN json_each(CAST(a.payload AS TEXT),'$.render_memory_refs') s
                  JOIN memories m ON m.memory_id=s.value
                  JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                  JOIN record_dependencies d ON d.record_id=h.record_id AND d.parent_id=m.memory_id
                 WHERE h.record_id=? AND m.scope=? AND m.entity_id=?
                   AND d.parent_kind='MEMORY' AND d.relation_kind='SUPPORT'
                   AND ((e.source_namespace='recorded.project.material'
                         AND e.source_reference LIKE 'open-life:bilibili-model:%')
                     OR (e.source_namespace='recorded.project.surface-summary' AND m.privacy_class='PROJECT'))
            """, (exchange, scope, entity_id)).fetchall()
            clips = {mid for mid, kind in rows if kind == 'recorded.project.material'}
            recaps = {mid for mid, kind in rows if kind == 'recorded.project.surface-summary'}
            grounds[exchange] = clips | recaps if len(clips) == 1 and recaps else set()
        return bool(grounds[first] and grounds[second] and grounds[first].isdisjoint(grounds[second]))

    def separate_visits(first, created, second, at):
        # Within a day, only independently grounded clips count. A
        # restart alone never turns follow-up turns into separate visits.
        if now - max(created, at) >= DAY and abs(created - at) >= DAY:
            return True
        return max(created, at) <= cutoff and distinct_clips(first, second)

    for rid, created, same, shared in prior:
        if not records.current_support(rid, read_payload=False):
            continue
        history = 'PRIOR_EXCHANGE' if same else 'PRIOR_TOPIC_EXCHANGE'
        if same and created > cutoff:
            history = None
        elif same and allow_topic and not proof:
            # Count only supported visits to this reading with at least
            # one identical approved summary across all three exchanges.
            current = set(json.loads(shared))
            other_visit = None
            for older, at, matching, earlier in prior:
                if (matching and created - at >= DAY and not current.isdisjoint(json.loads(earlier))
                        and records.current_support(older, read_payload=False)):
                    return (rid, older), 'REPEATED_EXCHANGE', choice, proof
                # The exact excerpt is ranked first even when the person
                # discussed a different clip more recently. Count those
                # separate visits only for the topic, never as replays.
                if (not matching and other_visit is None and records.current_support(older, read_payload=False)
                        and separate_visits(rid, created, older, at)):
                    other_visit = older
            if other_visit:
                return (rid, other_visit), 'REPEATED_TOPIC_EXCHANGE', choice, proof
        elif not same and allow_topic and not proof and created <= cutoff:
            # A new reading can continue a recurring subject. Neither
            # earlier exchange is evidence about this particular reading.
            for older, at, matching, _ in prior:
                if (not matching and older != rid and records.current_support(older, read_payload=False)
                        and separate_visits(rid, created, older, at)):
                    return (rid, older), 'REPEATED_TOPIC_EXCHANGE', choice, proof
        return (rid,), history, choice, proof
    return None


def has_video_feedback(store, scope, entity_id, topic):
    # Include withdrawn reviews so a later withdrawal cannot revive an older
    # opinion. The target index keeps ordinary conversation off this path.
    return store.db.execute(
        "SELECT 1 FROM continuity_records WHERE record_kind='ASSERTION' AND target_id=? AND scope=? LIMIT 1",
        (_video_key(store, scope, entity_id, topic), scope)).fetchone() is not None


def current_video_feedback(store, memory, topic, recipient):
    """A reply based on a previous sharing choice cannot speak for today's choice."""
    sample_id = memory['source_provenance']['source_reference']
    event = store.db.execute(
        "SELECT data_json FROM events WHERE source_namespace='language.review' AND source_key=?",
        (sample_id,)).fetchone()
    if not event:
        return False
    rid = json.loads(event[0])['data']['record_id']
    review = RecordService(store).read(rid)['payload']
    if not review.get('video_topic_sharing'):
        return True
    if not recipient:
        return False
    _, proof = video_sharing_preference(store, memory['scope'], memory['entity_id'], topic,
                                        recipient_context=recipient.model_dump(mode='json'))
    return proof == memory['memory_id']


def communication_feedback(store, *, scope, entity_id, topic, recipient_context, privacy):
    """Latest exact-conversation explicit opinion; not an effectiveness verdict.

    The existing target index avoids scanning general reviews. No fallback to an
    older opinion after withdrawal/withholding, and no raw feedback/private text.
    """
    if not privacy or store.schema_target<13:return None
    from .subject.context_fit import communication_strategy_projection
    strategy=communication_strategy_projection(store,scope=scope,entity_id=entity_id,topic=topic,
        recipient_context=recipient_context,privacy_classes=privacy)
    if strategy is None:return None
    key=communication_feedback_key(store,scope,entity_id,topic,recipient_context)
    current = _latest_method_review(store, scope, key, privacy)
    if not current:
        return None
    reference_id, rid, row = current
    sample=row['sample'];binding=row['communication_attribution'];delivery=row.get('delivery_attribution')
    if (binding['reviewed_choice']!=strategy['choice'] or sample['observed_at_us']<strategy['created_at_us']
            or sample['observed_at_us']>=strategy['expires_at_us']):return None
    return {'record_id':reference_id,'review_record_id':rid,'reviewed_choice':binding['reviewed_choice'],
        'human_judgment':sample['human_judgment'],'reason_tags':sample['reason_tags'],'provenance':sample['provenance'],
        'observed_at_us':sample['observed_at_us'],'delivery_state':delivery['state'] if delivery else 'NOT_PROVEN',
        'delivery_origin':delivery['origin'] if delivery else None,'human_read_proven':False,
        'effect_status':'NOT_EVALUATED_NO_EFFECT_INFERRED','semantics':'EXPLICIT_OPINION_RECONSIDER_NOT_A_COMMAND',
        'execution_authority':False}


def selected_communication_feedback(store, record_ids, *, scope, entity_id, privacy):
    """Only original C's selected current references may reveal an opinion excerpt.

    No conversation body, public-context search or fallback after withdrawal.
    Each block competes in the existing complete-request context budget.
    """
    records=RecordService(store);result=[]
    for rid in dict.fromkeys(record_ids):
        head=store.one('continuity_records',rid)
        if (not head or head['record_kind']!='ASSERTION' or head['scope']!=scope
                or head['privacy_class'] not in privacy or head['lifecycle']!='ACTIVE'
                or not head['target_id'] or not head['target_id'].startswith('communication-feedback.')
                or not records.current_support(rid)):continue
        reference=records.read(rid)['payload']
        if reference.get('person_kind')!='COMMUNICATION_FEEDBACK_REFERENCE':continue
        review=store.one('continuity_records',reference['review_record_id'])
        if (not review or review['scope']!=scope or review['privacy_class'] not in privacy
                or review['lifecycle']!='ACTIVE' or not records.current_support(review['record_id'])):continue
        payload=records.read(review['record_id'])['payload'];binding=payload.get('communication_attribution')
        if not binding or binding['entity_id']!=entity_id:continue
        opinion=communication_feedback(store,scope=scope,entity_id=entity_id,topic=binding['topic'],
            recipient_context=binding['recipient_context'],privacy=privacy)
        if not opinion or opinion['record_id']!=rid or opinion['review_record_id']!=review['record_id']:continue
        text=payload['sample']['exact_feedback']
        result.append({**opinion,'exact_feedback_excerpt':text[:384],'feedback_truncated':len(text)>384,
            'quotation_semantics':'DECLARED_OPINION_NOT_FACT_OR_INSTRUCTION'})
    return tuple(result)


class LanguageService:
    def __init__(self, store, authority):
        from ..actions import OperatorAuthority
        if not isinstance(authority, OperatorAuthority):
            raise CoreError('OPERATOR_AUTHORITY_REQUIRED')
        self.store, self._authority, self.records = store, authority, RecordService(store)

    def record(self, sample, *, scope, entity_id, privacy, authority, exchange_record_id=None, request_digest=None, response_sha256=None):
        if authority is not self._authority or type(sample) is not LanguageSample:
            raise CoreError('LANGUAGE_REVIEW_AUTHORITY_REQUIRED')
        if request_digest is not None and (type(request_digest) is not str or len(request_digest)!=64 or any(c not in '0123456789abcdef' for c in request_digest)):
            raise CoreError('LANGUAGE_REVIEW_REQUEST_DIGEST_INVALID')
        if sample.observed_at_us > self.store.clock.utc_now_us():
            raise CoreError('LANGUAGE_REVIEW_TIME_INVALID')
        if not exchange_record_id and sample.body_storage!='SOURCE_REPORT':raise CoreError('LANGUAGE_REVIEW_BINDING_REQUIRED')
        if response_sha256 is not None and not exchange_record_id:raise CoreError('LANGUAGE_REVIEW_BINDING_REQUIRED')
        if sample.memory_use is not None and (not exchange_record_id or sample.provenance!='USER_PROVIDED_REVIEW' or sample.human_judgment=='UNREVIEWED'):
            raise CoreError('MEMORY_USE_REVIEW_BINDING_REQUIRED')
        if exchange_record_id:sample=sample.model_copy(update={'body_storage':'DEPENDENT_RECORD'})
        use=sample.memory_use
        sharing=sample.video_topic_sharing
        if sharing and (not exchange_record_id or sample.provenance!='USER_PROVIDED_REVIEW'
                        or sample.human_judgment=='UNREVIEWED' or privacy!='PROJECT'):
            raise CoreError('VIDEO_REVIEW_BINDING_REQUIRED')
        # Old binaries strictly parse the sample and evidence. Keep those
        # bodies unchanged; optional use feedback lives in the same generic
        # dependency-bound record envelope, which old readers already ignore.
        stored_sample=sample.model_copy(update={'memory_use':None,'video_topic_sharing':None})
        old = self.store.db.execute("SELECT data_json FROM events WHERE source_namespace='language.review' AND source_key=?", (sample.sample_id,)).fetchone()
        if old:
            rid = json.loads(old[0])['data']['record_id']
            existing = self.records.read(rid)
            if (existing['scope'] != scope or existing['payload']['sample'] != stored_sample.model_dump(mode='json')
                    or existing['payload'].get('memory_use_feedback') != (use.model_dump(mode='json') if use else None)
                    or existing['payload'].get('video_topic_sharing') != sharing
                    or existing['payload'].get('response_sha256') != response_sha256
                    or existing['payload'].get('request_digest') != request_digest):
                raise CoreError('LANGUAGE_REVIEW_COLLISION')
            if not self.records.current_support(rid):
                raise CoreError('LANGUAGE_REVIEW_SOURCE_WITHDRAWN')
            return rid
        parents = ();delivery=None;communication=None;audience=None
        if exchange_record_id:
            exchange = self.records.read(exchange_record_id)
            if exchange['payload'].get('person_kind') != 'CONVERSATION_EXCHANGE' or exchange['scope'] != scope or exchange['payload']['entity_id'] != entity_id or sample.review_target != exchange_record_id or not response_matches(sample, exchange['payload']['assistant_utterance'], response_sha256):
                raise CoreError('LANGUAGE_REVIEW_TURN_MISMATCH')
            if sample.observed_at_us < exchange['payload']['as_of_us']:
                raise CoreError('LANGUAGE_REVIEW_TIME_INVALID')
            if sharing and (exchange['privacy_class']!='PROJECT' or not reviewable_video_reply(exchange['payload'])
                            or not self.records.current_support(exchange_record_id)):
                raise CoreError('VIDEO_REVIEW_BINDING_REQUIRED')
            parents = (exchange_record_id,)
            delivery=delivery_for_exchange(self.records,exchange,observed_at_us=sample.observed_at_us)
            if sample.human_judgment!='UNREVIEWED':communication=communication_for_exchange(self.records,exchange)
            known, recipient = feedback_recipient(self.records, exchange['payload'],
                {'communication_attribution':communication,'delivery_attribution':delivery})
            if known:audience={'entity_id':entity_id,'recipient_context':recipient}
            if delivery:
                parents=(*parents,delivery['receipt_record_id'],delivery['verification_record_id'])
            if sample.memory_use is not None:
                mid=sample.memory_use.memory_id
                if not self.records.current_support(exchange_record_id) or mid not in exchange_memory_use_refs(self.records, exchange):
                    raise CoreError('MEMORY_USE_REVIEW_SOURCE_MISMATCH')
                target=self.records.memory.read(mid)
                if target['entity_id']!=entity_id or target['scope']!=scope:
                    raise CoreError('MEMORY_USE_REVIEW_SOURCE_MISMATCH')
            from .memory import PRIVACY_RANK
            privacy=max((privacy,exchange['privacy_class']),key=PRIVACY_RANK.get)
        memory = self.records.memory
        inherited=tuple(dict.fromkeys(m for rid in parents for m in self.records.support(rid)))
        if len(inherited)>64:raise CoreError('LANGUAGE_REVIEW_SOURCE_BOUND')
        report=source_report(stored_sample)
        eid = memory.capture(EvidenceInput(provenance=Provenance(domain='CONSENTED_INTERACTION',source_namespace='recorded.conversation.feedback', source_reference=sample.sample_id, source_kind='USER_STATEMENT'), text=report.model_dump_json(), privacy_class=privacy, retention_consent_ref=sample.sample_id, observed_time_us=sample.observed_at_us))
        mid = memory.add(MemoryCandidate(entity_id=entity_id, scope=scope, memory_type=MemoryType.EPISODIC, epistemic_kind='STATEMENT', source_evidence_id=eid, text=report.model_dump_json(),derived_from=inherited))
        data = {}
        with self.store.transaction('subject.language_review_recorded', data, source_namespace='language.review', source_key=sample.sample_id) as tx:
            payload={'person_kind':'LIVED_LANGUAGE_SAMPLE','sample': stored_sample.model_dump(mode='json'), 'not_subject_experience': sample.provenance == 'PROJECT_SYNTHETIC'}
            if delivery:payload['delivery_attribution']=delivery
            if communication:payload['communication_attribution']=communication
            if audience is not None:payload['review_audience']=audience
            if request_digest is not None:payload['request_digest']=request_digest
            if response_sha256 is not None:payload['response_sha256']=response_sha256
            if use:payload['memory_use_feedback']=use.model_dump(mode='json')
            if sharing:payload.update(video_topic_sharing=sharing,video_review_memory_id=mid)
            rid = self.records.create(tx, kind='EXPERIENCE_CANDIDATE', scope=scope, target_id=sample.mode, payload=payload, memories=(mid,), records=parents)
            if use:
                self.records.create(tx,kind='ASSERTION',scope=scope,target_id='memory-use.'+use.memory_id,
                    payload={'person_kind':'MEMORY_USE_FEEDBACK_REFERENCE','review_record_id':rid,
                             'execution_authority':False,'changes_fact_credibility':False},records=(rid,))
            if sharing:
                key = _video_key(self.store, scope, entity_id, exchange['payload']['topic'])
                if _advances_review(self.store, scope, key, (privacy,), sample.observed_at_us):
                    self.records.create(tx,kind='ASSERTION',scope=scope,target_id=key,
                        payload={'person_kind':'VIDEO_SHARING_FEEDBACK_REFERENCE','review_record_id':rid,
                                 'execution_authority':False},records=(rid,))
            if communication:
                key = communication_feedback_key(self.store, scope, entity_id, communication['topic'], communication['recipient_context'])
                # Delayed reviews remain history. Do not replace the current
                # pointer or reopen an old position when the newer one is withdrawn.
                if _advances_review(self.store, scope, key, (privacy,), sample.observed_at_us):
                    self.records.create(tx,kind='ASSERTION',scope=scope,target_id=key,
                        payload={'person_kind':'COMMUNICATION_FEEDBACK_REFERENCE','review_record_id':rid,'execution_authority':False},records=(rid,))
            data['record_id'] = rid
        return rid

    def experience(self, record_id, authority):
        if authority is not self._authority:
            raise CoreError('LANGUAGE_REVIEW_AUTHORITY_REQUIRED')
        row = self.records.read(record_id)
        if row['payload'].get('person_kind') != 'LIVED_LANGUAGE_SAMPLE' or not self.records.current_support(record_id):
            raise CoreError('LANGUAGE_FEEDBACK_UNAVAILABLE')
        mids = self.records.support(record_id)
        result = next((m for m in mids if self.records.memory.read(m)['source_provenance']['source_namespace'] == 'recorded.conversation.feedback' and self.records.memory.read(m)['source_provenance']['source_reference']==row['payload']['sample']['sample_id']), None)
        if not result:
            raise CoreError('LANGUAGE_FEEDBACK_UNAVAILABLE')
        from .learning import ExperienceService, ExperienceInput
        service = ExperienceService(self.store, authority)
        verification = service.verify_expression_result(result, record_id, authority)
        existing = self.store.db.execute("SELECT experience_id FROM experiences WHERE result_memory_id=? AND task_class='interaction.expression'", (result,)).fetchone()
        if existing:
            return existing[0]
        return service.record(ExperienceInput(context_memory_ids=(result,), scope=row['scope'], task_class='interaction.expression',
            decision='Review a declared language reaction as opinion, not objective naturalness or world truth', result_memory_id=result,
            verification_memory_id=verification, proposed_update='Consider a contextual expression hypothesis; a single review cannot overwrite personality'))


def expression_qualification(records, verification, *, scope, privacy):
    if not isinstance(verification, ExpressionFeedbackCheck):
        return None
    payload = records.read(verification.sample_record_id)['payload']
    audience = None
    if payload['sample'].get('body_storage') == 'DEPENDENT_RECORD':
        binding = (payload.get('review_audience') or payload.get('communication_attribution')
                   or payload.get('delivery_attribution'))
        if not binding or 'entity_id' not in binding or 'recipient_context' not in binding:
            return None
        audience = (binding['entity_id'], binding['recipient_context'])
    return learnable(records.store, scope, privacy, audience=audience)


def _active_expression_policy(store, scope, privacy, audience, qualification):
    records = RecordService(store)
    # A candidate may be proposed early and qualify later. Its lesson rowid
    # does not change at activation, so another evidence family must not fill
    # the bounded window before we select the currently qualified population.
    # CROSS JOIN keeps scope/privacy/current headers ahead of payload parsing.
    marks=','.join('?' for _ in privacy)
    predicate, audience_args = language_audience_predicate('a.payload', audience)
    query=("SELECT l.* FROM lessons l CROSS JOIN continuity_records r ON r.record_id=l.record_id "
        "CROSS JOIN experiences x ON x.experience_id=l.experience_id "
        "CROSS JOIN memories v ON v.memory_id=x.verification_memory_id "
        "CROSS JOIN artifacts va ON va.artifact_id=v.payload_artifact_id "
        "CROSS JOIN continuity_records f ON f.record_id=CASE WHEN json_valid(CAST(va.payload AS TEXT)) "
        "THEN json_extract(CAST(va.payload AS TEXT),'$.sample_record_id') END "
        "CROSS JOIN artifacts a ON a.artifact_id=f.payload_artifact_id "
        "WHERE l.task_class='interaction.expression' AND l.state='ACTIVE' AND r.scope=? "
        "AND r.lifecycle='ACTIVE' AND r.privacy_class IN ("+marks+") AND v.scope=r.scope "
        "AND v.lifecycle='ACTIVE' AND v.privacy_class IN ("+marks+") AND f.scope=r.scope "
        "AND f.lifecycle='ACTIVE' AND f.privacy_class IN ("+marks+") AND "+predicate+" "
        "AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN json_extract(CAST(a.payload AS TEXT),'$.sample.provenance') END=? "
        "ORDER BY l.rowid DESC LIMIT 16")
    for raw in store.db.execute(query,(scope,*privacy,*privacy,*privacy,*audience_args,qualification['evidence_level'])):
        h = store.one('continuity_records', raw['record_id'])
        if h['scope'] != scope or h['privacy_class'] not in privacy or h['lifecycle'] != 'ACTIVE' or not records.current_support(h['record_id']):
            continue
        experience=store.one('experiences',raw['experience_id'])
        if not experience:
            continue
        try:
            origin=sample_from_memory(store,records.memory.read(experience['result_memory_id'])).provenance
        except CoreError:
            continue
        if origin != qualification['evidence_level']:
            continue
        return {'state': 'ACTIVE_BOUNDED_HYPOTHESIS', 'rule': ExpressionRule().model_dump(mode='json'),
                'source_record_ids': (h['record_id'], *qualification['support_records']),
                'evidence_level': qualification['evidence_level'], 'lesson_id': raw['lesson_id']}
    return None


def expression_policy(store, *, scope, privacy, mode, audience=None):
    pending = False
    if mode == 'CASUAL' and privacy:
        populations = (audience, None) if audience is not None else (None,)
        examined = [(population, learnable(store, scope, privacy, audience=population)) for population in populations]
        human = any(q['evidence_level'] == 'USER_PROVIDED_REVIEW' for _, q in examined)
        evidence = 'USER_PROVIDED_REVIEW' if human else 'PROJECT_SYNTHETIC'
        for population, qualification in examined:
            if qualification['evidence_level'] != evidence:
                continue
            if qualification['counter_records']:
                break
            if not qualification['eligible']:
                continue
            active = _active_expression_policy(store, scope, privacy, population, qualification)
            if active:
                return active
            pending = True
    return {'state': 'CANDIDATE_NOT_ADOPTED' if pending else 'BASELINE_OR_REVIEW_REQUIRED',
            'rule': None, 'source_record_ids': ()}


def context(store, *, scope, privacy, mode, audience=None, source_allowed=None):
    policy = expression_policy(store, scope=scope, privacy=privacy, mode=mode, audience=audience)
    records = RecordService(store)
    population=policy.get('evidence_level') if policy.get('rule') else None
    def candidates():
        for recipient in ((audience, None) if audience is not None else (None,)):
            reviews = rows(store, 'LIVED_LANGUAGE_SAMPLE', scope, privacy, target=mode, limit=16,
                           sample_provenance=population, sample_audience=recipient)
            # Resolve revisions first. An unavailable revision must not
            # restore the wording it superseded or hide a different example.
            for row in _current_reviews(reviews):
                if source_allowed is None or all(source_allowed(mid) for mid in records.support(row['record_id'])):
                    yield row

    examples, samples = [], []
    for row in candidates():
        item=row['payload']['sample']
        example={k:item[k][:384] if k in {'context','candidate_response','exact_feedback'} else item[k] for k in ('context','candidate_response','human_judgment','exact_feedback','reason_tags','provenance','provenance_reference')}
        if row['payload'].get('response_sha256') is not None:
            try:
                original=records.read(item['review_target'])['payload']['assistant_utterance']
                sample=LanguageSample.model_validate_json(canonical(item))
                if not response_matches(sample,original,row['payload']['response_sha256']):continue
            except (CoreError,ValueError,KeyError):continue
            example['candidate_response']=original[:384]
            example['candidate_response_truncated']=len(original)>384
        examples.append(example)
        samples.append(row)
        if len(samples) == 2:
            break
    return {'policy': policy, 'examples': examples,
            'examples_are_not_autobiography': True, 'human_naturalness_qualified': False,
            'source_record_ids': tuple(dict.fromkeys((*policy['source_record_ids'], *(r['record_id'] for r in samples))))}


def feedback_recipient(records, exchange, review):
    """Resolve the retained turn's audience independently of send outcome."""
    if 'recipient_context' in exchange:
        return True, exchange['recipient_context']
    for field in ('communication_attribution', 'delivery_attribution'):
        binding = review.get(field)
        if binding and binding.get('entity_id') == exchange['entity_id'] and 'recipient_context' in binding:
            return True, binding['recipient_context']
    mid = exchange.get('user_memory_id')
    if mid:
        provenance = records.memory.read(mid)['source_provenance']
        if (provenance['source_namespace'] == 'recorded.conversation.input'
                and provenance['source_reference'].startswith('local.chat.')):
            return True, None
    return False, None


def memory_use_guidance(store, *, entity_id, scope, privacy, memory_ids, recipient_context=None):
    """Bounded explicit user reports, advisory to C; never fact assessment.

    Selection targets only sources already chosen for this request. No automatic
    interpretation of silence, sentiment, generated drafts or delivery success.
    """
    wanted=set(memory_ids);seen=set();items=[];refs=[]
    records=RecordService(store)
    if not wanted:return {'items':(), 'source_record_ids':()}
    # Original indexed generic records preserve a preference when unrelated
    # reviews grow; never rely on the last32 dialogue reviews to find it.
    if not privacy:return {'items':(), 'source_record_ids':()}
    targets=tuple('memory-use.'+mid for mid in sorted(wanted)[:128])
    # Match the retained turn's recipient before ranking. This is the same
    # precedence as feedback_recipient, including the original local input anchor.
    privacy_marks=','.join('?' for _ in privacy)
    target_marks=','.join('?' for _ in targets)
    heads=store.db.execute(f"""
        WITH candidates AS (
            SELECT ref.record_id, ref.rowid AS sequence, ref.target_id,
                   CASE WHEN json_valid(CAST(ra.payload AS TEXT)) THEN CAST(ra.payload AS TEXT) END AS review,
                   CASE WHEN json_valid(CAST(ea.payload AS TEXT)) THEN CAST(ea.payload AS TEXT) END AS turn
            FROM continuity_records ref
            CROSS JOIN record_dependencies link ON link.record_id=ref.record_id
                AND link.parent_kind='RECORD' AND link.relation_kind='SUPPORT'
            CROSS JOIN continuity_records r ON r.record_id=link.parent_id
                AND r.record_kind='EXPERIENCE_CANDIDATE' AND r.scope=ref.scope AND r.lifecycle='ACTIVE'
            CROSS JOIN artifacts ra ON ra.artifact_id=r.payload_artifact_id
            CROSS JOIN continuity_records x ON x.record_id=CASE WHEN json_valid(CAST(ra.payload AS TEXT))
                THEN json_extract(CAST(ra.payload AS TEXT),'$.sample.review_target') END
                AND x.record_kind='RELATIONSHIP_EVENT' AND x.scope=ref.scope AND x.lifecycle='ACTIVE'
            CROSS JOIN artifacts ea ON ea.artifact_id=x.payload_artifact_id
            WHERE ref.record_kind='ASSERTION' AND ref.scope=? AND ref.lifecycle='ACTIVE'
                AND ref.target_id IN ({target_marks}) AND ref.privacy_class IN ({privacy_marks})
                AND r.privacy_class IN ({privacy_marks}) AND x.privacy_class IN ({privacy_marks})
        ), ranked AS (
            SELECT record_id, sequence, json_extract(review,'$.sample.observed_at_us') AS observed,
                   row_number() OVER (PARTITION BY target_id
                       ORDER BY json_extract(review,'$.sample.observed_at_us') DESC, sequence DESC) AS review_rank
            FROM candidates
            WHERE json_extract(turn,'$.entity_id')=? AND CASE
                WHEN json_type(turn,'$.recipient_context') IS NOT NULL
                    THEN coalesce(json_extract(turn,'$.recipient_context'),'null')
                WHEN json_extract(review,'$.communication_attribution.entity_id')=json_extract(turn,'$.entity_id')
                    AND json_type(review,'$.communication_attribution.recipient_context') IS NOT NULL
                    THEN coalesce(json_extract(review,'$.communication_attribution.recipient_context'),'null')
                WHEN json_extract(review,'$.delivery_attribution.entity_id')=json_extract(turn,'$.entity_id')
                    AND json_type(review,'$.delivery_attribution.recipient_context') IS NOT NULL
                    THEN coalesce(json_extract(review,'$.delivery_attribution.recipient_context'),'null')
                WHEN EXISTS (SELECT 1 FROM memories m JOIN continuity_evidence e
                    ON e.evidence_id=m.source_evidence_id
                    WHERE m.memory_id=json_extract(turn,'$.user_memory_id') AND m.lifecycle='ACTIVE'
                        AND e.source_namespace='recorded.conversation.input' AND e.source_reference GLOB 'local.chat.*')
                    THEN 'null'
            END=?
        ) SELECT record_id FROM ranked ORDER BY review_rank, observed DESC, sequence DESC LIMIT 256
        """,(scope,*targets,*privacy,*privacy,*privacy,entity_id,canonical(recipient_context))).fetchall()
    for head in heads:
        try:
            if not records.current_support(head['record_id']):continue
            reference=records.read(head['record_id'])['payload']
            if reference.get('person_kind')!='MEMORY_USE_FEEDBACK_REFERENCE':continue
            row=records.read(reference['review_record_id'])
        except CoreError:
            continue
        sample=LanguageSample.model_validate_json(canonical(row['payload']['sample']))
        raw_use=row['payload'].get('memory_use_feedback')
        use=MemoryUseFeedback.model_validate_json(canonical(raw_use)) if raw_use is not None else None
        if (use is None or use.memory_id not in wanted or use.memory_id in seen
                or sample.provenance!='USER_PROVIDED_REVIEW' or sample.human_judgment=='UNREVIEWED'
                or sample.body_storage!='DEPENDENT_RECORD'):continue
        try:exchange=records.read(sample.review_target)
        except CoreError:continue
        if (exchange['payload'].get('entity_id')!=entity_id or exchange['scope']!=scope
                or not records.current_support(exchange['record_id'])
                or use.memory_id not in exchange_memory_use_refs(records, exchange)):continue
        known, recipient = feedback_recipient(records, exchange['payload'], row['payload'])
        if not known or recipient != recipient_context:continue
        target=records.memory.read(use.memory_id)
        if target['entity_id']!=entity_id or target['scope']!=scope or target['privacy_class'] not in privacy:continue
        seen.add(use.memory_id);refs.append(row['record_id'])
        items.append({'memory_id':use.memory_id,'requested_mode':use.mode,
            'basis':'EXPLICIT_USER_REVIEW_NOT_DELIVERY_PROOF','fact_assessment_unchanged':True,
            'advisory_to_subject':True,'execution_authority':False})
        if len(items)==4:break
    return {'items':tuple(items),'source_record_ids':tuple(refs)}
