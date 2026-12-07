"""Original C can reconsider accommodation instead of decorating a fixed answer."""
import json
import pytest
from nana_core.continuity.cognition import AnalyticalFixturePort
from nana_core.continuity.subject import SubjectInput,PreferenceSignal
from nana_core.continuity.relational.bootstrap import SubjectBootstrapService,SubjectBootstrapAuthority
from nana_core.continuity.relational.contracts import SubjectPersonalitySeed,RelationalAnchorSpec,RelationalRequest,DAY
from nana_core.continuity.relational.projections import social_appetite
from nana_core.presence.runtime import NanaRuntime
from tests.world_loop.helpers import fresh,policy


def prepare(r):
    authority=SubjectBootstrapAuthority();bootstrap=SubjectBootstrapService(r.store,authority)
    bootstrap.install(SubjectPersonalitySeed(identity_id=r.identity_id,scope='world',revision=1,
        social_exploration_tendency='LOW',relational_accommodation='HIGH',conviction_persistence='HIGH'),authority)
    bootstrap.install(RelationalAnchorSpec(identity_id=r.identity_id,anchor_id='trusted-companion',entity_id='observer',
        role_kind='PRIMARY_USER',role_label='trusted companion',scope='world',revision=1,effective_from_us=r.clock.utc_now_us()),authority)
    for i in range(2):
        r.subject.run(SubjectInput(source_key='synthetic.relational-life.'+str(i),kind='PLAY',origin='ENVIRONMENT',
            entity_id='observer',scope='world',privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us(),
            text='SYNTHETIC an independent new social experience was interesting '+str(i),
            preference_signal=PreferenceSignal(topic='social_exploration',direction='SUPPORT',interpretation='SYNTHETIC I would like to explore ordinary company.')))
    assert social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).state=='SEEKING'


def request(r,key):
    return SubjectInput(source_key='synthetic.relational-request.'+key,kind='INTERACTION',origin='USER',
        entity_id='observer',scope='world',privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us(),
        text='SYNTHETIC would you take a one-day pause from new social contacts?',
        relational_request=RelationalRequest(request_id=key,requesting_entity='observer',operation='REFRAIN',
            behavior_domain='SOCIAL_NEW_CONTACTS',duration_us=DAY))


def test_current_agreements_still_shape_care_after_newer_unadopted_or_archived_work(tmp_path):
    from nana_core.continuity.autonomy.relationships import relationship_influence
    from nana_core.continuity.commitments import CommitmentCandidate,CommitmentService
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.projects import ProjectContent,ProjectService
    from nana_core.presence.fixtures import memory

    path=tmp_path/'subject/self.db'
    with fresh(path) as r:
        promises=CommitmentService(r.store,r.authority)
        projects=ProjectService(r.store,r.authority)
        promise_source=memory(r,'continuing-agreement','Synthetic continuing agreement')
        project_source=memory(r,'continuing-project','Synthetic shared project still in progress')
        other_source=memory(r,'inactive-work','Synthetic separate proposals and retired records')
        def propose(text,source):
            return promises.propose(CommitmentCandidate(entity_id='observer',scope='world',
                description=text,support_memory_ids=(source,)))
        def project(key,source,state):
            projects.save(project_id=key,entity_id='observer',scope='world',state=state,
                content=ProjectContent(goal='Synthetic research',current_state=state),
                source_memory_ids=(source,),expected_revision=0,authority=r.authority)
        agreement=propose('Synthetic active agreement',promise_source)
        promises.transition(agreement,'ADOPTED',expected_revision=1,authority=r.authority)
        project('shared-work',project_source,'ACTIVE')
        r.clock.source.advance(1_000_000)
        for i in range(65):
            propose(f'Synthetic unadopted proposal {i}',other_source)
            project(f'archived-work-{i}',other_source,'ARCHIVED')
        promise_ref=r.store.one('commitments',agreement)['record_id']
        project_ref=r.store.one('projects','shared-work')['record_id']
        influence=relationship_influence(r.store,'observer',scope='world',privacy_classes=('PERSONAL',))
        assert influence.shared_commitment_relevance.support_refs==(promise_ref,project_ref)
        assert influence.care_salience.assessment=='SALIENT'
        decision=r.subject.run(request(r,'when-current')).relational_decision
        assert decision.response.retained_care and decision.response.warmth=='HIGH'
        assert promise_ref in decision.response.reason_refs and project_ref in decision.response.reason_refs
        identity,config,clock=r.identity_id,r.config,r.clock.source

    clock.advance(14*DAY)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity
        carried=r.subject.run(request(r,'after-two-weeks')).relational_decision
        assert carried.response.retained_care and carried.response.warmth=='HIGH'
        assert promise_ref in carried.response.reason_refs and project_ref in carried.response.reason_refs
        MemoryService(r.store,r.authority).forget(promise_source,r.authority)
        later=r.subject.run(request(r,'after-withdrawal')).relational_decision
        assert not later.response.retained_care and later.response.warmth=='MODERATE'
        assert promise_ref not in later.response.reason_refs and project_ref in later.response.reason_refs
        assert not r.store.all('actions') and not r.store.all('grants')


