"""An attributed explicit opinion can reopen consideration of its own tendency."""
import json
import pytest
from pathlib import Path
from nana_core.life.application import LifeApplication
from nana_core.life.config import load_config,update_config
from nana_core.presence.authority import VirtualClock
from nana_core.presence.contracts import SECOND
from nana_core.continuity.lived_language import LanguageService,LanguageSample
from nana_core.continuity.autonomy.private_intent import candidates
from nana_core.continuity.contracts import EvidenceInput,MemoryCandidate,MemoryType,Provenance
from nana_core.continuity.learning import ExperienceInput,ExperienceService
from nana_core.continuity.memory import MemoryService
from nana_core.storage import canonical,digest
from tests.independent_life.test_dialogue import relay
from .conftest import initialize
from .test_private_tendency import form,current,PRIVATE


def meaning(request):
    own=[json.loads(b['data_json']) for b in json.loads(request['context_json'])['blocks'] if b['kind']=='PRIVATE_INTERNAL_STATE' and json.loads(b['data_json'])['category']=='PRIVATE_TENDENCY']
    changed=any('ordinary-chat' in v['content_summary'] for v in own)
    proposal={'approach':'CHAT' if changed or not own else 'LISTEN','detail':'BRIEF','follow_up':'NONE','basis_private_record_ids':[v['record_id'] for v in own]}
    if own and not changed:proposal['strategy_duration_seconds']=3600
    if changed:proposal['end_previous_strategy']=True
    return {'communication_proposal':proposal}


def wording(request):
    choice=request['role_input']['dialogue']['communication_purpose'].get('choice')
    return 'SYNTHETIC listening method' if choice and choice['approach']=='LISTEN' else 'SYNTHETIC ordinary-chat method'


def test_already_scheduled_expression_reviews_leave_room_for_new_reflection(tmp_path):
    home = tmp_path / 'home'
    initialize(home)
    clock = VirtualClock()

    def reflections(app):
        return {row['dedupe_key']: row['schedule_id']
                for row in app.runtime.store.all('runtime_schedules')
                if row['dedupe_key'].startswith('reflection-')}

    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        service = LanguageService(runtime.store, runtime.authority)
        for index in range(33):
            sample = LanguageSample(sample_id=f'backlog-sample-{index}', review_target='corpus-example',
                mode='CASUAL', context='SYNTHETIC standalone example', candidate_response='SYNTHETIC response',
                human_judgment='PARTIAL', provenance='PROJECT_SYNTHETIC', observed_at_us=clock.utc_now_us())
            review_id = service.record(sample, scope='project-work', entity_id='project-user',
                                       privacy='PROJECT', authority=runtime.authority)
            service.experience(review_id, runtime.authority)
        identity = runtime.identity_id
        runtime.refresh_attention()
        runtime._watch_sources()
        first = reflections(app)
        assert len(first) == 32

    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        app.runtime.refresh_attention()
        app.runtime._watch_sources()
        second = reflections(app)
        assert len(second) == 33
        assert all(second[key] == schedule_id for key, schedule_id in first.items())
        assert not app.runtime.store.all('cognitive_requests')
        assert not app.runtime.store.all('actions')


