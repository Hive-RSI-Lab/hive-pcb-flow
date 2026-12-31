"""S11a tests: routing spine (routelib, route_edit, route_auto).

Pure tests (no toolchain, unmarked): Freerouting log parsing / completion
math / command builder, route_edit op-schema validation, route_auto helpers
against the committed golden boards.

`smoke` tests drive the live toolchain end-to-end: route_edit op roundtrip
(add / idempotent re-apply / remove / rollback) and the full route_auto flow
(placed-unrouted blinky2 + B.Cu GND pour -> DSN -> Freerouting -> SES ->
refill -> DRC), plus the capped-effort probe (S10 feedback hook).
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
GOLDEN = REPO / "tests" / "golden"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import env  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import route_auto  # noqa: E402
import route_edit  # noqa: E402
import routelib  # noqa: E402
from checklib import CheckError  # noqa: E402

FR_LOG_COMPLETE = """
2026-07-23 INFO  Freerouting v2.2.4 (build-date: 2026-05-13)
2026-07-23 INFO  [X] Auto-router pass #1 on board 'aaa' was completed in 1.51 seconds with the score of 891.34 (9 unrouted), using 1.02 CPU seconds
2026-07-23 INFO  [X] Auto-router pass #2 on board 'bbb' was completed in 0.64 seconds with the score of 977.53 (2 unrouted), using 1.98 CPU seconds
2026-07-23 INFO  [X] Auto-router pass #3 on board 'ccc' was completed in 0.23 seconds with the score of 996.29, using 1.98 CPU seconds
2026-07-23 INFO  [X] Auto-router session completed: started with 43 unrouted nets, completed in 2.79 seconds, final score: 996.29, using 1.98 total CPU seconds
"""

FR_LOG_PARTIAL = """
INFO  Auto-router pass #1 on board 'aaa' was completed in 9 seconds with the score of 100.00 (30 unrouted), using 9 CPU seconds
INFO  Auto-router pass #2 on board 'bbb' was completed in 9 seconds with the score of 120.00 (7 unrouted), using 9 CPU seconds
INFO  Auto-router session completed: started with 40 unrouted nets, completed in 140 seconds, final score: 120.00 (7 unrouted), using 100 total CPU seconds
"""

# 2.6.0 on pinned/digits-v1, cut to the lines around the routing stage
FR_LOG_26 = """
INFO  Freerouting v2.6.0 (build-date: 2026-11-25)
INFO  [X] Auto-routing stage started on board 'f74e' with baseline score 433.79 for 31 unrouted items.
INFO  [X] Auto-routing pass #1 on board 'f74e' was completed in 1.82 seconds with score 926.94 (4 unrouted and 0 violations), using 0.82 CPU seconds
INFO  [X] Auto-routing pass #2 on board '1052' was completed in 0.85 seconds with score 963.47 (2 unrouted and 0 violations), using 1.10 CPU seconds
INFO  [X] Auto-routing stage completed: started with 36 unrouted nets, completed in 4.53 seconds, final score: 963.47 (2 unrouted and 0 violations), using 1.41 total CPU seconds
INFO  [X] Optimizer pass #1 on board '415f' was completed in 7.74 seconds with the score of 723.95 (0 unrouted and 0 violations).
"""


# ---------------------------------------------------------------- pure: parse

def test_parse_fr_log_reads_the_2_6_wording():
    """2.6 renamed the pass and session lines; unread, every finished run
    counted as cut off mid-pass and its session was refused."""
    facts = routelib.parse_fr_log(FR_LOG_26)
    assert facts["session_completed"] and not facts["job_timeout_hit"]
    assert (facts["started_unrouted"], facts["unrouted"]) == (36, 2)
    assert facts["final_score"] == pytest.approx(963.47)
    assert [p["unrouted"] for p in facts["passes"]] == [4, 2]
    late = routelib.parse_fr_log(FR_LOG_26.replace(
        "stage completed:", "stage completed with timeout:"))
    assert late["job_timeout_hit"] and late["unrouted"] == 2


def test_parse_fr_log_unrouted_with_violations():
    log = FR_LOG_PARTIAL.replace("(7 unrouted)",
                                 "(7 unrouted and 2 violations)")
    facts = routelib.parse_fr_log(log)
    assert facts["unrouted"] == 7
    assert facts["passes"][-1]["unrouted"] == 7
    assert routelib.completion_fraction(facts) < 1.0

def test_parse_fr_log_complete_run():
    facts = routelib.parse_fr_log(FR_LOG_COMPLETE)
    assert facts["session_completed"] is True
    assert facts["started_unrouted"] == 43
    assert facts["final_score"] == pytest.approx(996.29)
    # last pass line has NO "(N unrouted)" parenthetical -> 0 left
    assert facts["unrouted"] == 0
    assert [p["unrouted"] for p in facts["passes"]] == [9, 2, 0]


def test_parse_fr_log_partial_run_prefers_session_line():
    facts = routelib.parse_fr_log(FR_LOG_PARTIAL)
    assert facts["unrouted"] == 7
    assert facts["started_unrouted"] == 40


def test_parse_fr_log_empty_is_unknown():
    facts = routelib.parse_fr_log("JVM crashed before doing anything")
    assert facts["unrouted"] is None
    assert facts["session_completed"] is False
    assert facts["passes"] == []


def test_completion_fraction():
    cf = routelib.completion_fraction
    assert cf({"started_unrouted": 43, "unrouted": 0,
               "session_completed": True}) == 1.0
    assert cf({"started_unrouted": 42, "unrouted": 1,
               "session_completed": True}) == pytest.approx(1 - 1 / 42)
    assert cf({"started_unrouted": 0, "unrouted": None,
               "session_completed": True}) == 1.0
    assert cf({"started_unrouted": None, "unrouted": None,
               "session_completed": False}) is None
    assert cf({"started_unrouted": 40, "unrouted": None,
               "session_completed": False}) is None


def test_build_fr_cmd_flags():
    cmd = routelib.build_fr_cmd(Path("java"), Path("fr.jar"),
                                Path("in.dsn"), Path("out.ses"),
                                {"mp": 60, "oit": 0.05, "us": "global",
                                 "inc": "Power"})
    s = " ".join(cmd)
    # determinism/safety trio + no phoning home + no debug log litter
    assert "--gui.enabled=false" in s
    assert "-mt 1" in s and "-is sequential" in s and "-da" in s
    assert "--logging.file.enabled=false" in s
    assert "-mp 60" in s and "-oit 0.05" in s and "-us global" in s
    assert "-inc Power" in s
    # design in / session out come last
    assert cmd[-4:] == ["-de", "in.dsn", "-do", "out.ses"]


def test_freerouting_stops_itself_before_the_hard_kill():
    """A rung still improving at the cap used to be killed with no SES; its
    own --router.job_timeout ends the session and writes the SES so far
    (Freerouting 2.2.4 checked on an escaped 6-layer bench: rc 0, SES
    written, "session completed with timeout")."""
    assert routelib.fr_job_timeout(600) == 540
    assert routelib.fr_job_timeout(90) == 70
    assert routelib.fr_job_timeout(5) == 10
    cmd = routelib.build_fr_cmd(Path("java"), Path("fr.jar"), Path("in.dsn"),
                                Path("out.ses"), {"mp": 20}, job_timeout_s=3725)
    assert "--router.job_timeout=01:02:05" in cmd
    assert cmd[-4:] == ["-de", "in.dsn", "-do", "out.ses"]
    assert not any("job_timeout" in c for c in routelib.build_fr_cmd(
        Path("java"), Path("fr.jar"), Path("in.dsn"), Path("out.ses")))
    log = ("Auto-router pass #3 completed with a score of 886.87 (32 unrouted)\n"
           "Auto-router session completed with timeout: started with 72 "
           "unrouted nets, completed in 1 minute 30.60 seconds, final score: "
           "886.87 (32 unrouted), using 46.13 total CPU seconds\n")
    f = routelib.parse_fr_log(log)
    assert f["session_completed"] and f["job_timeout_hit"]
    assert (f["started_unrouted"], f["unrouted"]) == (72, 32)
    assert routelib.completion_fraction(f) == 1 - 32 / 72
    assert not routelib.parse_fr_log(FR_LOG_COMPLETE)["job_timeout_hit"]


def test_default_ladder_escalates():
    mps = [r["mp"] for r in routelib.DEFAULT_LADDER]
    assert mps == sorted(mps) and len(set(mps)) == len(mps)


# ---------------------------------------------------------------- pure: ops

def _ops(ops):
    return {"version": 1, "ops": ops}


def test_validate_ops_accepts_all_kinds():
    ops = route_edit.validate_ops(_ops([
        {"op": "add_track", "start": [1, 2], "end": [3, 4], "width": 0.25,
         "layer": "F.Cu", "net": "GND"},
        {"op": "add_via", "at": [5, 6], "size": 0.6, "drill": 0.3,
         "net": "GND"},
        {"op": "remove", "uuid": "aaaa-bbbb"},
    ]))
    assert len(ops) == 3


@pytest.mark.parametrize("doc", [
    {"ops": [{"op": "remove", "uuid": "x"}]},                      # no version
    _ops([]),                                                       # empty
    _ops([{"op": "teleport"}]),                                     # unknown op
    _ops([{"op": "add_via", "at": [1, 2], "size": 0.6,
           "drill": 0.3}]),                                         # missing net
    _ops([{"op": "remove", "uuid": "x", "extra": 1}]),              # unknown key
    _ops([{"op": "add_track", "start": [1], "end": [3, 4],
           "width": 0.25, "layer": "F.Cu", "net": "G"}]),           # bad point
    _ops([{"op": "add_via", "at": [1, 2], "size": 0.3, "drill": 0.6,
           "net": "G"}]),                                           # drill>=size
    _ops([{"op": "add_track", "start": [1, 2], "end": [3, 4],
           "width": -1, "layer": "F.Cu", "net": "G"}]),             # neg width
    _ops([{"op": "remove", "uuid": ""}]),                           # empty uuid
])
def test_validate_ops_rejects(doc):
    with pytest.raises(CheckError):
        route_edit.validate_ops(doc)


# ------------------------------------------------------- pure: golden helpers

def test_auto_power_layers_on_golden_usbbuck4():
    bg = geom.BoardGeom.from_file(GOLDEN / "usbbuck4" / "usbbuck4.kicad_pcb")
    assert route_auto._auto_power_layers(bg) == ["In1.Cu", "In2.Cu"]


def test_krt_finish_leaves_plane_carried_nets():
    # bb-ldo: KRT joined GND's SMD pads with F.Cu traces through the +3V3
    # thermal pour; a net a filled zone carries is left to the vias
    bg = geom.BoardGeom.from_file(GOLDEN / "usbbuck4" / "usbbuck4.kicad_pcb")
    planes = route_auto._plane_carried(bg)
    assert "GND" in planes and "/MCO" not in planes
    nets, rip, left = route_auto._finish_targets(
        ["GND", "/MCO"], [("u1", "GND"), ("u2", "/SWDIO")], planes)
    assert nets == ["/MCO", "/SWDIO"]
    assert rip == [("u2", "/SWDIO")]
    assert left == ["GND"]
    nets, rip, _ = route_auto._finish_targets(["GND"], [("u1", "GND")], set())
    assert nets == ["GND"] and rip == [("u1", "GND")]


def test_ses_import_check_names_what_the_import_dropped():
    drc = {"violations": [
        {"source": "unconnected", "net": "GND"},
        {"source": "unconnected", "net": "+3V3"},
        {"source": "drc", "net": "X", "check": "clearance"}]}
    got = route_auto._ses_import_check({"unrouted": 0}, drc)
    assert got["dropped_nets"] == ["+3V3", "GND"]
    # Freerouting said some were left: not a drop
    assert route_auto._ses_import_check({"unrouted": 2}, drc) is None
    assert route_auto._ses_import_check(None, drc) is None
    assert route_auto._ses_import_check({"unrouted": 0},
                                        {"violations": []}) is None


def test_routable_nets_and_adjust_request_on_golden():
    bg = geom.BoardGeom.from_file(GOLDEN / "usbbuck4" / "usbbuck4.kicad_pcb")
    nets = route_auto._routable_nets(bg)
    assert "/MCO" in nets and "GND" in nets
    req = route_auto._placement_adjust_request(bg, ["/MCO"], 3)
    assert req["request"] == "placement_adjust"
    assert req["refs"] == ["J3", "U1"]
    x1, y1, x2, y2 = req["region"]
    assert x1 < x2 and y1 < y2
    assert "3 freerouting rungs" in req["reason"]


# ---------------------------------------------------------------- smoke setup

@pytest.fixture(scope="session")
def cli() -> Path:
    c = env.find_kicad_cli()
    if c is None:
        pytest.skip("kicad-cli not installed")
    return c


@pytest.fixture(scope="session")
def bundled_python(cli) -> Path:
    bp = env.find_kicad_python(cli)
    if bp is None:
        pytest.skip("KiCad bundled python not found")
    return bp


@pytest.fixture(scope="session")
def fr_tools() -> tuple[Path, Path]:
    java = env.find_java()
    jar = env.find_freerouting_jar()
    if java is None or jar is None:
        pytest.skip("freerouting toolchain not vendored")
    return java[0], jar


@pytest.fixture(scope="session")
def seeded_poured_blinky(cli, bundled_python, tmp_path_factory) -> Path:
    """blinky2 netlist -> board_init(2 layer) -> place_seed --apply ->
    B.Cu GND zone (route_swig add_zones) -> refill. The S11 route input."""
    import board_init
    import kc
    import place_seed

    d = tmp_path_factory.mktemp("routeinit")
    rc = board_init.main([
        "--netlist", str(REPO / "tests" / "s7_regen" / "blinky2" / "kicad"
                         / "blinky2.net"),
        "--name", "blinky2r", "--out", str(d / "kicad"), "--layers", "2",
        "--schematic", str(GOLDEN / "blinky2" / "blinky2.kicad_sch")])
    assert rc == 0
    pcb = d / "kicad" / "blinky2r.kicad_pcb"
    for name in ("constraints.json", "decoupling.json"):
        shutil.copy2(GOLDEN / "blinky2" / name, pcb.parent / name)
    payload, _ = place_seed.run([
        "--pcb", str(pcb), "--ops-out", str(d / "seed_ops.json"), "--apply"])
    assert payload["status"] == "pass"

    bg = geom.BoardGeom.from_file(pcb)
    minx, miny, maxx, maxy = bg.outline.bounds
    stage = d / "zonestage"
    stage.mkdir()
    routelib.run_worker(bundled_python, {
        "verb": "add_zones", "board": str(pcb), "out": str(pcb),
        "zones": [{"net": "GND", "layer": "B.Cu",
                   "rect": [minx + 1, miny + 1, maxx - 1, maxy - 1]}]}, stage)
    import kc as _kc
    _kc.run_drc(cli, pcb, refill=True, save_board=True)
    bg = geom.BoardGeom.from_file(pcb)
    assert any(z.filled for z in bg.zones_of(net="GND"))
    return pcb


def _copy_board(src: Path, dst_dir: Path) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for f in src.parent.glob(src.stem + ".*"):
        if f.is_file() and not f.name.endswith(".lck"):
            shutil.copy2(f, dst_dir / f.name)
    return dst_dir / src.name


# ---------------------------------------------------------------- --second-jar

def _second_jar_run(tmp_path, monkeypatch, outcomes, flag=True):
    """route_auto.run with _route replaced: each call writes its own text to
    the board it was given and reports the next outcome, a CheckError or
    (lost, unrouted, errors). Returns (payload, board text, calls)."""
    pcb = tmp_path / "b" / "x.kicad_pcb"
    pcb.parent.mkdir(parents=True)
    pcb.write_text("given")
    (pcb.parent / "x.kicad_dru").write_text("rules")
    (pcb.parent / "constraints.json").write_text("{}")
    jar = tmp_path / "freerouting-9.9.9.jar"
    jar.write_text("")
    calls, left = [], list(outcomes)

    def fake(args, board, with_jar=None):
        calls.append({"start": board.read_text(), "jar": with_jar,
                      "constraints": args.constraints, "board": board,
                      "rules": board.with_suffix(".kicad_dru").is_file()})
        got = left.pop(0)
        if isinstance(got, Exception):
            raise got
        lost, unrouted, errors = got
        board.write_text(f"route {len(calls)}")
        return {"status": "violations", "board": str(board), "violations": [
                    {"severity": "error", "source": "drc", "check": "c"}
                    for _ in range(errors)] + [
                    {"severity": "error", "source": "unconnected",
                     "check": "unconnected_items"}] * unrouted,
                "facts": {"unrouted_nets": [f"n{i}" for i in range(unrouted)],
                          "preexisting": {"lost": [{}] * lost}}}

    monkeypatch.setattr(route_auto, "_route", fake)
    payload, _ = route_auto.run(
        ["--pcb", str(pcb)] + (["--second-jar", str(jar)] if flag else []))
    return payload, pcb.read_text(), calls


@pytest.mark.parametrize("first,second,kept", [
    ((0, 10, 4), (0, 5, 10), True),     # fewer open nets beat more errors
    ((0, 1, 1), (0, 1, 0), True),       # as many open nets, fewer errors
    ((0, 1, 0), (0, 1, 1), False),
    ((0, 2, 0), (0, 2, 0), False),      # a tie keeps the first
    ((0, 5, 0), (1, 0, 0), False),      # it lost copper placed before
])
def test_second_jar_keeps_the_better_board(tmp_path, monkeypatch, first,
                                           second, kept):
    payload, text, calls = _second_jar_run(tmp_path, monkeypatch,
                                           [first, second])
    # the second run starts from the board as given, with its rules and plan
    assert [c["start"] for c in calls] == ["given", "given"]
    assert calls[0]["jar"] is None
    assert calls[1]["jar"].name == "freerouting-9.9.9.jar"
    assert calls[1]["rules"]
    assert calls[1]["constraints"] == str(
        tmp_path / "b" / "constraints.json")
    assert text == ("route 2" if kept else "route 1")
    assert payload["board"] == str(tmp_path / "b" / "x.kicad_pcb")
    got = payload["facts"]["second_try"]
    assert got["kept"] is kept
    assert tuple(got["first"].values()) == first
    assert tuple(got["second"].values()) == second


def test_second_jar_runs_only_when_nets_stay_unrouted(tmp_path, monkeypatch):
    payload, text, calls = _second_jar_run(tmp_path / "done", monkeypatch,
                                           [(0, 0, 3)])
    assert len(calls) == 1 and text == "route 1"
    assert "second_try" not in payload["facts"]
    # no flag, no second run
    _, _, calls = _second_jar_run(tmp_path / "off", monkeypatch,
                                  [(0, 3, 0)], flag=False)
    assert len(calls) == 1


def test_second_jar_that_fails_leaves_the_first_route(tmp_path, monkeypatch):
    payload, text, _ = _second_jar_run(
        tmp_path, monkeypatch, [(0, 3, 0), route_auto.CheckError("no session")])
    assert text == "route 1"
    assert payload["facts"]["second_try"]["error"] == "no session"
    assert "no session" in payload["warnings"][0]


def test_second_jar_must_exist(tmp_path):
    pcb = tmp_path / "x.kicad_pcb"
    pcb.write_text("given")
    with pytest.raises(route_auto.CheckError, match="--second-jar not found"):
        route_auto.run(["--pcb", str(pcb), "--second-jar",
                        str(tmp_path / "none.jar")])


# ---------------------------------------------------------------- smoke: edit

@pytest.mark.smoke
def test_route_edit_roundtrip(seeded_poured_blinky, tmp_path):
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "edit")
    ops = [{"op": "add_via", "at": [95.0, 95.0], "size": 0.6, "drill": 0.3,
            "net": "GND"},
           {"op": "add_track", "start": [95.0, 95.0], "end": [97.0, 95.0],
            "width": 0.25, "layer": "F.Cu", "net": "GND"}]
    results = route_edit.apply_ops(pcb, ops)
    assert [r["status"] for r in results] == ["added", "added"]
    uuids = [r["uuid"] for r in results]

    # idempotent re-application
    results2 = route_edit.apply_ops(pcb, ops)
    assert [r["status"] for r in results2] == ["exists", "exists"]

    # removal by uuid + absent uuid is a no-op
    rm = [{"op": "remove", "uuid": u} for u in uuids]
    rm.append({"op": "remove", "uuid": "0000-not-there"})
    results3 = route_edit.apply_ops(pcb, rm)
    assert [r["status"] for r in results3] == ["removed", "removed", "absent"]
    text = pcb.read_text(encoding="utf-8")
    assert uuids[0] not in text and uuids[1] not in text


@pytest.mark.smoke
def test_route_edit_rejects_and_rolls_back(seeded_poured_blinky, tmp_path):
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "editbad")
    before = pcb.read_bytes()
    with pytest.raises(CheckError, match="not on board"):
        route_edit.apply_ops(pcb, [
            {"op": "add_track", "start": [1, 1], "end": [2, 2], "width": 0.2,
             "layer": "F.Cu", "net": "NO_SUCH_NET"}])
    with pytest.raises(CheckError, match="not a copper layer"):
        route_edit.apply_ops(pcb, [
            {"op": "add_track", "start": [1, 1], "end": [2, 2], "width": 0.2,
             "layer": "In1.Cu", "net": "GND"}])  # 2-layer board
    assert pcb.read_bytes() == before


# --------------------------------------------------------------- smoke: probe

@pytest.mark.smoke
def test_route_probe_leaves_board_untouched(seeded_poured_blinky, fr_tools,
                                            tmp_path):
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "probe")
    before = pcb.read_bytes()
    facts = route_auto.route_probe(pcb, passes=3, timeout_s=300,
                                   work_dir=tmp_path / "probework")
    assert facts["completion"] is not None
    assert 0.0 <= facts["completion"] <= 1.0
    assert pcb.read_bytes() == before


# ---------------------------------------------------------------- smoke: auto

@pytest.mark.smoke
def test_route_auto_full_flow(seeded_poured_blinky, fr_tools, tmp_path):
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "auto")
    payload, _ = route_auto.run(["--pcb", str(pcb),
                                 "--work-dir", str(tmp_path / "work")])
    facts = payload["facts"]
    # blinky2 fully routes on rung 1; the only tolerated leftover is the
    # B.Cu GND pour island (plane_repair's job), which surfaces as GND
    assert payload["status"] in ("pass", "violations")
    assert facts["tracks_after"] > facts["tracks_before"]
    assert facts["completion"] >= 0.9
    # Freerouting's result varies run to run on the same input (it left one
    # signal net, /OSC_OUT or /NRST, unrouted twice in CI; both passed on a
    # re-run), and the flow has no later rung that targets a single net. So
    # allow at most ONE unrouted signal net besides the tolerated GND island;
    # every power net must be routed, and the flow must report the leftover
    # (placement_adjust request below). A second miss or any power miss fails.
    leftover = set(facts["unrouted_nets"]) - {"GND"}
    assert len(leftover) <= 1, f"more than one signal net unrouted: {leftover}"
    assert not leftover & {"+3V3", "+5V"}, f"power net unrouted: {leftover}"
    # Rung 1 alone must suffice on blinky2 - but only when Freerouting actually
    # got its wall-clock budget. On a contended host (parallel sessions, or the
    # full suite next to another build) the rung can hit the per-rung timeout
    # with partial passes, which reads as a routing regression and is not one
    # (LEARNINGS 2026-08-13 [tests][freerouting]; the ladder recovers on rung 2).
    rung1 = facts["rungs"][0]
    if not rung1.get("timed_out"):
        assert rung1["unrouted"] <= 1, \
            f"rung 1 no longer routes blinky2 (<=1 net left): {rung1}"
    assert (tmp_path / "work" / "blinky2r.dsn").is_file()
    assert (tmp_path / "work" / "rung1.ses").is_file()
    assert (tmp_path / "work" / "rung1.log").is_file()
    if facts["unrouted_nets"]:
        req = facts["placement_adjust_request"]
        assert req["request"] == "placement_adjust"
        assert req["nets"] == facts["unrouted_nets"]
    # the routed board replaced the input atomically
    bg = geom.BoardGeom.from_file(pcb)
    assert len(bg.tracks_of()) == facts["tracks_after"]


def test_route_auto_every_rung_timed_out_is_not_judged(
        seeded_poured_blinky, fr_tools, tmp_path, monkeypatch):
    """An escaped 6-layer BGA board runs Freerouting passes of 30 s to
    3.5 min, so every rung can hit the time limit before writing a session.
    That must end with a clear not-judged report naming the time limit,
    never a bare error with no SES (a03cb, 2026-11-15), and the board must
    be untouched. Planted: every rung killed at the hard limit. Quiet twin:
    a rung killed with a session written is not a timeout report."""
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "to")
    before = pcb.read_bytes()
    monkeypatch.setattr(routelib, "run_freerouting", lambda *a, **k: {
        "timed_out": True, "kill_reason": "hard", "ses_written": False,
        "passes": [{"pass": 1}, {"pass": 2}], "unrouted": 7, "rc": -9})
    payload, _ = route_auto.run([
        "--pcb", str(pcb), "--work-dir", str(tmp_path / "w"),
        "--max-rungs", "2", "--timeout-s", "60", "--no-krt-finish"])
    facts = payload["facts"]
    assert payload["status"] == "violations"
    assert facts["timed_out"] is True and facts["completion"] is None
    assert "route_timeout" in facts["nothing_to_judge"]
    assert "60 s limit" in facts["nothing_to_judge"]
    (v,) = payload["violations"]
    assert v["kind"] == "route_timeout"
    assert [r["passes"] for r in v["rungs"]] == [2, 2]
    assert pcb.read_bytes() == before
    # quiet twin: a session was written, so this is not "all timed out"
    assert not route_auto._all_timed_out(
        [{"timed_out": True, "ses_written": True}])
    assert not route_auto._all_timed_out([])
    assert not route_auto._all_timed_out(
        [{"timed_out": False, "ses_written": False}])


def test_a_session_cut_off_in_its_first_pass_is_kept_when_it_helps(
        seeded_poured_blinky, fr_tools, tmp_path, monkeypatch):
    """A 10-layer FPGA board never ended pass 1 in 80 min. Freerouting saved
    its session at the job timeout, the log held no unrouted count, and
    route_auto dropped the 71 joins in it. Planted: a real session whose
    count is taken out of the facts. Quiet twin: the same session emptied of
    its wires joins nothing, so the board stays as it came."""
    real = routelib.run_freerouting
    strip = []

    def cut_off(java, jar, dsn, ses, **k):
        facts = real(java, jar, dsn, ses, **k)
        assert facts["ses_written"]
        if strip:
            text = ses.read_text(encoding="utf-8")
            at = text.index("(network_out")
            end = routelib._sexp_end(text, at)
            ses.write_text(text[:at] + "(network_out)" + text[end:],
                           encoding="utf-8")
        return {**facts, "unrouted": None, "passes": [],
                "started_unrouted": None, "final_score": None,
                "session_completed": False}

    monkeypatch.setattr(routelib, "run_freerouting", cut_off)
    args = ["--max-rungs", "1", "--no-krt-finish", "--no-maze-finish"]
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "cut")
    payload, _ = route_auto.run(
        ["--pcb", str(pcb), "--work-dir", str(tmp_path / "w1"), *args])
    (u,) = payload["facts"]["unfinished_sessions"]
    assert u["kept"] and u["open_after"] < u["open_before"]
    assert payload["facts"]["best_rung"] == 1
    assert payload["facts"]["tracks_after"] > payload["facts"]["tracks_before"]

    strip.append(True)
    pcb = _copy_board(seeded_poured_blinky, tmp_path / "empty")
    before = pcb.read_bytes()
    with pytest.raises(CheckError, match="cut off mid-pass"):
        route_auto.run(
            ["--pcb", str(pcb), "--work-dir", str(tmp_path / "w2"), *args])
    assert pcb.read_bytes() == before


def test_a_cut_off_session_ranks_behind_every_counted_one():
    rank = route_auto._rung_rank
    assert rank({"ses_written": False, "unrouted": 3}) is None
    cut = rank({"ses_written": True, "unrouted": None})
    assert rank({"ses_written": True, "unrouted": 400}) < cut
    drc = {"violations": [
        {"source": "unconnected", "severity": "error", "check": "u"},
        {"source": "drc", "severity": "error", "check": "clearance"},
        {"source": "drc", "severity": "warning", "check": "silk"}]}
    assert route_auto._open_and_errors(drc) == (1, 1)


def test_maze_finish_retries_without_rip_when_a_rip_split_a_net():
    """The U1 dog-bone regression (a03cb, 2026-11-15): on the escaped
    6-layer bench the maze finish ripped /A4_1, left it split, and the
    island guard undid every pass, 19 unconnected kept where no escape
    ends at 1 U1 net. Planted: the ripping try comes back split and undone,
    so a second try runs with rip_board off and is the one kept. Quiet
    twins: a kept first try, and an unkept one with no split, run once."""
    calls = []

    def maze(results):
        def f(rip_board):
            calls.append(rip_board)
            return dict(results[rip_board])
        return f

    split = {"kept": False, "unconnected_before": 19,
             "unconnected_after": 19, "rip_split_undone": {"/A4_1": [0, 1]},
             "drc": {}}
    good = {"kept": True, "unconnected_before": 19, "unconnected_after": 7}
    f = route_auto._maze_no_rip_retry(maze({True: split, False: good}))
    assert calls == [True, False]
    assert f["kept"] and f["unconnected_after"] == 7
    assert f["retry_no_rip_board"] == {
        "unconnected_before": 19, "unconnected_after": 19,
        "rip_split_undone": {"/A4_1": [0, 1]}}
    for first in (good, {"kept": False, "unconnected_before": 5,
                         "unconnected_after": 5}):
        calls.clear()
        f = route_auto._maze_no_rip_retry(maze({True: first, False: good}))
        assert calls == [True] and "retry_no_rip_board" not in f


def test_the_no_rip_retry_goes_on_from_the_joins_laid_again():
    """finish_staged laid the joins that ripped nothing again: the retry
    still runs, on top of them. When it adds nothing the first try's facts
    (kept, with its DRC) stand."""
    back = {"tried": 371, "laid": 370, "kept": True}
    first = {"kept": True, "unconnected_before": 461, "unconnected_after": 91,
             "rip_split_undone": {"/B": [0, 1]}, "rip_joins_back": back,
             "drc": {"n": 1}}
    more = {"kept": True, "unconnected_before": 91, "unconnected_after": 60}
    f = route_auto._maze_no_rip_retry(lambda rip: dict(first if rip else more))
    assert f["unconnected_after"] == 60 and f["rip_joins_back"] == back
    assert f["retry_no_rip_board"]["unconnected_after"] == 91
    none = {"kept": False, "unconnected_after": 91}
    f = route_auto._maze_no_rip_retry(lambda rip: dict(first if rip else none))
    assert f["kept"] and f["drc"] == {"n": 1}
    assert f["retry_no_rip_board"] == {"added": 0, "unconnected_after": 91}


def test_every_maze_round_starts_from_the_board_the_last_one_left():
    """The retry after joins were laid again must read that board's DRC: with
    the first DRC it would route the joins it already has a second time."""
    def drc(n):
        return {"n": n, "violations": [
            {"source": "unconnected", "net": f"/N{i}", "items": [{}, {}]}
            for i in range(n)]}
    out = [{"kept": True, "drc": drc(5), "rip_split_undone": {"/B": [0, 1]},
            "rip_joins_back": {"kept": True}},
           {"kept": True, "drc": drc(2), "passes": [{"connections": [
               {"status": "failed", "rip_over_budget": 5}]}]},
           {"kept": False}]
    seen = []

    def finish(start, rip_board, rip_nets):
        seen.append((start["n"], rip_board, rip_nets))
        return out[len(seen) - 1]
    facts, now = route_auto._maze_rounds(finish, drc(9))
    assert seen == [(9, True, 4), (5, False, 4),
                    (2, True, route_auto.WIDE_RIP_NETS)]
    assert now["n"] == 2 and "drc" not in facts
    assert facts["wide_rip"]["kept"] is False


@pytest.mark.smoke
def test_dedup_copper_removes_exact_echoes(tmp_path):
    """S14 (#27): FR's SES echoes pre-session copper back through import as
    exact same-net duplicates - invisible to DRC. The dedup verb removes the
    echo, keeps one of each, and is idempotent."""
    import shutil as _sh
    import sys as _sys
    _sys.path.insert(0, str(SCRIPTS / "lib"))
    import env as _env
    import routelib as _rl
    import geom as _geom

    cli = _env.find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    bp = _env.find_kicad_python(cli)

    src = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
    pcb = tmp_path / "dup.kicad_pcb"
    text = src.read_text(encoding="utf-8")
    # duplicate the FIRST (segment ...) block verbatim with a fresh uuid
    import re as _re
    m = _re.search(r"\t\(segment[\s\S]*?\n\t\)\n", text)
    assert m, "no segment found in golden"
    dup = m.group(0)
    du = _re.search(r'\(uuid "([0-9a-f-]+)"\)', dup)
    dup2 = dup.replace(du.group(1), "aaaaaaaa-bbbb-cccc-dddd-eeeeffff0000")
    text = text.replace(dup, dup + dup2, 1)
    pcb.write_text(text, encoding="utf-8")

    def dup_count(p):
        bg = _geom.BoardGeom.from_file(p)
        from collections import Counter
        c = Counter()
        for t in bg.tracks_of():
            c[(t.net, t.layer, round(t.width, 4),
               tuple(round(v, 4) for v in t.shape.coords[0]),
               tuple(round(v, 4) for v in t.shape.coords[-1]))] += 1
        return sum(n - 1 for n in c.values() if n > 1)

    assert dup_count(pcb) == 1
    work = tmp_path / "work"
    work.mkdir()
    r = _rl.run_worker(bp, {"verb": "dedup_copper", "board": str(pcb),
                            "out": str(pcb)}, work)
    assert r["removed"] == 1 and r["changed"] is True
    assert dup_count(pcb) == 0
    # idempotent
    r2 = _rl.run_worker(bp, {"verb": "dedup_copper", "board": str(pcb),
                             "out": str(pcb)}, work)
    assert r2["removed"] == 0 and r2["changed"] is False


_DSN_CLASS = '''(pcb x
  (resolution um 10)
  (network
    (class kicad_default /RF GND "Net-(C1-Pad2)"
      (circuit
        (use_via "Via[0-1]_600:300_um")
      )
      (rule
        (width 200)
        (clearance 200)
      )
    )
  )
)
'''


def test_dsn_apply_net_rules_moves_a_floored_net_to_its_own_class():
    """rf-term's /RF: the .kicad_dru's 0.9392 mm width and 0.8 mm HV
    clearance never reached Freerouting, which laid it at 0.2 mm."""
    import routelib
    text, moved = routelib.dsn_apply_net_rules(
        _DSN_CLASS, {"/RF": 0.9392, "GND": 0.1}, {"/RF": 0.8})
    assert moved == ["/RF"]
    assert "(class kicad_default GND \"Net-(C1-Pad2)\"" in text
    rf = text[text.index("(class aiee__RF /RF"):]
    assert "(width 939.2)" in rf and "(clearance 800)" in rf
    assert '(use_via "Via[0-1]_600:300_um")' in rf
    # the suppressed case: GND's 0.1 mm floor is below its class's 0.2 mm,
    # so it stays put, and the default class keeps its own rule
    default = text[text.index("(class kicad_default"):text.index("aiee__RF")]
    assert "(width 200)" in default and "GND" in default
    # nothing floored -> the DSN comes back unchanged
    assert routelib.dsn_apply_net_rules(_DSN_CLASS, {}, {}) == (_DSN_CLASS, [])


# --- Freerouting heap cap (#897) ----------------------------------------------

def test_fr_heap_is_a_clamped_share_of_the_budget(monkeypatch):
    monkeypatch.delenv("HWDE_FR_HEAP_MB", raising=False)
    assert routelib.fr_heap_mb(3000) == int(3000 * routelib.FR_HEAP_SHARE)
    assert routelib.fr_heap_mb(200) == routelib.FR_HEAP_MIN_MB
    assert routelib.fr_heap_mb(64 * 1024) == routelib.FR_HEAP_MAX_MB
    monkeypatch.setattr(routelib.loadlib, "memory_budget_mb", lambda: None)
    assert routelib.fr_heap_mb() == routelib.FR_HEAP_MAX_MB


def test_fr_heap_ceiling_fits_a_heavy_job():
    # the JVM grows to its -Xmx before a full GC, so the ceiling sets its
    # footprint; with the JVM's own overhead, Xvfb and python it has to stay
    # well inside heavy's 4500 MB job reservation (bench peak 4.3 GB at 4096)
    assert routelib.FR_HEAP_MAX_MB <= 2048
    assert routelib.fr_heap_mb(12 * 1024) == routelib.FR_HEAP_MAX_MB


def test_fr_heap_env_override(monkeypatch):
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "1500")
    assert routelib.fr_heap_mb(64 * 1024) == 1500
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "0")
    assert routelib.fr_heap_mb(3000) is None
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "2g")
    with pytest.raises(CheckError, match="HWDE_FR_HEAP_MB"):
        routelib.fr_heap_mb(3000)


def test_fr_cmd_caps_the_heap_before_the_jar(monkeypatch):
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "777")
    cmd = routelib.build_fr_cmd(Path("java"), Path("t/freerouting-2.5.0.jar"),
                                Path("i.dsn"), Path("o.ses"))
    j = cmd.index("-jar")    # JVM options only count before the jar
    assert cmd.index("-Xmx777m") < j and cmd.index(routelib.FR_OOM_EXIT) < j
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "0")
    cmd = routelib.build_fr_cmd(Path("java"), Path("t/freerouting-2.5.0.jar"),
                                Path("i.dsn"), Path("o.ses"))
    assert not any(a.startswith("-Xmx") for a in cmd)
    assert routelib.FR_OOM_EXIT in cmd


_OOM_BODY = ("import sys\n"
             "print('Terminating due to java.lang.OutOfMemoryError: Java heap space')\n"
             "sys.exit({rc})\n")


def test_run_freerouting_reports_out_of_heap(tmp_path):
    cmd, dsn, ses = _fake_fr(tmp_path, _OOM_BODY.format(rc=3))
    facts = routelib.run_freerouting(None, None, dsn, ses,
                                     cmd=cmd + ["-Xmx64m"], timeout=30, stall_s=10)
    assert facts["oom"] is True and facts["heap_mb"] == 64


def test_oom_text_in_a_clean_or_killed_run_is_not_oom(tmp_path):
    # planted near-misses: the words in a run that exited 0, and in one the
    # stall timer killed, are not a heap failure
    cmd, dsn, ses = _fake_fr(tmp_path, _OOM_BODY.format(rc=0))
    assert routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                    timeout=30, stall_s=10)["oom"] is False
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import time\nprint('java.lang.OutOfMemoryError')\ntime.sleep(60)\n"))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=30, stall_s=1)
    assert facts["timed_out"] and facts["oom"] is False


def test_route_probe_out_of_heap_is_a_clean_error(tmp_path, monkeypatch):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb)")
    before = pcb.read_bytes()
    monkeypatch.setattr(route_auto, "_tools", lambda: (None, None, None, None))
    monkeypatch.setattr(routelib, "run_worker", lambda *a, **k: None)
    monkeypatch.setattr(route_auto.geom.BoardGeom, "from_file",
                        classmethod(lambda cls, f: type(
                            "BG", (), {"zones_of": lambda self: []})()))
    for name in ("_auto_power_layers", "_dsn_net_rules", "_dsn_layer_widths",
                 "_dsn_hole_rules", "_dsn_hdi_sites", "_dsn_fp_copper",
                 "_dsn_connector_areas", "_dsn_merge_wires",
                 "_dsn_barriers", "_export_dsn"):
        monkeypatch.setattr(route_auto, name, lambda *a, **k: [])
    monkeypatch.setattr(route_auto, "_closed_layers",
                        lambda *a, **k: ([], {}, []))
    monkeypatch.setattr(routelib, "run_freerouting", lambda *a, **k: {
        "oom": True, "heap_mb": 512, "rc": 3, "timed_out": False})
    with pytest.raises(CheckError, match="ran out of its 512 MB heap"):
        route_auto.route_probe(pcb, work_dir=tmp_path / "w")
    assert pcb.read_bytes() == before


# --- run_freerouting: stall-based timeout (2026-10-06) -----------------------

def _fake_fr(tmp_path, body):
    script = tmp_path / "fake_fr.py"
    script.write_text(body, encoding="utf-8")
    dsn = tmp_path / "b.dsn"
    dsn.write_text("x", encoding="utf-8")
    return [sys.executable, "-u", str(script)], dsn, tmp_path / "b.ses"


def test_sigterm_to_the_caller_kills_the_freerouting_jvm(tmp_path):
    """#1557: a bench that SIGTERMs route_auto on its own timeout left the
    JVM running until Freerouting's job timeout."""
    import os
    import signal
    import subprocess
    import time
    pid_file = tmp_path / "fr.pid"
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import os, sys, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "print('start', flush=True)\ntime.sleep(120)\n"))
    caller = subprocess.Popen([sys.executable, "-c", (
        "import sys\n"
        f"sys.path[:0] = [{str(SCRIPTS)!r}, {str(SCRIPTS / 'lib')!r}]\n"
        "import routelib\nfrom pathlib import Path\n"
        f"routelib.run_freerouting(None, None, Path({str(dsn)!r}), "
        f"Path({str(ses)!r}), cmd={cmd!r}, timeout=300, stall_s=300)\n")])
    deadline = time.monotonic() + 30
    while not pid_file.is_file() or not pid_file.read_text():
        assert time.monotonic() < deadline and caller.poll() is None
        time.sleep(0.05)
    fr_pid = int(pid_file.read_text())
    caller.send_signal(signal.SIGTERM)
    rc = caller.wait(30)
    deadline = time.monotonic() + 10
    while True:
        try:
            os.kill(fr_pid, 0)
        except ProcessLookupError:
            break
        if time.monotonic() > deadline:
            os.kill(fr_pid, signal.SIGKILL)
            pytest.fail("the fake Freerouting outlived its SIGTERMed caller")
        time.sleep(0.05)
    assert rc == 128 + signal.SIGTERM


