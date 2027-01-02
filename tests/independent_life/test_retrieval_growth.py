"""Original real Store/G/runtime, synthetic retained notes; no live model claim."""

import json
import pytest

from nana_core.contracts import CoreError
from nana_core.continuity.records import RecordService
from nana_core.continuity.retrieval_growth import (
    qualified_method,
    DOMAIN,
    case_for,
)
from nana_core.continuity.subject.experience_need import project_need
from nana_core.life.application import LifeApplication
from nana_core.life.memory_notes import save
from nana_core.presence.authority import VirtualClock
from nana_core.presence.contracts import SECOND
from nana_core.storage import digest
from .conftest import initialize
from .test_dialogue import relay
from .test_note_recall import supplied_notes, render_from_supplied_sources


def notes(app, words=("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡ"), prefix="first"):
    return [
        save(
            app, text="SYNTHETIC " + word + " window is Thursday.", privacy="PROJECT", request_id=prefix + "." + str(i)
        )["memory_id"]
        for i, word in enumerate(words)
    ]


def advance(app, steps=32):
    for _ in range(steps):
        app.runtime.clock.source.advance(SECOND)
        app.runtime.step()


def selected(app):
    r = app.runtime
    return qualified_method(r.store, r.authority, r.config.entity_id, "project-work", r.config.privacy_classes)


def test_autonomous_maintenance_gap_practice_restart_real_later_lookup_and_withdrawal(tmp_path, record_property):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        mids = notes(app)
        identity = app.runtime.identity_id
        evaluator = app.runtime.work.note_retrieval_growth.evaluator
        snapshot = evaluator.snapshot("project-work")
        assert evaluator.lookup("IDENTITY", ("ORION",), snapshot) == []
        # Only the existing due maintenance safe point offers the opportunity.
        app.runtime.work.maintenance.interval = SECOND
        app.runtime.work.maintenance.discover()
        assert app.runtime.work.maintenance_slice() is None
        clock.advance(SECOND)
        activity = app.runtime.work.maintenance_slice()
        assert activity["retrieval_growth"]["note_retrieval"] == "OFFERED_TO_C"
        assert not app.runtime.store.all("lessons")
        # Original C, not the adapter, starts G. It has no user learn command.
        app.runtime.step()
        jobs = app.runtime.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchall()
        assert len(jobs) == 1
        assert not app.runtime.store.all("cognitive_requests")
    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        advance(app)
        assert selected(app)[1] == "UNICODE_WORDS"
        job = app.runtime.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        body = RecordService(app.runtime.store).read(job["record_id"])["payload"]
        assert job["state"] == "DONE"
        assert body["results"]["BASELINE"]["passed"] == 0
        assert body["results"]["EVALUATE"]["all_passed"] and body["results"]["TRANSFER"]["all_passed"]
        assert body["practice_competition"]["selection_scope"] == "PRACTICE_ONLY_NOT_QUALIFICATION"
        # Actual new saved source; NOT any training/evaluation/transfer note.
        later = notes(app, ("ＡＬＴＡＩＲ",), prefix="later")[0]
    with (
        relay(
            home,
            "CHAT",
            renderer=render_from_supplied_sources,
            remote_model_id="fixture-resource-b",
            recall_query_terms=("ALTAIR",),
        ) as (router, requests),
        LifeApplication(home, clock=clock, router=router) as app,
    ):
        app.pause()
        reply = app.chat("SYNTHETIC what was the later agreement?", privacy="PROJECT", message_id="unseen.later")
        assert app.runtime.identity_id == identity
        assert [n["memory_id"] for n in supplied_notes(requests[-1])] == [later]
        assert "ＡＬＴＡＩＲ" in reply["text"] and len(requests) == 2
        lesson_ref = selected(app)[0]
        # Source-bound G lesson is part of the context support, not a new truth.
        blocks = json.loads(requests[-1]["context_json"])["blocks"]
        assert any(lesson_ref in b["source_record_ids"] for b in blocks if b["kind"] == "MEMORY")
        app.forget(mids[0])
        assert selected(app) is None
        app.chat("SYNTHETIC same question after withdrawal?", privacy="PROJECT", message_id="after.withdrawal")
        assert supplied_notes(requests[-1]) == []
    record_property("scope", "Actual DEV Store/G/HTTP fixture; real provider/human/long life NOT_RUN")


