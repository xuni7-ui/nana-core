from importlib import import_module
from pathlib import Path
import sys
import pytest

slot, checkout, test_root = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.life.portable_runtime', 'nana_core.continuity.cold_history',
             'nana_core.continuity.privacy', 'nana_core.continuity.open_agency.learning'):
    module = import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')
print('Backup, cold history, privacy and learning loaded from the installed Core', flush=True)
tests = checkout / 'tests'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(test_root),
    str(tests / 'portable_cloud_runtime/test_runtime.py'),
    str(tests / 'person_self/test_cold_history.py'),
    str(tests / 'open_life/test_meta_learning.py'),
    '-k', 'test_cold_history or bounded_digest or within_each_learning_jobs_privacy or transfer_counterexample_redirects or previous_learning_jobs',
])
modules = {name: Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)}
assert len(modules) > 100 and all(path.is_relative_to(slot / 'src') for path in modules.values())
print(f'Installed Core modules imported: {len(modules)}', flush=True)
sys.exit(result)