def test_run_freerouting_slow_but_progressing_is_not_killed(tmp_path):
    # 4 passes 0.5 s apart = 2 s total, longer than the 1 s stall budget but
    # never silent for that long: must finish, not be killed.
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import time\n"
        "for i in range(1, 5):\n"
        "    time.sleep(0.5)\n"
        "    print(f'INFO  [X] Auto-router pass #{i} on board b was completed"
        " in 0.5 seconds with the score of {900+i}.0 ({5-i} unrouted)')\n"
        "print('INFO  [X] Auto-router session completed: started with 5 "
        "unrouted nets, completed in 2 seconds, final score: 905.0')\n"
        "open('b.ses', 'w').write('ses')\n"))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=30, stall_s=1)
    assert not facts["timed_out"] and facts["rc"] == 0
    assert facts["ses_written"] and len(facts["passes"]) == 4


def test_run_freerouting_silent_hang_is_killed_on_stall(tmp_path):
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import time\nprint('start')\ntime.sleep(60)\n"))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=30, stall_s=1)
    assert facts["timed_out"] and facts["kill_reason"] == "stall"


# a fake JVM: silent, and answers SIGQUIT with a thread dump whose main thread
# is in {frame}
_SILENT_JVM = (
    "import signal, time\n"
    "def dump(*_):\n"
    "    print('Full thread dump OpenJDK 64-Bit Server VM (25)')\n"
    "    print('\\tat app.freerouting.{frame}(X.java:1)')\n"
    "    print('JNI global refs: 86, weak refs: 0', flush=True)\n"
    "signal.signal(signal.SIGQUIT, dump)\n"
    "print('start', flush=True)\n"
    "end = time.monotonic() + {secs}\n"
    "while time.monotonic() < end:\n"
    "    time.sleep(0.1)\n"
    "print('INFO  [X] Auto-router session completed with timeout: started "
    "with 5 unrouted nets, completed in 5 seconds, final score: 905.0 "
    "(2 unrouted).')\n"
    "open('b.ses', 'w').write('ses')\n")


