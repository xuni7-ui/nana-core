"""Actual original chat/C -> original Kernel -> owned HTTP counterpart.

No prewritten C cycle or real account; synthetic model wording and owned effects
are explicitly independent from real-platform/provider/human qualification.
"""

import pytest

from nana_core.contracts import GrantSpec, CoreError
from nana_core.continuity.autonomy.governance import GovernanceController
from nana_core.life.application import LifeApplication
from nana_core.life.config import load_config, update_config
from nana_core.life.platform_runtime import QQChannelBinding, QQReplyWorkflow
from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation
from nana_core.presence.authority import VirtualClock
from tests.person_self.conftest import initialize
from tests.independent_life.test_dialogue import relay
from tests.living_release_v4.test_platform_bridge import counterpart, transport


def initialize_channel(home, url):
    initialize(home)
    cfg = load_config(home)
    binding = SurfaceBinding(
        binding_id="qq.primary",
        platform="qq.onebot",
        surface="chat.direct",
        adapter="qq.onebot",
        mode="PLATFORM_ADAPTER_NO_SEND",
        permitted_privacy=("PROJECT",),
    )
    update_config(
        home,
        cfg.model_copy(update={"revision": cfg.revision + 1, "surface_bindings": (binding,)}),
        expected_revision=cfg.revision,
    )
    return QQChannelBinding(
        channel_id="primary",
        binding_id=binding.binding_id,
        endpoint=url,
        account_id="42",
        sender_id="43",
        target_id="43",
        enabled=True,
        read_authorized=True,
        send_authorized=True,
    )


def note_channels(home, url):
    channel = initialize_channel(home, url).model_copy(update={'shared_project_notes_read_authorized': True})
    other = channel.model_copy(update={'channel_id':'other', 'sender_id':'44', 'target_id':'44',
                                       'send_authorized':False})
    cfg = load_config(home)
    update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(channel,other)}),
                  expected_revision=cfg.revision)
    return channel


def retained_note_turn(app, platform, url, sequence, peer, flow=None, *, topic="daily"):
    from nana_core.life.platform_bridge import QQIngress
    platform['messages'][sequence] = {'message_id':sequence, 'message_type':'private', 'time':sequence,
        'sender':{'user_id':peer}, 'message':[{'type':'text','data':{'text':'SYNTHETIC ORCHID question'}}]}
    ingress = flow.ingress if flow else QQIngress(app, transport(url), 'qq.primary', peer)
    return ingress.receive(sequence, reply_target=flow.target if flow else None, retain_shared_life=True, topic=topic)


@pytest.mark.parametrize("summary", (False, True))
def test_retained_reply_cannot_carry_a_project_note_past_qq_permission_change(tmp_path, summary):
    from nana_core.life.memory_notes import save
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = note_channels(home, url)
        clock = VirtualClock()
        if summary:
            cfg = load_config(home)
            space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                                   surface='chat.direct', adapter='shadow.local')
            channel = channel.model_copy(update={'shared_summary_read_authorized':True,
                                                 'shared_project_notes_read_authorized':False})
            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(channel,),
                            'surface_bindings':(*cfg.surface_bindings, space)}), expected_revision=cfg.revision)
            with LifeApplication(home, clock=clock) as app:
                app.pause()
                source, = app.surfaces.receive(SurfaceObservation(binding_id=space.binding_id,
                    event_id='location', text='Transient input', approved_summary='ORCHID room Glasshouse',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']

        def render(request):
            if summary:
                return 'Glasshouse' if 'Glasshouse' in request['context_json'] else 'Unknown'
            return render_from_supplied_sources(request)

        with relay(home, 'CHAT', renderer=render, recall_query_terms=('ORCHID',)) as (router, requests):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                identity = app.runtime.identity_id
                if not summary:
                    source = save(app, text='ORCHID room\nGlasshouse', privacy='PROJECT', request_id='location')['memory_id']
                first = retained_note_turn(app, platform, url, 41, '43')
                assert 'Glasshouse' in first['text'] and first['exchange_record_id']
            cfg = load_config(home)
            restricted = channel.model_copy(update={'shared_project_notes_read_authorized': summary,
                                                    'shared_summary_read_authorized': not summary})
            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(restricted,)}),
                          expected_revision=cfg.revision)
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                assert app.runtime.identity_id == identity
                reply = retained_note_turn(app, platform, url, 42, '43')
                assert len(requests) == 4 and not platform['sent']
                assert 'Glasshouse' not in str(requests[2:])
                assert all(source not in req['source_context_refs'] for req in requests[2:])
                assert 'Glasshouse' not in reply['text']


def equip(app, channel, url, *, with_grant=True):
    flow = QQReplyWorkflow(app, channel, transport(url))
    GovernanceController(app.runtime.store, app.runtime.authority).initialize(app.runtime.authority)
    flow.realization.kernel.set_budgets(
        {"external_requests": 16, "write_attempts": 4, "cost_micro_units": 16}, app.runtime.authority
    )
    if with_grant:
        flow.realization.kernel.grant(
            GrantSpec(
                capabilities=("world.contact", "world.action.verify"),
                resources=(flow.resource,),
                not_before_us=app.runtime.clock.utc_now_us(),
                expires_at_us=app.runtime.clock.utc_now_us() + 100_000000,
            ),
            app.runtime.authority,
        )
    return flow


@pytest.mark.parametrize('scenario', ['withdraw', 'redirect', 'title-last', 'omit-marks', 'one-style', 'revised', 'stale-title', 'qq-revised', 'current-title', 'qq-rebut', 'qq-revised-source',
                                      'followup-edit', 'followup-stale', 'fronted', 'fronted-unchecked', 'fronted-rebut', 'fronted-person', 'fronted-correction'])
def test_qq_title_hint_can_teach_a_changed_space_question(tmp_path, monkeypatch, scenario):
    from nana_core.continuity.records import RecordService
    from nana_core.storage import digest
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch
    from nana_core.life.memory_notes import save
    from tests.independent_life.test_note_recall import render_from_supplied_sources, supplied_notes
    from tests.independent_life.test_retrieval_growth import advance, selected

    clock, home = VirtualClock(), tmp_path / 'life'
    prompts = ('看完《海棠》在哪碰头？', '放映完《白露》去哪儿等？',
               '看完《立夏》去哪儿等？', '放映完《清明》在哪碰头？')
    withdraw = scenario != 'redirect'
    revision = scenario in ('revised', 'stale-title', 'qq-revised', 'current-title', 'qq-rebut')
    fronted = scenario.startswith('fronted')
    if fronted:
        prompts = (prompts[0], '看完《白露》在哪碰头？',
                   '《立夏》看完在哪碰头？' if scenario != 'fronted-unchecked' else '看完《立夏》在哪碰头？')
    reverse = scenario == 'fronted-correction'
    person = reverse or scenario == 'fronted-person'
    if reverse:
        prompts = ('《海棠》林青的小组在哪碰头？', '《白露》小夏的小组在哪碰头？', '青竹的《立夏》小组在哪碰头？')
    elif person:
        prompts = ('林青的《海棠》小组在哪碰头？', '小夏的《白露》小组在哪碰头？', '《立夏》青竹的小组在哪碰头？')
    after_question = scenario in ('followup-edit', 'followup-stale')
    styles = revision or scenario in ('omit-marks', 'one-style', 'qq-revised-source')
    if styles:
        prompts = ('在哪个厅看《海棠》？', '白露在哪放映？', '在哪个厅看立夏？',
                   '《清明》在哪放映？' if scenario != 'one-style' else '在哪个厅看清明？')
    if scenario == 'qq-revised-source':
        prompts = ('不是《海风》，是《海棠》在哪放映？', '在哪个厅看白露？', '立夏在哪放映？', '在哪个厅看《清明》？')
    if scenario == 'title-last':
        prompts = ('在哪个厅看《海棠》？', '《白露》在哪放映？',
                   '《立夏》在哪放映？', '在哪个厅看《清明》？')

    def interpret(request):
        dialogue = request['role_input']['dialogue']
        if reverse:
            text = dialogue['text']
            hint = (text.partition('》')[2] if text.startswith('《') else text).partition('的')[0]
            return {'recall_saved_note':True, 'recall_query_terms':[hint]}
        if dialogue['recipient_context']['platform'] == 'nana.space':
            if person:
                return {'recall_saved_note':True, 'recall_query_terms':[dialogue['text'].partition('》')[2].partition('的')[0]]}
            if scenario == 'current-title' and dialogue.get('unanswered_memory_ids'):
                return {'recall_saved_note':True, 'recall_query_terms':['星河']}
            if scenario == 'followup-stale' and dialogue.get('unanswered_memory_ids'):
                return {'recall_saved_note':True, 'recall_query_terms':['星海']}
            if scenario == 'stale-title' and dialogue.get('unanswered_memory_ids'):
                first = next(t['text'] for t in dialogue['recent_turns']
                             if t['message_memory_id'] == dialogue['unanswered_memory_ids'][0])
                return {'recall_saved_note':True, 'recall_query_terms':[first[1:-1]]}
            return {'recall_saved_note':True}
        return {'recall_saved_note':True, 'recall_query_terms':[dialogue['text'].split('《')[1].split('》')[0]]}

    def ask(event, retain=False):
        if scenario in ('qq-revised', 'qq-rebut'):
            n = {'before':51, 'after':52, 'forgot':53, 'review':54, 'fixed':55}[event]
            platform['messages'][n] = dict(message_id=n, message_type='private', time=n,
                sender={'user_id':'44'}, message='不是《星海》，是《星河》在哪放映？')
            flow = QQReplyWorkflow(app, app.config.qq_channels[1], transport(url))
            return flow.ingress.receive(n, retain_shared_life=retain)
        def message(i, text):
            return SurfaceObservation(binding_id='test.space', topic='daily',
                event_id=f'{event}-{i}', text=text, retain_shared_life=retain)
        if person:
            return app.surfaces.receive(message(0, '山川的《星河》小组在哪碰头？' if reverse else '《星河》山川的小组在哪碰头？'))
        if fronted and retain:
            return app.surfaces.receive(message(0, '《星河》看完在哪碰头？'))
        if withdraw:
            parts = ('在哪个厅看', '《星河》？') if scenario == 'title-last' else ('看完《星河》', '去哪儿等？')
            if styles:
                parts = ('在哪个厅看', '星河？')
            if fronted:
                parts = ('《星河》', '看完在哪碰头？')
            if after_question:
                parts = ('看完《星海》去哪儿等？', '更正一下，改成《星河》')
            if revision:
                parts = ('《星海》', '更正一下，改成《星河》', '在哪放映？')
            sequence = app.surfaces.receive_sequence(tuple(message(i, part) for i, part in enumerate(parts)))
            assert sequence['coalesced']
            return sequence['results'][-1]
        return app.surfaces.receive(message(0, '看完《星河》去哪儿等？'))

    with counterpart() as (url, platform):
        note_channels(home, url)
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                      'surface_bindings':(*cfg.surface_bindings, space)}), expected_revision=cfg.revision)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                equip(app, app.config.qq_channels[1], url, with_grant=False)
                organiser = '领队：山川\n助手：飞鸟\n' if person else ''
                save(app, text='散场安排·星河\n'+organiser+'南侧小厅', privacy='PROJECT', request_id='meeting')
                other = '散场安排·星河\n领队：飞鸟\n助手：山川\n北门' if person else '取票·星河\n北门'
                target = save(app, text=other, privacy='PROJECT', request_id='other')
                if revision or after_question:
                    save(app, text='散场安排·星海\n西侧大厅', privacy='PROJECT', request_id='superseded')
                assert ask('before')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                for n, prompt in enumerate(prompts, 21):
                    if (styles or after_question or fronted) and n > 21:
                        # Only one retained QQ failure. The other approved note labels
                        # are independent of the fixed interpreter and the target work.
                        name = ('白露', '立夏', '清明')[n-22]
                        role = {22:'领队：小夏\n', 23:'领队：青竹\n'}[n] if person else ''
                        save(app, text=f'散场安排·{name}\n{role}第{n}厅', privacy='PROJECT', request_id=f'label.{n}',
                             request_digest=digest(prompt), recall_cue=prompt)
                        continue
                    platform['messages'][n] = dict(message_id=n, message_type='private', time=n,
                        sender={'user_id':'44'}, message=prompt)
                    lookup = dict(channel_id='other', message_id=str(n), configuration_revision=app.config.revision)
                    miss = dispatch(app, dict(lookup, operation='qq-private-project-message', retain_shared_life=True))
                    assert miss['judgment'] == 'ASK'
                    if n == 21:
                        source = miss['message_memory_id']
                    note = '散场安排·' + prompt.split('《')[-1].split('》')[0] + '\n第%d厅' % n
                    if person:
                        note += '\n领队：林青'
                    receipt = dispatch(app, dict(lookup, operation='qq-private-project-correction',
                        approved_note=note, recall_exchange_id=miss['recall_exchange_id']))
                    assert receipt['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    if scenario == 'qq-revised-source':
                        platform['messages'][32] = dict(platform['messages'][21], message_id=32, time=32)
                        fixed = dispatch(app, dict(channel_id='other', message_id='32', operation='qq-message'))
                        assert '第21厅' in fixed['text']
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause(False)
                if scenario in ('one-style', 'fronted-unchecked'):
                    outcome = app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval']
                    assert outcome != 'OFFERED_TO_C' and selected(app) is None
                    return
                advance(app)
                lesson, method = selected(app)
                assert method.startswith('NOTE_MAP_')
                store = app.runtime.store
                job, = store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
                results = RecordService(store).read(job[0])['payload']['results']
                assert results['BASELINE']['passed'] == 0
                assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                store = app.runtime.store
                if fronted:
                    assert results['BASELINE']['checked'] == 1
                    assert results['EVALUATE']['checked'] == results['TRANSFER']['checked'] == 1
                stage = dispatch(app, dict(lookup, operation='qq-private-project-receipt'))
                assert stage['recall_feedback'] == ('QUALIFIED_PRACTICE' if styles or after_question or fronted else 'QUALIFIED_TRANSFER')
                reply = ask('after')
                assert '南侧小厅' in reply['text'] and '北门' not in str(calls[-1])
                assert '西侧大厅' not in str(calls[-1])
                assert not reply['raw_body_persisted'] and not reply['delivered']
                assert lesson in RecordService(store).read(reply['cycle_record_id'])['payload']['context_fit']['source_record_ids']
                if reverse:
                    flow = QQReplyWorkflow(app, app.config.qq_channels[1], transport(url))
                    platform['messages'][72] = dict(message_id=72, message_type='private', time=72,
                        sender={'user_id':'44'}, message='飞鸟的《星河》小组在哪碰头？')
                    assert '北门' in flow.receive(72)['text']
                    platform['messages'][73] = dict(platform['messages'][72], message_id=73, time=73,
                        message=[{'type':'reply','data':{'id':72}},
                                 {'type':'text','data':{'text':'不是飞鸟的，是山川的'}}])
                    fixed = flow.receive(73)
                    assert '南侧小厅' in fixed['text'] and '北门' not in str(calls[-1])
                    assert lesson in RecordService(store).read(fixed['cycle_record_id'])['payload']['context_fit']['source_record_ids']
                    assert not fixed['external_delivery'] and not fixed['raw_body_persisted']
                if scenario == 'qq-rebut':
                    from nana_core.life.presentation import private_qq_receipt
                    original = dict(lookup, operation='qq-private-project-receipt')
                    assert 'recall_reuse' not in dispatch(app, original)
                    hit = ask('review', retain=True)
                    counts = len(calls), len(platform['calls'])
                    reused = dispatch(app, original)
                    assert reused == dict(stage, recall_reuse='RETAINED_QQ_REPLY')
                    assert '已用于后续私聊回复' in private_qq_receipt(reused)
                    assert counts == (len(calls), len(platform['calls']))
                    assert hit['recall_basis'] == 'LEARNED_METHOD'
                    row = RecordService(store).read(hit['exchange_record_id'])['payload']
                    start, end = row['recall_span']
                    assert row['user_statement'][start:end] == '《星河》在哪放映？'
                    check = dict(lookup, message_id='54')
                    dispatch(app, dict(check, operation='qq-private-project-correction',
                        exchange_record_id=hit['exchange_record_id'], existing_note_id=target['memory_id']))
                    assert 'recall_reuse' not in dispatch(app, original)
                    app.pause(False)
                    app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True)
                    app.pause()
                    assert store.all('lessons')[0]['state'] == 'SUSPENDED'
                    receipt = dispatch(app, dict(check, operation='qq-private-project-receipt'))
                    assert receipt['recall_feedback'] == 'CORRECTED_METHOD_SUSPENDED'
                    assert '北门' in ask('fixed')['text'] and '南侧小厅' not in str(calls[-1])
                    app.forget(hit['message_memory_id'])
                    assert dispatch(app, dict(check, operation='qq-private-project-receipt'))['receipt'] == 'UNAVAILABLE'
                    assert ask('forgot')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                elif withdraw and scenario != 'fronted-rebut':
                    app.forget(source)
                    assert ask('forgot')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                else:
                    hit = ask('review', retain=True)
                    assert hit['recall_basis'] == 'LEARNED_METHOD'
                    save(app, text=other, privacy='PROJECT', request_id='redirect', request_digest=digest('redirect'),
                         target_id=target['memory_id'], surface_binding_id=space.binding_id,
                         recall_exchange_id=hit['exchange_record_id'])
                    app.pause(False)
                    advance(app)
                    assert store.all('lessons')[0]['state'] == 'SUSPENDED'
                    if fronted:
                        assert ask('forgot')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                assert not platform['sent']