@pytest.mark.parametrize("independent", [True, False, 'cut'])
def test_two_prefix_failures_preserve_independent_whole_word_recall(tmp_path, independent, monkeypatch):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        source_ids = notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        advance(app)
        old, method = selected(app)
        assert method == "UNICODE_WORDS"
        # A literal shadow can answer LYRA without using a lesson. It cannot
        # establish that the replacement preserves an independent success.
        notes(app, ("LYRA" if not independent else "其他安排",), prefix="later")
        if independent == 'cut':
            assess = growth.assess

            def interrupt(*args, **kwargs):
                assess(*args, **kwargs)
                raise RuntimeError("cut after suspension")

            with monkeypatch.context() as fixture:
                fixture.setattr(growth, 'assess', interrupt)
                with pytest.raises(RuntimeError, match="cut after suspension"):
                    growth.slice("project-work")
            assert selected(app) is None
    with LifeApplication(home, clock=clock) as app:
        growth = app.runtime.work.note_retrieval_growth
        result = growth.slice("project-work")
        assert len(app.runtime.store.all('strategy_assessments')) == 1
        assert selected(app) is None
        assert app.runtime.store.db.execute("SELECT state FROM lessons WHERE record_id=?", (old,)).fetchone()[0] == "SUSPENDED"
        if not independent:
            assert result["note_retrieval"] == "CHECKED"
            return
        assert result["note_retrieval"] == "OFFERED_TO_C"
        advance(app)
        lesson, method = selected(app)
        assert method != "UNICODE_WORDS" and lesson != old
        later, = notes(app, ("ＭＩＲＡＧＥ",), prefix="unseen")
    with (relay(home, "CHAT", renderer=render_from_supplied_sources,
                meaning_builder=lambda req: {"recall_query_terms": [req["role_input"]["dialogue"]["text"]],
                                              "recall_saved_note": True}) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        for question, expected in (("ORION", source_ids[0]), ("LYRA", source_ids[2]), ("MIRAG", later)):
            app.chat(question, privacy="PROJECT")
            assert [n["memory_id"] for n in supplied_notes(calls[-1])] == [expected]
        app.forget(source_ids[2])
        assert selected(app) is None


def test_counterexample_suspends_original_lesson_then_later_study_can_choose_different_method(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        advance(app)
        assert selected(app)[1] == "UNICODE_WORDS"
        old = app.runtime.store.db.execute("SELECT * FROM lessons WHERE task_class=?", (DOMAIN,)).fetchone()
        notes(app, ("ＡＬＰＨＡＢＥＴ", "ＢＥＴＡＭＡＸ", "ＧＡＭＭＡＲＡＹ"), prefix="changed")
        result = growth.slice("project-work")
        assert app.runtime.store.one("lessons", old["lesson_id"])["state"] == "SUSPENDED"
        assert result["note_retrieval"] == "OFFERED_TO_C"
        assert selected(app) is None
        advance(app)
        assert selected(app)[1] == "JOIN"
        assert app.runtime.store.one("lessons", old["lesson_id"])["state"] == "SUSPENDED"
        before = len(app.runtime.store.all("jobs"))
        assert growth.slice("project-work") is None
        assert len(app.runtime.store.all("jobs")) == before
        assert not app.runtime.store.all("actions") and not app.runtime.store.all("cognitive_requests")


def test_successful_replay_does_not_replace_an_observed_retrieval_miss(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice('project-work')
        advance(app)
        lesson_record, method = selected(app)
        later, = notes(app, ('ＡＬＴＡＩＲ',), prefix='observed-miss')
        snapshot = growth.evaluator.snapshot('project-work')
        lookup = growth.evaluator._normalized_lookup
        was_observed = False

        def miss_once(candidate, terms, window):
            nonlocal was_observed
            if candidate == method and tuple(terms) == ('ALTAIR',) and not was_observed:
                was_observed = True
                return []
            return lookup(candidate, terms, window)

        monkeypatch.setattr(growth.evaluator, '_normalized_lookup', miss_once)
        assert growth._review(snapshot, candidates=((later, ('ALTAIR',)),)) == {
            'note_retrieval':'DEFER', 'reason':'NOTE_STRATEGY_EXECUTION_MISMATCH'}

        store = app.runtime.store
        assert was_observed and not store.all('strategy_assessments')
        assert selected(app) == (lesson_record, method)
        records = RecordService(store)
        row = store.db.execute("SELECT r.record_id FROM continuity_records r JOIN events e ON e.event_id=r.event_id "
                               "WHERE e.kind='world.execution_mismatch'").fetchone()
        assert row is not None
        assert records.read(row[0])['payload'] == {
            'kind': 'EXECUTION_MISMATCH', 'adapter': DOMAIN,
            'actual_result_digest': digest([]), 'expected_result_digest': digest([later]),
        }
        assert growth._review(snapshot, candidates=((later, ('ALTAIR',)),)) is None
        app.forget(later)
        assert store.one('continuity_records', row[0])['lifecycle'] == 'DELETED'
        assert not store.all('cognitive_requests')


def test_snapshot_change_does_not_recredit_the_same_later_note(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        advance(app)
        identity = app.runtime.identity_id
        later, = notes(app, ("ＡＬＴＡＩＲ",), prefix="same-outcome")
        snapshot = growth.evaluator.snapshot("project-work")
        growth._review(snapshot, candidates=((later, ("ALTAIR",)),))
        assert len(app.runtime.store.all("strategy_assessments")) == 1

    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        store = app.runtime.store
        growth = app.runtime.work.note_retrieval_growth

        def review(candidates):
            snapshot = growth.evaluator.snapshot("project-work")
            growth._review(snapshot, candidates=candidates)

        save(app, text="An unrelated literal note", privacy="PROJECT", request_id="unrelated")
        review(((later, ("ALTAIR",)),))
        assert len(store.all("strategy_assessments")) == 1

        new, = notes(app, ("ＳＩＲＩＵＳ",), prefix="independent-outcome")
        review(((later, ("ALTAIR",)), (new, ("SIRIUS",))))
        assessments = store.all("strategy_assessments")
        assert len(assessments) == 2
        actual = {tuple(RecordService(store).read(row["record_id"])["payload"]["result"]["cases"][0]["actual"])
                  for row in assessments}
        assert actual == {(later,), (new,)}


@pytest.mark.parametrize("legacy_proof", (False, True))
def test_interrupted_review_keeps_the_first_observed_result(tmp_path, monkeypatch, legacy_proof):
    from nana_core.continuity.world_loop.learning import EpisodeLearning

    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        trained = notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        advance(app)
        lesson = selected(app)
        later, = notes(app, ("ＡＬＴＡＩＲ",), prefix="interrupted-review")
        snapshot = growth.evaluator.snapshot("project-work")

        def interrupt(*args, **kwargs):
            raise RuntimeError("interrupted before independent evaluation")

        with monkeypatch.context() as fixture:
            fixture.setattr(EpisodeLearning, "assess", interrupt)
            with pytest.raises(RuntimeError, match="interrupted before independent evaluation"):
                if legacy_proof:
                    review_key = digest([app.runtime.config.entity_id, "project-work", snapshot["stamp"]])
                    growth.assess(lesson, snapshot, ("ALTAIR",), "counter." + review_key[:24])
                else:
                    fixture.setattr(growth.evaluator, "_normalized_lookup", lambda *_: [])
                    growth._review(snapshot, candidates=((later, ("ALTAIR",)),))

    with LifeApplication(home, clock=clock) as app:
        growth = app.runtime.work.note_retrieval_growth
        snapshot = growth.evaluator.snapshot("project-work")
        unrelated = next(note for note in snapshot["notes"] if note["memory_id"] == trained[0])
        lookup = growth.evaluator._normalized_lookup
        first = True

        def different_retry(method, terms, current_snapshot):
            nonlocal first
            if first:
                first = False
                return [unrelated]
            return lookup(method, terms, current_snapshot)

        monkeypatch.setattr(growth.evaluator, "_normalized_lookup", different_retry)
        assert growth._review(snapshot, candidates=((later, ("ALTAIR",)),)) == {
            "note_retrieval": "DEFER", "reason": "NOTE_STRATEGY_EXECUTION_MISMATCH",
        }
        store = app.runtime.store
        row = store.db.execute(
            "SELECT r.record_id FROM continuity_records r JOIN events e ON e.event_id=r.event_id "
            "WHERE e.kind='world.execution_mismatch'"
        ).fetchone()
        actual = [trained[0]] if legacy_proof else []
        assert RecordService(store).read(row[0])["payload"]["actual_result_digest"] == digest(actual)
        assert selected(app) == lesson and not store.all("strategy_assessments")
        assert growth._review(snapshot, candidates=((later, ("ALTAIR",)),)) is None


def test_source_change_and_scope_bound_are_unknown_not_false_training_answers(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        snapshot = growth.evaluator.snapshot("project-work")
        case = case_for(snapshot, ("ORION",), "heldout")
        notes(app, ("NEW-NOTE",), prefix="changed")
        with pytest.raises(CoreError, match="NOTE_STRATEGY_SOURCE_CHANGED"):
            growth.evaluator.evaluate("JOIN", (case,))
        for i in range(16):
            notes(app, (f"EXTRA{i}",), prefix="extra" + str(i))
        assert growth.slice("project-work")["reason"] == "NOTE_STRATEGY_SCOPE_BOUND"
        assert not app.runtime.store.all("lessons")
        assert not app.runtime.store.all("experiences")


def test_pause_and_personal_notes_do_not_create_a_study(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        app.pause()
        assert app.runtime.work.note_retrieval_growth.slice("project-work") is None
        assert not app.runtime.store.all("experiences")


@pytest.mark.parametrize("admitted", (False, True))
def test_restart_offers_the_checkpointed_note_study_before_reprobing(tmp_path, monkeypatch, admitted):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        note_ids = notes(app)
        runtime = app.runtime
        identity = runtime.identity_id
        growth = runtime.work.note_retrieval_growth

        submit = type(runtime).submit

        def interrupt(owner, event):
            if admitted:
                submit(owner, event)
            raise RuntimeError("cut during D admission of the note study")

        with monkeypatch.context() as fixture:
            fixture.setattr(type(runtime), "submit", interrupt)
            with pytest.raises(RuntimeError, match="cut during D admission"):
                growth.slice("project-work")
        checkpoint = runtime.store.db.execute(
            "SELECT record_id, target_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' "
            "AND target_id LIKE 'learn.note-retrieval.%'"
        ).fetchone()
        records = RecordService(runtime.store)
        spec = records.read(checkpoint["record_id"])["payload"]["spec"]
        support = set(records.support(checkpoint["record_id"]))
        queued = runtime.store.db.execute(
            "SELECT queue_id FROM runtime_queue WHERE source_key LIKE 'local.note-retrieval.%'"
        ).fetchone()
        assert bool(queued) == admitted

    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        assert runtime.identity_id == identity
        growth = runtime.work.note_retrieval_growth
        snapshot = growth.evaluator.snapshot("project-work")
        candidates = tuple(zip(reversed(note_ids), (("LYRA",), ("ATLAS",), ("ORION",))))
        offer = growth._review(snapshot, candidates=candidates)
        assert offer["note_retrieval"] == "OFFERED_TO_C"
        if queued:
            assert offer["queue_id"] == queued[0]
        assert growth.service().specs[checkpoint["target_id"]].model_dump(mode="json") == spec
        queue = runtime.store.one("runtime_queue", offer["queue_id"])
        cause = json.loads(queue["cause_json"])[0]["reference_id"]
        cue_support = runtime.store.db.execute(
            "SELECT parent_id FROM memory_dependencies WHERE memory_id=? AND parent_kind='MEMORY'", (cause,)
        ).fetchall()
        assert {row[0] for row in cue_support} == support
        assert growth._review(snapshot, candidates=candidates) is None
        assert len(runtime.store.all("experiences")) == 1
        advance(app)
        assert selected(app)[1] == "UNICODE_WORDS"
        assert len([row for row in runtime.store.all("experiences") if row["outcome"] == "FAILURE"]) == 1
        assert not runtime.store.all("cognitive_requests")


@pytest.mark.parametrize("reordered", (False, True))
def test_restart_before_study_checkpoint_binds_each_lookup_to_its_own_proof(tmp_path, monkeypatch, reordered):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        mids = notes(app)
        runtime = app.runtime
        identity = runtime.identity_id
        growth = runtime.work.note_retrieval_growth
        transaction = type(runtime.store).transaction
        probes = tuple(zip(mids, (("ORION",), ("ATLAS",), ("LYRA",))))

        def interrupt(store, kind, *args, **kwargs):
            if kind == "living.note_retrieval_spec":
                raise RuntimeError("cut before publishing the study checkpoint")
            return transaction(store, kind, *args, **kwargs)

        with monkeypatch.context() as fixture:
            fixture.setattr(type(runtime.store), "transaction", interrupt)
            with pytest.raises(RuntimeError, match="cut before publishing"):
                growth._review(growth.evaluator.snapshot("project-work"), candidates=probes)
        first, = runtime.store.all("experiences")
        assert first["outcome"] == "FAILURE"
        assert not runtime.store.db.execute(
            "SELECT 1 FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id LIKE 'learn.note-retrieval.%'"
        ).fetchone()

    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        assert runtime.identity_id == identity
        growth = runtime.work.note_retrieval_growth
        retry = tuple(reversed(probes)) if reordered else probes
        snapshot = growth.evaluator.snapshot("project-work")
        result = growth._review(snapshot, candidates=retry)
        assert result["note_retrieval"] == "OFFERED_TO_C"
        experiences = runtime.store.all("experiences")
        assert len(experiences) == (2 if reordered else 1)
        assert runtime.store.one("experiences", first["experience_id"]) == first
        proof = next(row for row in experiences if row["experience_id"] != first["experience_id"]) if reordered else first
        checkpoint = runtime.store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id LIKE 'learn.note-retrieval.%'"
        ).fetchone()
        records = RecordService(runtime.store)
        assert set(records.support(checkpoint[0])) == {
            proof["result_memory_id"], proof["verification_memory_id"],
        }
        spec = records.read(checkpoint[0])["payload"]["spec"]
        assert tuple(spec["practice"][0]["data"]["terms"]) == retry[0][1]
        assert growth._review(snapshot, candidates=retry) is None
        assert not runtime.store.all("cognitive_requests")


@pytest.mark.parametrize(('later_checkpoint','selected_before_restart'),[
    (None,False),('different-entity',False),('unsupported-profile',False),('eligible',False),('eligible',True),
])
def test_restart_recovers_the_original_proposal_or_choice_without_minting_lesson(tmp_path,monkeypatch,later_checkpoint,
                                                                                 selected_before_restart):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        offered = growth.slice("project-work")
        assert offered['note_retrieval'] == 'OFFERED_TO_C'
        prior_cycle = None
        if selected_before_restart:
            # Stop the original C → G handoff after committing C's choice.
            with monkeypatch.context() as patch:
                patch.setattr(growth.service(),'after_cycle',lambda *_: None)
                prior_cycle = app.runtime.step()['cycle']
            assert prior_cycle.intention.behavior == 'LEARN'
            assert app.runtime.store.one('runtime_queue',offered['queue_id'])['state'] == 'DONE'
            assert app.runtime.store.one('subject_intentions',prior_cycle.intention_id)['state'] == 'PENDING'
        assert not app.runtime.store.all("lessons")
        assert not app.runtime.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()
        identity = app.runtime.identity_id
        row = app.runtime.store.db.execute(
            "SELECT * FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id LIKE 'learn.note-retrieval.%'"
        ).fetchone()
        original_key = row['target_id']
        if later_checkpoint:
            records = RecordService(app.runtime.store)
            source = records.read(row['record_id'])['payload']
            if later_checkpoint == 'different-entity':
                records.memory.entity('other-reader','PERSON')
                source = {**source,'entity_id':'other-reader'}
            elif later_checkpoint == 'unsupported-profile':
                source = {**source,'kind':'future-note-evaluator'}
            with app.runtime.store.transaction('fixture.other_note_checkpoints') as tx:
                for i in range(16):
                    key = f'learn.note-retrieval.fixture.{i}'
                    records.create(tx,kind='RUNTIME_WORK',scope='project-work',target_id=key,
                        records=(row['record_id'],),payload={**source,'spec':{**source['spec'],'learning_key':key}})
    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        assert not app.runtime.store.all("lessons")
        restored = set(app.runtime.work.note_retrieval_growth.restored_specs)
        if later_checkpoint == 'eligible':
            assert original_key in restored
            assert len(app.runtime.work.open_learning.specs) == 16
        else:
            assert restored == {original_key}
        if prior_cycle:
            growth = app.runtime.work.note_retrieval_growth
            assert not app.runtime.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()
            growth.slice('project-work')
            growth.slice('project-work')
            cycles = app.runtime.store.db.execute('SELECT cycle_id FROM subject_cycles WHERE subject_event_id=?',
                                                 (prior_cycle.event_id,)).fetchall()
            assert [cycle[0] for cycle in cycles] == [prior_cycle.cycle_id]
        advance(app)
        assert selected(app)[1] == "UNICODE_WORDS"
        records = RecordService(app.runtime.store)
        jobs = [row for row in app.runtime.store.all('jobs') if row['work_kind']=='LEARNING']
        assert [(records.read(row['record_id'])['target_id'],row['state']) for row in jobs] == [(original_key,'DONE')]


def test_unfinished_note_study_recovers_ahead_of_newer_eligible_checkpoints(tmp_path):
    home = tmp_path / 'home'
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        app.runtime.step()
        store = app.runtime.store
        identity = app.runtime.identity_id
        job = store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        assert job['state'] == 'WAITING'
        records = RecordService(store)
        key = records.read(job['record_id'])['target_id']
        checkpoint = store.db.execute("SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=?", (key,)).fetchone()[0]
        body = records.read(checkpoint)['payload']
        with store.transaction('fixture.newer_note_checkpoints') as tx:
            for i in range(16):
                later = f'learn.note-retrieval.fixture.{i}'
                records.create(tx,kind='RUNTIME_WORK',scope='project-work',target_id=later,
                    records=(checkpoint,),payload={**body,'spec':{**body['spec'],'learning_key':later}})

    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        advance(app)
        jobs = [row for row in app.runtime.store.all('jobs') if row['work_kind'] == 'LEARNING']
        assert [(row['job_id'],row['state']) for row in jobs] == [(job['job_id'],'DONE')]
        assert selected(app)[1] == 'UNICODE_WORDS'
        assert not app.runtime.store.all('cognitive_requests')


def test_restart_restores_supported_note_study_past_retired_checkpoints(tmp_path):
    from nana_core.continuity.memory import MemoryService

    home = tmp_path / 'home'
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        runtime = app.runtime
        assert runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        runtime.step()
        store = runtime.store
        records = RecordService(store)
        job = store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        assert job['state'] == 'WAITING'
        key = records.read(job['record_id'])['target_id']
        checkpoint = store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=?", (key,)
        ).fetchone()[0]
        body = records.read(checkpoint)['payload']
        withdrawn = notes(app, ('ＲＥＴＩＲＥＤ',), prefix='retired-checkpoint')[0]
        with store.transaction('fixture.retired_note_checkpoints') as tx:
            stale = [records.create(tx, kind='RUNTIME_WORK', scope='project-work', target_id=key,
                        records=(checkpoint,), memories=(withdrawn,), payload=body) for _ in range(16)]
        MemoryService(store, runtime.authority).set_lifecycle(withdrawn, 'SUPPRESSED', runtime.authority)
        assert records.current_support(checkpoint)
        assert all(not records.current_support(record) for record in stale)
        identity = runtime.identity_id

    with LifeApplication(home, clock=clock) as app:
        assert app.runtime.identity_id == identity
        advance(app)
        finished = app.runtime.store.one('jobs', job['job_id'])
        assert finished['state'] == 'DONE'
        assert selected(app)[1] == 'UNICODE_WORDS'
        later = notes(app, ('ＡＬＴＡＩＲ',), prefix='after-checkpoint-recovery')[0]

    with (
        relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('ALTAIR',)) as (router, requests),
        LifeApplication(home, clock=clock, router=router) as app,
    ):
        app.pause()
        reply = app.chat('SYNTHETIC what did the later note say?', privacy='PROJECT', message_id='recovered.study')
        assert app.runtime.identity_id == identity
        assert [note['memory_id'] for note in supplied_notes(requests[-1])] == [later]
        assert 'ＡＬＴＡＩＲ' in reply['text']


def test_later_verified_reuse_settles_original_s3_need_and_counterexample_reopens_it(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        advance(app)
        assert (
            project_need(app.runtime.store, DOMAIN, scope="project-work", privacy_classes=("PROJECT",)).state == "OPEN"
        )
        notes(app, ("ＡＬＰＨＡＢＥＴ", "ＢＥＴＡＭＡＸ", "ＧＡＭＭＡＲＡＹ"), prefix="counter")
        growth.slice("project-work")
        advance(app)
        assert selected(app)[1] == "JOIN"
        clock.advance(SECOND)
        notes(app, ("ＡＮＤＲＯＭＥＤＡ",), prefix="independent-later")
        growth.slice("project-work")
        assert (
            project_need(app.runtime.store, DOMAIN, scope="project-work", privacy_classes=("PROJECT",)).state
            == "SETTLED"
        )
        assessments = app.runtime.store.all("strategy_assessments")
        assert [a["verdict"] for a in assessments] == ["COUNTEREXAMPLE", "SUCCESS"]
        from nana_core.continuity.subject.contracts import SubjectInput

        cue = app.runtime.store.db.execute(
            "SELECT memory_id FROM memories WHERE predicate_key LIKE 'concern.note-retrieval.%' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        cycle = app.runtime.subject.run(
            SubjectInput(
                domain="SOURCED_LIFE",
                source_key="local.settled-retrieval",
                kind="WAKE",
                origin="SELF_WAKE",
                entity_id="project-user",
                scope="project-work",
                privacy_class="PROJECT",
                source_memory_ids=(cue,),
                task_class=DOMAIN,
                observed_at_us=clock.utc_now_us(),
            )
        )
        assert cycle.experience_need.state == "SETTLED" and cycle.intention.behavior == "WATCH"

        app.forget(RecordService(app.runtime.store).support(selected(app)[0])[0])
        assert selected(app) is None


def test_evaluator_oracle_and_entity_binding_are_not_provider_self_scores(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        snapshot = growth.evaluator.snapshot("project-work")
        case = case_for(snapshot, ("ORION",), "correct")
        false_case = case.model_copy(update={"expected": []})
        with pytest.raises(CoreError, match="NOTE_STRATEGY_ORACLE_MISMATCH"):
            growth.evaluator.evaluate("JOIN", (false_case,))
        growth.slice("project-work")
        advance(app)
        assert selected(app)
        assert (
            qualified_method(app.runtime.store, app.runtime.authority, "another-person", "project-work", ("PROJECT",))
            is None
        )


def test_unknown_practice_is_parked_without_adoption_or_automatic_retry(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        growth.slice("project-work")
        app.runtime.step()
        original = growth.evaluator.practice_evaluate

        def unavailable(*_):
            raise CoreError("NOTE_RECALL_TIME_BOUND")

        growth.evaluator.practice_evaluate = unavailable
        advance(app, 8)
        job = app.runtime.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        assert job["state"] == "UNKNOWN" and job["cursor"] == 2
        assert selected(app) is None
        growth.evaluator.practice_evaluate = original
        advance(app, 8)
        assert app.runtime.store.one("jobs", job["job_id"])["state"] == "UNKNOWN"
        assert not app.runtime.store.all("lessons")


def test_explicit_personal_notes_never_enter_project_self_study(tmp_path):
    from nana_core.life.config import load_config, update_config
    from nana_core.life.surfaces import SurfaceBinding

    home = tmp_path / "home"
    initialize(home, active=0)
    config = load_config(home)
    binding = SurfaceBinding(
        binding_id="private.notes",
        platform="cloud.local",
        surface="chat.direct",
        adapter="shadow.local",
        permitted_privacy=("PUBLIC", "PROJECT", "PERSONAL"),
        allow_personal_retention=True,
        personal_retention_consent_ref="synthetic-fixture-only",
    )
    update_config(
        home,
        config.model_copy(update={"surface_bindings": (binding,), "revision": config.revision + 1}),
        expected_revision=config.revision,
    )
    with LifeApplication(home, clock=VirtualClock()) as app:
        for i, word in enumerate(("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡ")):
            save(
                app,
                text="SYNTHETIC PRIVATE " + word,
                privacy="PERSONAL",
                request_id="private." + str(i),
                surface_binding_id=binding.binding_id,
            )
        growth = app.runtime.work.note_retrieval_growth
        assert growth.evaluator.snapshot("project-work")["notes"] == []
        assert growth.slice("project-work") is None
        assert not app.runtime.store.all("experiences")


def test_partial_offer_recovery_does_not_duplicate_experience_or_self_wake(tmp_path, monkeypatch):
    home = tmp_path / "home"
    initialize(home, active=0)
    with LifeApplication(home, clock=VirtualClock()) as app:
        notes(app)
        growth = app.runtime.work.note_retrieval_growth
        submit = app.runtime.submit

        def lost_receipt(event):
            submit(event)
            raise RuntimeError("SYNTHETIC lost local offer receipt")

        monkeypatch.setattr(app.runtime, "submit", lost_receipt)
        with pytest.raises(RuntimeError, match="lost local offer"):
            growth.slice("project-work")
        count = len(app.runtime.store.all("experiences"))
        queued = len(app.runtime.store.all("runtime_queue"))
        app.runtime.clock.source.advance(SECOND)
        monkeypatch.setattr(app.runtime, "submit", submit)
        growth.slice("project-work")
        assert len(app.runtime.store.all("experiences")) == count
        assert len(app.runtime.store.all("runtime_queue")) == queued
        advance(app)
        assert selected(app)[1] == "UNICODE_WORDS"


@pytest.mark.parametrize('limit',[16,32])
def test_render_reuses_its_literal_miss_before_qualified_normalized_lookup(tmp_path,monkeypatch,limit):
    from nana_core.continuity.memory import MemoryService
    from .test_retrieval_growth_expanded import initialize_expanded,fillers
    home=tmp_path/'home';clock=VirtualClock()
    if limit==32:initialize_expanded(home)
    else:initialize(home,active=0)
    with LifeApplication(home,clock=clock) as app:
        notes(app)
        if limit==32:fillers(app)
        app.runtime.work.note_retrieval_growth.slice('project-work');advance(app)
        assert selected(app)[1]=='UNICODE_WORDS'
        later=notes(app,('ＡＬＴＡＩＲ',),prefix='different-later')[0]
    with relay(home,'CHAT',renderer=render_from_supplied_sources,recall_query_terms=('ALTAIR',)) as (router,requests), LifeApplication(home,clock=clock,router=router) as app:
        app.pause();calls=[];original=MemoryService.literal_notes
        def observed(service,**kwargs):
            if kwargs.get('terms')==('ALTAIR',):calls.append(kwargs)
            return original(service,**kwargs)
        monkeypatch.setattr(MemoryService,'literal_notes',observed)
        app.chat('SYNTHETIC later agreement?',privacy='PROJECT',message_id='single.miss')
        assert [n['memory_id'] for n in supplied_notes(requests[-1])]==[later]
        assert len(calls)==1,calls
        # A newly available actual literal source still wins; qualified
        # normalization never displaces the original literal-first contract.
        literal=notes(app,('ALTAIR',),prefix='literal-later')[0];calls.clear()
        app.chat('SYNTHETIC later literal agreement?',privacy='PROJECT',message_id='literal.first')
        assert [n['memory_id'] for n in supplied_notes(requests[-1])]==[literal]
        assert len(calls)==1,calls
        assert [r['cognitive_role'] for r in requests]==['INTERPRET','SOCIAL','INTERPRET','SOCIAL']
        assert not app.runtime.store.all('actions')


def test_qualified_note_recall_keeps_all_explicit_terms(tmp_path):
    home = tmp_path/'home'
    clock = VirtualClock()
    initialize(home, active=0)
    with LifeApplication(home, clock=clock) as app:
        notes(app)
        app.runtime.work.note_retrieval_growth.slice('project-work')
        advance(app)
        method = selected(app)
        assert method[1] == 'UNICODE_WORDS'
        joint, only_name, only_project = notes(
            app, ('ＡＬＴＡＩＲ ＭＩＲＲＯＲ', 'ＡＬＴＡＩＲ', 'ＭＩＲＲＯＲ'), prefix='held-out-joint',
        )

    with (relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('ALTAIR','MIRROR'),
                meaning_builder=lambda _: {'recall_saved_note': True}) as (router, requests),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        text = 'What note did I save about ALTAIR and MIRROR?'
        reply = app.chat(text, privacy='PROJECT', message_id='joint-lookup')
        assert reply['judgment'] == 'WATCH'
        assert [note['memory_id'] for note in supplied_notes(requests[-1])] == [joint]
        app.forget(joint)
        assert selected(app) == method
        reply = app.chat(text, privacy='PROJECT', message_id='joint-withdrawn')
        assert reply['judgment'] == 'ASK'
        assert not supplied_notes(requests[-1])
        assert not {only_name, only_project} & set(requests[-1]['source_context_refs'])
        assert len(requests) == 4 and not app.runtime.store.all('actions')


def test_explicit_cues_induce_a_new_title_mapping_and_original_g_retires_it(tmp_path):
    from nana_core.continuity.context import search_saved_notes
    from nana_core.life.control import dispatch

    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()

    def teach(app, name, title=None):
        return dispatch(app, {'operation': 'memory-note', 'privacy': 'PROJECT', 'surface_binding_id': None,
            'request_id': name.encode().hex(), 'request_digest': digest(name), 'target_id': None,
            'text': (title or '排班·' + name) + '\n星期三', 'recall_cue': name + '组值班'})['memory_id']

    def find(app, term):
        r = app.runtime
        return search_saved_notes(r.store, r.authority, r.config.entity_id, r.config.scopes, ('PROJECT',), (term,))[0]

    with LifeApplication(home, clock=clock) as app:
        identity = app.runtime.identity_id
        growth = app.runtime.work.note_retrieval_growth
        for name in ('晨星', '林海', '远山'):
            teach(app, name)
        assert not find(app, '晨星组值班')
        growth.slice('project-work')
        assert not app.runtime.store.all('jobs')
        teach(app, '小溪')
        assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        app.runtime.step()
    with LifeApplication(home, clock=clock) as app:
        advance(app)
        lesson, method = selected(app)
        assert method.startswith('NOTE_MAP_')
        job, = app.runtime.store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
        results = RecordService(app.runtime.store).read(job[0])['payload']['results']
        assert results['BASELINE']['passed'] == 0 and results['PRACTICE']['passed'] == 2
        assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
        assert not app.runtime.store.all('cognitive_requests')
        unseen = save(app, text='排班·白鹭\n周日傍晚', privacy='PROJECT', request_id='new.note')['memory_id']
    with (relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('白鹭组值班',))
          as (router, calls), LifeApplication(home, clock=clock, router=router) as app):
        assert app.runtime.identity_id == identity
        answer = app.chat('白鹭组值班是什么时候？', privacy='PROJECT', message_id='unseen')
        assert '周日傍晚' in answer['text'] and len(calls) == 2
        assert [n['memory_id'] for n in supplied_notes(calls[-1])] == [unseen]
        assert not find(app, '白鹭组会议')
        teach(app, '白鹭', '代班·白鹭')
        assert not find(app, '白鹭组值班')
        app.runtime.work.note_retrieval_growth.slice('project-work')
        assert selected(app) is None
        assert app.runtime.store.db.execute("SELECT state FROM lessons WHERE record_id=?", (lesson,)).fetchone()[0] == 'SUSPENDED'
        assert not find(app, '晨星组值班') and find(app, '排班·晨星')


def test_learned_recall_recombines_two_roles_under_a_recording_date(tmp_path):
    from datetime import datetime, timezone
    from nana_core.life.control import dispatch
    from nana_core.life.config import update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation

    home = tmp_path / 'life'
    cfg = initialize(home, active=0)
    space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                           surface='chat.direct', adapter='shadow.local')
    update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'surface_bindings':(space,),
                                               'provider_calls_per_day':13}),
                  expected_revision=cfg.revision)
    clock = VirtualClock(int(datetime(2026, 11, 14, 12, tzinfo=timezone.utc).timestamp()) * SECOND)
    with LifeApplication(home, clock=clock) as app:
        notes(app, (f'log {i}' for i in range(18)), prefix='unrelated')
        for i, (city, person) in enumerate([('南京','星野'),('杭州','山川'),('长沙','飞鸟'),('大理','浮云')]):
            dispatch(app, {'operation':'memory-note','privacy':'PROJECT','surface_binding_id':None,
                'request_id':f'location.{i}','request_digest':digest([city,person]),'target_id':None,
                'text':f'接站·{person}@{city}\n以当天通知为准','recall_cue':f'{city}和{person}在哪里会合'})
        growth = app.runtime.work.note_retrieval_growth
        assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        advance(app)
        lesson, method = selected(app)
        assert method.startswith('NOTE_MAP_') and not app.runtime.store.all('cognitive_requests')
        # Neither new combination has a cue or a training label.
        save(app, text='接站·山川@南京\n旧码头', privacy='PROJECT', request_id='old')
    clock.advance(86400 * SECOND)
    with LifeApplication(home, clock=clock) as app:
        expected = save(app, text='接站·山川@南京\n东站', privacy='PROJECT', request_id='current')['memory_id']
        save(app, text='接站·南京@山川\n角色相反', privacy='PROJECT', request_id='reversed')
    with (relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('南京和山川在哪里会合',),
                meaning_builder=lambda _: {'recall_saved_note':True}) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        # Both matching dates must survive projection, so no undated guess.
        from nana_core.continuity.context import search_saved_notes
        r = app.runtime
        assert search_saved_notes(r.store, r.authority, r.config.entity_id, r.config.scopes,
                                  ('PROJECT',), ('南京和山川在哪里会合',)) == ([], (), None)
        reply = app.chat('2026-11-15 记下的，南京和山川在哪里会合？',
                         privacy='PROJECT', message_id='joint')
        assert [n['memory_id'] for n in supplied_notes(calls[-1])] == [expected]
        assert '东站' in reply['text'] and len(calls) == 2
        assert lesson in RecordService(app.runtime.store).read(reply['cycle_record_id'])['payload']['context_fit']['source_record_ids']


    with (relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('山川', '南京'),
                meaning_builder=lambda _: {'recall_saved_note':True}) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        reply = app.chat('今天记下的，南京和山川在哪里会合', privacy='PROJECT', message_id='roles')
        assert '东站' in reply['text'] and [n['memory_id'] for n in supplied_notes(calls[-1])] == [expected]

    with (relay(home, 'CHAT', renderer=render_from_supplied_sources,
                meaning_builder=lambda _: {'recall_saved_note': True}) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()

        def lookup(key, *parts):
            sequence = app.surfaces.receive_sequence(tuple(SurfaceObservation(
                binding_id=space.binding_id, event_id=f'{key}.{i}', text=text)
                for i, text in enumerate(parts)))
            return sequence['results'][-1]

        reply = lookup('edited', '今天记下的', '不是今天，是昨天', '南京和山川', '在哪里会合')
        assert '旧码头' in reply['text'] and '东站' not in str(calls[-1])
        assert lesson in RecordService(app.runtime.store).read(reply['cycle_record_id'])['payload']['context_fit']['source_record_ids']
        broken = lookup('cut', '昨天记下的', '南京和山', '川在哪里会合')
        assert broken['judgment'] == 'ASK' and not supplied_notes(calls[-1])


def test_recall_learns_which_person_field_belongs_to_the_question(tmp_path):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        for i, (show, person) in enumerate((('海棠','木棉'),('春分','白杨'),('立夏','青枫'),('秋雨','小满'))):
            save(app, text=f'剧目·{show}\n场记：{person}\n后台', privacy='PROJECT', request_id=f'line.{i}',
                 recall_cue=f'{person}跟{show}走哪边', request_digest=digest([show, person]))
        growth = app.runtime.work.note_retrieval_growth
        assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        advance(app)
        lesson, method = selected(app)
        assert method.startswith('NOTE_MAP_')
        assert not app.runtime.store.all('cognitive_requests')
        # Same title and same person appear in both records, but with different roles.
        for i, (recorder, driver, place) in enumerate((('飞鸟','山川','北门'),('山川','飞鸟','南门'))):
            save(app, text=f'剧目·银河\n场记：{recorder}\n司机：{driver}\n{place}',
                 privacy='PROJECT', request_id=f'new.{i}')
    def interpret(request):
        return {'recall_saved_note':True, 'recall_query_terms':[request['role_input']['dialogue']['text']]}
    with (relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        reply = app.chat('山川跟银河走哪边', privacy='PROJECT')
        assert '南门' in reply['text'] and '北门' not in str(calls[-1])
        assert lesson in RecordService(app.runtime.store).read(reply['cycle_record_id'])['payload']['context_fit']['source_record_ids']
        assert app.chat('飞鸟跟银河走哪边', privacy='PROJECT')['judgment'] == 'WATCH'
        assert '北门' in supplied_notes(calls[-1])[0]['text']
        assert app.chat('海风跟银河走哪边', privacy='PROJECT')['judgment'] == 'ASK'
        assert not supplied_notes(calls[-1]) and len(calls)==6
        # Same title, but a new correction contradicts the role mapping.
        save(app, text='剧目·银河\n司机：海风\n西门', privacy='PROJECT', request_id='veto',
             recall_cue='海风跟银河走哪边', request_digest=digest(['veto']))
        assert app.chat('山川跟银河走哪边', privacy='PROJECT')['judgment'] == 'ASK'
        assert not supplied_notes(calls[-1])


def test_explicit_exchange_link_repairs_a_repeat_before_any_generalization(tmp_path):
    from nana_core.life.config import update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation

    home = tmp_path / 'life'
    cfg = initialize(home, active=0)
    surface = SurfaceBinding(binding_id='test.space', platform='nana.space',
                             surface='chat.direct', adapter='shadow.local')
    update_config(home, cfg.model_copy(update={'revision': cfg.revision + 1, 'surface_bindings': (surface,),
                                            'provider_calls_per_day': 48, 'provider_calls_per_hour': 48,
                                            'per_provider_calls_per_day': 48}),
                  expected_revision=cfg.revision)
    clock = VirtualClock()

    def ask(app, key, text, thread='team', retain=False):
        return app.surfaces.receive(SurfaceObservation(binding_id=surface.binding_id,
            event_id=key, thread_id=thread, text=text, retain_shared_life=retain))

    def interpret(request):
        text = request['role_input']['dialogue']['text']
        if '海风' not in text:
            return {}
        person = next(json.loads(b['data_json']) for b in json.loads(request['context_json'])['blocks']
                      if b['kind'] == 'PERSON_SELF')
        cues = [x['prior_lookup_cue'] for x in person['recent_exchanges'] if 'prior_lookup_cue' in x]
        for item in person['recent_exchanges']:
            if 'prior_lookup_cue' in item:
                assert item['prior_lookup_cue'] in item['user_statement']
                assert item['excerpt_ranges']['user_statement']['start'] > 0
                assert len(item['user_statement']) <= 384
        # Only the initial miss has a literal cue. Rephrasing must use the actual context.
        assert '西侧小厅' not in str(request)
        return {'recall_saved_note': True, 'recall_query_terms': cues or [text.split('，')[-1].split('在哪')[0]]}

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            subject = app.runtime.identity_id
            first = ask(app, 'initial', '排练记录。'*82+'海风演出，收尾碰头在哪？', retain=True)
            assert first['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            note = save(app, text='闭幕安排\n西侧小厅', privacy='PROJECT', request_id='finish',
                        surface_binding_id=surface.binding_id, request_digest=digest('finish'),
                        recall_exchange_id=first['recall_exchange_id'])
            # Retain enough chatter to displace the question from recent dialogue.
            for i in range(17):
                ask(app, f'chat{i}', f'第{i}个风筝理好了', retain=True)
            assert len(calls) == 36
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            assert app.runtime.identity_id == subject
            question = '海风散场以后咱们去哪里集合来着？'
            assert ask(app, 'elsewhere', question, thread='other')['judgment'] == 'ASK'
            hit = ask(app, 'same', question)
            assert '西侧小厅' in hit['text'] and hit['judgment'] == 'WATCH'
            assert not hit['raw_body_persisted'] and not selected(app)
            assert note['memory_id'] in calls[-1]['source_context_refs']
            app.forget(first['message_memory_id'])
            withdrawn = ask(app, 'withdrawn', question)
            assert (withdrawn['judgment'], withdrawn['render_state'], len(calls)) == ('ASK', 'UNVERIFIED_MODEL_WORDING', 42)
            assert '西侧小厅' not in str(calls[-1])
            assert not app.runtime.store.all('jobs')


def test_retained_recall_misses_can_be_corrected_by_reference_and_forgotten(tmp_path):
    from nana_core.life.config import update_config
    from nana_core.life.control import dispatch
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation

    home = tmp_path / 'life'
    config = initialize(home, active=0)
    surface = SurfaceBinding(binding_id='test.space', platform='nana.space',
                             surface='chat.direct', adapter='shadow.local')
    update_config(home, config.model_copy(update={'revision': config.revision + 1, 'surface_bindings': (surface,)}),
                  expected_revision=config.revision)
    clock = VirtualClock()

    def interpret(request):
        question = request['role_input']['dialogue']['text']
        return {'recall_saved_note': True, 'recall_query_terms': [question.removesuffix('在哪？')]}

    def ask(app, name):
        return app.surfaces.receive(SurfaceObservation(binding_id=surface.binding_id,
            event_id=name.encode().hex(), text=name + '小组彩排在哪？', retain_shared_life=True))

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            subject = app.runtime.identity_id
            for i, name in enumerate(('木棉', '白杨', '云杉', '银杏')):
                if i == 3:
                    # The last correction adds a new note after unrelated work.
                    # Only the earlier three corrections are outside the idle window.
                    clock.advance(SECOND)
                    records = RecordService(app.runtime.store)
                    with app.runtime.store.transaction('fixture.intervening_work') as tx:
                        for step in range(32):
                            records.create(tx, kind='RUNTIME_WORK', scope='project-work', target_id=f'work.{step}',
                                           memories=(receipt['memory_id'],), payload={'step': step})
                    clock.advance(SECOND)
                existing = (save(app, text=f'剧场·{name}\n二楼', privacy='PROJECT', request_id=f'saved.{i}')
                            if i % 2 == 0 else None)
                reply = ask(app, name)
                assert reply['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                feedback = {'operation': 'memory-note', 'request_id': f'stage.{i}', 'privacy': 'PROJECT',
                            'text': f'剧场·{name}\n二楼', 'surface_binding_id': surface.binding_id,
                            'target_id': existing['memory_id'] if existing else None, 'request_digest': digest(name),
                            'recall_exchange_id': reply['recall_exchange_id']}
                assert reply['recall_exchange_id'] == reply['exchange_record_id']
                if i == 0:
                    question_id = reply['message_memory_id']
                    with pytest.raises(CoreError, match='MEMORY_NOTE_RECALL_SOURCE_INVALID'):
                        dispatch(app, {**feedback, 'surface_binding_id': None})
                receipt = dispatch(app, feedback)
                assert receipt['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                if existing:
                    assert receipt['memory_id'] == existing['memory_id'] and receipt['note_unchanged']
                    assert dispatch(app, feedback) == receipt
            assert len(calls) == 8 and not app.runtime.store.all('jobs')
            # Recovery should still find the last correction when other
            # work was recorded between its receipt and the next idle tick.
            clock.advance(SECOND)
            with app.runtime.store.transaction('fixture.after_feedback') as tx:
                for step in range(32):
                    records.create(tx, kind='RUNTIME_WORK', scope='project-work', target_id=f'after.{step}',
                                   memories=(receipt['memory_id'],), payload={'step': step})
        with LifeApplication(home, clock=clock) as app:
            work = app.runtime.work
            # Keep the production scan interval. An explicit batch can
            # reach C while idle without advancing the ordinary scan.
            assert work.maintenance.interval == 60 * SECOND
            assert work.maintenance_slice() is None
            clock.advance(SECOND)
            app.pause()
            assert work.maintenance_slice() is None
            app.pause(False)
            assert work.maintenance_slice()['retrieval_growth']['note_retrieval'] == 'OFFERED_TO_C'
            assert not app.runtime.store.all('lessons')
            assert next(j for j in app.runtime.store.all('jobs') if j['work_kind']=='SCAN')['cursor'] == 0
            advance(app)
            assert selected(app)[1].startswith('NOTE_MAP_')
            save(app, text='剧场·海棠\n南楼后台', privacy='PROJECT', request_id='later')
        with LifeApplication(home, clock=clock, router=router) as app:
            assert app.runtime.identity_id == subject
            hit = ask(app, '海棠')
            assert '南楼后台' in hit['text'] and len(calls) == 10
            assert 'recall_exchange_id' not in hit
            with pytest.raises(CoreError, match='MEMORY_NOTE_RECALL_SOURCE_INVALID'):
                dispatch(app, {**feedback, 'request_id': 'hit', 'recall_exchange_id': hit['exchange_record_id']})
            app.forget(question_id)
            assert selected(app) is None


def test_new_retained_correction_can_replace_withdrawn_transfer_proof(tmp_path):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()

    def interpret(request):
        text = request['role_input']['dialogue']['text']
        return {'recall_saved_note': True, 'recall_query_terms': [text.removesuffix('在哪？')]}

    def correct(name, mid, key):
        question = name + '小组彩排在哪？'
        miss = app.chat(question, privacy='PROJECT', retain_shared_life=True)
        assert miss['judgment'] == 'ASK'
        save(app, text=f'剧场·{name}\n二楼', privacy='PROJECT', request_id=key, target_id=mid,
             request_digest=digest(key), recall_exchange_id=miss['recall_exchange_id'])
        return miss['message_memory_id']

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i, name in enumerate(('木棉', '白杨', '云杉', '银杏')):
                mid = save(app, text=f'剧场·{name}\n二楼', privacy='PROJECT', request_id=f'note.{i}')['memory_id']
                original = correct(name, mid, f'correction.{i}')
            save(app, text='剧场·海棠\n南楼后台', privacy='PROJECT', request_id='later')
            app.pause(False)
            assert app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
            first, method = selected(app)
            assert method.startswith('NOTE_MAP_')
            app.forget(original)
            assert selected(app) is None
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            assert app.chat('海棠小组彩排在哪？', privacy='PROJECT')['judgment'] == 'ASK'
            replacement = correct('银杏', mid, 'replacement')
            assert replacement != original and selected(app) is None
            app.pause(False)
            review = app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True)
            assert review and review['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
            second, learned = selected(app)
            assert first != second and learned == method
            assert app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True) is None
            job, = app.runtime.store.db.execute(
                "SELECT record_id FROM jobs WHERE work_kind='LEARNING' ORDER BY rowid DESC LIMIT 1")
            results = RecordService(app.runtime.store).read(job[0])['payload']['results']
            assert results['BASELINE']['passed'] == 0
            assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            hit = app.chat('海棠小组彩排在哪？', privacy='PROJECT')
            assert '南楼后台' in hit['text'] and '南楼后台' in str(supplied_notes(calls[-1]))
            app.forget(replacement)
            assert selected(app) is None


def test_pending_fields_only_expand_intact_unambiguous_hints():
    from nana_core.life.memory_notes import explicit_note_terms

    hint = ('清晨',)
    for parts in (('曲目是清晨', '合唱是西', '风'), ('曲目是清晨', '合唱不是西风'),
                  ('曲目是清晨', '曲目是西风'), ('曲目是清晨', '合唱是西风', '昨天')):
        assert explicit_note_terms(hint, '谁领唱？', earlier=parts) == hint


def test_title_hint_alone_cannot_label_a_role_from_an_unstructured_answer():
    from nana_core.continuity.retrieval_growth import corrected_role_question

    question = '海棠散场后林青走哪里？'
    assert not corrected_role_question(question, '海棠', '剧目·海棠\n林青\n后台')
    assert not corrected_role_question(question, '海棠', '剧目·海棠\n场记：林青山\n后台')
    assert not corrected_role_question(question, '林青', '剧目·海棠\n场记：林青\n后台')
    note = '剧目·海棠\n场记：林青\n后台'
    assert corrected_role_question('《海棠》散场后，林青走哪里？', '海棠', note)
    assert corrected_role_question('海棠散场后，林青走哪里', '海棠', note)
    split = '海棠散场后，林青走哪里？'
    assert corrected_role_question(split, '林青', note)
    assert corrected_role_question(split, '林青', '海棠\n场记：林青\n后台')
    assert not corrected_role_question(split, '林青', '海棠\n林青\n后台')
    assert not corrected_role_question(split, '林青', '海棠\n场记：林青山\n后台')
    for hint in ('林', '走哪里', '散场后'):
        assert not corrected_role_question(split, hint, note)
    assert not corrected_role_question('初雪散场后，林青走哪里？', '林青', note)
    crew = '剧目·海棠\n场记：林青\n司机：霜叶\n后台'
    full = '放映《海棠》，林青记板，霜叶开车，哪里集合？'
    assert corrected_role_question(full, '林青', crew)
    assert not corrected_role_question(full, '林青', note)
    assert not corrected_role_question(full.replace('霜叶开车', '天气很好'), '林青', crew)
    assert not corrected_role_question('海棠散场后，天气很好，霜叶和林青走哪里？', '林青', crew)
    assert not corrected_role_question('海棠散场后，司机林青，场记林青走哪里？', '林青', crew)
    assert not corrected_role_question(split, '林青', '剧目·海棠\n林青\n后台')
    for fragment in ('海棠，林青', '海棠散场后林青', '海棠，林青走哪里', '海棠散场后，另记，林青走哪里'):
        assert not corrected_role_question(fragment, '海棠', note)
    for invalid in ('《海棠散场后，林青走哪里？', '海棠散场后，《林青》走哪里？',
                    '《海棠》《初雪》散场后，林青走哪里？', '《海棠漫游》散场后，林青走哪里？'):
        assert not corrected_role_question(invalid, '海棠', note)
    assert not corrected_role_question('天气很好，海棠散场后林青走哪里？', '海棠', note)
    assert not corrected_role_question('海棠散场后，等等，林青走哪里？', '海棠', note)
    film = 'Film: Blue Moon\nEditor: Mo Yu\nbackstage'
    assert not corrected_role_question('After Blue Moonlight, which exit for Mo Yu?', 'Blue Moon', film)
    assert not corrected_role_question('After Blue Moon, which exit for Mo Yun?', 'Blue Moon', film)


def test_split_correction_needs_one_unbroken_source_span():
    from nana_core.life.memory_notes import general_recall_cue, segmented_recall_question

    split = ('落幕', '碰头')
    assert segmented_recall_question(split[::-1], '落幕以后碰头') == '落幕以后碰头'
    for statement in ('昨天落幕以后碰头', '落幕以后碰头还是落幕回家', '落幕那次', '碰头落幕'):
        assert not segmented_recall_question(split, statement)
    for statement in ('落幕以后碰头', '碰头落幕', '落幕碰头还是落幕回家', '昨天落幕碰头'):
        assert not general_recall_cue(split, statement)


@pytest.mark.parametrize('split', [False, True, 'mixed', 'prior-label', 'multiword', 'parts', 'title-sequence', 'plain', 'plain-sequence',
                                   'crossed', 'one-direction', 'short-unhinted', 'mixed-width', 'one-width', 'named-width',
                                   'new-phrasing', 'one-phrasing', 'mixed-phrasing', 'same-width-checks',
                                   'mixed-marks', 'same-width-marks', 'phrase-marks', 'unchecked-phrase-marks',
                                   'plain-reuse', 'marked-reuse', 'plain-reuse-unchecked'])
def test_different_cues_from_corrected_misses_transfer_both_forms_after_restart(tmp_path, split):
    home = tmp_path / 'life'
    same_style = split in ('plain-reuse', 'marked-reuse', 'plain-reuse-unchecked')
    phrase_marks = same_style or split in ('phrase-marks', 'unchecked-phrase-marks')
    vary_both = phrase_marks or split in ('mixed-phrasing', 'same-width-checks')
    mixed_marks = split in ('mixed-marks', 'same-width-marks')
    mixed_width = mixed_marks or vary_both or split in ('mixed-width', 'one-width', 'named-width')
    crossed = split in ('crossed', 'one-direction', 'mixed-width', 'one-width')
    prefix = '' if split in ('plain', 'plain-sequence') or crossed else '散场安排·'
    recombined = vary_both or split in ('new-phrasing', 'one-phrasing')
    unhinted = split == 'short-unhinted' or mixed_width or recombined
    sequence = unhinted or crossed or split in ('parts', 'title-sequence', 'plain-sequence')
    cfg = initialize(home, active=0)
    clock = VirtualClock()
    if sequence:
        from nana_core.life.config import update_config
        from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'surface_bindings':(space,)}),
                      expected_revision=cfg.revision)

    def joined(key, *parts):
        seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(
            binding_id=space.binding_id, event_id=f'{key}.{i}', text=part)
            for i, part in enumerate(parts)))
        assert seq['coalesced'] and not seq['delivered']
        assert all(not turn.get('exchange_record_id') for turn in seq['results'])
        return seq['results'][-1]

    multi = mixed_width or (sequence and not unhinted) or split == 'multiword'
    one_miss = unhinted or multi or split in ('mixed', 'prior-label', 'plain')
    subject = 'Blue Moon' if multi else '星河'
    names = ('Red Dawn', 'Last Summer', 'Grey Fog', 'White Night') if multi else ('海棠', '白露', '立夏', '清明')
    if mixed_width:
        same_width = split in ('one-width', 'same-width-checks', 'same-width-marks', 'unchecked-phrase-marks', 'plain-reuse-unchecked')
        names = ('海棠', 'Last Summer', 'Grey Fog', 'White Night' if same_width else '白露')
    elif crossed:
        names = ('Red Dawn Rising', 'Last Summer', 'Grey Fog',
                 'White Night Sky' if split == 'crossed' else 'White Night')

    def interpret(request):
        # Same interpreter before and after. No alias expansion or answer key.
        text = request['role_input']['dialogue']['text']
        if unhinted:
            return {'recall_saved_note': True}
        if sequence:
            import re
            dialogue = request['role_input']['dialogue']
            if dialogue.get('unanswered_memory_ids'):
                text = ''.join(t['text'] for t in dialogue['recent_turns']
                               if t['message_memory_id'] in dialogue['unanswered_memory_ids']) + text
            words = re.findall('[A-Za-z]+', text)
            if (crossed or split in ('title-sequence', 'plain-sequence')) and dialogue.get('unanswered_memory_ids'):
                return {'recall_saved_note': True, 'recall_query_terms': [' '.join(words)]}
            return {'recall_saved_note': True, 'recall_query_terms': words[::-1]}
        return {'recall_saved_note': True, 'recall_query_terms': [text[:2], text[2:]] if split and not multi else [text]}

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            if multi:
                save(app, text=f'{prefix}Blue Moon Rising\n北门', privacy='PROJECT', request_id='longer')
            save(app, text=f'{prefix}{subject}\n南侧小厅', privacy='PROJECT', request_id='later')
            def work(name):
                return f'《{name}》' if split == 'marked-reuse' else name

            query = f'看完{work(subject)}去哪儿等'
            if sequence:
                assert joined('before', f'看完{work(subject)}', '去哪儿等')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
            else:
                assert app.chat(query, privacy='PROJECT')['judgment'] == 'ASK'
            for i, name in enumerate(names):
                cue = f'看完{name}去哪儿等' if i % 2 else f'{name}落幕后碰头'
                if recombined:
                    cue = (f'看完{name}在哪碰头', f'放映完{name}去哪儿等', f'看完{name}去哪儿等',
                           f'放映完{name}在哪碰头' if vary_both or split == 'new-phrasing' else f'看完{name}去哪儿等')[i]
                if phrase_marks:
                    cue = (f'看完《{name}》在哪碰头', f'放映完{name}去哪儿等',
                           f'看完{name}去哪儿等', f'放映完《{name}》在哪碰头')[i]
                if same_style and i >= 2:
                    cue = f'看完{work(name)}去哪儿等' if i == 2 else f'放映完{work(name)}在哪碰头'
                if mixed_marks:
                    cue = (f'看完《{name}》去哪儿等', f'{name}落幕后碰头', f'看完{name}去哪儿等', f'《{name}》落幕后碰头')[i]
                if ((split in ('mixed', 'plain') or multi or unhinted) and i) or (split == 'prior-label' and i != 1):
                    save(app, text=f'{prefix}{name}\n第{i+1}厅', privacy='PROJECT', request_id=f'cue.{i}',
                         request_digest=digest(cue), recall_cue=cue)
                    continue
                miss = app.chat(cue, privacy='PROJECT', retain_shared_life=True)
                assert miss['judgment'] == 'ASK'
                save(app, text=f'{prefix}{name}\n第{i+1}厅', privacy='PROJECT', request_id=f'fix.{i}',
                     request_digest=digest(cue), recall_exchange_id=miss['recall_exchange_id'])
            app.pause(False)
            outcome = app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval']
            if split in ('one-direction', 'one-width', 'one-phrasing', 'same-width-checks', 'same-width-marks',
                         'unchecked-phrase-marks', 'plain-reuse-unchecked'):
                assert outcome != 'OFFERED_TO_C' and selected(app) is None
                return
            assert outcome == 'OFFERED_TO_C'
            advance(app)
            lesson, method = selected(app)
            assert method.startswith('NOTE_MAP_') and len(calls) == (5 if sequence else 4 if one_miss else 10)
            job, = app.runtime.store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
            results = RecordService(app.runtime.store).read(job[0])['payload']['results']
            assert results['BASELINE']['passed'] == 0
            assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            if mixed_width:
                save(app, text=f'{prefix}流萤\n五号厅', privacy='PROJECT', request_id='new-title')
                short = app.chat('看完'+work('流萤')+'去哪儿等', privacy='PROJECT')
                assert '五号厅' in short['text'] and '南侧小厅' not in str(calls[-1])
            other = f'放映完{subject}在哪碰头' if recombined else f'{subject}落幕后碰头'
            if phrase_marks:
                other = f'放映完《{subject}》在哪碰头'
            if same_style:
                other = f'放映完{work(subject)}在哪碰头'
            if mixed_marks:
                other = f'《{subject}》落幕后碰头'
            for text in (query, other):
                if sequence and text == query:
                    hit = joined('after', f'看完{work(subject)}', '去哪儿等')
                else:
                    hit = app.chat(text, privacy='PROJECT', retain_shared_life=True)
                assert '南侧小厅' in hit['text'] and '北门' not in str(calls[-1])
                proof = RecordService(app.runtime.store).read(hit['cycle_record_id'])['payload']['context_fit']
                assert lesson in proof['source_record_ids']
            assert app.chat(f'{subject}开场前碰头', privacy='PROJECT')['judgment'] == 'ASK'
            alternative = f'新通知·{subject}\n西门'
            target = save(app, text=alternative, privacy='PROJECT', request_id='notice')
            save(app, text=alternative, privacy='PROJECT', request_id='redirect', request_digest=digest('redirect'),
                 target_id=target['memory_id'], recall_exchange_id=hit['exchange_record_id'])
            if sequence:
                assert joined('rebutted', f'看完{work(subject)}', '去哪儿等')['judgment'] == 'ASK'
                assert len(calls) == (17 if mixed_width else 15)
            else:
                assert app.chat(query, privacy='PROJECT')['judgment'] == 'ASK'
                assert len(calls) == (12 if one_miss else 18)
            assert not supplied_notes(calls[-1])
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            assert selected(app) is None


