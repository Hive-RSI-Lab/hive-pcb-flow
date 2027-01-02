"""check_fp_geometry: a footprint's pads against a drawing of its land
pattern (a cited land_patterns row, KiCad's stock footprint of its name,
its own name). Each kind has a planted fault and a quiet twin."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parent / "scripts" / "lib"))
import check_fp_geometry as g  # noqa: E402

# KiCad's SOIC-8_3.9x4.9mm_P1.27mm: pads 1-4 down the left, 5-8 up the right
SOIC = {str(i + 1): (-2.475, -1.905 + 1.27 * i) for i in range(4)}
SOIC.update({str(8 - i): (2.475, -1.905 + 1.27 * i) for i in range(4)})
SOIC_NAME = "SOIC-8_3.9x4.9mm_P1.27mm"


def pad(num, x, y, w=1.95, h=0.6, rot=0.0, drill=None, kind="smd", shape="rect"):
    layers = '"*.Cu" "*.Mask"' if drill else '"F.Cu" "F.Paste" "F.Mask"'
    d = f" (drill {drill})" if drill else ""
    r = f" {rot:g}" if rot else ""
    return (f'\t\t(pad "{num}" {kind} {shape} (at {x:g} {y:g}{r}) '
            f'(size {w:g} {h:g}){d} (layers {layers}))\n')


def crt(side, x0, y0, x1, y1):
    return (f'\t\t(fp_rect (start {x0:g} {y0:g}) (end {x1:g} {y1:g}) '
            f'(stroke (width 0.05) (type solid)) (fill none) (layer "{side}.CrtYd"))\n')


def pads_of(centres, **kw):
    return "".join(pad(k, x, y, **kw) for k, (x, y) in centres.items())


def footprint(ref, fpid, body, at=(50, 50, 0), layer="F.Cu", props=None):
    props = {"Reference": ref, "Value": "X", **(props or {})}
    p = "".join(f'\t\t(property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                for k, v in props.items())
    a = f"{at[0]:g} {at[1]:g}" + (f" {at[2]:g}" if len(at) > 2 and at[2] else "")
    return (f'\t(footprint "{fpid}"\n\t\t(layer "{layer}")\n\t\t(at {a})\n'
            f"{p}{body}\t)\n")


def board(tmp_path, *fps):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb\n\t(version 20240108)\n" + "".join(fps) + ")\n",
                   encoding="utf-8")
    return pcb


@pytest.fixture
def stock(tmp_path):
    d = tmp_path / "stock" / "Package_SO.pretty"
    d.mkdir(parents=True)
    (d / f"{SOIC_NAME}.kicad_mod").write_text(
        f'(footprint "{SOIC_NAME}"\n' + pads_of(SOIC) + crt("F", -3.7, -2.7, 3.7, 2.7)
        + ")\n", encoding="utf-8")
    t = tmp_path / "stock" / "Connector_PinHeader_2.54mm.pretty"
    t.mkdir()
    hdr = {str(i + 1): (0.0, 2.54 * i) for i in range(3)}
    (t / "PinHeader_1x03_P2.54mm_Vertical.kicad_mod").write_text(
        '(footprint "PinHeader_1x03_P2.54mm_Vertical"\n'
        + "".join(pad(k, x, y, 1.7, 1.7, drill=1.0, kind="thru_hole")
                  for k, (x, y) in hdr.items()) + ")\n", encoding="utf-8")
    return g.Stock(tmp_path / "stock")


def kinds(pcb, stock, rows=()):
    v, judged, nj = g.check(pcb, stock=stock, rows=list(rows))
    return sorted((x["refs"][0], x["kind"]) for x in v), judged, nj


SO = f"Package_SO:{SOIC_NAME}"


def test_stock_copy_is_quiet_at_any_turn_and_on_the_bottom(tmp_path, stock):
    flipped = {k: (x, -y) for k, (x, y) in SOIC.items()}  # KiCad's flip
    pcb = board(tmp_path,
                footprint("U1", SO, pads_of(SOIC)),
                footprint("U2", SO, pads_of(SOIC, rot=90), at=(60, 50, 90)),
                footprint("U3", SO, pads_of(flipped), layer="B.Cu"),
                # an origin moved off the pads' centre: only geometry counts
                footprint("U4", SO, pads_of({k: (x + 3, y - 1) for k, (x, y) in SOIC.items()})))
    k, judged, nj = kinds(pcb, stock)
    assert k == [] and judged == {"stock": 4} and nj == {}


def test_pin_order_vs_stock(tmp_path, stock):
    # numbered round the other way: pin 1 top right, 1-4 down the right
    cw = {str(i + 1): (2.475, -1.905 + 1.27 * i) for i in range(4)}
    cw.update({str(8 - i): (-2.475, -1.905 + 1.27 * i) for i in range(4)})
    pcb = board(tmp_path, footprint("U1", SO, pads_of(cw)))
    assert kinds(pcb, stock)[0] == [("U1", "fp_pin_order_vs_stock")]


def test_bottom_footprint_numbered_as_mirror_image_is_caught(tmp_path, stock):
    # stored without KiCad's flip: the part's mirror image on the bottom
    pcb = board(tmp_path, footprint("U1", SO, pads_of(SOIC), layer="B.Cu"))
    assert kinds(pcb, stock)[0] == [("U1", "fp_pin_order_vs_stock")]


def test_row_spacing_vs_stock(tmp_path, stock):
    wide = {k: (x * 1.45, y) for k, (x, y) in SOIC.items()}  # a 5.3 mm SO8's rows
    # an older library's land: shorter pads 0.4 mm further out, each centre
    # still on the stock pad's copper (fc980c U5's 2017 VSSOP-8): quiet
    older = {k: (x + (0.4 if x > 0 else -0.4), y) for k, (x, y) in SOIC.items()}
    pcb = board(tmp_path, footprint("U1", SO, pads_of(wide)),
                footprint("U2", SO, pads_of(older, w=1.2), at=(100, 50)))
    assert kinds(pcb, stock)[0] == [("U1", "fp_pads_vs_stock")]


def test_pad_size_and_numbers_vs_stock(tmp_path, stock):
    small = "".join(pad(k, x, y, w=0.8) for k, (x, y) in SOIC.items())  # 41 % area
    big = "".join(pad(k, x, y, w=2.4, h=0.7) for k, (x, y) in SOIC.items())
    extra = pads_of(SOIC) + pad("9", 0, 0, 2.4, 3.1)
    # an older library's shorter land (62 % area) and a pad stored turned
    # (w and h swapped) are the same land: quiet
    older = "".join(pad(k, x, y, w=1.2) for k, (x, y) in SOIC.items())
    turned = "".join(pad(k, x, y, w=0.6, h=1.95) for k, (x, y) in SOIC.items())
    pcb = board(tmp_path, footprint("U1", SO, small), footprint("U2", SO, big),
                footprint("U3", SO, extra), footprint("U4", SO, older),
                footprint("U5", SO, turned))
    assert kinds(pcb, stock)[0] == [("U1", "fp_pad_small_vs_stock"),
                                    ("U3", "fp_pad_numbers_vs_stock")]


def test_shield_pad_named_otherwise_is_quiet(tmp_path, stock):
    # stock SOIC with an exposed pad "EP"; the board names it 9: a rename
    d = stock.root / "Package_SO.pretty"
    (d / "SOIC-8-1EP_3.9x4.9mm_P1.27mm.kicad_mod").write_text(
        '(footprint "x"\n' + pads_of(SOIC) + pad("EP", 0, 0, 2.4, 3.1) + ")\n",
        encoding="utf-8")
    st = g.Stock(stock.root)
    fpid = "Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm"
    pcb = board(tmp_path,
                footprint("U1", fpid, pads_of(SOIC) + pad("9", 0, 0, 2.4, 3.1)),
                footprint("U2", fpid, pads_of({k: v for k, v in SOIC.items() if k != "3"})
                          + pad("EP", 0, 0, 2.4, 3.1)))
    assert kinds(pcb, st)[0] == [("U2", "fp_pad_numbers_vs_stock")]


def test_drill_vs_stock(tmp_path, stock):
    hdr = {str(i + 1): (0.0, 2.54 * i) for i in range(3)}
    fpid = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"

    def th(d):
        return "".join(pad(k, x, y, 1.7, 1.7, drill=d, kind="thru_hole")
                       for k, (x, y) in hdr.items())
    pcb = board(tmp_path, footprint("J1", fpid, th(0.8)), footprint("J2", fpid, th(1.1)))
    assert kinds(pcb, stock)[0] == [("J1", "fp_drill_small_vs_stock")]


def test_a_slot_is_not_read_by_its_short_side(tmp_path, stock):
    """Two barrel jacks with 1.5 x 0.9 mm slots for flat leads were told
    "pad 1's hole is 0.90 mm where the stock one's is 1.60 mm"."""
    hdr = {str(i + 1): (0.0, 2.54 * i) for i in range(3)}  # stock: 1.0 mm round
    fpid = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"

    def th(d):
        return "".join(pad(k, x, y, 1.7, 1.7, drill=d, kind="thru_hole")
                       for k, (x, y) in hdr.items())
    pcb = board(tmp_path,
                # as long as the stock hole's widest lead (1.0 - 0.15): a
                # flat lead goes in, and only the drawing says it is flat
                footprint("J1", fpid, th("oval 0.9 0.5")),
                # too short for that lead whichever way it lies
                footprint("J2", fpid, th("oval 0.8 0.5")),
                # as wide as the stock hole all along: nothing to ask
                footprint("J3", fpid, th("oval 2 1")),
                footprint("J4", fpid, th(0.9)))
    v, _judged, nj = g.check(pcb, stock=stock, rows=[])
    assert [(x["refs"][0], x["kind"]) for x in v] == [
        ("J2", "fp_drill_small_vs_stock"), ("J4", "fp_drill_small_vs_stock")]
    assert "0.80 x 0.50 mm slot" in v[0]["msg"]
    assert "0.90 mm where" in v[1]["msg"]
    assert [refs for why, refs in nj.items() if "slot" in why] == [["J1"]]


ROW = {"part": "SiT1602B 3225", "source": "test drawing", "match": r"^SiT1602B",
       # pins 1 and 2 on one long side, 2.1 mm apart (top view)
       "pads": {"1": [-1.05, 0.825], "2": [1.05, 0.825],
                "3": [1.05, -0.825], "4": [-1.05, -0.825]}}


# a DC jack's three flat leads, and a USB shell's legs: four slots, one number
JACK = {"1": (0, 0), "2": (0, 6), "3": (4.7, 3)}
JACK_HOLES = {"1": (1.6, 1.0), "2": (1.6, 1.0), "3": (1.0, 1.6)}


def jack(turned=(), holes=None, flip=False, rot=0.0):
    out = ""
    for k, (x, y) in JACK.items():
        w, h = (holes or JACK_HOLES)[k]
        if k in turned:
            w, h = h, w
        out += pad(k, x, -y if flip else y, 2.6, 2.6, rot=rot, kind="thru_hole",
                   drill=f"oval {w:g} {h:g}" if w != h else f"{w:g}")
    return out


def _slot_stock(tmp_path, name, body):
    d = tmp_path / "stock" / "Connector_Jack.pretty"
    d.mkdir(exist_ok=True)
    (d / f"{name}.kicad_mod").write_text(f'(footprint "{name}"\n{body})\n', encoding="utf-8")
    return f"Connector_Jack:{name}"


def test_slot_turned_a_quarter_vs_stock(tmp_path, stock):
    """The long and the short side of a slot are both right, and it lies
    across the lead: only its direction tells."""
    J = _slot_stock(tmp_path, "BarrelJack_Slots", jack())
    stock = g.Stock(stock.root)     # reads its list of names once
    round_ = {k: (1.6, 1.6) for k in JACK}
    # every pad and place turned a quarter, holes and all: the same jack
    quarter = "".join(pad(k, y, -x, 2.6, 2.6, kind="thru_hole",
                          drill="oval {1:g} {0:g}".format(*JACK_HOLES[k]))
                      for k, (x, y) in JACK.items())
    pcb = board(tmp_path, footprint("J1", J, jack()),
                footprint("J2", J, jack(turned="2"), at=(80, 50)),
                # on the board at 90 degrees: the pads' angles say so too
                footprint("J3", J, jack(rot=90), at=(110, 50, 90)),
                footprint("J4", J, jack(turned="3", rot=90), at=(140, 50, 90)),
                footprint("J5", J, jack(flip=True), at=(50, 90), layer="B.Cu"),
                footprint("J6", J, jack(turned="1", flip=True), at=(80, 90), layer="B.Cu"),
                # round holes as wide as the slots are long take the lead
                footprint("J7", J, jack(holes=round_), at=(110, 90)),
                footprint("J8", J, quarter, at=(140, 90)))
    v, _, _ = g.check(pcb, stock=stock, rows=[])
    got = {x["refs"][0]: x for x in v if x["kind"] == "fp_slot_turned_vs_stock"}
    assert sorted(got) == ["J2", "J4", "J6"], v
    assert {r: x["pad"] for r, x in got.items()} == {"J2": "2", "J4": "3", "J6": "1"}
    assert {x["severity"] for x in got.values()} == {"error"}
    assert "1.00 x 1.60 mm where the stock" in got["J2"]["msg"]
    assert [x for x in v if x["refs"][0] not in got] == []


def test_slot_turned_is_matched_by_place_where_legs_share_a_number(tmp_path, stock):
    legs = [(-4.3, 0), (4.3, 0), (-4.3, 4.2), (4.3, 4.2)]

    def usb(turned=None):
        out = pad("A1", -3.2, -1, 0.6, 1.1) + pad("A12", 3.2, -1, 0.6, 1.1)
        for i, (x, y) in enumerate(legs):
            w, h = (1.7, 0.6) if i == turned else (0.6, 1.7)
            # as on KiCad's Micro-B: a surface pad under it, at the same place
            out += pad("SH", x, y, 2.1, 2.1)
            out += pad("SH", x, y, 2.1, 2.1, kind="thru_hole", drill=f"oval {w} {h}")
        return out

    U = _slot_stock(tmp_path, "USB_Shell", usb())
    one = _slot_stock(tmp_path, "Tab", pad("1", 0, 0, 2.6, 2.6, kind="thru_hole",
                                           drill="oval 1.6 1"))
    stock = g.Stock(stock.root)
    pcb = board(tmp_path, footprint("J1", U, usb()),
                footprint("J2", U, usb(turned=3), at=(80, 50)))
    v, _, _ = g.check(pcb, stock=stock, rows=[])
    assert [(x["refs"][0], x["kind"], x["pad"]) for x in v] == [
        ("J2", "fp_slot_turned_vs_stock", "SH")]
    # one pad alone fits at any turn, so nothing says which way is right
    pcb = board(tmp_path, footprint("J3", one, pad("1", 0, 0, 2.6, 2.6, kind="thru_hole",
                                                   drill="oval 1 1.6")))
    assert kinds(pcb, stock)[0] == []


def test_slot_turned_vs_record(tmp_path, stock):
    """The maker's drawing is a quarter turn from the footprint, as Same Sky's
    PJ-102A is from ours; drill_mm, the slot's long side, passes both."""
    land = {"pad_count": 3, "pin1": "1", "drill_mm": 1.6, "pads_source": "p2 PCB layout",
            "pads": [{"number": k, "at_mm": [y, -x], "hole_mm": list(JACK_HOLES[k][::-1])}
                     for k, (x, y) in JACK.items()]}
    parts = record(tmp_path, land)
    pcb = board(tmp_path, footprint("J1", "Mine:JACK", jack(), props=PART),
                footprint("J2", "Mine:JACK", jack(turned="2"), at=(80, 50), props=PART),
                footprint("J3", "Mine:JACK", jack(turned="2", flip=True).replace('"F.', '"B.'),
                          at=(110, 50), layer="B.Cu", props=PART))
    k, judged, _, v = rcheck(pcb, stock, parts)
    assert k == [("J2", "fp_hole_turned_vs_record", "error"),
                 ("J3", "fp_hole_turned_vs_record", "error")]
    assert judged == {"record": 3}


