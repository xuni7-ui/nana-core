from nana_core.life.application import LifeApplication
from nana_core.continuity.memory import MemoryService
from .conftest import advance


def test_no_input_real_work_learning_and_later_reuse_happen_in_single_runtime(app):
    rows=advance(app,100)
    assert len(list((app.home/'reports').glob('*.md')))==2
    assert all(g['state']=='COMPLETED' for g in app.runtime.store.all('goals'))
    assert app.runtime.store.db.execute("SELECT 1 FROM experiences WHERE outcome='FAILURE'").fetchone()
    assert app.runtime.store.db.execute("SELECT state FROM lessons").fetchone()[0]=='ACTIVE'
    assert app.runtime.store.db.execute("SELECT verdict FROM strategy_assessments").fetchone()[0]=='SUCCESS'
    assert app.runtime.store.db.execute("SELECT count(*) FROM cognitive_requests").fetchone()[0]==0
    assert any(x and x.get('cycle') and x['cycle'].intention.self_generated for x in rows)
    assert app.status()['view']['resources']['calls']==0


def test_pause_reactive_preemption_restart_and_no_regrant(app):
    advance(app,2);before=app.runtime.store.all('jobs');app.pause()
    advance(app,10);assert before==app.runtime.store.all('jobs')
    response=app.chat('今天只是吐槽一下。',message_id='one')
    assert response['mode']=='VENT' and response['intention']=='SOCIAL_INTERACTION'
    assert before==app.runtime.store.all('jobs')
    ident=app.runtime.identity_id;count=len(app.runtime.store.all('grants'));home=app.home;clock=app.clock
    app.close()
    with LifeApplication(home,clock=clock) as reopened:
        assert reopened.runtime.identity_id==ident and reopened.runtime.work.paused
        assert len(reopened.runtime.store.all('grants'))==count
        assert reopened.chat('今天只是吐槽一下。',message_id='one')['state']=='ALREADY_REVIEWED_NO_REPLAY'
        reopened.pause(False);advance(reopened,100)
        assert len(list((home/'reports').glob('*.md')))==2


def test_source_deletion_and_revocation_fence_future_work(app):
    advance(app,100)
    root=app.runtime.store.db.execute("SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id WHERE e.source_reference LIKE 'input:%' ORDER BY e.rowid LIMIT 1").fetchone()[0]
    assert app.work.assess_later_use() is None # already independently assessed once
    MemoryService(app.runtime.store,app.runtime.authority).forget(root,app.runtime.authority)
    from nana_core.continuity.subject.growth_life import opportunities
    assert not opportunities(app.runtime.store,scope='project-work',privacy_classes=('PROJECT',))
    app.revoke();before=len(app.runtime.store.all('actions'));advance(app,20)
    assert len(app.runtime.store.all('actions'))==before


def test_later_project_use_does_not_qualify_a_different_private_lesson_with_the_same_method(app):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.subject import SubjectInput
    from nana_core.continuity.subject.opportunities import ConcernCue

    advance(app, 100)
    app.pause()
    runtime = app.runtime
    learning = runtime.work.open_learning
    assessed = runtime.store.all('strategy_assessments')
    assert len(assessed) == 1 and assessed[0]['verdict'] == 'SUCCESS'
    spec = learning.specs['learn.python-api']
    text = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='PRIVATE_INTEREST', topic_key='private-api',
                      program_id=spec.learning_key, possible_behaviors=('LEARN',)).model_dump_json()
    memory = MemoryService(runtime.store)
    now = runtime.clock.utc_now_us()
    evidence = memory.capture(EvidenceInput(provenance=Provenance(domain='SYNTHETIC_ONLY',
        source_namespace='synthetic.private-api', source_reference='interest', source_kind='MODEL_DERIVATION'),
        privacy_class='PERSONAL', observed_time_us=now, text=text))
    reason = memory.add(MemoryCandidate(entity_id='project-user', scope='project-work',
        source_evidence_id=evidence, memory_type=MemoryType.EPISODIC, epistemic_kind='BELIEF', text=text,
        predicate_key='concern.private-api'))
    event = SubjectInput(source_key='synthetic.private-api', kind='WAKE', origin='SELF_WAKE', scope='project-work',
        entity_id='project-user', privacy_class='PERSONAL', observed_at_us=now, source_memory_ids=(reason,))
    cycle = runtime.subject.run(event)
    work_id = runtime.work.after_cycle(cycle, event)['learning_work_id']
    for _ in range(12):
        if runtime.store.one('jobs', work_id)['state'] == 'DONE':
            break
        learning.slice()
    assert runtime.store.one('jobs', work_id)['state'] == 'DONE'
    primary = learning.strategy('python-api', 'project-work', max_privacy_class='PROJECT')
    private = learning.strategy('python-api', 'project-work')
    assert primary[0] != private[0] and primary[1] == private[1] == 'PYTHON_AST_API'
    assert app.work.assess_later_use() is None
    assert runtime.store.all('strategy_assessments') == assessed


