"""The skill's own lookups for a shared tools folder (the Hive's /hive/tools):
KiCad AppImage AppDirs, KiCadRoutingTools under kicad-routing-tools/, and
KiCad 10's .kicad_symdir stock symbol libraries.

    $HWDE_PY -m pytest tests        (HWDE_PY from `bin/hwde env`)

The fake-tree tests run anywhere; the ones marked `hive` run against the real
tools in /hive/tools and skip where they aren't.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "scripts" / "lib"))
import env  # noqa: E402
import kc  # noqa: E402

HIVE_KICAD = Path("/hive/tools/kicad-10.0.6")
hive = pytest.mark.skipif(not (HIVE_KICAD / "AppRun").exists(),
                          reason="no Hive KiCad 10.0.6 AppDir here")

SYM = """(kicad_symbol_lib
\t(version 20251024)
\t(generator "kicad_symbol_editor")
\t(symbol "{name}"
\t\t(property "Reference" "{ref}")
\t)
)
"""


def touch(p: Path, text: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def clean(monkeypatch, tmp_path):
    """No pins, no PATH kicad-cli, HOME in tmp (the symbol cache goes there)."""
    for k in list(os.environ):
        if k.startswith(("HWDE_", "AIEE_")) or env._SYM_ENV_RE.match(k):
            monkeypatch.delenv(k)
    monkeypatch.setattr(env.shutil, "which", lambda name: None)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HWDE_TOOLS_DIR", str(tmp_path / "tools"))
    (tmp_path / "tools").mkdir()
    return tmp_path / "tools"


def appdir(tools: Path, ver: str = "10.0.6") -> Path:
    a = tools / f"kicad-{ver}"
    touch(a / "AppRun")
    touch(a / "bin" / "kicad-cli")
    touch(a / "bin" / "python3.11")
    touch(a / "shared" / "lib" / "libngspice.so")
    os.symlink("shared/lib", a / "lib")
    return a


# ------------------------------------------------------------ KiCad AppDir

@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_kicad_installs_finds_appdirs_in_tools(clean):
    a = appdir(clean)
    touch(clean / "kicad-9.0.0" / "bin" / "kicad-cli")  # no AppRun: not an AppDir
    assert env.kicad_installs() == [a]
    assert env._cli_of_root(a) == a / "bin" / "kicad-cli"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_kicad_python_of_appdir_is_bin_python3_n(clean):
    a = appdir(clean)
    touch(a / "bin" / "python3.9")
    assert env.find_kicad_python(a / "bin" / "kicad-cli") == a / "bin" / "python3.11"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_ngspice_of_appdir_is_in_lib(clean, monkeypatch):
    a = appdir(clean)
    monkeypatch.setattr(env, "find_kicad_cli", lambda: a / "bin" / "kicad-cli")
    assert env.find_ngspice_dll() == a / "lib" / "libngspice.so"


def test_render_env_finds_appdir_3d_loaders(clean, monkeypatch):
    a = appdir(clean)
    touch(a / "shared" / "lib" / "kicad" / "plugins" / "3d" / "libs3d_plugin_vrml.so")
    (a / "usr" / "lib" / "x86_64-linux-gnu" / "kicad").mkdir(parents=True)
    os.symlink("../../../../shared/lib/kicad/plugins",
               a / "usr" / "lib" / "x86_64-linux-gnu" / "kicad" / "plugins")
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", clean / "noroot")
    monkeypatch.delenv("APPDIR", raising=False)
    renv, err = kc.render_env(a / "bin" / "kicad-cli")
    assert err == ""
    assert renv["APPDIR"] == str(a)


# ------------------------------------------------------------ Freerouting

def test_find_freerouting_jar_picks_newest_by_version(clean):
    """#1556: a string sort put freerouting-2.2.0 after 2.10.0."""
    d = clean / "freerouting"
    d.mkdir(parents=True)
    for v in ("2.2.0", "2.10.0", "2.9.1"):
        (d / f"freerouting-{v}.jar").write_text("", encoding="utf-8")
    assert env.find_freerouting_jar() == d / "freerouting-2.10.0.jar"


# ------------------------------------------------------------ the picture tools

