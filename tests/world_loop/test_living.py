import json
import pytest
from nana_core.contracts import GrantSpec,CoreError
from nana_core.storage import canonical,digest
from nana_core.continuity.open_agency.service import OpenGoalPolicy
from nana_core.continuity.autonomy.fixture_effects import OfflineEffectPort
from nana_core.continuity.autonomy.governance import GovernanceController
from nana_core.continuity.world_loop.harness import provider_harness
from nana_core.continuity.world_loop.extension import SelfExtensionWork
from nana_core.continuity.memory import MemoryService
from .helpers import *

def configure(r,tmp_path,transport,resources,*,grant=True):
    p=OfflineEffectPort(r.identity_id,tmp_path/'world'/'state.fixture.json')
    GovernanceController(r.store,r.authority).initialize(r.authority)
    r.work.configure_open_agency(OpenGoalPolicy((),dynamic_resources=resources),p)
    r.work.configure_world(transport,policy(),resources=resources,skill_development=SelfExtensionWork(r))
    p.code_skills=r.work.world.skills.codes
    if not grant:
        return p
    kernel=r.work.agency.realization.kernel;now=r.clock.utc_now_us()
    kernel.grant(GrantSpec(capabilities=tuple(kernel.capabilities)+(kernel.verify_capability,),resources=resources,not_before_us=now,expires_at_us=now+48*HOUR),r.authority)
    kernel.set_budgets({'write_attempts':100,'external_requests':500,'cost_micro_units':500},r.authority)
    return p

def test_dynamic_sourced_goals_and_two_self_detected_skill_kinds(tmp_path):
    resources=tuple('synthetic://'+name+suffix for name in ('numbers','words','arrange') for suffix in ('','/compute','/report'))
    with fresh(tmp_path/'s'/'self.db') as r,provider_harness() as (transport,metrics):
        p=configure(r,tmp_path,transport,resources)
        from nana_core.continuity.world_loop.ports import CognitionPlannerPort
        r.work.agency.policy.planner=CognitionPlannerPort(r.work.world.cognition)
        for name,method,data,expected in [('numbers','NUMERIC_SUM',[1.5,2],3.5),('words','CASEFOLD','HELLO','hello'),('arrange','SORT',[3,1,2],[1,2,3])]:
            resource='synthetic://'+name;p.seed_observation(resource,data)
            mid=capture(r,name,{'opportunities':[{'topic':name,'resource':resource,'method':method,'expected':expected,'value':'HIGH','domain':name,'motive':'CREATIVE_INTEREST'}]})
            r.work.world.observe(mid)
        for _ in range(120):r.clock.source.advance(SECOND);r.step()
        assert len(r.store.all('goals'))==3
        assert all(g['state']=='COMPLETED' for g in r.store.all('goals'))
        assert r.work.agency.policy.objectives and metrics['calls']>=1
        for task in ('TEXT_CLEAN','TOKEN_ANALYSIS'):
            mid=capture(r,task,{'opportunities':[{'topic':task.lower().replace('_','-'),'value':'HIGH','skill_task':task}]});r.work.world.observe(mid)
        for _ in range(100):r.clock.source.advance(SECOND);r.step()
        active=dict(r.work.world.skills.active());assert set(active)=={'TEXT_CLEAN','TOKEN_ANALYSIS'}
        for task,rid in active.items():
            service=r.work.world.skills.codes;body=service.require_current(rid)
            assert body['spec']['revision']==2 and body['tests']['isolation']=='BWRAP_NAMESPACES_READONLY_NO_NETWORK'
        assert len([x for x in r.store.all('continuity_records') if x['record_kind']=='CODE_SKILL'])>=8
        assert not r.store.db.execute('PRAGMA foreign_key_check').fetchall()

def test_source_backed_world_revision_replans_without_reusing_old_observation(tmp_path):
    from nana_core.continuity.world_loop.world import SourcedClaim
    resources=('synthetic://numbers','synthetic://numbers/compute','synthetic://numbers/report')
    with fresh(tmp_path/'s'/'self.db') as r,provider_harness() as (transport,metrics):
        p=configure(r,tmp_path,transport,resources);p.seed_observation(resources[0],[1.5,2])
        mid=capture(r,'start',{'opportunities':[{'topic':'numbers','resource':resources[0],'method':'NUMERIC_SUM','expected':3.5,'value':'HIGH','domain':'numbers','motive':'CURIOSITY'}]});r.work.world.observe(mid)
        for _ in range(24):
            r.clock.source.advance(SECOND);r.step()
            job=r.store.db.execute("SELECT * FROM jobs WHERE work_kind='GOAL'").fetchone()
            if job and job['cursor']==1:break
        assert job and job['cursor']==1;oldplan=job['record_id'];goal=r.store.all('goals')[0]
        r.clock.source.advance(SECOND);p.seed_observation(resources[0],[1,2.5])
        fact=capture(r,'world-change',{'world_claim':SourcedClaim(entity_id='device',predicate='input.revision',value='new observed values',kind='RAW_OBSERVATION',valid_from_us=r.clock.utc_now_us(),related_resources=(resources[0],)).model_dump(mode='json')});r.work.world.observe(fact)
        for _ in range(50):r.clock.source.advance(SECOND);r.step()
        goal=r.store.one('goals',goal['goal_id']);assert goal['state']=='COMPLETED'
        current=json.loads(goal['body_json'])['plan_record_id'];assert current!=oldplan
        outputs=r.work.agency._outputs(goal['goal_id']);observations=[o for o in outputs if o.get('plan_record_id')==current and o['operator_id']=='inspect']
        assert observations and json.loads(MemoryService(r.store).read(observations[0]['memory_id'])['text'])['data']==[1,2.5]


def test_transient_revisit_independent_interest_expiry_and_source_erasure(tmp_path):
    from nana_core.continuity.world_loop.cognition import CognitionSession,StructuredProposal,InterestProposal
    from nana_core.continuity.world_loop.attention import ConcernService
    from nana_core.presence.authority import VirtualClock
    clock=VirtualClock();path=tmp_path/'s'/'self.db'
    def propose(request):
        return StructuredProposal(interpretation='A sourced unresolved question, no goal or authority',source_refs=request.source_context_refs,interests=(InterestProposal(topic='question',motivation_source='UNRESOLVED_QUESTION',source_memory_ids=(request.source_context_refs[0],),interpretation='Worth watching',possible_behaviors=('WATCH',)),))
    with fresh(path,clock) as r,provider_harness(proposer=propose) as (transport,metrics):
        session=CognitionSession(r,transport,policy());concerns=ConcernService(r,resources=('synthetic://watch',))
        first=capture(r,'question-one',{'data':'First independent observation'})
        outcome=session.execute(session.prepare('question-one','INTERPRET',(first,)))
        cid=concerns.offer(outcome['record_id'])[0]
        assert concerns.offer(outcome['record_id'])==()  # replay is not independent support
        assert r.store.one('open_concerns',cid)['state']=='TRANSIENT'
        assert concerns.opportunity() is None
        assert r.store.one('open_concerns',cid)['next_review_us']>clock.utc_now_us()
        second=capture(r,'question-two',{'data':'Second independent observation'})
        outcome=session.execute(session.prepare('question-two','INTERPRET',(second,)))
        assert concerns.offer(outcome['record_id'])==(cid,)
        assert r.store.one('open_concerns',cid)['state']=='INTEREST'
        assert concerns.opportunity().input.origin=='SELF_WAKE'
        assert not r.store.all('goals') and not r.store.all('subject_goal_candidates')
        MemoryService(r.store,r.authority).forget(first,r.authority)
        assert concerns.view()==()  # no stale independent projection after erasure
    # A fresh surviving concern can expire across a true Store close/reopen.
    # Use a different topic in a fresh sourced response, never edit history or
    # revive the old topic whose support was deleted.
    def transport_proposer(req):
        return StructuredProposal(interpretation='New question',source_refs=req.source_context_refs,interests=(InterestProposal(topic='expires',motivation_source='UNRESOLVED_QUESTION',source_memory_ids=(req.source_context_refs[0],),interpretation='Transient question'),))
    with fresh(path,clock) as r,provider_harness(proposer=transport_proposer) as (transport,metrics):
        source=capture(r,'expires',{'data':'Transient public input'})
        session=CognitionSession(r,transport,policy());out=session.execute(session.prepare('expires','INTERPRET',(source,)))
        cid=ConcernService(r,resources=('synthetic://watch',)).offer(out['record_id'])[0]
    clock.advance(3*24*HOUR+SECOND)
    with fresh(path,clock) as r:
        assert ConcernService(r,resources=('synthetic://watch',)).opportunity() is None
        assert r.store.one('open_concerns',cid)['state']=='EXPIRED'
        assert not r.store.all('goals')


def test_deleted_concern_history_does_not_exhaust_hot_attention_capacity(tmp_path):
    from nana_core.continuity.world_loop.cognition import CognitionSession,StructuredProposal,InterestProposal
    from nana_core.continuity.world_loop.attention import ConcernService
    topic=['first']
    def propose(req):
        return StructuredProposal(interpretation='Independent concern',source_refs=req.source_context_refs,interests=(InterestProposal(topic=topic[0],motivation_source='CURIOSITY',source_memory_ids=(req.source_context_refs[0],),interpretation='Public concern',expected_value='HIGH'),))
    with fresh(tmp_path/'s'/'self.db') as r,provider_harness(proposer=propose) as (transport,metrics):
        session=CognitionSession(r,transport,policy());concerns=ConcernService(r,resources=('synthetic://watch',),max_hot=1)
        source=capture(r,'old-interest',{'data':'Public old interest'})
        old=concerns.offer(session.execute(session.prepare('old-interest','INTERPRET',(source,)))['record_id'])[0]
        MemoryService(r.store,r.authority).forget(source,r.authority)
        topic[0]='new';source=capture(r,'new-interest',{'data':'Public new interest'})
        accepted=concerns.offer(session.execute(session.prepare('new-interest','INTERPRET',(source,)))['record_id'])
        assert len(accepted)==1 and accepted[0]!=old
        assert len(concerns.view())==1 and concerns.view()[0]['topic']=='new'
        assert r.store.one('open_concerns',old)  # erased source cannot return; opaque history remains


