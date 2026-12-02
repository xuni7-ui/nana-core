from importlib import import_module, util
from pathlib import Path
import sys
import pytest

slot, checkout = (Path(arg).resolve() for arg in sys.argv[1:])
assert Path(sys.prefix) == slot / '.venv'
for name in ('nana_core.continuity.autonomy.relationships',
             'nana_core.continuity.relational.deliberation', 'nana_core.presence.runtime'):
    module = import_module(name)
    assert Path(module.__file__).is_relative_to(slot / 'src')
name = 'nana_core.presence.fixtures'
fixture = util.spec_from_file_location(name, checkout / 'src/nana_core/presence/fixtures.py')
module = util.module_from_spec(fixture)
sys.modules[name] = module
fixture.loader.exec_module(module)
print('Qualified application code from the installed ec2719c7 Core', flush=True)
sys.exit(pytest.main([
    '-q', '-p', 'no:cacheprovider', '--tb=short', '--basetemp', str(slot.parent / 'pytest-longitudinal'),
    str(checkout / 'tests/person_self/test_relational_cognitive_choice.py'), '-k', 'current_agreements',
]))