@pytest.mark.parametrize('scenario', ['same-channel', 'new-channel', 'heading', 'unhinted', 'drop-old', 'drop-old-unhinted', 'add-old'])
def test_private_title_only_correction_tracks_the_exact_question_before_learning(tmp_path, monkeypatch, scenario):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch
    from nana_core.life.memory_notes import save
    from tests.independent_life.test_note_recall import render_from_supplied_sources, supplied_notes

    clock, home = VirtualClock(), tmp_path / 'home'
    inline = scenario in ('drop-old', 'drop-old-unhinted')
    heading = inline or scenario in ('heading', 'unhinted', 'add-old')
    hints = ['海棠']
    question = '看完《海棠》在哪碰头？' if heading else '海棠散场后，林青走哪里？'
    different = '《海棠》取票在哪？' if heading else '海棠散场后，林夏走哪里？'
    if inline or scenario == 'add-old':
        question = '《海棠》在哪碰头？'
    with counterpart() as (url, platform):
        note_channels(home, url)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        def owner(op, n, **options):
            return dispatch(app, dict(operation='qq-private-project-'+op, channel_id='other',
                configuration_revision=app.config.revision, message_id=str(n), **options))

        first = '不是《海风》，是' + question if inline else question
        if scenario == 'add-old':
            question = '不是《海风》，是' + first
        for n, text in enumerate((first, question, question, different, question, question, different), 21):
            platform['messages'][n] = {'message_id':n, 'message_type':'private', 'time':n,
                'sender':{'user_id':'44' if n != 23 else '43'}, 'message':text}
        with relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=hints,
                   meaning_builder=lambda _: {'recall_saved_note':True}) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                equip(app, app.config.qq_channels[1], url, with_grant=False)
                miss = owner('message', 21, retain_shared_life=True)
                assert miss['judgment'] == 'ASK'
                owner('correction', 21, approved_note='散场安排·海棠\n南门' if heading else '剧目·海棠\n场记：林青\n南门',
                      recall_exchange_id=miss['recall_exchange_id'])
                flow = QQReplyWorkflow(app, app.config.qq_channels[1], transport(url))
                if not heading:
                    assert flow.receive(27)['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1]) and '南门' not in str(calls[-1])
                save(app, text='取票·海棠\n北门' if heading else '剧目·海棠\n场记：林夏\n北门', privacy='PROJECT', request_id='second')
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = QQReplyWorkflow(app, app.config.qq_channels[1], transport(url))
                if scenario in ('unhinted', 'drop-old-unhinted'):
                    hints.clear()
                reply = flow.receive(22)
                assert '南门' in reply['text'] and '北门' not in str(calls[-1])
                assert len(supplied_notes(calls[-1])) == 1 and not reply['raw_body_persisted']
                other = QQReplyWorkflow(app, app.config.qq_channels[0], transport(url))
                for ingress, n in ((other.ingress, 23), (flow.ingress, 24)):
                    assert ingress.receive(n)['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                saved = owner('message', 25, retain_shared_life=True)
                assert saved['recall_basis'] == 'CONFIRMED_LINK'
                receipt = owner('receipt', 25)
                assert receipt['recall_basis'] == 'CONFIRMED_LINK' and '南门' not in str(receipt)
                assert not receipt['external_delivery']
                if scenario != 'new-channel':
                    app.forget(miss['message_memory_id'])
                    assert owner('receipt', 25)['receipt'] == 'UNAVAILABLE'
                    assert flow.receive(26)['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert not platform['sent'] and not app.runtime.store.all('lessons')
                    return
            cfg = load_config(home)
            replacement = cfg.qq_channels[1].model_copy(update={'channel_id':'replacement'})
            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                          'qq_channels':(cfg.qq_channels[0], replacement)}), expected_revision=cfg.revision)
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = QQReplyWorkflow(app, replacement, transport(url))
                start = len(calls)
                assert flow.receive(26)['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                assert len(calls) == start + 2
                assert '南门' not in str(calls[start:]) and '北门' not in str(calls[start:])
                assert not platform['sent'] and not app.runtime.store.all('lessons')


@pytest.mark.parametrize("prediction", [False, True])
def test_private_owner_can_confirm_one_project_turn_and_correct_its_miss(tmp_path, monkeypatch, prediction):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch
    from nana_core.storage import digest
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    with counterpart() as (url, platform):
        home = tmp_path / 'home'
        note_channels(home, url)
        clock = VirtualClock()
        # Exercise the owner path using the HTTP counterpart, never a real account.
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        for n, question in enumerate(('散场碰头在哪？','散场碰头去哪？','曲终了去哪里等？','还有印象吗？'), 11):
            platform['messages'][n] = {'message_id':n, 'message_type':'private', 'time':n,
                'sender':{'user_id':'44'}, 'message':question, 'retain_shared_life':True}
        with relay(home, 'CHAT', renderer=render_from_supplied_sources, recall_query_terms=('散场碰头',),
                   meaning_builder=lambda _: {'recall_saved_note':True}) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                equip(app, app.config.qq_channels[1], url, with_grant=False)
                status = app.platforms.view()
                assert [c['host_single_message_retention'] for c in status['channels']] == [
                    'UNAVAILABLE','EXPLICIT_PROJECT_CONFIRMATION_REQUIRED']
                ordinary = dict(operation='qq-message', channel_id='other', message_id='11')
                consent = dict(ordinary, operation='qq-private-project-message', retain_shared_life=True,
                               configuration_revision=status['configuration_revision'])
                for invalid in (dict(ordinary, retain_shared_life=True), dict(consent, channel_id='primary'),
                                dict(consent, configuration_revision=0), dict(consent, retain_shared_life=1)):
                    with pytest.raises(CoreError):
                        dispatch(app, invalid)
                assert not platform['calls']
                assert not dispatch(app, ordinary)['raw_body_persisted']
                assert dispatch(app, consent)['retention'] == 'ALREADY_REVIEWED_NO_REPLAY'
                if prediction:
                    from nana_core.life.memory_notes import save
                    note = save(app, text='散场碰头\n旧大厅', privacy='PROJECT', request_id='old')
                missed = dispatch(app, dict(consent, message_id='12'))
                assert missed['raw_body_persisted'] and missed['judgment'] == ('WATCH' if prediction else 'ASK')
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                retry = dict(consent, message_id='12')
                assert 'recall_exchange_id' not in dispatch(app, dict(ordinary, message_id='12'))
                recovered = dispatch(app, retry)
                assert not recovered['external_delivery'] and 'text' not in recovered
                assert '散场' not in str(recovered) and len(platform['calls']) == 4 and len(calls) == 4
                if prediction:
                    assert recovered['exchange_record_id'] == missed['exchange_record_id']
                    assert recovered['recall_review'] == 'LINK_DIFFERENT_EXISTING_NOTE'
                    assert recovered['recall_basis'] == missed['recall_basis'] == 'SAVED_NOTE'
                    assert '旧大厅' not in str(recovered)
                    app.forget(note['memory_id'])
                    assert 'exchange_record_id' not in dispatch(app, retry)
                    assert not platform['sent'] and not app.runtime.store.all('actions')
                    return
                assert recovered['recall_exchange_id'] == missed['recall_exchange_id']
                dispatch(app, dict(operation='memory-note', text='闭幕安排\n西侧小厅', privacy='PROJECT',
                    request_id='correction', target_id=None, surface_binding_id='qq.primary',
                    request_digest=digest('correction'), recall_exchange_id=recovered['recall_exchange_id']))
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                hit = dispatch(app, dict(ordinary, message_id='13'))
                assert '西侧小厅' in hit['text'] and not hit['raw_body_persisted']
                locate = dict(operation='qq-private-project-receipt', channel_id='other', message_id='12',
                              configuration_revision=app.config.revision, purpose='LOCATE_FOR_WITHDRAWAL')
                sources = dispatch(app, locate)
                assert sources == dict(receipt='CURRENT', external_delivery=False,
                                       message_memory_id=missed['message_memory_id'])
                assert dispatch(app, dict(locate, message_id='11'))['receipt'] == 'UNAVAILABLE'
                assert dispatch(app, dict(operation='forget', memory_id=sources['message_memory_id'])) == {
                    'forgotten': missed['message_memory_id']}
                assert dispatch(app, locate)['receipt'] == 'UNAVAILABLE'
                assert 'recall_exchange_id' not in dispatch(app, retry)
                assert dispatch(app, dict(operation='qq-private-project-receipt', channel_id='other',
                    message_id='12', configuration_revision=app.config.revision)) == {
                    'receipt':'UNAVAILABLE', 'external_delivery':False}
                assert dispatch(app, dict(ordinary, message_id='14'))['judgment'] == 'ASK'
                assert len(calls) == 8 and not platform['sent'] and not app.runtime.store.all('actions')
                assert len(platform['calls']) == 8


@pytest.mark.parametrize('crossed', [False, True, "wording", "prefix", "both", "dated", "sequence", "date-sequence",
                                      "date-title", "date-split-title", "spoken", "quoted", "changed-marks", "unmarked", "receipts", "person-and-title", "person-first", "plain-heading", "clauses", "leading-question", "three-parts", "paired-labels", "one-label", "missing-order", "unverified-labels"])
def test_one_private_qq_miss_teaches_a_segmented_space_question(tmp_path, monkeypatch, crossed):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch
    from nana_core.life.memory_notes import save
    from nana_core.storage import digest
    from tests.independent_life.test_note_recall import render_from_supplied_sources, supplied_notes
    from tests.independent_life.test_retrieval_growth import advance, selected

    quoted = crossed == 'quoted'
    one_label = crossed in ('one-label', 'missing-order')
    aliases = one_label or crossed in ('paired-labels', 'unverified-labels')
    partial = crossed in ('unverified-labels', 'missing-order')
    three_parts = crossed == 'three-parts' or aliases
    leading = three_parts or crossed == 'leading-question'
    person_hint = crossed == 'person-and-title' or leading
    changed_marks = crossed == 'changed-marks' or person_hint
    unmarked = crossed == 'unmarked'
    receipts = crossed == 'receipts'
    clauses = crossed == 'clauses'
    opening_hint = False
    prefix = '' if crossed == 'plain-heading' else '剧目·'
    first_person = crossed in ('person-first', 'plain-heading')
    if quoted or changed_marks or unmarked or receipts or clauses or first_person:
        crossed = 'spoken'

    def interpret(request):
        query = request['role_input']['dialogue']['text']
        if opening_hint:
            return {'recall_saved_note':True, 'recall_query_terms':['山川']}
        if person_hint or (first_person and ('林青' in query or query == '银河散场后，山川走哪里？')):
            return {'recall_saved_note':True, 'recall_query_terms':['林青' if '林青' in query else '山川']}
        if receipts:
            return {'recall_saved_note':True, 'recall_query_terms':[query.split('跟')[-1][:2]]}
        terms = ['银河','山川'] if '银河' in query else ['林青','海棠']
        if '银河' in query and crossed in ('date-title', 'date-split-title', 'spoken'):
            terms = terms[:1]
        if crossed == 'spoken' and '山川' in query:
            terms = ['银河'] if '银河' in query else tail_hints
        if '海棠' in query and crossed in ('date-split-title', 'spoken'):
            terms = ['海棠']
        if '初雪' in query:
            terms = ['初雪','远山']
        return {'recall_saved_note':True, 'recall_query_terms':terms}

    home = tmp_path / 'home'
    clock = VirtualClock()
    with counterpart() as (url, platform):
        note_channels(home, url)
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                      'surface_bindings':(*cfg.surface_bindings, space)}), expected_revision=cfg.revision)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        platform['messages'][21] = {'message_id':21, 'message_type':'private', 'time':21,
            'sender':{'user_id':'44'}, 'message':'海棠散场后林青走哪里？'}

        question = '山川跟银河走哪里？' if crossed == "wording" else '山川跟银河走哪边？'

        second_cue = '林夏跟海风走哪边'
        if crossed == "spoken":
            tail_hints = ['银河']
            if changed_marks:
                question = '山川跟《银河》走哪边'
            film = '《海棠》' if quoted or changed_marks else '海棠'
            platform['messages'][21]['message'] = film + '散场后，林青走哪里' + ('' if unmarked else '？')
            if leading:
                platform['messages'][21]['message'] = '走哪里，剧目是海棠，场记是林青？'
                second_cue = '场记是林夏，走哪边，剧目是海风？'
                question = '场记是山川，走哪边，剧目是银河？'
            if aliases:
                platform['messages'][21]['message'] = '剧目是海棠，场记是林青，走哪里？'
                second_cue = '记录员是林夏，剧目是海风，走哪里？' if one_label else '记录员是林夏，片名是海风，走哪里？'
                question = ('场记' if one_label else '记录员') + '是山川，剧目是银河，走哪里？'
            if clauses:
                second_cue = '林夏去哪儿，海风放映完'
                question = '山川走哪里，银河散场后？'
            if unmarked:
                second_cue += '？'
        if crossed in ("prefix", "both"):
            platform['messages'][21]['message'] = '请问海棠散场后林青走哪里？'
            second_cue = '我想知道林夏跟海风走哪边'
            question = '请问山川跟银河走哪里？' if crossed == 'both' else '请问山川跟银河走哪边'

        def ask(key, text=question):
            if key != 'rebuttal' and (crossed == 'sequence' or (
                    crossed in ('date-sequence','date-split-title','spoken') and '，' in text)):
                start = len(calls)
                if quoted:
                    text = text.replace('银河', '《银河》')
                parts = text.split('，', 1) if '，' in text else (text[:2], text[2:])
                if three_parts:
                    parts = text.split('，')
                    if key == 'first-question':
                        parts[0] += '，'
                if crossed == 'date-split-title':
                    prefix, question_text = parts
                    dates = ('今天记下的', '不是今天，改成昨天') if prefix == '昨天记下的' else (prefix,)
                    parts = (*dates, question_text[:2], question_text[2:])
                seq = app.surfaces.receive_sequence(tuple(
                    SurfaceObservation(binding_id=space.binding_id, event_id=f'{key}.{i}', text=part)
                    for i, part in enumerate(parts)))
                assert seq['coalesced'] and not seq['delivered'], seq['results']
                assert [c['cognitive_role'] for c in calls[start:]] == ['INTERPRET']*len(parts)+['SOCIAL']
                assert all(not r.get('exchange_record_id') for r in seq['results'])
                return seq['results'][-1]
            return app.surfaces.receive(SurfaceObservation(binding_id=space.binding_id,
                event_id=key, text=text, retain_shared_life=True))

        with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                equip(app, app.config.qq_channels[1], url, with_grant=False)
                save(app, text=f'{prefix}银河\n场记：山川\n司机：飞鸟\n南门', privacy='PROJECT', request_id='recorder')
                driver_text = f'{prefix}银河\n场记：飞鸟\n司机：山川\n北门'
                driver = save(app, text=driver_text, privacy='PROJECT', request_id='driver-note')
                if crossed in ('date-split-title', 'spoken'):
                    save(app, text=f'{prefix}银河漫游\n场记：山川\n司机：飞鸟\n后街',
                         privacy='PROJECT', request_id='longer')
                assert ask('before')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
                miss = dispatch(app, dict(operation='qq-private-project-message', channel_id='other',
                    message_id='21', retain_shared_life=True, configuration_revision=app.config.revision))
                assert miss['judgment'] == 'ASK' and miss.get('recall_exchange_id')
                approved = f'{prefix}海棠\n场记：林青\n后台'
                lookup = dict(operation='qq-private-project-receipt', channel_id='other',
                              message_id='21', configuration_revision=app.config.revision)
                correction = dict(lookup, operation='qq-private-project-correction', approved_note=approved,
                                  recall_exchange_id=miss['recall_exchange_id'])
                if changed_marks or receipts:
                    dispatch(app, correction)
                else:
                    dispatch(app, dict(operation='memory-note', text=approved, privacy='PROJECT',
                        request_id='first', target_id=None, surface_binding_id='qq.primary',
                        request_digest=digest('first'), recall_exchange_id=miss['recall_exchange_id']))
                if quoted or changed_marks:
                    assert dispatch(app, lookup)['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    notes_before = len(app.runtime.store.all('memories'))
                    if quoted:
                        with pytest.raises(CoreError, match='MEMORY_NOTE_REQUEST_CONFLICT'):
                            dispatch(app, correction)
                    else:
                        assert dispatch(app, correction)['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    assert len(app.runtime.store.all('memories')) == notes_before
                if first_person:
                    for n, work in enumerate(('海棠', '初雪'), 22):
                        platform['messages'][n] = dict(platform['messages'][21], message_id=n, time=n,
                                                        message=f'{work}散场后，林青走哪里？')
                        reply = dispatch(app, dict(operation='qq-message', channel_id='other', message_id=str(n)))
                        assert not reply['raw_body_persisted']
                        if n == 22:
                            assert '后台' in reply['text'] and len(supplied_notes(calls[-1])) == 1, reply
                        else:
                            assert reply['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if crossed == "both":
                    checks = ('我想知道立春散场后白芷走哪边', '请问云松跟星夜走哪里？')
                elif crossed == "prefix":
                    checks = ('我想知道立春散场后白芷走哪里？', '请问云松跟星夜走哪边')
                elif one_label:
                    checks = ('剧目是立春，记录员是白芷，走哪里？',
                              '剧目是星夜，记录员是云松，走哪里？' if partial else '场记是云松，剧目是星夜，走哪里？')
                elif aliases:
                    checks = ('剧目是立春，记录员是白芷，走哪里？',
                              '记录员是云松，剧目是星夜，走哪里？' if partial else '场记是云松，片名是星夜，走哪里？')
                elif leading:
                    checks = ('走哪里，剧目是立春，场记是白芷？', '场记是云松，走哪边，剧目是星夜？')
                elif clauses:
                    checks = ('白芷走哪里，立春散场后？', '星夜放映完，云松去哪儿')
                elif unmarked:
                    checks = ('立春散场后，白芷走哪里？', '云松跟星夜走哪边')
                elif changed_marks:
                    checks = ('立春散场后，白芷走哪里？', '云松跟《星夜》走哪边')
                elif crossed == "spoken":
                    checks = (('《立春》' if quoted else '立春') + '散场后，白芷走哪里', '云松跟星夜走哪边？')
                elif crossed == "wording":
                    checks = ('立春散场后白芷走哪边', '云松跟星夜走哪里？')
                elif crossed:
                    checks = ('立春散场后白芷走哪里', '云松跟星夜走哪边？')
                else:
                    checks = ('立春散场后白芷走哪里？', '云松跟星夜走哪边')
                for show, name, cue in (('海风','林夏',second_cue),
                                        ('立春','白芷',checks[0]), ('星夜','云松',checks[1])):
                    approved = f'{prefix}{show}\n场记：{name}\n后台'
                    if receipts:
                        n = 22 + ('海风', '立春', '星夜').index(show)
                        platform['messages'][n] = dict(platform['messages'][21], message_id=n, time=n, message=cue)
                        row = dispatch(app, dict(lookup, operation='qq-private-project-message',
                                                 message_id=str(n), retain_shared_life=True))
                        assert row['judgment'] == 'ASK'
                        saved = dispatch(app, dict(correction, message_id=str(n), approved_note=approved,
                                                   recall_exchange_id=row['recall_exchange_id']))
                        assert saved['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    else:
                        save(app, text=approved, privacy='PROJECT', request_id='label.'+digest(cue)[:8],
                             request_digest=digest(cue), recall_cue=cue)
                app.pause(False)
                if not clauses:
                    app.runtime.work.note_retrieval_growth.slice('project-work')
                advance(app)
                if partial:
                    assert not selected(app) or not selected(app)[1].startswith('NOTE_MAP_')
                    app.pause()
                    assert ask('unchecked')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    return
                assert selected(app)[1].startswith('NOTE_MAP_')
                from nana_core.continuity.records import RecordService
                store = app.runtime.store
                job, = store.db.execute("SELECT record_id FROM jobs WHERE work_kind='LEARNING'")
                results = RecordService(store).read(job[0])['payload']['results']
                assert results['BASELINE']['passed'] == 0
                assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
            dated = crossed in ('dated', 'date-sequence', 'date-title', 'date-split-title')
            if dated:
                clock.advance(86400 * 1_000_000)
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                if dated:
                    save(app, text='剧目·银河\n场记：白羽\n司机：山川\n西门',
                         privacy='PROJECT', request_id='today-driver')
                    yesterday = ask('after', '昨天记下的，' + question)
                    assert '南门' in yesterday['text'] and len(supplied_notes(calls[-1])) == 1
                    assert '北门' not in str(calls[-1]) and '西门' not in str(calls[-1])
                    assert '后街' not in str(calls[-1])
                    assert not yesterday.get('recall_exchange_id')
                    absent = ask('not-on-file', '2025-01-01 记下的，' + question)
                    assert absent['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert '南门' not in str(calls[-1]) and not absent.get('recall_exchange_id')
                    today = ask('today', '今天记下的，' + question)
                    assert today['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert '南门' not in str(calls[-1]) and '西门' not in str(calls[-1])
                    app.forget(miss['message_memory_id'])
                    assert ask('forgot', '昨天记下的，' + question)['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1]) and not platform['sent']
                    return
                if quoted or changed_marks:
                    from nana_core.life.presentation import private_qq_receipt
                    counts = len(calls), len(platform['calls'])
                    receipt = dispatch(app, lookup)
                    assert receipt == dict(receipt='CURRENT', external_delivery=False,
                                           recall_feedback='QUALIFIED_PRACTICE')
                    assert '独立评价与迁移验证' in private_qq_receipt(receipt)
                    assert counts == (len(calls), len(platform['calls']))
                answer = ask('after')
                if crossed == 'sequence':
                    assert '南门' in answer['text'] and '北门' not in str(calls[-1])
                    assert len(supplied_notes(calls[-1])) == 1
                    assert not answer.get('recall_exchange_id')
                    assert not app.runtime.store.db.execute(
                        "SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),?)", (question,)).fetchone()
                    app.forget(miss['message_memory_id'])
                    assert ask('withdrawn')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert '南门' not in str(calls[-1]) and not platform['sent']
                    return
                if not crossed:
                    # Two known endings alone cannot qualify a new combination.
                    assert answer['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert '南门' in ask('exact', '山川跟银河走哪边')['text']
                    # With only the wrong role present, a unique word match
                    # would otherwise mask the missing evidence.
                    save(app, text='剧目·初雪\n场记：天蓝\n司机：远山\n西门',
                         privacy='PROJECT', request_id='lone-driver')
                    wrong = ask('missing-role', '远山跟初雪走哪边')
                    assert wrong['judgment'] == 'ASK' and wrong.get('recall_exchange_id')
                    assert not supplied_notes(calls[-1]) and '西门' not in str(calls[-1])
                    save(app, text='剧目·初雪\n场记：远山\n东门',
                         privacy='PROJECT', request_id='added-recorder')
                    hit = ask('now-supported', '远山跟初雪走哪边')
                    assert '东门' in hit['text'] and hit['recall_basis'] == 'LEARNED_METHOD'
                    assert '西门' not in str(calls[-1])
                    return
                if clauses or leading:
                    assert '南门' in answer['text'] and '北门' not in str(calls[-1]) and '后街' not in str(calls[-1])
                    assert len(supplied_notes(calls[-1])) == 1
                    assert not answer.get('exchange_record_id')
                    if clauses:
                        opening_hint = True
                        absent = ask('unknown-work', '山川走哪里，初雪散场后？')
                        assert absent['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                        early = ask('opening-person')
                        assert '南门' in early['text'] and len(supplied_notes(calls[-1])) == 1
                        assert '北门' not in str(calls[-1]) and '后街' not in str(calls[-1])
                    if three_parts and not aliases:
                        early = ask('first-question', '走哪里，剧目是银河，场记是山川？')
                        assert '南门' in early['text'] and '北门' not in str(calls[-1])
                        assert len(supplied_notes(calls[-1])) == 1
                    if aliases:
                        hit = ask('rebuttal')
                        assert hit.get('recall_basis') == 'LEARNED_METHOD' and '南门' in hit['text']
                        save(app, text=driver_text, privacy='PROJECT', request_id='redirect',
                             target_id=driver['memory_id'], surface_binding_id=space.binding_id,
                             request_digest=digest(question), recall_exchange_id=hit['exchange_record_id'])
                        assert ask('recheck')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                        app.pause(False)
                        app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True)
                        assert app.runtime.store.all('lessons')[0]['state'] == 'SUSPENDED'
                        assert not platform['sent']
                        return
                    mixed = '场记是山川，走哪里，剧目是银河？' if leading else '山川去哪儿，银河散场后？'
                    assert ask('mixed', mixed)['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                    app.forget(miss['message_memory_id'])
                    assert ask('forgot')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert not platform['sent']
                    return
                assert '南门' in answer['text'] and answer.get('recall_basis') == 'LEARNED_METHOD'
                assert len(supplied_notes(calls[-1])) == 1
                assert '海棠散场后林青走哪里' not in str(calls[-2:])
                if first_person:
                    single = ask('rebuttal', '银河散场后，山川走哪里？')
                    assert single.get('recall_basis') == 'LEARNED_METHOD' and '南门' in single['text']
                    assert len(supplied_notes(calls[-1])) == 1
                if person_hint or first_person:
                    assert '后街' not in str(calls[-1]) and '北门' not in str(calls[-1])
                    app.forget(miss['message_memory_id'])
                    assert ask('withdrawn')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert not platform['sent']
                    return
                if receipts:
                    counts = len(calls), len(platform['calls'])
                    for n, stage in enumerate(('PRACTICE', 'PRACTICE', 'EVALUATION', 'TRANSFER'), 21):
                        assert dispatch(app, dict(lookup, message_id=str(n))) == dict(
                            receipt='CURRENT', external_delivery=False, recall_feedback='QUALIFIED_' + stage)
                    from nana_core.life.presentation import private_qq_receipt
                    platform['messages'][25] = dict(platform['messages'][21], message_id=25, time=25, message=question)
                    follow = dict(lookup, message_id='25')
                    hit = dispatch(app, dict(follow, operation='qq-private-project-message', retain_shared_life=True))
                    assert hit['recall_basis'] == 'LEARNED_METHOD' and '南门' in hit['text']
                    assert dispatch(app, follow)['recall_basis'] == 'LEARNED_METHOD'
                    counts = len(calls), len(platform['calls'])
                    redirect = dict(follow, operation='qq-private-project-correction',
                                    exchange_record_id=hit['exchange_record_id'], existing_note_id=driver['memory_id'])
                    saved = dispatch(app, redirect)
                    assert saved['note_unchanged'] and saved['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    detail = dispatch(app, follow)
                    assert detail == dict(receipt='CURRENT', external_delivery=False,
                                          recall_feedback='LEARNED_PREDICTION_CORRECTED')
                    assert '已学方法' in private_qq_receipt(detail)
                    assert counts == (len(calls), len(platform['calls']))
                    assert ask('recheck', '银河散场后，山川走哪里？')['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                    assert ask('same-elsewhere')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    platform['messages'][26] = dict(platform['messages'][25], message_id=26, time=26)
                    fixed = dispatch(app, dict(operation='qq-message', channel_id='other', message_id='26'))
                    assert '北门' in fixed['text'] and '南门' not in str(calls[-1])
                    counts = len(calls), len(platform['calls'])
                    app.pause(False)
                    app.runtime.work.note_retrieval_growth.slice('project-work', feedback_only=True)
                    app.pause()
                    assert app.runtime.store.all('lessons')[0]['state'] == 'SUSPENDED'
                    reviewed = dispatch(app, follow)
                    assert reviewed == dict(detail, recall_feedback='CORRECTED_METHOD_SUSPENDED')
                    assert '暂停' in private_qq_receipt(reviewed)
                    app.forget(row['message_memory_id'])
                    assert dispatch(app, dict(lookup, message_id='24'))['receipt'] == 'UNAVAILABLE'
                    assert dispatch(app, lookup)['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
                    assert counts == (len(calls), len(platform['calls'])) and not platform['sent']
                    return
                if crossed == "both":
                    partial = ask('unchecked', '请问山川跟银河走哪边')
                    assert partial['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if crossed == "prefix":
                    save(app, text='剧目·银河系\n场记：山川\n侧门', privacy='PROJECT', request_id='longer')
                    similar = ask('similar-title')
                    assert similar.get('recall_basis') == 'LEARNED_METHOD' and '南门' in similar['text']
                    assert '侧门' not in str(calls[-1]) and '北门' not in str(calls[-1])
                    for i in range(3):
                        save(app, text=f'剧目·银河外传{i}\n场记：山川\n后门', privacy='PROJECT',
                             request_id=f'spinoff-{i}')
                    buried = ask('older-exact-title')
                    assert buried.get('recall_basis') == 'LEARNED_METHOD' and '南门' in buried['text']
                    assert len(supplied_notes(calls[-1])) == 1 and '后门' not in str(calls[-1])
                if crossed == 'spoken':
                    split = ask('spoken-break', '银河散场后，山川走哪里？')
                    assert '南门' in split['text'] and '北门' not in str(calls[-1])
                    assert len(supplied_notes(calls[-1])) == 1 and '后街' not in str(calls[-1])
                    tail_hints = ['海棠', '林青']
                    unrelated = ask('unrelated', '银河散场后，山川走哪里？')
                    assert unrelated['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    assert '后台' not in str(calls[-1])
                    tail_hints = ['山川']
                    last = ask('last-name', '银河散场后，山川走哪里？')
                    assert '南门' in last['text'] and '北门' not in str(calls[-1])
                    assert len(supplied_notes(calls[-1])) == 1 and '后街' not in str(calls[-1])
                    assert ask('inside', '银河散场，后山川走哪里？')['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                other_role = ask('different', '银河的司机山川走哪里')
                assert other_role['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1])
                assert '南门' not in str(calls[-1])
                dispatch(app, dict(operation='memory-note', text=driver_text, privacy='PROJECT',
                    request_id='driver', target_id=driver['memory_id'], surface_binding_id=space.binding_id,
                    request_digest=digest('driver'), recall_exchange_id=other_role['recall_exchange_id']))
                fixed = ask('corrected', '银河的司机山川走哪里')
                assert fixed.get('recall_basis') == 'CONFIRMED_LINK' and '北门' in fixed['text']
                assert '南门' not in str(calls[-1]) and '后街' not in str(calls[-1])
                if crossed == 'spoken':
                    assert ask('bare-title', '银河')['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                app.forget(miss['message_memory_id'])
                assert ask('withdrawn')['judgment'] == 'ASK'
                assert not supplied_notes(calls[-1]) and '南门' not in str(calls[-1]) and '北门' not in str(calls[-1])
                if quoted or changed_marks:
                    assert dispatch(app, lookup) == dict(receipt='UNAVAILABLE', external_delivery=False)
                assert not platform['sent'] and len(platform['calls']) == 2
            if crossed == 'spoken':
                clock.advance(86401 * 1_000_000)
                with LifeApplication(home, clock=clock, router=router) as app:
                    app.pause()
                    assert ask('forgot-split', '银河散场后，山川走哪里？')['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1])
                    tail_hints = ['海棠']
                    assert ask('stale', '银河散场后，山川走哪里？')['judgment'] == 'ASK'
                    assert not supplied_notes(calls[-1]) and '后台' not in str(calls[-1])


def test_ambiguous_private_memory_binding_can_be_resolved_before_read(tmp_path, monkeypatch):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch

    with counterpart() as (url, platform):
        home = tmp_path / 'home'
        channel = initialize_channel(home, url).model_copy(update={'shared_summary_read_authorized':True,
            'shared_summary_topic':'night-sky', 'send_authorized':False})
        duplicate = channel.model_copy(update={'channel_id':'duplicate', 'endpoint':url+'/'})
        cfg = load_config(home)
        cfg = cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(channel,duplicate)})
        update_config(home, cfg, expected_revision=cfg.revision-1)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        platform['messages'][41] = {'message_id':41, 'message_type':'private', 'time':41,
            'sender':{'user_id':'43'}, 'message':'TRANSIENT-QQ-41'}
        with LifeApplication(home, clock=VirtualClock()) as app:
            app.pause()
            equip(app, channel, url, with_grant=False)
            req = dict(channel_id='primary', message_id='41', configuration_revision=cfg.revision)
            summary = dict(operation='qq-private-project-summary', topic='night-sky',
                           approved_summary='观星约在北坡', summary_authorization='EXPLICIT_PROJECT_SUMMARY')
            for options in (summary, dict(operation='qq-private-project-message', retain_shared_life=True)):
                with pytest.raises(CoreError, match='QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS'):
                    dispatch(app, {**req, **options})
            for row in app.platforms.view()['channels']:
                assert row['qq_private_memory_binding'] == 'QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS'
                assert row['host_shared_project_summary'] == row['host_single_message_retention'] == 'UNAVAILABLE'
            assert not platform['calls']
            assert not app.runtime.store.db.execute("SELECT 1 FROM events WHERE kind='platform.qq.ingress_reserved'").fetchone()
            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(channel,)}),
                          expected_revision=cfg.revision)
            status = app.platforms.refresh()
            assert status['channels'][0]['qq_private_memory_binding'] == 'UNIQUE_PRIVATE_BINDING'
            result = dispatch(app, {**req, **summary, 'configuration_revision':status['configuration_revision']})
            assert len(result['summary_memory_ids']) == 1 and not result['raw_body_persisted']
            assert len(platform['calls']) == 2 and not platform['sent']


def test_private_raw_withdrawal_without_note_access(tmp_path, monkeypatch):
    from nana_core.life.control import dispatch

    home = tmp_path / 'home'
    with counterpart() as (url, platform):
        channel = initialize_channel(home, url).model_copy(update={'send_authorized': False})
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={'revision': cfg.revision + 1, 'qq_channels': (channel,)}),
                      expected_revision=cfg.revision)
        monkeypatch.setattr('nana_core.life.platform_runtime.OneBotHTTPTransport',
                            lambda endpoint, account, **kw: transport(endpoint))
        platform['messages'][35] = {'message_id':35, 'message_type':'private', 'time':35,
                                    'sender':{'user_id':'43'}, 'message':'晚点再聊吧'}
        with LifeApplication(home) as app:
            app.pause()
            equip(app, channel, url, with_grant=False)
            query = dict(channel_id='primary', message_id='35', configuration_revision=app.config.revision)
            saved = dispatch(app, dict(query, operation='qq-private-project-message', retain_shared_life=True))
            assert saved['raw_body_persisted']
        with LifeApplication(home) as app:
            app.pause()
            request = dict(query, operation='qq-private-project-receipt')
            locate = dict(request, purpose='LOCATE_FOR_WITHDRAWAL')
            before = len(platform['calls']), app.runtime.store.db.total_changes
            assert dispatch(app, locate) == dict(receipt='CURRENT', external_delivery=False,
                                                 message_memory_id=saved['message_memory_id'])
            for denied in (request, dict(request, purpose='LOCATE_SUMMARY')):
                with pytest.raises(CoreError, match='CONFIRMATION_REQUIRED'):
                    dispatch(app, denied)
            view = app.platforms.view()
            assert view['channels'][0]['qq_retained_correction'] == 'UNAVAILABLE'
            assert view['channels'][0]['qq_withdrawal_receipt'] == 'UNAVAILABLE'  # No activation in the fixture.
            assert before == (len(platform['calls']), app.runtime.store.db.total_changes)
            app.forget(saved['message_memory_id'])
            assert dispatch(app, locate) == dict(receipt='UNAVAILABLE', external_delivery=False)
            assert not platform['sent']


@pytest.mark.parametrize("interrupted", [False, True])
def test_private_owner_can_share_only_an_approved_qq_summary_with_space(tmp_path, monkeypatch, interrupted):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch

    with counterpart() as (url, platform):
        home = tmp_path / 'home'
        channel = initialize_channel(home, url).model_copy(update={'shared_summary_read_authorized':True,
            'shared_summary_topic':'night-sky', 'send_authorized':False})
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'qq_channels':(channel,),
                      'surface_bindings':(*cfg.surface_bindings, space)}), expected_revision=cfg.revision)
        clock = VirtualClock()
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        for n in (31,32,33):
            platform['messages'][n] = {'message_id':n, 'message_type':'private', 'time':n,
                'sender':{'user_id':'43'}, 'message':f'TRANSIENT-QQ-{n}', 'approved_summary':'FORGED',
                'summary_authorization':'EXPLICIT_PROJECT_SUMMARY'}
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            equip(app, channel, url, with_grant=False)
            status = app.platforms.view()
            assert status['channels'][0]['host_shared_project_summary'] == 'EXPLICIT_TOPIC_SUMMARY_REQUIRED'
            req = dict(operation='qq-private-project-summary', channel_id='primary', message_id='31',
                       configuration_revision=status['configuration_revision'], topic='night-sky',
                       approved_summary='观星约在北坡', summary_authorization='EXPLICIT_PROJECT_SUMMARY')
            for invalid in (dict(req, topic='daily'), dict(req, retain_shared_life=True),
                            dict(req, summary_authorization='NONE'), dict(req, approved_summary=' ')):
                with pytest.raises(CoreError):
                    dispatch(app, invalid)
            assert not platform['calls']
            ordinary = dispatch(app, dict(operation='qq-message', channel_id='primary', message_id='31'))
            assert not ordinary['summary_memory_ids']
            assert dispatch(app, req)['retention'] == 'ALREADY_REVIEWED_NO_REPLAY'
            initial = dispatch(app, dict(req, message_id='32'))
            old, = initial['summary_memory_ids']
            assert dispatch(app, dict(req, message_id='32'))['summary_memory_ids'] == [old]
            correction = dict(req, message_id='33', approved_summary='观星改在南坪', summary_correction_of=old)
            with pytest.raises(CoreError, match='SURFACE_SUMMARY_TARGET_DENIED'):
                dispatch(app, dict(correction, summary_correction_of='unavailable'))
            assert len(platform['calls']) == 4
            if interrupted:
                # Admission and the summary commit precede the dialogue cycle.
                def stop_before_dialogue(*args, **kwargs):
                    raise TimeoutError('no dialogue cycle')
                with monkeypatch.context() as cut:
                    cut.setattr(app, 'chat', stop_before_dialogue)
                    with pytest.raises(TimeoutError):
                        dispatch(app, correction)
                current, = app.runtime.store.db.execute(
                    "SELECT memory_id FROM memories WHERE correction_of=?", (old,)).fetchone()
                revised = {}
            else:
                revised = dispatch(app, correction)
                current, = revised['summary_memory_ids']
            assert 'summary_memory_ids' not in dispatch(app, dict(req, message_id='32'))
            assert 'summary_memory_ids' not in dispatch(app, dict(correction, approved_summary='不同的摘要'))
            assert 'summary_memory_ids' not in dispatch(app, dict(req, message_id='33', approved_summary='观星改在南坪'))
            for result in ([initial] if interrupted else [initial, revised]):
                assert not result['raw_body_persisted'] and not result['exchange_record_id']
                assert not result['external_delivery']
            assert len(platform['calls']) == 6 and not platform['sent']
            assert not app.runtime.store.all('actions')
            assert not app.runtime.store.db.execute(
                "SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),'TRANSIENT-QQ-')").fetchone()

        def render(request):
            return '南坪' if '南坪' in request['context_json'] else '请补充线索'

        with relay(home, 'CHAT', renderer=render, recall_query_terms=('观星',)) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                def ask(event, topic='night-sky'):
                    return dispatch(app, dict(operation='surface', observation=dict(binding_id=space.binding_id,
                        event_id=event, text='仰头看星星要去哪里？', topic=topic)))['text']
                recovered = dispatch(app, correction)
                if interrupted:
                    assert recovered == dict(platform='qq', delivery='UNKNOWN_INPUT_ADMISSION_NO_AUTORETRY',
                                             external_delivery=False)
                else:
                    assert recovered['summary_memory_ids'] == [current] and not recovered['external_delivery']
                    assert recovered['retention'] == 'ALREADY_REVIEWED_NO_REPLAY'
                assert '南坪' not in str(recovered) and not calls and len(platform['calls']) == 6
                lookup = dict(operation='qq-private-project-receipt', purpose='LOCATE_SUMMARY',
                              channel_id='primary', message_id='33', configuration_revision=app.config.revision)
                writes = app.runtime.store.db.total_changes
                assert not channel.shared_project_notes_read_authorized
                assert dispatch(app, lookup) == dict(receipt='CURRENT', external_delivery=False, summary_memory_id=current)
                for number in ('31', '32', '34'):
                    assert dispatch(app, dict(lookup, message_id=number)) == dict(receipt='UNAVAILABLE', external_delivery=False)
                # Only an approved summary exists. It cannot grant a raw withdrawal target.
                assert dispatch(app, dict(lookup, purpose='LOCATE_FOR_WITHDRAWAL')) == dict(
                    receipt='UNAVAILABLE', external_delivery=False)
                assert writes == app.runtime.store.db.total_changes and not calls and len(platform['calls']) == 6
                assert ask('outside', 'daily') == '请补充线索'
                assert ask('inside') == '南坪' and current in calls[-1]['source_context_refs']
                assert all(t not in str(calls) for t in ('北坡','FORGED','TRANSIENT-QQ-'))
                app.forget(current)
                assert dispatch(app, lookup)['receipt'] == 'UNAVAILABLE'
                assert 'summary_memory_ids' not in dispatch(app, correction)
                assert len(platform['calls']) == 6
                assert ask('after') == '请补充线索'
                assert '南坪' not in str(calls[-2:]) and '北坡' not in str(calls[-2:])


@pytest.mark.parametrize('busy', [False, True, 'partial'])
def test_bound_private_qq_reads_only_configured_space_topic(tmp_path, busy):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        with pytest.raises(ValueError, match="summary authorization"):
            QQChannelBinding.model_validate({**channel.model_dump(), "shared_summary_topic": "night-sky"})
        channel = channel.model_copy(update={"shared_summary_read_authorized": True,
            "shared_summary_topic": "night-sky", "send_authorized": False})
        cfg = load_config(home)
        space = SurfaceBinding(binding_id="test.space", platform="nana.space",
                               surface="chat.direct", adapter="shadow.local")
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "qq_channels": (channel,),
                      "surface_bindings": (*cfg.surface_bindings, space)}), expected_revision=cfg.revision)
        clock = VirtualClock()
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            for topic, room in (("daily", "Lighthouse"), ("night-sky", "Glasshouse")):
                source, = app.surfaces.receive(SurfaceObservation(binding_id=space.binding_id,
                    topic=topic, event_id=topic, text="Transient input",
                    approved_summary=("林青的蝴蝶兰" if busy == 'partial' else "林青 ＯＲＣＨＩＤ" if busy else "ORCHID") + " room " + room,
                    summary_authorization="EXPLICIT_PROJECT_SUMMARY"))["summary_memory_ids"]
            if busy:
                for i in range(10):
                    app.surfaces.receive(SurfaceObservation(binding_id=space.binding_id, topic='night-sky',
                        event_id=f'recent-{i}', text='other', approved_summary=f'林青的其他花卉记录 {i}',
                        summary_authorization='EXPLICIT_PROJECT_SUMMARY'))

        def render(request):
            return "Glasshouse" if "Glasshouse" in request["context_json"] else "Unknown"

        terms = ('林青',) if busy == 'partial' else ('林青', 'ORCHID') if busy else ('ORCHID',)
        with relay(home, "CHAT", renderer=render, recall_query_terms=terms) as (router, requests):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = equip(app, app.config.qq_channels[0], url, with_grant=False)
                for sequence, expected in ((41, "Glasshouse"), (42, "Unknown")):
                    platform["messages"][sequence] = {"message_id": sequence, "message_type": "private",
                        "time": sequence, "sender": {"user_id": "43"}, "message": ("蝴蝶兰是林青放在哪儿的？" if busy == 'partial'
                            else "林青那盆兰花在哪儿？" if busy else "那盆兰花在哪儿？"),
                        "topic": "daily", "retain_shared_life": True}
                    reply = flow.receive(sequence)
                    assert reply["text"] == expected
                    assert not reply.get("exchange_record_id") and not reply["external_delivery"]
                    if sequence == 41:
                        app.forget(source)
                assert len(requests) == 4 and not platform["sent"]
                assert "Lighthouse" not in str(requests) and "Transient input" not in str(requests)
                assert "Glasshouse" not in str(requests[2:])
                current = load_config(home)
                disabled = channel.model_copy(update={"shared_summary_topic": None,
                                                      "shared_summary_read_authorized": False})
                update_config(home, current.model_copy(update={"revision": current.revision + 1,
                    "qq_channels": (disabled,)}), expected_revision=current.revision)
                before = flow.transport.calls
                with pytest.raises(CoreError, match="QQ_BINDING_REFRESH_REQUIRED"):
                    flow.receive(43)
                assert flow.transport.calls == before and len(requests) == 4
                app.platforms.refresh()
                platform["messages"][43] = {**platform["messages"][42], "message_id": 43, "time": 43}
                with pytest.raises(CoreError, match="QQ_BINDING_REFRESH_REQUIRED"):
                    flow.receive(43)
                refreshed = QQReplyWorkflow(app, app.config.qq_channels[0], transport(url))
                assert refreshed.receive(43)["text"] == "Unknown"
                assert "Lighthouse" not in str(requests[4:])


def test_original_natural_reply_completes_actual_owned_send_and_duplicate_is_receipt_only(tmp_path):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        with (
            relay(home, "CHAT") as (router, requests),
            LifeApplication(home, clock=VirtualClock(), router=router) as app,
        ):
            app.pause()
            flow = equip(app, channel, url)
            result = flow.receive("1")
            assert result["delivery"] == "SUCCEEDED" and result["external_delivery"]
            assert len(requests) == 2 and len(platform["sent"]) == 1
            assert platform["sent"][0]["message"] == [
                {"type": "text", "data": {"text": "A deliberately synthetic language response"}}
            ]
            calls = len(platform["calls"])
            assert flow.receive("1")["delivery"] == "SUCCEEDED"
            assert len(platform["calls"]) == calls and len(requests) == 2


def test_unknown_restart_does_not_refetch_reinterpret_or_resend(tmp_path):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        clock = VirtualClock()
        with relay(home, "CHAT") as (router, requests):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = equip(app, channel, url)
                platform["lose_ack"] = True
                result = flow.receive("1")
                assert result["delivery"] == "UNKNOWN" and not result["external_delivery"]
                calls = len(platform["calls"])
                identity = app.runtime.identity_id
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = QQReplyWorkflow(app, channel, transport(url))
                later = flow.receive("1")
                assert later["delivery"] == "UNKNOWN"
                assert len(platform["calls"]) == calls and len(platform["sent"]) == 1 and len(requests) == 2
                assert app.runtime.identity_id == identity


def test_direct_reply_window_is_not_a_grant_or_proactive_permission(tmp_path):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        with relay(home, "CHAT") as (router, _), LifeApplication(home, clock=VirtualClock(), router=router) as app:
            app.pause()
            flow = equip(app, channel, url, with_grant=False)
            with pytest.raises(CoreError, match="AUTH_REQUIRED"):
                flow.receive("1")
            assert platform["sent"] == []
            assert not app.runtime.store.all("grants")


def test_reply_source_window_and_peer_cannot_authorize_other_or_later_delivery(tmp_path):
    from nana_core.continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy, ReplyWindowBinding

    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        clock = VirtualClock()
        with relay(home, "CHAT") as (router, _), LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            flow = equip(app, channel, url)
            result = app.surfaces.receive(
                SurfaceObservation(
                    binding_id=channel.binding_id,
                    event_id="test:window",
                    thread_id="qq.private.43",
                    text="PROJECT reply window",
                    privacy_class="PROJECT",
                    origin="SYNTHETIC_LOOPBACK",
                ),
                reply_target=flow.target,
            )
            row = app.runtime.store.db.execute(
                "SELECT * FROM subject_cycles WHERE cycle_id=?", (result["cycle_id"],)
            ).fetchone()
            cycle = app.runtime.subject.result(dict(row))
            admission = flow.port.delivery
            assert admission.assess(cycle, flow.resource)["result"] == "UNKNOWN_AVAILABILITY"
            wrong = DeliveryAdmission(
                app.runtime.store,
                DeliveryPolicy(
                    recipients=(flow.resource,),
                    privacy_classes=("PROJECT",),
                    direct_reply_bindings=(
                        ReplyWindowBinding(
                            resource=flow.resource,
                            binding_id=channel.binding_id,
                            platform="qq.onebot",
                            thread_id="qq.private.44",
                        ),
                    ),
                ),
                scopes=app.runtime.config.scopes,
                privacy_classes=("PROJECT",),
            )
            with pytest.raises(CoreError, match="DIRECT_REPLY_PEER_UNBOUND"):
                wrong.assess_reply(cycle, flow.resource)
            clock.advance(61_000000)
            with pytest.raises(CoreError, match="DIRECT_REPLY_WINDOW_EXPIRED"):
                admission.assess_reply(cycle, flow.resource)
            assert not platform["sent"]


def test_foreground_shows_qq_configuration_separately_from_effects(tmp_path, monkeypatch):
    from nana_core.life.__main__ import command
    from nana_core.life.presentation import display

    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        cfg = load_config(home)
        readonly = channel.model_copy(update={"send_authorized": False, "shared_summary_read_authorized": True,
                                              "shared_summary_topic": "night-sky"})
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1,
                      "qq_channels": (channel,)}), expected_revision=cfg.revision)
        with LifeApplication(home) as app:
            app.pause()
            assert "/platforms" in command(app, "/help")["commands"]
            status = display(command(app, "/status"))
            assert "已配置发送" in status and "外部发送关闭" not in status
            before = display(command(app, "/platforms"))
            assert "缺少平台激活记录" in before and "原文留存不可用" in before
            assert "共享摘要未授权" in before and "已配置发送" in before
            update_config(home, cfg.model_copy(update={"revision": cfg.revision + 2,
                          "qq_channels": (readonly,)}), expected_revision=cfg.revision + 1)
            pending = display(command(app, "/platforms"))
            assert '通道配置已变化' in pending and '共享摘要已授权' not in pending
            app.platforms.refresh()
            after = display(command(app, "/platforms"))
            assert "外部发送关闭" in display(command(app, "/status"))
            assert "未配置发送" in after and "共享摘要已授权" in after and "项目笔记未授权" in after
            assert "默认仅临时上下文" in after and "须逐条确认指定话题摘要" in after
            assert "须逐条确认保留原文" in after and "缺少平台激活记录" in after
            assert url not in before + after and "night-sky" not in after
            assert "当前无法读取新消息" in after
            assert not app.platforms.view()["channels"][0]["qq_next_message_memory"]
            monkeypatch.setattr(app.platforms, "_qq_binding_check",
                                lambda *_: "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED")
            flow = equip(app, readonly, url, with_grant=False)
            eligible = app.platforms.view()["channels"][0]["qq_next_message_memory"]
            assert eligible == ["READ_SHARED_SUMMARY", "CONFIRM_SUMMARY", "CONFIRM_RAW_TEXT"]
            local = display(command(app, "/platforms"))
            assert "账号未探测" in local and "新消息可按需读取  共享摘要" in local
            flow.realization.kernel.set_budgets(
                {"external_requests": 1, "cost_micro_units": 1, "write_attempts": 4}, app.runtime.authority
            )
            limited = display(command(app, "/platforms"))
            assert "读取预算不足" in limited and "新消息可按需读取" not in limited
            assert 'LOCATE_FOR_WITHDRAWAL' in limited
            assert 'qq-private-project-correction' not in limited
            authorized = readonly.model_copy(update={"shared_project_notes_read_authorized":True})
            update_config(home, cfg.model_copy(update={"revision": cfg.revision + 3,
                          "qq_channels": (authorized,)}), expected_revision=cfg.revision + 2)
            app.platforms.refresh()
            local = display(command(app, "/platforms"))
            assert '读取预算不足' in local and 'qq-private-project-correction' in local and '无需重读 QQ' in local
            assert '查找或共同观影回复' not in local and '共同观影回复回执未启用' in local
            offline = authorized.model_copy(update={"credential_ref": "fixture.unavailable"})
            update_config(home, cfg.model_copy(update={"revision": cfg.revision + 4, "qq_channels": (offline,)}),
                          expected_revision=cfg.revision + 3)
            app.platforms.refresh()
            state = app.platforms.view()["channels"][0]
            assert state["qq_next_read_check"] == "QQ_CREDENTIAL_UNAVAILABLE"
            assert state["host_single_message_retention"] == "UNAVAILABLE"
            assert state["qq_retained_correction"] == "CURRENT_RECEIPT_REQUIRED"
            assert state["qq_summary_receipt"] == "LOCAL_LOOKUP"
            local = display(command(app, "/platforms"))
            assert "凭据不可用" in local and "当前配置版本的有效回执" in local
            with pytest.raises(CoreError, match="QQ_CREDENTIAL_UNAVAILABLE"):
                app.platforms.qq(offline.channel_id, "11")
            assert not app.platforms.view()["channels"][0]["qq_next_message_memory"]
            update_config(home, cfg.model_copy(update={"revision":cfg.revision+5, "shared_presence":True,
                          "qq_channels":(readonly,)}), expected_revision=cfg.revision+4)
            assert app.platforms.refresh()["channels"][0]["qq_video_reply_status"] == "OWNER_RESTART_REQUIRED"
            assert not app.config.shared_presence and '共享陪伴配置待运行端重启' in display(command(app, "/platforms"))
        with LifeApplication(home) as app:
            app.pause()
            monkeypatch.setattr(app.platforms, "_qq_binding_check",
                                lambda *_: "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED")
            for i, (channel, status) in enumerate(((readonly, 'INBOX_ONLY'),
                                                    (authorized, 'INBOX_AND_MESSAGE_RECEIPT')), 6):
                update_config(home, cfg.model_copy(update={"revision":cfg.revision+i, "shared_presence":True,
                    "qq_channels":(channel,)}), expected_revision=cfg.revision+i-1)
                app.platforms.refresh()
                view = command(app, "/platforms")
                assert view['platform_runtime']['channels'][0]['qq_video_reply_status'] == status
                shown = display(view)
                assert 'qq-private-project-receipt' in shown and 'purpose=LOCATE_SUMMARY' in shown
                assert ('查找或共同观影回复' in shown) == (channel == authorized)
                assert ('凭原消息回执查询' in shown) == (channel == authorized)
                assert '共同观影回复' in shown and '不证明送达' in shown and 'night-sky' not in shown
            update_config(home, cfg.model_copy(update={"revision":cfg.revision+8, "shared_presence":False,
                          "qq_channels":(authorized,)}), expected_revision=cfg.revision+7)
            assert app.platforms.refresh()["channels"][0]["qq_video_reply_status"] == "SHARED_PRESENCE_DISABLED"
            assert not app.config.shared_presence
            stale = readonly.model_copy(update={'shared_summary_topic':None, 'shared_summary_read_authorized':False})
            update_config(home, cfg.model_copy(update={"revision": cfg.revision + 9, "qq_channels": (stale,)}),
                          expected_revision=cfg.revision + 8)
            pending = display(command(app, "/platforms"))
            assert '通道配置已变化' in pending and '须逐条确认' not in pending
            assert '已授权' not in pending and 'qq-private-project-receipt' not in pending
            assert not platform["calls"] and not platform["sent"] and not app.runtime.store.all("grants")


def test_status_predicts_next_read_capacity_without_fetch_or_retry(tmp_path):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url).model_copy(update={"max_events_per_hour":1, "send_authorized":False})
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={"revision":cfg.revision+1, "qq_channels":(channel,)}),
                      expected_revision=cfg.revision)
        clock = VirtualClock()
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            flow = equip(app, channel, url, with_grant=False)
            def status():
                return app.platforms.view()["channels"][0]
            assert status()["qq_read_capacity"] == "LOCAL_CAPACITY_AVAILABLE" and not platform["calls"]
            flow.receive("1")
            limited = status()
            from datetime import datetime, timezone
            from nana_core.life.presentation import display
            release = datetime.fromtimestamp(clock.utc_now_us() // 1_000_000 + 3601, timezone.utc)
            assert f"{release:%Y-%m-%d %H:%M:%S} UTC" in display({'platform_runtime': app.platforms.view()})
            assert limited["qq_read_capacity"] == "QQ_INBOUND_HOURLY_CEILING"
            assert limited["qq_next_read_check"] == "QQ_CANONICAL_ACTIVATION_REQUIRED"
            clock.advance(limited["qq_hourly_release_at_us"] - clock.utc_now_us() - 1)
            with pytest.raises(CoreError, match="QQ_INBOUND_HOURLY_CEILING"):
                flow.receive("2")
            clock.advance(1)
            assert status()["qq_read_capacity"] == "LOCAL_CAPACITY_AVAILABLE"
            assert status()["qq_hourly_release_at_us"] is None
            assert len(platform["calls"]) == 2 and not platform["sent"]


def test_source_read_uses_original_budget_and_cannot_dispatch_when_exhausted(tmp_path):
    with counterpart() as (url, platform):
        home = tmp_path / "home"
        channel = initialize_channel(home, url)
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "qq_channels": (channel,)}),
                      expected_revision=cfg.revision)
        with LifeApplication(home, clock=VirtualClock()) as app:
            app.pause()
            flow = equip(app, channel, url)
            flow.realization.kernel.set_budgets(
                {"external_requests": 1, "cost_micro_units": 1, "write_attempts": 4}, app.runtime.authority
            )
            assert app.platforms.view()["channels"][0]["qq_read_capacity"] == "BUDGET_EXHAUSTED"
            with pytest.raises(CoreError, match="BUDGET_EXHAUSTED"):
                flow.receive("1")
            assert platform["calls"] == [] and not platform["sent"]
            assert not app.runtime.store.db.execute("SELECT 1 FROM events WHERE kind='platform.qq.ingress_reserved'").fetchone()