@pytest.mark.parametrize('failure', ['boundary', 'missing-key', 'lazy-result'])
def test_source_bound_caption_tool_is_repaired_used_then_retired(tmp_path, failure):
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    def segment(start, end, text):
        return dict(from_seconds=start, to_seconds=end, text=text, source='PUBLISHER_SUBTITLE')

    def case(label, time, segments):
        return LearningCase(case_id=label, context='playback', data={'time':time, 'segments':segments},
                            expected=[s['text'] for s in segments if s['from_seconds'] <= time < s['to_seconds']])

    attempts = []

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        attempts.append(request)
        # Stand-in for the code provider. No candidate sees held-out clips.
        diagnostic = request.role_input.get('diagnostic')
        if diagnostic:
            # A stateless replacement provider can only patch the code it sees.
            source = request.role_input.get('rejected_source', '')
            source = source.replace("s['caption']", "s['text']").replace("<= s['to_seconds']", "< s['to_seconds']")
        else:
            field = 'caption' if failure == 'missing-key' else 'text'
            op = '<=' if failure == 'boundary' else '<'
            source = (f"def transform(data):\n    return [s['{field}'] for s in data['segments'] "
                      f"if s['from_seconds'] <= data['time'] {op} s['to_seconds']]\n")
        if failure == 'lazy-result':
            if diagnostic:
                assert 'SKILL_TRANSFORM_NON_JSON' in diagnostic
                source = source.replace('return (', 'return [').removesuffix(')\n') + ']\n'
            else:
                source = source.replace('return [', 'return (').removesuffix(']\n') + ')\n'
        return StructuredProposal(interpretation='Find active lines, keeping their original order.',
                                  source_refs=request.source_context_refs, skill_source=source)

    resource='synthetic://skill/data'
    with fresh(tmp_path/'s'/'self.db') as r, provider_harness(proposer=propose) as (transport, _):
        configure(r,tmp_path,transport,(resource,))
        skills=r.work.world.skills
        gap=capture(r,'overlapping-lines',{'problem':'At time, return every active text from segments in order, '
                    'from_seconds inclusive and to_seconds exclusive. Adjacent captions used to overlap.',
                    'opportunities':[{'topic':'caption-gap','value':'HIGH','skill_task':'TEXT_CLEAN' if failure == 'boundary' else 'ALIGN_LINES'}]})
        cases=(case('adjacent',2,[segment(1,2,'hidden-old'),segment(2,4,'hidden-now')]),
               case('overlap',3,[segment(1,4,'hidden-first'),segment(2,5,'hidden-second')]))
        task=skills.bind_problem(gap,cases,authority=r.authority)
        r.work.world.observe(gap)
        for _ in range(32):
            r.clock.source.advance(SECOND)
            r.step()
            if attempts:break
        assert len(attempts)==1
        # An interpreter can mistake subtitle alignment for plain text cleanup.
        assert attempts[0].role_input['spec']['task'] == task
        identity, clock = r.identity_id, r.clock.source
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r,tmp_path,transport,(resource,),grant=False)
        skills=r.work.world.skills
        assert skills.slice() is None and len(attempts)==1
        if failure == 'boundary':
            # The host has the original cases, but no volatile program registry.
            assert skills.restore_problems({gap:cases}, authority=r.authority) == ()
            assert task in skills.specs and not skills.active()
        else:
            assert skills.bind_problem(gap,cases,authority=r.authority)==task
        for _ in range(32):
            r.clock.source.advance(SECOND)
            r.step()
            if skills.active():break
        assert len(attempts)==2 and all('hidden-' not in req.model_dump_json() for req in attempts)
        assert 'rejected_source' not in attempts[0].role_input
        assert 'def transform(data)' in attempts[1].role_input['rejected_source']
        assert 'expected_digest' not in str(attempts[1].role_input)
        # External callers cannot smuggle arbitrary code into repair context.
        with pytest.raises(CoreError, match='COGNITION_ROLE_INPUT_REJECTED'):
            skills.cognition.prepare('forged-repair', 'SKILL', (gap,), pinned_only=True,
                                     role_input=attempts[1].role_input)
        rid=dict(skills.active())[task]
        assert skills.codes.require_current(rid)['spec']['revision']==2
        assert not r.store.all('actions') and r.identity_id==identity
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        assert r.identity_id == identity
        configure(r,tmp_path,transport,(resource,),grant=False)
        skills=r.work.world.skills
        assert not skills.active()
        assert skills.bind_problem(gap,cases,authority=r.authority)==task
        assert dict(skills.active())[task]==rid
        changed=(cases[0],cases[1].model_copy(update={'expected':[]}))
        with pytest.raises(CoreError, match='SKILL_POLICY_CHANGED'):
            skills.bind_problem(gap,changed,authority=r.authority)
        with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED'):
            skills.codes.require_current(rid)
        assert not skills.active()
        skills.bind_problem(gap,cases,authority=r.authority)
        assert len(attempts)==2
        # A new source wants the same interval operation on speaker turns.
        # The same schema can also ask a different question about the timeline.
        turns = (case('speaking', 4, [segment(2,5,'hidden-speaker')]),
                 case('handoff', 6, [segment(5,6,'hidden-a'),segment(6,9,'hidden-b')]))
        same_operation = failure != 'missing-key'
        if not same_operation:
            turns = tuple(c.model_copy(update={'expected': []}) for c in turns)
        new_gap = capture(r,'speaker-turns',{'problem': 'Report active speakers' if same_operation
                          else 'Report only speakers with missing names',
                          'opportunities':[{'topic':'speaker-turns','value':'HIGH','skill_task':'FIND_SPEAKERS'}]})
        new_task=skills.bind_problem(new_gap,turns,authority=r.authority)
        skills.test_slice_size=1
        r.work.world.observe(new_gap)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            pending = r.store.db.execute(
                "SELECT j.* FROM jobs j JOIN continuity_records h ON j.record_id=h.record_id "
                "WHERE j.work_kind='CODE_DEVELOPMENT' AND h.target_id=?", (new_task,)).fetchone()
            if pending and skills.records.read(pending['record_id'])['payload'].get('transfer_check'):
                break
        partial = skills.records.read(pending['record_id'])['payload']['transfer_check']
        assert len(partial['cases']) == 1 and pending['state'] == 'WAITING'
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        assert r.identity_id == identity
        configure(r,tmp_path,transport,(resource,),grant=False)
        skills = r.work.world.skills
        if failure == 'boundary':
            changed=(turns[0],turns[1].model_copy(update={'expected':[]}))
            with pytest.raises(CoreError, match='SKILL_POLICY_CHANGED'):
                skills.restore_problems({new_gap:changed}, authority=r.authority)
            assert skills.slice() is None and new_task not in skills.specs
            assert skills.restore_problems({new_gap:turns}, authority=r.authority) == ()
        else:
            assert skills.bind_problem(new_gap,turns,authority=r.authority) == new_task
        if same_operation:
            # Restoring the new problem alone cannot authorize the old tool.
            assert skills.slice() is None
            assert r.store.one('jobs', pending['job_id'])['record_id'] == pending['record_id']
            assert not skills.active() and len(attempts) == 2
        if failure == 'boundary':
            assert dict(skills.restore_problems({new_gap:turns, gap:cases}, authority=r.authority)) == {task:rid}
        else:
            skills.bind_problem(gap,cases,authority=r.authority)
        if same_operation:
            checked = []
            original = skills.codes.runner.run
            def track(source, data):
                checked.append(data)
                return original(source, data)
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(skills.codes.runner, 'run', track)
                skills.test_slice_size = 1
                skills.slice()
                assert checked == [turns[0].data] and new_task not in dict(skills.active())
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if len(attempts)>2 or new_task in dict(skills.active()):break
        proof, = r.store.db.execute(
            "SELECT j.record_id FROM jobs j JOIN continuity_records h ON j.record_id=h.record_id "
            "WHERE j.work_kind='CODE_DEVELOPMENT' AND h.target_id=?", (new_task,)).fetchone()
        transfer=skills.records.read(proof)['payload']['transfer_check']
        assert transfer['record_id']==rid and transfer['cases'][:1]==partial['cases']
        if same_operation:
            assert [result['passed'] for result in transfer['cases']] == [True,True]
            assert len(attempts)==2 and dict(skills.active())[new_task] == rid
            with pytest.raises(CoreError, match='SKILL_POLICY_CHANGED'):
                skills.bind_problem(new_gap,cases,authority=r.authority)
            assert new_task not in dict(skills.active()) and dict(skills.active())[task] == rid
            skills.bind_problem(new_gap,turns,authority=r.authority)
            assert dict(skills.active())[new_task] == rid
        else:
            assert transfer['rejected'] and not transfer['cases'][0]['passed']
            assert len(attempts)==3 and new_task not in dict(skills.active())
            assert dict(skills.active())[task] == rid
            assert 'hidden-' not in attempts[-1].model_dump_json()
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r,tmp_path,transport,(resource,),grant=False)
        skills=r.work.world.skills
        if same_operation:
            # A different host may pass the original caption checks yet get
            # the unseen speaker handoff wrong. Restore in both orders.
            run = skills.codes.runner.run
            def shifted(source, data):
                return ['hidden-a'] if data == turns[1].data else run(source, data)
            parent_first = failure == 'boundary'
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(skills.codes.runner, 'run', shifted)
                if parent_first:
                    skills.bind_problem(gap,cases,authority=r.authority)
                skills.bind_problem(new_gap,turns,authority=r.authority)
                if not parent_first:
                    assert not skills.active()
                    skills.bind_problem(gap,cases,authority=r.authority)
                assert dict(skills.active()) == {task:rid}
            restored = skills.restore_problems({new_gap: turns, gap: cases}, authority=r.authority)
            assert dict(restored) == dict(skills.active()) == {task:rid,new_task:rid} and len(attempts)==2
        else:
            skills.bind_problem(gap,cases,authority=r.authority)
        later=case('another-video',7,[segment(3,4,'early'),segment(6,8,'present')])
        use=capture(r,'new-video',{'opportunities':[{'topic':'caption-use','value':'HIGH','skill_record_id':rid,
            'resource':resource,'data':later.data,'expected':later.expected}]})
        r.work.world.observe(use)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if any(g['state']=='COMPLETED' for g in r.store.all('goals')):break
        assert [(a['capability'],a['state']) for a in r.store.all('actions')]==[('world.skill','SUCCEEDED')]
        assert any(g['state']=='COMPLETED' for g in r.store.all('goals'))
        # An independent correction requires missing passages to be omitted.
        counter=LearningCase(case_id='missing',context='new-source',data={
            'time':3,'segments':[segment(1,5,'')]},expected=[])
        if failure == 'missing-key':
            assert 'SKILL_TRANSFORM_DATA_ERROR' in attempts[1].role_input['diagnostic']
            del counter.data['segments'][0]['text']
            # A missing execution receipt cannot supply the same evidence.
            def no_receipt(*args):
                raise CoreError('SKILL_SANDBOX_UNKNOWN')
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(skills.codes.runner, 'run', no_receipt)
                with pytest.raises(CoreError, match='SKILL_SANDBOX_UNKNOWN'):
                    skills.codes.monitor(rid, (counter,), authority=r.authority)
            assert dict(skills.active())[task] == rid
        held=skills.codes.monitor(rid,(counter,),authority=r.authority)
        if failure == 'missing-key':
            evidence = skills.records.read(held)['payload']['later_counterexamples'][0]
            assert not evidence['passed'] and evidence['actual_digest'] is None
            assert evidence['error'] == 'SKILL_TRANSFORM_DATA_ERROR'
        assert skills.records.read(held)['payload']['state']=='SUSPENDED' and not skills.active()
        skills.bind_problem(gap,cases,authority=r.authority)
        assert not skills.active()
        skills.codes.retire(held,authority=r.authority)
        assert not skills.active()


@pytest.mark.parametrize("uses_segments", [True, False])
def test_review_more_than_the_latest_tool_before_generating(tmp_path, uses_segments):
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    attempts = []
    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        attempts.append(request)
        if len(attempts) == 2 and not uses_segments:
            return StructuredProposal(interpretation='Read only the clock.',
                source_refs=request.source_context_refs, skill_source="def transform(data):\n    return [data['time']]\n")
        condition = "s['start'] > data['time']" if len(attempts) == 2 else "s['start'] <= data['time'] < s['end']"
        return StructuredProposal(interpretation='Use the time intervals in this request.',
            source_refs=request.source_context_refs, skill_source=(
                "def transform(data):\n    return [s['text'] for s in data['segments'] if " + condition + "]\n"))

    with fresh(tmp_path/'s'/'self.db') as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, ('synthetic://skill/data',), grant=False)
        skills = r.work.world.skills
        skills.test_slice_size = 1
        def resolve(topic, problem, offset, expected, field='segments'):
            source = capture(r, topic, {'problem': problem, 'opportunities': [
                {'topic':topic, 'value':'HIGH', 'skill_task':'TIMELINE'}]})
            segments = [dict(start=offset+i, end=offset+i+1, text=name) for i,name in enumerate(('a','b'))]
            cases = tuple(LearningCase(case_id=topic+str(i), context='timeline',
                          data={field: segments, "time": offset+i}, expected=answer)
                          for i,answer in enumerate(expected))
            task = skills.bind_problem(source, cases, authority=r.authority)
            r.work.world.observe(source)
            for _ in range(40):
                r.clock.source.advance(SECOND)
                r.step()
                if task in dict(skills.active()):
                    return dict(skills.active())[task]
            pytest.fail('No independently reviewed tool for '+topic)

        first = resolve('captions', 'Return current captions, end exclusive.', 2, [['a'],['b']])
        if uses_segments:
            second = resolve('preview', 'Return future lines only, in sequence.', 7, [['b'],[]])
        else:
            second = resolve('clock', 'Return just the playhead time in a list.', 7, [[7],[8]])
        assert first != second and len(attempts) == 2
        chosen = resolve('voices', 'Which speaker labels are active? Exclude completed turns.', 11, [['a'],['b']])
        assert chosen == first and len(attempts) == 2
        assert skills.codes.invoke(chosen, dict(time=18, segments=[
            dict(start=17,end=18,text='left'), dict(start=18,end=23,text='right')])) == ['right']
        # Both a wrong answer and an unavailable rename should leave
        # room for the older reviewed tool.
        adapted = resolve('playhead', 'Return active lines in subtitle_segments.', 15,
                          [['a'],['b']], 'subtitle_segments')
        body = skills.codes.require_current(adapted)
        assert body['input_rename'] == dict(parent=first, old='segments', new='subtitle_segments')
        assert len(attempts) == 2 and not body['tests']['actual_model_cost_micro']
        assert skills.codes.invoke(adapted, dict(time=22, subtitle_segments=[
            dict(start=21,end=22,text='before'), dict(start=22,end=25,text='now')])) == ['now']
        skills.codes.retire(second, authority=r.authority)
        assert adapted in dict(skills.active()).values()
        skills.codes.retire(first, authority=r.authority)
        assert not skills.active()
        assert not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize("preview,retire_at", [(False, None), (True, None), (True, 'TEST')])
def test_reviewed_transform_adapts_the_public_video_reader_input(tmp_path, preview, retire_at):
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context
    from nana_core.life.bilibili import BilibiliPublicTransport
    from tests.living_release_v4.test_bilibili_material import Opener

    reader = BilibiliPublicTransport(authorized=True)
    reader.opener = Opener()
    lines = reader.read_video("BV1t55v6DE2v", comments=False, danmaku=False).payload["subtitle_segments"]
    attempts = []

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        attempts.append(request)
        if len(attempts) > 1:
            return StructuredProposal(interpretation='Find upcoming lines.', source_refs=request.source_context_refs,
                skill_source="def transform(data):\n    return [s['text'] for s in data['subtitle_segments'] "
                             "if s['from_seconds'] > data['time']]\n")
        return StructuredProposal(interpretation='Select active lines only.', source_refs=request.source_context_refs,
            skill_source="def transform(data):\n    return [s['text'] for s in data['segments'] "
                         "if s['from_seconds'] <= data['time'] < s['to_seconds']]\n")

    def case(key, at, data, expected):
        return LearningCase(case_id=key+str(at).replace('.', '-'), context='video',
                            data={'time': at, key: data}, expected=expected)

    base = [dict(from_seconds=4, to_seconds=6, text='example')]
    first = (case('segments', 4, base, ['example']), case('segments', 6, base, []))
    second = (case('subtitle_segments', 1.2, lines, [] if preview else [lines[0]['text']]),
              case('subtitle_segments', 0.7, lines, [lines[0]['text']] if preview else []))
    resource = 'synthetic://skill/data'
    with fresh(tmp_path/'s'/'self.db') as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        skills.test_slice_size = 1

        def resolve(topic, cases):
            mode = 'upcoming' if preview and topic == 'subtitle_segments' else 'active'
            source = capture(r, topic, {'problem': f'Return {mode} lines in {topic}', 'opportunities': [
                {'topic': topic, 'value': 'HIGH', 'skill_task': 'CAPTION_CUE'}]})
            task = skills.bind_problem(source, cases, authority=r.authority)
            r.work.world.observe(source)
            for _ in range(36):
                r.clock.source.advance(SECOND)
                r.step()
                if retire_at and topic == 'subtitle_segments':
                    work = skills._waiting_problem(task)
                    if work and work.get('adapted_from') and work['stage'] == retire_at:
                        skills.codes.retire(parent, authority=r.authority)
                        assert skills.slice()['next_stage'] == 'GENERATE'
                        missed = skills._waiting_problem(task)['transfer_check']
                        assert missed['record_id'] == parent and missed['reason'] == 'TRANSFER_SOURCE_RETIRED'
                        assert len(attempts) == 1
                if task in dict(skills.active()):
                    return source, task, dict(skills.active())[task]
            pytest.fail('No reviewed skill for '+topic)

        gap, task, parent = resolve('segments', first)
        if not preview:
            # Neither a substring nor a field in routing metadata is an
            # instruction to translate a key seen only in the independent cases.
            for i, problem in enumerate(('Use raw_subtitle_segments.', 'Return active lines.')):
                unrelated = capture(r, f'other-{i}', {'problem':problem, 'opportunities':[
                    {'topic':'subtitle_segments' if i else 'captions', 'value':'HIGH'}]})
                assert skills._reuse_candidate(unrelated, second, []) is None
        need, other, rid = resolve('subtitle_segments', second)
        if preview:
            assert len(attempts) == 2 and 'input_rename' not in skills.codes.require_current(rid)
            assert 'rejected_source' not in attempts[-1].role_input and lines[0]['text'] not in attempts[-1].model_dump_json()
            if retire_at:
                assert task not in dict(skills.active())
            else:
                assert skills.codes.invoke(parent, first[0].data) == ['example']
            assert skills.codes.invoke(rid, dict(time=0.2, subtitle_segments=lines)) == [lines[0]['text']]
            return
        assert len(attempts) == 1 and parent != rid
        body = skills.codes.require_current(rid)
        assert body['input_rename'] == dict(parent=parent, old='segments', new='subtitle_segments')
        assert body['tests']['actual_model_cost_micro'] == 0
        clock = r.clock.source
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED'):
            skills.bind_problem(need, second, authority=r.authority)
        assert not skills.active()
        skills.bind_problem(gap, first, authority=r.authority)
        skills.bind_problem(need, second, authority=r.authority)
        assert dict(skills.active())[other] == rid
        use = capture(r, 'playback', {'opportunities':[{'topic':'reader-use', 'value':'HIGH',
            'skill_record_id':rid, 'resource':resource, 'data':dict(time=2.4, subtitle_segments=lines),
            'expected':[lines[0]['text']]}]})
        r.work.world.observe(use)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if any(g['state']=='COMPLETED' for g in r.store.all('goals')):
                break
        assert [(a['capability'],a['state']) for a in r.store.all('actions')] == [('world.skill','SUCCEEDED')]
        assert len(attempts) == 1
        skills.codes.retire(parent, authority=r.authority)
        assert not skills.active()
        with pytest.raises(CoreError, match='SKILL_NOT_ACTIVE'):
            skills.codes.invoke(rid, second[0].data)


