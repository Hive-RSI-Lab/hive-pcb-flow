"""scripts/seeded_bench.py: the operators name the pins a bug touches, and
a finding elsewhere on the same IC is no catch."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "scripts" / "lib"),
                str(REPO)]

import seeded_bench as sb  # noqa: E402
from eng import mutation  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _board():
    return {"components": {r: {"value": "x"} for r in ("U1", "R1", "C1")},
            "nets": {"+3V3": [_m("U1", "1", "VDD", "power_in"),
                              _m("C1", "1"), _m("R1", "2")],
                     "GND": [_m("U1", "2", "VSS", "power_in"),
                             _m("C1", "2")],
                     "/NRST": [_m("U1", "3", "NRST", "input"),
                               _m("R1", "1")]}}


def test_a_floated_pin_expects_that_pin_not_the_ic():
    op = sb.FloatPin()
    (site,) = op.sites(_board())
    mu = op.apply(_board(), site)
    assert mu.expect["refs"] == [] and mu.expect["at"] == ["U1.3"]
    near = {"kind": "pin_undriven", "refs": ["U1"], "at": ["U1.3"],
            "net": "x"}
    elsewhere = {"kind": "pin_undriven", "refs": ["U1"], "at": ["U1.7"],
                 "net": "x"}
    assert mutation.default_match(near, mu.expect)
    assert not mutation.default_match(elsewhere, mu.expect)


def test_a_dropped_pull_expects_the_ic_pin():
    op = sb.DropPull()
    (site,) = op.sites(_board())
    mu = op.apply(_board(), site)
    assert mu.expect["at"] == ["U1.3"] and mu.gone == ["R1"]


def test_check_gives_an_old_pin_finding_its_place(monkeypatch):
    import netlist_audit as na
    monkeypatch.setattr(na, "audit", lambda *a, **k: ([
        {"kind": "pin_x", "refs": ["U1"], "pin_number": "4"},
        {"kind": "pin_y", "refs": ["U1", "U2"], "pin_number": "4"},
        {"kind": "power_undeclared", "refs": []}], None))
    fs = sb.check({})
    assert [f.get("at") for f in fs] == [["U1.4"], None]


def test_check_keeps_the_places_of_a_two_pin_finding():
    # two outputs on one net: rule 38's finding names both pins, and the
    # audit passes them on (a finding on two parts has no single pin)
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"),
                     _m("U2", "1", "VDD", "power_in"),
                     _m("C1", "1"), _m("C2", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"),
                    _m("U2", "2", "VSS", "power_in"),
                    _m("C1", "2"), _m("C2", "2")],
            "/SIG": [_m("U1", "3", "OUT", "output"),
                     _m("U2", "3", "Y", "output")]}
    p = {"components": {r: {"value": "x"} for r in ("U1", "U2", "C1", "C2")},
         "nets": nets}
    (f,) = [f for f in sb.check(p) if f["kind"] == "pin_contention"]
    assert f["at"] == ["U1.3", "U2.3"]


def test_a_supply_moved_up_names_its_pins():
    p = {"components": {r: {"value": "x"} for r in ("U1", "C1", "C2")},
         "nets": {"+3V3": [_m("U1", "1", "VDD", "power_in"),
                           _m("U1", "4", "VDDA", "power_in"), _m("C1", "1")],
                  "+5V": [_m("C2", "1")],
                  "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2"),
                          _m("C2", "2")]}}
    op = sb.RailUp()
    (site,) = op.sites(p)
    mu = op.apply(p, site)
    assert mu.expect["at"] == ["U1.1", "U1.4"]
    # only the moved part's own consequence is a catch (#1677 review)
    match = mutation.default_match
    # netlist_audit sorts refs, so the role fields say who drives whom
    od = {"kind": "io_domain_overdrive", "refs": ["U1", "U2"], "net": "/TX",
          "driver": "U1", "receiver": "U2"}
    assert match(od, mu.expect)
    assert not match(dict(od, driver="U2", receiver="U1"), mu.expect)
    ud = {"kind": "io_domain_underdrive", "refs": ["U1", "U2"], "net": "/RX",
          "driver": "U2", "receiver": "U1"}
    assert match(ud, mu.expect)
    assert not match(dict(ud, driver="U1", receiver="U2"), mu.expect)
    # a level finding on another part on the old or the new rail is not
    assert not match({"kind": "pin_level", "refs": ["U3"], "net": "+5V",
                      "at": ["U3.7"]}, mu.expect)
    assert match({"kind": "pin_level", "refs": ["U1"], "at": ["U1.4"]},
                 mu.expect)


def test_a_retied_strap_does_not_expect_the_rails():
    p = _board()
    op = sb.RetieStrap()
    for site in op.sites(p):
        mu = op.apply(p, site)
        if mu is not None:
            assert not {"+3V3", "GND"} & set(mu.expect["nets"])


def test_brief_prints_false_and_info_apart(monkeypatch, capsys):
    rep = {"caught": 3, "mutants": 4, "catch_rate": 0.75,
           "catch_rate_weighted": 0.7, "false_findings": 2, "info_findings": 5}
    monkeypatch.setattr(mutation, "run", lambda *a, **k: rep)
    monkeypatch.setattr(sb, "load_triage", lambda: [])
    assert sb.main(["run", "--boards", "b", "--brief"]) == 0
    import json  # noqa: PLC0415
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (out["false"], out["info"]) == (2, 5)


def _auto_board():
    """C1 on U1's VCAP pin with no label: KiCad names the net after C1."""
    return {"components": {r: {"value": "x"} for r in ("U1", "C1")},
            "nets": {"Net-(C1-Pad1)": [_m("C1", "1"),
                                       _m("U1", "5", "VCAP", "passive")],
                     "GND": [_m("U1", "2", "VSS", "power_in"),
                             _m("C1", "2")]}}


def test_a_removed_part_leaves_no_net_named_after_it():
    q = sb._clone(_auto_board())
    ren = sb._remove_part(q, "C1")
    assert ren == {"unconnected-(U1-Pad5)": "Net-(C1-Pad1)"}
    assert not any("C1" in n for n in q["nets"])
    # a labelled net keeps its name
    q2 = sb._clone(_board())
    assert sb._remove_part(q2, "R1") == {} and "/NRST" in q2["nets"]


def test_a_dropped_external_maps_its_renamed_net():
    op = sb.DropExternal()
    (site,) = op.sites(_auto_board())
    mu = op.apply(_auto_board(), site)
    assert mu.renamed == {"unconnected-(U1-Pad5)": "Net-(C1-Pad1)"}
