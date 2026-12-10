import json
from pathlib import Path
import pytest
from nana_core.life.config import LifeConfig,write_config
from nana_core.life.application import LifeApplication
from nana_core.continuity.project_work.service import material_for
from nana_core.continuity.project_work.documents import outline,expected_outline
from nana_core.continuity.records import RecordService
from nana_core.presence.authority import VirtualClock

REPO=Path(__file__).resolve().parents[2]
SOURCES=('src/nana_core/continuity/recurrence.py','src/nana_core/continuity/extensions.py','docs/nana_h2_perception_ingress_v1_frontend_contract.md','docs/nana_h2_live_real_screen_v1_frontend_contract.md')
TRAIN=('src/nana_core/continuity/identity.py','src/nana_core/continuity/autonomy/requests.py','src/nana_core/continuity/subject/social.py')
# Separate real repository documents for practice, held-out and transfer.
# The evolving top-level README now exceeds the original 6144-byte material
# contract; keep that bound and use a complete, bounded real guide instead.
DOCS=('docs/nana_persistent_person_self_v1_quickstart.md','docs/nana_provider_capability_routing_v1_frontend_contract.md','docs/bridge_node_rebuild.md')

def initialize(home,*,skills=True):
    config=LifeConfig(project_root=str(REPO),materials=tuple(material_for(REPO,p) for p in SOURCES),practice=material_for(REPO,TRAIN[0]),heldout=material_for(REPO,TRAIN[1]),transfer=material_for(REPO,TRAIN[2]),document_learning=tuple(material_for(REPO,p) for p in DOCS),max_autonomous_materials=4,allow_local_skills=skills,activity_interval_seconds=.5)
    write_config(home,config);return config

def advance(app,n=1):
    rows=[]
    for _ in range(n):app.clock.advance(250_000);rows.append(app.tick())
    return rows

def test_two_real_task_domains_failure_learning_generated_skill_unseen_use(tmp_path):
    home=tmp_path/'life';initialize(home)
    with LifeApplication(home,clock=VirtualClock(),bootstrap_grant=True) as app:
        rows=advance(app,240)
        goals=app.runtime.store.all('goals')
        assert len(goals)==4 and all(g['state']=='COMPLETED' for g in goals),[(g['template'],g['state']) for g in goals]
        assert len(list((home/'reports').glob('*.md')))==4
        assert {g['template'] for g in goals}=={'python-api','markdown-outline'}
        assert len(app.runtime.store.db.execute("SELECT * FROM experiences WHERE outcome='FAILURE'").fetchall())==2
        assert len(app.runtime.store.db.execute("SELECT * FROM strategy_assessments WHERE verdict='SUCCESS'").fetchall())==2
        actions=app.runtime.store.db.execute("SELECT * FROM actions WHERE capability='world.skill'").fetchall()
        assert len(actions)==1 and actions[0]['state']=='SUCCEEDED'
        rid=app.work.port.skill_bindings['MD_OUTLINE_2'];skill=RecordService(app.runtime.store).read(rid)['payload']
        assert skill['state']=='ACTIVE' and skill['installed'] is False
        assert all(x['passed'] for x in skill['tests']['cases'])
        assert app.runtime.store.db.execute("SELECT count(*) FROM cognitive_requests").fetchone()[0]==0
        assert not app.runtime.store.db.execute("SELECT 1 FROM subject_intentions WHERE state='PENDING' AND slot_key='concern-document-tool-reuse'").fetchone()
        assert app.status()['view']['living_self']['presence']!='FOCUSED'
        ident=app.runtime.identity_id;clock=app.clock;action_count=len(app.runtime.store.all('actions'));app.close()
        with LifeApplication(home,clock=clock) as other:
            assert other.runtime.identity_id==ident
            assert other.work.port.skill_bindings['MD_OUTLINE_2']==rid
            advance(other,16)
            assert len(other.runtime.store.all('actions'))==action_count
            assert len(other.runtime.store.db.execute("SELECT * FROM actions WHERE capability='world.skill'").fetchall())==1


def test_document_recipe_and_oracle_boundary():
    data={'filename':'x.md','sha256':'0'*64,'source':'# One\n```\n## Fake\n```\n## Two\n### Three\n####### Not heading\nplain'}
    assert outline('MD_OUTLINE_1',data)!=expected_outline(data)
    assert outline('MD_OUTLINE_3',data)==expected_outline(data)



