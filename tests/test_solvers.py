"""lib/solvers.py, lib/emsolve.py, lib/thermalfv.py and sim_solve.py.

Hermetic: the decks each solver reads are well formed and put their probes
where the reader looks; the output parsers read the solvers' real output
(samples copied from runs on the Hive's IIC-OSIC-TOOLS 2026.09 tree); the
loader command a tool runs under is built from the tree; the thermal and
electro-thermal solver meets its closed forms (sim_solve's own cases).

Live (skipped without the tree): every solver's validation case, the
full-wave ones in test-slow (tests/conftest.py SLOW).
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sim_solve  # noqa: E402
from lib import emsolve as em  # noqa: E402
from lib import empalace  # noqa: E402
from lib import solvers  # noqa: E402

HAVE_TREE = solvers.toolchain_root() is not None
live = pytest.mark.skipif(not HAVE_TREE, reason="no IIC-OSIC-TOOLS tree")


# ---------------------------------------------------------------- runner

def _fake_tree(tmp_path: Path) -> Path:
    t = tmp_path / "iic"
    (t / "lib64").mkdir(parents=True)
    (t / "lib64/ld-linux-x86-64.so.2").write_text("")
    exe = t / solvers.TOOLS["openems"][0]
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    return t


def test_command_runs_through_the_image_loader(tmp_path, monkeypatch):
    t = _fake_tree(tmp_path)
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(t))
    argv, env = solvers.command("openems", ["deck.xml"])
    assert argv[0] == str(t / "lib64/ld-linux-x86-64.so.2")
    assert argv[1] == "--library-path"
    libs = argv[2].split(":")
    # the image's real lapack/blas before the /etc/alternatives symlinks
    assert libs[0].endswith("openblas-pthread")
    assert argv[3:] == [str(t / solvers.TOOLS["openems"][0]), "deck.xml"]
    assert env["OPAL_PREFIX"] == str(t / "usr")
    assert env["OMPI_MCA_ess_singleton_isolated"] == "1"


@pytest.fixture
def fresh_own_net():
    solvers.own_net.cache_clear()
    yield
    solvers.own_net.cache_clear()


@pytest.mark.parametrize("allowed", [True, False])
def test_mpirun_starts_in_a_loopback_only_network(tmp_path, monkeypatch, capsys, fresh_own_net, allowed):
    t = _fake_tree(tmp_path)
    exe = t / solvers.TOOLS["palace"][0]
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text("")
    bwrap = tmp_path / "bin" / "bwrap"
    bwrap.parent.mkdir()
    bwrap.write_text(f"#!/bin/sh\nexit {0 if allowed else 1}\n")
    bwrap.chmod(0o755)
    monkeypatch.setenv("PATH", str(bwrap.parent))
    argv, env = solvers.mpi_command("palace", ["c.json"], 2, t)
    argv2, _ = solvers.mpi_command("palace", ["c.json"], 2, t)
    assert argv == argv2
    if allowed:
        ld = argv.index(str(t / "lib64/ld-linux-x86-64.so.2"))
        assert argv[:ld] == [str(bwrap), *solvers.OWN_NET]
        assert argv[ld + 3] == str(t / "usr/bin/orterun")
    else:       # one rank and no mpirun, so nothing listens
        assert (argv, env) == solvers.command("palace", ["c.json"], t)
    assert capsys.readouterr().err.count("use one process") == (0 if allowed else 1)


def _own_palace(d: Path) -> Path:
    for f in (solvers.OWN_WRAPPER, solvers.OWN_PALACE):
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text("#!/bin/sh\necho Palace version: v9.9.9\n")
        (d / f).chmod(0o755)
    return d


def test_a_build_apart_from_the_image_runs_with_its_own_mpirun(tmp_path, monkeypatch):
    own = _own_palace(tmp_path / "own")
    t = _fake_tree(tmp_path)
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(t))
    monkeypatch.setenv("HIVE_TOOL_PALACE", str(own))
    monkeypatch.setenv("OMPI_MCA_btl", "self,vader")      # the image's Open MPI 4 name
    wrap, exe = str(own / "palace-h2"), str(own / "bin/palace-x86_64.bin")
    argv, env = solvers.command("palace", ["c.json"])
    assert argv == [wrap, "--exec", exe, "c.json"]
    assert not [k for k in env if k.startswith(("OMPI_MCA_", "OPAL_"))]
    assert solvers.version("palace") == "v9.9.9"
    assert solvers.command("openems", [])[0][0] == str(t / "lib64/ld-linux-x86-64.so.2")   # only Palace moves
    monkeypatch.setattr(solvers, "own_net", lambda: ("bwrap", "--"))
    argv, env = solvers.mpi_command("palace", ["c.json"], 3)
    # mpirun is what the wrapper turns into, so a kill of own_net() reaches it
    assert argv[:7] == ["bwrap", "--", wrap, "--exec", "mpirun", "-n", "3"] and argv[-2:] == [exe, "c.json"]
    assert env["OMP_NUM_THREADS"] == "1"
    monkeypatch.setattr(solvers, "own_net", lambda: ())
    assert solvers.mpi_command("palace", ["c.json"], 3) == solvers.command("palace", ["c.json"])


def _own_openems(d: Path) -> Path:
    (d / "bin").mkdir(parents=True)
    for f in ("openEMS", "nf2ff"):
        (d / "bin" / f).write_text("#!/bin/sh\n")
        (d / "bin" / f).chmod(0o755)
    return d


def test_openems_apart_from_the_image_runs_on_the_image_loader(tmp_path, monkeypatch):
    for v in ("HIVE_TOOL_OPENEMS", *solvers.ENV_VARS):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HIVE_TOOL_VERSIONS", str(tmp_path / "versions"))
    t = _fake_tree(tmp_path)
    monkeypatch.setattr(solvers, "SEARCH", [str(t)])
    ld = str(t / "lib64/ld-linux-x86-64.so.2")
    image = solvers.command("openems", ["deck.xml"])[0]
    assert image[3] == str(t / solvers.TOOLS["openems"][0])                # not installed: the image's
    own = _own_openems(tmp_path / "versions/openems" / solvers.OPENEMS_VER / "root")
    for tool, prog in (("openems", "openEMS"), ("nf2ff", "nf2ff")):         # both from one build
        argv, env = solvers.command(tool, ["deck.xml"])
        assert argv == [ld, "--library-path", f"{own}/lib:{image[2]}", str(own / "bin" / prog), "deck.xml"]
        assert solvers.tool_path(tool) == own / "bin" / prog and "OMP_NUM_THREADS" in env
    assert solvers.own_build("palace") is None
    assert solvers.command("openems", ["deck.xml"], t)[0] == image          # a named tree brings its own
    monkeypatch.setenv("HIVE_TOOL_OPENEMS", "image")
    assert solvers.command("openems", ["deck.xml"])[0] == image
    monkeypatch.setenv("HIVE_TOOL_OPENEMS", str(tmp_path))
    with pytest.raises(solvers.SolverError, match="no program bin/nf2ff"):
        solvers.tool_path("openems")


def test_probe_names_the_build_that_runs(tmp_path, monkeypatch):
    for v in ("HIVE_TOOL_PALACE", *solvers.ENV_VARS):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HIVE_TOOL_VERSIONS", str(tmp_path))
    monkeypatch.setattr(solvers, "SEARCH", [str(_fake_tree(tmp_path))])
    monkeypatch.setenv("HWDE_SOLVER_FRONTS", "")
    monkeypatch.setattr(solvers, "TOOLS", {"palace": solvers.TOOLS["palace"]})   # the fake tree's can't run
    _own_palace(tmp_path / "palace" / solvers.PALACE_VER)
    assert solvers.probe()["tools"]["palace"]["version"] == "v9.9.9"


def test_our_own_palace_is_the_default_where_it_is_installed(tmp_path, monkeypatch):
    for v in ("HIVE_TOOL_PALACE", *solvers.ENV_VARS):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HIVE_TOOL_VERSIONS", str(tmp_path))
    t = _fake_tree(tmp_path)
    monkeypatch.setattr(solvers, "SEARCH", [str(t)])
    assert solvers.own_build("palace") is None               # not installed: the image's
    own = _own_palace(tmp_path / "palace" / solvers.PALACE_VER)
    assert solvers.tool_path("palace") == own / solvers.OWN_PALACE
    assert solvers.own_build("openems") is None              # each tool has its own folder
    assert solvers.own_build("palace", t) is None            # a named tree brings its own
    monkeypatch.setenv("HIVE_TOOL_PALACE", "image")
    assert solvers.own_build("palace") is None
    monkeypatch.delenv("HIVE_TOOL_PALACE")
    monkeypatch.setenv(solvers.ENV_VARS[0], str(t))
    assert solvers.own_build("palace") is None


def test_a_missing_build_apart_from_the_image_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_TOOL_PALACE", str(tmp_path))
    with pytest.raises(solvers.SolverError, match="no program palace-h2"):
        solvers.command("palace", ["c.json"])


@pytest.mark.parametrize("net, limit", [(("bwrap",), 100), ((), 400)])
def test_one_rank_gets_the_time_of_the_ranks_it_replaces(tmp_path, monkeypatch, net, limit):
    seen = {}
    monkeypatch.setattr(solvers, "own_net", lambda: net)
    monkeypatch.setattr(solvers, "mpi_command", lambda *a: (["palace"], {}))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: seen.update(k) or subprocess.CompletedProcess(a, 0, "", ""))
    empalace._run_palace("c.json", tmp_path, 4, 100)
    assert seen["timeout"] == limit


def _at_work_in(d: Path) -> list[str]:
    """The processes whose working folder is `d`."""
    out = []
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if os.readlink(p / "cwd") == str(d):
                out.append(p.name)
        except OSError:
            pass
    return out


def test_own_net_has_only_loopback_and_a_kill_leaves_nothing(tmp_path, fresh_own_net):
    if not solvers.own_net():
        pytest.skip("bwrap can't make a network here")
    code = ("import os, socket, time; "
            "print(os.readlink('/proc/self/ns/net'), [n for _, n in socket.if_nameindex()], "
            "sep='|', flush=True); time.sleep(60)")
    p = subprocess.Popen([*solvers.own_net(), sys.executable, "-c", code], cwd=tmp_path,
                         stdout=subprocess.PIPE, text=True)
    try:
        net, names = p.stdout.readline().strip().split("|")
        assert names == "['lo']" and net != os.readlink("/proc/self/ns/net")
        assert _at_work_in(tmp_path)
    finally:
        p.kill()     # what subprocess.run does at its time limit
        p.wait()
        p.stdout.close()
    end = time.monotonic() + 10
    while _at_work_in(tmp_path) and time.monotonic() < end:
        time.sleep(0.1)
    assert not _at_work_in(tmp_path)


def _front(tmp_path, monkeypatch, tools) -> Path:
    """A front program that prints its arguments and what run() hands it."""
    prog = tmp_path / "front"
    prog.write_text('#!/bin/sh\necho "$@"\necho "$HWDE_SOLVER_STOCK"\necho "$HWDE_SOLVER_TIMEOUT"\n')
    prog.chmod(0o755)
    cfg = tmp_path / "fronts.json"
    cfg.write_text(json.dumps({t: str(prog) for t in tools}))
    monkeypatch.setenv("HWDE_SOLVER_FRONTS", str(cfg))
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(_fake_tree(tmp_path)))
    return prog


def test_a_front_program_runs_in_the_tools_place(tmp_path, monkeypatch):
    prog = _front(tmp_path, monkeypatch, ["openems"])
    r = solvers.run("openems", ["deck.xml", "--numThreads=2"], timeout=77)
    args, stock, limit = r.stdout.splitlines()
    assert r.argv == [str(prog), "deck.xml", "--numThreads=2"] and r.ok
    assert args == "deck.xml --numThreads=2" and float(limit) == 77
    # the command it stands in for, whole, so it can fall back on it
    assert json.loads(stock) == solvers.command("openems", ["deck.xml", "--numThreads=2"])[0]
    assert solvers.fronts() == {"openems": str(prog)}


def test_no_front_leaves_the_stock_command(tmp_path, monkeypatch):
    prog = _front(tmp_path, monkeypatch, ["openems"])
    stock = solvers.command("openems", ["deck.xml"])[0]
    prog.unlink()                                   # named, but not there
    assert solvers.fronts() == {}
    prog.mkdir()                                    # a folder is no program
    assert solvers.fronts() == {}
    monkeypatch.setenv("HWDE_SOLVER_FRONTS", "")    # switched off
    assert solvers.fronts() == {}
    from lib import loadlib
    seen = []
    monkeypatch.setattr(loadlib, "run", lambda argv, **kw: seen.append(argv) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    solvers.run("openems", ["deck.xml"])
    assert seen == [stock]


def test_a_bad_fronts_file_is_an_error(tmp_path, monkeypatch):
    _front(tmp_path, monkeypatch, ["openens"])
    with pytest.raises(solvers.SolverError, match="openens"):
        solvers.fronts()
    (tmp_path / "fronts.json").write_text("[1]")
    with pytest.raises(solvers.SolverError, match="JSON object"):
        solvers.fronts()


def test_missing_tool_and_bad_override(tmp_path, monkeypatch):
    t = _fake_tree(tmp_path)
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(t))
    assert solvers.tool_path("palace") is None
    assert solvers.version("palace") is None
    with pytest.raises(solvers.SolverError):
        solvers.command("palace", [])
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(tmp_path / "nowhere"))
    with pytest.raises(solvers.SolverError):
        solvers.toolchain_root()


def _no_tree(tmp_path, monkeypatch, on_path=True) -> Path:
    """A machine with no tree; its PATH has an ngspice of its own, or nothing."""
    for var in solvers.ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(solvers, "SEARCH", [])
    monkeypatch.setenv("HIVE_TOOL_VERSIONS", str(tmp_path / "none"))
    monkeypatch.setenv("HWDE_SOLVER_FRONTS", "")
    d = tmp_path / "bin"
    d.mkdir()
    exe = d / "ngspice"
    if on_path:
        exe.write_text('#!/bin/sh\necho "** ngspice-42 : $SPICE_SCRIPTS"\n')
        exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(d))
    monkeypatch.delenv("SPICE_SCRIPTS", raising=False)
    return exe


def test_with_no_tree_ngspice_is_the_one_on_path(tmp_path, monkeypatch):
    exe = _no_tree(tmp_path, monkeypatch)
    assert solvers.tool_path("ngspice") == exe
    argv, env = solvers.command("ngspice", ["-b", "x.cir"])
    assert argv == [str(exe), "-b", "x.cir"]
    assert "SPICE_SCRIPTS" not in env and "SPICE_LIB_DIR" not in env    # it has its own
    assert solvers.version("ngspice") == "42"
    p = solvers.probe()
    assert p["toolchain"] is None
    assert {k for k, v in p["tools"].items() if v["version"]} == {"ngspice"}
    (tmp_path / "bin/xyce").symlink_to(exe)         # no other tool is taken from PATH
    (tmp_path / "bin/Xyce").symlink_to(exe)
    assert solvers.tool_path("xyce") is None
    with pytest.raises(solvers.SolverError, match="no IIC-OSIC-TOOLS tree"):
        solvers.command("xyce", [])


def test_with_no_tree_and_no_ngspice_it_is_missing(tmp_path, monkeypatch):
    _no_tree(tmp_path, monkeypatch, on_path=False)
    assert solvers.tool_path("ngspice") is None
    with pytest.raises(solvers.SolverError, match="no IIC-OSIC-TOOLS tree"):
        solvers.command("ngspice", [])


def test_a_tree_without_ngspice_does_not_borrow_the_one_on_path(tmp_path, monkeypatch):
    _no_tree(tmp_path, monkeypatch)
    t = _fake_tree(tmp_path)
    assert solvers.tool_path("ngspice", t) is None      # named by the caller
    monkeypatch.setattr(solvers, "SEARCH", [str(t)])    # found
    assert solvers.tool_path("ngspice") is None
    monkeypatch.setenv(solvers.ENV_VARS[0], str(t))     # named in the environment
    assert solvers.tool_path("ngspice") is None
    with pytest.raises(solvers.SolverError, match="ngspice not in"):
        solvers.command("ngspice", [])


def test_validate_reports_missing_not_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(_fake_tree(tmp_path)))
    res = sim_solve.validate({"palace_cavity", "fasthenry_bar"})
    assert {c["status"] for c in res["cases"]} == {"missing"}
    assert res["ok"]
    assert not sim_solve.validate({"fasthenry_bar"}, strict=True)["ok"]


# ---------------------------------------------------------------- ngspice init (XSPICE)

def test_ngspice_gets_hwdes_spinit_naming_the_trees_code_models(tmp_path, monkeypatch):
    t = _fake_tree(tmp_path)
    exe = t / solvers.TOOLS["ngspice"][0]
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    lib = t / solvers.NGSPICE_LIB
    lib.mkdir(parents=True)
    for cm in ("digital.cm", "analog.cm", "tlines.cm"):
        (lib / cm).write_text("")
    (lib / "r3_cmc.osdi").write_text("")
    monkeypatch.setenv("HWDE_EDA_TOOLCHAIN", str(t))
    monkeypatch.setattr(solvers, "CACHE", tmp_path / "cache")
    _, env = solvers.command("ngspice", ["-b", "x.cir"])
    spinit = (Path(env["SPICE_SCRIPTS"]) / "spinit").read_text()
    loads = [ln.split(None, 1)[1] for ln in spinit.splitlines() if ln.startswith("codemodel ")]
    assert loads == [str(lib / c) for c in ("analog.cm", "digital.cm", "tlines.cm")]
    assert "codemodel /foss/" not in spinit and "osdi" not in spinit
    assert [p.name for p in solvers.codemodels(t)] == ["analog.cm", "digital.cm", "tlines.cm"]
    # other tools keep the tree's own scripts dir
    exe2 = t / solvers.TOOLS["xyce"][0]
    exe2.parent.mkdir(parents=True)
    exe2.write_text("")
    assert solvers.command("xyce", [])[1]["SPICE_SCRIPTS"].endswith("share/ngspice/scripts")


def test_xspice_decks_and_their_known_answers():
    logic = sim_solve.xspice_logic_deck()
    for model in ("adc_bridge", "d_and", "d_dff", "dac_bridge"):
        assert model in logic
    # the counter reads n mod 16 just after clock edge n
    assert {k: e for k, (_, e) in sim_solve.XS_CNT.items()} == {
        "cnt5": 5, "cnt11": 11, "cnt16": 0, "cnt21": 5}
    assert [e for _, e in sim_solve.XS_AND.values()] == [0, 0, 0, 1]
    sd = sim_solve.sigma_delta_deck(0.25)
    assert "vin in 0 dc 0.25" in sd and f"to={10 + sim_solve.SD_CLOCKS}u" in sd
    assert "pre_osdi /x/r.osdi" in sim_solve.osdi_deck("/x/r.osdi")
    # a synthetic engine that gets everything right passes; one bit wrong fails
    good = {k: e for k, (_, e) in {**sim_solve.XS_AND, **sim_solve.XS_CNT}.items()}
    good.update(tdr=6e-6, tqr=6e-6 + sim_solve.XS_DELAY, tdf=8e-6, tqf=8e-6 + sim_solve.XS_DELAY)

    def engine(meas):
        return lambda tag, deck: meas if tag == "logic" else {
            "dens": float(deck.split("vin in 0 dc ")[1].split()[0])}
    assert sim_solve._xspice_case("x", "ngspice", engine(good))["status"] == "pass"
    bad = dict(good, cnt16=16.0)
    c = sim_solve._xspice_case("x", "ngspice", engine(bad))
    assert c["status"] == "fail" and c["checks"][0]["measured"] == 7 / 8
    late = dict(good, tqr=good["tqr"] + 1e-6)   # one clock late
    assert sim_solve._xspice_case("x", "ngspice", engine(late))["status"] == "fail"


# ---------------------------------------------------------------- decks

def test_microstrip_deck_is_csxcad_xml_with_probes_on_the_mesh():
    csx, where = em.microstrip_line(1.5, 0.8, 4.0, f_max=4e9)
    root = ET.fromstring(csx.xml())
    assert root.tag == "openEMS"
    bc = root.find("FDTD/BoundaryCond").attrib
    assert bc["zmin"] == "PEC" and bc["xmax"] == "PML_8"
    probes = {p.get("Name"): p for p in root.iter("ProbeBox")}
    assert set(probes) == {"u1", "u2", "u3", "i1", "i2"}
    xs = [float(v) for v in root.find("ContinuousStructure/RectilinearGrid/XLines").text.split(",")]
    for x in where["x"]:                # voltage probes sit on E lines
        assert any(abs(x - m) < 1e-9 for m in xs)
    for x in where["xi"]:               # current probes halfway, on H lines
        assert not any(abs(x - m) < 1e-9 for m in xs)
    zs = [float(v) for v in root.find("ContinuousStructure/RectilinearGrid/ZLines").text.split(",")]
    assert sum(1 for z in zs if z <= 0.8 + 1e-9) - 1 >= 6     # cells across h
    assert where["cells"] < 400_000     # stays a minutes-long solve


def test_z0_from_probes_recovers_a_synthetic_line(tmp_path):
    """Write the probes a lossless 50 ohm line with a standing wave would
    give and check the reader returns 50 ohm and its eps_eff, whatever the
    reflection."""
    import numpy as np
    z0, eps, f = 50.0, 3.0, 1e9
    beta = 2 * math.pi * f * math.sqrt(eps) / em.C0
    A, B = 1.0, 0.4 * np.exp(0.7j)               # incident + a reflected wave
    t = np.arange(0, 200e-9, 5e-12)
    where = {"x": [10.0, 10.5, 11.0], "xi": [10.25, 10.75]}

    def write(name, phasor):
        v = np.real(phasor * np.exp(2j * math.pi * f * t)) * np.hanning(t.size)
        (tmp_path / name).write_text("% t v\n" + "\n".join(f"{a:.6e}\t{b:.9e}" for a, b in zip(t, v)))
    for n, x in zip(("u1", "u2", "u3"), where["x"]):
        xm = x * 1e-3
        write(n, A * np.exp(-1j * beta * xm) + B * np.exp(1j * beta * xm))
    for n, x in zip(("i1", "i2"), where["xi"]):
        xm = x * 1e-3
        write(n, (A * np.exp(-1j * beta * xm) - B * np.exp(1j * beta * xm)) / z0)
    row = em.microstrip_z0_from_probes(tmp_path, where, [f])[0]
    assert row["z0"] == pytest.approx(z0, rel=2e-3)
    assert row["eps_eff"] == pytest.approx(eps, rel=2e-3)


def test_cavity_modes_counts_te_and_tm():
    a, b, d = 40.0, 30.0, 20.0
    modes = em.cavity_modes(a, b, d, 4)
    # d is the short side, so TM110 (no field variation along z) is lowest
    tm110 = em.C0 / 2 * math.sqrt((1 / a) ** 2 + (1 / b) ** 2) * 1e3 / 1e9
    te101 = em.C0 / 2 * math.sqrt((1 / a) ** 2 + (1 / d) ** 2) * 1e3 / 1e9
    assert modes[0] == pytest.approx(tm110)
    assert modes[1] == pytest.approx(te101)
    assert modes[2] == pytest.approx(modes[3])     # TE111 / TM111


def test_palace_config_and_geo():
    cfg = em.palace_eigen_config("box.msh", 4, 5.0)
    assert cfg["Problem"]["Type"] == "Eigenmode"
    assert cfg["Boundaries"]["PEC"]["Attributes"] == [2]
    geo = em.box_mesh_geo(40, 30, 20, 6.0)
    assert "Box(1) = {0, 0, 0, 40, 30, 20}" in geo and "MshFileVersion = 2.2" in geo


ZC_SAMPLE = """Row 1:  n1  to  n2
Impedance matrix for frequency = 1000 1 x 1
    0.00492611  +4.38967e-05j
