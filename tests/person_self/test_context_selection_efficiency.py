"""Context paths skip projections that their output contract cannot retain."""
from unittest.mock import patch

from nana_core.continuity.context import ContextAssembler, ContextPolicy, ContextRequest
from nana_core.continuity.memory import MemoryService
from nana_core.continuity.person_self import retain_input
from nana_core.continuity.world_loop.world import WorldModel


def test_pinned_and_source_only_skip_discarded_world_and_lesson_projections(app):
    request=ContextRequest(entity_id='project-user',scopes=('project-work',),
        task_class='world.social',task='SYNTHETIC context selection',task_privacy_class='PROJECT')
    policy=ContextPolicy(policy_id='synthetic.context.selection',allowed_scopes=('project-work',),
        readable_privacy=('PROJECT',))
    assembler=ContextAssembler(app.runtime.store,app.runtime.authority)
    with patch.object(WorldModel,'snapshot',return_value=()) as world, \
         patch.object(ContextAssembler,'_lessons',return_value=[]) as lessons:
        pinned=assembler.assemble(request,policy,pinned_only=True,conversation_topic='daily')
        assembler.validate(pinned,request,policy)
        source=assembler.assemble(request,policy,source_only=True)
        assembler.validate(source,request,policy)
        assert world.call_count==0 and lessons.call_count==0
        ordinary=assembler.assemble(request,policy)
        assembler.validate(ordinary,request,policy)
        assert world.call_count==1 and lessons.call_count==1


def test_media_with_bound_source_does_not_read_unrelated_memory_pool(app, monkeypatch):
    store = app.runtime.store
    def retain(key, text):
        return retain_input(store, entity_id='project-user', scope='project-work',
                            text=text, privacy='PROJECT', message_id=key)

    pinned = retain('media-bound', 'SYNTHETIC_PINNED_OBSERVATION')
    unrelated = {retain(f'media-unrelated-{i}', f'SYNTHETIC_UNRELATED_OBSERVATION_{i}') for i in range(32)}
    read = MemoryService.read
    read_unrelated = set()

    def observed_read(self, memory_id, **kw):
        if memory_id in unrelated:
            read_unrelated.add(memory_id)
        return read(self, memory_id, **kw)

    monkeypatch.setattr(MemoryService, 'read', observed_read)
    request = ContextRequest(entity_id='project-user', scopes=('project-work',), task_class='world.media',
                             task='Analyze the bound media', task_privacy_class='PROJECT')
    policy = ContextPolicy(policy_id='synthetic.source.only', allowed_scopes=('project-work',),
                           readable_privacy=('PROJECT',))
    assembler = ContextAssembler(store, app.runtime.authority)
    result = assembler.assemble(request, policy, source_only=True, required_memory_ids=(pinned,))
    assembler.validate(result, request, policy)
    assert {mid for block in result.blocks for mid in block.source_memory_ids} == {pinned}
    assert 'SYNTHETIC_PINNED_OBSERVATION' not in result.model_dump_json()
    assert result.manifest.retrieval_total_visible >= 33
    assert len(read_unrelated) == 0
