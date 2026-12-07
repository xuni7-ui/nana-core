"""Explicit application materialization of a committed Subject choice.

No timer grants adoption/action, and no new restraint daemon exists. The same
SubjectLoop decides every review; existing CommitmentService owns persistence.
"""
from ...contracts import CoreError
from ...storage import canonical,digest
from ..records import RecordService
from .contracts import VoluntaryTerms,RelationalDecision,RelationalRequest,DAY
from .deliberation import deliberate
from .projections import personality_tendencies, social_capacity_available


def review_target_key(commitment_id, revision):
    return 'relational-review.' + digest([commitment_id, revision])


def latest_review_head(store, commitment):
    """Find the latest decision occurrence, including a retired payload."""
    return store.db.execute(
        "SELECT * FROM continuity_records WHERE record_kind='SUBJECT_CYCLE' AND target_id=? AND scope=? "
        "ORDER BY created_at_us DESC,rowid DESC LIMIT 1",
        (review_target_key(commitment['commitment_id'], commitment['revision']), commitment['scope']),
    ).fetchone()


def deferred_review(store, commitment, *, privacy_classes):
    """Return the current postponement record and its capacity condition."""
    head = latest_review_head(store, commitment)
    if not head or head['lifecycle'] != 'ACTIVE' or head['privacy_class'] not in privacy_classes:
        return None
    records = RecordService(store)
    if not records.current_support(head['record_id']):
        return None
    cycle = records.read(head['record_id'])['payload']
    decision = cycle['relational_decision']
    if cycle['judgment']['stance'] != 'DEFER' or decision['review_choice'] is not None:
        return None
    return head['record_id'], decision['review_at_us'] is None


def implicit_review_available(store, commitment, *, privacy_classes):
    postponement = deferred_review(store, commitment, privacy_classes=privacy_classes)
    if postponement is None:
        return True
    raw_terms = RecordService(store).read(commitment['record_id'])['payload']['voluntary']
    terms = VoluntaryTerms.model_validate_json(canonical(raw_terms))
    # An expired restraint still needs the existing END decision.
    now = store.clock.utc_now_us()
    if now >= terms.end_us:
        return True
    if postponement[1]:
        # A capacity deferral leaves the next review conditional on capacity.
        return social_capacity_available(store, scope=commitment['scope'], now_us=now)
    return False


def review_context(store,event,*,privacy_classes):
    if event.task_class!='relational.accommodation.review' or not event.commitment_check_id:return None
    row=store.one('commitments',event.commitment_check_id);records=RecordService(store)
    if not row or row['state'] not in {'ADOPTED','ACTIVE'} or row['scope']!=event.scope or row['entity_id']!=event.entity_id:raise CoreError('VOLUNTARY_REVIEW_TARGET_INVALID')
    head=store.one('continuity_records',row['record_id'])
    if not head or head['privacy_class'] not in privacy_classes or not records.current_support(row['record_id']):
        raise CoreError('VOLUNTARY_REVIEW_CONTEXT_UNAVAILABLE')
    body=records.read(row['record_id'])['payload']
    if not body.get('voluntary'):raise CoreError('NOT_VOLUNTARY_COMMITMENT')
    terms=VoluntaryTerms.model_validate_json(canonical(body['voluntary']))
    if store.clock.utc_now_us()<terms.review_at_us:raise CoreError('VOLUNTARY_REVIEW_NOT_DUE')
    source=store.db.execute('SELECT * FROM subject_cycles WHERE cycle_id=?',(terms.source_cycle_id,)).fetchone()
    old=records.read(source['record_id'])['payload']['relational_decision']
    req=RelationalRequest.model_validate_json(canonical(old['request']))
    if req.requesting_entity!=event.entity_id:raise CoreError('VOLUNTARY_REVIEW_CONTEXT_UNAVAILABLE')
    return row,terms,req


def review(store,event,situation,*,privacy_classes,preferred_choice=None,deferred=False):
    prepared=review_context(store,event,privacy_classes=privacy_classes)
    if prepared is None:return None
    row,terms,req=prepared
    context=situation.model_copy(update={'commitment_ids':tuple(c for c in situation.commitment_ids if c!=row['commitment_id'])})
    current=deliberate(store,event.model_copy(update={'relational_request':req}),context,source_record_id=row['record_id'],privacy_classes=privacy_classes,preferred_choice=preferred_choice,deferred=deferred)
    now=store.clock.utc_now_us();traits={f.name:f.assessment for f in personality_tendencies(store,scope=event.scope,privacy_classes=privacy_classes).facets}
    capacity_deferred = preferred_choice is None and not situation.social_appetite.available
    if (deferred or capacity_deferred) and now<terms.end_us and current.response.decision!='DECLINE':
        # Asking/waiting is not a newly adopted change of terms. The original
        # commitment remains bounded/current until an actual later decision.
        return current.model_copy(update={'phase':'REVIEW','review_commitment_id':row['commitment_id'],
            'review_revision':row['revision'],'review_choice':None,'accepted_duration_us':None,
            'review_at_us':terms.review_at_us if deferred else None})
    if preferred_choice is not None:
        choice='END' if now>=terms.end_us or current.response.decision=='DECLINE' else 'MODIFY' if current.response.decision=='NEGOTIATE' else 'CONTINUE'
    else:choice='END' if now>=terms.end_us or current.response.decision=='DECLINE' else 'MODIFY' if current.response.decision=='NEGOTIATE' or (traits['self_direction_sensitivity']=='HIGH' and (situation.social_appetite.state=='SEEKING' or bool(situation.social_appetite.sources_for('SEEKING')))) else 'CONTINUE'
    duration=None if choice=='END' else min(terms.end_us-now,DAY) if choice=='MODIFY' else terms.end_us-now
    response=current.response.model_copy(update={'decision':'DECLINE' if choice=='END' else 'NEGOTIATE' if choice=='MODIFY' else 'ACCEPT',
        'temporal_boundary_us':now+duration if duration else None,'proposed_scope':'TARGETED' if choice=='MODIFY' else terms.accepted_scope})
    return current.model_copy(update={'response':response,'prior_behavior_disposition':'RETAINED' if choice=='END' else current.prior_behavior_disposition,'phase':'REVIEW','review_commitment_id':row['commitment_id'],'review_revision':row['revision'],'review_choice':choice,
        'accepted_duration_us':duration,'review_at_us':now+duration if duration else None})


