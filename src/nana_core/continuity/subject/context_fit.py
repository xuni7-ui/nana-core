"""Sourced interaction assessment inside C. No classifier model or expression loop.

Signals are host interpretations, not facts about intent. Boundaries are exact
person/scope/topic observations; inferred disagreement cannot install a refusal.
"""
from typing import Literal
from pydantic import Field
from ...contracts import CoreError, DTO
from ...storage import digest,canonical
from ..extensions import is_qq_group
from ..records import RecordService

# An existing delivery-boundary ledger topic, not a new availability authority.
# C can retain interests and continue work while spontaneous delivery waits.
REST_DELIVERY_TOPIC = 'presence.rest'

class InteractionSignal(DTO):
    kind: Literal['VENT','CHAT','HELP','SHARE','CORRECTION','DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY','FOCUS','UNCLEAR','IMPORTANT','PROJECT_STATUS']
    topic_key: str = Field(pattern=r'^[a-z][a-z0-9._-]{0,63}$')
    basis: Literal['EXPLICIT','INTERPRETED','MODEL_PROPOSAL'] = 'EXPLICIT'
    proposal_record_id: str | None = None
    recalled_note_ids: tuple[str, ...] = Field(default=(), max_length=4, exclude=True)
    recalled_note_feedback_ref: str | None = Field(default=None, exclude=True)
    recalled_note_lesson_refs: tuple[str, ...] = Field(default=(), max_length=1, exclude=True)
    provenance: Literal['HOST_INTERPRETATION_NOT_TRUTH'] = 'HOST_INTERPRETATION_NOT_TRUTH'

class ContextFitAssessment(DTO):
    derived: Literal[True] = True
    entity_id: str
    topic_key: str
    mode: Literal['VENT','CHAT','HELP','SHARE','CORRECTION','DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY','FOCUS','UNCLEAR','IMPORTANT','RESPECT_BOUNDARY','INDEPENDENT','PROJECT_STATUS']
    allow_delivery: bool = True
    allow_deepening: bool
    allow_new_work: bool
    preserve_independent_activity: Literal[True] = True
    source_record_ids: tuple[str,...] = ()
    source_memory_ids: tuple[str,...] = ()
    saved_note_recall: Literal['GROUNDED','GROUNDED_NATURAL','AMBIGUOUS','UNCERTAIN'] | None = Field(
        default=None, exclude=True)
    reason: str
    state_token: str

def boundary_key(entity_id,scope,topic,*,purpose='COGNITION'):
    key='context-topic:'+digest([entity_id,scope,topic])
    return key if purpose=='COGNITION' else key+':delivery'

