"""Persistent multi-goal transitions; all intentions still committed by C.

This component adopts eligible proposals under a finite application policy and
executes ONE C-approved step via the existing governed Kernel. It is not a loop.
"""
import json
from ...contracts import CoreError
from ...storage import canonical,digest,uid
from ..records import RecordService
from ..memory import MemoryService, PRIVATE_PROJECT_ACTION, PRIVACY_RANK
from ..agency import AgencyService
from ..agency_contracts import GoalStepRef,PlanStepView
from ..autonomy.realization import GovernedRealization
from ..contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
from ..learning import ExperienceService,ExperienceInput
from .contracts import Objective,PlannerInput
from .planning import BoundedPlanner,validate_plan
from .world import LocalWorldRegistry

class OpenGoalPolicy:
    def __init__(self,objectives,*,max_active=8,planner=None,dynamic_resources=()):
        if not (1<=len(objectives)<=64 or (not objectives and dynamic_resources)) or len({o.objective_id for o in objectives})!=len(objectives) or not 1<=max_active<=16:raise CoreError('OPEN_GOAL_POLICY_INVALID')
        self.objectives={o.objective_id:Objective.model_validate_json(o.model_dump_json()) for o in objectives}
        self.max_active=max_active;self.planner=planner or BoundedPlanner();self.dynamic_resources=frozenset(dynamic_resources)
    def offer(self,objective):
        if not self.dynamic_resources:raise CoreError('DYNAMIC_GOALS_NOT_CONFIGURED')
        obj=Objective.model_validate_json(objective.model_dump_json())
        if any(op.resource not in self.dynamic_resources for op in obj.operators):raise CoreError('GOAL_RESOURCE_NOT_DESCRIBED')
        for op in obj.operators:LocalWorldRegistry().validate(op.capability,op.resource,op.args)
        prior=self.objectives.get(obj.objective_id)
        if prior and prior!=obj:raise CoreError('GOAL_DESCRIPTION_CONFLICT')
        if not prior and len(self.objectives)>=64:raise CoreError('DYNAMIC_GOAL_BOUND')
        self.objectives[obj.objective_id]=obj

    def get(self,key):
        if key not in self.objectives:raise CoreError('OFFLINE_PROGRAM_NOT_REVIEWED')
        return self.objectives[key]

    def matches_plan(self, plan):
        objective = self.objectives.get(plan['program']['program_id'])
        return objective is not None and digest(objective.model_dump(mode='json')) == plan['policy_digest']


def open_step_view(store,reference,*,scope,privacy_classes):
    records=RecordService(store);work=store.one('jobs',reference.work_id)
    if not work or work['work_kind']!='GOAL' or work['revision']!=reference.revision or work['cursor']!=reference.cursor or work['state'] not in {'WAITING','RUNNING','UNKNOWN'}:raise CoreError('STALE_GOAL_STEP')
    head=store.one('continuity_records',work['record_id'])
    if not head or head['scope']!=scope or head['privacy_class'] not in privacy_classes or not records.current_support(head['record_id']):raise CoreError('GOAL_SOURCE_UNAVAILABLE')
    plan=records.read(head['record_id'])['payload'];goal=store.one('goals',plan['goal_id'])
    if not goal or goal['state'] not in {'ACTIVE','BLOCKED'} or reference.cursor>=len(plan['steps']):raise CoreError('GOAL_NOT_ACTIVE')
    from .contracts import Operator
    op=Operator.model_validate_json(canonical(plan['steps'][reference.cursor]))
    compute_method=op.args.get('method') if op.capability=='world.compute' else None
    return PlanStepView(reference=reference,goal_id=goal['goal_id'],plan_id=plan['plan_id'],target=op.target(),record_id=head['record_id'],source_memory_ids=records.support(head['record_id']),task_class=plan['task_class'],compute_method=compute_method)


def _learning_review_step(goal, plan, work):
    if goal['state'] not in {'FAILED', 'BLOCKED'} or plan.get('format') != 'OPEN_PLAN_V1':
        return None
    # Failed quality is recorded after cursor advancement. A failed publish
    # can recover from the declared step that prepared its input.
    cursor = max(0, work['cursor'] - 1) if goal['state'] == 'FAILED' else work['cursor']
    step = plan['steps'][min(cursor, len(plan['steps']) - 1)]
    if goal['state'] == 'FAILED' and step['capability'] == 'world.publish' and step['args'].get('input_from'):
        producer = step['args']['input_from']
        step = next((op for op in plan['steps'][:cursor] if op['operator_id'] == producer), step)
    if step.get('strategy_selectable') and step['capability'] in {'world.compute', 'world.skill'}:
        return step
    return None