@pytest.mark.parametrize('one_failure', [False, True, 'prior-label', 'shared-roots', 'restyled', 'plain-heading', 'owner-edit',
                                         'fronted-role', 'fronted-role-repeat', 'fronted-name', 'owner-first-transfer',
                                         'paired-clauses', 'paired-repeat'])
def test_corrected_questions_learn_role_and_title_in_either_order(tmp_path, one_failure):
    home = tmp_path / 'life'
    from nana_core.life.config import update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation

    cfg = initialize(home, active=0)
    surface = SurfaceBinding(binding_id='test.space', platform='nana.space',
                             surface='chat.direct', adapter='shadow.local')
    update_config(home, cfg.model_copy(update={'revision': cfg.revision + 1, 'surface_bindings': (surface,),
                                              'provider_calls_per_day': 32, 'provider_calls_per_hour': 32,
                                              'per_provider_calls_per_day': 32}), expected_revision=cfg.revision)
    clock = VirtualClock()

    plain = one_failure == 'plain-heading'
    prefix = '' if plain else '剧目·'

    def interpret(request):
        dialogue = request['role_input']['dialogue']
        term = '银河' if dialogue.get('unanswered_memory_ids') else dialogue['text']
        if one_failure == 'fronted-name' and '《' in term:
            owner = term.split('《')[0] or term.partition('》')[2]
            if '的' in owner:
                term = owner.partition('的')[0]
        if plain and '，' in term:
            term = next(part[:2] for part in term.split('，') if '走' in part)
        return {'recall_saved_note':True, 'recall_query_terms':[term]}

    def split(key, *parts, keep=False):
        seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(
            binding_id=surface.binding_id, event_id=f'{key}-{i}', text=part, retain_shared_life=keep)
            for i, part in enumerate(parts)))
        assert seq['coalesced'] is not keep and not seq['delivered']
        return seq['results'][-1]

    reverse = one_failure == 'owner-first-transfer'
    paired = one_failure in ('paired-clauses', 'paired-repeat')
    repeat = one_failure in ('fronted-role-repeat', 'paired-repeat')
    single = paired or reverse or one_failure in ('fronted-role', 'fronted-role-repeat', 'fronted-name')
    orders = (0, 2) if single else range(1 if one_failure == 'shared-roots' else 2)

    def question(i, show, person):
        if paired:
            fields = (f'{person}记板', f'放映《{show}》')
            return '，'.join(reversed(fields) if i == 2 else fields) + '，哪里集合？'
        if single:
            return f'《{show}》{person}的票去哪拿？' if i == 2 else f'{person}的《{show}》票去哪拿？'
        if one_failure == 'owner-edit':
            return f'《{show}》散场后{person}走哪里？' if i % 2 else f'{person}的《{show}》票去哪拿？'
        if plain:
            return f'{show}散场后，{person}走哪里' if i % 2 else f'{person}走哪边，{show}散场后'
        if one_failure == 'restyled':
            # The correction quotes its title. The next example reverses
            # the fields, without marks. Later speakers do the converse.
            with_marks = i in (0, 3) if show in ('海棠', '海风', '立春', '星夜') else i % 2 == 1
            if with_marks:
                show = f'《{show}》'
        if one_failure == 'shared-roots':
            # 海棠/海风 and 林青/林夏 share initial characters. Those
            # characters are not part of the wording for an unseen show.
            return f'{show}散场后{person}走哪里'
        return f'{show}散场后{person}走哪里' if i % 2 else f'{person}跟{show}走哪边'

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i, (recorder, driver, place) in enumerate((('飞鸟','山川','北门'),('山川','飞鸟','南门'))):
                save(app, text=f'{prefix}银河\n场记：{recorder}\n司机：{driver}\n{place}',
                     privacy='PROJECT', request_id=f'new.{i}')
            if one_failure == 'owner-edit':
                save(app, text='剧目·山的那边\n场记：山川\n西门', privacy='PROJECT', request_id='marked')
                revised = (question(0, '银河', '飞鸟'), '更正一下，是山川的')
                assert split('before', *revised)['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            if one_failure is True:
                assert split('before', '银河散场后', '山川走哪里')['judgment'] == 'ASK'
            for i in orders:
                assert app.chat(question(i, '银河', '山川'), privacy='PROJECT')['judgment'] == 'ASK'
            for i, (show, name) in enumerate((('海棠','林青'),('海风','林夏'),('立春','白芷'),('星夜','云松'))):
                if single and i == 3:
                    break
                if repeat and i == 2:
                    name = '林青'
                order = (2, 2, 0)[i] if reverse else i
                cue = question(order, show, name)
                if one_failure and i != (1 if one_failure == 'prior-label' else 0):
                    save(app, text=f'{prefix}{show}\n场记：{name}\n后台', privacy='PROJECT', request_id=f'label.{i}',
                         request_digest=digest(cue), recall_cue=cue)
                    continue
                miss = app.chat(cue, privacy='PROJECT', retain_shared_life=True)
                assert miss['judgment'] == 'ASK'
                save(app, text=f'{prefix}{show}\n场记：{name}\n后台', privacy='PROJECT', request_id=f'fix.{i}',
                     request_digest=digest(cue), recall_exchange_id=miss['recall_exchange_id'])
            app.pause(False)
            outcome = app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval']
            if repeat:
                # An unrelated normalization lesson may still be useful.
                if outcome == 'OFFERED_TO_C':
                    advance(app)
                assert not selected(app) or not selected(app)[1].startswith('NOTE_MAP_')
                assert app.chat(question(2, '银河', '山川'), privacy='PROJECT')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
                return
            assert outcome == 'OFFERED_TO_C'
            advance(app)
            lesson, method = selected(app)
            assert method.startswith('NOTE_MAP_')
            job, = app.runtime.store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
            results = RecordService(app.runtime.store).read(job[0])['payload']['results']
            assert results['BASELINE']['passed'] == 0
            assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i in orders:
                hit = app.chat(question(i, '银河', '山川'), privacy='PROJECT', retain_shared_life=True)
                assert hit['recall_basis'] == 'LEARNED_METHOD'
                retained = RecordService(app.runtime.store).read(hit['exchange_record_id'])['payload']
                assert retained['recall_lesson_record_id'] == lesson
                assert '南门' in hit['text'] and '北门' not in str(calls[-1])
                assert lesson in RecordService(app.runtime.store).read(hit['cycle_record_id'])['payload']['context_fit']['source_record_ids']
            if paired:
                assert '南门' in split('shift', '放映《银河》', '山川记板', '哪里集合？')['text']
                assert '北门' not in str(calls[-1])
                revised = (question(2, '银河', '飞鸟'), '更正一下，改成山川记板')
                assert '南门' in split('change', *revised)['text']
                assert '北门' not in str(calls[-1])
                assert split('broken', '放映《银河》', '山', '川记板，哪里集合？')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
            elif single:
                assert '南门' in split('shift', '《银河》', '山川的票去哪拿？')['text']
                assert '北门' not in str(calls[-1])
                assert '南门' in split('change', question(2, '银河', '飞鸟'), '不是飞鸟的，是山川的')['text']
                assert '北门' not in str(calls[-1])
                if reverse:
                    parts = ('《银河》', '飞鸟的票去哪拿？', '不是飞鸟的，是山川的')
                    assert '南门' in split('split-edit', *parts)['text']
                    assert '北门' not in str(calls[-1])
                    start = len(calls)
                    revised_hit = split('saved-split', *parts, keep=True)
                    assert revised_hit['recall_basis'] == 'LEARNED_METHOD' and '南门' in revised_hit['text']
                    assert '北门' not in str(calls[start:])
                    saved_hit = RecordService(app.runtime.store).read(revised_hit['exchange_record_id'])['payload']
                    assert saved_hit['recall_lesson_record_id'] == lesson
                assert '南门' in split('both', question(2, '星河', '飞鸟'), '改成《银河》', '说错了，是山川的')['text']
                assert '北门' not in str(calls[-1])
                conflict = split('conflict', question(2, '星河', '飞鸟'), '改成《银河》', '不是林青的，是山川的')
                assert conflict['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            if one_failure == 'owner-edit':
                assert '西门' in split('possessive-title', question(0, '山的那边', '飞鸟'), revised[1])['text']
                assert '南门' in split('corrected', *revised)['text']
                assert '北门' not in str(calls[-1])
            if one_failure is True:
                assert '南门' in split('after', '银河散场后', '山川走哪里')['text']
                assert '北门' not in str(calls[-1])
                assert '北门' in split('reverse', '飞鸟', '跟银河', '走哪边')['text']
                assert '南门' not in str(calls[-1])
                assert split('broken', '银河散场后山', '川走哪里')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
            # A rendered result alone cannot settle the need. Supply a new
            # independent label for a later note, then let G evaluate the lookup.
            clock.advance(SECOND)
            script = f'{prefix}初雪\n场记：远山\n东门'
            target = save(app, text=script, privacy='PROJECT', request_id='later')
            later = question(1, '初雪', '远山')
            hit = app.chat(later, privacy='PROJECT', retain_shared_life=True)
            assert hit['recall_basis'] == 'LEARNED_METHOD' and '东门' in hit['text']
            store = app.runtime.store
            assert not store.all('strategy_assessments')

            # A separate lookup can open a different need on the same slice.
            origin = store.db.execute(
                "SELECT e.result_memory_id FROM experiences e JOIN lessons l USING(experience_id) WHERE l.record_id=?",
                (lesson,),
            ).fetchone()[0]

            def need():
                return project_need(store, DOMAIN, scope='project-work', privacy_classes=('PROJECT',),
                                    source_memory_ids=(origin,)).state

            assert need() == 'OPEN'
            save(app, text=script, privacy='PROJECT', request_id='label', target_id=target['memory_id'],
                 recall_cue=later, request_digest=digest('label'))
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            assert [a['verdict'] for a in store.all('strategy_assessments')] == ['SUCCESS']
            assert need() == 'SETTLED'
            app.pause()
            save(app, text=f'{prefix}明月\n司机：山林\n西门', privacy='PROJECT', request_id='contrary',
                 recall_cue=question(1, '明月', '山林'), request_digest=digest('contrary'))
            if one_failure is True:
                assert split('withdrawn', '银河散场后', '山川走哪里')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
            assert app.chat(question(0, '银河', '山川'), privacy='PROJECT')['judgment'] == 'ASK'
            assert not supplied_notes(calls[-1])
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            assert selected(app) is None
            assert need() == 'OPEN'


@pytest.mark.parametrize("separator,split,vary", [
    (": ", False, False), (" ", False, False), (": ", True, False), (": ", True, True),
    (": ", "title", False),
], ids=[": ", " ", "split", "lengths", "title"])
def test_corrected_roles_keep_multiword_titles_and_names_intact(tmp_path, separator, split, vary):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()

    def interpret(request):
        text = request['role_input']['dialogue']['text']
        terms = [text]
        if split == 'title':
            terms = ['Hidden Lake' if 'Hidden Lake' in text else 'Blue Moon']
        elif split and 'Hidden Lake' in text:
            terms = ['Lake', 'Hidden', 'Lee']
            if 'Kim Lee' in text:
                terms.append('Kim')
        return {'recall_saved_note':True, 'recall_query_terms':terms}

    def ask(text):
        return app.chat(text, privacy='PROJECT', retain_shared_life=True)

    question = 'Which exit for Kim Lee after Hidden Lake?'
    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i, (name, driver, door) in enumerate((('Kim Lee','Eva Lee','south'),('Eva Lee','Kim Lee','north'))):
                save(app, text=f'Film{separator}Hidden Lake\nEditor{separator}{name}\nDriver{separator}{driver}\n{door}',
                     privacy='PROJECT', request_id=f'film.{i}')
            assert ask(question)['judgment'] == 'ASK'
            examples = (('Blue Moon','Mo Yu'), ('Ice Storm','May Ho'),
                        ('River Bend','Lea Sun'), ('Red Kite','Ivy Ko'))
            if vary:
                examples = (('Blue Moon','Mo Yu'), ('Ice Storm Rising','May Ho'),
                            ('Black River Bend','Lea Sun'), ('Red Kite','Ivy Ko'))
            for i, (film, name) in enumerate(examples):
                cue = (f'Which exit for {name} after {film}?' if i % 2 else
                       f'After {film}, which exit for {name}?')
                if not i:
                    miss = ask(cue)
                    assert miss['judgment'] == 'ASK'
                    label = dict(recall_exchange_id=miss['recall_exchange_id'])
                else:
                    label = dict(recall_cue=cue)
                save(app, text=f'Film{separator}{film}\nEditor{separator}{name}\nbackstage', privacy='PROJECT',
                     request_id=f'case.{i}', request_digest=digest(cue), **label)
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            advance(app)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            assert ask('Which exit for Lee after Hidden Lake?')['judgment'] == 'ASK'
            hit = ask(question)
            assert hit.get('recall_basis') == 'LEARNED_METHOD' and 'south' in hit['text']
            assert 'north' not in str(calls[-1])
            if vary:
                save(app, text='Film: Deep Cove\nDriver: Mei Wu\nwest', privacy='PROJECT',
                     request_id='contrary', recall_cue='Which exit for Mei Wu after Deep Cove?',
                     request_digest=digest('contrary'))
                assert ask(question)['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                app.pause(False)
                app.runtime.work.note_retrieval_growth.slice('project-work')
                assert selected(app) is None
                return
            app.forget(miss['message_memory_id'])
            assert ask(question)['judgment'] == 'ASK' and not supplied_notes(calls[-1])


@pytest.mark.parametrize('both,split', [(True,False), (False,False), (True,True)],
                         ids=['both', 'one', 'split-title-and-person'])
def test_role_order_transfer_requires_both_observed_widths(tmp_path, both, split):
    from nana_core.life.config import update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation
    home = tmp_path / 'life'
    cfg = initialize(home, active=0)
    if split:
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'surface_bindings':(space,)}),
                      expected_revision=cfg.revision)
    clock = VirtualClock()

    def interpret(request):
        text = request['role_input']['dialogue']['text']
        if split and 'Hidden Lake' in text:
            return {'recall_saved_note': True, 'recall_query_terms': ['Lake', '山川', 'Hidden']}
        return {'recall_saved_note': True}

    def ask(text):
        return app.chat(text, privacy='PROJECT', retain_shared_life=True)

    question = '司机是山川，场记是飞鸟，剧目是Hidden Lake，哪里集合？'
    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i, (editor, driver, door) in enumerate((('飞鸟','山川','南门'), ('山川','飞鸟','北门'))):
                save(app, text=f'剧目·Hidden Lake\n场记：{editor}\n司机：{driver}\n{door}',
                     privacy='PROJECT', request_id=f'held.{i}')
            assert ask(question)['judgment'] == 'ASK'
            examples = [('海棠','林青','霜叶',(0,1,2)), ('Blue Moon','白芷','流云',(1,2,0)),
                        ('Red Dawn','山海','松柏',(2,0,1)), ('立春' if both else 'White Snow','清风','远山',(0,2,1))]
            for i, (film, editor, driver, order) in enumerate(examples):
                fields = ('剧目是'+film, '场记是'+editor, '司机是'+driver)
                cue = '，'.join(fields[j] for j in order) + '，哪里集合？'
                if not i:
                    miss = ask(cue)
                    assert miss['judgment'] == 'ASK'
                    proof = dict(recall_exchange_id=miss['recall_exchange_id'])
                else:
                    proof = dict(recall_cue=cue)
                save(app, text=f'剧目·{film}\n场记：{editor}\n司机：{driver}\n后台', privacy='PROJECT',
                     request_id=f'cue.{i}', request_digest=digest(cue), **proof)
            app.pause(False)
            outcome = app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True)
            if not both:
                assert not outcome and selected(app) is None
                return
            assert outcome and outcome['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
        clock.advance(86400 * 1_000_000)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            hit = ask(question)
            assert hit.get('recall_basis') == 'LEARNED_METHOD' and '南门' in hit['text']
            assert '北门' not in str(calls[-1])
            assert '北门' in ask('场记是山川，剧目是Hidden Lake，司机是飞鸟，哪里集合？')['text']
            if split:
                parts = ('司机是山川', '场记是飞鸟', '剧目是Hidden Lake，哪里集合？')
                seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(
                    binding_id=space.binding_id, event_id=f'role.{i}', text=part)
                    for i, part in enumerate(parts)))
                assert seq['coalesced'] and not seq['delivered']
                assert '南门' in seq['results'][-1]['text'] and '北门' not in str(calls[-1])
                changed = ask(question.replace('飞鸟', '流星'))
                assert changed['judgment'] == 'ASK' and changed['render_state'] == 'UNVERIFIED_MODEL_WORDING'
                assert not supplied_notes(calls[-1])
            app.forget(miss['message_memory_id'])
            assert ask(question)['judgment'] == 'ASK' and not supplied_notes(calls[-1])