def depth_boundary(store,entity_id,scope,topic,privacy_classes,*,purpose="DELIVERY",surface=None):
    """Separate indexed ledgers: delivery traffic cannot hide processing limits.

    Legacy DECLINE_DEPTH/REOPEN retain their processing meaning. New ordinary
    conversation reopen affects only the delivery ledger, never processing.
    """
    if purpose not in {"DELIVERY","COGNITION"}:raise ValueError("unknown boundary purpose")
    if store.schema_target<9:return False,(),'CONTEXT_BOUNDARY_SCHEMA_NOT_AVAILABLE'
    records=RecordService(store)
    # Preserve the indexed ledger and old payloads. Scope older QQ group
    # entries from their recorded surface before counting the requested lane.
    payload='CAST(a.payload AS TEXT)'
    platform=f"json_extract({payload},'$.input.surface.platform')"
    thread=f"json_extract({payload},'$.input.surface.conversation_id')"
    private_lane=f"NOT COALESCE({platform} IN ('qq.onebot','qq.official') AND {thread} GLOB 'qq.group.*',0)"
    group_lane=bool(surface and is_qq_group(surface.platform,surface.conversation_id))
    filter_sql=f"{platform}=? AND {thread}=? AND json_extract({payload},'$.input.surface.session_id')=?" if group_lane else private_lane
    filter_args=(surface.platform,surface.conversation_id,surface.session_id) if group_lane else ()
    # A delayed report must not supersede a newer explicit boundary.
    event_time = (f"coalesce(json_extract({payload},'$.input.occurred_at_us'),"
                  f"json_extract({payload},'$.input.surface.occurred_at_us'),"
                  f"json_extract({payload},'$.input.observed_at_us'),r.created_at_us)")
    def ledger(axis, lane=filter_sql, args=filter_args):
        rows=store.db.execute(
            "SELECT r.* FROM continuity_records r LEFT JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
            "WHERE r.record_kind='SUBJECT_EVENT' AND r.target_id=? AND r.lifecycle='ACTIVE' AND "+lane
            +f" ORDER BY {event_time} DESC,r.rowid DESC LIMIT 33",
            (boundary_key(entity_id,scope,topic,purpose=axis),*args),
        ).fetchall()
        for row in rows:
            if row['scope']!=scope or row['privacy_class'] not in privacy_classes:return True,(),'BOUNDARY_COVERAGE_UNKNOWN'
            if not records.current_support(row['record_id']):continue
            value=records.read(row['record_id'])['payload']['input'];signal=value.get('interaction_signal')
            if not signal or signal['basis']!='EXPLICIT' or value['origin']!='USER' or value['entity_id']!=entity_id:continue
            kinds={'DECLINE_DEPTH','REOPEN'} if axis=='COGNITION' else {'DECLINE_DELIVERY','REOPEN_DELIVERY'}
            if signal['kind'] in kinds:
                return signal['kind'].startswith('DECLINE'),(row['record_id'],),'EXPLICIT_TOPIC_'+signal['kind']
        return len(rows)>32,(),'BOUNDARY_COVERAGE_UNKNOWN' if len(rows)>32 else 'NO_EXPLICIT_REFUSAL'
    hard,refs,reason=ledger('COGNITION')
    if group_lane:
        global_closed,global_refs,global_reason=ledger('COGNITION',private_lane,())
        if global_closed:
            hard,refs,reason=True,tuple(dict.fromkeys((*refs,*global_refs))),global_reason
    if purpose=='COGNITION':return hard,refs,reason
    delivery,drefs,dreason=ledger('DELIVERY')
    return hard or delivery,tuple(dict.fromkeys((*refs,*drefs))),reason if hard else dreason

def _current_recalled_notes(records, event, privacy_classes):
    from ..memory import PRIVACY_RANK, is_user_note

    signal = event.interaction_signal
    if ref := signal.recalled_note_feedback_ref:
        head = records.store.one('continuity_records', ref)
        if (signal.recalled_note_lesson_refs or event.privacy_class != 'PROJECT' or 'PROJECT' not in privacy_classes
                or not head or head['record_kind'] != 'RUNTIME_WORK' or head['lifecycle'] != 'ACTIVE'
                or head['scope'] != event.scope or head['privacy_class'] != 'PROJECT'
                or not records.current_support(ref)):
            return ()
        proof = records.read(ref)['payload']
        if (proof.get('kind') != 'USER_MEMORY_NOTE_RECEIPT'
                or signal.recalled_note_ids != (proof.get('memory_id'),)
                or {proof.get('memory_id'), proof.get('recall_question_id')} != set(records.support(ref))):
            return ()
    for ref in signal.recalled_note_lesson_refs:
        head = records.store.one('continuity_records', ref)
        lesson = records.store.db.execute(
            "SELECT 1 FROM lessons WHERE record_id=? AND task_class='retrieval.notes' AND state='ACTIVE'",
            (ref,),
        ).fetchone()
        if (not lesson or not head or head['record_kind'] != 'LESSON' or head['lifecycle'] != 'ACTIVE'
                or head['scope'] != event.scope or head['privacy_class'] not in privacy_classes
                or PRIVACY_RANK[head['privacy_class']] > PRIVACY_RANK[event.privacy_class]
                or not records.current_support(ref)):
            return ()

    notes = []
    for mid in dict.fromkeys(signal.recalled_note_ids):
        try:
            row = records.memory.read(mid)
        except CoreError as exc:
            if exc.code not in {'MEMORY_UNAVAILABLE','MEMORY_NOT_CURRENT','EVIDENCE_UNAVAILABLE'}:
                raise
            continue
        if (row['entity_id'] == event.entity_id and row['scope'] == event.scope
                and row['privacy_class'] in privacy_classes
                and PRIVACY_RANK[row['privacy_class']] <= PRIVACY_RANK[event.privacy_class]
                and is_user_note(row)):
            notes.append(mid)
    return tuple(notes)


