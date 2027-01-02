"""`pcb-flow prelayout`: every check that applies before layout, in one command
(#2237).

No KiCad: the planted faults come as netlists (the golden mutants' own), and
the board the footprint checks read is stood in for. The `smoke` tests make
that board with KiCad's Python and run ERC. test_flagged_checks_need_no_layout
holds the registry's `prelayout: true` to what it promises: the check's golden
mutants, with all copper gone and every part moved, give the same findings.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
GOLDEN = REPO / "tests" / "golden"
LED = REPO / "boards" / "hwde-led-test"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import fpfix  # noqa: E402
import prelayout  # noqa: E402
import score_checks  # noqa: E402
import verify_all  # noqa: E402
from lib import env  # noqa: E402


def _files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _board(tmp_path: Path, mutant: str) -> Path:
    """The golden usbbuck4 as a board folder holding MUTANT's netlist."""
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    for d in (GOLDEN / "usbbuck4", GOLDEN / "mutants" / mutant):
        for f in d.iterdir():
            if f.suffix in (".json", ".net"):
                shutil.copyfile(f, ws / "kicad" / f.name)
    return ws / "kicad" / "usbbuck4.net"


@pytest.fixture(autouse=True)
def own_env(monkeypatch):
    """main() sets this for its checks: put back after each test"""
    monkeypatch.setenv("HWDE_LEDGER_WRITE", "0")


@pytest.fixture
def no_kicad(monkeypatch):
    monkeypatch.setattr(env, "find_kicad_cli", lambda: None)
    monkeypatch.setattr(prelayout, "bare_board",
                        lambda *a: (None, "no KiCad here"))


@pytest.fixture
def golden_board(monkeypatch):
    """The golden board, in place of the one board_init would make."""
    def bare(loc, kdir, net, fp_libs):
        pcb = kdir / "usbbuck4.kicad_pcb"
        shutil.copyfile(GOLDEN / "usbbuck4" / pcb.name, pcb)
        return pcb, ""
    monkeypatch.setattr(prelayout, "bare_board", bare)


def _run(capsys, *args) -> tuple[int, dict]:
    code = prelayout.main([*map(str, args), "--no-sim", "--json"])
    return code, json.loads(capsys.readouterr().out)


# ---------------------------------------------------------------- the faults

@pytest.mark.parametrize("mutant,kind", [
    ("pin-function-absent", "mcu_pin_function"),
    ("coil-no-flyback", "flyback_missing")])
def test_planted_fault_is_named(tmp_path, capsys, golden_board, mutant, kind):
    net = _board(tmp_path, mutant)
    before = _files(tmp_path)
    code, rep = _run(capsys, net)
    hit = [v for v in rep["violations"] if v.get("kind") == kind]
    assert [(v["source"], v["severity"]) for v in hit] == [
        ("netlist_audit", "error")]
    assert (code, rep["status"]) == (1, "violations")
    assert _files(tmp_path) == before, "it wrote in the board's folder"
    # nothing is placed, so no finding may give a place
    assert not [v for v in rep["violations"] if {"pos", "layer"} & set(v)]


def test_sound_board_is_quiet(tmp_path, capsys, golden_board):
    net = _board(tmp_path, "pin-function-absent")
    shutil.copyfile(GOLDEN / "netlist" / "usbbuck4.net", net)
    code, rep = _run(capsys, net)
    assert (code, rep["status"]) == (0, "pass")
    assert rep["counts"]["by_severity"]["error"] == 0
    # the board group ran on the board it was given
    assert rep["checks"]["check_fp_attr"]["status"] == "pass"


# --------------------------------------------- what ran, what did not, and why

def test_says_what_did_not_run_and_why(tmp_path, capsys, no_kicad):
    net = _board(tmp_path, "pin-function-absent")
    (net.parent / "constraints.json").unlink()
    assert prelayout.main([str(net), "--no-sim"]) == 1
    out = capsys.readouterr().out
    assert "erc: a netlist was given: ERC needs the .kicad_sch" in out
    assert "sim_board: --no-sim" in out
    assert "constraints_lint: no constraints.json" in out
    assert re.search(r"check_ratings, .*mlcc_dcbias: they need the parts on a "
                     r"board, and none could be made: no KiCad here", out)
    ran = re.search(r"^RAN: (.*)$", out, re.M)[1].split(", ")
    assert "netlist_audit" in ran and "check_ratings" not in ran
    waits = re.search(r"^WAIT FOR A PLACED OR ROUTED BOARD: (.*)$", out, re.M)
    assert "check_silk" in waits[1].split(", ")


