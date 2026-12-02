from hashlib import file_digest
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tracemalloc
from types import SimpleNamespace

from nana_core.life.application import LifeApplication
from nana_core.life import portable_runtime
from tools.nana_portable_cloud.build import DEPENDENCIES

run, checkout = (Path(arg).resolve() for arg in sys.argv[1:3])
variant = sys.argv[3]
root = run / 'rehearsal-host-v2'
home = run / 'rehearsal-subject-v2'
if variant == 'prepare':
    root.mkdir()
    shutil.copytree(checkout / 'packaging/portable/materials', root / 'materials')
    (root / 'runtime.json').write_text(json.dumps({'source_commit':subprocess.check_output(('git','rev-parse','HEAD'),cwd=checkout,text=True).strip(),'dependencies':DEPENDENCIES}))
    portable_runtime.initialize(root, home)
    with LifeApplication(home) as app:
        app.pause()
        store = app.runtime.store
        body = b'x' * (8 * 1024 * 1024)
        for index in range(6):
            with store.transaction('synthetic.backup-memory-budget', {'index':index}) as tx:
                tx.artifact(body[:-1]+bytes([index]))
    sys.exit(0)
mode = sys.argv[4]
assert variant in {'before','after'} and mode in {'ordinary','cold'}
if variant == 'before':
    original = run / 'original_runtime.py'
    exec(compile(original.read_bytes(), portable_runtime.__file__, 'exec'), vars(portable_runtime))
destination = run / 'rehearsal-copies-v2' / f'{variant}-{mode}.sqlite'
tracemalloc.start()
started = time.perf_counter()
result = portable_runtime.execute(root, SimpleNamespace(command='backup',home=home,output=destination,cold=mode=='cold'))
elapsed = time.perf_counter() - started
_, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
with destination.open('rb') as stream:
    assert result['sha256']==file_digest(stream, 'sha256').hexdigest()
assert not result['runnable']
if mode == 'cold':
    assert result['sha256']==json.loads(destination.with_name(destination.name+'.cold.json').read_text())['sha256']
print(json.dumps({'revision':variant,'mode':mode,'file_bytes':destination.stat().st_size,
                  'python_tracemalloc_peak_bytes':peak,'elapsed_seconds':round(elapsed,4),
                  'verified_file_sha256':result['sha256'],'quarantined':not result['runnable']}))
