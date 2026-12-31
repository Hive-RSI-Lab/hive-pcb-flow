"""solvers.py - the open solvers hwde drives, from an IIC-OSIC-TOOLS tree.

The Hive keeps a read-only, unpacked IIC-OSIC-TOOLS image (the chip-flow
module's toolchain) that already holds the open simulators a board needs:

  ngspice    circuit (SPICE), the standalone binary
  xyce       circuit (Sandia Xyce, a second SPICE engine to cross-check ngspice)
  openems    full-wave 3D FDTD (openEMS + CSXCAD), driven by XML decks
  palace     full-wave 3D FEM (AWS Palace: eigenmode, driven S-params,
             electrostatic / magnetostatic extraction), driven by JSON + gmsh
  gmsh       the mesher Palace reads
  fasthenry  quasi-static inductance / resistance extraction (FastHenry2)
  fastercap  quasi-static capacitance extraction (FasterCap)
  openvaf    Verilog-A -> OSDI compiler, for compact models in ngspice

ngspice runs with hwde's own spinit (ngspice_init_dir): the tree's names
/foss/tools/... for its XSPICE code models (digital.cm, analog.cm,
tlines.cm, ...), so without it no `A` device or `d_` model parses.

Every binary there is an Ubuntu 24.04 ELF built against glibc 2.39, and the
host's libc is newer, so each one runs through the image's own loader
(`ld-linux-x86-64.so.2 --library-path ...`), never the kernel's PT_INTERP
(the same approach as hive-chip-flow's bin/eda, see there for the long
account). Two traps of the tree that bin/eda's generic path does not cover:

  * usr/lib/x86_64-linux-gnu/liblapack.so.3 and libblas.so.3 are absolute
    symlinks into /etc/alternatives, so they resolve to the HOST's lapack,
    which wants the host's libm (GLIBC_2.43) and kills Xyce at load. The
    library path therefore names the image's openblas-pthread/ directory
    first, which holds real copies.
  * Xyce and Palace are MPI programs. Started bare, Open MPI's singleton
    init spawns `orted` by name, outside the loader, and dies. OPAL_PREFIX
    points Open MPI at the image, and ess_singleton_isolated=1 keeps the
    singleton from spawning anything; one rank is all hwde asks of either.

The tree is found at HWDE_EDA_TOOLCHAIN (or EDA_TOOLCHAIN, chip-flow's name),
else the newest /opt/eda-toolchain/iic-osic-tools-* or
~/.cc/toolchains/iic-osic-tools-*. No tree: every tool reports missing and
the callers say so; nothing here installs anything.

Palace and openEMS (with nf2ff) don't have to come from the tree: where the
release named by PALACE_VER or OPENEMS_VER is installed apart from it, that one
runs (own_build()).

A machine may put a front program before a tool (fronts()), for example one
that runs openEMS on a graphics card and falls back to the tree's own.

HFSS (Ansys) is the commercial full-wave reference. It needs a licence,
which is money and the person's call, so hwde does not drive it: Palace and
openEMS are the open stand-ins, each validated against closed-form answers
(sim_solve.py validate, docs/solvers.md).
"""
from __future__ import annotations

import functools
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_VARS = ("HWDE_EDA_TOOLCHAIN", "EDA_TOOLCHAIN")
SEARCH = ("/opt/eda-toolchain/iic-osic-tools-*",
          "~/.cc/toolchains/iic-osic-tools-*")

# tool -> (path in the tree, args that print its version, version regex)
TOOLS = {
    "ngspice": ("foss/tools/ngspice/bin/ngspice", ["-v"], r"ngspice-(\S+)"),
    "xyce": ("foss/tools/xyce/bin/Xyce", ["-v"], r"Xyce Release (\S+)"),
    "openems": ("foss/tools/openems/bin/openEMS", [], r"version (v\S+)"),
    "nf2ff": ("foss/tools/openems/bin/nf2ff", [], r"(nf2ff), near-field"),
    "palace": ("foss/tools/palace/bin/palace-x86_64.bin", ["--version"],
               r"(?i)palace[^\n]*?(v?\d+\.\d+[\w.\-+]*)"),
    "gmsh": ("usr/bin/gmsh", ["--version"], r"(\d+\.\d+\.\d+)"),
    "fasthenry": ("foss/tools/rftoolkit/bin/fasthenry", [],
                  r"FastHenry (\S+)"),
    "fastercap": ("foss/tools/rftoolkit/bin/FasterCap", ["-v"],
                  r"(?i)FasterCap[^\n]*?(\d+\.\d+\.\d+)"),
    # bin/openvaf is an absolute symlink to /foss/...; openvaf-r is the ELF.
    "openvaf": ("foss/tools/openvaf/bin/openvaf-r", ["--version"],
                r"OpenVAF\S*\s+(\S+)"),
}