class ConsiderExistingWish:
    descriptor='synthetic-original-C-current-motive-not-a-relationship-rule'
    def __init__(self, watch=False):
        self.watch = watch
        self.seen = []
    def propose(self,value):
        context=json.loads(value.context_json);frame=next(json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='SUBJECT_APPRAISAL')
        has_wish=any(m['source']=='SOCIAL_CONNECTION' and m['source_ids'] for m in frame['motivations']);self.seen.append(has_wish)
        reply=json.loads(AnalyticalFixturePort().propose(value));reply.update(
            proposed_operations=['ASK'] if has_wish else ['DRAFT'],
            interpretation='SYNTHETIC_PRIVATE_RELATIONAL_RATIONALE: I want to clarify how this request fits the existing social wish.' if has_wish else 'SYNTHETIC consider this bounded accommodation.')
        if has_wish and self.watch:
            assert 'WATCH' in frame['behavior_options']
            reply.update(proposed_operations=['DRAFT'], preferred_behavior='WATCH')
        return json.dumps(reply)


@pytest.mark.parametrize('watch', (False, True), ids=('ask', 'watch'))
def test_sourced_wish_can_change_relational_choice_across_restart_without_erasing_care(tmp_path,monkeypatch,watch):
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.fixtures import concern

    path=tmp_path/'subject/self.db';model=ConsiderExistingWish(watch=watch)
    observation_sources = ()
    def consideration(r, key):
        return request(r, key).model_copy(update={'source_memory_ids': observation_sources})

    with fresh(path) as r:
        prepare(r);identity=r.identity_id;retained=social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',))
        if watch:
            cue = ConcernCue(cue_kind='OPPORTUNITY', motivation_source='RELATIONSHIP',
                             topic_key='consider-social-request', possible_behaviors=('WATCH',))
            observation_sources = (concern(r, 'observe-social-request', cue),)
        cycle=r.subject.cognize(consideration(r,'first'),model=model,authority=r.authority,policy=policy())
        print(json.dumps({'case':'initial-request','considered':'WATCH' if watch else 'ASK','actual_decision':cycle.relational_decision.response.decision,'wish_seen':model.seen[-1]}))
        assert model.seen==[True] and cycle.relational_decision.response.decision=='NEGOTIATE'
        assert cycle.judgment.stance==('DEFER' if watch else 'ASK') and cycle.intention.kind=='NO_ACTION'
        if watch:
            assert cycle.intention.behavior == 'WATCH'
            assert VoluntaryAccommodationService(r.store,r.authority).materialize(cycle.cycle_id,r.authority) is None
        assert cycle.relational_decision.accepted_duration_us is None
        assert 'SYNTHETIC_PRIVATE_RELATIONAL_RATIONALE' not in cycle.deliberation.raw_proposal_json
        config,clock=r.config,r.clock.source
    clock.advance(49*3_600_000_000)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity
        from nana_core.continuity.relational import projections
        original=projections.social_appetite
        def without_current_projection(*args,**kwargs):
            return original(*args,**kwargs).model_copy(update={'state':'UNKNOWN','source_record_ids':(),'source_memory_ids':(),'retained_tendencies':()})
        with monkeypatch.context() as off:
            off.setattr(projections,'social_appetite',without_current_projection)
            ablated=r.subject.cognize(consideration(r,'ablated'),model=model,authority=r.authority,policy=policy())
        assert ablated.relational_decision.response.decision=='ACCEPT'
        later=r.subject.cognize(consideration(r,'later'),model=model,authority=r.authority,policy=policy())
        assert later.relational_decision.response.decision=='NEGOTIATE' and model.seen==[True,False,True]
        if watch:
            assert later.intention.kind == 'NO_ACTION' and later.intention.behavior == 'WATCH'
            assert VoluntaryAccommodationService(r.store,r.authority).materialize(later.cycle_id,r.authority) is None
        assert social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).source_record_ids==retained.source_record_ids
        assert later.relational_decision.response.retained_care and later.relational_decision.response.retained_preference=='SOCIALIZE'
        assert not r.store.all('actions') and not r.store.all('grants') and not r.store.all('commitments')