def test_renamed_qualification_file_does_not_count_as_independent_later_use(tmp_path):
    import shutil

    repo = tmp_path/'approved'
    for name in (*SOURCES[:2], *TRAIN):
        target = repo/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO/name, target)
    shutil.copyfile(REPO/TRAIN[1], repo/'renamed.py')
    home = tmp_path/'life'
    baseline, repeated, unseen = tuple(material_for(repo, name) for name in (SOURCES[0], 'renamed.py', SOURCES[1]))
    practice, heldout, transfer = tuple(material_for(repo, name) for name in TRAIN)
    write_config(home, LifeConfig(project_root=str(repo), materials=(baseline, repeated, unseen),
        practice=practice, heldout=heldout, transfer=transfer,
        max_autonomous_materials=3, activity_interval_seconds=.5))

    with LifeApplication(home, clock=VirtualClock(), bootstrap_grant=True) as app:
        advance(app, 160)
        assert repeated.sha256 == heldout.sha256 and repeated.relative_path != heldout.relative_path
        assert all(app.work.goal_for(m.material_id)['state'] == 'COMPLETED' for m in (baseline, repeated, unseen))
        assert len(app.work.artifacts()) == 6
        records = RecordService(app.runtime.store)
        assessments = app.runtime.store.all('strategy_assessments')
        cases = [records.read(row['record_id'])['payload']['episode']['case']['data']['filename'] for row in assessments]
        assert cases == [unseen.relative_path]
        assert assessments[0]['verdict'] == 'SUCCESS'
        assert app.work.assess_later_use() is None


@pytest.mark.parametrize('availability', ['retired', 'grant-revoked'])
def test_unavailable_document_skill_does_not_block_the_independently_verified_method(tmp_path, monkeypatch, availability):
    from nana_core.contracts import GrantSpec
    from nana_core.continuity.project_work.port import ProjectMaterialPort

    home = tmp_path / 'life'
    config = initialize(home)
    lookup = ProjectMaterialPort.skill_for
    affected = []
    target = config.materials[-1]
    resource = f'project://{target.material_id}/inventory'

    def restrict_before_next_plan(port, method):
        record_id = getattr(port, 'skill_bindings', {}).get(method)
        if record_id and not affected:
            runtime = app.runtime
            affected.append(record_id)
            if availability == 'retired':
                port.code_skills.retire(record_id, authority=runtime.authority)
            else:
                kernel = runtime.work.agency.realization.kernel
                old, = runtime.store.all('grants')
                spec = GrantSpec.model_validate_json(old['body_json'])
                kernel.revoke(old['grant_id'], runtime.authority)
                kernel.grant(spec.model_copy(update={'capabilities': tuple(capability for capability in spec.capabilities
                    if capability != 'world.skill')}), runtime.authority)
                kernel.grant(spec.model_copy(update={'capabilities': ('world.skill',),
                    'resources': tuple(path for path in spec.resources if path != resource)}), runtime.authority)
        return lookup(port, method)

    monkeypatch.setattr(ProjectMaterialPort, 'skill_for', restrict_before_next_plan)
    with LifeApplication(home, clock=VirtualClock(), bootstrap_grant=True) as app:
        advance(app, 240)
        assert len(affected) == 1
        runtime = app.runtime
        goal = app.work.goal_for(target.material_id)
        assert goal is not None
        assert goal['state'] == 'COMPLETED'
        assert not runtime.store.db.execute("SELECT 1 FROM actions WHERE capability='world.skill'").fetchone()
        records = RecordService(runtime.store)
        plan = records.read(json.loads(goal['body_json'])['plan_record_id'])
        compute = next(step for step in plan['payload']['steps'] if step['capability'] == 'world.compute')
        assert compute['args']['method'] == 'MD_OUTLINE_2'
        lesson, method = runtime.work.open_learning.strategy('markdown-outline', 'project-work')
        assert method == 'MD_OUTLINE_2' and plan['payload']['strategy_ids'] == [lesson]
        if availability == 'grant-revoked':
            assert records.read(affected[0])['payload']['state'] == 'ACTIVE'
            action, = runtime.store.db.execute("SELECT * FROM actions WHERE goal_id=? AND capability='world.compute'",
                                              (goal['goal_id'],)).fetchall()
            assert action['state'] == 'SUCCEEDED'
            evaluation, = runtime.store.db.execute("SELECT a.* FROM strategy_assessments a JOIN lessons l ON l.lesson_id=a.lesson_id "
                                                     "WHERE l.record_id=?", (lesson,)).fetchall()
            assert evaluation['verdict'] == 'SUCCESS'
            assert records.read(evaluation['record_id'])['payload']['episode']['action_id'] == action['action_id']
        assert len(list((home / 'reports').glob('*.md'))) == 4