def _as_java(tmp_path, cmd):
    java = tmp_path / "java"
    java.symlink_to(sys.executable)
    return [str(java)] + cmd[1:]


@pytest.mark.skipif(sys.platform == "win32", reason="no SIGQUIT")
def test_run_freerouting_silent_first_pass_is_let_be(tmp_path):
    """optics-traffic (484 opens, a 676-ball FPGA): pass 1 ran past the 900 s
    stall limit, was killed, and the run came back with nothing routed. A
    silent JVM that is inside the autorouter goes on to its own end."""
    cmd, dsn, ses = _fake_fr(tmp_path, _SILENT_JVM.format(
        frame="autoroute.BatchAutorouter.autoroute_pass", secs=7))
    facts = routelib.run_freerouting(None, None, dsn, ses, timeout=60, stall_s=2,
                                     cmd=_as_java(tmp_path, cmd))
    assert facts["kill_reason"] is None and not facts["timed_out"]
    assert facts["still_routing"] >= 1 and facts["ses_written"]
    assert facts["passes"] == [] and facts["unrouted"] == 2


@pytest.mark.skipif(sys.platform == "win32", reason="no SIGQUIT")
def test_run_freerouting_silent_jvm_outside_the_autorouter_is_killed(tmp_path):
    """Quiet twin: wedged in the DSN reader (S11), which no wait mends."""
    cmd, dsn, ses = _fake_fr(tmp_path, _SILENT_JVM.format(
        frame="board.PolylineTrace.combine", secs=60))
    facts = routelib.run_freerouting(None, None, dsn, ses, timeout=60, stall_s=2,
                                     cmd=_as_java(tmp_path, cmd))
    assert facts["kill_reason"] == "stall" and facts["still_routing"] == 0


