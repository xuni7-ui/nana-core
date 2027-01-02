"""C-selected skill need → bounded existing code lifecycle, one slice at a time."""
import json
import re

from ...contracts import CoreError
from ...storage import canonical,digest,uid
from ..records import RecordService
from ..open_agency.code_skills import CodeSpec,CodeCandidate,CodeSkillService,InputRename,InputField,InputFields,ROW_LABEL,RowMatch,InputPipeline,InputBatch,adapted_parents
from ..open_agency.learning import LearningCase

class TransformCodeProposer:
    """Reference replaceable code proposer, explicitly deterministic not a model."""
    def implement(self,spec,diagnostic=None):
        if spec.task=='TEXT_CLEAN':
            expr='data.strip().casefold()' if diagnostic else 'data.strip()'
        elif spec.task=='TOKEN_ANALYSIS':
            expr="{'tokens': sorted(data.casefold().split()), 'count': len(data.split())}" if diagnostic else "{'tokens': sorted(data.split()), 'count': len(data.split())}"
        else:raise CoreError('REFERENCE_SKILL_TASK_UNAVAILABLE')
        return CodeCandidate(source='def transform(data):\n    return '+expr+'\n')

def default_skill_specs():
    return {
        'TEXT_CLEAN':(CodeSpec(name='text-clean',revision=1,purpose='Normalize surrounding whitespace and case',task='TEXT_CLEAN',skill_kind='BOUNDED_DATA'),(LearningCase(case_id='clean-a',context='captions',data=' Hello ',expected='hello'),LearningCase(case_id='clean-b',context='notes',data='\tWORLD\n',expected='world'))),
        'TOKEN_ANALYSIS':(CodeSpec(name='token-analysis',revision=1,purpose='Compose normalization, ordering and token-count analysis',task='TOKEN_ANALYSIS',skill_kind='BOUNDED_ANALYSIS_WORKFLOW'),(LearningCase(case_id='analysis-a',context='captions',data='Zulu alpha',expected={'tokens':['alpha','zulu'],'count':2}),LearningCase(case_id='analysis-b',context='notes',data='B A A',expected={'tokens':['a','a','b'],'count':3})))
    }

def _source_task(source_id):
    return 'SOURCE_' + digest(source_id)[:48].upper()


def _problem_text(text):
    """Only the approved request may describe a tool, never routing metadata."""
    try:
        body = json.loads(text)
    except ValueError:
        return text
    except RecursionError:
        return None
    return body.get('problem') if isinstance(body, dict) else body


def _problem_terms(problem):
    if not isinstance(problem, str):
        return set()
    words = set(re.findall(r'[^\W_]{2,}', problem.casefold()))
    for run in re.findall(r'[\u3400-\u9fff]{2,}', problem):
        words.update(run[i:i+2] for i in range(len(run)-1))
    return words


