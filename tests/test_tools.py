"""`pcb-flow tools` fetches the board tools into HOME for a Hive with no shared tools folder, and
bin/pcb-flow takes the uv and Xvfb it fetched when the system has none.

Nothing here touches the network: the downloads are the pinned urls and shas in bin/tools.py, and
a test that installs stands a stub in for the download.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import tools  # noqa: E402

SHA = re.compile(r"[0-9a-f]{64}")


def test_every_download_is_pinned():
    for sha in (tools.KICAD_SHA, tools.FR_SHA, tools.KRT_ZIP[1], tools.KRT_SO[1], tools.JRE_SHA, tools.UV_SHA,
                tools.JRE_ARM[1], tools.UV_ARM[1], *tools.XVFB_SHA):
        assert SHA.fullmatch(sha)
    names = [Path(path).name for _, path, _, _ in tools.XVFB_DEBS]
    assert len(set(names)) == len(names)  # they share one download folder
    for archive, path, size, sha in tools.XVFB_DEBS:
        assert archive in ("debian", "debian-security") and path.startswith("pool/") and path.endswith(".deb")
        assert size > 0 and SHA.fullmatch(sha)
    for mirror in tools.DEBIAN_MIRRORS:
        assert mirror.startswith("https://") and "{archive}" in mirror and "{path}" in mirror


def test_tools_py_runs_as_a_command(tmp_path):
    """Its docstring gives the call as `tools.py [DIR]`, so it carries a shebang and the exec bit (#1765)."""
    exe = ROOT / "bin" / "tools.py"
    assert exe.read_text().startswith("#!/usr/bin/env python3\n")
    assert os.access(exe, os.X_OK)
    r = subprocess.run([str(exe), "--check", str(tmp_path)], capture_output=True, text=True)
    assert r.returncode in (0, 1), r.stderr


def test_check_reports_missing_in_an_empty_dir(tmp_path):
    assert tools.main(["--check", str(tmp_path)]) == 1
    h = tools.have(tmp_path)
    assert not h["kicad"] and not h["freerouting"] and not h["krt"]


def test_check_sees_the_layout_env_py_reads(tmp_path):
    (tmp_path / f"kicad-{tools.KICAD}" / "bin").mkdir(parents=True)
    (tmp_path / f"kicad-{tools.KICAD}" / "bin" / "kicad-cli").write_text("")
    (tmp_path / "freerouting").mkdir()
    (tmp_path / "freerouting" / f"freerouting-{tools.FR_VER}.jar").write_text("")
    rr = tmp_path / "kicad-routing-tools" / f"KiCadRoutingTools-{tools.KRT_VER}" / "plugins" / "rust_router"
    rr.mkdir(parents=True)
    (rr / "grid_router.so").write_text("")
    h = tools.have(tmp_path)
    assert h["kicad"] and h["freerouting"] and h["krt"]


def test_wrapper_follows_a_symlink(tmp_path):
    """`hive module add` links bin/hwde into ~/.local/bin: the wrapper must find its module through it."""
    link = tmp_path / "hwde"
    link.symlink_to(ROOT / "bin" / "hwde")
    out = subprocess.run([str(link), "tools", "--check", str(tmp_path / "t")],
                         capture_output=True, text=True, timeout=120)
    assert "kicad" in out.stdout and "MISSING" in out.stdout


def _fresh_account(monkeypatch, tmp_path):
    """What a fresh account has: no uv, Xvfb or Java on PATH, no shared tools folder, no display."""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HIVE_TOOLS", str(tmp_path / "no-shared-tools"))
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("HWDE_KICAD_CLI", raising=False)
    _machine(monkeypatch, "x86_64")  # what it fetches depends on it; the tests that want aarch64 say so


def _machine(monkeypatch, machine, system="Linux"):
    monkeypatch.setattr(tools.platform, "machine", lambda: machine)
    monkeypatch.setattr(tools.platform, "system", lambda: system)


def test_check_sees_the_uv_and_xvfb_it_fetched(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)
    d = tmp_path / "tools"
    h = tools.have(d)
    assert not h["uv"] and not h["xvfb"]
    for f in ("uv/bin/uv", "xvfb/bin/Xvfb"):
        (d / f).parent.mkdir(parents=True)
        (d / f).write_text("")
    h = tools.have(d)
    assert h["uv"] and h["xvfb"]


def test_check_takes_the_shared_uv_and_a_display(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)
    shared = tmp_path / "no-shared-tools" / "uv" / "bin"
    shared.mkdir(parents=True)
    (shared / "uv").write_text("")
    monkeypatch.setenv("DISPLAY", ":0")
    h = tools.have(tmp_path / "tools")
    assert h["uv"] and h["xvfb"]


def _java(path: Path, version: str) -> None:
    """A stand-in java that answers -version as Temurin's does."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho 'openjdk version \"{version}\" 2026-10-20 LTS' >&2\n")
    path.chmod(0o755)


def _env(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "lib"))
    import env
    return env


def test_the_jre_it_fetches_runs_freerouting(monkeypatch):
    """check_env wants Java 25 for Freerouting 2.2.4; this floor was 17 and the fetch Temurin 21, so a
    machine with no Java fetched a JRE that check then failed."""
    env = _env(monkeypatch)
    assert tools.JAVA_MIN == env.MIN_JAVA_FOR_FREEROUTING
    assert f"/jdk-{tools.JAVA_MIN}." in tools.JRE_URL and f"_hotspot_{tools.JAVA_MIN}." in tools.JRE_URL


@pytest.mark.parametrize("version,major", [("25", 25), ("25.0.5.1", 25), ("27", 27), ("21.0.9", 21),
                                           ("1.8.0_392", 8)])
def test_tools_and_check_read_a_java_alike(tmp_path, monkeypatch, version, major):
    """tools.py skips the fetch only for a Java check_env then takes. A GA release prints a bare major
    ("25"), which env.py read as 0."""
    env = _env(monkeypatch)
    _java(tmp_path / "java", version)
    assert tools.java_major(tmp_path / "java") == env.java_major(tmp_path / "java") == major


def test_a_java_older_than_freeroutings_is_missing(tmp_path, monkeypatch):
    """A system Java 21, or the Temurin 21 an older tools.py fetched, doesn't run Freerouting 2.2.4."""
    _fresh_account(monkeypatch, tmp_path)
    d = tmp_path / "tools"
    assert not tools.have(d)["java"]
    _java(tmp_path / "empty-path" / "java", "21.0.9")
    _java(d / "jre" / "jdk-21.0.9+10-jre" / "bin" / "java", "21.0.9")
    assert not tools.have(d)["java"]
    _java(d / "jre" / "jdk-25.0.5.1+2-jre" / "bin" / "java", "25.0.5.1")
    assert tools.have(d)["java"]
    shutil.rmtree(d / "jre")
    _java(tmp_path / "empty-path" / "java", "25")
    assert tools.have(d)["java"]


def test_install_puts_a_jre_check_env_takes(tmp_path, monkeypatch):
    """Over the Temurin 21 an older tools.py fetched, and a copy of the 25 that doesn't run (a cut-off unpack),
    the pinned 25 lands where env.find_java looks."""
    _fresh_account(monkeypatch, tmp_path)
    env = _env(monkeypatch)
    java = b"#!/bin/sh\necho 'openjdk version \"25.0.5.1\" 2026-10-20 LTS' >&2\n"

    def fetch(url, dest, sha):
        assert (url, sha) == (tools.JRE_URL, tools.JRE_SHA)
        with tarfile.open(dest, "w:gz") as tf:
            ti = tarfile.TarInfo("jdk-25.0.5.1+2-jre/bin/java")
            ti.size, ti.mode = len(java), 0o755
            tf.addfile(ti, io.BytesIO(java))

    monkeypatch.setattr(tools, "fetch", fetch)
    d = tmp_path / "tools"
    _java(d / "jre" / "jdk-21.0.9+10-jre" / "bin" / "java", "21.0.9")
    (d / "jre" / "jdk-25.0.5.1+2-jre" / "lib").mkdir(parents=True)
    tools.install(d, only="java")
    assert tools.have(d)["java"]
    monkeypatch.setenv("HWDE_TOOLS_DIR", str(d))
    for var in ("HWDE_JAVA", "AIEE_JAVA"):
        monkeypatch.delenv(var, raising=False)
    assert env.find_java() == (d / "jre" / "jdk-25.0.5.1+2-jre" / "bin" / "java", 25)


def test_only_reports_that_one_tool(tmp_path, monkeypatch, capsys):
    _fresh_account(monkeypatch, tmp_path)
    d = tmp_path / "tools"
    assert tools.main(["--only", "uv", "--check", str(d)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert [line.split() for line in out if line.startswith("  ")] == [["uv", "MISSING"]]
    assert "(--only uv)" in out[-1]
    (d / "uv" / "bin").mkdir(parents=True)
    (d / "uv" / "bin" / "uv").write_text("")
    assert tools.main(["--only", "uv", "--check", str(d)]) == 0
    assert capsys.readouterr().out.split() == ["uv", "ok"]


def test_install_puts_uv_where_the_wrapper_looks(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)

    def fetch(url, dest, sha):
        assert (url, sha) == (tools.UV_URL, tools.UV_SHA)
        with tarfile.open(dest, "w:gz") as tf:
            for name in ("uv", "uvx"):
                ti = tarfile.TarInfo(f"uv-x86_64-unknown-linux-gnu/{name}")
                ti.size, ti.mode = 3, 0o644
                tf.addfile(ti, io.BytesIO(b"uv\n"))

    monkeypatch.setattr(tools, "fetch", fetch)
    d = tmp_path / "tools"
    tools.install(d, only="uv")
    for name in ("uv", "uvx"):
        assert os.access(d / "uv" / "bin" / name, os.X_OK)
    assert tools.have(d)["uv"]


def test_kicads_unpack_is_capped_and_a_callers_cap_wins(tmp_path, monkeypatch):
    """The AppImage's runtime sizes its DwarFS cache from the machine's free memory, not the job's cgroup:
    on 2026-12-02 the unpack was OOM-killed in a 1500 MB cgroup. The install caps it and has its allocator
    return freed memory at once; a caller's own values still win."""
    _fresh_account(monkeypatch, tmp_path)
    seen = tmp_path / "seen"
    app = f"""#!{sys.executable}
import os, sys
assert sys.argv[1:] == ["--appimage-extract"], sys.argv
os.makedirs("AppDir/bin")
open("AppDir/bin/kicad-cli", "w").close()
os.symlink("AppDir", "squashfs-root")
with open(os.environ["SEEN"], "a") as f:
    f.write(" ".join(os.environ.get(v, "-") for v in ("DWARFS_CACHESIZE", "DWARFS_WORKERS", "MALLOC_CONF")) + "\\n")
""".encode()

    def fetch(url, dest, sha):
        assert (url, sha) == (tools.KICAD_URL, tools.KICAD_SHA)
        with tarfile.open(dest, "w") as tf:
            ti = tarfile.TarInfo(f"kicad-{tools.KICAD}-x86_64.AppImage")
            ti.size, ti.mode = len(app), 0o644
            tf.addfile(ti, io.BytesIO(app))

    monkeypatch.setattr(tools, "fetch", fetch)
    monkeypatch.setenv("SEEN", str(seen))
    for var in tools.UNPACK_ENV:
        monkeypatch.delenv(var, raising=False)
    d = tmp_path / "tools"
    tools.install(d, only="kicad")
    assert tools.have(d)["kicad"]
    shutil.rmtree(d / f"kicad-{tools.KICAD}")
    monkeypatch.setenv("DWARFS_CACHESIZE", "4M")
    monkeypatch.setenv("MALLOC_CONF", "narenas:1")
    tools.install(d, only="kicad")
    assert seen.read_text().splitlines() == ["8M 1 dirty_decay_ms:0,muzzy_decay_ms:0", "4M 1 narenas:1"]


def test_install_fetches_xvfb_even_with_a_display(tmp_path, monkeypatch):
    """A desktop's display is no use to a check's sandbox, which has none: the fetch goes ahead."""
    _fresh_account(monkeypatch, tmp_path)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(tools, "glibc_short", lambda: None)
    got = []

    def fetch_any(urls, dest, sha):
        got.append((urls, sha))
        dest.write_bytes(b"")

    def build_xvfb(debs, out):
        assert sorted(p.name for p in debs.iterdir()) == sorted(Path(p).name for _, p, _, _ in tools.XVFB_DEBS)
        (out / "bin").mkdir(parents=True)
        (out / "bin" / "Xvfb").write_text("")

    monkeypatch.setattr(tools, "fetch_any", fetch_any)
    monkeypatch.setattr(tools, "build_xvfb", build_xvfb)
    d = tmp_path / "tools"
    (d / "xvfb" / "lib").mkdir(parents=True)  # a part-built one, from a fetch that was cut off
    tools.install(d, only="xvfb")
    assert (d / "xvfb" / "bin" / "Xvfb").exists() and not (d / "xvfb" / "lib").exists()
    assert [p.name for p in d.iterdir()] == ["xvfb"]  # and the download folder is gone
    assert [sha for _, sha in got] == [sha for *_, sha in tools.XVFB_DEBS]
    for (urls, _), (archive, path, _, _) in zip(got, tools.XVFB_DEBS):
        assert urls == [m.format(archive=archive, path=path) for m in tools.DEBIAN_MIRRORS]
        assert urls[0] == f"https://deb.debian.org/{archive}/{path}"


def test_install_with_an_old_glibc_says_so_and_fetches_nothing(tmp_path, monkeypatch, capsys):
    _fresh_account(monkeypatch, tmp_path)
    monkeypatch.setattr(tools.platform, "libc_ver", lambda: ("glibc", "2.31"))
    monkeypatch.setattr(tools, "fetch_any", lambda *a: pytest.fail("fetched with an old glibc"))
    d = tmp_path / "tools"
    tools.install(d, only="xvfb")
    out = capsys.readouterr().out
    assert "glibc 2.35 or newer" in out and "glibc 2.31" in out and "apt install xvfb" in out
    assert not (d / "xvfb").exists()


@pytest.mark.parametrize("libc,runs", [(("glibc", "2.35"), True), (("glibc", "2.41"), True),
                                       (("glibc", "2.31"), False), (("", ""), False)])
def test_glibc_short(monkeypatch, libc, runs):
    monkeypatch.setattr(tools.platform, "libc_ver", lambda: libc)
    assert (tools.glibc_short() is None) is runs


def _ar(*members: tuple[str, bytes]) -> bytes:
    """An ar archive, which is what a .deb is."""
    out = b"!<arch>\n"
    for name, data in members:
        out += f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode() + data + b"\n" * (len(data) & 1)
    return out


def test_deb_data_reads_a_deb_without_dpkg(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tf:
        ti = tarfile.TarInfo("./usr/bin/Xvfb")
        ti.size = 4
        tf.addfile(ti, io.BytesIO(b"xvfb"))
    deb = tmp_path / "xvfb.deb"
    # A control.tar.xz of odd size: ar pads it to an even one before the next member.
    deb.write_bytes(_ar(("debian-binary", b"2.0\n"), ("control.tar.xz/", b"odd"), ("data.tar.xz", buf.getvalue())))
    with tools.deb_data(deb) as tf:
        assert tf.extractfile("./usr/bin/Xvfb").read() == b"xvfb"
    (tmp_path / "zip.deb").write_bytes(b"PK\x03\x04")
    (tmp_path / "nodata.deb").write_bytes(_ar(("debian-binary", b"2.0\n")))
    for bad in ("zip.deb", "nodata.deb"):
        with pytest.raises(SystemExit):
            tools.deb_data(tmp_path / bad)


def test_only_the_servers_files_are_unpacked():
    for n in ("./usr/bin/Xvfb", "./usr/bin/xauth", "./usr/bin/xkbcomp", "./usr/lib/x86_64-linux-gnu/libX11.so.6",
              "./lib/x86_64-linux-gnu/libz.so.1", "./usr/share/X11/xkb/rules/evdev"):
        assert tools.wanted(n), n
    for n in ("./usr/share/doc/xvfb/copyright", "./usr/bin/setxkbmap", "./etc/X11/Xreset", "./usr/share/man/man1/Xvfb.1.gz"):
        assert not tools.wanted(n), n


def test_the_xkbcomp_patch_takes_only_the_pinned_server():
    old, new = tools.XVFB_PATCH
    assert len(old) == len(new)  # in place: every offset in the binary stays where it was
    with pytest.raises(SystemExit, match="not the one the patch was made for"):
        tools.patch_xvfb(b"\x7fELF" + old + b"\0")


def test_the_bundle_is_tried_as_it_will_run(tmp_path, monkeypatch):
    """The wrappers' dirname is the system's: given the bundle's lib/ (Debian 12's libsystemd) it fails where
    coreutils link a newer one, as on Ubuntu 26.04, so the wrappers are tried in the caller's environment.
    xkbcomp, run by the server's shell, is tried with the bundle's lib/."""
    tmp_path = tmp_path.resolve()  # the wrappers resolve their own path
    out, fake = tmp_path / "xvfb", tmp_path / "fakebin"
    for sub in ("bin", "libexec", "lib"):
        (out / sub).mkdir(parents=True)
    fake.mkdir()
    lib = out / "lib"
    (fake / "dirname").write_text(f'#!/bin/sh\ncase ":$LD_LIBRARY_PATH:" in *":{lib}:"*)\n'
                                  f'  echo "dirname: version LIBSYSTEMD_254 not found" >&2; exit 1 ;;\nesac\n'
                                  f'exec {shutil.which("dirname")} "$@"\n')
    for name in ("Xvfb", "xauth", "xkbcomp"):
        (out / "libexec" / name).write_text(f'#!/bin/sh\n[ "$LD_LIBRARY_PATH" = "{lib}" ] || exit 1\n')
    (out / "bin" / "Xvfb").write_text(tools.XVFB_SH)
    (out / "bin" / "xauth").write_text(tools.XAUTH_SH)
    for p in [*fake.iterdir(), *(out / "bin").iterdir(), *(out / "libexec").iterdir()]:
        p.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
    tools.smoke_xvfb(out)
    (out / "libexec" / "xkbcomp").write_text("#!/bin/sh\necho 'xkbcomp: libxkbfile.so.1: cannot open' >&2\nexit 127\n")
    with pytest.raises(SystemExit, match="the fetched xkbcomp does not run here: xkbcomp: libxkbfile"):
        tools.smoke_xvfb(out)


def test_fetch_any_falls_back_to_the_next_mirror(tmp_path):
    good, bad, gone = tmp_path / "good.deb", tmp_path / "bad.deb", tmp_path / "gone.deb"
    good.write_bytes(b"package")
    bad.write_bytes(b"tampered")
    sha = hashlib.sha256(b"package").hexdigest()
    dest = tmp_path / "got.deb"
    tools.fetch_any([gone.as_uri(), bad.as_uri(), good.as_uri()], dest, sha)
    assert dest.read_bytes() == b"package"
    dest.unlink()
    with pytest.raises(SystemExit, match="gone.deb.*bad.deb: sha256"):
        tools.fetch_any([gone.as_uri(), bad.as_uri()], dest, sha)
    assert not dest.exists()


def _path_without(tmp_path, *names):
    """Every command on PATH but names, linked into one folder: the host's own uv or Xvfb out of sight."""
    farm = tmp_path / "path"
    farm.mkdir()
    for d in os.environ["PATH"].split(os.pathsep):
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if e.name not in names and not os.path.lexists(farm / e.name):
                (farm / e.name).symlink_to(e.path)
    return str(farm)


def _wrapper_env(tmp_path, path, **kw):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HWDE_", "VIRTUAL_ENV"))}
    env.update(PATH=path, HOME=str(tmp_path), HWDE_HOME=str(tmp_path / "state"),
               HIVE_TOOLS=str(tmp_path / "no-shared-tools"), HWDE_KICAD_CLI="/nonexistent", **kw)
    return env


def test_wrapper_builds_the_venv_with_the_uv_tools_fetched(tmp_path):
    """No uv on PATH or in the shared tools folder: bin/pcb-flow takes the one `pcb-flow tools` put in HOME."""
    uv = tmp_path / "state" / "tools" / "uv" / "bin" / "uv"
    uv.parent.mkdir(parents=True)
    log = tmp_path / "log"
    uv.write_text(f'#!/bin/sh\necho "uv $*" >>"{log}"\nexit 3\n')
    uv.chmod(0o755)
    env = _wrapper_env(tmp_path, _path_without(tmp_path, "uv"), HWDE_VENV=str(tmp_path / "venv"))
    out = subprocess.run([str(ROOT / "bin" / "pcb-flow"), "state", "show"], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode != 0  # the stub uv fails the build, after it was called
    assert log.read_text().startswith("uv venv "), out.stderr
    assert "fetching" not in out.stderr  # nothing was downloaded


@pytest.mark.parametrize("system_x", [False, True])
def test_wrapper_puts_a_fetched_xvfb_on_path_when_the_system_has_none(tmp_path, system_x):
    xbin = tmp_path / "state" / "tools" / "xvfb" / "bin"
    sysbin = tmp_path / "sysbin"
    venv = tmp_path / "venv"
    log = tmp_path / "log"
    for f in (xbin / "Xvfb", sysbin / "Xvfb", sysbin / "xauth", venv / "bin" / "python"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f'#!/bin/sh\necho "$PATH" >>"{log}"\n')
        f.chmod(0o755)
    (venv / ".hwde-lock").touch()
    path = _path_without(tmp_path, "Xvfb", "xauth")
    env = _wrapper_env(tmp_path, f"{sysbin}:{path}" if system_x else path, HWDE_VENV=str(venv), DISPLAY=":99")
    out = subprocess.run([str(ROOT / "bin" / "pcb-flow"), "state", "show"], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert log.read_text().split(":")[0] == str(sysbin if system_x else xbin)


@pytest.mark.parametrize("system,machine,want", [("Linux", "x86_64", "x86_64"), ("Linux", "AMD64", "x86_64"),
                                                 ("Linux", "aarch64", "aarch64"), ("Linux", "arm64", "aarch64"),
                                                 ("Darwin", "arm64", None), ("Windows", "AMD64", None),
                                                 ("Linux", "riscv64", None)])
def test_arch(monkeypatch, system, machine, want):
    _machine(monkeypatch, machine, system)
    assert tools.arch() == want


def test_elsewhere_it_installs_nothing_and_says_what_to_do(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)
    _machine(monkeypatch, "AMD64", "Windows")
    with pytest.raises(SystemExit, match="WSL 2.*HWDE_KICAD_CLI"):
        tools.install(tmp_path / "tools")
    assert not (tmp_path / "tools").exists()


def _kicad_cli(path: Path, version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n[ \"$1\" = version ] && echo {version}\n")
    path.chmod(0o755)


def test_on_aarch64_the_systems_kicad_10_is_the_kicad(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)
    d = tmp_path / "tools"
    _kicad_cli(tmp_path / "empty-path" / "kicad-cli", "9.0.4")
    assert not tools.have(d)["kicad"]
    _machine(monkeypatch, "aarch64")
    assert not tools.have(d)["kicad"]  # a KiCad 9 doesn't count
    _kicad_cli(tmp_path / "empty-path" / "kicad-cli", "10.0.8")
    assert tools.have(d)["kicad"]
    _machine(monkeypatch, "x86_64")
    assert not tools.have(d)["kicad"]  # x86_64 fetches its own pinned one, as before


def test_on_aarch64_it_fetches_the_arm_builds_and_prints_the_root_steps(tmp_path, monkeypatch, capsys):
    """No aarch64 AppImage or Debian amd64 Xvfb is fetched: their root steps are printed. The Java and uv are
    the arm64 builds; with no cargo, KiCadRoutingTools is left out, not half-installed."""
    _fresh_account(monkeypatch, tmp_path)
    _machine(monkeypatch, "aarch64")
    got = []
    java = b"#!/bin/sh\necho 'openjdk version \"25.0.5.1\" 2026-10-20 LTS' >&2\n"

    def fetch(url, dest, sha):
        got.append((url, sha))
        if url == tools.JRE_ARM[0]:
            with tarfile.open(dest, "w:gz") as tf:
                ti = tarfile.TarInfo("jdk-25.0.5.1+2-jre/bin/java")
                ti.size, ti.mode = len(java), 0o755
                tf.addfile(ti, io.BytesIO(java))
        elif url == tools.UV_ARM[0]:
            with tarfile.open(dest, "w:gz") as tf:
                for name in ("uv", "uvx"):
                    ti = tarfile.TarInfo(f"uv-aarch64-unknown-linux-gnu/{name}")
                    ti.size, ti.mode = 3, 0o644
                    tf.addfile(ti, io.BytesIO(b"uv\n"))
        elif url.endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(dest, "w") as z:
                z.writestr("plugins/rust_router/Cargo.toml", "")
                z.writestr("plugins/route.py", "")
        else:
            dest.write_bytes(b"jar")

    monkeypatch.setattr(tools, "fetch", fetch)
    monkeypatch.setattr(tools, "fetch_any", lambda *a: pytest.fail("fetched Debian's amd64 Xvfb on aarch64"))
    d = tmp_path / "tools"
    tools.install(d)
    out = capsys.readouterr().out
    assert tools.ARM_KICAD_STEP in out and tools.ARM_XVFB_STEP in out and "no cargo" in out
    assert tools.KICAD_URL not in [u for u, _ in got] and tools.KRT_BASE + tools.KRT_SO[0] not in [u for u, _ in got]
    assert tools.JRE_ARM in got and tools.UV_ARM in got
    h = tools.have(d)
    assert h["java"] and h["uv"] and h["freerouting"]
    assert not h["kicad"] and not h["xvfb"] and not h["krt"]
    assert not (d / "kicad-routing-tools").exists()


def test_on_aarch64_the_router_is_built_with_cargo(tmp_path, monkeypatch):
    _fresh_account(monkeypatch, tmp_path)
    _machine(monkeypatch, "aarch64")
    cargo = tmp_path / "empty-path" / "cargo"
    cargo.write_text(f"""#!{sys.executable}
import os, sys
assert sys.argv[1:] == ["build", "--release"] and os.path.exists("Cargo.toml"), sys.argv
out = os.path.join(os.environ["CARGO_TARGET_DIR"], "release")
os.makedirs(out)
open(os.path.join(out, "libgrid_router.so"), "w").write("so\\n")
""")
    cargo.chmod(0o755)

    def fetch(url, dest, sha):
        assert url == tools.KRT_BASE + tools.KRT_ZIP[0]
        import zipfile
        with zipfile.ZipFile(dest, "w") as z:
            z.writestr("plugins/rust_router/Cargo.toml", "")

    monkeypatch.setattr(tools, "fetch", fetch)
    d = tmp_path / "tools"
    tools.install(d, only="krt")
    rr = d / "kicad-routing-tools" / f"KiCadRoutingTools-{tools.KRT_VER}" / "plugins" / "rust_router"
    assert (rr / "grid_router.so").read_text() == "so\n" and (rr / "grid_router-linux-aarch64.so").exists()
    assert tools.have(d)["krt"]