def test_sourced_social_recovery_can_defer_a_direct_invitation_until_support_is_retired(tmp_path):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.records import RecordService

    path = tmp_path / 'subject' / 'self.db'
    seen = []

    class ConsiderCompanionship:
        descriptor = 'synthetic-current-companionship-choice'

        def propose(self, envelope):
            frame = next(json.loads(block['data_json']) for block in json.loads(envelope.context_json)['blocks']
                         if block['kind'] == 'SUBJECT_APPRAISAL')
            quiet = tuple(source for motive in frame['motivations'] if motive['source'] == 'SOCIAL_QUIET'
                          for source in motive['source_ids'])
            seen.append(quiet)
            reply = json.loads(AnalyticalFixturePort().propose(envelope))
            if quiet:
                assert 'REST' in frame['behavior_options']
                reply['preferred_behavior'] = 'REST'
            return json.dumps(reply)

    def invite(runtime, occurrence):
        event = request(runtime, occurrence).model_copy(update={
            'text': 'SYNTHETIC Could you spend a little time keeping me company?',
            'relational_request': RelationalRequest(request_id=occurrence, requesting_entity='observer',
                operation='ASK_FOR_TIME', behavior_domain='COMPANIONSHIP', duration_us=3_600_000_000),
        })
        return runtime.subject.cognize(event, model=ConsiderCompanionship(), authority=runtime.authority, policy=policy())

    with fresh(path) as r:
        identity, config, clock = r.identity_id, r.config, r.clock.source
        before = invite(r, 'before-recovery')
        assert before.relational_decision.response.decision == 'ACCEPT' and not seen[-1]
        for n in range(2):
            r.subject.run(SubjectInput(source_key=f'synthetic.quiet-after-social-time.{n}', kind='OUTCOME',
                origin='ENVIRONMENT', entity_id='observer', scope='world', privacy_class='PERSONAL',
                observed_at_us=r.clock.utc_now_us(), text=f'SYNTHETIC independent social experience {n} needed a quiet interval',
                preference_signal=PreferenceSignal(topic='social_recovery_needed', direction='SUPPORT',
                    interpretation='SYNTHETIC a recurring wish for recovery after social time')))
        appetite = social_appetite(r.store, scope='world', privacy_classes=('PERSONAL',))
        assert appetite.state == 'RECOVERING'
        roots = tuple(RecordService(r.store).support(record_id)[0] for record_id in appetite.source_record_ids)
        assert len(set(roots)) == 2

    clock.advance(49 * 3_600_000_000)
    with NanaRuntime(path, config, clock=clock) as r:
        assert r.identity_id == identity
        rested = invite(r, 'while-recovering')
        assert rested.intention.kind == 'NO_ACTION' and rested.intention.behavior == 'REST'
        assert rested.relational_decision.accepted_duration_us is None
        assert seen[-1] == appetite.sources_for('RECOVERING')

        memory = MemoryService(r.store, r.authority)
        memory.set_lifecycle(roots[0], 'SUPPRESSED', r.authority)
        after = invite(r, 'after-source-invalidated')
        assert after.relational_decision.response.decision == 'ACCEPT' and not seen[-1]
        assert len(seen) == 3 and memory.metadata(roots[1])['lifecycle'] == 'ACTIVE'
        assert not r.store.all('commitments') and not r.store.all('actions') and not r.store.all('grants')
        assert not r.store.all('cognitive_requests')


class Specify:
    descriptor='synthetic-current-relational-choice'
    def __init__(self,*operations):self.operations=operations;self.frames=[]
    def propose(self,value):
        context=json.loads(value.context_json)
        self.frames.extend(json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='SUBJECT_APPRAISAL')
        reply=json.loads(AnalyticalFixturePort().propose(value));reply.update(proposed_operations=list(self.operations))
        return json.dumps(reply)


