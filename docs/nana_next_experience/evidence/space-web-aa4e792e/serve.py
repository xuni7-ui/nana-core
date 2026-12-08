"""Inject one volatile receipt-body eviction in the existing DEV fixture."""
import runpy
import socket
import sys
from pathlib import Path
from unittest.mock import patch

from nana_core.life.live_api import bridge, server

core, package_src, work, web_root = map(Path, sys.argv[1:])
assert {name for _, name in socket.if_nameindex()} == {"lo"}
assert all(Path(module.__file__).resolve().is_relative_to(package_src)
           for module in (bridge, server))

original_receipt = bridge.GatewayService._receipt
eviction = work / "evict-receipt.fixture"

def read_after_eviction(service, key, principal):
    if eviction.is_file() and eviction.read_text().strip() == key:
        assert service.ledger.volatile.pop(key, None), "Expected the original cached body"
        eviction.unlink()
    return original_receipt(service, key, principal)

runner = core / "tools/nana_first_life_android_v2/dev_serve.py"
sys.argv = [str(runner), "--work", str(work), "--port", "14379",
            "--web-root", str(web_root), "--synthetic-sequence"]
with patch.object(bridge.GatewayService, "_receipt", read_after_eviction):
    runpy.run_path(str(runner), run_name="__main__")