def test_project_reuse_is_bound_to_the_planned_inventory_when_another_goal_checks_the_same_file(app):
    import json

    from nana_core.continuity.open_agency.service import OpenGoalPolicy
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.opportunities import ConcernCue

    runtime = app.runtime
    material = app.config.materials[1]
    app.work.run_until(lambda: (app.work.goal_for(material.material_id) or {}).get('state') == 'COMPLETED')
    assert not runtime.store.all('strategy_assessments')
    goal = app.work.goal_for(material.material_id)
    inventory = runtime.store.db.execute("SELECT * FROM actions WHERE goal_id=? AND capability='world.compute'",
                                         (goal['goal_id'],)).fetchone()
    runtime.work.activity_source = None

    # A second approved objective independently inspects the exact same file.
    # Its receipt is valid, but it belongs to a different C decision and plan.
    primary = app.work.objects[material.material_id]
    check = primary.model_copy(update={'objective_id':primary.objective_id+'-review',
                                       'desired':('indexed',), 'operators':primary.operators[:2]})
    agency = runtime.work.agency
    agency.policy = OpenGoalPolicy((*agency.policy.objectives.values(), check))
    reason = ConcernCue(cue_kind='OPEN_LOOP', topic_key=check.objective_id,
                        motivation_source=check.motivation_source, program_id=check.objective_id)
    source = capture(runtime, 'review-same-file', reason.model_dump(mode='json'), kind='MODEL_DERIVATION',
                     parents=(app.work.request(material.material_id),), predicate='concern.'+check.objective_id)
    post(runtime, 'review-same-file', (source,), task_class=check.task_domain)
    other_query = ("SELECT * FROM actions WHERE resource=? AND capability='world.compute' "
                   "AND state='SUCCEEDED' AND goal_id!=?")
    params = (inventory['resource'], goal['goal_id'])
    app.work.run_until(lambda: runtime.store.db.execute(other_query, params).fetchone() is not None)
    other = runtime.store.db.execute(other_query, params).fetchone()
    kernel = agency.realization.kernel
    assert other['plan_id'] != inventory['plan_id']
    assert json.loads(kernel.payload(other, 'result_json'))['method'] == 'PYTHON_AST_API'

    found = app.work.assess_later_use()
    assert found is not None and found['later_use_assessment_id']
    assessment, = runtime.store.all('strategy_assessments')
    assert assessment['verdict'] == 'SUCCESS'
    result = agency.records.read(assessment['record_id'])['payload']['episode']
    assert result['action_id'] == inventory['action_id'] != other['action_id']
    assert app.work.assess_later_use() is None