@pytest.mark.parametrize("find, pin_var, place", [
    ("find_krbr", "HWDE_KRBR", "krb-renderer/krbr"),
    ("find_kelvin", "HWDE_KELVIN", "kelvin/kelvin"),
])
def test_find_a_picture_tool(clean, monkeypatch, tmp_path, find, pin_var, place):
    look = getattr(env, find)
    assert look() is None
    exe = touch(clean / place)
    assert look() == exe
    pin = touch(tmp_path / "mine" / "tool")
    monkeypatch.setenv(pin_var, str(pin))
    assert look() == pin
    monkeypatch.setenv(pin_var, str(tmp_path / "gone"))
    with pytest.raises(env.EnvError, match=f"{pin_var} does not exist"):
        look()


# ------------------------------------------------------------ KRT

def test_find_krt_in_shared_tools_layout(clean):
    for v in ("0.9.0", "0.19.0"):
        (clean / "kicad-routing-tools" / f"KiCadRoutingTools-{v}" / "plugins").mkdir(parents=True)
    # newest by version, not by string: 0.19.0 > 0.9.0
    assert env.find_krt() == (clean / "kicad-routing-tools"
                              / "KiCadRoutingTools-0.19.0" / "plugins")


def test_find_krt_still_reads_vendored_krt_dir(clean):
    p = clean / "krt" / "KiCadRoutingTools-0.19.0" / "plugins"
    p.mkdir(parents=True)
    assert env.find_krt() == p


def test_find_krt_follows_0_24_down_to_py_router(clean, monkeypatch):
    """KRT 0.24 keeps route.py and route_diff.py in plugins/py_router; a
    run from plugins/ dies on its first import (krt_launch's routing_config).
    Found or pinned, a 0.24 release resolves to py_router; 0.19 keeps
    plugins/."""
    old = clean / "krt" / "KiCadRoutingTools-0.19.0" / "plugins"
    old.mkdir(parents=True)
    (old / "route_diff.py").write_text("", encoding="utf-8")
    new = clean / "krt" / "KiCadRoutingTools-0.24.3" / "plugins"
    (new / "py_router").mkdir(parents=True)
    (new / "py_router" / "route_diff.py").write_text("", encoding="utf-8")
    assert env.find_krt() == new / "py_router"
    for pin in (new.parent, new):
        monkeypatch.setenv("HWDE_KRT_DIR", str(pin))
        assert env.find_krt() == new / "py_router"
    monkeypatch.setenv("HWDE_KRT_DIR", str(old.parent))
    assert env.find_krt() == old


# ------------------------------------------------------------ symdir libraries

def stock(tmp: Path) -> Path:
    s = tmp / "symbols"
    touch(s / "Device.kicad_symdir" / "R.kicad_sym", SYM.format(name="R", ref="R"))
    touch(s / "Device.kicad_symdir" / "C.kicad_sym", SYM.format(name="C", ref="C"))
    touch(s / "power.kicad_symdir" / "GND.kicad_sym", SYM.format(name="GND", ref="#PWR"))
    touch(s / "Flat.kicad_sym", SYM.format(name="F", ref="F"))
    return s


def test_stock_symbol_lib_flattens_symdir(clean, tmp_path):
    s = stock(tmp_path)
    out = env.stock_symbol_lib("Device", s)
    assert out.parent == env.symbol_cache_dir(s)
    text = out.read_text()
    assert text.startswith("(kicad_symbol_lib\n\t(version 20251024)")
    assert '(symbol "C"' in text and '(symbol "R"' in text
    assert text.count("(") == text.count(")")
    assert env.stock_symbol_lib("Flat", s) == s / "Flat.kicad_sym"
    assert env.stock_symbol_lib("Nope", s) is None


def test_stock_symbol_lib_refreshes_when_symdir_changes(clean, tmp_path):
    s = stock(tmp_path)
    out = env.stock_symbol_lib("Device", s)
    os.utime(out, (1, 1))
    touch(s / "Device.kicad_symdir" / "L.kicad_sym", SYM.format(name="L", ref="L"))
    assert '(symbol "L"' in env.stock_symbol_lib("Device", s).read_text()