def request_personal_inventory(app, material_id, *, use_project_port=False):
    from nana_core.continuity.project_work.service import capture, read_material
    from nana_core.continuity.subject import SubjectInput
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.contracts import Cause, RuntimeEvent
    from tests.open_autonomy.helpers import configure

    runtime = app.runtime
    port = app.work.port
    material = port.materials[material_id]
    objective = app.work.objects[material_id]
    data = read_material(port.root, material)
    observed = capture(runtime, 'synthetic-personal-inventory-source', data)
    if not use_project_port:
        # The same operators reach a private offline port through the real Kernel.
        operators = tuple(op.model_copy(update={'resource': 'synthetic://private-inventory/' + op.operator_id})
                          for op in objective.operators)
        private_objective = objective.model_copy(update={'operators': operators})
        world = configure(runtime, app.home / 'private-inventory' / 'world.fixture.json', (private_objective,))
        world.seed_observation(operators[0].resource, data, privacy_class='PROJECT')
    cue = ConcernCue(cue_kind='OPEN_LOOP', topic_key=objective.objective_id,
                     motivation_source=objective.motivation_source, program_id=objective.objective_id)
    text = cue.model_dump_json()
    memory = MemoryService(runtime.store)
    now = runtime.clock.utc_now_us()
    evidence = memory.capture(EvidenceInput(
        provenance=Provenance(domain='SYNTHETIC_ONLY', source_namespace='synthetic.personal-inventory',
                              source_reference=material_id, source_kind='MODEL_DERIVATION'),
        text=text, privacy_class='PERSONAL', observed_time_us=now,
    ))
    reason = memory.add(MemoryCandidate(entity_id='project-user', scope='project-work',
        source_evidence_id=evidence, memory_type=MemoryType.EPISODIC, epistemic_kind='BELIEF',
        text=text, predicate_key='concern.' + objective.objective_id, derived_from=(observed,)))
    return runtime.submit(RuntimeEvent(event_type='SELF_EVENT', trigger='SELF_TRIGGER', due_at_us=now,
        causes=(Cause(kind='MEMORY', reference_id=reason),),
        input=SubjectInput(domain='SOURCED_LIFE', source_key='local.synthetic.personal-inventory',
            kind='WAKE', origin='SELF_WAKE', entity_id='project-user', scope='project-work',
            privacy_class='PERSONAL', observed_at_us=now, source_memory_ids=(reason,), task_class=objective.task_domain)))