def test_no_privacy_raw_body_capture_and_topic_refusal(app):
    app.pause();first=app.chat('这个话题不要研究 LOCAL_CANARY_UNSTORED',topic='closed')
    assert first['mode']=='RESPECT_BOUNDARY'
    follow=app.chat('请帮我看看这个',topic='closed');assert follow['mode']=='RESPECT_BOUNDARY'
    assert not app.runtime.store.db.execute("SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),'LOCAL_CANARY_UNSTORED')>0").fetchone()
    MemoryService(app.runtime.store,app.runtime.authority).forget(first['message_memory_id'],app.runtime.authority)
    assert app.chat('请帮我看看这个',topic='closed')['mode']=='HELP'


def test_legacy_project_aliases_cannot_displace_a_distinct_growth_observation(app):
    from nana_core.continuity.open_agency.learning import LearningCase
    from nana_core.continuity.project_work.service import capture
    from nana_core.continuity.subject.growth_life import opportunities, project
    from nana_core.continuity.world_loop.learning import EpisodeLearning

    advance(app, 100)
    runtime = app.runtime
    original, = runtime.store.all('strategy_assessments')
    lesson_id = original['lesson_id']
    practice = runtime.work.open_learning.specs['learn.python-api'].practice[0]
    review = EpisodeLearning(runtime.store, runtime.authority, scopes=('project-work',), privacy_classes=('PROJECT',))

    for i in range(32):
        key = f'legacy-project-alias-{i}'
        alias = LearningCase(case_id=key, context=key,
            data={**practice.data, 'filename': f'alias-{i}.py'}, expected=practice.expected)
        source = capture(runtime, key, {'strategy_episode': {'episode_key': key, 'lesson_id': lesson_id,
            'case': alias.model_dump(mode='json')}}, kind='SYSTEM_VERIFICATION')
        assessment = review.assess(lesson_id, source, authority=runtime.authority)

    assert project(runtime.store, assessment, scope='project-work', privacy_classes=('PROJECT',)) is None
    before = runtime.store.db.total_changes
    visible = opportunities(runtime.store, scope='project-work', privacy_classes=('PROJECT',))
    assert [view.assessment_id for view in visible] == [original['assessment_id']]
    assert runtime.store.db.total_changes == before


def test_verified_list_support_preserves_independently_checked_growth(app):
    from nana_core.continuity.project_work.service import capture
    from nana_core.continuity.subject.growth_life import opportunities

    runtime = app.runtime
    learning = runtime.work.open_learning
    inventory = capture(runtime, 'auxiliary-inventory-check', ['checked-symbol'], kind='SYSTEM_VERIFICATION')
    runtime.work.configure_open_learning(tuple(learning.specs.values()), proposer=learning.proposer,
                                        source_memory_ids=(*learning.source_memory_ids, inventory))

    advance(app, 100)

    assessment, = runtime.store.all('strategy_assessments')
    assert assessment['verdict'] == 'SUCCESS'
    assert inventory in runtime.work.agency.records.support(assessment['record_id'])
    view, = opportunities(runtime.store, scope='project-work', privacy_classes=('PROJECT',))
    assert view.assessment_id == assessment['assessment_id']
    assert view.method == 'PYTHON_AST_API'
    MemoryService(runtime.store, runtime.authority).forget(inventory, runtime.authority)
    assert not opportunities(runtime.store, scope='project-work', privacy_classes=('PROJECT',))


def _post_private_project_cue(runtime, key, cue):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.subject import SubjectInput
    from nana_core.presence.contracts import Cause, RuntimeEvent

    memory = runtime.work.agency.records.memory
    text = cue.model_dump_json()
    now = runtime.clock.utc_now_us()
    evidence = memory.capture(EvidenceInput(provenance=Provenance(domain='SYNTHETIC_ONLY',
        source_namespace='synthetic.private-repair', source_reference=key, source_kind='DIRECT_OBSERVATION'),
        text=text, observed_time_us=now, privacy_class='PERSONAL'))
    source = memory.add(MemoryCandidate(entity_id='project-user', scope='project-work',
        memory_type=MemoryType.EPISODIC, epistemic_kind='OBSERVATION', source_evidence_id=evidence,
        text=text, predicate_key='concern.'+key))
    event = SubjectInput(domain='SOURCED_LIFE', source_key='local.private-repair.'+key,
        kind='WAKE', origin='SELF_WAKE', entity_id='project-user', scope='project-work',
        privacy_class='PERSONAL', source_memory_ids=(source,), observed_at_us=now)
    runtime.submit(RuntimeEvent(event_type='SELF_EVENT', trigger='SELF_TRIGGER', input=event,
        causes=(Cause(kind='MEMORY', reference_id=source),), due_at_us=now))
    return source


