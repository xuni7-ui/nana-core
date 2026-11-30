import importlib
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.life.application', 'nana_core.life.control',
             'nana_core.life.memory_notes', 'nana_core.continuity.context'):
    module = importlib.import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')
print('Core, context and socket control loaded from verified install slot', flush=True)
test_root = checkout / 'tests' / 'first_life_android_v2'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', str(test_root / 'test_conversation_sequence.py'),
    str(test_root / 'test_continuous_inputs.py'), str(test_root / 'test_http_continuation.py'),
    '-k', 'date_scope or queued_date_recall or concurrent_http_review or empty_render',
])
loaded = [name for name, value in sys.modules.items() if name.startswith('nana_core.') and
          getattr(value, '__file__', None) and Path(value.__file__).is_relative_to(slot / 'src')]
assert len(loaded) > 100
print(f'Installed Core modules imported: {len(loaded)}', flush=True)
sys.exit(result)
