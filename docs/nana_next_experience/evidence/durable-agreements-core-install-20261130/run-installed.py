import importlib
import importlib.util
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.continuity.autonomy.relationships',
             'nana_core.continuity.relational.deliberation',
             'nana_core.continuity.retrieval_growth'):
    module = importlib.import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')

# The synthetic input builder is test-only. Core business imports use the slot.
fixture_name = 'nana_core.presence.fixtures'
fixture = importlib.util.spec_from_file_location(fixture_name, checkout / 'src/nana_core/presence/fixtures.py')
module = importlib.util.module_from_spec(fixture)
sys.modules[fixture_name] = module
fixture.loader.exec_module(module)
print('Relationship, deliberation and learning loaded from the install slot', flush=True)

tests = checkout / 'tests'
result = pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(slot.parent / 'pytest'),
    str(tests / 'affective_autonomy/test_relationship_privacy.py'),
    str(tests / 'person_self/test_relational_cognitive_choice.py'),
    str(tests / 'independent_life/test_retrieval_growth.py'),
    str(tests / 'independent_life/test_retrieval_growth_expanded.py'),
    '-k', ('live_boundary or erasing_a_boundary_revision or social_boundary_is_not_manager or '
           'current_agreements or restart_recovers_the_original_proposal or unfinished_note_study or '
           'unknown_practice_is_parked or expanded_original_g_requires_new_qualification'),
])
modules = {name: Path(module.__file__) for name, module in sys.modules.items()
           if name.startswith('nana_core.') and getattr(module, '__file__', None)}
outside = {name for name, location in modules.items() if not location.is_relative_to(slot / 'src')}
assert outside == {fixture_name}
assert len(modules) > 100
print(f'Installed Core modules imported: {len(modules)-1}. Checkout supplied one synthetic fixture.')
sys.exit(result)
