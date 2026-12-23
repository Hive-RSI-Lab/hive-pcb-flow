"""check_straps' set_resistor_jumper (#1600): the solder jumpers that pick a
resistor-set pin's resistor, each fault beside its quiet twin. The board it
came from (a USB-PD trigger on a CH224A) kept 24 k fitted through a 0 R link
and offered 6.8 k, 56 k and 120 k on jumpers, so every jumper put two
resistors in parallel."""
from __future__ import annotations

import pytest
from test_straps_modules import _board, _kinds

import check_straps

OPEN = ("", "Jumper:SolderJumper_2_Open", "Jumper:SolderJumper-2_P1.3mm_Open")
BRIDGED = ("", "Jumper:SolderJumper_2_Bridged",
           "Jumper:SolderJumper-2_P1.3mm_Bridged")


def _pd(tmp_path, arms, chip="CH224A", pin="CFG1", more=None, nets=None):
    """A set pin with arms [(resistor value, link)] to ground: link is None
    (the resistor goes straight to ground), or the part between, a value or
    a jumper."""
    comps = {"U1": chip, **(more or {})}
    net = {"GND": [("U1", "11", "GND")], "/SET": [("U1", "9", pin)]}
    for i, (ohm, link) in enumerate(arms, 1):
        comps[f"R{i}"] = ohm
        net["/SET"].append((f"R{i}", "1", ""))
        if link is None:
            net["GND"].append((f"R{i}", "2", ""))
            continue
        ref = f"R{i}0" if isinstance(link, str) else f"JP{i}"
        comps[ref] = link
        net[f"/SEL{i}"] = [(f"R{i}", "2", ""), (ref, "1", "A")]
        net["GND"].append((ref, "2", "B"))
    for name, nodes in (nets or {}).items():
        net.setdefault(name, []).extend(nodes)
    return _board(tmp_path, comps, net)


def _states(report):
    (fact,) = report["checked"][0]["set_pins"]
    return fact["states"]


def test_planted_jumpers_beside_a_fitted_default_warn(tmp_path):
    r = _pd(tmp_path, [("6.8k", OPEN), ("24k", "0R (12V fitted)"),
                       ("56k", OPEN), ("120k", OPEN)])
    (v,) = _kinds(r)["set_resistor_jumper"]
    assert v["severity"] == "warning" and v["net"] == "/SET"
    assert v["states"] == {
        "with JP1 bridged and R20 still fitted": 5298.7,
        "with JP3 bridged and R20 still fitted": 16800.0,
        "with JP4 bridged and R20 still fitted": 20000.0,
        "with R20 off and no jumper bridged": None}
    assert "24 kΩ 12 V" in v["msg"] and "open with R20 off" in v["msg"]
    assert "nothing_to_judge" not in r["checked"][0]


def test_jumpers_sized_for_the_parallel_value_pass(tmp_path):
    """120 k always fitted; 30 k beside it is 24 k and 105 k is 56 k."""
    r = _pd(tmp_path, [("120k", None), ("30k", OPEN), ("105k", OPEN)])
    assert r["violations"] == []
    assert _states(r) == {
        "as built": "120 kΩ",
        "with JP2 bridged and R1 still fitted": "24 kΩ",
        "with JP3 bridged and R1 still fitted": "56 kΩ"}


def test_planted_bridged_default_warns(tmp_path):
    """The default on a jumper the board ships closed."""
    r = _pd(tmp_path, [("24k", BRIDGED), ("56k", OPEN)])
    (v,) = _kinds(r)["set_resistor_jumper"]
    assert set(v["states"]) == {"with JP2 bridged and JP1 still fitted",
                                "with JP1 off and no jumper bridged"}


def test_no_default_warns_unless_open_is_a_setting(tmp_path):
    arms = [("6.8k", OPEN), ("24k", OPEN)]
    (v,) = _kinds(_pd(tmp_path, arms))["set_resistor_jumper"]
    assert v["states"] == {"as built": None}
    # the CH224D asks for 20 V with no resistor, its CFG1 tied to its DRV
    d = _pd(tmp_path, arms, chip="CH224D",
            nets={"/SET": [("U1", "1", "DRV")]})
    assert d["violations"] == [] and _states(d)["as built"] == "open"