def assess(store,event,source,*,topic,privacy_classes,optional_share=False):
    signal=event.interaction_signal
    recalled_notes=()
    recall_refs=()
    saved_note_recall=None
    topic=signal.topic_key if signal else topic
    if not topic:return None
    from ..memory import PRIVACY_RANK
    visible = tuple(p for p in privacy_classes if PRIVACY_RANK[p]<=PRIVACY_RANK[event.privacy_class])
    purpose='COGNITION' if event.origin=='SELF_WAKE' else 'DELIVERY'
    closed,refs,reason=depth_boundary(store,event.entity_id,event.scope,topic,visible,purpose=purpose,surface=event.surface)
    delivery_closed=closed
    if purpose=='COGNITION':
        delivery_closed,delivery_refs,delivery_reason=depth_boundary(store,event.entity_id,event.scope,topic,visible,surface=event.surface)
        refs=tuple(dict.fromkeys((*refs,*delivery_refs)))
        if delivery_closed and not closed:
            reason=delivery_reason
        if optional_share and not delivery_closed:
            # A current rest request affects when to interrupt, not what is
            # worth thinking about or whether to answer a new direct request.
            resting,rest_refs,rest_reason=depth_boundary(store,event.entity_id,event.scope,REST_DELIVERY_TOPIC,visible)
            if resting:
                delivery_closed=True
                refs=tuple(dict.fromkeys((*refs,*rest_refs)))
                reason=rest_reason
    if signal and signal.kind in {'DECLINE_DEPTH','DECLINE_DELIVERY'} and signal.basis=='EXPLICIT':closed=True
    mode=signal.kind if signal else 'INDEPENDENT'
    proposal_refs=()
    group_observed=False
    if signal and signal.basis=='MODEL_PROPOSAL':
        # The model can suggest meaning, never install an explicit user boundary.
        try:
            records=RecordService(store);head=store.one('continuity_records',signal.proposal_record_id)
            if not head or head['record_kind']!='COGNITION_PROPOSAL' or head['scope']!=event.scope or head['privacy_class'] not in privacy_classes or not records.current_support(head['record_id']):raise ValueError()
            payload=records.read(head['record_id'])['payload']
            reply=payload['reply'];request=store.one('cognitive_requests',reply['request_id'])
            body=records.read(request['record_id'])['payload']['request']
            from .state import revision
            if request['state']!='PROPOSED' or request['subject_revision']!=revision(store) or body['cognitive_role']!='INTERPRET' or body['role_input']['dialogue']['message_memory_id'] not in event.source_memory_ids or body['role_input']['dialogue']['topic']!=topic or reply['proposal']['dialogue']['kind']!=signal.kind:raise ValueError()
            if body['subject_epoch']!=store.one('runtime_lease',store.identity['identity_id'])['epoch'] or store.clock.utc_now_us()>request['deadline_us']:raise ValueError()
            if signal.kind=='CHAT' and payload.get('group_observation') is True:
                surface=event.surface
                if not surface or not is_qq_group(surface.platform,surface.conversation_id):
                    raise ValueError()
                if body['role_input']['dialogue'].get('recipient_context')!={
                    'platform':surface.platform,'binding_id':surface.session_id,'conversation_id':surface.conversation_id
                }:raise ValueError()
                group_observed=True
            proposal_refs=(head['record_id'],)
            if mode=='CHAT' and not delivery_closed and payload.get('saved_note_recall') is True:
                surface=event.surface
                recipient=({'platform':surface.platform,'binding_id':surface.session_id,
                    'conversation_id':surface.conversation_id} if surface else None)
                if (body['role_input']['dialogue'].get('recipient_context')==recipient
                        and not (surface and is_qq_group(surface.platform,surface.conversation_id))):
                    recalled_notes=_current_recalled_notes(records,event,privacy_classes)
                    if recalled_notes:
                        recall_refs=((signal.recalled_note_feedback_ref,) if signal.recalled_note_feedback_ref
                                     else signal.recalled_note_lesson_refs)
                    saved_note_recall=('GROUNDED' if len(recalled_notes)==1 else
                                       'AMBIGUOUS' if recalled_notes else 'UNCERTAIN')
                    if saved_note_recall=='GROUNDED':
                        from ..lived_language import memory_use_guidance
                        guidance=memory_use_guidance(store,entity_id=event.entity_id,scope=event.scope,
                            privacy=visible,memory_ids=recalled_notes,recipient_context=recipient)
                        if any(item['requested_mode']=='NATURAL_REFERENCE' for item in guidance['items']):
                            recall_refs=(*recall_refs,*guidance['source_record_ids'])
                            saved_note_recall='GROUNDED_NATURAL'
            if signal.kind in {'DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY'}:mode='RESPECT_BOUNDARY' if signal.kind.startswith('DECLINE') else 'UNCLEAR'
        except (ValueError,KeyError,TypeError):mode='UNCLEAR'
    elif signal and signal.basis!='EXPLICIT':
        # The original bound group ingress can submit a local observation of a
        # plain acknowledgement. It offers no meaning or authority to reply.
        surface=event.surface
        group_observed=bool(signal.kind=='CHAT' and signal.proposal_record_id is None
            and event.origin=='USER' and surface and is_qq_group(surface.platform,surface.conversation_id))
        if not group_observed:mode='UNCLEAR'
    if closed:mode='RESPECT_BOUNDARY'
    allow=not closed and mode in {'HELP','IMPORTANT','REOPEN','REOPEN_DELIVERY','INDEPENDENT'}
    if mode=='IMPORTANT' and not event.source_memory_ids:mode='UNCLEAR';allow=False
    refs=tuple(dict.fromkeys((*refs,*proposal_refs,*recall_refs,*((source['record_id'],) if source['record_id'] else ()))))
    records=RecordService(store)
    memories=tuple(dict.fromkeys((*recalled_notes,*(m for r in refs for m in records.support(r)))))
    return ContextFitAssessment(entity_id=event.entity_id,topic_key=topic,mode=mode,allow_delivery=not delivery_closed and not group_observed and not (signal and signal.kind in {'DECLINE_DEPTH','DECLINE_DELIVERY'}),allow_deepening=allow,allow_new_work=allow,
        source_record_ids=refs,source_memory_ids=memories,reason=reason if closed or delivery_closed else 'C interprets a sourced '+mode.lower()+' context without automatic task adoption',
        saved_note_recall=saved_note_recall,
        state_token=digest([mode,refs,topic,event.entity_id]
            + ([saved_note_recall,recalled_notes] if saved_note_recall else [])))