def test_unseen_document_uses_builtin_when_learned_outline_is_too_shallow(tmp_path):
    # The established depth-two method cannot cover this approved depth-three file.
    import shutil
    repo=tmp_path/'approved';repo.mkdir()
    for name in (*SOURCES[:3],*TRAIN,*DOCS):
        dest=repo/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(REPO/name,dest)
    late=repo/'late.md';late.write_text('# Late\n## Sub\n### Previously unseen depth\n')
    home=tmp_path/'life'
    config=LifeConfig(project_root=str(repo),materials=tuple(material_for(repo,p) for p in (*SOURCES[:3],'late.md')),practice=material_for(repo,TRAIN[0]),heldout=material_for(repo,TRAIN[1]),transfer=material_for(repo,TRAIN[2]),document_learning=tuple(material_for(repo,p) for p in DOCS),max_autonomous_materials=4,activity_interval_seconds=.5)
    write_config(home,config)
    with LifeApplication(home,clock=VirtualClock(),bootstrap_grant=True) as app:
        advance(app,240)
        store = app.runtime.store
        target = config.materials[-1]
        goal = app.work.goal_for(target.material_id)
        assert goal['state'] == 'COMPLETED'
        plan = RecordService(store).read(json.loads(goal['body_json'])['plan_record_id'])['payload']
        compute = next(step for step in plan['steps'] if step['capability'] == 'world.compute')
        assert compute['args']['method'] == 'MD_OUTLINE_3'
        assert not plan['strategy_ids']
        cycle = store.db.execute(
            'SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id '
            'WHERE e.source_key=?', ('development.project.request.' + app.work.objects[target.material_id].objective_id,)
        ).fetchone()
        judgment = app.runtime.subject.result(cycle).judgment
        assert judgment.selected_method is None and not judgment.lesson_ids
        lesson = store.db.execute("SELECT * FROM lessons WHERE task_class='markdown-outline'").fetchone()
        assert lesson['state'] == 'ACTIVE'
        assert app.runtime.work.open_learning.strategy('markdown-outline','project-work')[1] == 'MD_OUTLINE_2'
        assert not store.db.execute('SELECT 1 FROM strategy_assessments WHERE lesson_id=?', (lesson['lesson_id'],)).fetchone()
        assert len(list((home/'reports').glob('*.md')))==4
        before=len(app.runtime.store.all('actions'));advance(app,20)
        assert len(app.runtime.store.all('actions'))==before