"""

FASTERCAP_SAMPLE = """Iteration number #2 ***************************
Capacitance matrix is:
Dimension 1 x 1
1  7.30197e-11
Weighted Frobenius norm of the difference between capacitance (auto option): 0.00178078
"""


def test_extraction_readers(tmp_path):
    (tmp_path / "Zc.mat").write_text(ZC_SAMPLE)
    f, z = em.read_zc(tmp_path / "Zc.mat")
    assert f == 1000 and z == complex(0.00492611, 4.38967e-05)
    assert em.read_fastercap("Capacitance matrix is:\nDimension 1 x 1\n1  1e-12\n" + FASTERCAP_SAMPLE) \
        == pytest.approx(7.30197e-11)
    deck = em.fasthenry_bar(10, 1, 0.035)
    assert ".units mm" in deck and "sigma=58000.0" in deck and ".external N1 N2" in deck
    cube = em.fastercap_cube(1.0, 2).splitlines()
    assert len(cube) == 1 + 6 * 4
    assert max(abs(float(v)) for ln in cube[1:] for v in ln.split()[2:]) == pytest.approx(1e-3)


def test_bar_inductance_formula():
    # Ruehli's partial self-inductance, 10 mm x 1 mm x 35 um: ~6.97 nH
    assert em.bar_partial_inductance(10, 1, 0.035) == pytest.approx(6.969e-9, rel=1e-3)


# ---------------------------------------------------------------- thermal

@pytest.mark.parametrize("name", ["thermal_fin", "thermal_point", "electrothermal"])
def test_thermal_cases_meet_their_closed_forms(name, tmp_path):
    c = sim_solve.CASES[name][1](tmp_path)
    assert c["status"] == "pass", c


def test_strip_selfheat_closed_forms_agree():
    from lib import thermalfv as th
    R0, hA, I = 0.01, 0.05, 10.0
    th_i = th.strip_selfheat(I, R0, hA)
    V = I * R0 * (1 + th.ALPHA_CU * th_i)          # the volts that carry I hot
    assert th.strip_selfheat_v(V, R0, hA) == pytest.approx(th_i, rel=1e-9)
    assert th.strip_selfheat(1e3, R0, hA) == math.inf       # runaway


def test_harmonic_mean_resolves_copper_edges():
    """A copper strip into bare FR4 conducts like the FR4 at the joint, not
    like the average of the two."""
    import numpy as np
    from lib import thermalfv as th
    ks = np.array([[th.K_CU * 35e-6] * 5 + [th.K_FR4 * 1.6e-3] * 5])
    fixed = np.full(ks.shape, np.nan)
    fixed[0, 0], fixed[0, -1] = 1.0, 0.0
    T = th.solve_plane(ks, 0.0, np.zeros(ks.shape), 1e-3, fixed=fixed)
    # nearly all the drop is across the FR4 half
    assert T[0, 4] > 0.95 and T[0, 5] < T[0, 4]


# ---------------------------------------------------------------- live

@live
@pytest.mark.parametrize("name", ["circuit_ngspice", "circuit_xyce", "fasthenry_bar", "fasthenry_pair",
                                  "fastercap_cube", "circuit_xspice", "circuit_osdi",
                                  "circuit_xspice_kicad"])
def test_live_solver_validates(name):
    res = sim_solve.validate({name})
    c = res["cases"][0]
    assert c["status"] == "pass", c


@live
def test_live_palace_validates():
    c = sim_solve.validate({"palace_cavity"})["cases"][0]
    assert c["status"] == "pass", c


@live
def test_live_palace_ranks_agree_in_a_network_of_their_own(tmp_path, fresh_own_net):
    if not solvers.own_net():
        pytest.skip("bwrap can't make a network here")
    ref = em.cavity_modes(40, 30, 20, 4)
    (tmp_path / "box.geo").write_text(em.box_mesh_geo(40, 30, 20, size=6.0))
    solvers.run("gmsh", ["box.geo", "-3", "-o", "box.msh"], cwd=tmp_path, timeout=1200)
    (tmp_path / "c.json").write_text(json.dumps(em.palace_eigen_config("box.msh", 4, ref[0] * 0.9)))
    argv, env = solvers.mpi_command("palace", ["c.json"], 2)
    # two at once: each has its own network and shares /dev/shm with the other
    jobs = []
    for d in (tmp_path / "a", tmp_path / "b"):
        d.mkdir()
        for f in ("box.msh", "c.json"):
            (d / f).write_bytes((tmp_path / f).read_bytes())
        with open(d / "log", "w") as log:
            jobs.append((d, subprocess.Popen(argv, cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT)))
    for d, p in jobs:
        assert p.wait(timeout=800) == 0, (d / "log").read_text()[-600:]
        assert em.palace_eigs(d / "postpro")[:4] == pytest.approx(ref, rel=0.005)


@live
def test_live_openems_validates():
    c = sim_solve.validate({"openems_microstrip"})["cases"][0]
    assert c["status"] == "pass", c


# ---------------------------------------------------------------- planar

def test_planar_deck_writes_polygons_ports_and_probes():
    poly = [[0, -1.4], [30, -1.4], [30, 1.4], [0, 1.4]]
    ports = [{"x": 0, "y": 0, "dir": "-x", "w": 2.8}, {"x": 30, "y": 0, "dir": "+x", "w": 2.8}]
    csx, where = em.planar_deck([poly], ports, 1.53, 4.5, 6e9, excite=1)
    root = ET.fromstring(csx.xml())
    polys = root.findall(".//Polygon")
    assert len(polys) == 3                        # the circuit + one feed per port
    assert all(p.get("NormDir") == "2" and float(p.get("Elevation")) == 1.53 for p in polys)
    assert len(polys[0].findall("Vertex")) == 4
    names = {p.get("Name") for p in root.iter() if p.get("Name")}
    assert {"src1", "port0", "port1"} <= names and "src0" not in names
    assert {f"p{k}u{j}" for k in (0, 1) for j in range(3)} <= names
    for pr in where["ports"]:
        d = pr["dist"]
        assert d[0] < d[1] < d[2]
    xs = [float(v) for v in root.find(".//XLines").text.split(",")]
    for edge in (0.0, 30.0):                      # copper edges have their own lines
        assert any(abs(x - edge) < 1e-6 for x in xs)


def test_axis_lines_leave_no_sliver_at_unrounded_ends():
    """lo/hi with more than 6 decimals: the graded runs must not add a line
    next to the rounded edge (a 2e-7 mm cell stopped a run at 0.13 ps)."""
    lo, hi = 9.829597189, 91.407402811
    lines = em._axis_lines([lo, 25.5, 75.737, hi], lo, hi, 0.5, 3.0, 6.0)
    assert min(b - a for a, b in zip(lines, lines[1:])) >= 0.5 / 4 - 1e-9
    assert round(lo, 6) in lines and round(hi, 6) in lines


def test_planar_waves_recover_a_and_b(tmp_path):
    """Probes a line with a known incident and reflected wave would give:
    the reader returns both at the reference plane, whatever the reflection."""
    import numpy as np
    eps, f = 3.0, 2e9
    beta = 2 * math.pi * f * math.sqrt(eps) / em.C0
    a, b = 1.0 * np.exp(0.3j), 0.35 * np.exp(-1.1j)
    t = np.arange(0, 100e-9, 2e-12)
    where = {"ports": [{"dist": [5.0, 10.0, 15.0]}]}
    for j, s in enumerate(where["ports"][0]["dist"]):
        sm = s * 1e-3
        ph = a * np.exp(1j * beta * sm) + b * np.exp(-1j * beta * sm)   # V(s) = a e^gs + b e^-gs
        v = np.real(ph * np.exp(2j * math.pi * f * t)) * np.hanning(t.size)
        (tmp_path / f"p0u{j}").write_text("% t v\n" + "\n".join(f"{x:.6e}\t{y:.9e}" for x, y in zip(t, v)))
    (ga, gb), = em.planar_waves(tmp_path, where, 0, [f])
    assert abs(gb / ga - b / a) < 1e-3


def _write_probes(path, port, dist, a, b, beta, f):
    import numpy as np
    t = np.arange(0, 100e-9, 2e-12)
    for j, s in enumerate(dist):
        sm = s * 1e-3
        v = 0
        for fi, ai, bi, bti in zip(f, a, b, beta):
            ph = ai * np.exp(1j * bti * sm) + bi * np.exp(-1j * bti * sm)
            v = v + np.real(ph * np.exp(2j * math.pi * fi * t))
        v = v * np.hanning(t.size)
        (path / f"p{port}u{j}").write_text("% t v\n" + "\n".join(f"{x:.6e}\t{y:.9e}" for x, y in zip(t, v)))


def test_planar_waves_survive_a_null_on_the_middle_probe(tmp_path):
    """Everything reflected (an open), with a null on the middle probe at one
    frequency: the old per-frequency gamma divided by that probe and read
    |S11| of 1.19 on rf-kit's ring. The band's fit stays at the true value."""
    freqs = [1e9, 1.5e9, 2e9, 2.5e9, 3e9, 3.5e9, 4e9]
    beta = [2 * math.pi * f * math.sqrt(3.0) / em.C0 for f in freqs]
    dist = [5.0, 10.0, 15.0]
    # V(s) = a e^(jbs) + b e^(-jbs) = 0 at s1 for the middle frequency
    a = [1.0 + 0j] * len(freqs)
    b = [np.exp(1j * (math.pi + 2 * bt * dist[1] * 1e-3)) if i == 3 else 1.0 + 0j
         for i, bt in enumerate(beta)]
    _write_probes(tmp_path, 0, dist, a, b, beta, freqs)
    got = em.planar_waves(tmp_path, {"ports": [{"dist": dist}]}, 0, freqs)
    for (ga, gb), want_a, want_b in zip(got, a, b):
        assert abs(gb / ga - want_b / want_a) < 5e-3


def test_planar_s_matrix_removes_the_far_end_reflection(tmp_path):
    """A matched thru with both 50 ohm ends reflecting G: one column reads
    |S11| = |G|, S = B A^-1 reads the thru."""
    freqs = [1e9, 2e9, 3e9, 4e9]
    beta = [2 * math.pi * f * math.sqrt(3.0) / em.C0 for f in freqs]
    dist = [5.0, 10.0, 15.0]
    where = {"ports": [{"dist": dist}, {"dist": dist}]}
    gam, tt = 0.15, [np.exp(-1j * bt * 0.03) for bt in beta]
    runs = [tmp_path / "e0", tmp_path / "e1"]
    for e, sim in enumerate(runs):
        sim.mkdir()
        # the source's wave crosses, the far end sends G of it back, ignoring
        # the second bounce: a_e = 1, b_far = t, a_far = G t, b_e = G t^2
        for k in range(2):
            a = [1.0 + 0j if k == e else gam * x for x in tt]
            b = [gam * x * x if k == e else x for x in tt]
            _write_probes(sim, k, dist, a, b, beta, freqs)
    one = em.planar_sparams(runs[0], where, 0, freqs)
    assert abs(one[1][0]) == pytest.approx(gam, abs=0.01)
    cols = em.planar_s_matrix(runs, where, freqs)
    for m in range(len(freqs)):
        assert abs(cols[0][m][0]) < 0.01 and abs(cols[0][m][1]) == pytest.approx(1.0, abs=0.01)
        assert cols[0][m][1] == pytest.approx(cols[1][m][0], abs=0.01)


def test_planar_s_matrix_holds_the_deck_alpha_against_probe_error(tmp_path, monkeypatch):
    """A lossless thru whose probes carry a small amplitude error that leans
    opposite ways in the two runs (what the live 30 mm thru does): fitted run by
    run its alpha flips sign and reads as gain. Held at the deck's 0, S21 stays
    passive and alpha can't flip."""
    freqs = [1e9 + 0.25e9 * i for i in range(21)]
    beta = [2 * math.pi * f * math.sqrt(3.0) / em.C0 for f in freqs]
    dist = [5.0, 10.0, 15.0]
    tt = [np.exp(-1j * bt * 0.03) for bt in beta]
    runs = [tmp_path / "e0", tmp_path / "e1"]
    for e, sim in enumerate(runs):
        sim.mkdir()
        for k in range(2):
            a = [1.0 + 0j if k == e else 0j for _ in tt]
            b = [0j if k == e else x for x in tt]
            us = []
            for j, s in enumerate(dist):
                sm = s * 1e-3
                # the error: a slope along the feed, the sign set by the wave's way
                lean = 1 + (1 if k == e else -1) * 0.001 * (j - 1)
                us.append([lean * (ai * np.exp(1j * bt * sm) + bi * np.exp(-1j * bt * sm))
                           for ai, bi, bt in zip(a, b, beta)])
            np.save(sim / f"us{k}.npy", np.array(us))
    monkeypatch.setattr(em, "_feed_probes", lambda sim, k, fr: list(np.load(sim / f"us{k}.npy")))
    where = {"ports": [{"dist": dist, "alpha": 0.0}, {"dist": dist, "alpha": 0.0}]}
    held = em.planar_s_matrix(runs, where, freqs)
    assert all(g.real == 0 for g in em.planar_gammas(runs, where, freqs)[0])
    # fitted free the same error reads as gain; held it stays within the lean
    assert max(abs(c[1]) for c in held[0]) < 1.0005
    free = em.planar_s_matrix(runs, {"ports": [{"dist": dist}, {"dist": dist}]}, freqs)
    assert max(abs(c[1]) for c in free[0]) > 1.0005


