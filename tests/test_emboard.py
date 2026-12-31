"""lib/emboard.py (#455): a board's copper as an openEMS N-port deck.

Hermetic: the stack's z from the board's stackup, extraction per layer and
net (barrels, lumped parts), the deck's guards against the three openEMS
traps hit on hw-lab vna-verify (sheet planes off the mesh are refused, MUR
not PML, a pulse without DC), ports found from the copper, the readers on
synthetic probe data, and the closed forms.

Live (test-slow, skipped without the IIC-OSIC tree): known answers on a
synthetic 2-layer coupon, 0.5 mm of er 4.4 under a 50 ohm (quasi-static)
line:
  - a 30 mm thru matches the ABCD of the line with impedance.py's Z0 and
    eps_eff: |S21| within 0.1 dB, Z0 back from S within 3%, |S11| under
    -25 dB from f_max/10 to f_max; the S21 phase within 1.5% of beta*l and
    eps_eff within 2.5% from f_max/5 (below, beta*l is too small to read);
  - an open stub 13 mm from the line's centre notches within 2% of
    c / (4 (L + dL_open) sqrt(eps_eff));
  - a planted mutant (the line drawn twice as wide) reads Z0 more than 20%
    off 50 ohm: the thru's own check fails on it;
  - a bare 8 mm coupled pair (w 0.2718, s 0.20 over 0.2444 of er 3.91), its
    feeds read as pairs: odd and even Z and eps_eff within 5% of the 2D
    field solve at zero copper thickness (as the deck draws copper), SDD11
    within 1.5 dB and SDD21 within 0.05 dB of the modal line, passive and
    reciprocal; the old read, one line per feed, misses SDD11 by over 5 dB.
"""
from __future__ import annotations

import cmath
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sim_solve  # noqa: E402
from lib import emboard as eb  # noqa: E402
from lib import emsolve as em  # noqa: E402
from lib import impedance as imp  # noqa: E402
from lib import solvers  # noqa: E402

HAVE_TREE = solvers.toolchain_root() is not None
live = pytest.mark.skipif(not HAVE_TREE, reason="no IIC-OSIC-TOOLS tree")

H, ER = 0.5, 4.4
W50 = 0.9592          # impedance.solve_width(50, 0.5, 1e-4, 4.4, mask=None)


def coupon(path: Path, w=W50, length=30.0, stub=None, ymid=10.0, extra="") -> list:
    """A microstrip thru on F.Cu over a filled B.Cu ground (2 layers, H of
    ER), optionally with an open stub `stub` mm long from the line's centre
    at its middle. Returns the region to cut."""
    segs = [f'(segment (start 0 {ymid}) (end {length} {ymid}) (width {w}) (layer "F.Cu") (net 1))']
    if stub:
        segs.append(f'(segment (start {length / 2} {ymid}) (end {length / 2} {ymid + stub}) '
                    f'(width {w}) (layer "F.Cu") (net 1))')
    y1 = ymid + (stub or 0) + 10
    fill = f'(pts (xy -10 0) (xy {length + 10} 0) (xy {length + 10} {y1}) (xy -10 {y1}))'
    path.write_text(f'''(kicad_pcb (version 20240108) (generator test)
  (general (thickness {H + 0.07}))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
    (layer "dielectric 1" (type "core") (thickness {H}) (material "FR4") (epsilon_r {ER}))
    (layer "B.Cu" (type "copper") (thickness 0.035))))
  (net 0 "") (net 1 "RF") (net 2 "GND")
  {chr(10).join(segs)}
  {extra}
  (zone (net 2) (net_name "GND") (layer "B.Cu") (hatch edge 0.5)
    (connect_pads (clearance 0.2)) (min_thickness 0.2)
    (fill yes) (polygon {fill})
    (filled_polygon (layer "B.Cu") {fill}))
)
''')
    return [0, 0, length, y1]


def stub_coupon(path: Path, w=2.853, h=1.53, er=4.5, length=10.0, stub=16.07) -> list:
    """A square-ended open stub `stub` mm from the line's edge, as rf-kit's F5
    is drawn: a line `length` long on another laminate, the stub a filled zone
    of the line's net (a track's round end would add w/2 of arc)."""
    global H, ER
    keep = H, ER
    H, ER = h, er
    x0, x1, y0, y1 = length / 2 - w / 2, length / 2 + w / 2, 10 + w / 2, 10 + w / 2 + stub
    pts = f'(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))'
    extra = (f'(zone (net 1) (net_name "RF") (layer "F.Cu") (hatch edge 0.5) (fill yes) (polygon {pts}) '
             f'(filled_polygon (layer "F.Cu") {pts}))')
    try:
        reg = coupon(path, w=w, length=length, extra=extra)
    finally:
        H, ER = keep
    return [reg[0], reg[1], reg[2], y1 + 6]


def pair_coupon(path: Path, w=0.2718, s=0.20, h=0.2444, er=3.91, length=8.0, ymid=2.0, extra=""):
    """A bare edge-coupled pair (nets P and N) on F.Cu over a filled B.Cu
    ground, with whatever `extra` adds. Returns the region and the two lines' y."""
    yp, yn = ymid + (w + s) / 2, ymid - (w + s) / 2
    y1 = 2 * ymid
    fill = f'(pts (xy -10 0) (xy {length + 10} 0) (xy {length + 10} {y1}) (xy -10 {y1}))'
    path.write_text(f'''(kicad_pcb (version 20240108) (generator test)
  (general (thickness {h + 0.07}))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
    (layer "dielectric 1" (type "core") (thickness {h}) (material "FR4") (epsilon_r {er}))
    (layer "B.Cu" (type "copper") (thickness 0.035))))
  (net 0 "") (net 1 "P") (net 2 "GND") (net 3 "N") (net 4 "AUX")
  (segment (start 0 {yp}) (end {length} {yp}) (width {w}) (layer "F.Cu") (net 1))
  (segment (start 0 {yn}) (end {length} {yn}) (width {w}) (layer "F.Cu") (net 3))
  {extra}
  (zone (net 2) (net_name "GND") (layer "B.Cu") (hatch edge 0.5)
    (connect_pads (clearance 0.2)) (min_thickness 0.2)
    (fill yes) (polygon {fill})
    (filled_polygon (layer "B.Cu") {fill}))
)
''')
    return [0, 0, length, y1], yp, yn


CPWG4 = '''(kicad_pcb (version 20240108) (generator test)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)
    (44 "Edge.Cuts" user))
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
    (layer "dielectric 1" (type "prepreg") (thickness 0.2) (epsilon_r 3.9))
    (layer "In1.Cu" (type "copper") (thickness 0.015))
    (layer "dielectric 2" (type "core") (thickness 1.0) (epsilon_r 4.4))
    (layer "In2.Cu" (type "copper") (thickness 0.015))
    (layer "dielectric 3" (type "prepreg") (thickness 0.2) (epsilon_r 3.9))
    (layer "B.Cu" (type "copper") (thickness 0.035))))
  (net 0 "") (net 1 "RF") (net 2 "GND")
  (segment (start 0 5) (end 20 5) (width 0.4) (layer "F.Cu") (net 1))
  (via (at 8 3.6) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))
  (via (at 12 6.4) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))
  (footprint "t:R0402" (layer "F.Cu") (at 15 8)
    (property "Reference" "R1")
    (pad "1" smd rect (at -0.5 0) (size 0.5 0.6) (layers "F.Cu") (net 1 "RF"))
    (pad "2" smd rect (at 0.5 0) (size 0.5 0.6) (layers "F.Cu") (net 2 "GND")))
  (zone (net 2) (net_name "GND") (layer "F.Cu") (hatch edge 0.5) (fill yes)
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 4.45) (xy 0 4.45)))
    (filled_polygon (layer "F.Cu") (pts (xy 0 5.55) (xy 14 5.55) (xy 14 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu") (pts (xy 16 5.55) (xy 20 5.55) (xy 20 10) (xy 16 10))))
  (zone (net 2) (net_name "GND") (layer "In1.Cu") (hatch edge 0.5) (fill yes)
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (zone (net 2) (net_name "GND") (layer "B.Cu") (hatch edge 0.5) (fill yes)
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
)
'''


@pytest.fixture
def cpwg4(tmp_path):
    p = tmp_path / "cpwg.kicad_pcb"
    p.write_text(CPWG4)
    return p


# ---------------------------------------------------------------- stack, extract

def test_stack_z_from_the_board_stackup(cpwg4):
    g = eb.extract(cpwg4, [0, 0, 20, 10])
    st = eb.Stack.from_dict(g["stack"])
    assert st.layers == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert st.z == pytest.approx({"B.Cu": 0.0, "In2.Cu": 0.2, "In1.Cu": 1.2, "F.Cu": 1.4})
    assert [s[2] for s in st.slabs] == [3.9, 4.4, 3.9]
    assert st.gap("F.Cu", "In1.Cu") == pytest.approx(0.2)
    assert st.er_between("F.Cu", "B.Cu") == pytest.approx((0.2 * 3.9 * 2 + 1.0 * 4.4) / 1.4)


def test_extract_copper_per_layer_and_net_barrels_and_parts(cpwg4):
    g = eb.extract(cpwg4, [0, 0, 20, 10], parts={"R1": 49.9})
    keys = {(c["layer"], c["net"]) for c in g["copper"]}
    assert {("F.Cu", "RF"), ("F.Cu", "GND"), ("In1.Cu", "GND"), ("B.Cu", "GND")} <= keys
    in2 = [c for c in g["copper"] if c["layer"] == "In2.Cu"]
    assert len(in2) == 2 and all(c["net"] == "GND" for c in in2)     # the vias' rings only
    assert len(g["drills"]) == 2 and all(d["top"] == "F.Cu" and d["bot"] == "B.Cu" for d in g["drills"])
    (r,) = g["lumped"]
    assert r["axis"] == "x" and r["lo"] == pytest.approx(14.75) and r["hi"] == pytest.approx(15.25)
    assert r["w"] == pytest.approx(0.6) and r["r"] == 49.9 and r["layer"] == "F.Cu"
    json.dumps(g)       # plain data