@pytest.mark.skipif(sys.platform == "win32", reason="no SIGQUIT")
def test_run_freerouting_still_routing_ends_at_the_hard_cap(tmp_path):
    cmd, dsn, ses = _fake_fr(tmp_path, _SILENT_JVM.format(
        frame="autoroute.BatchAutorouter.autoroute_pass", secs=60))
    facts = routelib.run_freerouting(None, None, dsn, ses, timeout=5, stall_s=1,
                                     cmd=_as_java(tmp_path, cmd))
    assert facts["kill_reason"] == "hard" and facts["still_routing"] >= 1


def test_run_freerouting_hard_cap_ends_a_chatty_run(tmp_path):
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import time\nfor _ in range(50):\n    print('tick')\n    time.sleep(0.2)\n"))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=2, stall_s=60)
    assert facts["timed_out"] and facts["kill_reason"] == "hard"


def test_run_freerouting_silent_but_growing_ses_is_not_killed(tmp_path):
    # Silent for 5 s in all, longer than the 3 s stall budget, but the .ses
    # grows every 0.5 s: must finish. The 2.5 s of slack per gap absorbs a
    # slow interpreter start on a loaded machine (a 1 s budget did not).
    cmd, dsn, ses = _fake_fr(tmp_path, (
        "import time\n"
        "for i in range(1, 11):\n"
        "    open('b.ses', 'a').write('x' * i)\n"
        "    time.sleep(0.5)\n"))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=60, stall_s=3)
    assert not facts["timed_out"] and facts["rc"] == 0