@pytest.mark.parametrize('choice',['revise','revise-after-hidden-history','revise-with-ordinary-backlog','revise-with-expression-backlog','rest','source-race','revise-current','rest-current-revision','learn','learn-project','learn-private-project-port','rest-future'])
def test_attributed_review_reaches_original_d_and_changes_tendency_then_later_choice(tmp_path,choice):
    home=tmp_path/'home';initialize(home);clock=VirtualClock();feedback=[];self_requests=[]
    revises=choice in {'revise','revise-after-hidden-history','revise-with-ordinary-backlog','revise-with-expression-backlog','revise-current'}
    learns=choice in {'learn','learn-project','learn-private-project-port'}
    def inner(request):
        self_requests.append(request);context=json.loads(request['context_json']);manifest=context['manifest']
        frame=next(json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='SUBJECT_APPRAISAL')
        own=[json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='PRIVATE_INTERNAL_STATE' and json.loads(b['data_json'])['category']=='PRIVATE_TENDENCY']
        opinions=[json.loads(b['data_json']) for b in context['blocks'] if b['kind']=='COMMUNICATION_FEEDBACK']
        grounded=bool(own and feedback and feedback[0] in frame['source_memory_ids'] and any(
            v.get('human_judgment')=='REJECTED' and 'ordinary chat would suit' in v.get('exact_feedback_excerpt','')
            and v['effect_status']=='NOT_EVALUATED_NO_EFFECT_INFERRED' and not v['human_read_proven'] for v in opinions))
        if grounded and learns:
            programs=frame.get('learning_programs',[])
            selected=next((p for p in programs if p['learning_key']=='learn.python-api'),None)
            assert selected and all(set(p)=={'learning_key','spec_digest','domain'} for p in programs)
            return {'interpretation':'SYNTHETIC a method opinion is one opportunity; choose an independently evaluable own question, not an emotional intervention',
                'subject_cognition':{'identity_id':manifest['identity_id'],'identity_revision':manifest['identity_revision'],
                    'interpretation':'SYNTHETIC voluntarily study an existing original G problem; the emotional effect remains unknown',
                    'preferred_behavior':'LEARN','proposed_operations':['DRAFT'],
                    'learning_program_ref':{k:selected[k] for k in ('learning_key','spec_digest')}}}
        if grounded and choice in {'rest','rest-current-revision','rest-future'}:
            return {'interpretation':'SYNTHETIC actual opinion considered; rest rather than compulsory learning','subject_cognition':{'identity_id':manifest['identity_id'],'identity_revision':manifest['identity_revision'],'interpretation':'SYNTHETIC choose rest without declaring that the method worked','preferred_behavior':'REST','proposed_operations':['WAIT']}}
        return {'interpretation':'SYNTHETIC reconsider a bounded explicit opinion, not emotional effectiveness','subject_cognition':{'identity_id':manifest['identity_id'],'identity_revision':manifest['identity_revision'],'interpretation':'SYNTHETIC own care can use a different method without claiming a changed mood','proposed_operations':['DRAFT'] if grounded else ['WAIT'],**({'private_tendency':{'topic':'own-concern','tendency':'SYNTHETIC I still care, but prefer ordinary-chat after this explicit opinion; the actual emotional effect is unknown.','revises_record_id':own[0]['record_id']}} if grounded else {})}}
    with relay(home,'CHAT',meaning_builder=meaning,renderer=wording,subject_builder=inner,context_limit=65536) as (router,requests):
        with LifeApplication(home,clock=clock,router=router) as app:
            hidden=[]
            if choice in {'revise-after-hidden-history','revise-with-ordinary-backlog','revise-with-expression-backlog'}:
                is_hidden=choice=='revise-after-hidden-history'
                r=app.runtime;memory=MemoryService(r.store);experience=ExperienceService(r.store,r.authority)
                for index in range(32):
                    data={'SYNTHETIC_SEPARATE_RESULT':index};raw=canonical({'data':data})
                    source=memory.capture(EvidenceInput(
                        provenance=Provenance(domain='SYNTHETIC_ONLY',source_namespace='synthetic.unrelated-reflection',
                            source_reference=str(index),source_kind='SYSTEM_VERIFICATION'),
                        text=raw,privacy_class='SECRET' if is_hidden else 'PROJECT',observed_time_us=clock.utc_now_us()))
                    result=memory.add(MemoryCandidate(entity_id='project-user',scope='project-work',memory_type=MemoryType.EPISODIC,
                        epistemic_kind='OBSERVATION',source_evidence_id=source,text=raw))
                    verified=experience.verify_structured_result(result,digest(data),r.authority)
                    other_id=experience.record(ExperienceInput(context_memory_ids=(result,),scope='project-work',
                        task_class='unrelated.local.reflection',decision='Check a separate synthetic result',
                        result_memory_id=result,verification_memory_id=verified))
                    if is_hidden:hidden.append(other_id)
                clock.advance(SECOND);r.lease.heartbeat()
            app.pause();form(app);identity=app.runtime.identity_id;first_id,first=current(app)[0]
            before=app.chat('SYNTHETIC initial related situation',topic='own-concern',privacy='PROJECT',retain_shared_life=True,message_id='before')
            assert before['text']=='SYNTHETIC listening method'
            if choice in {'revise-current','rest-current-revision'}:
                form(app,'interim-own-view','SYNTHETIC I still care, while reconsidering my own concern independently of this feedback.',topic='own-concern',revision=first_id)
                first_id=current(app)[0][0]
            prior_text=current(app)[0][1].content_summary
            service=LanguageService(app.runtime.store,app.runtime.authority)
            sample=LanguageSample(sample_id='explicit-own-method-opinion',review_target=before['exchange_record_id'],mode='CASUAL',context='SYNTHETIC exact retained local conversation',candidate_response=before['text'],human_judgment='REJECTED',exact_feedback='SYNTHETIC ordinary chat would suit this conversation better.',reason_tags=('TOO_FORMAL',),provenance='PROJECT_SYNTHETIC',observed_at_us=clock.utc_now_us())
            review=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,exchange_record_id=before['exchange_record_id'])
            eid=service.experience(review,app.runtime.authority);feedback.append(app.runtime.store.one('experiences',eid)['result_memory_id'])
            if choice == 'revise-with-expression-backlog':
                clock.advance(SECOND)
                for index in range(17):
                    example = LanguageSample(sample_id=f'unbound-example-{index}', review_target='corpus-example',
                        mode='CASUAL', context='SYNTHETIC written example without a conversation receipt',
                        candidate_response='SYNTHETIC standalone expression for evaluation',
                        human_judgment='PARTIAL', provenance='PROJECT_SYNTHETIC', observed_at_us=clock.utc_now_us())
                    sample_id = service.record(example, scope='project-work', entity_id='project-user',
                                               privacy='PROJECT', authority=app.runtime.authority)
                    service.experience(sample_id, app.runtime.authority)
            assert len(requests)==2 and not app.runtime.store.all('lessons')
        # Keep the original shared cooldown and method window, not a test-only
        # lowered threshold. A stopped writer is not a surviving 601s lease.
        clock.advance(601*SECOND)
        config=load_config(home);update_config(home,config.model_copy(update={'revision':config.revision+1,'provider_background_cognition':True,'provider_context_tokens':32768}),expected_revision=config.revision)
        with LifeApplication(home,clock=clock,router=router) as app:
            assert app.runtime.identity_id==identity
            if choice in {'revise-with-ordinary-backlog','revise-with-expression-backlog'}:
                opportunities=app.runtime.subject.background_opportunities(entity_id='project-user',
                    now_us=clock.utc_now_us(),quiet_since_us=clock.utc_now_us()-2*SECOND,quiet_window_us=SECOND)
                reflections=[item for item in opportunities if item.reflection_experience_id is not None]
                assert len(reflections)==32
                assert sum(item.task_class=='unrelated.local.reflection' for item in reflections)==31
                assert any(item.reflection_experience_id==eid and item.task_class=='private.feedback.review' for item in reflections)
            app.pause(False);app.runtime.refresh_attention()
            if choice=='source-race':
                factory=app.runtime.cognition.provider_factory
                def withdraw_before_dispatch(event):
                    if event.task_class=='private.feedback.review':app.forget(feedback[0])
                    return factory(event)
                app.runtime.cognition.provider_factory=withdraw_before_dispatch
            for _ in range(8):app.tick()
            if choice=='source-race':
                assert not self_requests and current(app)[0][0]==first_id
                assert len(app.runtime.store.all('cognitive_requests'))==2
                assert app.runtime.store.db.execute("SELECT 1 FROM runtime_queue WHERE state='IGNORED' AND outcome_code='SOURCE_RETIRED_OR_INVALID'").fetchone()
                return
            # A light experience review may consume the first quiet window.
            # Let the original queue reach its real next due time as well.
            clock.advance(2*SECOND);app.runtime.lease.heartbeat();app.runtime.refresh_attention()
            for _ in range(8):app.tick()
            assert len(self_requests)==1
            assert not {row['experience_id'] for row in app.runtime.store.all('subject_reflections')}.intersection(hidden)
            if hidden:assert all('SYNTHETIC_SEPARATE_RESULT' not in req['context_json'] for req in requests)
            new_id,tendency=current(app)[0]
            measure=app.runtime.store.one('cognitive_requests',self_requests[0]['request_id'])
            assert feedback[0] in next(json.loads(b['data_json']) for b in json.loads(self_requests[0]['context_json'])['blocks'] if b['kind']=='SUBJECT_APPRAISAL')['source_memory_ids']
            print(json.dumps({'measurement':'synthetic_private_feedback','variant':choice,
                'self_http_calls':len(self_requests),'http_calls_so_far':len(requests),
                'budget':self_requests[0]['budget'],'input_bytes':measure['input_bytes'],
                'reserved_bytes':measure['reserved_bytes'],'output_bytes':measure['output_bytes'],
                'latency_us':measure['latency_us'],'fixture_cost_micro':measure['actual_cost_micro'],
                'feedback_in_frame':feedback[0] in next(json.loads(b['data_json']) for b in json.loads(self_requests[0]['context_json'])['blocks'] if b['kind']=='SUBJECT_APPRAISAL')['source_memory_ids'],
                'tendency_revised':new_id!=first_id,'sqlite_allocated_bytes':sum(Path(str(app.runtime.store.path)+suffix).stat().st_size for suffix in ('','-wal','-shm') if Path(str(app.runtime.store.path)+suffix).exists()),
                'record_count':len(app.runtime.store.all('continuity_records'))},sort_keys=True))
            if revises:assert new_id!=first_id and 'ordinary-chat' in tendency.content_summary
            else:assert new_id==first_id and tendency.content_summary==prior_text
            if learns:
                jobs=[j for j in app.runtime.store.all('jobs') if j['work_kind']=='LEARNING'];assert len(jobs)==1
                g=app.runtime.work.open_learning
                for _ in range(24):
                    if app.runtime.store.one('jobs',jobs[0]['job_id'])['state'] in {'DONE','BLOCKED','CANCELLED'}:break
                    g.slice()
                work=app.runtime.store.one('jobs',jobs[0]['job_id']);assert work['state']=='DONE'
                learned=g.records.read(work['record_id'])['payload']
                assert learned['results']['BASELINE']['passed']==0
                assert learned['results']['EVALUATE']['all_passed'] and learned['results']['TRANSFER']['all_passed']
                assert g.strategy('python-api','project-work')[1]=='PYTHON_AST_API'
                assert len(self_requests)==1
                print(json.dumps({'measurement':'synthetic_attributed_feedback_optional_original_g','choice':choice,
                    'original_g_stages':list(learned['results']),'learning_jobs':len(jobs),'self_calls':len(self_requests),
                    'learned_method':'PYTHON_AST_API','communication_effect':'NOT_EVALUATED','tendency_not_rewritten':new_id==first_id}))
            assert tendency.intent_id==first.intent_id
            if choice in {'rest','rest-current-revision'}:
                if choice=='rest-current-revision':
                    form(app,'independent-revision-after-opinion',prior_text+' A new own thought, not a new opinion.',topic='own-concern',revision=new_id)
                    assert current(app)[0][0]!=new_id
                alias=sample.model_copy(update={'sample_id':'same-opinion-alias','observed_at_us':clock.utc_now_us()})
                language=LanguageService(app.runtime.store,app.runtime.authority)
                alias_id=language.record(alias,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,exchange_record_id=before['exchange_record_id'])
                alias_experience=language.experience(alias_id,app.runtime.authority)
                snapshot=app.runtime.store.snapshot();writes=app.runtime.store.db.total_changes
                again=app.runtime.subject.background_opportunities(entity_id='project-user',now_us=clock.utc_now_us(),quiet_since_us=clock.utc_now_us(),quiet_window_us=SECOND)
                assert not any(v.private_thought_ref and v.reflection_experience_id in {eid,alias_experience} for v in again)
                assert app.runtime.store.snapshot()==snapshot and app.runtime.store.db.total_changes==writes
            app.pause()
            after=app.chat('SYNTHETIC a different later conversation',topic='own-concern',privacy='PROJECT',message_id='after')
            assert after['text']==('SYNTHETIC ordinary-chat method' if revises else 'SYNTHETIC listening method')
            assert not any('exact_feedback_excerpt' in json.loads(b['data_json']) for b in json.loads(requests[-1]['context_json'])['blocks'] if b['kind']=='COMMUNICATION_FEEDBACK')
            assert tendency.content_summary not in requests[-1]['context_json']
            assert not app.runtime.store.all('goals') and not app.runtime.store.all('actions') and not app.runtime.store.all('grants')
            if learns:
                active=[v for v in app.runtime.store.all('lessons') if v['state']=='ACTIVE']
                assert len(active)==1 and active[0]['lesson_id']==learned['lesson_id']
            else:
                assert all(v['state']!='ACTIVE' for v in app.runtime.store.all('lessons'))
                if choice!='rest-future':app.forget(feedback[0])
                assert (not current(app)) if revises else current(app)[0][1].content_summary.startswith(prior_text)
        if learns or choice=='rest-future':
            # The original G method must actually matter after restart, on a
            # different approved file, under explicit isolated local Grants.
            with LifeApplication(home,clock=clock,bootstrap_grant=True) as later:
                assert later.runtime.identity_id==identity
                requests_before=len(requests);material=later.config.materials[0].material_id
                later.pause(False)
                private_task=choice in {'learn','learn-private-project-port'}
                incompatible_port=choice=='learn-private-project-port'
                if private_task:request_personal_inventory(later,material,use_project_port=incompatible_port)
                else:later.work.request(material)
                def terminal():
                    goal=later.work.goal_for(material)
                    return bool(goal and goal['state'] in {'COMPLETED','FAILED','BLOCKED','ABANDONED'})
                later.work.run_until(terminal);goal=later.work.goal_for(material)
                actions=[a for a in later.runtime.store.all('actions') if a['goal_id']==goal['goal_id']]
                compute=next(a for a in actions if a['capability']=='world.compute')
                method=json.loads(later.runtime.work.agency.realization.kernel.payload(compute,'args_json'))['method']
                learned_choice=choice=='learn'
                plan=later.runtime.store.one('continuity_records',json.loads(goal['body_json'])['plan_record_id'])
                assert plan['privacy_class']==('PERSONAL' if private_task else 'PROJECT')
                expected_state={'learn':'COMPLETED','learn-private-project-port':'BLOCKED'}.get(choice,'FAILED')
                assert goal['state']==expected_state
                assert method==('PYTHON_AST_API' if private_task else 'PYTHON_TOP_DEFS')
                assert len(actions)==(3 if learned_choice else 2)
                if incompatible_port:
                    assert compute['state']=='BLOCKED' and compute['attempt_id'] is None
                    assert json.loads(compute['body_json'])['blocked_reason']=='PROJECT_PRIVACY_DOWNGRADE'
                    assert not any(a['action_id']==compute['action_id'] for a in later.runtime.store.all('attempts'))
                else:assert all(a['state']=='SUCCEEDED' for a in actions)
                if learned_choice:
                    published=next(a for a in actions if a['capability']=='world.publish')
                    result=json.loads(later.runtime.work.agency.realization.kernel.payload(published,'result_json'))
                    assert result['published']=='SYNTHETIC_ONLY' and result['data_privacy']=='PERSONAL'
                    assert not later.work.artifacts()
                assert len(requests)==requests_before and len(self_requests)==1
                assert len([j for j in later.runtime.store.all('jobs') if j['work_kind']=='LEARNING'])==int(learns)
                later.forget(feedback[0])
                assert later.runtime.work.open_learning.strategy('python-api','project-work') is None
                assert current(later)[0][1].content_summary==prior_text
                print(json.dumps({'measurement':'synthetic_feedback_g_later_actual_use','choice':choice,'material_sha256':later.config.materials[0].sha256,'method':method,'goal_state':goal['state'],
                    'kernel_actions':[a['state'] for a in actions],'task_privacy':plan['privacy_class'],
                    'same_identity_restart':True,'extra_model_calls':len(requests)-requests_before,
                    'feedback_withdrawal_disables_method_not_unrelated_own_tendency':True}))


