"""Dev application facade: structured requests through original C/D/F/G/Kernel.

No LLM credentials, ambient project walk or unreviewed adoption. Each request
installs only finite program descriptions; the original C chooses its intention.
"""
import hashlib
import json
import time
from pathlib import Path
from contextlib import contextmanager
from ...actions import OperatorAuthority
from ...contracts import CoreError, GrantSpec
from ...storage import canonical, digest
from .. import ContinuityStore, IdentityService
from ..memory import MemoryService, PRIVATE_PROJECT_ACTION
from ..contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType
from ..records import RecordService
from ..subject import SubjectInput
from ..subject.opportunities import ConcernCue
from ..open_agency.contracts import Objective, Operator
from ..open_agency.service import OpenGoalPolicy
from ..open_agency.learning import LearningCase, LearningSpec, evaluation_input_key, qualification_spec
from ..autonomy.governance import GovernanceController
from ...presence.runtime import NanaRuntime
from ...presence.contracts import RuntimeConfig, LivingRuntimeConfig, RuntimeEvent, Cause, SECOND, HOUR
from .port import ProjectMaterial, ProjectMaterialPort, read_material, read_material_bytes,expected_material
from .oracle import expected_inventory


def learning_spec(practice, heldout, transfer):
    """Answers are host evaluator inputs, not proposer inputs."""
    def case(key, context, data):
        return LearningCase(case_id=key, context=context, data=data, expected=expected_inventory(data))
    return LearningSpec(learning_key='learn.python-api', domain='python-api', baseline_method='PYTHON_TOP_DEFS', hypotheses=('PYTHON_AST_API',),
        practice=(case('practice', 'project-api', practice),), evaluation=(case('heldout', 'project-api', heldout),), transfer=(case('transfer', 'onboarding', transfer),))


@contextmanager
def open_project_runtime(path, clock):
    with ContinuityStore(path, clock, schema_target=13) as store:
        IdentityService(store, OperatorAuthority())
        MemoryService(store).entity('project-user', 'PERSON')
    config = RuntimeConfig(schema_target=13, scopes=('project-work',), entity_id='project-user', privacy_classes=('PUBLIC', 'PROJECT'),
        max_calls_per_day=32, lease_us=2*HOUR, heartbeat_us=15*60*SECOND, review_interval_us=HOUR, idle_recall_us=HOUR,
        living=LivingRuntimeConfig(background_fraction_percent=80, maintenance_interval_us=HOUR))
    with NanaRuntime(path, config, clock=clock) as runtime:
        yield runtime


def capture(runtime, key, data, *, kind='DIRECT_OBSERVATION', parents=(), predicate=None, event_time_us=None, correction_of=None):
    memory=MemoryService(runtime.store); text=canonical(data) if not isinstance(data,str) else data
    previous=runtime.store.db.execute("SELECT observed_time_us FROM continuity_evidence WHERE source_namespace='recorded.project.material' AND source_reference=?",(key,)).fetchone()
    observed=previous[0] if previous else runtime.clock.utc_now_us()
    eid=memory.capture(EvidenceInput(provenance=Provenance(domain='DEVELOPMENT_PROJECT',source_namespace='recorded.project.material', source_reference=key, source_kind=kind), text=text,
        privacy_class='PROJECT', observed_time_us=observed,event_time_us=event_time_us))
    existing=runtime.store.db.execute("SELECT memory_id FROM memories WHERE source_evidence_id=? AND lifecycle='ACTIVE'",(eid,)).fetchone()
    return existing[0] if existing else memory.add(MemoryCandidate(entity_id='project-user',scope='project-work',memory_type=MemoryType.EPISODIC,
        epistemic_kind='BELIEF' if kind=='MODEL_DERIVATION' else 'STATEMENT' if kind=='USER_STATEMENT' else 'OBSERVATION',source_evidence_id=eid,text=text,derived_from=parents,predicate_key=predicate,correction_of=correction_of))


