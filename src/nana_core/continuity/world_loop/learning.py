"""Independent cross-episode strategy evidence, counterexamples and revalidation."""
import json
from ...contracts import CoreError
from ...storage import canonical,digest,uid
from ..memory import PRIVATE_PROJECT_ACTION, PRIVACY_RANK
from ..records import RecordService
from ..learning import ExperienceService
from ..open_agency.learning import IndependentEvaluator, LearningCase, PROJECT_SOURCE_DOMAINS, evaluation_input_key, qualification_spec
from ..open_agency.world import METHOD_INPUT_REJECTION_CODES

class EpisodeLearning:
    def __init__(self,store,authority,*,scopes,privacy_classes,evaluator=None):
        self.store,self.authority,self.scopes,self.privacy=store,authority,tuple(scopes),tuple(privacy_classes)
        self.records=RecordService(store);self.experiences=ExperienceService(store,authority);self.evaluator=evaluator or IndependentEvaluator()
    def _assessment_source(self, source_memory_id, authority):
        if authority is not self.authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        memory=self.records.memory.read(source_memory_id)
        if memory['scope'] not in self.scopes or memory['privacy_class'] not in self.privacy or memory['authority']!='DIRECT':raise CoreError('STRATEGY_EPISODE_SOURCE_REQUIRED')
        return memory

    def assess(self,lesson_id,source_memory_id,*,authority):
        memory = self._assessment_source(source_memory_id, authority)
        try:
            body = json.loads(memory['text'])['strategy_episode']
        except (KeyError,TypeError,ValueError):raise CoreError('STRATEGY_EPISODE_INVALID') from None
        return self._assess(lesson_id, source_memory_id, memory, body)

    def assess_private_project(self, lesson_id, result_memory_id, episode, *, authority):
        """Bind a reuse review to the original private result without copying it into project evidence."""
        memory = self._assessment_source(result_memory_id, authority)
        provenance = memory['source_provenance']
        actual = json.loads(memory['text'])
        if (memory['privacy_class'] != 'PERSONAL' or provenance['source_namespace'] != PRIVATE_PROJECT_ACTION
                or provenance['source_kind'] != 'SYSTEM_VERIFICATION' or provenance['source_reference'] != episode['action_id']
                or actual.get('origin') != 'LOCAL_SOURCE_ANALYSIS' or digest(actual['data']) != episode['actual_result_digest']
                or actual.get('source_digest') != episode['case']['data']['sha256']):
            raise CoreError('STRATEGY_EPISODE_SOURCE_REQUIRED')
        action = self.store.one('actions', provenance['source_reference'])
        goal = self.store.one('goals', action['goal_id']) if action else None
        lesson = self.store.one('lessons', lesson_id)
        if not goal or not lesson:
            raise CoreError('STRATEGY_EPISODE_SOURCE_REQUIRED')
        plan = self.records.read(json.loads(goal['body_json'])['plan_record_id'])
        rule = self.records.read(lesson['record_id'])['payload']['rule']
        if (plan['privacy_class'] != 'PERSONAL' or plan['scope'] != memory['scope']
                or plan['payload']['plan_id'] != action['plan_id'] or lesson['record_id'] not in plan['payload']['strategy_ids']
                or rule.get('method') != actual.get('method')):
            raise CoreError('STRATEGY_EPISODE_SOURCE_REQUIRED')
        return self._assess(lesson_id, result_memory_id, memory, {**episode, 'actual_result_memory_id': result_memory_id})

    def _assess(self, lesson_id, source_memory_id, memory, body):
        try:
            case=LearningCase.model_validate_json(canonical(body['case']));key=body['episode_key']
            if body['lesson_id']!=lesson_id or type(key)!=str or not 1<=len(key)<=96:raise ValueError()
        except (KeyError,TypeError,ValueError):raise CoreError('STRATEGY_EPISODE_INVALID') from None
        old=self.store.db.execute('SELECT * FROM strategy_assessments WHERE lesson_id=? AND episode_key=?',(lesson_id,key)).fetchone()
        if old:
            head=self.store.one('continuity_records',old['record_id'])
            if (not head or head['record_kind']!='STRATEGY_REVIEW' or head['scope']!=memory['scope']
                    or head['scope'] not in self.scopes or head['privacy_class'] not in self.privacy
                    or head['lifecycle']!='ACTIVE' or not self.records.current_support(old['record_id'])):
                raise CoreError('STRATEGY_SOURCE_RETIRED')
            # Replaying the same occurrence is read-only, including a recorded
            # counterexample. A reused label cannot certify different evidence
            # or resurrect a withdrawn result.
            prior=self.records.read(old['record_id'])['payload']['episode']
            if canonical(prior)!=canonical(body):raise CoreError('STRATEGY_EPISODE_KEY_COLLISION')
            return old['assessment_id']
        lesson=self.store.one('lessons',lesson_id)
        if not lesson or lesson['state'] not in {'ACTIVE','SUSPENDED'}:raise CoreError('STRATEGY_REVIEW_UNAVAILABLE')
        head=self.records.read(lesson['record_id'])
        if head['scope']!=memory['scope'] or head['privacy_class'] not in self.privacy or not self.records.current_support(lesson['record_id']):raise CoreError('STRATEGY_SOURCE_RETIRED')
        rule=self.experiences._rule(lesson)
        if getattr(rule,'kind',None)!='METHOD_SELECTION':raise CoreError('METHOD_STRATEGY_REQUIRED')
        verified_source = memory['source_provenance']['source_kind'] == 'SYSTEM_VERIFICATION'
        result = self._evaluate_case(rule.method, case, verified_source=verified_source)
        verdict = 'SUCCESS' if result['all_passed'] else 'COUNTEREXAMPLE'
        aid=uid()
        with self.store.transaction('world.strategy_episode_checked',{'assessment_id':aid,'verdict':verdict}) as tx:
            rid=self.records.create(tx,kind='STRATEGY_REVIEW',scope=memory['scope'],payload={'episode':body,'result':result,'method':rule.method,'attribution':'STRATEGY_OUTPUT_VS_INDEPENDENT_EXPECTATION','not_a_personality_change':True},memories=(source_memory_id,),records=(lesson['record_id'],),target_id=lesson_id)
            tx.put('strategy_assessments',{'assessment_id':aid,'lesson_id':lesson_id,'record_id':rid,'episode_key':key,'verdict':verdict,'context_digest':digest([case.context,case.data]),'created_at_us':self.store.clock.utc_now_us()})
            # A durable disproof and its strategy fence are one causal change.
            # A crash must never leave ACTIVE selection between two commits;
            # replay of an already assessed episode would otherwise skip it.
            if verdict=='COUNTEREXAMPLE' and lesson['state']=='ACTIVE':
                tx.update('lessons',lesson_id,state='SUSPENDED',revision=lesson['revision']+1)
        return aid

    def _evaluate_case(self, method, case, *, verified_source):
        try:
            return self.evaluator.evaluate(method, (case,))
        except CoreError as exc:
            if not verified_source or exc.code not in METHOD_INPUT_REJECTION_CODES:
                raise
            # A verifier observed a rejected input. There is no output to record.
            return {
                'checked': 1,
                'passed': 0,
                'all_passed': False,
                'cases': [{
                    'case_id': case.case_id,
                    'context': case.context,
                    'input_digest': digest(case.data),
                    'expected_digest': digest(case.expected),
                    'passed': False,
                    'reason': exc.code,
                }],
            }

    def view(self,lesson_id):
        rows=self.store.db.execute('SELECT * FROM strategy_assessments WHERE lesson_id=? ORDER BY created_at_us DESC,rowid DESC LIMIT 64',(lesson_id,)).fetchall();seen=set();valid=[]
        for row in rows:
            head=self.store.one('continuity_records',row['record_id'])
            if head['scope'] not in self.scopes or head['privacy_class'] not in self.privacy or head['lifecycle']!='ACTIVE' or not self.records.current_support(row['record_id']) or row['context_digest'] in seen:continue
            seen.add(row['context_digest']);valid.append(row)
        success=sum(r['verdict']=='SUCCESS' for r in valid);counter=sum(r['verdict']=='COUNTEREXAMPLE' for r in valid)
        return {'lesson_id':lesson_id,'distinct_checked_contexts':len(valid),'supports':success,'counterexamples':counter,'support_fraction':success/(success+counter) if valid else None,'confidence_semantics':'DERIVED_SUPPORT_FRACTION_NOT_CALIBRATED','state':self.store.one('lessons',lesson_id)['state'],'record_ids':tuple(r['record_id'] for r in valid)}
    def revalidate(self,lesson_id,*,authority):
        if authority is not self.authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        lesson=self.store.one('lessons',lesson_id)
        if not lesson or lesson['state']!='SUSPENDED':raise CoreError('SUSPENDED_STRATEGY_REQUIRED')
        lesson_head=self.store.one('continuity_records',lesson['record_id'])
        if (not lesson_head or lesson_head['scope'] not in self.scopes or lesson_head['privacy_class'] not in self.privacy
                or lesson_head['lifecycle']!='ACTIVE' or not self.records.current_support(lesson['record_id'])):
            raise CoreError('STRATEGY_SOURCE_RETIRED')
        rule=self.experiences._rule(lesson)
        if getattr(rule,'kind',None)!='METHOD_SELECTION':raise CoreError('METHOD_STRATEGY_REQUIRED')
        trial_head=self.store.one('continuity_records',rule.trial_record_id)
        if (not trial_head or trial_head['scope']!=lesson_head['scope'] or trial_head['privacy_class'] not in self.privacy
                or trial_head['lifecycle']!='ACTIVE' or not self.records.current_support(rule.trial_record_id)):
            raise CoreError('STRATEGY_SOURCE_RETIRED')
        trial=self.records.read(rule.trial_record_id)['payload']
        seen_inputs = {case['input_digest'] for stage in trial['results'].values() for case in stage['cases']}
        project = lesson['task_class'] in PROJECT_SOURCE_DOMAINS
        if project:
            spec = qualification_spec(self.records, rule.trial_record_id)
            if not spec or spec.domain != lesson['task_class']:
                raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
            seen_project_inputs = {evaluation_input_key(spec.domain, case.data)
                                   for case in (*spec.practice, *spec.evaluation, *spec.transfer)}
        # Positive evidence can only restore use at its own visibility or narrower.
        # An authorized reviewer seeing both lanes cannot promote PERSONAL success
        # into the support for a method that callers can use as PUBLIC.
        support_privacy=tuple(p for p in self.privacy if PRIVACY_RANK[p]<=PRIVACY_RANK[lesson_head['privacy_class']])
        visible_marks=','.join('?' for _ in self.privacy)
        support_marks=','.join('?' for _ in support_privacy)
        rows=self.store.db.execute(
            'SELECT a.* FROM strategy_assessments a JOIN continuity_records h ON h.record_id=a.record_id '
            'WHERE a.lesson_id=? AND h.scope=? AND h.lifecycle=\'ACTIVE\' '
            f'AND h.privacy_class IN ({visible_marks}) '
            f"AND (a.verdict='COUNTEREXAMPLE' OR (a.verdict='SUCCESS' AND h.privacy_class IN ({support_marks}))) "
            'ORDER BY a.rowid DESC LIMIT 64', (lesson_id,lesson_head['scope'],*self.privacy,*support_privacy))
        support=[]
        for row in rows:
            if not self.records.current_support(row['record_id']):continue
            if row['verdict']=='COUNTEREXAMPLE':break
            if row['verdict']=='SUCCESS':
                episode=self.records.read(row['record_id'])['payload']['episode']
                input_digest = digest(episode['case']['data'])
                if input_digest in seen_inputs:continue
                if project:
                    contents = evaluation_input_key(spec.domain, episode['case']['data'])
                    if contents in seen_project_inputs:
                        continue
                    seen_project_inputs.add(contents)
                seen_inputs.add(input_digest)
                support.append(row['record_id'])
        if len(support)<2:raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
        # Recent support is a bounded sample, never proof that older disproof
        # vanished. Stream this lesson's counterexamples through the existing
        # history index; do not load or replay all successful episodes.
        counters=self.store.db.execute(
            "SELECT record_id FROM strategy_assessments WHERE lesson_id=? AND verdict='COUNTEREXAMPLE' ORDER BY created_at_us DESC",
            (lesson_id,))
        for row in counters:
            record_id=row['record_id']
            head=self.store.one('continuity_records',record_id)
            if not head or head['lifecycle']!='ACTIVE':continue
            if head['scope'] not in self.scopes or head['privacy_class'] not in self.privacy:
                if self.records.current_support(record_id, read_payload=False):
                    raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
                continue
            if not self.records.current_support(record_id):continue
            payload=self.records.read(record_id)['payload']
            case=LearningCase.model_validate_json(canonical(payload['episode']['case']))
            if not self._evaluate_case(rule.method, case, verified_source=True)['all_passed']:
                raise CoreError('UNRESOLVED_COUNTEREXAMPLE')
        self.experiences.test_lesson(lesson_id);self.experiences.activate(lesson_id,self.authority)
        with self.store.transaction('world.strategy_revalidated',{'lesson_id':lesson_id,'support_records':support}):pass
        return self.view(lesson_id)
    def competition(self,domain):
        results=[]
        for row in self.store.db.execute("SELECT lesson_id FROM lessons WHERE task_class=? AND state IN ('ACTIVE','SUSPENDED') ORDER BY rowid DESC LIMIT 16",(domain,)):
            result=self.view(row[0]);results.append(result)
        return tuple(sorted(results,key=lambda r:(r['state']=='ACTIVE',r['supports']-2*r['counterexamples']),reverse=True))
