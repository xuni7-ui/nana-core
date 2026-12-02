import hashlib
import json
import os
from pathlib import Path
import sys
import time
import tracemalloc
from uuid import uuid4

from nana_core.actions import OperatorAuthority
from nana_core.continuity import ContinuityStore, IdentityService
from nana_core.continuity import portable

root, original_code = (Path(path) for path in sys.argv[1:])
identity, target = OperatorAuthority(), str(uuid4())
previous = portable.SubjectPackageService
baseline = {'__name__': f'{portable.__package__}.portable_baseline', '__package__': portable.__package__}
exec(compile(original_code.read_text(), str(original_code), 'exec'), baseline)
source = root / 'original' / 'self.db'

def measure(call):
    tracemalloc.start()
    start = time.monotonic()
    try:
        result = call()
        return result, tracemalloc.get_traced_memory()[1], round(time.monotonic() - start, 4)
    finally:
        tracemalloc.stop()

with ContinuityStore(source, schema_target=13) as store:
    IdentityService(store, identity)
    payload = os.urandom(4 * 1024 * 1024)
    checksum = hashlib.sha256(payload).hexdigest()
    with store.transaction('synthetic.transfer_benchmark') as tx:
        artifact_id = tx.artifact(payload)
    del payload
    results = []
    for label, service_type, controller, inspect in (
        ('before', baseline['SubjectPackageService'], baseline['PortableTransferAuthority'], baseline['verify_package']),
        ('after', previous, portable.PortableTransferAuthority, portable.inspect_package),
    ):
        path = root / (label + '.zip')
        active_controller = controller()
        package, export_peak, export_seconds = measure(lambda: service_type(store, active_controller).export(
            path, destination_id=target, source_commit='7704ed0391c73cb9c468491b26035dbff90d6e8c',
            authority=active_controller
        ))
        preflight, inspect_peak, inspect_seconds = measure(lambda: inspect(path, expected_sha256=package['sha256']))
        del preflight
        imported = root / (label + '-receive')
        dest = controller(destination_id=target, destination_root=imported)
        db, import_peak, import_seconds = measure(lambda: service_type.import_quarantined(
            path, imported, expected_sha256=package['sha256'], destination_id=target, authority=dest
        ))
        with ContinuityStore(db, schema_target=13) as restored:
            assert restored.identity == store.identity
            assert hashlib.sha256(restored.artifact(artifact_id)).hexdigest() == checksum
        results.append({'version':label,'archive_bytes':path.stat().st_size,'archive_sha256':package['sha256'],
                        'export_peak_python_bytes':export_peak,'export_seconds':export_seconds,
                        'inspect_peak_python_bytes':inspect_peak,'inspect_seconds':inspect_seconds,
                        'import_peak_python_bytes':import_peak,'import_seconds':import_seconds})
    print(json.dumps({'results':results,'same_archive_bytes':results[0]['archive_sha256']==results[1]['archive_sha256'],
                      'current_identity_equal':True,'artifact_hash_equal':True},indent=2))
