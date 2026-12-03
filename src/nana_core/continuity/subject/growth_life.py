"""Rebuildable opportunities from independently checked capability reuse.

No new fact, preference or adopted goal is written here. A current method lesson
and a distinct later verified use may become C attention, not mandatory sharing.
"""
import json
from typing import Literal
from pydantic import Field,model_serializer
from ...contracts import DTO,CoreError
from ...storage import digest
from ..memory import PRIVATE_PROJECT_ACTION
from ..records import RecordService

class GrowthChangeView(DTO):
    basis_private_record_ids:tuple[str,...]=Field(default=(),max_length=1)
    derived: Literal[True] = True
    assessment_id: str
    lesson_id: str
    experience_id: str
    topic: str
    scope: str
    method: str
    source_record_ids: tuple[str,...]
    source_memory_ids: tuple[str,...]
    as_of_us: int
    state_token: str

    @model_serializer(mode='wrap')
    def compatible_origin(self,handler):
        value=handler(self)
        if not self.basis_private_record_ids:value.pop('basis_private_record_ids',None)
        return value

def project(store,assessment_id,*,scope,privacy_classes,_training_contexts=None,_training_cache=None):
    if store.schema_target<13:return None
    row=store.one('strategy_assessments',assessment_id)
    if not row or row['verdict']!='SUCCESS':return None
    lesson=store.one('lessons',row['lesson_id']);records=RecordService(store)
    if not lesson or lesson['state']!='ACTIVE':return None
    for rid in (row['record_id'],lesson['record_id']):
        head=store.one('continuity_records',rid)
        if not head or head['scope']!=scope or head['privacy_class'] not in privacy_classes or head['lifecycle']!='ACTIVE' or not records.current_support(rid):return None
    review=records.read(row['record_id'])['payload'];rule=records.read(lesson['record_id'])['payload']['rule']
    if rule.get('kind')!='METHOD_SELECTION':return None
    from ..open_agency.learning import PROJECT_SOURCE_DOMAINS, evaluation_input_key, qualification_spec

    trial=records.read(rule['trial_record_id'])['payload'];case=review['episode']['case']
    trial_id = rule['trial_record_id']
    inputs = _training_cache.get(trial_id) if _training_cache is not None else None
    if inputs is None:
        keys = {x['input_digest'] for stage in trial['results'].values() for x in stage['cases']}
        project_inputs = set()
        if lesson['task_class'] in PROJECT_SOURCE_DOMAINS:
            spec = qualification_spec(records, trial_id)
            if not spec or spec.domain != lesson['task_class']:
                return None
            for example in (*spec.practice, *spec.evaluation, *spec.transfer):
                kind, value = evaluation_input_key(spec.domain, example.data)
                if kind == 'source':
                    project_inputs.add(value)
        inputs = keys, project_inputs
        if _training_cache is not None:
            _training_cache[trial_id] = inputs
    training, project_inputs = inputs
    input_digest = digest(case['data'])
    project_key = evaluation_input_key(lesson['task_class'], case['data']) if project_inputs else None
    if input_digest in training or (project_key and project_key[0] == 'source' and project_key[1] in project_inputs):
        if _training_contexts is not None:_training_contexts[row['lesson_id'],row['context_digest']]=inputs
        return None
    if not review['result']['all_passed']:return None
    # The published reuse observation must be independently verified, not a user
    # or model asserting that something worked. The original assessment recomputes.
    source_ids=records.support(row['record_id'])
    episode = review['episode']
    verified=[]
    for mid in source_ids:
        m=records.memory.read(mid)
        if m['source_provenance']['source_kind']!='SYSTEM_VERIFICATION' or m['authority']!='DIRECT' or m['epistemic_kind']!='OBSERVATION':continue
        try:body=json.loads(m['text'])
        except ValueError:continue
        if not isinstance(body, dict):
            continue
        if body.get('strategy_episode') == episode:
            verified.append(mid)
        elif (mid == episode.get('actual_result_memory_id') and m['privacy_class'] == 'PERSONAL'
                and m['source_provenance']['source_namespace'] == PRIVATE_PROJECT_ACTION
                and m['source_provenance']['source_reference'] == episode.get('action_id')
                and digest(body.get('data')) == episode.get('actual_result_digest')):
            verified.append(mid)
    if not verified:return None
    refs=(row['record_id'],lesson['record_id'])
    basis=()
    work=store.one('jobs',trial.get('work_id')) if trial.get('work_id') else None
    if work and work['work_kind']=='LEARNING':
        head=store.one('continuity_records',work['record_id'])
        if (head and head['scope']==scope and head['privacy_class'] in privacy_classes
                and head['lifecycle']=='ACTIVE' and records.current_support(head['record_id'])):
            body=records.read(head['record_id'])['payload'];origin=body.get('origin_private_thought_ref')
            binding=body.get('context_binding')
            if (body.get('lesson_id')==lesson['lesson_id'] and type(origin) is dict and type(binding) is dict
                    and type(binding.get('entity_id')) is str and type(binding.get('topic')) is str):
                from .opportunities import PrivateIntentRef
                from ..autonomy.private_intent import internal_projection,growth_origin_target
                from .context_fit import depth_boundary
                try:reference=PrivateIntentRef.model_validate_json(json.dumps(origin))
                except ValueError:reference=None
                current=growth_origin_target(store,reference,scope=scope,privacy_classes=privacy_classes,topic=binding['topic']) if reference else None
                selected=internal_projection(store,(current[0],),scope=scope,privacy_classes=privacy_classes,include_associations=False) if current else ()
                if (selected and not depth_boundary(store,binding['entity_id'],scope,binding['topic'],privacy_classes,purpose='COGNITION')[0]):
                    basis=(current[0],)
    # Opportunity identity follows the checked outcome, never its current
    # private projection; revising the thought must not repeat this same wake.
    state_token=digest([refs,lesson['revision']])
    refs=(*refs,*basis)
    mids=tuple(dict.fromkeys(m for r in refs for m in records.support(r)))
    if len(mids)>32:return None
    return GrowthChangeView(basis_private_record_ids=basis,assessment_id=assessment_id,lesson_id=lesson['lesson_id'],experience_id=lesson['experience_id'],topic='growth.'+digest(lesson['task_class'])[:24],scope=scope,method=rule['method'],source_record_ids=refs,source_memory_ids=mids,as_of_us=store.clock.utc_now_us(),state_token=state_token)

