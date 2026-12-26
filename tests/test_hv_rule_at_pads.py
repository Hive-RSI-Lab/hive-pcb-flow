"""rules_gen names an HV clearance rule that a part's own pads break (#1641).

U1's 57 V pad sits 0.2 mm from its neighbour and the rule asks for 0.6, so DRC
fails however the board is routed. The live test holds the answer to KiCad's."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import env  # noqa: E402
import kc  # noqa: E402
import rules_gen  # noqa: E402

VOLTS = {"voltages": [{"net": "V48", "voltage": 57}]}
HV = "aiee_hv_57v_V48"


def _pads(*rows, extra="", side="F.Cu"):
    return "".join(
        f'\n    (pad "{n}" smd rect (at {x} 0) (size 0.5 1.0) '
        f'(layers "{side}") (net "{net}"){extra})' for n, x, net in rows)


def _part(ref, x, pads, more=""):
    return (f'\n  (footprint "t:{ref}" (layer "F.Cu") (at {x} 10)'
            f'\n    (property "Reference" "{ref}" (at 0 0 0)){more}'
            f'\n    (fp_rect (start -1 -1) (end 3 1) (stroke (width 0.05)) '
            f'(fill no) (layer "F.CrtYd")){pads})')


# U1: 0.2 mm between pads 1 and 2, 0.9 mm from 1 to 3; C1: a 1.0 mm gap
U1 = _pads(("1", 0, "V48"), ("2", 0.7, "EN"), ("3", 1.4, "GND"))
C1 = _part("C1", 25, _pads(("1", 0, "V48"), ("2", 1.5, "GND")))


def _run(tmp_path, *parts, cons=VOLTS, dru=None):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n'
        '  (general (thickness 1.6))\n'
        '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)\n'
        '    (31 "F.CrtYd" user))\n  (setup)\n'
        '  (net 0 "") (net 1 "V48") (net 2 "EN") (net 3 "GND")'
        + "".join(parts) +
        '\n  (gr_rect (start 0 0) (end 40 30) (stroke (width 0.1)) (fill no)\n'
        '    (layer "Edge.Cuts"))\n)\n', encoding="utf-8")
    if dru is not None:
        pcb.with_suffix(".kicad_dru").write_text(dru, encoding="utf-8")
    c, out = tmp_path / "constraints.json", tmp_path / "rules.json"
    c.write_text(json.dumps(cons), encoding="utf-8")
    rc = rules_gen.main(["--constraints", str(c), "--pcb", str(pcb),
                         "--out-dru", str(pcb.with_suffix(".kicad_dru")),
                         "--out", str(out)])
    assert rc == 0
    return json.loads(out.read_text("utf-8"))


def _rows(res):
    return [(r["ref"], r["rule"]) for r in res["hv_unmeetable_at_pads"]]


def test_a_parts_own_pads_closer_than_its_hv_rule_are_named(tmp_path):
    """Fault: the rule is written and nobody hears until DRC, after routing."""
    res = _run(tmp_path, _part("U1", 10, U1), C1)
    [row] = res["hv_unmeetable_at_pads"]
    assert row == {"ref": "U1", "rule": HV, "clearance_mm": 0.6, "gap_mm": 0.2,
                   "pair_count": 1, "pads": ["1", "2"], "nets": ["V48", "EN"]}
    [said] = [w for w in res["warnings"] if "DRC fails" in w]
    assert said.startswith("U1: ") and "0.6 mm" in said and "0.2 mm" in said \
        and "package_ratings" in said


def test_a_rating_the_pads_meet_ends_it(tmp_path):
    """Fault: a part rated in package_ratings is still named."""
    cons = {**VOLTS, "package_ratings": [{"ref": "U1", "clearance_mm": 0.15}]}
    assert _rows(_run(tmp_path, _part("U1", 10, U1), cons=cons)) == []


def test_another_parts_rating_does_not(tmp_path):
    """Fault: any package_ratings entry silences every part."""
    cons = {**VOLTS, "package_ratings": [{"ref": "C1", "clearance_mm": 0.15}]}
    assert _rows(_run(tmp_path, _part("U1", 10, U1), C1, cons=cons)) == [("U1", HV)]


def test_a_rating_wider_than_the_pads_is_named_itself(tmp_path):
    """Fault: an entry exists, so the ref counts as covered, and DRC fails."""
    cons = {**VOLTS, "package_ratings": [{"ref": "U1", "clearance_mm": 0.3}]}
    res = _run(tmp_path, _part("U1", 10, U1), cons=cons)
    assert ("U1", "aiee_pkg_rating_U1") in _rows(res)
    assert any("its package_ratings clearance_mm is larger" in w
               for w in res["warnings"])


def test_a_declared_low_pair_ends_it(tmp_path):
    """Fault: the pair's own rule comes later and lets the gap through, and
    the net-wide rule is quoted anyway."""
    cons = {**VOLTS, "voltage_pairs": [
        {"a": "V48", "b": "EN", "voltage": 5, "why": "EN rides on V48"}]}
    assert _rows(_run(tmp_path, _part("U1", 10, U1), cons=cons)) == []


HAND = ('(rule "u1_pins"\n\t(constraint clearance (min 0.15mm))\n'
        "\t(condition \"{}\"))\n")
WRITTEN = '(version 1)\n(rule "aiee_old"\n\t(constraint clearance (min 0.1mm)))\n'


@pytest.mark.parametrize("cond", [
    "A.memberOfFootprint('U1') && B.memberOfFootprint('U1')",
    "A.hasNetclass('HV')"])         # a term rules_gen can't judge: say nothing
def test_a_later_hand_rule_that_may_let_the_gap_through_ends_it(tmp_path, cond):
    """Fault: a rule the owner added by hand, kept last, is not read."""
    res = _run(tmp_path, _part("U1", 10, U1), dru=WRITTEN + HAND.format(cond))
    assert res["kept_rules"] == ["u1_pins"] and _rows(res) == []


def test_pads_kicad_does_not_hold_to_the_rule_are_left_out(tmp_path):
    """Fault: a net tie's joined pads, a pad with its own clearance, or pads
    on opposite sides are named, and DRC never flags them."""
    tie = _part("NT1", 5, U1, '\n    (net_tie_pad_groups "1, 2")')
    own = _part("U3", 15, _pads(("1", 0, "V48"), ("2", 0.7, "EN"),
                                extra=" (clearance 0.1)"))
    two = _part("J1", 30, _pads(("1", 0, "V48"))
                + _pads(("2", 0.7, "GND"), side="B.Cu"))
    assert _rows(_run(tmp_path, tie, own, two)) == []


def test_without_a_board_there_is_nothing_to_say():
    assert rules_gen.hv_unmeetable_at_pads(None, "(version 1)") == []


@pytest.mark.skipif(env.find_kicad_cli() is None, reason="needs kicad-cli")
def test_live_kicad_flags_the_same_pads(tmp_path):
    """Fault: rules_gen and KiCad disagree on which parts can't pass."""
    own = _part("U3", 30, _pads(("1", 0, "V48"), ("2", 0.7, "EN"),
                                extra=" (clearance 0.1)"))
    tie = _part("NT1", 5, U1, '\n    (net_tie_pad_groups "1, 2")')
    cons = {**VOLTS, "package_ratings": [{"ref": "U4", "clearance_mm": 0.15}]}
    res = _run(tmp_path, tie, _part("U1", 10, U1), _part("U4", 18, U1), C1,
               own, cons=cons)
    rep = kc.run_drc(env.find_kicad_cli(), tmp_path / "b.kicad_pcb")
    flagged = {tuple(v["refs"]) for v in rep["violations"]
               if v["check"] == "clearance" and "aiee_hv_" in v["msg"]}
    assert flagged == {("U1",)}
    assert _rows(res) == [("U1", HV)]
