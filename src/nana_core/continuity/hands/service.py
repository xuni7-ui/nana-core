"""Owned environment opportunities into original C/D/F/G. No decision loop here."""
import json,time
from ...contracts import CoreError,GrantSpec
from ...storage import digest
from ..project_work.service import capture, configure_project_learning, post
from ..subject.opportunities import ConcernCue
from ..open_agency.contracts import Objective,Operator
from ..open_agency.service import OpenGoalPolicy
from ..open_agency.learning import LearningSpec,LearningCase,IndependentEvaluator,evaluation_input_key,qualification_spec
from ..autonomy.governance import GovernanceController
from ..records import RecordService
from .contracts import ApplicationTask,HandsEffectContext,command_plan,load_target
from .port import OwnedApplicationPort


def expected(task):
    if task.kind in {'DOCUMENT','CONTENT'}:return task.wanted
    if task.kind=='FILES':return {'values':{dst:task.initial+':'+src for src,dst in task.wanted.items()},'submitted':False}
    return {'values':{k:task.wanted.get(k,'') for k in task.fields},'submitted':True}

def independent_commands(data):
    """Evaluator-only full desired workflow, not candidate output or effect receipt."""
    t=data['task']
    commands=([{'op':'REPLACE','value':t['wanted']}] if t['kind']=='DOCUMENT' else [{'op':'SET_FIELD','field':k,'value':''} for k in t['fields']]+[{'op':'SET_FIELD','field':k,'value':v} for k,v in sorted(t['wanted'].items())]+[{'op':'SUBMIT'}])
    return {'task_id':t['task_id'],'revision':data['revision'],'commands':commands}

class PracticeProposer:
    def propose_method(self,problem):
        evaluator=IndependentEvaluator()
        for method in problem.hypotheses:
            if evaluator.evaluate(method,problem.practice)['all_passed']:return method
        return problem.baseline_method

def specifications():
    def case(key,kind,context,value):
        t=ApplicationTask(task_id=key,kind=kind,initial='old draft ',wanted=value,fields=('other','label') if kind=='FORM' else (),context=context)
        data={'task':t.model_dump(mode='json'),'revision':1}
        return LearningCase(case_id=key,context=context,data=data,expected=independent_commands(data))
    return (LearningSpec(learning_key='learn.owned-document',domain='owned-document',baseline_method='HANDS_APPEND',hypotheses=('HANDS_REPLACE',),practice=(case('doc-practice','DOCUMENT','notes','a note'),),evaluation=(case('doc-heldout','DOCUMENT','notes','a different line'),),transfer=(case('doc-transfer','DOCUMENT','drafts','meeting title'),)),
            LearningSpec(learning_key='learn.owned-form',domain='owned-form',baseline_method='HANDS_POSITIONAL',hypotheses=('HANDS_NAMED',),practice=(case('form-practice','FORM','settings',{'label':'blue'}),),evaluation=(case('form-heldout','FORM','settings',{'label':'green'}),),transfer=(case('form-transfer','FORM','search',{'label':'amber'}),)))