# ---------------------------------------------------------------- deck

def _deck(cpwg4, **kw):
    g = eb.extract(cpwg4, [0, 0, 20, 10], parts={"R1": 49.9})
    return eb.deck(g, ["0,5,-x", "20,5,+x"], 6e9, **kw)


def test_deck_pins_every_sheet_plane_and_refuses_one_off_the_mesh(cpwg4):
    csx, where = _deck(cpwg4)
    zs = sorted(csx.lines["z"])
    for z in (0.0, 0.2, 1.2, 1.4):
        assert any(abs(v - z) < 1e-9 for v in zs)
    assert csx.sheets_off_mesh() == []
    root = ET.fromstring(csx.xml())
    elev = {float(p.get("Elevation")) for p in root.iter("Polygon")}
    assert elev == {1.4, 1.2, 0.2, 0.0}
    # trap 1: a sheet whose plane lost its mesh line is refused, not dropped
    csx.lines["z"].discard(1.2)
    assert ("copper", "z", 1.2) in csx.sheets_off_mesh()
    with pytest.raises(ValueError, match="off every mesh line"):
        csx.xml()


def test_every_post_holds_a_mesh_line_at_any_feed_spacing(cpwg4):
    # at 5 GHz the feed's lines are 0.6 mm apart and a post is 0.3 mm wide: 8 of
    # the 20 fell between lines, with no vertical edge and no openEMS warning
    g = eb.extract(cpwg4, [0, 0, 20, 10], parts={"R1": 49.9})
    for f_max in (5e9, 6e9, 10e9):
        for refine in (1.0, 1.5):
            csx, _ = eb.deck(g, ["0,5,-x", "20,5,+x"], f_max, refine=refine)
            assert csx.sheets_off_mesh() == []


def test_a_solid_box_between_mesh_lines_is_refused(cpwg4):
    csx, _ = _deck(cpwg4)
    xs = sorted(csx.lines["x"])
    gap = max(zip(xs, xs[1:]), key=lambda ab: ab[1] - ab[0])
    mid = sum(gap) / 2
    csx.box("barrels", (mid - 1e-3, 1.0, 0.0), (mid + 1e-3, 1.1, 1.4), prio=20)
    assert ("barrels", "x", pytest.approx(mid - 1e-3)) in csx.sheets_off_mesh()
    with pytest.raises(ValueError, match="off every mesh line"):
        csx.xml()


def test_a_wire_a_hair_off_its_line_is_refused(cpwg4):
    # a wire 1e-7 off a line is dropped by CSXCAD (thread em-tools)
    csx, _ = _deck(cpwg4)
    x = sorted(csx.lines["x"])[3] + 1e-7
    csx.box("barrels", (x, 1.0, 0.0), (x, 1.1, 1.4), prio=20)
    assert ("barrels", "x", pytest.approx(x)) in csx.sheets_off_mesh()


def test_deck_uses_mur_and_a_pulse_without_dc(cpwg4):
    csx, _ = _deck(cpwg4)
    root = ET.fromstring(csx.xml())
    bc = root.find(".//BoundaryCond").attrib
    assert not any("PML" in v for v in bc.values())                  # trap 2
    assert bc["zmin"] == "PEC" and bc["xmin"] == "MUR"
    ex = root.find(".//Excitation").attrib
    assert ex["Type"] == "10" and float(ex["f0"]) == 6e9            # trap 3: f0 = f_max
    fn = ex["Function"]
    # the derivative of a Gaussian integrates to zero: no DC
    tau = 1 / (2 * math.pi * 6e9 / 2.5)
    vals = [eval(fn.replace("^", "**").replace("exp", "math.exp"), {"math": math, "t": k * tau / 50})
            for k in range(0, 1000)]
    assert abs(sum(vals)) < 1e-5 * sum(abs(v) for v in vals)   # the pulse starts at 5 tau
    assert max(vals) > 0.5


def test_ports_find_net_width_reference_and_carry_the_feed(cpwg4):
    csx, where = _deck(cpwg4)
    p0, p1 = where["ports"]
    assert p0["net"] == "RF" and p0["w"] == pytest.approx(0.4, abs=0.01)
    assert p0["ref"] == "In1.Cu" and p0["h"] == pytest.approx(0.2) and p0["er"] == pytest.approx(3.9)
    root = ET.fromstring(csx.xml())
    # the feed carries F.Cu signal + coplanar ground and the In1 plane out
    # past the region: copper beyond x < 0 on F.Cu and In1
    def reaches(z):
        return min(float(v.get("X1")) for p in root.iter("Polygon") if float(p.get("Elevation")) == z
                   for v in p.iter("Vertex"))
    assert reaches(1.4) < -5 and reaches(1.2) < -5
    names = {e.get("Name") for e in root.iter() if e.get("Name")}
    assert {"src0", "port0", "port1", "R_R1", "barrels"} <= names and "src1" not in names
    assert {f"p{k}{t}{j}" for k in (0, 1) for t, n in (("u", 3), ("i", 2)) for j in range(n)} <= names
    # coplanar ground stitched to In1 along each feed, plus the 2 vias
    barrels = [b for p in root.iter("Metal") if p.get("Name") == "barrels" for b in p.iter("Box")]
    assert len(barrels) > 2 + 4
    for pr in where["ports"]:
        d = pr["dist"]
        assert d[1] - d[0] == pytest.approx(d[2] - d[1], abs=1e-5)


def test_no_stitch_post_lands_on_another_ports_line(tmp_path):
    """A pair's partner crosses the port's edge on the port's layer like a
    coplanar ground does; a post on it shorts that line to the plane (every
    feed read as a near short). Only nets that are no port's get posts."""
    pair = CPWG4.replace('(net 0 "") (net 1 "RF") (net 2 "GND")',
                         '(net 0 "") (net 1 "RF") (net 2 "GND") (net 3 "RF_N")')
    pair = pair.replace('(segment (start 0 5) (end 20 5) (width 0.4) (layer "F.Cu") (net 1))',
                        '(segment (start 0 5) (end 20 5) (width 0.4) (layer "F.Cu") (net 1))\n'
                        '  (segment (start 0 5.6) (end 20 5.6) (width 0.4) (layer "F.Cu") (net 3))')
    # no F.Cu ground pour: the partner is the only other copper at the edge
    pair = re.sub(r'\(zone \(net 2\) \(net_name "GND"\) \(layer "F\.Cu"\).*?\n  \(zone',
                  '(zone', pair, flags=re.S)
    f = tmp_path / "pair.kicad_pcb"
    f.write_text(pair)
    g = eb.extract(f, [0, 0, 20, 10], parts={"R1": 49.9})
    csx, where = eb.deck(g, ["0,5,-x,F.Cu,0.4", "0,5.6,-x,F.Cu,0.4"], 6e9)
    assert [pr["net"] for pr in where["ports"]] == ["RF", "RF_N"]
    root = ET.fromstring(csx.xml())
    for b in (b for p in root.iter("Metal") if p.get("Name") == "barrels" for b in p.iter("Box")):
        p1, p2 = b.find("P1"), b.find("P2")
        y0, y1 = sorted((float(p1.get("Y")), float(p2.get("Y"))))
        if max(float(p1.get("X")), float(p2.get("X"))) < 0:      # on a feed
            for yc in (5.0, 5.6):
                assert not (y0 < yc + 0.2 and y1 > yc - 0.2), (yc, y0, y1)


def test_port_errors_name_the_problem(cpwg4):
    g = eb.extract(cpwg4, [0, 0, 20, 10])
    with pytest.raises(ValueError, match="crosses the region edge"):
        eb.deck(g, ["0,4.6,-x", "20,5,+x"], 6e9)      # in the gap beside the strip
    with pytest.raises(ValueError, match="DIR"):
        eb.Port.parse("0,5,x")


def test_mesh_smoothing_keeps_pins_and_grades():
    ls = eb.merge_lines([0, 0.01, 0.5, 0.52, 3], 0.05, pinned=[0.52])
    assert 0.52 in ls and 0.5 not in ls and 0.01 not in ls
    sm = eb.smooth_lines([0, 0.1, 0.2, 10], 1.0, 1.4)
    d = [b - a for a, b in zip(sm, sm[1:])]
    assert max(d) <= 1.0 + 1e-9
    assert all(b <= 1.4 * a + 1e-6 for a, b in zip(d, d[1:]))


def test_merge_lines_a_feed_wins_over_a_pinned_neighbour():
    """Between two pinned lines the later is dropped: a port's feed behind a
    conductor-edge line drove nothing and the run ended in 0/0 (#904)."""
    assert eb.merge_lines([0, 3], 0.21, pinned=[1.0, 1.1]) == [0, 1.0, 3]
    assert eb.merge_lines([0, 3], 0.21, pinned=[1.0], first=[1.1]) == [0, 1.1, 3]
    assert eb.merge_lines([0, 3], 0.21, pinned=[1.2], first=[1.1]) == [0, 1.1, 3]
    ls = eb.mesh_axis([], [(0.0, 3.0)], -5.0, 8.0, 0.35, 2.0, pinned=[1.0],
                      edges=[(0.95, 1.2)], min_step=0.21, first=[1.1])
    assert 1.1 in ls


# ---------------------------------------------------------------- readers

def _write_probe(path, phasor, f, t):
    import numpy as np
    v = np.real(phasor * np.exp(2j * math.pi * f * t)) * np.hanning(t.size)
    path.write_text("% t v\n" + "\n".join(f"{x:.6e}\t{y:.12e}" for x, y in zip(t, v)))