# The Palace and openEMS we run: these releases, apart from the image, where they
# are installed (own_build()). Everywhere else the image's run.
PALACE_VER = "0.20.0"
OPENEMS_VER = "0.37.0"
OWN_PALACE = "bin/palace-x86_64.bin"
OWN_WRAPPER = "palace-h2"
# tool -> (variable that picks the build, its folder under HIVE_TOOL_VERSIONS,
#          the programs it must hold, the tool's own first)
OWN = {
    "palace": ("HIVE_TOOL_PALACE", f"palace/{PALACE_VER}", (OWN_PALACE, OWN_WRAPPER)),
    "openems": ("HIVE_TOOL_OPENEMS", f"openems/{OPENEMS_VER}/root", ("bin/openEMS", "bin/nf2ff")),
    "nf2ff": ("HIVE_TOOL_OPENEMS", f"openems/{OPENEMS_VER}/root", ("bin/nf2ff", "bin/openEMS")),
}

# What each solver is for, for probe's table and docs/solvers.md.
KIND = {
    "ngspice": "circuit",
    "xyce": "circuit",
    "openems": "full-wave EM (FDTD)",
    "nf2ff": "openEMS near-field to far-field transform",
    "palace": "full-wave EM (FEM) + electrostatic/magnetostatic",
    "gmsh": "mesher",
    "fasthenry": "quasi-static L/R extraction",
    "fastercap": "quasi-static C extraction",
    "openvaf": "Verilog-A compiler (OSDI models for ngspice)",
}

# ngspice's XSPICE code models and the tree's prebuilt OSDI models.
NGSPICE_LIB = "foss/tools/ngspice/lib/ngspice"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or "~/.cache").expanduser() / "hwde"


class SolverError(RuntimeError):
    pass


class SolverTimeout(SolverError):
    """The solver ran past its (load-stretched) time limit: slow, not wrong."""


def toolchain_root() -> Path | None:
    for var in ENV_VARS:
        val = os.environ.get(var)
        if val:
            p = Path(val).expanduser()
            if not p.is_dir():
                raise SolverError(f"{var}={val} is not a directory")
            return p
    found: list[str] = []
    for pat in SEARCH:
        found += glob.glob(os.path.expanduser(pat))
    found = [f for f in found if Path(f, "lib64/ld-linux-x86-64.so.2").exists()]
    return Path(sorted(found)[-1]) if found else None


def _libpath(t: Path) -> str:
    u = t / "usr/lib/x86_64-linux-gnu"
    dirs = [u / "openblas-pthread", u, t / "usr/lib", u / "openmpi/lib",
            t / "foss/tools/openems/lib", t / "foss/tools/xyce/lib",
            t / "foss/tools/palace/lib"]
    return ":".join(str(d) for d in dirs)


def own_build(tool: str, root: Path | None = None) -> Path | None:
    """The folder of the build that runs instead of the image's, or None.

    OWN lists the tools that have one. Its variable names the folder, or is
    `image` for the image's own. Unset, it is the pinned release's folder in
    HIVE_TOOL_VERSIONS (~/tools/versions) if that is there, unless the caller or
    ENV_VARS names a tree: a named tree brings its own tools. A Palace folder holds
    palace-h2, whose `--exec CMD ...` starts CMD with that build's libraries and
    Open MPI. An openEMS folder holds bin/ and lib/ and takes the rest (the loader,
    hdf5, vtk, boost) from the tree."""
    if tool not in OWN:
        return None
    var, sub, files = OWN[tool]
    name = os.environ.get(var)
    if name == "image":
        return None
    if name:
        d = Path(name).expanduser()
    elif root or any(os.environ.get(v) for v in ENV_VARS):
        return None
    else:
        d = Path(os.environ.get("HIVE_TOOL_VERSIONS") or "~/tools/versions").expanduser() / sub
    for f in reversed(files):
        if not (d / f).is_file() or not os.access(d / f, os.X_OK):
            if not name:
                return None
            raise SolverError(f"{var}={name}: no program {f} there")
    return d