def _cap(w, h=1.175, half=0.95, rot=0.0):
    return pad("1", -half, 0, h, w, rot=rot) + pad("2", half, 0, h, w, rot=rot)


def test_slot_turned_vs_lcsc_model(tmp_path, stock, monkeypatch):
    """An imported jack: no stock name, no record, other pin numbers than
    LCSC's. Its slots are judged by place against the model it came from."""
    import easyeda
    u = 1 / easyeda.UNIT_MM

    def row(no, x, y, lx, ly):
        """An EasyEDA pad row, its slot lx by ly mm."""
        d, n = min(lx, ly), max(lx, ly)
        ex, ey = ((n - d) / 2, 0) if lx > ly else (0, (n - d) / 2)
        ends = " ".join(f"{v * u:.4f}" for v in (x - ex, y - ey, x + ex, y + ey))
        return (f"PAD~OVAL~{x * u:.4f}~{y * u:.4f}~{(lx + 1) * u:.4f}~{(ly + 1) * u:.4f}~11~~{no}~"
                f"{d / 2 * u:.4f}~~0~g{no}~{(n - d) * u:.4f}~{ends}~Y")
    at = {"1": (0, 0, 1, 3), "2": (6, 0, 1, 2.5), "3": (3, 4.7, 2.5, 1)}
    model = easyeda.parse({"lcsc": "C16214", "origin": [0, 0], "package": "DC-IN",
                           "pads": [row(k, *v) for k, v in at.items()]})
    assert [p.hole for p in model.pads] == [pytest.approx(v[2:], abs=1e-3) for v in at.values()]
    monkeypatch.setattr(easyeda, "get", lambda *a, **k: model)

    def jack(turned="", num=str, rot=0):
        return "".join(
            f'(pad "{num(k)}" thru_hole oval (at {x} {y} {rot}) (size {a + 1} {b + 1}) '
            f'(drill oval {a} {b}) (layers "*.Cu" "*.Mask"))'
            for k, (x, y, a, b) in ((k, (x, y, b, a) if k == turned else (x, y, a, b))
                                    for k, (x, y, a, b) in at.items()))
    c = {"LCSC": "C16214"}
    pcb = board(tmp_path, footprint("J1", "aiee:DC-IN", jack(), props=c),
                footprint("J2", "aiee:DC-IN", jack("3", "P{}".format), at=(70, 50), props=c),
                footprint("J3", "aiee:DC-IN", jack("1", rot=90), at=(90, 50, 90), props=c),
                footprint("J4", "aiee:DC-IN", jack("1")))     # no LCSC number
    got = [x for x in g.check(pcb, stock=stock, rows=[])[0] if x["kind"] == "fp_slot_turned_vs_model"]
    assert [(x["refs"], x["pad"], x["severity"]) for x in got] == [
        (["J2"], "P3", "warning"), (["J3"], "1", "warning")]
    # four legs on a square fit the model a quarter turn on as well: no way to tell
    sq = [P_("1", 0, 0), P_("2", 5, 0), P_("3", 5, 5), P_("4", 0, 5)]
    fp = g.FP("J9", "x:y", "top", (0, 0), "F.Cu", {}, pads=sq)
    assert g._slots_turned_vs_model(fp, [P_(p.number, p.x, p.y, (3, 1)) for p in sq]) == []


def P_(no, x, y, hole=(1, 3)):
    return g.P(no, x, y, 4, 4, drill=1, hole=hole)


def test_cap_pads_far_wider_than_the_chip(tmp_path, stock):
    """An 0805 is 1.25 mm wide. KiCad's own land is 1.45 mm, 1.16 x."""
    C, R = "Mine:C_0805_2012Metric", "Mine:R_0805_2012Metric"
    x7r = {"Value": "4.7u 50V X7R"}
    pcb = board(tmp_path, footprint("C1", C, _cap(1.45), props=x7r),
                footprint("C2", C, _cap(2.2), at=(60, 50), props=x7r),
                footprint("C3", C, _cap(1.875), at=(70, 50), props=x7r),  # 1.5 x: at it
                footprint("C4", C, _cap(2.2, rot=90), at=(80, 50, 90), props=x7r),
                footprint("C5", "Mine:CP_EIA-2012-12_Kemet-R", _cap(2.2), at=(90, 50),
                          props={"Value": "10u 10V tantalum"}),
                footprint("R1", R, _cap(2.2), at=(50, 60), props={"Value": "10k"}),
                footprint("C6", "Mine:C_odd", _cap(2.2), at=(60, 60), props=x7r),
                # one land for any chip from 0805 to 1210 (2.5 mm wide)
                footprint("C7", "Mine:Pad_Generic_0805-1210", _cap(3.2), at=(70, 60), props=x7r))
    v, _, _ = g.check(pcb, stock=stock, rows=[])
    got = [x for x in v if x["kind"] == "fp_cap_pads_wide"]
    assert [x["refs"] for x in got] == [["C2"], ["C4"]]
    assert {x["severity"] for x in got} == {"warning"}
    assert got[0]["pad_width_mm"] == 2.2 and got[0]["chip_width_mm"] == 1.25
    assert "2.20 mm wide, 1.8 x the 1.25 mm" in got[0]["msg"] and "own limit" in got[0]["msg"]


def _row():
    r = dict(ROW)
    r["_re"] = re.compile(r["match"], re.I)
    return r


def test_land_pattern_row(tmp_path, stock):
    good = {k: tuple(v) for k, v in ROW["pads"].items()}
    # a generic 4-pad crystal land: 1 and 2 on a short side
    swap = {"1": good["1"], "2": good["4"], "3": good["3"], "4": good["2"]}
    turned = {k: (-y, x) for k, (x, y) in good.items()}
    mpn = {"MPN": "SiT1602BI-73-33S-25.000000"}
    pcb = board(tmp_path,
                footprint("Y1", "x:Osc_3225", pads_of(good, w=0.9, h=1.2), props=mpn),
                footprint("Y2", "x:Osc_3225", pads_of(turned, w=0.9, h=1.2), props=mpn),
                footprint("Y3", "x:Osc_3225", pads_of(swap, w=0.9, h=1.2), props=mpn),
                footprint("Y4", "x:Osc_3225", pads_of(swap, w=0.9, h=1.2)))
    k, judged, nj = kinds(pcb, stock, [_row()])
    assert k == [("Y3", "fp_pin_order_vs_drawing")]
    assert judged == {"drawing": 3}
    assert list(nj.values()) == [["Y4"]]  # no MPN, no stock, no pitch: not judged


def test_committed_land_patterns_cite_a_drawing_and_judge_a_part(tmp_path, stock):
    rows = g.load_land_patterns()
    assert rows
    for r in rows:
        assert re.search(r"datasheet", r["source"], re.I) and r["pads"], r["part"]
        assert len(set(map(tuple, r["pads"].values()))) == len(r["pads"]), r["part"]
    (drv,) = [r for r in rows if r["part"].startswith("DRV8874")]
    good = {str(k): tuple(v) for k, v in drv["pads"].items()}
    # numbered clockwise (1-8 up the left): the bottom-view slip
    cw = {str(k): (x, -y) for k, (x, y) in good.items()}
    mpn = {"MPN": "DRV8874PWPR"}
    pcb = board(tmp_path,
                footprint("U5", "x:HTSSOP-16", pads_of(good, w=1.5, h=0.45), props=mpn),
                footprint("U6", "x:HTSSOP-16", pads_of(cw, w=1.5, h=0.45), props=mpn))
    k, judged, _ = kinds(pcb, stock, rows)
    assert k == [("U6", "fp_pin_order_vs_drawing")]
    assert judged["drawing"] == 2


def test_package_rows_judge_unnamed_chips_and_yield_to_a_part_row(tmp_path, stock):
    rows = g.load_land_patterns()
    two = lambda h: pads_of({"1": (-h, 0.0), "2": (h, 0.0)}, w=1.0, h=1.3)
    pcb = board(tmp_path,
                # the EasyEDA R0805 as drawn on the project boards: quiet
                footprint("R1", "lcsc:R0805", two(1.0), props={"Value": "10k 1% 0805"}),
                # a 1206's land under an 0805 name: 0.625 mm per pad off
                footprint("R2", "lcsc:R0805", two(1.6), at=(70, 50)),
                # the asymmetric PowerDI-123, numbered either way round
                footprint("D1", "lcsc:POWERDI-123_L2.8-W1.8-LS3.7-RD",
                          two(1.19), at=(90, 50)),
                # not a package name the rows know: not judged
                footprint("R3", "lcsc:R0805_custom", two(1.0), at=(110, 50)))
    k, judged, nj = kinds(pcb, stock, rows)
    assert k == [("R2", "fp_pads_vs_drawing")] and judged == {"drawing": 3}
    assert sum(nj.values(), []) == ["R3"]
    r = dict(_row(), footprint="R0805")
    r["_re"], r["_fp"] = re.compile(r["match"], re.I), re.compile("R0805")
    pkg = [x for x in rows if x.get("footprint") == "R0805"]
    fp = g.FP("U1", "lcsc:R0805", "top", (0, 0), "F.Cu", {"MPN": "SiT1602BI-x"})
    assert g.land_row(fp, pkg + [r]) is r  # a part row first, whatever the order


EC11 = {"A": (-2.54, 7.25), "B": (2.54, 7.25), "C": (0.0, 7.25),
        "D": (-2.54, -7.25), "E": (2.54, -7.25)}  # ultra-front SW4 as drawn


def _ec11(ref, centres, value, drill=1.2, at=(50, 50)):
    body = "".join(pad(k, x, y, 1.8, 1.8, drill=drill, kind="thru_hole", shape="circle")
                   for k, (x, y) in centres.items())
    return footprint(ref, "aiee:SW-TH_EC11E1820402", body, at=at,
                     props={"Value": value, "LCSC Part": "C361165"})