def test_feed_alpha_is_the_closed_form_dielectric_loss():
    """FR4-like, tan d 0.02 at 3 GHz on 50 ohm: Pozar's 3.198, about 1 Np/m."""
    w, h, er, td, f = 3.06, 1.6, 4.5, 0.02, 3e9
    kappa = 2 * math.pi * f * em.EPS0 * er * td
    a = em._feed_alpha(w, h, er, kappa)
    eeff = (er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 / (w / h))
    k0 = 2 * math.pi * f / em.C0
    assert a == pytest.approx(k0 * er * (eeff - 1) * td / (2 * math.sqrt(eeff) * (er - 1)), rel=1e-3)
    assert em._feed_alpha(w, h, er, 0.0) == 0.0


def test_planar_waves_reject_a_silent_probe(tmp_path):
    """A probe openEMS left at zero (run stopped early) is an error, not a
    ZeroDivisionError deep in the wave fit."""
    where = {"ports": [{"dist": [5.0, 10.0, 15.0]}]}
    for j in range(3):
        (tmp_path / f"p0u{j}").write_text("% t v\n" + "\n".join(f"{i * 1e-12:.6e}\t0" for i in range(50)))
    with pytest.raises(solvers.SolverError, match="no signal"):
        em.planar_waves(tmp_path, where, 0, [2e9])