def tool_path(tool: str, root: Path | None = None) -> Path | None:
    """The program, or None. With no tree at all, the ngspice on PATH (a distribution's
    package) stands in: it is the one tool here that a machine often has by itself."""
    own = own_build(tool, root)
    if own:
        return own / OWN[tool][2][0]
    t = root or toolchain_root()
    if t is None and tool == "ngspice":
        exe = shutil.which(tool)
        return Path(exe) if exe else None
    if t is None or tool not in TOOLS:
        return None
    p = t / TOOLS[tool][0]
    return p if p.exists() else None


def command(tool: str, args: list[str], root: Path | None = None) -> tuple[list[str], dict]:
    """argv and environment that run `tool args` through the image's loader (an
    own_build() of openEMS too, its own libraries first), or through Palace's
    own_build() wrapper. With no tree, the ngspice on PATH runs as it is, with its
    own init file and code models."""
    own = own_build(tool, root)
    if own and tool == "palace":
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OMPI_MCA_", "PRTE_MCA_", "OPAL_"))}
        env.setdefault("OMP_NUM_THREADS", "4")
        env.setdefault("OPENBLAS_NUM_THREADS", "1")
        return [str(own / OWN_WRAPPER), "--exec", str(own / OWN_PALACE), *args], env
    t = root or toolchain_root()
    if t is None:
        exe = tool_path(tool)
        if exe is None:
            raise SolverError("no IIC-OSIC-TOOLS tree (set HWDE_EDA_TOOLCHAIN)")
        return [str(exe), *args], dict(os.environ)
    exe = tool_path(tool, root) if own else tool_path(tool, t)
    if exe is None:
        raise SolverError(f"{tool} not in {t}")
    env = dict(os.environ)
    env.update({
        "OPAL_PREFIX": str(t / "usr"),
        "OMPI_MCA_ess_singleton_isolated": "1",
        "OMPI_MCA_btl": "self,vader",
        "OMPI_MCA_pml": "ob1",
        "OMPI_MCA_plm": "isolated",
        "OMP_NUM_THREADS": env.get("OMP_NUM_THREADS", "4"),
        # openblas-pthread's pool busy-waits; on a loaded machine Xyce's
        # 4 s RC deck ran past 300 s with it (load 244, 10-30). hwde's decks
        # are small, so one BLAS thread costs nothing.
        "OPENBLAS_NUM_THREADS": env.get("OPENBLAS_NUM_THREADS", "1"),
        # ngspice looks for its code models and init file under its prefix.
        "SPICE_LIB_DIR": str(t / "foss/tools/ngspice/share/ngspice"),
        "SPICE_SCRIPTS": str(t / "foss/tools/ngspice/share/ngspice/scripts"),
        "HWLOC_COMPONENTS": "-linux",
    })
    if tool == "ngspice":
        # the tree's own spinit loads its code models from /foss/tools/...,
        # which isn't here: hwde writes one naming the real files.
        env["SPICE_SCRIPTS"] = str(ngspice_init_dir(t))
    env.pop("PYTHONHOME", None)
    ld = t / "lib64/ld-linux-x86-64.so.2"
    libs = f"{own / 'lib'}:{_libpath(t)}" if own else _libpath(t)
    return [str(ld), "--library-path", libs, str(exe), *args], env