class HandsWork:
    def __init__(self,runtime,profile,*,grant=False,allow_skills=False,browser_endpoint=None):
        self.runtime=runtime;self.port=OwnedApplicationPort(runtime.identity_id,load_target(profile),host_enabled=True);self.next_at=0;self.interval=500_000
        if browser_endpoint is not None:
            from .browser import OwnedBrowserPort
            self.port=OwnedBrowserPort(runtime.identity_id,self.port.target,browser_endpoint,host_enabled=True)
        self.objects={t.task_id:self.objective(t) for t in self.port.tasks.values()}
        self.policy=OpenGoalPolicy(tuple(self.objects.values()),dynamic_resources=tuple(op.resource for o in self.objects.values() for op in o.operators))
        GovernanceController(runtime.store,runtime.authority).initialize(runtime.authority)
        runtime.work.configure_open_agency(self.policy,self.port)
        self.port.context_provider=self._effect_context
        configure_project_learning(runtime, specifications(), source_prefix='owned-learning-input:',
                                   material_field='prepared_command_trial', proposer=PracticeProposer())
        runtime.work.activity_source=self
        self.skills=None
        if allow_skills:
            from .skills import HandsSkills
            self.skills=HandsSkills(self);runtime.work.skill_development=self.skills
        if grant:
            k=runtime.work.agency.realization.kernel;now=runtime.clock.utc_now_us()
            k.grant(GrantSpec(capabilities=('world.observe','world.compute','world.publish',k.verify_capability,*(('world.skill',) if allow_skills else ())),resources=tuple(op.resource for obj in self.objects.values() for op in obj.operators),not_before_us=now,expires_at_us=now+4*3600_000_000),runtime.authority)
            k.set_budgets({'write_attempts':64,'external_requests':512,'cost_micro_units':512},runtime.authority)
    def _effect_context(self,inv):
        r=self.runtime;a=r.store.one('actions',inv.action_id);attempt=r.store.one('attempts',inv.attempt_id)
        if not a or not attempt or not a['goal_id'] or not a['plan_id'] or not attempt['started_at_us']:raise CoreError('HANDS_FORMAL_ACTION_BINDING_REQUIRED')
        key=inv.resource.rsplit('/',2)[-2];task=self.port.tasks[key]
        holds=tuple(x[0] for x in r.store.db.execute('SELECT hold_id FROM budget_holds WHERE owner_id=? ORDER BY hold_id',(inv.attempt_id,)))
        return HandsEffectContext(action_id=inv.action_id,subject_id=r.identity_id,goal_id=a['goal_id'],plan_id=a['plan_id'],plan_step_id=a['effect_slot'],target_identity=self.port.target.instance_id,target_ownership_evidence=self.port.target.binding,
            allowed_effect=tuple(c['op'] for c in inv.args['data']['commands']),expected_outcome_digest=digest(expected(task)),grant_reference=attempt['grant_id'],budget_reference=holds,created_at_us=attempt['started_at_us'],deadline_us=attempt['started_at_us']+5_000_000,idempotency_key=inv.idempotency_key)
    def objective(self,task,skill=None):
        key=task.task_id;resource='hands://'+self.port.target.instance_id+'/'+key+'/'
        domains={'DOCUMENT':'owned-document','FORM':'owned-form','FILES':'owned-files','CONTENT':'owned-content'}
        methods={'DOCUMENT':'HANDS_APPEND','FORM':'HANDS_POSITIONAL','FILES':'HANDS_MOVE_DECLARED','CONTENT':'HANDS_UNIQUE_LINES'}
        return Objective(objective_id='hands.'+key+('-batch' if skill else ''),scope='project-work',motivation_source='PROJECT_COMPLETION',task_domain=domains[task.kind],desired=('applied',),operators=(
            Operator(operator_id='inspect',capability='world.observe',resource=resource+'source',produces=('seen',),args={}),
            Operator(operator_id='prepare',capability='world.skill' if skill else 'world.compute',resource=resource+'commands',requires=('seen',),produces=('prepared',),args={'input_from':'inspect','data_privacy':'PROJECT',**({'skill_record_id':skill} if skill else {'method':methods[task.kind]})},strategy_selectable=not skill),
            Operator(operator_id='apply',capability='world.publish',resource=resource+'effect',requires=('prepared',),produces=('applied',),args={'input_from':'prepare','data_privacy':'PROJECT'},expected_digest=digest(expected(task)))))
    def goal_for_object(self,obj):
        row=self.runtime.store.db.execute("SELECT g.* FROM goals g JOIN continuity_records r ON r.record_id=json_extract(g.body_json,'$.record_id') JOIN artifacts a ON a.artifact_id=r.payload_artifact_id WHERE json_extract(CAST(a.payload AS TEXT),'$.objective.objective_id')=? ORDER BY g.rowid DESC LIMIT 1",(obj.objective_id,)).fetchone()
        return dict(row) if row else None
    def goal_for(self,key):return self.goal_for_object(self.objects[key])
    def offer(self,obj,*,parents=()):
        r=self.runtime;task=self.port.tasks[obj.operators[0].resource.rsplit('/',2)[-2]]
        observation=self.port.peek(task.task_id)
        root=capture(r,'owned-source:'+obj.objective_id,{'origin':'REAL_OS_CONTROLLED_APPLICATION','binding':self.port.target.binding,'task':observation['task'],'initial_state':observation['state']},parents=parents)
        cue=ConcernCue(cue_kind='OPEN_LOOP',topic_key=obj.objective_id,program_id=obj.objective_id,motivation_source=obj.motivation_source)
        mid=capture(r,'owned-opportunity:'+obj.objective_id,cue.model_dump(mode='json'),kind='MODEL_DERIVATION',parents=(root,),predicate='concern.'+obj.objective_id)
        post(r,'owned.'+obj.objective_id,(mid,),task_class=obj.task_domain)
        return {'source':'OWNED_APPLICATION_OPPORTUNITY_NOT_COMMAND','source_memory_id':root}
    def assess_later_use(self):
        from ..world_loop.learning import EpisodeLearning

        r = self.runtime
        agency = r.work.agency
        records = agency.records
        kernel = agency.realization.kernel
        review = EpisodeLearning(r.store, r.authority, scopes=r.config.scopes, privacy_classes=r.config.privacy_classes)
        for task in self.port.tasks.values():
            if task.kind not in {'DOCUMENT', 'FORM'}:
                continue
            goal = self.goal_for(task.task_id)
            if not goal or goal['state'] not in {'COMPLETED', 'FAILED'}:
                continue
            work = r.store.one('jobs', json.loads(goal['body_json'])['work_id'])
            head = r.store.one('continuity_records', work['record_id']) if work else None
            if not head or head['lifecycle'] != 'ACTIVE' or not records.current_support(head['record_id']):
                continue
            plan_record_id = head['record_id']
            plan = records.read(plan_record_id)['payload']
            lesson = None
            for strategy_id in plan['strategy_ids']:
                lesson = r.store.db.execute("SELECT * FROM lessons WHERE record_id=? AND task_class=? AND state='ACTIVE'",
                    (strategy_id, self.objects[task.task_id].task_domain)).fetchone()
                if lesson:
                    break
            if not lesson:
                continue
            rule = records.read(lesson['record_id'])['payload']['rule']
            method = rule['method']
            outputs = {output['operator_id']: output for output in agency._current_outputs(work)
                       if output['plan_record_id'] == plan_record_id}
            prepared, effect = outputs.get('prepare'), outputs.get('apply')
            if not prepared or not effect:
                continue
            action = r.store.one('actions', prepared['action_id'])
            applied = r.store.one('actions', effect['action_id'])
            if (not action or not applied or action['capability'] != 'world.compute'
                    or applied['capability'] != 'world.publish' or any(
                        item['state'] != 'SUCCEEDED' or item['goal_id'] != goal['goal_id']
                        or item['plan_id'] != plan['plan_id'] for item in (action, applied))):
                continue
            key = 'owned-'+digest([lesson['lesson_id'], action['action_id']])[:40]
            if (r.store.db.execute('SELECT 1 FROM strategy_assessments WHERE lesson_id=? AND episode_key=?',
                                   (lesson['lesson_id'], key)).fetchone()
                    or r.store.db.execute("SELECT 1 FROM events WHERE source_namespace='world.execution-mismatch' AND source_key=?",
                                          (applied['action_id'],)).fetchone()):
                continue
            try:
                result = json.loads(records.memory.read(prepared['memory_id'])['text'])
                records.memory.read(effect['memory_id'])
                source = json.loads(kernel.payload(action, 'args_json'))['data']
                applied_data = json.loads(kernel.payload(applied, 'args_json'))['data']
            except CoreError:
                continue
            if result.get('method') != method or result['data'] != applied_data:
                continue
            # A repaired task is still the same occurrence, even across plans.
            earlier = r.store.db.execute("SELECT * FROM actions WHERE goal_id=? AND capability='world.compute' "
                "AND state='SUCCEEDED' AND action_id!=?", (goal['goal_id'], action['action_id']))
            try:
                if any(json.loads(kernel.payload(prior, 'result_json')).get('method') != method for prior in earlier):
                    continue
            except CoreError:
                continue
            case = LearningCase(case_id='real-later-owned-task', context=task.context, data=source,
                                expected=independent_commands(source))
            parents = (prepared['memory_id'], effect['memory_id'])
            if not effect['quality'] and (applied_data == case.expected
                    or review._evaluate_case(method, case, verified_source=True)['all_passed']):
                # Retain the actual failed outcome without crediting the replay
                # or blaming a preparation method that could produce the right commands.
                with r.store.transaction('world.execution_mismatch', {'action_id': applied['action_id']},
                        source_namespace='world.execution-mismatch', source_key=applied['action_id']) as tx:
                    rid = records.create(tx, kind='RUNTIME_WORK', scope='project-work',
                        payload={'kind':'EXECUTION_MISMATCH','action_id':applied['action_id'],'method':method,
                                 'actual_commands_digest':digest(applied_data),'expected_commands_digest':digest(case.expected)},
                        records=(plan_record_id, lesson['record_id']), memories=parents)
                return {'execution_mismatch_record_id':rid,'actual_external_task':task.task_id}
            if effect['quality']:
                spec = qualification_spec(records, rule['trial_record_id'])
                if not spec or spec.domain != lesson['task_class']:
                    continue
                current = evaluation_input_key(spec.domain, source)
                if any(evaluation_input_key(spec.domain, example.data) == current
                       for example in (*spec.practice, *spec.evaluation, *spec.transfer)):
                    continue
                # A verified effect can still be a replay of a later transfer.
                # Only suppress a repeat success, leaving new disproof visible.
                if applied_data == case.expected and self._has_current_transfer(records, lesson, current):
                    continue
            episode = {'episode_key':key,'lesson_id':lesson['lesson_id'],'case':case.model_dump(mode='json'),
                       'actual_effect_memory_id':effect['memory_id'],'actual_effect_quality':effect['quality'],
                       'action_id':effect['action_id'],'attribution':'REAL_EXTERNAL_TASK_WITH_INDEPENDENT_VERIFY_PLUS_PREPARATION_TRIAL'}
            observed = capture(r, 'owned-use:'+key, {'strategy_episode':episode}, kind='SYSTEM_VERIFICATION', parents=parents)
            aid = review.assess(lesson['lesson_id'], observed, authority=r.authority)
            return {'strategy_assessment_id':aid,'actual_external_task':task.task_id}
        return None

    def _has_current_transfer(self, records, lesson, input_key):
        rows = records.store.db.execute(
            "SELECT a.record_id FROM strategy_assessments a JOIN continuity_records h ON h.record_id=a.record_id "
            "WHERE a.lesson_id=? AND a.episode_key GLOB 'owned-*' AND a.verdict='SUCCESS' AND h.lifecycle='ACTIVE' "
            "AND h.scope='project-work' AND h.privacy_class='PROJECT' ORDER BY a.rowid DESC",
            (lesson['lesson_id'],),
        )
        for row in rows:
            record_id = row['record_id']
            if not records.current_support(record_id, read_payload=False):
                continue
            episode = records.read(record_id)['payload']['episode']
            if evaluation_input_key(lesson['task_class'], episode['case']['data']) == input_key:
                return True
        return False

    def _failure_review_pending(self, domain):
        r = self.runtime
        agency = r.work.agency
        for goal in r.store.db.execute("SELECT body_json FROM goals WHERE state='FAILED' AND template=?", (domain,)):
            work = r.store.one('jobs', json.loads(goal['body_json'])['work_id'])
            if not work or not agency.records.current_support(work['record_id']):
                continue
            for output in reversed(agency._current_outputs(work)):
                if output['quality'] or not output['experience_id']:
                    continue
                experience = r.store.one('experiences', output['experience_id'])
                if not experience or not r.subject.visible(experience['record_id'], 'project-work'):
                    break
                # The existing scheduled review may settle without adopting a
                # lesson. A finished REST decision must survive host restart.
                settled = r.store.db.execute(
                    "SELECT 1 FROM runtime_schedules s LEFT JOIN runtime_queue q ON q.queue_id=s.last_queue_id "
                    "WHERE s.dedupe_key=? AND (s.state='CANCELLED' OR q.state IN ('DONE','IGNORED','EXPIRED')) "
                    "UNION ALL SELECT 1 FROM subject_reflections WHERE experience_id=? LIMIT 1",
                    ('reflection-' + experience['experience_id'], experience['experience_id']),
                ).fetchone()
                if not settled:
                    return True
                break
        return False

    def opportunity(self):
        r=self.runtime;now=r.clock.utc_now_us()
        if now<self.next_at:return None
        self.next_at=now+self.interval
        checked=self.assess_later_use()
        if checked:return checked
        if self.skills:
            offered=self.skills.opportunity()
            if offered:return offered
        if r.store.db.execute("SELECT 1 FROM goals WHERE state IN ('ACTIVE','BLOCKED') LIMIT 1").fetchone():return None
        failed_courses = {'learn.' + goal['template'] for goal in r.store.db.execute(
            "SELECT DISTINCT template FROM goals WHERE state='FAILED'"
        )}
        if failed_courses:
            options = r.work.open_learning.program_options(scope='project-work', privacy_classes=('PROJECT',))
            for course in options:
                if course.learning_key in failed_courses and not r.store.db.execute(
                    "SELECT 1 FROM jobs j JOIN continuity_records c ON c.record_id=j.record_id "
                    "WHERE j.work_kind='LEARNING' AND c.target_id=? LIMIT 1", (course.learning_key,)
                ).fetchone() and self._failure_review_pending(course.domain):
                    return None
        if r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind IN ('LEARNING','CODE_DEVELOPMENT') AND state IN ('WAITING','RUNNING') LIMIT 1").fetchone():return None
        for t in self.port.tasks.values():
            if t.task_id in getattr(self,'reserved_task_ids',()):continue
            obj=self.objects[t.task_id]
            if self.goal_for(t.task_id):continue
            # Offered/adopted task identity survives erasure and a retired skill.
            # Never reinterpret an already completed skill-only task as a fresh
            # unskilled base task. Tombstones, not cached views, close this path.
            if r.store.db.execute("SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.project.material' AND source_reference IN (?,?) LIMIT 1",('owned-source:'+obj.objective_id,'owned-source:'+obj.objective_id+'-batch')).fetchone():continue
            if t.kind=='FORM' and len(t.wanted)>1 and self.skills:
                active=self.skills.active_skill()
                if active:
                    skill_obj=self.objective(t,active);self.policy.offer(skill_obj)
                    if not self.goal_for_object(skill_obj):return self.offer(skill_obj,parents=RecordService(r.store).support(active))
                    continue
            return self.offer(obj)
        return None