def test_channel_bound_is_given_before_rendering_not_mechanical_post_split(tmp_path):
    with counterpart() as (url, platform):
        home=tmp_path/'home';channel=initialize_channel(home,url)
        def render(request):
            limit=request['role_input']['dialogue'].get('reply_character_limit',16384)
            return 'SYNTHETIC bounded channel reply' if limit==2048 else 'SYNTHETIC long channel wording '*100
        with relay(home,'CHAT',renderer=render) as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
            app.pause();flow=equip(app,channel,url)
            result=flow.receive('1')
            assert result['delivery']=='SUCCEEDED' and len(platform['sent'])==1
            assert requests[-1]['role_input']['dialogue']['reply_character_limit']==2048
            assert requests[-1]['expected_schema']['$defs']['DialogueDraft']['properties']['text']['anyOf'][0]['maxLength']==2048
            assert platform['sent'][0]['message']==[{'type':'text','data':{'text':'SYNTHETIC bounded channel reply'}}]
            assert len(requests)==2


def test_oversized_channel_reply_is_rejected_before_sending_without_split_or_retry(tmp_path):
    with counterpart() as (url, platform):
        home=tmp_path/'home';channel=initialize_channel(home,url)
        with relay(home,'CHAT',renderer=lambda request:'SYNTHETIC oversized channel reply '*100) as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
            app.pause();flow=equip(app,channel,url)
            result=flow.receive('1')
            assert result['render_state']=='DIALOGUE_REPLY_BOUND'
            assert result['delivery']=='NOT_AUTHORIZED_OR_NO_MODEL_WORDING'
            assert not platform['sent'] and len(requests)==2
            assert not app.runtime.store.all('actions')
            flow.receive('1')
            assert not platform['sent'] and len(requests)==2