def fronts() -> dict[str, str]:
    """{tool: program} from the JSON file HWDE_SOLVER_FRONTS names (default
    ~/.config/hwde/solver-fronts.json; set it empty for none). run() starts
    `program ARGS` in the tool's place. The program must write the same files
    and printout as the tool; HWDE_SOLVER_STOCK (a JSON argv) is the command
    it stands in for, to fall back on, and HWDE_SOLVER_TIMEOUT the seconds
    run() allows. An entry whose program isn't there is left out."""
    name = os.environ.get("HWDE_SOLVER_FRONTS", "~/.config/hwde/solver-fronts.json")
    f = Path(name).expanduser()
    if not name or not f.is_file():
        return {}
    try:
        d = json.loads(f.read_text())
        d = {k: str(Path(v).expanduser()) for k, v in d.items()}
    except (ValueError, AttributeError, TypeError) as e:
        raise SolverError(f"{f}: not a JSON object of tool: program ({e})") from e
    if set(d) - set(TOOLS):
        raise SolverError(f"{f}: unknown tool {sorted(set(d) - set(TOOLS))}")
    return {k: v for k, v in d.items() if os.access(v, os.X_OK) and Path(v).is_file()}


def python_command(script, args, root: Path | None = None) -> tuple[list[str], dict]:
    """argv and environment that run a script under the tree's own python
    (3.12, with gmsh's Python API, which hwde's venv doesn't carry). The script
    finds libgmsh through HWDE_GMSH_LIBDIR: gmsh.py's own search can't, through
    the loader."""
    t = root or toolchain_root()
    if t is None:
        raise SolverError("no IIC-OSIC-TOOLS tree (set HWDE_EDA_TOOLCHAIN)")
    env = dict(os.environ)
    env.update({"PYTHONHOME": str(t / "usr"), "PYTHONPATH": str(t / "usr/lib/python3/dist-packages"),
                "HWDE_GMSH_LIBDIR": str(t / "usr/lib/x86_64-linux-gnu"), "PYTHONNOUSERSITE": "1"})
    ld = t / "lib64/ld-linux-x86-64.so.2"
    return [str(ld), "--library-path", _libpath(t), str(t / "usr/bin/python3"), str(script), *map(str, args)], env


# A network of its own with only loopback in it, files and user unchanged. A
# time limit kills bwrap alone: setpriv makes mpirun die with it, and the ranks
# follow mpirun. Not --unshare-pid: Open MPI names its shared memory by mpirun's
# process number, which would then be the same in every job, and two jobs at
# once crash.
OWN_NET = ("--dev-bind", "/", "/", "--unshare-net", "--die-with-parent", "--",
           "setpriv", "--pdeathsig", "KILL", "--")


@functools.lru_cache(maxsize=1)
def own_net() -> tuple[str, ...]:
    """The prefix that runs a command in a loopback-only network, or () where
    bwrap (or setpriv) is missing or not allowed (macOS, some containers), said once."""
    exe = shutil.which("bwrap")
    if exe:
        try:
            if subprocess.run([exe, *OWN_NET, "true"], capture_output=True, timeout=30).returncode == 0:
                return (exe, *OWN_NET)
        except (OSError, subprocess.TimeoutExpired):
            pass
    print("solvers: bwrap can't give mpirun a network of its own here, so solver runs "
          "use one process, which opens no port, and take longer", file=sys.stderr)
    return ()


def mpi_command(tool: str, args: list[str], np: int, root: Path | None = None) -> tuple[list[str], dict]:
    """argv and environment for `np` ranks of `tool`, each started through the
    image's loader, by the image's mpirun (itself through the loader).

    mpirun listens on every interface whatever oob_tcp_if_include says, and
    won't start without its TCP channel, so it runs in own_net(). The ranks
    talk through shared memory (btl self,vader) and lose nothing. Where there is
    no own_net(), this is command(): one rank, no mpirun and no port. An
    own_build() starts under its own mpirun, in the same own_net()."""
    own = own_build(tool, root)
    t = root or (None if own else toolchain_root())
    argv, env = command(tool, args, t)
    net = own_net()
    if not net:
        return argv, env
    if own:
        env["OMP_NUM_THREADS"] = "1"
        return [*net, *argv[:2], "mpirun", "-n", str(np), "--bind-to", "none",
                "--map-by", ":OVERSUBSCRIBE", *argv[2:]], env
    for k in ("OMPI_MCA_ess_singleton_isolated", "OMPI_MCA_plm"):
        env.pop(k, None)
    env["OMPI_MCA_rmaps_base_oversubscribe"] = "1"
    env["OMPI_MCA_hwloc_base_binding_policy"] = "none"
    env["OMP_NUM_THREADS"] = "1"
    ld = t / "lib64/ld-linux-x86-64.so.2"
    return [*net, str(ld), "--library-path", _libpath(t), str(t / "usr/bin/orterun"), "-np", str(np),
            "--oversubscribe", *argv], env


