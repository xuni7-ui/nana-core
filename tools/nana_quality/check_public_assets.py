"""Check that the public Nana Space tree contains only recorded asset bytes."""

from hashlib import file_digest
from pathlib import Path
import subprocess


APP = Path("apps/nana-space")
MANIFEST = APP / "docs/public-assets.sha256"
MEDIA_SUFFIXES = frozenset("""
    .apng .avif .bmp .gif .heic .ico .jpeg .jpg .png .svg .tif .tiff .webp
    .aac .flac .m4a .mp3 .mp4 .ogg .opus .wav .webm
    .otf .ttf .woff .woff2 .psd .glb .gltf .moc3 .zip .apk .ipa
""".split())


def is_asset(path: Path) -> bool:
    native_resource = path.suffix.lower() == ".xml" and any(
        part.startswith(("drawable", "mipmap")) for part in path.parts
    )
    return path.suffix.lower() in MEDIA_SUFFIXES or native_resource


def main() -> None:
    expected = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        path = APP / name
        if path in expected:
            raise SystemExit(f"Duplicate public asset record: {path}")
        expected[path] = digest
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", str(APP)])
    tracked = {Path(name.decode()) for name in paths.split(b"\0") if name}
    assets = {path for path in tracked if is_asset(path)}
    failures = [f"Unrecorded public asset: {path}" for path in sorted(assets - expected.keys())]
    failures += [f"Stale public asset record: {path}" for path in sorted(expected.keys() - assets)]
    for path in sorted(assets & expected.keys()):
        if path.is_symlink() or not path.is_file():
            failures.append(f"Public asset must be a regular file: {path}")
            continue
        with path.open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != expected[path]:
                failures.append(f"Public asset digest mismatch: {path}")
    if failures:
        raise SystemExit("\n".join(failures))
    print(f"Checked {len(assets)} public asset files")


if __name__ == "__main__":
    main()
