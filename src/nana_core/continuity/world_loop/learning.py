"""Independent cross-episode strategy evidence, counterexamples and revalidation."""
import json
from ...contracts import CoreError
from ...storage import canonical,digest,uid
from ..memory import PRIVATE_PROJECT_ACTION, PRIVACY_RANK
from ..records import RecordService
from ..learning import ExperienceService
from ..open_agency.learning import (
    IndependentEvaluator, LearningCase, OWNED_TASK_DOMAINS, PROJECT_SOURCE_DOMAINS,
    evaluation_input_key, qualification_spec,
)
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
        basis=self._review_basis(lesson)
        head=self.store.one('continuity_records',basis['record_id'])
        if (not head or head['lifecycle']!='ACTIVE' or head['scope']!=memory['scope']
                or head['privacy_class'] not in self.privacy or not self.records.current_support(basis['record_id'])):
            raise CoreError('STRATEGY_SOURCE_RETIRED')
        rule=self.experiences._rule(basis)
        if getattr(rule,'kind',None)!='METHOD_SELECTION':raise CoreError('METHOD_STRATEGY_REQUIRED')
        verified_source = memory['source_provenance']['source_kind'] == 'SYSTEM_VERIFICATION'
        result = self._evaluate_case(rule.method, case, verified_source=verified_source)
        if (verified_source and memory['source_provenance']['source_namespace']=='recorded.project.note-retrieval'
                and 'actual_result_digest' in body
                and digest(result['cases'][0].get('actual'))!=body['actual_result_digest']):
            raise CoreError('NOTE_STRATEGY_EXECUTION_MISMATCH')
        verdict = 'SUCCESS' if result['all_passed'] else 'COUNTEREXAMPLE'
        aid=uid()
        with self.store.transaction('world.strategy_episode_checked',{'assessment_id':aid,'verdict':verdict}) as tx:
            rid=self.records.create(tx,kind='STRATEGY_REVIEW',scope=memory['scope'],payload={'episode':body,'result':result,'method':rule.method,'attribution':'STRATEGY_OUTPUT_VS_INDEPENDENT_EXPECTATION','not_a_personality_change':True},memories=(source_memory_id,),records=(basis['record_id'],),target_id=lesson_id)
            tx.put('strategy_assessments',{'assessment_id':aid,'lesson_id':lesson_id,'record_id':rid,'episode_key':key,'verdict':verdict,'context_digest':digest([case.context,case.data]),'created_at_us':self.store.clock.utc_now_us()})
            # A durable disproof and its strategy fence are one causal change.
            # A crash must never leave ACTIVE selection between two commits;
            # replay of an already assessed episode would otherwise skip it.
            if verdict=='COUNTEREXAMPLE' and lesson['state']=='ACTIVE':
                tx.update('lessons',lesson_id,state='SUSPENDED',revision=lesson['revision']+1)
        return aid

    def _review_basis(self, lesson):
        # The original trial may still qualify for independent review after a
        # later activation loses one of its sources. The old proof stays retired.
        head = self.store.one('continuity_records', lesson['record_id'])
        event = self.store.event(head['event_id']) if head else None
        if event and event['kind']=='world.strategy_revalidated':
            data = json.loads(event['data_json'])['data']
            if data.get('lesson_id')==lesson['lesson_id'] and data.get('basis_record_id'):
                return {**lesson, 'record_id':data['basis_record_id']}
        return lesson

    def _activation_current(self, lesson):
        head = self.store.one('continuity_records', lesson['record_id'])
        return bool(head and head['lifecycle']=='ACTIVE' and
                    self.records.current_support(lesson['record_id'], read_payload=False))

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
        lesson=self.store.one('lessons',lesson_id)
        head=self.store.one('continuity_records',lesson['record_id']) if lesson else None
        if not head or head['scope'] not in self.scopes or head['privacy_class'] not in self.privacy:
            raise CoreError('STRATEGY_REVIEW_UNAVAILABLE')
        rows=self.store.db.execute(
            'SELECT a.* FROM strategy_assessments a JOIN continuity_records h ON h.record_id=a.record_id '
            "WHERE a.lesson_id=? AND h.scope=? AND h.lifecycle='ACTIVE' "
            'AND h.privacy_class IN (SELECT value FROM json_each(?)) '
            'ORDER BY a.created_at_us DESC,a.rowid DESC',
            (lesson_id,head['scope'],canonical(self.privacy)))
        seen=set();valid=[]
        # Limit the visible sample after checking its current support and
        # counting each context once. Replays cannot crowd out older evidence.
        for row in rows:
            if row['context_digest'] in seen or not self.records.current_support(row['record_id']):continue
            seen.add(row['context_digest']);valid.append(row)
            if len(valid) == 64:
                break
        success=sum(r['verdict']=='SUCCESS' for r in valid);counter=sum(r['verdict']=='COUNTEREXAMPLE' for r in valid)
        state=lesson['state']
        if state=='ACTIVE' and not self._activation_current(lesson):state='SUSPENDED'
        return {'lesson_id':lesson_id,'distinct_checked_contexts':len(valid),'supports':success,'counterexamples':counter,'support_fraction':success/(success+counter) if valid else None,'confidence_semantics':'DERIVED_SUPPORT_FRACTION_NOT_CALIBRATED','state':state,'record_ids':tuple(r['record_id'] for r in valid)}
    def revalidate(self,lesson_id,*,authority):
        if authority is not self.authority:raise CoreError('UNAUTHENTICATED_OPERATOR')
        return self._revalidate(lesson_id)

    def bind_legacy_recoveries(self):
        """Bind the old atomicity gap under the original owner, before work is offered."""
        if self.store.schema_target<13:return
        scopes=','.join('?' for _ in self.scopes)
        privacy=','.join('?' for _ in self.privacy)
        # Match the exact test → activate → audit sequence to the current row.
        # Later testing or manual activation must not inherit an older audit.
        rows=self.store.db.execute(
            'SELECT l.lesson_id, old.event_id, old.data_json FROM lessons l '
            'JOIN continuity_records h ON h.record_id=l.record_id '
            'JOIN events tested ON tested.event_id=l.test_event_id '
            'JOIN events activated ON activated.seq=tested.seq+1 '
            'JOIN events old ON old.seq=activated.seq+1 '
            "WHERE l.state='ACTIVE' AND h.lifecycle='ACTIVE' AND tested.kind='self.lesson_tested' "
            "AND activated.kind='self.lesson_activated' AND old.kind='world.strategy_revalidated' "
            f'AND h.scope IN ({scopes}) AND h.privacy_class IN ({privacy}) '
            "AND json_extract(tested.data_json,'$.data.compiler_version')='BOUNDED_OPERATOR_METHOD_V1' "
            "AND json_extract(tested.data_json,'$.data.lesson_id')=l.lesson_id "
            "AND json_extract(old.data_json,'$.data.lesson_id')=l.lesson_id "
            "AND json_type(old.data_json,'$.data.basis_record_id') IS NULL "
            "AND EXISTS (SELECT 1 FROM json_each(activated.data_json,'$.changes') c "
            "WHERE json_extract(c.value,'$.table')='lessons' AND json_extract(c.value,'$.row.state')='ACTIVE' "
            "AND json_extract(c.value,'$.row.lesson_id')=l.lesson_id AND json_extract(c.value,'$.row.revision')=l.revision "
            "AND json_extract(c.value,'$.row.record_id')=l.record_id AND json_extract(c.value,'$.row.test_event_id')=l.test_event_id)",
            (*self.scopes,*self.privacy)).fetchall()
        for row in rows:
            support=json.loads(row['data_json'])['data'].get('support_records')
            try:
                if not isinstance(support,list) or not 2<=len(support)<=64 or any(not isinstance(rid,str) for rid in support):
                    raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
                self._revalidate(row['lesson_id'],legacy=(row['event_id'],support))
            except CoreError as exc:
                if exc.code not in {'INDEPENDENT_REVALIDATION_REQUIRED','STRATEGY_SOURCE_RETIRED',
                        'METHOD_STRATEGY_REQUIRED','UNRESOLVED_COUNTEREXAMPLE'}:
                    raise
                # Keep the original trial available for a future, independently
                # authorized review even when its old recovery lost support.
                self.experiences.suspend(row['lesson_id'],self.authority)

    def _revalidate(self,lesson_id,*,legacy=None):
        review_sequence=self.store.db.execute('SELECT MAX(seq) FROM events').fetchone()[0]
        lesson=self.store.one('lessons',lesson_id)
        if not lesson or (legacy is None and lesson['state']!='SUSPENDED' and
                (lesson['state']!='ACTIVE' or self._activation_current(lesson))):raise CoreError('SUSPENDED_STRATEGY_REQUIRED')
        basis=self._review_basis(lesson)
        lesson_head=self.store.one('continuity_records',basis['record_id'])
        if (not lesson_head or lesson_head['scope'] not in self.scopes or lesson_head['privacy_class'] not in self.privacy
                or lesson_head['lifecycle']!='ACTIVE' or not self.records.current_support(basis['record_id'])):
            raise CoreError('STRATEGY_SOURCE_RETIRED')
        rule=self.experiences._rule(basis)
        if getattr(rule,'kind',None)!='METHOD_SELECTION':raise CoreError('METHOD_STRATEGY_REQUIRED')
        trial_head=self.store.one('continuity_records',rule.trial_record_id)
        if (not trial_head or trial_head['scope']!=lesson_head['scope'] or trial_head['privacy_class'] not in self.privacy
                or trial_head['lifecycle']!='ACTIVE' or not self.records.current_support(rule.trial_record_id)):
            raise CoreError('STRATEGY_SOURCE_RETIRED')
        trial=self.records.read(rule.trial_record_id)['payload']
        seen_inputs = {case['input_digest'] for stage in trial['results'].values() for case in stage['cases']}
        compare_contents = lesson['task_class'] in PROJECT_SOURCE_DOMAINS | OWNED_TASK_DOMAINS
        if compare_contents:
            spec = qualification_spec(self.records, rule.trial_record_id)
            if not spec or spec.domain != lesson['task_class']:
                raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
            seen_contents = {evaluation_input_key(spec.domain, case.data)
                             for case in (*spec.practice, *spec.evaluation, *spec.transfer)}
        # Positive evidence can only restore use at its own visibility or narrower.
        # An authorized reviewer seeing both lanes cannot promote PERSONAL success
        # into the support for a method that callers can use as PUBLIC.
        support_privacy=tuple(p for p in self.privacy if PRIVACY_RANK[p]<=PRIVACY_RANK[lesson_head['privacy_class']])
        visible_marks=','.join('?' for _ in self.privacy)
        support_marks=','.join('?' for _ in support_privacy)
        # An upgrade may retain a checked recovery. It cannot make a new
        # choice using successes outside the specific historical audit.
        allowed_support=' AND a.record_id IN (SELECT value FROM json_each(?))' if legacy else ''
        rows=self.store.db.execute(
            'SELECT a.* FROM strategy_assessments a JOIN continuity_records h ON h.record_id=a.record_id '
            'WHERE a.lesson_id=? AND h.scope=? AND h.lifecycle=\'ACTIVE\' '
            f'AND h.privacy_class IN ({visible_marks}) '
            f"AND (a.verdict='COUNTEREXAMPLE' OR (a.verdict='SUCCESS' AND h.privacy_class IN ({support_marks}){allowed_support})) "
            'ORDER BY a.rowid DESC',
            (lesson_id,lesson_head['scope'],*self.privacy,*support_privacy,*((canonical(legacy[1]),) if legacy else ())))
        # Revalidation is an explicit review. Stop at two independent cases or
        # the current counterexample, rather than spending a fixed row window
        # on renamed copies and overlooking older independent evidence.
        support=[]
        for row in rows:
            if not self.records.current_support(row['record_id']):continue
            if row['verdict']=='COUNTEREXAMPLE':break
            if row['verdict']=='SUCCESS':
                episode=self.records.read(row['record_id'])['payload']['episode']
                input_digest = digest(episode['case']['data'])
                if input_digest in seen_inputs:continue
                if compare_contents:
                    contents = evaluation_input_key(spec.domain, episode['case']['data'])
                    if contents in seen_contents:
                        continue
                    seen_contents.add(contents)
                seen_inputs.add(input_digest)
                support.append(row['record_id'])
                if len(support)==2:break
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
        checks=self.experiences._method_checks(rule)
        if not all(checks.values()):raise CoreError('STALE_LESSON_EVALUATION')
        rule_data=rule.model_dump(mode='json')
        rule_hash=digest(rule_data)
        with self.store.transaction('world.strategy_revalidated',{'lesson_id':lesson_id,'support_records':support,
                'basis_record_id':basis['record_id'],'checks':checks,'rule_hash':rule_hash,
                'compiler_version':'BOUNDED_OPERATOR_METHOD_V1',
                **({'legacy_event_id':legacy[0]} if legacy else {})}) as tx:
            current=self.store.one('lessons',lesson_id)
            latest=self.store.db.execute('SELECT MAX(seq) FROM events').fetchone()[0]
            if current['revision']!=lesson['revision'] or latest!=review_sequence:
                raise CoreError('STALE_LESSON_EVALUATION')
            parents=(basis['record_id'],*support)
            if not all(self.records.current_support(record_id) for record_id in parents):
                raise CoreError('INDEPENDENT_REVALIDATION_REQUIRED')
            record_id=self.records.create(tx,kind='LESSON',scope=lesson_head['scope'],payload={'rule':rule_data},records=parents)
            tx.update('lessons',lesson_id,state='ACTIVE',revision=lesson['revision']+1,record_id=record_id,
                tested_rule_hash=rule_hash,test_event_id=tx.event_id)
        return self.view(lesson_id)
    def competition(self,domain):
        rows=self.store.db.execute(
            'SELECT l.lesson_id FROM lessons l JOIN continuity_records h ON h.record_id=l.record_id '
            "WHERE l.task_class=? AND l.state IN ('ACTIVE','SUSPENDED') "
            'AND h.scope IN (SELECT value FROM json_each(?)) AND h.privacy_class IN (SELECT value FROM json_each(?)) '
            'ORDER BY l.rowid DESC LIMIT 16', (domain,canonical(self.scopes),canonical(self.privacy)))
        results=[self.view(row['lesson_id']) for row in rows]
        return tuple(sorted(results,key=lambda r:(r['state']=='ACTIVE',r['supports']-2*r['counterexamples']),reverse=True))