def test_wrong_learned_reply_can_be_redirected_without_editing_either_note(tmp_path):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        for i, name in enumerate(('云杉','银杏','白杨','木棉')):
            save(app, text=f'剧场·{name}\n二楼', privacy='PROJECT', request_id=f'train.{i}',
                 recall_cue=name+'小组彩排', request_digest=digest(name))
        app.runtime.work.note_retrieval_growth.slice('project-work')
        advance(app)
        lesson, method = selected(app)
        assert method.startswith('NOTE_MAP_')
        old = save(app, text='剧场·海棠\n南楼', privacy='PROJECT', request_id='theater')
        correction = '临时彩排·海棠\n体育馆'
        target = save(app, text=correction, privacy='PROJECT', request_id='notice')
    with relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('海棠小组彩排',),
               meaning_builder=lambda _: {'recall_saved_note':True}) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            reply = app.chat('海棠小组彩排在哪？', privacy='PROJECT', retain_shared_life=True)
            assert '南楼' in reply['text']
            def redirect(key, note, text):
                return save(app, text=text, privacy='PROJECT', request_id=key, request_digest=digest(key),
                            target_id=note['memory_id'], recall_exchange_id=reply['exchange_record_id'])
            with pytest.raises(CoreError, match='MEMORY_NOTE_RECALL_SOURCE_INVALID'):
                redirect('echo', old, '剧场·海棠\n南楼')
            with pytest.raises(CoreError, match='MEMORY_NOTE_RECALL_SOURCE_INVALID'):
                redirect('invent', target, '另一场地\n田径场')
            # The four training labels no longer fit the idle wake window.
            clock.advance(1_000_000)
            records = RecordService(app.runtime.store)
            with app.runtime.store.transaction('fixture.intervening_work') as tx:
                for i in range(32):
                    records.create(tx, kind='RUNTIME_WORK', scope='project-work', target_id=f'work.{i}',
                                   memories=(old['memory_id'],), payload={'step': i})
            clock.advance(1_000_000)
            assert redirect('correct', target, correction)['note_unchanged']
            assert reply['recall_review'] == 'LINK_DIFFERENT_EXISTING_NOTE'
            immediate = app.chat('海棠小组彩排在哪？', privacy='PROJECT')
            assert '体育馆' in immediate['text'] and '南楼' not in str(calls[-2:])
        with LifeApplication(home, clock=clock, router=router) as app:
            # Before scheduled review the wrong method must already abstain.
            reply = app.chat('海棠小组彩排在哪？', privacy='PROJECT')
            assert '体育馆' in reply['text'] and len(calls) == 6
            assert '南楼' not in str(calls[-2:])
            assert lesson not in RecordService(app.runtime.store).read(reply['cycle_record_id'])['payload']['context_fit']['source_record_ids']
            app.pause(False)
            growth = app.runtime.work.note_retrieval_growth
            clock.advance(2_000_000)
            assert growth.pending_feedback() == 'project-work'
            growth.slice('project-work', feedback_only=True)
            assert selected(app) is None
            assert RecordService(app.runtime.store).memory.read(old['memory_id'])['text'] == '剧场·海棠\n南楼'