def observing_group_turn(fit,surface):
    return bool(fit and fit.mode=='CHAT' and not fit.allow_delivery and surface
                and is_qq_group(surface.platform,surface.conversation_id))


def choose(event,situation):
    """Optional phase of the existing C judgment, never execution authorization."""
    fit=situation.context_fit
    if fit is None or fit.mode in {'INDEPENDENT','REOPEN','REOPEN_DELIVERY'}:return None
    from .contracts import Judgment,Intention
    sources=situation.memory_ids;self_generated=event.origin=='SELF_WAKE'
    if observing_group_turn(fit,event.surface):
        return 'FOCUS_NOW',Judgment(stance='WATCH',reason='Keep the group discussion in context without taking the floor',source_ids=sources),Intention(kind='NO_ACTION',purpose='Observe this turn and remain available for later dialogue',slot_key='quiet',source_ids=sources,self_generated=False,behavior='STAY_SILENT')
    if fit.mode=='RESPECT_BOUNDARY':
        return 'DEFER',Judgment(stance='DEFER',reason='Respect the sourced boundary at its declared scope',source_ids=sources),Intention(kind='NO_ACTION',purpose='Withhold this interaction; preserve desires and independent cognition unless processing is forbidden',slot_key='quiet',source_ids=sources,self_generated=self_generated,behavior='STAY_SILENT')
    if fit.mode=='FOCUS':
        return 'FOCUS_NOW',Judgment(stance='THINK_MORE',reason='Attend to the requested focus; preserve unrelated pending activity for later',source_ids=sources),Intention(kind='SOCIAL_INTERACTION',purpose='Respond to the current focus using supplied details; clarify only missing specifics while background work yields',slot_key='context-focus',source_ids=sources,self_generated=False)
    if fit.mode=='PROJECT_STATUS':
        return 'FOCUS_NOW',Judgment(stance='WATCH',reason='Attend to an explicit project-status question using current sourced state, not clarification of an unclear intent',source_ids=sources),Intention(kind='SOCIAL_INTERACTION',purpose='Discuss sourced current project status and a supported assessment, not adopt work or invent personal experiences',slot_key='project-status-'+fit.topic_key,source_ids=sources,self_generated=False)
    if fit.mode=='CORRECTION':
        return 'FOCUS_NOW',Judgment(stance='WATCH',reason='Attend to the correction as a sourced report; it does not by itself verify or rewrite a fact',source_ids=sources),Intention(kind='SOCIAL_INTERACTION',purpose='Acknowledge the correction and distinguish established details from uncertainty; clarify only missing details',slot_key='correction-'+fit.topic_key,source_ids=sources,self_generated=False)
    if fit.saved_note_recall:
        grounded=fit.saved_note_recall in {'GROUNDED','GROUNDED_NATURAL'}
        reason=('A current saved user note can support the requested recall' if grounded else
                'The available saved-note evidence does not support one clear answer')
        purpose=('Answer from the current saved user note if it is supplied, as the user’s statement. '
                 'If the note does not fit or is absent, acknowledge uncertainty and clarify.'
                 if grounded else 'Clarify which note is meant or report uncertainty. Do not infer absence.')
        if fit.saved_note_recall=='GROUNDED_NATURAL':
            purpose=('Answer naturally from the supplied saved user note as the user’s statement. '
                     'If the note does not fit or is absent, acknowledge uncertainty and clarify.')
        return 'FOCUS_NOW', Judgment(stance='WATCH' if grounded else 'ASK',reason=reason,source_ids=sources), Intention(
            kind='SOCIAL_INTERACTION',purpose=purpose,slot_key='interaction-'+fit.topic_key,
            source_ids=sources,self_generated=False)
    if fit.mode in {'VENT','SHARE','CHAT'}:
        return 'FOCUS_NOW',Judgment(stance='WATCH',reason='Attend to the interaction without turning it into unsolicited research',source_ids=sources),Intention(kind='SOCIAL_INTERACTION',purpose='Consider a context-appropriate response, not a new project',slot_key='interaction-'+fit.topic_key,source_ids=sources,self_generated=False)
    if fit.mode in {'UNCLEAR','DECLINE_DEPTH'}:
        return 'FOCUS_NOW',Judgment(stance='ASK',reason='Intent is uncertain; clarification is preferable to unsolicited analysis',source_ids=sources),Intention(kind='WAIT',purpose='Ask what kind of response is wanted',slot_key='context-clarify',source_ids=sources,self_generated=self_generated)
    return 'FOCUS_NOW',Judgment(stance='THINK_MORE',reason='Consider explicit help or sourced significance; no goal is adopted by the request',source_ids=sources),Intention(kind='GOAL_CANDIDATE',purpose='Consider a bounded helpful next step',slot_key='help-'+fit.topic_key,source_ids=sources,self_generated=self_generated)