def test_retained_reply_feedback_uses_independent_readback_not_generated_wording(tmp_path):
    from nana_core.life.conversation import history
    from nana_core.life.memory_notes import save
    from nana_core.continuity.lived_language import LanguageService, LanguageSample, MemoryUseFeedback
    with counterpart() as (url, platform):
        home=tmp_path/'home';channel=note_channels(home,url)
        with relay(home,'CHAT',recall_query_terms=('ORCHID',)) as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
            app.pause();flow=equip(app,channel,url)
            mid=save(app,text='SYNTHETIC ORCHID meeting Friday',privacy='PROJECT',request_id='delivery-note')['memory_id']
            turn=retained_note_turn(app,platform,url,1,'43',flow)
            row=history(app,privacy=('PROJECT',))['items'][-1]
            assert row.get('reply_delivery') is None
            delivered=flow._reply(turn,'1')
            assert delivered['delivery']=='SUCCEEDED' and len(platform['sent'])==1
            io=len(platform['calls'])
            row=history(app,privacy=('PROJECT',))['items'][-1]
            proof=row.get('reply_delivery')
            assert proof and proof['state']=='INDEPENDENT_PLATFORM_READBACK'
            assert proof['origin']=='SYNTHETIC_LOOPBACK' and proof['human_read_proven'] is False
            assert proof['entity_id']=='project-user' and proof['scope']=='project-work'
            assert proof['action_id']==delivered['action_id']
            assert row['memory_use_delivery_proven'] is False
            language=LanguageService(app.runtime.store,app.runtime.authority)
            sample=LanguageSample(sample_id='delivered-memory-review',review_target=turn['exchange_record_id'],
                mode='CASUAL',context='SYNTHETIC explicit review after fixture readback',candidate_response=turn['text'],
                human_judgment='PARTIAL',provenance='USER_PROVIDED_REVIEW',observed_at_us=app.runtime.clock.utc_now_us(),
                memory_use=MemoryUseFeedback(memory_id=mid,mode='NATURAL_REFERENCE'))
            rid=language.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
            payload=language.records.read(rid)['payload']
            assert payload['delivery_attribution']['action_id']==delivered['action_id']
            assert payload['delivery_attribution']['origin']=='SYNTHETIC_LOOPBACK'
            assert payload['delivery_attribution']['human_read_proven'] is False
            assert len(platform['calls'])==io and len(requests)==2
            source=language.records.support(rid)
            assert mid in source
            app.forget(mid)
            assert not language.records.current_support(rid)
            assert not history(app,privacy=('PROJECT',))['items']


@pytest.mark.parametrize('lost_ack',[False,True],ids=['readback','unknown'])
def test_method_opinion_keeps_exact_recipient_and_delivery_evidence_separate(tmp_path,lost_ack):
    from nana_core.continuity.lived_language import LanguageService,LanguageSample,communication_feedback
    def meaning(request):
        return {'communication_proposal':{'approach':'LISTEN','detail':'BRIEF','follow_up':'NONE','strategy_duration_seconds':600}}
    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=initialize_channel(home,url)
        with relay(home,'CHAT',meaning_builder=meaning,context_limit=32768) as (router,requests),LifeApplication(home,clock=VirtualClock(),router=router) as app:
            app.pause();flow=equip(app,channel,url)
            turn=app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                thread_id='qq.private.43',text='SYNTHETIC retained method reply',privacy_class='PROJECT',
                origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
            platform['lose_ack']=lost_ack
            result=flow._reply(turn,'1')
            assert result['delivery']==('UNKNOWN' if lost_ack else 'SUCCEEDED')
            io=len(platform['calls']);service=LanguageService(app.runtime.store,app.runtime.authority)
            sample=LanguageSample(sample_id='method-delivery-opinion',review_target=turn['exchange_record_id'],mode='CASUAL',
                context='SYNTHETIC explicit opinion, not a claim of recovery',candidate_response=turn['text'],
                human_judgment='PARTIAL',reason_tags=('TOO_FORMAL',),provenance='USER_PROVIDED_REVIEW',observed_at_us=app.clock.utc_now_us())
            rid=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority,
                exchange_record_id=turn['exchange_record_id'])
            binding=service.records.read(rid)['payload']['communication_attribution']
            recipient={'platform':'qq.onebot','binding_id':'qq.primary','conversation_id':'qq.private.43'}
            assert binding['recipient_context']==recipient and binding['reviewed_choice']['approach']=='LISTEN'
            args=dict(scope='project-work',entity_id='project-user',topic=binding['topic'],recipient_context=recipient,privacy=('PROJECT',))
            projected=communication_feedback(app.runtime.store,**args)
            assert projected['delivery_state']==('NOT_PROVEN' if lost_ack else 'INDEPENDENT_PLATFORM_READBACK')
            assert projected['delivery_origin']==(None if lost_ack else 'SYNTHETIC_LOOPBACK')
            assert projected['human_read_proven'] is False and projected['effect_status']=='NOT_EVALUATED_NO_EFFECT_INFERRED'
            assert communication_feedback(app.runtime.store,**(args|{'recipient_context':None})) is None
            assert communication_feedback(app.runtime.store,**(args|{'recipient_context':recipient|{'conversation_id':'qq.private.44'}})) is None
            assert len(platform['calls'])==io and len(requests)==2  # No verification retry or new cognition for an opinion.