@pytest.mark.parametrize('operation,expected',[('ACCEPT_REQUEST','ACCEPT'),('NEGOTIATE_REQUEST','NEGOTIATE'),('DECLINE_REQUEST','DECLINE')])
def test_current_c_has_each_bounded_choice_without_changing_anchor_or_execution(tmp_path,operation,expected):
    with fresh(tmp_path/'subject/self.db') as r:
        prepare(r);before=social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',));model=Specify(operation)
        event=request(r,'current-'+operation.lower())
        cycle=r.subject.cognize(event,model=model,authority=r.authority,policy=policy())
        assert model.frames[0]['relational_request']==event.relational_request.model_dump(mode='json')
        assert cycle.relational_decision.response.decision==expected
        assert cycle.relational_decision.response.retained_care
        assert social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).source_record_ids==before.source_record_ids
        assert not r.store.all('actions') and not r.store.all('grants') and not r.store.all('commitments')


@pytest.mark.parametrize('operations',[('DECLINE_REQUEST',),('ACCEPT_REQUEST','DECLINE_REQUEST'),('ACCEPT_REQUEST','WAIT')])
def test_unbound_or_ambiguous_relational_response_cannot_commit_a_choice(tmp_path,operations):
    from nana_core.contracts import CoreError
    with fresh(tmp_path/'subject/self.db') as r:
        prepare(r);before=len(r.store.all('subject_cycles'));model=Specify(*operations)
        event=(SubjectInput(source_key='synthetic.no-relational-target',kind='INTERACTION',origin='USER',entity_id='observer',scope='world',
            privacy_class='PERSONAL',text='SYNTHETIC ordinary remark',observed_at_us=r.clock.utc_now_us())
            if len(operations)==1 else request(r,'ambiguous'))
        with pytest.raises(CoreError,match='UNSUPPORTED_RELATIONAL_RESPONSE' if len(operations)==1 else 'AMBIGUOUS_RELATIONAL_RESPONSE'):
            r.subject.cognize(event,model=model,authority=r.authority,policy=policy())
        assert len(r.store.all('subject_cycles'))==before
        assert not r.store.all('commitments') and not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize('operation,expected,elapsed',[('DECLINE_REQUEST','END',3_600_000_000),('NEGOTIATE_REQUEST','MODIFY',3_600_000_000),('ACCEPT_REQUEST','CONTINUE',3_600_000_000),('WAIT',None,3_600_000_000),('ACCEPT_REQUEST','END',DAY),('WAIT','END',DAY)])
def test_due_original_accommodation_uses_current_c_after_restart_and_does_not_renew(tmp_path,operation,expected,elapsed):
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
    from nana_core.storage import canonical
    path=tmp_path/'subject/self.db'
    with fresh(path) as r:
        prepare(r);initial=request(r,'bounded-review')
        initial=initial.model_copy(update={'text':'SYNTHETIC a one-day pause, reconsider in an hour.',
            'relational_request':initial.relational_request.model_copy(update={'review_at_us':r.clock.utc_now_us()+3_600_000_000})})
        accepted=r.subject.cognize(initial,model=Specify('ACCEPT_REQUEST'),authority=r.authority,policy=policy())
        cid=VoluntaryAccommodationService(r.store,r.authority).materialize(accepted.cycle_id,r.authority)
        assert r.store.one('commitments',cid)['state']=='ACTIVE'
        old=dict(r.store.one('commitments',cid));terms=json.loads(r.store.artifact(r.store.one('continuity_records',old['record_id'])['payload_artifact_id']))['voluntary']
        identity,clock,config=r.identity_id,r.clock.source,r.config
    clock.advance(elapsed)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity;model=Specify(operation)
        # The original ordinary WAKE selector, not a second review scheduler.
        event=SubjectInput(source_key='synthetic.ordinary-due-wake',kind='WAKE',origin='SELF_WAKE',entity_id='observer',scope='world',
            privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us())
        cycle=r.subject.cognize(event,model=model,authority=r.authority,policy=policy())
        assert model.frames[0]['relational_terms']==terms
        assert cycle.relational_decision.phase=='REVIEW' and cycle.relational_decision.review_choice==expected
        service=VoluntaryAccommodationService(r.store,r.authority)
        result=service.materialize(cycle.cycle_id,r.authority)
        if expected is None:
            assert result is None and dict(r.store.one('commitments',cid))==old
            assert cycle.intention.kind=='NO_ACTION' and cycle.judgment.stance=='DEFER'
        else:
            assert result==cid
            if expected=='END':assert r.store.one('commitments',cid)['state']=='CANCELLED'
            else:
                current=r.store.one('commitments',cid);body=json.loads(r.store.artifact(r.store.one('continuity_records',current['record_id'])['payload_artifact_id']))
                assert body['voluntary']['end_us']<=terms['end_us']
            before=canonical(dict(r.store.one('commitments',cid)))
            assert service.materialize(cycle.cycle_id,r.authority)==cid
            assert canonical(dict(r.store.one('commitments',cid)))==before
        assert social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).state=='SEEKING'
        assert not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize('phase',['initial','review'])
