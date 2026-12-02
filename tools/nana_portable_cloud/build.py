"""Build from an exact committed allowlist, never a workspace/database copy."""

import argparse
import ast
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

REPO = Path(__file__).resolve().parents[2]
DEPENDENCIES = {
    "pydantic": "2.13.4",
    "pydantic-core": "2.46.4",
    "annotated-types": "0.8.0",
    "typing-extensions": "4.16.0",
    "typing-inspection": "0.4.3",
}
FEATURE_DEPENDENCIES = {
    "HOST_VAULT": {"cryptography": "50.0.0", "cffi": "2.1.1", "pycparser": "3.0"},
    "PUBLIC_VIDEO_FRAMES": {"pillow": "12.3.0"},
    # Optional existing platform SDK; keep aligned with requirements-nanalink.lock.
    # Selecting it installs dependencies only, never enables accounts or sends.
    "NANALINK": {
        "aiohttp": "3.14.3", "aiohappyeyeballs": "2.7.1", "aiosignal": "1.4.0",
        "attrs": "26.1.0", "frozenlist": "1.8.0", "multidict": "6.9.1",
        "propcache": "0.5.4", "yarl": "1.25.1", "idna": "3.20",
        "cryptography": "50.0.0", "cffi": "2.1.1", "pycparser": "3.0", "qrcode": "8.2",
    },
}


def git(*args, **kwargs):
    return subprocess.check_output(["git", *args], cwd=REPO, **kwargs)


MANIFEST_PATH = "packaging/portable/runtime-files.txt"
UNPACK_PATH = "tools/nana_portable_cloud/unpack.py"


def committed_tree(commit):
    raw = git("ls-tree", "-rz", commit, "--", "src/nana_core", "packaging/portable", UNPACK_PATH)
    tree = {}
    for entry in raw.split(b"\0")[:-1]:
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        tree[name.decode()] = mode, kind, oid
    return tree


def read_committed_blobs(tree, names):
    objects = []
    for name in names:
        if name not in tree:
            raise ValueError("RUNTIME_SOURCE_MISSING: " + name)
        mode, kind, oid = tree[name]
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError("SOURCE_SYMLINK_DENIED")
        objects.append(oid)

    data = io.BytesIO(subprocess.check_output(
        ["git", "cat-file", "--batch"], input=b"".join(oid + b"\n" for oid in objects), cwd=REPO
    ))
    blobs = {}
    for name, oid in zip(names, objects, strict=True):
        header = data.readline().split()
        if len(header) != 3 or header[:2] != [oid, b"blob"]:
            raise ValueError("RUNTIME_BLOB_UNAVAILABLE: " + name)
        size = int(header[2])
        blobs[name] = data.read(size)
        if len(blobs[name]) != size or data.read(1) != b"\n":
            raise ValueError("RUNTIME_BLOB_TRUNCATED: " + name)
    return blobs


def runtime_manifest(commit):
    return parse_runtime_manifest(git("show", commit + ":" + MANIFEST_PATH))


def parse_runtime_manifest(raw):
    lines = raw.decode().splitlines()
    names = [line for line in lines if line and not line.startswith("#")]
    if len(names) != len(set(names)) or any(
        not n.startswith("src/nana_core/") or ".." in Path(n).parts or Path(n).suffix not in {".py", ".sql"}
        for n in names
    ):
        raise ValueError("RUNTIME_MANIFEST_INVALID")
    return names