def test_schematic_without_kicad_reads_the_netlist_beside_it(tmp_path, capsys,
                                                             no_kicad):
    net = _board(tmp_path, "pin-function-absent")
    sch = net.with_suffix(".kicad_sch")
    shutil.copyfile(GOLDEN / "usbbuck4" / sch.name, sch)
    code, rep = _run(capsys, sch)
    assert code == 1
    assert rep["netlist"]["source"] == "beside"
    assert "may be older" in rep["netlist"]["reason"]
    net.unlink()
    code, rep = _run(capsys, sch)
    assert (code, rep["status"]) == (2, "error"), "nothing was judged"
    assert "no usbbuck4.net beside" in rep["netlist"]["reason"]


def test_failed_check_is_no_pass(tmp_path, capsys, no_kicad, monkeypatch):
    net = _board(tmp_path, "pin-function-absent")
    shutil.copyfile(GOLDEN / "netlist" / "usbbuck4.net", net)
    monkeypatch.setattr(prelayout, "DIRECT", [
        {"name": "check_pinouts", "needs": ["netlist"],
         "args": lambda i: ["--no-such-flag"]}])
    code, rep = _run(capsys, net)
    assert (code, rep["status"]) == (2, "error")
    assert "--no-such-flag" in rep["checks"]["check_pinouts"]["error"]


@pytest.mark.parametrize("target,why", [
    ("nothing-here", "want a board folder"), ("no.net", "no such netlist")])
def test_unreadable_target(tmp_path, capsys, target, why):
    assert prelayout.main([str(tmp_path / target)]) == 2
    assert why in capsys.readouterr().err


def test_a_thin_pass_is_a_note_and_still_a_pass():
    blocks = {"block": "reg:U1:+5V", "kind": "regulator",
              "measure": "step_dip", "min": 0.1, "max": 0.2, "want": 0.18,
              "why": "load step"}
    inrush = {"kind": "hotplug_cap", "refs": ["C1"], "net": "+24V",
              "msg": "C1 takes 52 V"}
    out = prelayout.entry({"status": "pass", "thin": [blocks, inrush]})
    assert out["status"] == "pass"
    a, b = out["violations"]
    assert {v["severity"] for v in (a, b)} == {"info"}
    assert a["refs"] == ["U1"] and "wants 0.18" in a["msg"]
    assert b["refs"] == ["C1"] and b["msg"] == "C1 takes 52 V"


def test_mounting_holes_in_placement_are_no_missing_part():
    """pinned core names H1 to H4 in placement.fixed; only a board has them."""
    def miss(ref, where):
        return {"kind": "missing_ref", "severity": "error", "refs": [ref],
                "constraint_sources": [where]}
    res = {"status": "violations", "violations": [
        miss("H1", "placement.fixed[0]"), miss("H2", "placement.fixed[1]"),
        miss("J9", "placement.fixed[2]"), miss("H3", "thermal[0].ref")]}
    got = prelayout.board_only(res)
    assert [v["refs"] for v in got["violations"]] == [["J9"], ["H3"]]
    assert got["not_judged"][0].startswith("H1, H2: ")
    got = prelayout.board_only({**res, "violations": res["violations"][:2]})
    assert (got["status"], got["violations"]) == ("pass", [])


# --------------------------------------------------------------- the registry

def test_list_names_every_check_once(capsys):
    assert prelayout.main(["--list"]) == 0
    out = capsys.readouterr().out
    rows = [ln.split(": ", 1) for ln in out.split("\n\n")[0].splitlines()]
    names = [n for n, _ in rows]
    assert len(names) == len(set(names)), "a check in DIRECT is also flagged"
    assert all(why.strip() for _, why in rows)
    assert "check_ratings" in names and "netlist_audit" in names
    later = out.rstrip().rsplit(": ", 1)[1].split(", ")
    assert {c["name"] for c in verify_all.CHECKS} <= set(names) | set(later)
    assert not set(names) & set(later)


def _unplaced(text: str) -> str:
    """The board with no copper, its parts in a plain grid."""
    cuts, n = [], 0
    for head, start, end in fpfix.top_level_nodes(text):
        if head in ("segment", "arc", "via", "zone"):
            cuts.append((start, end, ""))
        elif head == "footprint":
            spot = f"(at {60 + 40 * (n % 8)} {60 + 40 * (n // 8)})"
            block = text[start:end]
            at = re.search(r"(?<=\s)\(at ([^)]*)\)", block)
            turn = float((at[1].split() + ["0"])[2])
            # a pad's angle in the file includes its part's, so it turns too
            cuts.append((start, end, block[:at.start()] + spot + re.sub(
                r"(\(pad\s[^()]*\(at \S+ [^\s)]+)(?: ([^)]*))?\)",
                lambda m: f"{m[1]} {(float(m[2] or 0) - turn) % 360:g})",
                block[at.end():])))
            n += 1
    for start, end, new in reversed(cuts):
        text = text[:start] + new + text[end:]
    return text