class VoluntaryAccommodationService:
    def __init__(self,store,authority):
        from ..commitments import CommitmentService
        if store.schema_target<10:raise CoreError('RELATIONAL_SCHEMA_REQUIRED')
        self.store,self.authority,self.records=store,authority,RecordService(store)
        self.commitments=CommitmentService(store,authority)

    def materialize(self,cycle_id,authority):
        if authority is not self.authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        row=self.store.db.execute('SELECT * FROM subject_cycles WHERE cycle_id=?',(cycle_id,)).fetchone()
        if not row or not row['record_id'] or not self.records.current_support(row['record_id']):raise CoreError('RELATIONAL_DECISION_UNAVAILABLE')
        body=self.records.read(row['record_id'])['payload'];raw=body.get('relational_decision')
        if not raw:return None
        decision=RelationalDecision.model_validate_json(canonical(raw))
        if decision.phase=='REVIEW':
            if decision.review_choice is None:return None
            if body['judgment']['stance'] not in {'AGREE','ALTERNATIVE'} or body['evaluation']['normative']!='ENDORSED':return None
            return self.commitments.review_voluntary(cycle_id,authority=authority)
        if decision.response.decision!='ACCEPT' or body['judgment']['stance']!='AGREE' or body['evaluation']['normative']!='ENDORSED':return None
        for rid in (*decision.deference.relationship_refs,*decision.deference.personality_refs):
            head=self.store.one('continuity_records',rid)
            if not head or head['lifecycle']!='ACTIVE' or not self.records.current_support(rid):raise CoreError('RELATIONAL_SOURCE_REQUIRES_REVIEW')
        # Replaying a materialized choice returns its own commitment, never a new
        # promise or a renewal of an expired temporary restraint.
        old=self.store.db.execute("SELECT data_json FROM events WHERE source_namespace='commitment.request' AND source_key=?",('relational:'+cycle_id,)).fetchone()
        if old:
            import json
            cid=json.loads(old[0])['data']['commitment_id']
            state=self.commitments.get(cid)
            if state.state not in {'PROPOSED','ADOPTED'}:return cid
        start=row['created_at_us'];end=start+decision.accepted_duration_us
        terms=VoluntaryTerms(request_id=decision.request.request_id,source_cycle_id=cycle_id,behavior_domain=decision.request.behavior_domain,
            operation=decision.request.operation,accepted_scope=decision.request.scope,start_us=start,end_us=end,review_at_us=decision.review_at_us or end)
        if self.store.clock.utc_now_us()>=terms.review_at_us:raise CoreError('VOLUNTARY_CHOICE_REVIEW_REQUIRED')
        from ..commitments import CommitmentCandidate
        candidate=CommitmentCandidate(entity_id=decision.request.requesting_entity,scope=self.records.read(row['record_id'])['scope'],description='Subject-chosen bounded relational accommodation',
            support_memory_ids=self.records.support(row['record_id'])[:32],due_at_us=terms.review_at_us,voluntary=terms,decision_record_id=row['record_id'])
        cid=self.commitments.propose(candidate,source_key='relational:'+cycle_id)
        state=self.commitments.get(cid)
        if state.state=='PROPOSED':state=self.commitments.transition(cid,'ADOPTED',expected_revision=state.revision,authority=authority)
        if state.state=='ADOPTED':self.commitments.transition(cid,'ACTIVE',expected_revision=state.revision,authority=authority)
        return cid


class OfflineAccommodationPolicy:
    """App-owned finite adoption policy; no desired response or execution power."""
    def __init__(self,domains=('SOCIAL_NEW_CONTACTS',),max_duration_us=DAY):
        if not domains or not set(domains)<={'SOCIAL_NEW_CONTACTS','COMPANIONSHIP','PROJECT','CREATIVE','REST'} or not 0<max_duration_us<=30*DAY:raise CoreError('FINITE_ACCOMMODATION_POLICY_REQUIRED')
        self.domains,self.max_duration_us=frozenset(domains),max_duration_us
    def apply(self,runtime,cycle):
        d=cycle.relational_decision
        if not d or d.request.behavior_domain not in self.domains:return None
        if d.phase!='REVIEW' and (d.response.decision!='ACCEPT' or d.accepted_duration_us is None or d.accepted_duration_us>self.max_duration_us):return None
        cid=VoluntaryAccommodationService(runtime.store,runtime.authority).materialize(cycle.cycle_id,runtime.authority)
        intention=runtime.store.one('subject_intentions',cycle.intention_id) if cycle.intention_id else None
        if cid and intention and intention['state']=='PENDING':runtime.subject.transition_intention(cycle.intention_id,expected_revision=intention['revision'],state='COMPLETED')
        return cid