def _sev(pcb, stock, rows):
    v, _, _ = g.check(pcb, stock=stock, rows=rows)
    return sorted((x["refs"][0], x["kind"], x["severity"], x.get("result")) for x in v)


def test_name_vs_part_judged_by_the_parts_geometry(tmp_path, stock):
    rows = [r for r in g.load_land_patterns() if r["part"].startswith("ALPS EC11E1834403")]
    assert rows
    # planted: a footprint named for the EC11E1820402 whose push-switch
    # pins sit 2 mm off the EC11E1834403's drawing: the land is not the part's
    off = dict(EC11, D=(-2.54, -9.25), E=(2.54, -9.25))
    pcb = board(tmp_path, _ec11("SW1", off, "EC11E1834403"))
    assert _sev(pcb, stock, rows) == [
        ("SW1", "fp_name_vs_part", "warning", "pads differ"),
        ("SW1", "fp_pads_vs_drawing", "error", None)]
    # quiet twin (ultra-front SW4): the No.4 and No.5 drawings share their
    # hole pattern, the 2.54 grid copy of the 2.5 pitch drops each lead in
    # its 1.2 mm hole: the name only differs; a family Value (EC11, core
    # SW1) is no disagreement
    pcb = board(tmp_path, _ec11("SW4", EC11, "EC11E1834403"),
                _ec11("SW5", EC11, "EC11", at=(80, 50)))
    assert _sev(pcb, stock, rows) == [("SW4", "fp_name_vs_part", "info", "name only")]
    # the hole slack is the board's drill over the drawing's hole: drilled
    # at the drawing's 1.0 mm the 0.04 mm pitch slip is a finding, and the
    # name's disagreement with it a warning
    pcb = board(tmp_path, _ec11("SW4", EC11, "EC11E1834403", drill=1.0))
    assert _sev(pcb, stock, rows) == [("SW4", "fp_name_vs_part", "warning", "pads differ"),
                                      ("SW4", "fp_pitch_vs_drawing", "error", None)]
    # nothing of the part's own to judge the pads by: said, as info
    pcb = board(tmp_path, _ec11("SW4", EC11, "EC11E1834403"))
    assert _sev(pcb, stock, []) == [("SW4", "fp_name_vs_part", "info", "not judged")]


def test_name_vs_part_tokens():
    fp = lambda name, **f: g.FP("U1", f"x:{name}", "top", (0, 0), "F.Cu", f)
    assert g.name_vs_part(fp("SW-TH_EC11E1820402", Value="EC11E1834403")) == (
        "EC11E1820402", "EC11E1834403", "Value")
    assert g.name_vs_part(fp("SW-TH_EC11E1820402", Value="EC11")) is None
    assert g.name_vs_part(fp("TPS7A20_SOT-23-5", MPN="TPS7A2033PDBVR")) is None
    assert g.name_vs_part(fp("SOIC-8_3.9x4.9mm_P1.27mm", Value="LM358")) is None
    assert g.name_vs_part(fp("R0805", Value="10k 1% 0805")) is None
    # X stands for any one character in a family name (rf4's U1)
    assert g.name_vs_part(fp("HOPERF_RFM9XW_SMD", Value="RFM95W")) is None
    assert g.name_vs_part(fp("TO-220_LM78XX", Value="LM7805")) is None
    assert g.name_vs_part(fp("SW-TH_EC11E1820402", Value="EC11X1834403")) == (
        "EC11E1820402", "EC11X1834403", "Value")


def test_name_pitch_and_pins(tmp_path, stock):
    tight = {k: (x, y * 0.8) for k, (x, y) in SOIC.items()}  # 1.016 mm pitch
    seven = {k: v for k, v in SOIC.items() if k != "6"}
    pcb = board(tmp_path,
                footprint("U1", "Mine:SOIC-8_P1.27mm_custom", pads_of(SOIC)),
                footprint("U2", "Mine:SOIC-8_P1.27mm_custom", pads_of(tight)),
                footprint("U3", "Mine:SOIC-8_P1.27mm_custom", pads_of(seven)))
    k, judged, _ = kinds(pcb, stock)
    assert k == [("U2", "fp_pitch_vs_name"), ("U3", "fp_pins_vs_name")]
    assert judged == {"name": 3}


def test_courtyard_vs_stock(tmp_path, stock):
    flipped = {k: (x, -y) for k, (x, y) in SOIC.items()}
    moved = {k: (x + 3, y) for k, (x, y) in SOIC.items()}
    pcb = board(tmp_path,
                footprint("U1", SO, pads_of(SOIC) + crt("F", -3.7, -2.7, 3.7, 2.7)),
                footprint("U2", SO, pads_of(SOIC) + crt("F", -4.0, -3.0, 4.0, 3.0)),
                footprint("U3", SO, pads_of(flipped) + crt("B", -3.7, -2.7, 3.7, 2.7),
                          layer="B.Cu"),
                footprint("U4", SO, pads_of(moved) + crt("F", -0.7, -2.7, 6.7, 2.7)),
                # pads-only courtyard: the body's ends are left out, and a
                # resistor sits on the end it leaves out
                footprint("U5", SO, pads_of(SOIC) + crt("F", -3.7, -1.5, 3.7, 1.5),
                          at=(100, 50)),
                footprint("R1", "x:R", pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5),
                          at=(100, 52.4)),
                # the same short courtyard with nothing in the strip: quiet
                footprint("U6", SO, pads_of(SOIC) + crt("F", -3.7, -1.5, 3.7, 1.5),
                          at=(150, 50)),
                # an older library's courtyard 0.25 mm in: quiet
                footprint("U7", SO, pads_of(SOIC) + crt("F", -3.45, -2.45, 3.45, 2.45),
                          at=(200, 50)),
                footprint("R2", "x:R", pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5),
                          at=(200, 52.6)))
    k = [x for x in kinds(pcb, stock)[0] if x[0].startswith("U")]
    assert k == [("U5", "fp_courtyard_small_vs_stock")]


def test_courtyard_intruder_found_on_a_turned_part(tmp_path, stock):
    # U1 turned 90 deg: its body's ends lie along board x; R1 on one end
    rot = {k: (x, y) for k, (x, y) in SOIC.items()}
    pcb = board(tmp_path,
                footprint("U1", SO, pads_of(rot, rot=90) + crt("F", -3.7, -1.5, 3.7, 1.5),
                          at=(100, 50, 90)),
                footprint("R1", "x:R", pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5),
                          at=(102.4, 50)),
                footprint("R2", "x:R", pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5),
                          at=(100, 52.4)))
    v, _, _ = g.check(pcb, stock=stock, rows=[])
    c = [x for x in v if x["kind"] == "fp_courtyard_small_vs_stock"]
    assert len(c) == 1 and c[0]["intruders"] == ["R1"]


def test_t_shaped_module_courtyard_judged_by_its_outline(tmp_path, stock):
    # KiCad's RF modules: a T of courtyard lines, the body below and a wide
    # antenna keepout above. A copy whose courtyard is the body only, with a
    # resistor beside the body (in the T's box, not in the T): quiet; one in
    # the keepout: caught (minuet U4, ESP32-C3-WROOM-02)
    d = stock.root / "RF_Module.pretty"
    d.mkdir()
    body = {"1": (-4.0, 0.0), "2": (4.0, 0.0), "3": (-4.0, 4.0), "4": (4.0, 4.0)}
    t = [(-10, -12), (10, -12), (10, -4), (5, -4), (5, 7), (-5, 7), (-5, -4), (-10, -4)]
    line = "".join(f'\t\t(fp_line (start {a:g} {b:g}) (end {c:g} {e:g}) (stroke (width 0.05) '
                   f'(type solid)) (layer "F.CrtYd"))\n'
                   for (a, b), (c, e) in zip(t, t[1:] + t[:1]))
    (d / "MOD.kicad_mod").write_text('(footprint "MOD"\n' + pads_of(body) + line + ")\n",
                                     encoding="utf-8")
    st = g.Stock(stock.root)
    r = pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5)
    own = pads_of(body) + crt("F", -5, -4, 5, 7)
    beside = board(tmp_path, footprint("U1", "Mine:MOD", own, at=(100, 50)),
                   footprint("R1", "x:R", r, at=(108, 54)))
    assert kinds(beside, st)[0] == []
    keep = board(tmp_path, footprint("U1", "Mine:MOD", own, at=(100, 50)),
                 footprint("R1", "x:R", r, at=(108, 54)),
                 footprint("R2", "x:R", r, at=(100, 41)))
    v, _, _ = g.check(keep, stock=st, rows=[])
    c = [x for x in v if x["kind"] == "fp_courtyard_small_vs_stock"]
    assert len(c) == 1 and c[0]["intruders"] == ["R2"]


def test_angled_header_drawn_body_the_other_way_is_quiet(tmp_path, stock):
    # fc980c J1: the stock 1x05 angled header's pads, its body (and so its
    # courtyard) drawn on the other side of the pad row, over the board edge.
    # The pad row is its own mirror image, so this is the stock land; a part
    # where the stock body would be is not in its courtyard. The same
    # courtyard cut to the pads only, with that part beside it: caught.
    d = stock.root / "Connector_PinHeader_2.54mm.pretty"
    fpn = "PinHeader_1x03_P2.54mm_Horizontal"

    def th(xx):
        return "".join(pad(str(i + 1), xx, 2.54 * i, 1.7, 1.7, drill=1.0, kind="thru_hole")
                       for i in range(3))
    (d / f"{fpn}.kicad_mod").write_text(f'(footprint "{fpn}"\n' + th(0) + crt("F", -1.77, -1.77, 10.54, 6.85)
                                        + ")\n", encoding="utf-8")
    st = g.Stock(stock.root)
    r = pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5)
    J = f"Connector_PinHeader_2.54mm:{fpn}"
    other = board(tmp_path, footprint("J1", J, th(8.2) + crt("F", -2.35, -1.8, 10.0, 6.9), at=(100, 50)),
                  footprint("R1", "x:R", r, at=(114, 52.5)))
    assert kinds(other, st)[0] == []
    cut = board(tmp_path, footprint("J1", J, th(0) + crt("F", -1.77, -1.77, 1.77, 6.85), at=(100, 50)),
                footprint("R1", "x:R", r, at=(106, 52.5)))
    assert kinds(cut, st)[0] == [("J1", "fp_courtyard_small_vs_stock")]


def test_half_turn_symmetric_land_numbered_either_way_is_quiet(tmp_path, stock):
    # a 6 mm tact switch: 1,2 on the left, 2,1 on the right; numbered with
    # the pairs swapped it is the same land turned a half turn
    d = stock.root / "Button_Switch_THT.pretty"
    d.mkdir()
    sw = {"1": (0, 0), "2": (0, 4.5)}
    sw_r = {"1b": (6.5, 0), "2b": (6.5, 4.5)}

    def body(m):
        return "".join(pad(k.rstrip("b"), x, y, 2, 2, drill=1.1, kind="thru_hole")
                       for k, (x, y) in m.items())
    (d / "SW_PUSH_6mm.kicad_mod").write_text(
        '(footprint "SW_PUSH_6mm"\n' + body({**sw, **sw_r}) + ")\n", encoding="utf-8")
    st = g.Stock(stock.root)
    swapped = {"2": (0, 0), "1": (0, 4.5), "2b": (6.5, 0), "1b": (6.5, 4.5)}
    pcb = board(tmp_path, footprint("SW1", "Button_Switch_THT:SW_PUSH_6mm", body(swapped),
                                    layer="B.Cu"))
    assert kinds(pcb, st)[0] == []


def test_connector_mirror_goes_to_mate_check_and_own_library_numbering(tmp_path, stock):
    hdr = {"1": (0, 0), "2": (2.54, 0), "3": (0, 2.54), "4": (2.54, 2.54)}
    d = stock.root / "Connector_PinHeader_2.54mm.pretty"
    fpn = "PinHeader_2x02_P2.54mm_Vertical"

    def th(m):
        return "".join(pad(k, x, y, 1.7, 1.7, drill=1.0, kind="thru_hole") for k, (x, y) in m.items())
    (d / f"{fpn}.kicad_mod").write_text(f'(footprint "{fpn}"\n' + th(hdr) + ")\n",
                                        encoding="utf-8")
    st = g.Stock(stock.root)
    mirror = {k: (-x, y) for k, (x, y) in hdr.items()}
    cw = {str(i + 1): (2.475, -1.905 + 1.27 * i) for i in range(4)}
    cw.update({str(8 - i): (-2.475, -1.905 + 1.27 * i) for i in range(4)})
    pcb = board(tmp_path,
                footprint("J1", f"Connector_PinHeader_2.54mm:{fpn}", th(mirror)),
                footprint("U1", f"Mine:{SOIC_NAME}", pads_of(cw)))
    k, judged, nj = kinds(pcb, st)
    assert k == [] and judged == {}
    assert sorted(r for refs in nj.values() for r in refs) == ["J1", "U1"]