def test_port_vi_moves_v_and_i_to_the_plane_whatever_the_feed_z(tmp_path):
    """Probe data of a 30 ohm feed carrying a known incident and reflected
    wave: V and I come back at the plane, and the 50 ohm waves from them."""
    import numpy as np
    f, eps, zf = 2e9, 3.0, 30.0
    g = 1j * 2 * math.pi * f * math.sqrt(eps) / em.C0
    a, b = 1.0 * cmath.exp(0.3j), 0.4 * cmath.exp(-1.0j)
    t = np.arange(0, 60e-9, 2e-12)
    s = [4.5, 6.0, 7.5]
    where = {"ports": [{"dist": s}]}
    for j, sj in enumerate(s):
        x = sj * 1e-3
        _write_probe(tmp_path / f"p0u{j}", a * cmath.exp(g * x) + b * cmath.exp(-g * x), f, t)
    for j, sj in enumerate([5.25, 6.75]):
        x = sj * 1e-3
        _write_probe(tmp_path / f"p0i{j}", (a * cmath.exp(g * x) - b * cmath.exp(-g * x)) / zf, f, t)
    (r,) = eb.port_vi(tmp_path, where, 0, [f])
    assert abs(r["z"]) == pytest.approx(zf, rel=1e-3)
    # (the DFT of a windowed record scales both alike)
    assert abs(r["i"] / r["v"] - (a - b) / zf / (a + b)) < 1e-5
    ((a50, b50),), = eb.waves(tmp_path, where, [f])
    gl = ((a + b) - 50 * (a - b) / zf) / ((a + b) + 50 * (a - b) / zf)
    assert abs(b50 / a50 - gl) < 1e-3


def test_port_vi_gamma_survives_a_tail_at_a_small_beta_d(tmp_path):
    """#585: a 600 MHz wave over 1.5 mm probes (beta*d 0.03) with a little
    noise. A second difference of the voltages reads noise like this as a
    loss of order 1 /m on a lossless line, and sigma_max 1.002 on a thru."""
    import numpy as np
    f, eps, zf = 0.6e9, 3.34, 50.0
    g = 1j * 2 * math.pi * f * math.sqrt(eps) / em.C0
    t = np.arange(0, 40e-9, 2e-11)
    env = np.hanning(t.size)    # long enough that the -f image stays out of the DFT
    s = [4.5, 6.0, 7.5]
    where = {"ports": [{"dist": s}]}
    rng = np.random.default_rng(585)

    def write(name, phasor, scale=1.0):
        v = np.real(phasor * np.exp(2j * math.pi * f * t)) * env + 1e-3 * scale * rng.standard_normal(t.size)
        (tmp_path / name).write_text("% t v\n" + "\n".join(f"{x:.6e}\t{y:.12e}" for x, y in zip(t, v)))

    for j, sj in enumerate(s):
        write(f"p0u{j}", cmath.exp(g * sj * 1e-3))
    for j, sj in enumerate([5.25, 6.75]):
        write(f"p0i{j}", cmath.exp(g * sj * 1e-3) / zf, 1 / zf)     # as in a record: the same to both
    (r,) = eb.port_vi(tmp_path, where, 0, [f])
    assert r["gamma"].imag == pytest.approx(g.imag, rel=0.01)   # acosh: 4 % off


def test_deck_sets_its_own_run_length(cpwg4):
    """#585: openEMS tests endCriteria only every 4 s of wall clock, so the
    energy can't be what ends a run, or the load picks the record's length."""
    a, _ = _deck(cpwg4)
    assert a.fdtd["endCriteria"] == eb.RUN_ALL_STEPS
    assert 'endCriteria="1e-300"' in a.xml()
    assert a.fdtd["NumberOfTimesteps"] < eb.STEPS_MAX
    assert a.fdtd["NumberOfTimesteps"] == _deck(cpwg4)[0].fdtd["NumberOfTimesteps"]


def test_record_steps_cover_the_pulse_and_the_trips():
    lines = {"x": [0.0, 40.0], "y": [0.0, 30.0], "z": [0.0, 1.0]}
    n = eb.record_steps(lines, 6e9, 4.0)
    dt = 1e-3 / (em.C0 * math.sqrt(1 / 40 ** 2 + 1 / 30 ** 2 + 1))
    want = 10 * 2.5 / (2 * math.pi * 6e9) + eb.RECORD_TRANSITS * 50e-3 * 2 / em.C0
    assert n * dt == pytest.approx(want, rel=1e-3)
    assert eb.record_steps({**lines, "z": [0.0, 1e-3]}, 6e9, 4.0) == eb.STEPS_MAX


def _ring(path, tail):
    """Port probes that peak at 1 and hold `tail` in the record's last tenth."""
    for k in (0, 1):
        for j in range(3):
            rows = [(i * 1e-11, 1.0 if i == 5 else (tail if i >= 90 else 0.0)) for i in range(100)]
            (path / f"p{k}u{j}").write_text("% t v\n" + "\n".join(f"{a:.6e}\t{b:.12e}" for a, b in rows))


def test_record_tail(tmp_path):
    where = {"ports": [{}, {}]}
    _ring(tmp_path, 2e-3)
    assert eb.record_tail(tmp_path, where) == pytest.approx(2e-3, rel=1e-6)


@pytest.mark.parametrize("quiet_at, limit, want", [(400, 1600, [100, 200, 400]), (None, 700, [100, 200, 400, 700])])
def test_a_record_grows_until_quiet_or_the_limit(tmp_path, monkeypatch, quiet_at, limit, want):
    from lib import solvers
    seen = []

    class Deck:
        def __init__(self):
            self.fdtd = {"NumberOfTimesteps": 100}

        def xml(self):
            return "<x/>"
    deck = Deck()

    def fake(tool, argv, cwd, timeout):
        n = deck.fdtd["NumberOfTimesteps"]
        seen.append(n)
        _ring(Path(cwd), 1e-4 if quiet_at and n >= quiet_at else 5e-3)
    monkeypatch.setattr(solvers, "run", fake)
    tail = eb.run_until_quiet(deck, {"ports": [{}, {}]}, tmp_path, limit)
    assert seen == want
    assert tail == pytest.approx(1e-4 if quiet_at else 5e-3)


def test_cli_board_fails_a_run_cut_off_while_it_rings(tmp_path, monkeypatch, capsys):
    """An S with a clean quality check still fails when its record was cut."""
    pcb = tmp_path / "t.kicad_pcb"
    reg = coupon(pcb)
    freqs, got = [1e9, 2e9, 3e9], {}

    def fake(rang):
        def f(geo, ports, f_max, f_min=None, points=201, **kw):
            got.update(kw)
            return {"freqs": freqs, "S": eb.line_s(freqs, 50.0, 3.3, 30.0),
                    "ports": [{"x": 0, "y": 10, "dir": "-x", "layer": "F.Cu", "ref": "B.Cu", "net": "RF",
                               "w": W50, "h": H, "er": ER}] * 2,
                    "runs": [{"excite": 0, "cells": 1, "seconds": 1, "z_feed": [50, 50], "steps": 200000,
                              "tail": 1e-4 if rang else 4.8e-3, "rang_down": rang}]}
        return f
    args = ["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)), "--port", "0,10,-x",
            "--port", "30,10,+x", "--symmetric", "--points", "3", "--no-converge", "--loss", "none"]
    monkeypatch.setattr(eb, "study", fake(True))
    assert sim_solve.main(args) == 0
    assert "steps_max" not in got
    monkeypatch.setattr(eb, "study", fake(False))
    capsys.readouterr()
    assert sim_solve.main(args + ["--steps-max", "400000"]) == 1
    assert got["steps_max"] == 400000
    err = capsys.readouterr().err
    assert "cut off at 200000 steps" in err and "--loss deck" in err


def test_study_doubles_a_record_that_is_still_ringing(tmp_path, monkeypatch):
    pcb = tmp_path / "t.kicad_pcb"
    geo = eb.extract(pcb, coupon(pcb))
    seen = []

    def run(tool, args, cwd=None, timeout=None):
        seen.append(int(re.search(r'NumberOfTimesteps="(\d+)"', (Path(cwd) / "deck.xml").read_text()).group(1)))
        _ring(Path(cwd), 1e-2 if len(seen) == 1 else 1e-5)

    class Done(Exception):
        pass

    def read_feed(*a, **k):
        raise Done

    monkeypatch.setattr(solvers, "run", run)
    monkeypatch.setattr(eb, "read_feed", read_feed)
    with pytest.raises(Done):
        eb.study(geo, ["0,10,-x", "30,10,+x"], 6e9, 0.6e9, 3, symmetric=True)
    assert seen == [seen[0], 2 * seen[0]]


def _stubdeck(tmp_path, **kw):
    pcb = tmp_path / "s.kicad_pcb"
    geo = eb.extract(pcb, stub_coupon(pcb))
    return eb.deck(geo, ["0,10,-x", "10,10,+x"], 5e9, **kw), geo


def _dip(tmp_path):
    """A 50 ohm line that starts and ends on F.Cu and runs 10 mm on B.Cu between two vias."""
    s = CPWG4.replace('(segment (start 0 5) (end 20 5) (width 0.4) (layer "F.Cu") (net 1))',
                      '(segment (start 0 5) (end 5 5) (width 0.4) (layer "F.Cu") (net 1))'
                      '(zone (net 1) (net_name "RF") (layer "B.Cu") (filled_polygon (layer "B.Cu") '
                      '(pts (xy 4.7 4.6) (xy 15.3 4.6) (xy 15.3 5.4) (xy 4.7 5.4))))'
                      '(segment (start 15 5) (end 20 5) (width 0.4) (layer "F.Cu") (net 1))'
                      '(via (at 5 5) (size 0.45) (drill 0.2) (layers "F.Cu" "B.Cu") (net 1))'
                      '(via (at 15 5) (size 0.45) (drill 0.2) (layers "F.Cu" "B.Cu") (net 1))')
    head, z = s.rsplit('(filled_polygon (layer "B.Cu")', 1)
    s = (head + '(filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 4) (xy 0 4)))'
         '(filled_polygon (layer "B.Cu")' + z.replace("(xy 0 0) (xy 20 0)", "(xy 0 6) (xy 20 6)"))
    # the inner ground clears both vias
    hole = "(xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)"
    cut = ("(xy 0 0) (xy 20 0) (xy 20 10) (xy 15.5 10) (xy 15.5 4.2) (xy 14.5 4.2) (xy 14.5 10) "
           "(xy 5.5 10) (xy 5.5 4.2) (xy 4.5 4.2) (xy 4.5 10) (xy 0 10)")
    i = s.index('(filled_polygon (layer "In1.Cu")')
    p = tmp_path / "dip.kicad_pcb"
    p.write_text(s[:i] + s[i:].replace(hole, cut, 1))
    return eb.extract(p, [0, 0, 20, 10])