@pytest.mark.parametrize('varied', [False, True])
def test_repeated_wrong_literal_answers_teach_a_scoped_lookup_after_restart(tmp_path, varied):
    home = tmp_path / 'home'
    initialize(home, active=0)
    clock = VirtualClock()

    def interpret(request):
        question = request['role_input']['dialogue']['text']
        end = question.index('小组彩排') + 4
        return {'recall_saved_note': True, 'recall_query_terms': [question[end-6:end]]}

    def stage(app, name, title='初排'):
        previous = f'{title}·{name}小组彩排\n西楼'
        old = save(app, text=previous, privacy='PROJECT', request_id='old.'+name.encode().hex())
        text = f'场地·{name}\n东门'
        new = save(app, text=text, privacy='PROJECT', request_id='new.'+name.encode().hex())
        return (new['memory_id'], text), (old['memory_id'], previous)

    def correct(app, name, reply, target):
        mid, text = target
        key = 'link.'+name.encode().hex()
        return save(app, text=text, privacy='PROJECT', request_id=key, request_digest=digest(key),
                    target_id=mid, recall_exchange_id=reply['exchange_record_id'])

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            subject = app.runtime.identity_id
            app.pause()
            for i, name in enumerate(('木棉','白杨','云杉','银杏')):
                target, _ = stage(app, name)
                # Independent examples exchange both wrappers around the same intent.
                lead = '想确认一下，' if varied and i in (1,2) else ''
                tail = '去哪儿集合？' if varied and i in (1,3) else '在哪？'
                reply = app.chat(lead+name+'小组彩排'+tail, privacy='PROJECT', retain_shared_life=True)
                assert '西楼' in reply['text']
                assert correct(app, name, reply, target)['note_unchanged']
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            advance(app)
            lesson, method = selected(app)
            assert method.startswith('NOTE_MAP_')
            assert len(calls) == 8
            _, original = stage(app, '秋水')
            stage(app, '海棠', title='确认')
            stage(app, '荷花')
            # Ordinary project growth must not hide either the learned answer
            # or a subsequent correction from the original evaluator.
            notes(app, (f'journal {i}' for i in range(35)), prefix='diary')
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            assert app.runtime.identity_id == subject
            app.pause()
            question = '秋水小组彩排去哪儿集合？' if varied else '秋水小组彩排在哪？'
            reply = app.chat(question, privacy='PROJECT', retain_shared_life=True)
            assert '东门' in reply['text']
            refs = RecordService(app.runtime.store).read(reply['cycle_record_id'])['payload']['context_fit']
            assert lesson in refs['source_record_ids']
            assert '西楼' in app.chat('秋水小组彩排初排在哪？', privacy='PROJECT')['text']
            assert '西楼' in app.chat('海棠小组彩排在哪？', privacy='PROJECT')['text']
            assert correct(app, '秋水', reply, original)['note_unchanged']
            assert '西楼' in app.chat('荷花小组彩排在哪？', privacy='PROJECT')['text']
            assert len(calls) == 16
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            assert selected(app) is None


