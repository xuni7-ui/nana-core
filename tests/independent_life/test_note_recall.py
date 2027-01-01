"""Actual original-Store/HTTP plumbing; fixture hints are NOT model semantics."""

import json

import pytest

from nana_core.life.application import LifeApplication
from nana_core.life.config import load_config, update_config
from nana_core.life.memory_notes import save
from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation
from nana_core.presence.authority import VirtualClock
from .conftest import initialize
from .test_dialogue import relay


def supplied_notes(request):
    return [
        json.loads(b["data_json"])
        for b in json.loads(request["context_json"])["blocks"]
        if b["kind"] == "MEMORY"
        and json.loads(b["data_json"])["epistemic_kind"] == "STATEMENT"
        and json.loads(b["data_json"])["memory_type"] == "SEMANTIC"
    ]


def render_from_supplied_sources(request):
    notes = supplied_notes(request)
    return "SYNTHETIC supplied user statement: " + notes[0]["text"] if notes else "SYNTHETIC no supplied note"


@pytest.mark.parametrize("explicit_recall, use_surface", ((False, False), (True, False), (True, True)))
def test_saved_note_recall_changes_original_c_before_render_and_after_withdrawal(tmp_path, monkeypatch, explicit_recall, use_surface):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.records import RecordService
    from nana_core.continuity.world_loop.cognition import CognitionRequest
    from nana_core.storage import canonical

    home = tmp_path / "home"
    cfg = initialize(home, active=0)
    if use_surface:
        binding = SurfaceBinding(binding_id="test.recall", platform="cloud.local", surface="chat.direct", adapter="shadow.local")
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "surface_bindings": (binding,)}),
                      expected_revision=cfg.revision)
    clock = VirtualClock()
    lookups = []
    lookup = MemoryService.literal_notes

    def counted_lookup(self, **kwargs):
        lookups.append(kwargs["terms"])
        return lookup(self, **kwargs)

    monkeypatch.setattr(MemoryService, "literal_notes", counted_lookup)
    with (
        relay(home, "CHAT", renderer=render_from_supplied_sources,
              recall_query_terms=("ORION",),
              meaning_builder=lambda _: {"recall_saved_note": True,
                  "communication_proposal": {"approach": "PLAY"}} if explicit_recall else {}) as (router, calls),
        LifeApplication(home, clock=clock, router=router) as app,
    ):
        app.pause()
        note = save(app, text="SYNTHETIC ORION window is Friday.", privacy="PROJECT",
                    request_id="proof.note")["memory_id"]
        records = RecordService(app.runtime.store)

        def ask(message_id):
            text = "What did I save about ORION?"
            if use_surface:
                return app.surfaces.receive(SurfaceObservation(binding_id=binding.binding_id,
                    event_id=message_id, text=text, privacy_class="PROJECT"))
            return app.chat(text, privacy="PROJECT", message_id=message_id)

        grounded = ask("proof.grounded")
        assert [request["cognitive_role"] for request in calls] == ["INTERPRET", "SOCIAL"]
        assert grounded["judgment"] == "WATCH"
        assert ("saved user note" in calls[1]["role_input"]["dialogue"]["communication_purpose"]["purpose"]) == explicit_recall
        assert (calls[1]["role_input"]["dialogue"]["communication_purpose"].get("choice") or {}).get("approach") == (
            "EXPLAIN" if explicit_recall else None)
        assert calls[1]["role_input"]["dialogue"]["communication_purpose"]["respond_to_memory_ids"] == [grounded["message_memory_id"]]
        assert (note in records.support(grounded["cycle_record_id"])) == explicit_recall
        assert "saved_note_recall" not in records.read(grounded["cycle_record_id"])["payload"]["context_fit"]
        assert note not in calls[0]["source_context_refs"]
        assert [row["memory_id"] for row in supplied_notes(calls[1])] == [note]

        app.forget(note)
        assert records.current_support(grounded["cycle_record_id"]) != explicit_recall
        missing = ask("proof.withdrawn")
        assert [request["cognitive_role"] for request in calls[2:]] == ["INTERPRET", "SOCIAL"]
        assert missing["judgment"] == ("ASK" if explicit_recall else "WATCH")
        assert missing["intention"] == "SOCIAL_INTERACTION"
        assert (calls[3]["role_input"]["dialogue"]["communication_purpose"].get("choice") or {}).get("approach") == (
            "CHAT" if explicit_recall else None)
        assert supplied_notes(calls[3]) == [] and note not in calls[3]["source_context_refs"]
        assert lookups == [("ORION",), ("ORION",)]
        print("explicit_recall=", explicit_recall, "surface=", use_surface, "wire_bytes=", [
            len(app.session.transport.request_body(CognitionRequest.model_validate_json(canonical(request))))
            for request in calls
        ])
        assert not app.runtime.store.all("actions") and not app.runtime.store.all("subject_goal_candidates")