def codemodels(root: Path | None = None) -> list[Path]:
    """The XSPICE code model libraries (*.cm) in the tree's ngspice."""
    t = root or toolchain_root()
    return sorted((t / NGSPICE_LIB).glob("*.cm")) if t else []


def spinit_text(cms: list[Path]) -> str:
    """An ngspice init file that loads these code models (and nothing that
    isn't there: the tree's own spinit names /foss/tools/... paths and
    three OSDI files unconditionally). A deck loads OSDI itself with
    `.control / pre_osdi FILE.osdi / .endc`."""
    lines = ["* hwde: ngspice init (lib/solvers.py)", "alias exit quit",
             "set num_threads=1"]
    lines += [f"codemodel {p}" for p in cms]
    return "\n".join(lines) + "\n"


def ngspice_init_dir(root: Path) -> Path:
    """A directory holding hwde's spinit for this tree (SPICE_SCRIPTS)."""
    text = spinit_text(codemodels(root))
    d = CACHE / "ngspice-init" / root.name
    try:
        d.mkdir(parents=True, exist_ok=True)
        f = d / "spinit"
        if not f.exists() or f.read_text() != text:
            tmp = d / f"spinit.{os.getpid()}"
            tmp.write_text(text)
            os.replace(tmp, f)
    except OSError:
        import tempfile
        d = Path(tempfile.mkdtemp(prefix="hwde-spinit-"))
        (d / "spinit").write_text(text)
    return d


def compile_va(va: Path | str, out: Path | str | None = None,
               root: Path | None = None) -> Path:
    """Compile a Verilog-A file to an OSDI library with the tree's OpenVAF.
    Default output: ~/.cache/hwde/osdi/<stem>-<hash of the source>.osdi,
    reused while the source is unchanged."""
    import hashlib
    va = Path(va).resolve()
    if out is None:
        h = hashlib.sha256(va.read_bytes()).hexdigest()[:12]
        out = CACHE / "osdi" / f"{va.stem}-{h}.osdi"
        if out.exists():
            return out
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    r = run("openvaf", [str(va), "-o", str(out)], cwd=va.parent, timeout=300,
            stdin="", root=root)
    if not r.ok or not out.exists():
        raise SolverError(f"openvaf {va.name}: {(r.stdout + r.stderr)[-400:]}")
    return out


@dataclass
class Run:
    tool: str
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def run(tool: str, args: list[str], cwd: Path | str | None = None,
        timeout: float = 1800, stdin: str | None = None,
        root: Path | None = None) -> Run:
    try:
        from . import loadlib
    except ImportError:
        import loadlib
    argv, env = command(tool, args, root)
    front = fronts().get(tool) if args else None   # no args: version() asks the tool itself
    if front:
        env.update(HWDE_SOLVER_STOCK=json.dumps(argv), HWDE_SOLVER_TIMEOUT=str(timeout))
        argv = [front, *args]
    try:   # `timeout` stretches on a busy machine, never for a stuck solver (#970)
        p = loadlib.run(argv, cwd=cwd, env=env, input=stdin, text=True,
                        capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise SolverTimeout(f"{tool} ran past {e.timeout:.0f} s "
                          f"(limit {timeout:.0f} s)") from e
    return Run(tool, argv, p.returncode, p.stdout, p.stderr)


def version(tool: str, root: Path | None = None) -> str | None:
    """The tool's version, or None when it isn't there or won't start."""
    if tool_path(tool, root) is None:
        return None
    _, vargs, pat = TOOLS[tool]
    try:
        r = run(tool, vargs, timeout=60, stdin="", root=root)
    except SolverError:
        return None
    m = re.search(pat, r.stdout + r.stderr)
    if m:
        return m.group(1)
    return "present" if r.ok else None


def probe(root: Path | None = None) -> dict:
    t = root or toolchain_root()
    return {"toolchain": str(t) if t else None, "fronts": fronts(),
            "tools": {k: {"kind": KIND[k], "version": version(k, root)}
                      for k in TOOLS},
            "codemodels": [p.name for p in codemodels(t)] if t else []}
