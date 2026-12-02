import json
from pathlib import Path
import sys
import tempfile
import tracemalloc

from nana_core.continuity import privacy

legacy_code = Path(sys.argv[1])
legacy = {'__name__': f'{privacy.__package__}.privacy_baseline', '__package__': privacy.__package__}
exec(compile(legacy_code.read_text(), str(legacy_code), 'exec'), legacy)
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'anchor.json'
    fixture = {'schema_version': 1, 'intents': [], 'synthetic_label': '海'}
    path.write_text(json.dumps(fixture, ensure_ascii=False), encoding='utf-8')
    results = {}
    for name, read in (('before', legacy['_load']), ('after', privacy._load)):
        tracemalloc.start()
        body = read(path)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert body == fixture
        results[name] = peak
    print(json.dumps({'file_bytes': path.stat().st_size, 'python_peak_bytes': results,
                      'parsed_content_equal': True}, indent=2))
