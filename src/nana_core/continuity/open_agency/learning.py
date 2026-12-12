"""Recoverable learning stages with independent evaluation and held-out transfer.

Uses existing jobs, experiences, lessons, records and the same privacy graph.
No model response or summary counts as a successful trial.
"""

import json
import re
from typing import Literal, Any, Protocol
from pydantic import Field, model_validator, model_serializer
from ...contracts import DTO, CoreError
from ...storage import canonical, digest, uid
from ..memory import PRIVACY_RANK
from ..records import RecordService
from ..learning import ExperienceService
from .world import ComputeArgs, METHOD_INPUT_REJECTION_CODES, transform, bounded_data

STAGES = ("OBSERVE", "VALUE", "HYPOTHESIZE", "BASELINE", "PRACTICE", "EVALUATE", "TRANSFER", "CONSOLIDATE", "MONITOR")
PAUSE_FLAGS = ("context_paused", "private_origin_paused", "budget_paused")
PROJECT_SOURCE_DOMAINS = {"python-api", "markdown-outline"}
OWNED_TASK_DOMAINS = {"owned-document", "owned-form"}
PRIVATE_ORIGIN_CLOSED = "learning.private-origin-closed"
LEARNING_REVIEW_PREFIXES = {
    "SOURCED_LIFE": "local.open.review.",
    "DEVELOPMENT_MATERIAL": "development.open.review.",
    "SYNTHETIC_ONLY": "synthetic.open.review.",
}


def evaluation_input_key(domain, data):
    if (domain in PROJECT_SOURCE_DOMAINS and isinstance(data, dict)
            and set(data) == {"filename", "sha256", "source"} and isinstance(data["source"], str)):
        # The project methods and independent oracles use the source contents.
        # Renaming an identical input does not leave it unobserved.
        return ("source", data["source"])
    if domain in OWNED_TASK_DOMAINS and isinstance(data, dict) and set(data) == {"task", "revision"}:
        task = data["task"]
        if isinstance(task, dict) and set(task) == {"task_id", "kind", "initial", "wanted", "fields", "context"}:
            # Binding metadata distinguishes effects, but the same operation
            # and inputs under another task ID give no independent evidence.
            return ("data", digest({field: task[field] for field in ("kind", "initial", "wanted", "fields")}))
    return ("data", digest(data))