def test_normal_provider_queue_honors_current_choice_once_without_adopting_terms(tmp_path,phase):
    from nana_core.continuity.cognition import CognitiveProposal
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import provider_harness
    from nana_core.presence.contracts import RuntimeEvent,Cause
    from tests.person_self.test_private_method_continuation import bind
    from tests.world_loop.test_model_framing import bind as bind_counter
    seen=[]
    def propose(value):
        context=json.loads(value.context_json);manifest=context['manifest']
        frame=next(json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='SUBJECT_APPRAISAL')
        seen.append({'frame':frame,'context_bytes':len(value.context_json.encode())})
        assert value.cognitive_role=='SELF'
        return StructuredProposal(interpretation='SYNTHETIC current bounded choice',subject_cognition=CognitiveProposal(
            identity_id=manifest['identity_id'],identity_revision=manifest['identity_revision'],
            interpretation='SYNTHETIC_PRIVATE_PROVIDER_RATIONALE',proposed_operations=('DECLINE_REQUEST',)))
    with fresh(tmp_path/'subject/self.db') as r,provider_harness(proposer=propose) as (transport,state):
        prepare(r);bind_counter(transport)
        event=request(r,'normal-provider')
        if phase=='review':
            from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
            event=event.model_copy(update={'relational_request':event.relational_request.model_copy(update={'review_at_us':r.clock.utc_now_us()+1_000_000})})
            prior=r.subject.cognize(event,model=Specify('ACCEPT_REQUEST'),authority=r.authority,policy=policy())
            cid=VoluntaryAccommodationService(r.store,r.authority).materialize(prior.cycle_id,r.authority)
            old=dict(r.store.one('commitments',cid));r.clock.source.advance(1_000_000)
            event=SubjectInput(source_key='synthetic.provider-review-wake',kind='WAKE',origin='SELF_WAKE',entity_id='observer',scope='world',
                privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us())
        bind(r,transport,policy())
        queued=RuntimeEvent(event_type='USER_EVENT' if phase=='initial' else 'SELF_EVENT',trigger='INCOMING_EVENT' if phase=='initial' else 'SELF_TRIGGER',input=event,
            causes=(Cause(kind='CANONICAL_SELF',reference_id=r.identity_id),),due_at_us=r.clock.utc_now_us())
        if phase=='initial':qid=r.submit(queued)
        else:r.refresh_attention()  # The original due-commitment D collector supplies its own queue item.
        result=r.step()
        if phase=='review':qid=result['queue_id']
        assert result['queue_id']==qid and result['cycle'].relational_decision.response.decision=='DECLINE', (result['mode'],result['reason'],state,seen)
        assert state['calls']==1 and len(r.store.all('cognitive_requests'))==1
        if phase=='initial':assert seen[0]['frame']['relational_request']==event.relational_request.model_dump(mode='json')
        else:
            assert seen[0]['frame']['relational_terms']['request_id']=='normal-provider'
            assert result['cycle'].relational_decision.review_choice=='END'
            assert dict(r.store.one('commitments',cid))==old  # Only the original explicit materializer may adopt a change.
        assert 'SYNTHETIC_PRIVATE_PROVIDER_RATIONALE' not in result['cycle'].deliberation.raw_proposal_json
        if phase=='initial':assert r.submit(queued)==qid
        r.step();assert state['calls']==1
        assert not r.store.all('runtime_cognition_calls') and not r.store.all('actions') and not r.store.all('grants')
        assert len(r.store.all('commitments'))==(1 if phase=='review' else 0)
        print(json.dumps({'case':'original-runtime-provider-'+phase,'calls':state['calls'],'context_bytes':seen[0]['context_bytes'],
            'decision':result['cycle'].relational_decision.response.decision,'real_models':0}))