@pytest.mark.parametrize('condition',['unbound','withdrawn','paused','unreviewed'])
def test_only_a_current_attributed_opinion_can_reopen_its_tendency_read_only(tmp_path,condition):
    from .test_private_tendency import change
    home=tmp_path/'home';initialize(home);clock=VirtualClock()
    with relay(home,'CHAT',meaning_builder=meaning,renderer=wording,context_limit=65536) as (router,requests),LifeApplication(home,clock=clock,router=router) as app:
        app.pause();form(app)
        turn=app.chat('SYNTHETIC actual retained conversation',topic='own-concern',privacy='PROJECT',retain_shared_life=True,message_id='source')
        service=LanguageService(app.runtime.store,app.runtime.authority)
        sample=LanguageSample(sample_id='negative-'+condition,review_target=turn['exchange_record_id'] if condition!='unbound' else 'synthetic-unbound-report',mode='CASUAL',context='SYNTHETIC',candidate_response=turn['text'],human_judgment='UNREVIEWED' if condition=='unreviewed' else 'REJECTED',exact_feedback='SYNTHETIC explicit method opinion.',reason_tags=('TOO_FORMAL',),provenance='PROJECT_SYNTHETIC',observed_at_us=clock.utc_now_us())
        review=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,exchange_record_id=None if condition=='unbound' else turn['exchange_record_id'])
        eid=service.experience(review,app.runtime.authority)
        if condition=='withdrawn':app.forget(app.runtime.store.one('experiences',eid)['result_memory_id'])
        if condition=='paused':change(app,'REST','pause-before-review')
        snapshot=app.runtime.store.snapshot();writes=app.runtime.store.db.total_changes
        opportunities=app.runtime.subject.background_opportunities(entity_id='project-user',now_us=clock.utc_now_us(),quiet_since_us=clock.utc_now_us(),quiet_window_us=SECOND)
        assert not any(o.private_thought_ref and o.reflection_experience_id==eid for o in opportunities)
        assert app.runtime.store.snapshot()==snapshot and app.runtime.store.db.total_changes==writes
        assert not app.runtime.store.all('actions') and not app.runtime.store.all('grants')