_HUNG_AFTER_SES = (
    "import time\n"
    "print('INFO  [X] Auto-router session completed with timeout: started "
    "with 5 unrouted nets, completed in 1 seconds, final score: 905.0 "
    "(2 unrouted)')\n"
    "open('b.ses', 'w').write({ses!r})\n"
    "time.sleep(120)\n")


def test_run_freerouting_cli_hung_after_its_session_is_killed_and_kept(
        tmp_path, monkeypatch):
    """#1565: Freerouting 2.2.4's CLI could miss the end of a timed-out job
    and never exit. Planted: a fake CLI that logs the timed-out session,
    writes a whole SES and hangs. Past its job timeout plus the grace it
    is killed long before the hard cap, and the session counts."""
    import time
    monkeypatch.setattr(routelib, "FR_SES_GRACE_S", 1)
    cmd, dsn, ses = _fake_fr(tmp_path, _HUNG_AFTER_SES.format(
        ses='(session "b"\n  (routes (resolution um 10))\n)\n'))
    cmd += ["--router.job_timeout=00:00:01"]
    t0 = time.monotonic()
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=60, stall_s=60)
    assert time.monotonic() - t0 < 30
    assert facts["kill_reason"] == "after_session"
    assert facts["timed_out"] is False and facts["ses_written"]
    assert facts["job_timeout_hit"] and facts["unrouted"] == 2


def test_run_freerouting_half_written_session_is_not_cut_short(
        tmp_path, monkeypatch):
    """Quiet twin of #1565: a session still being written (its parens
    open) is left to the hard cap, and so is a run with no job timeout."""
    monkeypatch.setattr(routelib, "FR_SES_GRACE_S", 0)
    cmd, dsn, ses = _fake_fr(tmp_path, _HUNG_AFTER_SES.format(
        ses='(session "b"\n  (routes (resolution um 10)'))
    facts = routelib.run_freerouting(
        None, None, dsn, ses, cmd=cmd + ["--router.job_timeout=00:00:00"],
        timeout=3, stall_s=60)
    assert facts["kill_reason"] == "hard" and facts["timed_out"]
    cmd, dsn, ses = _fake_fr(tmp_path, _HUNG_AFTER_SES.format(
        ses='(session "b")\n'))
    facts = routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                     timeout=3, stall_s=60)
    assert facts["kill_reason"] == "hard"
    assert routelib._cmd_job_timeout(["x", "--router.job_timeout=01:02:03"]) \
        == 3723


def test_timeout_report_names_an_unwritten_session_apart():
    """#1565: every rung's session ended at Freerouting's job timeout and
    still no SES. More time would not help, so the kind is its own and the
    reason drops the raise --timeout-s advice. Quiet twin: one rung killed
    mid-run keeps route_timeout."""
    rung = {"rung": 1, "passes": 3, "unrouted": 4, "timed_out": True,
            "kill_reason": "hard", "ses_written": False,
            "job_timeout_hit": True}
    rep = route_auto._timeout_report(Path("b.kicad_pcb"),
                                     [rung, dict(rung, rung=2)], 60,
                                     Path("w"), "the KRT fallback is off")
    (v,) = rep["violations"]
    assert v["kind"] == "route_session_unwritten"
    assert "#1565" in rep["facts"]["nothing_to_judge"]
    assert "--timeout-s" not in rep["facts"]["nothing_to_judge"]
    assert [r["job_timeout_hit"] for r in v["rungs"]] == [True, True]
    rep = route_auto._timeout_report(
        Path("b.kicad_pcb"), [rung, dict(rung, rung=2, job_timeout_hit=False)],
        60, Path("w"), "the KRT fallback is off")
    assert rep["violations"][0]["kind"] == "route_timeout"
    assert "--timeout-s" in rep["facts"]["nothing_to_judge"]


def test_run_freerouting_interrupt_kills_the_process(tmp_path, monkeypatch):
    cmd, dsn, ses = _fake_fr(tmp_path, "import time\ntime.sleep(60)\n")
    procs = []
    real = routelib.subprocess.Popen

    def spy(*a, **k):
        p = real(*a, **k)
        procs.append(p)
        return p

    def boom(_s):
        raise KeyboardInterrupt

    monkeypatch.setattr(routelib.subprocess, "Popen", spy)
    monkeypatch.setattr(routelib.time if hasattr(routelib, "time") else
                        __import__("time"), "sleep", boom)
    with pytest.raises(KeyboardInterrupt):
        routelib.run_freerouting(None, None, dsn, ses, cmd=cmd,
                                 timeout=30, stall_s=5)
    assert procs[0].poll() is not None and procs[0].stdout.closed


_TD_BOARD = """(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)
    (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 20 20) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
  (via (at 5 5) (size 0.5) (drill 0.2) (layers "F.Cu" "B.Cu") (net "/A")
    (uuid "0b8c4f3e-1a2b-4c3d-8e9f-0a1b2c3d4e5f")%s)
  (via (at 10 10) (size 0.5) (drill 0.2) (layers "F.Cu" "B.Cu") (net "/B")
    (uuid "1c9d5a4f-2b3c-4d4e-9f0a-1b2c3d4e5f60"))
  (segment (start 5 5) (end 5 9) (width 0.15) (layer "F.Cu") (net "/A")
    (uuid "2d0e6b5a-3c4d-4e5f-8a1b-2c3d4e5f6071"))
)
"""
_TD_ON = (" (teardrops (best_length_ratio 0.5) (max_length 1)"
          " (best_width_ratio 1) (max_width 2) (curved_edges no)"
          " (filter_ratio 0.9) (enabled yes) (allow_two_segments yes)"
          " (prefer_zone_connections yes))")


def test_ses_import_keeps_the_escape_teardrop_setting(tmp_path):
    """route_escape turns teardrops on for its inner-layer ring breakouts;
    KiCad's SES import replaces every via and the setting went with it (the
    6-layer bench: 12 set at escape, 0 on the routed board). route_auto
    notes them before routing and turns them back on after, on the via at
    the same spot and net only."""
    pre = tmp_path / "pre.kicad_pcb"
    pre.write_text(_TD_BOARD % _TD_ON, encoding="utf-8")
    td = route_auto._teardrop_vias(pre)
    assert td == [("/A", (5.0, 5.0))]
    routed = tmp_path / "routed.kicad_pcb"
    routed.write_text(_TD_BOARD % "", encoding="utf-8")
    assert route_auto._teardrop_vias(routed) == []
    cli = env.find_kicad_cli()
    bp = env.find_kicad_python(cli) if cli else None
    if bp is None:
        pytest.skip("KiCad bundled python not installed")
    work = tmp_path / "w"
    work.mkdir()
    assert route_auto._restore_teardrops(bp, routed, work, td) == 1
    assert route_auto._teardrop_vias(routed) == [("/A", (5.0, 5.0))]
    # a second pass finds nothing left to do
    assert route_auto._restore_teardrops(bp, routed, work, td) == 0


