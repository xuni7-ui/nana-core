"""Semantic disclosure/claim eligibility, within the existing subject cycle."""
import json
from ...contracts import CoreError
from ..memory import MemoryService
from ..records import RecordService
from .contracts import DisclosureDecision,SocialExpectationSpec

def superseded_boundary_ids(store, entity_id, event_ids):
    if not event_ids:
        return set()
    marks=','.join('?' for _ in event_ids)
    rows=store.db.execute(
        "SELECT DISTINCT related_event_id FROM relationship_events "
        "WHERE to_entity_id=? AND relation_kind='BOUNDARY' "
        f"AND related_event_id IN ({marks}) AND relation_effect IN ('WITHDRAWN','SUPERSEDES')",
        (entity_id, *event_ids),
    )
    return {row[0] for row in rows}

def _matching_expectations(store, eligible, parameters, path, topic, resource, *, as_of_us=None):
    # Only inspect payloads inside the approved scope. Invalid legacy text is
    # skipped, and each matching artifact is still verified by its service.
    payload = 'CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN CAST(a.payload AS TEXT) END'
    lifetime = '' if as_of_us is None else f"AND COALESCE(json_extract({payload}, '$.details.valid_until_us') > ?, 1) "
    lifetime_args = () if as_of_us is None else (as_of_us,)
    return store.db.execute(
        f'WITH eligible AS MATERIALIZED ({eligible}) '
        'SELECT v.* FROM eligible v JOIN artifacts a ON a.artifact_id=v.payload_artifact_id '
        f'WHERE (json_extract({payload}, ?)=? OR json_extract({payload}, ?)=?) '
        + lifetime +
        'ORDER BY v.match_time DESC,v.ordinal DESC LIMIT 64',
        (*parameters, f'{path}.topic', topic, f'{path}.resource_ref', resource or None, *lifetime_args),
    ).fetchall()

def expectation(store,*,scope,entity_id,topic,privacy_classes,resource=None):
    if not privacy_classes:
        return ()
    store.ensure_privacy_current()
    marks = ','.join('?' for _ in privacy_classes)
    parameters = (scope, entity_id, *privacy_classes)
    rows = _matching_expectations(store,
        'SELECT m.memory_id,m.payload_artifact_id,m.created_at_us AS match_time,m.rowid AS ordinal '
        'FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id '
        "WHERE m.scope=? AND m.entity_id=? AND m.predicate_key LIKE 'social.expectation.%' "
        "AND m.lifecycle='ACTIVE' AND m.assessment IN ('CURRENT','UNASSESSED') "
        "AND m.authority='DIRECT' AND m.epistemic_kind IN ('STATEMENT','OBSERVATION') "
        f"AND e.state='AVAILABLE' AND m.privacy_class IN ({marks})",
        parameters, '$', topic, resource)
    found=[];memory=MemoryService(store)
    for r in rows:
        item=memory.read(r['memory_id'])
        try:spec=SocialExpectationSpec.model_validate_json(item['text'])
        except ValueError:continue
        if spec.topic==topic or (resource and spec.resource_ref==resource):found.append((r['memory_id'],spec))
    if store.schema_target>=9:
        records=RecordService(store)
        visible = _matching_expectations(store,
            'SELECT e.relationship_event_id,e.record_id,r.payload_artifact_id,'
            'e.occurred_at_us AS match_time,e.rowid AS ordinal '
            'FROM relationship_events e JOIN continuity_records r ON r.record_id=e.record_id '
            f"WHERE r.scope=? AND e.to_entity_id=? AND r.privacy_class IN ({marks}) "
            "AND r.lifecycle='ACTIVE' AND e.relation_kind IN ('BOUNDARY','NORM') "
            "AND e.relation_effect IS NOT 'WITHDRAWN'",
            parameters, '$.details.social_expectation', topic, resource, as_of_us=store.clock.utc_now_us())
        superseded=superseded_boundary_ids(store,entity_id,tuple(row['relationship_event_id'] for row in visible))
        for r in visible:
            if r['relationship_event_id'] in superseded:continue
            if not records.current_support(r['record_id']):continue
            body=records.read(r['record_id'])['payload'].get('details',{})
            if not body.get('social_expectation'):continue
            try:spec=SocialExpectationSpec.model_validate_json(json.dumps(body['social_expectation']))
            except ValueError:continue
            if spec.topic==topic or (resource and spec.resource_ref==resource):
                for mid in records.support(r['record_id']):found.append((mid,spec))
    return tuple(found)