class SelfExtensionWork:
    def __init__(self,runtime,*,specs=None,proposer=None,publish_opportunity=True,test_slice_size=None):
        self.runtime,self.store=runtime,runtime.store;self.records=RecordService(self.store)
        self.codes=CodeSkillService(self.store,runtime.authority);self.specs=dict(specs) if specs is not None else default_skill_specs();self.proposer=proposer or TransformCodeProposer();self.cognition=None;self.publish_opportunity=publish_opportunity;self.test_slice_size=test_slice_size

        # Local proof cursors only. A historical job can never authorize
        # a different use of its implementation in a new execution realm.
        self._transfers = {}

    def _transfer_key(self, work, rid):
        # Monitoring may advance the record without changing the implementation.
        target = self.store.one('continuity_records', rid)['target_id']
        return work['task'], target, work['oracle_digest']

    def _restore_transfers(self, rid, authority):
        try:
            self.codes.require_current(rid)
        except CoreError as exc:
            if exc.code == 'CURRENT_REALM_REVIEW_REQUIRED':
                return  # The original problem has not been rebound yet.
            raise
        for body, current in self._reviewed():
            if current != rid or not body.get('reused_skill') or body['task'] not in self.specs:
                continue
            key = self._transfer_key(body, rid)
            cases = self.specs[body['task']][1]
            if (self._transfers.get(key) == len(cases)
                    or body['oracle_digest'] != digest([c.model_dump(mode='json') for c in cases])):
                continue
            if all(self.codes.check_transfer(rid, c, authority=authority)['passed'] for c in cases):
                self._transfers[key] = len(cases)

    def _waiting_problem(self, task):
        row = self.store.db.execute(
            "SELECT j.record_id FROM jobs j JOIN continuity_records r ON j.record_id=r.record_id "
            "WHERE j.work_kind='CODE_DEVELOPMENT' AND j.state='WAITING' "
            "AND r.target_id=? AND r.lifecycle='ACTIVE'", (task,)).fetchone()
        if row and self.records.current_support(row[0], read_payload=False):
            return self.records.read(row[0])['payload']

    def restore_problems(self, contracts, *, authority):
        """Recheck source tools and rebind unfinished work from original host cases.

        Restore original programs before their adapters and a reviewed
        pipeline before its batch. Transfer cases cannot enable a program.
        """
        if authority is not self.runtime.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        if (type(contracts) is not dict or not 1 <= len(contracts) <= 16
                or any(type(key) is not str or not key for key in contracts)):
            raise CoreError('SKILL_TEST_BOUND')
        ordered = []
        for source_id, cases in contracts.items():
            task = _source_task(source_id)
            for body, rid in self._reviewed(task):
                if body.get('problem_source') != source_id:
                    raise CoreError('SKILL_POLICY_CHANGED')
                program = self.records.read(rid)['payload']
                priority = 2 if 'input_batch' in program else int(bool(adapted_parents(program)))
                if body.get('reused_skill'):
                    priority = 3
                ordered.append((priority, source_id, cases))
                break
            else:
                # Rebind last. Only slice() can resume a pending review,
                # including checking its parents and repeating local tests.
                if self._waiting_problem(task):
                    ordered.append((4, source_id, cases))
        for _, source_id, cases in sorted(ordered, key=lambda item: item[0]):
            self.bind_problem(source_id, cases, authority=authority)
        requested = {_source_task(source_id) for source_id in contracts}
        return tuple((task, rid) for task, rid in self.active() if task in requested)

    def bind_problem(self, source_id, cases, *, authority):
        """Host supplies the independent oracle, never the implementation or a grant."""
        if authority is not self.runtime.authority:
            raise CoreError('UNAUTHENTICATED_OPERATOR')
        source = self.records.memory.read(source_id)
        if (source['entity_id'] != self.runtime.config.entity_id or source['scope'] not in self.runtime.config.scopes
                or source['privacy_class'] not in self.runtime.config.privacy_classes
                or source['privacy_class'] not in {'PUBLIC', 'PROJECT'}):
            raise CoreError('WORLD_OBSERVATION_DENIED')
        if not 2 <= len(cases) <= 16 or any(type(c) is not LearningCase for c in cases):
            raise CoreError('SKILL_TEST_BOUND')
        if len({digest(c.data) for c in cases}) != len(cases):
            raise CoreError('SKILL_INDEPENDENT_CASES_REQUIRED')
        # A source may describe any bounded local transform. The model's label
        # cannot select a different source, supply the tests or change the realm.
        task = _source_task(source_id)
        spec = CodeSpec(name='source-' + digest(source_id)[:24], task=task, revision=1,
                        purpose='Implement the transformation requested in the cited observation as def transform(data).')
        cases = tuple(LearningCase.model_validate_json(c.model_dump_json()) for c in cases)
        waiting = self._waiting_problem(task)
        if waiting and (waiting.get('problem_source') != source_id or waiting.get('task') != task
                        or waiting.get('oracle_digest') != digest([c.model_dump(mode='json') for c in cases])):
            # An incorrect rebind must not consume the cursor or cause
            # the scheduler to park the original job as a policy change.
            self.specs.pop(task, None)
            raise CoreError('SKILL_POLICY_CHANGED')
        # A completed job attests an earlier realm only. The host must supply
        # the original independent cases again, never the candidate's answers.
        implementations = set()
        for body, rid in self._reviewed(task):
            implementations.add(rid)
            if (body.get('problem_source') != source_id
                    or body.get('oracle_digest') != digest([c.model_dump(mode='json') for c in cases])):
                if body.get('reused_skill'):
                    self.specs.pop(task, None)
                    self._transfers.pop(self._transfer_key(body, rid), None)
                else:
                    self.codes.disable_in_realm(rid, authority=authority)
                    target = self.store.one('continuity_records', rid)['target_id']
                    self._transfers = {k: n for k, n in self._transfers.items() if k[1] != target}
                raise CoreError('SKILL_POLICY_CHANGED')
            if body.get('reused_skill'):
                # A transfer contract never enables the original implementation.
                # Its own source still needs independent review in this realm.
                continue
            try:
                self.codes.require_current(rid)
            except CoreError as exc:
                if exc.code != 'CURRENT_REALM_REVIEW_REQUIRED':
                    raise
                self.codes.revalidate(rid, cases, authority=authority)
        self.specs[task] = spec, cases
        for rid in implementations:
            self._restore_transfers(rid, authority)
        return task

    def select_concern(self, cycle, idea):
        if cycle.intention.behavior != 'SEEK_CAPABILITY':
            return None
        label = idea['skill_task']
        # A cited problem has its own evaluator. A familiar label from the
        # interpreter must not silently substitute an easier test population.
        matches = [(mid, _source_task(mid)) for mid in dict.fromkeys(idea['source_memory_ids'])]
        matches = [(mid, task) for mid, task in matches if task in self.specs]
        job = None
        if len(matches) == 1 and self.cognition:
            mid, task = matches[0]
            job = self.select(cycle, task, source_id=mid)
        elif not matches and label in self.specs and not label.startswith('SOURCE_'):
            job = self.select(cycle, label)
        if job is None:
            # Ambiguous needs and already handled tasks have no work to dispatch.
            pending = self.store.one('subject_intentions', cycle.intention_id)
            if pending and pending['state'] == 'PENDING':
                self.runtime.subject.transition_intention(cycle.intention_id, expected_revision=pending['revision'],
                                                          state='DEFERRED')
        return job

    def select(self,cycle,task,*,source_id=None):
        if task not in self.specs or not cycle.evaluation or cycle.evaluation.normative!='ENDORSED' or cycle.intention.behavior!='SEEK_CAPABILITY':raise CoreError('SUBJECT_SKILL_NEED_REQUIRED')
        contract = {}
        if task.startswith('SOURCE_'):
            event = self.store.one('subject_events', cycle.event_id)
            inputs = self.records.read(event['record_id'])['payload']['input']['source_memory_ids']
            cited = self.store.db.execute(
                "SELECT 1 FROM memory_dependencies WHERE parent_kind='MEMORY' AND parent_id=? "
                "AND memory_id IN (SELECT value FROM json_each(?))", (source_id, canonical(inputs))).fetchone()
            if not cited or task != _source_task(source_id):
                raise CoreError('SKILL_COGNITION_SOURCE_MISMATCH')
            contract = dict(problem_source=source_id, oracle_digest=digest([c.model_dump(mode='json') for c in self.specs[task][1]]))
        key='world-skill:'+digest([cycle.record_id,task]);old=self.store.db.execute('SELECT job_id FROM jobs WHERE occurrence_key=?',(key,)).fetchone()
        if old:return old[0]
        # Completed source problem must not regenerate on a timer.
        if self.store.db.execute("SELECT 1 FROM jobs j JOIN continuity_records r ON j.record_id=r.record_id WHERE j.work_kind='CODE_DEVELOPMENT' AND r.target_id=?",(task,)).fetchone():return None
        now=self.store.clock.utc_now_us();wid=uid()
        with self.store.transaction('world.skill_need_selected',{'work_id':wid}) as tx:
            rid=self.records.create(tx,kind='SKILL_PROPOSAL',scope=self.records.read(cycle.record_id)['scope'],payload={'cycle_id':cycle.cycle_id,'source_program_id':cycle.proposed_program_id,'task':task,'stage':'GENERATE','candidate_record_id':None,'diagnostic':None,**contract},records=(cycle.record_id,),memories=(source_id,) if source_id else (),target_id=task)
            i=self.store.one('subject_intentions',cycle.intention_id)
            if i and i['state']=='PENDING':tx.update('subject_intentions',i['intention_id'],state='COMPLETED',revision=i['revision']+1)
            if cycle.goal_candidate_id:tx.update('subject_goal_candidates',cycle.goal_candidate_id,state='ADOPTED')
            tx.put('jobs',{'job_id':wid,'occurrence_key':key,'due_at_us':now,'state':'WAITING','body_json':'{}','work_kind':'CODE_DEVELOPMENT','record_id':rid,'revision':1,'cursor':0,'owner_epoch':None,'updated_at_us':now})
        return wid
    def _reuse_candidate(self, source, cases, excluded):
        """One already reviewed pure transform with a matching input shape.
        Shape only selects a trial. The new task's independent cases decide.
        """
        def shape(data):
            # JSON timestamps may be integral or fractional. Booleans
            # remain distinct and the actual values are never coerced.
            return ({key: float if type(value) in (int, float) else type(value) for key, value in data.items()}
                    if type(data) is dict else type(data))

        first = shape(cases[0].data)
        uniform = all(shape(case.data) == first for case in cases)
        if not uniform and not all(type(case.data) is dict for case in cases):
            return None
        request = self.records.memory.metadata(source)
        inputs = {digest(c.data) for c in cases}
        adapter = None
        problem = _problem_text(self.records.memory.read(source)['text'])
        # Rank on the entire approved request, including the predicate.
        # Only path discovery below needs the predicate removed.
        wanted = _problem_terms(problem)
        # Take the predicate only from the approved request. Never infer a
        # filter, field name or literal from a hidden oracle or its output.
        where = outer_where = outer_and = item_and = None
        condition = r'(?:\bwhere\b|筛选(?=\s))'
        if isinstance(problem, str) and re.search(condition, problem, re.I):
            label = rf'"{ROW_LABEL}"'
            scalar = rf'(?:{label}|0|[1-9][0-9]{{0,8}})'
            equality = rf'([\w.]+)(\s*==\s*{scalar}|\s+in\s+\[\s*{label}(?:\s*,\s*{label}){{1,3}}\s*\])'
            extra = rf'(?:\s+(?:and|且)\s+{equality})?'
            match = re.search(rf'{condition}\s+{equality}{extra}{extra}{extra}\s*[.。]?\s*$', problem, re.I)
            if not match or re.search(condition, problem[:match.start()], re.I):
                return None
            def predicate(field, expression):
                values = tuple(re.findall(rf'"({ROW_LABEL})"', expression))
                if not values:
                    return RowMatch(field=field, equals=int(expression.split('==')[1]))
                if len(set(values)) != len(values):
                    raise ValueError
                return RowMatch(field=field, equals=values[0] if len(values) == 1 else values)

            try:
                where = predicate(match[1], match[2])
                if match[3]:
                    outer_where = predicate(match[3], match[4])
                if match[5]:
                    item_and = predicate(match[5], match[6])
                if match[7]:
                    outer_and = predicate(match[7], match[8])
            except ValueError:
                return None
            problem = problem[:match.start()].rstrip().removesuffix('，')
        # Explicit per-item columns are separate from the report path
        # and the predicate. Never infer them from tests or parent code.
        item_fields = item_names = ()
        keep = r'(?:\bkeep only\b|仅取)'
        if isinstance(problem, str) and re.search(keep, problem, re.I):
            column_spec = r'(?:row\.\w+\s+as\s+\w+|\w+(?:\s+as\s+\w+)?)'
            match = re.search(rf'{keep}\s+({column_spec}(?:\s*[,，]\s*{column_spec})*)[.。]?$', problem, re.I)
            if not match or re.search(keep, problem[:match.start()], re.I):
                return None
            columns = [part.split() for part in re.split(r'[,，]', match[1])]
            item_fields = tuple(part[0] for part in columns)
            item_names = tuple(part[-1] for part in columns)
            if (len(columns) > 8 or len(set(item_fields)) != len(columns) or len(set(item_names)) != len(columns)
                    or all(key.startswith('row.') for key in item_fields)
                    or not all(InputField.valid_path(key) for key in (*item_fields, *item_names))):
                return None
            if item_names == item_fields:
                item_names = ()  # Preserve the original projection and its review digest.
            problem = problem[:match.start()].rstrip()
        # A named path never authorizes a similarly named sibling or its
        # top-level leaf. Do not infer paths from hidden input examples.
        names = set(re.findall(r'[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*', problem)) if isinstance(problem, str) else set()

        def values_at(examples, name):
            values = [case.data for case in examples]
            for key in name.split('.'):
                if not all(type(v) is dict and key in v for v in values):
                    return None
                values = [v[key] for v in values]
            return values

        def projections(expected_shape):
            for name in names:
                if not InputField.valid_path(name):
                    continue
                values = values_at(cases, name)
                if values and all(shape(v) == expected_shape for v in values):
                    yield name, values

        def scalar_kind(values):
            kinds = {float if type(v) in (int, float) else type(v) for v in values}
            return next(iter(kinds)) if len(kinds) == 1 and kinds <= {float, str, bool} else None

        def pipeline_kind(groups, *, nullable=False):
            # Match a homogeneous list of scalars or flat records. Neither
            # field order nor numeric representation changes a record's
            # shape, but a missing, nested or differently typed field does.
            values = [value for group in groups for value in group]
            if not values or type(values[0]) is not dict:
                return scalar_kind(values)
            fields = shape(values[0])
            if not fields or any(type(row) is not dict or row.keys() != fields.keys() for row in values):
                return None
            # Require exactly the same observed nullability on both
            # sides of an explicit projection. A missing key, an all-null
            # column or mixed concrete types cannot establish a match.
            signature = []
            for key in sorted(fields):
                column = [row[key] for row in values]
                has_null = any(v is None for v in column)
                kind = scalar_kind(v for v in column if v is not None)
                if not kind or (has_null and not nullable):
                    return None
                signature.append((key, kind, has_null))
            return tuple(signature)

        def independent(values, previous):
            projected = {digest(v) for v in values}
            return len(projected) == len(cases) and not any(digest(c.data) in projected for c in previous)

        # Several named paths can jointly supply a flat object. Bind by
        # the original top-level names, never by value order or test answers.
        nested = sorted(n for n in names if '.' in n and type(first) is dict
                        and any(n.split('.')[0] in c.data for c in cases))
        projected = None
        if len(nested) > 1:
            roots = [n.split('.')[0] for n in nested]
            if (where or len(set(roots)) != len(roots) or len(roots) > 8
                    or not all(InputField.valid_path(n) for n in nested)):
                return None

            def flatten(examples):
                columns = [values_at(examples, n) for n in nested]
                if not all(values and scalar_kind(values) for values in columns):
                    return None
                return [dict(zip(roots, row)) for row in zip(*columns)]

            projected = flatten(cases)
            if not projected or len({digest(v) for v in projected}) != len(cases):
                return None

        # Keyed reports have different row IDs on every run. Match the
        # requested path inside the rows, never copy their IDs into code.
        keyed = type(first) is dict and all(
            not any(name.split('.', 1)[0] in case.data for name in names) for case in cases)

        def rows(data):
            return [data[key] for key in sorted(data)] if keyed else data

        table = ((keyed or (first is list and uniform))
                 and all(case.data and all(type(row) is dict for row in rows(case.data)) for case in cases))
        each = 'values' if keyed else True
        flatten_word = r'(?:\bflatten\b|跨(?:报告|记录|行)合并)'
        flatten_requested = isinstance(problem, str) and re.search(flatten_word, problem, re.I)
        per_row = (table and first is list and not flatten_requested
                   and re.search(r'\bfor each (?:row|report|record)\b|每(?:份报告|条记录|一行)', problem, re.I))
        if item_fields and not (per_row or flatten_requested):
            return None
        if outer_where and not (flatten_requested or per_row):
            return None
        column = column_kind = item_field = row_filter = None
        if table:
            # Use only a path explicitly named in the problem. Missing
            # parents must not fall back to a similarly named leaf.
            roots = {key for case in cases for row in rows(case.data) for key in row}
            # An explicitly selected child column can also be a report
            # key. Mentions in the task description do not add another
            # input path to a terminal flatten directive.
            fields = [name for name in names if name.split('.', 1)[0] in roots]
            if flatten_requested and item_fields and len(fields) > 1:
                fields = [name for name in fields if name not in item_fields]
            elif per_row and item_fields and len(fields) > 1:
                # A report and its entries can both carry e.g. a name.
                # Only an explicit terminal path resolves this collision.
                directive = re.search(r'(?:^|[.?!] +|[。？！] *)(?:for each (?:row|report|record)|'
                                      r'每(?:份报告|条记录|一行))\s+([\w.]+?)[.。]?$', problem, re.I)
                if directive and directive[1] in fields and set(fields) - set(item_fields) <= {directive[1]}:
                    fields = [directive[1]]
            if len(fields) == 1:
                column, = fields

                missing = object()

                def project(row, field, default=None):
                    for key in field.split('.'):
                        if type(row) is not dict or key not in row:
                            return default
                        row = row[key]
                    return row

                if outer_where:
                    # Bind the report and its elements independently. Never
                    # drop a conjunct or use a sibling path as a fallback.
                    criteria = [m for m in (where, outer_where, item_and, outer_and) if m]
                    inner = [m for m in criteria if m.item_field(column)]
                    outer = [m for m in criteria if not m.item_field(column)]
                    if (not inner or len(outer) > 2 or len(inner) > 2
                            or len({m.field for m in criteria}) != len(criteria)):
                        return None
                    where = inner[0]
                    item_and = inner[1] if len(inner) == 2 else None
                    outer_where = outer[0] if outer else None
                    outer_and = outer[1] if len(outer) == 2 else None
                if where and (flatten_requested or per_row):
                    item_field = where.item_field(column)
                row_filter = outer_where if item_field else where

                def filtered_rows(data):
                    return (row for row in rows(data)
                            if (not row_filter or project(row, row_filter.field) in row_filter.choices)
                            and (not outer_and or project(row, outer_and.field) in outer_and.choices))

                def project_rows(data):
                    return [project(row, column) for row in filtered_rows(data)]

                vectors = [project_rows(case.data) for case in cases]
                column_kind = scalar_kind(v for vector in vectors for v in vector)
                if per_row and row_filter and not item_field:
                    if column_kind:
                        per_row = False
                    else:
                        # Select reports before mapping their complete arrays.
                        # No element predicate was requested.
                        outer_where, where = row_filter, None

        if where and not column:
            return None
        if row_filter:
            # A per-report map can exclude every report in one snapshot.
            # Preserve that case for execution, but not as positive evidence.
            allow_excluded = per_row and item_field and outer_where
            if (not column_kind and not (flatten_requested or per_row)) or (not allow_excluded and not all(vectors)):
                return None
            # A trial without a negative row cannot distinguish filtering
            # from an unrestricted projection.
            labels = [project(row, row_filter.field, missing) for case in cases for row in rows(case.data)]
            # The isolated expression indexes the field and compares it to
            # typed literal. JSON null is unequal, a missing key fails.
            if (not all(label is None or type(label) is type(row_filter.choices[0]) for label in labels)
                    or all(label in row_filter.choices for label in labels)
                    or not set(row_filter.choices).issubset(labels)):
                return None

        def distinguishes(items, filters):
            # Each condition must matter while the other holds. Check all
            # alternatives within the intersection, never across rows.
            matched = [set(), set()]
            negative = set()
            for item in items:
                values = [project(item, path, missing) for path, _ in filters]
                if any(v is not None and type(v) is not type(choices[0])
                       for v, (_, choices) in zip(values, filters)):
                    return False
                absent = [i for i, (_, choices) in enumerate(filters) if values[i] not in choices]
                if len(absent) == 1:
                    negative.add(absent[0])
                elif not absent:
                    for seen, value in zip(matched, values):
                        seen.add(value)
            return len(negative) == 2 and all(set(f[1]) == seen for f, seen in zip(filters, matched))

        if outer_and:
            filters = ((outer_where.field, outer_where.choices), (outer_and.field, outer_and.choices))
            if not distinguishes((row for case in cases for row in rows(case.data)), filters):
                return None
        if item_and:
            filters = ((item_field, where.choices), (item_and.item_field(column), item_and.choices))
            groups = [group for vector in vectors for group in vector]
            if not all(type(g) is list for g in groups) or not distinguishes(
                    (item for group in groups for item in group), filters):
                return None
        elif item_field and len(where.choices) > 1:
            # Each requested alternative must occur in the independent inputs.
            observed = {value for vector in vectors for group in vector if type(group) is list
                        for item in group if type(value := project(item, item_field)) is str}
            if not set(where.choices).issubset(observed):
                return None

        def selected_groups(data):
            # Check independence on exactly what the parent will see,
            # regardless of whether it receives one list or many.
            result = []
            for row in filtered_rows(data):
                group = project(row, column)
                if type(group) is not list:
                    return None
                if item_field:
                    for match in (where, item_and):
                        if not match:
                            continue
                        path = match.item_field(column)
                        labels = [project(item, path, missing) for item in group]
                        if not all(label is None or type(label) is type(match.choices[0]) for label in labels):
                            return None
                        group = [item for item, label in zip(group, labels) if label in match.choices]
                if item_fields:
                    # Bind each explicit row field to this item's own
                    # report, even if the child has an identically named key.
                    if not all(type(item) is dict for item in group):
                        return None
                    columns = tuple(zip(item_fields, item_names or item_fields, strict=True))
                    try:
                        group = [{name: row[key[4:]] if key.startswith('row.') else item[key]
                                  for key, name in columns} for item in group]
                    except KeyError:
                        return None
                result.append(group)
            return result

        # Concatenate explicitly requested arrays before applying a reviewed
        # list transform. Do not infer the path from a successful test output.
        flatten_path = None
        if flatten_requested:
            directive = re.search(r'(?:^|[.?!]\s+|[。？！]\s*)(?:flatten ([\w.]+) across (?:reports|records|rows)'
                                  r'|跨(?:报告|记录|行)合并\s+([\w.]+?))[.。]?$', problem.rstrip(), re.I)
            if (not directive or first is not list or column != (directive[1] or directive[2])
                    or len(re.findall(flatten_word, problem, re.I)) != 1
                    or not InputField.valid_path(column)):
                return None
            flatten_path = column

            def combined(examples):
                result = []
                for case in examples:
                    if type(case.data) is not list:
                        return None
                    groups = selected_groups(case.data)
                    if not groups or not any(groups):
                        return None
                    result.append([item for group in groups for item in group])
                return result

            joined = combined(cases)
            if (not joined or not any(len(c.data) > 1 for c in cases)
                    or len({digest(v) for v in joined}) != len(cases)):
                return None
            if item_field and all(len(items) == sum(map(len, groups))
                                  for items, groups in zip(joined, vectors)):
                return None  # No negative element to establish that filtering matters.
            item_shape = shape(joined[0][0])
            if any(shape(item) != item_shape for items in joined for item in items):
                return None

        arrays = None
        if item_fields and not flatten_path and (not per_row or column_kind or not column):
            return None
        if per_row and (item_field or item_fields):
            selected = [selected_groups(case.data) for case in cases]
            # A completed report may contain only rejected items. Keep it
            # as a checked negative, never as one of the two positive inputs.
            # Missing columns and empty source arrays cannot supply that proof.
            if (any(groups is None for groups in selected) or sum(any(groups) for groups in selected) < 2
                    or any(before and not any(after) and (not item_field or not any(before))
                           for before, after in zip(vectors, selected))
                    or (item_field and not any(len(before) != len(after)
                        for old, new in zip(vectors, selected) for before, after in zip(old, new)))):
                return None
            vectors = selected
        if per_row and not column_kind:
            # A missing or mixed path must not silently pass the entire
            # list of reports to a transform for a single list of items.
            if not column or not InputField.valid_path(column):
                return None
            groups = [v for vector in vectors for v in vector]
            if not all(type(v) is list for v in groups):
                return None
            arrays = pipeline_kind(groups, nullable=bool(item_fields))
            if not arrays:
                return None
        batch = per_row and (column_kind is str or arrays is not None)
        if batch:
            # Distinct wrapper metadata, regrouping and reordering cannot
            # turn a previously reviewed field into an independent example.
            samples = {digest(v) for vector in vectors for v in vector}
            if len(samples) != sum(map(len, vectors)) or not any(len(vector) > 1 for vector in vectors):
                return None

        # A reviewed text parser can fail a direct transfer because the
        # new need also calls for analysis. A parser must have failed a
        # direct trial before it can compete as part of a pair.
        parsers, consumers, readers = {}, {}, []
        paths = list(projections(str)) if type(first) is dict and not where else []
        text_path, texts = paths[0] if len(paths) == 1 else (None, None)
        text_inputs = {digest(t) for t in texts} if text_path else inputs if first is str else set()
        def matches_projection(projection):
            return (tuple(projection.get('item_fields', ())) == item_fields
                    and tuple(projection.get('item_names', ())) == item_names
                    and all(projection.get(key) == (match.model_dump(mode="json") if match else None)
                            for key, match in (('where', where), ('outer_where', outer_where),
                                               ('outer_and', outer_and), ('item_and', item_and))))

        seen_pairs = set()
        for job, rid in self._reviewed():
            if not job.get('problem_source') or job.get('reused_skill') or job['task'] not in self.specs:
                continue
            head = self.store.one('continuity_records', rid)
            if head['scope'] != request['scope'] or head['privacy_class'] != request['privacy_class']:
                continue
            _, previous = self.specs[job['task']]
            old = shape(previous[0].data)
            try:
                original = self.codes.require_current(rid)
            except CoreError as exc:
                if exc.code in {'CURRENT_REALM_REVIEW_REQUIRED', 'SKILL_NOT_ACTIVE'}:
                    continue
                raise
            # A changed wrapper cannot make an old trial independent by
            # reconstructing the same two parents after a direct rejection.
            chain = original.get('input_pipeline')
            if chain and text_inputs:
                prior = (values_at(previous, chain['field']) if chain.get('field')
                         else [c.data for c in previous])
                if prior and any(digest(t) in text_inputs for t in prior):
                    seen_pairs.add((chain['preprocess'], chain['parent']))
                    continue
            if not batch and not projected and not flatten_path and any(digest(c.data) in inputs for c in previous):
                continue
            projection = original.get('input_field', {})
            if flatten_path:
                if projection.get('each') == 'flatten' and projection['field'] == flatten_path:
                    if not matches_projection(projection):
                        continue
                    prior = combined(previous)
                    if not prior or {digest(v) for v in prior} & {digest(v) for v in joined}:
                        return None
                    candidate = rid
                elif (not adapted_parents(original) and all(type(c.data) is list and c.data
                        and all(shape(item) == item_shape for item in c.data) for c in previous)):
                    if not independent(joined, previous):
                        return None
                    candidate = InputField(parent=rid, field=flatten_path, each='flatten',
                                           where=where, outer_where=outer_where, outer_and=outer_and, item_and=item_and,
                                           item_fields=item_fields, item_names=item_names)
                else:
                    continue
                if rid not in excluded:
                    readers.append(((candidate, job['problem_source']),))
                continue
            if arrays:
                if projection.get('each') == 'map' and projection['field'] == column:
                    if not matches_projection(projection) or not all(type(c.data) is list for c in previous):
                        continue
                    groups = [selected_groups(c.data) for c in previous]
                    if any(group is None or (not group and not (item_field and outer_where)) for group in groups):
                        continue
                    prior = [v for group in groups for v in group]
                    if not prior or not all(type(v) is list for v in prior) or pipeline_kind(prior, nullable=bool(item_fields)) != arrays:
                        continue
                    if not samples.isdisjoint(map(digest, prior)):
                        return None
                    candidate = rid
                elif (not adapted_parents(original) and all(type(c.data) is list for c in previous)
                      and pipeline_kind([c.data for c in previous], nullable=bool(item_fields)) == arrays):
                    if not samples.isdisjoint(digest(c.data) for c in previous):
                        return None
                    candidate = InputField(parent=rid, field=column, each='map', where=where,
                                           outer_where=outer_where, outer_and=outer_and, item_and=item_and,
                                           item_fields=item_fields, item_names=item_names)
                else:
                    continue
                if rid not in excluded:
                    readers.append(((candidate, job['problem_source']),))
                continue
            if projection.get('each') in ('flatten', 'map'):
                continue
            fields = original.get('input_fields')
            if fields or projected:
                if not projected:
                    continue
                if fields:
                    if fields['paths'] != nested:
                        continue
                    prior = flatten(previous)
                    if not prior or {digest(v) for v in prior} & {digest(v) for v in projected}:
                        return None
                    if rid not in excluded:
                        readers.append(((rid, job['problem_source']),))
                elif not adapted_parents(original) and all(shape(c.data) == shape(projected[0]) for c in previous):
                    if not independent(projected, previous):
                        return None
                    if rid not in excluded:
                        readers.append(((InputFields(parent=rid, paths=tuple(nested)), job['problem_source']),))
                continue
            if batch:
                # A batch cannot requalify against any of the same reports
                # by going back to the single-reader adapter or raw parser.
                if old is str:
                    if not samples.isdisjoint(digest(c.data) for c in previous):
                        return None
                elif original.get('input_batch', {}).get('field') == column:
                    if not samples.isdisjoint(digest(v) for c in previous for v in project_rows(c.data)):
                        return None
                    if rid not in excluded:
                        readers.append(((rid, job['problem_source']),))
                elif original.get('input_pipeline', {}).get('field') == column:
                    prior = values_at(previous, column)
                    if not prior or not samples.isdisjoint(map(digest, prior)):
                        return None
                    if rid not in excluded:
                        readers.append(((InputBatch(parent=rid, field=column), job['problem_source']),))
                continue
            if 'input_batch' in original:
                continue
            # A report may supply a single named text field. Project it
            # before the parser, keeping the same two original parents.
            if (text_path or (uniform and first is str)) and not where and not adapted_parents(original):
                if text_path and old is str:
                    if not all(type(c.data) is str for c in previous) or not independent(texts, previous):
                        continue
                    if rid not in excluded:
                        readers.append(((InputField(parent=rid, field=text_path), job['problem_source']),))
                        continue
                if rid in excluded and all(type(c.data) is str and type(c.expected) is list
                                           and c.expected for c in previous):
                    kind = pipeline_kind(c.expected for c in previous)
                    if kind:
                        parsers.setdefault(kind, []).append((rid, job['problem_source']))
                if rid not in excluded and all(type(c.data) is list and c.data for c in previous):
                    kind = pipeline_kind(c.data for c in previous)
                    if kind:
                        consumers.setdefault(kind, []).append((rid, job['problem_source']))
            if rid in excluded:
                continue
            if table and old is list and all(type(c.data) is list and c.data for c in previous):
                # A vector and a table are both JSON lists. Keep looking for
                # an exact table tool before adapting a scalar transform.
                kind = scalar_kind(v for c in previous for v in c.data)
                if kind:
                    if (column and column_kind is kind and not adapter and not adapted_parents(original)
                            and independent(vectors, previous)):
                        try:
                            adapter = InputField(parent=rid, field=column, each=each, where=where)
                        except ValueError:
                            continue
                    continue
            # A prior column adapter already has a fixed projection.
            # Check the row container and path even if IDs happen to match.
            projection = original.get('input_field')
            if projection and projection.get('each'):
                if (not column_kind or projection['each'] != each or projection['field'] != column
                        or projection.get('where') != (where.model_dump(mode="json") if where else None)):
                    continue
                old_vectors = [project_rows(c.data) for c in previous]
                if (scalar_kind(v for vector in old_vectors for v in vector) is not column_kind
                        or not independent(vectors, previous)
                        or {digest(v) for v in old_vectors} & {digest(v) for v in vectors}):
                    continue
                return rid
            if where:
                continue
            # Changing wrapper metadata cannot make the same projected
            # report independent or retarget a reader to a sibling field.
            fixed = (projection or original.get('input_pipeline', {})).get('field')
            if fixed:
                old_values = values_at(previous, fixed)
                if not old_values:
                    continue
                selected = list(projections(shape(old_values[0])))
                if len(selected) != 1 or selected[0][0] != fixed:
                    continue
                values = selected[0][1]
                if (len({digest(v) for v in values}) != len(cases)
                        or {digest(v) for v in old_values} & {digest(v) for v in values}):
                    continue
            if uniform and old == first:
                if first is str:
                    readers.append(((rid, job['problem_source']),))
                    continue
                return rid
            if (adapter or adapted_parents(original) or type(first) is not dict
                    or any(shape(c.data) != old for c in previous)):
                continue
            # Prefer exact reuse. For a wrapped input, project only a single
            # unambiguous field named by the request, never an oracle-only key.
            fields = list(projections(old))
            if len(fields) == 1:
                projection, values = fields[0]
                if independent(values, previous):
                    adapter = InputField(parent=rid, field=projection)
                    continue
            # Only projection discards optional wrapper metadata. A rename
            # still passes the rest of the object to the parent unchanged.
            if (not uniform or type(old) is not dict
                    or len(old.keys() - first.keys()) != 1 or len(first.keys() - old.keys()) != 1
                    or any(old[key] != first[key] for key in old.keys() & first.keys())):
                continue
            missing, = old.keys() - first.keys()
            added, = first.keys() - old.keys()
            if old[missing] != first[added]:
                continue
            # The reader's field name must be present in the approved
            # problem. Do not copy an oracle-only label into generated code.
            if added not in names:
                continue
            # A field rename alone cannot make an old test an unseen case.
            normalized = {digest({missing if k == added else k: v for k, v in case.data.items()}) for case in cases}
            if any(digest(c.data) in normalized for c in previous):
                continue
            try:
                adapter = InputRename(parent=rid, old=missing, new=added)
            except ValueError:
                continue
        if adapter:
            return adapter
        pairs = [(parser, consumer) for kind, choices in parsers.items()
                 for parser in choices for consumer in consumers.get(kind, ())
                 if (parser[0], consumer[0]) not in seen_pairs]
        # An unrelated text reader must not crowd out an applicable pair.
        # Prefer direct reuse on ties, then review order. Neither outputs
        # nor test diagnostics enter ranking. Keep the three-trial bound.
        candidates = readers + pairs
        if not candidates:
            return None
        descriptions = {}
        for mid in {mid for candidate in candidates for _, mid in candidate}:
            previous = self.records.memory.metadata(mid)
            if all(previous[k] == request[k] for k in ('entity_id', 'scope', 'privacy_class')):
                text = self.records.memory.read(mid)['text']
                descriptions[mid] = _problem_terms(_problem_text(text))

        def relevance(candidate):
            terms = set().union(*(descriptions[mid] for _, mid in candidate))
            return len(terms & wanted) / max(1, len(terms | wanted))

        choices = [c for c in candidates if all(mid in descriptions for _, mid in c)]
        if not choices:
            return None
        best = max(choices, key=relevance)
        if len(best) == 1:
            return best[0][0]
        parser, consumer = best
        return InputPipeline(preprocess=parser[0], parent=consumer[0], field=text_path)

    def _try_reuse(self, work, source, cases, cycle, spec):
        if work.get('adapter_rejected'):
            # Legacy cursors lack a complete list of attempted parents.
            return False
        trial = work.get('transfer_check')
        if trial is None or trial.get('rejected'):
            # A wrong answer rules out only this tool. Keep the evidence in
            # the existing job chain and bound trials across restarts.
            rejected = work.get('rejected_transfers', [])
            if trial:
                rejected = [*rejected, trial['record_id']]
            if len(rejected) >= 3:
                return False
            rid = self._reuse_candidate(source, cases, rejected)
            if not rid:
                return False
            if rejected:
                work['rejected_transfers'] = rejected
            if isinstance(rid, (InputRename, InputField, InputFields, InputPipeline, InputBatch)):
                try:
                    adapted = self.codes.propose(cycle, spec, rid)
                except CoreError as exc:
                    if exc.code in {'SKILL_INPUT_RENAME_UNAVAILABLE', 'SKILL_INPUT_FIELD_UNAVAILABLE',
                                    'SKILL_INPUT_PIPELINE_UNAVAILABLE', 'SKILL_SOURCE_BOUND'}:
                        # Matching input shapes do not guarantee the source
                        # uses this key. Count only this parent as exhausted.
                        work['transfer_check'] = {
                            'record_id': rid.parent, 'rejected': True, 'reason': exc.code}
                        return True
                    raise
                work.pop('transfer_check', None)  # previous miss is in rejected_transfers
                work.update(stage='TEST', candidate_record_id=adapted, adapted_from=rid.parent)
                return True
            trial = work['transfer_check'] = {'record_id': rid, 'cases': []}
        rid = trial['record_id']
        checked = trial['cases']
        key = self._transfer_key(work, rid)
        start = min(len(checked), self._transfers.get(key, 0))
        for index in range(start, min(len(cases), start + (self.test_slice_size or len(cases)))):
            result = self.codes.check_transfer(rid, cases[index], authority=self.runtime.authority)
            if index == len(checked):
                checked.append(result)
            elif not result['passed']:
                trial['replay_failure'] = result
            if not result['passed']:
                # This is evidence about applicability, not a counterexample
                # to the original task. Keep the original method available.
                trial['rejected'] = True
                return True
            self._transfers[key] = index + 1
        if self._transfers.get(key) == len(cases):
            work.update(stage='ACTIVE', candidate_record_id=rid, reused_skill=True)
        return True

    @staticmethod
    def _reject_adapter(work, reason):
        # Both retirement and failed tests count against the same three
        # transfer attempts. Keep the candidate only in the local history.
        work.update(stage='GENERATE', transfer_check={
            'record_id': work.pop('adapted_from'), 'rejected': True,
            'rejected_adapter': work['candidate_record_id'], 'reason': reason,
        }, candidate_record_id=None)

    def _ready_job(self):
        # At most one job per bound task. A partially reviewed transfer
        # needs both contracts in this realm. Do not consume its cursor or
        # let host binding order block independent work.
        rows = self.store.db.execute(
            "SELECT j.* FROM jobs j JOIN continuity_records r ON j.record_id=r.record_id "
            "WHERE j.work_kind='CODE_DEVELOPMENT' AND j.state='WAITING' "
            "AND r.target_id IN (SELECT value FROM json_each(?)) ORDER BY j.due_at_us,j.rowid",
            (canonical(tuple(self.specs)),))
        for row in rows:
            head = self.records.read(row['record_id'])
            if not self.records.current_support(row['record_id']):
                return row, None
            work = head['payload']
            if work.get('adapted_from'):
                try:
                    candidate = self.records.read(work['candidate_record_id'], include_history=True)
                    self.codes.require_parents(candidate['payload'])
                except CoreError as exc:
                    if exc.code == 'CURRENT_REALM_REVIEW_REQUIRED':
                        continue
                    if exc.code != 'SKILL_NOT_ACTIVE':
                        raise
                    # A retired dependency invalidates the adapter, not the
                    # separately supported need. Commit the miss before any
                    # further discovery, without testing or sharing its code.
                    return row, {**head, 'payload': {**work, 'stage': 'DISCARD_ADAPTER'}}
            trial = work.get('transfer_check')
            if work['stage'] == 'GENERATE' and trial and not trial.get('rejected'):
                rid = trial['record_id']
                previous = self.store.one('continuity_records', rid)
                if (not previous or previous['lifecycle'] != 'ACTIVE'
                        or not self.records.current_support(rid)):
                    # The independent need survives, but no further credit
                    # or invocation can flow from a retired implementation.
                    trial.update(rejected=True, reason='TRANSFER_SOURCE_RETIRED')
                else:
                    try:
                        self.codes.require_current(rid)
                    except CoreError as exc:
                        if exc.code == 'CURRENT_REALM_REVIEW_REQUIRED':
                            continue
                        if exc.code != 'SKILL_NOT_ACTIVE':
                            raise
                        trial.update(rejected=True, reason=exc.code)
            return row, head

    def slice(self):
        selected = self._ready_job()
        if not selected:
            return None
        row, head = selected
        if head is None:
            return self._park(row,'CANCELLED','SOURCE_RETIRED')
        b=dict(head['payload'])
        if b['task']!=head['target_id']:return self._park(row,'BLOCKED','SKILL_POLICY_CHANGED')
        spec,cases=self.specs[b['task']];cycle_row=self.store.one('subject_cycles',b['cycle_id']);cycle=self.runtime.subject.result(cycle_row)
        source = b.get('problem_source')
        if source and (not self.cognition or digest([c.model_dump(mode='json') for c in cases]) != b['oracle_digest']):
            return self._park(row,'BLOCKED','SKILL_POLICY_CHANGED')
        stage=b['stage']
        try:
            # A crash between candidate revision and job cursor commit may leave
            # the exact candidate superseded. Resolve only its own current chain.
            if b['candidate_record_id']:
                old=self.store.one('continuity_records',b['candidate_record_id'])
                if old and old['lifecycle']=='SUPERSEDED':
                    current=self.store.db.execute("SELECT record_id FROM continuity_records WHERE record_kind='CODE_SKILL' AND target_id=? AND lifecycle='ACTIVE' ORDER BY rowid DESC LIMIT 1",(old['target_id'],)).fetchone()
                    if current:b['candidate_record_id']=current[0]

            if stage == 'DISCARD_ADAPTER' and source:
                self._reject_adapter(b, 'TRANSFER_SOURCE_RETIRED')
            elif stage == 'GENERATE' and source and self._try_reuse(b, source, cases, cycle, spec):
                stage = 'ADAPT_INPUT' if b.get('adapted_from') else 'CHECK_TRANSFER'
            elif stage in {'GENERATE','REPAIR'}:
                if stage=='REPAIR':spec=spec.model_copy(update={'revision':2})
                proposer=self.proposer
                if self.cognition:
                    from .ports import CognitionCodeProposer,bounded_sources
                    refs = (source,) if source else bounded_sources(self.cognition,self.records.support(cycle.record_id))
                    repair = b['candidate_record_id'] if source and stage == 'REPAIR' else None
                    proposer=CognitionCodeProposer(self.cognition, refs, repair_record_id=repair)
                try:
                    b['candidate_record_id']=self.codes.propose(cycle,spec,proposer,diagnostic=b['diagnostic'])
                except CoreError as exc:
                    # Only known pre-execution failures may use the one repair
                    # turn. Never forward unvalidated code or independent cases.
                    hints = {
                        'SKILL_SYNTAX_REJECTED': 'Regenerate valid Python from the cited problem.',
                        'SKILL_QUANTIFIER_REJECTED': 'Replace all or any with a count of violations equal to zero or a count of matches greater than zero. Use sum over a comprehension.',
                        'SKILL_ITERATION_REJECTED': 'Replace zip or range with enumerate on an input list and indexed access.',
                        'SKILL_FLOOR_DIVISION_REJECTED': 'Floor division is unavailable. For small nonnegative indices use int(a / b) with positive b.',
                        'SKILL_MEMBERSHIP_REJECTED': 'Replace membership comparisons with equality checks in a comprehension.',
                        'SKILL_CONTRACT_REJECTED': 'Return only one function def transform(data) with no decorators or defaults.',
                    }
                    if not source or exc.code not in hints or not proposer.last_record_id:
                        raise
                    if stage == 'REPAIR':
                        return self._park(row,'BLOCKED','REPAIR_DID_NOT_PASS')
                    b.update(stage='REPAIR', invalid_proposal=proposer.last_record_id,
                             diagnostic=f'{exc.code}. {hints[exc.code]}')
                else:
                    b['stage']='TEST'
            elif stage=='TEST':
                tested=self.codes.test(b['candidate_record_id'],cases,max_cases=self.test_slice_size);body=self.records.read(tested)['payload'];b['candidate_record_id']=tested
                if body['state']=='TESTING':b['stage']='TEST'
                elif body['state']=='REJECTED' and b.get('adapted_from'):
                    # Keep the rejected branch in history, out of the fresh
                    # provider request. A different contract need not invalidate the parent.
                    self._reject_adapter(b, 'ADAPTER_TEST_FAILED')
                elif body['state']=='REJECTED':
                    if b['diagnostic']:return self._park(row,'BLOCKED','REPAIR_DID_NOT_PASS')
                    b['diagnostic']='Independent cases failed; preserve contract and repair transformation'
                    errors = {case.get('error') for case in body['tests']['cases']}
                    if 'SKILL_TRANSFORM_NON_JSON' in errors:
                        b['diagnostic']='SKILL_TRANSFORM_NON_JSON: return a concrete finite JSON value, not a generator'
                    elif 'SKILL_TRANSFORM_DATA_ERROR' in errors:
                        b['diagnostic']='SKILL_TRANSFORM_DATA_ERROR: check the input structure and operations against the original contract'
                    b['stage']='REPAIR'
                else:b['stage']='REVIEW'
            elif stage=='REVIEW':
                body=self.records.read(b['candidate_record_id'])['payload']
                if body['state']=='ACTIVE':
                    self.codes.revalidate(b['candidate_record_id'],cases,authority=self.runtime.authority);b['stage']='ACTIVE'
                else:
                    if b['candidate_record_id'] not in self.codes._tested:
                        b['candidate_record_id']=self.codes.test(b['candidate_record_id'],cases,max_cases=self.test_slice_size)
                        body=self.records.read(b['candidate_record_id'])['payload']
                    if body['state']=='TESTING':b['stage']='TEST'
                    else:b['candidate_record_id']=self.codes.review(b['candidate_record_id'],authority=self.runtime.authority,expected_digest=body['source_digest']);b['stage']='ACTIVE'
            else:return self._park(row,'BLOCKED','CURRENT_REALM_REVIEW_REQUIRED')
        except CoreError as exc:return self._park(row,'UNKNOWN',exc.code)
        with self.store.transaction('world.skill_development_slice',{'work_id':row['job_id'],'stage':stage}) as tx:
            proposal = b['candidate_record_id'] or b.get('invalid_proposal')
            parents = (row['record_id'],) + ((proposal,) if proposal else ())
            rid=self.records.create(tx,kind='SKILL_PROPOSAL',scope=head['scope'],payload=b,records=parents,supersedes=row['record_id'],target_id=b['task'])
            tx.update('jobs',row['job_id'],record_id=rid,state='DONE' if b['stage']=='ACTIVE' else 'WAITING',cursor=row['cursor']+1,revision=row['revision']+1)
        observation=None
        # Independent answers must never become synthetic work for the provider.
        if b['stage']=='ACTIVE' and self.publish_opportunity and not source:
            from ..contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
            case=cases[0];resource='synthetic://skill/data' if spec.skill_kind=='BOUNDED_DATA' else 'synthetic://skill/analysis'
            payload={'opportunities':[{'topic':'try-'+spec.name,'motive':'COMPETENCE','resource':resource,'domain':'skill-use','skill_record_id':b['candidate_record_id'],'data':case.data,'expected':case.expected,'value':'HIGH','scope':head['scope']}], 'fact':'Reviewed pure local skill available; no new capability or Grant'}
            memory=self.records.memory;when=self.store.clock.utc_now_us();text=canonical(payload)
            eid=memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.skill-review',source_reference=b['candidate_record_id'],source_kind='SYSTEM_VERIFICATION'),text=text,privacy_class=head['privacy_class'],observed_time_us=when))
            previous=self.store.db.execute('SELECT memory_id FROM memories WHERE source_evidence_id=?',(eid,)).fetchone()
            observation=previous[0] if previous else memory.add(MemoryCandidate(entity_id=self.runtime.config.entity_id,scope=head['scope'],memory_type=MemoryType.PROCEDURAL,epistemic_kind='OBSERVATION',source_evidence_id=eid,text=text,derived_from=self.records.support(b['candidate_record_id']),confidence=1.))
        return {'work_id':row['job_id'],'stage':stage,'next_stage':b['stage'],'candidate_record_id':b['candidate_record_id'],'observation_memory_id':observation}
    def _park(self,row,state,reason):
        with self.store.transaction('world.skill_development_parked',{'work_id':row['job_id'],'reason':reason}) as tx:tx.update('jobs',row['job_id'],state=state,revision=row['revision']+1)
        return {'work_id':row['job_id'],'state':state,'reason':reason}
    def _reviewed(self, task=None):
        for row in self.store.db.execute(
                "SELECT j.record_id FROM jobs j JOIN continuity_records r ON r.record_id=j.record_id "
                "WHERE j.work_kind='CODE_DEVELOPMENT' AND j.state='DONE' AND r.lifecycle='ACTIVE' "
                "AND (? IS NULL OR r.target_id=?) ORDER BY j.rowid DESC LIMIT 16", (task,task)):
            if not self.records.current_support(row['record_id']):continue
            body=self.records.read(row['record_id'])['payload']
            original = self.store.one('continuity_records', body['candidate_record_id'])
            current = self.store.db.execute(
                "SELECT record_id FROM continuity_records WHERE record_kind='CODE_SKILL' AND target_id=? "
                "AND lifecycle='ACTIVE'", (original['target_id'],)).fetchone()
            if not current or not self.records.current_support(current[0]):
                continue
            program = self.records.read(current[0])['payload']
            # An active historical child cannot be restored after any
            # parent retires. Independent tools must still be recoverable.
            if program['state'] == 'ACTIVE' and all(self.codes.active_parent(p) for p in adapted_parents(program)):
                yield body, current[0]

    def active(self):
        results=[]
        for body, rid in self._reviewed():
            if body.get('problem_source'):
                if body.get('reused_skill'):
                    contract = self.specs.get(body['task'])
                    if not contract or self._transfers.get(self._transfer_key(body, rid)) != len(contract[1]):
                        continue
                try:
                    self.codes.require_current(rid)
                except CoreError as exc:
                    if exc.code in {'CURRENT_REALM_REVIEW_REQUIRED', 'SKILL_NOT_ACTIVE'}:
                        continue
                    raise
            results.append((body['task'], rid))
        return tuple(results)