def test_restored_teardrops_are_built_before_the_report_drc(tmp_path):
    """The setting alone makes no copper: KiCad builds the teardrop zones on
    a refill. route_auto turned them back on after its last refill, so the
    bench board kept 0 drops and 12 dfm_ring_breakout. _teardrops_back
    refills and re-runs the DRC when it restored any; with none to restore
    it touches nothing."""
    import teardroplib as tdl
    cli = env.find_kicad_cli()
    bp = env.find_kicad_python(cli) if cli else None
    if bp is None:
        pytest.skip("KiCad bundled python not installed")
    pre = tmp_path / "pre.kicad_pcb"
    pre.write_text(_TD_BOARD % _TD_ON, encoding="utf-8")
    td = route_auto._teardrop_vias(pre)
    routed = tmp_path / "routed.kicad_pcb"
    routed.write_text(_TD_BOARD % "", encoding="utf-8")
    work = tmp_path / "w"
    work.mkdir()
    assert route_auto._teardrops_back(bp, cli, routed, work, [],
                                      parity=False) == (0, None)
    n, drc = route_auto._teardrops_back(bp, cli, routed, work, td,
                                        parity=False)
    assert n == 1 and drc is not None and "counts" in drc
    assert tdl.read(routed, tdl.config(None)).drop_count >= 1


def test_routed_tracks_too_wide_for_a_restored_drop_neck(tmp_path):
    """#1320, planted fault: the route lays a 0.5 mm /A track on the
    0.5 mm via whose teardrops the run turns back on, where KiCad makes no
    drop over 0.45 mm: _neck_routed lays it again at /A's 0.2 mm from the
    via out past the drop's end (0.55 mm from its centre), the rest at
    0.5 mm. Quiet twin: a 0.5 mm track there before routing stays."""
    cli = env.find_kicad_cli()
    bp = env.find_kicad_python(cli) if cli else None
    if bp is None:
        pytest.skip("KiCad bundled python not installed")
    old = ('  (segment (start 5 5) (end 2 5) (width 0.5) (layer "B.Cu")'
           ' (net "/A") (uuid "3e1f7c6b-4d5e-4f60-9b2c-3d4e5f607182"))\n')
    new = ('  (segment (start 5 5) (end 9 5) (width 0.5) (layer "F.Cu")'
           ' (net "/A") (uuid "4f2a8d7c-5e6f-4a71-8c3d-4e5f60718293"))\n')
    body = _TD_BOARD % _TD_ON
    pre = tmp_path / "pre.kicad_pcb"
    pre.write_text(body[:-2] + old + ")\n", encoding="utf-8")
    staged = tmp_path / "routed.kicad_pcb"
    staged.write_text(body[:-2] + old + new + ")\n", encoding="utf-8")
    snap = route_auto._preexisting(geom.BoardGeom.from_file(pre))
    work = tmp_path / "w"
    work.mkdir()
    necks = route_auto._neck_routed(bp, staged, work, snap)
    assert [(n["net"], n["layer"], n["width"], n["was"]) for n in necks] \
        == [("/A", "F.Cu", 0.2, 0.5)]
    bg = geom.BoardGeom.from_file(staged)
    got = sorted((t.layer, t.width, [tuple(round(c, 4) for c in xy)
                                     for xy in t.shape.coords])
                 for t in bg.tracks_of("/A"))
    assert got == [("B.Cu", 0.5, [(5.0, 5.0), (2.0, 5.0)]),
                   ("F.Cu", 0.15, [(5.0, 5.0), (5.0, 9.0)]),
                   ("F.Cu", 0.2, [(5.0, 5.0), (5.55, 5.0)]),
                   ("F.Cu", 0.5, [(5.55, 5.0), (9.0, 5.0)])]
    # run again: nothing left too wide
    assert route_auto._neck_routed(bp, staged, work, snap) == []


# ---- row 129: per-ball escape keep-if-better ------------------------------

def _seg(x0, y0, x1, y1, net, uid, layer="F.Cu", w=0.1):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width {w}) '
            f'(layer "{layer}") (net "{net}") (uuid "{uid}"))\n')


def _escaped(tmp_path, extra="", name="b"):
    """test_route_escape's 6 x 6 U1 with J1, /S0_0 (A1 at 18, 13) escaped by
    a dog-bone: a stub to (18.4, 13.4) and a through via there."""
    from test_route_escape import _via, board
    dog = (_seg(18, 13, 18.4, 13.4, "/S0_0", "esc-s")
           + _via(18.4, 13.4, "/S0_0", "esc-v"))
    return board(tmp_path, extra=dog + extra, name=name)


def test_escape_drop_takes_a_cut_off_balls_dog_bone(tmp_path):
    """Planted fault: /S0_0 is unrouted and its ball's island is the ball
    plus its own dog-bone, laid before routing: the dog-bone goes."""
    bg = geom.BoardGeom.from_file(_escaped(tmp_path))
    drops = route_auto._escape_drops(bg, ["/S0_0"], {"esc-s", "esc-v"})
    assert drops == [{"ref": "U1", "ball": "A1", "net": "/S0_0",
                      "uuids": ["esc-s", "esc-v"]}]


def test_escape_drop_keeps_routed_joined_zoned_and_router_copper(tmp_path):
    """Quiet twins: the same dog-bone stays when the net is routed, when
    its island already reaches J1's pad, when a zone carries the net, and
    when the copper is the router's own (not pre-routing)."""
    bg = geom.BoardGeom.from_file(_escaped(tmp_path))
    protect = {"esc-s", "esc-v"}
    assert route_auto._escape_drops(bg, [], protect) == []
    assert route_auto._escape_drops(bg, ["/S0_0"], set()) == []
    assert route_auto._escape_drops(bg, ["/S1_1"], protect) == []
    # a track from the dog-bone's stub end to J1's /S0_0 pad
    j1 = [p for p in bg.pads_of(net="/S0_0") if p.ref == "J1"][0]
    joined = _seg(18.4, 13.4, j1.center[0], j1.center[1], "/S0_0", "r1",
                  layer="F.Cu")
    bg2 = geom.BoardGeom.from_file(_escaped(tmp_path, joined, name="j"))
    assert route_auto._escape_drops(bg2, ["/S0_0"], protect) == []
    zone = ('  (zone (net "/S0_0") (layer "B.Cu") (uuid "z9")\n'
            '    (polygon (pts (xy 1 1) (xy 5 1) (xy 5 5) (xy 1 5)))\n  )\n')
    bg3 = geom.BoardGeom.from_file(_escaped(tmp_path, zone, name="z"))
    assert route_auto._escape_drops(bg3, ["/S0_0"], protect) == []


def test_escape_drop_keeps_an_enclosed_fine_balls_escape(tmp_path):
    """Planted fault (the 6-layer bench's U2 /B3_2): a 0.5 mm field's C3
    (/S2_2, two rings deep) escaped by a via in its pad and an In1.Cu
    track, unrouted after the route: its bare pad has no way out, so the
    escape stays. Quiet twins: the same escape on a ring-1 ball (B2,
    /S1_1) still goes, and so does C3's on a 0.8 mm field."""
    from test_route_escape import _via, board

    def esc(pitch, row, col, name):
        net = f"/S{row}_{col}"
        bare = geom.BoardGeom.from_file(board(
            tmp_path, pitch=pitch, pad=0.25, name=name + "0"))
        (pad,) = [p for p in bare.pads_of(ref="U1") if p.net == net]
        x, y = pad.center
        extra = (_via(x, y, net, "e-v", size=0.25, drill=0.15)
                 + _seg(x, y, 10, y, net, "e-s", layer="In1.Cu"))
        bg = geom.BoardGeom.from_file(board(
            tmp_path, pitch=pitch, pad=0.25, extra=extra, name=name))
        return route_auto._escape_drops(bg, [net], {"e-v", "e-s"})

    assert esc(0.5, 2, 2, "c3") == []
    assert [d["ball"] for d in esc(0.5, 1, 1, "b2")] == ["B2"]
    assert [d["ball"] for d in esc(0.8, 2, 2, "c3w")] == ["C3"]


def test_stub_trim_may_cut_escape_copper_but_not_a_hand_route(tmp_path):
    """#1531, planted fault: /S0_0's dog-bone was laid before routing, so
    5d's protect set shielded it and the failed stub stayed: _escape_pre
    picks it out (its island reaches one pad, a ball) so 5d may trim it,
    and once it is gone _trimmed_pre drops it from the lost-copper audit.
    Quiet twin: a hand route from the same kind of dog-bone (/S1_1) to
    J1's pad reaches two pads and stays protected and audited."""
    bg0 = geom.BoardGeom.from_file(_escaped(tmp_path))
    j1 = [p for p in bg0.pads_of(net="/S1_1") if p.ref == "J1"][0]
    u1 = [p for p in bg0.pads_of(net="/S1_1") if p.ref == "U1"][0]
    (x, y) = u1.center
    hand = (_seg(x, y, x + 0.4, y + 0.4, "/S1_1", "hand-s")
            + _seg(x + 0.4, y + 0.4, j1.center[0], j1.center[1], "/S1_1",
                   "hand-j"))
    before = _escaped(tmp_path, hand, name="h")
    bg = geom.BoardGeom.from_file(before)
    pre = route_auto._preexisting(bg)
    esc = route_auto._escape_pre(pre, bg)
    assert [v[0] for v in esc["vias"]] == ["/S0_0"]
    assert [t[0] for t in esc["tracks"]] == ["/S0_0"]
    protect = (route_auto._protect_uuids(pre, bg)
               - route_auto._protect_uuids(esc, bg))
    assert {"hand-s", "hand-j"} <= protect
    assert not {"esc-s", "esc-v"} & protect
    # 5d trims the dog-bone: the audit no longer counts it lost
    from test_route_escape import board
    after = geom.BoardGeom.from_file(board(tmp_path, extra=hand, name="a"))
    assert len(route_auto._lost_preexisting(pre, after)) == 2
    pre2, k = route_auto._trimmed_pre(pre, esc, bg, after)
    assert k == 2 and route_auto._lost_preexisting(pre2, after) == []
    assert len(pre2["tracks"]) == len(pre["tracks"]) - 1
    # nothing cut: pre comes back as it was
    assert route_auto._trimmed_pre(pre, esc, bg, bg) == (pre, 0)


def test_needs_hdi_takes_inner_balls_of_a_dense_field_off_unrouted(
        tmp_path):
    """#1539, planted fault (the 4-layer bench's U2): a 0.5 mm field
    of 0.25 mm pads fails street, gap and channel at the 0.45/0.2 via
    floor, on a stack with no HDI spans and paid via-in-pad, so its
    unrouted inner balls (/S1_1 ring 1, /S2_2 ring 2) are "needs HDI",
    not unrouted. Quiet twin: an unrouted outer-ring ball (/S0_3) of the
    same field stays unrouted - a track can leave it on the top layer."""
    from test_route_escape import board
    pcb = board(tmp_path, pitch=0.5, pad=0.25, name="hd")
    bg = geom.BoardGeom.from_file(pcb)
    got = route_auto._needs_hdi(bg, pcb.with_suffix(".kicad_pro"),
                                ["/S0_3", "/S1_1", "/S2_2"])
    assert [(h["net"], h["ball"], h["ring"]) for h in got] \
        == [("/S1_1", "B2", 1), ("/S2_2", "C3", 2)]
    assert "gap" in got[0]["why"] and "channel" in got[0]["why"]


