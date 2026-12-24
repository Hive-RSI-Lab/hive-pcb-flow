"""check_rail_budget: a load's supply pin against its minimum after the
source's low limit, the copper and the series parts (#1118)."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_rail_budget as crb  # noqa: E402

GOLD = REPO / "tests" / "golden"
USBBUCK4 = GOLD / "usbbuck4" / "usbbuck4.kicad_pcb"
MUTANT = GOLD / "mutants" / "rail-bead-short" / "usbbuck4.kicad_pcb"
BLINKY2 = GOLD / "blinky2" / "blinky2.kicad_pcb"


def _mutation():
    spec = importlib.util.spec_from_file_location(
        "rail_bead_short", GOLD / "mutations" / "rail_bead_short.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cons(budget):
    return {"rail_budget": budget}


def _kinds(viols):
    return sorted((v["kind"], v["severity"]) for v in viols)


def test_the_bead_with_no_margin_is_short():
    m = _mutation()
    viols, seen, nj = crb.check(MUTANT, m.constraints())
    shorts = [v for v in viols if v["kind"] == "rail_budget_short"]
    assert len(shorts) == 1, viols
    v = shorts[0]
    assert v["severity"] == "error" and v["load"] == "U1"
    assert -60 < v["margin_mv"] < -40          # 0.4 A x 0.7 ohm on 3.234 V
    assert set(v["refs"]) == {"FB98", "U1", "U2"}
    assert not nj


def test_the_golden_with_the_same_budget_is_quiet():
    m = _mutation()
    budget = copy.deepcopy(m.BUDGET)
    budget["series"].pop("FB98", None)         # no FB98 on the golden
    viols, seen, nj = crb.check(USBBUCK4, _cons(budget))
    assert viols == [], viols
    assert seen["loads"]


def test_a_bead_with_no_dcr_is_a_warning_not_a_pass():
    m = _mutation()
    budget = copy.deepcopy(m.BUDGET)
    budget["series"].pop("FB98")
    viols, _, _ = crb.check(MUTANT, _cons(budget))
    assert _kinds(viols) == [("rail_budget_unknown", "warning")], viols
    assert "FB98" in json.dumps(viols[0])


# ---- a regulator that senses its output away from its own pad --------------

def _sensed(sense, **load):
    budget = copy.deepcopy(_mutation().BUDGET)
    if sense:
        budget["sources"]["U2"]["sense"] = sense
    budget["loads"]["U1"].update(load)
    viols, seen, nj = crb.check(MUTANT, _cons(budget))
    [rec] = seen["budgets"]
    return viols, rec, nj


def test_sensing_after_the_bead_takes_the_bead_out():
    viols, rec, nj = _sensed("C1")
    assert viols == [] and nj == [] and rec["status"] == "ok"
    assert rec["path"] == ["U2", "C1", "U1"]
    assert not any("FB98" in s["what"] and "ohm" in s["what"]
                   for s in rec["steps"])


def test_the_copper_beyond_the_sense_point_still_counts():
    # held at the bead's far pad the load loses the whole net's copper, held
    # at C1 on the way only the rest, held at the load nothing
    at_bead, on_way, at_load = (_sensed(s)[1]["drop_mv"]
                                for s in ("FB98", "C1", "U1"))
    assert at_bead > 1.5 and 0.1 < on_way < at_bead - 1.0
    assert abs(at_load) < 1e-6


def test_a_sense_point_far_from_the_load_is_short():
    # a minimum between the two answers: only the far sense point fails
    vmin = 3.234 - 0.001
    viols, _, _ = _sensed("FB98", vmin_v=vmin)
    assert _kinds(viols) == [("rail_budget_short", "error")], viols
    viols, _, _ = _sensed("U1", vmin_v=vmin)
    assert viols == [], viols


def _on_rails(rails, **beside):
    budget = copy.deepcopy(_mutation().BUDGET)
    old = budget["loads"]["U1"]
    budget["loads"]["U1"] = {"rails": rails(old), **beside}
    return crb.check(MUTANT, _cons(budget)), old


def _rail_of_u1():
    [rec] = crb.check(MUTANT, _mutation().constraints())[1]["budgets"]
    return rec["net"]


def test_a_load_given_by_rail_is_judged_like_a_load_given_whole():
    net = _rail_of_u1()
    (viols, seen, nj), _ = _on_rails(lambda old: {net: old})
    assert _kinds(viols) == [("rail_budget_short", "error")] and not nj
    # a term beside `rails` holds for each rail that does not say otherwise
    (viols, seen, nj), old = _on_rails(
        lambda old: {net: {"vmin_v": 2.9}}, current_a=0.4, vmin_v=3.0)
    [rec] = seen["budgets"]
    assert viols == [] and rec["vmin_v"] == 2.9
    assert any("400 mA" in s["what"] for s in rec["steps"]), rec["steps"]


def test_a_rail_not_listed_is_no_load_and_a_wrong_name_is_said():
    (viols, seen, nj), old = _on_rails(lambda old: {"0V85": old}, **{
        "vmin_v": 3.3})
    assert viols == [] and seen["loads"] == 0
    assert any("U1" in n and "0V85" in n for n in nj), nj


def test_a_sense_part_off_the_rail_is_said_and_not_believed():
    viols, rec, nj = _sensed("R1")
    assert _kinds(viols) == [("rail_budget_short", "error")], viols
    assert any("'R1'" in n and "not on" in n for n in nj), nj


BLINKY_BUDGET = {"sources": {"U2": {"pins": "2"}},
                 "loads": {"U1": {"vmin_v": 3.25, "current_a": 0.05}}}


def test_an_ams1117_at_its_low_limit_misses_a_3v25_load():
    viols, _, nj = crb.check(BLINKY2, _cons(BLINKY_BUDGET))
    shorts = [v for v in viols if v["kind"] == "rail_budget_short"]
    assert len(shorts) == 1, viols
    assert shorts[0]["load"] == "U1" and -55 < shorts[0]["margin_mv"] < -45


def test_an_unverified_source_row_gives_not_judged_only():
    table = crb.load_table()
    for row in table["sources"]:
        if row["mpn"] == "AMS1117-3.3":
            row["verified"] = False
    viols, _, nj = crb.check(BLINKY2, _cons(BLINKY_BUDGET), table)
    assert viols == [], viols
    assert nj and any("unverified" in n for n in nj)


def test_nothing_to_judge_without_a_budget(tmp_path):
    out = tmp_path / "r.json"
    rc = crb.main(["--pcb", str(BLINKY2), "--out", str(out)])
    assert rc == 0
    rep = json.loads(out.read_text())
    assert rep.get("nothing_to_judge"), rep


def test_a_source_on_a_board_without_pin_names_says_so():
    # 620 of 634 project boards carry no pad pin names; the note must say
    # why the output pin is unknown and how to give it
    budget = {"loads": BLINKY_BUDGET["loads"]}
    viols, _, nj = crb.check(BLINKY2, _cons(budget))
    assert viols == [], viols
    assert any("U2" in n and "no pin names" in n
               and "rail_budget.sources.U2.pins" in n for n in nj), nj


# ---- an unrouted rail is not a fault: not_judged, reason rail_unrouted ------

def _unrouted_blinky(tmp_path, net='"+3V3"'):
    """blinky2 with every segment and via of `net` taken out."""
    out, blk = [], None
    for line in BLINKY2.read_text(encoding="utf-8").splitlines(keepends=True):
        if blk is None and line.startswith(("\t(segment", "\t(via")):
            blk = [line]
            continue
        if blk is not None:
            blk.append(line)
            if line.startswith("\t)"):
                if not any(f"(net {net})" in b for b in blk):
                    out += blk
                blk = None
            continue
        out.append(line)
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text("".join(out), encoding="utf-8")
    return pcb


OK_BUDGET = {"sources": {"U2": {"pins": "2"}},
             "loads": {"U1": {"vmin_v": 3.0, "current_a": 0.05}}}


def test_an_unrouted_rail_is_not_judged_not_a_warning(tmp_path):
    # planted: the rail's copper taken out, positive margin -> no finding
    viols, seen, nj = crb.check(_unrouted_blinky(tmp_path), _cons(OK_BUDGET))
    assert viols == [], viols
    assert any(n.startswith("rail_unrouted: U1") for n in nj), nj
    [rec] = [b for b in seen["budgets"] if b["load"] == "U1"]
    assert rec["status"] == "not_judged" and rec["reason"] == "rail_unrouted"


def test_the_routed_twin_is_judged_ok():
    viols, seen, nj = crb.check(BLINKY2, _cons(OK_BUDGET))
    assert viols == [], viols
    assert not any(n.startswith("rail_unrouted") for n in nj), nj
    [rec] = [b for b in seen["budgets"] if b["load"] == "U1"]
    assert rec["status"] == "ok"


def test_a_short_on_an_unrouted_rail_stays_an_error(tmp_path):
    viols, _, _ = crb.check(_unrouted_blinky(tmp_path), _cons(BLINKY_BUDGET))
    assert [v["kind"] for v in viols] == ["rail_budget_short"], viols


def test_unrouted_reasons():
    assert crb.unrouted("+3V3: all sink pads on '+3V3' are disconnected "
                        "from the source copper on the solver grid")
    assert crb.unrouted("+3V3 has no copper")
    assert crb.unrouted("+3V3: U1 not connected to U2 on the solver grid")
    assert not crb.unrouted("zones not filled (x)")
    assert not crb.unrouted(None)


# ------------------------------------------------ reset thresholds (#1628)
RESET = GOLD / "mutants" / "reset-threshold-over-rail" / "blinky2.kicad_pcb"


def _reset_mutation():
    spec = importlib.util.spec_from_file_location(
        "reset_threshold_over_rail",
        GOLD / "mutations" / "reset_threshold_over_rail.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _reset(tmp_path, rec=None, cons=None):
    """(reset findings, seen, not_judged) for the seeded board with REC."""
    m = _reset_mutation()
    parts = tmp_path / "parts"
    parts.mkdir(exist_ok=True)
    (parts / f"{m.LCSC}.json").write_text(json.dumps(rec or m.record()))
    viols, seen, nj = crb.check(RESET, cons or m.constraints(),
                                parts_dir=parts)
    return ([v for v in viols if v["kind"] == "reset_threshold_in_range"],
            seen["resets"], nj)


def test_a_threshold_over_the_rails_low_limit_is_an_error(tmp_path):
    viols, _, _ = _reset(tmp_path)
    assert len(viols) == 1, viols
    v = viols[0]
    assert v["severity"] == "error" and v["refs"] == ["U1"]
    assert (v["reset_max_v"], v["rail_low_v"], v["basis"]) == \
        (3.25, 3.201, "low")


def test_a_lower_threshold_is_quiet_and_listed(tmp_path):
    m = _reset_mutation()
    viols, seen, _ = _reset(tmp_path, m.record("2.90 / 3.00 / 3.10"))
    assert viols == []
    assert [(s["ref"], s["status"]) for s in seen] == [("U1", "ok")]


def test_with_no_low_limit_the_nominal_is_used_and_said(tmp_path):
    m = _reset_mutation()
    viols, seen, _ = _reset(tmp_path, cons={"voltages": []})
    assert viols == [] and seen[0]["basis"] == "nominal"
    viols, _, _ = _reset(tmp_path, m.record("3.2 / 3.3 / 3.4"),
                         {"voltages": []})
    assert len(viols) == 1 and "no low limit is known" in viols[0]["msg"]


def test_the_stated_minimum_counts_when_it_is_lower(tmp_path):
    m = _reset_mutation()
    cons = m.constraints()
    cons["voltages"] = [{"net": "+3V3", "voltage": 3.3, "min": 3.05}]
    viols, _, _ = _reset(tmp_path, m.record("2.90 / 3.00 / 3.10"), cons)
    assert len(viols) == 1 and viols[0]["rail_low_v"] == 3.05


def test_reset_max_v_in_constraints_wins_over_the_record(tmp_path):
    m = _reset_mutation()
    cons = m.constraints()
    cons["rail_budget"]["loads"] = {"U1": {"reset_max_v": 2.8}}
    viols, seen, _ = _reset(tmp_path, cons=cons)
    assert viols == [] and seen[0]["reset_max_v"] == 2.8


def test_selectable_levels_are_not_judged_until_one_is_given(tmp_path):
    m = _reset_mutation()
    rec = m.record()
    rec["abs_max"][0]["param"] = "VDD brown-out reset threshold, level 4"
    viols, seen, nj = _reset(tmp_path, rec)
    assert viols == [] and seen == []
    assert any("reset_max_v" in n for n in nj), nj


def test_the_uvlo_field_is_read_and_a_gate_driver_is_left_alone(tmp_path):
    m = _reset_mutation()
    rec = m.record()
    rec["abs_max"] = []
    rec["uvlo"] = [{"pins": ["VDD"], "rising_max_v": 3.25, "source": "p. 9"}]
    viols, _, _ = _reset(tmp_path, rec)
    assert len(viols) == 1 and "p. 9" in viols[0]["msg"]
    rec["description"] = "half-bridge gate driver"
    viols, seen, _ = _reset(tmp_path, rec)
    assert viols == [] and seen == []


def test_an_enable_pins_threshold_is_not_the_supplys(tmp_path):
    m = _reset_mutation()
    rec = m.record()
    rec["pinout"].append({"pin": "7", "name": "EN/UVLO", "type": "input"})
    rec["abs_max"][0].update(param="EN/UVLO threshold", value="5")
    viols, seen, _ = _reset(tmp_path, rec)
    assert viols == [] and seen == []


def test_threshold_max_reads_thresholds_only():
    def t(param, value, unit="V"):
        return crb.threshold_max({"param": param, "value": value,
                                  "unit": unit})
    assert t("UVLO threshold, wake-up VIN / shutdown VIN / hysteresis",
             "4.0 to 4.3 / 3.3 to 3.6 / 0.4") == 4.3
    assert t("Undervoltage lockout voltage", "2750", "mV") == 2.75
    assert t("Brown-out reset voltage", "2.6 to 2.8") == 2.8
    assert t("V(IN), V(UVLO) input voltage", "-0.3 to 67") is None
    assert t("RECOMMENDED V(OUT), V(UVLO)", "0 to 60") is None
    assert t("VDD UVLO hysteresis", 85, "mV") is None
    assert t("nRESET threshold", "0.75 x VDD") is None
    assert t("Reset pulse threshold time", "3", "ms") is None
