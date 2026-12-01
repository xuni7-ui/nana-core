from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

import pytest

slot, tests, temp = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
from nana_core.life.live_api.supervisor import Release, existing_identity
from nana_core.life.live_api.contracts import Binding
from tests.first_life_android_v2 import test_supervisor

fixture_path = tests.parent / 'apps/nana-space/gateway/dev_instance.py'
spec = spec_from_file_location('installed_dev_setup', fixture_path)
fixture = module_from_spec(spec)
original_path = sys.path[:]
spec.loader.exec_module(fixture)
sys.path[:] = original_path
source = json.loads((slot / 'runtime.json').read_text())['source_commit']

def installed_owned(tmp_path):
    home = tmp_path / 'home'
    fixture.initialize(home, project=slot)
    identity, lineage, unknown = existing_identity(home)
    assert not unknown
    return home, Binding(subject_id=identity, lineage_binding=lineage), Release(
        release_id='qualified', root=str(slot), python=sys.executable, source_commit=source,
    )

test_supervisor.owned = installed_owned
print(f'Gateway and owner pinned to installed Core {source}', flush=True)
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(temp),
    str(tests / 'first_life_android_v2/test_http_integration.py'),
    str(tests / 'first_life_android_v2/test_continuous_inputs.py'),
    str(tests / 'nanalink/test_phone_http_continuity.py'),
    '-k', 'web_ten_real_views or bound_qq_shadow or explicit_feedback or feedback_unknown or queued_date_recall or expired_waiting_input or phone_http_original_owner',
])
modules = {name: Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)}
assert len(modules) > 100 and all(path.is_relative_to(slot / 'src') for path in modules.values())
print(f'Installed Core modules imported: {len(modules)}', flush=True)
sys.exit(result)