HDR8 = "PinHeader_1x08_P2.54mm_Vertical"
# KiCad's 1x08 header: pad 1 square, the rest round, a chamfered fab
# corner and a silk L by pad 1
HDR8_FAB = ('\t\t(fp_line (start -1.27 -0.635) (end -0.635 -1.27) '
            '(stroke (width 0.1) (type solid)) (layer "F.Fab"))\n'
            '\t\t(fp_line (start -0.635 -1.27) (end 1.27 -1.27) '
            '(stroke (width 0.1) (type solid)) (layer "F.Fab"))\n')


def _hdr8(m, shapes=True, fab=True):
    """A 1x08 header body: pad numbers at the centres in `m`; with
    `shapes`, the pad at the first position (0, 0) is the rect one."""
    return "".join(pad(k, x, y, 1.7, 1.7, drill=1.0, kind="thru_hole",
                       shape="rect" if not shapes or (x, y) == (0.0, 0.0) else "circle")
                   for k, (x, y) in m.items()) + (HDR8_FAB if fab else "")


@pytest.fixture
def stock8(stock):
    hdr = {str(i + 1): (0.0, 2.54 * i) for i in range(8)}
    (stock.root / "Connector_PinHeader_2.54mm.pretty" / f"{HDR8}.kicad_mod").write_text(
        f'(footprint "{HDR8}"\n' + _hdr8(hdr) + ")\n", encoding="utf-8")
    return g.Stock(stock.root), hdr


def test_header_numbered_from_the_marked_pins_other_end_is_caught(tmp_path, stock8):
    """#1253: a symmetric 1xN header with pads 1 and 8 swapped, or numbered
    from the other end, fits the stock pad set; the pin-1 cue (the square
    pad, the fab chamfer) says which end is pin 1."""
    st, hdr = stock8
    swap = dict(hdr)
    swap["1"], swap["8"] = hdr["8"], hdr["1"]
    rev = {str(8 - i): (0.0, 2.54 * i) for i in range(8)}
    cases = {
        "J1": ("aiee", swap, {}),                              # own copy, 1<->8
        "J2": ("Connector_PinHeader_2.54mm", rev, {}),         # stock, reversed
        "J3": ("Connector_PinHeader_2.54mm", rev, {"shapes": False}),  # fab only
        "J4": ("aiee", hdr, {}),                               # quiet twin
        "J5": ("Connector_PinHeader_2.54mm", hdr, {}),         # quiet twin
    }
    fps = [footprint(r, f"{lib}:{HDR8}", _hdr8(m, **kw), at=(10 * i, 50, 90 * i))
           for i, (r, (lib, m, kw)) in enumerate(cases.items())]
    k, judged, nj = kinds(board(tmp_path, *fps), st)
    assert k == [("J1", "fp_pin1_mark_vs_number"), ("J2", "fp_pin1_mark_vs_number"),
                 ("J3", "fp_pin1_mark_vs_number")]
    assert not {"J4", "J5"} & {r for refs in nj.values() for r in refs}
    v, _, _ = g.check(board(tmp_path, fps[0]), stock=st, rows=[])
    assert v[0]["pad"] == "8" and "renumber" in v[0]["msg"]


def test_header_with_no_pin1_mark_is_not_judged_and_cues_must_agree(tmp_path, stock8):
    st, hdr = stock8
    rev = {str(8 - i): (0.0, 2.54 * i) for i in range(8)}
    # the square pad says pad 8 is pin 1, the fab chamfer (moved to the
    # far end) says pad 1: the cues disagree, so no call
    far = _hdr8(rev, fab=False) + (
        '\t\t(fp_line (start -1.27 18.415) (end -0.635 19.05) '
        '(stroke (width 0.1) (type solid)) (layer "F.Fab"))\n')
    plain = "".join(pad(k, x, y, 1.7, 1.7, drill=1.0, kind="thru_hole", shape="circle")
                    for k, (x, y) in rev.items())
    pcb = board(tmp_path,
                footprint("J1", f"Connector_PinHeader_2.54mm:{HDR8}", plain),
                footprint("J2", f"Connector_PinHeader_2.54mm:{HDR8}", far, at=(70, 50)))
    k, judged, nj = kinds(pcb, st)
    # J2's marks contradict each other: said as such, without a call on which end is 1
    assert k == [("J2", "fp_square_pad_not_pin1")]
    why = {r: w for w, refs in nj.items() for r in refs}
    assert "no pin-1 mark" in why["J1"] and "no pin-1 mark" in why["J2"]


def test_2xn_header_in_stock_order_is_quiet_and_marks_read_from_fab(tmp_path, stock):
    hdr = {}
    for i in range(4):
        hdr[str(2 * i + 1)] = (0.0, 2.54 * i)
        hdr[str(2 * i + 2)] = (2.54, 2.54 * i)
    fpn = "PinHeader_2x04_P2.54mm_Vertical"
    body = _hdr8(hdr)
    (stock.root / "Connector_PinHeader_2.54mm.pretty" / f"{fpn}.kicad_mod").write_text(
        f'(footprint "{fpn}"\n' + body + ")\n", encoding="utf-8")
    st = g.Stock(stock.root)
    pcb = board(tmp_path, footprint("J1", f"Connector_PinHeader_2.54mm:{fpn}", body,
                                    at=(50, 50, 180)))
    k, judged, nj = kinds(pcb, st)
    assert k == [] and nj == {} and judged
    assert g._marked(g.board_footprints(pcb)[0].pads,
                     g.board_footprints(pcb)[0].marks) == "1"


def _model(monkeypatch, pads, package):
    import easyeda
    m = easyeda.Model("C912768", "x", package,
                      [easyeda.Pad(k, x, y, 1.2, 1.7, "RECT") for k, (x, y) in pads.items()])
    monkeypatch.setattr(easyeda, "get", lambda *a, **k: m)


def test_model_compare_planted_and_kelvin_land_and_connector_quiet(tmp_path, stock, monkeypatch):
    # planted: a 1206 drawn with 0402 spacing, 1 mm short of LCSC's model of
    # the part at each end (cpl_verify's tolerance is half the pad gap)
    _model(monkeypatch, {"1": (-1.48, 0.0), "2": (1.48, 0.0)}, "R1206")
    lc = {"LCSC": "C912768"}
    wide = pad("1", -0.48, 0, 0.5, 0.6) + pad("2", 0.48, 0, 0.5, 0.6)
    k, judged, _ = kinds(board(tmp_path, footprint("R1", "Mine:R_1206", wide, props=lc)), stock)
    assert k == [("R1", "fp_pads_vs_model")] and judged == {"model": 1}
    # quiet twin: a Kelvin shunt land (pads 1-4) of the same 2-terminal part
    # is a different land, not a misplaced one (glasgow R90)
    kelvin = (pad("1", -1.46, -0.6, 1.1, 0.6) + pad("1", -1.46, 0.6, 1.1, 0.6)
              + pad("2", -1.46, 0, 1.1, 0.2) + pad("3", 1.46, 0, 1.1, 0.2)
              + pad("4", 1.46, -0.6, 1.1, 0.6) + pad("4", 1.46, 0.6, 1.1, 0.6))
    k, judged, nj = kinds(board(tmp_path, footprint("R2", "Mine:R_Shunt_Alt_1206", kelvin,
                                                    props=lc)), stock)
    assert k == [] and judged == {} and any("Kelvin" in w for w in nj)
    # quiet twin: a stock-named connector with an LCSC model numbered round
    # the body is judged against the stock footprint only (minuet J4)
    _model(monkeypatch, {"1": (0, 0), "2": (0, 5.08), "3": (0, 2.54)}, "HDR")
    hdr = "".join(pad(str(i + 1), 0, 2.54 * i, 1.7, 1.7, drill=1.0, kind="thru_hole")
                  for i in range(3))
    k, judged, _ = kinds(board(tmp_path, footprint(
        "J1", "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", hdr, props=lc)), stock)
    assert k == [] and judged == {"stock": 1}


HDR = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"


def header(step):
    return "".join(pad(str(i + 1), 0, step * i, 1.7, 1.7, drill=1.0, kind="thru_hole")
                   for i in range(3))


def test_short_row_a_pitch_step_off_vs_stock(tmp_path, stock):
    # a 1x3 row at 2.0 mm where the stock is 2.54: its end pads are 0.54 mm
    # off, inside the quarter-pitch pad tolerance (0.635), so only the row's
    # pitch shows it; the stock pitch 0.02 mm off (a rounded copy) is quiet
    pcb = board(tmp_path, footprint("J1", HDR, header(2.0)),
                footprint("J2", HDR, header(2.56), at=(80, 50)),
                footprint("J3", HDR, header(2.54), at=(110, 50)))
    k, judged, _ = kinds(pcb, stock)
    assert k == [("J1", "fp_pitch_vs_stock")] and judged == {"stock": 3}


def test_row_pitch_reads_rows_not_any_two_pads(tmp_path):
    assert g.row_pitch(SOIC) == pytest.approx(1.27)
    # a 2x2 land has no row of three: no pitch to hold it to
    assert g.row_pitch({"1": (0, 0), "2": (1, 0), "3": (0, 1), "4": (1, 1)}) is None
    # rows moved apart (toe length) leave the pitch alone
    assert g.pitch_off(SOIC, {k: (x * 1.2, y) for k, (x, y) in SOIC.items()}) is None
    assert g.pitch_off(SOIC, {k: (x, y * 0.8) for k, (x, y) in SOIC.items()}) == \
        pytest.approx((1.27, 1.016))


def test_easyeda_name_pitch(tmp_path, stock):
    # EasyEDA names state the pitch as -P0.50- (no _P0.50mm)
    name = "lcsc:SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL"
    tight = {k: (x, y * 0.8) for k, (x, y) in SOIC.items()}
    pcb = board(tmp_path, footprint("U1", name, pads_of(SOIC)),
                footprint("U2", name, pads_of(tight), at=(80, 50)))
    k, judged, _ = kinds(pcb, stock)
    assert k == [("U2", "fp_pitch_vs_name")] and judged == {"name": 2}



def test_name_pitch_of_a_row_with_its_middle_pin_left_out_is_not_judged(tmp_path, stock):
    # a SOT-23-3 names the 0.95 mm lead pitch, but pins 1 and 2 sit 1.9 mm
    # apart with pin 3 alone across: no row of three holds the pitch, so the
    # name judges nothing (PCB-0025 D201-D208 were flagged before)
    sot = {"1": (-1.1, -0.95), "2": (-1.1, 0.95), "3": (1.1, 0.0)}
    name = "aiee:SOT-23-3_L3.0-W1.7-P0.95-LS2.9-BR"
    pcb = board(tmp_path, footprint("D1", name, pads_of(sot, w=1.0, h=0.5)),
                footprint("TP1", "lib:TP", pads_of({"1": (0, 0)}), at=(80, 50)))
    k, judged, nj = kinds(pcb, stock)
    assert k == [] and judged == {} and sum(map(len, nj.values())) == 1
    trace = []  # a one-pad part is traced too
    g.check(pcb, stock=stock, rows=[], trace=trace)
    assert [t["why"] for t in trace if t["ref"] == "TP1"] == ["under two numbered pads"]

def qfn(step_x=0.5, ep=True):
    """A 16-pin quad, 4 a side at 0.5 mm, numbered anticlockwise from the
    top left, with its exposed pad 17 in the middle; the top and bottom
    sides at step_x."""
    c = {}
    for i in range(4):
        c[str(1 + i)] = (-2.0, -0.75 + 0.5 * i)
        c[str(5 + i)] = (-0.75 * step_x / 0.5 + step_x * i, 2.0)
        c[str(9 + i)] = (2.0, 0.75 - 0.5 * i)
        c[str(13 + i)] = (0.75 * step_x / 0.5 - step_x * i, -2.0)
    if ep:
        c["17"] = (0.0, 0.0)
    return c


def test_name_pitch_holds_on_every_side(tmp_path, stock):
    # two sides at 0.4 under a P0.50 name: other sides still hold 0.5 so
    # "any two pads at the pitch" passes; the numbered pin runs do not
    name = "lcsc:QFN-16_L4.0-W4.0-P0.50-TL-EP"
    pcb = board(tmp_path, footprint("U1", name, pads_of(qfn())),
                footprint("U2", name, pads_of(qfn(0.4)), at=(80, 50)),
                footprint("U3", name, pads_of(qfn(ep=False)), at=(110, 50)))
    k, judged, _ = kinds(pcb, stock)
    assert k == [("U2", "fp_pitch_vs_name")] and judged == {"name": 3}
    # the exposed pad sits in a column with pins 7 and 15 (wrong numbers,
    # far apart): not a run
    assert g.pin_run_gaps(qfn()) == [0.5]