def test_touchstone_two_port_is_column_major():
    cols = {0: [[0.1 + 0j, 0.9 + 0j]]}             # S11, S21 from port 1's run
    line = em.touchstone([1e9], cols, 2).splitlines()[-1].split()
    assert [float(v) for v in line[1:]] == [0.1, 0, 0.9, 0, 0, 0, 0, 0]


def test_planar_geom_cuts_custom_pads_and_skips_npth(tmp_path):
    pcb = tmp_path / "c.kicad_pcb"
    pcb.write_text('''(kicad_pcb (version 20240108) (generator test)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
    (layer "dielectric 1" (type "core") (thickness 1.53) (material "FR4") (epsilon_r 4.5))
    (layer "B.Cu" (type "copper") (thickness 0.035))))
  (net 0 "") (net 1 "A")
  (footprint "t:RF" (layer "F.Cu") (at 10 10)
    (property "Reference" "RFS1")
    (pad "1" smd custom (at 0 0) (size 0.2 0.2) (layers "F.Cu" "F.Mask") (net 1 "A")
      (options (clearance outline) (anchor rect))
      (primitives (gr_poly (pts (xy -5 -1) (xy 5 -1) (xy 5 1) (xy -5 1)) (width 0) (fill yes))))
    (pad "" np_thru_hole circle (at 0 4) (size 0.5 0.5) (drill 0.5) (layers "*.Cu" "*.Mask")))
)
''')
    g = sim_solve.planar_geom(str(pcb), [0, 0, 20, 20], [{"x": 5, "y": 10, "dir": "-x", "w": 2}])
    assert g["h"] == pytest.approx(1.53) and g["er"] == pytest.approx(4.5)
    assert len(g["polys"]) == 1
    xs = [p[0] for p in g["polys"][0]]
    assert min(xs) == pytest.approx(5) and max(xs) == pytest.approx(15)   # the polygon, not a 0.2 mm box