def opportunities(store,*,scope,privacy_classes):
    if store.schema_target<13 or not privacy_classes:return ()
    allowed=tuple(dict.fromkeys(privacy_classes));marks=','.join('?' for _ in allowed)
    # Budget independent contexts rather than repeated headers of one context.
    # Keep the original per-context history bound and qualification: choosing a
    # group head is not evidence that this particular occurrence is usable.
    base=("SELECT a.assessment_id,a.lesson_id,a.context_digest,a.created_at_us,a.rowid AS ordering_row "
        "FROM strategy_assessments a JOIN lessons l ON l.lesson_id=a.lesson_id "
        "JOIN continuity_records ar ON ar.record_id=a.record_id JOIN continuity_records lr ON lr.record_id=l.record_id "
        f"WHERE a.verdict='SUCCESS' AND l.state='ACTIVE' AND ar.scope=? AND lr.scope=? "
        f"AND ar.privacy_class IN ({marks}) AND lr.privacy_class IN ({marks}) "
        "AND ar.lifecycle='ACTIVE' AND lr.lifecycle='ACTIVE' ")
    args=(scope,scope,*allowed,*allowed)
    newer=("SELECT 1 FROM strategy_assessments n JOIN continuity_records nr ON nr.record_id=n.record_id "
        "WHERE n.lesson_id=a.lesson_id AND n.context_digest=a.context_digest AND n.verdict='SUCCESS' "
        f"AND nr.scope=? AND nr.privacy_class IN ({marks}) AND nr.lifecycle='ACTIVE' AND ")
    # Separate ranges use the same context index, including equal-clock rows.
    heads=store.db.execute(base+
        "AND NOT EXISTS ("+newer+"n.created_at_us>a.created_at_us) "+
        "AND NOT EXISTS ("+newer+"n.created_at_us=a.created_at_us AND n.rowid>a.rowid) "+
        "ORDER BY a.created_at_us DESC,a.rowid DESC LIMIT 32",
        (*args,scope,*allowed,scope,*allowed)).fetchall()
    # Keep the complete original window, then offer a bounded distinct-lesson
    # lane only when its contexts filled that window unevenly. More checks of
    # one method must not erase another method's opportunity to original C.
    represented=tuple(dict.fromkeys(row['lesson_id'] for row in heads))
    if len(heads)==32 and len(represented)<32:
        excluded=','.join('?' for _ in represented)
        other_lessons=store.db.execute(
            "SELECT l.lesson_id FROM lessons l JOIN continuity_records lr ON lr.record_id=l.record_id "
            f"WHERE l.state='ACTIVE' AND lr.scope=? AND lr.privacy_class IN ({marks}) "
            f"AND lr.lifecycle='ACTIVE' AND l.lesson_id NOT IN ({excluded}) "
            "AND EXISTS (SELECT 1 FROM strategy_assessments a JOIN continuity_records ar ON ar.record_id=a.record_id "
            "WHERE a.lesson_id=l.lesson_id AND a.verdict='SUCCESS' AND ar.scope=lr.scope "
            f"AND ar.privacy_class IN ({marks}) AND ar.lifecycle='ACTIVE') "
            "ORDER BY lr.created_at_us DESC,l.rowid DESC LIMIT 32",(scope,*allowed,*represented,*allowed)).fetchall()
        for lesson_head in other_lessons:
            extra=store.db.execute(base+"AND a.lesson_id=? ORDER BY a.created_at_us DESC,a.rowid DESC LIMIT 1",
                (*args,lesson_head['lesson_id'])).fetchone()
            if extra:heads.append(extra)
    qualified=[];best_keys={}
    training_contexts={}  # Per-read only; context_digest already binds case context/data.
    training_cache={}
    for head in heads:
        best=best_keys.get(head['lesson_id'])
        # The head bounds every occurrence in its context. Once it cannot beat
        # an actually qualified result, original newest-per-lesson output is
        # unchanged; do not repeatedly read older proofs just to discard them.
        if best is not None and (head['created_at_us'],head['ordering_row'])<=best:continue
        rows=store.db.execute(base+"AND a.lesson_id=? AND a.context_digest=? "
            "ORDER BY a.created_at_us DESC,a.rowid DESC LIMIT 32",
            (*args,head['lesson_id'],head['context_digest'])).fetchall()
        for row in rows:
            view=project(store,row['assessment_id'],scope=scope,privacy_classes=privacy_classes,
                         _training_contexts=training_contexts,_training_cache=training_cache)
            if view:
                key=(row['created_at_us'],row['ordering_row'])
                best_keys[head['lesson_id']]=max(best_keys.get(head['lesson_id'],key),key)
                qualified.append((*key,view));break
            if (head['lesson_id'],head['context_digest']) in training_contexts:break
    if len(heads)>=32:
        # Only revisit lessons whose candidates included the original trial
        # inputs but yielded no current growth. Apply the existing bound to
        # potentially novel inputs despite arbitrary labels on known practice.
        missed={lesson_id:inputs for (lesson_id,_),inputs in training_contexts.items() if lesson_id not in best_keys}
        for lesson_id,(inputs,project_inputs) in missed.items():
            slots=','.join('?' for _ in inputs)
            source_slots=','.join('?' for _ in project_inputs)
            source_filter=(" AND COALESCE(json_extract(CAST(ep.payload AS TEXT),'$.episode.case.data.source') "
                           f"NOT IN ({source_slots}),1)" if project_inputs else '')
            rows=store.db.execute(base+"AND a.lesson_id=? AND EXISTS ("
                "SELECT 1 FROM artifacts ep WHERE ep.artifact_id=ar.payload_artifact_id "
                "AND CASE WHEN json_valid(CAST(ep.payload AS TEXT)) "
                "THEN json_extract(CAST(ep.payload AS TEXT),'$.result.cases[0].input_digest') "
                f"NOT IN ({slots}){source_filter} END) ORDER BY a.created_at_us DESC,a.rowid DESC LIMIT 32",
                (*args,lesson_id,*sorted(inputs),*sorted(project_inputs)))
            for row in rows:
                view=project(store,row['assessment_id'],scope=scope,privacy_classes=privacy_classes,_training_cache=training_cache)
                if view:
                    qualified.append((row['created_at_us'],row['ordering_row'],view));break
    # Preserve the newest qualified occurrence per lesson, not the order of an
    # unqualified group head. No record, evaluation or source is merged/deleted.
    result=[];lessons=set()
    for _,__,view in sorted(qualified,key=lambda item:item[:2],reverse=True):
        if view.lesson_id not in lessons:result.append(view);lessons.add(view.lesson_id)
    return tuple(result)