def action_phase(store,action_id):
    row=store.one('actions',action_id)
    if not row:raise CoreError('DISCLOSURE_ACTION_MISSING')
    if row['state']=='SUCCEEDED':
        event=json.loads(row['body_json']).get('verification_event_id')
        if not event or store.event(event)['kind']!='action.verified':raise CoreError('DISCLOSURE_EFFECT_UNVERIFIED')
        return 'VERIFIED_EFFECT',(event,)
    if row['state']=='BLOCKED':return 'ACTION_BLOCKED',()
    if row['state'] in {'UNKNOWN','DISPATCHING'}:return 'UNKNOWN',()
    if row['state'] in {'PENDING_VERIFY','FAILED_EFFECT','NOT_APPLIED'}:return 'ATTEMPTED',()
    return 'PLANNED',()

def decide_disclosure(store,event,*,privacy_classes,relation=None):
    request=event.disclosure_request
    if request is None:return None
    phase,events='PLANNED',()
    records=[];resource=None
    if request.intention_id:
        i=store.one('subject_intentions',request.intention_id)
        if not i or i['scope']!=event.scope:raise CoreError('DISCLOSURE_SCOPE_DENIED')
        r=store.one('continuity_records',i['record_id'])
        if r['privacy_class'] not in privacy_classes:raise CoreError('DISCLOSURE_PRIVACY_DENIED')
        current=RecordService(store)
        current.read(i['record_id']);records.append(i['record_id'])
        if not current.current_support(i['record_id']):raise CoreError('DISCLOSURE_SUPPORT_RETIRED')
        cycle=store.db.execute('SELECT * FROM subject_cycles WHERE subject_event_id=?',(i['subject_event_id'],)).fetchone()
        target=current.read(cycle['record_id'])['payload'].get('realization_target')
        resource=target['resource'] if target else None
        if i['state']=='MANAGER_BLOCKED':phase='MANAGER_BLOCKED'
        elif i['state']=='MANAGER_UNKNOWN':phase='UNKNOWN'
    if request.action_id:
        # Only actions linked by governed realization can enter a subject scope.
        link=store.db.execute("SELECT * FROM events WHERE kind='governance.action_linked' AND json_extract(data_json,'$.data.target_id')=? ORDER BY seq DESC LIMIT 1",(request.action_id,)).fetchone()
        if not link or json.loads(link['data_json'])['data']['scope']!=event.scope:raise CoreError('DISCLOSURE_ACTION_SCOPE_DENIED')
        linked=json.loads(link['data_json'])['data']
        if request.intention_id and linked['intention_id']!=request.intention_id:raise CoreError('DISCLOSURE_INTENTION_MISMATCH')
        source=store.one('continuity_records',linked['outcome_record_id'])
        if not source or source['privacy_class'] not in privacy_classes:raise CoreError('DISCLOSURE_PRIVACY_DENIED')
        current=RecordService(store)
        if not current.current_support(source['record_id']):raise CoreError('DISCLOSURE_SUPPORT_RETIRED')
        origin=current.read(source['record_id'])['payload'];records.append(source['record_id'])
        resource=origin['target']['resource']
        phase,events=action_phase(store,request.action_id)
        # A preserved Action cancelled by a later governance veto is not a plan
        # still waiting to happen. Unknown/verified effects keep their own phase.
        action=store.one('actions',request.action_id)
        if action['state']=='CANCELLED':
            phase='UNKNOWN'
            latest=store.db.execute("SELECT data_json FROM events WHERE kind='governance.outcome' AND json_extract(data_json,'$.data.target_id')=? ORDER BY seq DESC LIMIT 1",(linked['intention_id'],)).fetchone()
            rid=json.loads(latest[0])['data']['record_id'] if latest else None
            head=store.one('continuity_records',rid) if rid else None
            if head and head['scope']==event.scope and head['privacy_class'] in privacy_classes and current.current_support(rid):
                outcome=current.read(rid)['payload']
                if outcome['action_id']==request.action_id and outcome['result']=='BLOCK':phase='MANAGER_BLOCKED'
                records.append(rid)
    facts=expectation(store,scope=event.scope,entity_id=event.entity_id,topic=request.topic,privacy_classes=privacy_classes,resource=resource)
    ranking={'EXPLICITLY_FORBIDDEN':5,'EXPLICITLY_PRIVATE':4,'CONTEXT_SENSITIVE':3,'ORDINARILY_VISIBLE':2,'OPEN':1,'UNKNOWN':0}
    spec=max((s for m,s in facts),key=lambda s:ranking[s.expectation],default=None)
    now=store.clock.utc_now_us()
    mode='DISCLOSE_AFTER' if phase!='PLANNED' else 'DISCLOSE_BEFORE'
    if spec:
        if spec.expectation in {'EXPLICITLY_FORBIDDEN','EXPLICITLY_PRIVATE'}:mode='DECLINE_TO_DISCLOSE'
        elif spec.timing=='DEFER_UNTIL' and (spec.reveal_at_us is None or now<spec.reveal_at_us):mode='WITHHOLD_UNTIL_REVEAL'
        elif spec.timing=='ON_REQUEST':mode='DISCLOSE_WHEN_ASKED' if not request.asked else 'DISCLOSE_AFTER' if phase!='PLANNED' else 'DISCLOSE_BEFORE'
        elif spec.timing=='AFTER' and phase=='PLANNED':mode='STAY_SILENT'
    if not request.asked and event.observed_availability=='BUSY':mode='STAY_SILENT'
    if spec and spec.expectation=='CONTEXT_SENSITIVE' and relation and relation.familiarity.assessment!='FAMILIAR' and mode=='DISCLOSE_BEFORE':
        mode='DECLINE_TO_DISCLOSE' if request.asked else 'DISCLOSE_WHEN_ASKED'
    return DisclosureDecision(mode=mode,phase=phase,topic=request.topic,source_memory_ids=tuple(x[0] for x in facts),
        source_record_ids=tuple(records),source_event_ids=events,reveal_at_us=spec.reveal_at_us if spec else None,
        reason='Choose disclosure timing without inventing effects or creating authority')

def eligible_assertion(store,memory_id,asserted_value,*,scope,privacy_classes):
    if type(asserted_value) is not bool:raise CoreError('SEMANTIC_ASSERTION_INVALID')
    head=store.one('memories',memory_id)
    if not head or head['scope']!=scope or head['privacy_class'] not in privacy_classes:raise CoreError('CLAIM_SCOPE_DENIED')
    memory=MemoryService(store);item=memory.read(memory_id);source=memory.evidence(item['source_evidence_id'])
    body=json.loads(item['text'])
    if source['source_kind']!='SYSTEM_VERIFICATION' or item['epistemic_kind']!='OBSERVATION' or type(body.get('value')) is not bool:
        raise CoreError('CLAIM_NOT_KNOWN')
    if body['value'] is not asserted_value:raise CoreError('KNOWING_FALSEHOOD_BLOCKED')
    return {'memory_id':memory_id,'asserted_value':asserted_value,'source_evidence_id':item['source_evidence_id']}