@pytest.mark.parametrize('confirmed', [True, False], ids=['readback', 'unknown'])
def test_delivered_method_opinion_changes_later_c_choice_after_restart(tmp_path, confirmed):
    import json
    from nana_core.continuity.lived_language import LanguageSample, LanguageService
    from nana_core.presence.contracts import SECOND

    later_opinions = []

    def meaning(request):
        context = json.loads(request['context_json'])
        opinions = [json.loads(block['data_json']) for block in context['blocks']
                    if block['kind'] == 'COMMUNICATION_FEEDBACK']
        later_opinions.append(opinions)
        use = any(opinion['delivery_state'] == 'INDEPENDENT_PLATFORM_READBACK'
                  and opinion['human_judgment'] == 'REJECTED' for opinion in opinions)
        proposal = {'approach':'CHAT' if use else 'LISTEN', 'detail':'BRIEF', 'follow_up':'NONE'}
        if len(later_opinions) == 1:
            proposal['strategy_duration_seconds'] = 600
        return {'communication_proposal': proposal}

    def wording(request):
        choice = request['role_input']['dialogue']['communication_purpose'].get('choice')
        if choice is None:
            return 'SYNTHETIC no current C method'
        return 'SYNTHETIC short chat' if choice['approach'] == 'CHAT' else 'SYNTHETIC listening'

    with counterpart() as (url, platform):
        home = tmp_path/'home'
        channel = initialize_channel(home, url)
        clock = VirtualClock()
        with relay(home,'CHAT',meaning_builder=meaning,renderer=wording,context_limit=32768) as (router,requests):
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause()
                flow = equip(app,channel,url)
                turn = app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                    thread_id='qq.private.43',text='SYNTHETIC first message',privacy_class='PROJECT',
                    origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
                platform['lose_ack'] = not confirmed
                assert turn['text'] == 'SYNTHETIC listening'
                first_action = flow._reply(turn,'1')
                assert first_action['delivery'] == ('SUCCEEDED' if confirmed else 'UNKNOWN')
                service = LanguageService(app.runtime.store,app.runtime.authority)
                sample = LanguageSample(sample_id='explicit-delivered-method-review',review_target=turn['exchange_record_id'],
                    mode='CASUAL',context='SYNTHETIC review of the actual method',candidate_response=turn['text'],
                    human_judgment='REJECTED',reason_tags=('TOO_FORMAL',),provenance='USER_PROVIDED_REVIEW',
                    observed_at_us=clock.utc_now_us())
                review_id = service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                    authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
                assert bool(service.records.read(review_id)['payload'].get('delivery_attribution')) is confirmed
                identity = app.runtime.identity_id
                platform_calls = len(platform['calls'])
            clock.advance(10*SECOND)
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause()
                assert app.runtime.identity_id == identity
                flow = QQReplyWorkflow(app,channel,transport(url))
                next_turn = app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:2',
                    thread_id='qq.private.43',text='SYNTHETIC later message',privacy_class='PROJECT',
                    origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
                assert next_turn['text'] == ('SYNTHETIC short chat' if confirmed else 'SYNTHETIC listening')
                assert len(later_opinions) == 2 and not later_opinions[0]
                assert len(later_opinions[1]) == 1
                opinion = later_opinions[1][0]
                assert opinion['delivery_state'] == ('INDEPENDENT_PLATFORM_READBACK' if confirmed else 'NOT_PROVEN')
                assert opinion['effect_status'] == 'NOT_EVALUATED_NO_EFFECT_INFERRED'
                assert opinion['human_read_proven'] is False
                store = app.runtime.store
                first = store.one('actions', first_action['action_id'])
                assert first['state'] == first_action['delivery']
                cycle = store.db.execute('SELECT * FROM subject_cycles WHERE record_id=?',
                    (next_turn['cycle_record_id'],)).fetchone()
                current = app.runtime.subject.result(dict(cycle))
                assert current.evaluation.normative == 'ENDORSED'
                assert current.communication_choice.approach == ('CHAT' if confirmed else 'LISTEN')
                assert first['effect_slot'] != 'subject:' + current.intention_id
                assert len(platform['calls']) == platform_calls and len(platform['sent']) == 1 and len(requests) == 4
                if confirmed:
                    service = LanguageService(store, app.runtime.authority)
                    feedback = next(mid for mid in service.records.support(review_id)
                        if service.records.memory.read(mid)['source_provenance']['source_namespace'] == 'recorded.conversation.feedback')
                    app.forget(feedback)
                    assert not service.records.current_support(next_turn['cycle_record_id'])
                    fresh = app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:3',
                        thread_id='qq.private.43',text='SYNTHETIC after feedback withdrawal',privacy_class='PROJECT',
                        origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
                    assert fresh['text'] == 'SYNTHETIC listening' and not later_opinions[-1]
                    assert len(platform['calls']) == platform_calls and len(platform['sent']) == 1
                else:
                    platform['lose_ack'] = False
                    second = flow._reply(next_turn, '2')
                    assert second['delivery'] == 'SUCCEEDED' and len(platform['sent']) == 2
                    assert second['action_id'] != first_action['action_id']
                    assert store.one('actions', first_action['action_id'])['state'] == 'UNKNOWN'
                    calls = len(platform['calls'])
                    assert flow._reply(next_turn, '2')['delivery'] == 'SUCCEEDED'
                    assert len(platform['calls']) == calls and len(platform['sent']) == 2 and len(requests) == 4


@pytest.mark.parametrize('first_offer', ['local-opinion', 'confirmed-opinion'])
def test_new_delivery_evidence_reopens_feedback_once_without_rescheduling_aliases(tmp_path, first_offer):
    from nana_core.continuity.autonomy.private_intent import feedback_continuation
    from nana_core.continuity.lived_language import LanguageSample, LanguageService
    from nana_core.continuity.subject import SubjectInput
    from nana_core.presence.contracts import Cause, RuntimeEvent, ScheduleSpec, SECOND

    def meaning(_):
        return {'communication_proposal': {'approach':'LISTEN','detail':'BRIEF','follow_up':'NONE',
                                           'strategy_duration_seconds':600}}

    with counterpart() as (url, platform):
        home = tmp_path/'home'
        channel = initialize_channel(home, url)
        clock = VirtualClock()
        with relay(home,'CHAT',meaning_builder=meaning,context_limit=32768) as (router,requests), \
                LifeApplication(home,clock=clock,router=router) as app:
            app.pause()
            flow = equip(app,channel,url)
            turn = app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                thread_id='qq.private.43',text='SYNTHETIC contact before method review',privacy_class='PROJECT',
                origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
            runtime = app.runtime
            service = LanguageService(runtime.store,runtime.authority)
            scope = {'scope':'project-work','entity_id':'project-user'}

            def opinion(label):
                sample = LanguageSample(sample_id=label,review_target=turn['exchange_record_id'],mode='CASUAL',
                    context='SYNTHETIC same opinion as the earlier report',candidate_response=turn['text'],
                    human_judgment='REJECTED',reason_tags=('TOO_FORMAL',),exact_feedback='SYNTHETIC use ordinary chat',
                    provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us())
                rid = service.record(sample,**scope,privacy='PROJECT',authority=runtime.authority,
                    exchange_record_id=turn['exchange_record_id'])
                return rid, service.experience(rid,runtime.authority)

            project = {'privacy_classes':('PROJECT',), **scope}

            def schedule(view, experience):
                now = clock.utc_now_us()
                inp = SubjectInput(source_key='synthetic.feedback-schedule',kind='WAKE',origin='SELF_WAKE',
                    **scope,observed_at_us=now,task_class='private.feedback.review',reflection_experience_id=experience,
                    source_memory_ids=view['memory_ids'])
                runtime.scheduler.add(ScheduleSpec(dedupe_key=view['key'],kind='CONDITION',due_at_us=now,
                    event=RuntimeEvent(event_type='REFLECTION_EVENT',trigger='REFLECTION_TRIGGER',input=inp,
                        causes=(Cause(kind='EXPERIENCE',reference_id=experience),),due_at_us=now)))

            before, original_experience = opinion('before-delivery')
            original = feedback_continuation(runtime.store,original_experience,**project)
            assert original and 'delivery_attribution' not in service.records.read(before)['payload']
            if first_offer == 'local-opinion':
                schedule(original, original_experience)
            clock.advance(SECOND)
            assert flow._reply(turn,'1')['delivery']=='SUCCEEDED'
            verified, subsequent = opinion('after-delivery')
            actual = feedback_continuation(runtime.store,subsequent,**project)
            assert actual and service.records.read(verified)['payload']['delivery_attribution']['human_read_proven'] is False
            assert (actual['key'] != original['key']) is (first_offer == 'local-opinion')
            assert feedback_continuation(runtime.store,original_experience,**project) is None
            if first_offer == 'confirmed-opinion':
                schedule(actual, subsequent)
            clock.advance(SECOND)
            _, same_experience = opinion('alias-after-delivery')
            duplicate = feedback_continuation(runtime.store,same_experience,**project)
            assert duplicate and duplicate['key']==actual['key']
            opportunities = runtime.subject.background_opportunities(entity_id=scope['entity_id'],
                now_us=clock.utc_now_us(),quiet_since_us=clock.utc_now_us()-2*SECOND,quiet_window_us=SECOND)
            expected_keys = {actual['key']} if first_offer == 'local-opinion' else set()
            assert {item.key for item in opportunities if item.task_class == 'private.feedback.review'} == expected_keys
            assert len(platform['sent'])==1 and len(requests)==2


@pytest.mark.parametrize('failure', ['lost_ack', 'wrong_peer'])
def test_unconfirmed_retained_reply_does_not_gain_delivery_attribution(tmp_path, failure):
    from nana_core.life.conversation import history
    from nana_core.continuity.lived_language import LanguageService, LanguageSample
    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=initialize_channel(home,url)
        with relay(home,'CHAT') as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
            app.pause();flow=equip(app,channel,url)
            turn=app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                thread_id='qq.private.43',text='SYNTHETIC retained pending reply',privacy_class='PROJECT',
                origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
            if failure=='lost_ack':platform['lose_ack']=True
            else:platform['read_peer']='44'
            result=flow._reply(turn,'1')
            assert result['delivery']==('UNKNOWN' if failure=='lost_ack' else 'FAILED_EFFECT')
            io=len(platform['calls'])
            assert history(app,privacy=('PROJECT',))['items'][-1].get('reply_delivery') is None
            language=LanguageService(app.runtime.store,app.runtime.authority)
            sample=LanguageSample(sample_id='local-review',review_target=turn['exchange_record_id'],mode='CASUAL',
                context='SYNTHETIC opinion about generated wording only',candidate_response=turn['text'],
                human_judgment='PARTIAL',provenance='USER_PROVIDED_REVIEW',observed_at_us=app.runtime.clock.utc_now_us())
            rid=language.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
            assert 'delivery_attribution' not in language.records.read(rid)['payload']
            assert len(platform['calls'])==io and len(platform['sent'])==1 and len(requests)==2


@pytest.mark.parametrize('foreign_review_count', [0, 256], ids=['recipient', 'crowded-recipient'])
def test_memory_use_opinion_on_unconfirmed_platform_reply_stays_with_its_recipient(tmp_path, foreign_review_count):
    import json
    from nana_core.continuity.lived_language import LanguageSample, LanguageService, MemoryUseFeedback
    from nana_core.life.memory_notes import save
    from nana_core.presence.contracts import SECOND

    def wording(request):
        blocks = json.loads(request['context_json'])['blocks']
        items = [item for block in blocks if block['kind']=='MEMORY_USE_GUIDANCE'
                 for item in json.loads(block['data_json'])['memory_use_guidance']]
        return 'SYNTHETIC silent reference' if any(item['requested_mode']=='IMPLICIT_REFERENCE' for item in items) else 'SYNTHETIC baseline'

    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=note_channels(home,url);clock=VirtualClock()
        with relay(home,'CHAT',renderer=wording,recall_query_terms=('ORCHID',),context_limit=32768) as (router,requests):
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();flow=equip(app,channel,url)
                mid=save(app,text='SYNTHETIC ORCHID meeting Friday',privacy='PROJECT',request_id='recipient-note')['memory_id']
                turn=retained_note_turn(app,platform,url,1,'43',flow)
                platform['lose_ack']=True
                assert flow._reply(turn,'1')['delivery']=='UNKNOWN'
                language=LanguageService(app.runtime.store,app.runtime.authority)
                sample=LanguageSample(sample_id='unconfirmed-recipient-opinion',review_target=turn['exchange_record_id'],
                    mode='CASUAL',context='SYNTHETIC own platform context',candidate_response=turn['text'],
                    human_judgment='PARTIAL',provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us(),
                    memory_use=MemoryUseFeedback(memory_id=mid,mode='IMPLICIT_REFERENCE'))
                review=language.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                    authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
                assert 'delivery_attribution' not in language.records.read(review)['payload']
                if foreign_review_count:
                    other=retained_note_turn(app,platform,url,99,'44')
                    for index in range(foreign_review_count):
                        wrong_receiver=sample.model_copy(update={'sample_id':f'foreign-use-{index}',
                            'review_target':other['exchange_record_id'],'candidate_response':other['text'],
                            'memory_use':MemoryUseFeedback(memory_id=mid,mode='EXPLICIT_RECALL')})
                        language.record(wrong_receiver,scope='project-work',entity_id='project-user',privacy='PROJECT',
                            authority=app.runtime.authority,exchange_record_id=other['exchange_record_id'])
                identity=app.runtime.identity_id
            clock.advance(2*SECOND)
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();assert app.runtime.identity_id==identity
                foreign=app.chat('SYNTHETIC ORCHID question on a different surface',topic='later',
                    privacy='PROJECT',message_id='local-other-audience')
                assert foreign['text']=='SYNTHETIC baseline'
                matching=retained_note_turn(app,platform,url,2,'43',topic='later')
                assert matching['text']=='SYNTHETIC silent reference'
                assert len(platform['sent'])==1 and len(requests)==(8 if foreign_review_count else 6)


@pytest.mark.parametrize('same_recipient', [True, False], ids=['transfer','split-evidence'])
def test_expression_reviews_qualify_and_transfer_only_for_their_recipient(tmp_path, same_recipient):
    import json
    from nana_core.continuity.learning import ExperienceService
    from nana_core.continuity.lived_language import LanguageSample, LanguageService
    from nana_core.presence.contracts import SECOND

    def wording(request):
        blocks=json.loads(request['context_json'])['blocks']
        if any(block['kind']=='LIVED_LANGUAGE' for block in blocks):return 'SYNTHETIC concise'
        return 'SYNTHETIC baseline'

    def receive(app, identifier, peer, topic, *, retain=False):
        return app.surfaces.receive(SurfaceObservation(binding_id='qq.primary',event_id=f'qq:{identifier}',
            thread_id=f'qq.private.{peer}',topic=topic,text=f'SYNTHETIC topic {topic}',privacy_class='PROJECT',
            origin='SYNTHETIC_LOOPBACK',retain_shared_life=retain))

    with counterpart() as (url,platform):
        home=tmp_path/'home';initialize_channel(home,url);clock=VirtualClock()
        with relay(home,'CHAT',renderer=wording,context_limit=32768) as (router,requests):
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();r=app.runtime;identity=r.identity_id
                service=LanguageService(r.store,r.authority)
                supporting_reviews=[]
                for i,peer in enumerate(('43','43' if same_recipient else '44'),1):
                    turn=receive(app,i,peer,f'independent-{i}',retain=True)
                    sample=LanguageSample(sample_id=f'expression-bound-{i}',review_target=turn['exchange_record_id'],
                        mode='CASUAL',context='SYNTHETIC a recipient-specific preference',candidate_response=turn['text'],
                        human_judgment='REJECTED',reason_tags=('TOO_VERBOSE',),exact_feedback='SYNTHETIC_AUDIENCE_CANARY',
                        provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us())
                    rid=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                        authority=r.authority,exchange_record_id=turn['exchange_record_id'])
                    eid=service.experience(rid,r.authority)
                    supporting_reviews.append(rid)
                experience=ExperienceService(r.store,r.authority)
                lesson=experience.derive_lesson(eid)
                checks=experience.test_lesson(lesson)
                assert all(checks.values()) is same_recipient
                if not same_recipient:
                    assert r.store.one('lessons',lesson)['state']=='REJECTED'
                    return
                experience.activate(lesson,r.authority)
            clock.advance(2*SECOND)
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();assert app.runtime.identity_id==identity
                local=app.chat('SYNTHETIC local independent topic',topic='unseen-local',privacy='PROJECT',message_id='unseen-local')
                assert local['text']=='SYNTHETIC baseline'
                assert all('SYNTHETIC_AUDIENCE_CANARY' not in req['context_json'] for req in requests[-2:])
                foreign=receive(app,3,'44','unseen-other')
                assert foreign['text']=='SYNTHETIC baseline'
                assert all('SYNTHETIC_AUDIENCE_CANARY' not in req['context_json'] for req in requests[-2:])
                matched=receive(app,4,'43','unseen-match',retain=True)
                assert matched['text']=='SYNTHETIC concise'
                r=app.runtime;service=LanguageService(r.store,r.authority)
                counter=LanguageSample(sample_id='expression-bound-counter',review_target=matched['exchange_record_id'],
                    mode='CASUAL',context='SYNTHETIC an independent counterexample',candidate_response=matched['text'],
                    human_judgment='REJECTED',reason_tags=('TOO_TERSE',),provenance='USER_PROVIDED_REVIEW',
                    observed_at_us=clock.utc_now_us())
                counter_id=service.record(counter,scope='project-work',entity_id='project-user',privacy='PROJECT',
                    authority=r.authority,exchange_record_id=matched['exchange_record_id'])
                assert receive(app,5,'43','unseen-counter')['text']=='SYNTHETIC baseline'

                def withdraw_review(record_id):
                    sample_id=service.records.read(record_id)['payload']['sample']['sample_id']
                    opinion = next(mid for mid in service.records.support(record_id)
                        if service.records.memory.read(mid)['source_provenance']['source_reference'] == sample_id)
                    app.forget(opinion)
                    assert not service.records.current_support(record_id)

                withdraw_review(counter_id)
                assert receive(app,6,'43','after-counter-withdrawal')['text']=='SYNTHETIC concise'
                withdraw_review(supporting_reviews[0])
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();assert app.runtime.identity_id==identity
                assert receive(app,7,'43','after-support-withdrawal')['text']=='SYNTHETIC baseline'
                assert len(requests)==16 and not platform['sent']


def test_reply_readback_is_not_retroactively_attributed_to_an_earlier_review(tmp_path):
    from nana_core.continuity.lived_language import LanguageService, LanguageSample
    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=initialize_channel(home,url);clock=VirtualClock()
        with relay(home,'CHAT') as (router,_), LifeApplication(home,clock=clock,router=router) as app:
            app.pause();flow=equip(app,channel,url)
            turn=app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                thread_id='qq.private.43',text='SYNTHETIC review before actual fixture send',privacy_class='PROJECT',
                origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
            before=clock.utc_now_us();clock.advance(10)
            assert flow._reply(turn,'1')['delivery']=='SUCCEEDED'
            language=LanguageService(app.runtime.store,app.runtime.authority)
            sample=LanguageSample(sample_id='earlier-review',review_target=turn['exchange_record_id'],mode='CASUAL',
                context='SYNTHETIC earlier local opinion',candidate_response=turn['text'],human_judgment='PARTIAL',
                provenance='USER_PROVIDED_REVIEW',observed_at_us=before)
            rid=language.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
            assert 'delivery_attribution' not in language.records.read(rid)['payload']


def test_reply_readback_provenance_survives_restart_without_network_or_human_read_claim(tmp_path):
    from nana_core.life.conversation import history
    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=initialize_channel(home,url);clock=VirtualClock()
        with relay(home,'CHAT') as (router,requests):
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();flow=equip(app,channel,url)
                turn=app.surfaces.receive(SurfaceObservation(binding_id=channel.binding_id,event_id='qq:1',
                    thread_id='qq.private.43',text='SYNTHETIC retained reply',privacy_class='PROJECT',
                    origin='SYNTHETIC_LOOPBACK',retain_shared_life=True),reply_target=flow.target)
                assert flow._reply(turn,'1')['delivery']=='SUCCEEDED'
                proof=history(app,privacy=('PROJECT',))['items'][-1]['reply_delivery']
                assert proof['recipient_context']=={'platform':'qq.onebot','binding_id':'qq.primary','conversation_id':'qq.private.43'}
                identity=app.runtime.identity_id;io=len(platform['calls'])
            with LifeApplication(home,clock=clock) as app:
                app.pause()
                assert app.runtime.identity_id==identity
                restored=history(app,privacy=('PROJECT',))['items'][-1]['reply_delivery']
                assert restored==proof and restored['human_read_proven'] is False
                assert restored['origin']=='SYNTHETIC_LOOPBACK' and restored['memory_use_verified'] is False
                assert len(platform['calls'])==io and len(requests)==2