def test_needs_hdi_leaves_coarse_hdi_and_via_in_pad_boards_unrouted(
        tmp_path, monkeypatch):
    """#1539, quiet twins: the same inner balls stay unrouted on a
    0.8 mm field (a dog-bone fits), on 6 layers (filled via-in-pad is
    free there) and on a board whose stack is an HDI build (microvias in
    the pad); nothing unrouted is nothing."""
    from test_route_escape import board
    nets = ["/S1_1", "/S2_2"]

    def hdi(**kw):
        pcb = board(tmp_path, **kw)
        return route_auto._needs_hdi(geom.BoardGeom.from_file(pcb),
                                     pcb.with_suffix(".kicad_pro"), nets)
    assert hdi(pitch=0.8, pad=0.35, name="co") == []
    assert hdi(pitch=0.5, pad=0.25, layers=6, name="l6") == []
    pcb = board(tmp_path, pitch=0.5, pad=0.25, name="b4")
    bg = geom.BoardGeom.from_file(pcb)
    assert route_auto._needs_hdi(bg, pcb.with_suffix(".kicad_pro"), []) \
        == []
    monkeypatch.setattr(route_auto.hdilib, "board_build",
                        lambda bg, name=None: ("HDI-6", {"hdi": True}))
    assert route_auto._needs_hdi(bg, pcb.with_suffix(".kicad_pro"),
                                 nets) == []


def test_maze_wide_rip_runs_when_a_pad_needs_up_to_six_nets():
    """#1374: the maze's last pass left U2 /B5_2 refused for the count
    (rip_over_budget 6): the maze runs once more with a budget of 6. Quiet
    twins: a refusal over 6, one not about the count (a never-ripped net),
    a connection that routed, and a refusal only in an earlier pass start
    nothing."""
    calls = []

    def maze(rip_board, rip_nets=4):
        calls.append((rip_board, rip_nets))
        return {"kept": True, "unconnected_after": 2}

    def facts(*last, earlier=()):
        return {"passes": [{"connections": list(earlier)},
                           {"connections": list(last)}]}
    b52 = {"net": "/B5_2", "status": "failed", "rip_over_budget": 6,
           "rip_refused": ["/B3_4", "/B4_2", "/B4_3", "/B5_1", "/B5_3",
                           "/B5_4"]}
    gate = {"net": "/B2_1", "status": "failed"}
    got = route_auto._maze_wide_rip(maze, facts(gate, b52))
    assert got == {"kept": True, "unconnected_after": 2}
    assert calls == [(True, route_auto.WIDE_RIP_NETS)] == [(True, 6)]
    calls.clear()
    for f in (facts(gate, dict(b52, rip_over_budget=7)),
              facts(gate, {"net": "/X", "status": "failed",
                           "rip_refused": ["GND"]}),
              facts(dict(b52, status="routed")),
              facts(gate, earlier=[b52]), {}):
        assert route_auto._maze_wide_rip(maze, f) is None
    assert calls == []


def _snap(tmp_path):
    """_escaped's dog-bone with a 0.5/0.2 via, the board's own rule (0.45
    breaks its 0.15 annular ring): the copy taken before the drop."""
    from test_route_escape import _via, board
    dog = (_seg(18, 13, 18.4, 13.4, "/S0_0", "esc-s")
           + _via(18.4, 13.4, "/S0_0", "esc-v", size=0.5))
    return board(tmp_path, extra=dog, name="snap")


def _dropped(tmp_path, extra="", name="d"):
    """_escaped's board after the drop: /S0_0's ball bare."""
    from test_route_escape import board
    return board(tmp_path, extra=extra, name=name)


def _drc_live():
    cli = env.find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    return cli


def test_escapes_back_returns_an_unrouted_balls_dog_bone(tmp_path):
    """#1374, planted fault: the drop took /S0_0's dog-bone and the
    finishes left /S0_0 unrouted: its stub and via come back from the
    snapshot (same places, net and size), the grade no worse."""
    cli = _drc_live()
    snap = _snap(tmp_path)
    staged = _dropped(tmp_path)
    drc = kc.run_drc(cli, staged, all_track_errors=True)
    drops = [{"ref": "U1", "ball": "A1", "net": "/S0_0",
              "uuids": ["esc-s", "esc-v"]}]
    back, after = route_auto._escapes_back(
        staged, snap, drops, drc,
        lambda: kc.run_drc(cli, staged, all_track_errors=True),
        tmp_path / "spare.kicad_pcb")
    assert back == [{"ref": "U1", "ball": "A1", "net": "/S0_0"}]
    assert route_auto._grade(after) <= route_auto._grade(drc)
    bg = geom.BoardGeom.from_file(staged)
    assert [(round(v.at[0], 3), round(v.at[1], 3)) for v in
            bg.vias_of(net="/S0_0")] == [(18.4, 13.4)]
    assert [[tuple(round(c, 3) for c in xy) for xy in t.shape.coords]
            for t in bg.tracks_of(net="/S0_0")] == [[(18, 13), (18.4, 13.4)]]


def test_escapes_back_leaves_a_routed_or_blocked_ball_bare(tmp_path):
    """Quiet twins: a dropped ball whose net routed gets nothing back, and
    one whose via would now sit too close to another net's track (a /S5_5
    track on In1.Cu 0.02 mm from it) stays bare: the board is as it was."""
    cli = _drc_live()
    snap = _snap(tmp_path)
    drops = [{"ref": "U1", "ball": "A1", "net": "/S0_0",
              "uuids": ["esc-s", "esc-v"]}]
    staged = _dropped(tmp_path)
    before = staged.read_text()
    drc = kc.run_drc(cli, staged, all_track_errors=True)
    routed = dict(drc, violations=[
        v for v in drc["violations"]
        if not (v.get("source") == "unconnected" and v.get("net") == "/S0_0")])
    back, _ = route_auto._escapes_back(
        staged, snap, drops, routed, lambda: pytest.fail("no DRC needed"),
        tmp_path / "spare.kicad_pcb")
    assert back == [] and staged.read_text() == before
    staged = _dropped(tmp_path, _seg(17.0, 13.72, 19.8, 13.72, "/S5_5",
                                     "block", layer="In1.Cu"), name="blk")
    before = staged.read_text()
    drc = kc.run_drc(cli, staged, all_track_errors=True)
    assert "/S0_0" in route_auto._drc_unrouted(drc)
    back, after = route_auto._escapes_back(
        staged, snap, drops, drc,
        lambda: kc.run_drc(cli, staged, all_track_errors=True),
        tmp_path / "spare.kicad_pcb")
    assert back == [] and after is drc
    assert staged.read_text() == before


def test_drop_pre_forgets_only_the_dropped_copper(tmp_path):
    """The lost-copper audit must not report a drop escape_drops reports:
    the dropped stub and via leave pre, another pre-routed track stays."""
    other = _seg(30, 30, 31, 30, "/S5_5", "keep")
    bg = geom.BoardGeom.from_file(_escaped(tmp_path, other))
    pre = route_auto._preexisting(bg)
    out = route_auto._drop_pre(pre, bg, {"esc-s", "esc-v"})
    assert out["vias"] == []
    assert [t[0] for t in out["tracks"]] == ["/S5_5"]


def test_merged_wires_come_out_in_one_order_however_the_track_was_split(
        tmp_path):
    """#1412: two saves of one board list a track's pieces in another
    order (each piece keeps its direction); they join into the same wires,
    which then go to Freerouting in one order."""
    def dsn(*wires):
        body = "\n".join("    " + w for w in wires)
        return ("(pcb t.dsn\n  (parser\n    (string_quote \")\n  )\n"
                "  (network\n    (net /A\n      (pins U1-1 J1-1)\n    )\n"
                "    (net /B\n      (pins U1-2 J1-2)\n    )\n  )\n"
                f"  (wiring\n{body}\n  )\n)\n")

    def w(pts, net):
        return f"(wire (path F.Cu 200  {pts})(net {net})(type route))"
    a = tmp_path / "a.dsn"
    b = tmp_path / "b.dsn"
    a.write_text(dsn(w("0 0  100 0", "/A"), w("100 0  200 0", "/A"),
                     w("0 500  100 500", "/B"), w("100 500  200 500", "/B")))
    b.write_text(dsn(w("100 500  200 500", "/B"), w("100 0  200 0", "/A"),
                     w("0 500  100 500", "/B"), w("0 0  100 0", "/A")))
    assert a.read_text() != b.read_text()
    for f in (a, b):
        assert route_auto._dsn_merge_wires(f) == 4
    ta, tb = a.read_text(), b.read_text()
    assert sorted(ta.splitlines()) == sorted(tb.splitlines())
    assert ta == tb


def test_krt_finish_batches_keep_progress_and_skip_ripup():
    """linux-computer: one KRT process for the 151 finish nets grew to
    3.2 GB, hit its 600 s cap and the whole pass was thrown away. Planted:
    30 nets go in 3 batches without rip-up, the third runs out of time,
    and the first two stand. Quiet twin: 12 nets run as the one call they
    always were (no --max-ripup), and a first batch that fails raises as
    before."""
    nets = [f"/N{i}" for i in range(30)]
    batches = route_auto._krt_batches(nets)
    assert [len(b) for b in batches] == [12, 12, 6]
    calls, adopted = [], []

    def run(fail_at):
        def f(extra, t):
            calls.append(extra)
            if len(calls) == fail_at:
                raise CheckError("KRT route.py timed out after 600s")
        return f
    ran = route_auto._krt_run_batches(
        run(3), batches, ["--layers", "F.Cu"], {"/N13": 0.4}, 600,
        on_done=lambda: adopted.append(1))
    assert ran == {"total": 3, "done": 2, "nets_done": 24,
                   "cut": "KRT route.py timed out after 600s"}
    assert len(adopted) == 2
    assert all(c[-2:] == ["--max-ripup", "0"] for c in calls)
    assert calls[1][calls[1].index("--power-nets") + 1] == "/N13"
    assert "--power-nets" not in calls[0]

    calls.clear()
    one = route_auto._krt_batches(nets[:12])
    ran = route_auto._krt_run_batches(run(0), one, [], {"/N3": 0.4}, 600,
                                      on_done=lambda: None)
    assert ran == {"total": 1, "done": 1, "nets_done": 12}
    assert calls == [["--nets", *nets[:12], "--power-nets", "/N3",
                      "--power-nets-widths", "0.4",
                      "--no-power-tap-neckdown"]]
    calls.clear()
    with pytest.raises(CheckError):
        route_auto._krt_run_batches(run(1), batches, [], {}, 600,
                                    on_done=lambda: None)


