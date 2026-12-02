"""Check local targets in current developer and governance guides; no runtime or network access."""
from pathlib import Path
import re
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS = (
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "apps/nana-space/README.md",
    "docs/README.md",
    "docs/guides/deliveries.md",
    "docs/guides/development.md",
    "docs/architecture/source-map.md",
    "docs/reference/history.md",
    "docs/reference/api.md",
    "docs/guides/models.md",
    "docs/nanalink/adapter-development.md",
)


def main():
    missing = []
    checked = 0
    for name in DOCUMENTS:
        document = ROOT / name
        for link in re.findall(r"\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
            if "://" in link or link.startswith("#"):
                continue
            checked += 1
            target = unquote(link.split("#", 1)[0])
            if not (document.parent / target).exists():
                missing.append(f"{name} -> {link}")
    if missing:
        print("Missing local targets:", *missing, sep="\n")
        return 1
    print(f"OK: {checked} local targets checked (external URLs and anchors excluded)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
