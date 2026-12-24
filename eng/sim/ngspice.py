"""ngspice backend: the shared library through ctypes, one killable worker
process per batch of decks.

Parent: a circuit solver behind the eng.sim Solver interface
Domains: analog, power, safety

In full: a circuit solver behind the `eng.sim` Solver interface
(deck text in, measures and vectors out). Nothing here knows about boards;
the library comes from `ENG_NGSPICE_LIB` or a path the caller passes (pcb-flow
passes the libngspice KiCad bundles).

Why ctypes and not a binding package: the shared library's API is seven
calls, and owning them keeps this file on the standard library. Why a worker
process: libngspice keeps global state, is not reentrant, and a bad deck can
hang or abort it; a subprocess with a timeout turns all of that into a
result dict, and N workers run N batches in parallel.

Worker protocol (python -m eng.sim.ngspice --worker LIB): stdin is JSON
{"decks": [text, ...], "vectors": [name, ...] | "all" | null, "max_points": n};
stdout is JSON lines: {"version"} first, then one run per deck as it
finishes: {"measures": {name: value}, "failed": [name], "vectors":
{name: [..]}, "log": tail} or {"error": text}. Streaming keeps a batch's
finished decks when a later deck hangs: run_batch kills the worker, marks
that deck a timeout and runs the rest in a fresh one. The worker runs in an
empty scratch directory, so a deck that writes files writes them there.
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ENV_LIB = "ENG_NGSPICE_LIB"
GRACE_S = 15.0  # interpreter + library start-up on top of the deck timeout


def find_library(explicit: str | os.PathLike | None = None) -> Path | None:
    """The libngspice to load: an explicit path, else $ENG_NGSPICE_LIB, else
    the system linker's libngspice, else None (the backend is unavailable)."""
    for cand in (explicit, os.environ.get(ENV_LIB)):
        if cand:
            p = Path(cand).resolve()
            return p if p.exists() else None
    import ctypes.util
    name = ctypes.util.find_library("ngspice")
    return Path(name) if name and Path(name).is_absolute() else None


def codemodels(lib: Path) -> list[Path]:
    """XSPICE code models (*.cm) shipped beside the library (lib/ngspice/);
    without them an `A` device does not parse."""
    lib = Path(lib).resolve()
    for d in (lib.parent / "ngspice", lib.parent.parent / "lib" / "ngspice"):
        cms = sorted(d.glob("*.cm"))
        if cms:
            return cms
    return []


# ---------------------------------------------------------------- parsing

_MEAS_HEAD = re.compile(r"^\s*Measurements for ", re.IGNORECASE)
_MEAS_LINE = re.compile(
    r"^\s*([A-Za-z_][\w.]*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_MEAS_NOISE = re.compile(r"(?i)(failed!?\s*$|out of interval|^\s*\.?meas)")
_MEAS_FAIL = re.compile(r"^\s*\.?meas(?:ure)?\s+\S+\s+(\S+)\s.*failed!?\s*$",
                        re.IGNORECASE)


def parse_measures(text: str) -> dict[str, float]:
    """ngspice output -> {measure: value} (names lowercased). Only lines in
    a "Measurements for ..." region count; the first name = value wins."""
    out: dict[str, float] = {}
    inside = False
    for line in text.splitlines():
        if _MEAS_HEAD.match(line):
            inside = True
            continue
        if not inside:
            continue
        m = _MEAS_LINE.match(line)
        if m:
            out.setdefault(m.group(1).lower(), float(m.group(2)))
        elif _MEAS_NOISE.search(line):
            continue  # a failed measure's chatter sits inside the region
        elif line.strip():
            inside = False
    return out


def parse_failed(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        m = _MEAS_FAIL.match(line)
        if m:
            out.append(m.group(1).lower())
    return out


# ---------------------------------------------------------------- the engine

class _VecInfo(ctypes.Structure):
    _fields_ = [("v_name", ctypes.c_char_p), ("v_type", ctypes.c_int),
                ("v_flags", ctypes.c_short),
                ("v_realdata", ctypes.POINTER(ctypes.c_double)),
                ("v_compdata", ctypes.POINTER(ctypes.c_double)),
                ("v_length", ctypes.c_int)]


_SendChar = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                             ctypes.c_void_p)
_SendStat = _SendChar
_Exit = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_bool,
                         ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)
