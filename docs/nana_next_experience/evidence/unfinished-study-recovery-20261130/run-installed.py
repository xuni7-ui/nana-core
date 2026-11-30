import importlib
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.life.application', 'nana_core.life.control', 'nana_core.life.memory_notes',
             'nana_core.continuity.retrieval_growth', 'nana_core.continuity.cold_history'):
    module = importlib.import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')
print('Core application, control, note study, and cold history loaded from the install slot', flush=True)
root = checkout / 'tests'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(slot.parent / 'pytest'),
    str(root / 'independent_life/test_retrieval_growth.py'),
    str(root / 'independent_life/test_retrieval_growth_expanded.py'),
    str(root / 'first_life_android_v2/test_conversation_sequence.py'),
    str(root / 'first_life_android_v2/test_continuous_inputs.py'),
    str(root / 'person_self/test_cold_history.py'),
    '-k', ('unfinished_note_study or restart_before_c_judgment or unknown_practice_is_parked or '
           'expanded_original_g_requires_new_qualification or date_scope_from_an_unanswered or '
           'queued_date_recall or same_original_subject_reopens_cold_history or cross_snapshot_sources'),
])
loaded = [name for name, value in sys.modules.items() if name.startswith('nana_core.') and
          getattr(value, '__file__', None) and Path(value.__file__).is_relative_to(slot / 'src')]
assert len(loaded) > 100
print(f'Installed Core modules imported: {len(loaded)}', flush=True)
sys.exit(result)