def test_planted_faults_caught_and_a_cut_over_empty_board_quiet(tmp_path, stock, monkeypatch):
    """fp_geometry_faults on a clean board: each planted fault is caught on
    the footprint it was planted on, the board itself (the quiet twin) and
    a courtyard cut with nothing in the strip stay quiet."""
    import fp_geometry_faults as f
    pcb = board(tmp_path,
                footprint("U1", SO, pads_of(SOIC) + crt("F", -3.7, -2.7, 3.7, 2.7)),
                footprint("R1", "x:R", pad("1", -0.5, 0, 0.5, 0.5) + pad("2", 0.5, 0, 0.5, 0.5),
                          at=(70, 50)),
                footprint("J1", HDR, header(2.54), at=(90, 50)))
    assert kinds(pcb, stock)[0] == []
    monkeypatch.setattr(g, "Stock", lambda root: stock)
    monkeypatch.setattr(g, "load_land_patterns", lambda: [])
    res = f.run([pcb], tmp_path / "out", per=2)
    got = {(r["fault"], r["ref"]): (r["caught"], r["kinds"]) for r in res}
    assert got[("pitch", "U1")] == (True, ["fp_pads_vs_stock"])
    assert got[("pitch", "J1")] == (True, ["fp_pitch_vs_stock"])
    assert got[("shrink", "U1")] == (True, ["fp_pad_small_vs_stock"])
    assert got[("pin1", "U1")] == (True, ["fp_pin_order_vs_stock"])
    assert got[("courtyard", "U1")] == (True, ["fp_courtyard_small_vs_stock"])
    assert got[("crt_only", "U1")] == (False, [])


def test_cli_and_registered(tmp_path):
    assert g.main(["--pcb", str(tmp_path / "none.kicad_pcb")]) == 2
    reg = HERE.parent / "scripts" / "checks.d" / "check_fp_geometry.yaml"
    assert reg.is_file() and "check_fp_geometry" in reg.read_text()


def test_coverage_counts_an_uncached_model_and_fill_cache_waits_out_the_limit(
        tmp_path, stock, monkeypatch):
    # a custom 2-pad land with an LCSC number and no cached model is not
    # judged, and says why; --fill-cache fetches it (a 403 first: wait, go
    # on), and the recount judges it against the model
    import urllib.error
    import easyeda
    import fp_geometry_coverage as cov
    shared, cache = tmp_path / "shared", tmp_path / "cache"
    monkeypatch.setattr(easyeda, "shared_cache", lambda: shared)
    lc = {"LCSC": "C900777"}
    land = pad("1", -1.48, 0, 1.2, 1.7) + pad("2", 1.48, 0, 1.2, 1.7)
    pcb = board(tmp_path, footprint("R1", "Mine:Odd2", land, props=lc))
    c = cov.coverage([pcb], easyeda_cache=cache, stock=stock)
    assert c["judged"] == 0 and c["uncached_lcsc"] == {"C900777": 1}
    assert [k for k in c["not_judged"]][0].startswith(cov.UNCACHED)
    assert cov.share(c["per_board"][str(pcb)]) == 0.0
    raw = {"title": "X", "dataStr": {"shape": []},
           "packageDetail": {"title": "R1206", "dataStr": {
               "head": {"x": 4000, "y": 3000},
               "shape": ["PAD~RECT~3994.173~3000~4.7~6.7~1~~1~0~~0~a",
                         "PAD~RECT~4005.827~3000~4.7~6.7~1~~2~0~~0~b"]}}}
    calls, waits = [], []

    def fetcher(x):
        calls.append(x)
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 403, "Forbidden", None, None)
        if x == "C900778":
            return {}
        return raw
    try:
        f = cov.fill_cache(["C900777", "C900778"], pace_s=0, wait_min=0.01,
                           cache=cache, fetcher=fetcher, sleep=waits.append)
    finally:
        easyeda.reset_rate_limit()
    assert f == {"fetched": ["C900777"], "none": ["C900778"], "left": []}
    assert len(waits) == 1 and calls == ["C900777", "C900777", "C900778"]
    c = cov.coverage([pcb], easyeda_cache=cache, stock=stock)
    assert c["judged_by_source"]["model"] == 1 and c["uncached_lcsc"] == {}
    assert cov.share(c["per_board"][str(pcb)]) == 1.0
    # out of budget, the rest is left for a rerun, not dropped
    try:
        f = cov.fill_cache(["C900779"], pace_s=0, wait_min=1, budget_min=0.5, cache=cache,
                           fetcher=lambda x: (_ for _ in ()).throw(
                               urllib.error.HTTPError("u", 429, "Too many", None, None)),
                           sleep=waits.append)
    finally:
        easyeda.reset_rate_limit()
    assert f["left"] == ["C900779"] and len(waits) == 1


# ------------------------------------------------- part records (#1332)

def record(tmp_path, land, mpn="PARTA", **extra):
    """parts/<mpn>.json: a part record whose land_pattern is `land`."""
    d = tmp_path / "parts"
    d.mkdir(exist_ok=True)
    rec = {"mpn": mpn, "land_pattern": land, **extra,
           "source_pdf": "parts/datasheets/X.pdf (Maker doc DS1 Rev C, June 2020; p7)"}
    (d / f"{mpn}.json").write_text(json.dumps(rec), encoding="utf-8")
    return d


def rcheck(pcb, stock, parts):
    """(sorted (ref, kind, severity), judged, not_judged, violations)."""
    v, judged, nj = g.check(pcb, stock=stock, rows=[], parts=parts)
    return (sorted((x["refs"][0], x["kind"], x["severity"]) for x in v),
            judged, nj, v)


PART = {"MPN": "PARTA"}


def soic_land(**kw):
    return {"pad_count": 8, "pin1": "1", "pitch_mm": 1.27, "row_spacing_mm": 4.95,
            "pad_size_mm": [1.95, 0.6], "pads_source": "p7 land pattern",
            "pads": [{"number": k, "at_mm": [x, y]} for k, (x, y) in SOIC.items()],
            **kw}


def test_record_land_quiet_at_any_turn_and_on_the_bottom(tmp_path, stock):
    parts = record(tmp_path, soic_land())
    flipped = {k: (x, -y) for k, (x, y) in SOIC.items()}  # KiCad's flip
    pcb = board(tmp_path,
                footprint("U1", "Mine:SO8", pads_of(SOIC), props=PART),
                footprint("U2", "Mine:SO8", pads_of(SOIC, rot=90), at=(60, 50, 90),
                          props=PART),
                footprint("U3", "Mine:SO8", pads_of(flipped).replace('"F.', '"B.'),
                          layer="B.Cu", props=PART),
                # an origin moved off the pads' centre: only geometry counts
                footprint("U4", "Mine:SO8",
                          pads_of({k: (x + 3, y - 1) for k, (x, y) in SOIC.items()}),
                          props=PART))
    k, judged, nj, _ = rcheck(pcb, stock, parts)
    assert k == [] and judged == {"record": 4} and nj == {}
    # without --parts the same board has nothing to judge it by
    _, judged, nj = g.check(pcb, stock=stock, rows=[])
    assert judged == {} and sum(len(r) for r in nj.values()) == 4


def test_record_pin_order_and_pitch(tmp_path, stock):
    parts = record(tmp_path, soic_land())
    cw = {str(i + 1): (2.475, -1.905 + 1.27 * i) for i in range(4)}
    cw.update({str(8 - i): (-2.475, -1.905 + 1.27 * i) for i in range(4)})
    tight = {k: (x, y / 1.27) for k, (x, y) in SOIC.items()}  # a 1.0 mm pitch
    pcb = board(tmp_path, footprint("U1", "Mine:SO8", pads_of(cw), props=PART),
                footprint("U2", "Mine:SO8", pads_of(tight), at=(80, 50), props=PART))
    k, judged, _, v = rcheck(pcb, stock, parts)
    assert ("U1", "fp_pin_order_vs_record", "error") in k
    assert ("U2", "fp_pitch_vs_record", "error") in k
    assert judged == {"record": 2}
    order, = [x for x in v if x["kind"] == "fp_pin_order_vs_record"]
    assert order["record"] == "PARTA.json" and order["drawing"] == "parts/datasheets/X.pdf"
    # the cite is the source's first clause, not its every page
    assert "against its part record PARTA (Maker doc DS1 Rev C, p7 land pattern):" in order["msg"]
    assert order["hint"] == "bottom_view_numbering"


CHIP = {"pad_count": 2, "pin1": "1", "pitch_mm": 1.5, "pad_size_mm": [0.8, 0.9]}


def chip(half, along=0.8, across=0.9):
    return pad("1", -half, 0, along, across) + pad("2", half, 0, along, across)


def test_record_two_terminal_land_gap_and_toe(tmp_path, stock):
    """A chip's record gives its pitch and pad size: the gap is the pitch
    less the pad length (0.7 mm, +-0.1), info up to 25 % outside it, an
    error beyond; the toe a warning past 0.35 mm."""
    parts = record(tmp_path, CHIP)
    pcb = board(tmp_path,
                footprint("C1", "Mine:CHIP", chip(0.75), props=PART),
                footprint("C2", "Mine:CHIP", chip(0.825), at=(60, 50), props=PART),
                footprint("C3", "Mine:CHIP", chip(0.9), at=(70, 50), props=PART),
                footprint("C4", "Mine:CHIP", chip(0.6), at=(80, 50), props=PART),
                footprint("C5", "Mine:CHIP", chip(0.95, 1.2, 1.3), at=(90, 50),
                          props=PART))
    k, judged, nj, v = rcheck(pcb, stock, parts)
    assert judged == {"record": 5} and nj == {}
    assert k == [("C2", "fp_land_gap_vs_record", "info"),
                 ("C2", "fp_pitch_vs_record", "info"),
                 ("C3", "fp_land_gap_vs_record", "error"),
                 ("C3", "fp_pitch_vs_record", "info"),
                 ("C4", "fp_land_gap_vs_record", "error"),
                 ("C4", "fp_pitch_vs_record", "info"),
                 ("C5", "fp_land_edge_vs_record", "warning"),
                 ("C5", "fp_pad_size_vs_record", "info"),
                 ("C5", "fp_pitch_vs_record", "info")]
    by = {(x["refs"][0], x["kind"]): x for x in v}
    gap = by[("C2", "fp_land_gap_vs_record")]
    assert gap["measured_mm"] == pytest.approx(0.85)
    assert gap["stated_mm"] == [0.7, 0.7] and gap["expected_mm"] == [0.6, 0.8]
    assert "21% wider than the maker's" in gap["msg"] and "Fix:" not in gap["msg"]
    assert by[("C2", "fp_pitch_vs_record")]["basis"] == "nearest_pads"
    wide = by[("C3", "fp_land_gap_vs_record")]
    assert "43% wider" in wide["msg"] and "tombstone" in wide["msg"] and "Fix:" in wide["msg"]
    narrow = by[("C4", "fp_land_gap_vs_record")]
    assert "43% narrower" in narrow["msg"] and "bridge" in narrow["msg"]
    toe = by[("C5", "fp_land_edge_vs_record")]
    assert toe["toe_mm"] == pytest.approx(1.55)
    assert toe["toe_expected_mm"] == pytest.approx([1.15, 1.15])
    assert "beyond the maker's" in toe["msg"] and "float" in toe["msg"]
    assert by[("C5", "fp_pad_size_vs_record")]["basis"] == "sorted"


def test_record_gap_mm_severity_by_how_far_out(tmp_path, stock):
    parts = record(tmp_path, {"pad_count": 2, "pin1": "1", "gap_mm": 0.7,
                              "pad_size_mm": [0.8, 0.9]})
    pcb = board(tmp_path,
                footprint("C1", "Mine:CHIP", chip(0.75), props=PART),
                footprint("C2", "Mine:CHIP", chip(0.825), at=(60, 50), props=PART),
                footprint("C3", "Mine:CHIP", chip(0.9), at=(70, 50), props=PART))
    k, judged, _, v = rcheck(pcb, stock, parts)
    assert judged == {"record": 3}
    assert k == [("C2", "fp_land_gap_vs_record", "info"),
                 ("C3", "fp_land_gap_vs_record", "error")]
    info, = [x for x in v if x["refs"] == ["C2"]]
    assert info["stated_mm"] == [0.7, 0.7] and "(21% wider than the maker's" in info["msg"]


SOT23 = {"1": (-0.95, 1.0), "2": (0.95, 1.0), "3": (0.0, -1.0)}


def test_record_nearest_pad_pitch_is_info(tmp_path, stock):
    # SOT-23's e is 0.95 mm, but no two of its pads are 0.95 apart: a
    # nearest-pad pitch is a weak basis, so info
    parts = record(tmp_path, {"pad_count": 3, "pin1": "1", "pitch_mm": 0.95})
    pcb = board(tmp_path, footprint("Q1", "Mine:SOT", pads_of(SOT23, w=0.6, h=0.7),
                                    props=PART))
    k, judged, _, v = rcheck(pcb, stock, parts)
    assert k == [("Q1", "fp_pitch_vs_record", "info")] and judged == {"record": 1}
    assert v[0]["basis"] == "nearest_pads"


