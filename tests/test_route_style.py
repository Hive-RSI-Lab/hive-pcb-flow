"""check_route_style + the fixed review render set (competitive-research item 9).

The owner's routing rule (2026-10-08) - straight and 45-degree traces, no
needless arcs - scored from the .kicad_pcb: curves and off-angle segments are
ERRORS (waivable per net); jogs, chopped-up traces and odd widths are warnings
one at a time and errors in number (2026-12-21); rounded corners pass:

  - the golden blinky2 is clean (score 1.0), the frozen bb_adc fixture board
    scores exactly 4 off-angle segments + 2 jogs      -> test_frozen_*
  - each style is caught on its own synthetic board, and its look-alike that
    must NOT be caught sits on the same board         -> test_arc_*, test_angle_*,
                                                        test_jog_*, test_split_*,
                                                        test_fold_*,
                                                        test_square_*,
                                                        test_neck_*
  - rounded corners and tuning bumps pass, curves do not -> test_corner_*,
                                                        test_curve_*
  - a bend drawn as short chords is a corner, an off-angle line with rounded
    ends is not                                       -> test_bend_*
  - small features fail in number, per net and per board -> test_few_*,
                                                        test_board_*
  - verify_all runs it on the board alone; the off-angle errors fail it, a
    per-net waiver on every erroring net passes it  -> test_verify_all_*
  - render.py --views review is the fixed set top,bottom,iso -> test_review_*
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_route_style  # noqa: E402
import cluster_violations  # noqa: E402
import gate  # noqa: E402
import render  # noqa: E402
import verify_all  # noqa: E402

BLINKY = ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"
BB_ADC = ROOT / "tests" / "fixtures" / "bb_adc" / "bb-adc.kicad_pcb"


def _seg(a, b, w=0.25, uid="s"):
    return (f'\t(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {w})'
            f' (layer "B.Cu") (net "+5V") (uuid "{uid}"))\n')


def _board(tmp_path, extra: str) -> Path:
    """blinky2 plus `extra` copper, placed at x>=200 - far off its outline, so
    no pad or via of the golden touches the synthetic tracks."""
    text = BLINKY.read_text(encoding="utf-8").rstrip()
    assert text.endswith(")")
    out = tmp_path / "synth.kicad_pcb"
    out.write_text(text[:-1] + extra + ")\n", encoding="utf-8")
    return out


def _score(pcb: Path):
    payload, _ = check_route_style.run(["--pcb", str(pcb)])
    return payload


RF = {"rf": [{"net": "SIG", "z0": 50}]}      # makes SIG a fast net


def _fast(tmp_path, extra: str, cons: dict = RF):
    """_score with constraints, the synthetic copper on a net of its own, SIG
    (the golden has square corners on +5V): by default an rf net."""
    extra = extra.replace('"+5V"', '"SIG"')
    (tmp_path / "constraints.json").write_text(json.dumps(cons),
                                               encoding="utf-8")
    payload, _ = check_route_style.run([
        "--pcb", str(_board(tmp_path, extra)),
        "--constraints", str(tmp_path / "constraints.json")])
    return payload


def _hits(payload, style):
    return [it for v in payload["violations"] if v["style"] == style
            for it in v["items"]]


def test_frozen_golden_is_clean():
    p = _score(BLINKY)
    assert p["status"] == "pass"
    assert p["style"] == {"segments": 79, "arcs": 0, "corners": 0,
                          "off_angle": 0, "folds": 0, "squares": 0, "necks": 0,
                          "square_slow": 37, "necks_slow": 0,
                          "jogs": 0, "splits": 0, "width_steps": 0, "flagged": 0, "score": 1.0}


def test_frozen_bb_adc_scores_exactly():
    p = _score(BB_ADC)
    assert p["style"] == {"segments": 73, "arcs": 0, "corners": 0,
                          "off_angle": 4, "folds": 0, "squares": 0, "necks": 0,
                          "square_slow": 3, "necks_slow": 0,
                          "jogs": 2, "splits": 0, "width_steps": 0, "flagged": 6, "score": 0.918}
    assert {(v["style"], v["severity"]) for v in p["violations"]} == {
        ("angle", "error"), ("jog", "warning")}
    assert {v["kind"] for v in p["violations"]} == {"route_style"}
    assert sorted((v["net"], v["style"], len(v["items"]))
                  for v in p["violations"]) == [
        ("+3V3", "jog", 1), ("/AGND_SENSE", "angle", 1),
        ("/AIN_ADC", "angle", 2), ("/AIN_DIV", "angle", 1),
        ("VDD_ADC", "jog", 1)]
    assert all(it["uuid"] for v in p["violations"] for it in v["items"])


def test_arc_counted_straight_and_45_kept(tmp_path):
    arc = ('\t(arc (start 200 200) (mid 201.4645 200.6066) (end 202 202)'
           ' (width 0.25) (layer "B.Cu") (net "+5V") (uuid "arc1"))\n')
    p = _score(_board(tmp_path, arc + _seg((200, 210), (205, 210), uid="h")
                      + _seg((205, 210), (208, 213), uid="d45")))
    assert p["style"]["arcs"] == 1
    assert [it["uuid"] for it in _hits(p, "arc")] == ["arc1"]
    assert _hits(p, "angle") == [] and _hits(p, "jog") == []
    assert p["style"]["score"] == pytest.approx(1 - 1 / (79 + 2 + 1), abs=1e-3)


def test_angle_flagged_rounding_kept(tmp_path):
    # 30 degrees: off-angle. The 0.2 mm stub is 2.8 degrees off but its end
    # lands under 0.01 mm off the heading -> coordinate rounding, kept.
    p = _score(_board(tmp_path, _seg((200, 220), (208.66, 225), uid="a30")
                      + _seg((200, 230), (200.2, 230.0099), uid="round")))
    assert [it["uuid"] for it in _hits(p, "angle")] == ["a30"]
    assert p["style"]["off_angle"] == 1


def test_jog_flagged_real_sidestep_and_via_joint_kept(tmp_path):
    small = (_seg((200, 240), (205, 240), uid="j1")
             + _seg((205, 240), (205.1, 240.1), uid="j2")
             + _seg((205.1, 240.1), (210, 240.1), uid="j3"))
    wide = (_seg((200, 250), (205, 250), uid="w1")
            + _seg((205, 250), (206, 251), uid="w2")
            + _seg((206, 251), (211, 251), uid="w3"))
    at_via = (_seg((200, 260), (205, 260), uid="v1")
              + _seg((205, 260), (205.1, 260.1), uid="v2")
              + _seg((205.1, 260.1), (210, 260.1), uid="v3")
              + '\t(via (at 205 260) (size 0.6) (drill 0.3) (layers "F.Cu"'
                ' "B.Cu") (net "+5V") (uuid "via1"))\n')
    # a straight run split in two, the second stored end-to-start
    split = (_seg((200, 270), (205, 270), uid="c1")
             + _seg((207, 270), (205, 270), uid="c2")
             + _seg((207, 270), (210, 270), uid="c3"))
    p = _score(_board(tmp_path, small + wide + at_via + split))
    assert [it["uuid"] for it in _hits(p, "jog")] == ["j2"]
    assert p["style"]["jogs"] == 1
    # the run chopped in three is a finding of its own, at its two joints
    assert sorted(it["pos"] for it in _hits(p, "split")) == [
        [205.0, 270.0], [207.0, 270.0]]


def _arc(a, mid, b, w=0.25, uid="arc"):
    return (f'\t(arc (start {a[0]} {a[1]}) (mid {mid[0]} {mid[1]})'
            f' (end {b[0]} {b[1]}) (width {w}) (layer "B.Cu") (net "+5V")'
            f' (uuid "{uid}"))\n')


R2 = 2 ** -0.5


def _corner(x, y, r, uid="arc", **kw):
    """A quarter circle from (x, y), heading +x, to (x + r, y + r), heading
    +y, with a straight 5 mm trace tangent on both ends."""
    return (_seg((x - 5, y), (x, y), uid=uid + "in", **kw)
            + _arc((x, y), (x + r * R2, y + r * (1 - R2)), (x + r, y + r),
                   uid=uid, **kw)
            + _seg((x + r, y + r), (x + r, y + r + 5), uid=uid + "out", **kw))


def test_corner_rounded_passes(tmp_path):
    p = _score(_board(tmp_path, _corner(210, 200, 1.0)))
    assert p["status"] == "pass", p["violations"]
    assert (p["style"]["arcs"], p["style"]["corners"]) == (1, 1)


def test_curve_wide_kinked_loose_or_chained_flagged(tmp_path):
    wide = _corner(210, 200, 6.0, uid="wide")                 # r 6 > 2.5 mm
    kink = (_seg((205, 219), (210, 220), uid="kin")           # not tangent
            + _arc((210, 220), (210 + R2, 221 - R2), (211, 221), uid="kink")
            + _seg((211, 221), (211, 226), uid="kout"))
    loose = (_seg((205, 230), (210, 230), uid="lin")
             + _arc((210, 230), (210 + R2, 231 - R2), (211, 231), uid="loose"))
    # an S-wave of three half circles: the trace itself runs on curves
    wave = (_seg((205, 240), (205, 245), uid="win")
            + _arc((205, 245), (206, 246), (207, 245), uid="wave1")
            + _arc((207, 245), (208, 244), (209, 245), uid="wave2")
            + _arc((209, 245), (210, 246), (211, 245), uid="wave3")
            + _seg((211, 245), (211, 240), uid="wout"))
    p = _score(_board(tmp_path, wide + kink + loose + wave))
    assert sorted(it["uuid"] for it in _hits(p, "arc")) == [
        "kink", "loose", "wave1", "wave2", "wave3", "wide"]
    assert p["style"]["corners"] == 0
    assert {v["severity"] for v in p["violations"]
            if v["style"] == "arc"} == {"error"}


def test_corner_tuning_bumps_pass(tmp_path):
    # length matching: a square-cornered 45-degree bump (up, along, down to
    # the same line) and a rounded U
    bump = (_seg((200, 300), (205, 300), uid="b1")
            + _seg((205, 300), (205.24, 300.24), uid="b2")
            + _seg((205.24, 300.24), (206, 300.24), uid="b3")
            + _seg((206, 300.24), (206.24, 300), uid="b4")
            + _seg((206.24, 300), (211, 300), uid="b5"))
    # 0.24 is lower than its 0.25 mm track, so the same shape is two jogs;
    # on a 0.2 mm track it stands clear and is tuning
    p = _score(_board(tmp_path, bump))
    assert p["style"]["jogs"] == 2
    p = _score(_board(tmp_path, bump.replace("(width 0.25)", "(width 0.2)")))
    assert p["style"]["jogs"] == 0
    u = (_seg((200, 310), (200, 305), uid="u1")
         + _arc((200, 305), (201, 304), (202, 305), uid="u2")
         + _seg((202, 305), (202, 310), uid="u3"))
    p = _score(_board(tmp_path, u))
    assert (p["status"], p["style"]["corners"]) == ("pass", 1)


def _round(pts, r, uid, w=0.25):
    """A trace along `pts` with every corner rounded to radius r."""
    out, at = "", pts[0]
    for n, (p, c, q) in enumerate(zip(pts, pts[1:], pts[2:])):
        d1, d2 = math.dist(p, c), math.dist(c, q)
        u1 = ((c[0] - p[0]) / d1, (c[1] - p[1]) / d1)
        u2 = ((q[0] - c[0]) / d2, (q[1] - c[1]) / d2)
        turn = math.acos(u1[0] * u2[0] + u1[1] * u2[1])
        cut = r * math.tan(turn / 2)
        a = (c[0] - cut * u1[0], c[1] - cut * u1[1])
        b = (c[0] + cut * u2[0], c[1] + cut * u2[1])
        inward = (u2[0] - u1[0], u2[1] - u1[1])
        off = (r / math.cos(turn / 2) - r) / math.hypot(*inward)
        mid = (c[0] + off * inward[0], c[1] + off * inward[1])
        a, b, mid = (tuple(round(v, 6) for v in p) for p in (a, b, mid))
        if math.dist(at, a) > 1e-4:
            out += _seg(at, a, w, f"{uid}s{n}")
        out += _arc(a, mid, b, w, f"{uid}a{n}")
        at = b
    return out + _seg(at, pts[-1], w, f"{uid}end")


def test_jog_with_rounded_corners_is_still_a_jog(tmp_path):
    def step(y, side):
        return [(200, y), (205, y), (205 + side, y + side), (212, y + side)]

    small = _round(step(200, 0.2), 0.1, "small")
    # the two arcs meet with no straight between them
    r = 0.2 / (2 * (1 - math.cos(math.pi / 4)))
    touching = _round(step(210, 0.2), r, "touch")
    p = _score(_board(tmp_path, small + touching))
    assert sorted(it["msg"] for it in _hits(p, "jog")) == [
        "sidestep 0.200 mm"] * 2
    assert _hits(p, "arc") == [] and _hits(p, "split") == []
    # a sidestep that clears something, and a rounded tuning bump, are not
    real = _round(step(220, 1.0), 0.3, "real")
    bump = _round([(200, 230), (205, 230), (205.6, 230.6), (207, 230.6),
                   (207.6, 230), (212, 230)], 0.2, "bump")
    low = _round([(200, 240), (205, 240), (205.24, 240.24), (207, 240.24),
                  (207.24, 240), (212, 240)], 0.1, "low", w=0.2)
    p = _score(_board(tmp_path, real + bump + low))
    assert p["status"] == "pass" and not p["violations"], p["violations"]


def test_corner_ending_on_a_via_passes_whatever_else_leaves_it(tmp_path):
    copper = (_seg((205, 200), (210, 200), uid="in")
              + _arc((210, 200), (210 + R2, 201 - R2), (211, 201), uid="on_via")
              + _seg((211, 201), (215, 201), uid="away"))
    via = ('\t(via (at 211 201) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
           ' (net "+5V") (uuid "v"))\n')
    assert [it["uuid"] for it in _hits(_score(_board(tmp_path, copper)),
                                       "arc")] == ["on_via"]
    assert _hits(_score(_board(tmp_path, copper + via)), "arc") == []


def test_corner_radius_at_the_limit_passes(tmp_path):
    # ten widths, read back from points a board file rounds to a nanometre
    turn = math.radians(10)
    at = (round(210 + 3 * math.sin(turn), 6),
          round(200 + 3 * (1 - math.cos(turn)), 6))
    mid = (round(210 + 3 * math.sin(turn / 2), 6),
           round(200 + 3 * (1 - math.cos(turn / 2)), 6))
    end = (at[0] + 5 * math.cos(turn), at[1] + 5 * math.sin(turn))
    p = _score(_board(tmp_path, _seg((205, 200), (210, 200), 0.3, "in")
                      + _arc((210, 200), mid, at, 0.3, "limit")
                      + _seg(at, end, 0.3, "out")))
    assert _hits(p, "arc") == []


def _fold(x, y, uid, w=0.2):
    """Two 2 mm pieces meeting at 45 degrees at (x, y), both going left: the
    bend a trace makes when it leaves a pad and runs back past it."""
    return (_seg((x - 2, y - 2), (x, y), w, uid + "1")
            + _seg((x, y), (x - 3, y), w, uid + "2"))


def _via(x, y, uid, net="+5V"):
    return (f'\t(via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
            f' (net "{net}") (uuid "{uid}"))\n')


def test_fold_is_an_error_at_one(tmp_path):
    p = _score(_board(tmp_path, _fold(205, 300, "f")))
    v, = [v for v in p["violations"] if v["style"] == "fold"]
    assert (v["severity"], v["kind"], v["net"]) == ("error", "route_style", "+5V")
    assert v["items"] == [{"msg": "turns back at 45 deg", "pos": [205.0, 300.0],
                           "uuid": "f1"}]
    assert p["style"]["folds"] == 1 and p["status"] == "violations"


def test_fold_sharper_and_near_square_are_caught(tmp_path):
    # 30 degrees, and 80 degrees; both are off-angle pieces as well
    def leg(x, y, deg, uid):
        t = math.radians(deg)
        return _seg((x, y), (round(x + 3 * math.cos(t), 4),
                             round(y + 3 * math.sin(t), 4)), 0.2, uid)
    p = _score(_board(tmp_path, leg(205, 310, 0, "a") + leg(205, 310, 30, "b")
                      + leg(215, 310, 0, "c") + leg(215, 310, 80, "d")))
    assert [(it["pos"], it["msg"]) for it in _hits(p, "fold")] == [
        ([205.0, 310.0], "turns back at 30 deg"),
        ([215.0, 310.0], "turns back at 80 deg")]


def test_fold_look_alikes_pass(tmp_path):
    square = (_seg((200, 320), (205, 320), uid="q1")
              + _seg((205, 320), (205, 325), uid="q2"))
    obtuse = (_seg((210, 320), (215, 320), uid="o1")
              + _seg((215, 320), (218, 323), uid="o2"))
    # a 45-degree branch off a trace that runs straight on
    branch = (_seg((220, 320), (225, 320), uid="b1")
              + _seg((225, 320), (230, 320), uid="b2")
              + _seg((225, 320), (228, 323), uid="b3"))
    # two traces that fan out of one via
    fan = _fold(240, 320, "v") + _via(240, 320, "via1")
    # the second piece never gets out from under the first
    stub = (_seg((245, 320), (250, 320), 0.5, "s1")
            + _seg((250, 320), (249.8, 320.2), 0.5, "s2"))
    p = _score(_board(tmp_path, square + obtuse + branch + fan + stub))
    assert _hits(p, "fold") == [] and p["style"]["folds"] == 0


def _walk(p, moves, uid, w=0.25):
    """Straight segments from p, one per (heading in degrees, length)."""
    out = []
    for n, (deg, length) in enumerate(moves):
        q = (round(p[0] + length * math.cos(math.radians(deg)), 6),
             round(p[1] + length * math.sin(math.radians(deg)), 6))
        out.append(_seg(p, q, w=w, uid=f"{uid}{n}"))
        p = q
    return "".join(out)


def _chords(*degs, length=0.1):
    return [(d, length) for d in degs]


def test_bend_drawn_as_chords_passes(tmp_path):
    quarter = _chords(7.5, 22.5, 37.5, 52.5, 67.5, 82.5)
    # an S: the two middle chords run on in one heading
    s_bend = _chords(4.5, 13.5, 22.5, 31.5, 40.5, 40.5, 31.5, 22.5, 13.5, 4.5,
                     length=0.064)
    p = _score(_board(tmp_path, _walk(
        (200, 200), [(0, 4), *quarter, (90, 4)], "q")
        + _walk((200, 220), [(0, 4), *s_bend, (0, 4)], "s", w=0.1)))
    assert _hits(p, "angle") == []


def test_bend_look_alikes_flagged(tmp_path):
    # a long line at 30 degrees whose ends are rounded, the same line cut in
    # two, a bend that weaves, and one that stops in the open
    p = _score(_board(tmp_path, _walk(
        (200, 200), [(0, 4), *_chords(10, 20), (30, 8), *_chords(20, 10),
                     (0, 4)], "long")
        + _walk((200, 220), [(0, 4), *_chords(10, 20), (30, 4), (30, 4),
                             *_chords(20, 10), (0, 4)], "cut")
        + _walk((200, 240), [(0, 4), *_chords(10, 20, 10, 20, 10, 20, 10),
                             (0, 4)], "weave")
        + _walk((200, 260), [(0, 4), *_chords(10, 20, 30)], "open")))
    hit = {it["uuid"] for it in _hits(p, "angle")}
    assert {"long3", "cut3", "cut4", "weave2", "open3"} <= hit


def test_bend_inside_a_via_not_judged(tmp_path):
    via = ('\t(via (at 200 {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
           ' (net "+5V") (uuid "via{y}"))\n')
    p = _score(_board(tmp_path, via.format(y=200) + via.format(y=210)
                      + _walk((200, 200), [(30, 0.2)], "in")
                      + _walk((200, 210), [(30, 2)], "out")))
    assert [it["uuid"] for it in _hits(p, "angle")] == ["out0"]


def test_corners_that_touch_pass(tmp_path):
    # 90 left, then 90 right, then 90 left with no straight between; and one
    # 135 degree corner cut into three arcs round one centre
    def turn(p, start, sweep, r, uid):
        """An arc from p on heading `start`, and where it ends."""
        side = 1 if sweep > 0 else -1
        cx = p[0] - side * r * math.sin(math.radians(start))
        cy = p[1] + side * r * math.cos(math.radians(start))
        at = [(round(cx + side * r * math.sin(math.radians(start + d)), 6),
               round(cy - side * r * math.cos(math.radians(start + d)), 6))
              for d in (sweep / 2, sweep)]
        return _arc(p, at[0], at[1], uid=uid), at[1]

    def chain(p, h, sweeps, uid, r=0.6):
        out = _walk(p, [(h, 3)], uid + "a")
        p = (p[0] + 3, p[1])
        for n, s in enumerate(sweeps):
            text, p = turn(p, h, s, r, f"{uid}{n}")
            out, h = out + text, h + s
        return out + _walk(p, [(h, 3)], uid + "b")

    p = _score(_board(tmp_path, chain((200, 200), 0, (90, -90, 90), "z")
                      + chain((220, 200), 0, (45, 45, 45), "one")))
    assert _hits(p, "arc") == []
    p = _score(_board(tmp_path, chain((200, 200), 0, (180, -180, 180), "w")))
    assert _hits(p, "arc")


SQUARE_0, NECK_0 = 37, 0      # what the golden has on its slow nets


def _square(x, y, uid, w=0.25, leg=5):
    return (_seg((x - 5, y), (x, y), w, uid + "1")
            + _seg((x, y), (x, y + leg), w, uid + "2"))


def _neck(x, y, uid, narrow=0.11, wide=0.39):
    """A trace that runs straight on from `narrow` to `wide` at (x, y)."""
    return (_seg((x - 5, y), (x, y), narrow, uid + "1")
            + _seg((x, y), (x + 5, y), wide, uid + "2"))


def test_square_corner_on_a_fast_net_is_an_error_at_one(tmp_path):
    p = _fast(tmp_path, _square(205, 300, "q", leg=3))
    v, = p["violations"]
    assert (v["style"], v["severity"], v["kind"], v["net"]) == (
        "square", "error", "route_style", "SIG")
    assert v["items"] == [{"msg": "turns 90 deg in one step",
                           "pos": [205.0, 300.0], "uuid": "q2"}]
    assert (p["style"]["squares"], p["style"]["square_slow"]) == (1, SQUARE_0)
    assert p["status"] == "violations"


def test_square_look_alikes_pass(tmp_path):
    chamfer = (_seg((200, 300), (205, 300), uid="c1")
               + _seg((205, 300), (206, 301), uid="c2")
               + _seg((206, 301), (206, 306), uid="c3"))
    tee = (_square(215, 310, "t") + _seg((215, 310), (220, 310), uid="t3"))
    at_via = _square(225, 320, "v") + _via(225, 320, "via1")
    # a leg shorter than the track is wide never leaves the corner
    stub = _square(235, 330, "s", w=0.5, leg=0.3)
    # the net's own via sits in the corner
    filled = _square(245, 340, "f") + _via(244.7, 340.3, "via2")
    p = _fast(tmp_path, chamfer + _corner(205, 350, 1.0) + tee + at_via
              + stub + filled)
    assert _hits(p, "square") == [] and p["style"]["squares"] == 0


def test_neck_on_a_fast_net_is_an_error_at_one(tmp_path):
    # straight on, bent by 45, and drawn wide end first
    bent = (_seg((200, 310), (205, 310), 0.39, "b1")
            + _seg((205, 310), (208, 313), 0.11, "b2"))
    p = _fast(tmp_path, _neck(205, 300, "n") + bent)
    v, = p["violations"]
    assert (v["style"], v["severity"], v["net"]) == ("neck", "error", "SIG")
    assert [(it["msg"], it["pos"], it["uuid"]) for it in v["items"]] == [
        ("0.11 into 0.39 mm", [205.0, 300.0], "n1"),
        ("0.11 into 0.39 mm", [205.0, 310.0], "b2")]
    assert (p["style"]["necks"], p["style"]["necks_slow"]) == (2, NECK_0)


def test_neck_look_alikes_pass(tmp_path):
    # a teardrop zone and a plain pour of the net both fill the shoulders
    def taper(x, y, uid, attr):
        pts = (f"(xy {x - 0.8} {y - 0.05}) (xy {x} {y - 0.19})"
               f" (xy {x} {y + 0.19}) (xy {x - 0.8} {y + 0.05})")
        return (f'\t(zone (net "+5V") (layer "B.Cu") (uuid "{uid}") {attr}'
                f' (connect_pads yes (clearance 0)) (min_thickness 0.03)'
                f' (fill yes) (polygon (pts {pts}))'
                f' (filled_polygon (layer "B.Cu") (pts {pts})))\n')
    p = _fast(tmp_path, _neck(205, 300, "ok", 0.2, 0.28)         # ratio 1.4
              + _neck(205, 310, "v") + _via(205, 310, "via1")
              + _neck(205, 320, "d")
              + taper(205, 320, "z1", "(attr (teardrop (type track_end)))")
              + _neck(205, 330, "p") + taper(205, 330, "z2", ""))
    assert _hits(p, "neck") == [] and p["style"]["necks"] == 0


def test_square_and_neck_only_counted_on_a_slow_net(tmp_path):
    shapes = _square(205, 300, "q") + _neck(205, 310, "n")
    p = _score(_board(tmp_path, shapes))
    assert p["status"] == "pass" and not p["violations"]
    assert (p["style"]["square_slow"], p["style"]["necks_slow"]) == (
        SQUARE_0 + 1, NECK_0 + 1)
    assert (p["style"]["squares"], p["style"]["necks"],
            p["style"]["flagged"]) == (0, 0, 0)


@pytest.mark.parametrize("cons, squares", [
    ({"diff_pairs": [{"p": "SIG", "n": "SIG_N"}]}, 1),
    ({"diff_pairs": [{"p": "SIG", "n": "SIG_N", "kind": "sense"}]}, 0),
    ({"high_speed": [{"net": "SIG", "impedance_ohm": 50}]}, 1),
    ({"high_speed": [{"net": "SIG"}]}, 0),
    ({"diff_pairs": [], "rf": []}, 0)])
def test_square_judged_on_the_nets_the_constraints_call_fast(
        tmp_path, cons, squares):
    p = _fast(tmp_path, _square(205, 300, "q"), cons)
    assert (p["style"]["squares"], p["style"]["square_slow"]) == (
        squares, SQUARE_0 + 1 - squares)


def test_square_found_on_a_pair_known_by_name_unless_poured(tmp_path):
    pair = "".join(_square(205, 300 + 10 * i, n).replace("+5V", n)
                   for i, n in enumerate(("USB_DP", "USB_DM")))
    p = _score(_board(tmp_path, pair))
    assert [(v["style"], v["net"]) for v in p["violations"]] == [
        ("square", "USB_DM"), ("square", "USB_DP")]
    # a poured pair is a power output, not a signal
    pour = ('\t(zone (net "USB_DP") (layer "B.Cu") (uuid "z") (fill yes)'
            ' (polygon (pts (xy 250 250) (xy 260 250) (xy 260 260))))\n')
    p = _score(_board(tmp_path, pair + pour))
    assert p["violations"] == [] and p["style"]["square_slow"] == SQUARE_0 + 2


@pytest.mark.parametrize("pair, fast", [
    (("/USB_DP", "/USB_DM"), True), (("USB_D+", "USB_D-"), True),
    (("D+", "D-"), True), (("/mcu/D_P", "/mcu/D_N"), True),
    (("/ethernet/ETH_RXP", "/ethernet/ETH_RXN"), True),
    (("PCIE_TX0_P", "PCIE_TX0_N"), True), (("PERP", "PERN"), True),
    (("REFCLK_P", "REFCLK_N"), True), (("CK_P", "CK_N"), True),
    (("/dac/OPL_P", "/dac/OPL_N"), False), (("/dac/DACL_P", "/dac/DACL_N"), False),
    (("/linein/ADC_LP", "/linein/ADC_LN"), False), (("/EAR_P", "/EAR_N"), False),
    (("/AMP_R_INP", "/AMP_R_INN"), False), (("/OUT_L_P", "/OUT_L_N"), False),
    (("/amp_b/B_SPK_L+", "/amp_b/B_SPK_L-"), False),
    (("/usb/HP_P", "/usb/HP_N"), False)])       # the sheet's name says nothing
def test_a_pair_found_by_name_is_fast_only_if_the_name_says_so(pair, fast):
    class Board:
        nets = {i: n for i, n in enumerate(pair, 1)}
        zones_of = staticmethod(lambda: [])
    found = {"p": pair[0], "n": pair[1]}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("check_diffpair.resolve_pairs", lambda bg, cons: [found])
        assert check_route_style.fast_nets(Board, {}) == (set(pair) if fast else set())
        # listed in the constraints, the name does not matter
        assert check_route_style.fast_nets(Board, {"diff_pairs": [found]}) == set(pair)


def test_verify_all_hands_it_the_constraints():
    spec, = [c for c in verify_all.BUILTIN_CHECKS
             if c["name"] == "check_route_style"]
    assert spec["args"]({"constraints": "c.json"}) == ["--constraints", "c.json"]
    assert spec["args"]({}) == []


def test_fold_filled_by_other_copper_of_the_net_passes(tmp_path):
    zone = ('\t(zone (net "{net}") (layer "B.Cu") (uuid "{uid}")\n'
            '\t\t(connect_pads yes (clearance 0.2)) (min_thickness 0.2)\n'
            '\t\t(fill yes)\n'
            '\t\t(polygon (pts (xy {x0} 325) (xy {x1} 325) (xy {x1} 332)'
            ' (xy {x0} 332)))\n'
            '\t\t(filled_polygon (layer "B.Cu") (pts (xy {x0} 325)'
            ' (xy {x1} 325) (xy {x1} 332) (xy {x0} 332))))\n')
    own = _fold(205, 330, "p") + zone.format(net="+5V", uid="z1", x0=200, x1=207)
    by_track = _fold(215, 330, "t") + _seg((214.7, 329.7), (212, 329.7), 0.6, "t3")
    by_via = _fold(225, 330, "h") + _via(224.5, 329.8, "via2")
    p = _score(_board(tmp_path, own + by_track + by_via))
    assert _hits(p, "fold") == []
    # the same pour on another net fills nothing: the notch is still there
    p = _score(_board(tmp_path, _fold(205, 330, "p") + zone.format(
        net="GND", uid="z2", x0=200, x1=207)))
    assert [it["uuid"] for it in _hits(p, "fold")] == ["p1"]


def test_fold_rounded_corners_and_bumps_pass(tmp_path):
    p = _score(_board(tmp_path, _corner(205, 340, 1.0)
                      + _seg((220, 340), (222, 340), uid="m1")
                      + _seg((222, 340), (222, 341), uid="m2")
                      + _seg((222, 341), (223, 341), uid="m3")
                      + _seg((223, 341), (223, 340), uid="m4")
                      + _seg((223, 340), (225, 340), uid="m5")))
    assert _hits(p, "fold") == []


def _stairs(n, y, x=200.0, w=0.25, net="+5V"):
    """A trace with n 0.1 mm sidesteps, all the same way."""
    out = ""
    for i in range(n):
        out += (_seg((x, y), (x + 2, y), w, f"{net}{y}r{i}")
                + _seg((x + 2, y), (x + 2.1, y + 0.1), w, f"{net}{y}j{i}"))
        x, y = round(x + 2.1, 4), round(y + 0.1, 4)
    out += _seg((x, y), (x + 2, y), w, f"{net}{y}end")
    return out.replace('"+5V"', f'"{net}"')


def test_few_jogs_warn_and_more_fail(tmp_path):
    p = _score(_board(tmp_path, _stairs(2, 200)))
    assert [(v["style"], v["severity"]) for v in p["violations"]] == [
        ("jog", "warning")]
    p = _score(_board(tmp_path, _stairs(3, 200)))
    assert [(v["style"], v["severity"]) for v in p["violations"]] == [
        ("jog", "error")]


@pytest.mark.parametrize("layer", ["In1.Cu", "In2.Cu"])
def test_an_inner_layer_is_scored_like_an_outer_one(tmp_path, layer):
    """A jog and a square corner on a fast net, buried."""
    pcb = _board(tmp_path, (
        _seg((200, 240), (205, 240), uid="j1") + _seg((205, 240), (205.1, 240.1), uid="j2")
        + _seg((205.1, 240.1), (210, 240.1), uid="j3") + _square(200, 300, "q")
    ).replace('"B.Cu"', f'"{layer}"').replace('"+5V"', '"SIG"'))
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        '(0 "F.Cu" signal)', '(0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)'),
        encoding="utf-8")
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps(RF), encoding="utf-8")
    payload, _ = check_route_style.run(["--pcb", str(pcb), "--constraints", str(cons)])
    got = {v["style"]: v["layer"] for v in payload["violations"]}
    assert got["jog"] == layer and got["square"] == layer


def test_split_and_width_remnant_flagged_neckdown_kept(tmp_path):
    rem = (_seg((200, 200), (205, 200), 0.2, "r1")
           + _seg((205, 200), (210, 200), 0.201, "r2"))
    neck = (_seg((200, 205), (205, 205), 0.5, "n1")
            + _seg((205, 205), (210, 205), 0.25, "n2"))
    bend = (_seg((200, 210), (205, 210), uid="b1")
            + _seg((205, 210), (208, 213), uid="b2"))
    tee = (_seg((200, 220), (205, 220), uid="t1")
           + _seg((205, 220), (210, 220), uid="t2")
           + _seg((205, 220), (205, 225), uid="t3"))
    p = _score(_board(tmp_path, rem + neck + bend + tee))
    assert (p["style"]["width_steps"], p["style"]["splits"]) == (1, 0)
    assert _hits(p, "width")[0]["pos"] == [205.0, 200.0]


def test_board_fails_on_a_few_everywhere(tmp_path):
    # two jogs a net never pass FEW, but six such nets are the same board
    nets = "".join(_stairs(2, 200 + 5 * i, net=f"N{i}") for i in range(6))
    p = _score(_board(tmp_path, nets))
    err = [v for v in p["violations"] if v["severity"] == "error"]
    assert [v["style"] for v in err] == ["board"]
    assert "12 needless" in err[0]["msg"] and err[0]["net"] is None


def test_verify_all_fails_it_on_off_angle_until_waived_per_net(tmp_path):
    summary, _ = verify_all.run(["--pcb", str(BB_ADC),
                                 "--reports-dir", str(tmp_path / "rep")])
    entry = summary["checks"]["check_route_style"]
    assert entry["status"] == "violations"
    mine = [v for v in summary["violations"]
            if v["source"] == "check_route_style"]
    assert len(mine) == 5
    assert sorted((v["style"], v["severity"]) for v in mine) == [
        ("angle", "error")] * 3 + [("jog", "warning")] * 2
    assert "check_route_style" in summary["coverage"]["failed"]
    assert cluster_violations.FIXER_HINTS["route_style"] == "router"

    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    res = gate.evaluate("verify", g, summary, waivers=[])
    assert sorted(v["net"] for v in res["failing"]
                  if v["source"] == "check_route_style") == [
        "/AGND_SENSE", "/AIN_ADC", "/AIN_DIV"]
    # one waiver per net that needs its geometry clears exactly that net
    waivers = [{"check": "check_route_style", "kind": "route_style",
                "net": n, "reason": "analog sense geometry is intent",
                "approved": "test 2026-10-08"}
               for n in ("/AGND_SENSE", "/AIN_ADC")]
    res = gate.evaluate("verify", g, summary, waivers=waivers)
    left = [v for v in res["failing"] if v["source"] == "check_route_style"]
    assert [v["net"] for v in left] == ["/AIN_DIV"]
    assert res["status"] == "fail"
    waivers.append({**waivers[0], "net": "/AIN_DIV"})
    res = gate.evaluate("verify", g, summary, waivers=waivers)
    assert not [v for v in res["failing"]
                if v["source"] == "check_route_style"]
    assert res["waived_count"] == 3
    assert "check_route_style" not in res["coverage"]["failed"]
    assert "check_route_style" in res["coverage"]["waived"]


def test_verify_all_clean_board_passes_it(tmp_path):
    summary, _ = verify_all.run(["--pcb", str(BLINKY),
                                 "--reports-dir", str(tmp_path / "rep")])
    assert summary["checks"]["check_route_style"]["status"] == "pass"


def test_review_view_set_is_fixed():
    assert render.parse_views("review") == ["top", "bottom", "iso"]
    assert render.parse_views("review,top,left") == ["top", "bottom", "iso",
                                                     "left"]
    assert render.parse_views("top") == ["top"]
    with pytest.raises(ValueError):
        render.parse_views("reviews")
