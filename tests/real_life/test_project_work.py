import json
from pathlib import Path
import pytest
from nana_core.contracts import CoreError, Invocation
from nana_core.storage import digest
from nana_core.presence.authority import VirtualClock
from nana_core.continuity.project_work.service import ProjectWork,open_project_runtime,material_for,learning_spec
from nana_core.continuity.project_work.port import ProjectMaterialPort,read_material
from nana_core.continuity.project_work.analysis import inventory
from nana_core.continuity.project_work.oracle import expected_inventory
from nana_core.continuity.records import RecordService

REPO=Path(__file__).resolve().parents[2]
PATHS=('src/nana_core/continuity/recurrence.py','src/nana_core/continuity/extensions.py')
TRAINING=('src/nana_core/continuity/identity.py','src/nana_core/continuity/autonomy/requests.py','src/nana_core/continuity/subject/social.py')

def setup(r,tmp_path):
    materials=tuple(material_for(REPO,p) for p in PATHS)
    spec=learning_spec(*(read_material(REPO,material_for(REPO,p)) for p in TRAINING))
    return ProjectWork(r,REPO,materials,tmp_path/'reports',spec,grant=True),materials


def test_real_two_source_use_original_learning_kernel_and_reopen(tmp_path):
    clock=VirtualClock()
    with open_project_runtime(tmp_path/'subject/state.db',clock) as r:
        work,materials=setup(r,tmp_path);identity=r.identity_id
        root=work.request(materials[0].material_id)
        work.run_until(lambda:bool(r.store.db.execute("SELECT 1 FROM experiences WHERE outcome='FAILURE'").fetchone()))
        failure=r.store.db.execute("SELECT * FROM experiences WHERE outcome='FAILURE'").fetchone()
        work.reflect_failure(failure['experience_id'])
        work.run_until(lambda:bool(r.work.open_learning.strategy('python-api','project-work')))
        work.run_until(lambda:len(list(work.port.output.glob('*.md')))==1)
        work.request(materials[1].material_id)
        work.run_until(lambda:len(list(work.port.output.glob('*.md')))==2)
        results=[json.loads(p.read_text()) for p in work.port.output.glob('*.json')]
        assert {x['source_path'] for x in results}==set(PATHS)
        for row in results:
            material=next(m for m in materials if m.relative_path==row['source_path'])
            assert row['data']==expected_inventory(read_material(REPO,material))
        assert r.store.one('experiences',failure['experience_id'])['outcome']=='FAILURE'
        body=RecordService(r.store).read(r.store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'").fetchone()[0])['payload']
        assert body['results']['BASELINE']['passed']<body['results']['EVALUATE']['passed']
        assert body['results']['TRANSFER']['all_passed']
        before=len(r.store.all('actions'));assert all(a['state']=='SUCCEEDED' for a in r.store.all('actions'))
        assert r.store.db.execute('PRAGMA foreign_key_check').fetchall()==[]
    with open_project_runtime(tmp_path/'subject/state.db',clock) as r:
        ProjectWork(r,REPO,materials,tmp_path/'reports',grant=False)
        assert r.identity_id==identity and len(r.store.all('actions'))==before
        assert not r.store.db.execute("SELECT 1 FROM runtime_queue WHERE state='PROCESSING'").fetchone()


def test_raw_python_inventory_keeps_its_tool_contract_with_a_newer_same_domain_lesson(tmp_path):
    from nana_core.continuity.open_agency.learning import LearningCase, LearningSpec
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.opportunities import ConcernCue

    repo = tmp_path / 'repo'
    repo.mkdir()

    def source(name):
        (repo / f'{name}.py').write_text(f'class {name}:\n    def symbol(self):\n        pass\n')
        return material_for(repo, f'{name}.py')

    target = source('Fresh')
    raw = learning_spec(*(read_material(repo, source(key)) for key in ('Practice', 'Heldout', 'Transfer')))

    def indexed_case(name, context, lines):
        return LearningCase(case_id=name, context=context, data=lines, expected=lines)

    indexed = LearningSpec(learning_key='learn.index-line-order', domain=raw.domain, baseline_method='SORT',
        hypotheses=('IDENTITY',), practice=(indexed_case('practice', 'index', [5, 2]),),
        evaluation=(indexed_case('evaluation', 'index', [9, 1]),),
        transfer=(indexed_case('transfer', 'navigation', [6, 4]),))

    with open_project_runtime(tmp_path/'subject'/'state.db', VirtualClock()) as runtime:
        work = ProjectWork(runtime, repo, (target,), tmp_path/'reports', (raw, indexed), grant=True)
        learning = runtime.work.open_learning
        lessons = {}
        for spec in (raw, indexed):
            motivation = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP',
                topic_key=spec.learning_key, program_id=spec.learning_key, possible_behaviors=('LEARN',))
            mid = capture(runtime, spec.learning_key, motivation.model_dump(mode='json'),
                          predicate='concern.'+spec.learning_key)
            post(runtime, spec.learning_key, (mid,), task_class=spec.domain)
            method, = spec.hypotheses
            work.run_until(lambda: (current := learning.strategy(spec.domain, 'project-work')) and current[1] == method)
            lessons[method] = learning.strategy(spec.domain, 'project-work')[0]
        assert learning.strategy(raw.domain, 'project-work') == (lessons['IDENTITY'], 'IDENTITY')

        work.request(target.material_id)
        work.run_until(lambda: (goal := work.goal_for(target.material_id))
                       and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
        goal = work.goal_for(target.material_id)
        cycle = runtime.store.db.execute(
            'SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id '
            'WHERE e.source_key=?', ('development.project.request.'+work.objects[target.material_id].objective_id,),
        ).fetchone()
        plan = RecordService(runtime.store).read(json.loads(goal['body_json'])['plan_record_id'])['payload']
        step = next(op for op in plan['steps'] if op['capability'] == 'world.compute')
        assert (runtime.subject.result(cycle).judgment.selected_method, step['args']['method'], goal['state']) == (
            'PYTHON_AST_API', 'PYTHON_AST_API', 'COMPLETED',
        )
        assert plan['strategy_ids'] == [lessons['PYTHON_AST_API']]
        report, = work.port.output.glob('*.json')
        assert json.loads(report.read_text())['data'] == expected_inventory(read_material(repo, target))
        assert learning.strategy(raw.domain, 'project-work') == (lessons['IDENTITY'], 'IDENTITY')
        assert not runtime.store.all('cognitive_requests')


@pytest.mark.parametrize('depths', [(3, 2), (2, 3)], ids=['deeper-first', 'shallower-first'])
def test_project_work_uses_a_fitting_verified_outline_method_after_reopen(tmp_path, depths):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.project_work.documents import document_learning_spec, expected_outline
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.opportunities import ConcernCue

    repo = tmp_path / 'repo'
    repo.mkdir()

    def case(name, depth):
        path = repo / f'{name}.md'
        path.write_text('\n'.join(f"{'#' * level} {name} {level}" for level in range(1, depth + 1)))
        return material_for(repo, path.name)

    targets = (case('unseen-guide', 3), case('unseen-readme', 2))
    after_withdrawal = case('unseen-after-withdrawal', 3)
    materials = (*targets, after_withdrawal)
    specs = []
    for depth in depths:
        spec = document_learning_spec(*(read_material(repo, case(f'{split}-{depth}', depth))
                                        for split in ('practice', 'heldout', 'transfer')))
        specs.append(spec.model_copy(update={'learning_key': f'learn.outline-depth-{depth}'}))

    clock = VirtualClock()
    state = tmp_path / 'subject' / 'state.db'
    reports = tmp_path / 'reports'
    with open_project_runtime(state, clock) as runtime:
        work = ProjectWork(runtime, repo, materials, reports, specs, grant=True)
        identity = runtime.identity_id
        lessons = {}
        for depth, spec in zip(depths, specs, strict=True):
            cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP',
                             topic_key=f'depth-{depth}', program_id=spec.learning_key,
                             possible_behaviors=('LEARN',))
            mid = capture(runtime, f'training-{depth}', cue.model_dump(mode='json'),
                          predicate=f'concern.outline-training-{depth}')
            post(runtime, f'training-{depth}', (mid,), task_class=spec.domain)
            expected_method = f'MD_OUTLINE_{depth}'
            work.run_until(lambda: (choice := runtime.work.open_learning.strategy(spec.domain, 'project-work'))
                           and choice[1] == expected_method)
            lessons[expected_method] = runtime.work.open_learning.strategy(spec.domain, 'project-work')[0]

    with open_project_runtime(state, clock) as runtime:
        work = ProjectWork(runtime, repo, materials, reports, specs)
        assert runtime.identity_id == identity
        for target, method in zip(targets, ('MD_OUTLINE_3', f'MD_OUTLINE_{depths[-1]}'), strict=True):
            work.request(target.material_id)
            work.run_until(lambda: (goal := work.goal_for(target.material_id))
                           and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
            goal = work.goal_for(target.material_id)
            plan = RecordService(runtime.store).read(json.loads(goal['body_json'])['plan_record_id'])['payload']
            compute = next(step for step in plan['steps'] if step['capability'] == 'world.compute')
            assert (compute['args']['method'], goal['state']) == (method, 'COMPLETED')
            assert plan['strategy_ids'] == [lessons[method]]
            cycle = runtime.store.db.execute(
                "SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id "
                "WHERE e.source_key=?", ('development.project.request.' + work.objects[target.material_id].objective_id,)
            ).fetchone()
            assert runtime.subject.result(cycle).judgment.selected_method == method
            assessment = work.assess_later_use()
            proof = runtime.store.one('strategy_assessments', assessment['later_use_assessment_id'])
            lesson = runtime.store.one('lessons', proof['lesson_id'])
            assert (proof['verdict'], lesson['record_id']) == ('SUCCESS', lessons[method])
        result_by_file = {}
        for path in reports.glob('*.json'):
            value = json.loads(path.read_text())
            result_by_file[value['source_path']] = value['data']
        assert result_by_file == {target.relative_path: expected_outline(read_material(repo, target))
                                  for target in targets}
        assert not runtime.store.all('cognitive_requests')

        memory = MemoryService(runtime.store, runtime.authority)
        shallow_spec = specs[depths.index(2)]
        deep_spec = specs[depths.index(3)]
        evidence_key = 'dataset:' + digest(shallow_spec.practice[0].data)
        shallow_source, = runtime.store.db.execute(
            "SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
            "WHERE e.source_namespace='recorded.project.material' AND e.source_reference=? AND m.lifecycle='ACTIVE'",
            (evidence_key,),
        ).fetchone()
        memory.forget(shallow_source, runtime.authority)
        assert tuple(runtime.work.open_learning.strategies('markdown-outline', 'project-work')) == (
            (lessons['MD_OUTLINE_3'], 'MD_OUTLINE_3'),
        )
        assert [option.learning_key for option in runtime.work.open_learning.program_options(
            scope='project-work', privacy_classes=('PROJECT',)
        )] == [deep_spec.learning_key]

    with open_project_runtime(state, clock) as runtime:
        work = ProjectWork(runtime, repo, materials, reports, specs)
        assert runtime.identity_id == identity
        assert tuple(runtime.work.open_learning.strategies('markdown-outline', 'project-work')) == (
            (lessons['MD_OUTLINE_3'], 'MD_OUTLINE_3'),
        )
        assert runtime.store.one('memories', shallow_source)['lifecycle'] == 'DELETED'
        assert [option.learning_key for option in runtime.work.open_learning.program_options(
            scope='project-work', privacy_classes=('PROJECT',)
        )] == [deep_spec.learning_key]
        work.request(after_withdrawal.material_id)
        work.run_until(lambda: (goal := work.goal_for(after_withdrawal.material_id))
                       and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
        assert work.goal_for(after_withdrawal.material_id)['state'] == 'COMPLETED'
        proof = runtime.store.one('strategy_assessments', work.assess_later_use()['later_use_assessment_id'])
        lesson = runtime.store.one('lessons', proof['lesson_id'])
        assert (proof['verdict'], lesson['record_id']) == ('SUCCESS', lessons['MD_OUTLINE_3'])


@pytest.mark.parametrize("case", ["newer-fitting", "newer-unfitting", "suspended-after-offer", "newer-fitting-after-offer"])
def test_failed_outline_reoffers_only_with_a_fitting_learned_method(tmp_path, monkeypatch, case):
    from nana_core.continuity.project_work.documents import document_learning_spec, expected_outline
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.opportunities import ConcernCue

    repo = tmp_path / 'repo'
    repo.mkdir()

    def material(name, depth):
        path = repo / f'{name}.md'
        path.write_text('\n'.join(f"{'#' * level} {name} {level}" for level in range(1, depth + 1)))
        return material_for(repo, path.name)

    target = material('deep-guide', 3)
    specs = tuple(
        document_learning_spec(*(read_material(repo, material(f'{split}-{depth}', depth))
                                  for split in ('practice', 'heldout', 'transfer')))
        .model_copy(update={'learning_key': f'learn.recovery-depth-{depth}'})
        for depth in (2, 3, 4) if depth < 4 or case == 'newer-fitting-after-offer'
    )
    clock = VirtualClock()
    with open_project_runtime(tmp_path / 'subject' / 'state.db', clock) as runtime:
        work = ProjectWork(runtime, repo, (target,), tmp_path / 'reports', specs, grant=True)
        work.request(target.material_id)
        work.run_until(lambda: (goal := work.goal_for(target.material_id)) and goal['state'] == 'FAILED')
        failed = work.goal_for(target.material_id)
        original = json.loads(failed['body_json'])['plan_record_id']
        records = RecordService(runtime.store)
        assert not records.read(original)['payload']['strategy_ids']
        actions_before = runtime.store.all('actions')

        def learn(spec, method):
            cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP',
                             topic_key=spec.learning_key, program_id=spec.learning_key,
                             possible_behaviors=('LEARN',))
            mid = capture(runtime, spec.learning_key, cue.model_dump(mode='json'),
                          predicate='concern.'+spec.learning_key)
            post(runtime, spec.learning_key, (mid,), task_class=spec.domain)
            work.run_until(lambda: (choice := runtime.work.open_learning.strategy(spec.domain, 'project-work'))
                           and choice[1] == method)
            return runtime.work.open_learning.strategy(spec.domain, 'project-work')[0]

        if case != 'newer-fitting':
            # Delay the review until both independent courses are available.
            with monkeypatch.context() as patch:
                patch.setattr(runtime.work.agency, 'learning_opportunity', lambda entity_id: None)
                fitting = learn(specs[1], 'MD_OUTLINE_3')
                learn(specs[0], 'MD_OUTLINE_2')
        else:
            learn(specs[0], 'MD_OUTLINE_2')
            for _ in range(12):
                clock.advance(1_000_000)
                runtime.step()
            assert work.goal_for(target.material_id) == failed
            assert runtime.store.all('actions') == actions_before
            assert not runtime.store.db.execute(
                "SELECT 1 FROM subject_events WHERE source_key GLOB 'development.open.review.*'"
            ).fetchone()
            fitting = learn(specs[1], 'MD_OUTLINE_3')

        lesson = runtime.store.db.execute('SELECT * FROM lessons WHERE record_id=?', (fitting,)).fetchone()
        experience = runtime.store.one('experiences', lesson['experience_id'])
        offer = runtime.work.agency.learning_opportunity(runtime.config.entity_id)
        assert offer is not None
        assert offer.input.goal_review.cause_memory_id == experience['result_memory_id']
        assert offer.input.goal_review.goal_id == failed['goal_id']
        if case == 'newer-fitting-after-offer':
            with monkeypatch.context() as patch:
                patch.setattr(runtime.work.agency, 'learning_opportunity', lambda entity_id: None)
                newer = learn(specs[2], 'MD_OUTLINE_4')
            assert newer != fitting
            runtime.submit(offer)
        if case == 'suspended-after-offer':
            from nana_core.continuity.learning import ExperienceService

            queue_id = runtime.submit(offer)
            ExperienceService(runtime.store, runtime.authority).suspend(lesson['lesson_id'], runtime.authority)
            work.run_until(lambda: runtime.store.one('runtime_queue', queue_id)['state'] == 'IGNORED')
            assert work.goal_for(target.material_id) == failed
            assert runtime.store.all('actions') == actions_before
            assert runtime.work.open_learning.strategy('markdown-outline', 'project-work')[1] == 'MD_OUTLINE_2'
            assert not runtime.store.all('cognitive_requests')
            return

        work.run_until(lambda: work.goal_for(target.material_id)['state'] == 'COMPLETED')
        cycle = runtime.store.db.execute(
            'SELECT c.* FROM subject_cycles c JOIN subject_events e USING(subject_event_id) WHERE e.source_key=?',
            (offer.input.source_key,),
        ).fetchone()
        review = runtime.subject.result(cycle)
        assert (review.intention.behavior, review.judgment.selected_method) == ('LEARN', 'MD_OUTLINE_3')
        plan_id = json.loads(work.goal_for(target.material_id)['body_json'])['plan_record_id']
        plan = records.read(plan_id)['payload']
        inventory, = (op for op in plan['steps'] if op['operator_id'] == 'inventory')
        assert inventory['args']['method'] == 'MD_OUTLINE_3' and plan['strategy_ids'] == [fitting]
        report, = work.port.output.glob('*.json')
        assert json.loads(report.read_text())['data'] == expected_outline(read_material(repo, target))
        assert not runtime.store.all('cognitive_requests')


@pytest.mark.parametrize('manifest', ['same-manifest', 'replaced-manifest', 'replaced-after-offer'])
def test_renamed_prior_project_attempt_does_not_count_as_fresh_transfer(tmp_path, manifest):
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.opportunities import ConcernCue

    repo = tmp_path / 'repo'
    repo.mkdir()

    def material(name, class_name):
        path = repo / f'{name}.py'
        path.write_text(f'class {class_name}:\n    def run(self):\n        return 1\n')
        return material_for(repo, path.name)

    original = material('navigation', 'Navigator')
    renamed = material('navigation-copy', 'Navigator')
    unseen = material('review', 'Reviewer')
    spec = learning_spec(*(read_material(repo, material(name, name.title()))
                           for name in ('practice', 'heldout', 'transfer')))
    state = tmp_path / 'subject' / 'state.db'
    reports = tmp_path / 'reports'
    clock = VirtualClock()

    def finish(work, target):
        work.request(target.material_id)
        work.run_until(lambda: (goal := work.goal_for(target.material_id))
                       and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
        return work.goal_for(target.material_id)['state']

    assert original.sha256 == renamed.sha256 and original.material_id != renamed.material_id
    materials = (original, renamed, unseen)
    replace_manifest = manifest != 'same-manifest'
    with open_project_runtime(state, clock) as runtime:
        initial = (original,) if replace_manifest else materials
        work = ProjectWork(runtime, repo, initial, reports, spec, grant=True)
        identity = runtime.identity_id
        assert finish(work, original) == 'FAILED'
        failure, = runtime.store.all('experiences')
        assert failure['outcome'] == 'FAILURE'
        cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP', topic_key='navigate-api',
                         program_id=spec.learning_key, possible_behaviors=('LEARN',))
        source = capture(runtime, 'qualify-project-api', cue.model_dump(mode='json'),
                         predicate='concern.qualify-project-api')
        post(runtime, 'qualify-project-api', (source,), task_class=spec.domain)
        work.run_until(lambda: runtime.work.open_learning.strategy(spec.domain, 'project-work') is not None)
        offer = runtime.work.agency.learning_opportunity(runtime.config.entity_id)
        assert offer.input.goal_review.goal_id == work.goal_for(original.material_id)['goal_id']
        if manifest == 'replaced-after-offer':
            queued = runtime.submit(offer)

    with open_project_runtime(state, clock) as runtime:
        current = (renamed, unseen) if replace_manifest else materials
        work = ProjectWork(runtime, repo, current, reports, spec, grant=replace_manifest)
        assert runtime.identity_id == identity
        if replace_manifest:
            assert original.material_id not in work.port.materials
            if manifest == 'replaced-after-offer':
                work.run_until(lambda: runtime.store.one('runtime_queue', queued)['state'] == 'IGNORED')
                row = runtime.store.one('runtime_queue', queued)
                assert not runtime.store.db.execute(
                    'SELECT 1 FROM subject_cycles WHERE subject_event_id=?', (row['subject_event_id'],)
                ).fetchone()
            assert runtime.work.agency.learning_opportunity(runtime.config.entity_id) is None
        assert finish(work, renamed) == 'COMPLETED'
        assert finish(work, unseen) == 'COMPLETED'
        proof = work.assess_later_use()
        assessment, = runtime.store.all('strategy_assessments')
        episode = RecordService(runtime.store).read(assessment['record_id'])['payload']['episode']
        assert assessment['verdict'] == 'SUCCESS' and proof['later_use_assessment_id'] == assessment['assessment_id']
        assert episode['case']['data']['filename'] == unseen.relative_path
        assert work.assess_later_use() is None
        assert runtime.store.one('experiences', failure['experience_id']) == failure
        assert not runtime.store.all('cognitive_requests')


def test_manifest_blocks_traversal_symlinks_and_changed_source(tmp_path):
    (tmp_path/'safe.py').write_text('def work():\n    pass\n')
    material=material_for(tmp_path,'safe.py')
    (tmp_path/'safe.py').write_text('def changed():\n    pass\n')
    with pytest.raises(CoreError,match='PROJECT_SOURCE_CHANGED'):read_material(tmp_path,material)
    (tmp_path/'alias.py').symlink_to(tmp_path/'safe.py')
    with pytest.raises(CoreError):material_for(tmp_path,'alias.py')
    with pytest.raises(CoreError):material_for(tmp_path,'../outside.py')
    with pytest.raises(CoreError):material_for(tmp_path,'/etc/passwd')


def test_candidate_oracle_disagree_on_real_missing_class_methods():
    data=read_material(REPO,material_for(REPO,PATHS[0]))
    assert inventory('PYTHON_TOP_DEFS',data)!=expected_inventory(data)
    assert inventory('PYTHON_AST_API',data)==expected_inventory(data)


def test_no_grant_and_unsupported_port_do_not_gain_authority(tmp_path):
    from nana_core.continuity.autonomy.realization import GovernedRealization
    with open_project_runtime(tmp_path/'subject/state.db',VirtualClock()) as r:
        materials=(material_for(REPO,PATHS[0]),)
        work=ProjectWork(r,REPO,materials,tmp_path/'reports',grant=False)
        work.request(materials[0].material_id)
        work.run_until(lambda:bool(r.store.all('actions')))
        work.run_until(lambda:r.store.all('actions')[0]['state']=='BLOCKED')
        assert not work.artifacts()
        class Pretend:identity_id=r.identity_id
        with pytest.raises(CoreError,match='OFFLINE_REALIZATION_ONLY'):GovernedRealization(r.store,Pretend(),r.authority)


def test_verified_navigation_needs_learned_inventory_and_current_source(tmp_path):
    from nana_core.continuity.memory import MemoryService
    with open_project_runtime(tmp_path/'subject/state.db',VirtualClock()) as r:
        work,materials=setup(r,tmp_path)
        root=work.request(materials[0].material_id)
        work.run_until(lambda:bool(r.store.db.execute("SELECT 1 FROM experiences WHERE outcome='FAILURE'").fetchone()))
        with pytest.raises(CoreError,match='PROJECT_SYMBOL_NOT'):work.lookup(materials[0].material_id,'RecurrenceSpec.next_after')
        exp=r.store.db.execute("SELECT experience_id FROM experiences WHERE outcome='FAILURE'").fetchone()[0]
        work.reflect_failure(exp);work.run_until(lambda:len(list(work.port.output.glob('*.md')))==1)
        result=work.lookup(materials[0].material_id,'RecurrenceSpec.next_after')
        assert result['line']==43 and 'def next_after' in result['excerpt']
        MemoryService(r.store,r.authority).forget(root,r.authority)
        with pytest.raises(CoreError,match='PROJECT_SYMBOL_NOT'):work.lookup(materials[0].material_id,'RecurrenceSpec.next_after')


def test_actual_work_life_causality_and_independent_withdrawal_arm(tmp_path):
    from tools.nana_real_life.qualification import run
    normal=run(tmp_path/'retirement',REPO)
    erased=run(tmp_path/'withdrawal',REPO,withdraw=True)
    assert normal['quality']==erased['quality']
    assert normal['future_share']=='REPORT_DISCOVERY' and normal['busy']=='NO_ACTION' and normal['no_interest']=='NO_ACTION'
    assert normal['strategy_retirement'] and not normal['source_withdrawal']
    assert erased['source_withdrawal'] and not erased['strategy_retirement']
    assert normal['restart_identity_stable'] and erased['no_resurrection_after_restart']


def test_actual_failure_offered_as_concern_can_choose_rest_instead_of_learning(tmp_path):
    from nana_core.continuity.project_work.service import capture,post
    from nana_core.continuity.subject.opportunities import ConcernCue
    with open_project_runtime(tmp_path/'subject/state.db',VirtualClock()) as r:
        work,materials=setup(r,tmp_path);work.request(materials[0].material_id)
        work.run_until(lambda:bool(r.store.db.execute("SELECT 1 FROM experiences WHERE outcome='FAILURE'").fetchone()))
        failure=r.store.db.execute("SELECT * FROM experiences WHERE outcome='FAILURE'").fetchone()
        # High-load context is an explicit hypothetical control, not claimed to
        # be actual fatigue or a user relationship observation.
        cue=ConcernCue(cue_kind='LOAD_STATE',topic_key='project-load',motivation_source='CAPABILITY_GAP',program_id='learn.python-api',possible_behaviors=('LEARN','REST'),cognitive_load='HIGH')
        mid=capture(r,'hypothetical-load-control',cue.model_dump(mode='json'),kind='MODEL_DERIVATION',parents=(failure['result_memory_id'],),predicate='concern.project-load')
        post(r,'rest-control',(mid,));result=r.step()['cycle']
        assert result.intention.behavior=='REST' and not result.goal_candidate_id
        assert not r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()