@pytest.mark.parametrize('repeated', [False, True])
def test_install_timing_problem_regenerates_invalid_python_once(tmp_path, repeated):
    report = '2.33s call first\n2.30s call second\n\n3.43s teardown last'
    review_call_timings(tmp_path, repeated, report, 2.33)


@pytest.mark.parametrize("nested", [False, True])
def test_reviewed_timing_tool_reads_command_results_without_regeneration(tmp_path, nested):
    report = dict(output='1.65s call test_one\n0.90s call test_two', exit_code=0, wall_time_seconds=3.5)
    if nested:
        report = dict(output='8.8s call unrelated', result=report)
    review_call_timings(tmp_path, False, report, 1.65)


def test_successful_runs_only_after_mixed_install_results(tmp_path):
    reports = [dict(exit_code=1, output='9.00s call failed'),
               dict(exit_code=0, output='0.72s call one\n1.32s call two\n1.98s setup x')]
    review_call_timings(tmp_path, False, reports, 1.32)


def test_unsupported_membership_regenerates_without_relaxing_static_policy(tmp_path):
    from nana_core.continuity.open_agency.code_skills import static_check
    with pytest.raises(CoreError, match='SKILL_STATIC_REJECTED'):
        static_check("def transform(data): return data not in unknown(data)")
    review_call_timings(tmp_path, False, '2.50s call example', 2.5, membership=True)