def test_krt_finish_s_runs_more_batches_and_the_warning_names_the_rest(
        monkeypatch):
    """#2100: 1 batch of 11 ran on a 248-net board, and nothing said so or
    raised the cap. Planted: 250 s a batch, so 600 s runs 3 of 4 (the third
    starts with 100 s left) and 1200 s runs all; the warning has the count
    and the flag. Quiet twins: all ran, no pass, another fault."""
    nets = [f"/N{i}" for i in range(48)]
    now = [0.0]
    monkeypatch.setattr(route_auto.time, "monotonic", lambda: now[0])

    def one(extra, t):
        now[0] += 250
    said = {}
    for limit in (600, 1200):
        ran = route_auto._krt_run_batches(
            one, route_auto._krt_batches(nets), [], {}, limit,
            on_done=lambda: None)
        said[limit] = (ran["done"], route_auto._krt_time_warning(
            {"nets": nets, "batches": ran}, limit))
    assert said[1200] == (4, None)
    assert said[600] == (3, "the KRT finish ran out of time after 3 of 4 "
                         "batch(es): 1 batch(es), 12 of 48 nets, left out; "
                         "--krt-finish-s gives it more than 600 s")
    first = route_auto._krt_time_warning(
        {"nets": nets, "error": "KRT route.py timed out after 600s"}, 600)
    assert "0 of 4 batch(es)" in first and "48 of 48 nets" in first
    for quiet in (None, {}, {"nets": nets, "error": "KRT crashed"}):
        assert route_auto._krt_time_warning(quiet, 600) is None


def test_krt_finish_s_must_be_positive(tmp_path):
    with pytest.raises(CheckError, match="--no-krt-finish"):
        route_auto.run(["--pcb", str(tmp_path / "b.kicad_pcb"),
                        "--krt-finish-s", "0"])


def test_nets_a_maze_round_left_out_are_named_unless_joined_later():
    """#2100: round 1 drops /A and /B, the no-rip retry joins /A."""
    def drc(*nets):
        return {"violations": [{"source": "unconnected", "net": n,
                                "items": [{}, {}]} for n in nets]}
    out = iter([{"kept": True, "drc": drc("/A", "/B"),
                 "dropped_nets": ["/A", "/B"],
                 "rip_split_undone": {"/B": [0, 1]}},
                {"kept": True, "drc": drc("/B")}, {"kept": False}])
    facts, _ = route_auto._maze_rounds(lambda *a: next(out),
                                       drc("/A", "/B", "/C"))
    assert facts["dropped_nets"] == ["/B"]


def test_maze_retries_stop_at_the_finish_deadline():
    """linux-computer: the maze finish ran its rip round, the no-rip retry
    and the wide-rip round, 35 min each, with no deadline. Planted: past
    --finish-s the retries are skipped and say so. Quiet twin: before the
    deadline both retries run as before."""
    import time as _t
    calls = []

    def maze(rip_board, rip_nets=4):
        calls.append((rip_board, rip_nets))
        return {"kept": False, "rip_split_undone": {"/A": [0]},
                "passes": [{"connections": [
                    {"net": "/B", "status": "failed",
                     "rip_over_budget": 5}]}]}
    past = _t.monotonic() - 1
    f = route_auto._maze_no_rip_retry(maze, past)
    assert calls == [(True, 4)] and f["deadline_skipped"] == ["no_rip_retry"]
    assert route_auto._maze_wide_rip(maze, f, past) is None
    # both skips stay in the facts: wide_rip no longer overwrites the first
    assert f["deadline_skipped"] == ["no_rip_retry", "wide_rip"]
    assert len(calls) == 1

    calls.clear()
    later = _t.monotonic() + 3600
    f = route_auto._maze_no_rip_retry(maze, later)
    assert calls == [(True, 4), (False, 4)]
    assert "deadline_skipped" not in f
    assert route_auto._maze_wide_rip(maze, f, later) is not None
    assert calls[-1] == (True, route_auto.WIDE_RIP_NETS)


_DSN6 = ("(pcb x\n  (resolution um 10)\n  (unit um)\n  (structure\n"
         + "".join(f"    (layer {ly} (type signal))\n" for ly in
                   ("F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"))
         + "    (rule (width 100) (clearance 100))\n  )\n"
         "  (library)\n)\n")


def test_hdi_sites_hold_the_fine_fields_microvia_landings(tmp_path,
                                                          monkeypatch):
    """#1708: on an HDI build with no spans offered, every netted ball of a
    0.5 mm field whose pad holds no via gets a keepout on In1 (F.Cu-In1
    microvia, 0.25 + 2 x 0.1 clearance); a ball holding its via is left."""
    from test_route_escape import _via, board
    hd = "JLCH06161HN1-1078"
    entry = route_auto.hdilib.load_stackups()[hd]
    monkeypatch.setattr(route_auto.hdilib, "board_build",
                        lambda bg, name=None: (hd, entry))
    pcb = board(tmp_path, pitch=0.5, pad=0.25, layers=6, name="h6")
    bg = geom.BoardGeom.from_file(pcb)
    balls = [p for p in bg.pads_of() if p.ref == "U1" and p.net]
    x, y = balls[0].center
    pcb = board(tmp_path, pitch=0.5, pad=0.25, layers=6, name="h6v",
                extra=_via(x, y, balls[0].net, "vip", size=0.25, drill=0.1))
    bg = geom.BoardGeom.from_file(pcb)
    dsn = tmp_path / "b.dsn"
    dsn.write_text(_DSN6)
    got = route_auto._dsn_hdi_sites(dsn, bg)
    assert got == {"balls": {"U1": len(balls) - 1},
                   "keepouts": len(balls) - 1}
    text = dsn.read_text()
    assert text.count('(circle In1.Cu 450.0 ') == len(balls) - 1
    assert "(circle F.Cu" not in text and "(circle In4.Cu" not in text
    assert f"{x * 1000:.1f} {-y * 1000:.1f}))" not in text


def test_hdi_sites_quiet_on_standard_coarse_or_offered_builds(tmp_path,
                                                             monkeypatch):
    """Quiet twins: a standard build, a 0.8 mm field and a build whose
    spans Freerouting is offered leave the DSN alone."""
    from test_route_escape import board
    dsn = tmp_path / "b.dsn"
    dsn.write_text(_DSN6)
    fine = geom.BoardGeom.from_file(
        board(tmp_path, pitch=0.5, pad=0.25, layers=6, name="f6"))
    assert route_auto._dsn_hdi_sites(dsn, fine) == {}
    hd = "JLCH06161HN1-1078"
    entry = route_auto.hdilib.load_stackups()[hd]
    monkeypatch.setattr(route_auto.hdilib, "board_build",
                        lambda bg, name=None: (hd, entry))
    coarse = geom.BoardGeom.from_file(
        board(tmp_path, pitch=0.8, pad=0.35, layers=6, name="c6"))
    assert route_auto._dsn_hdi_sites(dsn, coarse) == {}
    monkeypatch.setattr(route_auto, "OFFER_SPANS", True)
    assert route_auto._dsn_hdi_sites(dsn, fine) == {}
    assert dsn.read_text() == _DSN6


# ============================================================ pure: footprint copper keepouts

class _FakePad:
    def __init__(self, ref, layer, box):
        from shapely.geometry import box as _box
        self.ref, self._layer, self.poly = ref, layer, _box(*box)

    def on(self, layer):
        return layer == self._layer


def _fp_copper_bg(copper, pads):
    from types import SimpleNamespace
    return SimpleNamespace(fp_copper=copper,
                           pads_of=lambda **_: list(pads))


def test_dsn_fp_copper_walls_jumper_bridge_less_its_pads(tmp_path):
    """ulx3s RP1 (`*_Jumper_NC`): the bridge between the two pads becomes a
    keepout on its layer; the jumper's own pads are cut out of it so their
    nets still land, and copper on the other side's pads is left alone."""
    from shapely.geometry import box
    dsn = tmp_path / "b.dsn"
    dsn.write_text(_DSN_FPC, encoding="utf-8")
    pads = [_FakePad("RP1", "F.Cu", (0, 0, 1, 1)),
            _FakePad("RP1", "F.Cu", (2, 0, 3, 1)),
            _FakePad("U9", "F.Cu", (5, 5, 6, 6))]
    bg = _fp_copper_bg([{"ref": "RP1", "layer": "F.Cu", "nets": frozenset(),
                         "shape": box(0.5, 0.25, 2.5, 0.75)}], pads)
    facts = route_auto._dsn_fp_copper(dsn, bg)
    assert facts == {"refs": ["RP1"], "keepouts": 1}
    text = dsn.read_text(encoding="utf-8")
    m = __import__("re").search(
        r'\(keepout "aiee_fp_copper" \(polygon F\.Cu 0 ([^)]*)\)\)', text)
    nums = [float(v) for v in m.group(1).split()]
    xs = nums[0::2]
    assert min(xs) == pytest.approx(1000.0) and max(xs) == pytest.approx(2000.0)


def test_dsn_fp_copper_splits_ring_around_a_pad(tmp_path):
    """A copper ring round a pad (a guard ring graphic) has a hole the DSN
    polygon can't carry; it is split into hole-free halves so the keepout
    never covers the pad inside."""
    from shapely.geometry import Point, Polygon, box
    dsn = tmp_path / "b.dsn"
    dsn.write_text(_DSN_FPC, encoding="utf-8")
    ring = box(0, 0, 4, 4).difference(box(1, 1, 3, 3))
    bg = _fp_copper_bg([{"ref": "X1", "layer": "B.Cu", "nets": frozenset(),
                         "shape": ring}], [])
    facts = route_auto._dsn_fp_copper(dsn, bg)
    assert facts["keepouts"] == 2
    text = dsn.read_text(encoding="utf-8")
    for m in __import__("re").finditer(r"\(polygon B\.Cu 0 ([^)]*)\)", text):
        v = [float(t) / 1000 for t in m.group(1).split()]
        poly = Polygon(list(zip(v[0::2], [-y for y in v[1::2]])))
        assert not poly.contains(Point(2, 2))
        assert poly.area == pytest.approx(6.0, rel=0.01)


def test_dsn_fp_copper_quiet_without_graphics(tmp_path):
    """Quiet twin: a board with no footprint copper leaves the DSN alone."""
    dsn = tmp_path / "b.dsn"
    dsn.write_text(_DSN_FPC, encoding="utf-8")
    assert route_auto._dsn_fp_copper(dsn, _fp_copper_bg([], [])) == {}
    assert dsn.read_text(encoding="utf-8") == _DSN_FPC


_DSN_FPC = """(pcb "/x/b.dsn"
  (parser
    (string_quote ")
    (space_in_quoted_tokens on)
  )
  (resolution um 10)
  (unit um)
  (structure
    (layer F.Cu
      (type signal)
    )
    (layer B.Cu
      (type signal)
    )
    (rule
      (width 200)
      (clearance 127)
    )
  )
)
"""