def test_no_holes_splits_a_ring():
    from shapely.geometry import Point
    ring = Point(0, 0).buffer(10).difference(Point(0, 0).buffer(8))
    pieces = sim_solve._no_holes(ring)
    assert len(pieces) >= 2 and all(not p.interiors for p in pieces)
    assert sum(p.area for p in pieces) == pytest.approx(ring.area, rel=1e-6)


@live
def test_live_planar_thru_line_is_transparent(tmp_path):
    geo = {"h": 1.53, "er": 4.5, "polys": [[[0, -1.4265], [30, -1.4265], [30, 1.4265], [0, 1.4265]]],
           "ports": [{"x": 0, "y": 0, "dir": "-x", "w": 2.853}, {"x": 30, "y": 0, "dir": "+x", "w": 2.853}]}
    res = sim_solve.planar(geo, [0, 1], 6e9, f_min=1e9, points=41, loss="none")
    for s11, s21 in zip(res["s"]["S11"], res["s"]["S21"]):
        assert abs(complex(*s21)) == pytest.approx(1.0, abs=0.02)
        assert abs(complex(*s11)) < 0.056       # -25 dB (was -19 from one excitation)
    # #483 checks the solve's own S; #565: this thru has to pass it
    q = res["quality"]
    assert q["ok"], q["errors"]
    assert q["levels"]["causality"] == "good"
    # With alpha held, passivity says nothing about the fitted phase, so check it
    # on its own: eps_eff at 3.5 GHz against Kirschning-Jansen's 3.47. A probe
    # 3.8 mm from the lumped port read 3.646 here and still passed everything above.
    mid = res["freqs"].index(3.5e9)
    for port in res["feed_eps_eff"]:
        assert port[mid] == pytest.approx(3.47, rel=0.02)