def test_cross_private_surface_note_correction_distinguishes_namesake_matters(tmp_path):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.records import RecordService
    from nana_core.life.control import dispatch

    home = tmp_path / 'home'
    writer = SurfaceBinding(binding_id='test.private.writer', platform='cloud.local',
                            surface='chat.direct', adapter='shadow.local')
    reader = SurfaceBinding(binding_id='test.private.reader', platform='nana.space',
                            surface='chat.direct', adapter='shadow.local')
    config = initialize(home, active=0)
    update_config(home, config.model_copy(update={'revision': config.revision + 1,
        'surface_bindings': (writer, reader), 'provider_context_tokens': 32768}), expected_revision=config.revision)

    def meaning(call):
        text = call['role_input']['dialogue']['text']
        return {'recall_saved_note': True,
                'recall_query_terms': [word for word in ('MIRROR', 'ALPHA', 'BRAVO') if word in text]}

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=meaning,
               context_limit=32768) as (router, calls), LifeApplication(home, clock=VirtualClock(), router=router) as app:
        app.pause()
        store = app.runtime.store
        identity = app.runtime.identity_id
        records = RecordService(store)

        def note(binding, key, text, target=None):
            return dispatch(app, {'operation': 'memory-note', 'request_id': key, 'text': text,
                'privacy': 'PROJECT', 'target_id': target, 'surface_binding_id': binding.binding_id,
                'request_digest': None})['memory_id']

        def ask(key, thread, question):
            return app.surfaces.receive(SurfaceObservation(binding_id=reader.binding_id, event_id=key,
                thread_id=thread, topic=thread, text=question, privacy_class='PROJECT'))

        obsolete = 'ORCHID-OBSOLETE-RUNNER'
        old = note(writer, 'alpha.initial', 'SYNTHETIC ALPHA MIRROR runner is '+obsolete)
        other = note(reader, 'bravo.initial', 'SYNTHETIC BRAVO MIRROR runner is FINCH-OTHER-RUNNER')
        first = ask('alpha.quote', 'alpha-thread', 'What did I save about the ALPHA runner?')
        assert first['judgment'] == 'WATCH' and obsolete in first['text']
        assert old in records.support(first['cycle_record_id'])

        corrected = note(writer, 'alpha.corrected', 'SYNTHETIC ALPHA MIRROR runner is WREN-CURRENT-RUNNER', old)
        assert MemoryService(store).read(corrected)['correction_of'] == old
        assert store.one('memories', old)['assessment'] == 'SUPERSEDED'
        assert MemoryService(store).read(other)['assessment'] == 'CURRENT'

        after = ask('alpha.follow-up', 'alpha-thread', 'What did I save about MIRROR for ALPHA?')
        assert [call['cognitive_role'] for call in calls[-2:]] == ['INTERPRET', 'SOCIAL']
        assert all(obsolete not in json.dumps(call) for call in calls[-2:])
        assert after['judgment'] == 'WATCH' and 'WREN-CURRENT-RUNNER' in after['text']
        assert [row['memory_id'] for row in supplied_notes(calls[-1])] == [corrected]
        assert corrected in records.support(after['cycle_record_id'])

        separate = ask('bravo.follow-up', 'bravo-thread', 'What did I save about MIRROR for BRAVO?')
        assert separate['judgment'] == 'WATCH' and 'FINCH-OTHER-RUNNER' in separate['text']
        assert [row['memory_id'] for row in supplied_notes(calls[-1])] == [other]
        assert not any('WREN-CURRENT-RUNNER' in frame['context_json'] for frame in calls[-2:])
        assert ask('which-mirror', 'unqualified-thread', 'What did I save about MIRROR?')['judgment'] == 'ASK'
        assert ask('both-mirrors', 'compare-thread', 'What did I save about MIRROR for ALPHA and BRAVO?')['judgment'] == 'ASK'

        app.forget(corrected)
        missing = ask('alpha.after-withdrawal', 'alpha-thread', 'What did I save about MIRROR for ALPHA?')
        assert missing['judgment'] == 'ASK'
        assert supplied_notes(calls[-1]) == []
        assert other not in records.support(missing['cycle_record_id'])
        assert MemoryService(store).read(other)['assessment'] == 'CURRENT'
        assert app.runtime.identity_id == identity and len(calls) == 12
        assert not store.all('actions') and not store.all('grants')