def test_export_points_at_flat_copies_and_lookup_sees_through(clean, tmp_path, monkeypatch):
    s = stock(tmp_path)
    monkeypatch.setenv("KICAD10_SYMBOL_DIR", str(s))
    monkeypatch.delenv("KICAD_SYMBOL_DIR", raising=False)
    env.export_kicad_symbol_dir()
    cache = Path(os.environ["KICAD_SYMBOL_DIR"])
    assert cache == env.symbol_cache_dir(s)
    assert sorted(p.name for p in cache.glob("*.kicad_sym")) == [
        "Device.kicad_sym", "power.kicad_sym"]
    # KICAD_SYMBOL_DIR now names the copies; the stock dir is still the source
    assert env.kicad_symbol_dir() == s


def test_register_stock_libs_adds_only_unknown_libs(clean, tmp_path, monkeypatch):
    s = stock(tmp_path)
    monkeypatch.setenv("KICAD10_SYMBOL_DIR", str(s))

    class Cache:
        def __init__(self):
            self._library_index = {"power": Path("/elsewhere/power.kicad_sym")}

        def add_library_path(self, p):
            self._library_index[Path(p).stem] = Path(p)
            return True

    c = Cache()
    added = env.register_stock_libs(c, ["Device:R", "Device:C", "power:GND",
                                        "aiee:X", "nocolon"])
    assert added == [env.symbol_cache_dir(s) / "Device.kicad_sym"]
    assert c._library_index["power"] == Path("/elsewhere/power.kicad_sym")


# ------------------------------------------------------------ the Hive's real tools

def run_skill(script: str, *args: str, tools: str = "/hive/tools") -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("HWDE_", "KICAD")) and k != "APPDIR"}
    e["HWDE_TOOLS_DIR"] = tools
    return subprocess.run([sys.executable, str(SKILL / "scripts" / script), *args],
                          capture_output=True, text=True, env=e, timeout=300)


@hive
def test_hive_tools_resolve_without_pins():
    code = ("import env, kc; c = env.find_kicad_cli(); print(c); "
            "print(env.find_kicad_python(c)); print(env.find_krt()); "
            "print(env.kicad_symbol_dir()); print(kc.render_env(c)[1] == '')")
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("HWDE_", "KICAD")) and k != "APPDIR"}
    e["HWDE_TOOLS_DIR"] = "/hive/tools"
    e["PYTHONPATH"] = f"{SKILL / 'scripts'}:{SKILL / 'scripts' / 'lib'}"
    e["PATH"] = "/usr/bin:/bin"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, env=e, timeout=120).stdout.split()
    assert out == [str(HIVE_KICAD / "bin" / "kicad-cli"),
                   str(HIVE_KICAD / "bin" / "python3.11"),
                   "/hive/tools/kicad-routing-tools/KiCadRoutingTools-0.19.0/plugins",
                   str(HIVE_KICAD / "share" / "kicad" / "symbols"),
                   "True"]


@hive
def test_hive_schlib_reads_a_symdir_library_on_demand():
    # Regulator_Linear isn't flattened up front, and AMS1117-3.3 extends
    # another symbol in it.
    r = run_skill("schlib.py", "--pins", "Regulator_Linear:AMS1117-3.3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert '"pin_count": 3' in r.stdout


@hive
def test_hive_sheet_places_from_a_symdir_library_on_demand():
    # schlib's project-library lookup runs first and raises for a library it
    # can't find; a stock symdir library must be flattened before that.
    code = ("import schlib; sh = schlib.Sheet('t', paper='A4'); "
            "c = sh.add_component('Connector_Generic:Conn_01x03', 'J1', 'x', "
            "at=(50.8, 50.8)); print(len(c.pins))")
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("HWDE_", "KICAD")) and k != "APPDIR"}
    e["HWDE_TOOLS_DIR"] = "/hive/tools"
    e["PYTHONPATH"] = f"{SKILL / 'scripts'}:{SKILL / 'scripts' / 'lib'}"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, env=e, timeout=300)
    assert r.returncode == 0, r.stderr[-500:]
    assert r.stdout.split()[-1] == "3"