def context_projection(store,subject_event_id,*,scope,entity_id,privacy_classes,selected_record_ids):
    """Only the actual C-selected, independently qualified growth occurrence.

    No history scan and no inferred mood, interest, adopted goal or permission.
    Ordinary expression contexts have no subject frame and never call this.
    """
    if store.schema_target<13:return None
    source=store.one('subject_events',subject_event_id)
    if not source or source['scope']!=scope or source['entity_id']!=entity_id or not source['record_id']:return None
    head=store.one('continuity_records',source['record_id']);records=RecordService(store)
    if not head or head['privacy_class'] not in privacy_classes or not records.current_support(head['record_id']):return None
    event=records.read(head['record_id'])['payload']['input']
    if event['origin']!='SELF_WAKE' or not event.get('growth_assessment_id'):return None
    value=project(store,event['growth_assessment_id'],scope=scope,privacy_classes=privacy_classes)
    if value and set(value.source_record_ids)<=set(selected_record_ids):return value
    return None

def availability(store,entity_id,*,scope,privacy_classes):
    """Use existing recipient observations. Silence is not low social appetite."""
    from ..open_agency.delivery import RecipientState
    records=RecordService(store);now=store.clock.utc_now_us();states=[]
    rows=store.db.execute("SELECT * FROM memories WHERE scope=? AND entity_id=? AND predicate_key LIKE 'recipient.%' AND lifecycle='ACTIVE' AND assessment IN ('CURRENT','UNASSESSED') ORDER BY created_at_us DESC,rowid DESC LIMIT 17",(scope,entity_id)).fetchall()
    if len(rows)>16:return 'UNKNOWN',()
    seen=set();support=[]
    for row in rows:
        if row['privacy_class'] not in privacy_classes:return 'UNKNOWN',()
        try:m=records.memory.read(row['memory_id']);state=RecipientState.model_validate_json(m['text'])
        except (CoreError,ValueError):continue
        if state.entity_id!=entity_id or m['authority']!='DIRECT' or state.resource in seen:continue
        seen.add(state.resource)
        if state.observed_at_us>now or state.expires_at_us<=now:continue
        states.append(state.availability);support.append(row['memory_id'])
    value=next(iter(set(states))) if len(set(states))==1 else 'UNKNOWN'
    return value,tuple(support)