def social_candidate(fit,*,style,source_ids,available=True):
    from .social import SocialInteractionProposal,propose_social
    if not fit.allow_delivery or fit.mode in {'RESPECT_BOUNDARY','FOCUS'} or not available:return SocialInteractionProposal(act='STAY_SILENT',topic_key=fit.topic_key,approach='NO_INTERRUPTION',source_memory_ids=source_ids)
    if fit.mode=='PROJECT_STATUS':return SocialInteractionProposal(act='EXPRESS_OPINION',topic_key=fit.topic_key,approach='CHECK_RECEPTION',source_memory_ids=source_ids)
    if fit.mode=='SHARE':return propose_social(topic=fit.topic_key,style=style,available=available,source_ids=source_ids)
    return SocialInteractionProposal(act='CHECK_IN' if fit.mode=='VENT' else 'ASK',topic_key=fit.topic_key,approach='CHECK_RECEPTION',source_memory_ids=source_ids)


def consider_communication(store,event,situation,intention,evaluation,*,privacy_classes):
    """Original C may adopt a method only after its independent choice.

    The interpretation binding has already been validated by assess(). Private
    reasons stay in their original records; the public choice has only enums.
    """
    fit=situation.context_fit;signal=event.interaction_signal
    if fit and fit.saved_note_recall and fit.allow_delivery and intention.kind=='SOCIAL_INTERACTION':
        from ...life.dialogue_contracts import CommunicationChoice
        return CommunicationChoice(approach='EXPLAIN' if fit.saved_note_recall=='GROUNDED' else 'CHAT'),None
    if (not fit or not signal or signal.basis!='MODEL_PROPOSAL' or not signal.proposal_record_id
            or signal.proposal_record_id not in fit.source_record_ids
            or fit.mode=='UNCLEAR'):
        return None,None
    from ...life.dialogue_contracts import CommunicationProposal,CommunicationChoice
    from ..autonomy.private_intent import internal_projection
    import json
    records=RecordService(store)
    data=records.read(signal.proposal_record_id)['payload']['reply']['proposal']['dialogue'].get('communication_proposal')
    if data is None:return None,None
    proposal=CommunicationProposal.model_validate_json(json.dumps(data))
    current={v['record_id'] for v in internal_projection(store,situation.private_interest_records,
        scope=event.scope,privacy_classes=privacy_classes)}
    if not set(proposal.basis_private_record_ids)<=current:return None,None
    if (fit.mode=='RESPECT_BOUNDARY' and intention.kind=='NO_ACTION' and proposal.end_previous_strategy):
        # C may stop its own method in this context without manufacturing an
        # explicit, permanent user boundary from a model interpretation.
        return None,proposal
    if (fit.mode=='RESPECT_BOUNDARY' or not fit.allow_delivery
            or intention.kind not in {'SOCIAL_INTERACTION','DISAGREE'}
            or not evaluation or evaluation.normative!='ENDORSED'):
        return None,None
    return CommunicationChoice(approach=proposal.approach,detail=proposal.detail,follow_up=proposal.follow_up),proposal