def internal_imports(name, source):
    """Yield direct module targets and possible submodules from import syntax."""
    module = name.removeprefix("src/").removesuffix(".py").replace("/", ".")
    package = module.removesuffix(".__init__") if module.endswith(".__init__") else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(source, filename=name)):
        if isinstance(node, ast.Import):
            yield from ((alias.name, True) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = (
                importlib.util.resolve_name("." * node.level + (node.module or ""), package)
                if node.level
                else node.module or ""
            )
            yield base, False
            yield from ((base + "." + alias.name, False) for alias in node.names)


def verify_runtime_closure(selected, all_names, read):
    """Resolve static internal imports and separately declared dynamic assets."""
    chosen = set(selected)
    available = set(all_names)
    for name in selected:
        if not name.endswith(".py"):
            continue
        for target, explicit in internal_imports(name, read(name)):
            if target != "nana_core" and not target.startswith("nana_core."):
                continue
            module_path = "src/" + target.replace(".", "/")
            candidates = (module_path + ".py", module_path + "/__init__.py")
            if explicit and candidates[0] not in available:
                prefix = module_path + "/"
                if not any(path.startswith(prefix) for path in available) or not any(
                    path.startswith(prefix) for path in chosen
                ):
                    raise ValueError("RUNTIME_IMPORT_MISSING: " + target)
            for dependency in candidates:
                if dependency in available and dependency not in chosen:
                    raise ValueError("RUNTIME_IMPORT_MISSING: " + dependency)
    for asset in (
        "continuity/hands/server.py",
        "continuity/hands/browser.py",
        "continuity/open_agency/skill_runner.py",
    ):
        if "src/nana_core/" + asset not in chosen:
            raise ValueError("RUNTIME_DYNAMIC_ASSET_MISSING")


def build(destination, wheels, revision="HEAD", *, features=()):
    if len(set(features)) != len(features) or set(features) - set(FEATURE_DEPENDENCIES):
        raise ValueError("RUNTIME_FEATURE_INVALID")
    dependencies = dict(DEPENDENCIES)
    for feature in sorted(features):
        dependencies.update(FEATURE_DEPENDENCIES[feature])
    destination = Path(destination).absolute()
    if destination.exists() or destination.resolve() != destination:
        raise ValueError("CLEAN_BUILD_DESTINATION_REQUIRED")
    commit = git("rev-parse", revision + "^{commit}").decode().strip()
    epoch = int(git("show", "-s", "--format=%ct", commit))
    tree = committed_tree(commit)
    manifest = read_committed_blobs(tree, [MANIFEST_PATH])
    selected = parse_runtime_manifest(manifest[MANIFEST_PATH])
    packaging = [name for name in tree if name.startswith("packaging/portable/") and name != MANIFEST_PATH]
    sources = read_committed_blobs(tree, [*selected, *packaging, UNPACK_PATH])
    storage_source = sources.get("src/nana_core/storage/development_schema.py", b"")
    cold_contract = int(b"ACTIVE_COLD_LAYOUT = 14" in storage_source)
    if b"COMPACT_COLD_LAYOUT = 15" in storage_source:
        cold_contract = 2
    secret_contract = 1
    secret_source = sources.get("src/nana_core/life/secret_binding.py", b"")
    for node in ast.parse(secret_source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SUPPORTED_FD_CONTRACT_VERSION" for t in node.targets):
            secret_contract = ast.literal_eval(node.value)
            if type(secret_contract) is not int or secret_contract not in {1, 2}:
                raise ValueError("SECRET_BINDING_CONTRACT_INVALID")
    verify_runtime_closure(selected, tree, lambda name: sources[name].decode())
    root = destination / "nana-first-life-portable-v1"
    root.mkdir(parents=True, mode=0o700)
    for name in [*selected, *packaging, MANIFEST_PATH]:
        target = name.removeprefix("packaging/portable/")
        path = root / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((manifest if name == MANIFEST_PATH else sources)[name])
        path.chmod(0o755 if target == "nana" or target.endswith(".sh") else 0o644)
    lock = []
    wheelroot = root / "wheelhouse"
    wheelroot.mkdir()
    for package, version in dependencies.items():
        candidates = list(Path(wheels).glob(package.replace("-", "_") + "-" + version + "-*.whl"))
        if len(candidates) != 1:
            raise ValueError("EXACT_WHEEL_REQUIRED")
        p = candidates[0]
        raw = p.read_bytes()
        (wheelroot / p.name).write_bytes(raw)
        lock.append(package + "==" + version + " --hash=sha256:" + hashlib.sha256(raw).hexdigest())
    (root / "requirements.lock").write_text("\n".join(lock) + "\n")
    (root / "runtime-boundary.json").write_text(
        json.dumps(
            {
                "format": "REVIEWED_RUNTIME_FILES_V1",
                "runtime_source_assets": selected,
                "static_import_closure": "VERIFIED",
                "dynamic_assets": ["hands.server", "hands.browser", "open_agency.skill_runner"],
                "development_lab_in_runtime": False,
                "demo_default_start": False,
                "optional_capabilities": [
                    "PROVIDER_PORTS",
                    "CONTROLLED_HANDS",
                    "LEARNING",
                    "CODE_SKILL_SANDBOX",
                    "PRECISION_CHECKPOINT",
                ],
                "qualification_tools": "SEPARATE_ARTIFACT",
            },
            indent=2,
        )
        + "\n"
    )
    (root / "runtime.json").write_text(
        json.dumps(
            {
                "bundle_version": 1,
                "source_commit": commit,
                "schema_version": 13,
                **({"active_cold_contract": cold_contract} if cold_contract else {}),
                "supported_platform": "Linux x86_64 / CPython3.12 / glibc>=" + ("2.34" if "cryptography" in dependencies else "2.27" if "pillow" in dependencies else "2.17"),
                "build_timestamp": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
                "timestamp_policy": "SOURCE_COMMIT_TIMESTAMP_REPRODUCIBLE",
                "dependencies": dependencies,
                "features": sorted(features),
                "secret_binding_contract": secret_contract,
                "archive_ingress_contract": 1 if 'src/nana_core/migration/archive_ingress.py' in sources else 0,
                "bilibili_life_contract": 1 if 'src/nana_core/life/bilibili_life.py' in sources else 0,
                "platform_runtime_contract": 1 if 'src/nana_core/life/platform_runtime.py' in sources else 0,
                "private_context_contract": int(b'PRIVATE_CONTEXT' in sources.get('src/nana_core/life/live_api/contracts.py', b'')),
                "real_provider_calls": 0,
            },
            indent=2,
        )
        + "\n"
    )
    pattern = re.compile(rb"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError("BUNDLE_SYMLINK_DENIED")
        if p.is_file() and p.suffix != ".whl" and pattern.search(p.read_bytes()):
            raise ValueError("BUNDLE_SECRET_LITERAL")
    paths = sorted(p for p in root.rglob("*") if p.is_file())
    (root / "SHA256SUMS").write_text(
        "".join(
            hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(root).as_posix() + "\n" for p in paths
        )
    )
    archive = destination / "nana-first-life-portable-v1.tar.gz"
    with (
        archive.open("wb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as tar,
    ):
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            raw = p.read_bytes()
            info = tarfile.TarInfo("nana-first-life-portable-v1/" + p.relative_to(root).as_posix())
            info.size = len(raw)
            # Generated metadata/wheels otherwise inherit the host's umask,
            # making identical committed inputs produce different archives.
            relative = p.relative_to(root).as_posix()
            info.mode = 0o755 if relative == "nana" or relative.endswith(".sh") else 0o644
            info.mtime = epoch
            tar.addfile(info, io.BytesIO(raw))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(checksum + "  " + archive.name + "\n")
    unpack = destination / "nana-unpack.py"
    unpack.write_bytes(sources[UNPACK_PATH])
    return {
        "archive": str(archive),
        "sha256": checksum,
        "source_commit": commit,
        "bundle_files": len(paths) + 1,
        "new_provider_calls": 0,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--wheels", type=Path, required=True)
    p.add_argument("--revision", default="HEAD")
    p.add_argument("--feature", action="append", choices=sorted(FEATURE_DEPENDENCIES), default=[])
    a = p.parse_args()
    print(json.dumps(build(a.output, a.wheels, a.revision, features=a.feature), indent=2))


if __name__ == "__main__":
    main()
