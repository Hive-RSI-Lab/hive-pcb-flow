#!/bin/bash
# Fetch Kelvin's command line for Linux and put it where board_diff.py looks.
#
#     scripts/lib/kelvin_0_2_3/fetch.sh [DIR]
#
# DIR: kelvin/ in the tools folder (HWDE_TOOLS_DIR) unless given.
# x86_64 with glibc 2.34 or newer (Rocky Linux 9's). It needs curl, tar, xz,
# python3 and bubblewrap, and no root. It downloads 107 MB and keeps 10.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dest=${1:-${HWDE_TOOLS_DIR:?set HWDE_TOOLS_DIR or say where: fetch.sh DIR}/kelvin}
for t in curl tar xz python3 bwrap; do
  command -v "$t" >/dev/null || { echo "fetch.sh: needs $t" >&2; exit 1; }
done
work=$(mktemp -d "${TMPDIR:-/tmp}/kelvin-fetch.XXXXXX")
trap 'rm -rf "$work"' EXIT

curl -fsSL --retry 3 -o "$work/k.tar.xz" \
  https://github.com/hridaya423/kelvin/releases/download/v0.2.3/Kelvin-linux-x86_64.tar.xz
echo "9a0976bf3a5375caef2b8e293b9951276436a41cc0c24255acb0047914214ec8  $work/k.tar.xz" |
  sha256sum -c --quiet
mkdir "$work/out"
app=Kelvin/app-0.2.3
tar xJf "$work/k.tar.xz" -C "$work/out" --strip-components=2 \
  $app/bin/kelvin $app/VERSION $app/KELVIN-PACKAGE $app/share/doc/kelvin/licenses
python3 -I "$here/older_glibc.py" "$work/out/bin/kelvin"      # so it starts on 2.34
install -m 755 "$here/kelvin" "$work/out/kelvin"

mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
cp -a --remove-destination "$work/out/." "$dest/"
cd "$work" && "$dest/kelvin" --version > /dev/null      # the launcher works here
echo "fetch.sh: done: $dest/kelvin"