def _strategy_key(store,scope,entity_id,topic,recipient):
    if hasattr(recipient,'model_dump'):recipient=recipient.model_dump(mode='json')
    return 'communication-strategy.'+digest([store.identity['identity_id'],scope,entity_id,topic,recipient])


def _strategy_latest(store,scope,entity_id,topic,recipient):
    # Read the latest header even if retired/withheld. Never fall back to an
    # older strategy after a correction, stop, withdrawal or privacy change.
    return store.db.execute("SELECT * FROM continuity_records WHERE record_kind='INTENTION' AND scope=? AND target_id=? ORDER BY created_at_us DESC,rowid DESC LIMIT 1",
        (scope,_strategy_key(store,scope,entity_id,topic,recipient))).fetchone()


def communication_strategy_projection(store,*,scope,entity_id,topic,recipient_context,privacy_classes):
    if store.schema_target<13:return None
    head=_strategy_latest(store,scope,entity_id,topic,recipient_context)
    if not head or head['lifecycle']!='ACTIVE' or head['privacy_class'] not in privacy_classes:return None
    records=RecordService(store)
    if not records.current_support(head['record_id']):return None
    from ...life.dialogue_contracts import CommunicationStrategy
    from ..autonomy.private_intent import current_related_target
    value=CommunicationStrategy.model_validate_json(canonical(records.read(head['record_id'])['payload']))
    expected_recipient=recipient_context.model_dump(mode='json') if hasattr(recipient_context,'model_dump') else recipient_context
    if (value.owner_identity_id!=store.identity['identity_id'] or value.entity_id!=entity_id or value.topic!=topic
            or (value.recipient_context.model_dump(mode='json') if value.recipient_context else None)!=expected_recipient
            or value.state!='ACTIVE' or value.expires_at_us<=store.clock.utc_now_us()):return None
    # The private reason may be revised while the bounded prior method remains
    # only a hypothesis for C. Never project a withdrawn, foreign or ambiguous basis.
    for rid in value.basis_private_record_ids:
        if current_related_target(store,rid,scope=scope,privacy_classes=privacy_classes) is None:return None
    # Only a compact prior own method, never the previous user words, private
    # reasons, a claim of effectiveness or a command to follow it unchanged.
    return {'record_id':head['record_id'],'choice':value.choice.model_dump(mode='json'),
        'created_at_us':value.created_at_us,'expires_at_us':value.expires_at_us,
        'effect_status':value.effect_status,'semantics':'PRIOR_OWN_METHOD_HYPOTHESIS_RECONSIDER_NOW',
        'execution_authority':False}