def test_jumper_to_ground_is_the_io_mode_on_a_ch224a_only(tmp_path):
    def shorted(chip, pin, default):
        return _pd(tmp_path, [(default, None)], chip=chip, pin=pin,
                   more={"JP9": OPEN},
                   nets={"/SET": [("JP9", "1", "A")],
                         "GND": [("JP9", "2", "B")]})
    assert shorted("CH224A", "CFG1", "24k")["violations"] == []
    (v,) = _kinds(shorted("CH221K", "CFG", "20k"))["set_resistor_jumper"]
    assert v["states"]["with JP9 bridged and R1 still fitted"] == 0


@pytest.mark.parametrize("more, nets", [
    ({"SW1": "SW_DIP_x01"}, {"/SET": [("SW1", "1", "")]}),
    ({"Q1": "2N7002"}, {"/SEL1": [("Q1", "3", "D")]}),
    ({"R9": "?"}, {"/SET": [("R9", "1", "")], "GND": [("R9", "2", "")]}),
    ({"R9": "100k"}, {"/SET": [("R9", "1", "")], "+5V": [("R9", "2", "")]}),
])
def test_a_network_it_cannot_work_out_is_said_not_judged(tmp_path, more,
                                                        nets):
    r = _pd(tmp_path, [("6.8k", OPEN), ("24k", "0R")], more=more, nets=nets)
    assert r["violations"] == []
    assert r["checked"][0]["set_pins"][0]["not_judged"]
    assert any("U1 CFG1" in t for t in r["not_judged"])


def test_no_jumper_or_no_table_is_quiet(tmp_path):
    r = _pd(tmp_path, [("24k", None)])
    assert r["violations"] == [] and not r.get("not_judged")
    # WCH gives the CH224K no resistor table
    k = _pd(tmp_path, [("6.8k", OPEN), ("24k", "0R")], chip="CH224K")
    assert k["violations"] == [] and k["checked"][0]["set_pins"] == []


def test_dnp_resistor_is_open_and_a_dnp_jumper_can_be_bridged(tmp_path):
    """A resistor marked DNP adds nothing; an open solder jumper is often
    marked DNP too, and a builder can still bridge it."""
    r = _pd(tmp_path, [("24k", "0R"), ("6.8k DNP", None), ("56k", OPEN)])
    (v,) = _kinds(r)["set_resistor_jumper"]
    assert _states(r)["as built"] == "24 kΩ" and "R2" not in v["refs"]
    pcb = tmp_path / "s.kicad_pcb"
    text = pcb.read_text(encoding="utf-8").rstrip()
    assert text.endswith(")")
    fps = "".join(
        f'(footprint "x:R_0603" (layer "F.Cu") (at {x} 10) (attr smd dnp)'
        f' (property "Reference" "{ref}" (at 0 0) (layer "F.SilkS")))'
        for x, ref in ((10, "R3"), (20, "JP3")))
    pcb.write_text(text[:-1] + fps + ")", encoding="utf-8")
    _, seen = check_straps.check(pcb, tmp_path / "s.net")
    # R3 (JP3's resistor) is not fitted, so no jumper reaches the pin
    assert "no solder jumper" in seen["set_pins"][0]["skipped"]
    pcb.write_text(text[:-1] + fps.replace('"R3"', '"R99"') + ")",
                   encoding="utf-8")
    viols, _ = check_straps.check(pcb, tmp_path / "s.net")
    assert [v["kind"] for v in viols] == ["set_resistor_jumper"]


def test_bridge_network_resistance():
    """The inner node of a bridge: 1 k arms with 1 k across is 1 k."""
    legs = [{"ref": f"R{i}", "nets": n, "ohm": 1e3, "closed": True}
            for i, n in enumerate([["a", "b"], ["a", "c"], ["b", "GND"],
                                   ["c", "GND"], ["b", "c"]])]
    assert check_straps.set_ohms({"start": "a", "legs": legs}) \
        == pytest.approx(1000)