# an SO-8-EP's exposed pad, split in four for paste, all numbered 9
EP4 = "".join(pad("9", x, y, w=1.0, h=1.4) for x in (-0.55, 0.55) for y in (-0.8, 0.8))


def test_record_pad_count_reads_numbers_and_leaves_out_the_ep(tmp_path, stock):
    """#1379 quiet twins: the record counts pins, so an exposed pad split for
    paste is one pin (9 numbers, 12 pads), a 0.005 mm copper dot is no pad,
    and a record of 8 that leaves the exposed pad out is info. The EP's own
    size is no lead's pad_size"""
    dot = pad("10", 0, 0, w=0.005, h=0.005)
    pcb = board(tmp_path, footprint("U1", "Mine:SO8EP", pads_of(SOIC) + EP4 + dot,
                                    props=PART))
    k, judged, _, _ = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=9)))
    assert k == [] and judged == {"record": 1}
    k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=8)))
    assert k == [("U1", "fp_pad_count_vs_record", "info")]
    assert v[0]["exposed"] == ["9"] and "leaves out the exposed pad 9" in v[0]["msg"]


# an exposed pad drawn the EasyEDA way: a 0.005 mm anchor under a polygon
EP_CUSTOM = ('\t\t(pad "9" smd custom (at 0 0) (size 0.005 0.005) '
             '(layers "F.Cu" "F.Paste" "F.Mask") (options (clearance outline) '
             '(anchor rect)) (primitives (gr_poly (pts (xy -1.05 -1.5) '
             '(xy 1.05 -1.5) (xy 1.05 1.5) (xy -1.05 1.5)) (width 0) '
             '(fill yes))))\n')


def test_record_custom_ep_anchor_is_a_pad_but_no_size(tmp_path, stock):
    """#1379 quiet twin from the sweep: a custom exposed pad's 0.005 mm
    anchor is a land (bldc's DFN5x6 pin 5, lipo's QFN pin 17), so a record
    of 9 that counts it is quiet, and its anchor is no pad size. Planted
    twin: the same footprint against a record of 10 is still an error"""
    pcb = board(tmp_path, footprint("U1", "Mine:SO8EP", pads_of(SOIC) + EP_CUSTOM,
                                    props=PART))
    k, judged, _, _ = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=9)))
    assert k == [] and judged == {"record": 1}
    k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=10)))
    assert ("U1", "fp_pad_count_vs_record", "error") in k
    assert "fp_pad_size_vs_record" not in {x[1] for x in k}


def test_record_pad_count_names_a_missing_pin_beside_a_split_ep(tmp_path, stock):
    """#1379 planted: pin 3 gone from an SO-8-EP. Its 11 pads, 8 numbers
    or 7 without the EP match no count, and the gap in 1..9 is named"""
    so = {n: c for n, c in SOIC.items() if n != "3"}
    pcb = board(tmp_path, footprint("U1", "Mine:SO8EP", pads_of(so) + EP4, props=PART))
    for want in (9, 8):
        k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=want)))
        assert ("U1", "fp_pad_count_vs_record", "error") in k, want
        hit = [x for x in v if x["kind"] == "fp_pad_count_vs_record"][0]
        assert hit["skipped"] == [3] and "numbers skipped: 3" in hit["msg"]


def test_record_ep_size_is_left_out_but_a_wrong_lead_is_not(tmp_path, stock):
    """#1379: the split EP's 1.0 x 1.4 is not the leads' pad_size; a lead
    pad off the record's size is still found beside it"""
    pcb = board(tmp_path, footprint("U1", "Mine:SO8EP", pads_of(SOIC) + EP4, props=PART))
    k, _, _, _ = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=9)))
    assert "fp_pad_size_vs_record" not in {x[1] for x in k}
    leads = {n: c for n, c in SOIC.items() if n != "5"}
    pcb = board(tmp_path, footprint("U1", "Mine:SO8EP", pads_of(leads) + EP4
                                    + pad("5", *SOIC["5"], w=1.95, h=1.0), props=PART))
    k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(pad_count=9)))
    assert ("U1", "fp_pad_size_vs_record", "info") in k  # basis "sorted"
    hit = [x for x in v if x["kind"] == "fp_pad_size_vs_record"][0]
    assert [1.0, 1.95] in hit["measured_mm"] and [1.0, 1.4] not in hit["measured_mm"]


def test_record_row_spacing_that_still_covers_the_land_is_info(tmp_path, stock):
    """#1378: rows 4.95 mm apart with 1.95 mm pads against a record of 4.75
    with 1.95 mm pads: the board's pads cover 95% of the maker's land along
    the lead, a choice of land, so info. Planted twin: against 4.0 they
    cover 76%, and the rows may miss the feet: an error"""
    pcb = board(tmp_path, footprint("U1", "Mine:SO8", pads_of(SOIC), props=PART))
    k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(row_spacing_mm=4.75)))
    assert ("U1", "fp_row_spacing_vs_record", "info") in k
    hit = [x for x in v if x["kind"] == "fp_row_spacing_vs_record"][0]
    assert hit["cover"] == pytest.approx(0.949, abs=1e-3)
    assert "the spacing differs by the choice of land" in hit["msg"]
    k, _, _, v = rcheck(pcb, stock, record(tmp_path, soic_land(row_spacing_mm=4.0)))
    assert ("U1", "fp_row_spacing_vs_record", "error") in k
    hit = [x for x in v if x["kind"] == "fp_row_spacing_vs_record"][0]
    assert hit["cover"] == pytest.approx(0.756, abs=1e-3)
    assert "choice of land" not in hit["msg"]


def test_record_with_nothing_to_judge_still_counts_pads(tmp_path, stock):
    parts = record(tmp_path, {"pad_count": 3, "pin1": "1"})
    pcb = board(tmp_path, footprint("C1", "Mine:CHIP", chip(0.75), props=PART))
    k, judged, nj, _ = rcheck(pcb, stock, parts)
    assert k == [("C1", "fp_pad_count_vs_record", "error")] and judged == {}
    assert nj == {"its part record states nothing to judge the land by (no pitch, "
                  "pad size, row spacing, land gap or hole)": ["C1"]}


def test_record_it_cannot_read_is_named_not_raised(tmp_path, stock):
    parts = record(tmp_path, {**CHIP, "pitch_mm": "abc"})
    pcb = board(tmp_path, footprint("C1", "Mine:CHIP", chip(0.75), props=PART))
    k, judged, nj, _ = rcheck(pcb, stock, parts)
    assert k == [] and judged == {}
    why, = nj
    assert why.startswith("its part record PARTA.json could not be read as a land "
                          "(ValueError: ") and nj[why] == ["C1"]


def test_load_records(tmp_path):
    assert g.load_records(None) == {} and g.load_records(tmp_path / "none") == {}
    d = record(tmp_path, CHIP, lcsc="C123")
    record(tmp_path, CHIP, mpn="PARTB")
    (d / "PARTA.grounding.json").write_text(json.dumps({"land_pattern": CHIP}))
    (d / "BAD.json").write_text("{not json")
    (d / "NOLAND.json").write_text(json.dumps({"mpn": "NOLAND", "land_pattern": {}}))
    # a second record claiming PARTA's mpn: the first file by name keeps it
    (d / "ZZ.json").write_text(json.dumps({"mpn": "PARTA", "land_pattern": {"pad_count": 9}}))
    got = g.load_records(d / "parts.json")   # a file in the dir, not there
    assert set(got) == {"parta", "c123", "partb", "zz"}
    assert got["parta"][0].name == "PARTA.json" and got["c123"][0].name == "PARTA.json"
    assert got["zz"][1]["land_pattern"] == {"pad_count": 9}
    assert g.load_records(d) == got


def test_cite_first_clause():
    fc = g._first_clause
    assert fc("Maker doc DS123 Rev C, June 2020, 8 pages; p1") == "Maker doc DS123 Rev C"
    assert fc("TI SLVS (Rev C, 2020), p3") == "TI SLVS (Rev C, 2020)"
    assert fc("'Package A, B' drawing; p3") == "'Package A, B' drawing"
    assert fc("Maker's doc, p3") == "Maker's doc"
    assert fc("Maker doc: land p7") == "Maker doc"
    assert fc(" ".join(["word"] * 20)) == " ".join(["word"] * 16) + "..."
    p = Path("parts/PARTA.json")
    assert g._cite({"source_pdf": "parts/datasheets/X.pdf (Maker doc, Rev C; p7)"}, p) == (
        "Maker doc", "parts/datasheets/X.pdf")
    assert g._cite({"source_pdf": "parts/datasheets/X.pdf"}, p) == (
        "parts/datasheets/X.pdf", "parts/datasheets/X.pdf")
    assert g._cite({}, p) == ("PARTA.json", "")
    # the land's pads_source (the page and figure the pads came from) follows
    assert g._cite({"source_pdf": "parts/datasheets/X.pdf (Maker doc, Rev C; p7)",
                    "land_pattern": {"pads_source": "p27 Table 2; reflow row"}}, p) == (
        "Maker doc, p27 Table 2", "parts/datasheets/X.pdf")
    assert g._cite({"land_pattern": {"pads_source": "p3 Fig 4"}}, p) == (
        "PARTA.json, p3 Fig 4", "")


def test_gap_rule():
    assert g.gap_allowed([0.7, 0.7]) == pytest.approx((0.6, 0.8))
    assert g.gap_allowed([0.2, 0.25]) == (0.2, 0.25)
    assert g.gap_off(0.7, [0.7, 0.7]) == 0.0
    assert g.gap_off(0.75, [0.7, 0.7]) == pytest.approx(0.05 / 0.7)
    assert g.gap_off(0.85, [0.7, 0.7]) == pytest.approx(0.15 / 0.7)
    assert g.gap_off(0.4, [0.7, 0.7]) == pytest.approx(-0.3 / 0.7)
    assert g.gap_off(-0.1, [0.0, 0.2]) is None
    # inside +-0.1 of one number: no finding, however far in fraction
    assert g.gap_severity(0.79, [0.7, 0.7]) is None
    assert g.gap_severity(0.85, [0.7, 0.7]) == "info"
    assert g.gap_severity(0.875, [0.7, 0.7]) == "info"     # 25 % exactly
    assert g.gap_severity(1.0, [0.7, 0.7]) == "error"
    assert g.gap_severity(0.4, [0.7, 0.7]) == "error"
    # a range is the maker's own: no +-0.1 round it
    assert g.gap_severity(0.26, [0.2, 0.25]) == "info"
    assert g.gap_severity(0.18, [0.2, 0.25]) == "info"
    assert g.gap_severity(0.14, [0.2, 0.25]) == "error"
    # a bound not above zero has no fraction: below it the pads overlap,
    # above it the record's own pads touch
    assert g.gap_severity(-0.5, [-0.2, -0.2]) == "error"
    assert g.gap_severity(0.3, [-0.2, -0.2]) == "warning"
    assert g.gap_severity(0.3, [0.0, 0.0]) == "warning"
    assert g.gap_note(0.7, [0.7, 0.7]) == ""
    assert g.gap_note(0.85, [0.7, 0.7]).startswith("21% wider than the maker's; lands")
    assert "likely a land for another part" in g.gap_note(1.0, [0.7, 0.7])
    assert g.gap_note(-0.5, [-0.2, -0.2]) == "the pads overlap"
    assert "check the record's pitch" in g.gap_note(0.3, [-0.2, -0.2])


def _uncached(nj):
    return sorted(r for why, refs in nj.items() if "not cached" in why for r in refs)


def test_a_test_board_is_judged_by_its_model_from_the_pinned_cache(monkeypatch):
    # #1254: CI has no shared model cache, so a test board's LCSC footprint
    # was judged on the tower and skipped on CI. The suite pins the models
    # the boards under tests/ use; without the pin, D1 is not judged (the
    # planted fault), with it, D1 is judged by its model (the quiet twin)
    pcb = HERE / "fixtures" / "teardrops" / "led.kicad_pcb"
    _, judged, nj = g.check(pcb)
    assert judged["model"] == 1 and _uncached(nj) == []
    monkeypatch.delenv("HWDE_EASYEDA_PINNED")
    _, judged, nj = g.check(pcb)
    assert "model" not in judged and _uncached(nj) == ["D1"]


@pytest.mark.slow
def test_every_test_board_has_its_lcsc_models_pinned():
    # CI and a host with a full shared cache judge the same footprints: no
    # board under tests/ has an LCSC model left uncached, bar the planted ones
    # of fp_board (fp_geometry_coverage's uncached rows) and of the
    # vcc-cap-return mutant (a FET under a made-up code)
    left = {}
    for pcb in sorted(HERE.rglob("*.kicad_pcb")):
        refs = _uncached(g.check(pcb)[2])
        if refs:
            left[str(pcb.relative_to(HERE))] = refs
    assert left == {"fixtures/fp_board/placed.kicad_pcb": ["U10", "U7", "U8", "U9"],
                    "golden/mutants/vcc-cap-return/usbbuck4.kicad_pcb": ["Q98"]}, (
        "a test board's LCSC model is not pinned: copy <LCSC>.json (or .none) "
        "from ~/.cache/hwde/easyeda into tests/fixtures/easyeda_pinned")