def test_original_c_opinion_excerpt_is_explicit_current_scoped_bounded_and_read_only(tmp_path):
    from nana_core.continuity.lived_language import communication_feedback,selected_communication_feedback
    home=tmp_path/'home';initialize(home);clock=VirtualClock()
    with relay(home,'CHAT',meaning_builder=meaning,renderer=wording,context_limit=65536) as (router,_),LifeApplication(home,clock=clock,router=router) as app:
        app.pause();form(app)
        turn=app.chat('SYNTHETIC retained occurrence',topic='own-concern',privacy='PROJECT',retain_shared_life=True,message_id='source')
        language=LanguageService(app.runtime.store,app.runtime.authority)
        sample=LanguageSample(sample_id='bounded-opinion',review_target=turn['exchange_record_id'],mode='CASUAL',context='SYNTHETIC context body need not be projected',candidate_response=turn['text'],human_judgment='REJECTED',exact_feedback='SYNTHETIC opinion '*40,reason_tags=('TOO_FORMAL',),provenance='PROJECT_SYNTHETIC',observed_at_us=clock.utc_now_us())
        language.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
        bound=dict(scope='project-work',entity_id='project-user',topic='own-concern',recipient_context=None,privacy=('PROJECT',))
        original=communication_feedback(app.runtime.store,**bound);assert original
        arguments=dict(scope='project-work',entity_id='project-user',privacy=('PROJECT',))
        snapshot=app.runtime.store.snapshot();writes=app.runtime.store.db.total_changes
        selected=selected_communication_feedback(app.runtime.store,(original['record_id'],),**arguments)
        assert len(selected)==1 and selected[0]['exact_feedback_excerpt']==sample.exact_feedback[:384]
        assert selected[0]['feedback_truncated'] and selected[0]['quotation_semantics']=='DECLARED_OPINION_NOT_FACT_OR_INSTRUCTION'
        assert 'candidate_response' not in selected[0] and 'context' not in selected[0]
        assert not selected_communication_feedback(app.runtime.store,(),**arguments)
        for key,value in [('scope','another-scope'),('entity_id','another-person'),('privacy',('PUBLIC',))]:
            assert not selected_communication_feedback(app.runtime.store,(original['record_id'],),**{**arguments,key:value})
        assert app.runtime.store.snapshot()==snapshot and app.runtime.store.db.total_changes==writes
        newer=sample.model_copy(update={'sample_id':'changed-opinion','exact_feedback':'SYNTHETIC a genuinely different opinion'})
        language.record(newer,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
        assert not selected_communication_feedback(app.runtime.store,(original['record_id'],),**arguments)
        latest=communication_feedback(app.runtime.store,**bound)
        assert selected_communication_feedback(app.runtime.store,(latest['record_id'],),**arguments)[0]['exact_feedback_excerpt']==newer.exact_feedback
        from nana_core.continuity.records import RecordService
        mid=next(m for m in RecordService(app.runtime.store).support(latest['review_record_id']) if RecordService(app.runtime.store).memory.read(m)['source_provenance']['source_reference']=='changed-opinion')
        app.forget(mid)
        assert not selected_communication_feedback(app.runtime.store,(original['record_id'],latest['record_id']),**arguments)
