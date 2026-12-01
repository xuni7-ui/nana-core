"""List committed source ownership or resolve Nana Core module imports."""

import argparse
import ast
from collections import defaultdict
import json
from pathlib import PurePosixPath

from tools.nana_portable_cloud.build import (
    MANIFEST_PATH,
    committed_tree,
    git,
    internal_imports,
    read_committed_blobs,
    runtime_manifest,
)

ARCHIVE_ROOTS = {"artifacts", "CLOUD_DEPLOY_HANDOFF", "NANA_CORE_LIVING_V4_RELEASE"}
COMPATIBILITY_MODULES = {
    "src/nana_core/initiative.py",
    "src/nana_core/memory.py",
    "src/nana_core/runtime.py",
}


PREFIX_CATEGORIES = (
    ("third_party", ("materials/iris_customizations/", "patches/astrbot/")),
    ("historical", ("docs/archive/", "docs/ADR/")),
    ("research", ("tools/nana_next_experience/experiments/", "docs/oss_architecture_harvest_01/")),
    ("compatibility", ("src/bili_agent/", "src/plugins/", "src/c5v/", "bridge/")),
    ("core_outside_portable_manifest", ("src/nana_core/",)),
    ("nana_space", ("apps/nana-space/",)),
)
ROOT_CATEGORIES = {
    **dict.fromkeys(ARCHIVE_ROOTS, "release_assets"),
    **dict.fromkeys(("tests", "tools", "packaging", "deployment", ".github"), "engineering"),
    **dict.fromkeys(("PROJECT_BRAIN", "manifests", "upstream", "materials", "patches"), "governance"),
    "contracts": "contracts",
    "docs": "documentation",
}


def classify(path, runtime_files):
    parts = PurePosixPath(path).parts
    root = parts[0]
    if path == "tools/nana_living_release_v4/compatibility/af584900.core.tar.gz":
        return "release_assets"
    if path.endswith("/gradle-wrapper.jar"):
        return "third_party"
    if path == "src/nana_core/nanalink/_c4_source.py" or (
        root in {"apps", "docs", "contracts"} and path.endswith((".generated.ts", ".xml"))
    ):
        return "generated"
    if root == "docs" and any(part in {"evidence", "previews"} or part.endswith("_evidence") for part in parts):
        return "evidence"
    if path in COMPATIBILITY_MODULES:
        return "compatibility"
    if path in runtime_files:
        return "portable_core"
    for category, prefixes in PREFIX_CATEGORIES:
        if path.startswith(prefixes):
            return category
    return ROOT_CATEGORIES.get(root, "documentation" if path.endswith(".md") else "configuration")


def inventory(commit, prefix, include_files):
    rows = defaultdict(lambda: {"files": 0, "bytes": 0})
    files = []
    tree = committed_tree(commit)
    runtime_files = set(runtime_manifest(commit)) if MANIFEST_PATH in tree else set()
    raw = git("ls-tree", "-rlz", commit)
    for entry in raw.split(b"\0")[:-1]:
        metadata, encoded_path = entry.split(b"\t", 1)
        mode, kind, oid, size = metadata.split()
        path = encoded_path.decode()
        if prefix and path != prefix and not path.startswith(prefix + "/"):
            continue
        group = classify(path, runtime_files)
        count = int(size) if kind == b"blob" else 0
        rows[group]["files"] += 1
        rows[group]["bytes"] += count
        if include_files:
            files.append({"path": path, "category": group, "bytes": count, "oid": oid.decode(), "mode": mode.decode()})
    result = {"commit": commit, "categories": dict(rows)}
    if include_files:
        result["files"] = files
    return result


def module_index(commit, target):
    tree = committed_tree(commit)
    paths = {}
    for path in tree:
        if path.startswith("src/nana_core/") and path.endswith(".py"):
            name = path.removeprefix("src/").removesuffix(".py").replace("/", ".").removesuffix(".__init__")
            paths[name] = path
    if target not in paths:
        raise ValueError("UNKNOWN_MODULE: " + target)
    contents = read_committed_blobs(tree, list(paths.values()))
    imports = {
        name: sorted(
            {
                dependency
                for dependency, _ in internal_imports(path, contents[path])
                if dependency in paths and dependency != name
            }
        )
        for name, path in paths.items()
    }
    return {
        "commit": commit,
        "module": target,
        "path": paths[target],
        "portable": MANIFEST_PATH in tree and paths[target] in runtime_manifest(commit),
        "imports": imports[target],
        "definitions": [
            {"name": node.name, "line": node.lineno}
            for node in ast.parse(contents[paths[target]]).body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        ],
        "imported_by": sorted(name for name, dependencies in imports.items() if target in dependencies),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--path", default="", help="Restrict inventory to a tracked file or directory")
    parser.add_argument("--files", action="store_true", help="Include individual tracked entries")
    parser.add_argument("--module", help="Show static imports and callers of a fully qualified Core module")
    args = parser.parse_args()
    if args.module and (args.path or args.files):
        parser.error("--module cannot be combined with --path or --files")
    commit = git("rev-parse", "--verify", "--end-of-options", args.revision + "^{commit}").decode().strip()
    result = module_index(commit, args.module) if args.module else inventory(commit, args.path.rstrip("/"), args.files)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