def test_a_net_that_dips_to_the_back_is_not_shorted_by_the_floor(tmp_path):
    """Both ports on F.Cu, the line on B.Cu between two vias: the metal floor lay on the
    trace, and its edges had no thirds cells (optics-rig QSFP-DD loop 6)."""
    csx, w = eb.deck(_dip(tmp_path), ["0,5,-x", "20,5,+x"], 6e9)
    assert w["floor"] == "open" and csx.bc[4] == "MUR" and min(csx.lines["z"]) < 0
    ys = sorted(csx.lines["y"])
    for edge, s_in in ((4.6, 1), (5.4, -1)):        # the B.Cu trace, 0.8 mm wide: a third of its cell on the metal
        i = next(i for i, v in enumerate(ys) if v > edge)
        a, b = ys[i - 1], ys[i]
        on = (b - edge if s_in > 0 else edge - a) / (b - a)
        assert on == pytest.approx(1 / 3, abs=0.02), (edge, a, b)
    # a floor asked for by name still wins
    assert eb.deck(_dip(tmp_path), ["0,5,-x", "20,5,+x"], 6e9, floor="pec")[1]["floor"] == "pec"


def test_no_line_inside_a_thirds_cell(tmp_path):
    """#616: a line inside the cell around a conductor's edge widens the sheet
    (rf-kit's F5 notch read 2.319 GHz for 2.49)."""
    for r in (1.0, 1.5, 2.25):
        (csx, where), _ = _stubdeck(tmp_path, refine=r)
        f = where["fine"]
        ys = sorted(csx.lines["y"])
        for edge, s_in in ((10 - 2.853 / 2, 1), (10 + 2.853 / 2, -1), (10 + 2.853 / 2 + 16.07, -1)):
            a, b = sorted((edge + s_in * f / 3, edge - s_in * 2 * f / 3))
            assert any(abs(v - a) < 2e-6 for v in ys) and any(abs(v - b) < 2e-6 for v in ys), (r, edge)
            assert not [v for v in ys if a + 1e-5 < v < b - 1e-5], (r, edge)


def test_overlapping_thirds_cells_keep_their_lines():
    """A width step closer than one cell: clearing every line inside every cell
    left one wide cell holding both edges, and RO F2's straight feed read
    eps_eff 3.93 for 2.9. Each edge keeps a line on its inner side."""
    f = 0.6
    e1, e2 = 10.0, 10.3                                # both with copper above
    cells = [(e - 2 * f / 3, e + f / 3) for e in (e1, e2)]
    ys = eb.mesh_axis([v for c in cells for v in c], [], 0.0, 20.0, f, 3.0, edges=cells, cu_edges=[e1, e2])
    near = [v for v in ys if 9.0 < v < 11.0]
    assert any(abs(v - (e1 + f / 3)) < 2e-6 for v in near), near
    gaps = [b - a for a, b in zip(near, near[1:])]
    # a line nearer than fine/6 is only the settle line on an edge's metal side (#1555)
    for v in near:
        for e in (e1, e2):
            if abs(v - e) < f / 6 - 1e-6:
                assert v > e and _metal_fill(ys, e, 1) < 0.4, (v, e, near)
    below = [v for v in ys if v < e1][-1]
    above = [v for v in ys if v > e1][0]
    assert above - below < 1.1 * f, (below, above, gaps)


def test_a_tight_bunch_of_edges_is_not_left_in_one_wide_cell():
    """RO F2's top feed edge shares 0.4 mm with three other edges, every thirds
    line lands within fine/6 of one of them; the cell must still get split."""
    f = 0.6
    es = [10.0, 10.1, 10.35, 10.39]
    cells = [(e - 2 * f / 3, e + f / 3) for e in es]
    ys = eb.mesh_axis([v for c in cells for v in c], [], 0.0, 20.0, f, 3.0, edges=cells, cu_edges=es)
    for e in es:
        below, above = [v for v in ys if v < e][-1], [v for v in ys if v > e][0]
        assert above - below <= 1.1 * f, (e, below, above)
    assert all(min(abs(v - e) for e in es) >= f / 6 - 1e-6 for v in ys if 9.5 < v < 11)


def _metal_fill(ys, e, side):
    """The share of the cell around edge e that its metal fills (side +1:
    metal above e)."""
    l, r = [v for v in ys if v <= e][-1], [v for v in ys if v > e][0]
    return ((r - e) if side > 0 else (e - l)) / (r - l)


def test_split_keeps_a_fine_quarter_floor_without_min_step():
    """#1555: with min_step None (as deck() calls it) split() cut a stretch
    of 2*fine/6, leaving a 0.016 mm cell at fine 0.066 that emvia.mesh_stats
    refuses (it floors at fine/4)."""
    f = 0.066
    for es in ([10.096711, 10.429091, 10.452402], [10.443968, 10.453397, 10.517467, 10.541212]):
        ys = eb.mesh_axis([10.0, 10.6], [], 0.0, 20.0, f, 0.5, cu_edges=es)
        least = min(b - a for a, b in zip(ys, ys[1:]))
        assert least >= f / 4 - 1e-6, (es, least)


def test_crowded_thirds_cells_settle_to_a_third_of_metal():
    """#1555: where two strips' thirds cells overlap, an edge was left in a
    cell its metal filled 0.5 or more (0.64 here), and the line read wider
    (eps_eff 4.90 for 4.36). Each edge settles to about a third, and no cell
    falls under fine/4."""
    f = 0.066
    for es, ss in (([10.0, 10.061, 10.346, 10.421], [1, -1, 1, -1]),
                   ([10.0, 10.061, 10.098, 10.337], [1, -1, 1, -1]),
                   ([10.0, 10.201, 10.437, 10.488], [1, -1, 1, -1])):
        cells = [tuple(sorted((e + s * f / 3, e - s * 2 * f / 3))) for e, s in zip(es, ss)]
        ys = eb.mesh_axis([v for c in cells for v in c], [(9, 11)], 0.0, 20.0, f, 0.5,
                          edges=cells, cu_edges=es)
        fills = [_metal_fill(ys, e, s) for e, s in zip(es, ss)]
        assert max(fills) < 0.5, (es, fills)
        assert min(b - a for a, b in zip(ys, ys[1:])) >= f / 4 - 1e-6, es


def test_a_lone_strip_keeps_its_thirds_cells():
    """The settle pass leaves an edge already at a third alone."""
    f = 0.066
    es, ss = [10.0, 10.3], [1, -1]
    cells = [tuple(sorted((e + s * f / 3, e - s * 2 * f / 3))) for e, s in zip(es, ss)]
    ys = eb.mesh_axis([v for c in cells for v in c], [(9, 11)], 0.0, 20.0, f, 0.5, edges=cells, cu_edges=es)
    for (a, b), e, s in zip(cells, es, ss):
        assert not [v for v in ys if a + 1e-5 < v < b - 1e-5], e
        assert abs(_metal_fill(ys, e, s) - 1 / 3) < 1e-3


def test_refine_refines_every_axis(tmp_path):
    (_, base), geo = _stubdeck(tmp_path)
    prev = base["mesh"]
    for r in (1.5, 2.25):
        _, w = eb.deck(geo, ["0,10,-x", "10,10,+x"], 5e9, refine=r)
        assert all(q > p for q, p in zip(w["mesh"], prev)), (r, w["mesh"], prev)
        assert w["fine"] == pytest.approx(base["fine"] / r)
        prev = w["mesh"]
    assert 5 < prev[0] * prev[1] * prev[2] / (base["mesh"][0] * base["mesh"][1] * base["mesh"][2]) < 20


def _probes_on_a_line(z0, ee, dist, freqs, a, b, sg=1.0):
    """What a feed's probes read of waves a (in) and b (out) at its plane."""
    s = [q * 1e-3 for q in dist]
    si = [(s[0] + s[1]) / 2, (s[1] + s[2]) / 2]
    us = [[], [], []]
    ii = [[], []]
    for n, f in enumerate(freqs):
        g = 1j * 2 * math.pi * f * math.sqrt(ee) / em.C0
        for j, q in enumerate(s):
            us[j].append(a[n] * cmath.exp(g * q) + b[n] * cmath.exp(-g * q))
        for j, q in enumerate(si):
            ii[j].append(sg * (a[n] * cmath.exp(g * q) - b[n] * cmath.exp(-g * q)) / z0)
    return us, ii


@pytest.mark.parametrize("sg", [1.0, -1.0])
def test_fit_feed_and_feed_vi_recover_the_line_and_its_waves(sg):
    freqs = [0.1e9 + 0.05e9 * k for k in range(100)]
    dist = [6.0, 9.0, 12.0]
    a = [1.0 + 0.1j] * 100
    b = [0.3 * cmath.exp(0.4j * k) for k in range(100)]
    read = _probes_on_a_line(52.0, 3.5, dist, freqs, a, b, sg)
    line = eb.fit_feed([read], dist, freqs, freqs[-1])
    assert line["z"] == pytest.approx([52.0] * 100, rel=1e-3)
    assert line["eps_eff"] == pytest.approx([3.5] * 100, rel=1e-3)
    vi = eb.feed_vi(read, dist, freqs, line)
    for n in (20, 50, 90):
        assert vi[n]["v"] == pytest.approx(a[n] + b[n], rel=1e-2)
        assert vi[n]["i"] == pytest.approx((a[n] - b[n]) / 52.0, rel=1e-2)