_SendData = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
                             ctypes.c_int, ctypes.c_void_p)
_SendInit = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
                             ctypes.c_void_p)
_BGRun = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_bool, ctypes.c_int,
                          ctypes.c_void_p)


# a deck ngspice did not load: it says so in one of these ways, and a run
# after it would quietly return nothing
_REJECTED = re.compile(r"(?i)(circuit not parsed|cannot compute substitute|"
                       r"undefined parameter|unknown (device|model|subckt)|"
                       r"cannot recover|there aren't any circuits loaded|"
                       r"could not find (a valid modelname|include file))")
_REJECT_LINE = re.compile(r"(?i)(error|undefined|unknown|cannot|could not|"
                          r"netlist line)")


_BEHAVIOR = re.compile(r"\*\s*ngbehavior[ =]+(\w+)")


class Engine:
    """One in-process libngspice. Use only inside a worker process."""

    def __init__(self, lib: Path):
        lib = Path(lib)
        os.environ.setdefault("SPICE_LIB_DIR", str(lib.parent))
        self.lib = ctypes.CDLL(str(lib))
        self.out: list[str] = []
        self.exited = False
        # keep the callbacks referenced for the library's lifetime
        self._cbs = (_SendChar(self._char), _SendStat(lambda *a: 0),
                     _Exit(self._exit), _SendData(lambda *a: 0),
                     _SendInit(lambda *a: 0), _BGRun(lambda *a: 0))
        self.lib.ngSpice_Init(*self._cbs, None)
        self.lib.ngSpice_CurPlot.restype = ctypes.c_char_p
        self.lib.ngSpice_AllVecs.restype = ctypes.POINTER(ctypes.c_char_p)
        self.lib.ngGet_Vec_Info.restype = ctypes.POINTER(_VecInfo)
        self.lib.ngSpice_Circ.argtypes = [ctypes.POINTER(ctypes.c_char_p)]
        self.lib.ngSpice_Command.argtypes = [ctypes.c_char_p]
        for cm in codemodels(lib):
            self.cmd(f"codemodel {cm}")
        self.version = ""
        self.out.clear()
        self.cmd("version -s")
        m = re.search(r"ngspice-(\S+)", "\n".join(self.out))
        self.version = m.group(1) if m else ""

    def _char(self, text, _ident, _user):
        s = text.decode("utf-8", "replace") if text else ""
        for pre in ("stdout ", "stderr "):
            if s.startswith(pre):
                s = s[len(pre):]
                break
        self.out.append(s)
        return 0

    def _exit(self, status, unload, quit_, _ident, _user):
        self.exited = True
        return 0

    def cmd(self, text: str) -> int:
        return self.lib.ngSpice_Command(text.encode())

    def load(self, deck: str) -> None:
        lines = [ln.encode() for ln in deck.splitlines()]
        arr = (ctypes.c_char_p * (len(lines) + 1))(*lines, None)
        self.lib.ngSpice_Circ(arr)

    def vectors(self, want, max_points: int | None) -> dict[str, list]:
        plot = self.lib.ngSpice_CurPlot()
        if not plot:
            return {}
        names = []
        arr = self.lib.ngSpice_AllVecs(plot)
        i = 0
        while arr and arr[i]:
            names.append(arr[i].decode())
            i += 1
        full = [f"{plot.decode()}.{n}" for n in names]
        if want != "all":
            # ngspice names a node voltage "out" and a branch current
            # "vl#branch"; a caller may ask for either form or v(out), i(vl)
            alias = {}
            for w in want or []:
                wl = w.lower()
                m = re.fullmatch(r"([vi])\((\w+)\)", wl)
                if m:
                    alias[m.group(2) if m.group(1) == "v"
                          else m.group(2) + "#branch"] = wl
                alias.setdefault(wl, wl)
            keep = [(alias[n.lower()], f) for n, f in zip(names, full)
                    if n.lower() in alias]
            # "plot.vector" names reach a plot other than the current one
            keep += [(w, w) for w in (want or []) if "." in w]
            names, full = [k[0] for k in keep], [k[1] for k in keep]
        out = {}
        for n, f in zip(names, full):
            info = self.lib.ngGet_Vec_Info(f.encode())
            if not info:
                continue
            v = info.contents
            k = v.v_length
            if v.v_realdata:
                vals = [v.v_realdata[j] for j in range(k)]
            elif v.v_compdata:
                vals = [[v.v_compdata[2 * j], v.v_compdata[2 * j + 1]]
                        for j in range(k)]
            else:
                continue
            if max_points and k > max_points:
                step = k / max_points
                vals = [vals[int(j * step)] for j in range(max_points)] + \
                    [vals[-1]]
            out[n.lower()] = vals
        return out

    def run_deck(self, deck: str, want=None, max_points=None) -> dict:
        self.out.clear()
        # a vendor model in PSpice's dialect needs the compatibility mode,
        # which ngspice reads when it parses: the deck asks for it by name
        m = _BEHAVIOR.match(deck)
        self.cmd(f"set ngbehavior={m.group(1)}" if m else "unset ngbehavior")
        self.load(deck)
        log = "\n".join(self.out)
        if _REJECTED.search(log):
            bad = [ln for ln in self.out if _REJECT_LINE.search(ln)]
            self.cmd("remcirc")
            return {"error": "deck rejected: " + "; ".join(bad[:4])}
        self.cmd("run")
        text = "\n".join(self.out)
        res = {"measures": parse_measures(text), "failed": parse_failed(text),
               "log": text[-1200:]}
        if want:
            res["vectors"] = self.vectors(want, max_points)
        if re.search(r"(?i)(timestep too small|singular matrix|"
                     r"no convergence|simulation\(s\) aborted)", text):
            res["engine_warning"] = [ln for ln in self.out if re.search(
                r"(?i)(timestep too small|singular|convergence|aborted)",
                ln)][:4]
        if re.search(r"(?i)simulation\(s\) aborted", text):
            # the analysis stopped (most often its operating point did not
            # converge): what came back is not a result
            why = [ln.strip() for ln in self.out if re.search(
                r"(?i)(timestep too small|convergence|failed)", ln)]
            res["error"] = "no convergence: " + (why[-1] if why else
                                                 "simulation aborted")[:200]
        self.cmd("destroy all")
        self.cmd("remcirc")
        return res