def test_private_project_reconsideration_keeps_the_execution_privacy_boundary(app):
    import json
    from nana_core.continuity.subject.opportunities import ConcernCue

    runtime = app.runtime
    runtime.work.activity_source = None
    records = runtime.work.agency.records
    material = app.config.materials[0].material_id
    objective = app.work.objects[material]

    _post_private_project_cue(runtime, 'goal', ConcernCue(cue_kind='OPEN_LOOP', topic_key='private-repair', program_id=objective.objective_id,
                            motivation_source=objective.motivation_source))
    app.work.run_until(lambda: (app.work.goal_for(material) or {}).get('state') == 'BLOCKED')
    before = app.work.goal_for(material)
    original = records.read(json.loads(before['body_json'])['plan_record_id'])
    assert original['privacy_class'] == 'PERSONAL'
    _post_private_project_cue(runtime, 'learn', ConcernCue(cue_kind='OPEN_LOOP', topic_key='private-lesson', program_id='learn.python-api',
                             motivation_source='PRIVATE_INTEREST', possible_behaviors=('LEARN',)))
    app.work.run_until(lambda: app.work.goal_for(material)['version'] > before['version'])

    after = app.work.goal_for(material)
    assert after['goal_id'] == before['goal_id']
    reviewed = tuple(runtime.store.db.execute("SELECT * FROM subject_events WHERE source_key LIKE 'local.open.review.%'"))
    assert len(reviewed) == 1
    review = records.read(reviewed[0]['record_id'])['payload']['input']
    assert review['domain'] == 'SOURCED_LIFE' and review['privacy_class'] == 'PERSONAL'
    assert review['goal_review']['goal_id'] == before['goal_id']
    new_plan = records.read(json.loads(after['body_json'])['plan_record_id'])
    previous_method = next(step['args']['method'] for step in original['payload']['steps'] if step['operator_id'] == 'inventory')
    chosen_method = next(step['args']['method'] for step in new_plan['payload']['steps'] if step['operator_id'] == 'inventory')
    assert (previous_method, chosen_method, new_plan['privacy_class']) == ('PYTHON_TOP_DEFS', 'PYTHON_AST_API', 'PERSONAL')
    app.work.run_until(lambda: app.work.goal_for(material)['state'] == 'BLOCKED')
    assert not app.work.artifacts()
    assert not runtime.store.all('cognitive_requests')


def _private_analysis_home(home):
    from nana_core.life.config import update_config
    from .conftest import initialize

    config = initialize(home, active=0)
    ordinary, material = config.materials
    material = material.model_copy(update={'private_analysis': True})
    update_config(home, config.model_copy(update={'revision': config.revision+1, 'materials': (ordinary, material)}),
                  expected_revision=config.revision)
    return ordinary, material


def test_private_manifest_permission_needs_a_kernel_grant(tmp_path):
    from nana_core.presence.authority import VirtualClock

    home = tmp_path/'home'
    _, material = _private_analysis_home(home)
    with LifeApplication(home, clock=VirtualClock()) as app:
        app.work.request(material.material_id)
        app.work.run_until(lambda: (app.work.goal_for(material.material_id) or {}).get('state') == 'BLOCKED')
        action, = app.runtime.store.all('actions')
        assert action['state'] == 'BLOCKED' and action['capability'] == 'world.observe'
        assert not app.runtime.store.all('grants') and not app.work.artifacts()


