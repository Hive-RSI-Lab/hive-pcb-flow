"""The pulse-curve rule for a clamp's voltage 30 ns into an ESD strike."""
import pytest

pytest.importorskip("numpy")
from eng import sim  # noqa: E402
from eng.sim import esd_tlp, measured  # noqa: E402

try:
    UP = sim.get("ngspice").available()
except Exception:
    UP = False
needs_ngspice = pytest.mark.skipif(not UP, reason="ngspice not installed")


def _volts(clamp, amps):
    """The block's own clamp netlist, with a slow ramp of current into it."""
    from types import SimpleNamespace

    from eng.sim import deck
    from eng.sim.blocks import protect
    params: dict = {}
    lines, _ = protect._clamp(clamp, lambda n: "0" if n == "gnd" else n,
                              SimpleNamespace(assumed=[]), params, {}, {})
    lines += ["I1 0 line PWL(0 0 1m 20)", ".tran 1u 1m"]
    lines += [f".meas tran v{k} FIND v(line) AT={i / 20e3:.6g}"
              for k, i in enumerate(amps)]
    res = sim.get("ngspice").run(deck.render("\n".join(lines), params))
    assert res["status"] == "ok", res
    return [res["measures"][f"v{k}"] for k in range(len(amps))]


def test_a_curve_or_a_pulse_voltage_and_resistance_gives_two_points():
    assert esd_tlp.points({"tlp": [6.46, 7.46]}) == (6.46, 7.46)
    assert esd_tlp.points({"tlp_v16": 9.0, "r_dyn": 0.25}) == (7.0, 9.0)
    assert esd_tlp.points({"tlp_v16": 9.0}) is None
    assert esd_tlp.points({"vc": 9.0, "ipp": 16}) is None
    for bad in ([8, 8], [9, 8], [0, 8]):
        with pytest.raises(ValueError, match="pulse curve"):
            esd_tlp.points({"ref": "D1", "tlp": bad})


def test_no_curve_leaves_the_clamp_alone():
    c = {"ref": "D1", "vbr": 6, "vc": 14, "ipp": 5}
    assert esd_tlp.on_curve(c) is c


def test_a_snapback_puts_the_line_under_the_breakdown():
    c = {"ref": "D1", "vbr_min": 7.5, "it": 1e-3, "vc": 7.5, "ipp": 16,
         "tlp": [6.46, 7.46]}
    got = esd_tlp.on_curve(c)
    assert got["vbr"] < 6 < c["vbr_min"]
    assert c["vbr_min"] == 7.5  # the case itself is untouched


@needs_ngspice
@pytest.mark.parametrize("kind", [{}, {"bidir": True}, {"kind": "array"}])
def test_the_clamp_passes_through_both_points(kind):
    c = {"ref": "D1", "nodes": ["line", "gnd"], "vbr": 7, "it": 1e-3,
         "vc": 12, "ipp": 5, "cj": 1e-12, "tlp": [6.46, 7.46], **kind}
    on = esd_tlp.on_curve(c)
    assert _volts(on, (esd_tlp.I_60, esd_tlp.I_30)) == \
        pytest.approx(c["tlp"], rel=0.02)
    assert _volts(c, (esd_tlp.I_30,))[0] > 1.5 * c["tlp"][1]


@needs_ngspice
@pytest.mark.parametrize("kind", [{}, {"bidir": True}, {"kind": "array"}])
def test_the_block_uses_the_curve_for_esd_and_not_for_surge(kind):
    from eng.sim.blocks import protect
    c = {"ref": "D1", "nodes": ["line", "gnd"], "vbr": 7, "it": 1e-3,
         "vc": 12, "ipp": 5, "cj": 1e-12, **kind}
    p = {"line": "line", "protected": {"node": "line", "vmax": 100},
         "parts": [], "surge": {"kv": 0.5, "z": 2}}
    old, new = (protect.bench({**p, "clamps": [x]})
                for x in (c, {**c, "tlp": [6.46, 7.46]}))
    decks = [{a["name"]: a["deck"] for a in b["analyses"]} for b in (old, new)]
    assert old["params"] == new["params"] and old["tol"] == new["tol"]
    assert decks[0]["surge_p"] == decks[1]["surge_p"]
    assert "vbr_d1+(" in decks[1]["esd_p"]
    assert "vbr_d1+(" not in decks[0]["esd_p"]
    assert "7.46 V at 16 A" in new["models"][0]["model"]


@needs_ngspice
def test_without_the_rule_the_table_is_the_blocks_own_number():
    want = {(c["id"], r["key"]): r["blind"] for c in measured.load_cases()
            for r in c["rows"] if c["id"] in ("esdm3551-esd",
                                              "tpd1e10b06-esd")}
    got = {(r["case"], r["row"]): r["sim"][0] for r in esd_tlp.table()}
    for k, v in want.items():
        assert got[k] == pytest.approx(v, rel=3e-3), k


@needs_ngspice
def test_the_table_with_the_rule_is_what_the_block_is_held_to():
    want = {(c["id"], r["key"]): r["err"] for c in measured.load_cases()
            for r in c["rows"] if r.get("err") is not None}
    for r in esd_tlp.table():
        k = r["case"], r["row"]
        if k in want:
            assert r["err"][1] == pytest.approx(want[k], abs=2e-3), k
