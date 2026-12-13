#!/usr/bin/env python3
"""hwde tools: fetch the board tools a Hive without a shared tools folder lacks. No root, nothing outside DIR.

    tools.py [DIR]   install into DIR (default $HWDE_HOME/tools or ~/.cache/hwde/tools):
                       kicad-10.0.6/            KiCad 10.0.6 (official AppImage, unpacked: no FUSE, no root;
                                                its unpack runs with an 8 MB DwarFS cache, not 1.5 GB)
                       freerouting/             freerouting 2.2.4 jar
                       kicad-routing-tools/     KiCadRoutingTools 0.19.0 with its router library
                       jre/                     Temurin 25 JRE, only when no Java 25 or newer is on PATH or here:
                                                Freerouting 2.2.4 needs 25
                       uv/bin/                  uv 0.13.12, only when no uv is on PATH: it builds pcb-flow's venv
                       xvfb/bin/                Debian 12's Xvfb and xauth with their libraries and keymaps,
                                                only when the system has none: KiCad's SWIG paths need a display
                     then print what is still missing.
    tools.py --check [DIR]       print what is there and what is missing; exit 1 if any is missing.
    tools.py --only NAME [DIR]   the same for one tool (pcb-flow fetches uv this way on first use).

Each download is checked against a sha256 pinned here (KiCad's: the tar whose
minisign signature was verified against KiCad's published key on 2026-11-06;
freerouting's, KiCadRoutingTools', uv's and Temurin's from the GitHub release digests; the
36 Debian packages' from Debian's Packages indexes, whose InRelease signatures
gpgv verified against the Debian archive keyring on 2026-12-02). The Debian
packages come from deb.debian.org, or from snapshot.debian.org once a newer
point release has dropped them there. Standard library only: it runs before any
venv exists. The Xvfb needs glibc 2.35 or newer (Ubuntu 22.04, Debian 12); with
an older one it says so and the system's xvfb package (root, once) is the way.

Platforms: Linux x86_64 gets everything above, and so does Windows through WSL 2
(an x86_64 Linux). Linux aarch64 (an Apple silicon Mac's Linux VM, Windows on
ARM's WSL 2, an ARM server) gets freerouting, the Java and uv; KiCad publishes no
aarch64 AppImage and Debian's Xvfb here is amd64, so KiCad 10 and Xvfb come from
the system, root once (on Ubuntu: KiCad's PPA, ppa:kicad/kicad-10.0-releases),
and it prints that step; KiCadRoutingTools ships no aarch64 router library, so
its router is built from the pinned source with cargo when cargo is on PATH
(rustup, no root; the crates it depends on resolve at build time). Anything
else (macOS, Windows itself) installs nothing: use the platform's own KiCad 10
and set HWDE_KICAD_CLI.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

KICAD = "10.0.6"
KICAD_URL = f"https://kicad-downloads.s3.cern.ch/appimage/stable/kicad-{KICAD}-x86_64.AppImage.tar"
KICAD_SHA = "c05fa6760be64aaf55ff476911ce81272b4efb6241f4d7e2b9fdcdc7efbf5808"
# KiCad's AppImage runtime (uruntime) sizes its DwarFS cache from the whole machine's free memory, not the
# job's cgroup: up to 1.5 GB, with a worker per CPU thread. On 2026-12-02 (20 threads) the default unpack of
# KiCad 10.0.6 held about 1.8 GB of anonymous memory for most of its run: it was OOM-killed in a 1500 MB
# cgroup, and a cold-account setup was killed during it when its job slice filled. A 32 MB cache was
# OOM-killed in 4 of 7 unpacks in 1500 MB jobs with no swap under load. With 8 MB, one worker and
# MALLOC_CONF's decays at 0, ten unpacks in a row in such jobs (1-min load 31 to 72) all gave the same tree,
# byte for byte, in 96 to 162 s; anonymous memory sat near 0.15 GB with brief peaks of 0.59 to 1.16 GB. Below
# the image's 64 MiB block size the peak roughly follows the cache (single runs, noisy: 32 MB 1149 MB, 8 MB
# 523, 4 MB 410, 1 MB 268, at 84 to 292 s). The runtime's own MALLOC_CONF, used when none is set, keeps freed
# jemalloc pages for a second; setting the decays to 0 hands them back at once (its effect on the peak was
# within run-to-run noise in one try). A caller's own values win.
UNPACK_ENV = {"DWARFS_CACHESIZE": "8M", "DWARFS_WORKERS": "1", "MALLOC_CONF": "dirty_decay_ms:0,muzzy_decay_ms:0"}
FR_VER = "2.2.4"
FR_URL = f"https://github.com/freerouting/freerouting/releases/download/v{FR_VER}/freerouting-{FR_VER}.jar"
FR_SHA = "f5ed374182900ccc78e473518bbb9f6b869f4a07159495f663a76f52bb10523b"
KRT_VER = "0.19.0"
KRT_BASE = f"https://github.com/drandyhaas/KiCadRoutingTools/releases/download/v{KRT_VER}/"
KRT_ZIP = ("KiCadRoutingTools-%s.zip" % KRT_VER, "721479ff5f879593a8cdf328f712066a61e8e1c19ca65c99183052624f4491ed")
KRT_SO = ("grid_router-linux-x86_64.so", "77b640516d38402b6d6e4a63c32c7806650120d045643ba7fb8441b5b9279c14")
# Freerouting 2.2.4's classes need Java 25: scripts/lib/env.py's MIN_JAVA_FOR_FREEROUTING, which a test holds equal.
JAVA_MIN = 25
JRE_URL = ("https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/"
           "OpenJDK25U-jre_x64_linux_hotspot_25.0.5.1_2.tar.gz")
JRE_SHA = "2edef9e4f81ec5ee426d023336d4cfbd7b4644e99884e7a73a6a867b70b17acf"
UV_VER = "0.13.12"
UV_URL = f"https://github.com/astral-sh/uv/releases/download/{UV_VER}/uv-x86_64-unknown-linux-gnu.tar.gz"
UV_SHA = "0bc2e0afabc7791518b20545e54bc5dec8c401b4063ce4b5060133a73210f8ee"
# Linux aarch64's: the same releases' arm64 builds, sha256 from the same GitHub release digests (2026-12-02).
JRE_ARM = ("https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/"
           "OpenJDK25U-jre_aarch64_linux_hotspot_25.0.5.1_2.tar.gz",
           "c6161dcfb365024fbfbcda265343d562d6f821c78dd8e7aeaeaf294893f6ff8b")
UV_ARM = (f"https://github.com/astral-sh/uv/releases/download/{UV_VER}/uv-aarch64-unknown-linux-gnu.tar.gz",
          "33566e9a9736a658745e843cae59e9d749c46b370ec1a96394a1bbae4cfc64bc")
# What a Linux aarch64 machine runs once, as root, for what can't be fetched for it (Ubuntu's words; another
# distribution's KiCad 10 package and xvfb serve the same).
ARM_KICAD_STEP = ("sudo add-apt-repository -y ppa:kicad/kicad-10.0-releases && "
                  "sudo apt install -y --no-install-recommends kicad kicad-symbols kicad-footprints")
ARM_XVFB_STEP = "sudo apt install -y xvfb xauth"

# Xvfb without root: Debian 12's xvfb, xauth and xkbcomp with the libraries they need beyond glibc and the
# keymaps, unpacked from the .debs (no dpkg) into xvfb/. Each is (archive, pool path, size, sha256).
DEBIAN_MIRRORS = ("https://deb.debian.org/{archive}/{path}",
                  "https://snapshot.debian.org/archive/{archive}/20261202T000000Z/{path}")
XVFB_DEBS = (
    ("debian", "pool/main/a/audit/libaudit1_3.0.9-1_amd64.deb", 46764, "30954df4b5a7c505661ba8ae5e6ea94f5805e408899fb400783bb166eb5ff306"),
    ("debian-security", "pool/updates/main/b/brotli/libbrotli1_1.0.9-2+deb12u1_amd64.deb", 274704, "e27b3d655fa6fadd7a56f706687e94573c0af68b7d6df394a32a381a3a6c6d8b"),
    ("debian", "pool/main/libb/libbsd/libbsd0_0.11.7-2_amd64.deb", 117416, "bb31cc8b40f962a85b2cec970f7f79cc704a1ae4bad24257a822055404b2c60b"),
    ("debian", "pool/main/b/bzip2/libbz2-1.0_1.0.8-5+b1_amd64.deb", 47348, "54149da3f44b22d523b26b692033b84503d822cc5122fed606ea69cc83ca5aeb"),
    ("debian", "pool/main/libc/libcap-ng/libcap-ng0_0.8.3-1+b3_amd64.deb", 17068, "b4b54769c77e4a71c8b33aee4d600ba28a9994a1c6f60d55d4ebe7fc44882e07"),
    ("debian", "pool/main/libc/libcap2/libcap2_2.66-4+deb12u3+b1_amd64.deb", 27708, "8d684c673e7483802a5c447834b0df6fce006eb3a7109e1be412f5ad425bb24f"),
    ("debian", "pool/main/libf/libfontenc/libfontenc1_1.1.4-1_amd64.deb", 24328, "1d0aa6ea16a34a8de1ea170360c4cb699f3239aeddb292df2d2c4eb6e835de4b"),
    ("debian", "pool/main/f/freetype/libfreetype6_2.12.1+dfsg-5+deb12u4_amd64.deb", 397736, "8043e479f73f29992d652e3f9dfe8b17f9780c7ea6330afe379ec5f9f188ac44"),
    ("debian", "pool/main/libg/libgcrypt20/libgcrypt20_1.10.1-3+deb12u1_amd64.deb", 696204, "e7a56552139c693904a6f9712234c05fe918353273a7cbdb5e62f423ad71bb97"),
    ("debian", "pool/main/libg/libglvnd/libgl1_1.6.0-1_amd64.deb", 88448, "6f89b1702c48e9a2437bb3c1ffac8e1ab2d828fc28b3d14b2eecd4cc19b2c790"),
    ("debian", "pool/main/libg/libglvnd/libglvnd0_1.6.0-1_amd64.deb", 51820, "b6da5b153dd62d8b5e5fbe25242db1fc05c068707c365db49abda8c2427c75f8"),
    ("debian", "pool/main/libg/libglvnd/libglx0_1.6.0-1_amd64.deb", 34384, "95f568df73dedf43ae66834a75502112e0d4f3ad7124f3dbfa790b739383b896"),
    ("debian", "pool/main/libg/libgpg-error/libgpg-error0_1.46-1_amd64.deb", 76888, "89944ee11d7370ce6ef46fc52f094c4a6512eff8943ec4c6ebefeae6360ceada"),
    ("debian", "pool/main/l/lz4/liblz4-1_1.9.4-1_amd64.deb", 62884, "64cde86cef1deaf828bd60297839b59710b5cd8dc50efd4f12643caaee9389d3"),
    ("debian-security", "pool/updates/main/x/xz-utils/liblzma5_5.4.1-1+deb12u2_amd64.deb", 205796, "3d8c29c8c21ec6007635e1b2591edf98b771c9572a085968f47452b33040f384"),
    ("debian", "pool/main/libm/libmd/libmd0_1.0.4-2_amd64.deb", 29456, "03539fd30c509e27101d13a56e52eda9062bdf1aefe337c07ab56def25a13eab"),
    ("debian-security", "pool/updates/main/p/pcre2/libpcre2-8-0_10.42-1+deb12u2_amd64.deb", 261628, "d2f7edfcc7689b9e0761c2742cc824ac86a20768bc5e8057818dc6875291fe76"),
    ("debian", "pool/main/p/pixman/libpixman-1-0_0.42.2-1_amd64.deb", 545588, "9ed75ef81b6b1eba9e1357f8b0ce01d31112b0e07b2b685bee2cf627a8932892"),
    ("debian-security", "pool/updates/main/libp/libpng1.6/libpng16-16_1.6.39-2+deb12u6_amd64.deb", 277048, "940b91d40d51c825de7f7aa133aecff1ffa25a91f12cb6aa6926c9ad55cd640c"),
    ("debian", "pool/main/libs/libselinux/libselinux1_3.4-1+b6_amd64.deb", 73720, "2b07f5287b9105f40158b56e4d70cc1652dac56a408f3507b4ab3d061eed425f"),
    ("debian", "pool/main/s/systemd/libsystemd0_252.39-1~deb12u2_amd64.deb", 332372, "013c07514a9e4933b2d5c098018695a6aa42d085dbc483ce2c094a954c8a1b0a"),
    ("debian", "pool/main/libu/libunwind/libunwind8_1.6.2-3_amd64.deb", 51172, "7b297868682836e4c87be349f17e4a56bc287586e3576503e84a5cb5485ce925"),
    ("debian", "pool/main/libx/libx11/libx11-6_1.8.4-2+deb12u2_amd64.deb", 759544, "d88c973e79fd9b65838d77624142952757e47a6eb1a58602acf0911cf35989f4"),
    ("debian", "pool/main/libx/libxau/libxau6_1.0.9-1_amd64.deb", 19720, "679db1c4579ec7c61079adeaae8528adeb2e4bf5465baa6c56233b995d714750"),
    ("debian", "pool/main/libx/libxcb/libxcb1_1.15-1_amd64.deb", 144052, "fdc61332a3892168f3cc9cfa1fe9cf11a91dc3e0acacbc47cbc50ebaa234cc71"),
    ("debian", "pool/main/libx/libxdmcp/libxdmcp6_1.1.2-3_amd64.deb", 26344, "ecb8536f5fb34543b55bb9dc5f5b14c9dbb4150a7bddb3f2287b7cab6e9d25ef"),
    ("debian", "pool/main/libx/libxext/libxext6_1.3.4-1+b1_amd64.deb", 52932, "504b7be9d7df4f6f4519e8dd4d6f9d03a9fb911a78530fa23a692fba3058cba6"),
    ("debian-security", "pool/updates/main/libx/libxfont/libxfont2_2.0.6-1+deb12u1_amd64.deb", 131728, "96ca8e9e1d913dd9855f46f1f09d0e0aec964b70d428da9f032250fc7a400419"),
    ("debian", "pool/main/libx/libxkbfile/libxkbfile1_1.1.0-1_amd64.deb", 75176, "7c58d9986f918b71568ad83dbb6f4ab22c185f243461d41acee920cc5e13d347"),
    ("debian", "pool/main/libx/libxmu/libxmuu1_1.1.3-3_amd64.deb", 23928, "983ca41d506fa159536cd584118855748763f5f5a3b5949206bee4a62ec0cbf9"),
    ("debian-security", "pool/updates/main/libz/libzstd/libzstd1_1.5.4+dfsg2-5+deb12u1_amd64.deb", 290236, "67dc1ee693e5c22b1a2be2bb70d8244b040836ce3f5dd79e006f7806bc3d9f1c"),
    ("debian", "pool/main/x/x11-xkb-utils/x11-xkb-utils_7.7+7_amd64.deb", 164876, "b25970e444fadf4717e5624bc2a2eecef785d09d731b571da8d43f5297b43b12"),
    ("debian", "pool/main/x/xauth/xauth_1.1.2-1_amd64.deb", 35960, "57d6348f392c77ccc3fdc5874c527df18df8be702814b13d1151352b28e29145"),
    ("debian", "pool/main/x/xkeyboard-config/xkb-data_2.35.1-1_all.deb", 763516, "28a79c61b785f403da93af58c39aed13c022032935e3e54362c6707169cfe982"),
    ("debian-security", "pool/updates/main/x/xorg-server/xvfb_21.1.7-3+deb12u13_amd64.deb", 3154208, "975440b40f6d44cbc806134c624a22ef1cd9a4ba9f7ad2706faf9ae96185eac3"),
    ("debian-security", "pool/updates/main/z/zlib/zlib1g_1.2.13.dfsg-1+deb12u1_amd64.deb", 86880, "ad9f1ea0537a32c9eaecc619563a9db596a5dee33afce8393b1083f22d301e1d"),
)
# What Xvfb, xauth and xkbcomp load besides glibc's own libraries (readelf's NEEDED, followed through).
XVFB_LIBS = (
    "libGL.so.1", "libGLX.so.0", "libGLdispatch.so.0", "libX11.so.6", "libXau.so.6", "libXdmcp.so.6", "libXext.so.6",
    "libXfont2.so.2", "libXmuu.so.1", "libaudit.so.1", "libbrotlicommon.so.1", "libbrotlidec.so.1", "libbsd.so.0",
    "libbz2.so.1.0", "libcap-ng.so.0", "libcap.so.2", "libfontenc.so.1", "libfreetype.so.6", "libgcrypt.so.20",
    "libgpg-error.so.0", "liblz4.so.1", "liblzma.so.5", "libmd.so.0", "libpcre2-8.so.0", "libpixman-1.so.0",
    "libpng16.so.16", "libselinux.so.1", "libsystemd.so.0", "libunwind.so.8", "libxcb.so.1", "libxkbfile.so.1",
    "libz.so.1", "libzstd.so.1",
)
XVFB_GLIBC = (2, 35)  # the newest glibc symbol version any of them needs
# Xvfb runs "<its compiled-in folder>/xkbcomp" through /bin/sh to compile its keymap. That folder, "/usr/bin",
# becomes "$XKB_BIN" (as long), which that shell expands to the wrapper's libexec/: the file before and after.
XVFB_PATCH = (b"/usr/bin", b"$XKB_BIN")
XVFB_SHA = ("6eda36f0c84969a0fbe3f411c4a16521620db8a16c13defbee690cad86bd9ef8",
            "ed8a64fc8ba00e0586f464f449149d57f558073b65aa379cd7db8d76dcfd24b7")
XVFB_SH = """#!/bin/sh
# Debian 12's Xvfb, run without root: its libraries, keymaps and xkbcomp come from this folder.
# Its compiled-in xkbcomp folder "/usr/bin" is patched to "$XKB_BIN", which the server's /bin/sh expands.
d=$(dirname "$(dirname "$(readlink -f "$0")")")
LD_LIBRARY_PATH="$d/lib" XKB_BIN="$d/libexec" exec "$d/libexec/Xvfb" -xkbdir "$d/share/X11/xkb" "$@"
"""
XAUTH_SH = """#!/bin/sh
d=$(dirname "$(dirname "$(readlink -f "$0")")")
LD_LIBRARY_PATH="$d/lib" exec "$d/libexec/xauth" "$@"
"""

TOOLS = ("kicad", "freerouting", "krt", "java", "uv", "xvfb")


def arch() -> str | None:
    """x86_64 or aarch64 for the Linux machines tools.py fetches for; None elsewhere."""
    if platform.system() != "Linux":
        return None
    return {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(
        platform.machine().lower())


def kicad_major(cli: str | Path) -> int:
    """The major version `kicad-cli version` prints ("10.0.8" is 10); 0 when it can't be read."""
    try:
        out = subprocess.run([str(cli), "version"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    m = re.match(r"\s*(\d+)\.", out)
    return int(m.group(1)) if m else 0


def system_kicad() -> bool:
    """A KiCad 10 or newer the system has, as scripts/lib/env.py's find_kicad_cli finds one: the
    HWDE_KICAD_CLI pin, else kicad-cli on PATH. Where no KiCad is fetched (Linux aarch64), that is the KiCad."""
    cli = os.environ.get("HWDE_KICAD_CLI") or shutil.which("kicad-cli")
    return bool(cli) and kicad_major(cli) >= 10


def default_dir() -> Path:
    home = os.environ.get("HWDE_HOME") or str(Path.home() / ".cache" / "hwde")
    return Path(home) / "tools"


def java_major(java: str | Path) -> int:
    """The major version `java -version` reports, read as scripts/lib/env.py's java_major reads it ("1.8.0" is 8,
    a GA release's bare "25" is 25); 0 when it can't be read."""
    try:
        out = subprocess.run([str(java), "-version"], capture_output=True, text=True, timeout=30).stderr
    except (OSError, subprocess.SubprocessError):
        return 0
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    if not m:
        return 0
    return int(m.group(2) or 0) if m.group(1) == "1" else int(m.group(1))


def java_ok(d: Path) -> bool:
    """A Java that runs Freerouting, on PATH or fetched here: the places scripts/lib/env.py's find_java looks.
    The Temurin 21 an older tools.py fetched doesn't count: Freerouting 2.2.4 refuses it."""
    return any(j and java_major(j) >= JAVA_MIN for j in (shutil.which("java"), *d.glob("jre/*/bin/java")))


def uv_found(d: Path) -> bool:
    """uv as bin/pcb-flow looks for it: on PATH, in the shared tools folder, or fetched here."""
    shared = Path(os.environ.get("HIVE_TOOLS") or "/hive/tools") / "uv" / "bin" / "uv"
    return bool(shutil.which("uv")) or shared.exists() or (d / "uv" / "bin" / "uv").exists()


def xvfb_found(d: Path) -> bool:
    """An Xvfb and xauth the system has, or the ones fetched here (bin/pcb-flow puts xvfb/bin on PATH)."""
    return bool(shutil.which("Xvfb") and shutil.which("xauth")) or (d / "xvfb" / "bin" / "Xvfb").exists()


def have(d: Path) -> dict[str, bool]:
    return {
        "kicad": (d / f"kicad-{KICAD}" / "bin" / "kicad-cli").exists() or (arch() == "aarch64" and system_kicad()),
        "freerouting": (d / "freerouting" / f"freerouting-{FR_VER}.jar").exists(),
        "krt": (d / "kicad-routing-tools" / f"KiCadRoutingTools-{KRT_VER}" / "plugins" / "rust_router" / "grid_router.so").exists(),
        "java": java_ok(d),
        "uv": uv_found(d),
        # A desktop's display serves too; a check's sandbox has none, so `install` fetches Xvfb all the same.
        "xvfb": xvfb_found(d) or bool(os.environ.get("DISPLAY")),
    }


def fetch_any(urls: list[str], dest: Path, sha: str) -> None:
    """Download the first of urls that answers with the pinned sha256 into dest; exit if none does."""
    why = []
    for url in urls:
        print(f"hwde tools: downloading {url}", flush=True)
        h = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
                while chunk := r.read(1 << 20):
                    h.update(chunk)
                    f.write(chunk)
        except (OSError, http.client.HTTPException) as e:
            dest.unlink(missing_ok=True)
            why.append(f"{url}: {e}")
            continue
        if h.hexdigest() == sha:
            return
        dest.unlink(missing_ok=True)
        why.append(f"{url}: sha256 {h.hexdigest()} is not the pinned {sha}")
    raise SystemExit("hwde tools: not installing it: " + "; ".join(why))


def fetch(url: str, dest: Path, sha: str) -> None:
    fetch_any([url], dest, sha)


def deb_data(deb: Path) -> tarfile.TarFile:
    """A .deb's data.tar, opened: a .deb is an ar archive, read here so no dpkg is needed."""
    b = deb.read_bytes()
    if b[:8] != b"!<arch>\n":
        raise SystemExit(f"hwde tools: {deb.name} is not a .deb")
    p = 8
    while p + 60 <= len(b):
        name = b[p:p + 16].decode().strip().rstrip("/")
        size = int(b[p + 48:p + 58].decode().strip())
        if name.startswith("data.tar"):
            return tarfile.open(fileobj=io.BytesIO(b[p + 60:p + 60 + size]), mode="r:*")
        p += 60 + size + (size & 1)
    raise SystemExit(f"hwde tools: {deb.name} holds no data.tar")


def wanted(name: str) -> bool:
    n = name.removeprefix("./")
    return (n.startswith(("lib/x86_64-linux-gnu/", "usr/lib/x86_64-linux-gnu/", "usr/share/X11/xkb/"))
            or n in ("usr/bin/Xvfb", "usr/bin/xauth", "usr/bin/xkbcomp"))


def patch_xvfb(b: bytes) -> bytes:
    """Debian's Xvfb with its xkbcomp folder made "$XKB_BIN"; exits on any other file."""
    old, new = XVFB_PATCH
    if hashlib.sha256(b).hexdigest() != XVFB_SHA[0] or b.count(old) != 1:
        raise SystemExit("hwde tools: usr/bin/Xvfb is not the one the patch was made for; not installing it")
    b = b.replace(old, new)
    if hashlib.sha256(b).hexdigest() != XVFB_SHA[1]:
        raise SystemExit("hwde tools: the patched Xvfb is not the pinned one; not installing it")
    return b


def glibc_short() -> str | None:
    """Why the Xvfb bundle can't run here, or None when the C library is glibc 2.35 or newer."""
    lib, ver = platform.libc_ver()
    try:
        v = tuple(int(x) for x in ver.split(".")[:2])
    except ValueError:
        v = ()
    if lib != "glibc" or v < XVFB_GLIBC:
        return f"its libraries need glibc {'.'.join(map(str, XVFB_GLIBC))} or newer and this system has {lib or 'another C library'} {ver}".rstrip()
    return None


def build_xvfb(debs: Path, out: Path) -> None:
    """Unpack the fetched .debs in debs/ into out/ as bin/ (the wrappers), libexec/, lib/ and share/X11/xkb."""
    root = debs / "root"
    for _, path, _, _ in XVFB_DEBS:
        with deb_data(debs / Path(path).name) as tf:
            tf.extractall(root, members=[m for m in tf.getmembers() if wanted(m.name)], filter="data")
    for sub in ("bin", "libexec", "lib", "share/X11"):
        (out / sub).mkdir(parents=True)
    for name in XVFB_LIBS:
        src = next((p for p in (root / "lib/x86_64-linux-gnu" / name, root / "usr/lib/x86_64-linux-gnu" / name) if p.exists()), None)
        if src is None:
            raise SystemExit(f"hwde tools: no {name} in the Debian packages")
        shutil.copyfile(src, out / "lib" / name)  # follows the soname link to the library itself
        (out / "lib" / name).chmod(0o644)
    (out / "libexec" / "Xvfb").write_bytes(patch_xvfb((root / "usr/bin/Xvfb").read_bytes()))
    for name in ("xauth", "xkbcomp"):
        shutil.copyfile(root / "usr/bin" / name, out / "libexec" / name)
    for name, text in (("Xvfb", XVFB_SH), ("xauth", XAUTH_SH)):
        (out / "bin" / name).write_text(text)
    for p in [*(out / "libexec").iterdir(), *(out / "bin").iterdir()]:
        p.chmod(0o755)
    shutil.copytree(root / "usr/share/X11/xkb", out / "share/X11/xkb", symlinks=True)
    smoke_xvfb(out)


def smoke_xvfb(out: Path) -> None:
    """It runs here, or nothing is installed: each binary starts and finds every library it needs, run as it will be.
    The wrappers get the caller's environment, as bin/pcb-flow runs them: their dirname and readlink are the system's,
    and the bundle's older libraries (its libsystemd) break those where coreutils link a newer one. xkbcomp gets
    the bundle's lib/, as the server's shell runs it."""
    bundle = dict(os.environ, LD_LIBRARY_PATH=str(out / "lib"))
    for cmd, env in (([out / "bin/Xvfb", "-help"], None), ([out / "bin/xauth", "-V"], None),
                     ([out / "libexec/xkbcomp", "-version"], bundle)):
        r = subprocess.run([str(c) for c in cmd], env=env, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise SystemExit(f"hwde tools: the fetched {cmd[0].name} does not run here: {(r.stderr or r.stdout).strip()[-300:]}")


def build_router(rr: Path, t: Path) -> bool:
    """KiCadRoutingTools' Rust router built from its source in rr/ into rr/grid_router.so, for a machine its
    release ships no library for. False, with the reason printed, when there is no cargo or the build fails."""
    cargo = shutil.which("cargo")
    if not cargo:
        print("hwde tools: KiCadRoutingTools ships no router library for Linux aarch64 and there is no cargo to "
              "build one: install Rust (https://rustup.rs, no root), then `pcb-flow tools --only krt`", flush=True)
        return False
    print("hwde tools: building KiCadRoutingTools' router with cargo (a few minutes)", flush=True)
    r = subprocess.run([cargo, "build", "--release"], cwd=rr, env={**os.environ, "CARGO_TARGET_DIR": str(t / "target")})
    lib = t / "target" / "release" / "libgrid_router.so"
    if r.returncode != 0 or not lib.exists():
        print("hwde tools: the router did not build; KiCadRoutingTools is left out", flush=True)
        return False
    shutil.copy(lib, rr / "grid_router-linux-aarch64.so")
    shutil.copy(lib, rr / "grid_router.so")
    return True


def install(d: Path, only: str | None = None) -> None:
    a = arch()
    if a is None:
        raise SystemExit("hwde tools: only Linux (x86_64, aarch64) is fetched for; on Windows use WSL 2, "
                         "elsewhere install KiCad 10 yourself and set HWDE_KICAD_CLI")
    d.mkdir(parents=True, exist_ok=True)
    h = have(d)
    h["xvfb"] = xvfb_found(d)  # whatever DISPLAY says: see have()

    def want(k: str) -> bool:
        return (only is None or only == k) and not h[k]

    with tempfile.TemporaryDirectory(dir=d) as tmp:
        t = Path(tmp)
        if want("kicad") and a == "aarch64":
            print("hwde tools: KiCad publishes no Linux aarch64 AppImage, so none is fetched. With root, once: "
                  f"{ARM_KICAD_STEP} (or the distribution's KiCad 10 package; HWDE_KICAD_CLI pins another)", flush=True)
        elif want("kicad"):
            tarp = t / "kicad.tar"
            fetch(KICAD_URL, tarp, KICAD_SHA)
            with tarfile.open(tarp) as tf:
                names = [m.name for m in tf.getmembers() if m.name.endswith(".AppImage")]
                if len(names) != 1:
                    raise SystemExit("hwde tools: the KiCad tar does not hold one AppImage")
                tf.extract(names[0], t, filter="data")
            tarp.unlink()
            app = t / names[0]
            app.chmod(0o755)
            # --appimage-extract runs the file's own extractor: no FUSE needed. UNPACK_ENV caps its DwarFS
            # cache and workers and returns freed memory at once; a caller's own values win.
            subprocess.run([str(app), "--appimage-extract"], cwd=t, check=True, stdout=subprocess.DEVNULL,
                           env={**UNPACK_ENV, **os.environ})
            os.replace(t / "AppDir", d / f"kicad-{KICAD}")  # squashfs-root is only a link to it
            app.unlink()
        if want("freerouting"):
            (d / "freerouting").mkdir(exist_ok=True)
            fetch(FR_URL, t / "fr.jar", FR_SHA)
            os.replace(t / "fr.jar", d / "freerouting" / f"freerouting-{FR_VER}.jar")
        if want("krt"):
            fetch(KRT_BASE + KRT_ZIP[0], t / "krt.zip", KRT_ZIP[1])
            if a == "x86_64":
                fetch(KRT_BASE + KRT_SO[0], t / "gr.so", KRT_SO[1])
            with zipfile.ZipFile(t / "krt.zip") as z:
                z.extractall(t / "krt")
            src = next(p for p in (t / "krt").rglob("plugins") if p.is_dir())
            root = src.parent
            rr = root / "plugins" / "rust_router"
            rr.mkdir(parents=True, exist_ok=True)
            if a == "x86_64":
                shutil.copy(t / "gr.so", rr / "grid_router-linux-x86_64.so")
                shutil.copy(t / "gr.so", rr / "grid_router.so")
            if a == "x86_64" or build_router(rr, t):  # have() looks for grid_router.so: no half-installed copy
                dest = d / "kicad-routing-tools" / f"KiCadRoutingTools-{KRT_VER}"
                shutil.rmtree(dest, ignore_errors=True)
                dest.mkdir(parents=True)
                for p in root.iterdir():
                    shutil.move(str(p), dest / p.name)
        if want("java"):
            url, sha = (JRE_URL, JRE_SHA) if a == "x86_64" else JRE_ARM
            fetch(url, t / "jre.tgz", sha)
            with tarfile.open(t / "jre.tgz") as tf:
                top = tf.getnames()[0].split("/")[0]
                tf.extractall(t / "jre", filter="data")
            (d / "jre").mkdir(exist_ok=True)
            shutil.rmtree(d / "jre" / top, ignore_errors=True)  # a copy of it that no longer runs
            os.replace(t / "jre" / top, d / "jre" / top)
        if want("uv"):
            url, sha = (UV_URL, UV_SHA) if a == "x86_64" else UV_ARM
            fetch(url, t / "uv.tgz", sha)
            with tarfile.open(t / "uv.tgz") as tf:
                tf.extractall(t / "uv", filter="data")
            (d / "uv" / "bin").mkdir(parents=True, exist_ok=True)
            top = t / "uv" / f"uv-{a}-unknown-linux-gnu"
            for name in ("uvx", "uv"):  # uv last: have() looks for it
                (top / name).chmod(0o755)
                os.replace(top / name, d / "uv" / "bin" / name)
        if want("xvfb"):
            if a == "aarch64":
                print(f"hwde tools: not fetching Xvfb: the pinned one is Debian's amd64 build. With root, once: {ARM_XVFB_STEP}",
                      flush=True)
            elif why := glibc_short():
                print(f"hwde tools: not fetching Xvfb: {why}. With root, once: sudo apt install xvfb", flush=True)
            else:
                (t / "debs").mkdir()
                for archive, path, _, sha in XVFB_DEBS:
                    fetch_any([m.format(archive=archive, path=path) for m in DEBIAN_MIRRORS], t / "debs" / Path(path).name, sha)
                build_xvfb(t / "debs", t / "xvfb")
                shutil.rmtree(d / "xvfb", ignore_errors=True)  # a part-built one: whole ones are found above
                os.replace(t / "xvfb", d / "xvfb")


def report(d: Path, only: str | None = None, check: bool = False) -> int:
    h = have(d)
    if only:
        h = {only: h[only]}
    for k, v in h.items():
        print(f"  {k:12} {'ok' if v else 'MISSING'}")
    if check and not all(h.values()):
        print("hwde tools: `pcb-flow tools` fetches what is missing, without root"
              f"{' (--only ' + only + ')' if only else ''}")
    return 0 if all(h.values()) else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="pcb-flow tools", description=__doc__.split("\n")[0])
    ap.add_argument("dir", nargs="?", help="where they go (default $HWDE_HOME/tools or ~/.cache/hwde/tools)")
    ap.add_argument("--check", action="store_true", help="fetch nothing: print what is there; exit 1 if any is missing")
    ap.add_argument("--only", choices=TOOLS, help="that one tool only")
    a = ap.parse_args(argv)
    d = Path(a.dir).expanduser() if a.dir else default_dir()
    if not a.check:
        install(d, a.only)
    return report(d, a.only, a.check)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