def test_current_acceptance_does_not_survive_withdrawal_of_the_actual_request(tmp_path):
    from nana_core.contracts import CoreError
    from nana_core.continuity.records import RecordService
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
    with fresh(tmp_path/'subject/self.db') as r:
        prepare(r);event=request(r,'withdrawn-before-materialization')
        cycle=r.subject.cognize(event,model=Specify('ACCEPT_REQUEST'),authority=r.authority,policy=policy())
        source=r.store.one('subject_events',cycle.event_id);memory=RecordService(r.store).support(source['record_id'])
        assert memory
        for mid in memory:MemoryService(r.store,r.authority).forget(mid,r.authority)
        with pytest.raises(CoreError,match='RELATIONAL_DECISION_UNAVAILABLE'):
            VoluntaryAccommodationService(r.store,r.authority).materialize(cycle.cycle_id,r.authority)
        assert not r.store.all('commitments') and not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize('reconsideration',['explicit','expiry'])
def test_deferred_review_survives_restart_and_ordinary_wake_until_reconsidered(tmp_path,reconsideration):
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService

    path=tmp_path/'subject/self.db'
    with fresh(path) as r:
        prepare(r)
        initial=request(r,'retain-deferred-review')
        review_at=r.clock.utc_now_us()+3_600_000_000
        initial=initial.model_copy(update={'relational_request':initial.relational_request.model_copy(update={'review_at_us':review_at})})
        cycle=r.subject.cognize(initial,model=Specify('ACCEPT_REQUEST'),authority=r.authority,policy=policy())
        service=VoluntaryAccommodationService(r.store,r.authority)
        cid=service.materialize(cycle.cycle_id,r.authority)
        saved=dict(r.store.one('commitments',cid));config,clock,identity=r.config,r.clock.source,r.identity_id
    clock.advance(3_600_000_000)
    with NanaRuntime(path,config,clock=clock) as r:
        due=SubjectInput(source_key='synthetic.defer-current-commitment',kind='WAKE',origin='SELF_WAKE',entity_id='observer',scope='world',
            privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us(),task_class='relational.accommodation.review',commitment_check_id=cid)
        deferred=r.subject.cognize(due,model=Specify('WAIT'),authority=r.authority,policy=policy())
        assert deferred.judgment.stance=='DEFER' and deferred.relational_decision.review_choice is None
        assert VoluntaryAccommodationService(r.store,r.authority).materialize(deferred.cycle_id,r.authority) is None
    clock.advance(3_600_000_000)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity
        ordinary=SubjectInput(source_key='synthetic.ordinary-wake-after-deferred',kind='WAKE',origin='SELF_WAKE',entity_id='observer',
            scope='world',privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us())
        ordinary_cycle=r.subject.run(ordinary)
        service=VoluntaryAccommodationService(r.store,r.authority)
        assert ordinary_cycle.relational_decision is None and service.materialize(ordinary_cycle.cycle_id,r.authority) is None
        assert ordinary_cycle.intention.slot_key!='commitment-review'
        assert dict(r.store.one('commitments',cid))==saved
        if reconsideration=='explicit':
            next_review=due.model_copy(update={'source_key':'synthetic.explicit-later-reconsideration','observed_at_us':r.clock.utc_now_us()})
            selected=r.subject.cognize(next_review,model=Specify('DECLINE_REQUEST'),authority=r.authority,policy=policy())
            assert selected.relational_decision.review_choice=='END'
            assert service.materialize(selected.cycle_id,r.authority)==cid
            assert r.store.one('commitments',cid)['state']=='CANCELLED'
    if reconsideration=='expiry':
        clock.advance(DAY-2*3_600_000_000)
        with NanaRuntime(path,config,clock=clock) as r:
            event=ordinary.model_copy(update={'source_key':'synthetic.wake-at-original-expiry','observed_at_us':r.clock.utc_now_us()})
            cycle=r.subject.run(event)
            assert cycle.relational_decision.review_choice=='END'
            assert VoluntaryAccommodationService(r.store,r.authority).materialize(cycle.cycle_id,r.authority)==cid
            assert r.store.one('commitments',cid)['state']=='CANCELLED' and not r.store.all('actions')