@pytest.mark.parametrize('preexisting_retained_turns', [0, 1])
def test_delivered_memory_feedback_changes_later_render_only_in_its_recipient_context(tmp_path,preexisting_retained_turns):
    import json
    from nana_core.life.memory_notes import save
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.lived_language import LanguageService, LanguageSample, MemoryUseFeedback
    def render(request):
        blocks=json.loads(request['context_json'])['blocks']
        guidance=next((json.loads(b['data_json'])['memory_use_guidance'] for b in blocks
            if b['kind']=='MEMORY_USE_GUIDANCE'),())
        return 'SYNTHETIC '+(guidance[0]['requested_mode'] if guidance else 'BASELINE')
    with counterpart() as (url,platform):
        home=tmp_path/'home';channel=note_channels(home,url);clock=VirtualClock()
        with relay(home,'CHAT',recall_query_terms=('ORCHID',),renderer=render) as (router,requests):
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();flow=equip(app,channel,url)
                for index in range(preexisting_retained_turns):
                    app.chat('SYNTHETIC earlier unrelated conversation '+str(index),privacy='PROJECT',
                        retain_shared_life=True,message_id='earlier-'+str(index))
                mid=save(app,text='SYNTHETIC ORCHID Friday',privacy='PROJECT',request_id='recipient-note')['memory_id']
                fact=MemoryService(app.runtime.store).read(mid)
                turn=retained_note_turn(app,platform,url,1,'43',flow)
                assert turn['text']=='SYNTHETIC BASELINE'
                assert flow._reply(turn,'1')['delivery']=='SUCCEEDED'
                service=LanguageService(app.runtime.store,app.runtime.authority)
                sample=LanguageSample(sample_id='recipient-review',review_target=turn['exchange_record_id'],mode='CASUAL',
                    context='SYNTHETIC explicit fixture review',candidate_response=turn['text'],human_judgment='PARTIAL',
                    provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us(),
                    memory_use=MemoryUseFeedback(memory_id=mid,mode='NATURAL_REFERENCE'))
                review_id=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                    authority=app.runtime.authority,exchange_record_id=turn['exchange_record_id'])
                io=len(platform['calls']);identity=app.runtime.identity_id
            with LifeApplication(home,clock=clock,router=router) as app:
                app.pause();assert app.runtime.identity_id==identity
                for sequence,thread,expected in ((2,'qq.private.43','NATURAL_REFERENCE'),(3,'qq.private.44','BASELINE')):
                    later=retained_note_turn(app,platform,url,sequence,thread.split('.')[-1])
                    assert later['text']=='SYNTHETIC '+expected,later
                    assert mid in requests[-1]['source_context_refs']
                    assert requests[-1]['role_input']['dialogue']['recipient_context']['conversation_id']==thread
                assert len(requests)==6+2*preexisting_retained_turns and len(platform['sent'])==1
                assert [path for path,_ in platform['calls'][io:]] == ['/get_login_info','/get_msg'] * 2
                assert MemoryService(app.runtime.store).read(mid)==fact
                app.forget(mid)
                assert not LanguageService(app.runtime.store,app.runtime.authority).records.current_support(review_id)


def test_owner_media_cache_binding_is_volatile_and_account_isolated(tmp_path, monkeypatch):
    from nana_core.nanalink.media import MediaCache
    from nana_core.life import platform_runtime
    with counterpart() as (url, _):
        home = tmp_path / 'home'
        channel = initialize_channel(home, url)
        with LifeApplication(home, clock=VirtualClock()) as app:
            app.pause()
            app.config = app.config.model_copy(update={'qq_channels': (channel,)})
            cache = MediaCache(tmp_path / 'cache', source_current=lambda _: True)
            seen = []
            class Flow:
                def __init__(self, app, channel, transport, *, media_cache=None):
                    seen.append(media_cache)
                def receive(self, message_id, *, retain_shared_life):
                    assert retain_shared_life is False
                    return {'delivery': 'NOT_SENT'}
            monkeypatch.setattr(platform_runtime, 'QQReplyWorkflow', Flow)
            app.platforms.qq('primary', '1')
            app.platforms.bind_qq_media_cache('primary', cache)
            app.platforms.qq('primary', '1')
            other = channel.model_copy(update={'channel_id': 'secondary', 'account_id': '44'})
            app.config = app.config.model_copy(update={'qq_channels': (channel, other)})
            with pytest.raises(CoreError, match='QQ_MEDIA_ACCOUNT_ISOLATION_REQUIRED'):
                app.platforms.bind_qq_media_cache('secondary', cache)
            changed = channel.model_copy(update={'account_id': '99'})
            app.config = app.config.model_copy(update={'qq_channels': (changed,)})
            app.platforms.qq('primary', '1')
            assert seen == [None, cache, None]
            with pytest.raises(CoreError, match='QQ_MEDIA_ACCOUNT_ISOLATION_REQUIRED'):
                app.platforms.bind_qq_media_cache('primary', cache)
            with pytest.raises(CoreError, match='QQ_CHANNEL_UNBOUND'):
                app.platforms.bind_qq_media_cache('unknown', cache)
            cache.close()


def test_owner_caches_only_exact_current_original_image(tmp_path):
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.world_loop.perception import PerceptionService, PublicMediaSource
    from nana_core.nanalink.media import MediaCache
    from nana_core.nanalink.media_candidates import candidate, resolve_image
    from tests.person_self.test_nanalink_media_choice import picture
    from tests.world_loop.helpers import providers
    with counterpart() as (url, _):
        home = tmp_path / 'home'
        channel = initialize_channel(home, url)
        with LifeApplication(home, clock=VirtualClock()) as app:
            app.pause()
            app.config = app.config.model_copy(update={'qq_channels': (channel,)})
            r = app.runtime
            now = r.clock.utc_now_us()
            source = PublicMediaSource(source_id='owned-original', modality='IMAGE', origin='SYNTHETIC',
                                       event_time_us=now, observed_time_us=now)
            data = picture()
            mid, _ = PerceptionService(r.store, providers(), app.policy).ingest(
                data, source, entity_id='project-user', scope='project-work')
            cache = MediaCache(tmp_path/'image-cache', source_current=lambda _: True)
            with pytest.raises(CoreError, match='QQ_MEDIA_CACHE_UNBOUND'):
                app.platforms.cache_qq_observed_image('primary', mid, data)
            app.platforms.bind_qq_media_cache('primary', cache)
            MemoryService(r.store).entity('other-person', 'PERSON')
            other_source = source.model_copy(update={'source_id': 'other-person-picture'})
            other_mid, _ = PerceptionService(r.store, providers(), app.policy).ingest(
                data, other_source, entity_id='other-person', scope='project-work')
            with pytest.raises(CoreError, match='QQ_MEDIA_ORIGINAL_SOURCE_REQUIRED'):
                app.platforms.cache_qq_observed_image('primary', other_mid, data)
            with pytest.raises(CoreError, match='QQ_MEDIA_SOURCE_BYTES_MISMATCH'):
                app.platforms.cache_qq_observed_image('primary', mid, b'wrong')
            result = app.platforms.cache_qq_observed_image('primary', mid, data)
            assert result['execution_authority'] is False and result['bytes_cached'] == len(data)
            selected = candidate(MemoryService(r.store).read(mid))
            assert resolve_image(r.store, cache, selected) == data
            MemoryService(r.store, r.authority).forget(mid, r.authority)
            with pytest.raises(CoreError):
                app.platforms.cache_qq_observed_image('primary', mid, data)
            assert not r.store.all('actions') and not r.store.all('grants')
            cache.close()


def test_actual_qq_ingress_can_use_light_cognition_without_selecting_image(tmp_path):
    import json
    from nana_core.continuity.world_loop.perception import PerceptionService, PublicMediaSource
    from nana_core.nanalink.media import MediaCache
    from tests.person_self.test_nanalink_media_choice import picture
    from tests.world_loop.helpers import providers

    def choose(request):
        context = json.loads(request['context_json'])
        identity = context['manifest']
        candidates = [json.loads(b['data_json'])['candidates'][0] for b in context['blocks'] if b['kind'] == 'MEDIA_CANDIDATES']
        assert candidates
        item = candidates[0]
        return {'interpretation': 'SYNTHETIC optional picture', 'subject_cognition': {
            'identity_id': identity['identity_id'], 'identity_revision': identity['identity_revision'],
            'interpretation': 'SYNTHETIC consider sharing', 'proposed_operations': ['DRAFT'],
            'memory_refs': [item['source_memory_id']], 'selected_media': item}}

    with counterpart() as (url, platform):
        home = tmp_path/'home'
        channel = initialize_channel(home, url)
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1, "qq_channels": (channel,)}),
                      expected_revision=cfg.revision)
        with relay(home, 'CHAT', context_limit=32768, subject_builder=choose) as (router, requests), \
                LifeApplication(home, clock=VirtualClock(), router=router) as app:
            app.pause()
            r = app.runtime
            now = r.clock.utc_now_us()
            source = PublicMediaSource(source_id='prior-picture', modality='IMAGE', origin='SYNTHETIC',
                                       event_time_us=now, observed_time_us=now)
            data = picture()
            mid, _ = PerceptionService(r.store, providers(), app.policy).ingest(
                data, source, entity_id='project-user', scope='project-work')
            cache = MediaCache(tmp_path/'prior-cache', source_current=lambda _: True)
            app.platforms.bind_qq_media_cache('primary', cache)
            app.platforms.cache_qq_observed_image('primary', mid, data)
            app.bind_provider_cognition()
            flow = equip(app, channel, url)
            flow.port.media_cache = cache
            result = flow.receive('1')
            assert result['delivery'] == 'SUCCEEDED' and result['external_delivery']
            assert len(platform['sent']) == 1 and len(platform['sent'][0]['message']) == 1
            assert [request['cognitive_role'] for request in requests] == ['INTERPRET', 'SOCIAL']
            assert flow.receive('1')['delivery'] == 'SUCCEEDED' and len(platform['sent']) == 1
            cache.close()


def test_owner_managed_media_cache_closes_with_application(tmp_path):
    from pathlib import Path
    with counterpart() as (url, _):
        home = tmp_path/'home'
        channel = initialize_channel(home, url)
        with LifeApplication(home, clock=VirtualClock()) as app:
            app.pause()
            app.config = app.config.model_copy(update={'qq_channels': (channel,)})
            assert app.platforms.open_qq_media_cache('primary') == {'state':'CACHE_BOUND_NO_AUTHORITY','persistent':False}
            cache, directory = app.platforms._owned_qq_media_caches['primary']
            path = Path(directory.name)
            assert path.is_dir() and cache.total == 0
            with pytest.raises(CoreError, match='QQ_MEDIA_CACHE_ALREADY_BOUND'):
                app.platforms.open_qq_media_cache('primary')
            app.platforms.bind_qq_media_cache('primary', None)
            assert not path.exists()
            app.platforms.open_qq_media_cache('primary')
            _, directory = app.platforms._owned_qq_media_caches['primary']
            path = Path(directory.name)
            assert path.is_dir()
            assert not app.runtime.store.all('actions') and not app.runtime.store.all('grants')
        assert not path.exists()


