"""One C attention component: sourced check opportunities, no background loop."""
from itertools import chain

from pydantic import Field
from ...contracts import DTO
from ...storage import digest
from ..records import RecordService
from .opportunities import cues_from,PrivateIntentRef,unfinished_topic_already_offered
from ..recurrence import RecurrenceSpec


class AttentionOpportunity(DTO):
    communication_method_record_id:str|None=None
    private_thought_ref:PrivateIntentRef|None=None
    key: str
    source_kind: str
    source_id: str
    source_revision: int | None = None
    scope: str
    entity_id: str
    due_at_us: int
    memory_ids: tuple[str,...]
    event_type: str
    wake_trigger: str
    priority: int = 1
    task_class: str | None = None
    reflection_experience_id: str | None = None
    growth_assessment_id: str | None = None
    calendar: RecurrenceSpec | None = None
    commitment_check_id: str | None = None


def collect_opportunities(loop,*,entity_id,now_us,quiet_since_us,quiet_window_us):
    from ..autonomy.private_intent import feedback_continuation
    store,records=loop.store,RecordService(loop.store)
    result=[];growth_results=[]
    combined_growth=set()
    privacy_slots=','.join('?' for _ in loop.privacy_classes) or 'NULL'
    has_schedules='runtime_schedules' in getattr(store,'keys',{})

    def schedule_pending(key):
        return not has_schedules or not store.db.execute(
            "SELECT 1 FROM runtime_schedules WHERE dedupe_key=?", (key,),
        ).fetchone()

    for scope in loop.scopes:
        from .growth_life import opportunities,availability
        recipient,recipient_refs=availability(store,entity_id,scope=scope,privacy_classes=loop.privacy_classes)
        growth_by_revision={}
        for change in opportunities(store,scope=scope,privacy_classes=loop.privacy_classes):
            mids=tuple(dict.fromkeys((*change.source_memory_ids,*recipient_refs)))
            if len(mids)>32:continue
            growth=AttentionOpportunity(key='growth-'+digest([change.lesson_id,change.state_token,recipient,recipient_refs]),source_kind='EXPERIENCE',source_id=change.experience_id,
                scope=scope,entity_id=entity_id,due_at_us=max(now_us,quiet_since_us+quiet_window_us),memory_ids=mids,event_type='SELF_EVENT',wake_trigger='SELF_TRIGGER',
                task_class='interaction.shared_discovery',growth_assessment_id=change.assessment_id)
            growth_results.append(growth)
            if growth.due_at_us<=now_us and schedule_pending(growth.key):
                for revision in change.basis_private_record_ids:
                    growth_by_revision.setdefault(revision,growth)
        ids=[r['memory_id'] for r in store.db.execute("SELECT memory_id FROM memories WHERE entity_id IN (?,?) AND scope=? AND predicate_key LIKE 'concern.%' AND lifecycle='ACTIVE' AND assessment IN ('CURRENT','UNASSESSED') ORDER BY created_at_us DESC LIMIT 64",
            (entity_id,store.identity['identity_id'],scope))]
        for mid,cue in cues_from(store,ids,scope=scope,privacy_classes=loop.privacy_classes):
            if cue.cue_kind=='CONSTRAINT':continue
            source=store.one('memories',mid)
            if store.schema_target>=13:
                evidence=store.one('continuity_evidence',source['source_evidence_id'])
                if evidence['source_namespace'] in {'synthetic.world-concern','recorded.project.world-concern','recorded.world-concern','provider.world-concern','recorded.subject.concern'}:continue # managed concern has its own deduplicated opportunity
                if evidence['source_namespace']=='recorded.conversation.concern':
                    reference=evidence['source_reference']
                    if len(reference)==64 and all(c in '0123456789abcdef' for c in reference):continue # managed concern digest
                    if unfinished_topic_already_offered(store,mid,scope=scope,entity_id=entity_id):continue
                if evidence['source_namespace']=='recorded.project.material' and evidence['source_reference'].startswith(('open-life:cue:','shared-experience:')):continue # same managed attention source, not a second generic delivery
            result.append(AttentionOpportunity(key='memory-'+mid,source_kind='MEMORY',source_id=mid,
                scope=scope,entity_id=entity_id,due_at_us=max(cue.not_before_us,source['ingested_time_us']+quiet_window_us,quiet_since_us+quiet_window_us),
                memory_ids=(mid,),event_type='SELF_EVENT',wake_trigger='SELF_TRIGGER',
                task_class='interaction.shared_discovery' if cue.cue_kind=='DISCOVERY' else None))
        if store.schema_target>=13:
            from ..autonomy.private_intent import candidates
            for rid,item in candidates(store,scope,loop.privacy_classes,owner_identity_id=store.identity['identity_id'],for_decision=True,for_continuation=True,continuation_entity_id=entity_id):
                due_at=max(item.updated_at_us+quiet_window_us,quiet_since_us+quiet_window_us)
                if now_us<due_at:continue
                if growth := growth_by_revision.get(rid):
                    # One due review with the verified outcome and current thought
                    # already represented. Keep unrelated private wakes eligible.
                    result.append(growth)
                    combined_growth.add(growth.key)
                    continue
                formed=store.one('subject_intentions',item.intent_id)
                result.append(AttentionOpportunity(key='private-thought.'+rid,source_kind='INTENTION',source_id=item.intent_id,
                    source_revision=formed['revision'],scope=scope,entity_id=entity_id,due_at_us=now_us,
                    memory_ids=records.support(rid),event_type='SELF_EVENT',wake_trigger='SELF_TRIGGER',
                    private_thought_ref=PrivateIntentRef(record_id=rid,intent_id=item.intent_id,revision=item.revision)))
        if store.schema_target>=13 and loop.privacy_classes:
            from .context_fit import method_consideration
            from ...life.dialogue_contracts import MAX_COMMUNICATION_STRATEGY_SECONDS
            # Every adopted method already has this maximum review window.
            # Bound old history by it; apply the 32-opportunity cap only after
            # exact retained-source eligibility, never to unqualified headers.
            floor=now_us-MAX_COMMUNICATION_STRATEGY_SECONDS*1_000_000;method_count=0
            marks=','.join('?' for _ in loop.privacy_classes)
            query="SELECT record_id FROM continuity_records WHERE scope=? AND record_kind='INTENTION' AND target_id GLOB 'communication-strategy.*' AND lifecycle='ACTIVE' AND created_at_us>? AND privacy_class IN ("+marks+") ORDER BY created_at_us DESC,record_id"
            for head in store.db.execute(query,(scope,floor,*loop.privacy_classes)):
                key = 'communication-method.' + head['record_id']
                if not schedule_pending(key):
                    continue
                method=method_consideration(store,head['record_id'],scope=scope,entity_id=entity_id,privacy_classes=loop.privacy_classes)
                if method is None or not method['memory_ids'] or len(method['memory_ids'])>32:continue
                result.append(AttentionOpportunity(key=key,source_kind='MEMORY',source_id=method['input_memory_id'],
                    scope=scope,entity_id=entity_id,due_at_us=max(method['strategy']['created_at_us']+quiet_window_us,quiet_since_us+quiet_window_us),
                    memory_ids=method['memory_ids'],event_type='SELF_EVENT',wake_trigger='SELF_TRIGGER',task_class='interaction.method.consider',
                    communication_method_record_id=head['record_id']))
                method_count+=1
                if method_count==32:break
        # Only a due time, recurrence or blocker can generate these checks.
        # A previously enrolled revision must also leave room for a new one.
        timing = "c.due_at_us IS NOT NULL"
        recurrence = ("json_type(CAST(a.payload AS TEXT),'$.recurrence')='object'"
                      if store.schema_target >= 9 else "0")
        voluntary = ("json_type(CAST(a.payload AS TEXT),'$.voluntary')='object'"
                     if store.schema_target >= 10 else "0")
        commitments = store.db.execute(
            f"SELECT c.*, ({recurrence}) AS has_recurrence, ({voluntary}) AS has_voluntary "
            "FROM commitments c JOIN continuity_records r ON r.record_id=c.record_id "
            "LEFT JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
            "WHERE c.scope=? AND r.scope=c.scope AND r.lifecycle='ACTIVE' AND c.state IN ('ADOPTED','ACTIVE') "
            f"AND r.privacy_class IN ({privacy_slots}) AND ({timing} OR {recurrence}) "
            "ORDER BY c.due_at_us,c.updated_at_us,c.rowid", (scope,*loop.privacy_classes),
        )
        start = len(result)
        for row in commitments:
            if len(result) - start >= 64:
                break
            revision_key = digest([row['commitment_id'],row['revision']])
            calendar_key = 'calendar-' + revision_key
            check_calendar = row['has_recurrence'] and schedule_pending(calendar_key)
            key = 'commitment-' + revision_key
            due_at = row['due_at_us']
            check_deadline = due_at is not None and schedule_pending(key)
            revisit_deferral = due_at is not None and now_us >= due_at and row['has_voluntary']
            if not (check_calendar or check_deadline or revisit_deferral):
                continue
            if not loop.visible(row['record_id'],scope):continue
            body=records.read(row['record_id'])['payload'] if store.schema_target>=9 else {}
            if check_calendar:
                from ...storage import canonical
                calendar=RecurrenceSpec.model_validate_json(canonical(body['recurrence']))
                result.append(AttentionOpportunity(key=calendar_key,source_kind='COMMITMENT',source_id=row['commitment_id'],source_revision=row['revision'],
                    scope=scope,entity_id=entity_id,due_at_us=calendar.next_after(row['updated_at_us']),memory_ids=records.support(row['record_id']),event_type='GOAL_EVENT',wake_trigger='GOAL_TRIGGER',priority=2,
                    task_class='commitment.calendar_check',calendar=calendar,commitment_check_id=row['commitment_id']))
            if (check_deadline or revisit_deferral) and len(result) - start < 64:
                terms=body.get('voluntary') if store.schema_target>=10 else None
                if revisit_deferral:
                    from ..relational.accommodation import deferred_review
                    from ..relational.projections import social_capacity_available
                    postponed=deferred_review(store,row,privacy_classes=loop.privacy_classes)
                    if postponed:
                        # A settled first schedule is never replayed. Reoffer
                        # once for this deferral when capacity returns, or at expiry.
                        if postponed[1] and now_us<terms['end_us'] and social_capacity_available(store,scope=scope,now_us=now_us):
                            key='commitment-capacity-'+digest([revision_key,postponed[0]])
                            due_at=now_us
                        else:
                            key='commitment-expiry-'+revision_key
                            due_at=terms['end_us']
                        check_deadline = schedule_pending(key)
                if not check_deadline:
                    continue
                result.append(AttentionOpportunity(key=key,
                    source_kind='COMMITMENT',source_id=row['commitment_id'],source_revision=row['revision'],scope=scope,entity_id=row['entity_id'] if terms else entity_id,
                    task_class='relational.accommodation.review' if terms else None,commitment_check_id=row['commitment_id'] if terms else None,
                    due_at_us=due_at,memory_ids=records.support(row['record_id']),event_type='GOAL_EVENT',wake_trigger='GOAL_TRIGGER',priority=3))
        projects = store.db.execute(
            "SELECT p.* FROM projects p JOIN continuity_records r ON r.record_id=p.record_id "
            "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
            "WHERE p.scope=? AND r.scope=p.scope AND r.lifecycle='ACTIVE' AND p.state='ACTIVE' "
            f"AND r.privacy_class IN ({privacy_slots}) AND json_array_length(CAST(a.payload AS TEXT),'$.blockers')>0 "
            "ORDER BY p.updated_at_us DESC,p.rowid", (scope,*loop.privacy_classes),
        )
        start = len(result)
        for row in projects:
            if len(result) - start >= 64:
                break
            key = 'project-' + digest([row['project_id'],row['revision']])
            if not schedule_pending(key):
                continue
            if not loop.visible(row['record_id'],scope):continue
            payload=records.read(row['record_id'])['payload']
            if not payload.get('blockers'):continue
            result.append(AttentionOpportunity(key=key,source_kind='PROJECT',source_id=row['project_id'],source_revision=row['revision'],
                scope=scope,entity_id=entity_id,due_at_us=max(row['updated_at_us']+quiet_window_us,quiet_since_us+quiet_window_us),
                memory_ids=records.support(row['record_id']),event_type='PROJECT_EVENT',wake_trigger='GOAL_TRIGGER',priority=2))
        unreflected=("SELECT e.* FROM experiences e JOIN continuity_records r ON r.record_id=e.record_id "
            "WHERE r.scope=? AND r.lifecycle='ACTIVE' "
            f"AND r.privacy_class IN ({privacy_slots}) "
            "AND NOT EXISTS (SELECT 1 FROM subject_reflections f WHERE f.experience_id=e.experience_id) ")
        params=(scope,*loop.privacy_classes)
        priority=[]
        nominated_id=None
        if store.schema_target>=13:
            # Give a current attributed opinion one slot in the original batch.
            # Leave the remaining slots chronological and the eventual choice to C.
            # Standalone expression reviews can still enter ordinary learning.
            # Only a review linked to this counterpart's turn competes here.
            attributed = (
                "AND e.task_class='interaction.expression' AND EXISTS ("
                "SELECT 1 FROM memories v CROSS JOIN artifacts va ON va.artifact_id=v.payload_artifact_id "
                "CROSS JOIN continuity_records f ON f.record_id=CASE WHEN json_valid(CAST(va.payload AS TEXT)) "
                "THEN json_extract(CAST(va.payload AS TEXT),'$.sample_record_id') END "
                "CROSS JOIN artifacts a ON a.artifact_id=f.payload_artifact_id "
                "WHERE v.memory_id=e.verification_memory_id AND v.scope=r.scope AND f.scope=r.scope "
                f"AND v.privacy_class IN ({privacy_slots}) AND f.privacy_class IN ({privacy_slots}) "
                "AND v.lifecycle='ACTIVE' AND f.lifecycle='ACTIVE' "
                "AND json_extract(CAST(a.payload AS TEXT),'$.communication_attribution.entity_id')=?"
                ") "
            )
            recent=store.db.execute(unreflected+attributed+"ORDER BY e.created_at_us DESC,e.rowid DESC LIMIT 16",
                (*params,*loop.privacy_classes,*loop.privacy_classes,entity_id))
            for row in recent:
                feedback=feedback_continuation(store,row['experience_id'],scope=scope,entity_id=entity_id,privacy_classes=loop.privacy_classes)
                if not feedback or len(feedback['memory_ids'])>32:continue
                if has_schedules and store.db.execute('SELECT 1 FROM runtime_schedules WHERE dedupe_key=?',(feedback['key'],)).fetchone():continue
                priority.append((row,feedback))
                nominated_id=row['experience_id']
                break
        ordinary=unreflected
        if has_schedules:
            # Existing one-shot reflection schedules already hold their slot.
            # Expression feedback can receive a different key after a readback.
            ordinary+=("AND (e.task_class='interaction.expression' OR NOT EXISTS ("
                "SELECT 1 FROM runtime_schedules s WHERE s.dedupe_key='reflection-' || e.experience_id)) ")
        pending = store.db.execute(ordinary+"AND e.experience_id IS NOT ? ORDER BY e.created_at_us",
                                   (*params,nominated_id))
        offered = 0
        for row,feedback in chain(priority, ((row,None) for row in pending)):
            if offered >= 32:
                break
            if not loop.visible(row['record_id'],scope):continue
            if store.db.execute('SELECT 1 FROM subject_reflections WHERE experience_id=?',(row['experience_id'],)).fetchone():continue
            if feedback is None and row['task_class']=='interaction.expression':
                feedback=feedback_continuation(store,row['experience_id'],scope=scope,entity_id=entity_id,privacy_classes=loop.privacy_classes)
            if feedback and len(feedback['memory_ids'])<=32:
                ref=feedback['reference']
                # Prefer the actual newer opinion to an initial consideration
                # of the same method; never allocate both for this scan.
                result=[item for item in result if item.communication_method_record_id not in feedback['record_ids']]
                # Enrich this scan's unqueued private candidate, rather than
                # allocating both a routine revisit and the actual new cause.
                if ref is not None:result=[item for item in result if item.key!='private-thought.'+ref.record_id]
                if not schedule_pending(feedback['key']):
                    continue
                result.append(AttentionOpportunity(key=feedback['key'],source_kind='EXPERIENCE',source_id=row['experience_id'],
                    scope=scope,entity_id=entity_id,due_at_us=max(row['created_at_us']+quiet_window_us,quiet_since_us+quiet_window_us),
                    memory_ids=feedback['memory_ids'],event_type='REFLECTION_EVENT',wake_trigger='REFLECTION_TRIGGER',
                    task_class='private.feedback.review',reflection_experience_id=row['experience_id'],private_thought_ref=ref,
                    priority=3 if row['experience_id']==nominated_id else 2))
                offered += 1
                continue
            key = 'reflection-' + row['experience_id']
            if not schedule_pending(key):
                continue
            result.append(AttentionOpportunity(key=key,source_kind='EXPERIENCE',source_id=row['experience_id'],
                scope=scope,entity_id=entity_id,due_at_us=max(row['created_at_us']+quiet_window_us,quiet_since_us+quiet_window_us),
                memory_ids=records.support(row['record_id']),event_type='REFLECTION_EVENT',wake_trigger='REFLECTION_TRIGGER',
                task_class=row['task_class'],reflection_experience_id=row['experience_id'],priority=2))
            offered += 1
    available=(*result,*(item for item in growth_results if item.key not in combined_growth))
    if has_schedules:
        available=[item for item in available if schedule_pending(item.key)]
    return tuple(available[:64])