class OpenAgencyService(AgencyService):
    def __init__(self,store,subject,authority,policy,port,*,step_interval_us=1000000):
        if store.schema_target<12 or type(policy) is not OpenGoalPolicy or subject.store is not store:raise CoreError('OPEN_AGENCY_SCHEMA_REQUIRED')
        self.store,self.subject,self._authority,self.policy=store,subject,authority,policy
        self.records=RecordService(store);self.registry=LocalWorldRegistry()
        self.realization=GovernedRealization(store,port,authority,registry=self.registry);self.interval=step_interval_us
        self.learning=None;self.delivery=None

    def _plan(self,obj,rid,*,completed=(),checkpoint_facts=(),reviewed_learning=None):
        # A reviewed learned strategy changes method choice, not capabilities/Grant.
        learned_by_operator = {}
        if self.learning and any(op.strategy_selectable and op.capability=='world.compute' for op in obj.operators):
            privacy = self.store.one('continuity_records', rid)['privacy_class']
            operators=[]
            kernel = self.realization.kernel
            preferred_methods = getattr(kernel.capability, 'preferred_methods_for', None)
            for op in obj.operators:
                if not op.strategy_selectable or op.capability != 'world.compute':
                    operators.append(op);continue
                allowed = preferred_methods(op.resource) if preferred_methods else ()
                domain = op.task_domain or obj.task_domain
                lesson_record_id = reviewed_learning[1] if reviewed_learning and reviewed_learning[0] == op.operator_id else None
                strategy = self.learning.strategy(domain, obj.scope, max_privacy_class=privacy,
                                                  allowed_methods=allowed, lesson_record_id=lesson_record_id)
                if strategy is None:
                    if lesson_record_id is not None:
                        raise CoreError('CHECKPOINT_LEARNING_REVIEW_REQUIRED')
                    if (allowed and op.args.get('method') not in allowed
                            and self.learning.strategy(domain, obj.scope, max_privacy_class=privacy)):
                        # Known source requirements rule out the learned method.
                        # Use a fitting built-in without attaching lesson credit.
                        op = op.model_copy(update={'args': {**op.args, 'method': allowed[0]}})
                    operators.append(op);continue
                op=op.model_copy(update={'args':{**op.args,'method':strategy[1]}})
                learned_by_operator[op.operator_id] = strategy[0]
                lookup=getattr(kernel.capability,'skill_for',None)
                skill=lookup(strategy[1]) if lookup and not op.resource.endswith('/private-inventory') else None
                if skill:
                    # Compiling the method is optional. Check the exact task
                    # resource before choosing the tool; Kernel still gates execution.
                    try:
                        kernel._grant_for('world.skill', op.resource)
                    except CoreError as exc:
                        if exc.code not in {'AUTH_REQUIRED', 'AUTH_REVOKED', 'AUTH_EXPIRED', 'CLOCK_ROLLBACK'}:
                            raise
                        skill = None
                if skill:
                    op=op.model_copy(update={'capability':'world.skill','args':{k:v for k,v in {**op.args,'skill_record_id':skill}.items() if k!='method'}})
                operators.append(op)
            obj=obj.model_copy(update={'operators':tuple(operators)})
        world_revision=digest(obj.model_dump(mode='json'))
        if completed:world_revision=digest([world_revision,completed,checkpoint_facts])
        request=PlannerInput(objective=obj,source_record_id=rid,world_revision=world_revision,completed_operator_ids=completed,checkpoint_facts=checkpoint_facts)
        proposal=self.policy.planner.plan(request)
        steps=validate_plan(request,proposal,self.registry)
        if reviewed_learning and not any(
                (step.operator_id, learned_by_operator.get(step.operator_id)) == reviewed_learning for step in steps):
            raise CoreError('CHECKPOINT_LEARNING_REVIEW_REQUIRED')
        # Only the validated steps can make the plan depend on learned methods.
        strategy_ids = [learned_by_operator[step.operator_id] for step in steps
                        if step.operator_id in learned_by_operator]
        for rid in proposal.source_record_ids:
            head=self.records.read(rid)
            if head['record_kind']!='COGNITION_PROPOSAL' or head['scope']!=obj.scope or head['privacy_class'] not in self.subject.privacy_classes or not self.records.current_support(rid) or tuple(head['payload']['reply']['proposal']['plan_operator_ids'])!=proposal.operator_ids:raise CoreError('PLAN_COGNITION_SOURCE_MISMATCH')
            strategy_ids.append(rid)
        if not steps:raise CoreError('GOAL_ALREADY_SATISFIED')
        for step in steps:
            if step.capability=='world.skill':
                rid=step.args['skill_record_id'];head=self.records.read(rid)
                if head['record_kind']!='CODE_SKILL' or head['scope']!=obj.scope or head['privacy_class'] not in self.subject.privacy_classes or head['payload']['state']!='ACTIVE' or not self.records.current_support(rid):raise CoreError('SKILL_SOURCE_RETIRED')
                strategy_ids.append(rid)
        return obj,steps,list(dict.fromkeys(strategy_ids))

    def adopt(self,cycle):
        if not cycle.goal_candidate_id or not cycle.proposed_program_id or not cycle.evaluation or cycle.evaluation.normative!='ENDORSED':return None
        old=self.store.db.execute('SELECT goal_id FROM goals WHERE goal_key=?',(cycle.goal_candidate_id,)).fetchone()
        if old:return old[0]
        candidate=self.store.one('subject_goal_candidates',cycle.goal_candidate_id)
        if self.store.schema_target>=13 and candidate and candidate['state']=='ADOPTED':
            represented=self.store.db.execute("SELECT g.goal_id FROM goals g JOIN continuity_records r ON r.record_id=json_extract(g.body_json,'$.record_id') JOIN artifacts a ON a.artifact_id=r.payload_artifact_id WHERE r.record_kind='ADOPTED_GOAL' AND r.lifecycle='ACTIVE' AND json_extract(CAST(a.payload AS TEXT),'$.candidate_id')=? LIMIT 1",(cycle.goal_candidate_id,)).fetchone()
            if represented:return represented[0]
        obj=self.policy.get(cycle.proposed_program_id);source=self.store.one('subject_events',cycle.event_id)
        if not candidate or candidate['state']!='PROPOSED' or source['scope']!=obj.scope or obj.motivation_source not in {m.source for m in cycle.motivations}:raise CoreError('GOAL_ADOPTION_SOURCE_MISMATCH')
        if not self.subject.visible(candidate['record_id'],obj.scope):raise CoreError('GOAL_SOURCE_UNAVAILABLE')
        from ..subject.opportunities import cues_from
        cues=cues_from(self.store,self.records.support(candidate['record_id']),scope=obj.scope,privacy_classes=self.subject.privacy_classes)
        cause_ids=tuple(sorted(mid for mid,c in cues if c.program_id==obj.objective_id))
        if not cause_ids and cycle.problem_frame and cycle.problem_frame.state=='REFRAME' and cycle.problem_frame.program_id==obj.objective_id:
            recorded=self.subject.result(self.store.one('subject_cycles',cycle.cycle_id))
            if recorded.problem_frame!=cycle.problem_frame or recorded.proposed_program_id!=obj.objective_id:raise CoreError('FRAMING_CYCLE_MISMATCH')
            cause_ids=tuple(sorted(cycle.problem_frame.source_memory_ids))
        if not cause_ids:raise CoreError('GOAL_PROGRAM_SOURCE_REQUIRED')
        goal_key='open:'+digest([obj.objective_id,cause_ids])
        represented=self.store.db.execute('SELECT goal_id FROM goals WHERE goal_key=?',(goal_key,)).fetchone()
        if represented:
            with self.store.transaction('open.concern_already_represented',{'goal_id':represented[0],'candidate_id':cycle.goal_candidate_id}) as tx:
                tx.update('subject_goal_candidates',cycle.goal_candidate_id,state='WITHDRAWN');self._complete(tx,cycle.intention_id)
            return represented[0]
        if self.store.db.execute("SELECT count(*) FROM goals WHERE state IN ('ACTIVE','BLOCKED','SUSPENDED')").fetchone()[0]>=self.policy.max_active:return None
        dependency_records=[]
        for dep in (*obj.depends_on,*((obj.parent_id,) if obj.parent_id else ())):
            g=self.store.one('goals',dep)
            if not g:raise CoreError('GOAL_DEPENDENCY_UNKNOWN')
            parent=self.store.one('continuity_records',json.loads(g['body_json'])['record_id'])
            if parent['scope']!=obj.scope:raise CoreError('CROSS_SCOPE_GOAL_DEPENDENCY')
            if not self.subject.visible(parent['record_id'],obj.scope):raise CoreError('GOAL_DEPENDENCY_UNAVAILABLE')
            dependency_records.append(parent['record_id'])
        obj,steps,strategies=self._plan(obj,candidate['record_id'])
        gid,pid,wid=uid(),uid(),uid();now=self.store.clock.utc_now_us()
        with self.store.transaction('open.goal_adopted',{'goal_id':gid,'candidate_id':cycle.goal_candidate_id}) as tx:
            rid=self.records.create(tx,kind='ADOPTED_GOAL',scope=obj.scope,payload={'purpose':cycle.intention.purpose,'objective':obj.model_dump(mode='json'),'candidate_id':cycle.goal_candidate_id},records=(candidate['record_id'],*dependency_records))
            plan=self._plan_record(tx,gid,pid,obj,steps,rid,strategies)
            tx.put('goals',{'goal_id':gid,'goal_key':goal_key,'event_id':self.store.one('continuity_records',cycle.record_id)['event_id'],'template':obj.task_domain,'state':'ACTIVE','version':1,
                'body_json':canonical({'record_id':rid,'plan_record_id':plan,'work_id':wid}),'priority':obj.priority,'deadline_us':obj.deadline_us,'parent_id':obj.parent_id,'depends_json':canonical(obj.depends_on),'last_served_us':0})
            tx.put('plans',{'plan_id':pid,'goal_id':gid,'body_json':canonical({'record_id':plan})})
            tx.put('jobs',{'job_id':wid,'occurrence_key':'goal:'+gid,'due_at_us':now,'state':'WAITING','body_json':canonical({'goal_id':gid,'plan_id':pid}),'work_kind':'GOAL','record_id':plan,'revision':1,'cursor':0,'owner_epoch':None,'updated_at_us':now})
            tx.update('subject_goal_candidates',cycle.goal_candidate_id,state='ADOPTED');self._complete(tx,cycle.intention_id)
        return gid

    def _plan_record(self,tx,gid,pid,obj,steps,parent,strategies=(),supersedes=None,checkpoint=None):
        if checkpoint:
            from .contracts import TaskCheckpoint
            checkpoint=TaskCheckpoint.model_validate_json(canonical(checkpoint)).model_dump(mode='json')
        parents=(parent,*strategies,*tuple(check['record_id'] for check in checkpoint['checks'])) if checkpoint else (parent,*strategies)
        return self.records.create(tx,kind='AUTONOMOUS_PLAN',scope=obj.scope,payload={'format':'OPEN_PLAN_V1','goal_id':gid,'plan_id':pid,'program':{'program_id':obj.objective_id},'objective':obj.model_dump(mode='json'),
            'steps':[s.model_dump(mode='json') for s in steps],'task_class':obj.task_domain,'strategy_ids':strategies,'policy_digest':digest(self.policy.get(obj.objective_id).model_dump(mode='json')),**({'checkpoint':checkpoint} if checkpoint else {})},records=parents,supersedes=supersedes)
    def _complete(self,tx,iid):
        i=self.store.one('subject_intentions',iid) if iid else None
        if i and i['state']=='PENDING':tx.update('subject_intentions',iid,state='COMPLETED',revision=i['revision']+1)

    def next_reference(self):
        now=self.store.clock.utc_now_us()
        scopes=','.join('?' for _ in self.subject.scopes);privacy=','.join('?' for _ in self.subject.privacy_classes)
        rows=self.store.db.execute(f"SELECT j.*,g.depends_json,g.deadline_us,g.priority,g.last_served_us FROM jobs j JOIN goals g ON json_extract(j.body_json,'$.goal_id')=g.goal_id JOIN continuity_records cr ON cr.record_id=j.record_id WHERE cr.scope IN ({scopes}) AND cr.privacy_class IN ({privacy}) AND j.work_kind='GOAL' AND j.state IN ('WAITING','RUNNING','UNKNOWN') AND g.state IN ('ACTIVE','BLOCKED') AND j.due_at_us<=? ORDER BY CASE WHEN g.deadline_us<=? THEN 0 ELSE 1 END,min(3,g.priority+cast((?-j.due_at_us)/60000000 AS INTEGER)) DESC,g.last_served_us,j.due_at_us LIMIT 32",(*self.subject.scopes,*self.subject.privacy_classes,now,now,now)).fetchall()
        # At most one committed step at a time; round-robin within priority and
        # bounded aging means low-priority goals are not silently lost.
        for row in rows:
            deps=[self.store.one('goals',x) for x in json.loads(row['depends_json'])]
            if any(d is None or d['state']!='COMPLETED' for d in deps):continue
            return GoalStepRef(work_id=row['job_id'],revision=row['revision'],cursor=row['cursor'])
        return None

    def learning_review_current(self, review, scope):
        """A queued review can outlive the host's approved project manifest."""
        goal = self.store.one('goals', review.goal_id)
        if not goal or goal['version'] != review.version or goal['state'] not in {'FAILED', 'BLOCKED'}:
            return False
        plan_id = json.loads(goal['body_json'])['plan_record_id']
        if not self.subject.visible(plan_id, scope):
            return False
        return self.policy.matches_plan(self.records.read(plan_id)['payload'])

    def learning_opportunity(self,entity_id):
        if not self.learning:return None
        from ...presence.contracts import RuntimeEvent,Cause
        from ..subject.contracts import SubjectInput
        from ..agency_contracts import GoalReviewRef
        from .learning import LEARNING_REVIEW_PREFIXES
        preferred_methods = getattr(self.realization.kernel.capability, 'preferred_methods_for', None)
        # Spend the existing review window on goals with potentially usable new
        # evidence. The per-step resource fit and live support checks still follow.
        candidates = self.store.db.execute("""
            WITH method_results AS (
                SELECT r.scope, r.privacy_class, l.task_class, max(m.observed_time_us) AS latest_result_us
                FROM lessons l
                JOIN continuity_records r ON r.record_id=l.record_id
                JOIN artifacts a ON a.artifact_id=r.payload_artifact_id
                JOIN experiences e ON e.experience_id=l.experience_id
                JOIN memories m ON m.memory_id=e.result_memory_id
                WHERE l.state='ACTIVE' AND r.lifecycle='ACTIVE' AND m.lifecycle='ACTIVE'
                  AND r.scope IN (SELECT value FROM json_each(:scopes))
                  AND r.privacy_class IN (SELECT value FROM json_each(:privacy))
                  AND CASE WHEN json_valid(CAST(a.payload AS TEXT))
                    THEN json_extract(CAST(a.payload AS TEXT),'$.rule.kind') END='METHOD_SELECTION'
                GROUP BY r.scope, r.privacy_class, l.task_class
            ), failed_plans AS (
                SELECT g.goal_id, p.scope, p.privacy_class, w.updated_at_us,
                       max(0, w.cursor - CASE WHEN g.state='FAILED' THEN 1 ELSE 0 END) AS failed_cursor,
                       CASE WHEN json_valid(CAST(a.payload AS TEXT))
                         THEN json_extract(CAST(a.payload AS TEXT),'$.steps') END AS steps
                FROM goals g
                JOIN jobs w ON w.job_id=json_extract(g.body_json,'$.work_id')
                JOIN continuity_records p ON p.record_id=json_extract(g.body_json,'$.plan_record_id')
                JOIN artifacts a ON a.artifact_id=p.payload_artifact_id
                WHERE g.state IN ('FAILED','BLOCKED') AND p.lifecycle='ACTIVE'
                  AND p.privacy_class IN (SELECT value FROM json_each(:privacy))
                  AND CASE WHEN json_valid(CAST(a.payload AS TEXT))
                    THEN json_extract(CAST(a.payload AS TEXT),'$.program.program_id') END
                    IN (SELECT value FROM json_each(:programs))
            )
            SELECT g.* FROM goals g JOIN failed_plans p ON p.goal_id=g.goal_id
            WHERE EXISTS (
                SELECT 1 FROM method_results m
                JOIN json_each(p.steps) failed ON failed.key=min(p.failed_cursor,json_array_length(p.steps)-1)
                JOIN json_each(p.steps) step ON step.key=failed.key OR (
                    g.state='FAILED' AND json_extract(failed.value,'$.capability')='world.publish'
                    AND step.key<p.failed_cursor
                    AND json_extract(step.value,'$.operator_id')=json_extract(failed.value,'$.args.input_from')
                )
                WHERE m.scope=p.scope AND m.latest_result_us>=p.updated_at_us
                  AND json_extract(:rank,'$.'||m.privacy_class)<=json_extract(:rank,'$.'||p.privacy_class)
                  AND json_extract(step.value,'$.strategy_selectable')=1
                  AND json_extract(step.value,'$.capability') IN ('world.compute','world.skill')
                  AND coalesce(json_extract(step.value,'$.task_domain'),g.template)=m.task_class
              )
            ORDER BY g.priority DESC,g.last_served_us,g.goal_id LIMIT 16
        """, {'scopes':canonical(self.subject.scopes),'privacy':canonical(self.subject.privacy_classes),
              'rank':canonical(PRIVACY_RANK), 'programs':canonical(tuple(self.policy.objectives))})
        for goal in candidates:
            meta=json.loads(goal['body_json']);head=self.store.one('continuity_records',meta.get('plan_record_id'))
            if not head or head['scope'] not in self.subject.scopes or not self.subject.visible(head['record_id'],head['scope']):continue
            plan=self.records.read(head['record_id'])['payload']
            if not self.policy.matches_plan(plan):
                continue
            work=self.store.one('jobs',meta['work_id'])
            method_step = _learning_review_step(goal, plan, work)
            if method_step is None:
                continue
            task_domain=method_step.get('task_domain') or goal['template']
            # The result becomes a source of the revised plan. Use the same
            # resource fit as Planner before offering it as a reason to review.
            allowed = preferred_methods(method_step['resource']) if preferred_methods else ()
            strategy = self.learning.strategy(task_domain, head['scope'], max_privacy_class=head['privacy_class'],
                                              allowed_methods=allowed)
            if not strategy or strategy[0] in plan['strategy_ids']:continue
            lesson=self.store.db.execute('SELECT * FROM lessons WHERE record_id=?',(strategy[0],)).fetchone()
            exp=self.store.one('experiences',lesson['experience_id']);mid=exp['result_memory_id']
            m=self.records.memory.read(mid);work=self.store.one('jobs',meta['work_id'])
            if m['observed_time_us']<work['updated_at_us']:continue
            if self.store.db.execute("SELECT 1 FROM actions WHERE goal_id=? AND state IN ('READY','DISPATCHING','UNKNOWN','PENDING_VERIFY')",(goal['goal_id'],)).fetchone():continue
            project=any(op['resource'].startswith(('project://','hands://')) for op in plan['steps'])
            if project and head['privacy_class'] not in {'PUBLIC','PROJECT'}:
                # As with private plan steps, review the retained source in
                # the subject's own wake path without downgrading its scope.
                domain = 'SOURCED_LIFE'
            elif project:
                domain = 'DEVELOPMENT_MATERIAL'
            else:
                domain = 'SYNTHETIC_ONLY'
            key=LEARNING_REVIEW_PREFIXES[domain]+digest([goal['goal_id'],goal['version'],strategy[0]])
            if self.store.db.execute('SELECT 1 FROM subject_events WHERE source_key=?',(key,)).fetchone():continue
            ref=GoalReviewRef(goal_id=goal['goal_id'],version=goal['version'],cause_memory_id=mid)
            inp=SubjectInput(domain=domain,source_key=key,kind='WAKE',origin='SELF_WAKE',entity_id=entity_id,scope=head['scope'],observed_at_us=self.store.clock.utc_now_us(),source_memory_ids=(mid,),task_class=task_domain,privacy_class=head['privacy_class'],goal_review=ref)
            return RuntimeEvent(event_type='GOAL_EVENT',trigger='GOAL_TRIGGER',input=inp,causes=(Cause(kind='EXPERIENCE',reference_id=exp['experience_id']),),due_at_us=self.store.clock.utc_now_us(),priority=2)
        return None

    def advance(self,reference,cycle):
        work=self.store.one('jobs',reference.work_id)
        if not work or work['revision']!=reference.revision:
            old=self.store.db.execute("SELECT data_json FROM events WHERE source_namespace='living.goal-step' AND source_key=?",(reference.work_id+':'+str(reference.revision)+':'+str(reference.cursor),)).fetchone()
            return json.loads(old[0])['data'] if old else None
        head=self.store.one('continuity_records',work['record_id'])
        view=open_step_view(self.store,reference,scope=head['scope'],privacy_classes=self.subject.privacy_classes)
        plan=self.records.read(work['record_id'])['payload']
        if not self.policy.matches_plan(plan):return self._park(work,view,'POLICY_CHANGED')
        source=self.store.one('subject_events',cycle.event_id)
        if self.records.read(source['record_id'])['payload']['input'].get('goal_step')!=reference.model_dump(mode='json'):raise CoreError('GOAL_STEP_CYCLE_MISMATCH')
        if not cycle.intention_id or not cycle.evaluation or cycle.evaluation.normative!='ENDORSED' or cycle.realization_target!=view.target:return self._park(work,view,'SUBJECT_DEFERRED')
        action=self.store.db.execute('SELECT action_id,state FROM actions WHERE effect_slot=?',('subject:'+cycle.intention_id,)).fetchone()
        # Lesson suspension blocks new work. Resolve an already attempted effect
        # by its original action and receipt before considering another step.
        settling=action and action['state'] in {'DISPATCHING','UNKNOWN','PENDING_VERIFY','SUCCEEDED','NOT_APPLIED','FAILED_EFFECT'}
        if not settling:
            for rid in plan['strategy_ids']:
                strategy=self.store.one('continuity_records',rid)
                if not strategy or strategy['lifecycle']!='ACTIVE' or not self.records.current_support(rid):return self._park(work,view,'STRATEGY_SUPPORT_RETIRED')
                if strategy['record_kind']=='LESSON':
                    lesson=self.store.db.execute('SELECT state FROM lessons WHERE record_id=?',(rid,)).fetchone()
                    if not lesson or lesson[0]!='ACTIVE':return self._park(work,view,'STRATEGY_SUSPENDED')
                if strategy['record_kind']=='CODE_SKILL':
                    controller=getattr(self.realization.kernel.capability,'code_skills',None)
                    try:
                        if not controller:raise CoreError('CURRENT_REALM_REVIEW_REQUIRED')
                        controller.require_current(rid)
                    except CoreError:return self._park(work,view,'CODE_REALM_REVIEW_REQUIRED')
        op=plan['steps'][reference.cursor];args=dict(op['args']);input_mids=()
        current_outputs=self._current_outputs(work)
        # Check only a new dispatch. An existing ambiguous effect must still go
        # through original independent Verify, even when its old state is stale.
        if op.get('input_guard') and not action:
            from .contracts import InputStateGuard
            from .state import observation_state
            guard=InputStateGuard.model_validate_json(canonical(op['input_guard']))
            match=next((o for o in reversed(current_outputs) if o.get('operator_id')==guard.observation_operator_id),None)
            if not match:return self._park(work,view,'STATE_DEPENDENCY_MISSING')
            state=observation_state(self,match,guard)
            if state.freshness!='CURRENT':return self._park(work,view,'STATE_DEPENDENCY_'+state.freshness)
        if args.get('input_from'):
            prior=current_outputs
            match=next((o for o in reversed(prior) if o.get('operator_id')==args['input_from']),None)
            if not match:return self._park(work,view,'VERIFIED_INPUT_REQUIRED')
            observed=self.records.memory.read(match['memory_id'])
            args['data']=json.loads(observed['text'])['data'];args['data_privacy']=observed['privacy_class'];input_mids=(match['memory_id'],)
        if op['capability']=='world.contact':
            if not self.delivery:return self._park(work,view,'DELIVERY_ADMISSION_REQUIRED')
            admission=self.delivery.assess(cycle,view.target.resource,payload=args.get('data'),source_memory_ids=input_mids)
            if admission['result']!='ELIGIBLE':
                # Preserve original social desire/intention and defer this step;
                # a new observed availability/window is needed before retry.
                return self._park(work,view,'DELIVERY_'+admission['result'])
            args['admission_id']=admission['record_id']
        try:
            if action:aid=action['action_id']
            else:
                outcome,aid=self.realization.propose(cycle.intention_id,expected_revision=1,args=args,input_memory_ids=input_mids)
                if not aid:return self._park(work,view,'MANAGER_'+outcome.result)
                with self.store.transaction('open.action_bound',{'goal_id':view.goal_id,'work_id':work['job_id']}) as tx:tx.update('actions',aid,goal_id=view.goal_id,plan_id=view.plan_id)
            state=self.realization.dispatch(cycle.intention_id,aid,expected_revision=1)
        except CoreError as exc:return self._park(work,view,'REALIZATION_'+exc.code)
        if state!='SUCCEEDED':return self._park(work,view,'EFFECT_'+state,unknown=state=='UNKNOWN')
        action=self.store.one('actions',aid);memory=self.records.memory
        # Evidence capture is idempotent on action; no external effect is retried
        # if a crash happens between this observation and progress commit.
        result=self.realization.kernel.payload(action,'result_json');now=self.store.clock.utc_now_us()
        verified_at=self.store.event(json.loads(action['body_json'])['verification_event_id'])['recorded_at_us']
        namespace=getattr(self.realization.kernel.capability,'evidence_namespace','synthetic.open-action')
        if namespace=='recorded.project.local-action' and action['resource'].endswith(('/private-source','/private-inventory')):
            namespace=PRIVATE_PROJECT_ACTION
            memory=MemoryService(self.store,self._authority)
        existing=self.store.db.execute("SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON m.source_evidence_id=e.evidence_id WHERE e.source_namespace=? AND e.source_reference=? AND m.lifecycle='ACTIVE' LIMIT 1",(namespace,aid)).fetchone()
        if existing:mid=existing[0]
        else:
            payload_privacy=self.registry.payload_privacy(json.loads(result))
            # The approved-file port verifies exact source/data/output. Its
            # PROJECT observation does not disclose the private reason or
            # method provenance, which remain in the sealed plan/action records.
            evidence_privacy=(payload_privacy if namespace=='recorded.project.local-action' and payload_privacy=='PROJECT'
                else max((head['privacy_class'],payload_privacy),key=PRIVACY_RANK.get))
            eid=memory.capture(EvidenceInput(provenance=Provenance(domain='DEVELOPMENT_PROJECT' if namespace.startswith('recorded.project.') else 'SYNTHETIC_ONLY',source_namespace=namespace,source_reference=aid,source_kind='SYSTEM_VERIFICATION'),text=result,privacy_class=evidence_privacy,observed_time_us=verified_at))
            mid=memory.add(MemoryCandidate(entity_id=source['entity_id'],scope=head['scope'],memory_type=MemoryType.EPISODIC,epistemic_kind='OBSERVATION',source_evidence_id=eid,text=result,derived_from=tuple(dict.fromkeys((*view.source_memory_ids,*input_mids))),confidence=1.))
        quality=True;exp=None
        if op.get('expected_digest'):
            quality=digest(json.loads(result).get('data'))==op['expected_digest']
            service=ExperienceService(self.store,self._authority)
            prior=self.store.db.execute('SELECT experience_id FROM experiences WHERE result_memory_id=?',(mid,)).fetchone()
            if prior:exp=prior[0]
            else:
                checked=service.verify_structured_result(mid,op['expected_digest'],self._authority)
                exp=service.record(ExperienceInput(context_memory_ids=view.source_memory_ids[:32],scope=head['scope'],task_class=op.get('task_domain') or plan['task_class'],decision=cycle.judgment.reason,result_memory_id=mid,verification_memory_id=checked))
        final=reference.cursor+1==len(plan['steps']);data={'goal_id':view.goal_id,'work_id':work['job_id'],'plan_record_id':work['record_id'],'operator_id':op['operator_id'],'cursor':reference.cursor,'action_id':aid,'memory_id':mid,'experience_id':exp,'quality':quality}
        with self.store.transaction('living.goal_step_completed',data,source_namespace='living.goal-step',source_key=work['job_id']+':'+str(reference.revision)+':'+str(reference.cursor)) as tx:
            fresh=self.store.one('jobs',work['job_id'])
            if fresh['revision']!=reference.revision:raise CoreError('STALE_GOAL_STEP')
            tx.update('jobs',work['job_id'],cursor=reference.cursor+1,revision=reference.revision+1,state='DONE' if final and quality else 'BLOCKED' if not quality else 'WAITING',due_at_us=now+self.interval,owner_epoch=None,updated_at_us=now)
            goal=self.store.one('goals',view.goal_id)
            tx.update('goals',view.goal_id,state='FAILED' if not quality else 'COMPLETED' if final else 'ACTIVE',version=goal['version']+1,last_served_us=now)
            self._complete(tx,cycle.intention_id)
        return data

    def recover_report_results(self, skill_id, resource, reports, *, max_bytes=8192):
        """Resume a public report read without dispatch or saved in-memory IDs."""
        parts = self._public_report_parts(skill_id, reports, max_bytes)
        ids = self._report_actions(resource, parts)
        return self._checked_report_parts(skill_id, resource, parts, ids)

    def missing_report_batches(self, skill_id, resource, reports, *, max_bytes=8192):
        """Plan only missing public inputs. No dispatch, grants or partial answers.

        Recheck completed actions even if their projection was empty. A live or
        uncertain action must be reconciled separately, never retried here.
        """
        parts = self._public_report_parts(skill_id, reports, max_bytes)
        ids = self._report_actions(resource, parts, planning=True)
        present = [(part, aid) for part, aid in zip(parts, ids) if aid is not None]
        if present:
            self._checked_report_parts(skill_id, resource, *zip(*present))
        return tuple(part for part, aid in zip(parts, ids) if aid is None)

    def review_report_series(self, skill_id, resource, snapshots, *, max_bytes=8192):
        """Check separately admitted public inputs together, without redispatch.

        Retain the input boundaries even when a filter produced no rows.
        Return only indexed work still needed until every snapshot is checked.
        """
        from .world import bounded_data

        if type(snapshots) not in (list, tuple) or not 1 <= len(snapshots) <= 256:
            raise CoreError('REPORT_RECEIPT_COVERAGE')
        parts, ends = [], []
        for reports in snapshots:
            parts.extend(self._public_report_parts(skill_id, reports, max_bytes))
            if len(parts) > 256:
                raise CoreError('REPORT_RECEIPT_COVERAGE')
            ends.append(len(parts))

        # One check for ambiguous, unfinished or missing actions across the
        # entire request. A repeated batch cannot prove two observations.
        ids = self._report_actions(resource, parts, planning=True)
        missing, results = [], []
        start = 0
        for index, end in enumerate(ends):
            present = []
            for part, aid in zip(parts[start:end], ids[start:end], strict=True):
                if aid is None:
                    missing.append((index, part))
                else:
                    present.append((part, aid))
            if present:
                results.append(self._checked_report_parts(skill_id, resource, *zip(*present)))
            start = end
        if missing:
            return {'pending': tuple(missing), 'results': None}
        return {'pending': (), 'results': bounded_data(results)}

    def _report_actions(self, resource, parts, *, planning=False):
        # Older direct invocations omitted one or both default arguments.
        # Hashes locate candidates only. The ordinary receipt reader still
        # verifies exact validated arguments, plan, experience and evidence.
        slots = {}
        for i, part in enumerate(parts):
            for omitted in (set(), {'input_from'}, {'data_privacy'}, {'input_from', 'data_privacy'}):
                key = digest(part.model_dump(exclude=omitted))
                if slots.setdefault(key, i) != i:
                    raise CoreError('REPORT_RECEIPT_COVERAGE')
        rows = self.store.db.execute("""
            SELECT a.args_hash, a.action_id, a.state, g.state FROM actions a
            JOIN goals g ON g.goal_id=a.goal_id
            JOIN continuity_records h ON h.record_id=json_extract(g.body_json,'$.plan_record_id')
            WHERE a.capability='world.skill' AND a.resource=?
              AND ((a.state='SUCCEEDED' AND g.state='COMPLETED')
                   OR (? AND a.state NOT IN ('CANCELLED','NOT_APPLIED')))
              AND a.args_hash IN (SELECT value FROM json_each(?))
              AND h.privacy_class='PUBLIC' AND h.lifecycle='ACTIVE'
              AND h.scope IN (SELECT value FROM json_each(?)) LIMIT ?""",
            (resource, planning, canonical(list(slots)), canonical(tuple(self.subject.scopes)), len(parts)+1))
        ids = [None] * len(parts)
        for key, aid, action_state, goal_state in rows:
            if action_state != 'SUCCEEDED' or goal_state != 'COMPLETED':
                raise CoreError('REPORT_RECEIPT_UNCHECKED')
            slot = slots[key]
            if ids[slot] is not None:
                raise CoreError('REPORT_RECEIPT_COVERAGE')
            ids[slot] = aid
        return ids

    def checked_report_results(self, skill_id, resource, reports, action_ids, *, max_bytes=8192):
        """Read a complete public map result from independently admitted actions.

        Recreate the partition, requiring one current, checked result per part.
        Never infer coverage from row counts: filters can legitimately emit [].
        """
        parts = self._public_report_parts(skill_id, reports, max_bytes)
        return self._checked_report_parts(skill_id, resource, parts, action_ids)

    def _public_report_parts(self, skill_id, reports, max_bytes):
        self.store.ensure_privacy_current()
        skills = getattr(self.realization.kernel.capability, 'code_skills', None)
        if not skills or 'PUBLIC' not in self.subject.privacy_classes:
            raise CoreError('CURRENT_REALM_REVIEW_REQUIRED')
        return skills.plan_report_batches(skill_id, reports, data_privacy='PUBLIC',
                                          max_parts=256, max_bytes=max_bytes)

    def _checked_report_parts(self, skill_id, resource, parts, action_ids):
        from .world import bounded_data
        if (type(action_ids) not in (list, tuple) or len(action_ids) != len(parts)
                or not all(type(a) is str for a in action_ids) or len(set(action_ids)) != len(parts)):
            raise CoreError('REPORT_RECEIPT_COVERAGE')
        combined = []
        for part, aid in zip(parts, action_ids):
            action = self.store.one('actions', aid)
            if (not action or action['state'] != 'SUCCEEDED' or action['capability'] != 'world.skill'
                    or action['resource'] != resource or not action['goal_id']):
                raise CoreError('REPORT_RECEIPT_MISMATCH')
            goal = self.store.one('goals', action['goal_id'])
            meta = json.loads(goal['body_json'])
            work = self.store.one('jobs', meta['work_id'])
            head = self.store.one('continuity_records', work['record_id'])
            if (goal['state'] != 'COMPLETED' or work['record_id'] != meta['plan_record_id']
                    or head['privacy_class'] != 'PUBLIC' or head['scope'] not in self.subject.scopes
                    or not self.subject.visible(work['record_id'], head['scope'])):
                raise CoreError('REPORT_RECEIPT_UNAVAILABLE')
            args = json.loads(self.realization.kernel.payload(action, 'args_json'))
            if (digest(args) != action['args_hash']
                    or canonical(self.registry.validate('world.skill', resource, args)) != canonical(part.model_dump())):
                raise CoreError('REPORT_RECEIPT_MISMATCH')
            outputs = [o for o in self._current_outputs(work) if o.get('action_id') == aid]
            if len(outputs) != 1 or not outputs[0].get('quality') or not outputs[0].get('experience_id'):
                raise CoreError('REPORT_RECEIPT_UNCHECKED')
            experience = self.store.one('experiences', outputs[0]['experience_id'])
            if (not experience or experience['outcome'] != 'SUCCESS'
                    or experience['result_memory_id'] != outputs[0]['memory_id']
                    or not self.subject.visible(experience['record_id'], head['scope'])):
                raise CoreError('REPORT_RECEIPT_UNCHECKED')
            evidence = self.records.memory.read(outputs[0]['memory_id'])
            origin = evidence['source_provenance']
            if (evidence['privacy_class'] != 'PUBLIC' or evidence['authority'] != 'DIRECT'
                    or origin['source_kind'] != 'SYSTEM_VERIFICATION' or origin['source_reference'] != aid):
                raise CoreError('REPORT_RECEIPT_UNAVAILABLE')
            result = json.loads(evidence['text'])
            if (result.get('skill_record_id') != skill_id or result.get('data_privacy') != 'PUBLIC'
                    or self.registry.payload_privacy(result) != 'PUBLIC' or type(result.get('data')) is not list):
                raise CoreError('REPORT_RECEIPT_MISMATCH')
            combined.extend(result['data'])
            bounded_data(combined)
        return combined

    def _current_outputs(self,work):
        """Indexed exact occurrence lookups; bounded by current typed plan size.

        Avoid scanning all historical revisions on every dataflow transition.
        A completed step increments revision once; other revision changes (pause,
        park) mean source keys cannot be inferred, so use a bounded indexed range.
        """
        prefix=work['job_id']+':'
        rows=self.store.db.execute("SELECT data_json FROM events WHERE source_namespace='living.goal-step' AND source_key>=? AND source_key<? ORDER BY seq DESC LIMIT 128",(prefix,prefix+'\uffff')).fetchall()
        values=[json.loads(row[0])['data'] for row in rows]
        current=list(reversed([row for row in values if row.get('plan_record_id')==work['record_id']]))
        plan=self.records.read(work['record_id'])['payload']
        carried=[]
        if plan.get('checkpoint'):
            from .contracts import TaskCheckpoint
            carried=TaskCheckpoint.model_validate_json(canonical(plan['checkpoint'])).model_dump(mode='json')['outputs']
        return [*carried,*current]

    def link_supersession(self,old_goal_id,new_goal_id,cycle_id,*,cause_memory_id,authority):
        """Describe a C-chosen replacement; never abandon/adopt on behalf of C."""
        if authority is not self._authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        old=self.store.one('goals',old_goal_id);new=self.store.one('goals',new_goal_id);raw=self.store.one('subject_cycles',cycle_id)
        if not old or not new or old_goal_id==new_goal_id or old['state']!='ABANDONED' or new['state'] not in {'ACTIVE','SUSPENDED','COMPLETED'} or not raw:raise CoreError('GOAL_SUPERSESSION_REQUIRES_SUBJECT_TRANSITIONS')
        cycle=self.subject.result(raw);event=self.store.one('subject_events',raw['subject_event_id'])
        original=self.records.read(event['record_id'])['payload']['input'];review=original.get('goal_review')
        if cycle.intention.behavior!='WITHDRAW' or not review or review['goal_id']!=old_goal_id or review['purpose']!='LIFECYCLE' or review['cause_memory_id']!=cause_memory_id:raise CoreError('GOAL_SUPERSESSION_SUBJECT_WITHDRAWAL_REQUIRED')
        old_rid=json.loads(old['body_json'])['record_id'];new_rid=json.loads(new['body_json'])['record_id'];a=self.records.read(old_rid);b=self.records.read(new_rid);cause=self.records.memory.read(cause_memory_id)
        if a['scope']!=b['scope'] or cause['scope']!=a['scope'] or cause['authority']!='DIRECT' or not all(self.records.current_support(x) for x in (old_rid,new_rid,cycle.record_id)):raise CoreError('GOAL_SUPERSESSION_SOURCE_REQUIRED')
        if self.store.db.execute("SELECT 1 FROM actions WHERE goal_id=? AND state IN ('READY','DISPATCHING','UNKNOWN','PENDING_VERIFY')",(old_goal_id,)).fetchone():raise CoreError('VERIFY_UNKNOWN_EFFECT_FIRST')
        key='goal-supersession:'+old_goal_id
        prior=self.store.db.execute("SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=?",(key,)).fetchone()
        if prior:
            if self.records.read(prior[0])['payload']['new_goal_id']!=new_goal_id:raise CoreError('GOAL_ALREADY_SUPERSEDED')
            return prior[0]
        with self.store.transaction('open.goal_supersession_linked',{'old_goal_id':old_goal_id,'new_goal_id':new_goal_id}) as tx:
            return self.records.create(tx,kind='RUNTIME_WORK',scope=a['scope'],payload={'kind':'GOAL_SUPERSESSION','old_goal_id':old_goal_id,'new_goal_id':new_goal_id,'withdrawal_cycle_id':cycle_id,'old_lifecycle':'ABANDONED','derived_display':'SUPERSEDED','creates_goal':False,'grants_authority':False},records=(old_rid,new_rid,cycle.record_id),memories=(cause_memory_id,),target_id=key)

    def transition(self,goal_id,state,*,expected_version,authority,cause_memory_id):
        if authority is not self._authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        goal=self.store.one('goals',goal_id)
        allowed={'ACTIVE':{'SUSPENDED','ABANDONED'},'SUSPENDED':{'ACTIVE','ABANDONED'},'BLOCKED':{'ABANDONED'},'FAILED':{'ABANDONED'}}
        if not goal or goal['version']!=expected_version or state not in allowed.get(goal['state'],set()):raise CoreError('STALE_GOAL_TRANSITION')
        meta=json.loads(goal['body_json']);head=self.records.read(meta['record_id']);cause=self.records.memory.read(cause_memory_id)
        if cause['scope']!=head['scope'] or cause['authority']!='DIRECT':raise CoreError('GOAL_TRANSITION_SOURCE_REQUIRED')
        if self.store.db.execute("SELECT 1 FROM actions WHERE goal_id=? AND state IN ('READY','DISPATCHING','UNKNOWN','PENDING_VERIFY')",(goal_id,)).fetchone():raise CoreError('VERIFY_UNKNOWN_EFFECT_FIRST')
        work=self.store.one('jobs',meta['work_id'])
        with self.store.transaction('open.goal_transition',{'goal_id':goal_id,'state':state,'cause_memory_id':cause_memory_id}) as tx:
            tx.update('goals',goal_id,state=state,version=goal['version']+1)
            tx.update('jobs',work['job_id'],state='PAUSED' if state=='SUSPENDED' else 'WAITING' if state=='ACTIVE' else 'CANCELLED',revision=work['revision']+1,updated_at_us=self.store.clock.utc_now_us())

    def revise(self,goal_id,*,expected_version,cause_memory_id,authority,learning_review=None):
        """Fresh supported world/strategy change: new plan, never a retry of UNKNOWN."""
        if authority is not self._authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        revision_key=goal_id+':'+str(expected_version)+':'+cause_memory_id
        if self.store.db.execute("SELECT 1 FROM events WHERE source_namespace='open.goal-replan' AND source_key=?",(revision_key,)).fetchone():return goal_id
        goal=self.store.one('goals',goal_id)
        if not goal or goal['version']!=expected_version or goal['state'] not in {'FAILED','BLOCKED','ACTIVE','SUSPENDED'}:raise CoreError('STALE_GOAL_TRANSITION')
        if self.store.db.execute("SELECT 1 FROM actions WHERE goal_id=? AND state IN ('READY','DISPATCHING','UNKNOWN','PENDING_VERIFY')",(goal_id,)).fetchone():raise CoreError('VERIFY_UNKNOWN_EFFECT_FIRST')
        meta=json.loads(goal['body_json']);work=self.store.one('jobs',meta['work_id']);old=self.records.read(work['record_id']);cause=self.records.memory.read(cause_memory_id)
        # A crash after verified effect but before step progress must reconcile
        # that exact effect first. Fresh planning cannot silently duplicate it.
        if self.store.db.execute("SELECT 1 FROM actions a WHERE a.goal_id=? AND a.state='SUCCEEDED' AND NOT EXISTS (SELECT 1 FROM events e WHERE e.source_namespace='living.goal-step' AND json_extract(e.data_json,'$.data.action_id')=a.action_id) LIMIT 1",(goal_id,)).fetchone():raise CoreError('RECONCILE_COMPLETED_EFFECT_FIRST')
        if cause['scope']!=old['scope'] or cause['authority']!='DIRECT' or cause['observed_time_us']<work['updated_at_us']:raise CoreError('FRESH_RECONSIDERATION_SOURCE_REQUIRED')
        reviewed_learning = None
        if learning_review is not None:
            from .learning import review_method_strategy
            review_event, judgment = learning_review
            ref = review_event.goal_review
            if (ref.goal_id, ref.version, ref.cause_memory_id) != (goal_id, expected_version, cause_memory_id):
                raise CoreError('CHECKPOINT_LEARNING_REVIEW_REQUIRED')
            step = _learning_review_step(goal, old['payload'], work)
            if step is None or not self.policy.matches_plan(old['payload']):
                raise CoreError('CHECKPOINT_LEARNING_REVIEW_REQUIRED')
            privacy = tuple(p for p in self.subject.privacy_classes if PRIVACY_RANK[p] <= PRIVACY_RANK[old['privacy_class']])
            lesson, record, method = review_method_strategy(self.records, review_event, privacy)
            if lesson not in judgment.lesson_ids or method != judgment.selected_method:
                raise CoreError('CHECKPOINT_LEARNING_REVIEW_REQUIRED')
            reviewed_learning = (step['operator_id'], record)
        obj=self.policy.get(old['payload']['program']['program_id'])
        from .checkpoints import checked_prefix
        completed,facts,outputs,checks=checked_prefix(self,work,old['payload'],obj)
        checkpoint={'completed_operator_ids':completed,'facts':facts,'outputs':outputs,'checks':checks,'grants_authority':False} if completed else None
        obj,steps,strategies=self._plan(obj,work['record_id'],completed=completed,checkpoint_facts=facts if completed else (),
                                        reviewed_learning=reviewed_learning)
        prefix='step-'+work['job_id']+'-'
        superseded=self.store.db.execute("SELECT * FROM subject_intentions WHERE scope=? AND kind='ACTION_PROPOSAL' AND state='PENDING' AND slot_key>=? AND slot_key<?",(old['scope'],prefix,prefix+'\uffff')).fetchall()
        with self.store.transaction('open.goal_replanned',{'goal_id':goal_id,'cause_memory_id':cause_memory_id,'superseded_step_intentions':[row['intention_id'] for row in superseded],'non_execution_reason':'PLAN_SUPERSEDED_NOT_SUBJECT_RESTRAINED'},source_namespace='open.goal-replan',source_key=revision_key) as tx:
            cause_rid=self.records.create(tx,kind='AUTONOMOUS_PLAN',scope=obj.scope,payload={'cause':cause_memory_id},records=(meta['record_id'],),memories=(cause_memory_id,))
            rid=self._plan_record(tx,goal_id,old['payload']['plan_id'],obj,steps,cause_rid,strategies,supersedes=work['record_id'],checkpoint=checkpoint)
            tx.update('goals',goal_id,state='ACTIVE',version=goal['version']+1,body_json=canonical({**meta,'plan_record_id':rid}))
            tx.update('plans',old['payload']['plan_id'],body_json=canonical({'record_id':rid}))
            tx.update('jobs',work['job_id'],record_id=rid,cursor=0,state='WAITING',revision=work['revision']+1,due_at_us=self.store.clock.utc_now_us(),updated_at_us=self.store.clock.utc_now_us(),body_json=canonical({'goal_id':goal_id,'plan_id':old['payload']['plan_id']}))
            for intention in superseded:
                tx.update('subject_intentions',intention['intention_id'],state='DEFERRED',revision=intention['revision']+1)
        return goal_id