def _found(res: dict) -> list:
    return sorted((v.get("severity"), str(v.get("kind")), str(v.get("net")),
                   sorted(v.get("refs") or [])) for v in res["violations"])


_FLAGGED = {c["name"]: c for c in prelayout.board_checks()}


@pytest.mark.parametrize("name", sorted(_FLAGGED))
def test_flagged_checks_need_no_layout(tmp_path, monkeypatch, name):
    monkeypatch.setenv("HWDE_LEDGER_WRITE", "0")
    jobs = score_checks.mutant_jobs(score_checks.load_manifest(), [name])
    assert jobs, f"{name} has no golden mutant to show it needs no layout"
    for job in jobs:
        done, bare = (tmp_path / job["item"] / d for d in ("done", "bare"))
        res = []
        for where in (done, bare):
            src = Path(job["inputs"]["pcb"])
            shutil.copytree(src.parent, where)
            pcb = where / src.name
            if where is bare:
                pcb.write_text(_unplaced(pcb.read_text("utf-8")),
                               encoding="utf-8")
            res.append(verify_all.run_one(
                _FLAGGED[name], {**job["inputs"], "pcb": str(pcb)}, where))
        kind = job["expect"].get("kind")
        assert any(v.get("kind") == kind for v in res[0]["violations"]), job
        assert _found(res[1]) == _found(res[0]), job["item"]


def test_kicad_settings_file_goes_only_when_the_run_made_it(tmp_path):
    """The .kicad_prl kicad-cli drops is removed, after a crash too; the
    person's own stays as it was."""
    mine, made = tmp_path / "a.kicad_prl", tmp_path / "b.kicad_prl"
    mine.write_text("mine", "utf-8")
    with pytest.raises(RuntimeError), prelayout.leaves_no_prl(tmp_path):
        made.write_text("made", "utf-8")
        raise RuntimeError("a check crashed")
    assert mine.read_text("utf-8") == "mine" and not made.exists()


# ------------------------------------------------------------ smoke: KiCad

@pytest.mark.smoke
def test_led_board_live(tmp_path, capsys):
    """The repo's own board from its folder, with ERC and the board made from
    the netlist; then with a wire cut, which ERC names by its pin."""
    if env.find_kicad_cli() is None:
        pytest.skip("no kicad-cli")
    ws = tmp_path / LED.name
    # as in a fresh clone: kicad-cli makes a .kicad_prl where there is none
    shutil.copytree(LED, ws, ignore=shutil.ignore_patterns("*.kicad_prl"))
    before = _files(ws)
    code, rep = _run(capsys, ws)
    assert code == 0, rep["violations"]
    assert rep["netlist"]["source"] == "exported"
    assert rep["checks"]["erc"]["status"] in ("pass", "violations")
    # KiCad 10.0.8 adds this rule
    assert {v["check"] for v in rep["violations"] if v["source"] == "erc"} <= {
        "same_local_global_label"}
    ran = {n for n, r in rep["checks"].items()
           if r["status"] in ("pass", "violations", "nothing_to_judge")}
    assert set(_FLAGGED) <= ran
    assert _files(ws) == before, "it wrote in the board's folder"
    sch = ws / "kicad" / f"{LED.name}.kicad_sch"
    text = sch.read_text("utf-8")
    wires = [(s, e) for head, s, e in fpfix.top_level_nodes(text)
             if head == "wire"]
    for s, e in reversed(wires):
        text = text[:s] + text[e:]
    sch.write_text(text, encoding="utf-8")
    code, rep = _run(capsys, ws)
    erc = [v["msg"] for v in rep["violations"]
           if v["source"] == "erc" and v["severity"] == "error"]
    assert code == 1
    assert any(re.search(r"\bR1\b.*[Pp]in 1", m) for m in erc), erc


@pytest.mark.smoke
def test_missing_library_live(tmp_path, capsys):
    """A netlist whose footprints nobody can find: the checks that need them
    are not run, with the parts and what to pass."""
    net = tmp_path / "led.net"
    shutil.copyfile(LED / "kicad" / f"{LED.name}.net", net)
    code, rep = _run(capsys, net)
    why = rep["checks"]["check_ratings"]
    assert why["status"] == "skipped" and "Traceback" not in why["reason"]
    assert "library 'aiee'" in why["reason"] and "--fp-lib" in why["reason"]
    assert code == 0 and "check_ratings" not in rep["counts"]["by_check"]