def test_fit_feed_is_not_moved_by_a_null():
    """#616: the far port at a notch. The wave nearly vanishes over a band and
    what is left is not the line; the per-frequency ratios read nonsense
    there, and the fit must not follow them."""
    import random
    rnd = random.Random(1)
    freqs = [0.1e9 + 0.025e9 * k for k in range(200)]
    dist = [6.0, 9.0, 12.0]
    a = [0j] * 200
    b = [1.0 - 0.999 * math.exp(-(((f - 2.5e9) / 0.2e9) ** 2)) + 0j for f in freqs]
    us, ii = _probes_on_a_line(50.0, 3.6, dist, freqs, a, b)
    noise = lambda: 3e-3 * complex(rnd.gauss(0, 1), rnd.gauss(0, 1))
    us = [[v + noise() for v in u] for u in us]
    ii = [[v + noise() / 50 for v in i] for i in ii]
    line = eb.fit_feed([(us, ii)], dist, freqs, freqs[-1])
    assert max(abs(v - 50.0) for v in line["z"][40:]) < 1.0
    assert max(abs(v - 3.6) for v in line["eps_eff"][40:]) < 0.05


def _part_band():
    """A dispersive feed whose probes carry it over only the middle of the band."""
    freqs = [0.5e9 + 0.1e9 * k for k in range(196)]
    dist = [6.0, 9.0, 12.0]
    us, ii = [[], [], []], [[], []]
    for f in freqs:
        x = f / freqs[-1]
        g = 1.0 if 0.3 <= x <= 0.55 else 1e-7
        bump = math.sin(math.pi * (x - 0.3) / 0.25) if 0.3 <= x <= 0.55 else 0.0
        u, i = _probes_on_a_line(50.0 + 2 * bump, 3.4 + 0.2 * bump, dist, [f],
                                 [g + 0j], [0.3 * g + 0j])
        for j in range(3):
            us[j] += u[j]
        for j in range(2):
            ii[j] += i[j]
    return freqs, dist, (us, ii)


def test_fit_feed_holds_the_band_that_carried_the_line():
    """#1648: read outside it, the polynomial fitted a negative eps_eff."""
    freqs, dist, read = _part_band()
    line = eb.fit_feed([read], dist, freqs, freqs[-1])
    assert min(line["eps_eff"]) > 3.1 and max(line["eps_eff"]) < 3.7
    assert min(line["z"]) > 47.0 and max(line["z"]) < 53.0
    assert line["eps_eff"][-1] == pytest.approx(line["eps_eff"][-30])


def test_fit_feed_stays_inside_the_physical_bounds():
    freqs = [0.1e9 + 0.05e9 * k for k in range(100)]
    dist = [6.0, 9.0, 12.0]
    read = _probes_on_a_line(52.0, 3.5, dist, freqs, [1.0 + 0j] * 100, [0.3 + 0j] * 100)
    line = eb.fit_feed([read], dist, freqs, freqs[-1], er=3.0, z0=20.0)
    assert line["eps_eff"] == pytest.approx([3.15] * 100)
    assert line["z"] == pytest.approx([40.0] * 100)


def _driven_and_far(far_gain):
    """A feed on a 52 ohm line. Driven it stands near a stopband, its ratios
    reading a different line; `far_gain(f)` is the wave reaching the far feed."""
    freqs = [0.625e9 + 0.025e9 * k for k in range(176)]
    dist = [6.0, 9.0, 12.0]
    driven = _probes_on_a_line(38.0, 3.0, dist, freqs, [1.0 + 0j] * 176, [0.7 + 0j] * 176)
    far = _probes_on_a_line(52.0, 3.5, dist, freqs, [0j] * 176, [far_gain(f) + 0j for f in freqs])
    return freqs, dist, driven, far


def test_feed_lines_prefers_the_undriven_run():
    freqs, dist, driven, far = _driven_and_far(lambda f: 1.0)
    lines = eb.feed_lines({0: [driven, far], 1: [far, driven]}, [dist, dist], freqs, freqs[-1])
    for ln in lines:
        assert ln["z"] == pytest.approx([52.0] * 176, rel=1e-3)
        assert ln["eps_eff"] == pytest.approx([3.5] * 176, rel=1e-3)


def test_feed_lines_gives_a_mirror_one_line():
    freqs, dist, driven, far = _driven_and_far(lambda f: 1.0)
    a, b = eb.feed_lines({0: [driven, far]}, [dist, dist], freqs, freqs[-1], symmetric=True)
    assert a["z"] == pytest.approx([52.0] * 176, rel=1e-3)
    assert b["z"] == a["z"]


def test_feed_lines_excited_once_without_a_mirror_keeps_each_ports_own_read():
    """Not symmetric: the feeds may differ, so the far line can't serve port 0."""
    freqs, dist, driven, far = _driven_and_far(lambda f: 1.0)
    a, b = eb.feed_lines({0: [driven, far]}, [dist, dist], freqs, freqs[-1])
    assert a["z"] == pytest.approx([38.0] * 176, rel=1e-3)
    assert b["z"] == pytest.approx([52.0] * 176, rel=1e-3)


def test_feed_lines_does_not_trust_a_far_feed_with_a_sliver_of_band():
    """A bandpass: the far feed only sees the line over 10 % of the band, so
    its fit can't stand alone. All runs go in, as fit_feed would take them."""
    freqs, dist, driven, far = _driven_and_far(lambda f: 1.0 if 2.5e9 < f < 3.0e9 else 1e-5)
    lines = eb.feed_lines({0: [driven, far], 1: [far, driven]}, [dist, dist], freqs, freqs[-1])
    want = eb.fit_feed([far, driven], dist, freqs, freqs[-1])
    assert lines[0]["z"] == pytest.approx(want["z"])
    assert lines[1]["z"] == pytest.approx(want["z"])


def _notch_s(freqs, f0):
    s21 = [(f - f0) / (f - f0 + 0.1e9j) for f in freqs]
    s11 = [v - 1 for v in s21]
    return [[[a, b], [b, a]] for a, b in zip(s11, s21)]


def test_compare_and_notches_known_answers():
    freqs = [1e9 + 1e7 * k for k in range(301)]
    a = _notch_s(freqs, 2.4e9)
    assert eb.notches(freqs, [s[1][0] for s in a]) == pytest.approx([2.4e9])
    same = eb.compare(freqs, a, a)
    assert (same["ds"], same["notch_pct"]) == (0.0, 0.0)
    moved = eb.compare(freqs, _notch_s(freqs, 2.3e9), a)
    assert moved["notch_pct"] == pytest.approx(100 * 0.1 / 2.4, rel=1e-4)
    gone = [[[0j, 1 + 0j], [1 + 0j, 0j]] for _ in freqs]
    assert eb.compare(freqs, gone, a)["notch_pct"] == 100.0
    assert eb.compare(freqs, a, gone)["notch_pct"] == 100.0


def test_study_converged_stops_when_two_runs_agree_and_fails_when_they_do_not(monkeypatch):
    freqs = [1e9 + 1e7 * k for k in range(301)]
    f0 = {1.0: 2.3e9, 1.5: 2.40e9, 2.25: 2.401e9, 3.375: 2.45e9}
    calls = []

    def study(geo, ports, f_max, f_min, points, refine=1.0, **kw):
        calls.append(refine)
        return {"freqs": freqs, "S": _notch_s(freqs, f0[refine]),
                "runs": [{"cells": int(1000 * refine ** 3), "mesh": [1, 1, 1], "seconds": 1.0}]}
    monkeypatch.setattr(eb, "study", study)
    res = eb.study_converged({}, [], 5e9)
    assert calls == [1.0, 1.5, 2.25]
    assert res["convergence"]["ok"] and res["S"] == _notch_s(freqs, 2.401e9)
    calls.clear()
    res = eb.study_converged({}, [], 5e9, refine_max=1.5)
    assert calls == [1.0, 1.5] and not res["convergence"]["ok"]
    calls.clear()
    res = eb.study_converged({}, [], 5e9, refine=2.25, refine_max=3.375)
    assert calls == [2.25, 3.375] and not res["convergence"]["ok"]


def test_sparams_from_waves_full_and_symmetric():
    import numpy as np
    S = np.array([[0.2 + 0.1j, 0.8 - 0.3j], [0.8 - 0.3j, 0.2 + 0.1j]])
    # run e: a = drive on e plus a little reflected from the other port's end
    runs = {}
    for e in (0, 1):
        a = np.array([1.0, 0.07j]) if e == 0 else np.array([0.05, 1.0 + 0j])
        b = S @ a
        runs[e] = [[(complex(a[k]), complex(b[k])) for k in range(2)]]
    full = eb.sparams(runs, 2)[0]
    assert np.allclose(full, S)
    sym = eb.sparams({0: runs[0]}, 2, symmetric=True)[0]
    assert np.allclose(sym, S)
    with pytest.raises(ValueError):
        eb.sparams({0: runs[0]}, 2)


# ---------------------------------------------------------------- closed forms

def test_line_s_and_line_from_s_round_trip():
    freqs = [0.5e9 * k for k in range(1, 13)]
    S = eb.line_s(freqs, 38.0, 3.1, 40.0)
    for s in S:      # lossless and reciprocal
        assert abs(s[0][0]) ** 2 + abs(s[1][0]) ** 2 == pytest.approx(1.0)
    back = eb.line_from_s(freqs, S, 40.0)
    assert all(r["z0"] == pytest.approx(38.0, rel=1e-9) for r in back)
    assert all(r["eps_eff"] == pytest.approx(3.1, rel=1e-9) for r in back)


def test_notch_and_open_end():
    ee = 3.331
    assert eb.notch_f(13.0, ee) == pytest.approx(em.C0 / (4 * 13e-3 * math.sqrt(ee)))
    # Hammerstad-Bekkadal: w/h ~1.9 on er 4.4 -> about 0.39 h
    assert eb.open_end_dl(W50, H, ee) / H == pytest.approx(0.39, abs=0.01)


def test_field_cpwg_limits():
    ms = imp.field_microstrip(0.43, 0.2444, 1e-4, 3.91, mask=None)
    wide = imp.field_cpwg(0.43, 20.0, 0.2444, 1e-4, 3.91)
    assert wide["z0"] == pytest.approx(ms["z0"], rel=1e-3)
    cp = imp.field_cpwg(0.43, 0.25, 0.2444, 1e-4, 3.91)
    # hw-lab vna-verify's bare CPWG: 53.06 ohm in its coupons.json
    assert cp["z0"] == pytest.approx(53.06, abs=0.1)
    assert cp["z0"] < ms["z0"] and cp["eps_eff"] < ms["eps_eff"]