def test_private_sequence_person_correction_survives_withdrawal_of_quoted_note(tmp_path):
    from nana_core.life.control import request
    from tests.first_life_android_v2.test_continuous_inputs import running_owner

    home = tmp_path / 'home'
    config = initialize(home, active=0)
    binding = SurfaceBinding(binding_id='test.private', platform='cloud.local',
                             surface='chat.direct', adapter='shadow.local')
    update_config(home, config.model_copy(update={
        'revision': config.revision + 1,
        'surface_bindings': (binding,),
        'provider_context_tokens': 32768,
    }), expected_revision=config.revision)

    old_person = 'ORCHID-OLD-RUNNER'
    current_person = 'KESTREL-CURRENT-RUNNER'
    preface = 'About the MIRROR runner you just quoted, I need to correct the name.'
    correction = f'Correction: the runner for MIRROR is {current_person}.'

    def meaning(call):
        dialogue = call['role_input']['dialogue']
        if dialogue['text'] == correction:
            prior = dialogue['recent_turns']
            if not any(turn['speaker'] == 'USER' and turn['text'] == preface for turn in prior):
                return {'kind': 'UNCLEAR'}
            return {'kind': 'CORRECTION'}
        return {'recall_saved_note': dialogue['text'].startswith('What did I save')}

    def render(call):
        dialogue = call['role_input']['dialogue']
        if dialogue['text'] == correction:
            return f'SYNTHETIC corrected runner: {current_person}' if (
                dialogue['context_mode'] == 'CORRECTION'
                and 'Acknowledge the correction' in dialogue['communication_purpose']['purpose']
            ) else 'SYNTHETIC correction was not understood'
        return render_from_supplied_sources(call)

    def observation(event_id, text):
        return {'binding_id': binding.binding_id, 'event_id': event_id, 'thread_id': 'mirror-private',
                'privacy_class': 'PROJECT', 'text': text}

    def owner_call(command):
        receipt = request(home, command, timeout=8)
        assert receipt['ok'], receipt
        return receipt['result']

    def note(key, text, target=None):
        return owner_call({'operation': 'memory-note', 'request_id': key, 'text': text,
                           'privacy': 'PROJECT', 'target_id': target, 'surface_binding_id': binding.binding_id,
                           'request_digest': None})['memory_id']

    def ask(key):
        return owner_call({'operation': 'surface',
                           'observation': observation(key, 'What did I save about the MIRROR runner?')})

    with relay(home, 'CHAT', renderer=render, meaning_builder=meaning,
               recall_query_terms=('MIRROR',), context_limit=32768) as (router, calls):
        with running_owner(home, router) as owner:
            identity = owner['identity']
            old_note = note('mirror.initial', f'SYNTHETIC MIRROR runner is {old_person}.')
            quoted = ask('mirror.quote-old')
            assert old_person in quoted['text']
            assert [entry['memory_id'] for entry in supplied_notes(calls[-1])] == [old_note]

            combined = owner_call({'operation': 'surface-sequence', 'observations': [
                observation('mirror.preface', preface), observation('mirror.correction', correction),
            ]})
            before, corrected = combined['results']
            assert combined['coalesced'] and before['text'] is None
            assert corrected['mode'] == 'CORRECTION' and corrected['judgment'] == 'WATCH'
            assert corrected['text'] == f'SYNTHETIC corrected runner: {current_person}'
            assert corrected['respond_to_memory_ids'] == [before['message_memory_id'], corrected['message_memory_id']]
            correction_input = calls[-2]['role_input']['dialogue']
            assert correction_input['text'] == correction
            assert correction_input['recent_turns'][-1]['text'] == preface
            previous_quote, = [turn for turn in correction_input['recent_turns']
                               if turn['speaker'] == 'ASSISTANT' and old_person in turn['text']]
            assert old_note in previous_quote['support_memory_ids']

            # Speech alone does not authorize a durable fact change. Use the
            # original explicit note correction, then erase the quoted source.
            new_note = note('mirror.corrected', correction, old_note)
            assert owner_call({'operation': 'forget', 'memory_id': old_note})['forgotten'] == old_note
            after = ask('mirror.hot-recall')
            assert after['judgment'] == 'WATCH' and current_person in after['text']
            assert [entry['memory_id'] for entry in supplied_notes(calls[-1])] == [new_note]
            for call in calls[-2:]:
                assert old_note not in call['source_context_refs']
                assert old_person not in json.dumps(call)
                assert any(turn['speaker'] == 'USER' and turn['text'] == correction
                           for turn in call['role_input']['dialogue']['recent_turns'])
        assert owner['actions'] == 0 and not owner['unknown']

        with running_owner(home, router) as reopened:
            assert reopened['identity'] == identity
            after_restart = ask('mirror.restarted-recall')
            assert after_restart['judgment'] == 'WATCH' and current_person in after_restart['text']
            assert [entry['memory_id'] for entry in supplied_notes(calls[-1])] == [new_note]
            for call in calls[-2:]:
                assert old_note not in call['source_context_refs']
                assert old_person not in json.dumps(call)
        assert reopened['actions'] == 0 and not reopened['unknown']
        assert [call['cognitive_role'] for call in calls] == [
            'INTERPRET', 'SOCIAL', 'INTERPRET', 'INTERPRET', 'SOCIAL',
            'INTERPRET', 'SOCIAL', 'INTERPRET', 'SOCIAL',
        ]


