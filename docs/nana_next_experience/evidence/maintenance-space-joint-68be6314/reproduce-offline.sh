#!/usr/bin/env bash
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source_commit=6694b50314db7dd1332a4666074a3b9c22a4671c
checksums="$here/SHA256SUMS"

usage() {
    printf 'Usage: %s [--pair SOURCE_SHA CHECKSUM_FILE] NEW_OUTPUT_DIRECTORY\n' "$0"
    printf '       %s [--pair SOURCE_SHA CHECKSUM_FILE] --verify EXISTING_DELIVERY_DIRECTORY\n' "$0"
}

verify_delivery() (
    cd -- "$1"
    sha256sum --check --strict "$checksums"
    cmp SHA256SUMS "$checksums"
)

if [[ ${1:-} == --pair ]]; then
    if [[ $# -lt 4 || ! $2 =~ ^[0-9a-f]{40}$ ]]; then
        usage >&2
        exit 2
    fi
    source_commit=$2
    checksums=$(realpath -e -- "$3")
    shift 3
fi

if [[ ${1:-} == --help ]]; then
    usage
    exit 0
fi
if [[ ${1:-} == --verify && $# == 2 ]]; then
    verify_delivery "$2"
    exit 0
fi
if [[ $# != 1 || $1 == -* ]]; then
    usage >&2
    exit 2
fi

out=$(realpath -m -- "$1")
test -d "$(dirname -- "$out")"
if [[ -e $out || -L $out ]]; then
    printf 'Output directory must be new: %s\n' "$out" >&2
    exit 2
fi

repo=$(git -C "$here" rev-parse --show-toplevel)
cd -- "$repo"
git diff --exit-code "$source_commit" -- tools/nana_portable_cloud
epoch=$(git show -s --format=%ct "$source_commit")
umask 077
scratch=$(mktemp -d -- "$(dirname -- "$out")/.nana-${source_commit:0:8}.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

python3.12 -m pip --isolated --disable-pip-version-check download --require-hashes --no-deps --only-binary=:all: \
    --dest "$scratch/wheels" --requirement "$here/wheels-6694b503.lock"
python3.12 -B tools/nana_portable_cloud/build.py --revision "$source_commit" \
    --wheels "$scratch/wheels" --output "$scratch/core" \
    --feature HOST_VAULT --feature NANALINK --feature PUBLIC_VIDEO_FRAMES

git archive "$source_commit" apps/nana-space | tar -xf - -C "$scratch"
(
    cd -- "$scratch/apps/nana-space"
    env -u NODE_ENV npm ci --include=dev --no-audit --no-fund
    env -u NODE_ENV -u VITE_NANA_DELIVERY npm run build
)

mkdir -- "$scratch/delivery"
mv -- "$scratch/core/nana-first-life-portable-v1.tar.gz" "$scratch/delivery/core.tar.gz"
mv -- "$scratch/core/nana-unpack.py" "$scratch/delivery/nana-unpack.py"
mv -- "$scratch/apps/nana-space/dist" "$scratch/nana-space-web"
LC_ALL=C tar --sort=name --mtime="@$epoch" --format=ustar --owner=0 --group=0 \
    --numeric-owner --mode='u+rwX,go=' -C "$scratch" -cf - nana-space-web \
    | gzip -n > "$scratch/delivery/web.tar.gz"
cp -- "$checksums" "$scratch/delivery/SHA256SUMS"
verify_delivery "$scratch/delivery"
mv -T -- "$scratch/delivery" "$out"
printf 'Verified delivery: %s\n' "$out"
