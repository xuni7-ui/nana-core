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


def request_personal_plan(app, material):
    """Use the configured objective in a same-scope synthetic event."""
    runtime = app.runtime
    submit = runtime.submit

    def submit_personal(event):
        assert event.input.source_key.startswith('development.project.request.')
        assert event.input.privacy_class == 'PROJECT'
        return submit(event.model_copy(update={
            'input': type(event.input).model_validate({
                **event.input.model_dump(),
                'domain': 'SYNTHETIC_ONLY',
                'source_key': f'synthetic.personal.{event.input.source_key}',
                'privacy_class': 'PERSONAL',
            }),
        }))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runtime, 'submit', submit_personal)
        app.work.request(material)


@pytest.fixture
def app(tmp_path):
    home=tmp_path/'home';initialize(home)
    with LifeApplication(home,clock=VirtualClock()) as a:
        a.pause();yield a