def test_note_withdrawn_after_lookup_reaches_c_as_uncertain(tmp_path, monkeypatch):
    home = tmp_path / "home"
    initialize(home, active=0)
    with (
        relay(home, "CHAT", recall_query_terms=("ORION",),
              meaning_builder=lambda _: {"recall_saved_note": True}) as (router, calls),
        LifeApplication(home, clock=VirtualClock(), router=router) as app,
    ):
        app.pause()
        note = save(app, text="SYNTHETIC ORION window is Friday.", privacy="PROJECT",
                    request_id="race.note")["memory_id"]
        step = app.runtime.step

        def step_after_withdrawal(*args, **kwargs):
            monkeypatch.setattr(app.runtime, "step", step)
            app.forget(note)
            return step(*args, **kwargs)

        monkeypatch.setattr(app.runtime, "step", step_after_withdrawal)
        answer = app.chat("What did I save about ORION?", privacy="PROJECT", message_id="race.question",
                          retain_shared_life=True)
        from nana_core.continuity.records import RecordService
        assert "recall_span" not in RecordService(app.runtime.store).read(answer["exchange_record_id"])["payload"]
        assert "recall_exchange_id" not in answer
        assert answer["judgment"] == "ASK"
        assert [request["cognitive_role"] for request in calls] == ["INTERPRET", "SOCIAL"]
        assert all(note not in request["source_context_refs"] for request in calls)
        assert not app.runtime.store.all("actions")


