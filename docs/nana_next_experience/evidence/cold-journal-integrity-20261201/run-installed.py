from importlib import import_module
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.continuity.open_agency.learning', 'nana_core.continuity.open_life.meta_learning',
             'nana_core.continuity.cold_history', 'nana_core.continuity.privacy'):
    module = import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')
print('Core learning, cold history and privacy loaded from the install slot', flush=True)
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(slot.parent / 'pytest-installed'),
    str(checkout / 'tests/person_self/test_cold_history.py'),
    str(checkout / 'tests/open_life/test_meta_learning.py'),
    '-k', 'cold_history or within_each_learning_jobs_privacy or transfer_counterexample_redirects',
])
modules = {name: Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)}
assert len(modules) > 100 and all(path.is_relative_to(slot / 'src') for path in modules.values())
print(f'Installed Core modules imported: {len(modules)}', flush=True)
sys.exit(result)