def method_consideration(store, record_id, *, scope, entity_id, privacy_classes):
    """An adopted own method and its exact retained statement, not a mood fact.

    No new opinion, automatic goal or model call. A current private basis has its
    own continuation; this opportunity covers the missing initial consideration.
    """
    if store.schema_target<13:return None
    records=RecordService(store);head=store.one('continuity_records',record_id)
    if (not head or head['record_kind']!='INTENTION' or head['scope']!=scope or head['privacy_class'] not in privacy_classes
            or head['lifecycle']!='ACTIVE' or not head['target_id'] or not head['target_id'].startswith('communication-strategy.')
            or not records.current_support(record_id)):return None
    from ...life.dialogue_contracts import CommunicationStrategy
    value=CommunicationStrategy.model_validate_json(canonical(records.read(record_id)['payload']))
    if value.basis_private_record_ids or value.entity_id!=entity_id:return None
    current=communication_strategy_projection(store,scope=scope,entity_id=entity_id,topic=value.topic,
        recipient_context=value.recipient_context,privacy_classes=privacy_classes)
    if not current or current['record_id']!=record_id:return None
    cycle=store.one('subject_cycles',value.source_cycle_id)
    source=store.one('subject_events',cycle['subject_event_id']) if cycle else None
    if not source or source['entity_id']!=entity_id or source['scope']!=scope:return None
    # The event may intentionally have no durable body. Original C's accepted
    # context-fit refs and the exact retained statement bind its prior meaning.
    data=records.read(cycle['record_id'])['payload'];roots=[];meanings={}
    for rid in (data.get('context_fit') or {}).get('source_record_ids',()):
        h=store.one('continuity_records',rid)
        if not h or h['record_kind']!='COGNITION_PROPOSAL' or h['scope']!=scope or h['privacy_class'] not in privacy_classes or h['lifecycle']!='ACTIVE' or not records.current_support(rid):continue
        reply=records.read(rid)['payload']['reply'];request=store.one('cognitive_requests',reply['request_id'])
        if not request or request['state']!='PROPOSED':continue
        request_head=store.one('continuity_records',request['record_id'])
        if not request_head or request_head['scope']!=scope or request_head['privacy_class'] not in privacy_classes or request_head['lifecycle']!='ACTIVE' or not records.current_support(request['record_id']):continue
        body=records.read(request['record_id'])['payload']['request'];dialogue=body.get('role_input',{}).get('dialogue',{})
        if body['cognitive_role']!='INTERPRET' or dialogue.get('topic')!=value.topic:continue
        mid=dialogue.get('message_memory_id');header=store.one('memories',mid) if mid else None
        if not header or header['scope']!=scope or header['privacy_class'] not in privacy_classes or header['entity_id']!=entity_id:continue
        memory=records.memory.read(mid);provenance=memory['source_provenance']
        if (provenance['source_namespace']=='recorded.conversation.input' and provenance['source_kind']=='USER_STATEMENT'
                and provenance['source_reference']==source['source_key']):
            roots.append(mid)
            meaning=reply['proposal'].get('dialogue') or {}
            recipient=value.recipient_context.model_dump(mode='json') if value.recipient_context else None
            if (source['origin']=='USER' and (data.get('context_fit') or {}).get('mode')==meaning.get('kind')
                    and meaning.get('confidence') in {'RELEVANT','HIGH'} and dialogue.get('recipient_context')==recipient):
                # Reuse already-paid typed understanding, not private wording or
                # a new assertion about the person's present emotional state.
                meanings[rid]={'data':{'kind':meaning['kind'],'confidence':meaning['confidence'],
                    'message_memory_id':mid,'source_proposal_record_id':rid,'request_id':reply['request_id'],
                    'observed_at_us':source['observed_at_us'],'temporal_scope':'AT_METHOD_FORMATION',
                    'provenance':'MODEL_PROPOSAL','establishes_current_emotional_state':False,'establishes_effect':False},
                    'record_ids':(rid,request['record_id']),'memory_ids':(mid,)}
    if len(set(roots))!=1:return None
    return {'strategy':current,'topic':value.topic,'input_memory_id':roots[0],'formation_meaning':next(iter(meanings.values())) if len(meanings)==1 else None,
        'record_ids':(record_id,cycle['record_id']),'memory_ids':records.support(record_id)}