def test_cli_board_deck_only(tmp_path):
    pcb = tmp_path / "t.kicad_pcb"
    reg = coupon(pcb)
    out = tmp_path / "d"
    rc = sim_solve.main(["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)),
                         "--port", "0,10,-x", "--port", "30,10,+x", "--symmetric",
                         "--deck-only", str(out), "--json"])
    assert rc == 0
    assert (out / "port0" / "deck.xml").exists() and not (out / "port1").exists()
    w = json.loads((out / "port0" / "where.json").read_text())
    assert w["ports"][0]["w"] == pytest.approx(W50, abs=1e-3) and w["floor"] == "pec"
    # a lossy deck is written too: eb.deck takes no feed_alpha, which is the run's
    rc = sim_solve.main(["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)),
                         "--port", "0,10,-x", "--port", "30,10,+x", "--symmetric", "--loss", "deck",
                         "--deck-only", str(tmp_path / "lossy"), "--json"])
    assert rc == 0 and "Lorentz" in (tmp_path / "lossy" / "port0" / "deck.xml").read_text()


# ------------------------------------------------ a short that is only in the model (#2170)

def _deck_of(tmp_path, name, extra="", *more):
    """rc of --deck-only on pair_coupon with `extra` copper added to it."""
    pcb = tmp_path / f"{name}.kicad_pcb"
    reg, yp, yn = pair_coupon(pcb)
    pcb.write_text(pcb.read_text().rstrip()[:-1] + extra.format(yp=yp, yn=yn, y_off=yn + 3 * abs(yn - yp)) + ")\n")
    return sim_solve.main(["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)), "--json",
                           "--deck-only", str(tmp_path / name), "--port", f"0,{yp},-x", "--port", f"8,{yp},+x",
                           "--port", f"0,{yn},-x", "--port", f"8,{yn},+x", *more])


VIA = '(via (at 4 {%s}) (size 0.45) (drill 0.2) (layers "F.Cu" "B.Cu") (net 2))'


def test_a_short_that_is_only_in_the_model_is_refused(tmp_path):
    assert _deck_of(tmp_path, "clean") == 0
    assert _deck_of(tmp_path, "beside", VIA % "y_off") == 0
    with pytest.raises(ValueError, match=r"P touches GND on F\.Cu at \((3\.[89]|4\.[01])\d*, 2\."):
        _deck_of(tmp_path, "under", VIA % "yp")
    assert not (tmp_path / "under" / "port0").exists()
    assert _deck_of(tmp_path, "meant", VIA % "yp", "--join", "P,GND") == 0


def test_shorts_reads_barrels_layers_and_joins():
    from shapely.geometry import box
    st = eb.Stack(["F.Cu", "In1.Cu", "B.Cu"], {"F.Cu": 1.0, "In1.Cu": 0.5, "B.Cu": 0.0},
                  [(0.5, 1.0, 4.0), (0.0, 0.5, 4.0)])
    line, far = box(0, 0, 4, 0.3), box(0, 2, 4, 3)
    cu = {"F.Cu": {"P": line, "GND": far}, "In1.Cu": {"GND": box(0, 0, 4, 3)}}

    def ran(cu, drills=(), nets=("P",), joined=()):
        return [(s["net"], s["other"], s["layer"]) for s in eb.shorts(cu, drills, st, set(nets), joined)]

    def barrel(net, top, bot):
        return {"x": 1, "y": 0.1, "d": 0.2, "net": net, "top": top, "bot": bot}
    assert ran(cu) == []
    assert ran(cu, [barrel("GND", "In1.Cu", "B.Cu")]) == []          # passes under, not through
    assert ran(cu, [barrel("GND", "F.Cu", "In1.Cu")]) == [("P", "GND", "F.Cu")]
    assert ran(cu, [barrel("P", "F.Cu", "B.Cu")]) == [("P", "GND", "In1.Cu")]
    # no net, or a pad KiCad gives none: not judged. A net that is no port's: neither.
    assert ran({"F.Cu": {"P": line, "": line, "~J1.3": line}}) == []
    assert ran({"F.Cu": {"P": far, "A": line, "B": line}}) == []
    # a joined net is the signal too, so what touches that one is a short
    three = {"F.Cu": {"P": line, "P_IC": box(3.9, 0, 6, 0.3), "V": box(5.9, 0, 8, 0.3)}}
    assert ran(three, joined=[("P", "P_IC")]) == [("P_IC", "V", "F.Cu")]
    assert ran(three, joined=[("P", "P_IC"), ("P_IC", "V")]) == []


def test_join_takes_two_nets():
    assert sim_solve._net_pair("P, GND") == ("P", "GND")
    with pytest.raises(ValueError, match="two nets"):
        sim_solve._net_pair("P")


def test_cli_board_deck_only_says_the_mesh_was_not_checked(tmp_path, capsys):
    assert _deck_of(tmp_path, "note", "", "--refine", "1.5") == 0
    got = capsys.readouterr()
    assert json.loads(got.out)["convergence"] is None
    assert "not run (--deck-only, refine 1.5)" in got.err


# ------------------------------------------------ drawn and built impedance (#2101)

MASK = '(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))'


def _pair_report(tmp_path, capsys, mask=MASK, extra="", pairs=True):
    pcb = tmp_path / "p.kicad_pcb"
    reg, yp, yn = pair_coupon(pcb)
    s = pcb.read_text().replace("(setup (stackup ", "(setup (stackup " + mask, 1)
    pcb.write_text(s.rstrip()[:-1] + extra + ")\n")
    arg = ["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)), "--json",
           "--deck-only", str(tmp_path / "d")]
    for y in (yp, yn):
        arg += ["--port", f"0,{y},-x", "--port", f"8,{y},+x"]
    if pairs:
        arg += ["--pair", "0,2", "--pair", "1,3"]
    assert sim_solve.main(arg) == 0
    return json.loads(capsys.readouterr().out)["as_built"]


def test_a_pair_reports_its_drawn_and_built_impedance_and_warns(tmp_path, capsys):
    rows = _pair_report(tmp_path, capsys)
    assert [r["ports"] for r in rows] == [[0, 2], [1, 3]]
    for r in rows:
        assert r["z_drawn"] == pytest.approx(117.5, abs=0.5)
        assert r["z_built"] == pytest.approx(100.0, abs=0.5)
        assert r["z_ref"] == pytest.approx(117.5, abs=0.5)
        assert "renormalise" in r["warning"] and "note" not in r


def test_no_mask_in_the_stackup_says_built_was_not_solved(tmp_path, capsys):
    for r in _pair_report(tmp_path, capsys, mask=""):
        assert r["z_drawn"] == pytest.approx(117.5, abs=0.5)
        assert r["z_built"] is None and r["z_ref"] is None and "warning" not in r
        assert "built not solved" in r["note"] and "no solder mask on F.Cu" in r["note"]


def test_a_line_under_a_mask_opening_is_built_bare(tmp_path, capsys):
    opening = '(gr_rect (start -1 -1) (end 9 5) (stroke (width 0) (type solid)) (fill yes) (layer "F.Mask"))'
    for r in _pair_report(tmp_path, capsys, extra=opening):
        assert r["mask"] == "open over the line"
        assert r["z_built"] == pytest.approx(
            imp.field_microstrip(0.2718, 0.2444, 0.035, 3.91, 0.2, None)["zdiff"], abs=0.1)


def test_ports_not_given_as_a_pair_are_solved_alone(tmp_path, capsys):
    rows = _pair_report(tmp_path, capsys, pairs=False)
    assert [r["ports"] for r in rows] == [[0], [1], [2], [3]]
    assert rows[0]["kind"] == "microstrip"
    assert rows[0]["z_built"] == pytest.approx(imp.field_microstrip(0.2718, 0.2444, 0.035, 3.91)["z0"], abs=0.1)


def _cpwg4_rows(cpwg4, line_layer="F.Cu", mask=MASK, pairs=()):
    from lib import geom
    s = cpwg4.read_text().replace("(setup (stackup ", "(setup (stackup " + mask, 1)
    if line_layer != "F.Cu":    # the same line on In1, between two filled planes
        s = s.replace('(width 0.4) (layer "F.Cu")', f'(width 0.4) (layer "{line_layer}")')
        s = s.replace('(filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))',
                      '(filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 20 0) (xy 20 1) (xy 0 1)))')
        s = s.replace('(layer "B.Cu") (hatch', '(layer "In2.Cu") (hatch').replace(
            '(filled_polygon (layer "B.Cu")', '(filled_polygon (layer "In2.Cu")')
        s = s.replace("(xy 20 4.45) (xy 0 4.45)", "(xy 20 5.55) (xy 0 5.55)")
    pcb = cpwg4.with_name("m.kicad_pcb")
    pcb.write_text(s)
    geo = eb.extract(pcb, [0, 0, 20, 10])
    _, where = eb.deck(geo, [eb.Port.parse(f"0,5,-x,{line_layer}"), eb.Port.parse(f"20,5,+x,{line_layer}")], 6e9)
    return eb.as_built(geo, where["ports"], geom.load_board(pcb).stackup, pairs)


def test_a_line_beside_ground_is_solved_as_cpwg(cpwg4):
    for r in _cpwg4_rows(cpwg4):
        assert r["kind"] == "cpwg"
        assert r["z_drawn"] == pytest.approx(imp.field_cpwg(0.4, 0.35, 0.2, 1e-4, 3.9)["z0"], abs=0.1)
        assert r["z_built"] == pytest.approx(
            imp.field_cpwg(0.4, 0.35, 0.2, 0.035, 3.9, mask=imp.JLC_MASK)["z0"], abs=0.1)
        assert "warning" in r


def test_an_inner_stripline_has_no_mask_difference(cpwg4):
    with_mask, without = _cpwg4_rows(cpwg4, "In1.Cu"), _cpwg4_rows(cpwg4, "In1.Cu", mask="")
    assert with_mask == without
    for r in with_mask:
        assert r["kind"] == "stripline" and r["mask"] == "none on an inner layer"
        assert r["z_built"] == pytest.approx(
            imp.field_stripline(0.4, 1.0, 0.2, 0.015, 4.4, 3.9)["z0"], abs=0.1)