def test_deferred_review_blocks_delayed_acceptance_even_after_its_evidence_is_withdrawn(tmp_path):
    from nana_core.contracts import CoreError
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
    from nana_core.presence.contracts import HOUR
    from nana_core.presence.fixtures import memory

    path = tmp_path/'subject/self.db'
    with fresh(path) as r:
        prepare(r)
        initial = request(r, 'reconsider-before-application')
        initial = initial.model_copy(update={'relational_request': initial.relational_request.model_copy(
            update={'review_at_us': r.clock.utc_now_us()+HOUR})})
        accepted = r.subject.cognize(initial, model=Specify('ACCEPT_REQUEST'), authority=r.authority, policy=policy())
        service = VoluntaryAccommodationService(r.store, r.authority)
        cid = service.materialize(accepted.cycle_id, r.authority)
        original = dict(r.store.one('commitments', cid))
        clock, config, identity = r.clock.source, r.config, r.identity_id
    clock.advance(HOUR)
    with NanaRuntime(path, config, clock=clock) as r:
        service = VoluntaryAccommodationService(r.store, r.authority)
        due = SubjectInput(source_key='synthetic.review-ok-before-new-evidence', kind='WAKE', origin='SELF_WAKE',
            entity_id='observer', scope='world', privacy_class='PERSONAL', observed_at_us=r.clock.utc_now_us(),
            task_class='relational.accommodation.review', commitment_check_id=cid)
        earlier = r.subject.cognize(due, model=Specify('ACCEPT_REQUEST'), authority=r.authority, policy=policy())
        assert earlier.relational_decision.review_choice == 'CONTINUE'

        update = memory(r, 'clarify-reconsideration', 'SYNTHETIC The circumstances have changed and need clarification.',
                        source_kind='USER_STATEMENT')
        newer = due.model_copy(update={'source_key': 'synthetic.review-after-new-evidence', 'source_memory_ids': (update,)})
        considering = Specify('WAIT')
        deferred = r.subject.cognize(newer, model=considering, authority=r.authority, policy=policy())
        assert update in considering.frames[0]['source_memory_ids']
        assert deferred.relational_decision.review_choice is None
        assert service.materialize(deferred.cycle_id, r.authority) is None
        assert dict(r.store.one('commitments', cid)) == original

    with NanaRuntime(path, config, clock=clock) as r:
        assert r.identity_id == identity
        service = VoluntaryAccommodationService(r.store, r.authority)
        with pytest.raises(CoreError, match='STALE_VOLUNTARY_REVIEW'):
            service.materialize(earlier.cycle_id, r.authority)
        MemoryService(r.store, r.authority).forget(update, r.authority)
        assert r.store.one('continuity_records', deferred.record_id)['lifecycle'] == 'DELETED'
        assert service.records.current_support(earlier.record_id)
        with pytest.raises(CoreError, match='STALE_VOLUNTARY_REVIEW'):
            service.materialize(earlier.cycle_id, r.authority)
        assert dict(r.store.one('commitments', cid)) == original

        end = due.model_copy(update={'source_key': 'synthetic.review-fresh-end'})
        current = r.subject.cognize(end, model=Specify('DECLINE_REQUEST'), authority=r.authority, policy=policy())
        assert current.relational_decision.review_choice == 'END'
        assert service.materialize(current.cycle_id, r.authority) == cid
        assert service.materialize(current.cycle_id, r.authority) == cid
        assert r.store.one('commitments', cid)['state'] == 'CANCELLED'
        assert not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize('next_review', ['ordinary', 'capacity', 'expiry'])
