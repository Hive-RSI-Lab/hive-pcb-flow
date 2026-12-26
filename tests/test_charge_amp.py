"""netlist_audit rule 53, charge_amp_dielectric: a piezoelectric ceramic on a
charge amplifier's input (#2099)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "golden" / "mutations"))

import charge_amp  # noqa: E402
import charge_amp_dielectric  # noqa: E402
import netlist_audit as na  # noqa: E402
from test_input_common_mode import netlist  # noqa: E402

KIND = "charge_amp_dielectric"


def run(tmp_path, parts, amp="OPA657"):
    """U1 (out 1, V- 2, + 3, - 4, V+ 5) with J1 as the detector on /DET and
    PARTS {ref: (net_a, net_b, value)}. Returns the flagged refs and the
    number of charge amplifiers read."""
    nets = {
        "+5V": [("U1", "5", "power_in", "V+")],
        "GND": [("U1", "2", "power_in", "V-"), ("U1", "3", "input", "+"),
                ("J1", "2", "passive", "Pin_2")],
        "/IN": [("U1", "4", "input", "-")],
        "/OUT": [("U1", "1", "output", "~"), ("J2", "1", "passive", "Pin_1")],
        "/DET": [("J1", "1", "passive", "Pin_1")],
    }
    values = {"U1": amp}
    for ref, (a, b, value) in parts.items():
        nets.setdefault(a, []).append((ref, "1", "passive", ""))
        nets.setdefault(b, []).append((ref, "2", "passive", ""))
        values[ref] = value
    viol, facts = na.audit(netlist(tmp_path, nets, values), {}, None)[:2]
    hits = [v for v in viol if v["kind"] == KIND]
    assert all(v["severity"] == "warning" for v in hits)
    return [v["refs"][0] for v in hits], facts["charge_amps_checked"]


CSA = {"C1": ("/DET", "/IN", "1nF 3kV Y5P"), "C2": ("/IN", "/OUT", "1pF C0G"),
       "R1": ("/IN", "/OUT", "100M")}


def test_a_y5p_input_capacitor_warns(tmp_path):
    assert run(tmp_path, CSA) == (["C1"], 1)


@pytest.mark.parametrize("value", ["1nF 3kV C0G", "1nF NP0", "1nF PP film",
                                   "1nF"])
def test_c0g_film_and_an_unnamed_dielectric_are_quiet(tmp_path, value):
    parts = {**CSA, "C1": ("/DET", "/IN", value)}
    assert run(tmp_path, parts) == ([], 1)


@pytest.mark.parametrize("value", ["10nF X7R", "GRM188R71H103KA01 X7R",
                                   "4.7nF Z5U", "1nF y5v", "1nF X7T"])
def test_other_high_k_codes_warn(tmp_path, value):
    parts = {**CSA, "C1": ("/DET", "/IN", value)}
    assert run(tmp_path, parts)[0] == ["C1"]


def test_the_feedback_capacitor_is_judged_too(tmp_path):
    parts = {**CSA, "C1": ("/DET", "/IN", "1nF C0G"),
             "C2": ("/IN", "/OUT", "10pF X7R")}
    assert run(tmp_path, parts) == (["C2"], 1)


def test_an_input_behind_a_protection_resistor_warns(tmp_path):
    parts = {**CSA, "C1": ("/DET", "/MID", "1nF Y5P"),
             "R2": ("/MID", "/IN", "100")}
    assert run(tmp_path, parts) == (["C1"], 1)


def test_a_clamp_on_the_input_does_not_hide_it(tmp_path):
    parts = {**CSA, "D1": ("/IN", "GND", "BAV199")}
    assert run(tmp_path, parts) == (["C1"], 1)


AUDIO = {"C1": ("/DET", "/MID", "1uF X7R"), "R2": ("/MID", "/IN", "10k"),
         "R1": ("/IN", "/OUT", "100k"), "C2": ("/IN", "/OUT", "100pF X7R")}


@pytest.mark.parametrize("change", [
    {},
    {"R1": ("/IN", "/OUT", "1M")},      # Rin x Cin still sets the band
])
def test_an_ac_coupled_audio_stage_with_x7r_is_quiet(tmp_path, change):
    assert run(tmp_path, {**AUDIO, **change}) == ([], 0)


def test_a_transimpedance_amp_has_no_series_capacitor(tmp_path):
    parts = {"R1": ("/IN", "/OUT", "10M"), "C2": ("/IN", "/OUT", "1pF X7R"),
             "R2": ("/DET", "/IN", "0")}
    assert run(tmp_path, parts) == ([], 0)


def test_a_comparator_is_quiet(tmp_path):
    assert run(tmp_path, CSA, amp="LMV331IDCK") == ([], 0)


def test_a_capacitor_from_the_input_to_ground_is_not_a_signal(tmp_path):
    parts = {**CSA, "C1": ("/IN", "GND", "1nF X7R")}
    assert run(tmp_path, parts) == ([], 0)


def test_the_dielectric_comes_from_the_value_or_the_part_number():
    assert charge_amp.dielectric({"value": "1nF", "mpn": "C0805X7R1"}) == "X7R"
    assert charge_amp.dielectric({"value": "1nF C0G"}) is None


@pytest.mark.parametrize("fault", [True, False])
def test_the_golden_mutant_and_its_twin(tmp_path, fault):
    f = tmp_path / "x.net"
    f.write_text(charge_amp_dielectric.netlist(fault))
    viol = na.audit(na.parse_netlist(f), {}, None, stock_symbols="")[0]
    hits = [v["refs"] for v in viol if v["kind"] == KIND]
    assert hits == ([["C91", "U91"]] if fault else [])