def record_communication_strategy(store,tx,event,result,proposal,*,privacy_classes):
    if not result.record_id or event.retention=='DO_NOT_REMEMBER' or not event.interaction_signal:return
    from ...life.dialogue_contracts import CommunicationStrategy
    signal=event.interaction_signal;recipient=None
    if event.surface:recipient={'platform':event.surface.platform,'binding_id':event.surface.session_id,'conversation_id':event.surface.conversation_id}
    head=_strategy_latest(store,event.scope,event.entity_id,signal.topic_key,recipient)
    explicit_stop=signal.basis=='EXPLICIT' and signal.kind in {'DECLINE_DEPTH','DECLINE_DELIVERY'}
    stop=explicit_stop or bool(proposal and proposal.end_previous_strategy)
    duration=proposal.strategy_duration_seconds if proposal else None
    if (not stop and (duration is None or result.communication_choice is None)) or (stop and head is None):return
    records=RecordService(store)
    previous=communication_strategy_projection(store,scope=event.scope,entity_id=event.entity_id,topic=signal.topic_key,
        recipient_context=recipient,privacy_classes=privacy_classes)
    if stop and previous is None:return
    if previous and not stop and previous['choice']==result.communication_choice.model_dump(mode='json'):
        old=CommunicationStrategy.model_validate_json(canonical(records.read(head['record_id'])['payload']))
        if not proposal.basis_private_record_ids or set(proposal.basis_private_record_ids)==set(old.basis_private_record_ids):
            return  # Same method/conditions: no repeated writes or sliding expiry.
    now=store.clock.utc_now_us()
    value=CommunicationStrategy(owner_identity_id=store.identity['identity_id'],entity_id=event.entity_id,topic=signal.topic_key,
        recipient_context=recipient,choice=None if stop else result.communication_choice,
        basis_private_record_ids=() if stop else proposal.basis_private_record_ids,state='STOPPED' if stop else 'ACTIVE',
        source_cycle_id=result.cycle_id,created_at_us=now,expires_at_us=now if stop else now+duration*1_000_000)
    prior=head['record_id'] if head and head['lifecycle']=='ACTIVE' else None
    records.create(tx,kind='INTENTION',scope=event.scope,payload=value.model_dump(mode='json'),records=(result.record_id,),
        supersedes=prior,target_id=_strategy_key(store,event.scope,event.entity_id,signal.topic_key,recipient),
        privacy_floor=head['privacy_class'] if prior else None)

def plan_binding(store,reference,*,scope,privacy_classes,goal_id=None):
    """Follow existing adopted-goal lineage, not a model-named private topic."""
    from ..agency import step_view
    records=RecordService(store)
    if reference:
        view=step_view(store,reference,scope=scope,privacy_classes=privacy_classes);goal_id=view.goal_id
    goal=store.one('goals',goal_id)
    if not goal:return None
    import json
    rid=json.loads(goal['body_json']).get('record_id')
    if not rid:return None
    head=store.one('continuity_records',rid)
    if head['scope']!=scope or head['privacy_class'] not in privacy_classes:return None
    candidate_id=records.read(rid)['payload'].get('candidate_id')
    candidate=store.one('subject_goal_candidates',candidate_id) if candidate_id else None
    if not candidate:return None
    intention=store.one('subject_intentions',candidate['intention_id'])
    cycle=store.db.execute('SELECT record_id FROM subject_cycles WHERE subject_event_id=?',(intention['subject_event_id'],)).fetchone()
    if not cycle or not cycle[0]:return None
    head=store.one('continuity_records',cycle[0])
    if head['scope']!=scope or head['privacy_class'] not in privacy_classes:return None
    return records.read(cycle[0])['payload'].get('context_fit')