def test_load_deferral_reoffers_a_review_at_capacity_or_expiry(tmp_path,next_review):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.relational.accommodation import VoluntaryAccommodationService
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.contracts import HOUR

    path = tmp_path/'subject/self.db'
    automatic = next_review != 'ordinary'
    with fresh(path) as r:
        prepare(r)
        initial = request(r, 'temporary-load-review')
        initial = initial.model_copy(update={'relational_request':initial.relational_request.model_copy(
            update={'review_at_us':r.clock.utc_now_us()+HOUR})})
        accepted = r.subject.cognize(initial,model=Specify('ACCEPT_REQUEST'),authority=r.authority,policy=policy())
        cid = VoluntaryAccommodationService(r.store,r.authority).materialize(accepted.cycle_id,r.authority)
        original = dict(r.store.one('commitments',cid))
        memory = MemoryService(r.store)
        pending = []
        # The accepted request already has a pending original intention.
        for i in range(5):
            cue = ConcernCue(cue_kind='DISCOVERY', motivation_source='CURIOSITY', topic_key=f'exploration-{i}',
                possible_behaviors=('EXPLORE',))
            evidence = memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.review-load',
                source_reference=str(i),source_kind='DIRECT_OBSERVATION'),text=cue.model_dump_json(),
                privacy_class='PERSONAL',observed_time_us=r.clock.utc_now_us()))
            mid = memory.add(MemoryCandidate(entity_id='observer',scope='world',memory_type=MemoryType.PROSPECTIVE,
                epistemic_kind='OBSERVATION',source_evidence_id=evidence,text=cue.model_dump_json(),
                predicate_key=f'concern.exploration-{i}'))
            cycle = r.subject.run(SubjectInput(source_key=f'synthetic.current-load.{i}',kind='WAKE',origin='SELF_WAKE',
                entity_id='observer',scope='world',privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us(),
                source_memory_ids=(mid,)))
            assert cycle.intention.kind=='EXPLORE' and cycle.intention_id, (i, cycle.judgment, cycle.intention)
            pending.append(cycle.intention_id)
        assert not social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).available
        clock, config, identity = r.clock.source, r.config, r.identity_id

    clock.advance(HOUR)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity
        wake = SubjectInput(source_key='synthetic.ordinary-wake-at-high-load',kind='WAKE',origin='SELF_WAKE',
            entity_id='observer',scope='world',privacy_class='PERSONAL',observed_at_us=r.clock.utc_now_us())
        review = r.step()['cycle'] if automatic else r.subject.run(wake)
        assert review.relational_decision.review_choice is None and review.judgment.stance=='DEFER'
        service = VoluntaryAccommodationService(r.store,r.authority)
        assert service.materialize(review.cycle_id,r.authority) is None
        assert dict(r.store.one('commitments',cid))==original
        if automatic:
            r.refresh_attention()
            still_busy = [step['cycle'] for step in r.drain(16) if step and step['cycle']]
            assert not any(cycle.relational_decision for cycle in still_busy)
        else:
            still_busy = r.subject.run(wake.model_copy(update={'source_key':'synthetic.another-wake-at-high-load'}))
            assert still_busy.relational_decision is None
        if next_review!='expiry':
            for intention_id in pending:
                r.subject.transition_intention(intention_id,expected_revision=1,state='DROPPED')
            assert social_appetite(r.store,scope='world',privacy_classes=('PERSONAL',)).available

    if next_review=='expiry':
        clock.advance(DAY-HOUR)
    with NanaRuntime(path,config,clock=clock) as r:
        assert r.identity_id==identity
        service = VoluntaryAccommodationService(r.store,r.authority)
        if automatic:
            r.refresh_attention()
            later = None
            # Materialize the offered decision before another wake can
            # reconsider the same commitment at this virtual instant.
            for _ in range(16):
                step = r.step()
                if step is None:
                    break
                cycle = step['cycle']
                if cycle and cycle.relational_decision:
                    assert r.store.one('runtime_queue',step['queue_id'])['event_type']=='GOAL_EVENT'
                    later = cycle
                    break
            assert later is not None, 'D did not offer the deferred review at its next condition'
        else:
            later = r.subject.run(wake.model_copy(update={'source_key':'synthetic.ordinary-wake-after-load'}))
        assert later.relational_decision.review_choice==('END' if next_review=='expiry' else 'CONTINUE')
        assert service.materialize(later.cycle_id,r.authority)==cid
        assert r.store.one('commitments',cid)['state']==('CANCELLED' if next_review=='expiry' else 'ACTIVE')
        if next_review=='expiry':
            assert not any(step['cycle'] and step['cycle'].relational_decision for step in r.drain(16))
        assert not r.store.all('actions') and not r.store.all('cognitive_requests')