@pytest.mark.parametrize("separator,labels,aliases", [
    ("是", "是是是", None), ("：", "：：：", None), ("是", "：是：", None), ("是", "：是是", None),
    ("是", "是是是", "both"), ("是", "是是是", "partial"), ("是", "是是是", "intact"),
    ("口语", "是是是", None), ("部分口语", "是是是", None), ("末条人名", "是是是", None),
    ("单人提示", "是是是", None), ("是", "是是是", "single"), ("是", "是是是", "unconfirmed"),
    ("双人提示", "是是是", None), ("无检索词", "是是是", "single"), ("三句人名", "是是是", None),
    ("职责后置", "是是是", None), ("后置单人", "是是是", None), ("扩充分工", "是是是", None),
    ("分工换问", "是是是", None), ("后置换问", "是是是", None), ("后置改片", "是是是", None),
    ("姓名在前", "是是是", None), ("职务换位", "是是是", None), ("仅单面", "是是是", None),
    ("职责转述", "是是是", None), ("全组转述", "是是是", None), ("留存改片", "是是是", None),
    ("同问转述", "是是是", None), ("日期改片", "是是是", None), ("分句改片", "是是是", None),
    ("连续改片", "是是是", None), ("独立问句", "是是是", None), ("先提问", "是是是", None),
    ("单次换序", "是是是", None), ("换人", "是是是", None), ("近名", "是是是", None), ("近名短提示", "是是是", None), ("先问改片", "是是是", None), ("留存先问改片", "是是是", None),
], ids=["spoken", "colon", "two-styles", "unchecked-style", "aliases", "unchecked-alias", "intact", "phrases", "partial-phrases", "final-person", "person-only", "single-alias", "unconfirmed-alias", "two-people", "no-terms", "three-clauses", "role-suffix", "suffix-hint", "full-crew", "rephrased-crew", "rephrased-pair", "retitled-pair", "names-first", "role-direction", "one-direction", "role-retold", "crew-retold", "retained-revision", "shared-ending", "dated-revision", "sentence-revision", "successive-revisions", "question-message", "opening-question", "single-rotation", "role-revision", "nested-names", "nested-short", "opening-revision", "retained-opening-revision"])
def test_private_qq_correction_teaches_explicit_labels_to_space(tmp_path, monkeypatch, separator, labels, aliases):
    from nana_core.life import platform_runtime
    from nana_core.life.control import dispatch
    from nana_core.life.memory_notes import save
    from nana_core.storage import digest
    from tests.independent_life.test_note_recall import render_from_supplied_sources, supplied_notes
    from tests.independent_life.test_retrieval_growth import advance

    one_direction = separator == '仅单面'
    directions = one_direction or separator == '职务换位'
    names_first = directions or separator == '姓名在前'
    shared_ending = separator == '同问转述'
    retold = shared_ending or separator in ('职责转述', '全组转述')
    successive = separator == '连续改片'
    question_message = separator == '独立问句'
    separate_question = successive or question_message or separator == '分句改片'
    dated_edit = separator in ('日期改片', '分句改片')
    retained_edit = successive or question_message or dated_edit or separator == '留存改片'
    retitled = retained_edit or separator == '后置改片'
    rephrased = retold or retitled or separator in ('分工换问', '后置换问')
    crew = separator in ('分工换问', '扩充分工', '全组转述')
    retained_opening = separator == '留存先问改片'
    opening_edit = retained_opening or separator == '先问改片'
    opening = opening_edit or separator == '先提问'
    role_edit = separator == '换人'
    short_hint = separator == '近名短提示'
    nested = short_hint or separator == '近名'
    rotation = nested or role_edit or separator == '单次换序'
    suffix_hint = rotation or opening or crew or rephrased or names_first or separator == '后置单人'
    suffixes = suffix_hint or separator == '职责后置'
    no_terms = separator in ('职责后置', '无检索词')
    if no_terms or suffix_hint:
        separator = '是'
    partial = separator == '部分口语'
    two_people = separator == '双人提示'
    three_clauses = separator == '三句人名'
    person_only = three_clauses or separator in ('单人提示', '双人提示')
    final_person = separator == '末条人名' or person_only
    phrases = partial or final_person or separator == '口语'
    if phrases:
        separator = '是'

    assignments = {'海棠':('溪流','碧水'), '海风':('田野','阿泽'), '立春':('远山','云层'),
                   '星夜':('小夏','若水'), '银河':('青山','薄雾')}

    def note(text):
        if nested:
            return (text.replace('霜叶', '林青山').replace('秋林', '林夏雨')
                    .replace('蓝天', '白芷云').replace('飞鸟', '山川雪'))
        if crew:
            sound, light = assignments[text.splitlines()[0].split('·')[1]]
            return text + f'\n录音：{sound}\n照明：{light}'
        return text

    def wording(text):
        if nested:
            text = note(text)
        if crew:
            film = next(title for title in assignments if title in text)
            sound, light = assignments[film]
            extra = [f'收声交给{sound}', f'{light}打光']
            parts = text.split('，')
            index = tuple(assignments).index(film) % 4
            parts[index:index] = extra[::-1] if index % 2 else extra
            text = '，'.join(parts)
        if suffixes:
            import re
            text = re.sub('剧目是([^，]+)', r'放映《\1》', text)
            if retold and ('海风' in text or '立春' in text or '场记是飞鸟' in text):
                if shared_ending:
                    return text.replace('场记是', '打板人是').replace('司机是', '方向盘交给')
                text = re.sub('([^，]+)打光', r'照明由\1负责', text)
                return text.replace('收声交给', '录音是').replace('哪里集合？', '碰头地点呢？')
            if directions and ('海风' in text or ('立春' in text and not one_direction) or '场记是飞鸟' in text):
                return text
            text = re.sub('司机是([^，]+)', r'\1当司机' if names_first else r'\1开车', text)
            text = re.sub('场记是([^，]+)', r'\1当场记' if names_first else r'\1记板', text)
            if opening:
                body, _, question = text.rpartition('，')
                if '海风' in body or '立春' in body:
                    return '碰头地点呢？' + body
                return question + body
            if retold:
                return text
            if rephrased:
                if separate_question:
                    text = text.replace('，哪里集合？', '。哪里集合？')
                if '海棠' in text or '星夜' in text:
                    return text.replace('，', '；')
                return text.replace('哪里集合？', '碰头地点呢？')
            return text
        if three_clauses:
            text = text.replace('，哪里集合', '时哪里集合')
        if phrases:
            return text.replace('场记是', '记板的叫').replace('司机是', '开车的叫').replace('剧目是', '放映')
        return text

    def interpret(request):
        dialogue = request['role_input']['dialogue']
        if suffix_hint:
            if role_edit and dialogue['text'].startswith(('说错了', '更正一下')):
                stale = '晨光' if dialogue['text'].startswith('说错了') else '飞鸟'
                return {'recall_saved_note': True, 'recall_query_terms': [stale]}
            final_edit = (retained_edit or retained_opening) and dialogue['text'].startswith('更正一下')
            if (retitled or retained_opening) and (final_edit or '银河漫游' in dialogue['text'] or any(
                    '银河漫游' in t['text'] for t in dialogue.get('recent_turns', ())
                    if t['message_memory_id'] in dialogue.get('unanswered_memory_ids', ()))):
                return {'recall_saved_note': True, 'recall_query_terms': ['银河漫游']}
            if nested:
                hint = '林青山' if '海棠' in dialogue['text'] else '山川雪'
                return {'recall_saved_note': True, 'recall_query_terms': [hint[:2] if short_hint else hint]}
            hint = '林青' if '海棠' in dialogue['text'] else '山川'
            return {'recall_saved_note': True, 'recall_query_terms': [hint]}
        if no_terms:
            return {'recall_saved_note': True}
        pending = dialogue.get('unanswered_memory_ids', ())
        parts = [t['text'] for t in dialogue.get('recent_turns', ()) if t['message_memory_id'] in pending]
        parts.append(dialogue['text'])
        terms = ['银河','山川','飞鸟'] if any('银河' in p for p in parts) else ['霜叶','林青','海棠']
        if phrases:
            terms = ['银河'] if '银河' in terms else ['立春'] if '立春' in parts[-1] else ['海棠']
            if three_clauses and terms == ['海棠']:
                terms = ['林青']
            elif two_people and terms != ['海棠']:
                terms = ['山川', '飞鸟'] if terms == ['银河'] else ['白芷', '蓝天']
            elif person_only and terms != ['海棠']:
                terms = ['山川'] if terms == ['银河'] else ['蓝天']
            elif final_person and pending and '叫' in parts[-1]:
                terms = [parts[-1].split('叫')[-1].split('，')[0]]
            if partial and terms != ['海棠']:
                terms.append('山川' if terms == ['银河'] else '蓝天')
        elif separator == '：' or labels == '：是：' or aliases:
            terms = terms[:1]  # Including the original QQ miss.
        elif '立春' in parts[-1]:
            terms = ['立春']
        return {'recall_saved_note':True, 'recall_query_terms':terms}

    def rename(text):
        return text.replace('场记', '记录员').replace('剧目', '片名').replace('司机', '驾驶员')

    question = ('剧目是银河，司机是飞鸟，场记是山川，哪里集合？' if final_person
                else '司机是飞鸟，场记是山川，剧目是银河，哪里集合？')

    def ask(key, text=question):
        text = wording(text)
        if aliases == 'intact':
            if key == 'swapped':
                text = rename(text)
        elif aliases:
            text = text.replace('场记', '记录员')
        if separator == "是" and key != 'only' and not (person_only and key == 'swapped'):
            parts = text.replace('是', labels[0] if key == 'swapped' else separator).split("，", 2)
            if key == 'broken':
                parts = [parts[0][:-1], parts[0][-1] + '，' + parts[1], parts[2]]
            if retitled and key in ('before', 'after', 'refuted', 'aside'):
                parts = ['飞鸟开车，山川记板', '放映《银河漫游》', '更正一下，改成《银河》', '碰头地点呢？']
                if question_message:
                    if key == 'aside':
                        # An extra clause cannot be elided as a boundary.
                        parts[-1] = '另说一件事。碰头地点呢？'
                elif successive or dated_edit or (key == 'after') == retained_edit:
                    mark = '。另说一件事。' if key == 'aside' and not successive else '。' if separate_question else '，'
                    parts[2:] = [mark.join(parts[2:])]
                if successive:
                    parts.insert(2, '说错了，是《海市蜃楼》' + ('或《星夜》' if key == 'aside' else ''))
                if dated_edit:
                    parts.insert(0, '今天记下的' if key == 'before' else '昨天记下的')
            if opening and key == 'swapped':
                head, mark, rest = parts[0].partition('？')
                parts[:1] = [head + mark, rest]
            if person_only and key != 'broken':
                parts[2:] = parts[2].split('，')
            if (no_terms or three_clauses or suffix_hint) and key in ('after', 'broken') and not retitled:
                parts.insert(0, '昨天记下的')
            if opening_edit and key in ('before', 'after', 'refuted'):
                parts = ['哪里集合？', '飞鸟开车，山川记板', '放映《银河漫游》', '更正一下，改成《银河》']
            if labels == '：是：':
                # A pasted clause keeps its punctuation. The final question
                # arrives alone, without any of the three search values.
                parts[1] = '，' + parts[1]
                parts[2:] = parts[2].split('，')
            if role_edit and key in ('before', 'after', 'again', 'aside', 'refuted'):
                parts = ['晨光开车，山川记板，放映《银河》，哪里集合？',
                         '说错了，飞鸟开车' if key != 'aside' else '说错了，飞鸟带队']
            keep = (retained_edit or retained_opening or role_edit) and key == 'after'
            seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(binding_id="test.space",
                event_id=f"{key}-{i}", text=part, retain_shared_life=keep) for i, part in enumerate(parts)))
            assert seq["coalesced"] != keep and not seq["delivered"]
            if keep:
                rows = seq['results']
                assert all(row['respond_to_memory_ids'] == [row['message_memory_id']] for row in rows)
                assert len({row['exchange_record_id'] for row in rows}) == len(parts)
                assert rows[-1]['recall_basis'] == 'LEARNED_METHOD' and 'recall_review' not in rows[-1]
                assert '西门' not in str(calls[-8:])
            return seq["results"][-1]
        return app.surfaces.receive(SurfaceObservation(binding_id='test.space', event_id=key,
                                                       text=text.replace('是', separator)))

    home = tmp_path / 'home'
    clock = VirtualClock()
    with counterpart() as (url, platform):
        note_channels(home, url)
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                      'surface_bindings':(*cfg.surface_bindings, space),
                      **({'provider_calls_per_hour':32, 'per_provider_calls_per_day':32,
                          'provider_calls_per_day':32} if retained_opening or role_edit else {})}), expected_revision=cfg.revision)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        platform['messages'][22] = {'message_id':22, 'message_type':'private', 'time':22,
            'sender':{'user_id':'44'}, 'message':wording('剧目是海棠，场记是林青，司机是霜叶，哪里集合？').replace('是', separator)}
        with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                equip(app, app.config.qq_channels[1], url, with_grant=False)
                south = save(app, text=note('剧目·银河\n场记：山川\n司机：飞鸟\n南门'), privacy='PROJECT', request_id='one')
                north = save(app, text=note('剧目·银河\n场记：飞鸟\n司机：山川\n北门'), privacy='PROJECT', request_id='two')
                if role_edit:
                    save(app, text='剧目·银河\n场记：山川\n司机：晨光\n东门', privacy='PROJECT', request_id='east')
                if final_person or suffix_hint:
                    save(app, text='剧目·银河漫游\n场记：山川\n司机：飞鸟\n西门', privacy='PROJECT', request_id='third')
                assert ask('before')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                miss = dispatch(app, dict(operation='qq-private-project-message', channel_id='other',
                    message_id='22', retain_shared_life=True, configuration_revision=app.config.revision))
                assert miss['judgment'] == 'ASK'
                dispatch(app, dict(operation='memory-note', text=note('剧目·海棠\n场记：林青\n司机：霜叶\n后台'),
                    privacy='PROJECT', request_id='first', target_id=None, surface_binding_id='qq.primary',
                    request_digest=digest('first'), recall_exchange_id=miss['recall_exchange_id']))
                for i, (film, name, driver, cue) in enumerate((
                    ('海风','林夏','秋林','场记是林夏，司机是秋林，剧目是海风，哪里集合？'),
                    ('立春','白芷','蓝天','司机是蓝天，剧目是立春，场记是白芷，哪里集合？'),
                    ('星夜','云松','白雪','剧目是星夜，司机是白雪，场记是云松，哪里集合？'),
                )):
                    if rotation and i == 2:
                        break
                    if aliases in ('single', 'unconfirmed'):
                        if i == 0 or (i == 1 and aliases == 'single'):
                            cue = cue.replace('场记', '记录员')
                    elif aliases == 'intact':
                        if i != 1:
                            cue = rename(cue)
                    elif aliases:
                        # Two approved examples define the names. Both later
                        # checks mix them, with different unseen word orders.
                        if i == 0 or (i == 2 and aliases == 'both'):
                            cue = cue.replace('场记', '记录员').replace('剧目', '片名')
                        if i == 2 and aliases == 'partial':
                            cue = cue.replace('场记', '记录员')
                        if i != 2:
                            cue = cue.replace('司机', '驾驶员')
                    save(app, text=note(f'剧目·{film}\n场记：{name}\n司机：{driver}\n后台'), privacy='PROJECT',
                         request_id=f'label.{i}', request_digest=digest([cue, labels[i]]),
                         recall_cue=wording(cue).replace('是', labels[i]))
                app.pause(False)
                if not aliases:
                    app.runtime.work.note_retrieval_growth.slice('project-work')
                advance(app, steps=96 if aliases else 32)
            # Separate daily budgets across cold starts.
            clock.advance(86400 * 1_000_000)
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                if one_direction or labels == '：是是' or aliases in ('partial', 'unconfirmed'):
                    # Later checks never cover every alternate marker.
                    assert ask('after')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    return
                assert '南门' in ask('after')['text'] and '北门' not in str(calls[-1])
                assert '西门' not in str(calls[-1])
                if opening:
                    changed = question.replace('哪里集合？', '谁去接人？')
                    assert ask('only', changed)['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if role_edit:
                    assert '东门' not in str(calls[-4:])
                    assert '南门' in ask('again')['text'] and '东门' not in str(calls[-2:])
                if separate_question or role_edit:
                    assert ask('aside')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                assert '北门' in ask('swapped','场记是飞鸟，剧目是银河，司机是山川，哪里集合？')['text']
                assert '南门' not in str(calls[-1]) and '霜叶' not in str(calls[-1])
                if aliases or three_clauses or suffixes:
                    from nana_core.continuity.records import RecordService
                    from nana_core.continuity.retrieval_growth import qualified_method, CUE_EVALUATORS

                    r = app.runtime
                    def learned_map():
                        return qualified_method(r.store, r.authority, r.config.entity_id, 'project-work',
                                                r.config.privacy_classes, profile=CUE_EVALUATORS[16])

                    records = RecordService(r.store)
                    rule = records.read(learned_map()[0])['payload']['rule']
                    results = records.read(rule['trial_record_id'])['payload']['results']
                    assert results['BASELINE']['passed'] == 0
                    assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
                    if (no_terms or three_clauses or suffix_hint) and not retained_edit:
                        assert ask('broken')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    if short_hint:
                        repeated = ask('only', question.replace('场记是山川', '场记是飞鸟'))
                        assert repeated['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    if retold:
                        altered = (question.replace('司机是飞鸟', '方向盘交给飞鸟') if shared_ending
                                   else question.replace('哪里集合？', '碰头地点呢？'))
                        mixed = ask('mixed', altered)
                        assert mixed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    if retitled and not retained_edit:
                        platform['messages'][24] = dict(platform['messages'][22], message_id=24, time=24,
                            message='飞鸟开车，山川记板，放映不是《银河漫游》，是《银河》，碰头地点呢？')
                        inline = dispatch(app, dict(operation='qq-private-project-message', channel_id='other',
                            message_id='24', retain_shared_life=True, configuration_revision=app.config.revision))
                        assert '南门' in inline['text'] and '西门' not in str(calls[-1])
                        fit = records.read(inline['cycle_record_id'])['payload']['context_fit']
                        assert learned_map()[0] in fit['source_record_ids']
                        # The corrected wording is not one contiguous span in the message.
                        assert inline['recall_basis'] == 'LEARNED_METHOD'
                        receipt = dispatch(app, dict(operation='qq-private-project-receipt', channel_id='other',
                            message_id='24', configuration_revision=app.config.revision))
                        assert receipt['recall_basis'] == 'LEARNED_METHOD'
                        assert all(not {'recall_review','recall_exchange_id'}.intersection(r) for r in (inline, receipt))
                        assert 'recall_span' not in records.read(inline['exchange_record_id'])['payload']
                    if aliases == 'intact':
                        mixed = ask('mixed', '司机是飞鸟，记录员是山川，剧目是银河，哪里集合？')
                        assert mixed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    platform['messages'][23] = dict(platform['messages'][22], message_id=23, time=23,
                        message=('驾驶员是飞鸟，记录员是山川，片名是银河，哪里集合？' if aliases == 'intact'
                                 else '驾驶员是飞鸟，场记是山川，片名是银河，哪里集合？'))
                    if aliases == 'single':
                        platform['messages'][23]['message'] = question.replace('场记', '记录员')
                    if three_clauses or suffixes:
                        platform['messages'][23]['message'] = wording(question)
                    reply = dispatch(app, dict(operation='qq-private-project-message', channel_id='other',
                        message_id='23', retain_shared_life=True, configuration_revision=app.config.revision))
                    assert '南门' in reply['text'] and reply['recall_basis'] == 'LEARNED_METHOD'
                    if role_edit:
                        platform['messages'][25] = dict(platform['messages'][23], message_id=25, time=25,
                            message=[{'type':'reply','data':{'id':'23'}},
                                     {'type':'text','data':{'text':'更正一下，晨光开车'}}])
                        changed = dispatch(app, dict(operation='qq-private-project-message', channel_id='other',
                            message_id='25', retain_shared_life=True, configuration_revision=app.config.revision))
                        assert changed['recall_basis'] == 'LEARNED_METHOD' and '东门' in changed['text']
                        assert '南门' not in str(calls[-2:]) and 'recall_review' not in changed
                    dispatch(app, dict(operation='qq-private-project-correction', channel_id='other',
                        message_id='23', configuration_revision=app.config.revision,
                        exchange_record_id=reply['exchange_record_id'], existing_note_id=north['memory_id']))
                    assert ask('refuted')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                    app.pause(False)
                    advance(app, steps=70)
                    assert learned_map() is None
                    assert not platform['sent']
                    return
                if person_only:
                    changed = ask('different', '剧目是银河，司机是飞鸟，场记是山川，几点集合？')
                    assert changed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if partial:
                    unknown = ask('unhinted', '司机是晨光，场记是山川，剧目是银河，哪里集合？')
                    assert unknown['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if phrases:
                    assert ask('broken')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if labels == '是是是':
                    # Only one title matches but both roles are reversed.
                    only = ask('only', '司机是白芷，场记是蓝天，剧目是立春，哪里集合？')
                    assert only['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if labels in ('：是：', '：：：'):
                    changed = ask('different', '司机是飞鸟，场记是山川，剧目是银河，几点集合？')
                    assert changed['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                if separator == '：':
                    platform['messages'][23] = dict(platform['messages'][22], message_id=23, time=23,
                        message='司机：飞鸟，场记：山川，剧目：银河，哪里集合？')
                    request = dict(operation='qq-private-project-message', channel_id='other',
                                   message_id='23', retain_shared_life=True, configuration_revision=app.config.revision)
                    reply = dispatch(app, request)
                    assert '南门' in reply['text'] and reply['recall_basis'] == 'LEARNED_METHOD'
                    counts = len(calls), len(platform['calls'])
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                if separator == '：':
                    receipt = dispatch(app, request)
                    assert receipt['recall_basis'] == reply['recall_basis']
                    assert receipt['exchange_record_id'] == reply['exchange_record_id']
                    assert '南门' not in str(receipt) and 'text' not in receipt
                    assert counts == (len(calls), len(platform['calls']))
                    app.forget(reply['message_memory_id'])
                    assert 'recall_basis' not in dispatch(app, request)
                    assert counts == (len(calls), len(platform['calls']))
                app.forget(miss['message_memory_id'])
                assert ask('withdrawn')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                assert not platform['sent']
                if separator != '：':
                    return
                platform['messages'][24] = dict(platform['messages'][23], message_id=24, time=24)
                ambiguous = dispatch(app, dict(request, message_id='24'))
                assert ambiguous['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                resolve = dict(operation='qq-private-project-correction', channel_id='other', message_id='24',
                               configuration_revision=app.config.revision, existing_note_id=south['memory_id'],
                               recall_exchange_id=ambiguous['recall_exchange_id'])
                counts = len(calls), len(platform['calls'])
                notes = app.runtime.store.db.execute("SELECT count(*) FROM memories").fetchone()[0]
                linked = dispatch(app, resolve)
                assert linked['note_unchanged'] and linked['memory_id'] == south['memory_id']
                assert dispatch(app, resolve) == linked
                create = {k:v for k,v in resolve.items() if k != 'existing_note_id'}
                with pytest.raises(CoreError, match='MEMORY_NOTE_REQUEST_CONFLICT'):
                    dispatch(app, dict(create, approved_note='另存安排\n现场'))
                assert app.runtime.store.db.execute("SELECT count(*) FROM memories").fetchone()[0] == notes
                assert counts == (len(calls), len(platform['calls']))
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                platform['messages'][25] = dict(platform['messages'][24], message_id=25, time=25)
                confirmed = dispatch(app, dict(request, message_id='25'))
                assert '南门' in confirmed['text'] and confirmed['recall_basis'] == 'CONFIRMED_LINK'
                assert ask('still-ambiguous')['judgment'] == 'ASK' and not supplied_notes(calls[-1])
                counts = len(calls), len(platform['calls'])
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                review = dict(request, message_id='25')
                receipt = dispatch(app, review)
                assert receipt.get('recall_basis') == 'CONFIRMED_LINK'
                assert not {'text', 'recall_exchange_id', 'exchange_record_id', 'recall_review'}.intersection(receipt)
                earlier = dict(request, message_id='24')
                assert dispatch(app, earlier).get('recall_feedback') == 'SAVED_NOT_QUALIFIED'
                app.forget(ambiguous['message_memory_id'])
                assert 'recall_feedback' not in dispatch(app, earlier)
                assert 'recall_basis' not in dispatch(app, review)
                assert counts == (len(calls), len(platform['calls']))
                assert not platform['sent']


@pytest.mark.parametrize('keep', (False, True, 'summary-only'))
def test_private_quoted_edits_use_only_current_authorized_questions(tmp_path, keep):
    home, clock = tmp_path / 'home', VirtualClock()
    with counterpart() as (url, platform):
        channel = initialize_channel(home, url).model_copy(update={'shared_summary_read_authorized':True,
            'shared_project_notes_read_authorized':keep is True,
            'shared_summary_topic':'films', 'send_authorized':False})
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,'qq_channels':(channel,),
            'surface_bindings':(*cfg.surface_bindings,space)}), expected_revision=cfg.revision)
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            for i, summary in enumerate(('林青的《银河》票在南厅。', '林青山的《银河》票在东厅。', '林青的《银河漫游》票在西厅。')):
                app.surfaces.receive(SurfaceObservation(binding_id=space.binding_id, event_id=f'summary-{i}',
                    topic='films', text='transient body', approved_summary=summary,
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))

        def render(request):
            if request['role_input']['dialogue']['text'] == '林青山的《银河漫游》票在哪儿拿？':
                return '先前答复'
            return next((room for room in ('西厅', '东厅', '南厅') if room in request['context_json']), '请再说一下？')

        def receive(n, text, quote=None, retain=False):
            segments = [{'type':'text','data':{'text':text}}]
            if quote:
                segments.insert(0, {'type':'reply','data':{'id':str(quote)}})
            platform['messages'][n] = dict(message_id=n, message_type='private', time=n,
                sender={'user_id':'43'}, message=segments)
            return flow.receive(n, retain_shared_life=retain)

        change = '不是林青山的，是林青的'
        with relay(home, 'CHAT', renderer=render, recall_query_terms=('林青山',)) as (router, calls):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = equip(app, channel, url, with_grant=False)
                first = receive(41, '林青山的《银河漫游》票在哪儿拿？', retain=bool(keep))
                edit = receive(42, '改成《银河》', 41)
                if keep == 'summary-only':
                    assert edit['text'] == '请再说一下？'
                    assert '林青山的《银河漫游》' not in str(calls[-2:])
                    assert not platform['sent']
                    return
                assert edit['text'] == '东厅'
                receive(43, '林青的《银河漫游》票在哪儿拿？')
                if not keep:
                    assert receive(44, '不是林华的，是林青的', 42)['text'] == '请再说一下？'
                hit = receive(45, change, 42)
                assert hit['text'] == '南厅' and not hit['raw_body_persisted']
                assert all(t not in str(calls[-2:]) for t in ('东厅', '西厅', 'transient body', '林青的《银河漫游》'))
                assert '改成《银河》' in str(calls[-1])
                assert hit['respond_to_memory_ids'] == [hit['message_memory_id']]
                app.forget(edit['message_memory_id'])
                assert receive(46, change, 42)['text'] == '请再说一下？'
                assert not any(room in str(calls[-2:]) for room in ('东厅', '南厅', '西厅'))
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                flow = equip(app, channel, url, with_grant=False)
                hit = receive(47, change, 41)
                assert '先前答复' not in str(calls[-2:])
                assert hit['text'] == ('西厅' if keep else '请再说一下？')
                assert not hit['raw_body_persisted']
                if keep:
                    assert receive(48, '改成《银河》', 47)['text'] == '南厅'
                    assert '东厅' not in str(calls[-2:])
                    app.forget(first['message_memory_id'])
                    assert receive(49, change, 41)['text'] == '请再说一下？'
                    assert not any(room in str(calls[-2:]) for room in ('东厅', '南厅', '西厅'))
            assert not platform['sent']


@pytest.mark.parametrize('via_qq', [True, False, 'qq-correction', 'space-correction', 'qq-rename', 'qq-contrast',
                                    'qq-alias', 'space-alias', 'qq-ambiguous', 'qq-owner', 'space-owner', 'space-owner-edit',
                                    'space-person-edit', 'space-person-alias', 'space-front-edit', 'qq-front-owner',
                                    'space-change-both', 'space-change-twice', 'space-split-person',
                                    'space-retained-split', 'space-retained-both'])
def test_private_summary_recall_pins_the_work_even_when_only_the_person_was_interpreted(tmp_path, via_qq):
    retained = via_qq in ('space-retained-split', 'space-retained-both')
    if retained:
        via_qq = 'space-split-person' if via_qq == 'space-retained-split' else 'space-change-both'
    home = tmp_path/'home'
    clock = VirtualClock()
    with counterpart() as (url, platform):
        channel = initialize_channel(home, url).model_copy(update={'shared_summary_read_authorized':True,
            'shared_summary_topic':'films', 'send_authorized':False})
        cfg = load_config(home)
        space = SurfaceBinding(binding_id='test.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,'qq_channels':(channel,),
            'surface_bindings':(*cfg.surface_bindings,space),
            **({'provider_calls_per_hour':24, 'per_provider_calls_per_day':24,
                'provider_calls_per_day':24} if retained else {})}), expected_revision=cfg.revision)

        def part(event, text, **extra):
            return SurfaceObservation(binding_id=space.binding_id, event_id=event, topic='films', text=text,
                                      retain_shared_life=retained and not extra, **extra)

        chain = via_qq in ('space-change-both', 'space-change-twice')
        person_edit = chain or via_qq in ('space-split-person', 'space-person-edit', 'space-person-alias', 'space-front-edit')
        owner = person_edit or via_qq in ('qq-owner', 'space-owner', 'space-owner-edit', 'qq-front-owner')
        alias = via_qq in ('qq-alias', 'space-alias', 'qq-ambiguous', 'qq-owner', 'space-person-alias')
        title = '《星汉》' if alias else '《银河》'
        with LifeApplication(home, clock=clock) as app:
            app.pause()
            if alias:
                def link(key, summary):
                    saved = app.surfaces.receive(part(key, 'private shorthand', approved_summary=summary,
                        summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
                    return saved['summary_memory_ids'][0]

                evidence = link('alias', '《银河》又名《星汉》。')
                if via_qq == 'qq-ambiguous':
                    competing = link('another', '《银河漫游》又名《星汉》。')
                    repeats = [link(f'repeat-{n}', '《银河》也叫《星汉》。') for n in range(10)]
            if chain or via_qq == 'space-owner-edit':
                app.surfaces.receive(part('old', 'transient body', approved_summary='林青的《银河漫游》票在西厅。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
            for i in range(11):
                summary = '林青看《银河》在南厅集合。' if not i else f'林青看《银河漫游》在东厅，第{i}次。'
                if owner:
                    summary = '林青的《银河》票在南厅。' if not i else f'林青山的《银河》票在东厅，第{i}次。'
                if via_qq == 'qq-rename':
                    summary = '林青的票在南厅。' if not i else f'林青山的票在东厅，第{i}次。'
                if via_qq == 'qq-contrast':
                    summary = '林青山的票在南厅。' if not i else f'林青的票在东厅，第{i}次。'
                saved = app.surfaces.receive(part(f'summary-{i}', 'transient body', approved_summary=summary,
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
                if not i:
                    source, = saved['summary_memory_ids']

        def render(request):
            context = request['context_json']
            return '东厅' if '东厅' in context else '南厅' if '南厅' in context else '能再给点线索吗？'

        hint = '林青山' if person_edit else '林青'
        with relay(home, 'CHAT', renderer=render, recall_query_terms=(hint,)) as (router, calls):
            outcomes = ('南厅', '能再给点线索吗？')
            if via_qq == 'qq-ambiguous':
                outcomes = ('能再给点线索吗？', '南厅', *outcomes)
            for i, expected in enumerate(outcomes):
                with LifeApplication(home, clock=clock, router=router) as app:
                    app.pause()
                    if via_qq in (True, 'qq-correction', 'qq-rename', 'qq-contrast', 'qq-alias', 'qq-ambiguous', 'qq-owner', 'qq-front-owner'):
                        correction = '不是《银河漫游》，是' if via_qq == 'qq-correction' else ''
                        platform['messages'][41+i] = dict(message_id=41+i, message_type='private',
                            time=41+i, sender={'user_id':'43'}, message=correction+title+'散场以后林青去哪里等？')
                        flow = equip(app, channel, url, with_grant=False)
                        if owner:
                            platform['messages'][41+i]['message'] = '林青的'+title+'票在哪儿拿？'
                        if via_qq == 'qq-front-owner':
                            platform['messages'][41+i]['message'] = title+'林青的票在哪儿拿？'
                        if via_qq in ('qq-rename', 'qq-contrast'):
                            prior = '林青山' if via_qq == 'qq-rename' else '林青'
                            platform['messages'][41+i]['message'] = ('更正一下，是林青的，票去哪儿拿？'
                                if via_qq == 'qq-rename' else '不是林青的，是林青山的，票去哪儿拿？')
                            platform['messages'][51+i] = dict(platform['messages'][41+i], message_id=51+i,
                                time=39+i, message=prior+'的票去哪儿拿？')
                            assert flow.receive(51+i)['text'] == '东厅'
                        if via_qq == 'qq-correction':
                            platform['messages'][51+i] = dict(platform['messages'][41+i], message_id=51+i,
                                time=39+i, message='《银河漫游》散场以后林青去哪里等？')
                            assert flow.receive(51+i)['text'] == '东厅'
                        reply = flow.receive(41+i)
                    else:
                        films = ('《银河漫游》散场以后', '说错了，改成《银河》') if via_qq == 'space-correction' else (title+'散场以后',)
                        if owner:
                            films = (title,)
                        question = '林青的票在哪儿拿？' if owner else '林青去哪里等？'
                        if via_qq == 'space-owner-edit':
                            films, question = ('林青的《银河漫游》票在哪儿拿？',), '更正一下，改成《银河》'
                        if person_edit:
                            films = ('林青山的' + title + '票在哪儿拿？',)
                            if via_qq == 'space-front-edit':
                                films = (title + '林青山的票在哪儿拿？',)
                            question = '不是林青山的，是林青的' if alias else '说错了，是林青的'
                            if via_qq == 'space-split-person':
                                films = (title, '林青山的票在哪儿拿？')
                            if via_qq == 'space-change-both':
                                films = ('《银河漫游》林青山的票在哪儿拿？', '改成《银河》')
                            if via_qq == 'space-change-twice':
                                films = ('林青山的《银河》票在哪儿拿？', '更正一下，是林华的')
                                question = '不是林华的，是林青的'
                        if via_qq in ('space-change-both', 'space-split-person') and i == 0:
                            mismatch = app.surfaces.receive_sequence(tuple(part(f'conflict-{j}', t)
                                for j, t in enumerate((*films, '不是林华的，是林青的'))))
                            assert mismatch['results'][-1]['text'] == '能再给点线索吗？'
                            assert all(room not in str(calls[-2:]) for room in ('南厅', '东厅', '西厅'))
                        seq = app.surfaces.receive_sequence(tuple(part(f'film-{i}-{j}', title)
                            for j, title in enumerate(films)) + (part(f'person-{i}', question),))
                        reply = seq['results'][-1]
                        assert seq['coalesced'] is not retained
                        if retained:
                            assert all(r['respond_to_memory_ids'] == [r['message_memory_id']] for r in seq['results'])
                            assert '东厅' not in str(calls) and '西厅' not in str(calls)
                    assert reply['text'] == expected
                    assert '东厅' not in str(calls[-2:]) and 'transient body' not in str(calls)
                    assert '西厅' not in str(calls[-2:])
                    if expected == '南厅':
                        assert source in calls[-1]['source_context_refs']
                        if alias:
                            chosen = repeats[-1] if via_qq == 'qq-ambiguous' and i == 1 else evidence
                            assert all(chosen in call['source_context_refs'] for call in calls[-2:])
                            if via_qq == 'qq-ambiguous' and i == 1:
                                assert all(evidence not in call['source_context_refs'] for call in calls[-2:])
                                for mid in repeats:
                                    app.forget(mid)
                                continue
                            assert 'private shorthand' not in str(calls)
                        app.forget(evidence if alias and not owner else source)
                    else:
                        assert '南厅' not in str(calls[-2:])
                        if not i:
                            app.forget(competing)
            assert not platform['sent']


@pytest.mark.parametrize('terms, correction, short_label, retained', [
    (('小梅', '林青', 'ORCHID', '兰花'), '说错了，是林青的', False, False),
    ((), '说错了，是林青的', False, False),
    (('小梅', 'ORCHID'), '说错了，是林青的', False, False),
    (('小梅', 'ORCHID'), '说错了，是林青的', True, False),
    ((), '林青', True, False),
    (('小梅', 'ORCHID'), '不是小梅的，是林青的', True, False),
    (('小梅', 'ORCHID'), '不是小梅的，是林青的', True, True),
], ids=['hints', 'no-hints', 'stale-hint', 'corrected-label', 'separate-label', 'contrast', 'retained-contrast'])
def test_space_pending_correction_ranks_approved_summary_before_inferred_hints(tmp_path, terms, correction, short_label, retained):
    home = tmp_path / "home"
    initialize(home)
    cfg = load_config(home)
    space = SurfaceBinding(binding_id="test.space", platform="nana.space",
                           surface="chat.direct", adapter="shadow.local")
    update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1,
        "surface_bindings": (space,)}), expected_revision=cfg.revision)
    clock = VirtualClock()

    def observation(key, text, **values):
        return SurfaceObservation(binding_id=space.binding_id, event_id=key, text=text, **values)

    with LifeApplication(home, clock=clock) as app:
        app.pause()
        for i in range(11):
            summary = "林青的 ＯＲＣＨＩＤ 放在南厅" if not i else f"小梅的 ORCHID 兰花在北厅 {i}"
            if short_label:
                summary = "林青 ＯＲＣＨＩＤ 放在南厅" if not i else f"小梅 林青山 ORCHID 在北厅 {i}"
            result = app.surfaces.receive(observation(f"summary-{i}", "临时原话",
                approved_summary=summary, summary_authorization="EXPLICIT_PROJECT_SUMMARY"))
            if not i:
                source, = result["summary_memory_ids"]

    def render(request):
        return "南厅" if "南厅" in request["context_json"] else "请再说说？"

    with relay(home, "CHAT", renderer=render, recall_query_terms=terms) as (router, calls):
        for n, expected in enumerate(("南厅", "请再说说？")):
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                start = len(calls)
                seq = app.surfaces.receive_sequence(tuple(observation(f"part-{n}-{i}", text, retain_shared_life=retained)
                    for i, text in enumerate(("小梅那盆", correction, "ORCHID 在哪儿？"))))
                assert seq["coalesced"] is not retained and not seq["delivered"]
                if retained:
                    assert all(row["respond_to_memory_ids"] == [row["message_memory_id"]] for row in seq["results"])
                    assert "北厅" not in str(calls[start:])
                assert seq["results"][-1]["text"] == expected
                if correction.startswith(('说错了', '不是')):
                    # A superseded person's location cannot serve as backup,
                    # even after the intended person's summary disappears.
                    assert '北厅' not in str(calls[-2:])
                if not n:
                    app.forget(source)
        assert "临时原话" not in str(calls) and "南厅" not in str(calls[start:])


def test_portable_private_receipts_use_running_owner_without_echoing_content(tmp_path, monkeypatch, capsys):
    import io
    import json
    import sys

    from nana_core.life import platform_runtime, portable_runtime
    from nana_core.life.secret_binding import MemorySecretResolver
    from nana_core.life.memory_notes import save
    from tests.first_life_android_v2.test_continuous_inputs import running_owner
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    home = tmp_path / 'home'

    def invoke(command, body=None, *, machine=False, blocked=False):
        args = ['nana', command, '--home', str(home)]
        monkeypatch.setattr(sys, 'argv', args + (['--json'] if machine else []))
        monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(json.dumps(body).encode())))
        if blocked:
            with pytest.raises(SystemExit) as exc:
                portable_runtime.main()
            assert exc.value.code == 2
        else:
            portable_runtime.main()
        output = capsys.readouterr().out
        assert not any(word in output for word in (url, '观星', '一段私聊', 'night-sky', 'synthetic language', '夜游', '西门'))
        return json.loads(output) if machine else output

    with counterpart() as (url, platform):
        channel = initialize_channel(home, url).model_copy(update={'shared_summary_read_authorized': True,
            'credential_ref':'platform.source', 'shared_summary_topic': 'night-sky',
            'send_authorized': False, 'shared_project_notes_read_authorized': True})
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={'revision': cfg.revision + 1, 'qq_channels': (channel,)}),
                      expected_revision=cfg.revision)
        monkeypatch.setattr(platform_runtime, 'OneBotHTTPTransport', lambda endpoint, account, **kw: transport(endpoint))
        for n in (31, 32):
            platform['messages'][n] = {'message_id': n, 'message_type': 'private', 'time': n,
                                       'sender': {'user_id': '43'}, 'message': '一段私聊'}
        platform['messages'][33] = dict(platform['messages'][32], message_id=33, time=33, message='夜游在哪里？')
        platform['messages'][34] = dict(platform['messages'][32], message_id=34, time=34, message='一段私聊闲谈')
        with LifeApplication(home) as app:
            app.pause()
            equip(app, channel, url, with_grant=False)
            old = save(app, text='夜游\n西门', privacy='PROJECT', request_id='old')
        def interpret(req):
            if req['role_input']['dialogue']['text'].endswith('闲谈'):
                return {'kind':'CHAT'}
            term = '夜游' if '夜游' in str(req) else '一段私聊'
            return {'recall_saved_note': True, 'recall_query_terms': [term]}
        with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls), \
                running_owner(home, router) as owner:
            resolver = MemorySecretResolver()
            resolver.bind(channel.credential_ref, 'TEST_ONLY_NOT_SECRET_PLATFORM_TOKEN')
            owner['control'].app.platforms.resolver = resolver
            rev = invoke('platform-status', machine=True)['configuration_revision']
            assert '默认仅临时上下文' in invoke('platform-status')
            summary = 'qq-private-project-summary'
            retain = 'qq-private-project-message'
            req = dict(operation=summary, channel_id='primary', message_id='31', configuration_revision=rev,
                       topic='night-sky', approved_summary='观星约在北坡', summary_authorization='EXPLICIT_PROJECT_SUMMARY')
            assert 'QQ_TYPED_MESSAGE_REFERENCE_REQUIRED' in invoke(retain, req, blocked=True)
            assert 'QQ_PRIVATE_PROJECT_CONFIRMATION_REQUIRED' in invoke(
                summary, dict(req, configuration_revision=rev-1), blocked=True)
            assert not platform['calls']
            assert '未保留原文' in invoke(summary, req)
            counts = len(calls), len(platform['calls'])
            receipt = invoke(summary, req, machine=True)
            assert len(receipt['summary_memory_ids']) == 1 and 'text' not in receipt
            assert '未重读或补存' in invoke(summary, req)
            assert counts == (len(calls), len(platform['calls']))
            result = invoke(retain, dict(operation=retain, channel_id='primary', message_id='32',
                            configuration_revision=rev, retain_shared_life=True))
            assert '保留私聊原文' in result and '未向 QQ 发送' in result
            correction = 'qq-private-project-correction'
            retained = dict(operation=retain, channel_id='primary', message_id='32',
                            configuration_revision=rev, retain_shared_life=True)
            resolver.revoke(channel.credential_ref)
            lookup = 'qq-private-project-receipt'
            query = dict(operation=lookup, channel_id='primary', message_id='32', configuration_revision=rev)
            counts = len(calls), len(platform['calls'])
            assert 'QQ_CREDENTIAL_UNAVAILABLE' in invoke(retain, retained, blocked=True)
            assert '未查到' in invoke(lookup, dict(query, message_id='99'))
            assert 'QQ_TYPED_MESSAGE' in invoke(lookup, dict(query, retain_shared_life=True), blocked=True)
            assert 'CONFIRMATION_REQUIRED' in invoke(lookup, dict(query, configuration_revision=rev-1), blocked=True)
            assert '未重读 QQ 消息' in invoke(lookup, query)
            summary_lookup = dict(query, purpose='LOCATE_SUMMARY', message_id='31')
            assert '已定位当前摘要' in invoke(lookup, summary_lookup)
            assert invoke(lookup, summary_lookup, machine=True) == dict(receipt='CURRENT', external_delivery=False,
                summary_memory_id=receipt['summary_memory_ids'][0])
            assert invoke(lookup, dict(summary_lookup, message_id='32'), machine=True)['receipt'] == 'UNAVAILABLE'
            locate = dict(query, purpose='LOCATE_FOR_WITHDRAWAL')
            target = invoke(lookup, locate, machine=True)
            assert set(target) == {'receipt', 'external_delivery', 'message_memory_id'}
            assert target['receipt'] == 'CURRENT' and target['message_memory_id']
            assert '尚未撤回' in invoke(lookup, locate)
            assert 'QQ_TYPED_MESSAGE' in invoke(lookup, dict(query, purpose='WITHDRAW'), blocked=True)
            miss = invoke(lookup, query, machine=True)
            assert set(miss) == {'receipt', 'external_delivery', 'recall_exchange_id'}
            assert miss['receipt'] == 'CURRENT' and not miss['external_delivery']
            assert counts == (len(calls), len(platform['calls']))
            fix = dict(operation=correction, channel_id='primary', message_id='32', configuration_revision=rev,
                       recall_exchange_id=miss['recall_exchange_id'], approved_note='观星安排\n北坡')
            counts = len(calls), len(platform['calls'])
            assert 'RECALL_SOURCE_INVALID' in invoke(correction, dict(fix, message_id='31'), blocked=True)
            assert 'CONFIRMATION_REQUIRED' in invoke(correction, dict(fix, configuration_revision=rev-1), blocked=True)
            assert 'QQ_TYPED_MESSAGE' in invoke(correction, dict(fix, target_id=old['memory_id']), blocked=True)
            assert '未向 QQ 发送' in invoke(correction, fix)
            saved = invoke(correction, fix, machine=True)
            assert saved['recall_feedback'] == 'SAVED_NOT_QUALIFIED'
            def check_completed(request):
                receipt = invoke(retain, request, machine=True)
                assert receipt.get('recall_feedback') == 'SAVED_NOT_QUALIFIED'
                assert not {'recall_exchange_id', 'exchange_record_id', 'recall_basis',
                            'recall_review', 'memory_id', 'text'}.intersection(receipt)
                assert '已记录本次查找的更正' in invoke(retain, request)
            assert invoke(lookup, query, machine=True) == dict(receipt='CURRENT', external_delivery=False,
                                                               recall_feedback='SAVED_NOT_QUALIFIED')
            resolver.bind(channel.credential_ref, 'TEST_ONLY_NOT_SECRET_PLATFORM_TOKEN')
            check_completed(retained)
            assert counts == (len(calls), len(platform['calls']))
            hit = invoke(retain, dict(retained, message_id='33'), machine=True)
            retrieved = invoke(lookup, dict(query, message_id='33'), machine=True)
            assert retrieved['exchange_record_id'] == hit['exchange_record_id']
            assert 'message_memory_id' not in retrieved
            redirect = dict(operation=correction, channel_id='primary', message_id='33', configuration_revision=rev,
                            exchange_record_id=hit['exchange_record_id'], existing_note_id=saved['memory_id'])
            counts = len(calls), len(platform['calls'])
            assert 'RECALL_SOURCE_INVALID' in invoke(correction, dict(redirect, existing_note_id=old['memory_id']),
                                                    blocked=True)
            assert '原笔记未改动' in invoke(correction, redirect)
            check_completed(dict(retained, message_id='33'))
            assert counts == (len(calls), len(platform['calls']))
            assert invoke(retain, dict(retained, message_id='34'), machine=True)['raw_body_persisted']
            plain = dict(locate, message_id='34')
        assert not platform['sent'] and owner['actions'] == 0

        from nana_core.life.live_api.contracts import Binding
        from nana_core.life.live_api.supervisor import existing_identity
        from tests.first_life_android_v2.test_message_sequence_http import bound_api, base, http, login
        subject, lineage, _ = existing_identity(home)
        binding = Binding(subject_id=subject, lineage_binding=lineage)
        with bound_api(tmp_path, home, binding, renderer=render_from_supplied_sources,
                       meaning_builder=interpret) as (server, service, calls):
            headers = login(server, service)
            counts = len(calls), len(platform['calls'])
            raw = invoke(lookup, plain, machine=True)
            assert raw['receipt'] == 'CURRENT' and set(raw) == {'receipt','external_delivery','message_memory_id'}
            assert invoke(lookup, dict(query, message_id='34'), machine=True)['receipt'] == 'UNAVAILABLE'
            removed = http(server, 'commands', 'POST', {
                **base(service, 'withdraw-qq-chat'), 'operation': 'WITHDRAW',
                'target_id': raw['message_memory_id']}, headers)
            assert removed[1]['data']['state'] == 'VERIFIED'
            assert invoke(lookup, plain, machine=True)['receipt'] == 'UNAVAILABLE'
            assert invoke(lookup, locate, machine=True) == target
            assert target['message_memory_id'] not in (saved['memory_id'], old['memory_id'])
            withdrawn = http(server, 'commands', 'POST', {
                **base(service, 'withdraw-qq-original'), 'operation': 'WITHDRAW',
                'target_id': target['message_memory_id']}, headers)
            assert withdrawn[1]['data']['state'] == 'VERIFIED', withdrawn
            assert invoke(lookup, locate, machine=True) == dict(receipt='UNAVAILABLE', external_delivery=False)
            assert invoke(lookup, query, machine=True) == dict(receipt='UNAVAILABLE', external_delivery=False)
            assert counts == (len(calls), len(platform['calls']))
            assert not platform['sent']

        def interrupted(*_):
            raise CoreError('CLOUD_COMPLETION_UNKNOWN_NO_RETRY')

        monkeypatch.setattr(portable_runtime, 'request', interrupted)
        assert '请勿重复提交' in invoke(summary, req, blocked=True)