def _encounter_clips(app, history):
    from nana_core.continuity.world_loop.cognition import CognitionSession, InterestProposal, StructuredProposal
    from nana_core.continuity.world_loop.harness import provider_harness
    from nana_core.life.bilibili import BilibiliSourceAdapter, PublicReading

    def propose(request):
        return StructuredProposal(interpretation='Read the subtitle passage.', source_refs=request.primary_source_refs,
            interests=(InterestProposal(topic='screening', motivation_source='SOCIAL_CONNECTION',
                source_memory_ids=request.primary_source_refs, interpretation='Consider discussing this scene.',
                expected_value='HIGH', possible_behaviors=('SOCIALIZE','STAY_SILENT')),))

    with provider_harness(proposer=propose) as (transport, _):
        adapter = BilibiliSourceAdapter(app)
        session = CognitionSession(app.runtime, transport, app.policy)
        for bvid in ('BV1t55v6DE2v', 'BV1t55v6DE3a'):
            mid = adapter.ingest(PublicReading(bvid, 'VIDEO_READING', app.clock.utc_now_us(),
                {'bvid':bvid, 'subtitle_segments':[{'text':'SYNTHETIC footage'}],
                 'coverage':'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
            proposal = session.execute(session.prepare('clip.'+bvid, 'INTERPRET', (mid,), pinned_only=True))
            assert adapter.apply_proposal(mid, session, proposal['record_id'], enqueue=False)['concern_ids']
            if history == 'once':
                break
        if history == 'withdrawn':
            app.forget(mid)


@pytest.mark.parametrize('missed', [False, True, 'once', 'repeated', 'withdrawn', 'two-failures', 'linked-later'])
def test_corrected_video_questions_change_which_lookup_is_learned_first(tmp_path, missed, monkeypatch):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()

    def interpret(request):
        return {'recall_saved_note':True, 'recall_query_terms':[request['role_input']['dialogue']['text']]}

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            both = isinstance(missed, str)
            if both:
                _encounter_clips(app, 'once' if missed in ('two-failures', 'linked-later') else missed)
            for i, (team, film) in enumerate(zip(('春分','夏至','白露','大寒'), ('北海','西湖','东江','南山'))):
                day = team+'组几点出发'
                if both and i == 0:
                    reply = app.chat(day, topic='travel', privacy='PROJECT', retain_shared_life=True)
                    assert reply['judgment'] == 'ASK'
                    feedback = dict(recall_exchange_id=reply['recall_exchange_id'])
                else:
                    feedback = dict(recall_cue=day)
                save(app, text=f'日程·{team}\n上午', privacy='PROJECT', request_id=f'day.{i}',
                     request_digest=digest(team), **feedback)
                cue = f'看{film}时聊的镜头'
                if missed == 'linked-later' and i < 2:
                    note = save(app, text=f'{film}·片段\n河面', privacy='PROJECT', request_id=f'label.{i}',
                                request_digest=digest(cue), recall_cue=cue)
                    reply = app.chat(cue, topic='screening', privacy='PROJECT', retain_shared_life=True)
                    assert reply['judgment'] == 'ASK'
                    feedback = dict(recall_exchange_id=reply['recall_exchange_id'], target_id=note['memory_id'])
                elif missed and i < (1 if both and missed != 'two-failures' else 2):
                    reply = app.chat(cue, topic='screening', privacy='PROJECT', retain_shared_life=True)
                    assert reply['judgment'] == 'ASK'
                    feedback = dict(recall_exchange_id=reply['recall_exchange_id'])
                else:
                    feedback = dict(recall_cue=cue)
                save(app, text=f'{film}·片段\n河面', privacy='PROJECT', request_id=f'clip.{i}',
                     request_digest=digest(film), **feedback)
            app.pause(False)
            growth = app.runtime.work.note_retrieval_growth
            if missed == 'linked-later':
                def interrupt(owner, event):
                    raise RuntimeError("cut before D")
                with monkeypatch.context() as fixture:
                    fixture.setattr(type(app.runtime), "submit", interrupt)
                    with pytest.raises(RuntimeError, match='cut before D'):
                        growth.slice('project-work', feedback_only=True)
            offer = growth.slice('project-work', feedback_only=bool(missed))
            assert offer['note_retrieval'] == 'OFFERED_TO_C'
            queue = app.runtime.store.one('runtime_queue', offer['queue_id'])
            cause = json.loads(queue['cause_json'])[0]['reference_id']
            cue = json.loads(RecordService(app.runtime.store).memory.read(cause)['text'])
            value = cue['learning_value']
            assert (value['goal_value'] == 'HIGH') == bool(missed)
            assert (value['future_reuse'] == 'HIGH') == (missed in (True, 'two-failures', 'linked-later'))
            advance(app)
            assert len(app.runtime.store.all('lessons')) == 1
            assert len(calls) == (6 if missed in ('two-failures', 'linked-later') else 4 if missed else 0)
            save(app, text='日程·秋分\n傍晚', privacy='PROJECT', request_id='new.day')
            save(app, text='云海·片段\n窗边', privacy='PROJECT', request_id='new.clip')
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            video_first = missed is True or missed in ('repeated', 'two-failures', 'linked-later')
            for text, answer, learned in (('看云海时聊的镜头','窗边',video_first), ('秋分组几点出发','傍晚',not video_first)):
                reply = app.chat(text, topic='screening', privacy='PROJECT')
                assert reply['render_state'] == 'UNVERIFIED_MODEL_WORDING'
                assert (answer in reply['text']) == learned
                assert (reply['judgment']=='ASK') != learned
                assert 'SYNTHETIC footage' not in str(calls[-2:])
            app.pause(False)
            assert app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
            assert len(app.runtime.store.all('lessons')) == 2


def test_interleaved_corrections_teach_independent_recall_methods(tmp_path):
    from nana_core.continuity.context import search_saved_notes

    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        growth = app.runtime.work.note_retrieval_growth

        def pair(key, cue, title, target=None):
            return save(app, text=title+'\n用户确认', privacy='PROJECT', request_id=key, target_id=target,
                        recall_cue=cue, request_digest=digest([key, cue, title]))['memory_id']

        schedules = {}

        for i, (team, venue) in enumerate(zip(('夏至','春分','大寒','霜降'), ('西湖','北海','东江','南山'))):
            schedules[team] = pair(f'a.{i}', team+'的排练时间', '日程·'+team)
            pair(f'b.{i}', '去'+venue+'怎么走', venue+'·路线')
        for _ in range(2):
            assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
        # Another way to ask about the same event is not a correction to its first name.
        for i, (team, mid) in enumerate(schedules.items()):
            assert pair(f'alias.{i}', '哪天轮到'+team, '日程·'+team, mid) == mid
        assert growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
        advance(app)
        later = [save(app, text=title, privacy='PROJECT', request_id=f'later.{i}')['memory_id']
                 for i, title in enumerate(('日程·谷雨\n周六', '洱海·路线\n南门'))]
    with LifeApplication(home, clock=clock) as app:
        r = app.runtime

        def lookup(question):
            rows, refs, _ = search_saved_notes(r.store, r.authority, r.config.entity_id,
                                                r.config.scopes, ('PROJECT',), (question,))
            return [row['memory_id'] for row in rows], refs

        unseen = save(app, text='日程·立冬\n周五', privacy='PROJECT', request_id='unseen')['memory_id']
        first, second = lookup('谷雨的排练时间'), lookup('去洱海怎么走')
        assert lookup('立冬的排练时间') == ([unseen], first[1])
        other = lookup('哪天轮到立冬')
        assert other[0] == [unseen] and other[1] and other[1] != first[1]
        assert first[0] == later[:1] and second[0] == later[1:] and first[1] != second[1]
        save(app, text='临时安排·谷雨\n改期', privacy='PROJECT', request_id='change',
             recall_cue='谷雨的排练时间', request_digest=digest('change'))
        # The very next turn may precede G's scheduled independent reassessment.
        assert lookup('立冬的排练时间') == ([], ()) and lookup('去洱海怎么走') == second
        r.work.note_retrieval_growth.slice('project-work')
        assert not lookup('夏至的排练时间')[0] and lookup('去洱海怎么走') == second
        assert lookup('哪天轮到立冬') == other
        assert not r.store.all('cognitive_requests')


def test_same_lookup_cue_in_two_named_discussions_keeps_each_correction(tmp_path):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()
    def interpret(request):
        text = request['role_input']['dialogue']['text']
        terms = ['散场碰头']
        if '《' not in text and '海风' in text:
            terms.insert(0, '海风')
        return {'recall_saved_note':True, 'recall_query_terms':terms}
    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for name, place in (('海风','西侧小厅'), ('春雷','东门')):
                reply = app.chat(f'《{name}》散场碰头在哪？', privacy='PROJECT', retain_shared_life=True)
                assert reply['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                save(app, text=f'{name}闭幕安排\n{place}', privacy='PROJECT',
                     request_id='link.'+name.encode().hex(), request_digest=digest(name),
                     recall_exchange_id=reply['recall_exchange_id'])
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            assert '西侧小厅' in app.chat('看完《海风》去哪儿集合？', privacy='PROJECT')['text']
            assert '东门' in app.chat('《春雷》结束后咱们在哪儿见？', privacy='PROJECT')['text']
            save(app, text='海风开场安排\n北门', privacy='PROJECT', request_id='other')
            hit = app.chat('海风结束后咱们在哪集合？', privacy='PROJECT')
            assert '西侧小厅' in hit['text'] and '北门' not in str(calls[-1])
            save(app, text='海风散场碰头的另一份记录\n停车场', privacy='PROJECT', request_id='conflict')
            assert app.chat('海风和春雷看完分别去哪？', privacy='PROJECT')['judgment'] == 'ASK'
            assert not supplied_notes(calls[-1])
        clock.advance(25 * 3600 * SECOND)
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for text in ('散场碰头在哪？', '《晨光》结束后呢？', '《海风》和《春雷》分别呢？'):
                assert app.chat(text, privacy='PROJECT')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
            assert len(calls) == 18


@pytest.mark.parametrize("independent", [True, False, "familiar-first", "fixed-title", "fixed-unchecked",
                                           "two-questions", "unchecked-question", "dictated", "suffixes", "suffixes-unchecked",
                                           "suffixes-dictated", "suffixes-one-style", "same-order", "same-unchecked",
                                           "same-styles", "same-unchecked-style", "returning-driver", "same-driver-checks", "same-team", "team-recycled",
                                           "mixed-roles", "one-mix", "mixed-directions", "opening-closing", "opening-unchecked", "opening-moved", "closing-moved", "moved-unchecked",
                                           "crew", "crew-unchecked", "crew-two-questions", "crew-unchecked-question",
                                           "one-rotation", "nested-rotation", "reused-rotation", "fixed-rotation"])
def test_learn_field_cues_across_unseen_orders_and_retract_after_wrong_role(tmp_path, independent):
    home = tmp_path / 'life'
    initialize(home, active=0)
    clock = VirtualClock()

    nested = independent == 'nested-rotation'

    def interpret(request):
        text = request['role_input']['dialogue']['text']
        if nested:
            return {'recall_saved_note': True, 'recall_query_terms': ['银河' if '银河' in text else '飞雪']}
        terms = ['林夏', '银河', '白芷'] if '银河' in text else [text]
        return {'recall_saved_note':True, 'recall_query_terms':terms}

    sound = {'银河':'清波', '飞雪':'雪峰', '晴天':'云杉', '夜曲':'清泉', '逐风':'听雨'}
    crew = str(independent).startswith('crew')
    directions = independent == 'mixed-directions'
    team = independent in ('same-team', 'team-recycled')
    returning = team or directions or independent in ('returning-driver', 'same-driver-checks')
    combined = directions or independent in ('mixed-roles', 'one-mix')
    moved = independent in ('opening-moved', 'closing-moved', 'moved-unchecked')
    front = moved or independent in ('opening-closing', 'opening-unchecked')
    two_styles = front or returning or combined or independent in ('same-styles', 'same-unchecked-style')

    def question(film, name, driver, order, *, written=False, alternate=()):
        parts = (f'放映{film}', f'记板的是{name}', f'开车的是{driver}')
        if (front and not moved) or directions or crew or str(independent).startswith('suffixes'):
            parts = (f'放映《{film}》', f'{name}记板', f'{driver}开车')
        if alternate:
            title, recorder, chauffeur = parts
            parts = (title, f'负责记录的{name}' if 1 in alternate else recorder,
                     f'负责驾驶的{driver}' if 2 in alternate else chauffeur)
        if written:
            return '；'.join(parts[i] for i in order) + '；碰头地点呢？'
        if front:
            return '在哪集合？' + '，'.join(parts[i] for i in order)
        if crew:
            parts += (f'收声交给{sound[film]}',)
            index = {'飞雪':3, '晴天':0, '夜曲':1, '逐风':2, '银河':0}[film]
            order = (*order[:index], 3, *order[index:])
            if independent == 'crew-unchecked' and film == '逐风':
                order = (2,3,0,1)  # Repeats the evaluation order.
        return '，'.join(parts[i] for i in order) + '，在哪集合？'

    def note(film, name, driver, door):
        if crew:
            door = f'录音：{sound[film]}\n{door}'
        return f'剧目·{film}\n场记：{name}\n司机：{driver}\n{door}'

    def ask(text):
        return app.chat(text, privacy='PROJECT', retain_shared_life=True)

    driver_name = '林夏雨' if nested else '白芷'
    query = question('银河', '林夏', driver_name, (2,1,0), alternate=(2,) if combined else ())
    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            right = note('银河', '林夏', driver_name, '南楼')
            other = note('银河', driver_name, '林夏', '北楼')
            save(app, text=right, privacy='PROJECT', request_id='right')
            alternative = save(app, text=other, privacy='PROJECT', request_id='other')
            if crew:
                save(app, text=right.replace('清波', '远山').replace('南楼', '东楼'), privacy='PROJECT', request_id='third')
            assert ask(query)['judgment'] == 'ASK'
            examples = [('飞雪','飞鸟','山川',(0,1,2)), ('晴天','绿柳','江南',(1,2,0)),
                        ('夜曲','辰星','万里',(2,0,1)), ('逐风','蓝桥','云松',(0,2,1) if independent else (2,0,1))]
            if two_styles or independent in ('same-order', 'same-unchecked'):
                # Both spoken examples start with the film. Only independent
                # checks rotate each role through all three positions.
                examples[1] = ('晴天','绿柳','江南',(0,1,2))
                if two_styles or independent == 'same-order':
                    examples[3] = ('逐风','蓝桥','云松',(1,2,0))
            if moved:
                # Keep only the work in place. Each independent check must
                # move it again, using the other complete question style.
                examples[1] = ('晴天','绿柳','江南',(0,2,1))
            if returning:
                examples[1] = ('晴天','绿柳','山川',(0,1,2))
                if team:
                    examples[1] = ('晴天','飞鸟','山川',(0,1,2))
                    if independent == 'team-recycled':
                        examples[3] = ('逐风','万里','辰星',(1,2,0))
                if independent == 'same-driver-checks':
                    examples[3] = ('逐风','蓝桥','万里',(1,2,0))
            fixed = independent in ('fixed-title', 'fixed-unchecked')
            if fixed:
                # The examples swap only people. Check the original leading
                # clause at both new positions, or just the middle position.
                examples[1:] = [('晴天','绿柳','江南',(0,2,1)), ('夜曲','辰星','万里',(1,0,2)),
                                ('逐风','蓝桥','云松',(1,2,0) if independent == 'fixed-title' else (2,0,1))]
            if str(independent).endswith('-rotation'):
                # One corrected miss. Both later annotations use new works
                # and must independently relocate all three fields.
                examples.pop()
                if nested:
                    examples = [('飞雪','林青','林青山',(0,1,2)), ('晴天','江南春','江南',(1,2,0)),
                                ('夜曲','星辰','云星辰',(2,0,1))]
                if independent == 'reused-rotation':
                    examples[2] = ('夜曲','山川','万里',(2,0,1))
                elif independent == 'fixed-rotation':
                    examples[2] = ('夜曲','辰星','万里',(2,1,0))
            if independent == 'familiar-first':
                examples.insert(2, ('海边', '冬青', '景云', (0,1,2)))
            for i, (film, name, driver, order) in enumerate(examples):
                written = two_styles and (i == 1 or (i == 2 and independent not in ('same-unchecked-style', 'opening-unchecked', 'moved-unchecked')))
                if independent == 'closing-moved':
                    written = not written
                alternate = (1, 2) if written else ()
                if combined and i >= 2:
                    # Independent questions must exercise opposite mixtures.
                    alternate = (2,) if i == 2 or independent == 'one-mix' else (1,)
                cue = question(film, name, driver, order, written=written, alternate=alternate)
                if independent == 'suffixes-unchecked' and i == 3:
                    cue = question(film, name, driver, (2,0,1))
                if ((independent in ('dictated', 'suffixes-dictated') and i in (1, 2))
                        or (independent == 'suffixes-one-style' and i == 1)):
                    cue = cue.replace('，', '；').replace('在哪集合？', '碰头地点呢？')
                if ((independent in ('two-questions', 'crew-two-questions') and i in (1, 2))
                        or (independent in ('unchecked-question', 'crew-unchecked-question') and i == 1)):
                    cue = cue.replace('在哪集合？', '碰头地点呢？')
                if not i:
                    miss = ask(cue)
                    assert miss['judgment'] == 'ASK'
                    feedback = dict(recall_exchange_id=miss['recall_exchange_id'])
                else:
                    feedback = dict(recall_cue=cue)
                save(app, text=note(film, name, driver, '后台'), privacy='PROJECT', request_id=f'fix.{i}',
                     request_digest=digest(cue), **feedback)
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
        with LifeApplication(home, clock=clock, router=router) as app:
            advance(app)
        if crew or nested:
            clock.advance(86_401_000_000)  # Leave the original daily budget unchanged.
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            hit = ask(query)
            if not independent or independent in ('reused-rotation', 'fixed-rotation', 'opening-unchecked', 'moved-unchecked', 'same-unchecked', 'same-unchecked-style', 'same-driver-checks', 'team-recycled', 'one-mix', 'fixed-unchecked', 'unchecked-question', 'suffixes-unchecked',
                                                   'crew-unchecked', 'crew-unchecked-question', 'suffixes-one-style'):
                # Ordinary normalization can still qualify independently.
                from nana_core.continuity.retrieval_growth import CUE_EVALUATORS
                r = app.runtime
                assert qualified_method(r.store, r.authority, r.config.entity_id, 'project-work',
                                        r.config.privacy_classes, profile=CUE_EVALUATORS[16]) is None
                assert hit['judgment'] == 'ASK' and 'recall_basis' not in hit
                return
            job, = app.runtime.store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
            results = RecordService(app.runtime.store).read(job[0])['payload']['results']
            assert results['BASELINE']['passed'] == 0
            assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
            assert hit.get('recall_basis') == 'LEARNED_METHOD' and '南楼' in hit['text'], hit
            if independent == 'one-rotation' or nested:
                assert results['BASELINE']['checked'] == results['EVALUATE']['checked'] == results['TRANSFER']['checked'] == 1
            if independent == 'familiar-first':
                assert results['EVALUATE']['checked'] == 2
                assert results['TRANSFER']['checked'] == 1
            assert '北楼' not in str(calls[-1])
            if nested:
                for missing in ('林夏雨', '林夏风'):
                    ambiguous = ask(query.replace('记板的是林夏', '记板的是' + missing))
                    assert ambiguous['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            if crew:
                assert '东楼' not in str(calls[-1])
                assert '东楼' in ask(query.replace('清波', '远山'))['text']
                assert ask(query.replace('收声交给', '开车的是'))['judgment'] == 'ASK'
            alternate = (1,) if combined else (1, 2) if two_styles else ()
            swapped = question('银河', driver_name, '林夏', (2,0,1) if fixed else (1,0,2),
                               written=two_styles, alternate=alternate)
            if two_styles:
                mixed = ask(swapped.replace('负责记录的', '负责驾驶的' if combined else '记板的是'))
                assert mixed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            if independent in ('dictated', 'suffixes-dictated'):
                swapped = swapped.replace('，', '；').replace('在哪集合？', '碰头地点呢？')
                mixed = ask(swapped.replace('；', '，', 1))
                assert mixed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            if independent in ('two-questions', 'crew-two-questions'):
                swapped = swapped.replace('在哪集合？', '碰头地点呢？')
            assert '北楼' in ask(swapped)['text'] and '南楼' not in str(calls[-1])
            save(app, text=other, privacy='PROJECT', request_id='redirect', target_id=alternative['memory_id'],
                 request_digest=digest(query), recall_exchange_id=hit['exchange_record_id'])
            before = len(calls)
            after_feedback = ask(swapped)
            assert len(calls) == before + 2, after_feedback
            assert after_feedback['judgment'] == 'ASK' and not supplied_notes(calls[-1])
            app.pause(False)
            app.runtime.work.note_retrieval_growth.slice('project-work')
            assert selected(app) is None