def test_learned_outline_only_transfers_to_fitting_approved_private_documents(tmp_path):
    from nana_core.continuity.project_work.port import read_material
    from nana_core.continuity.project_work.service import capture, post
    from nana_core.continuity.subject.growth_life import project
    from nana_core.continuity.subject.opportunities import ConcernCue

    home = tmp_path / 'life'
    private_guide = 'docs/nana_living_v4_daily_use/IMPLEMENTATION.md'
    public_fit = material_for(REPO, SOURCES[2])
    private_fit = material_for(REPO, SOURCES[3]).model_copy(update={'private_analysis': True})
    private_deep = material_for(REPO, private_guide).model_copy(update={'private_analysis': True})
    materials = (public_fit, private_fit, private_deep)
    write_config(home, LifeConfig(project_root=str(REPO), materials=materials,
        practice=material_for(REPO, TRAIN[0]), heldout=material_for(REPO, TRAIN[1]),
        transfer=material_for(REPO, TRAIN[2]), document_learning=tuple(material_for(REPO, name) for name in DOCS),
        max_autonomous_materials=0, allow_local_skills=False))
    expected = {material.material_id: expected_outline(read_material(REPO, material)) for material in materials}
    assert [max(row['level'] for row in expected[m.material_id]) for m in materials] == [2, 2, 3]

    clock = VirtualClock()
    with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
        runtime = app.runtime
        identity = runtime.identity_id
        cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP',
            topic_key='learn-document-navigation', program_id='learn.markdown-outline', possible_behaviors=('LEARN',))
        source = capture(runtime, 'select-document-navigation', cue.model_dump(mode='json'),
                         predicate='concern.select-document-navigation')
        post(runtime, 'select-document-navigation', (source,), task_class='markdown-outline')
        app.work.run_until(lambda: runtime.work.open_learning.strategy('markdown-outline', 'project-work') is not None)
        learned, method = runtime.work.open_learning.strategy('markdown-outline', 'project-work')
        assert method == 'MD_OUTLINE_2'
        original_lesson, = runtime.store.all('lessons')
        grants = runtime.store.all('grants')

    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        records = RecordService(runtime.store)
        assert runtime.identity_id == identity
        assert runtime.store.all('grants') == grants
        for material, selected in zip(materials, ('MD_OUTLINE_2', 'MD_OUTLINE_2', 'MD_OUTLINE_3'), strict=True):
            app.work.request(material.material_id)
            app.work.run_until(lambda: (goal := app.work.goal_for(material.material_id))
                               and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
            goal = app.work.goal_for(material.material_id)
            assert goal['state'] == 'COMPLETED', (material.relative_path, goal['state'])
            plan = records.read(json.loads(goal['body_json'])['plan_record_id'])
            assert plan['privacy_class'] == ('PERSONAL' if material.private_analysis else 'PROJECT')
            assert plan['payload']['strategy_ids'] == ([learned] if material != private_deep else [])
            namespace = 'local.project.' if material.private_analysis else 'development.project.'
            key = namespace + 'request.' + app.work.objects[material.material_id].objective_id
            event = runtime.store.db.execute('SELECT * FROM subject_events WHERE source_key=?', (key,)).fetchone()
            choice = runtime.store.db.execute('SELECT * FROM subject_cycles WHERE subject_event_id=?', (event['subject_event_id'],)).fetchone()
            decision = runtime.subject.result(choice)
            if material == private_deep:
                assert decision.judgment.selected_method is None and not decision.judgment.lesson_ids
            else:
                assert decision.judgment.selected_method == selected
            compute, = runtime.store.db.execute("SELECT * FROM actions WHERE goal_id=? AND capability='world.compute'",
                                                 (goal['goal_id'],))
            kernel = runtime.work.agency.realization.kernel
            assert compute['state'] == 'SUCCEEDED'
            result = json.loads(kernel.payload(compute, 'result_json'))
            assert (result['method'], result['data']) == (selected, expected[material.material_id])
            assert result['source_digest'] == material.sha256
            proof = app.work.assess_later_use()
            if material == private_deep:
                assert proof is None
                continue
            assessment = runtime.store.one('strategy_assessments', proof['later_use_assessment_id'])
            assert assessment['verdict'] == 'SUCCESS' and assessment['lesson_id'] == original_lesson['lesson_id']
            assert records.read(assessment['record_id'])['payload']['episode']['action_id'] == compute['action_id']
            if material.private_analysis:
                assert project(runtime.store, assessment['assessment_id'], scope='project-work',
                               privacy_classes=('PROJECT', 'PERSONAL')) is not None
                assert project(runtime.store, assessment['assessment_id'], scope='project-work',
                               privacy_classes=('PROJECT',)) is None

        for material in (private_fit, private_deep):
            key = 'local.project.request.' + app.work.objects[material.material_id].objective_id
            event = runtime.store.db.execute('SELECT record_id FROM subject_events WHERE source_key=?', (key,)).fetchone()
            request = records.read(event['record_id'])['payload']['input']
            bound, = request['constraint_memory_ids']
            cue_id, = request['source_memory_ids']
            assert bound != cue_id
            assert records.memory.read(bound)['privacy_class'] == 'PERSONAL'
            assert 'allowed_methods' not in json.loads(records.memory.read(cue_id)['text'])
            app.work.request(material.material_id)  # Repeating an acknowledged request keeps the original receipt.

        reports = [(json.loads(path.read_text())['source_path']) for path in (home / 'reports').glob('*.json')]
        assert reports == [public_fit.relative_path]
        assert len(runtime.store.all('strategy_assessments')) == 2
        assert runtime.store.one('lessons', original_lesson['lesson_id']) == original_lesson
        assert not runtime.store.all('cognitive_requests') and not runtime.store.all('runtime_cognition_calls')


@pytest.mark.parametrize('compiled', [True, False])
def test_verified_runtime_failure_is_separate_from_the_method_and_changes_future_use(tmp_path, monkeypatch, compiled):
    import shutil
    from nana_core.continuity.open_agency.code_skills import CodeSkillService
    from nana_core.continuity.project_work.port import ProjectMaterialPort
    from nana_core.life.config import update_config

    repo = tmp_path / 'sources'
    for name in (*SOURCES, *TRAIN, *DOCS):
        dest = repo / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, dest)
    (repo / 'follow-up.md').write_text('# Follow-up\n## Another approved case\n')
    home = tmp_path / 'life'
    config = LifeConfig(project_root=str(repo), materials=tuple(material_for(repo, name) for name in SOURCES),
        practice=material_for(repo, TRAIN[0]), heldout=material_for(repo, TRAIN[1]), transfer=material_for(repo, TRAIN[2]),
        document_learning=tuple(material_for(repo, name) for name in DOCS), allow_local_skills=compiled,
        max_autonomous_materials=4, activity_interval_seconds=.5)
    write_config(home, config)
    real_invoke = CodeSkillService.invoke

    def divergent_invoke(service, record_id, data):
        output = real_invoke(service, record_id, data)
        return [] if data['filename'] == SOURCES[-1] else output

    real_result = ProjectMaterialPort._result

    def divergent_compute(port, invocation):
        result = real_result(port, invocation)
        if invocation.capability == 'world.compute' and result.get('source_digest') == config.materials[-1].sha256:
            return {**result, 'data': []}
        return result

    if compiled:
        monkeypatch.setattr(CodeSkillService, 'invoke', divergent_invoke)
    else:
        monkeypatch.setattr(ProjectMaterialPort, '_result', divergent_compute)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
        advance(app, 240)
        store = app.runtime.store
        identity = app.runtime.identity_id
        failed = app.work.goal_for(config.materials[-1].material_id)
        assert failed['state'] == 'FAILED'
        capability = 'world.skill' if compiled else 'world.compute'
        action = store.db.execute('SELECT * FROM actions WHERE goal_id=? AND capability=?', (failed['goal_id'], capability)).fetchone()
        assert action['state'] == 'SUCCEEDED'  # Execution was verified, and the independent oracle failed its quality.
        lesson = store.db.execute("SELECT * FROM lessons WHERE task_class='markdown-outline'").fetchone()
        assert lesson['state'] == 'ACTIVE'
        assert not store.db.execute('SELECT 1 FROM strategy_assessments WHERE lesson_id=?', (lesson['lesson_id'],)).fetchone()
        revised = store.db.execute("SELECT r.record_id FROM continuity_records r JOIN events e ON e.event_id=r.event_id "
            "WHERE e.source_namespace='world.execution-mismatch' AND e.source_key=?",
            (action['action_id'],)).fetchone()
        assert revised
        record = RecordService(store).read(revised['record_id'])
        assert record['record_kind'] == ('CODE_SKILL' if compiled else 'RUNTIME_WORK')
        assert record['payload'].get('state' if compiled else 'kind') == ('SUSPENDED' if compiled else 'EXECUTION_MISMATCH')
        execution_source = store.db.execute("SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON m.source_evidence_id=e.evidence_id "
            "WHERE e.source_namespace='recorded.project.local-action' AND e.source_reference=?", (action['action_id'],)).fetchone()[0]
        assert app.work.assess_later_use() is None

    follow = material_for(repo, 'follow-up.md')
    update_config(home, config.model_copy(update={'revision': 2, 'materials': (*config.materials, follow)}), expected_revision=1)
    with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
        assert app.runtime.identity_id == identity
        app.work.request(follow.material_id)
        app.work.run_until(lambda: (goal := app.work.goal_for(follow.material_id)) and goal['state'] in {'COMPLETED', 'FAILED', 'BLOCKED'})
        goal = app.work.goal_for(follow.material_id)
        assert goal['state'] == 'COMPLETED'
        kernel = app.runtime.work.agency.realization.kernel
        compute = app.runtime.store.db.execute("SELECT * FROM actions WHERE goal_id=? AND capability='world.compute'", (goal['goal_id'],)).fetchone()
        assert json.loads(kernel.payload(compute, 'args_json'))['method'] == 'MD_OUTLINE_2'
        assert not app.runtime.store.db.execute("SELECT 1 FROM actions WHERE goal_id=? AND capability='world.skill'", (goal['goal_id'],)).fetchone()
        app.forget(execution_source)
        assert app.runtime.store.one('continuity_records', revised['record_id'])['lifecycle'] == 'DELETED'
        assert app.runtime.work.open_learning.strategy('markdown-outline', 'project-work')[1] == 'MD_OUTLINE_2'