def worker(lib: str) -> int:
    job = json.loads(sys.stdin.read())
    try:
        eng = Engine(Path(lib))
    except OSError as exc:
        print(json.dumps({"status": "error", "error": f"load failed: {exc}"}))
        return 0
    sys.stdout.write(json.dumps({"version": eng.version}) + "\n")
    sys.stdout.flush()
    for deck in job["decks"]:
        try:
            run = eng.run_deck(deck, job.get("vectors"),
                               job.get("max_points"))
        except Exception as exc:  # noqa: BLE001 - one deck, not the batch
            run = {"error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(run) + "\n")
        sys.stdout.flush()
    os._exit(0)  # libngspice's atexit handlers can hang a clean exit


def _lines(text: str) -> list[dict]:
    out = []
    for ln in (text or "").splitlines():
        try:
            d = json.loads(ln)
        except json.JSONDecodeError:
            continue  # stray text the library printed: not a run
        if isinstance(d, dict):
            out.append(d)
    return out


def _worker(decks: list[str], lib: Path, vectors, max_points,
            timeout: float) -> tuple[dict, list, str, bool]:
    """One worker over decks: (version head or {}, finished runs, why it
    stopped early, timed out)."""
    root = Path(__file__).resolve().parents[2]
    cmd = [sys.executable, "-m", "eng.sim.ngspice", "--worker", str(lib)]
    job = json.dumps({"decks": decks, "vectors": vectors,
                      "max_points": max_points})
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    timed_out = False
    with tempfile.TemporaryDirectory(prefix="eng-ngspice-") as scratch, \
            tempfile.TemporaryFile("w+") as errf:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=errf,
                                text=True, env=env, cwd=scratch)
        lines: queue.Queue = queue.Queue()

        def pump():
            for ln in proc.stdout:
                lines.put(ln)
            lines.put(None)
        threading.Thread(target=pump, daemon=True).start()
        try:
            proc.stdin.write(job)
            proc.stdin.close()
        except OSError:
            pass  # it died at start-up; its exit says why
        out_l: list[str] = []
        # the clock restarts at every line: `timeout` is per deck, so a
        # batch with n hung decks costs about n timeouts, not n^2/2
        deadline = time.monotonic() + timeout + GRACE_S
        while True:
            try:
                ln = lines.get(timeout=max(0.0,
                                           deadline - time.monotonic()))
            except queue.Empty:
                timed_out = True
                proc.kill()
                break
            if ln is None:
                break
            out_l.append(ln)
            if ln.startswith("{"):  # a finished run, not stray library text
                deadline = time.monotonic() + timeout
        try:
            rc = proc.wait(timeout=GRACE_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
        if timed_out:
            rc = None
        errf.seek(0)
        err = "" if timed_out else errf.read()
        out = "".join(out_l)
    got = _lines(out)
    head, runs = (got[0], got[1:]) if got else ({}, [])
    if "version" not in head:
        head, runs = {}, []
    why = (f"ngspice timeout ({timeout:g} s a deck; killed)" if timed_out
           else "worker died (exit {}): {}".format(
               rc, (err or out or "").strip()[-600:] or "no output"))
    return head, runs, why, timed_out


def run_batch(decks: list[str], lib: Path, *, vectors=None,
              max_points: int | None = 2000, timeout: float = 120.0) -> dict:
    """Run decks one after another in one worker; `timeout` is per deck. Never
    raises: a crash or a timeout comes back as {"status": "error"|"timeout",
    "error"}, or, when some decks finished first, as their runs plus an
    error run for the deck that stopped it (the rest run in a fresh
    worker). A worker that never started (no version line: the library
    did not load) fails the whole batch at once."""
    runs: list = []
    version = ""
    rest = list(decks)
    while rest:
        head, got, why, timed_out = _worker(rest, lib, vectors, max_points,
                                            timeout)
        if not head or (not runs and not got and len(rest) <= 1):
            if not runs:
                return {"status": "timeout" if timed_out else "error",
                        "error": why}
            runs += [{"error": why} for _ in rest]
            break
        version = version or head.get("version", "")
        runs += got[:len(rest)]
        if len(got) >= len(rest):
            break
        # keep what finished; the deck it stopped on failed; rerun the rest
        runs.append({"error": why})
        rest = rest[len(got) + 1:]
    return {"status": "ok", "version": version, "runs": runs}


class NgSpice:
    """The Solver for SPICE decks. deck = {"text": str} or a str;
    run(deck) -> one run dict plus "status"."""

    name = "ngspice"
    kind = "circuit"

    def __init__(self, lib: str | os.PathLike | None = None):
        self._explicit = lib

    @property
    def lib(self) -> Path | None:
        return find_library(self._explicit)

    def available(self) -> bool:
        return self.lib is not None

    def run(self, deck, *, vectors=None, timeout: float = 120.0,
            max_points: int | None = 2000) -> dict:
        res = self.run_many([deck], vectors=vectors, timeout=timeout,
                            max_points=max_points)
        return res[0]

    def run_many(self, decks: list, *, vectors=None, timeout: float = 120.0,
                 max_points: int | None = 2000) -> list[dict]:
        """Decks in one worker, in order; each result has a status."""
        lib = self.lib
        if lib is None:
            return [{"status": "error", "error": "no libngspice: set "
                     f"{ENV_LIB}"} for _ in decks]
        texts = [d["text"] if isinstance(d, dict) else d for d in decks]
        b = run_batch(texts, lib, vectors=vectors, max_points=max_points,
                      timeout=timeout)
        if b["status"] != "ok":
            return [{"status": b["status"], "error": b["error"]}
                    for _ in decks]
        out = []
        for r in b["runs"]:
            r = dict(r)
            r["status"] = "error" if "error" in r else "ok"
            r["engine"] = f"ngspice-{b.get('version', '')}"
            out.append(r)
        return out


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        sys.exit(worker(sys.argv[2]))
    print(__doc__)
    sys.exit(2)
