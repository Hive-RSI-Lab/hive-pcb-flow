"""#1549: KiCad 10.0.8's ERC rule `same_local_global_label` warns when a
local label sits on a net that a power symbol of the same name also
names. schlib names every rail pin with a local label, then puts the
power symbol on it, so every generated sheet tripped it on 10.0.8.

`Sheet.save` now runs `rail_labels_to_power`: a local label whose net in
that same sheet already holds a power symbol of its name is dropped (the
pin is on it, or it sits mid-run beside it) or replaced by a copy of the
power symbol on its spot. Any other label is kept, so the netlist is the
same before and after: a child sheet with local `GND` and no GND symbol
of its own keeps its label (making it global would join it to GND).

Hermetic tests cover the rule and the #PWR numbering (inside the sheet's
pwr_base; instanced children on the #PWR9001 series, renumbered per
block); the smoke tests check the netlist is identical with and without
the pass on hierdemo_full and an instanced project, and ERC is clean.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
HIER_GEN = REPO / "tests" / "s7_regen" / "hierdemo" / "kicad" / "gen" / "root.py"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import schlib  # noqa: E402

A, B, C = (10.0, 10.0), (20.0, 10.0), (30.0, 10.0)


# ------------------------------------------------------------ the rule

def test_label_on_the_power_pin_is_dropped():
    plan = schlib.rail_label_plan([(A, B)], [("GND", A)], [("GND", A)])
    assert plan == ["drop"]


def test_label_elsewhere_on_the_net_becomes_a_power_copy():
    # GND symbol at A; GND labels at B (same wire) and at C (own wire,
    # joined to it by name): both get a power copy on their spot
    plan = schlib.rail_label_plan(
        [(A, B), (C, (30.0, 20.0))], [("GND", B), ("GND", C)],
        [("GND", A)])
    assert plan == ["copy", "copy"]


def test_label_mid_run_beside_the_pin_is_dropped():
    plan = schlib.rail_label_plan([(A, C)], [("GND", B)], [("GND", A)])
    assert plan == ["drop"]


def test_label_mid_wire_on_a_run_without_the_pin_is_kept():
    """A label in the middle of a run that holds no power pin keeps its
    label even when a same-name label elsewhere reaches one: a power copy's
    pin there would sit mid-wire, which KiCad doesn't join, so the run
    would lose GND (adfbe's review of #1861)."""
    E, M = (30.0, 30.0), (30.0, 20.0)
    plan = schlib.rail_label_plan(
        [(A, B), (C, E)], [("GND", B), ("GND", M)], [("GND", A)])
    assert plan == ["copy", None]


def test_local_gnd_without_a_gnd_symbol_keeps_its_label():
    """A child sheet's local GND with no GND symbol of its own is a net
    of that sheet only; a power symbol would join it to global GND."""
    plan = schlib.rail_label_plan([(A, B)], [("GND", B)], [("+3V3", A)])
    assert plan == [None]


def test_power_pin_mid_wire_does_not_join_the_net():
    # KiCad joins a pin at a wire's end, not in its middle
    plan = schlib.rail_label_plan([(A, C)], [("GND", A)], [("GND", B)])
    assert plan == [None]


def test_other_names_on_the_net_are_kept():
    plan = schlib.rail_label_plan([(A, B)], [("VOUT", B)], [("GND", A)])
    assert plan == [None]


# ------------------------------------------------------------ numbering

def _rail_sheet(name: str, pwr_base: int) -> schlib.Sheet:
    """R1 and C1 both on GND; the GND symbol sits on R1's pin only, so
    R1's label is dropped and C1's becomes a power copy."""
    s = schlib.Sheet(name, pwr_base=pwr_base)
    s.add_component("Device:R", "R1", "1k", at=(50.8, 50.8),
                    footprint="Resistor_SMD:R_0603_1608Metric")
    s.add_component("Device:C", "C1", "10n", at=(76.2, 50.8),
                    footprint="Capacitor_SMD:C_0603_1608Metric")
    s.wire_pins("R1", {"2": "GND"})
    s.wire_pins("C1", {"2": "GND"})
    s.power_symbol_at_pin("R1", "2", "power:GND")
    return s


def _pwr_refs(text: str) -> set[str]:
    return set(re.findall(r'\(property "Reference" "(#PWR\d+)"', text))


def _labels(text: str, name: str) -> int:
    return text.count(f'(label "{name}"')


def test_copies_number_inside_the_sheets_pwr_base(tmp_path):
    s = _rail_sheet("pw", pwr_base=20)
    text = s.save(tmp_path, project=False, readable=False).read_text("utf-8")
    assert s.rail_report == {"dropped": 1, "copied": 1}
    assert _labels(text, "GND") == 0
    assert _pwr_refs(text) == {"#PWR20", "#PWR21"}


def _instanced(out: Path, readable: bool = False) -> schlib.Project:
    ch = _rail_sheet("ch", pwr_base=9001)
    ch.add_component("Device:R", "R2", "1k", at=(50.8, 76.2),
                     footprint="Resistor_SMD:R_0603_1608Metric")
    ch.wire_pins("R1", {"1": "IN"})
    ch.wire_pins("C1", {"1": "IN"})
    ch.wire_pins("R2", {"1": "IN", "2": "GND"})
    ch.hier_pin("IN", ref="R2", pad="1", shape="passive")
    root = schlib.Sheet("rep")
    root.add_component(
        "Connector_Generic:Conn_01x03", "J1", "x", at=(25.4, 76.2),
        footprint="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical")
    root.wire_pins("J1", {"1": "IN1", "2": "IN2", "3": "GND"})
    root.power_symbol_at_pin("J1", "3", "power:GND")
    root.power_flag("GND", at=(25.4, 101.6), sym="power:GND")
    p = schlib.Project(root)
    p.add_sheet(ch, size=(25.4, 12.7), instances=[
        {"at": (101.6, 50.8 + 25.4 * k), "nets": [("IN", f"IN{k + 1}")]}
        for k in range(2)])
    p.save(out, readable=readable)
    return p


def test_instanced_copies_stay_on_the_9001_series(tmp_path):
    p = _instanced(tmp_path)
    ch = p.children[0]
    assert ch.rail_report == {"dropped": 1, "copied": 2}
    text = (tmp_path / "ch.kicad_sch").read_text("utf-8")
    assert _labels(text, "GND") == 0
    own = _pwr_refs(text)
    assert own == {"#PWR9001", "#PWR9002", "#PWR9003"}
    per_block = set(re.findall(r'\(reference "(#PWR\d+)"\)', text))
    assert per_block == {p.instance_ref(r, b) for r in own
                         for b in (100, 200)}
    assert "#PWR19003" in per_block and "#PWR29003" in per_block
    root = (tmp_path / "rep.kicad_sch").read_text("utf-8")
    assert not (_pwr_refs(root) & per_block)


# ---------------------------------------- local label named like a power net

def test_clash_is_a_kept_label_named_like_a_power_symbol():
    """#1858: a kept local GND while a GND power symbol exists reads as one
    net but is two; other names don't clash."""
    assert schlib.label_power_clash({"GND", "IN"}, {"GND", "+3V3"}) == ["GND"]
    assert schlib.label_power_clash({"IN", "VOUT"}, {"GND"}) == []
    assert schlib.label_power_clash(set(), {"GND"}) == []


def _child_own_gnd() -> schlib.Sheet:
    """A child whose ground is a local GND label with no GND symbol."""
    ch = schlib.Sheet("cg", pwr_base=9001)
    ch.add_component("Device:R", "R1", "1k", at=(50.8, 50.8),
                     footprint="Resistor_SMD:R_0603_1608Metric")
    ch.wire_pins("R1", {"1": "IN", "2": "GND"})
    ch.hier_pin("IN", ref="R1", pad="1", shape="passive")
    return ch


def test_project_warns_on_a_child_gnd_label_beside_root_power_gnd(
        tmp_path, capsys):
    ch = _child_own_gnd()
    root = schlib.Sheet("rt")
    root.add_component(
        "Connector_Generic:Conn_01x02", "J1", "x", at=(25.4, 76.2),
        footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")
    root.wire_pins("J1", {"1": "IN", "2": "GND"})
    root.power_symbol_at_pin("J1", "2", "power:GND")
    p = schlib.Project(root)
    p.add_sheet(ch, at=(101.6, 50.8), size=(25.4, 12.7), nets=[("IN", "IN")])
    p.save(tmp_path, readable=False)
    assert ch.rail_report == {"dropped": 0, "copied": 0}
    text = (tmp_path / "cg.kicad_sch").read_text("utf-8")
    assert _labels(text, "GND") == 1          # the netlist is unchanged
    assert p.label_clash == {"cg": ["GND"]}
    err = capsys.readouterr().err
    assert err.count("warning: cg: local label GND") == 1


def test_no_clash_when_the_rail_pass_takes_the_labels(tmp_path, capsys):
    p = _instanced(tmp_path)
    assert p.label_clash == {}
    assert "#1858" not in capsys.readouterr().err


def test_a_lone_sheet_warns_on_its_own_clash(tmp_path, capsys):
    """Outside a project, Sheet.save checks the sheet by itself. In one
    sheet a kept GND label is the mid-wire case (a power copy's pin there
    would not join), drawn here by hand on a run of its own."""
    s = _rail_sheet("lone", pwr_base=1)
    s._add_wire((50.8, 101.6), (50.8 + 2 * schlib.STUB, 101.6))
    s.sch.add_label("GND", position=(50.8 + schlib.STUB, 101.6))
    s.save(tmp_path, project=False, readable=False)
    assert s.label_clash == ["GND"]
    assert "warning: lone: local label GND" in capsys.readouterr().err


def test_a_lone_sheet_without_a_clash_is_quiet(tmp_path, capsys):
    s = _rail_sheet("quiet", pwr_base=1)
    s.save(tmp_path, project=False, readable=False)
    assert s.label_clash == []
    assert "#1858" not in capsys.readouterr().err


# ------------------------------------------------------------ smoke (live)

_OFF = ("schlib.Sheet.rail_labels_to_power = "
        "lambda self: {'dropped': 0, 'copied': 0}\n")


def _net(sch: Path) -> dict:
    import kc
    import netlist_audit as na
    from lib import env
    out = sch.with_suffix(".net")
    assert kc.export_netlist(env.find_kicad_cli(), sch, out)["status"] == "pass"
    return na.parse_netlist(out)


def _erc_total(sch: Path) -> int:
    import kc
    from lib import env
    return kc.run_erc(env.find_kicad_cli(), sch)["counts"]["total"]


def _hier_gen(out: Path, off: bool) -> None:
    code = (f"import runpy, sys\nsys.path[:0] = [{str(SCRIPTS / 'lib')!r}, "
            f"{str(SCRIPTS)!r}]\nimport schlib\n" + (_OFF if off else "")
            + f"sys.argv = [{str(HIER_GEN)!r}, {str(out)!r}]\n"
            f"runpy.run_path({str(HIER_GEN)!r}, run_name='__main__')\n")
    cp = subprocess.run([sys.executable, "-c", code], capture_output=True,
                        text=True, timeout=300)
    assert cp.returncode == 0, cp.stdout + cp.stderr


@pytest.mark.smoke
def test_smoke_hierdemo_netlist_same_with_and_without_the_pass(tmp_path):
    import netlist_audit as na
    _hier_gen(tmp_path / "on", off=False)
    _hier_gen(tmp_path / "off", off=True)
    on = tmp_path / "on" / "hierdemo.kicad_sch"
    off = tmp_path / "off" / "hierdemo.kicad_sch"
    assert on.read_text("utf-8") != off.read_text("utf-8") or any(
        (tmp_path / "on" / f).read_text("utf-8")
        != (tmp_path / "off" / f).read_text("utf-8")
        for f in ("power.kicad_sch", "load.kicad_sch"))  # the pass ran
    r = na.compare_netlists(_net(on), _net(off))
    assert r["identical"], r
    assert _erc_total(on) == 0


@pytest.mark.smoke
def test_smoke_instanced_netlist_same_with_and_without_the_pass(
        tmp_path, monkeypatch):
    import netlist_audit as na
    _instanced(tmp_path / "on", readable=True)
    monkeypatch.setattr(schlib.Sheet, "rail_labels_to_power",
                        lambda self: {"dropped": 0, "copied": 0})
    _instanced(tmp_path / "off", readable=True)
    on = tmp_path / "on" / "rep.kicad_sch"
    r = na.compare_netlists(_net(on), _net(tmp_path / "off" / "rep.kicad_sch"))
    assert r["identical"], r
    assert _erc_total(on) == 0