def configure_project_learning(runtime, specs, *, source_prefix, material_field, proposer):
    training_sources = {}
    for spec in specs:
        try:
            training_sources[spec.learning_key] = tuple(
                capture(runtime, source_prefix + digest(case.data),
                        {'origin': 'DEVELOPMENT_PROJECT', material_field: case.data})
                for case in (*spec.practice, *spec.evaluation, *spec.transfer)
            )
        except CoreError as exc:
            if exc.code != 'SOURCE_DELETED':
                raise
            # Leave the withdrawn input tombstoned. Other courses can start.
    available = tuple(spec for spec in specs if spec.learning_key in training_sources)
    runtime.work.configure_open_learning(available, source_memory_ids_by_program=training_sources, proposer=proposer)


def post(runtime, key, mids, *, task_class="python-api", private=False, **kwargs):
    source_key = ('local.project.' if private else 'development.project.') + key
    old=runtime.store.db.execute("SELECT queue_id FROM runtime_queue WHERE source_key=?",(source_key,)).fetchone()
    if old:return old[0]
    inp=SubjectInput(domain='SOURCED_LIFE' if private else 'DEVELOPMENT_MATERIAL',source_key=source_key,kind='WAKE',origin='SELF_WAKE',entity_id='project-user',scope='project-work',
        observed_at_us=runtime.clock.utc_now_us(),source_memory_ids=mids,privacy_class='PERSONAL' if private else 'PROJECT',task_class=task_class,**kwargs)
    return runtime.submit(RuntimeEvent(event_type='SELF_EVENT',trigger='SELF_TRIGGER',input=inp,
        causes=(Cause(kind='MEMORY',reference_id=mids[0]),),due_at_us=runtime.clock.utc_now_us()))


def _private_project_cue(runtime, key, cue, parent, *, predicate=None):
    memory = runtime.work.agency.records.memory
    prior = runtime.store.db.execute("SELECT payload_artifact_id,state,observed_time_us FROM continuity_evidence "
        "WHERE source_namespace='recorded.subject.concern' AND source_reference=?", (key,)).fetchone()
    if prior and prior['state'] != 'AVAILABLE':
        raise CoreError('SOURCE_DELETED')
    text = json.loads(runtime.store.artifact(prior['payload_artifact_id']))['text'] if prior else cue.model_dump_json()
    evidence = memory.capture(EvidenceInput(provenance=Provenance(domain='SELF_COGNITION',
        source_namespace='recorded.subject.concern', source_reference=key, source_kind='MODEL_DERIVATION'),
        text=text, privacy_class='PERSONAL', observed_time_us=prior['observed_time_us'] if prior else runtime.clock.utc_now_us()))
    return memory.add(MemoryCandidate(entity_id=runtime.config.entity_id, scope='project-work', memory_type=MemoryType.PROSPECTIVE,
        epistemic_kind='INFERENCE', source_evidence_id=evidence, text=text, derived_from=(parent,), predicate_key=predicate))


def source_objective(material, expected, *, suffix='request',motivation_source='PROJECT_COMPLETION'):
    key=material.material_id; program='project.'+key+('-private-' if material.private_analysis else '-')+suffix
    domain='python-api' if material.task_type=='PYTHON_API' else 'markdown-outline'
    baseline='PYTHON_TOP_DEFS' if material.task_type=='PYTHON_API' else 'MD_OUTLINE_1'
    prefix = 'project://'+key+'/'
    private = material.private_analysis
    segment = 'private-' if private else ''
    operators = (
        Operator(operator_id='inspect',capability='world.observe',resource=prefix+segment+'source',produces=('seen',),args={}),
        Operator(operator_id='inventory',capability='world.compute',resource=prefix+segment+'inventory',requires=('seen',),produces=('indexed',),
            args={'method':baseline,'input_from':'inspect','data_privacy':'PERSONAL' if private else 'PROJECT'},strategy_selectable=True,expected_digest=digest(expected)),
    )
    if not private:
        operators += (Operator(operator_id='publish',capability='world.publish',resource=prefix+'report',requires=('indexed',),
            produces=('report',),args={'input_from':'inventory','data_privacy':'PROJECT'},expected_digest=digest(expected)),)
    return Objective(objective_id=program,scope='project-work',motivation_source=motivation_source,task_domain=domain,
                     desired=('indexed',) if private else ('report',),operators=operators)


