from pathlib import Path
import sys

import pytest

slot, checkout, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
from nana_core.continuity import cold_history
from nana_core.continuity.open_agency import learning, service
from nana_core.continuity.subject import loop

for module in (cold_history, learning, service, loop):
    assert Path(module.__file__).is_relative_to(slot / 'src')
print('Archive, original C, learning and planner loaded from the installed Core', flush=True)
tests = checkout / 'tests'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(scratch),
    str(tests / 'person_self/test_cold_history.py'),
    str(tests / 'portable_cloud_runtime/test_runtime.py'),
    str(tests / 'open_autonomy/test_learning.py'),
    str(tests / 'open_life/test_meta_learning.py'),
    str(tests / 'lived_growth/test_work.py'),
    '-k', 'test_cold_history or bounded_digest or current_tasks_privacy or previous_learning_jobs or transfer_counterexample_redirects or heldout_transfer_changes_actual or retired_document_skill or real_task_domains_failure_learning_generated_skill',
])
modules = [Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)]
assert len(modules) > 100 and all(path.is_relative_to(slot / 'src') for path in modules)
print(f'Installed Core modules imported: {len(modules)}', flush=True)
sys.exit(result)