def review_call_timings(tmp_path, repeated, report, expected, *, membership=False):
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    attempts = []
    valid = ("def transform(data):\n"
             "    return max([float(row.split()[0].strip('s')) for row in data.split('\\n') "
             "if len(row.split()) > 1 and row.split()[1] == 'call'] + [0.0])\n")

    batch = isinstance(report, list)
    if batch:
        valid = valid.replace("for row in data.split", "for run in data if run['exit_code'] == 0 "
                              "for row in run['output'].split")
    malformed = valid.replace('def transform(', 'def durations(') if batch else valid.rstrip()[:-1]
    if membership:
        malformed = valid.replace("== 'call'", "in ['call']")

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        attempts.append(request)
        return StructuredProposal(interpretation='Read only call durations.',
            source_refs=request.source_context_refs,
            skill_source=valid if request.role_input.get('diagnostic') and not repeated else malformed)

    cases = (LearningCase(case_id='empty', context='timing', data='summary only', expected=0.0),
             LearningCase(case_id='other', context='timing', data='20.5s setup a\n2.72s call x', expected=2.72))
    resource = 'synthetic://skill/data'
    problem = ('Report the longest pytest call duration in seconds from newline-separated timing rows, '
               'e.g. 0.3s call module. Ignore other phases. Default 0.0.')
    if batch:
        problem += ' Input is a list of command results. Read output only where exit_code equals zero.'
        cases = (LearningCase(case_id='failed', context='batch',
                              data=[dict(exit_code=2, output='7.39s call bad')], expected=0.0),
                 LearningCase(case_id='mixed', context='batch',
                              data=[dict(exit_code=0, output='20.5s setup a\n2.72s call x'),
                                    dict(exit_code=1, output='9.8s call y')], expected=2.72))
    path = tmp_path/'s'/'self.db'
    with fresh(path) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        gap = capture(r, 'install-timing', {'problem': problem,
            'opportunities':[{'topic':'install-timing','value':'HIGH','skill_task':'READ_TIMING'}]})
        task = skills.bind_problem(gap, cases, authority=r.authority)
        r.work.world.observe(gap)
        for _ in range(32):
            r.clock.source.advance(SECOND)
            r.step()
            if attempts:
                break
        job, = [
            j for j in r.store.all('jobs') if j['work_kind']=='CODE_DEVELOPMENT']
        assert job['state'] == 'WAITING' and not skills.active()
        assert 'def transform(data)' in transport.messages(attempts[0])[0]['content']
        clock = r.clock.source

    with fresh(path, clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        skills.bind_problem(gap, cases, authority=r.authority)
        for _ in range(16):
            r.clock.source.advance(SECOND)
            r.step()
            if skills.active():
                break
        reason = 'SKILL_CONTRACT_REJECTED' if batch else 'SKILL_SYNTAX_REJECTED'
        if membership:
            reason = 'SKILL_MEMBERSHIP_REJECTED'
        assert len(attempts) == 2 and reason in attempts[1].role_input['diagnostic']
        assert 'rejected_source' not in attempts[1].role_input
        assert all('2.72s call x' not in req.model_dump_json() for req in attempts)
        if repeated:
            assert not skills.active() and r.store.one('jobs', job['job_id'])['state'] == 'BLOCKED'
            return
        rid = dict(skills.active())[task]
        assert skills.codes.require_current(rid)['spec']['revision'] == 2
        active = rid
        if isinstance(report, dict):
            field = 'result.output' if 'result' in report else 'output'
            source = capture(r, 'command-result', {'problem':f'Compute longest pytest call seconds from {field}.',
                'opportunities':[{'topic':'command-result','value':'HIGH','skill_task':'READ_RESULT'}]})
            def envelope(row):
                return dict(output='9.5s call unrelated', result=row) if 'result' in report else row

            def wrapped(key, value, oracle):
                return LearningCase(case_id=key, context='command',
                    data=envelope(dict(output=value, exit_code=0, wall_time_seconds=7.5)), expected=oracle)
            # A stored summary omits live command metadata. The approved
            # field must be present and independently checked in both.
            compact = LearningCase(case_id='setup', context='command',
                                   data=envelope({'output':'3.28s setup a'}), expected=0.0)
            checks = (compact, wrapped('slow','1.8s call b\n3.17s call c',3.17))
            wrapped_task = skills.bind_problem(source, checks, authority=r.authority)
            assert skills._reuse_candidate(source, (checks[0],wrapped('dup','summary only',0.0)), []) is None
            for incomplete in ({'stderr':'1.0s call x'}, {'output':False}):
                other = checks[1].model_copy(update={'data':envelope(incomplete)})
                assert skills._reuse_candidate(source, (checks[0], other), []) is None
            assert skills._reuse_candidate(source, checks, []) is not None
            r.work.world.observe(source)
            for _ in range(32):
                r.clock.source.advance(SECOND)
                r.step()
                if wrapped_task in dict(skills.active()):
                    break
            active = dict(skills.active())[wrapped_task]
            assert len(attempts) == 2
            assert skills.codes.require_current(active)['input_field'] == {'parent':rid, 'field':field}
        use = capture(r, 'report-check', {'opportunities':[{'topic':'report-check','value':'HIGH',
            'resource':resource,'skill_record_id':active,'data':report,'expected':expected}]})
        r.work.world.observe(use)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if any(g['state']=='COMPLETED' for g in r.store.all('goals')):
                break
        assert [(a['capability'],a['state']) for a in r.store.all('actions')] == [('world.skill','SUCCEEDED')]
        assert any(g['state']=='COMPLETED' for g in r.store.all('goals'))
        skills.codes.retire(rid, authority=r.authority)
        assert not skills.active()
        with pytest.raises(CoreError, match='RECORD_UNAVAILABLE'):
            skills.codes.invoke(rid, report)
        if active != rid:
            with pytest.raises(CoreError, match='SKILL_NOT_ACTIVE|RECORD_UNAVAILABLE'):
                skills.codes.invoke(active, report)


def test_switch_usage_repair_keeps_iteration_outside_sandbox(tmp_path):
    from itertools import accumulate
    from nana_core.continuity.open_agency.code_skills import static_check
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    with pytest.raises(CoreError, match='SKILL_STATIC_REJECTED'):
        static_check("def transform(data): return zip(data, unknown(data))")
    with pytest.raises(CoreError, match='SKILL_ITERATION_REJECTED'):
        static_check("def transform(data): return list(range(len(data)))")

    def trial(label, actual, plan):
        return LearningCase(case_id=label, context='switch',
            data=[[i, total, n] for i, (total, n) in enumerate(zip(accumulate(actual), plan, strict=True), 1)],
            expected=[[i, n - count] for i, (count, n) in enumerate(zip(actual, plan, strict=True), 1)])

    attempts = []

    def propose(req):
        if req.cognitive_role != 'SKILL':
            return propose_from_context(req)
        attempts.append(req)
        assert 'held-out' not in req.model_dump_json() and 'rejected_source' not in req.role_input
        expr = '[[row[0], row[2]-row[1]+prev[1]] for prev,row in zip([[0,0,0]]+data,data)]'
        if len(attempts) > 1:
            assert 'SKILL_ITERATION_REJECTED' in req.role_input['diagnostic']
            expr = '[[row[0], row[2]-row[1]+(data[i-1][1] if i else 0)] for i,row in enumerate(data)]'
        return StructuredProposal(interpretation='Find missing calls by phase.', source_refs=req.source_context_refs,
                                  skill_source=f'def transform(data):\n    return {expr}\n')

    resource = 'synthetic://skill/data'
    with fresh(tmp_path/'s'/'self.db') as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        gap = capture(r, 'phase-usage', {
            'problem':'For rows [epoch, cumulative calls, planned calls for epoch] return '
                      '[epoch, planned minus actual increment] for each, starting from zero.',
            'opportunities':[{'topic':'phase-usage','value':'HIGH','skill_task':'PHASE_USAGE'}]})
        cases = (trial('single', [5], [6]), trial('held-out', [3,3,0], [2,4,0]))
        task = skills.bind_problem(gap, cases, authority=r.authority)
        r.work.world.observe(gap)
        for _ in range(32):
            r.clock.source.advance(SECOND)
            r.step()
            if task in dict(skills.active()):
                break
        rid = dict(skills.active())[task]
        assert len(attempts) == 2 and skills.codes.require_current(rid)['spec']['revision'] == 2
        # Controlled retrieval-switch owner counts, never exposed to the provider.
        for sample in (trial('short', [0,6,0,6,0], [0,6,0,8,6]),
                       trial('complete', [0,6,0,8,6,8], [0,6,0,8,6,8])):
            assert skills.codes.invoke(rid, sample.data) == sample.expected
        skills.codes.retire(rid, authority=r.authority)
        with pytest.raises(CoreError, match='RECORD_UNAVAILABLE'):
            skills.codes.invoke(rid, sample.data)


def capacity_checks(tmp_path, reports, later):
    """Feed measurements only. Generated code has no filesystem access."""
    from collections import Counter
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    attempts = []

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        assert 'held-out' not in request.model_dump_json() and 'rejected_source' not in request.role_input
        attempts.append(request)
        condition = ("(row['run'] <= row['executable'] and "
                     "sum(job['size'] for job in data if job['volume']==row['volume']) <= row['free'])")
        expression = f'all({condition} for row in data)'
        if len(attempts) == 2:
            assert 'SKILL_QUANTIFIER_REJECTED' in request.role_input['diagnostic']
            expression = f'sum(1 for row in data if {condition}) == len(data)'
        return StructuredProposal(interpretation='Check aggregate placement and execution requirements.',
            source_refs=request.source_context_refs, skill_source='def transform(data): return ' + expression)

    def oracle(rows):
        if rows and 'jobs' in rows[0]:
            return [oracle(row['jobs']) for row in rows]
        required = Counter()
        for job in rows:
            required[job['volume']] += job['size']
        for job in rows:
            if job['run'] and not job['executable']:
                return False
            if job['free'] < required[job['volume']]:
                return False
        return True

    def row(size, volume=1, run=False, executable=True):
        return dict(volume=volume, free=18, size=size, run=run, executable=executable)

    problem = ('Check whether every job fits. Sum size per volume before comparing to free bytes. '
               'A job with run true requires executable true. Return a boolean. ')
    training = [[row(11), row(8)], [row(15), row(9, 2)], [row(8, run=True, executable=False)]]
    grouped = [[dict(jobs=[row(7), row(11)]), dict(jobs=[row(17), row(4)])],
               [dict(jobs=[row(4, 2, True, False)])]]
    return _exercise_adaptation(tmp_path, propose, attempts, oracle, problem, training,
        problem + 'Use jobs for each report.', grouped, 'input_field', reports,
        [dict(jobs=[row(9, 2), row(13)])], reports[::-1], training[1],
        [[dict(jobs=training[0])]], problem + 'Use other for each report.', follow_up=later)


def test_capacity_checks_share_mounts_without_sharing_permission(tmp_path):
    from nana_core.continuity.open_agency.code_skills import static_check
    with pytest.raises(CoreError, match='SKILL_STATIC_REJECTED'):
        static_check('def transform(data): return all(unknown(v) for v in data)')
    archive = dict(volume=3, free=90, size=21, executable=False, run=False)
    install = dict(volume=4, free=100, size=85, executable=True, run=True)
    reports = [dict(jobs=[archive, install]), dict(jobs=[install, dict(install, size=20)])]
    later = [dict(jobs=[dict(archive, run=True)]), dict(jobs=[install])]
    assert capacity_checks(tmp_path, reports, later) == [[True, False], [False, True]]


def test_install_command_median_repairs_index_arithmetic_without_expanding_sandbox(tmp_path):
    from nana_core.continuity.open_agency.code_skills import static_check

    with pytest.raises(CoreError, match='SKILL_STATIC_REJECTED'):
        static_check("def transform(data): return unknown(data) // 2")
    with pytest.raises(CoreError, match='SKILL_FLOOR_DIVISION_REJECTED'):
        static_check("def transform(data): return len(data) // 2")
    review_command_median(tmp_path, [841, 705, 750, 708], [895, 842, 832, 843, 874],
                          reports=([dict(name='first', time=0.827), dict(name='second', time=1.311)],
                                   [dict(time=0.542), dict(time=0.513), dict(time=0.892)]),
                          passed_reports=([dict(outcome='passed', time=0.82), dict(outcome='failed', time=0.1),
                                           dict(outcome='passed', time=1.31)],),
                          phases=([dict(call=dict(duration=0.15), setup=dict(duration=1.21)),
                                   dict(call=dict(duration=0.27), setup=dict(duration=0.04))],),
                          keyed_phases=({'suite::a':dict(call=dict(duration=0.35)),
                                         'suite::b':dict(call=dict(duration=0.57))},))


def review_command_median(tmp_path, measurements, subsequent, *, reports=(), phases=(), keyed_phases=(), passed_reports=()):
    from statistics import median
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    attempts = []

    def propose(req):
        if req.cognitive_role != 'SKILL':
            return propose_from_context(req)
        attempts.append(req)
        assert 'rejected_source' not in req.role_input and 'hidden-even' not in req.model_dump_json()
        indices = '(len(data)-1)//2', 'len(data)//2'
        if req.role_input.get('diagnostic'):
            assert 'SKILL_FLOOR_DIVISION_REJECTED' in req.role_input['diagnostic']
            indices = 'int((len(data)-1)/2)', 'int(len(data)/2)'
        source = f'def transform(data): return (sorted(data)[{indices[0]}]+sorted(data)[{indices[1]}])/2'
        return StructuredProposal(interpretation='Find the middle of the observed command latencies.',
                                  source_refs=req.source_context_refs, skill_source=source)

    resource = 'synthetic://skill/data'
    with fresh(tmp_path/'s'/'self.db') as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        gap = capture(r, 'command-latency', {
            'problem':'Compute median milliseconds for a nonempty unsorted list of command durations. '
                      'For an even number average the two middle values.',
            'opportunities':[{'topic':'command-latency','value':'HIGH','skill_task':'COMMAND_LATENCY'}]})
        cases = tuple(LearningCase(case_id=key, context='duration', data=data, expected=float(median(data)))
                      for key, data in [('hidden-even', [10, 1, 4, 3]), ('hidden-odd', [40, 2, 2])])
        task = skills.bind_problem(gap, cases, authority=r.authority)
        r.work.world.observe(gap)
        for _ in range(32):
            r.clock.source.advance(SECOND)
            r.step()
            if task in dict(skills.active()):
                break
        assert len(attempts) == 2
        rid = dict(skills.active())[task]
        assert skills.codes.require_current(rid)['spec']['revision'] == 2
        use = capture(r, 'verify-latency', {'opportunities':[{'topic':'verify-latency','value':'HIGH',
            'resource':resource,'skill_record_id':rid,'data':measurements,'expected':float(median(measurements))}]})
        r.work.world.observe(use)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if any(g['state']=='COMPLETED' for g in r.store.all('goals')):
                break
        assert [(a['capability'],a['state']) for a in r.store.all('actions')] == [('world.skill','SUCCEEDED')]
        assert any(g['state']=='COMPLETED' for g in r.store.all('goals'))
        result = skills.codes.invoke(rid, subsequent)
        assert result == median(subsequent) and len(attempts) == 2
        children = []
        contracts = {gap: cases}
        for field, series, filtered in [('time', reports, False), ('call.duration', phases, False),
                                        ('call.duration', keyed_phases, False), ('time', passed_reports, True)]:
            if not series:
                continue
            topic = 'junit-timings' if field == 'time' else 'pytest-phases'
            keyed = isinstance(series[0], dict)
            if keyed:
                topic = 'pytest-keyed'
            container = 'mapping of test IDs to records' if keyed else 'list of test records'
            predicate = ' where outcome == "passed"' if filtered else ''
            if filtered:
                topic = 'junit-passed'
            source = capture(r, topic, {
                'problem':f'Find the median of the {field} column (seconds) from a nonempty {container}{predicate}.',
                'opportunities':[{'topic':topic,'value':'HIGH','skill_task':'REPORT_TIME'}]})

            def row(value):
                if field == 'time':
                    return dict(time=value, size=12, outcome='passed')
                return dict(call=dict(duration=value), setup=dict(duration=11), duration=17)

            def table(rows):
                if filtered:
                    return [*rows, dict(time=0.01, outcome='failed')]
                return {f'hidden-{i}': item for i, item in enumerate(rows)} if keyed else rows

            checks = tuple(LearningCase(case_id=key, context=topic,
                data=table([row(n) for n in values]), expected=float(median(values)))
                for key, values in [('single', [1.12]), ('even', [2.06, 0.32, 2.3, 1.02])])
            other_task = skills.bind_problem(source, checks, authority=r.authority)
            contracts[source] = checks
            for rows in ([{'size': 1, 'duration': 1}], [row(True)], [row(40), row(2), row(2)]):
                malformed = checks[0].model_copy(update={'data': table(rows)})
                assert skills._reuse_candidate(source, (malformed, checks[1]), []) is None
            r.work.world.observe(source)
            for _ in range(32):
                r.clock.source.advance(SECOND)
                r.step()
                if other_task in dict(skills.active()):
                    break
            child = dict(skills.active())[other_task]
            assert len(attempts) == 2
            program = skills.codes.require_current(child)
            projection = dict(parent=rid, field=field, each='values' if keyed else True)
            if filtered:
                projection['where'] = dict(field='outcome', equals='passed')
                no_contrast = tuple(c.model_copy(update={'data': c.data[:-1]}) for c in checks)
                assert skills._reuse_candidate(source, no_contrast, []) is None
            assert program['input_field'] == projection
            assert 'hidden-' not in program['source']
            if keyed or filtered:
                later = tuple(c.model_copy(update={'data': table([row(n + 5) for n in values]) if filtered
                              else {f'new-{i}': row(n + 5) for i, n in enumerate(values)}})
                              for c, values in zip(checks, ([0.66, 1.32], [1.71])))
                assert skills._reuse_candidate(source, later, []) == child
            children.append((child, series[0], other_task))
            for report in series:
                rows = report.values() if keyed else report
                values = [item['time'] if field == 'time' else item['call']['duration'] for item in rows
                          if not filtered or item['outcome'] == 'passed']
                assert skills.codes.invoke(child, report) == median(values)
        clock, identity = r.clock.source, r.identity_id
    with fresh(tmp_path/'s'/'self.db', clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        assert r.identity_id == identity and not skills.active()
        if children:
            missing = {k: v for k, v in contracts.items() if k != gap}
            with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED'):
                skills.restore_problems(missing, authority=r.authority)
            assert not skills.active()
        restored = dict(skills.restore_problems(dict(reversed(contracts.items())), authority=r.authority))
        assert restored == {task: rid, **{name: child for child, _, name in children}}
        assert skills.codes.invoke(rid, subsequent) == result and len(attempts) == 2
        if passed_reports:
            report = passed_reports[-1]
            assert skills.codes.invoke(children[-1][0], report) == median(
                item['time'] for item in report if item['outcome'] == 'passed')
        skills.codes.retire(rid, authority=r.authority)
        for child, report, _ in children:
            with pytest.raises(CoreError, match='RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
                skills.codes.invoke(child, report)
        with pytest.raises(CoreError, match='RECORD_UNAVAILABLE'):
            skills.codes.invoke(rid, measurements)
        return result


def test_reviewed_log_extraction_composes_with_statistics(tmp_path):
    log = ('qq-private-project-message 1333 ms json\nqq-private-project-receipt 982 ms json\n'
           'qq-private-project-receipt 1176 ms json\nother timing\nqq-private-project-receipt 847 ms json')
    assert review_log_pipeline(tmp_path, log, log + '\nqq-private-project-receipt 772 ms json') == (982, 914.5)


@pytest.mark.parametrize('wrapped', [False, True, 'batch'])
def test_report_timing_prefers_matching_reviewed_parser(tmp_path, wrapped):
    raw = '0.03s setup test.py\n0.84s call test.py\n1.35s call other.py\n0.21s call last.py\n98 installed modules 4.02 s'
    later = 'ordinary output\n0.37s call a.py\n0.15s call b.py\n123 installed modules 1.20 s'
    assert review_log_pipeline(tmp_path, raw, later, durations=True, wrapped=wrapped) == (840, 260)


def review_log_pipeline(tmp_path, log, later, *, stopped=None, durations=False, wrapped=False):
    import re
    import statistics
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    def receipts(text):
        return [int(x) for x in re.findall(r'^qq-private-project-receipt (\d+) ms json$', text, re.M)]

    def elapsed(text):
        return [float(x)*1000 for x in re.findall(r'^(\d+\.\d+)s +call +', text, re.M)]

    def loaded(text):
        return [int(x) for x in re.findall(r'^(\d+) installed modules ', text, re.M)]

    readings = elapsed if durations else receipts
    proposals = 5 if durations else 3

    def report(text):
        return {'result': {'stdout': text, 'stderr': '9.99s call unrelated'}, 'exit_code': 0} if wrapped else text

    def summary(text):
        raw = text['result']['stdout'] if wrapped else text
        return float(statistics.median(readings(raw)))

    calls = []

    def propose(req):
        if req.cognitive_role != 'SKILL':
            return propose_from_context(req)
        assert 'held-out' not in req.model_dump_json()
        calls.append(req)
        if len(calls) == 1:
            expr = '(sorted(data)[int((len(data)-1)/2)] + sorted(data)[int(len(data)/2)])/2'
        elif durations and len(calls) == 2:
            expr = ("[float(row[0].split('s')[0])*1000 for line in data.split('\\n') "
                    "for row in [line.split()] if len(row)>2 and row[1]=='call']")
        elif durations and len(calls) == 3:
            expr = ("[int(row[0]) for line in data.split('\\n') for row in [line.split()] "
                    "if len(row)==5 and row[1:3]==['installed','modules'] and row[4]=='s']")
        else:
            assert len(calls) <= proposals
            # First attempt includes unrelated commands. The isolated test
            # supplies a diagnostic only, never the hidden records.
            predicate = ''
            if len(calls) == proposals:
                assert req.role_input['diagnostic']
                predicate = " and row[0]=='qq-private-project-receipt'"
            expr = ("[int(row[1]) for line in data.split('\\n') for row in [line.split()] "
                    "if len(row)==4 and row[2:]==['ms','json']" + predicate + "]")
        return StructuredProposal(interpretation='Analyze timings from the cited source.',
            source_refs=req.source_context_refs, skill_source='def transform(data): return ' + expr)

    contracts = {}
    active = {}

    def develop(topic, problem, examples, oracle):
        source = capture(r, topic, {'problem':problem,
            'opportunities':[{'topic':topic,'value':'HIGH','skill_task':'COMMAND_TIMING'}]})
        cases = tuple(LearningCase(case_id=f'held-out-{i}', context=topic, data=sample, expected=oracle(sample))
                      for i, sample in enumerate(examples))
        task = skills.bind_problem(source, cases, authority=r.authority)
        contracts[source] = cases
        r.work.world.observe(source)
        for _ in range(40):
            r.clock.source.advance(SECOND)
            r.step()
            if task in dict(skills.active()):
                break
        active[task] = dict(skills.active())[task]
        return active[task]

    resource = 'synthetic://skill/data'
    path = tmp_path/'s'/'self.db'
    with fresh(path) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        median = develop('latency', 'Median of an unsorted nonempty list of milliseconds.',
                         [[18, 5, 12], [1, 16]], lambda v: float(statistics.median(v)))
        survivors = {median}
        if durations:
            report_parser = develop('durations', 'Extract pytest call durations as milliseconds, ignoring setup.',
                ['0.02s setup a\n1.54s call a', '0.20s call b\n0.52s call c'], elapsed)
            # Installation verification also consumes the same stdout. A
            # third text reader cannot exhaust the original transfer budget.
            modules = develop('imports', 'Extract loaded module counts from installed verification summaries.',
                ['log\n118 installed modules 2.598 s', '1s call a\n152 installed modules 9.397 s'],
                loaded)
            assert skills.codes.invoke(modules, log) == loaded(log)
            survivors.add(modules)
        problem = 'Extract milliseconds in order from qq-private-project-receipt N ms json lines of a command log.'
        parser = develop('extract', problem,
                         ['other 20 ms json\nqq-private-project-receipt 19 ms json',
                          'qq-private-project-receipt 8 ms json\nqq-private-project-receipt 2 ms json'], receipts)
        if durations:
            survivors.add(parser)
            parser = report_parser
            need = 'Median call duration in milliseconds from pytest durations.'
            if wrapped:
                need += ' Read result.stdout only.'
            combined = develop('report-time', need,
                [report('0.42s call a\n0.80s teardown a'), report('1.22s call a\n0.44s call b')], summary)
        else:
            combined = develop('receipt-time', problem + ' Return their median for nonempty results.',
                               ['qq-private-project-receipt 6 ms json\nother 18 ms json',
                                'qq-private-project-receipt 11 ms json\nqq-private-project-receipt 4 ms json'], summary)
        assert skills.codes.invoke(parser, log) == readings(log)
        chain = skills.codes.require_current(combined)
        projection = {'field': 'result.stdout'} if wrapped else {}
        assert chain['input_pipeline'] == dict(preprocess=parser, parent=median, **projection)
        if wrapped:
            # A changed exit code does not make a held-out report new.
            again = capture(r, 'recheck-report', {'problem': need})
            checks = tuple(LearningCase(case_id=f'later-{i}', context='reports',
                data=report(raw), expected=summary(report(raw))) for i, raw in enumerate((log, later)))
            assert skills._reuse_candidate(again, checks, []) == combined
            duplicate = checks[0].model_copy(update={'data': dict(report('1.22s call a\n0.44s call b'), exit_code=1)})
            assert skills._reuse_candidate(again, (duplicate, checks[1]), []) != combined
            other = capture(r, 'recheck-errors', {'problem': 'Read result.stderr only.'})
            assert skills._reuse_candidate(other, checks, []) != combined
        batch = wrapped == 'batch'
        if batch:
            rows = [report(log), report(later)]
            need = 'For each report, compute the median call duration in milliseconds from result.stdout only.'
            samples = [[report('0.47s call p'), report('2.51s call a\n0.65s call b')], [report('0.31s call x')]]
            grouped = develop('batch-time', need, samples, lambda data: list(map(summary, data)))
            batch_body = skills.codes.require_current(grouped)
            assert batch_body['input_batch'] == dict(parent=combined, field='result.stdout')
            assert skills.codes.invoke(grouped, rows) == list(map(summary, rows))
            follow = capture(r, 'batch-again', {'problem':need})
            fresh_cases = tuple(LearningCase(case_id=f'new-{i}', context='batch',
                data=data, expected=list(map(summary, data))) for i, data in enumerate(
                    (rows, [report('0.39s call q')])))
            assert skills._reuse_candidate(follow, fresh_cases, []) == grouped
            for reused in (samples[0][1], report('0.42s call a\n0.80s teardown a'), report('0.20s call b\n0.52s call c')):
                old = fresh_cases[1].model_copy(update={'data': [dict(reused, exit_code=1)]})
                assert skills._reuse_candidate(follow, (fresh_cases[0], old), []) is None
            bundle = tmp_path/'batch'
            skills.codes.package(grouped, bundle)
            manifest = json.loads((bundle/'manifest.json').read_text())
            assert manifest['input_batch'] == batch_body['input_batch']
            assert manifest['review_digest'] != manifest['source_digest']
        # A previous reader only understands a standalone source digest.
        bundle = tmp_path/'pipeline'
        export = skills.codes.package(combined, bundle)
        manifest = json.loads((bundle/'manifest.json').read_text())
        assert manifest['review_digest'] == chain['source_digest'] != export['source_digest']
        assert export['source_digest'] == digest((bundle/'skill.py').read_bytes())
        assert not export['installation_authority']
        first = summary(report(log))
        use = capture(r, 'check-log', {'opportunities':[{'topic':'check-log','value':'HIGH',
            'resource':resource,'skill_record_id':grouped if batch else combined,
            'data':rows if batch else report(log),'expected':list(map(summary, rows)) if batch else first}]})
        r.work.world.observe(use)
        for _ in range(36):
            r.clock.source.advance(SECOND)
            r.step()
            if any(g['state']=='COMPLETED' for g in r.store.all('goals')):
                break
        assert [(a['capability'],a['state']) for a in r.store.all('actions')] == [('world.skill','SUCCEEDED')]
        assert any(g['state']=='COMPLETED' for g in r.store.all('goals')) and len(calls) == proposals
        assert skills.codes.invoke(combined, report(log)) == first
        clock, identity = r.clock.source, r.identity_id

    if stopped:
        stopped(path, clock.utc_now_us(), identity, contracts)
    with fresh(path, clock) as r, provider_harness(proposer=propose) as (transport, _):
        assert r.identity_id == identity
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED'):
            skills.restore_problems(dict(list(contracts.items())[1:]), authority=r.authority)
        assert dict(skills.restore_problems(dict(reversed(contracts.items())), authority=r.authority)) == active
        second = skills.codes.invoke(combined, report(later))
        assert second == summary(report(later)) and len(calls) == proposals
        if batch:
            assert skills.codes.invoke(grouped, rows[::-1]) == [second, first]
        skills.codes.retire(parser, authority=r.authority)
        if batch:
            with pytest.raises(CoreError, match='RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
                skills.codes.invoke(grouped, rows)
        with pytest.raises(CoreError, match='SKILL_NOT_ACTIVE|SKILL_PACKAGE_REJECTED'):
            skills.codes.package(combined, tmp_path/'retired')
        with pytest.raises(CoreError, match='RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
            skills.codes.invoke(combined, later)
        assert skills.codes.invoke(median, readings(later)) == second
        assert set(dict(skills.active()).values()) == survivors

    with fresh(path, clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        available = dict(skills.restore_problems(contracts, authority=r.authority))
        assert set(available.values()) == survivors
        assert skills.codes.invoke(median, readings(later)) == second
        if durations:
            assert skills.codes.invoke(modules, later) == loaded(later)
        return first, second


def test_pair_measurements_from_two_reports(tmp_path):
    left = '1.20s call tests/a[x]\n0.50s call tests/b\n1.10s setup tests/c'
    right = '2.30s call tests/b\n0.60s call tests/a[y]\n0.40s call tests/a[x]'
    assert pair_reports(tmp_path, left, right) == [['tests/a[x]', 1200, 400], ['tests/b', 500, 2300]]


def pair_reports(tmp_path, left, right):
    import re
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    def report(left, right):
        return {k: {'result': {'stdout': log, 'stderr': '9.99s call unrelated'}, 'status': 'done'}
                for k, log in (('left', left), ('right', right))}

    def oracle(data):
        def times(source):
            text = source if isinstance(source, str) else source['result']['stdout']
            return {name: round(float(t)*1000) for t, name in
                    re.findall(r'^(\d+\.\d+)s +call +(.+)$', text, re.M)}
        earlier, later = times(data['left']), times(data['right'])
        return [[key, earlier[key], later[key]] for key in earlier if key in later]

    calls = []

    def propose(req):
        if req.cognitive_role != 'SKILL':
            return propose_from_context(req)
        assert 'held-out' not in req.model_dump_json()
        calls.append(req)
        assert len(calls) <= 2
        # A basename-only match conflates parametrizations.
        key = "x[2].split('[')[0] == y[2].split('[')[0]"
        if len(calls) == 2:
            assert req.role_input['diagnostic']
            key = "x[2] == y[2]"
        expr = ("[[x[2], int(float(x[0][:-1])*1000+0.5), int(float(y[0][:-1])*1000+0.5)] "
                "for a in data['left'].split('\\n') for x in [a.split(None, 2)] if len(x)==3 and x[1]=='call' "
                "for b in data['right'].split('\\n') for y in [b.split(None, 2)] if len(y)==3 and y[1]=='call' "
                "and " + key + "]")
        return StructuredProposal(interpretation='Compare the same named calls only.',
            source_refs=req.source_context_refs, skill_source='def transform(data): return ' + expr)

    need = ('Pair unique pytest call durations by entire case name, preserving left order. '
            'Return common names only with both times in rounded milliseconds. Read ')
    training = [dict(left='1.00s call X[a]', right='0.10s call X[b]'),
                dict(left='0.30s setup P\n0.34s call Y', right='0.18s call Y\n0.15s call P')]
    original = [report('0.19s call A\n0.50s call B','2.51s call B\n1.60s call A'),
                report('0.82s call C[one two]', '0.10s call C[one two]\n0.90s call C[three]')]
    return _exercise_adaptation(tmp_path, propose, calls, oracle, need+'left and right.', training,
        need+'left.result.stdout and right.result.stdout only.', original, 'input_fields',
        report(left, right), report('0.07s call D', '0.16s call D'), report(right, left),
        dict(left=left, right=right), [dict(v, run='changed') for v in (original[0], report(**training[0]))],
        need+'left.result.stdout only.')


def _exercise_adaptation(tmp_path, propose, calls, oracle, problem, training, wrapped, original, key,
                         pair, new, other, fallback, duplicates, partial_request, *, reader=None, follow_up=None, batch_bytes=None, series=()):
    from nana_core.continuity.open_agency.learning import LearningCase
    active, contracts = {}, {}

    def develop(topic, problem, examples, evaluate=oracle):
        source = capture(r, topic, {'problem':problem,
            'opportunities':[{'topic':topic,'value':'HIGH','skill_task':'COMMAND_TIMING'}]})
        cases = tuple(LearningCase(case_id=f'held-out-{i}', context=topic, data=value, expected=evaluate(value))
                      for i, value in enumerate(examples))
        task = skills.bind_problem(source, cases, authority=r.authority)
        contracts[source] = cases
        r.work.world.observe(source)
        for _ in range(40):
            r.clock.source.advance(SECOND)
            r.step()
            if task in dict(skills.active()):
                break
        active[task] = dict(skills.active())[task]
        return active[task]

    resource = 'synthetic://skill/data'
    path = tmp_path/'s'/'self.db'
    with fresh(path) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,))
        skills = r.work.world.skills
        base = develop('compare', problem, training)
        if reader:
            parser = develop('read-times', *reader)
        tool = develop('compare-results', wrapped, original)
        if reader:
            assert skills.codes.require_current(tool)[key]['preprocess'] == parser
        assert skills.codes.require_current(tool)[key]['parent'] == base
        if key == 'input_field':
            with pytest.raises(CoreError, match='SKILL_TRANSFORM_DATA_ERROR'):
                skills.codes.invoke(tool, [{'jobs': ''}])
            grouping = skills.codes.require_current(tool)[key]['each']
            if grouping == 'map' or '仅取' in wrapped:
                bundle = tmp_path/'per-report'
                skills.codes.package(tool, bundle)
                manifest = json.loads((bundle/'manifest.json').read_text())
                expected = dict(parent=base, each='flatten' if '跨报告合并' in wrapped else 'map', field='jobs')
                if 'steps.conclusion' in wrapped:
                    expected.update(field='steps', item_fields=['name','started_at','completed_at'],
                        where=dict(field='steps.conclusion', equals='success'),
                        outer_where=dict(field='name', equals='original-core-feedback'))
                    if 'steps.conclusion in' in wrapped:
                        expected['where']['equals'] = ['success', 'failure']
                if 'steps.name ==' in wrapped:
                    expected.update(field='steps', item_fields=['name','started_at','completed_at'],
                        where=dict(field='steps.name', equals=wrapped.split('steps.name == "')[1].split('"')[0]),
                        outer_where=dict(field='name', equals='original-core-feedback'))
                    if 'steps.conclusion' in wrapped:
                        expected['item_and'] = dict(field='steps.conclusion', equals='success')
                if 'steps.number ==' in wrapped:
                    expected.update(field='steps', item_fields=['name','started_at','completed_at'],
                        where=dict(field='steps.number', equals=int(wrapped.split('steps.number == ')[1].split()[0])),
                        outer_where=dict(field='name', equals='original-core-feedback'))
                if 'row.started_at as started_at' in wrapped:
                    expected.update(item_fields=['name', 'row.started_at', 'started_at'],
                                    item_names=['name', 'started_at', 'completed_at'])
                if 'row.observed_at as sampled' in wrapped:
                    expected.update(item_fields=['started_at', 'completed_at', 'row.observed_at'],
                                    item_names=['started_at', 'completed_at', 'sampled'])
                if 'jobs.conclusion' in wrapped:
                    expected['where'] = dict(field='jobs.conclusion', equals='success')
                if 'startedAt as started_at' in wrapped:
                    expected.update(item_fields=['name', 'startedAt', 'completedAt'],
                                    item_names=['name', 'started_at', 'completed_at'])
                if 'status ==' in wrapped:
                    guard = 'outer_and' if 'steps.name ==' in wrapped else 'outer_where'
                    expected[guard] = dict(field='status', equals='completed')
                assert manifest[key] == expected
                assert manifest['review_digest'] != manifest['source_digest']
        answer = oracle(pair)
        assert (answer or (series and 'status ==' in wrapped)) and skills.codes.invoke(tool, pair) == answer
        transfer = capture(r, 'compare-next', {'problem':wrapped})
        checks = tuple(LearningCase(case_id=f'next-{i}', context='transfer', data=v, expected=oracle(v))
                       for i, v in enumerate((pair, new)))
        if series and answer in ([], [[]]):
            # An unfinished or failed run is a real, empty projection. It must be checked
            # but cannot replace either independent positive case.
            assert skills._reuse_candidate(transfer, checks, []) is None
            success = next(data for data in series if any(oracle(data)))
            extra = LearningCase(case_id='additional-positive', context='transfer',
                                 data=success, expected=oracle(success))
            checks = (*checks, extra)
            if not answer:
                # Bad metadata must not masquerade as an intentionally excluded report.
                missing = [{k: v for k, v in row.items() if k != 'status'} for row in pair]
                assert skills._reuse_candidate(transfer, (checks[0].model_copy(update={'data':missing}), *checks[1:]), []) is None
            assert develop('review-with-failure', wrapped, (pair, new, success)) == tool
        assert skills._reuse_candidate(transfer, checks, []) == tool
        if 'steps.name ==' in wrapped and 'status ==' in wrapped:
            # A different job cannot prove that an unfinished target job is ignored.
            missing = tuple(case.model_copy(update={'data': [row for row in case.data
                            if row['status'] == 'completed']}) for case in checks)
            assert skills._reuse_candidate(transfer, missing, []) is None
        if 'steps.number == 1 且' in wrapped:
            # Later inputs can have a different JSON shape. Neither True
            # nor 1.0 nor the string "1" is the explicitly selected integer.
            group = [dict(number=n) for n in (True, 1.0, "1", None)]
            assert skills.codes.invoke(tool, [dict(name='original-core-feedback', steps=group)]) == [[]]
        if 'steps.name ==' in wrapped and 'steps.conclusion' in wrapped:
            # Each predicate needs a distinguishing negative within the
            # selected reports, even when the approved reader already exists.
            import copy
            positives = copy.deepcopy(checks)
            for case in positives:
                for report in case.data:
                    for step in report['steps']:
                        step['conclusion'] = 'success'
            assert skills._reuse_candidate(transfer, positives, []) is None
        if 'row.observed_at as sampled' in wrapped:
            import copy
            for value in (None, False, 'missing'):
                damaged = copy.deepcopy(checks)
                for case in damaged:
                    for job in case.data:
                        for step in job['steps']:
                            if value == 'missing':
                                step.pop('completed_at')
                            elif value is None or step['completed_at'] is None:
                                step['completed_at'] = value
                assert skills._reuse_candidate(transfer, damaged, []) is None
        if 'row.started_at as started_at' in wrapped:
            # Child timestamps cannot substitute for missing report timestamps.
            missing = [dict(row) for row in new]
            for row in missing:
                row.pop('started_at')
            assert skills._reuse_candidate(transfer, (checks[0], checks[1].model_copy(update={'data':missing})), []) is None
            with pytest.raises(CoreError, match='SKILL_TRANSFORM_DATA_ERROR'):
                skills.codes.invoke(tool, missing)
        if 'steps.conclusion in' in wrapped:
            unchecked = wrapped.replace('"failure"', '"failure", "cancelled"')
            source = capture(r, 'unchecked', {'problem': unchecked})
            assert skills._reuse_candidate(source, checks, []) is None
        if 'steps.conclusion' in wrapped:
            # A missing predicate cannot be indexed, unlike JSON null.
            for damaged in ({'name':'original-core-feedback', 'steps':[{}]}, {'steps':[]}):
                malformed = checks[1].model_copy(update={'data':[*new, damaged]})
                assert skills._reuse_candidate(transfer, (checks[0], malformed), []) is None
        for old in duplicates:
            duplicate = checks[1].model_copy(update={'data':old})
            candidate = skills._reuse_candidate(transfer, (checks[0], duplicate), [])
            if reader:
                # A different direct reader may still qualify. Rejecting
                # it must not recreate this same pair on old input.
                assert candidate != tool
                assert skills._reuse_candidate(transfer, (checks[0], duplicate), [parser]) is None
            else:
                assert candidate is None
        partial = capture(r, 'compare-partial', {'problem':partial_request})
        choice = skills._reuse_candidate(partial, checks, [])
        if reader:
            assert choice != tool
        else:
            assert choice is None
        requests = [('paired', pair, answer)]
        if batch_bytes:
            def prepare(data, parts=2):
                return skills.codes.plan_report_batches(tool, data, data_privacy='PUBLIC',
                                                        max_parts=parts, max_bytes=batch_bytes)
            batches = prepare(pair)
            assert len(batches) == 2 and [row for batch in batches for row in batch.data] == pair
            assert all(len(canonical(batch.model_dump()).encode()) <= batch_bytes for batch in batches)
            with pytest.raises(CoreError, match='SKILL_BATCH_BOUND'):
                prepare(pair, 1)
            with pytest.raises(CoreError, match='WORLD_DATA_PRIVACY_DENIED'):
                prepare([dict(pair[0], privacy_class='PERSONAL')])
            with pytest.raises(CoreError, match='SKILL_INDEPENDENT_REPORTS_REQUIRED'):
                skills.codes.plan_report_batches(base, pair, data_privacy='PUBLIC', max_parts=2)
            requests = [('part-' + str(i), batch.data, oracle(batch.data)) for i, batch in enumerate(batches)]
        if follow_up is not None and not series:
            requests.append(('follow-up', follow_up, oracle(follow_up)))
        if series:
            requests = [('run-' + str(i), data, oracle(data)) for i, data in enumerate(series)]
        receipts = {}
        def perform(topic, data, expected):
            count = len(receipts) + 1
            use = capture(r, topic, {'opportunities':[{'topic':topic,'value':'HIGH',
                'resource':resource,'skill_record_id':tool,'data':data,'expected':expected}]})
            r.work.world.observe(use)
            for _ in range(36):
                r.clock.source.advance(SECOND)
                r.step()
                if sum(g['state']=='COMPLETED' for g in r.store.all('goals')) == count:
                    break
            else:
                pytest.fail(f'Unfinished request {topic}')
            action, = [a for a in r.store.all('actions') if a['action_id'] not in receipts]
            assert (action['capability'], action['state']) == ('world.skill', 'SUCCEEDED')
            result = json.loads(r.work.agency.realization.kernel.payload(action, 'result_json'))
            assert result['skill_record_id'] == tool and result['data'] == expected
            receipts[action['action_id']] = result['data']

        for request in requests:
            perform(*request)

        def checked_series():
            return [r.work.agency.checked_report_results(tool, resource, data, [aid])
                    for data, aid in zip(series, receipts, strict=True)]

        if series:
            assert checked_series() == list(receipts.values())
        if batch_bytes:
            def collect(ids):
                return r.work.agency.checked_report_results(tool, resource, pair, ids, max_bytes=batch_bytes)
            ids = list(receipts)
            assert collect(ids) == answer
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                collect(ids[:1])
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                collect([ids[0], ids[0]])
            with pytest.raises(CoreError, match='REPORT_RECEIPT_MISMATCH'):
                collect(ids[::-1])
        clock = r.clock.source
    with fresh(path, clock) as r, provider_harness(proposer=propose) as (transport, _):
        configure(r, tmp_path, transport, (resource,), grant=False)
        skills = r.work.world.skills
        assert dict(skills.restore_problems(dict(reversed(contracts.items())), authority=r.authority)) == active
        recover = r.work.agency.recover_report_results
        before = len(r.store.all('actions'))
        if series:
            review_series = r.work.agency.review_report_series
            restored = review_series(tool, resource, series)['results']
            assert restored == checked_series()
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                review_series(tool, resource, [series[0], series[0]])
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                recover(tool, resource, new)
        if series and follow_up is not None:
            plan = review_series(tool, resource, follow_up)
            assert [(i, part.data) for i, part in plan['pending']] == [
                (i, data) for i, data in enumerate(follow_up) if data not in series]
            assert (plan['results'] is None) == bool(plan['pending'])
            assert len(r.store.all('actions')) == before
            for i, part in plan['pending']:
                perform('complete-' + str(i), part.data, oracle(part.data))
                before += 1
                assert r.work.agency.missing_report_batches(tool, resource, part.data) == ()
            restored = review_series(tool, resource, follow_up)['results']
            assert restored == [oracle(data) for data in follow_up]
        if batch_bytes:
            missing = r.work.agency.missing_report_batches
            assert missing(tool, resource, pair, max_bytes=batch_bytes) == ()
            changed = [*pair[:-1], dict(pair[-1], revision=2)]
            pending, = missing(tool, resource, changed, max_bytes=batch_bytes)
            assert pending.data == changed[2:]
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                missing(tool, resource, pair[:2] * 2, max_bytes=batch_bytes)
            combined = recover(tool, resource, pair, max_bytes=batch_bytes)
            assert combined == collect(ids)
            with pytest.raises(CoreError, match='REPORT_RECEIPT_COVERAGE'):
                recover(tool, resource, pair[:2] * 2, max_bytes=batch_bytes)
        assert len(r.store.all('actions')) == before
        assert skills.codes.invoke(tool, other) == oracle(other) and len(calls) == (3 if reader else 2)
        skills.codes.retire(parser if reader else tool, authority=r.authority)
        with pytest.raises(CoreError, match='RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
            skills.codes.invoke(tool, pair)
        assert skills.codes.invoke(base, fallback) == oracle(fallback)
        if series or batch_bytes:
            with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED|RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
                if series:
                    review_series(tool, resource, series)
                else:
                    recover(tool, resource, pair, max_bytes=batch_bytes)
            with pytest.raises(CoreError, match='CURRENT_REALM_REVIEW_REQUIRED|RECORD_UNAVAILABLE|SKILL_NOT_ACTIVE'):
                if series:
                    checked_series()
                else:
                    collect(ids)
    if series:
        if follow_up is None:
            assert restored == list(receipts.values())
        return restored
    if batch_bytes:
        assert combined == answer
        return combined
    return next(iter(receipts.values())) if follow_up is None else list(receipts.values())


def slowest_steps(tmp_path, reports, *, totals=False, step_name=None, step_number=None, follow_up=None, batch_bytes=None, series=()):
    """Use an isolated reviewed interval reader on selected job steps."""
    lead = totals == 'lead-in'
    pooled = totals is True
    completed = totals in ('completed-job', 'completed-success')
    successful = totals in ('successful-step', 'completed-success')
    outcomes = ('success', 'failure') if totals == 'terminal' else ('success',)
    from datetime import datetime
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    calls = []

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        assert 'held-out' not in request.model_dump_json()
        calls.append(request)
        assert len(calls) <= 2
        expr = "max(data)"  # No ordering defined on records.
        if len(calls) == 2:
            assert request.role_input['diagnostic']
            expr = ("max([[utc_seconds(v['completed_at'])-utc_seconds(v['started_at']),-i,v] "
                    "for i,v in enumerate(data)])[2] if data else None")
            if totals:
                expr = ("sorted([[v['name'],sum(utc_seconds(x['completed_at'])-utc_seconds(x['started_at']) "
                        "for x in data if x['name']==v['name'])] for i,v in enumerate(data) "
                        "if sum(1 for p in data[:i] if p['name']==v['name'])==0])")
        return StructuredProposal(interpretation='Add intervals by name.' if totals else 'Choose the first longest interval.',
            source_refs=request.source_context_refs, skill_source='def transform(data): return ' + expr)

    keys = ('name', 'started_at', 'completed_at')

    def oracle(rows):
        if totals == 'jobs' and rows and 'jobs' in rows[0]:
            return [oracle([dict(name=j['name'], started_at=j['startedAt'], completed_at=j['completedAt'])
                            for j in row['jobs'] if j['conclusion'] == 'success']) for row in rows]
        if any('steps' in row for row in rows):
            groups = [[(dict(name=v['name'], started_at=row['started_at'], completed_at=v['started_at'])
                        if lead else {k:v[k] for k in keys}) for v in row['steps']
                       if ((type(v['number']) is int and v['number'] == step_number) if step_number is not None else
                           v['name'] == step_name if step_name else v['conclusion'] in outcomes)
                       and (not successful or v['conclusion'] == 'success')]
                      for row in rows if row['name'] == 'original-core-feedback'
                      and (not completed or row['status'] == 'completed')]
            return oracle(sum(groups, [])) if pooled else [oracle(group) for group in groups]
        if totals:
            from collections import Counter
            cost = Counter()
            for item in rows:
                delta = datetime.fromisoformat(item['completed_at']) - datetime.fromisoformat(item['started_at'])
                cost[item['name']] += int(delta.total_seconds())
            return [list(item) for item in sorted(cost.items())]
        return max(rows, default=None, key=lambda v:
            datetime.fromisoformat(v['completed_at']) - datetime.fromisoformat(v['started_at']))

    def intervals(n):
        return [dict(name=str(i), started_at='2026-01-01T00:00:00Z', completed_at=f'2026-01-01T00:00:{i:02}Z')
                for i in (n, 1, 3)]

    def group(n):
        sample = intervals(n)
        if step_name:
            sample[0]['name'] = step_name
            sample[1]['name'] = step_name + ' extra'
        if step_number is not None:
            sample[1]['name'] = sample[0]['name']
        if lead:
            sample[0]['started_at'] = sample[0].pop('completed_at')
        return dict(name='original-core-feedback', **({'started_at':'2025-12-31T23:59:58Z'} if lead else {}), steps=[
            *[dict(v, conclusion=outcomes[i % len(outcomes)], number=(step_number or 0) + i) for i, v in enumerate(sample)],
            dict(intervals(59)[0], conclusion='skipped', number=5),
            *([dict(sample[0], conclusion='failure', number=6)] if successful else [])])

    def examples(n):
        jobs = [group(n), dict(group(55), name='other'), group(n + 1)]
        if completed:
            jobs = [dict(row, status='completed') for row in jobs]
            jobs.insert(1, dict(group(56), status='in_progress'))
        return jobs

    problem = ('Sum seconds by name, return [name, seconds] pairs sorted by name. ' if totals else
               'Choose the first longest interval by completed_at minus started_at in seconds, or null if empty. ')
    if totals == 'jobs':
        def jobs(n):
            return dict(jobs=[dict(name=v['name'], startedAt=v['started_at'], completedAt=v['completed_at'],
                                   conclusion='success', status='completed') for v in intervals(n)] +
                             [dict(name='pending', conclusion='', completedAt='0001-01-01T00:00:00Z')])

        wrapped = (problem + 'For each report jobs keep only name, startedAt as started_at, '
                   'completedAt as completed_at where jobs.conclusion == "success"')
        return _exercise_adaptation(tmp_path, propose, calls, oracle, problem, [intervals(7), intervals(12)],
            wrapped, [[jobs(2), jobs(3)], [jobs(4)]], 'input_field', reports, [jobs(15)], reports[::-1],
            intervals(9), [[dict(jobs(2), run=17)], [jobs(7)]], wrapped.replace('as started_at', 'as name'))

    grouping = '跨报告合并' if pooled else '每份报告'
    wrapped = (problem + grouping + ' steps 仅取 name, started_at, completed_at '
               '筛选 steps.conclusion == "success" 且 name == "original-core-feedback"')
    if totals == 'terminal':
        wrapped = wrapped.replace('== "success"', 'in ["success", "failure"]')
    if step_number is not None:
        wrapped = wrapped.replace('steps.conclusion == "success"', f'steps.number == {step_number}')
    if step_name:
        predicate = f'steps.name == "{step_name}"'
        if successful:
            predicate += ' 且 steps.conclusion == "success"'
        wrapped = wrapped.replace('steps.conclusion == "success"', predicate)
    if lead:
        wrapped = wrapped.replace('started_at, completed_at', 'row.started_at as started_at, started_at as completed_at')
    if completed:
        wrapped += ' 且 status == "completed"'
    meta = group(2)
    meta['steps'][1 if step_number is not None else 0]['number'] = 100
    return _exercise_adaptation(tmp_path, propose, calls, oracle, problem, [intervals(7), intervals(12)],
        wrapped, [examples(2), examples(4)], 'input_field', reports, examples(15), reports[::-1],
        intervals(9), [[meta, group(3)]] if pooled else [[meta], [group(7)]], wrapped.replace('completed_at 筛选', 'number 筛选'),
        follow_up=follow_up, batch_bytes=batch_bytes, series=series)


def sampled_steps(tmp_path, snapshots, follow_up=None):
    from datetime import datetime
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    calls = []
    name = 'Affected source integration checks'
    problem = ('Return elapsed seconds and a finished flag for each interval. '
               'A null start means elapsed time is unknown. For a null end use the supplied sample time. ')

    def propose(request):
        if request.cognitive_role != 'SKILL':
            return propose_from_context(request)
        assert 'held-out' not in request.model_dump_json()
        calls.append(request)
        assert len(calls) <= 2
        end = "v['completed_at']"
        if len(calls) == 2:
            assert request.role_input['diagnostic']
            end = "v['sampled'] if v['completed_at'] == None else v['completed_at']"
        return StructuredProposal(interpretation=problem, source_refs=request.source_context_refs,
            skill_source=f"def transform(data): return [[None if v['started_at'] == None else "
                         f"utc_seconds({end})-utc_seconds(v['started_at']), v['completed_at'] != None] for v in data]")

    def oracle(rows):
        if rows and 'steps' in rows[0]:
            return [oracle([dict(started_at=s['started_at'], completed_at=s['completed_at'],
                                 sampled=r['observed_at']) for s in r['steps'] if s['name'] == name])
                    for r in rows if r['name'] == 'original-core-feedback']
        def seconds(row):
            stopped = row['completed_at'] is not None
            if row['started_at'] is None:
                return [None, stopped]
            end = datetime.fromisoformat(row['completed_at' if stopped else 'sampled'])
            return [int((end - datetime.fromisoformat(row['started_at'])).total_seconds()), stopped]
        return [seconds(r) for r in rows]

    def example(n):
        return [dict(started_at=start, sampled=f'2026-10-02T00:00:{n:02}Z', completed_at=end)
                for start, end in (('2026-10-01T23:59:58Z', None),
                                   ('2026-10-01T23:59:58Z', f'2026-10-02T00:00:{n-1:02}Z'),
                                   (None, None))]

    def job(n, i):
        row = example(n)[i]
        sampled = row.pop('sampled')
        return dict(name='original-core-feedback', observed_at=sampled,
                    steps=[dict(row, name=name), dict(row, name='other')])

    def group(n):
        return [job(n, 0), dict(job(n, 1), name='other'), job(n, 1), job(n, 2)]

    wrapped = (problem + '每份报告 steps 仅取 started_at, completed_at, row.observed_at as sampled '
               f'筛选 steps.name == "{name}" 且 name == "original-core-feedback"')
    return _exercise_adaptation(tmp_path, propose, calls, oracle, problem, [example(10), example(12)],
        wrapped, [group(5), group(7)], 'input_field', snapshots[0], group(19), snapshots[0][::-1], example(16),
        [group(5), [job(13, 0), job(7, 1)]], wrapped.replace('row.observed_at', 'observed_at'),
        series=snapshots, follow_up=follow_up)


def test_review_in_progress_and_finished_intervals_without_guessing_missing_clocks(tmp_path):
    def snapshot(end):
        row = dict(started_at='2026-12-31T23:59:59Z', completed_at=end)
        return [dict(name='original-core-feedback', observed_at='2027-01-01T00:00:02Z',
                     steps=[dict(row, name='Affected source integration checks'), dict(row, name='other')]),
                dict(name='other', steps=[])]
    waiting, finished = snapshot(None), snapshot('2027-01-01T00:00:01Z')
    queued = snapshot(None)
    queued[0]['steps'][0]['started_at'] = None
    assert sampled_steps(tmp_path, [waiting], [queued, waiting, finished]) == [
        [[[None, False]]], [[[3, False]]], [[[2, True]]]]


def test_same_named_steps_use_an_explicit_integer_only(tmp_path):
    def step(number):
        return dict(name='store results', started_at='2027-01-01T00:00:01Z',
                    completed_at='2027-01-01T00:00:05Z', number=number)

    rows = [dict(name='original-core-feedback', steps=[step(2), step(1)]),
            dict(name='other', steps=[step(1)])]
    assert slowest_steps(tmp_path, rows, totals='numbered', step_number=1) == [[['store results', 4]]]


def test_job_to_step_elapsed_time_projects_only_the_named_report_clock(tmp_path):
    step = dict(name='Integration test', started_at='2027-01-01T00:00:21Z', conclusion=None)
    job = dict(name='original-core-feedback', started_at='2026-12-31T23:59:59Z', steps=[step])
    later = dict(job, started_at='2026-12-31T23:59:56Z')
    assert slowest_steps(tmp_path, [job, later], totals='lead-in', step_name=step['name']) == [
        [[step['name'], 22]], [[step['name'], 25]]]


def test_completed_job_and_step_are_selected_before_reading_timestamps(tmp_path):
    name = 'Integration test'
    step = dict(name=name, started_at='2026-12-30T23:59:59Z', completed_at='2026-12-31T00:00:10Z')
    report = dict(name='original-core-feedback', status='completed', steps=[step, dict(step, name='setup')])
    partial = dict(report, status='in_progress', steps=[dict(step, completed_at=None)])
    reports = [dict(report, name='other'), partial, report,
               dict(report, steps=[dict(step, completed_at='2026-12-31T00:00:11Z')])]
    assert slowest_steps(tmp_path, reports, totals='completed-job', step_name=name,
                         follow_up=[partial, report]) == [[[[name, 11]], [[name, 12]]], [[[name, 11]]]]


def test_successful_steps_of_completed_jobs_keep_empty_reports(tmp_path):
    name = 'Integration test'
    check = dict(name=name, started_at='2026-12-31T01:00:00Z', completed_at='2026-12-31T01:06:50Z')
    job = dict(name='original-core-feedback', status='completed', steps=[dict(check, conclusion='success')])
    failed = dict(job, steps=[dict(check, conclusion='failure')])
    pending = dict(job, status='in_progress', steps=[dict(check, conclusion=None, completed_at=None)])
    reports = [pending, job, failed, dict(job, name='other')]
    assert slowest_steps(tmp_path, reports, totals='completed-success', step_name=name,
                         series=(reports, [pending], [failed], [failed, job])) == [
        [[[name, 410]], []], [], [[]], [[], [[name, 410]]]]


def test_completed_snapshots_only_request_changed_report_inputs_after_restart(tmp_path):
    name = 'Review'
    check = dict(name=name, started_at='2027-01-01T00:00:00Z', completed_at='2027-01-01T00:00:19Z')
    job = dict(name='original-core-feedback', status='completed', steps=[dict(check, conclusion='success')])
    pending = dict(job, status='in_progress', steps=[dict(check, conclusion=None, completed_at=None)])
    failed = dict(job, steps=[dict(check, conclusion='failure')])
    finished = dict(job, steps=[dict(check, conclusion='success', completed_at='2027-01-01T00:00:32Z')])
    assert slowest_steps(tmp_path, [failed], totals='completed-success', step_name=name,
                         series=([pending], [failed], [job]), follow_up=([finished], [failed], [job])) == [
        [[[name, 32]]], [[]], [[[name, 19]]]]


def test_pending_report_is_checked_in_addition_to_independent_positive_transfers(tmp_path):
    name = 'Integration'
    step = dict(name=name, started_at='2027-01-01T00:00:00Z', completed_at='2027-01-01T00:00:19Z')
    job = dict(name='original-core-feedback', status='completed', steps=[dict(step, conclusion='success')])
    pending = dict(job, status='in_progress', steps=[dict(step, conclusion=None, completed_at=None)])
    assert slowest_steps(tmp_path, [pending], totals='completed-success', step_name=name,
                         series=([pending], [job])) == [[], [[[name, 19]]]]


def test_failed_report_is_checked_in_addition_to_independent_positive_transfers(tmp_path):
    name = 'Check installation'
    step = dict(name=name, started_at='2027-01-01T00:00:00Z', completed_at='2027-01-01T00:00:19Z')
    job = dict(name='original-core-feedback', status='completed', steps=[dict(step, conclusion='success')])
    failed = dict(job, steps=[dict(step, conclusion='failure')])
    assert slowest_steps(tmp_path, [failed], totals='completed-success', step_name=name,
                         series=([failed], [job])) == [[[]], [[[name, 19]]]]


def test_independent_reports_keep_their_order_across_bounded_actions(tmp_path):
    name = 'Run nightly/build@v3'
    reports = [dict(name='original-core-feedback', steps=[
        dict(name=name, conclusion='success', started_at='2026-01-01T00:00:00Z',
             completed_at=f'2026-01-01T00:00:{n:02}Z', description='项目' * 90)])
        for n in (23, 19, 30, 24)]
    assert slowest_steps(tmp_path, reports, totals='successful-step', step_name=name, batch_bytes=1800) == [
        [[name, n]] for n in (23, 19, 30, 24)]


def test_reviewed_intervals_select_the_entire_step_name(tmp_path):
    name = 'Review compiled sources'
    check = dict(name=name, started_at='2026-01-01T00:00:00Z', completed_at='2026-01-01T00:06:36Z')
    report = dict(name='original-core-feedback', steps=[dict(check, conclusion='failure'),
                  dict(check, name='Review compiled'), dict(check, name=name + ' again')])
    other = dict(report, steps=[dict(check, conclusion='success', completed_at='2026-01-01T00:03:54Z')])
    assert slowest_steps(tmp_path, [report, other], totals='per-report',
                         step_name=name) == [[[name, 396]], [[name, 234]]]


@pytest.mark.parametrize('name', ['Review compiled sources', 'Run build/cache@v2.1'])
def test_reviewed_intervals_require_both_step_and_outcome(tmp_path, name):
    check = dict(name=name, started_at='2026-01-01T00:00:00Z', completed_at='2026-01-01T00:06:36Z')
    report = dict(name='original-core-feedback', steps=[dict(check, conclusion='failure'),
                  dict(check, name=name + ' extra', conclusion='success'),
                  dict(check, name='Post ' + name, conclusion='success'),
                  dict(check, name=name + '0', conclusion='success'),
                  dict(name=name, conclusion=None, completed_at=None)])
    other = dict(report, steps=[dict(check, conclusion='success', completed_at='2026-01-01T00:03:54Z')])
    assert slowest_steps(tmp_path, [report, other], totals='successful-step',
                         step_name=name, follow_up=[other]) == [[[], [[name, 234]]], [[[name, 234]]]]


def test_reviewed_intervals_can_read_explicit_job_aliases(tmp_path):
    job = dict(name='checks', startedAt='2026-12-29T05:20:00Z', completedAt='2026-12-29T05:21:04Z',
               conclusion='success', started_at='unrelated')
    reports = [dict(jobs=[job, dict(job, conclusion='skipped')]), dict(jobs=[dict(job, name='setup')])]
    assert slowest_steps(tmp_path, reports, totals='jobs') == [[['checks', 64]], [['setup', 64]]]


def test_step_costs_include_failed_checks_only_when_requested(tmp_path):
    check = dict(name='test', started_at='2026-01-01T00:00:00Z', completed_at='2026-01-01T00:11:42Z')
    report = dict(name='original-core-feedback', steps=[dict(check, conclusion='failure'),
                  dict(check, conclusion='skipped'), dict(conclusion=None)])
    other = dict(report, steps=[dict(check, conclusion='success', completed_at='2026-01-01T00:07:27Z')])
    assert slowest_steps(tmp_path, [report, other], totals='terminal') == [[['test', 702]], [['test', 447]]]


def test_step_costs_across_runs_use_only_selected_fields(tmp_path):
    step = dict(name='compile', started_at='2026-12-29T05:20:00Z', completed_at='2026-12-29T05:20:04Z',
                conclusion='success', number=1)
    report = dict(name='original-core-feedback', steps=[step, dict(step, name='checks', number=2)])
    other = dict(report, steps=[dict(step, completed_at='2026-12-29T13:20:12+08:00'),
                                dict(step, conclusion='skipped')])
    assert slowest_steps(tmp_path, [report, other, dict(report, name='client')], totals=True) == [
        ['checks', 4], ['compile', 16]]


def test_step_names_can_identify_a_column_inside_each_report(tmp_path):
    step = dict(name='check', started_at='2026-12-29T11:02:20Z', completed_at='2026-12-29T11:03:00Z',
                conclusion='success')
    report = dict(name='original-core-feedback', steps=[step, dict(step, name='setup')])
    second = dict(report, steps=[dict(step, completed_at='2026-12-29T11:05:00Z'), step])
    # Pending steps have an explicit null conclusion. Neither their
    # unfinished timestamps nor an unnamed sibling enter the transform.
    report['steps'].append(dict(step, completed_at=None, conclusion=None))
    assert slowest_steps(tmp_path, [report, dict(report, name=None), second], totals='per-report') == [
        [['check', 40], ['setup', 40]], [['check', 200]]]


def test_adapter_excludes_metadata_from_selected_records_and_independence(tmp_path):
    times = [('2026-12-29T05:20:00Z', '2026-12-29T05:20:05Z'),
             ('2026-12-29T13:21:00+08:00', '2026-12-29T05:21:05Z')]
    steps = [dict(name=str(i), started_at=start, completed_at=end, conclusion='success', number=i)
             for i, (start, end) in enumerate(times)]
    skipped = dict(steps[0], conclusion='skipped', completed_at='2026-12-29T05:23:00Z')
    reports = [dict(name='original-core-feedback', steps=rows) for rows in ([skipped, *steps], [skipped])]
    assert slowest_steps(tmp_path, reports) == [dict(name='0', started_at=times[0][0], completed_at=times[0][1]), None]


def test_job_overlap_separately_for_each_report(tmp_path):
    runs = [{'jobs': _jobs((3, 9), (5, 9))}, {'jobs': _jobs((6, 10), (11, 12))}]
    assert concurrent_seconds(tmp_path, runs, separate=True) == [4, 0]


def test_overlap_per_report_only_counts_successful_jobs(tmp_path):
    mixed = [dict(job, conclusion=status) for job, status in zip(
        _jobs((1, 9), (3, 8), (4, 11)), ('success', 'failure', 'success'))]
    runs = [{'jobs': mixed}, {'jobs': [mixed[1]]}, {'jobs': mixed[:2]}]
    assert concurrent_seconds(tmp_path, runs, separate=True, successful=True) == [5, 0, 0]


def test_per_report_overlap_ignores_partial_runs_and_failed_jobs(tmp_path):
    jobs = [dict(job, conclusion=status) for job, status in zip(
        _jobs((1, 12), (3, 8), (4, 11)), ('success', 'failure', 'success'))]
    runs = [dict(status='in_progress', jobs=jobs), dict(status='completed', jobs=jobs),
            dict(status='completed', jobs=jobs[:2])]
    assert concurrent_seconds(tmp_path, runs, separate=True, successful=True, completed=True) == [7, 0]


@pytest.mark.parametrize('each', ['flatten', 'map'])
def test_projection_requires_outer_input_even_when_parent_shadows_it(each):
    from nana_core.continuity.open_agency.code_skills import InputField
    field = InputField(parent='parent', field='jobs', each=each)
    with pytest.raises(CoreError, match='SKILL_INPUT_FIELD_UNAVAILABLE'):
        field.apply('def transform(data): return sum(data for data in [1,2])')


def test_report_overlap_with_unconverted_timestamps(tmp_path):
    # Two intervals overlap across midnight, with different explicit offsets.
    jobs = [dict(startedAt='2026-12-27T23:59:56Z', completedAt='2026-12-28T00:00:04Z', conclusion='success'),
            dict(startedAt='2026-12-28T07:59:58+08:00', completedAt='2026-12-28T08:00:07+08:00', conclusion='success'),
            dict(startedAt=None, completedAt=None, conclusion='failure')]
    runs = [dict(status='completed', jobs=jobs), dict(status='in_progress', jobs=[{}]),
            dict(status='completed', jobs=jobs[2:])]
    assert concurrent_seconds(tmp_path, runs, separate=True, successful=True, completed=True, iso=True) == [6, 0]


def test_overlap_includes_failed_jobs_within_completed_reports(tmp_path):
    jobs = [dict(startedAt='2026-12-27T23:59:56Z', completedAt='2026-12-28T00:00:04Z', conclusion='success'),
            dict(startedAt='2026-12-28T07:59:58+08:00', completedAt='2026-12-28T08:00:07+08:00', conclusion='failure')]
    runs = [dict(status='in_progress', jobs=[{}]), dict(status='completed', jobs=jobs),
            dict(status='completed', jobs=jobs[1:])]
    assert concurrent_seconds(tmp_path, runs, separate=True, completed=True, iso=True) == [6, 0]


def test_job_overlap_across_reports(tmp_path):
    assert concurrent_seconds(tmp_path, [
        {'jobs': _jobs((3, 9), (5, 9))}, {'jobs': _jobs((6, 10), (11, 12))}]) == 4


def _jobs(*pairs):
    return [dict(name='test', startedAt=a, completedAt=b) for a, b in pairs]


def test_overlap_from_selected_ci_log_rows(tmp_path):
    log = ('original-core-feedback\t1\t9\nclient-feedback\t1\t20\n'
           'original-core-feedback\t4\t10\noriginal-core-feedback\t7\t9')
    assert concurrent_seconds(tmp_path, log) == 5


def test_overlap_of_named_jobs_across_finished_runs(tmp_path):
    def run(start, end, status='completed'):
        return dict(status=status, jobs=[
            dict(name='original-core-feedback', startedAt=start, completedAt=end),
            dict(name='other', startedAt=None, completedAt=None)])
    runs = [run('2026-12-28T21:39:28Z', '2026-12-28T21:46:25Z'),
            run('2026-12-28T21:40:15Z', '2026-12-28T21:45:25Z'),
            run('2026-12-29T05:42:16+08:00', '2026-12-29T05:48:07+08:00'),
            run('2026-12-28T23:53:33Z', '0001-01-01T00:00:00Z', 'in_progress')]
    assert concurrent_seconds(tmp_path, runs, selected_jobs=True, completed=True, iso=True) == 370


def test_only_selected_steps_contribute_to_ci_overlap(tmp_path):
    reports = [{'name': 'original-core-feedback', 'steps': _jobs((0, 4), (5, 10))},
               {'name': 'client-feedback', 'steps': _jobs((0, 10))},
               {'name': 'original-core-feedback', 'steps': _jobs((2, 7))}]
    assert concurrent_seconds(tmp_path, reports) == 4


def test_select_jobs_inside_runs_before_measuring_overlap(tmp_path):
    runs = [{'run': 'a', 'jobs': [dict(name='original-core-feedback', startedAt=1, completedAt=9),
                                  dict(name='client-feedback', startedAt=0, completedAt=11)]},
            {'run': 'b', 'jobs': [dict(name='original-core-feedback', startedAt=4, completedAt=10)]}]
    assert concurrent_seconds(tmp_path, runs, selected_jobs=True) == 5


def test_select_jobs_only_within_successful_runs(tmp_path):
    runs = [{'conclusion':'success', 'jobs':[dict(name='original-core-feedback', startedAt=1, completedAt=9),
                                             dict(name='other', startedAt=0, completedAt=12)]},
            {'conclusion':'failure', 'jobs':[dict(name='original-core-feedback', startedAt=0, completedAt=9)]},
            {'conclusion':'success', 'jobs':[dict(name='original-core-feedback', startedAt=4, completedAt=10)]}]
    assert concurrent_seconds(tmp_path, runs, selected_jobs=True, successful=True) == 5


def concurrent_seconds(tmp_path, reports, *, selected_jobs=False, successful=False, separate=False, completed=False, iso=False):
    from collections import Counter
    from datetime import datetime, timezone
    from nana_core.continuity.world_loop.cognition import StructuredProposal
    from nana_core.continuity.world_loop.harness import propose_from_context

    def flatten(data):
        if 'steps' in data[0]:
            return [step for row in data if row['name'] == 'original-core-feedback' for step in row['steps']]
        return [job for row in data if not completed or row['status'] == 'completed'
                if not successful or row['conclusion'] == 'success' for job in row['jobs']
                if not selected_jobs or job['name'] == 'original-core-feedback']

    def read_jobs(log):
        import csv
        return [dict(name=name, startedAt=int(start), completedAt=int(end))
                for name, start, end in csv.reader(log.splitlines(), delimiter='\t')
                if name == 'original-core-feedback']

    def oracle(data):
        if isinstance(data, dict):
            data = read_jobs(data['stdout'])
        if separate and data and 'jobs' in data[0]:
            return [oracle([j for j in row['jobs'] if j['conclusion'] == 'success'] if successful else row['jobs'])
                    for row in data if not completed or row['status'] == 'completed']
        if not data:
            return 0
        jobs = flatten(data) if 'jobs' in data[0] or 'steps' in data[0] else data
        def seconds(value):
            return int(datetime.strptime(value, '%Y-%m-%dT%H:%M:%S%z').timestamp()) if iso else value

        ticks = Counter(t for job in jobs for t in range(seconds(job['startedAt']), seconds(job['completedAt'])))
        return sum(count >= 2 for count in ticks.values())

    calls = []

    def propose(req):
        if req.cognitive_role != 'SKILL':
            return propose_from_context(req)
        assert 'held-out' not in req.model_dump_json()
        calls.append(req)
        if isinstance(reports, str) and len(calls) == 3:
            expr = ("[{'startedAt':int(x[1]),'completedAt':int(x[2]),'name':x[0]} "
                    "for line in data.split('\\n') for x in [line.split('\\t')] "
                    "if len(x)==3 and x[0]=='original-core-feedback']")
            return StructuredProposal(interpretation='Read named job intervals.',
                source_refs=req.source_context_refs, skill_source='def transform(data): return ' + expr)
        assert len(calls) <= 2
        # Pairwise overlaps overcount intervals with three or more running jobs.
        expr = ("sum(max(0,min(a['completedAt'],b['completedAt'])-max(a['startedAt'],b['startedAt'])) "
                "for i,a in enumerate(data) for b in data[i+1:])")
        if len(calls) == 2:
            assert req.role_input['diagnostic']
            expr = ("sum(times[i+1]-t for times in [sorted(v for j in data for v in "
                    "[j['startedAt'],j['completedAt']])] for i,t in enumerate(times[:-1]) "
                    "if sum(j['startedAt'] <= t < j['completedAt'] for j in data) >= 2)")
        if iso:
            expr = ("sum(value for data in [[{'startedAt': utc_seconds(j['startedAt']), "
                    "'completedAt': utc_seconds(j['completedAt'])} for j in data]] for value in [" + expr + "])")
        return StructuredProposal(interpretation='Measure elapsed time once per segment.',
            source_refs=req.source_context_refs, skill_source='def transform(data): return ' + expr)

    need = ('Count integer seconds with two or more simultaneous jobs using startedAt inclusive '
            'and completedAt exclusive. ')
    base = [_jobs((1, 8), (3, 10), (4, 6)), _jobs((2, 5), (5, 8))]
    if separate and (successful or completed):
        if iso:
            need += 'Times have second precision and explicit UTC offsets. '

        def passed(jobs):
            result = [dict(j, conclusion='success') for j in jobs]
            if iso:
                for j in result:
                    j.pop('name', None)
                    for name in ('startedAt', 'completedAt'):
                        if type(j[name]) is int:
                            j[name] = datetime.fromtimestamp(j[name], timezone.utc).isoformat()
            return result
        base = [passed(jobs) for jobs in base]

        def group(jobs, end=30):
            row = {'jobs': passed(jobs)}
            if successful:
                row['jobs'].append(dict(_jobs((0, end))[0], conclusion='failure'))
            else:
                row['jobs'][-1]['conclusion'] = 'failure'
            return dict(row, status='completed') if completed else row

        samples = [[group(_jobs((1, 5), (3, 6))), group(_jobs((2, 4), (5, 7)))],
                   [group(_jobs((3, 10), (7, 12), (8, 9)))]]
        predicates = ['jobs.conclusion == "success"'] if successful else []
        if completed:
            predicates.append('status == "completed"')
            samples[0].insert(1, dict(status='in_progress', jobs=passed(_jobs((0, 80), (0, 70)))))
        request = need + 'Use jobs for each report where ' + ' and '.join(predicates) + '.'
        if successful:
            duplicates = [[group(base[0])], [group(samples[0][0]['jobs'][:-1], 51)]]
        else:
            duplicates = [[dict(status='completed', jobs=base[0])], [dict(samples[0][0], run=51)]]
        return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
            request, samples, 'input_field', reports, [group(_jobs((6, 15), (11, 14)))],
            reports[::-1], base[0], duplicates,
            request.replace('success' if successful else 'completed', 'cancelled'))

    if isinstance(reports, str):
        extract = 'Read original-core-feedback only from TSV columns name, startedAt and completedAt as job records.'
        def report(raw):
            return dict(stdout=raw, stderr='original-core-feedback\t1\t8')
        reader = (extract, ['client-feedback\t2\t6\noriginal-core-feedback\t3\t7',
                            'original-core-feedback\t2\t9\noriginal-core-feedback\t1\t4'], read_jobs)
        samples = [report('original-core-feedback\t1\t5\nclient-feedback\t2\t5'),
                   report('original-core-feedback\t2\t8\noriginal-core-feedback\t4\t7')]
        return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
            need + extract + ' Read stdout.', samples, 'input_pipeline', report(reports),
            report('original-core-feedback\t0\t7'), report('\n'.join(reversed(reports.splitlines()))),
            read_jobs(reports), [dict(samples[0], code=1)], 'Read stderr only.', reader=reader)

    if separate:
        def grouped(*series):
            return [{'jobs': jobs, 'other': _jobs((1, 5))} for jobs in series]

        samples = [grouped(_jobs((2, 9), (0, 7)), _jobs((4, 12), (8, 11), (9, 14))),
                   grouped(_jobs((0, 4), (4, 9)))]
        return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
            need + 'Use jobs for each report.', samples, 'input_field', reports,
            grouped(_jobs((6, 15), (11, 14))), reports[::-1], reports[0]['jobs'],
            [grouped(base[0]), [dict(samples[0][1], run='unrelated')]], need + 'Use other for each report.')

    if 'steps' in reports[0]:
        def bundle(steps):
            return [{'name':'original-core-feedback', 'steps':steps[:1]},
                    {'name':'client-feedback', 'steps':_jobs((0, 20))},
                    {'name':'original-core-feedback', 'steps':steps[1:]}]

        samples = [bundle(_jobs((2, 9), (0, 7))), bundle(_jobs((4, 12), (8, 11), (9, 14)))]
        request = need + 'Flatten steps across rows where name == "original-core-feedback".'
        return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
            request, samples, 'input_field', reports, bundle(_jobs((6, 15), (11, 14))),
            reports[::-1], flatten(reports),
            [bundle(base[0]), [*samples[0], {'name':'client-feedback','steps':_jobs((1, 3))}]],
            request.replace('original-core-feedback', 'absent'))

    if selected_jobs:
        def encoded(jobs):
            if not iso:
                return jobs
            return [dict(j, **{k:datetime.fromtimestamp(j[k], timezone.utc).isoformat()
                               for k in ('startedAt', 'completedAt')}) for j in jobs]

        if iso:
            need += 'Times have second precision and explicit UTC offsets. '
            base = [encoded(jobs) for jobs in base]

        def bundle(jobs):
            selected = [dict(job, name='original-core-feedback') for job in encoded(jobs)]
            rows = [{'jobs': selected[:1] + encoded(_jobs((0, 17)))}, {'jobs': selected[1:]}]
            if completed:
                rows = [dict(row, status='completed') for row in rows]
                rows.append(dict(status='in_progress', jobs=[dict(selected[0], completedAt=None)]))
            if successful:
                rows = [dict(row, conclusion='success') for row in rows]
                rows.append({'conclusion':'failure', 'jobs':[dict(selected[0], startedAt=0, completedAt=19)]})
            return rows

        request = need + 'Flatten jobs across reports where jobs.name == "original-core-feedback".'
        if completed:
            request = need + '跨报告合并 jobs，筛选 status == "completed" 且 jobs.name == "original-core-feedback"。'
        elif successful:
            request = request.replace('where ', 'where conclusion == "success" and ')
        samples = [bundle(_jobs((2, 9), (0, 7))), bundle(_jobs((4, 12), (8, 11), (9, 14)))]
        extra = {'status':'completed'} if completed else {'conclusion':'success'} if successful else {}
        return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
            request, samples, 'input_field', reports, bundle(_jobs((6, 15), (11, 14))),
            reports[::-1], flatten(reports),
            [[*samples[0], dict(extra, jobs=_jobs((20, 26)))], [dict(extra, jobs=flatten(samples[1]))]],
            request.replace('jobs.name', 'name'))

    def wrap(jobs):
        return [{'jobs': jobs[:1], 'ignored': jobs}, {'jobs': jobs[1:]}]

    examples = [wrap(_jobs((2, 9), (0, 7))), wrap(_jobs((4, 12), (8, 11), (9, 14)))]
    return _exercise_adaptation(tmp_path, propose, calls, oracle, need, base,
        need + 'Flatten jobs across reports.', examples, 'input_field', reports,
        wrap(_jobs((6, 15), (11, 14))), reports[::-1], flatten(reports),
        [wrap(base[0]), [{'jobs': flatten(examples[1]), 'run': 5}]], need + 'Flatten ignored across reports.')