class LearningCase(DTO):
    case_id: str = Field(pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    context: str = Field(min_length=1, max_length=96)
    data: Any
    expected: Any


class LearningProblem(DTO):
    """Candidate-visible practice only. Held-out inputs/answers stay with evaluator."""

    learning_key: str
    domain: str
    baseline_method: str
    hypotheses: tuple[str, ...] = Field(min_length=1, max_length=8)
    practice: tuple[LearningCase, ...] = Field(min_length=1, max_length=8)

    @classmethod
    def from_spec(cls, spec):
        return cls.model_validate(spec.model_dump(include=set(cls.model_fields)))

    def experiment_material(self):
        # Evaluation runs methods on data and checks expected results. Case
        # labels, order and duplicates do not provide another comparison.
        examples = frozenset(digest([case.data, case.expected]) for case in self.practice)
        return self.baseline_method, frozenset(self.hypotheses), examples


class LearningSpec(DTO):
    learning_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}\.[a-z][a-z0-9._-]{0,95}$")
    domain: str = Field(pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    baseline_method: str
    hypotheses: tuple[str, ...] = Field(min_length=1, max_length=8)
    practice: tuple[LearningCase, ...] = Field(min_length=1, max_length=8)
    evaluation: tuple[LearningCase, ...] = Field(min_length=1, max_length=8)
    transfer: tuple[LearningCase, ...] = Field(min_length=1, max_length=8)
    estimated_cost_micro: int = Field(default=0, ge=0, le=10000)
    hypothesis_policy: Literal["PROPOSER_ONLY", "PRACTICE_COMPARE"] = "PROPOSER_ONLY"

    @model_serializer(mode="wrap")
    def compatible_wire(self, handler):
        value = handler(self)
        if self.hypothesis_policy == "PROPOSER_ONLY":
            value.pop("hypothesis_policy", None)
        return value

    @model_validator(mode="after")
    def distinct_splits(self):
        cases = (*self.practice, *self.evaluation, *self.transfer)
        if len({c.case_id for c in cases}) != len(cases):
            raise ValueError("independent case IDs required")
        splits = [{digest(c.data) for c in group} for group in (self.practice, self.evaluation, self.transfer)]
        if any(splits[a] & splits[b] for a, b in ((0, 1), (0, 2), (1, 2))):
            raise ValueError("held-out inputs required")
        if {c.context for c in self.transfer} & {c.context for c in (*self.practice, *self.evaluation)}:
            raise ValueError("transfer needs new context")
        for c in cases:
            bounded_data(c.data)
            bounded_data(c.expected)
        for method in (self.baseline_method, *self.hypotheses):
            # Generated retrieval programs are data-only, never world.compute operators.
            if self.domain == "retrieval.notes" and re.fullmatch(r"NOTE_MAP_[0-9a-f]{48}", method):
                continue
            ComputeArgs(method=method)
        return self

    def evaluation_inputs_disjoint(self):
        practice, evaluation, transfer = (
            {evaluation_input_key(self.domain, case.data) for case in group}
            for group in (self.practice, self.evaluation, self.transfer)
        )
        return not (practice & evaluation or practice & transfer or evaluation & transfer)


def qualification_spec(records, trial_record_id):
    """Read the immutable learning revision behind an executed trial."""
    parent = records.store.db.execute(
        "SELECT r.record_id FROM record_dependencies d JOIN continuity_records r ON r.record_id=d.parent_id "
        "WHERE d.record_id=? AND d.parent_kind='RECORD' AND r.record_kind='OPEN_LEARNING'",
        (trial_record_id,),
    ).fetchone()
    if not parent:
        return None
    payload = records.read(parent[0], include_history=True)['payload']
    return LearningSpec.model_validate_json(canonical(payload['spec']))


class MethodStrategyRule(DTO):
    kind: Literal["METHOD_SELECTION"] = "METHOD_SELECTION"
    scope: str
    method: str
    trial_record_id: str
    grants_authority: Literal[False] = False


class LearningProposerPort(Protocol):
    def propose_method(self, spec: LearningProblem) -> str: ...


class FixtureLearningProposer:
    def propose_method(self, spec):
        return spec.hypotheses[0]


class IndependentEvaluator:
    """Application-owned oracle and real candidate computation, not candidate prose."""

    def evaluate(self, method, cases):
        rows = []
        for c in cases:
            actual = transform(method, c.data)
            rows.append(
                {
                    "case_id": c.case_id,
                    "context": c.context,
                    "input_digest": digest(c.data),
                    "actual": actual,
                    "expected_digest": digest(c.expected),
                    "passed": digest(actual) == digest(c.expected),
                }
            )
        return {
            "checked": len(rows),
            "passed": sum(r["passed"] for r in rows),
            "cases": rows,
            "all_passed": all(r["passed"] for r in rows),
        }


def method_strategies(records, domain, scope, privacy, *, allowed_methods=(), lesson_record_id=None):
    """Yield currently supported method lessons in the order C and Planner use."""
    if not privacy:
        return
    privacy_slots = ",".join("?" for _ in privacy)
    method_filter = ""
    params = (domain, scope, *privacy)
    if allowed_methods:
        method_filter = (
            "AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) "
            "THEN json_extract(CAST(a.payload AS TEXT),'$.rule.method') END "
            "IN (SELECT value FROM json_each(?)) "
        )
        params = (*params, canonical(allowed_methods))
    if lesson_record_id is not None:
        method_filter += "AND l.record_id=? "
        params = (*params, lesson_record_id)
    supported = 0
    for lesson_id, record_id in records.store.db.execute(
        "SELECT l.lesson_id,l.record_id FROM lessons l JOIN continuity_records h ON h.record_id=l.record_id "
        "JOIN artifacts a ON a.artifact_id=h.payload_artifact_id "
        "WHERE l.task_class=? AND l.state='ACTIVE' AND h.scope=? AND h.lifecycle='ACTIVE' "
        f"AND h.privacy_class IN ({privacy_slots}) "
        "AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) "
        "THEN json_extract(CAST(a.payload AS TEXT),'$.rule.kind') END='METHOD_SELECTION' "
        f"{method_filter}ORDER BY l.rowid DESC",
        params,
    ):
        if records.current_support(record_id):
            payload = records.read(record_id)["payload"]["rule"]
            rule = MethodStrategyRule.model_validate_json(canonical(payload))
            # Keep the historical lesson but do not reuse a contradicted method.
            trial = records.read(rule.trial_record_id, include_history=True)["payload"]
            if trial.get("results", {}).get("PRACTICE", {}).get("all_passed") is False:
                continue
            yield lesson_id, record_id, rule.method
            supported += 1
            if supported == 16:
                return


def is_learning_goal_review(event):
    prefix = LEARNING_REVIEW_PREFIXES.get(event.domain)
    return bool(event.goal_review and event.goal_review.purpose == 'REPLAN' and event.origin == 'SELF_WAKE'
                and prefix and event.source_key.startswith(prefix))


def review_method_strategy(records, event, privacy, *, allowed_methods=()):
    """Recover the exact qualified lesson that caused the pending review."""
    review = event.goal_review
    prefix = LEARNING_REVIEW_PREFIXES[event.domain]
    if review.cause_memory_id not in event.source_memory_ids:
        raise CoreError("LEARNING_GOAL_REVIEW_SOURCE_STALE")
    for record_id, task_class in records.store.db.execute(
        "SELECT l.record_id,l.task_class FROM lessons l JOIN experiences e ON e.experience_id=l.experience_id "
        "JOIN continuity_records r ON r.record_id=l.record_id "
        "WHERE l.state='ACTIVE' AND r.scope=? AND e.result_memory_id=?",
        (event.scope, review.cause_memory_id),
    ):
        if event.source_key == prefix + digest([review.goal_id, review.version, record_id]):
            selected = next(method_strategies(
                records, task_class, event.scope, privacy,
                allowed_methods=allowed_methods, lesson_record_id=record_id,
            ), None)
            if selected is not None:
                return selected
            break
    raise CoreError("LEARNING_GOAL_REVIEW_SOURCE_STALE")


class LearningService:
    def __init__(
        self,
        store,
        authority,
        specs,
        *,
        privacy_classes,
        scopes,
        proposer=None,
        evaluator=None,
        max_pending=4,
        cost_ceiling_micro=10000,
        source_memory_ids=(),
        source_memory_ids_by_program=None,
    ):
        if store.schema_target < 12:
            raise CoreError("OPEN_AGENCY_SCHEMA_REQUIRED")
        self.store, self.authority = store, authority
        self.records = RecordService(store)
        self.specs = {s.learning_key: LearningSpec.model_validate_json(s.model_dump_json()) for s in specs}
        if len(self.specs) > 16 or not 1 <= max_pending <= 8:
            raise CoreError("LEARNING_POLICY_BOUND")
        self._shared_source_memory_ids = tuple(source_memory_ids)
        self.source_memory_ids_by_program = {
            key: tuple(dict.fromkeys((*self._shared_source_memory_ids, *sources)))
            for key, sources in (source_memory_ids_by_program or {}).items()
        }
        if set(self.source_memory_ids_by_program) - self.specs.keys():
            raise CoreError("LEARNING_SOURCE_PROGRAM_UNKNOWN")
        if len(self._shared_source_memory_ids) > 32 or any(
            len(sources) > 32 for sources in self.source_memory_ids_by_program.values()
        ):
            raise CoreError("LEARNING_SOURCE_BOUND")
        # Keep the existing source inventory available to callers. A course
        # depends only on its own sources and any explicitly shared sources.
        self.source_memory_ids = tuple(dict.fromkeys(
            (*self._shared_source_memory_ids,
             *(mid for sources in self.source_memory_ids_by_program.values() for mid in sources))
        ))
        self.proposer = proposer or FixtureLearningProposer()
        self.evaluator = evaluator or IndependentEvaluator()
        self.scopes = tuple(scopes)
        if not self.scopes:
            raise CoreError("LEARNING_SCOPE_REQUIRED")
        self.privacy = tuple(privacy_classes)
        self.max_pending = max_pending
        self.ceiling = cost_ceiling_micro

    def program_options(self,*,scope,privacy_classes,private_intent_id=None):
        """Read-only descriptors from this G; never practice or held-out data.

        Reuse the existing sixteen-spec policy bound and current source checks.
        """
        if scope not in self.scopes:
            return ()
        affordable = {key: spec for key, spec in self.specs.items() if spec.estimated_cost_micro <= self.ceiling}
        if not affordable:
            return ()
        from ..subject.opportunities import LearningProgramOption, QualifiedLearningMethod, UnresolvedLearningAttempt

        def current(mid):
            row=self.store.one('memories',mid)
            if (not row or row['scope']!=scope or row['privacy_class'] not in self.privacy
                    or row['privacy_class'] not in privacy_classes):
                return False
            try:self.records.memory.read(mid)
            except CoreError as exc:
                if exc.code not in {'MEMORY_UNAVAILABLE','MEMORY_NOT_CURRENT'}:raise
                return False
            return True

        sources = {key: self.source_memory_ids_by_program.get(key, self._shared_source_memory_ids)
                   for key in affordable}
        eligible_sources = {mid for mid in {mid for ids in sources.values() for mid in ids} if current(mid)}
        digests = {key: digest(spec.model_dump(mode='json')) for key, spec in affordable.items()
                   if eligible_sources.issuperset(sources[key])}
        if not digests:
            return ()
        unresolved = {}
        qualified = {}
        permitted = tuple(p for p in self.privacy if p in privacy_classes)
        if private_intent_id and permitted:
            marks = ','.join('?' for _ in permitted)
            # Only the private question that selected this course may see its
            # outcome. DONE alone cannot establish that a method is still valid.
            for row in self.store.db.execute(
                "SELECT j.state,r.record_id,r.target_id FROM jobs j JOIN continuity_records r ON r.record_id=j.record_id "
                "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
                "WHERE j.work_kind='LEARNING' AND j.state IN ('UNKNOWN','BLOCKED','DONE') AND r.record_kind='OPEN_LEARNING' "
                "AND r.scope=? AND r.lifecycle='ACTIVE' "
                f"AND r.privacy_class IN ({marks}) AND r.target_id IN (SELECT value FROM json_each(?)) "
                "AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN "
                "json_extract(CAST(a.payload AS TEXT),'$.origin_private_thought_ref.intent_id') END=? "
                "ORDER BY j.rowid DESC",
                (scope, *permitted, canonical(tuple(digests)), private_intent_id),
            ):
                key, rid = row['target_id'], row['record_id']
                if key in unresolved or key in qualified or not self.records.current_support(rid, read_payload=False):
                    continue
                body = self.records.read(rid)['payload']
                if row['state'] == 'UNKNOWN':
                    unresolved[key] = UnresolvedLearningAttempt(record_id=rid, stage=body['stage'])
                    continue
                spec = affordable[key]
                if digest(body['spec']) != digests[key]:
                    continue
                if row['state'] == 'BLOCKED':
                    # A capacity/context pause can still be resumed by C. Only
                    # a terminal attempt tells the question its method fell short.
                    if not any(body.get(flag) for flag in PAUSE_FLAGS):
                        unresolved[key] = UnresolvedLearningAttempt(
                            record_id=rid, stage=body['stage'], state='BLOCKED', reason=body.get('reason')
                        )
                    continue
                if not body.get('lesson_id'):
                    continue
                lesson = self.store.one('lessons', body['lesson_id'])
                if not lesson:
                    continue
                selected = next(method_strategies(self.records, spec.domain, scope, permitted,
                                                  lesson_record_id=lesson['record_id']), None)
                if selected:
                    qualified[key] = QualifiedLearningMethod(record_id=selected[1], method=selected[2])
        return tuple(LearningProgramOption(
            learning_key=key, domain=affordable[key].domain, spec_digest=spec_digest,
            unresolved_attempt=unresolved.get(key), qualified_method=qualified.get(key),
        ) for key, spec_digest in digests.items())

    def after_cycle(self, runtime, cycle, event):
        if event.scope not in self.scopes:
            raise CoreError("LEARNING_SCOPE_DENIED")
        if not cycle.evaluation or cycle.evaluation.normative != "ENDORSED":
            return None
        spec = self.specs.get(cycle.proposed_program_id) if cycle.intention.behavior == "LEARN" else None
        experience = (self.store.one("experiences", event.reflection_experience_id)
                      if event.reflection_experience_id else None)
        if (spec is None and experience and experience["outcome"] == "FAILURE"
                and cycle.intention.kind == "REFLECTION" and cycle.deliberation is None
                and (not cycle.experience_need or cycle.experience_need.state != "SETTLED")):
            # Keep the existing unambiguous offline path. An explicit reflection
            # or several possible courses cannot adopt one by registration order,
            # and an already settled failure does not need automatic practice.
            privacy = tuple(p for p in self.privacy if PRIVACY_RANK[p] <= PRIVACY_RANK[event.privacy_class])
            matching = [self.specs[option.learning_key]
                        for option in self.program_options(scope=event.scope, privacy_classes=privacy)
                        if option.domain == experience["task_class"]]
            if len(matching) == 1:
                spec = matching[0]
        if not spec:
            return None
        if spec.estimated_cost_micro > self.ceiling:
            self._defer_unfunded_choice(runtime, cycle)
            return None
        if experience and experience["task_class"] != spec.domain:
            experience = None
        key = digest([cycle.cycle_id, spec.learning_key, event.reflection_experience_id])
        old = self.store.db.execute("SELECT * FROM jobs WHERE occurrence_key=?", ("learning:" + key,)).fetchone()
        if old:
            return old["job_id"]
        if cycle.intention_id:
            intention = self.store.one("subject_intentions", cycle.intention_id)
            if intention and intention["state"] == "DEFERRED":
                return None
        parents = (cycle.record_id, *((experience["record_id"],) if experience else ()))
        source_classes = []
        for parent_id in parents:
            parent = self.store.one("continuity_records", parent_id)
            if not parent or parent["lifecycle"] != "ACTIVE":
                raise CoreError("RECORD_UNAVAILABLE")
            if parent["scope"] != event.scope:
                raise CoreError("CROSS_SCOPE_DERIVATION")
            source_classes.append(parent["privacy_class"])
        dataset_sources = self.source_memory_ids_by_program.get(spec.learning_key, self._shared_source_memory_ids)
        for mid in dataset_sources:
            memory = self.records.memory.read(mid)
            if memory["scope"] != event.scope or memory["privacy_class"] not in self.privacy:
                raise CoreError("LEARNING_SOURCE_DENIED")
            source_classes.append(memory["privacy_class"])
        privacy = max(source_classes, key=PRIVACY_RANK.get)
        # Repeated wakes reuse current work. A completed problem may only reopen
        # after a distinct, later checked failure and the old method's withdrawal;
        # otherwise one early lesson permanently prevents future growth.
        # A job from a different privacy class cannot stand in for this episode.
        previous_jobs = self.store.db.execute(
            "SELECT j.* FROM jobs j JOIN continuity_records r ON r.record_id=j.record_id "
            "WHERE j.work_kind='LEARNING' AND r.target_id=? AND r.scope=? AND r.privacy_class=? "
            "AND r.lifecycle='ACTIVE' AND (j.state!='CANCELLED' OR NOT EXISTS "
            "(SELECT 1 FROM events e WHERE e.source_namespace=? AND e.source_key=j.job_id)) "
            "ORDER BY j.rowid DESC",
            (spec.learning_key, event.scope, privacy, PRIVATE_ORIGIN_CLOSED),
        )
        # Non-destructive correction leaves historical records in place.
        # UNKNOWN still prevents retry while its original support is current.
        previous = None
        closed_origins = []
        for job in previous_jobs:
            if not self.records.current_support(job["record_id"], read_payload=False):
                continue
            if job["state"] == "BLOCKED":
                body = self.records.read(job["record_id"])["payload"]
                paused = any(body.get(flag) for flag in PAUSE_FLAGS)
                if paused and body.get("origin_private_thought_ref") and not self._private_origin(body, event.scope):
                    closed_origins.append(job)
                    continue
            previous = job
            break
        previous_jobs.close()
        # A parked job has no runnable slice to observe a later abandonment.
        # Close it when C next selects the course, after releasing the reader.
        for job in closed_origins:
            self._close_private_origin(job)
        reconsider = previous is not None and self._new_verified_gap(previous, experience, spec, event.scope)
        if previous and not reconsider:
            b = self.records.read(previous["record_id"])["payload"]
            if previous["state"] == "BLOCKED" and any(b.get(flag) for flag in PAUSE_FLAGS):
                # The job keeps its original occurrence key across resumes.
                # A prior reconsideration must not authorize a later resume.
                choice = self.store.one("subject_intentions", cycle.intention_id)
                if not choice or choice["state"] != "PENDING":
                    return None
                binding = b.get("context_binding")
                from ..subject.context_fit import depth_boundary

                closed = binding and depth_boundary(
                    self.store, binding["entity_id"], event.scope, binding["topic"], self.privacy, purpose="COGNITION"
                )[0]
                if b.get("origin_private_thought_ref"):
                    origin = self._private_origin(b, event.scope)
                    ref = event.private_thought_ref
                    closed = closed or not (cycle.intention.behavior == "LEARN" and origin and ref
                                           and origin[0] == ref.record_id and origin[1].activity_state == "ACTIVE")
                if not closed:
                    if not self._admit_learning(runtime, cycle):
                        return None
                    resumed = {**b, **{flag: False for flag in PAUSE_FLAGS if flag in b}}
                    with self.store.transaction(
                        "open.learning_context_reconsidered",
                        {"work_id": previous["job_id"], "cycle_id": cycle.cycle_id},
                    ) as tx:
                        if self.store.one("jobs", previous["job_id"])["revision"] != previous["revision"]:
                            raise CoreError("STALE_LEARNING_WORK")
                        rid = self.records.create(
                            tx,
                            kind="OPEN_LEARNING",
                            scope=event.scope,
                            payload=resumed,
                            records=(previous["record_id"], cycle.record_id),
                            supersedes=previous["record_id"],
                            target_id=spec.learning_key,
                        )
                        tx.update(
                            "jobs",
                            previous["job_id"],
                            record_id=rid,
                            state="WAITING",
                            revision=previous["revision"] + 1,
                        )
                        tx.update("subject_intentions", choice["intention_id"],
                                  state="COMPLETED", revision=choice["revision"] + 1)
                    return previous["job_id"]
            i = self.store.one("subject_intentions", cycle.intention_id)
            if i and i["state"] == "PENDING":
                with self.store.transaction("open.learning_already_selected", {"work_id": previous["job_id"]}) as tx:
                    tx.update("subject_intentions", i["intention_id"], state="COMPLETED", revision=i["revision"] + 1)
            return previous["job_id"]
        if not self._admit_learning(runtime, cycle):
            return None
        now = self.store.clock.utc_now_us()
        wid = uid()
        with self.store.transaction("open.learning_selected", {"work_id": wid, "cycle_id": cycle.cycle_id}) as tx:
            rid = self.records.create(
                tx,
                kind="OPEN_LEARNING",
                scope=event.scope,
                payload={
                    "stage": "OBSERVE",
                    "spec": spec.model_dump(mode="json"),
                    "results": {},
                    "cause": "VERIFIED_FAILURE"
                    if experience and experience["outcome"] == "FAILURE"
                    else "SOURCED_INTEREST_OR_GAP",
                    "context_binding": {"entity_id": event.entity_id, "topic": cycle.context_fit.topic_key}
                    if cycle.context_fit
                    else None,
                    "selected_method": None,
                    "trial_record_id": None,
                    "lesson_id": None,
                    **({"dataset_memory_ids": dataset_sources}
                        if spec.learning_key in self.source_memory_ids_by_program else {}),
                    **({"origin_private_thought_ref":event.private_thought_ref.model_dump(mode='json')}
                        if event.private_thought_ref is not None and cycle.intention.behavior=='LEARN' else {}),
                    **({"previous_work_id": previous["job_id"],
                        "reconsidered_experience_id": experience["experience_id"]} if reconsider else {}),
                },
                records=parents,
                memories=dataset_sources,
                target_id=spec.learning_key,
            )
            tx.put(
                "jobs",
                {
                    "job_id": wid,
                    "occurrence_key": "learning:" + key,
                    "due_at_us": now,
                    "state": "WAITING",
                    "body_json": "{}",
                    "work_kind": "LEARNING",
                    "record_id": rid,
                    "revision": 1,
                    "cursor": 0,
                    "owner_epoch": None,
                    "updated_at_us": now,
                },
            )
            i = self.store.one("subject_intentions", cycle.intention_id)
            if i and i["state"] == "PENDING":
                tx.update("subject_intentions", i["intention_id"], state="COMPLETED", revision=i["revision"] + 1)
            if cycle.goal_candidate_id:
                tx.update("subject_goal_candidates", cycle.goal_candidate_id, state="ADOPTED")
        return wid

    def _defer_unfunded_choice(self, runtime, cycle):
        # When G cannot start a job, release C's slot so a fresh decision
        # can be made after the cost or concurrency limit recovers.
        if cycle.intention_id and cycle.intention.behavior == "LEARN":
            intent = self.store.one("subject_intentions", cycle.intention_id)
            if intent and intent["state"] == "PENDING":
                runtime.subject.transition_intention(
                    cycle.intention_id, expected_revision=intent["revision"], state="DEFERRED"
                )

    def _admit_learning(self, runtime, cycle):
        """Both new and resumed work share the limit on current, recoverable jobs."""
        occupied = 0
        for (record_id,) in self.store.db.execute(
            "SELECT r.record_id FROM jobs j JOIN continuity_records r ON r.record_id=j.record_id "
            "WHERE j.work_kind='LEARNING' AND j.state IN ('WAITING','RUNNING','UNKNOWN') "
            "AND r.lifecycle='ACTIVE'"
        ):
            if self.records.current_support(record_id, read_payload=False):
                occupied += 1
                if occupied >= self.max_pending:
                    self._defer_unfunded_choice(runtime, cycle)
                    return False
        return True

    def _new_verified_gap(self, previous, experience, spec, scope):
        """Reconsideration is new C-endorsed work, never an UNKNOWN retry.

        The original result evidence must follow the prior work in event order.
        Refiling the same outcome must not make an older failure new.
        Source withdrawal still invalidates both the gap and its derived work.
        """
        if previous["state"] not in {"DONE", "BLOCKED"} or not experience:
            return False
        if experience["outcome"] != "FAILURE" or experience["task_class"] != spec.domain:
            return False
        head = self.store.one("continuity_records", experience["record_id"])
        if (not head or head["scope"] != scope or head["privacy_class"] not in self.privacy
                or head["lifecycle"] != "ACTIVE" or not self.records.current_support(head["record_id"])):
            return False
        body = self.records.read(previous["record_id"])["payload"]
        if any(body.get(flag) for flag in PAUSE_FLAGS) or body["spec"]["domain"] != spec.domain:
            return False
        # Another failure is not new learning material. Repeating unchanged
        # practice would reproduce the same suspended rule, qualify it on the
        # same holdouts and loop forever. Compare candidate-visible material
        # only: changing heldout answers must never enable another experiment.
        old_problem = LearningProblem.from_spec(LearningSpec.model_validate_json(canonical(body["spec"])))
        if old_problem.experiment_material() == LearningProblem.from_spec(spec).experiment_material():
            return False
        if body.get("lesson_id"):
            lesson = self.store.one("lessons", body["lesson_id"])
            if not lesson or lesson["state"] not in {"SUSPENDED", "REJECTED", "RETIRED"}:
                return False
        newer = self.store.db.execute(
            "SELECT 1 FROM memories result JOIN continuity_evidence evidence ON evidence.evidence_id=result.source_evidence_id "
            "JOIN events observed ON observed.event_id=evidence.event_id "
            "JOIN continuity_records prior ON prior.record_id=? JOIN events pe ON pe.event_id=prior.event_id "
            "WHERE result.memory_id=? AND observed.rowid>pe.rowid",
            (previous["record_id"], experience["result_memory_id"]),
        ).fetchone()
        return newer is not None

    def next_job(self):
        scopes = ",".join("?" for _ in self.scopes)
        privacy = ",".join("?" for _ in self.privacy)
        return self.store.db.execute(
            f"SELECT j.* FROM jobs j JOIN continuity_records r ON r.record_id=j.record_id WHERE r.scope IN ({scopes}) AND r.privacy_class IN ({privacy}) AND j.work_kind='LEARNING' AND j.state='WAITING' AND j.due_at_us<=? ORDER BY j.due_at_us LIMIT 1",
            (*self.scopes, *self.privacy, self.store.clock.utc_now_us()),
        ).fetchone()

    def _private_origin(self, body, scope):
        from ..autonomy.private_intent import outcome_origin_target
        from ..subject.opportunities import PrivateIntentRef

        ref = PrivateIntentRef.model_validate(body["origin_private_thought_ref"])
        topic = (body.get("context_binding") or {}).get("topic")
        return outcome_origin_target(self.store, ref, scope=scope, privacy_classes=self.privacy, topic=topic)

    def _pause_learning(self, job, head, body, *, flag, reason, event):
        with self.store.transaction(event, {"work_id": job["job_id"]}) as tx:
            if self.store.one("jobs", job["job_id"])["revision"] != job["revision"]:
                raise CoreError("STALE_LEARNING_WORK")
            rid = self.records.create(
                tx, kind="OPEN_LEARNING", scope=head["scope"], payload={**body, flag: True},
                records=(job["record_id"],), supersedes=job["record_id"], target_id=head["target_id"],
            )
            tx.update("jobs", job["job_id"], record_id=rid, state="BLOCKED", revision=job["revision"] + 1)
        return {"work_id": job["job_id"], "reason": reason}

    def _close_private_origin(self, job):
        return self._terminal(job, "CANCELLED", "LEARNING_PRIVATE_ORIGIN_CLOSED",
                              source_namespace=PRIVATE_ORIGIN_CLOSED, source_key=job["job_id"])

    def slice(self):
        job = self.next_job()
        if not job:
            return None
        rid = job["record_id"]
        head = self.store.one("continuity_records", rid)
        if not self.records.current_support(rid) or head["lifecycle"] != "ACTIVE":
            return self._terminal(job, "CANCELLED", "SOURCE_RETIRED")
        body = self.records.read(rid)["payload"]
        spec = LearningSpec.model_validate_json(canonical(body["spec"]))
        if body.get("learning_strategy_record_id"):
            meta = self.store.db.execute(
                "SELECT state FROM lessons WHERE record_id=?", (body["learning_strategy_record_id"],)
            ).fetchone()
            if not meta or meta["state"] != "ACTIVE":
                return self._terminal(job, "BLOCKED", "LEARNING_STRATEGY_SUSPENDED")
        if spec.learning_key not in self.specs or self.specs[spec.learning_key] != spec:
            return self._terminal(job, "BLOCKED", "LEARNING_POLICY_CHANGED")
        if body.get("origin_private_thought_ref"):
            origin = self._private_origin(body, head["scope"])
            if not origin:
                return self._close_private_origin(job)
            if origin[1].activity_state == "PAUSED":
                return self._pause_learning(job, head, body, flag="private_origin_paused",
                                            reason="LEARNING_PRIVATE_ORIGIN_PAUSED", event="open.learning_private_paused")
        binding = body.get("context_binding")
        if binding:
            from ..subject.context_fit import depth_boundary

            closed, _, _ = depth_boundary(
                self.store, binding["entity_id"], head["scope"], binding["topic"], self.privacy, purpose="COGNITION"
            )
            if closed:
                return self._pause_learning(job, head, body, flag="context_paused",
                                            reason="CONTEXT_TOPIC_CLOSED", event="open.learning_context_paused")
        stage = STAGES[job["cursor"]]
        # Validate new qualification work without rejecting historical specs
        # during startup. Pending legacy jobs also pass this before activation.
        if (stage in {"OBSERVE", "CONSOLIDATE"} and spec.domain in (PROJECT_SOURCE_DOMAINS | OWNED_TASK_DOMAINS)
                and not spec.evaluation_inputs_disjoint()):
            return self._terminal(job, "CANCELLED", "LEARNING_INPUTS_OVERLAP")
        new = json.loads(canonical(body))
        next_cursor = job["cursor"] + 1
        # Computation/validation happens BEFORE advancing cursor. An exception,
        # timeout or killed process leaves this exact stage pending on reopen.
        # VALUE and the proposer run at separate safe points. Reopening with
        # a tighter budget must not spend the previous owner's allowance.
        if stage in {"VALUE", "HYPOTHESIZE"} and spec.estimated_cost_micro > self.ceiling:
            return self._pause_learning(job, head, body, flag="budget_paused",
                                        reason="LEARNING_COST_CEILING", event="open.learning_budget_paused")
        if stage == "HYPOTHESIZE":
            from ..open_life.meta_learning import recent_qualification_counterexample, select

            problem = LearningProblem.from_spec(spec)
            readable = tuple(p for p in self.privacy if PRIVACY_RANK[p] <= PRIVACY_RANK[head["privacy_class"]])
            checked_candidates = {}

            def candidate_allowed(method):
                if method not in checked_candidates:
                    checked_candidates[method] = recent_qualification_counterexample(
                        self.store, problem, method, scope=head["scope"], privacy=readable
                    )
                return checked_candidates[method] is None

            method, strategy_record = select(
                self.store, problem, scope=head["scope"], privacy=readable, candidate_allowed=candidate_allowed
            )
            # A current counterexample limits this problem even when no
            # automatic strategy is available to nominate the next method.
            eligible_problem = problem
            if method is None or spec.hypothesis_policy == "PRACTICE_COMPARE":
                eligible = tuple(candidate for candidate in problem.hypotheses if candidate_allowed(candidate))
                if not eligible:
                    counterexamples = tuple(dict.fromkeys(checked_candidates.values()))
                    return self._terminal(job, "BLOCKED", "LEARNING_NO_SUPPORTED_HYPOTHESIS",
                                          counterexamples=counterexamples)
                eligible_problem = problem.model_copy(update={"hypotheses": eligible})
            parent = None
            if method is None:
                method = self.proposer.propose_method(eligible_problem)
                parent = getattr(self.proposer, "last_record_id", None)
            else:
                # The verified strategy nominated this method. The proposer was
                # not called and may still hold another job's proposal record.
                new["learning_strategy_record_id"] = strategy_record
            if method not in eligible_problem.hypotheses:
                raise CoreError("LEARNING_HYPOTHESIS_REJECTED")
            nominated_method = method
            if spec.hypothesis_policy == "PRACTICE_COMPARE":
                # Only public practice crosses this boundary. Final evaluation
                # and transfer remain untouched application-owned holdouts.
                from .practice import compare_practice

                method, trials = compare_practice(eligible_problem, preferred=method,
                                                  evaluator=getattr(self.evaluator, "practice_evaluate", None))
                new["practice_competition"] = {
                    "nominee": nominated_method,
                    "selected": method,
                    "trials": trials,
                    "selection_scope": "PRACTICE_ONLY_NOT_QUALIFICATION",
                }
            evidence = tuple(dict.fromkeys(record for record in checked_candidates.values() if record))
            if evidence:
                new["learning_strategy_counterexample_id"] = evidence[0]
                new["learning_strategy_counterexample_ids"] = evidence
            new["selected_method"] = method
            if parent:
                record = self.records.read(parent)
                if (
                    record["record_kind"] != "COGNITION_PROPOSAL"
                    or record["scope"] != head["scope"]
                    or record["privacy_class"] not in self.privacy
                    or not self.records.current_support(parent)
                    or record["payload"]["reply"]["proposal"]["method"] != nominated_method
                ):
                    raise CoreError("LEARNING_COGNITION_SOURCE_MISMATCH")
                new["hypothesis_source"] = parent
        if stage in {"BASELINE", "PRACTICE", "EVALUATE", "TRANSFER"}:
            method = spec.baseline_method if stage == "BASELINE" else body["selected_method"]
            cases = (
                spec.evaluation
                if stage in {"BASELINE", "EVALUATE"}
                else spec.practice
                if stage == "PRACTICE"
                else spec.transfer
            )
            independent = stage in {'EVALUATE', 'TRANSFER'}
            input_rejected = False
            try:
                new["results"][stage] = self.evaluator.evaluate(method, cases)
            except CoreError as exc:
                if exc.code not in METHOD_INPUT_REJECTION_CODES:
                    raise
                input_rejected = True
            # A correction during an independent check retires the question
            # before either a passing result or an input counterexample counts.
            if (independent or input_rejected) and not self.records.current_support(rid, read_payload=False):
                return self._terminal(job, "CANCELLED", "SOURCE_RETIRED")
            if input_rejected:
                # An incompatible baseline cannot establish improvement or
                # refute the nominated method. Only uncertain work needs recovery.
                if stage == 'BASELINE':
                    return self._terminal(job, 'BLOCKED', 'LEARNING_BASELINE_INPUT_INAPPLICABLE')
                reason = 'LEARNING_METHOD_INPUT_INAPPLICABLE'
                if independent:
                    return self._block_qualification(job, body, spec, head['scope'], stage, reason)
                return self._terminal(job, 'BLOCKED', reason)
            result = new["results"][stage]
            if result["checked"] != len(cases) or len(result["cases"]) != len(cases):
                raise CoreError("LEARNING_EVALUATION_INCOMPLETE")
            for case, row in zip(cases, result["cases"]):
                if (
                    row["case_id"] != case.case_id
                    or row["input_digest"] != digest(case.data)
                    or row["expected_digest"] != digest(case.expected)
                    or row["passed"] != (digest(row["actual"]) == digest(case.expected))
                ):
                    raise CoreError("LEARNING_EVALUATION_INVALID")
            if result["passed"] != sum(x["passed"] for x in result["cases"]) or result["all_passed"] != all(
                x["passed"] for x in result["cases"]
            ):
                raise CoreError("LEARNING_EVALUATION_INVALID")
        if stage == "CONSOLIDATE":
            results = body["results"]
            if not results["PRACTICE"]["all_passed"]:
                return self._terminal(job, "BLOCKED", "LEARNING_PRACTICE_FAILED")
            if (
                not results["EVALUATE"]["all_passed"]
                or not results["TRANSFER"]["all_passed"]
                or results["EVALUATE"]["passed"] <= results["BASELINE"]["passed"]
            ):
                reason = "LEARNING_NOT_TRANSFERRED_OR_NO_IMPROVEMENT"
                for stage in ("EVALUATE", "TRANSFER"):
                    if not results[stage]["all_passed"]:
                        return self._block_qualification(job, body, spec, head["scope"], stage, reason)
                return self._terminal(job, "BLOCKED", reason)
            exp = None
            for parent in self.store.db.execute(
                "SELECT parent_id FROM record_dependencies WHERE record_id=? AND parent_kind='RECORD'", (rid,)
            ):
                row = self.store.db.execute(
                    "SELECT experience_id FROM experiences WHERE record_id=?", (parent[0],)
                ).fetchone()
                if row:
                    exp = row[0]
            # The learning test itself is an independently verified outcome. The
            # original goal failure remains distinct, not overwritten by success.
            memory = self.records.memory
            now = head["created_at_us"]
            text = canonical({"data": results["TRANSFER"]})
            from ..contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType

            # Dataset observations and the private reason for learning have
            # different provenance. Memory backlinks remain below; the original
            # G work/trial/lesson Records retain the private cause and its floor.
            dataset_sources = body.get("dataset_memory_ids", self.source_memory_ids) or self.records.support(rid)
            project = any(
                memory.read(mid)["source_provenance"]["domain"] == "DEVELOPMENT_PROJECT"
                for mid in dataset_sources
            )
            observation_privacy=max((memory.read(mid)['privacy_class'] for mid in dataset_sources),key=PRIVACY_RANK.get,default=head['privacy_class'])
            eid = memory.capture(
                EvidenceInput(
                    provenance=Provenance(
                        domain="DEVELOPMENT_PROJECT" if project else "SYNTHETIC_ONLY",
                        source_namespace="recorded.project.learning-transfer"
                        if project
                        else "synthetic.learning-transfer",
                        source_reference=job["job_id"],
                        source_kind="SYSTEM_VERIFICATION",
                    ),
                    text=text,
                    privacy_class=observation_privacy,
                    observed_time_us=now,
                )
            )
            existing = self.store.db.execute(
                "SELECT memory_id FROM memories WHERE source_evidence_id=? AND lifecycle='ACTIVE' LIMIT 1", (eid,)
            ).fetchone()
            mid = (
                existing[0]
                if existing
                else memory.add(
                    MemoryCandidate(
                        entity_id=self.store.identity["identity_id"],
                        scope=head["scope"],
                        memory_type=MemoryType.PROCEDURAL,
                        epistemic_kind="OBSERVATION",
                        source_evidence_id=eid,
                        text=text,
                        derived_from=self.records.support(rid),
                        confidence=1.0,
                    )
                )
            )
            service = ExperienceService(self.store, self.authority)
            old = self.store.db.execute(
                "SELECT experience_id FROM experiences WHERE result_memory_id=?", (mid,)
            ).fetchone()
            if old:
                exp = old[0]
            else:
                check = service.verify_structured_result(mid, digest(results["TRANSFER"]), self.authority)
                from ..learning import ExperienceInput

                exp = service.record(
                    ExperienceInput(
                        context_memory_ids=self.records.support(rid)[:32],
                        scope=head["scope"],
                        task_class=spec.domain,
                        decision="Checked transfer, not a self-report",
                        result_memory_id=mid,
                        verification_memory_id=check,
                    )
                )
            old_lesson = self.store.db.execute("SELECT lesson_id FROM lessons WHERE experience_id=?", (exp,)).fetchone()
            if old_lesson:
                lesson_id = old_lesson[0]
            else:
                lesson_id = uid()
                with self.store.transaction("open.method_trial_verified", {"work_id": job["job_id"]}) as tx:
                    trial = self.records.create(
                        tx,
                        kind="LEARNING_TRIAL",
                        scope=head["scope"],
                        payload={
                            "work_id": job["job_id"],
                            "method": body["selected_method"],
                            "domain": spec.domain,
                            "results": results,
                            "origin": "INDEPENDENT_EXECUTED_TRIALS",
                        },
                        records=(rid,),
                    )
                    rule = MethodStrategyRule(scope=spec.domain, method=body["selected_method"], trial_record_id=trial)
                    lesson = self.records.create(
                        tx,
                        kind="LESSON",
                        scope=head["scope"],
                        payload={"rule": rule.model_dump(mode="json")},
                        records=(trial,),
                    )
                    tx.put(
                        "lessons",
                        {
                            "lesson_id": lesson_id,
                            "experience_id": exp,
                            "record_id": lesson,
                            "task_class": spec.domain,
                            "revision": 1,
                            "state": "CANDIDATE",
                            "tested_rule_hash": None,
                            "test_event_id": None,
                        },
                    )
            state = self.store.one("lessons", lesson_id)["state"]
            if state == "CANDIDATE":
                service.test_lesson(lesson_id)
                state = self.store.one("lessons", lesson_id)["state"]
            if state == "TESTED":
                service.activate(lesson_id, self.authority)
                state = "ACTIVE"
            if state != "ACTIVE":
                return self._terminal(job, "BLOCKED", "LESSON_REVIEW_FAILED")
            new["lesson_id"] = lesson_id
        new["stage"] = STAGES[min(next_cursor, len(STAGES) - 1)]
        with self.store.transaction("open.learning_stage_committed", {"work_id": job["job_id"], "stage": stage}) as tx:
            current = self.store.one("jobs", job["job_id"])
            if current["revision"] != job["revision"]:
                raise CoreError("STALE_LEARNING_WORK")
            newrid = self.records.create(
                tx,
                kind="OPEN_LEARNING",
                scope=head["scope"],
                payload=new,
                records=(
                    rid,
                    *((new["hypothesis_source"],) if new.get("hypothesis_source") else ()),
                    *((new["learning_strategy_record_id"],) if new.get("learning_strategy_record_id") else ()),
                    *(new.get("learning_strategy_counterexample_ids") or (
                        (new["learning_strategy_counterexample_id"],) if new.get("learning_strategy_counterexample_id") else ()
                    )),
                ),
                supersedes=rid,
                target_id=spec.learning_key,
            )
            tx.update(
                "jobs",
                job["job_id"],
                record_id=newrid,
                cursor=next_cursor,
                state="DONE" if stage == "MONITOR" else "WAITING",
                revision=job["revision"] + 1,
                updated_at_us=self.store.clock.utc_now_us(),
            )
        return {"work_id": job["job_id"], "stage": stage, "next_stage": new["stage"], "lesson_id": new.get("lesson_id")}

    def _block_qualification(self, job, body, spec, scope, stage, reason):
        # A practice-qualified method's independent failure can inform the
        # next selection regardless of how the method was nominated.
        method = body['selected_method']
        if not body['results']['PRACTICE']['all_passed']:
            return self._terminal(job, 'BLOCKED', reason)
        from ..open_life.meta_learning import (
            EVALUATION_COUNTEREXAMPLE_NAMESPACE, TRANSFER_COUNTEREXAMPLE_NAMESPACE, transfer_counterexample_key,
        )
        namespace = EVALUATION_COUNTEREXAMPLE_NAMESPACE if stage == 'EVALUATE' else TRANSFER_COUNTEREXAMPLE_NAMESPACE
        key = transfer_counterexample_key(LearningProblem.from_spec(spec), method, scope)
        return self._terminal(job, 'BLOCKED', reason, source_namespace=namespace, source_key=key + ':' + job['job_id'])

    def _terminal(self, job, state, reason, *, source_namespace=None, source_key=None, counterexamples=()):
        with self.store.transaction("open.learning_parked", {"work_id": job["job_id"], "reason": reason},
                source_namespace=source_namespace, source_key=source_key) as tx:
            changes = {"state": state, "revision": job["revision"] + 1}
            record_id = job["record_id"]
            previous = self.records.read(record_id) if state == "BLOCKED" else None
            if previous and (counterexamples or previous["payload"].get("origin_private_thought_ref")):
                payload = {**previous["payload"], "reason": reason}
                if counterexamples:
                    payload["learning_strategy_counterexample_ids"] = counterexamples
                changes["record_id"] = self.records.create(
                    tx, kind="OPEN_LEARNING", scope=previous["scope"], payload=payload,
                    records=(record_id, *counterexamples), supersedes=record_id, target_id=previous["target_id"],
                )
            tx.update("jobs", job["job_id"], **changes)
        return {"work_id": job["job_id"], "reason": reason}

    def resume(self, work_id, *, expected_revision, cause_memory_id, authority):
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        job = self.store.one("jobs", work_id)
        if (
            not job
            or job["work_kind"] != "LEARNING"
            or job["state"] != "UNKNOWN"
            or job["revision"] != expected_revision
        ):
            raise CoreError("STALE_LEARNING_WORK")
        parent = self.records.read(job["record_id"])
        cause = self.records.memory.read(cause_memory_id)
        if (
            parent["scope"] not in self.scopes
            or not self.records.current_support(job["record_id"])
            or cause["scope"] != parent["scope"]
            or cause["authority"] != "DIRECT"
        ):
            raise CoreError("LEARNING_RECOVERY_SOURCE_REQUIRED")
        with self.store.transaction(
            "open.learning_reconsidered", {"work_id": work_id, "cause_memory_id": cause_memory_id}
        ) as tx:
            tx.update("jobs", work_id, state="WAITING", revision=job["revision"] + 1)

    def strategy(self, domain, scope, *, max_privacy_class=None, allowed_methods=(), lesson_record_id=None):
        return next(self.strategies(domain, scope, max_privacy_class=max_privacy_class,
                                    allowed_methods=allowed_methods, lesson_record_id=lesson_record_id), None)

    def strategies(self, domain, scope, *, max_privacy_class=None, allowed_methods=(), lesson_record_id=None):
        if scope not in self.scopes:
            raise CoreError("LEARNING_SCOPE_DENIED")
        privacy = self.privacy
        if max_privacy_class is not None:
            privacy = tuple(p for p in privacy if PRIVACY_RANK[p] <= PRIVACY_RANK[max_privacy_class])
        for _, record_id, method in method_strategies(self.records, domain, scope, privacy,
                                                     allowed_methods=allowed_methods, lesson_record_id=lesson_record_id):
            yield record_id, method

    def monitor(self, lesson_id, cases, *, authority):
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        service = ExperienceService(self.store, self.authority)
        row = self.store.one("lessons", lesson_id)
        if not row or row["state"] != "ACTIVE":
            raise CoreError("ACTIVE_LESSON_REQUIRED")
        rule = service._rule(row)
        result = self.evaluator.evaluate(rule.method, cases)
        if not result["all_passed"]:
            service.suspend(lesson_id, self.authority)
        with self.store.transaction(
            "open.learning_monitored", {"lesson_id": lesson_id, "passed": result["all_passed"]}
        ):
            pass
        return result