def _cy_board(tmp_path, *fps):
    # check_courtyard reads the board through geom, which wants layers
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb\n\t(version 20240108)\n"
                   '\t(layers (0 "F.Cu" signal) (31 "B.Cu" signal)'
                   ' (44 "Edge.Cuts" user))\n' + "".join(fps) + ")\n",
                   encoding="utf-8")
    return pcb

def test_courtyard_skips_a_ref_two_parts_share(tmp_path):
    # #1429: unannotated copies (REF**) share one ref, so both parts' pads
    # were pooled against one courtyard and read as a 50 mm pad span
    import check_courtyard as cc
    tp = pad("1", 0, 0, 1.0, 1.0) + crt("F", -0.75, -0.75, 0.75, 0.75)
    pcb = _cy_board(tmp_path,
                footprint("REF**", "TestPoint:TP", tp, at=(50, 50)),
                footprint("REF**", "TestPoint:TP", tp, at=(100, 50)))
    v, seen = cc.check(pcb)
    assert [x for x in v if x["kind"] == "courtyard_pads"] == []
    assert seen["duplicate_refs"] == ["REF**"]


def test_courtyard_still_flags_a_lone_part_with_pads_outside(tmp_path):
    # the twin: the same part once, with a pad outside its courtyard
    import check_courtyard as cc
    tp = pad("1", 0, 0, 1.0, 1.0) + pad("2", 3, 0, 1.0, 1.0) \
        + crt("F", -0.75, -0.75, 0.75, 0.75)
    pcb = _cy_board(tmp_path, footprint("TP1", "TestPoint:TP", tp, at=(50, 50)))
    v, seen = cc.check(pcb)
    assert [x["refs"] for x in v if x["kind"] == "courtyard_pads"] == [["TP1"]]
    assert seen["duplicate_refs"] == []


def _can(ref, courtyard, at=(50, 50), layer="F"):
    # EasyEDA's CAP-TH_BD10.0-P5.00: two pads 5.08 apart, the can a 10 mm
    # circle on the silk
    body = (pad("1", -2.54, 0, 1.6, 1.6, drill=1.0, kind="thru_hole", shape="circle")
            + pad("2", 2.54, 0, 1.6, 1.6, drill=1.0, kind="thru_hole", shape="circle")
            + f'\t\t(fp_circle (center 0 0) (end 5 0) (stroke (width 0.25) '
              f'(type solid)) (fill none) (layer "{layer}.SilkS"))\n' + courtyard)
    return footprint(ref, "aiee:CAP-TH_BD10.0-P5.00-D1.0-FD", body, at=at,
                     layer=f"{layer}.Cu")


def test_courtyard_round_the_pads_under_a_drawn_can_is_caught(tmp_path):
    # #587: hc-power's cans carried a courtyard round the pads only, and
    # placement put an SO-8 and 1210s under them. The twin: the same can
    # with a circle courtyard round the body is quiet, and so is a part
    # with no body drawn.
    import check_courtyard as cc
    padsonly = crt("F", -3.6, -1.05, 3.6, 1.05)
    circle = ('\t\t(fp_circle (center 0 0) (end 5.3 0) (stroke (width 0.05) '
              '(type solid)) (fill none) (layer "F.CrtYd"))\n')
    tp = pad("1", 0, 0, 1.0, 1.0) + crt("F", -0.75, -0.75, 0.75, 0.75)
    pcb = _cy_board(tmp_path, _can("C1", padsonly),
                    _can("C2", circle, at=(80, 50)),
                    footprint("TP1", "TestPoint:TP", tp, at=(110, 50)))
    v, seen = cc.check(pcb)
    got = [(x["refs"], x["kind"]) for x in v]
    assert got == [(["C1"], "courtyard_body")]
    assert v[0]["body_diameter_mm"] == 10.0 and v[0]["body_outside_mm2"] > 60
    assert seen["with_body"] == 2


def test_courtyard_body_on_the_back_reads_the_back_courtyard(tmp_path):
    import check_courtyard as cc
    padsonly = crt("B", -3.6, -1.05, 3.6, 1.05)
    circle = ('\t\t(fp_circle (center 0 0) (end 5.3 0) (stroke (width 0.05) '
              '(type solid)) (fill none) (layer "B.CrtYd"))\n')
    pcb = _cy_board(tmp_path, _can("C1", padsonly, layer="B"),
                    _can("C2", circle, at=(80, 50), layer="B"))
    v, _ = cc.check(pcb)
    assert [(x["refs"], x["kind"], x["layer"]) for x in v] == \
        [(["C1"], "courtyard_body", "B.CrtYd")]


# --land: a part with no drawing, record, stock footprint or name pitch is
# judged by the package land_batch read from its datasheet

def _land(tmp_path, package="TSSOP-8", pads=8):
    d = tmp_path / "land"
    (d / "ext").mkdir(parents=True)
    (d / "report.json").write_text(json.dumps(
        {"parts": [{"key": "mpn:TPX1234", "status": "kept"}]}), encoding="utf-8")
    (d / "ext" / "TPX1234.json").write_text(json.dumps(
        {"mpn": "TPX1234", "source_pdf": "tpx.pdf",
         "land_pattern": {"package": package, "pad_count": pads}}), encoding="utf-8")
    return d


def test_landed_package_when_nothing_else_judges(tmp_path, stock):
    tssop = {k: (x, y * 0.65 / 1.27) for k, (x, y) in SOIC.items()}
    seven = {k: v for k, v in tssop.items() if k != "6"}
    u = {"Value": "TPX1234"}
    pcb = board(tmp_path,
                footprint("U1", "Mine:U_custom", pads_of(tssop), props=u),
                footprint("U2", "Mine:U_custom", pads_of(SOIC), props=u),
                footprint("U3", "Mine:U_custom", pads_of(seven), props=u),
                footprint("U4", "Mine:U_custom", pads_of(SOIC)))  # not landed
    land = _land(tmp_path)
    v, judged, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert sorted((x["refs"][0], x["kind"]) for x in v) == [
        ("U2", "fp_pitch_vs_landed"), ("U3", "fp_pins_vs_landed")]
    assert all(x["severity"] == "warning" for x in v)
    assert "ext/TPX1234.json" in v[0]["msg"]
    assert judged == {"landed": 3}
    assert sum(len(r) for r in nj.values()) == 1
    # no --land: not judged, as before
    v, judged, _ = g.check(pcb, stock=stock, rows=[])
    assert v == [] and "landed" not in judged


def _shared(tmp_path, shared=True):
    d = tmp_path / "land"
    d.mkdir(parents=True)
    line = {"key": "mpn:LM358X", "status": "not one listing for its Value",
            "gate": "multi_maker"}
    if shared:
        line["shared_land"] = {
            "package": "SOIC-8", "packages": ["SOIC-8", "SOP-8"], "pitch": 1.27,
            "pad_count": 8, "makers": ["Maker A", "Maker B"],
            "listings": [{"lcsc": "C21"}, {"lcsc": "C22"}]}
    (d / "report.json").write_text(json.dumps({"parts": [line]}), encoding="utf-8")
    return d


def test_shared_land_of_several_makers(tmp_path, stock):
    """Planted: two makers both SOIC-8 1.27 mm, the footprint at 0.65 mm:
    loud against the land they share. Quiet twin: the same on 1.27 mm
    pads. Makers that disagree leave no shared land: not judged."""
    tssop = {k: (x, y * 0.65 / 1.27) for k, (x, y) in SOIC.items()}
    u = {"Value": "LM358X"}
    pcb = board(tmp_path,
                footprint("U1", "Mine:U_custom", pads_of(tssop), props=u),
                footprint("U2", "Mine:U_custom", pads_of(SOIC), props=u))
    v, judged, _ = g.check(pcb, stock=stock, rows=[], land=_shared(tmp_path / "a"))
    assert [(x["refs"][0], x["kind"]) for x in v] == [("U1", "fp_pitch_vs_landed")]
    assert "2 makers (Maker A, Maker B)" in v[0]["msg"]
    assert "no maker chosen" in v[0]["msg"]
    assert judged == {"landed": 2}
    v, judged, nj = g.check(pcb, stock=stock, rows=[],
                            land=_shared(tmp_path / "b", shared=False))
    assert v == [] and "landed" not in judged
    assert sum(len(r) for r in nj.values()) == 2


def test_landed_package_that_states_nothing_is_not_judged(tmp_path, stock):
    pcb = board(tmp_path, footprint("U1", "Mine:U_custom", pads_of(SOIC),
                                    props={"Value": "TPX1234"}))
    v, judged, _ = g.check(pcb, stock=stock, rows=[],
                           land=_land(tmp_path, "SMD,3x3mm", None))
    assert v == [] and "landed" not in judged


def _dland(tmp_path, key, package, category=None):
    """A land_batch report with one discrete part landed on the
    discrete_lands row its listing's package (and category) names."""
    import discrete_lands
    r = discrete_lands.row(package, category)
    d = tmp_path / "dland"
    d.mkdir(exist_ok=True)
    (d / "report.json").write_text(json.dumps({"parts": [], "discrete": [
        {"key": key, "status": "landed_discrete", "package": r["name"],
         "mpn": key.removeprefix("mpn:"),
         "discrete_land": discrete_lands.land(r)}]}), encoding="utf-8")
    return d


def _tab_part(tab_w):
    """Three leads 2.3 mm apart across the top and a tab land tab_w wide
    along them below: a SOT-223's (3.8) or a DPAK's (5.8) land."""
    leads = "".join(pad(str(i + 1), -2.3 + 2.3 * i, -3.0, 1.5, 2.0) for i in range(3))
    return leads + pad("4", 0, 3.0, tab_w, 2.0)


def test_a_dpak_part_on_a_sot223_land_is_loud(tmp_path, stock):
    """Planted: AOD4184 listed as TO-252, its 4.57 mm minimum tab on a
    3.8 mm SOT-223 tab land, is an error; the quiet twin on a 5.8 mm
    land passes."""
    v_ = {"Value": "AOD4184"}
    pcb = board(tmp_path,
                footprint("Q1", "Mine:Q_custom", _tab_part(3.8), props=v_),
                footprint("Q2", "Mine:Q_custom", _tab_part(5.8), props=v_,
                          at=(70, 50, 0)))
    land = _dland(tmp_path, "mpn:AOD4184", "TO-252-2(DPAK)")
    v, judged, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["severity"], x["kind"]) for x in v] == [
        ("Q1", "error", "fp_tab_vs_discrete")]
    assert "4.57" in v[0]["msg"] and "3.80" in v[0]["msg"]
    assert "onsemi DPAK-3" in v[0]["msg"]
    assert not any("Q2" in refs for refs in nj.values())


def _sot223_tabpin2(pitch):
    """KiCad's SOT-223-3_TabPin2: leads 1-3 down x=-3.15 `pitch` apart,
    the middle one numbered 2 like the 3.8 mm tab on the other side."""
    leads = "".join(pad(str(i + 1), -3.15, -pitch + pitch * i, 2.0, 1.5)
                    for i in range(3))
    return leads + pad("2", 3.15, 0, 2.0, 3.8)


def test_a_sot223_tabpin2_keeps_its_middle_lead_in_the_pitch_row(tmp_path, stock):
    """The tab rule reaches SOT-223-3_TabPin2 too: only the tab land leaves
    the lead row, so its three leads are judged on pitch. KiCad's 2.30 mm
    passes; the same part at 1.9 mm warns."""
    v_ = {"Value": "AMS1117-3.3"}
    pcb = board(tmp_path,
                footprint("Q1", "Mine:Q_custom", _sot223_tabpin2(1.9), props=v_),
                footprint("Q2", "Mine:Q_custom", _sot223_tabpin2(2.30), props=v_,
                          at=(70, 50, 0)))
    land = _dland(tmp_path, "mpn:AMS1117-3.3", "SOT-223")
    v, _, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["severity"], x["kind"]) for x in v] == [
        ("Q1", "warning", "fp_pitch_vs_discrete")]
    assert not any("Q2" in refs for refs in nj.values())


def test_a_sot223_part_on_a_dpak_land_is_a_warning(tmp_path, stock):
    """The other way round: a SOT-223 part's 3.2 mm tab fits under a DPAK's
    5.8 mm tab land, but a land over 1.5 x the 3.8 mm recommended one is
    drawn for a bigger package."""
    v_ = {"Value": "AMS1117-3.3"}
    pcb = board(tmp_path,
                footprint("Q1", "Mine:Q_custom", _tab_part(5.8), props=v_),
                footprint("Q2", "Mine:Q_custom", _tab_part(3.8), props=v_,
                          at=(70, 50, 0)))
    land = _dland(tmp_path, "mpn:AMS1117-3.3", "SOT-223")
    v, _, _ = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["severity"], x["kind"]) for x in v] == [
        ("Q1", "warning", "fp_tab_vs_discrete")]