def test_a_section_that_cannot_be_solved_is_a_note_not_a_crash(cpwg4):
    r, = _cpwg4_rows(cpwg4, pairs=[(0, 1)])
    assert r["z_built"] is None and "not side by side" in r["note"]


# ---------------------------------------------------------------- live

F_MAX = 6e9
FREQS = [F_MAX * k / 20 for k in range(2, 21)]


def _run(tmp_path, name, points=len(FREQS), **kw):
    pcb = tmp_path / f"{name}.kicad_pcb"
    reg = coupon(pcb, **kw)
    geo = eb.extract(pcb, reg)
    res = eb.study(geo, ["0,10,-x", "30,10,+x"], F_MAX, FREQS[0], points, symmetric=True)
    if points == len(FREQS):
        assert res["freqs"] == pytest.approx(FREQS)
    return res


def _thru_check(res, length=30.0) -> dict:
    qs = imp.field_microstrip(W50, H, 1e-4, ER, mask=None)
    ref = eb.line_s(FREQS, qs["z0"], qs["eps_eff"], length)
    ex = eb.line_from_s(FREQS, res["S"], length)
    db = lambda v: 20 * math.log10(abs(v))
    out = {"s21_db": max(abs(db(s[1][0]) - db(r[1][0])) for s, r in zip(res["S"], ref)),
           "s11_db": max(db(s[0][0]) for s in res["S"]),
           "phase_pct": 0.0, "z0_pct": 0.0, "ee_pct": 0.0}
    for f, s, e in zip(FREQS, res["S"], ex):
        bl = 2 * math.pi * f * math.sqrt(qs["eps_eff"]) / em.C0 * length * 1e-3
        # At beta*l = n*pi the line is invisible and Z0 is 0/0: this thru reads
        # 51.1 and 53.4 at 0.99 and 1.97 pi, 50.4-50.9 at the other 17 points.
        if abs(math.sin(bl)) > 0.2:
            out["z0_pct"] = max(out["z0_pct"], abs(e["z0"] - 50.0) / 50.0 * 100)
        if f < F_MAX / 5:
            continue      # beta*l under ~70 deg: phase and eps_eff are ill-conditioned there
        dph = cmath.phase(s[1][0] / cmath.exp(-1j * bl))
        out["phase_pct"] = max(out["phase_pct"], abs(dph) / bl * 100)
        out["ee_pct"] = max(out["ee_pct"], abs(e["eps_eff"] - qs["eps_eff"]) / qs["eps_eff"] * 100)
    out["ok"] = (out["s21_db"] < 0.1 and out["s11_db"] < -25 and out["phase_pct"] < 1.5
                 and out["z0_pct"] < 3 and out["ee_pct"] < 2.5)
    return out


@live
def test_live_board_thru_matches_the_line_closed_form(tmp_path):
    res = _run(tmp_path, "thru")
    c = _thru_check(res)
    assert c["ok"], c
    # #483: a matched thru is passive, reciprocal and causal by P370's check
    from lib import sparam
    q = sparam.check(res["freqs"], res["S"])
    assert q["ok"], sparam.summary(q)


@live
def test_live_board_run_is_the_same_under_any_load(tmp_path):
    """#585: bit for bit, so what a run reads doesn't hang on the tower's load."""
    a = _run(tmp_path, "thru")
    b = _run(tmp_path, "thru")
    assert a["S"] == b["S"]
    assert a["runs"][0]["tail"] <= eb.TAIL_MAX


@live
def test_live_board_open_stub_notch(tmp_path):
    L = 13.0
    res = _run(tmp_path, "notch", points=271, stub=L)          # 20 MHz steps
    qs = imp.field_microstrip(W50, H, 1e-4, ER, mask=None)
    want = eb.notch_f(L + eb.open_end_dl(W50, H, qs["eps_eff"]), qs["eps_eff"])
    d = [20 * math.log10(abs(s[1][0])) for s in res["S"]]
    f = res["freqs"][d.index(min(d))]
    assert min(d) < -20
    assert f == pytest.approx(want, rel=0.02), (f, want)


@live
def test_live_board_stub_settles_under_refinement(tmp_path):
    """#616's close: on a thick wide stub like rf-kit's F5 (w/L is large, so the
    closed form is no help past +-5 %), the notch settles on a mesh refined in
    steps, and the S is passive at each one."""
    from lib import sparam
    pcb = tmp_path / "f5.kicad_pcb"
    w, h, er, L = 2.853, 1.53, 4.5, 16.07
    geo = eb.extract(pcb, stub_coupon(pcb, w, h, er, 10.0, L))
    res = eb.study_converged(geo, ["0,10,-x", "10,10,+x"], 5e9, 1.25e8, 401)
    conv = res["convergence"]
    assert conv["ok"], conv["steps"]
    assert sparam.check(res["freqs"], res["S"])["ok"]
    qs = imp.field_microstrip(w, h, 1e-4, er, mask=None)
    dl = eb.open_end_dl(w, h, qs["eps_eff"])
    lo = eb.notch_f(L + w / 2 + dl, qs["eps_eff"])   # the stub measured from the line's centre
    hi = eb.notch_f(L + dl, qs["eps_eff"])           # and from its edge
    found = conv["steps"][-1]["compare"]["notches"][0]["f"]
    assert lo < found < 1.04 * hi, (lo, found, hi)


@live
def test_live_board_mutant_wrong_width_misses_z0(tmp_path):
    c = _thru_check(_run(tmp_path, "mutant", w=2 * W50))
    assert not c["ok"] and c["z0_pct"] > 20, c


def _mixed(S, i, j, di, dj):
    """S between the pairs i and j (ports 2i, 2i+1), differential (d=-1) or
    common (d=+1) at each end, as Agilent's 5989-5521 takes it."""
    p, q = (2 * i, 2 * i + 1), (2 * j, 2 * j + 1)
    return (S[p[0]][q[0]] + dj * S[p[0]][q[1]] + di * S[p[1]][q[0]] + di * dj * S[p[1]][q[1]]) / 2


@live
def test_live_board_coupled_pair_reads_its_modes(tmp_path):
    """A bare coupled pair whose feeds are read as pairs gives back the 2D
    field solve's odd and even lines; read one line per feed it does not
    (on the QSFP-DD loops that read missed SDD11 by 10 dB)."""
    from lib import sparam
    w, s, h, er, length, f_max = 0.2718, 0.20, 0.2444, 3.91, 8.0, 20e9
    pcb = tmp_path / "pair.kicad_pcb"
    region, yp, yn = pair_coupon(pcb, w, s, h, er, length)
    geo = eb.extract(pcb, region)
    ports = [f"0,{yp},-x", f"0,{yn},-x", f"{length},{yp},+x", f"{length},{yn},+x"]
    keep = tmp_path / "runs"
    res = eb.study(geo, ports, f_max, f_max / 20, 39, keep=keep, pairs=[(0, 1), (2, 3)])
    one = eb.study(geo, ports, f_max, f_max / 20, 39, keep=keep, run=lambda *a: None)
    fs = imp.field_microstrip(w, h, 1e-4, er, s=s, mask=None, even=True)
    assert res["runs"][0]["z_feed_unused"] == [0, 1, 2, 3]
    assert "z_feed_unused" not in one["runs"][0]
    for pr in res["runs"][0]["pairs"]:
        assert pr["z_odd"] == pytest.approx(fs["zodd"], rel=0.05), (pr, fs)
        assert pr["eps_eff_odd"] == pytest.approx(fs["eps_eff_odd"], rel=0.05), (pr, fs)
        assert pr["z_even"] == pytest.approx(fs["zeven"], rel=0.05), (pr, fs)
        assert pr["eps_eff_even"] == pytest.approx(fs["eps_eff_even"], rel=0.05), (pr, fs)
    odd = eb.line_s(res["freqs"], fs["zodd"], fs["eps_eff_odd"], length)
    db = lambda v: 20 * math.log10(max(abs(v), 1e-12))
    def miss(S):
        d11 = max(abs(db(_mixed(x, 0, 0, -1, -1)) - db(o[0][0]))
                  for x, o in zip(S, odd) if db(o[0][0]) > -30)      # off the nulls
        d21 = max(abs(db(_mixed(x, 1, 0, -1, -1)) - db(o[1][0])) for x, o in zip(S, odd))
        return d11, d21
    d11, d21 = miss(res["S"])
    assert d11 < 1.5 and d21 < 0.05, (d11, d21)
    assert max(db(_mixed(x, 1, 0, +1, -1)) for x in res["S"]) < -40     # a symmetric pair converts nothing
    q = sparam.check(res["freqs"], res["S"])
    assert q["ok"], sparam.summary(q)
    assert miss(one["S"])[0] > 5
    r = res["reciprocity"]                          # the ports' own ends, from the same two runs (#2515)
    assert r["terminals"] > 99.95 and r["worst_terminals"] < 2e-3, r
    assert r["source"] is None and res["loose"] == [], r


# ---------------- reciprocity at the ports' own terminals (#2515)

# a narrow net 0.15 mm beside the pair's P line: too narrow to be stitched as
# ground, and nobody gave it a port
AUX_Y = 2.0 + 0.10 + 0.2718 + 0.15 + 0.055
AUX = f'(segment (start 0 {AUX_Y}) (end 8 {AUX_Y}) (width 0.11) (layer "F.Cu") (net 4))'
PAIR_PORTS = ["0,2.2359,-x", "0,1.7641,-x", "8,2.2359,+x", "8,1.7641,+x"]


def _box(csx, name):
    (prop,) = [p for p in ET.fromstring(csx.xml()).iter() if p.get("Name") == name]
    return prop, [{a: float(q.get(a.upper())) for a in "xyz"} for q in (prop.find(".//P1"), prop.find(".//P2"))]


