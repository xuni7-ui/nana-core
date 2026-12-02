import importlib
import importlib.util
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.continuity.autonomy.disclosure', 'nana_core.continuity.autonomy.relationships',
             'nana_core.continuity.cold_history', 'nana_core.continuity.open_agency.learning'):
    module = importlib.import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')

fixture_name = 'nana_core.presence.fixtures'
fixture = importlib.util.spec_from_file_location(fixture_name, checkout / 'src/nana_core/presence/fixtures.py')
module = importlib.util.module_from_spec(fixture)
sys.modules[fixture_name] = module
fixture.loader.exec_module(module)
print('Cold history, topic disclosure and original G loaded from the install slot', flush=True)

tests = checkout / 'tests'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(slot.parent / 'pytest-installed'),
    str(tests / 'affective_autonomy/test_relationship_privacy.py'),
    str(tests / 'person_self/test_cold_history.py'),
    str(tests / 'open_life/test_meta_learning.py'),
    '-k', ('test_relationship_privacy or test_cold_history or within_each_learning_jobs_privacy '
           'or transfer_counterexample_redirects'),
])
modules = {name: Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)}
outside = {name for name, location in modules.items() if not location.is_relative_to(slot / 'src')}
assert outside == {fixture_name} and len(modules) > 100
print(f'Installed Core modules imported: {len(modules)-1}. Checkout supplied one synthetic fixture.')
sys.exit(result)