def _lamp(drill):
    return (pad("1", 0, 0, 1.8, 1.8, drill=drill, kind="thru_hole")
            + pad("2", 2.54, 0, 1.8, 1.8, drill=drill, kind="thru_hole", shape="circle"))


def test_a_5mm_led_on_half_mm_holes_is_loud(tmp_path, stock):
    """Planted: a 5 mm lamp's 0.5 mm square lead (0.71 mm across) in 0.5 mm
    holes is an error; 0.9 mm holes (the maker's own) pass; 0.8 mm holes
    take the lead but are under IPC-2222A level C's lead + 0.15 mm."""
    v_ = {"Value": "LED5R", "LCSC": "C123456"}
    pcb = board(tmp_path,
                footprint("LED1", "Mine:LED_custom", _lamp(0.5), props=v_),
                footprint("LED2", "Mine:LED_custom", _lamp(0.9), props=v_,
                          at=(70, 50, 0)),
                footprint("LED3", "Mine:LED_custom", _lamp(0.8), props=v_,
                          at=(90, 50, 0)))
    land = _dland(tmp_path, "C123456", "Plugin,D=5mm")
    v, _, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert sorted((x["refs"][0], x["severity"], x["kind"]) for x in v) == [
        ("LED1", "error", "fp_hole_vs_discrete"),
        ("LED3", "warning", "fp_hole_vs_discrete")]
    led1 = next(x for x in v if x["refs"][0] == "LED1")
    assert "0.50 mm" in led1["msg"] and "IPC-2222A" in led1["msg"]
    assert "Kingbright WP7113ID" in led1["msg"]
    assert not any("LED2" in refs for refs in nj.values())


def test_a_discrete_with_no_part_number_is_not_judged(tmp_path, stock):
    """A transistor whose Value is only its symbol name, with no MPN or
    LCSC code, is not landed: its footprint is not judged by a guess."""
    pcb = board(tmp_path, footprint("Q1", "Mine:Q_custom", _tab_part(3.8),
                                    props={"Value": "Q_NMOS_GDS"}))
    land = _dland(tmp_path, "mpn:AOD4184", "TO-252")
    v, judged, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert v == []
    assert any("Q1" in refs for refs in nj.values())


def test_a_lamp_with_no_lead_size_is_not_judged_by_hole(tmp_path, stock):
    """A row that states no lead leaves a lamp's holes unjudged."""
    import discrete_lands
    r = {**discrete_lands.row("Plugin,D=5mm")}
    r.pop("lead")
    lnd = {"mpn": "X", "package": "LED", "land": discrete_lands.land(r)}
    [fp] = g.board_footprints(board(tmp_path, footprint(
        "LED1", "Mine:LED_custom", _lamp(0.5))))
    judged, found = g.discrete_findings(fp, lnd)
    assert judged  # its pad count is still judged
    assert not any(k == "fp_hole_vs_discrete" for _, k, _, _ in found)


def _chip(span, k="1", mark=-1, w=0.8, h=0.95, fn=("K", "A")):
    """A two-pad chip land, pads `span` apart along x, pad `k` wired as the
    cathode (pinfunction fn[0]) and the other as fn[1]; mark -1 draws
    KiCad's LED_0603 "[" silk round pad 1's end, +1 round pad 2's, 0 two
    plain bars along the long sides, None no silk."""
    out = ""
    for num, x in (("1", -span / 2), ("2", span / 2)):
        f = fn[0] if num == k else fn[1]
        out += (f'\t\t(pad "{num}" smd roundrect (at {x:g} 0) (size {w:g} {h:g}) '
                f'(layers "F.Cu" "F.Paste" "F.Mask") (net {num} "n{num}") '
                f'(pinfunction "{f}") (pintype "passive"))\n')

    def line(x0, y0, x1, y1):
        return (f"\t\t(fp_line (start {x0:g} {y0:g}) (end {x1:g} {y1:g}) "
                f'(stroke (width 0.12) (type solid)) (layer "F.SilkS"))\n')
    e = span / 2 + w / 2 + 0.2
    if mark is None:
        return out
    if mark == 0:
        return out + line(-e, -0.735, e, -0.735) + line(-e, 0.735, e, 0.735)
    s = -1 if mark < 0 else 1
    return (out + line(-s * 0.8, -0.735, s * e, -0.735) + line(s * e, -0.735, s * e, 0.735)
            + line(s * e, 0.735, -s * 0.8, 0.735))


LED603 = "LED Indication - Discrete"


def test_an_0603_led_on_an_0805_land_warns(tmp_path, stock):
    """Planted: an 0603 LED on an 0805-span land (1.875 mm, KiCad's
    LED_0805) is a warning: the maker's land is 1.65; KiCad's own LED_0603
    (1.575) passes."""
    v_ = {"Value": "APT1608EC", "LCSC": "C123456"}
    pcb = board(tmp_path,
                footprint("D1", "Mine:LED_custom", _chip(1.875), props=v_),
                footprint("D2", "Mine:LED_custom", _chip(1.575), props=v_,
                          at=(70, 50, 0)))
    land = _dland(tmp_path, "C123456", "0603", LED603)
    v, judged, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["severity"], x["kind"]) for x in v] == [
        ("D1", "warning", "fp_span_vs_discrete")]
    assert "1.65" in v[0]["msg"] and "1.88" in v[0]["msg"]
    assert "Kingbright" in v[0]["msg"]
    assert not any("D2" in refs for refs in nj.values())


def test_an_led_marked_on_its_anode_is_an_error(tmp_path, stock):
    """Planted: KiCad's "[" silk drawn round pad 2 while pad 1 is wired as
    K is an error; the same silk with pad 2 wired as K passes, and two
    plain bars (no mark) warn."""
    v_ = {"Value": "APT1608EC", "LCSC": "C123456"}
    pcb = board(tmp_path,
                footprint("D1", "Mine:LED_custom", _chip(1.575, mark=+1), props=v_),
                footprint("D2", "Mine:LED_custom", _chip(1.575, k="2", mark=+1),
                          props=v_, at=(70, 50, 0)),
                footprint("D3", "Mine:LED_custom", _chip(1.575, mark=0), props=v_,
                          at=(90, 50, 0)),
                footprint("D4", "Mine:LED_custom",
                          _chip(1.575, k="2", mark=-1, fn=("CATHODE", "ANODE")),
                          props=v_, at=(110, 50, 0)))
    land = _dland(tmp_path, "C123456", "LED_0603", LED603)
    v, _, _ = g.check(pcb, stock=stock, rows=[], land=land)
    assert sorted((x["refs"][0], x["severity"], x["kind"]) for x in v) == [
        ("D1", "error", "fp_polarity_vs_discrete"),
        ("D3", "warning", "fp_polarity_vs_discrete"),
        ("D4", "error", "fp_polarity_vs_discrete")]
    d1 = next(x for x in v if x["refs"][0] == "D1")
    assert "pad 1" in d1["msg"] and "marks pad 2" in d1["msg"]


def test_polarity_is_not_judged_without_a_cathode_pin(tmp_path, stock):
    """Pads wired with no K/CATHODE pinfunction (a board from a library with
    numbered pins only) leave the mark unjudged, not guessed."""
    import discrete_lands
    lnd = {"mpn": "X", "package": "0603",
           "land": discrete_lands.land(discrete_lands.row("0603", LED603))}
    [fp] = g.board_footprints(board(tmp_path, footprint(
        "D1", "Mine:LED_custom", _chip(1.575, mark=+1, fn=("1", "2")))))
    judged, found = g.discrete_findings(fp, lnd)
    assert judged and found == []


def test_an_0603_tvs_is_not_landed_as_an_led(tmp_path):
    """The LED rows name their category: an 0603 TVS diode's listing does
    not land on them."""
    import discrete_lands
    assert discrete_lands.row("0603", "ESD and Surge Protection (TVS/ESD)") is None
    assert discrete_lands.row("0603", "LED Indication - Discrete")["name"].startswith("LED 0603")
    assert discrete_lands.row("0402", "LED Indication - Discrete")["name"].startswith("LED 0402")


def test_a_dfn1006_diode_on_an_0402_land_warns(tmp_path, stock):
    """Planted: a DFN1006-2 (SOD-882) diode on KiCad's LED_0402 land (0.97
    mm span) warns: Diodes' suggested land is 0.70; KiCad's
    D_SOD-882 (0.70) passes, and no polarity is asked of it."""
    v_ = {"Value": "ESD5Z", "LCSC": "C123456"}
    pcb = board(tmp_path,
                footprint("D1", "Mine:D_custom", _chip(0.97, w=0.5, h=0.6, mark=None),
                          props=v_),
                footprint("D2", "Mine:D_custom", _chip(0.70, w=0.6, h=0.7, mark=None),
                          props=v_, at=(70, 50, 0)))
    land = _dland(tmp_path, "C123456", "DFN1006-2(0402)")
    v, _, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["severity"], x["kind"]) for x in v] == [
        ("D1", "warning", "fp_span_vs_discrete")]
    assert not any("D2" in refs for refs in nj.values())


def _sot89(pitch, tab_w=1.75):
    """KiCad's SOT-89-3 shape: leads 1-3 down x=-1.95 `pitch` apart, and
    the tab numbered 2 like the middle lead, as its own larger pad."""
    leads = "".join(pad(str(i + 1), -1.95, -pitch + pitch * i, 1.475, 0.9)
                    for i in range(3))
    return leads + pad("2", 0.6, 0, 2.7, tab_w)


def test_a_sot89_keeps_its_middle_lead_in_the_pitch_row(tmp_path, stock):
    """Planted: a SOT-89 whose tab is numbered 2 like its middle lead: the
    tab land alone leaves the lead row, so a 1.27 mm lead pitch is still
    caught (and a 1.5 mm one passes)."""
    v_ = {"Value": "BCX56", "LCSC": "C123456"}
    pcb = board(tmp_path,
                footprint("Q1", "Mine:Q_custom", _sot89(1.27), props=v_),
                footprint("Q2", "Mine:Q_custom", _sot89(1.5), props=v_,
                          at=(70, 50, 0)))
    land = _dland(tmp_path, "C123456", "SOT-89-3")
    v, _, nj = g.check(pcb, stock=stock, rows=[], land=land)
    assert [(x["refs"][0], x["kind"]) for x in v] == [("Q1", "fp_pitch_vs_discrete")]
    assert not any("Q2" in refs for refs in nj.values())


def _round_row(square, n=3, drill=1.0, numbers=None):
    numbers = numbers or [str(i + 1) for i in range(n)]
    return "".join(pad(k, 2.54 * i, 0, 1.7, 1.7, drill=drill,
                       kind="thru_hole" if drill else "smd",
                       shape="rect" if i in square else "circle")
                   for i, k in enumerate(numbers))


def test_the_square_pad_marks_pin_1(tmp_path, stock):
    """A part with no stock footprint to hold it to: its square pad is pin 1's mark."""
    def found(*fps):
        return [v for v in g.check(board(tmp_path, *fps), stock=stock, rows=[])[0]
                if v["kind"] == "fp_square_pad_not_pin1"]

    wrong = footprint("U1", "mine:module", _round_row({2}), at=(10, 50))
    right = [footprint(r, "mine:module", _round_row({0}), at=(x, 50))
             for r, x in (("U2", 30), ("U3", 50))]
    (v,) = found(wrong, *right)
    assert (v["refs"], v["severity"], v["pad"], v["like"]) == (["U1"], "warning", "3",
                                                              ["U2", "U3"])
    assert "U2, U3 with the same footprint have it on pad 1" in v["msg"]
    (v,) = found(wrong)
    assert v["like"] == [] and "same footprint" not in v["msg"]
    # pads without a hole, none or two square, no pad 1, the two shell legs of a jack
    for quiet in (_round_row({2}, drill=None), _round_row(set()), _round_row({1, 2}),
                  _round_row({1}, 2, numbers=["A", "K"]),
                  _round_row({3, 4}, numbers=["1", "2", "3", "4", "4"])):
        assert found(footprint("U1", "mine:module", quiet)) == []


def test_one_finding_for_a_header_numbered_from_the_other_end(tmp_path, stock8):
    st, _ = stock8
    rev = {str(8 - i): (0.0, 2.54 * i) for i in range(8)}
    pcb = board(tmp_path, footprint("J2", f"Connector_PinHeader_2.54mm:{HDR8}", _hdr8(rev)))
    assert [v["kind"] for v in g.check(pcb, stock=st, rows=[])[0]] == ["fp_pin1_mark_vs_number"]