def test_every_port_has_probes_across_its_own_end(tmp_path):
    """Each runs from the reference to the strip on the port sheet's plane, one
    a mesh line across the strip, and their weights make one mean voltage."""
    pcb = tmp_path / "p.kicad_pcb"
    csx, where = eb.deck(eb.extract(pcb, pair_coupon(pcb)[0]), PAIR_PORTS, 20e9)
    for k, p in enumerate(where["ports"]):
        _, sheet = _box(csx, f"port{k}")
        total, ys = 0.0, []
        for j in range(p["terminal_probes"]):
            prop, (a, b) = _box(csx, f"p{k}t{j}")
            total += float(prop.get("Weight"))
            assert a["x"] == b["x"] == sheet[0]["x"] and a["y"] == b["y"]
            assert sorted((a["z"], b["z"])) == sorted(q["z"] for q in sheet)
            ys.append(a["y"])
        assert abs(total) == pytest.approx(1.0) and len(set(ys)) == len(ys) >= 3
        # on the metal, and to the mesh line nearest each edge (a third of a cell in)
        for got, edge in ((min(ys), p["y"] - p["w"] / 2), (max(ys), p["y"] + p["w"] / 2)):
            assert abs(got - p["y"]) <= p["w"] / 2 + 1e-6 and abs(got - edge) < 0.1 * p["w"]


def test_a_strip_beside_a_feed_with_no_port_is_named_once(tmp_path):
    pcb = tmp_path / "p.kicad_pcb"
    geo = eb.extract(pcb, pair_coupon(pcb, extra=AUX)[0])
    _, where = eb.deck(geo, PAIR_PORTS, 20e9)
    assert [(s["net"], s["x"], s["port"]) for s in where["loose"]] == [("AUX", 0.0, 0), ("AUX", 8.0, 2)]
    assert where["loose"][0]["w"] == pytest.approx(0.11, abs=1e-3)
    assert where["loose"][0]["gap"] == pytest.approx(0.15, abs=1e-3)
    # given a port at one end, only the other end is loose; a port's own net
    # crossing the edge where it has no port is loose too
    _, where = eb.deck(geo, PAIR_PORTS + [f"0,{AUX_Y},-x"], 20e9)
    assert [(s["net"], s["x"]) for s in where["loose"]] == [("AUX", 8.0)]
    _, where = eb.deck(geo, PAIR_PORTS[1:] + [f"0,{AUX_Y},-x", f"8,{AUX_Y},+x"], 20e9)
    assert [(s["net"], s["x"]) for s in where["loose"]] == [("P", 0.0)]
    _, where = eb.deck(eb.extract(pcb, pair_coupon(pcb)[0]), PAIR_PORTS, 20e9)
    assert where["loose"] == []


def test_ground_beside_a_feed_is_not_a_strip_without_a_port(cpwg4):
    assert _deck(cpwg4)[1]["loose"] == []


def _lines_and_volts(n_f=40):
    """Two coupled lines' reciprocal S and what the ports' ends read of it with
    sources of unequal strength and a pulse's spectrum: volts[e][k][f]."""
    import numpy as np
    f = np.linspace(1e9, 20e9, n_f)
    S = np.zeros((n_f, 4, 4), complex)
    for (a, b), mag, tau in (((0, 1), .02, 9e-12), ((2, 3), .02, 9e-12), ((0, 2), .9, 50e-12),
                             ((1, 3), .88, 51e-12), ((0, 3), .05, 52e-12), ((1, 2), .05, 52e-12)):
        S[:, a, b] = S[:, b, a] = mag * np.exp(-2j * math.pi * f * tau)
    spectrum = np.exp(-((f - 10e9) / 9e9) ** 2)
    K = [1.0, 1.31, 0.83, 1.12]
    v = [[K[e] * spectrum * ((k == e) + S[:, k, e]) for k in range(4)] for e in range(4)]
    return f, S, v


def test_a_miss_the_terminals_do_not_have_is_the_reading():
    _, S, v = _lines_and_volts()
    r = eb.reciprocity(v, S)
    assert r["strips"] == pytest.approx(100) and r["terminals"] == pytest.approx(100, abs=1e-6)
    assert r["source"] is None and "message" not in r
    off = S.copy()
    off[:, 2, 0] *= 0.95        # the strip at port 2 misses 5% of the wave that comes out
    aux = {"net": "AUX", "layer": "F.Cu", "w": 0.11, "gap": 0.15, "port": 2, "x": 8, "y": 2.6}
    r = eb.reciprocity(v, off, [aux])
    assert r["strips"] < 99.9 and r["worst_strips"] == pytest.approx(0.045, abs=1e-4)
    assert r["worst_terminals"] < 1e-9 and r["source"] == "reading"
    assert "the solve is sound" in r["message"] and "AUX (0.11 mm on F.Cu at 8,2.6, 0.15 mm from port 2)" in r["message"]


def test_a_miss_at_the_terminals_too_is_the_solve():
    """One term 5% down between the ends: a source's strength is one constant for
    all of its port's terms, so the fit can't take it for that."""
    _, S, v = _lines_and_volts()
    off = S.copy()
    off[:, 2, 0] *= 0.95
    v[0][3] = v[0][3] * 1.5
    v[0][2] = v[0][2] * 0.95
    r = eb.reciprocity(v, off)
    assert r["source"] == "solve" and "look at the solve" in r["message"] and r["worst_terminals"] > 0.01


def test_no_terminal_reading_without_every_port_or_its_probes(tmp_path):
    _, S, v = _lines_and_volts()
    assert eb.reciprocity(v[:1], S) is None
    assert eb.reciprocity([[None] * 4] + v[1:], S) is None
    old = {"ports": [{}]}       # a deck from before it had the probes
    assert eb.read_terminal(tmp_path, old, 0, [1e9]) is None
    assert eb.read_terminal(tmp_path, {"ports": [{"terminal_probes": 2}]}, 0, [1e9]) is None


def test_cli_board_names_a_strip_with_no_port(tmp_path, capsys):
    pcb = tmp_path / "p.kicad_pcb"
    reg = pair_coupon(pcb, extra=AUX)[0]
    rc = sim_solve.main(["board", "--pcb", str(pcb), "--region", ",".join(map(str, reg)), "--f-max", "20e9",
                         *(a for p in PAIR_PORTS for a in ("--port", p)), "--deck-only", str(tmp_path / "d")])
    out = capsys.readouterr().out
    assert rc == 0 and "no port reads these strips beside the feeds" in out and "AUX (0.11 mm on F.Cu at 0," in out


def test_a_split_keeps_the_merge_step():
    """An antenna merges lines nearer than 0.6 fine, because the least cell sets
    the time step, and a split must leave that too. These are AN043's y lines at
    0.25 mm, which went from 28164 to 38918 steps on one line 0.083 mm from the next."""
    ls = eb.mesh_axis([5.7, 6.0], [(-0.2, 6.2)], -5.0, 12.0, 0.25, 2.0, pinned=[5.4, 5.7],
                      edges=[(5.316667, 5.566667), (5.616667, 5.866667)], min_step=0.15, cu_edges=[5.4, 5.7])
    assert min(b - a for a, b in zip(ls[:-1], ls[1:])) >= 0.15 - 1e-6


def _pair_probes(dist, freqs, even, odd):
    """Each feed's probes on a coupled pair carrying even (z, eps, a, b) and
    odd (z, eps, a, b) waves: feed a reads e + o, feed b reads e - o."""
    re_ = _probes_on_a_line(*even[:2], dist, freqs, *even[2:])
    ro = _probes_on_a_line(*odd[:2], dist, freqs, *odd[2:])
    feed = lambda sg: ([[x + sg * y for x, y in zip(u, v)] for u, v in zip(re_[0], ro[0])],
                       [[x + sg * y for x, y in zip(u, v)] for u, v in zip(re_[1], ro[1])])
    return feed(1), feed(-1)


def test_a_coupled_pair_is_read_in_modes_not_as_two_lines():
    """A single-ended drive puts both modes on a pair; one feed then reads a
    blend that is neither (#coupled feeds). Read in modes, each is its line,
    and V and I at each feed's plane come back exactly."""
    freqs = [1e9 + 0.2e9 * k for k in range(196)]
    dist = [1.07, 1.43, 1.79]
    ze, ee, zo, eo = 81.0, 3.30, 58.0, 2.75
    m = len(freqs)
    ae = [0.5 + 0j] * m
    be = [0.2 * cmath.exp(0.3j * k) for k in range(m)]
    ao = [0.5 + 0j] * m
    bo = [0.25 * cmath.exp(-0.5j * k) for k in range(m)]
    # driven: port 0 alone (ae = ao); the other run drives port 1 (ae = -ao)
    r0 = _pair_probes(dist, freqs, (ze, ee, ae, be), (zo, eo, ao, bo))
    r1 = _pair_probes(dist, freqs, (ze, ee, ae, be), (zo, eo, [-v for v in ao], [-v for v in bo]))
    reads = {0: list(r0), 1: list(r1)}
    (even, odd), = eb.pair_lines(reads, [(0, 1)], [dist, dist], freqs, freqs[-1]).values()
    assert even["z"] == pytest.approx([ze] * m, rel=1e-3)
    assert odd["z"] == pytest.approx([zo] * m, rel=1e-3)
    assert odd["eps_eff"] == pytest.approx([eo] * m, rel=1e-3)
    va, vb = eb.pair_vi(*r0, dist, freqs, even, odd)
    for n in (20, 100, 180):
        assert va[n]["v"] == pytest.approx(ae[n] + be[n] + ao[n] + bo[n], rel=1e-3)
        assert vb[n]["i"] == pytest.approx((ae[n] - be[n]) / ze - (ao[n] - bo[n]) / zo, rel=1e-3)
    one = eb.fit_feed([r1[0]], dist, freqs, freqs[-1])   # the old read: one line per feed
    old = eb.feed_vi(r0[0], dist, freqs, one)
    err = max(abs(old[n]["i"] - ((ae[n] - be[n]) / ze + (ao[n] - bo[n]) / zo)) * 50 for n in range(m))
    assert err > 0.05


def test_pairs_refuse_a_port_twice_and_a_mirror():
    for pairs, sym in (([(0, 1), (1, 2)], False), ([(0, 1)], True), ([(0, 3)], False)):
        with pytest.raises(ValueError):
            eb._check_pairs(pairs, 3 if not sym else 2, sym)