@pytest.mark.parametrize("term", ("ORION", "灯塔"))
def test_explicit_recording_date_scopes_original_c_recall_before_the_result_limit(tmp_path, term):
    from datetime import datetime, timezone
    from nana_core.continuity.records import RecordService

    home = tmp_path / "home"
    cfg = initialize(home, active=0)
    update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "timezone": "Asia/Shanghai"}),
                  expected_revision=cfg.revision)
    # These records are saved on different local dates within the same UTC day.
    start = datetime(2026, 11, 14, 15, 59, 59, tzinfo=timezone.utc)
    clock = VirtualClock(int(start.timestamp()) * 1_000_000)
    with (relay(home, "CHAT", renderer=render_from_supplied_sources, recall_query_terms=(term,),
                meaning_builder=lambda _: {"recall_saved_note": True}, context_limit=32768) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        checked = save(app, text=f"SYNTHETIC {term} first day planning.", privacy="PROJECT",
                       request_id="dated.first")["memory_id"]
        clock.advance(2_000_000)
        later = [
            save(app, text=f"SYNTHETIC {term} later plan {number}.", privacy="PROJECT",
                 request_id=f"dated.later.{number}")["memory_id"]
            for number in range(5)
        ]

        chosen = app.chat(f"我在2026年11月14日保存的 {term} 笔记写了什么？",
                          message_id="dated.question", privacy="PROJECT")
        assert chosen["judgment"] == "WATCH"
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [checked]
        assert chosen["text"] == f"SYNTHETIC supplied user statement: SYNTHETIC {term} first day planning."

        app.forget(checked)
        withdrawn = app.chat(f"What {term} note did I save on 2026-11-14?", privacy="PROJECT",
                             message_id="dated.withdrawn")
        assert withdrawn["judgment"] == "ASK"
        assert not supplied_notes(calls[-1])
        invalid_date = app.chat(f"What {term} note did I save on 2026-02-30?", privacy="PROJECT",
                                message_id="dated.invalid")
        assert invalid_date["judgment"] == "ASK"
        support = RecordService(app.runtime.store).support(invalid_date["cycle_record_id"])
        assert not set(support).intersection(later)
        assert not supplied_notes(calls[-1])
        ordinary = app.chat(f"What notes did I save about {term} after the event of 2026-11-14?",
                            privacy="PROJECT", message_id="dated.ordinary")
        assert ordinary["judgment"] == "ASK"
        support = RecordService(app.runtime.store).support(ordinary["cycle_record_id"])
        assert set(support).intersection(later) == set(later[-4:])
        assert not supplied_notes(calls[-1])
        assert not set(later).intersection(calls[-1]["source_context_refs"])
        assert "later plan" not in ordinary["text"]
        assert checked not in calls[-1]["source_context_refs"]
        assert len(calls) == 8


@pytest.mark.parametrize("question,reverse", [
    ("我从2026年11月14日到2026年11月15日保存的 ORION 笔记写了什么？",
     "我从2026年11月15日到2026年11月14日保存的 ORION 笔记写了什么？"),
    ("What ORION notes did I save from 2026-11-14 through 2026-11-15?",
     "What ORION notes did I save from 2026-11-15 through 2026-11-14?"),
    ("What ORION notes did I save between 2026-11-14 and 2026-11-15?",
     "What ORION notes did I save between 2026-11-15 and 2026-11-14?"),
], ids=["zh-from-to", "en-from-through", "en-between"])
def test_explicit_recording_range_binds_original_c_to_both_local_dates(tmp_path, question, reverse):
    from datetime import datetime, timezone
    from nana_core.continuity.records import RecordService

    home = tmp_path / "home"
    cfg = initialize(home, active=0)
    update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "timezone": "Asia/Shanghai"}),
                  expected_revision=cfg.revision)

    def seed(day, hour, minute, second, label):
        instant = datetime(2026, 11, day, hour, minute, second, tzinfo=timezone.utc)
        clock = VirtualClock(int(instant.timestamp()) * 1_000_000)
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            mid = save(app, text=f"SYNTHETIC ORION {label}.", privacy="PROJECT",
                       request_id=f"range.{label}")["memory_id"]
            return mid, clock, app.runtime.identity_id

    first, _, identity = seed(14, 15, 59, 59, "first")
    last, _, _ = seed(15, 15, 59, 59, "last")
    outside, clock, _ = seed(15, 16, 0, 0, "outside")
    with (relay(home, "CHAT", renderer=render_from_supplied_sources, recall_query_terms=("ORION",),
                meaning_builder=lambda _: {"recall_saved_note": True}, context_limit=32768) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        assert app.runtime.identity_id == identity
        records = RecordService(app.runtime.store)
        picked = app.chat(question, topic="range", message_id="range.valid", privacy="PROJECT")
        assert picked["judgment"] == "ASK"
        assert {first, last, outside}.intersection(records.support(picked["cycle_record_id"])) == {first, last}

        app.forget(last)
        rest = app.chat(question, topic="range-current", message_id="range.withdrawn", privacy="PROJECT")
        assert rest["judgment"] == "WATCH"
        assert records.support(rest["cycle_record_id"]).count(first) == 1
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [first]

        invalid = app.chat(reverse, topic="range-invalid", message_id="range.invalid", privacy="PROJECT")
        assert invalid["judgment"] == "ASK"
        assert not {first, last, outside}.intersection(records.support(invalid["cycle_record_id"]))
        assert not supplied_notes(calls[-1])
        assert len(calls) == 6 and not app.runtime.store.all("actions")


def test_explicit_date_can_supply_recall_scope_without_inventing_keywords(tmp_path):
    from datetime import datetime, timezone
    from nana_core.continuity.records import RecordService

    home = tmp_path / "home"
    initialize(home, active=0)
    start = datetime(2026, 11, 14, 23, 59, 59, tzinfo=timezone.utc)
    clock = VirtualClock(int(start.timestamp()) * 1_000_000)
    with (relay(home, "CHAT", renderer=render_from_supplied_sources, context_limit=32768,
                meaning_builder=lambda _: {"recall_saved_note": True}) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        inside = save(app, text="SYNTHETIC plan with no keyword in the question.", privacy="PROJECT",
                      request_id="date-only.inside")["memory_id"]
        clock.advance(2_000_000)
        outside = save(app, text="SYNTHETIC next date other plan. What did I save?", privacy="PROJECT",
                       request_id="date-only.outside")["memory_id"]
        records = RecordService(app.runtime.store)

        question = "What did I save on 2026-11-14?"
        chosen = app.chat(question, topic="date-only", message_id="date-only.question", privacy="PROJECT")
        assert chosen["judgment"] == "WATCH"
        assert {inside, outside}.intersection(records.support(chosen["cycle_record_id"])) == {inside}
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [inside]

        no_scope = app.chat("What did I save?", topic="no-scope", message_id="date-only.unscoped", privacy="PROJECT")
        assert no_scope["judgment"] == "ASK" and not supplied_notes(calls[-1])
        app.forget(inside)
        withdrawn = app.chat(question, topic="date-only", message_id="date-only.withdrawn", privacy="PROJECT")
        assert withdrawn["judgment"] == "ASK" and not supplied_notes(calls[-1])
        assert outside not in records.support(withdrawn["cycle_record_id"])
        assert len(calls) == 6


def test_relative_recall_uses_the_recording_day_when_the_question_arrived(tmp_path):
    from datetime import datetime, timezone

    home = tmp_path / "home"
    cfg = initialize(home, active=0)
    update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "timezone": "Asia/Shanghai"}),
                  expected_revision=cfg.revision)
    before_midnight = datetime(2026, 11, 14, 15, 59, 59, tzinfo=timezone.utc)
    clock = VirtualClock(int(before_midnight.timestamp()) * 1_000_000)

    def meaning(request):
        if request["role_input"]["dialogue"]["text"] == "What did I save today?":
            clock.advance(2_000_000)
        return {"recall_saved_note": True}

    with (relay(home, "CHAT", renderer=render_from_supplied_sources, meaning_builder=meaning,
                context_limit=32768) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()
        first = save(app, text="SYNTHETIC earlier local day note.", privacy="PROJECT",
                     request_id="relative.first")["memory_id"]
        arrival = app.chat("What did I save today?", topic="relative-today",
                           message_id="relative.first-question", privacy="PROJECT")
        assert arrival["judgment"] == "WATCH"
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [first]

        next_note = save(app, text="SYNTHETIC new local day note.", privacy="PROJECT",
                         request_id="relative.next")["memory_id"]
        yesterday = app.chat("我昨天保存的笔记写了什么？", topic="relative-yesterday",
                             message_id="relative.second-question", privacy="PROJECT")
        assert yesterday["judgment"] == "WATCH"
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [first]
        today = app.chat("我今天保存的笔记写了什么？", topic="relative-today-new",
                         message_id="relative.third-question", privacy="PROJECT")
        assert today["judgment"] == "WATCH"
        assert [row["memory_id"] for row in supplied_notes(calls[-1])] == [next_note]

        about = app.chat("What did I save about yesterday?", topic="relative-event",
                         message_id="relative.event-question", privacy="PROJECT")
        assert about["judgment"] == "ASK" and not supplied_notes(calls[-1])
        assert len(calls) == 8


@pytest.mark.parametrize(
    "term,statement,correction",
    [
        ("ORION", "SYNTHETIC ORION delivery-window is Thursday.", "SYNTHETIC ORION delivery-window is Friday."),
        ("项目约定", "合成资料：项目约定在周四。", "合成资料：项目约定在周五。"),
        ("归途", "合成资料：归途见面约在周四。", "合成资料：归途见面约在周五。"),
    ],
)
def test_note_selected_after_restart_model_change_correction_and_withdrawal(tmp_path, term, statement, correction):
    home = tmp_path / "home"
    initialize(home, active=0)
    clock = VirtualClock()
    with LifeApplication(home, clock=clock) as app:
        first = save(app, text=statement, privacy="PROJECT", request_id="note.first")["memory_id"]
        identity = app.runtime.identity_id
    for number, model in enumerate(("fixture-text-a", "fixture-text-b")):
        with (
            relay(
                home,
                "CHAT",
                renderer=render_from_supplied_sources,
                remote_model_id=model,
                recall_query_terms=(term, "UNRETAINED_QUERY_CANARY"),
            ) as (router, requests),
            LifeApplication(home, clock=clock, router=router) as app,
        ):
            app.pause()
            if number:
                current = save(app, text=correction, privacy="PROJECT", request_id="note.correction", target_id=first)[
                    "memory_id"
                ]
            else:
                current = first
            result = app.chat(
                "UNRETAINED_QUERY_CANARY what was our agreement?",
                privacy="PROJECT",
                message_id="question." + str(number),
            )
            assert app.runtime.identity_id == identity and len(requests) == 2
            # Actual received loopback body includes volatile wording/history;
            # measure that complete wire form, not just persisted descriptors.
            from nana_core.continuity.world_loop.cognition import CognitionRequest
            from nana_core.storage import canonical
            for received in requests:
                wire_request = CognitionRequest.model_validate_json(canonical(received))
                row = app.runtime.store.one("cognitive_requests", wire_request.request_id)
                transport = app.session.transport
                assert row["input_bytes"] == len(transport.request_body(wire_request))
                assert row["reserved_bytes"] == row["input_bytes"] + transport.response_bound(wire_request) + 1
                assert row["input_bytes"] + row["output_bytes"] <= row["reserved_bytes"]
            assert result["render_state"] == "UNVERIFIED_MODEL_WORDING"
            notes = supplied_notes(requests[-1])
            assert [n["memory_id"] for n in notes] == [current]
            assert notes[0]["text"] == (correction if number else statement)
            assert result["text"] == render_from_supplied_sources(requests[-1])
            assert not app.runtime.store.db.execute(
                "SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),'UNRETAINED_QUERY_CANARY')>0"
            ).fetchone()
            assert app.session._volatile_recall == {}
            if number:
                app.forget(current)
                app.chat("What about that note now?", privacy="PROJECT", message_id="after-withdrawal")
                assert len(requests) == 4 and supplied_notes(requests[-1]) == []
                assert (
                    current not in requests[-1]["source_context_refs"]
                    and first not in requests[-1]["source_context_refs"]
                )
            assert not app.runtime.store.all("actions") and not app.runtime.store.all("lessons")


def test_project_question_cannot_retrieve_personal_note_even_on_private_capable_provider(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    cfg = load_config(home)
    binding = SurfaceBinding(
        binding_id="private.notes",
        platform="cloud.local",
        surface="chat.direct",
        adapter="shadow.local",
        permitted_privacy=("PUBLIC", "PROJECT", "PERSONAL"),
        allow_personal_retention=True,
        personal_retention_consent_ref="synthetic.private.note.consent",
    )
    update_config(
        home,
        cfg.model_copy(update={"revision": cfg.revision + 1, "surface_bindings": (binding,)}),
        expected_revision=cfg.revision,
    )
    with (
        relay(home, "CHAT", recall_query_terms=("SYNTHETIC_PRIVATE_NEEDLE",)) as (router, requests),
        LifeApplication(home, clock=VirtualClock(), router=router) as app,
    ):
        private = save(
            app,
            text="SYNTHETIC_PRIVATE_NEEDLE explicitly retained private statement",
            privacy="PERSONAL",
            request_id="private.note",
            surface_binding_id=binding.binding_id,
        )["memory_id"]
        app.pause()
        app.chat("Look up that note", privacy="PROJECT", message_id="public.question")
        assert len(requests) == 2
        assert all(
            private not in r["source_context_refs"] and "explicitly retained private statement" not in r["context_json"]
            for r in requests
        )
        app.chat("Look up that note privately", privacy="PERSONAL", message_id="private.question")
        assert len(requests) == 4 and private in requests[-1]["source_context_refs"]


def test_long_optional_notes_preserve_person_self_and_context_bound(tmp_path):
    home = tmp_path / "home"
    initialize(home, active=0)
    with (
        relay(home, "CHAT", recall_query_terms=("SYNTHETIC_LONG_NOTE",)) as (router, requests),
        LifeApplication(home, clock=VirtualClock(), router=router) as app,
    ):
        for n in range(4):
            save(
                app,
                text="SYNTHETIC_LONG_NOTE " + str(n) + " 资料" * 600,
                privacy="PROJECT",
                request_id="long." + str(n),
            )
        app.pause()
        answer = app.chat("What do you know?", privacy="PROJECT", message_id="long-question")
        assert len(requests) == 2 and answer["render_state"] == "UNVERIFIED_MODEL_WORDING"
        context = json.loads(requests[-1]["context_json"])
        assert any(b["kind"] == "PERSON_SELF" for b in context["blocks"])
        assert context["manifest"]["input_tokens"] <= context["manifest"]["input_limit"]
        assert len(supplied_notes(requests[-1])) < 4


def test_public_chat_can_continue_after_project_work_without_leaking_project_fact(tmp_path):
    from .conftest import advance

    home = tmp_path / "home"
    initialize(home)
    with (
        relay(home, "CHAT") as (router, requests),
        LifeApplication(home, clock=VirtualClock(), router=router, bootstrap_grant=True) as app,
    ):
        advance(app, 100)
        app.pause()
        facts = app._fact_sources()
        assert facts and app._fact_sources("PUBLIC") == ()
        answer = app.chat("A public hello", privacy="PUBLIC", message_id="public-after-work")
        assert len(requests) == 2 and answer["render_state"] == "UNVERIFIED_MODEL_WORDING"
        assert requests[-1]["role_input"]["dialogue"]["effect_status"] == "NONE"
        assert not set(facts) & set(requests[-1]["source_context_refs"])


@pytest.mark.parametrize("source_domain",["SYNTHETIC_ONLY","RECORDED_PUBLIC"])
def test_non_note_rows_do_not_consume_literal_recall_limit(tmp_path,source_domain):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
    home=tmp_path/'home';initialize(home,active=0)
    with LifeApplication(home,clock=VirtualClock()) as app:
        app.pause()
        valid=save(app,text='SYNTHETIC ORCHID actual saved note',privacy='PROJECT',request_id='valid-recall')['memory_id']
        memory=MemoryService(app.runtime.store)
        for n in range(4):
            eid=memory.capture(EvidenceInput(provenance=Provenance(domain=source_domain,source_namespace='synthetic.other-source' if source_domain=='SYNTHETIC_ONLY' else 'recorded.conversation.input',source_reference='note:other-'+str(n),source_kind='USER_STATEMENT'),
                text='SYNTHETIC ORCHID other-source statement',privacy_class='PUBLIC',observed_time_us=app.clock.utc_now_us()))
            memory.add(MemoryCandidate(entity_id='project-user',scope='project-work',memory_type=MemoryType.SEMANTIC,
                epistemic_kind='STATEMENT',source_evidence_id=eid,text='SYNTHETIC ORCHID other-source statement',predicate_key=f'user-note.other-{n}'))
        found=memory.literal_notes(entity_ids=('project-user',),scopes=('project-work',),privacy_classes=('PUBLIC','PROJECT'),terms=('ORCHID',))
        assert [row['memory_id'] for row in found]==[valid]


@pytest.fixture
def literal_store(tmp_path):
    from nana_core.actions import OperatorAuthority
    from nana_core.clock import ManualClock
    from nana_core.continuity import ContinuityStore,IdentityService
    from nana_core.continuity.memory import MemoryService
    authority=OperatorAuthority()
    with ContinuityStore(tmp_path/'literal'/'self.db',ManualClock(),schema_target=13) as store:
        IdentityService(store,authority);memory=MemoryService(store,authority)
        for entity in ('bench','other'):memory.entity(entity,'PERSON')
        yield store,memory,authority


def test_common_short_literal_reads_only_four_newest_authorized_bodies(literal_store):
    import inspect,textwrap
    from nana_core.continuity import memory as module
    from nana_core.continuity.contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
    from tools.nana_next_experience.memory_diverse_compare import add
    store,memory,_=literal_store;good=[];allowed=set();reads=[]
    for i in range(70):
        mid=add(memory,'common.good.'+str(i),'SYNTHETIC current co report '+str(i));good.append(mid)
        allowed.add(store.one('memories',mid)['payload_artifact_id'])
    for i in range(80):
        for name,kw in [('private',{'privacy':'PERSONAL'}),('scope',{'scope':'elsewhere'}),('entity',{'entity':'other'})]:
            add(memory,'common.'+name+'.'+str(i),'SYNTHETIC forbidden co text',**kw)
        # A semantic/DIRECT/user-note header alone does not grant source consent.
        eid=memory.capture(EvidenceInput(provenance=Provenance(domain='SYNTHETIC_ONLY',source_namespace='synthetic.other-source',
            source_reference='note:common.lookalike.'+str(i),source_kind='USER_STATEMENT'),text='SYNTHETIC unqualified co body',privacy_class='PROJECT',observed_time_us=101))
        memory.add(MemoryCandidate(entity_id='bench',scope='bench',memory_type=MemoryType.SEMANTIC,epistemic_kind='STATEMENT',
            source_evidence_id=eid,text='SYNTHETIC unqualified co body',predicate_key='user-note.common.lookalike.'+str(i)))
    def observed(aid,payload):
        assert aid in allowed,'unqualified/private artifact body was evaluated'
        reads.append(aid);return payload.decode()
    store.db.create_function('observed_body',2,observed)
    source=textwrap.dedent(inspect.getsource(module.MemoryService.literal_notes)).replace('CAST(a.payload AS TEXT)','observed_body(a.artifact_id,a.payload)')
    namespace=dict(vars(module));exec(compile(source,'<instrumented-original-literal-body-read>','exec'),namespace)
    class Traced(module.MemoryService):literal_notes=namespace['literal_notes']
    found=Traced(store).literal_notes(entity_ids=('bench',),scopes=('bench',),privacy_classes=('PROJECT',),terms=('co',),limit=4)
    assert [m['memory_id'] for m in found]==list(reversed(good[-4:]))
    assert len(reads)==4


@pytest.mark.parametrize('term',['归途','🦊🌙','a\ud7ff','\U0010ffff\U0010ffff','a%'])
def test_short_literal_tail_legacy_gap_correction_and_withdrawal_are_exact(literal_store,term):
    from tools.nana_next_experience.memory_diverse_compare import add
    from nana_core.continuity.memory import NOTE_END_PREFIX
    store,memory,authority=literal_store;text='SYNTHETIC an independent ending '+term
    mid=add(memory,'short.boundary',text,predicate='user-note.short.boundary')
    keys=[r[0] for r in store.db.execute('SELECT term FROM memory_terms WHERE memory_id=?',(mid,)) if r[0].startswith(NOTE_END_PREFIX)]
    assert keys==[NOTE_END_PREFIX+text.casefold()[-2:]]
    query=lambda:memory.literal_notes(entity_ids=('bench',),scopes=('bench',),privacy_classes=('PROJECT',),terms=(term,),limit=4)
    assert [m['memory_id'] for m in query()]==[mid]
    # Only a derived cache row is absent. No old fact is deleted or reclassified.
    store.db.execute('DELETE FROM memory_terms WHERE memory_id=? AND term=?',(mid,keys[0]))
    assert [m['memory_id'] for m in query()]==[mid]
    updated=add(memory,'short.corrected','SYNTHETIC changed detail',predicate='user-note.short.boundary',correction=mid)
    assert query()==[]
    memory.forget(updated,authority);assert query()==[]
    assert not store.db.execute('SELECT 1 FROM memory_terms WHERE memory_id=?',(updated,)).fetchone()


def test_short_literal_long_unindexed_and_old_cache_reader_remain_supported(literal_store):
    from tools.nana_next_experience.memory_diverse_compare import add
    from tools.nana_next_experience.literal_two_prefix_probe import original
    from nana_core.continuity.memory import NOTE_END_PREFIX
    store,memory,authority=literal_store
    a=add(memory,'short.legacy','SYNTHETIC a distant 星月')
    b=add(memory,'short.long','SYNTHETIC '+('x'*4100)+' 归途')
    assert not any(r[0].startswith(NOTE_END_PREFIX) for r in store.db.execute('SELECT term FROM memory_terms WHERE memory_id=?',(b,)))
    terms=('星月','归途');kwargs=dict(entity_ids=('bench',),scopes=('bench',),privacy_classes=('PROJECT',),terms=terms,limit=4)
    assert [m['memory_id'] for m in memory.literal_notes(**kwargs)]==[b,a]
    old=original.MemoryService(store,authority)
    assert [m['memory_id'] for m in old.literal_notes(**kwargs)]==[b,a]
    # The original reader's own rebuild may discard new derived keys; the new
    # reader must still find old and long notes exactly, without schema changes.
    old.rebuild_index()
    assert [m['memory_id'] for m in memory.literal_notes(**kwargs)]==[b,a]
    store.db.execute('DROP INDEX memory_terms_term_lookup')
    assert [m['memory_id'] for m in memory.literal_notes(**kwargs)]==[b,a]
