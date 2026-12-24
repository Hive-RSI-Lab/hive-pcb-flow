#!/bin/bash
# Build KRB-Renderer's krbr for Linux: its source, linux.patch, and the
# libraries it loads, put where `render.py --ray` looks for them.
#
#     scripts/lib/krb_renderer_0_2_3/build.sh [DIR]
#
# DIR: krb-renderer/ in the tools folder (HWDE_TOOLS_DIR) unless given.
# x86_64 with Ubuntu 26.04's packages: OpenCascade 7.9 and glslc are
# downloaded and unpacked, not installed, so it needs no root. It does need
# git, curl, g++, bubblewrap, and cargo from https://rustup.rs (rustup fetches
# the pinned Rust). Takes 2 to 5 minutes; 2.3 GB while it builds, Rust's own
# tools included, and 110 MB after.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dest=${1:-${HWDE_TOOLS_DIR:?set HWDE_TOOLS_DIR or say where: build.sh DIR}/krb-renderer}
for t in git curl g++ bwrap cargo apt-get dpkg-deb; do
  command -v "$t" >/dev/null || { echo "build.sh: needs $t" >&2; exit 1; }
done
work=$(mktemp -d "${TMPDIR:-/tmp}/krbr-build.XXXXXX")
trap 'rm -rf "$work"' EXIT
out=$work/out
mkdir -p "$out/bin/dll/step" "$out/bin/dll/oidn" "$work/pkg" "$work/deb"

echo "build.sh: source"
git init -q "$work/src"
cd "$work/src"
git fetch -q --depth 1 https://github.com/kagurasanagi/KRB-Renderer \
  2744430f7b467c133e2f717e13aae60d204f830b
git checkout -q FETCH_HEAD
git apply "$here/linux.patch"

echo "build.sh: OpenCascade and glslc"
cd "$work/deb"
apt-get -o Acquire::ForceHash=SHA256 --print-uris -qq download glslc libglm-dev \
  libocct-{foundation,modeling-data,modeling-algorithms,visualization,ocaf,data-exchange}-{dev,7.9} \
  > urls                             # 'URL' FILE SIZE SHA256:HASH
while read -r url _ _ sum; do
  curl -fsSL --retry 3 -o p.deb "$(tr -d "'" <<< "$url")"
  echo "${sum#SHA256:}  p.deb" | sha256sum -c --quiet
  dpkg-deb -x p.deb "$work/pkg"
done < urls
inc=$work/pkg/usr/include
lib=$work/pkg/usr/lib/x86_64-linux-gnu

echo "build.sh: OpenImageDenoise, the denoiser"
curl -fsSL --retry 3 -o "$work/oidn.tgz" \
  https://github.com/RenderKit/oidn/releases/download/v2.5.0/oidn-2.5.0.x86_64.linux.tar.gz
echo "254a8355856f8cd433edb7dd832b5fb02e7157d073f7d22e331ce06533fb491f  $work/oidn.tgz" |
  sha256sum -c --quiet
mkdir "$work/oidn"
tar xzf "$work/oidn.tgz" -C "$work/oidn" --strip-components=1
cp -a "$work"/oidn/lib/libOpenImageDenoise{.so.2*,_core.so*,_device_cpu.so*,_device_cuda.so*} \
  "$work"/oidn/lib/libtbb.so.12* "$out/bin/dll/oidn/"
ln -s oidn "$out/bin/dll/lib"        # they look for each other in ../lib
if ldd "$out/bin/dll/oidn/libOpenImageDenoise.so.2" | grep "not found"; then
  echo "build.sh: the denoiser would not load, and pictures would be grainy" >&2
  exit 1
fi

echo "build.sh: the STEP reader"
cd "$work/src/step_dll"
tk=(DESTEP XCAF LCAF CAF RWMesh Mesh BRep TopAlgo Math ernel DE XSBase G3d GeomBase)
g++ -std=c++20 -O2 -fPIC -shared -DKRBR_STEP_EXPORTS -I. -I"$inc" \
  -I"$inc/opencascade" krbr_step.cpp mesh_file.cpp \
  -o "$out/bin/dll/step/libkrbr_step.so" -L"$lib" \
  -Wl,-rpath,'$ORIGIN' -Wl,--disable-new-dtags "${tk[@]/#/-lTK}"
LD_LIBRARY_PATH=$lib ldd "$out/bin/dll/step/libkrbr_step.so" > "$work/ldd"
if grep "not found" "$work/ldd"; then
  echo "build.sh: install the packages these libraries are in" >&2; exit 1
fi
awk '$3 ~ /\/libTK/ {print $3}' "$work/ldd" |
  xargs cp -L -t "$out/bin/dll/step/"

echo "build.sh: krbr"
cd "$work/src/rust"
GLSLC=$work/pkg/usr/bin/glslc cargo build --release --locked -p krbr --bin krbr -j "${JOBS:-4}"
strip -o "$out/bin/krbr" target/release/krbr
install -m 755 "$here/krbr" "$out/krbr"
cp "$here/LICENSE" "$out/LICENSE"

mkdir -p "$dest"
cp -a --remove-destination "$out/." "$dest/"
cd "$work" && "$dest/krbr" --help > /dev/null      # the launcher works here
echo "build.sh: done: $dest/krbr"