def test_opted_in_private_analysis_runs_verified_method_without_publication(tmp_path):
    import json
    import pytest

    from nana_core.contracts import CoreError
    from nana_core.continuity.contracts import EvidenceInput, Provenance
    from nana_core.continuity.subject.growth_life import project
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.authority import VirtualClock

    home = tmp_path/'home'
    ordinary, material = _private_analysis_home(home)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
        runtime = app.runtime
        identity = runtime.identity_id
        name = material.material_id
        port = app.work.port
        with pytest.raises(CoreError, match='PROJECT_PRIVATE_ANALYSIS_ONLY'):
            port.preflight('world.publish', f'project://{name}/report', {'data_privacy': 'PERSONAL'})
        with pytest.raises(CoreError, match='PROJECT_PRIVATE_ANALYSIS_NOT_DECLARED'):
            port.preflight('world.observe', f'project://{ordinary.material_id}/private-source', {})
        learning_source = _post_private_project_cue(runtime, 'private-qualification', ConcernCue(cue_kind='OPEN_LOOP',
            topic_key='private-qualification', program_id='learn.python-api', motivation_source='PRIVATE_INTEREST', possible_behaviors=('LEARN',)))
        app.work.run_until(lambda: runtime.work.open_learning.strategy('python-api', 'project-work') is not None)
        assert runtime.work.open_learning.strategy('python-api', 'project-work', max_privacy_class='PROJECT') is None
        material_source = app.work.request(name)
        app.work.run_until(lambda: (app.work.goal_for(name) or {}).get('state') == 'COMPLETED')
        assert not app.work.artifacts()
        assert name not in {row['material_id'] for row in app.board()['materials']}
        actions = runtime.store.all('actions')
        assert [(action['capability'], action['state']) for action in actions] == [('world.observe', 'SUCCEEDED'), ('world.compute', 'SUCCEEDED')]
        assert actions[-1]['resource'] == f'project://{name}/private-inventory'
        experience, = runtime.store.all('experiences')[-1:]
        memory = runtime.work.agency.records.memory
        result = memory.read(experience['result_memory_id'])
        check = memory.read(experience['verification_memory_id'])
        assert result['privacy_class'] == check['privacy_class'] == 'PERSONAL'
        assert json.loads(result['text'])['method'] == 'PYTHON_AST_API'
        assert experience['outcome'] == 'SUCCESS'
        assessment = app.work.assess_later_use()['later_use_assessment_id']
        visible = project(runtime.store, assessment, scope='project-work', privacy_classes=('PERSONAL',))
        assert visible and result['memory_id'] in visible.source_memory_ids
        assert project(runtime.store, assessment, scope='project-work', privacy_classes=('PROJECT',)) is None
        assert app.work.assess_later_use() is None
        bad_payload = EvidenceInput(provenance=Provenance(domain='DEVELOPMENT_PROJECT', source_namespace='recorded.project.private-analysis',
            source_reference=actions[-1]['action_id'], source_kind='SYSTEM_VERIFICATION'), text='REPLACED',
            privacy_class='PERSONAL', observed_time_us=result['observed_time_us'])
        with pytest.raises(CoreError, match='PROJECT_DEVELOPMENT_INGRESS_ONLY'):
            MemoryService(runtime.store, runtime.authority).capture(bad_payload)
        result_id = result['memory_id']
        assert not runtime.store.all('cognitive_requests')
    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        assert len(app.runtime.store.all('actions')) == 2
        assert MemoryService(app.runtime.store).read(result_id)['privacy_class'] == 'PERSONAL'
        app.forget(learning_source)
        with pytest.raises(CoreError, match='MEMORY_UNAVAILABLE'):
            MemoryService(app.runtime.store).read(result_id)
        assert project(app.runtime.store, assessment, scope='project-work', privacy_classes=('PERSONAL',)) is None
        original = MemoryService(app.runtime.store).read(material_source)
        assert original['privacy_class'] == 'PROJECT' and set(json.loads(original['text'])) == {'origin'}