class ProjectWork:
    """Application-owned facade. Receives explicit manifests and original Runtime."""
    def __init__(self, runtime, repo, materials, output, spec=None, *, grant=False,allow_skills=False,motivation_source='PROJECT_COMPLETION'):
        self.runtime=runtime; self.port=ProjectMaterialPort(runtime.identity_id,repo,materials,output)
        self.objects={m.material_id:source_objective(m,expected_material(m.task_type,read_material(repo,m)),motivation_source=motivation_source) for m in materials}
        # Recovery descriptions are host configuration. No grants are recreated
        # on reopening; caller must explicitly request local development authority.
        all_objects=tuple(self.objects.values())
        GovernanceController(runtime.store,runtime.authority).initialize(runtime.authority)
        runtime.work.configure_open_agency(OpenGoalPolicy(all_objects),self.port)
        if spec:
            specs=(spec,) if isinstance(spec,LearningSpec) else tuple(spec)
            private_digests = {m.sha256 for m in materials if m.private_analysis}
            if private_digests and any(isinstance(case.data,dict) and isinstance(case.data.get('sha256'),str)
                    and case.data['sha256'] in private_digests
                    for s in specs for case in (*s.practice, *s.evaluation, *s.transfer)):
                raise CoreError('PROJECT_PRIVATE_ANALYSIS_TRAINING_OVERLAP')
            from .documents import PracticeRecipeProposer
            configure_project_learning(runtime, specs, source_prefix='dataset:', material_field='source',
                                       proposer=PracticeRecipeProposer())
        if grant:
            kernel=runtime.work.agency.realization.kernel;now=runtime.clock.utc_now_us()
            kernel.grant(GrantSpec(capabilities=('world.observe','world.compute','world.publish',kernel.verify_capability,*(('world.skill',) if allow_skills else ())),
                resources=tuple(op.resource for obj in self.objects.values() for op in obj.operators),not_before_us=now,expires_at_us=now+HOUR),runtime.authority)
            kernel.set_budgets({'write_attempts':32,'external_requests':128,'cost_micro_units':128},runtime.authority)

    def assess_later_use(self):
        """One independently verified new material may inform future C attention."""
        if not self.runtime.work.open_learning:return None
        r=self.runtime
        agency=r.work.agency
        records=agency.records
        kernel=agency.realization.kernel
        from ..world_loop.learning import EpisodeLearning
        from ..open_agency.learning import LearningCase
        for material in self.port.materials.values():
            domain='python-api' if material.task_type=='PYTHON_API' else 'markdown-outline'
            goal=self.goal_for(material.material_id)
            if not goal or goal['state'] not in {'COMPLETED','FAILED'}:continue
            work=r.store.one('jobs',json.loads(goal['body_json'])['work_id'])
            head=r.store.one('continuity_records',work['record_id']) if work else None
            privacy = 'PERSONAL' if material.private_analysis else 'PROJECT'
            if (not head or head['lifecycle']!='ACTIVE' or head['scope']!='project-work'
                    or head['privacy_class']!=privacy or not records.current_support(head['record_id'])):continue
            plan=records.read(head['record_id'])['payload']
            # Credit only the lesson cited by the actual verified plan. A
            # newer lesson can implement the same method under another source.
            lessons=[]
            for rid in plan['strategy_ids']:
                lesson=r.store.db.execute("SELECT * FROM lessons WHERE record_id=? AND task_class=? AND state='ACTIVE'",
                    (rid,domain)).fetchone()
                if lesson:
                    rule=records.read(rid)['payload']['rule']
                    if rule.get('kind')=='METHOD_SELECTION':lessons.append((lesson,rule))
            if len(lessons)!=1:continue
            lesson,rule=lessons[0];method=rule['method']
            resource = 'project://'+material.material_id+('/private-inventory' if material.private_analysis else '/inventory')
            verified=next((output for output in agency._current_outputs(work)
                if output['plan_record_id']==head['record_id'] and output['operator_id']=='inventory'),None)
            if not verified:continue
            action=r.store.one('actions',verified['action_id'])
            if (not action or action['state']!='SUCCEEDED' or action['goal_id']!=goal['goal_id']
                    or action['plan_id']!=plan['plan_id'] or action['resource']!=resource
                    or action['capability'] not in {'world.compute','world.skill'}):continue
            key='later-'+digest([lesson['lesson_id'],material.sha256])[:40]
            if r.store.db.execute('SELECT 1 FROM strategy_assessments WHERE lesson_id=? AND episode_key=?',(lesson['lesson_id'],key)).fetchone():continue
            if r.store.db.execute("SELECT 1 FROM events WHERE source_namespace='world.execution-mismatch' AND source_key=?",
                (action['action_id'],)).fetchone():continue
            try:actual=json.loads(kernel.payload(action,'result_json'))
            except CoreError:continue
            if actual.get('method')!=method or actual.get('source_digest')!=material.sha256:continue
            if self._has_prior_method_exposure(action,material,method):continue
            source=read_material(self.port.root,material)
            case=LearningCase(case_id='later-material',context='later-project-navigation',data=source,expected=expected_material(material.task_type,source))
            namespace = PRIVATE_PROJECT_ACTION if material.private_analysis else 'recorded.project.local-action'
            mid=r.store.db.execute("SELECT memory_id FROM memories m JOIN continuity_evidence e ON m.source_evidence_id=e.evidence_id WHERE e.source_namespace=? AND e.source_reference=? AND m.memory_id=? AND m.privacy_class=? AND m.lifecycle='ACTIVE' LIMIT 1",(namespace,action['action_id'],verified['memory_id'],privacy)).fetchone()
            if not mid:continue
            review=EpisodeLearning(r.store,r.authority,scopes=('project-work',),privacy_classes=r.config.privacy_classes)
            actual_digest=digest(actual['data']);expected_digest=digest(case.expected)
            if actual_digest!=expected_digest and review._evaluate_case(method,case,verified_source=True)['all_passed']:
                # Independent replay cannot turn a verified execution failure
                # into positive transfer or disprove the working method.
                skill_id=actual.get('skill_record_id')
                skill=r.store.one('continuity_records',skill_id) if skill_id in plan['strategy_ids'] else None
                if (action['capability']=='world.skill' and skill and skill['lifecycle']=='ACTIVE'
                        and verified['quality'] is False):
                    mismatch=self.port.code_skills.suspend_verified_execution(skill_id,action_id=action['action_id'],
                        memory_id=mid[0],plan_record_id=head['record_id'],authority=r.authority)
                else:
                    with r.store.transaction('world.execution_mismatch',{'action_id':action['action_id']},
                            source_namespace='world.execution-mismatch',source_key=action['action_id']) as tx:
                        mismatch=records.create(tx,kind='RUNTIME_WORK',scope=head['scope'],
                            payload={'kind':'EXECUTION_MISMATCH','action_id':action['action_id'],'method':method,
                                'actual_digest':actual_digest,'expected_digest':expected_digest},
                            records=(head['record_id'],lesson['record_id']),memories=(mid[0],))
                r.refresh_attention()
                return {'execution_mismatch_record_id':mismatch,'source_memory_id':mid[0]}
            if actual_digest==expected_digest and not self._unseen_material(rule['trial_record_id'],source):
                continue
            episode={'episode_key':key,'lesson_id':lesson['lesson_id'],'case':case.model_dump(mode='json'),'action_id':action['action_id'],'actual_result_digest':actual_digest}
            if material.private_analysis:
                reuse = mid[0]
                assessment = review.assess_private_project(lesson['lesson_id'], reuse, episode, authority=r.authority)
            else:
                reuse=capture(r,key,{'strategy_episode':episode},kind='SYSTEM_VERIFICATION',parents=(mid[0],))
                assessment=review.assess(lesson['lesson_id'],reuse,authority=r.authority)
            r.refresh_attention()
            return {'later_use_assessment_id':assessment,'source_memory_id':reuse}
        return None

    def _has_prior_method_exposure(self, action, material, method):
        """A renamed input stays observed when its earlier receipt still has support."""
        agency = self.runtime.work.agency
        kernel = agency.realization.kernel
        segment = 'private-inventory' if material.private_analysis else 'inventory'
        privacy = 'PERSONAL' if material.private_analysis else 'PROJECT'
        namespace = PRIVATE_PROJECT_ACTION if material.private_analysis else 'recorded.project.local-action'
        domain = 'python-api' if material.task_type == 'PYTHON_API' else 'markdown-outline'
        previous = self.runtime.store.db.execute(
            "SELECT a.*,x.record_id AS exposure_record_id FROM experiences x "
            "JOIN continuity_records h ON h.record_id=x.record_id "
            "JOIN memories m ON m.memory_id=x.result_memory_id "
            "JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
            "JOIN actions a ON a.action_id=e.source_reference "
            "JOIN continuity_records r ON r.record_id=json_extract(a.result_json,'$.action_payload_record') "
            "JOIN artifacts p ON p.artifact_id=r.payload_artifact_id "
            "WHERE x.task_class=? AND e.source_namespace=? AND e.state='AVAILABLE' "
            "AND m.scope='project-work' AND m.privacy_class=? AND m.lifecycle='ACTIVE' "
            "AND h.scope=m.scope AND h.privacy_class=m.privacy_class AND h.lifecycle='ACTIVE' "
            "AND m.assessment IN ('CURRENT','UNASSESSED') AND r.scope=m.scope "
            "AND r.privacy_class=m.privacy_class AND r.lifecycle='ACTIVE' "
            "AND a.state='SUCCEEDED' AND a.capability IN ('world.compute','world.skill') "
            "AND a.resource GLOB ? AND a.rowid<(SELECT rowid FROM actions WHERE action_id=?) "
            "AND CASE WHEN json_valid(CAST(p.payload AS TEXT)) THEN "
            "coalesce(json_extract(CAST(p.payload AS TEXT),'$.source_digest'),?)=? END",
            (domain, namespace, privacy, f'project://*/{segment}', action['action_id'], material.sha256, material.sha256))
        for earlier in previous:
            if not agency.records.current_support(earlier['exposure_record_id'], read_payload=False):
                continue
            try:
                result = json.loads(kernel.payload(earlier, 'result_json'))
            except CoreError:
                continue
            if result.get('method') == method:
                continue
            if result.get('source_digest') == material.sha256:
                return True
            # A legacy receipt without an input digest can only match a path in
            # the current exact manifest, never an out-of-manifest history item.
            if result.get('source_digest') is None and any(
                earlier['resource'] == f'project://{candidate.material_id}/{segment}'
                and (candidate.sha256, candidate.task_type, candidate.private_analysis)
                    == (material.sha256, material.task_type, material.private_analysis)
                for candidate in self.port.materials.values()
            ):
                return True
        return False

    def _unseen_material(self, trial_record_id, source):
        # Read the historical learning input sealed by this exact trial.
        # Host configuration may have changed since qualification.
        spec = qualification_spec(self.runtime.work.agency.records, trial_record_id)
        if not spec:
            return False
        # The oracle analyzes the file contents. A copy under a different path
        # can be useful work, but it does not provide a new evaluation input.
        current = evaluation_input_key(spec.domain, source)
        return all(evaluation_input_key(spec.domain, case.data) != current
                   for case in (*spec.practice, *spec.evaluation, *spec.transfer))

    def goal_for(self, material_id):
        obj=self.objects[material_id]
        row=self.runtime.store.db.execute("SELECT g.* FROM goals g JOIN continuity_records r ON r.record_id=json_extract(g.body_json,'$.record_id') JOIN artifacts a ON a.artifact_id=r.payload_artifact_id WHERE json_extract(CAST(a.payload AS TEXT),'$.objective.objective_id')=? ORDER BY g.rowid DESC LIMIT 1",(obj.objective_id,)).fetchone()
        return dict(row) if row else None

    def request(self, material_id):
        r=self.runtime;obj=self.objects[material_id]
        material=self.port.materials[material_id];source=read_material(self.port.root,material)
        root_data = {'origin':'DEVELOPMENT_PROJECT'}
        if not material.private_analysis:
            root_data['source'] = source
        root_key = ('private-input:' if material.private_analysis else 'input:') + material_id
        root=capture(r,root_key,root_data)
        cue=ConcernCue(cue_kind='OPEN_LOOP',topic_key=obj.objective_id,motivation_source=obj.motivation_source,program_id=obj.objective_id)
        compute_resource=next(op.resource for op in obj.operators if op.capability=='world.compute')
        allowed=self.port.preferred_methods_for(compute_resource)
        constraints=()
        if material.private_analysis:
            mid = _private_project_cue(r, 'private-project.'+obj.objective_id, cue, root,
                                       predicate='concern.'+obj.objective_id)
            if allowed:
                fit = cue.model_copy(update={'allowed_methods': allowed})
                constraints = (_private_project_cue(r, 'private-project-method-fit.'+obj.objective_id, fit, mid),)
        else:
            mid=capture(r,'request:'+obj.objective_id,cue.model_dump(mode='json'),kind='MODEL_DERIVATION',parents=(root,),predicate='concern.'+obj.objective_id)
            learning=r.work.open_learning
            if allowed and learning and learning.strategy(obj.task_domain, obj.scope, max_privacy_class='PROJECT'):
                constraints=(capture(r,'method-fit:'+obj.objective_id,{'allowed_methods':allowed},
                                     kind='MODEL_DERIVATION',parents=(root,)),)
        post(r,'request.'+obj.objective_id,(mid,),task_class=obj.task_domain,private=material.private_analysis,
             constraint_memory_ids=constraints)
        return root

    def run_until(self, predicate, *, max_steps=96):
        start=time.monotonic();r=self.runtime
        for _ in range(max_steps):
            if predicate():return time.monotonic()-start
            r.clock.source.advance(SECOND);r.step()
        raise CoreError('PROJECT_BOUNDED_RUN_INCOMPLETE')

    def reflect_failure(self, experience_id):
        """Offer a real recorded failure, NOT a command to learn or a fabricated wish."""
        exp=self.runtime.store.one('experiences',experience_id)
        if not exp or exp['outcome']!='FAILURE' or exp['task_class']!='python-api':raise CoreError('PROJECT_CHECKED_FAILURE_REQUIRED')
        result = self.runtime.work.agency.records.memory.read(exp['result_memory_id'])
        return post(self.runtime,'review.'+experience_id,(exp['result_memory_id'],exp['verification_memory_id']),
                    reflection_experience_id=experience_id, private=result['privacy_class']=='PERSONAL')

    def lookup(self, material_id, qualified_name):
        """Read-only view from a still-supported independently verified inventory."""
        r=self.runtime;material=self.port.materials[material_id]
        if material.private_analysis:
            raise CoreError('PROJECT_PRIVATE_ANALYSIS_ONLY')
        source=read_material(self.port.root,material)
        rows=r.store.db.execute("SELECT * FROM actions WHERE resource=? AND capability='world.compute' AND state='SUCCEEDED' ORDER BY rowid DESC LIMIT 16",('project://'+material_id+'/inventory',)).fetchall()
        for action in rows:
            try:result=json.loads(r.work.agency.realization.kernel.payload(action,'result_json'))
            except CoreError:continue
            match=next((x for x in result['data'] if x['name']==qualified_name),None)
            if not match:continue
            line=match['line'];excerpt='\n'.join(source['source'].splitlines()[line-1:line+11])
            return {'source_path':material.relative_path,'source_digest':material.sha256,'symbol':qualified_name,'line':line,'excerpt':excerpt,
                    'coverage':'AT_MOST_12_SOURCE_LINES_NOT_FULL_FUNCTION','verified_action_id':action['action_id'],'execution':'NO_CODE_EXECUTED'}
        raise CoreError('PROJECT_SYMBOL_NOT_IN_CURRENT_VERIFIED_INVENTORY')

    def artifacts(self):
        return tuple(sorted(str(p) for p in self.port.output.iterdir() if p.suffix in {'.md','.json'}))


def material_for(repo, relative_path):
    # Caller supplies one explicit approved repository file; never auto-discover.
    task_type='MARKDOWN_OUTLINE' if Path(relative_path).suffix=='.md' else 'PYTHON_API'
    raw=read_material_bytes(repo,relative_path,task_type=task_type)
    material=ProjectMaterial(task_type=task_type,material_id='m'+hashlib.sha256(relative_path.encode()+raw).hexdigest()[:20],relative_path=relative_path,sha256=hashlib.sha256(raw).hexdigest())
    read_material(repo,material)
    return material
