from pathlib import Path
import pytest
from nana_core.life.config import LifeConfig,write_config
from nana_core.continuity.project_work.service import material_for
from nana_core.life.application import LifeApplication
from nana_core.presence.authority import VirtualClock
REPO=Path(__file__).resolve().parents[2]

def initialize(home):
    material=lambda p:material_for(REPO,'src/nana_core/continuity/'+p)
    write_config(home,LifeConfig(project_root=str(REPO),materials=(material('recurrence.py'),),practice=material('identity.py'),heldout=material('autonomy/requests.py'),transfer=material('subject/social.py'),max_autonomous_materials=0,provider_calls_per_hour=24,provider_calls_per_day=24,per_provider_calls_per_day=24,provider_context_tokens=16384,provider_output_tokens=2048))


def request_personal_inventory(app, material_id, *, use_project_port=False):
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.project_work.service import capture, read_material
    from nana_core.continuity.subject import SubjectInput
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.contracts import Cause, RuntimeEvent
    from tests.open_autonomy.helpers import configure

    runtime = app.runtime
    port = app.work.port
    material = port.materials[material_id]
    objective = app.work.objects[material_id]
    data = read_material(port.root, material)
    observed = capture(runtime, 'synthetic-personal-inventory-source', data)
    if not use_project_port:
        # The same operators reach a private offline port through the real Kernel.
        operators = tuple(op.model_copy(update={'resource': 'synthetic://private-inventory/' + op.operator_id})
                          for op in objective.operators)
        private_objective = objective.model_copy(update={'operators': operators})
        world = configure(runtime, app.home / 'private-inventory' / 'world.fixture.json', (private_objective,))
        world.seed_observation(operators[0].resource, data, privacy_class='PROJECT')
    cue = ConcernCue(cue_kind='OPEN_LOOP', topic_key=objective.objective_id,
                     motivation_source=objective.motivation_source, program_id=objective.objective_id)
    text = cue.model_dump_json()
    memory = MemoryService(runtime.store)
    now = runtime.clock.utc_now_us()
    evidence = memory.capture(EvidenceInput(
        provenance=Provenance(domain='SYNTHETIC_ONLY', source_namespace='synthetic.personal-inventory',
                              source_reference=material_id, source_kind='MODEL_DERIVATION'),
        text=text, privacy_class='PERSONAL', observed_time_us=now,
    ))
    reason = memory.add(MemoryCandidate(entity_id='project-user', scope='project-work',
        source_evidence_id=evidence, memory_type=MemoryType.EPISODIC, epistemic_kind='BELIEF',
        text=text, predicate_key='concern.' + objective.objective_id, derived_from=(observed,)))
    return runtime.submit(RuntimeEvent(event_type='SELF_EVENT', trigger='SELF_TRIGGER', due_at_us=now,
        causes=(Cause(kind='MEMORY', reference_id=reason),),
        input=SubjectInput(domain='SOURCED_LIFE', source_key='local.synthetic.personal-inventory',
            kind='WAKE', origin='SELF_WAKE', entity_id='project-user', scope='project-work',
            privacy_class='PERSONAL', observed_at_us=now, source_memory_ids=(reason,), task_class=objective.task_domain)))


@pytest.fixture
def app(tmp_path):
    home=tmp_path/'home';initialize(home)
    with LifeApplication(home,clock=VirtualClock()) as a:
        a.pause();yield a
