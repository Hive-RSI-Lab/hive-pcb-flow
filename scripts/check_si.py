"""check_si.py - signal integrity on the nets that need it (SPEC 6.3).

check_diffpair and check_return_path judge the nets a designer declared;
this check finds the nets that need signal-integrity care on its own, by
interface, and asks of each the questions Johnson's and Bogatin's rules ask:

 1. WHICH NETS. Each net is classed by its name (CLASSES below: oscillator
    and serial clocks, RMII, I2S, SPI, USB, Ethernet MDI) unless
    constraints.json["si"]["nets"] says otherwise. A clock's class follows
    its driver: an oscillator part (a Y/X/OSC part with a supply pin) on the
    net or behind its series resistor makes it osc_clock, else an MCU's
    clock; a net on a crystal (no supply pin) is a crystal net, a
    resonator's sine with no line rules but an analog victim to every
    aggressor. A class carries the fastest edge the interface's drivers
    make (t_rise_ns) - the edge, not the clock rate, sets every limit below.
    A USB half is known with a port or role in its name (USB_UP_DP, #1652),
    and with a side after the polarity (USB_DP_C) when its other half is on
    the board. Two nets named like a fast pair's halves that no class fits
    are listed in not_judged, so a pair is never skipped in silence.
 2. ELECTRICAL LENGTH. The net's line length is its longest pad-to-pad path
    on netconn's graph (branches don't add to it). Each part of the net is
    solved by lib/impedance.py's field solver for Z0 and eps_eff on the
    board's own stackup, so the delay is the board's, not a rule of thumb's.
    A net is lumped while its delay is under t_rise / 6 (Johnson & Graham,
    High-Speed Digital Design, sec. 1.6 / 4.1: the critical length); past it
    reflections are visible and the net is a transmission line.
 3. TERMINATION (si_unterminated_clock). A transmission-line net whose class
    clocks on its edges (a ring through the threshold is a double clock)
    needs a series resistor at its driver, R + R_drv ~ Z0 (Johnson,
    "Series Termination", sigcon.com). A 0-ohm link is no termination. A
    data net settles before it is sampled, so it is not asked.
 4. IMPEDANCE (si_impedance_step, si_impedance_target). On a transmission-
    line net, two parts of the net each at least a critical length long
    whose Z0 differ by more than STEP_GAMMA in reflection coefficient
    (a neck, a layer change onto a different stack) warn. A target -
    constraints si.nets[*].z0_ohm, or a pair class's Zdiff (USB 90,
    100BASE-TX 100) - missed by more than its tolerance warns, twice it errors.
 5. RETURN PATH. Every transmission-line net is put through
    check_return_path's corridor and return-via tests with its class's rise
    time (the via radius follows from t_rise), unless it is already declared
    in high_speed (check_return_path reports those itself). Its findings keep
    check_return_path's kinds (corridor_void, missing_return_via, ...) so
    their remediations reach the fixer; a corridor_void counts only where
    the trace's centreline crosses the gap MIN_CROSSING_MM or more. A net
    with a z0_ohm target over a hatched plane also gets check_return_path's
    hatch_impedance estimate, or its not_judged reason (#1010).
 6. CROSSTALK (si_crosstalk). Each fast net is an aggressor to every other
    signal net running beside it within CROSSTALK_GAP_H x the dielectric
    height, on its own layer or on another. Along the aggressor every SAMPLE_MM the nearest
    near-parallel victim track's edge gap is solved (two-line even/odd field
    solve, lib/impedance.coupling) for Bogatin's kb and kf, and
        NEXT = min(max kb, sum(kb dx) / L_sat),  L_sat = v t_r / 2
        FEXT = |sum(kf dx)| / (v t_r)
    (Bogatin, Signal and Power Integrity - Simplified, ch. 10; Johnson,
    "Crosstalk in Microstrip", sigcon.com). The larger, times the aggressor's
    swing, is held against the victim's budget: VICTIM_BUDGET of the swing
    for a digital victim (Bogatin's 5% of a noise budget), tighter for one
    the constraints or its name mark analog. A class with `states` (usb_hs)
    never drives its fastest edge at its largest swing, so each state's own
    swing and edge is worked out and the worse kept (#1989); the budget stays
    that share of the largest swing, or of the state's own when the victim
    has states too (both ports taken in the same one). A pair's own other
    half (pair_of) isn't its victim. Only the aggressor's tracks are worked
    out: an analog net with a track that close to its pour (a converter's
    switch node, declared in si.nets) is named in not_judged.
    ANOTHER LAYER. A victim on any copper layer the aggressor can see (no
    pour of either layer, or of one between, at that point) is taken the same
    way: the two traces at their own heights and sideways offset between the
    nearest real planes (lib/impedance.lc_layers), and kb, kf for two unlike
    lines (coupling_lc). A net beside the aggressor on both layers adds up.
    THE PLANE is the nearest pour above and below at each point, not the
    stackup's next layer (#2484); so are the ones behind every Z0 and delay
    here, where a gap under PLANE_GAP_MM (an antipad) is bridged. With no pour
    on either side there is nothing to solve against: a run long enough to
    matter is named in not_judged, and beside the clock on its own layer it
    is still held to the figure over the next layer, the least it can be.
 7. TIMING (si_skew). Nets of one source-synchronous group (RMII TX, RMII
    RX with REF_CLK, I2S) are held to SKEW_UI of their unit interval in
    flight-time spread.

Every SI net's figures are in the report (`nets`), so a net that passes
still shows its length, delay, Z0 and critical length.

 8. CROSSTALK SIMULATED (si_crosstalk_sim). The top N estimates (--xtalk-sim N,
    si.xtalk_sim_top, default XTALK_SIM_TOP; 0 = none) at or past
    XTALK_SIM_FLOOR of their budget go through sim_si.simulate_pair: the routed
    pair as coupled lines with its real terminations. `crosstalk_sim` holds
    estimate vs simulated for each. The estimate is the launched-step formula
    at the full swing on matched ends, so the two differ by the driver's divider
    and by what the ends reflect. No ngspice here: `not_run` says so and the
    estimates stand. An orientation whose deck ran away (a victim peak past
    the swing, #1728) is named in the pair's `si_sim_failed` and in
    not_judged; the pair is judged on the rest, or by the estimate alone.

 9. DEAD-END BRANCHES (si_stub_long). Copper that leaves the net's longest
    pad-to-pad path and does not rejoin it, to a pad or to nothing, reflects
    the edge back once its one-way delay passes t_rise / 6, the same limit
    as rule 2 (#1632). Each branch's delay is summed per layer and width;
    one that ends in a resistor to a rail, of at most twice Z0, is terminated
    and not a stub. check_via_stubs judges the unused part of a via barrel.
    A track end on another track's body is no joint to KiCad, so a branch
    drawn that way is left to DRC.
10. CLASS-D OUTPUTS INTO INPUTS (classd_aggressor). A class-D amplifier's
    output nets (lib/classd.py finds the parts by their pins, or by a
    `blocks` entry of topology class-d-amp) swing the supply in ~10 ns. Rule
    6's NEXT and FEXT, walked along each audio input net and the nets behind
    its coupling capacitor, against tracks and pours of every such output on
    the same layer; a rail or ground pour between them stops it. More than 1%
    of the input's peak signal warns: si.classd_input_v, else the supply over
    the gain a part of amp_inputs.yaml is strapped to, else 1 V rms line
    level. `classd` in the report holds every input's figure (#1632). Coupling
    between layers and through the package is not judged, and these formulas
    take a victim matched at both ends: an audio input is not, so its real
    noise is at least this.
11. CROSSTALK BETWEEN PAIRS (si_pair_crosstalk, lib/pairxtalk.py). Every
    constraints diff_pairs entry with a rate of 1 Gb/s or more, an edge or an
    f_max_ghz drives every other declared pair beside it, on its own layer or
    another it can see. All four wires of each section are solved together
    (impedance.pair_coupling) and NEXT and FEXT add up along the run at the
    lane's top frequency (half its symbol rate). Over -30 dB from one
    neighbour, or -26 dB from all, warns; the listener's crosstalk_db moves
    both (#2485). `pair_crosstalk` in the report holds every pair's worst
    neighbours; a declared pair that could not be judged is in not_judged.

CLI: --pcb board.kicad_pcb [--constraints constraints.json] [--out report.json]
     [--xtalk-sim N]. exit 0/1/2 per SPEC section 6.

constraints.json["si"] (all optional):
    {"nets": {"/ETH_CLK": {"class": "osc_clock", "t_rise_ns": 1.5,
                           "z0_ohm": 50, "z0_tol_pct": 15,
                           "driver_ohm": 20, "swing_v": 3.3}},
     "ignore": ["/SLOW_CLK"],          # not an SI net, whatever its name
     "victims": {"/VREF": "analog"},   # analog | digital | ignore
     "groups": [{"name": "rmii_tx", "nets": [...], "ui_ns": 20}],
     "xtalk_sim_top": 3,
     "classd_input_v": 1.4}            # peak audio at a class-D input (rule 10)
    A net's entry also takes driver ("U1" or "U1.3"), c_in_pf, r_in_ohm and
    noise_margin_v for the simulation (sim_si.py).
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import shapely
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import classd  # noqa: E402
import geom  # noqa: E402
import impedance  # noqa: E402
import netconn  # noqa: E402
import pairxtalk  # noqa: E402
from checklib import CheckError, violation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_return_path  # noqa: E402

SCRIPT = "check_si"
C_MM_PER_PS = 0.299792458
LUMPED_FRACTION = 6.0          # lumped while delay < t_rise / 6 (Johnson)
STEP_GAMMA = 0.10              # |reflection| between two long parts of a net
Z_TOL_PCT_SE = 20.0            # single-ended target tolerance
Z_TOL_PCT_DIFF = 15.0          # USB 2.0 90 ohm +-15%; 100BASE-TX 100 +-15%
DRIVER_OHM = 20.0              # CMOS output impedance a series R adds to
SERIES_MATCH_GAMMA = 0.35      # (R + R_drv) vs Z0 miss tolerated at the source
SAMPLE_MM = 0.25               # crosstalk sampling step along an aggressor
CROSSTALK_GAP_H = 6.0          # victims looked for within this x height
PARALLEL_DEG = 30.0            # victim within this of the aggressor's heading
GAP_BIN_MM = 0.05              # edge gaps are solved on this grid
PLANE_GAP_MM = 2.0             # a shorter change of plane isn't a line of its own
SWING_V = 3.3
VICTIM_BUDGET = {"digital": 0.05, "analog": 0.01}
SKEW_UI = 0.10                 # flight-time spread allowed, fraction of UI
DEFAULT_ER = 4.5
MIN_CROSSING_MM = 0.25         # plane-gap crossing an inferred net is held to
XTALK_SIM_TOP = 3              # worst estimates simulated
XTALK_SIM_FLOOR = 0.25         # ... that reach this fraction of their budget

# class -> fastest edge and what the class asks. t_rise_ns is the 10-90 edge
# the class's drivers can make (an oscillator's ~1 ns, an MCU GPIO at full
# drive ~2 ns, USB FS's 4 ns minimum - USB 2.0 7.1.1.1, 100BASE-TX's 3 ns -
# ANSI X3.263 TP-PMD 9.1.6); clock: the net is edge-sensitive; zdiff: the
# pair's standard differential impedance; ui_ns: the unit interval a group's
# skew is held against. states: (swing V, edge ns) pairs of a class whose
# fastest edge isn't made at SWING_V, edge None for the net's own t_rise_ns. A
# class with a fast edge and a low swing needs them, or its crosstalk is worked
# out at 3.3 V (#1989). USB 2.0 high speed: 400 mV a line, 500 ps at the
# fastest; the same pair falls back to full speed: 3.3 V, 4 ns.
CLASSES = {
    "crystal": {"t_rise_ns": 2.0, "aggressor": False, "victim": "analog"},
    "osc_clock": {"t_rise_ns": 1.0, "clock": True, "aggressor": True},
    "clock": {"t_rise_ns": 2.0, "clock": True, "aggressor": True},
    "rmii": {"t_rise_ns": 2.0, "aggressor": True, "ui_ns": 20.0},
    "i2s": {"t_rise_ns": 2.0, "aggressor": True},
    "spi": {"t_rise_ns": 2.0, "aggressor": True},
    "usb_fs": {"t_rise_ns": 4.0, "aggressor": True, "zdiff": 90.0},
    "usb_hs": {"t_rise_ns": 0.5, "aggressor": True, "zdiff": 90.0,
               "states": ((0.4, None), (3.3, 4.0))},
    "eth_mdi": {"t_rise_ns": 3.0, "aggressor": True, "zdiff": 100.0},
}

# (leaf-name regex, class), first match wins; the leaf is the net name after
# its last "/", upper-cased. I2C, MDC/MDIO, UART and reset lines are slow by
# design and match nothing.
NAME_RULES = [
    (r"^(ETH|RMII|REF|PHY|ENET)_?(REF_?)?CLK(_?IN|_?OUT)?$", "osc_clock"),
    (r"(^|_)(OSC|XO|TCXO)(_?OUT)?$", "osc_clock"),
    (r"(^|_)(MCLK|SYSCLK|CLKOUT|CLK_OUT|MCO\d?)$", "osc_clock"),
    (r"^RMII_(TXD\d|RXD\d|TX_?EN|CRS_?DV|RX_?ER|RX_?DV)$", "rmii"),
    (r"(^|_)(BCK|BCLK|SCK|SCLK|SPI_?CLK|CLK)$", "clock"),
    (r"^I2S\d?_", "i2s"),
    (r"(^|_)(LRCK|LRCLK|WS|SDATA|SDIN|SDOUT)$", "i2s"),
    (r"(^|_)(MOSI|MISO|SDO|SDI|COPI|CIPO)$", "spi"),
    (r"^USB\d?_?(D[PM]|DP|DN|D_?P|D_?N|D\+|D-)$", "usb_fs"),
    # a port or role in the name: USB_UP_DP, USB_DN_DM, USBC_DP, CTRL_USB_DN
    # (a SuperSpeed USB3_TX_D_P isn't full speed)
    (r"^(?!.*(TX|RX|SS))(.*_)?USB[A-Z0-9]*(_[A-Z0-9]+)*_D(_?[PMN]|[+-]|PLUS|MINUS)$", "usb_fs"),
    (r"^(ETH|PHY|MDI)\d?_?(TX|RX|TD|RD)[PN+-]$", "eth_mdi"),
    # 1000BASE-T's four bidirectional pairs A-D (#510): MDI1_A_P, BI_DA+,
    # TRD0_P, TXRX1P_A (Microchip switches), MDI0+ (Realtek), and the line
    # side after the magnetics as a port's L1_A_P
    (r"^((ETH|PHY)\d?_?)?MDI\d?_?([A-D]|[0-3])_?[PN+-]$", "eth_mdi"),
    (r"^((ETH|PHY)\d?_?)?(BI_?D[A-D][PN+-]|D[A-D][+-])$", "eth_mdi"),
    (r"^((ETH|PHY)\d?_?)?TRD\d_?[PN+-]$", "eth_mdi"),
    (r"^TXRX\d?_?[PM]_[A-D]$", "eth_mdi"),
    (r"^L\d_[A-D]_[PN]$", "eth_mdi"),
]

# USB names that mean a pair only when the other half is on the board too:
# USB_DP_C / USB_DM_C (a side after the polarity), USB_UDP / USB_UDN,
# USB_UP_P / USB_UP_N. Alone, USB_DN_EN or USB_UP_N is a slow signal.
PAIR_NAME_RE = re.compile(r"^(?!.*(TX|RX|SS))(.*_)?USB[A-Z0-9]*(_[A-Z0-9]+)*?_("
                          r"[UD]?D(_?[PMN]|[+-])(_[A-Z0-9]+)*|"
                          r"(UP|DN|DS|HOST|DEV|OTG|HUB)\d?_[PMN])$")
# a differential half by name that no class covers: noted, not judged
HALF_RE = re.compile(r"(^|_)(D|TX|RX|SS_?TX|SS_?RX|CLK|CK|LANE)\d?_?([PMN]|[+-])$")

POWER_RE = re.compile(r"^(GND|AGND|DGND|PGND|EARTH|VSS|VCC|VDD|VBUS|VIN|VBAT|"
                      r"PVDD|AVDD|DVDD)|^([+-]?\d+V\d*[A-Z]?|\+.*)$", re.I)
ANALOG_RE = re.compile(r"(AUDIO|AMP_IN|_IN\d?[PMN]$|DAC[LR]_|ADC_|LIN_|LINE|"
                       r"MIC|VREF|REF[PQN]?$|SENSE|ISNS|ISENSE|OP[LR]_|"
                       r"(^|_)(MAIN|SUB\d?)_?(L|R|OUT|DAC)$|TAP)", re.I)


def leaf(net: str) -> str:
    return net.rsplit("/", 1)[-1].upper()


def classify(net: str) -> str | None:
    name = leaf(net)
    for rx, cls in NAME_RULES:
        if re.search(rx, name):
            return cls
    return None


def halves(net: str) -> list[str]:
    """The names the other half of a pair could have: the polarity after a D
    (USB_DP_C -> USB_DM_C, USB_DN_C), or last in the name, swapped."""
    other = {"P": ("M", "N"), "M": ("P",), "N": ("P",), "+": ("-",), "-": ("+",),
             "PLUS": ("MINUS",), "MINUS": ("PLUS",)}
    out = []
    for rx in (r"^(.*(?:^|[/_])[UD]?D_?)(PLUS|MINUS|[PMN+-])((?:_[A-Z0-9]+)*)$",
               r"^(.+)([PMN+-])()$"):
        m = re.match(rx, net, re.I)
        if m:
            out += [m[1] + (y.lower() if m[2].islower() else y) + m[3]
                    for y in other[m[2].upper()]]
    return out


def is_power(net: str, power_nets: set) -> bool:
    return net in power_nets or bool(POWER_RE.match(leaf(net)))


# ------------------------------------------------------------ line model

def bridge(runs, short=None) -> list[tuple]:
    """[(what, mm)] with equal neighbours joined and, shortest first, each
    stretch under `short` given to the longer of its neighbours."""
    short = PLANE_GAP_MM if short is None else short
    out: list[list] = []

    def joined(rows):
        got: list[list] = []
        for what, mm in rows:
            if got and got[-1][0] == what:
                got[-1][1] += mm
            else:
                got.append([what, mm])
        return got

    out = joined(runs)
    while len(out) > 1:
        i = min(range(len(out)), key=lambda k: out[k][1])
        if out[i][1] >= short:
            break
        beside_it = [k for k in (i - 1, i + 1) if 0 <= k < len(out)]
        out[i][0] = out[max(beside_it, key=lambda k: out[k][1])][0]
        out = joined(out)
    return [(what, mm) for what, mm in out]


class LineModel:
    """Z0 and eps_eff per (layer, width) on the board's stackup, and the
    crosstalk coefficients per (layer, width, edge gap), against the planes the
    copper really has: `planes` is (above, below) from window() or over(), a
    layer name or None each. Left out, they are the neighbouring copper layers,
    poured or not, for a caller with no place on the board. Solves are cached
    (the field solver's own lru_cache keys the cross-section)."""

    def __init__(self, bg: geom.BoardGeom):
        self.bg = bg
        self.st = bg.stackup
        self.planar = len(bg.copper_layers) >= 2 and bool(self.st.dielectrics)
        self._cache: dict = {}

    def _geom(self, layer):
        st = self.st
        above, below = st.adjacent(layer)
        t = st.copper_thickness.get(layer, 0.035)
        if above is None or below is None:
            ref = below or above
            return ("ms", st.height_between(layer, ref), t,
                    st.epsilon_between(layer, ref))
        (hb, eb), (hf, ef) = impedance.stripline_sides(st.side(layer, above),
                                                       st.side(layer, below))
        return ("sl", hb, hf, t, eb, ef)

    def stacked(self, layer, planes) -> bool:
        """The planes are the layer's neighbours, so the stackup's own section
        holds."""
        return planes is None or tuple(planes) == tuple(self.st.adjacent(layer))

    def height(self, layer, planes=None) -> float:
        """Dielectric to the nearer plane. With no plane at all the stackup's
        is kept: it still sets how far to look for what can't be judged."""
        if not self.planar:
            return self.bg.thickness
        if not self.stacked(layer, planes) and any(planes):
            return min(self.st.height_between(layer, p) for p in planes if p)
        g = self._geom(layer)
        return g[1] if g[0] == "ms" else min(g[1], g[2])

    def line(self, layer, w, planes=None) -> dict:
        """{z0, eps_eff, tpd_ps_mm, model}; z0 None with no plane."""
        key = ("line", layer, round(w, 4), None if self.stacked(layer, planes) else planes)
        if key in self._cache:
            return self._cache[key]
        out = None
        if self.planar:
            try:
                g = self._geom(layer) if key[3] is None else ("far",)
                if g[0] == "far":
                    r, model = self._far_line(layer, w, planes), "no plane"
                    if r:
                        model = "stripline" if all(planes) else "coated microstrip" \
                            if None in self.st.adjacent(layer) else "embedded microstrip"
                elif g[0] == "ms":
                    r = impedance.field_microstrip(w, g[1], g[2], g[3])
                    model = "coated microstrip"
                else:
                    r = impedance.field_stripline(w, g[1], g[2], g[3], g[4], g[5])
                    model = "stripline"
                out = r and {"z0": r["z0"], "eps_eff": r["eps_eff"], "model": model}
            except (ValueError, RuntimeError, ZeroDivisionError):
                out = None
        if out is None:
            out = {"z0": None, "eps_eff": (DEFAULT_ER + 1) / 2, "model": "no plane"}
        out["tpd_ps_mm"] = math.sqrt(out["eps_eff"]) / C_MM_PER_PS
        self._cache[key] = out
        return out

    def _far_line(self, layer, w, planes) -> dict | None:
        sec = self.section(*planes)
        if sec is None:
            return None
        under, slabs, top, mask = sec
        return impedance.line_layers(round(w, 4), *under(layer), slabs, top, mask)

    def beside_lc(self, layer, w1, w2, gap, planes=None) -> dict | None:
        """2x2 L, C per metre of two lines on one layer, `gap` edge to edge.
        None with no plane."""
        key = ("lc", layer, round(w1, 4), round(w2, 4), round(gap, 4),
               None if self.stacked(layer, planes) else planes)
        if key not in self._cache:
            if key[5] is None:
                g = self._geom(layer)
                lc = impedance.lc_microstrip(w1, w2, gap, *g[1:4]) if g[0] == "ms" \
                    else impedance.lc_stripline(w1, w2, gap, *g[1:6])
            else:
                sec = self.section(*planes)
                lc = None
                if sec is not None:
                    under, slabs, top, mask = sec
                    y, t = under(layer)
                    lc = impedance.lc_layers(round(w1, 4), y, round(w2, 4), y,
                                             round(gap + (w1 + w2) / 2.0, 4), t, t,
                                             slabs, top, mask)
            self._cache[key] = lc
        return self._cache[key]

    def coupled(self, layer, w, gap, planes=None) -> dict | None:
        """Two identical lines w wide, `gap` edge to edge: kb, kf."""
        gap = max(GAP_BIN_MM, round(gap / GAP_BIN_MM) * GAP_BIN_MM)
        far = not self.stacked(layer, planes)
        key = ("pair", layer, round(w, 4), round(gap, 4), planes if far else None)
        if key in self._cache:
            return self._cache[key]
        out = None
        if self.planar and far:
            try:
                lc = self.beside_lc(layer, w, w, gap, planes)
                out = lc and impedance.coupling_lc(lc)
            except (ValueError, RuntimeError, ZeroDivisionError):
                out = None
        elif self.planar:
            g = self._geom(layer)
            try:
                if g[0] == "ms":
                    r = impedance.field_microstrip(w, g[1], g[2], g[3], gap, even=True)
                else:
                    r = impedance.field_stripline(w, g[1], g[2], g[3], g[4], g[5],
                                                  gap, even=True)
                out = impedance.coupling(r)
            except (ValueError, RuntimeError, ZeroDivisionError):
                out = None
        self._cache[key] = out
        return out

    # -- two lines on different layers

    def poured(self, layer, x, y) -> bool:
        """A pour of any net covers this point of the layer (an unfilled one
        is read by its outline)."""
        key = ("pour", layer)
        if key not in self._cache:
            u = unary_union([z.fill_on(layer) if z.fills.get(layer)
                             else Polygon(z.outline).buffer(0)
                             for z in self.bg.zones_of(layer=layer) if not z.teardrop
                             and (z.fills.get(layer) or len(z.outline) > 2)])
            shapely.prepare(u)
            self._cache[key] = u
        u = self._cache[key]
        return not u.is_empty and bool(shapely.contains_xy(u, x, y))

    def window(self, layer, x, y) -> tuple:
        """(plane above, plane below, [other layers in sight]) of a trace at
        this point: the nearest pour each way, None when there is none, and the
        copper layers between that have no pour here."""
        ls = self.st.copper_layers
        i, seen, ends = ls.index(layer), [], []
        for step in (-1, 1):
            k, end = i + step, None
            while 0 <= k < len(ls):
                if self.poured(ls[k], x, y):
                    end = ls[k]
                    break
                seen.append(ls[k])
                k += step
            ends.append(end)
        return ends[0], ends[1], seen

    def over(self, line, layer) -> list[tuple]:
        """[(planes, mm)] along a run of copper, in its own order. A stretch
        under PLANE_GAP_MM (an antipad, a crossing) takes the longer
        neighbour's planes: it is too short for an edge to see."""
        key = ("over", layer, tuple(line.coords))
        if key not in self._cache:
            n = max(1, int(line.length / SAMPLE_MM))
            dx, runs = line.length / n, []
            for i in range(n):
                pt = line.interpolate((i + 0.5) * dx)
                planes = self.window(layer, pt.x, pt.y)[:2] if self.planar else (None, None)
                runs.append((planes, dx))
            self._cache[key] = bridge(runs)
        return self._cache[key]

    def tpd(self, t) -> float:
        """Delay per mm of a track, over the planes it runs over."""
        runs = self.over(t.shape, t.layer)
        total = sum(mm for _, mm in runs)
        if not total:
            return self.line(t.layer, t.width)["tpd_ps_mm"]
        return sum(self.line(t.layer, t.width, p)["tpd_ps_mm"] * mm
                   for p, mm in runs) / total

    def coupling_speed(self, t) -> float:
        """mm/ps along a track for the crosstalk sums. A part with no plane
        counts at the speed it would have over the stackup's neighbour, as its
        coupling does, so the two make one floor."""
        runs = self.over(t.shape, t.layer)
        ps = sum(self.line(t.layer, t.width, p if any(p) else None)["tpd_ps_mm"] * mm
                 for p, mm in runs)
        return sum(mm for _, mm in runs) / ps if ps else 1.0 / self.tpd(t)

    def cross_reach(self, layer, above, below) -> float:
        hs = [self.st.height_between(layer, p) for p in (above, below) if p]
        return CROSSTALK_GAP_H * (min(hs) if hs else self.height(layer))

    def screened(self, layer, vlayer, x, y) -> bool:
        """At the victim's point a pour on the aggressor's layer, or on one
        between the two, stands over it."""
        ls = self.st.copper_layers
        i, j = ls.index(layer), ls.index(vlayer)
        return any(self.poured(ls[k], x, y) for k in range(i, j, 1 if j > i else -1))

    def cross_lc(self, layer, vlayer, above, below, wa, wv, offset) -> dict | None:
        """2x2 L, C per metre of a trace on `layer` and one on `vlayer`, centres
        `offset` apart in plan, between the planes window() found. None when
        neither side has a plane or the section can't be solved."""
        step = GAP_BIN_MM * 2 ** max(0, math.floor(math.log2(max(offset, 1e-3) / 0.5)))
        off = round(round(offset / step) * step, 4)
        key = ("cross", layer, vlayer, above, below, round(wa, 4), round(wv, 4), off)
        if key not in self._cache:
            try:
                self._cache[key] = self._cross(layer, vlayer, above, below, wa, wv, off)
            except (ValueError, RuntimeError, ZeroDivisionError):
                self._cache[key] = None
        return self._cache[key]

    def _cross(self, layer, vlayer, above, below, wa, wv, off) -> dict | None:
        sec = self.section(above, below)
        if sec is None:
            return None
        under, slabs, top, mask = sec
        (ya, ta), (yv, tv) = under(layer), under(vlayer)
        return impedance.lc_layers(round(wa, 4), ya, round(wv, 4), yv, off, ta, tv,
                                   slabs, top, mask)

    def section(self, above, below) -> tuple | None:
        """(underside and thickness of a trace on a layer, slabs, top plane's
        height, mask) between two planes, for impedance.lc_layers and
        pair_coupling; None when there is no plane on either side."""
        st, ls = self.st, self.st.copper_layers
        if (above is None and below is None) or not st.dielectrics:
            return None
        # walk from the reference plane to the other plane, or to the far face
        ref, far = (below, above) if below else (above, None)
        step = -1 if below else 1
        end = ls.index(far) if far else (0 if step < 0 else len(ls) - 1)
        y, at, slabs, k = 0.0, {}, [], ls.index(ref)
        while k != end:
            h, er, kind = st.side(ls[k], ls[k + step])
            slabs.append((round(y, 6), round(y + h, 6), er))
            y += h
            k += step
            at[ls[k]] = (y, (h, er, kind), k)

        def under(ly):
            """The trace's underside: it stands on the dielectric it was etched
            on (impedance.stripline_sides), so it may hang from the one above."""
            y0, near, k = at[ly]
            t = st.copper_thickness.get(ly, 0.035)
            if 0 <= k + step < len(ls):
                away = st.side(ly, ls[k + step])
                if impedance.stripline_sides(near, away)[0] != near[:2]:
                    return round(y0 - t, 6), t
            return round(y0, 6), t

        m = impedance.JLC_MASK
        return (under, tuple(slabs), round(y, 6) if far else None,
                (m["c1"], m["c2"], m["er"]))


# ------------------------------------------------------------ per net

def line_length(bg, net) -> tuple[float, bool]:
    """Longest pad-to-pad path on the net's copper graph; (total copper,
    False) when fewer than two pads connect."""
    length, _, _ = longest_path(bg, net)
    if length is None:
        return sum(t.length for t in bg.tracks_of(net)), False
    return length, True


def longest_path(bg, net) -> tuple[float | None, netconn.NetGraph, tuple | None]:
    """(length, graph, (pad node, pad node)) of the longest pad-to-pad path;
    length and ends None when fewer than two pads connect."""
    pads = bg.pads_of(net)
    g = netconn.build(bg, net, cut_vias=True)
    nodes = list(dict.fromkeys(n for n in (netconn.pad_node(g, p) for p in pads) if n))
    best = ends = None
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            d = netconn.shortest_path_len(g, a, b)
            if d is not None and (best is None or d > best):
                best, ends = d, (a, b)
    return best, g, ends


def stubs(bg, lm: LineModel, net, power_nets, limit_ps: float) -> list[dict]:
    """The dead-end branches off the net's longest pad-to-pad path whose
    delay passes limit_ps, longest first. A branch that ends in a resistor to
    a rail or ground of no more than twice its line's Z0 is terminated there,
    so it is not a stub."""
    _, g, ends = longest_path(bg, net)
    if ends is None:
        return []
    _, steps = netconn.shortest_path(g, *ends)
    main = {ends[0]} | {v for _, v, _, _ in steps}
    out = []
    for b in netconn.dead_ends(
            g, main, lambda t, mm: mm * lm.tpd(t)):
        if b["cost"] <= limit_ps:
            break
        ref = b["tip"][1] if b["tip"][0] == "pad" else None
        if ref and _terminates(bg, lm, net, ref, power_nets):
            continue
        out.append({"ref": ref, "delay_ps": b["cost"], "length_mm": b["length_mm"],
                    "pos": _node_xy(bg, net, b["foot"]),
                    "tip": _node_xy(bg, net, b["tip"])})
    return out


def _terminates(bg, lm, net, ref, power_nets) -> bool:
    pads = bg.pads_of(ref=ref)
    if not re.match(r"^R\d", ref) or len(pads) != 2:
        return False
    far = next((p.net for p in pads if p.net != net), None)
    r = ohms((bg.footprints.get(ref) or {}).get("value"))
    z0 = parts_of(bg, lm, net)[0]["z0"]
    return bool(far and is_power(far, power_nets) and r and z0 and r <= 2 * z0)


def _node_xy(bg, net, node):
    if node[0] == "pt":
        return node[1]
    if node[0] == "via":
        return bg.vias_of(net)[node[1]].at
    return next(p.center for p in bg.pads_of(net)
                if (p.ref, p.number) == node[1:])


def parts_of(bg, lm: LineModel, net) -> list[dict]:
    """The net's copper grouped by (layer, width, planes), longest first."""
    by: dict = {}
    for t in bg.tracks_of(net):
        for planes, mm in lm.over(t.shape, t.layer):
            k = (t.layer, round(t.width, 3), planes)
            by[k] = by.get(k, 0.0) + mm
    out = []
    for (layer, w, planes), length in sorted(by.items(), key=lambda kv: -kv[1]):
        ln = lm.line(layer, w, planes)
        out.append({"layer": layer, "width_mm": w, "length_mm": length,
                    "planes": [p for p in planes if p],
                    "z0": ln["z0"], "eps_eff": ln["eps_eff"],
                    "tpd_ps_mm": ln["tpd_ps_mm"], "model": ln["model"]})
    return out


def ohms(value) -> float | None:
    """A resistor's Value field in ohms: 33, 33R, 4R7, 1k, 0R, 0."""
    if not value:
        return None
    s = str(value).strip().upper().replace("Ω", "").replace("OHM", "")
    s = s.split()[0] if s.split() else s
    m = re.match(r"^(\d*)([RKM])(\d*)$", s)
    if m and (m.group(1) or m.group(3)):
        mult = {"R": 1.0, "K": 1e3, "M": 1e6}[m.group(2)]
        return float(f"{m.group(1) or 0}.{m.group(3) or 0}") * mult
    m = re.match(r"^(\d+(?:\.\d+)?)([KM]?)", s)
    if m:
        return float(m.group(1)) * {"": 1.0, "K": 1e3, "M": 1e6}[m.group(2)]
    return None


def series_resistors(bg, net, power_nets) -> list[dict]:
    """Two-pin resistors with one pin on `net` and the other on another
    signal net: in series with the line (a pull-up's far pin is a rail)."""
    out = []
    for p in bg.pads_of(net):
        if not re.match(r"^R\d", p.ref):
            continue
        pads = bg.pads_of(ref=p.ref)
        if len(pads) != 2:
            continue
        other = next(q for q in pads if q is not p)
        if not other.net or other.net == net or is_power(other.net, power_nets):
            continue
        out.append({"ref": p.ref, "other_net": other.net,
                    "value": (bg.footprints.get(p.ref) or {}).get("value"),
                    "ohm": ohms((bg.footprints.get(p.ref) or {}).get("value")),
                    "pos": p.center})
    return out


def rep_point(bg, net):
    tks = bg.tracks_of(net)
    if tks:
        c = max(tks, key=lambda t: t.length).shape.interpolate(0.5, normalized=True)
        return (c.x, c.y)
    pads = bg.pads_of(net)
    return pads[0].center if pads else None


# ------------------------------------------------------------ crosstalk

def _heading(line, d):
    a = line.interpolate(max(0.0, d - 0.05))
    b = line.interpolate(min(line.length, d + 0.05))
    return math.atan2(b.y - a.y, b.x - a.x)


def _seg_heading(line, pt):
    """Heading of the straight piece of `line` nearest pt."""
    d = line.project(pt)
    return _heading(line, d)


def pours_beside(bg, lm: LineModel, aggressor: str, analog) -> list[str]:
    """One line per analog net with a track in crosstalk's reach of the
    aggressor's pour on the same layer. The line model takes tracks only, and
    a converter's switch node is mostly a pour, so the pair is named."""
    out = []
    for layer in bg.copper_layers:
        zones = [z for z in bg.zones_of(aggressor, layer) if not z.teardrop]
        # an unfilled pour is read by its outline
        pour = unary_union([
            z.fill_on(layer) if z.fills.get(layer) else Polygon(z.outline).buffer(0)
            for z in zones if z.fills.get(layer) or len(z.outline) > 2])
        if pour.is_empty:
            continue
        near: dict = {}
        for t in bg.tracks_of(layer=layer):
            if t.net == aggressor or not t.net or not analog(t.net):
                continue
            reach = CROSSTALK_GAP_H * max(lm.height(layer, p)
                                          for p, _ in lm.over(t.shape, layer))
            gap = t.shape.distance(pour) - t.width / 2
            if gap <= reach:
                near.setdefault(t.net, []).append(
                    (max(gap, 0.0), t.shape.intersection(
                        pour.buffer(reach + t.width / 2)).length))
        for v, hits in sorted(near.items()):
            out.append(f"its pour on {layer} comes within "
                       f"{min(g for g, _ in hits):.2f} mm of analog {v}, "
                       f"{sum(n for _, n in hits):.1f} mm of it in reach; "
                       "crosstalk reads tracks only, so check it by hand")
    return out


def beside(tree, items, pt, ha, reach, wanted, wa=None) -> dict:
    """Net -> (distance to centreline, track) of the nearest track of each
    wanted net within PARALLEL_DEG of heading ha and `reach` edge to edge. With
    wa (the aggressor's width, one layer) the two may not touch. Across layers
    the reach is wide, so a point past the track's end is not beside it."""
    best: dict = {}
    for j in tree.query(pt.buffer(reach + 0.5)):
        vt = items[int(j)]
        if not wanted(vt.net):
            continue
        dist = vt.shape.distance(pt)
        gap = dist - ((wa or 0.0) + vt.width) / 2.0
        if gap > reach or (wa is not None and gap <= 0):
            continue
        hv = _seg_heading(vt.shape, pt)
        dang = abs((math.degrees(ha - hv) + 90.0) % 180.0 - 90.0)
        if dang > PARALLEL_DEG:
            continue
        if wa is None:
            foot = vt.shape.interpolate(vt.shape.project(pt))
            if abs((pt.x - foot.x) * math.cos(hv) + (pt.y - foot.y) * math.sin(hv)) > SAMPLE_MM:
                continue
        if vt.net not in best or gap < best[vt.net][0]:
            best[vt.net] = (gap, dist, vt)
    return best


def crosstalk(bg, lm: LineModel, aggressor: str, t_r_ps: float, victims_ok,
              index, blind: dict | None = None) -> dict:
    """Victim net -> {next, fext, coupled_mm, min_gap_mm, layer, victim_layer,
    pos}. min_gap_mm is edge to edge in plan, so it is negative where one runs
    over the other. `blind` collects victim -> {mm, layers, pos} of the runs
    that have no plane on either side to solve against. One on the aggressor's
    own layer still counts, as if the stackup's neighbour were poured: the real
    coupling is higher, so what comes out is a floor. no_plane_mm says how much
    of the run that is."""
    acc: dict = {}

    def wanted(net):
        return net != aggressor and victims_ok(net)

    for at in bg.tracks_of(aggressor):
        layer = at.layer
        if at.length <= 0:
            continue
        tree, items = index.get(layer, (None, []))
        v_mm_ps = lm.coupling_speed(at)
        n = max(1, int(at.length / SAMPLE_MM))
        dx = at.length / n
        for i in range(n):
            d = (i + 0.5) * dx
            pt = at.shape.interpolate(d)
            ha = _heading(at.shape, d)
            above, below, seen = lm.window(layer, pt.x, pt.y) if lm.planar else (None, None, [])
            planes = (above, below)
            reach = CROSSTALK_GAP_H * lm.height(layer, planes) + at.width

            def unsolved(vnet, vlayer):
                if blind is not None:
                    b = blind.setdefault(vnet, {"mm": 0.0, "layers": (layer, vlayer),
                                                "pos": (pt.x, pt.y), "v": v_mm_ps,
                                                "plane": above or below})
                    b["mm"] += dx

            here: dict = {}     # victim -> [(kb, kf, gap, its layer)]
            bare: dict = {}     # victim -> mm of this step with no plane
            if tree is not None:
                for vnet, (gap, _, _) in beside(tree, items, pt, ha, reach, wanted,
                                                at.width).items():
                    c = lm.coupled(layer, at.width, gap, planes)
                    if c is None:
                        unsolved(vnet, layer)
                        # no plane couples more than the stackup's own would,
                        # so that one gives a floor worth judging
                        c = None if any(planes) else lm.coupled(layer, at.width, gap)
                        if c is None:
                            continue
                        bare[vnet] = dx
                    here.setdefault(vnet, []).append((c["kb"], c["kf"], gap, layer))
            for vlayer in seen:
                vtree, vitems = index.get(vlayer, (None, []))
                if vtree is None:
                    continue
                far = lm.cross_reach(layer, above, below) + at.width
                for vnet, (_, dist, vt) in beside(vtree, vitems, pt, ha, far, wanted).items():
                    foot = vt.shape.interpolate(vt.shape.project(pt))
                    if lm.screened(layer, vlayer, foot.x, foot.y):
                        continue
                    lc = lm.cross_lc(layer, vlayer, above, below, at.width, vt.width, dist)
                    if lc is None:
                        unsolved(vnet, vlayer)
                        continue
                    c = impedance.coupling_lc(lc)
                    here.setdefault(vnet, []).append(
                        (c["kb"], c["kf"], dist - (at.width + vt.width) / 2.0, vlayer))
            for vnet, found in here.items():
                a = acc.setdefault(vnet, {"kb_dx": 0.0, "kf_dx": 0.0, "kb_max": 0.0,
                                          "coupled_mm": 0.0, "bare_mm": 0.0, "runs": {}})
                a["kb_dx"] += sum(f[0] for f in found) * dx
                a["kf_dx"] += sum(f[1] for f in found) * dx
                a["kb_max"] = max(a["kb_max"], sum(f[0] for f in found))
                a["coupled_mm"] += dx
                a["bare_mm"] += bare.get(vnet, 0.0)
                for kb, _, gap, vlayer in found:
                    # one layer: the closest place names the finding; two
                    # layers are a run of their own, named when it couples more
                    run = a["runs"].setdefault(None if vlayer == layer else (layer, vlayer), {
                        "kb_dx": 0.0, "min_gap_mm": math.inf})
                    run["kb_dx"] += kb * dx
                    if gap < run["min_gap_mm"]:
                        run.update(min_gap_mm=gap, layer=layer, victim_layer=vlayer,
                                   pos=(pt.x, pt.y), v=v_mm_ps)
    out = {}
    for vnet, a in acc.items():
        run = max(a["runs"].values(), key=lambda q: q["kb_dx"])
        l_sat = run["v"] * t_r_ps / 2.0
        nxt = min(a["kb_max"], a["kb_dx"] / l_sat)
        fxt = abs(a["kf_dx"]) / (run["v"] * t_r_ps)
        out[vnet] = {"next": nxt, "fext": fxt, "coupled_mm": a["coupled_mm"],
                     "no_plane_mm": a["bare_mm"],
                     **{k: run[k] for k in ("min_gap_mm", "layer", "victim_layer", "pos")}}
    return out


def where_text(x) -> str:
    if x["layer"] == x["victim_layer"]:
        bare = x.get("no_plane_mm") or 0.0
        return (f"on {x['layer']}, {x['min_gap_mm']:.2f} mm apart at the closest"
                + (f" (at least: {bare:.1f} mm of it has no plane above or below)"
                   if bare >= PLANE_GAP_MM else ""))
    g = x["min_gap_mm"]
    how = f"{g:.2f} mm apart in plan" if g > 0 else "one over the other"
    return (f"from {x['layer']} to {x['victim_layer']} with no plane between, "
            f"{how} at the closest")


def fix_text(x) -> str:
    if x["layer"] == x["victim_layer"]:
        pour = ("Pour ground under the run, space them out"
                if (x.get("no_plane_mm") or 0.0) >= PLANE_GAP_MM else "Space them out")
        return f"{pour} (3x the height to the plane) or shorten the run"
    return ("Put a plane between the two layers, move one sideways, or let them "
            "cross at a right angle")


def pair_finding(f) -> dict:
    """The violation for one of pairxtalk.judge's findings."""
    v, x = f["victim"], {**f["worst"], "victim_layer": f["worst"]["other_layer"]}
    nxt, fxt = pairxtalk.db(x["next"]), pairxtalk.db(x["fext"])
    if f["sum_db"] is None:
        level = fxt if x["one_way"] else max(nxt, fxt)
        head = (f"the pair {f['from']['name']} couples {level:.1f} dB into {v['name']} at "
                f"{x['f_ghz']:.3g} GHz ({f['from']['basis']})")
    else:
        level = f["sum_db"]
        head = (f"{f['count']} pairs together couple {level:.1f} dB into {v['name']}, most "
                f"of it from {f['from']['name']} at {x['f_ghz']:.3g} GHz")
    way = "both sent the same way, so FEXT counts" if x["one_way"] else "the larger counts"
    return violation(
        SCRIPT, "warning", x["pos"], x["layer"], v["p"], [],
        f"{head}: NEXT {nxt:.1f} dB, FEXT {fxt:.1f} dB ({way}) over "
        f"{x['coupled_mm']:.1f} mm {where_text(x)}; the limit is {f['limit_db']:g} dB. "
        f"{fix_text(x)}",
        SCRIPT, kind="si_pair_crosstalk", aggressor=f["from"]["p"],
        next_db=checklib.rnd(nxt, 1), fext_db=checklib.rnd(fxt, 1),
        level_db=checklib.rnd(level, 1), limit_db=f["limit_db"],
        at_ghz=checklib.rnd(x["f_ghz"], 2), coupled_mm=checklib.rnd(x["coupled_mm"], 1),
        min_gap_mm=checklib.rnd(x["min_gap_mm"], 3), victim_layer=x["victim_layer"],
        same_way=x["one_way"], summed=f["sum_db"] is not None)


def blind_runs(net, blind, t_r_ps, budget_of) -> list[str]:
    """not_judged lines for runs beside or over a victim with no plane either
    side. kb can't pass 0.5, so a run too short to reach the budget
    even then is left out."""
    long = {v: b for v, b in blind.items()
            if 0.5 * b["mm"] / (b["v"] * t_r_ps / 2.0) > budget_of(v)}
    if not long:
        return []
    v, b = max(long.items(), key=lambda kv: kv[1]["mm"])
    more = f", and {len(long) - 1} more" if len(long) > 1 else ""
    on = " and ".join(dict.fromkeys(b["layers"]))
    return [f"{net}: runs along {v} for {b['mm']:.1f} mm ({on}"
            f"{more}) and their crosstalk isn't worked out: "
            + ("the section couldn't be solved" if b["plane"]
               else "no plane above or below either, so no return path to solve against"
               + (", and it is higher than the figure given for them"
                  if len(set(b["layers"])) == 1 else ""))]


# ------------------------------------------------------------ the check

OSC_REF = re.compile(r"^(Y|X|XO|OSC|XTAL)\d")


def oscillator_parts(bg, net, power_nets) -> tuple[list, list]:
    """(oscillators, crystals) on the net, directly or through a series
    resistor (Y2 -> R60 -> /ETH_CLK). A Y/X part with a pin on a supply
    rail is an oscillator driving a logic edge; one without is a crystal
    (its pins are the resonator and GND)."""
    nets = [net] + [s["other_net"] for s in series_resistors(bg, net, power_nets)]
    osc, xtal = [], []
    for n in nets:
        for p in bg.pads_of(n):
            if not OSC_REF.match(p.ref) or p.ref in osc + xtal:
                continue
            supplied = any(q.net and is_power(q.net, power_nets)
                           and not re.match(r"^(A|D|P)?GND", leaf(q.net))
                           for q in bg.pads_of(ref=p.ref))
            (osc if supplied else xtal).append(p.ref)
    return osc, xtal


def drive_states(spec) -> list[tuple[float, float]]:
    """(swing V, edge ns) of each state the net drives. A swing_v in the
    constraints is the one swing there is; a class with no states has one."""
    edge = spec.get("t_rise_ns", 2.0)
    states = CLASSES.get(spec.get("class"), {}).get("states")
    if spec.get("swing_v") is not None or not states:
        return [(float(spec.get("swing_v", SWING_V)), edge)]
    return [(float(v), edge if t is None else t) for v, t in states]


def budget_swing(spec_a, spec_v, swing) -> float:
    """The swing a victim's budget is a share of, for an aggressor driving
    `swing`: its own, or its largest state's when only it has states."""
    if len(drive_states(spec_a)) == 1 or len(drive_states(spec_v)) > 1:
        return swing
    return max(swing, *(v for v, _ in drive_states(spec_a)))


def resolve(bg, cons, power_nets=frozenset()) -> dict:
    """net -> spec (class defaults, then the constraints' own entry). A
    clock's class follows its driver: an oscillator's edge is ~1 ns, an
    MCU pin's ~2 ns, whatever the net is called."""
    si = (cons or {}).get("si") or {}
    ignore = set(si.get("ignore") or [])
    given = si.get("nets") or {}
    out = {}
    for net in sorted(n for n in bg.nets if n):
        if net in ignore:
            continue
        spec = dict(given.get(net) or {})
        if net not in given and is_power(net, power_nets):
            continue
        cls = spec.get("class") or classify(net)
        if cls is None and PAIR_NAME_RE.search(leaf(net)) \
                and any(h in bg.nets for h in halves(net)):
            cls = "usb_fs"
        if not spec.get("class") and (cls in ("osc_clock", "clock") or cls is None):
            osc, xtal = oscillator_parts(bg, net, power_nets)
            if xtal and not osc:
                cls = "crystal"
            elif cls is not None:
                cls = "osc_clock" if osc else "clock"
        if cls is None and net not in given:
            continue
        base = dict(CLASSES.get(cls, {"t_rise_ns": 2.0, "aggressor": True}))
        base.update(spec)
        base["class"] = cls or "declared"
        out[net] = base
    return out


def victim_class(net, si, power_nets, specs=None) -> str:
    v = (si.get("victims") or {}).get(net) or ((specs or {}).get(net) or {}).get("victim")
    if v:
        return v
    if is_power(net, power_nets):
        return "ignore"
    return "analog" if ANALOG_RE.search(leaf(net)) else "digital"


def pair_of(net, specs) -> str | None:
    """The other half of a differential-class net, by name."""
    name = net
    for a, b in (("DP", "DM"), ("DP", "DN"), ("D+", "D-"), ("TXP", "TXN"),
                 ("RXP", "RXN"), ("TDP", "TDN"), ("RDP", "RDN"), ("TX+", "TX-"),
                 ("RX+", "RX-"), ("_P", "_N"), ("+", "-"), ("P", "N")):
        for x, y in ((a, b), (b, a)):
            if name.upper().endswith(x):
                cand = name[: -len(x)] + (y if name[-len(x):].isupper() else y.lower())
                if cand in specs:
                    return cand
    # a pair letter after the polarity: TXRX1P_A / TXRX1M_A (#510)
    m = re.search(r"([PMpm])(_[A-Da-d])$", name)
    if m:
        y = {"P": "M", "M": "P", "p": "m", "m": "p"}[m.group(1)]
        cand = name[: m.start()] + y + m.group(2)
        if cand in specs:
            return cand
    return next((h for h in halves(net) if h in specs), None)


def unclassed_pairs(bg, cons, specs) -> list[str]:
    """Nets named like two halves of a fast pair that neither a class nor the
    constraints cover: nothing here judges them, and the report says so."""
    said = set((cons.get("si") or {}).get("ignore") or [])
    said |= {e.get("net") for e in cons.get("high_speed") or [] if isinstance(e, dict)}
    for e in cons.get("diff_pairs") or []:
        if isinstance(e, dict):
            said |= {e.get("p"), e.get("n")}
    out = []
    for net in sorted(n for n in bg.nets if n and n not in specs and n not in said):
        mate = next((h for h in halves(net) if h in bg.nets), None)
        if mate and net < mate and mate not in said and mate not in specs \
                and HALF_RE.search(leaf(net)):
            out.append(f"{net} and {mate}: named like a differential pair but no class "
                       "fits, so not judged; give both a class in si.nets, or list "
                       "them in si.ignore")
    return out


def run(argv=None):
    ap = argparse.ArgumentParser(description="Signal integrity of the nets that need it.")
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints", help="constraints.json (optional si block)")
    ap.add_argument("--out")
    ap.add_argument("--xtalk-sim", type=int, metavar="N",
                    help="simulate the N worst crosstalk estimates (0 = none)")
    args = ap.parse_args(argv)

    cons = checklib.load_json(args.constraints, "constraints") \
        if args.constraints and Path(args.constraints).is_file() else {}
    bg = geom.load_board(Path(args.pcb))
    si = cons.get("si") or {}
    power_nets = {p.get("net") for p in cons.get("power", []) if isinstance(p, dict)}
    # a teardrop is a zone too, but not a pour: counting it made every
    # teardropped signal net a power net and skipped it (#633)
    power_nets |= {z.net for z in bg.zones_of() if z.net and not z.teardrop}
    lm = LineModel(bg)
    specs = resolve(bg, cons, power_nets)
    declared_hs = {e.get("net") for e in cons.get("high_speed", []) if isinstance(e, dict)}

    index = {}
    for layer in bg.copper_layers:
        items = [t for t in bg.tracks_of(layer=layer) if t.length > 0]
        index[layer] = (STRtree([t.shape for t in items]) if items else None, items)

    violations: list[dict] = []
    nets_out: list[dict] = []
    done_pairs: set = set()
    estimates: list[dict] = []
    not_judged: list[str] = unclassed_pairs(bg, cons, specs)
    for net, spec in specs.items():
        if spec.get("aggressor", True):
            not_judged += [f"{net} ({spec['class']}): {why}" for why in
                           pours_beside(bg, lm, net, lambda v: victim_class(
                               v, si, power_nets, specs) == "analog")]
        if not bg.tracks_of(net):
            not_judged.append(f"{net} ({spec['class']}): not routed")
            continue
        if spec["class"] == "crystal":
            # a resonator's sine, not an edge: no line rules, but every
            # aggressor is held to the analog budget beside it
            nets_out.append({"net": net, "class": "crystal",
                             "length_mm": checklib.rnd(sum(t.length for t in bg.tracks_of(net)), 2),
                             "vias": len(bg.vias_of(net))})
            continue
        t_r_ps = float(spec["t_rise_ns"]) * 1000.0
        parts = parts_of(bg, lm, net)
        length, ok = line_length(bg, net)
        tot = sum(p["length_mm"] for p in parts) or 1.0
        tpd = sum(p["tpd_ps_mm"] * p["length_mm"] for p in parts) / tot
        delay = length * tpd
        l_crit = t_r_ps / (LUMPED_FRACTION * tpd)
        tline = length > l_crit
        main = parts[0]
        pos = rep_point(bg, net)
        series = series_resistors(bg, net, power_nets)
        facts = {"net": net, "class": spec["class"], "t_rise_ns": spec["t_rise_ns"],
                 "length_mm": checklib.rnd(length, 2), "path": "pad-to-pad" if ok else "total copper",
                 "delay_ps": checklib.rnd(delay, 1), "critical_mm": checklib.rnd(l_crit, 1),
                 "transmission_line": tline,
                 "z0_ohm": checklib.rnd(main["z0"], 1) if main["z0"] else None,
                 "model": main["model"],
                 "parts": [{"layer": p["layer"], "width_mm": p["width_mm"],
                            "planes": p["planes"],
                            "length_mm": checklib.rnd(p["length_mm"], 2),
                            "z0_ohm": checklib.rnd(p["z0"], 1) if p["z0"] else None}
                           for p in parts],
                 "series_r": [{k: v for k, v in s.items() if k != "pos"} for s in series]}
        common = {"si_class": spec["class"], "length_mm": checklib.rnd(length, 2),
                  "critical_mm": checklib.rnd(l_crit, 1), "t_rise_ns": spec["t_rise_ns"]}

        bare = sum(p["length_mm"] for p in parts if not p["planes"])
        if tline and bare and (main["z0"] is None or bare >= l_crit):
            not_judged.append(
                f"{net} ({spec['class']}): {bare:.1f} mm of its {tot:.1f} mm has no "
                "pour above or below it, so there is no plane to work its impedance "
                "out against" + ("; its ringing and impedance target aren't judged"
                                 if main["z0"] is None else ""))

        # 3. termination of an edge-sensitive transmission line
        if tline and spec.get("clock") and main["z0"]:
            real = [s for s in series if s["ohm"] is None or s["ohm"] > 1.0]
            r_drv = float(spec.get("driver_ohm", DRIVER_OHM))
            if not real:
                violations.append(violation(
                    SCRIPT, "warning", pos, main["layer"], net, [s["ref"] for s in series],
                    f"{net} ({spec['class']}, t_r {spec['t_rise_ns']} ns) runs "
                    f"{length:.0f} mm, past its {l_crit:.0f} mm critical length, with "
                    f"no series termination: its edges ring and can double-clock. "
                    f"Put ~{max(0.0, main['z0'] - r_drv):.0f} ohm in series at the "
                    f"driver (Z0 {main['z0']:.0f} ohm less ~{r_drv:.0f} ohm driver)",
                    SCRIPT, kind="si_unterminated_clock", z0_ohm=checklib.rnd(main["z0"], 1),
                    **common))
                facts["termination"] = "none"
            else:
                r = real[0]
                if r["ohm"] is not None:
                    src = r["ohm"] + r_drv
                    gam = (src - main["z0"]) / (src + main["z0"])
                    facts["termination"] = {"ref": r["ref"], "ohm": r["ohm"],
                                            "source_gamma": checklib.rnd(gam, 3)}
                    if abs(gam) > SERIES_MATCH_GAMMA:
                        violations.append(violation(
                            SCRIPT, "warning", r["pos"], main["layer"], net, [r["ref"]],
                            f"{net}: series {r['ref']} {r['value']} plus ~{r_drv:.0f} ohm "
                            f"driver is {src:.0f} ohm against a {main['z0']:.0f} ohm line "
                            f"(source reflection {gam:+.2f}); make it "
                            f"~{max(0.0, main['z0'] - r_drv):.0f} ohm",
                            SCRIPT, kind="si_series_mismatch", **common))
                else:
                    facts["termination"] = {"ref": r["ref"], "ohm": None}

        # 9. dead-end branches
        found = stubs(bg, lm, net, power_nets, t_r_ps / LUMPED_FRACTION)
        for s in found:
            where = f"at {s['ref']}" if s["ref"] else "in open copper"
            violations.append(violation(
                SCRIPT, "warning", s["pos"], None, net, [s["ref"]] if s["ref"] else [],
                f"{net} ({spec['class']}, t_r {spec['t_rise_ns']} ns): a "
                f"{s['length_mm']:.0f} mm branch leaves its {length:.0f} mm main "
                f"run and ends {where}, {s['delay_ps']:.0f} ps away, past the "
                f"{t_r_ps / LUMPED_FRACTION:.0f} ps (t_r / {LUMPED_FRACTION:g}) an "
                f"edge hides: it reflects back into every receiver on the net. "
                f"Route the net through its pads in a chain, or shorten the branch",
                SCRIPT, kind="si_stub_long", stub_mm=checklib.rnd(s["length_mm"], 2),
                stub_ps=checklib.rnd(s["delay_ps"], 1),
                tip=[checklib.rnd(c, 3) for c in s["tip"]], **common))
        facts["stubs_long"] = len(found)

        # 4. impedance steps and targets
        if tline:
            long_parts = [p for p in parts if p["z0"] and p["length_mm"] >= l_crit]
            if len(long_parts) >= 2:
                zs = sorted(long_parts, key=lambda p: p["z0"])
                lo, hi = zs[0], zs[-1]
                gam = (hi["z0"] - lo["z0"]) / (hi["z0"] + lo["z0"])

                def over(p, same=lo["layer"] == hi["layer"]):
                    return f" over {' and '.join(p['planes'])}" if same else ""

                facts["impedance_step_gamma"] = checklib.rnd(gam, 3)
                if gam > STEP_GAMMA:
                    violations.append(violation(
                        SCRIPT, "warning", pos, hi["layer"], net, [],
                        f"{net}: {lo['width_mm']} mm on {lo['layer']}{over(lo)} is "
                        f"{lo['z0']:.0f} ohm and {hi['width_mm']} mm on {hi['layer']}"
                        f"{over(hi)} {hi['z0']:.0f} ohm, both longer than the {l_crit:.0f} mm "
                        f"critical length: a {gam:.2f} reflection at the step",
                        SCRIPT, kind="si_impedance_step", gamma=checklib.rnd(gam, 3),
                        **common))
            target = spec.get("z0_ohm")
            if target and main["z0"]:
                tol = float(spec.get("z0_tol_pct", Z_TOL_PCT_SE))
                miss = 100.0 * (main["z0"] - float(target)) / float(target)
                if abs(miss) > tol:
                    violations.append(violation(
                        SCRIPT, "error" if abs(miss) > 2 * tol else "warning", pos,
                        main["layer"], net, [],
                        f"{net}: {main['width_mm']} mm on {main['layer']} is "
                        f"{main['z0']:.1f} ohm against its {float(target):.0f} ohm "
                        f"target ({miss:+.0f}%, tolerance {tol:.0f}%)",
                        SCRIPT, kind="si_impedance_target",
                        z0_ohm=checklib.rnd(main["z0"], 1), target_ohm=float(target),
                        miss_pct=checklib.rnd(miss, 1), **common))
            mate = pair_of(net, specs) if spec.get("zdiff") else None
            if spec.get("zdiff") and not mate:
                not_judged.append(f"{net} ({spec['class']}): has a Zdiff "
                                  "target but no other half by name, so no "
                                  "Zdiff was judged")
            if mate and tuple(sorted((net, mate))) not in done_pairs:
                done_pairs.add(tuple(sorted((net, mate))))
                if bg.tracks_of(mate):
                    violations.extend(pair_target(bg, net, mate, spec, common, pos))
                else:
                    not_judged.append(f"{net}/{mate}: {mate} is not routed, "
                                      "so no Zdiff was judged")

        # 5. return path of a transmission line
        if tline and net not in declared_hs and lm.planar:
            entry = {"net": net, "t_rise_ns": spec["t_rise_ns"],
                     "reference": spec.get("reference", "GND")}
            if spec.get("z0_ohm"):
                # over a hatch, check_return_path estimates the Z0 the
                # solid-plane line model above cannot see (#1010)
                entry.update(z0_ohm=spec["z0_ohm"], z0_tol_pct=float(
                    spec.get("z0_tol_pct", Z_TOL_PCT_SE)))
            try:
                vs, rp = check_return_path.check_net(bg, entry, check_return_path.K_DEFAULT)
            except CheckError:
                vs, rp = [], None
            # the corridor's flanks brushing a void are not a crossing: an
            # inferred net is held to a plane gap its centreline really
            # crosses (check_return_path holds a declared net to more)
            vs = [v for v in vs if v.get("kind") != "corridor_void"
                  or v.get("crossing_len_mm", 0.0) >= MIN_CROSSING_MM]
            for v in vs:
                v["check"] = v["source"] = SCRIPT
                v.update(si_class=spec["class"])
            violations.extend(vs)
            facts["return_via_radius_mm"] = rp and rp.get("return_via_radius_mm")
            if rp and spec.get("z0_ohm"):
                not_judged.extend(rp.get("not_judged", []))

        # 6. crosstalk from this net
        if spec.get("aggressor", True):
            by_victim: dict = {}
            other_half = pair_of(net, specs)   # coupled on purpose, and it carries the inverse
            blind: dict = {}
            for swing, edge in drive_states(spec):
                blind = {}
                xt = crosstalk(bg, lm, net, float(edge) * 1000.0,
                               lambda v: v != other_half and victim_class(
                                   v, si, power_nets, specs) != "ignore", index, blind)
                for vnet, x in xt.items():
                    vcls = victim_class(vnet, si, power_nets, specs)
                    # shares of this state's swing, the budget too
                    share = VICTIM_BUDGET.get(vcls, VICTIM_BUDGET["digital"])
                    ref = budget_swing(spec, specs.get(vnet) or {}, swing)
                    by_victim.setdefault(vnet, []).append(
                        {**x, "swing": swing, "t_rise_ns": edge, "victim_class": vcls,
                         "noise": max(x["next"], x["fext"]),
                         "budget": share if ref == swing else share * ref / swing})
            not_judged += blind_runs(
                net, blind, min(float(e) for _, e in drive_states(spec)) * 1000.0,
                lambda v: VICTIM_BUDGET.get(victim_class(v, si, power_nets, specs),
                                            VICTIM_BUDGET["digital"]))
            for states in by_victim.values():
                states.sort(key=lambda x: -x["noise"] / x["budget"])
            worst = []
            for vnet, states in sorted(by_victim.items(), key=lambda kv: -kv[1][0]["noise"]
                                       * kv[1][0]["swing"]):
                x = states[0]
                swing, noise, budget = x["swing"], x["noise"], x["budget"]
                vcls = x["victim_class"]
                rec = {"victim": vnet, "victim_class": vcls,
                       "next_pct": checklib.rnd(100 * x["next"], 2),
                       "fext_pct": checklib.rnd(100 * x["fext"], 2),
                       "noise_mv": checklib.rnd(1000 * swing * noise, 1),
                       "coupled_mm": checklib.rnd(x["coupled_mm"], 1),
                       "min_gap_mm": checklib.rnd(x["min_gap_mm"], 3),
                       "victim_layer": x["victim_layer"]}
                if x.get("no_plane_mm"):
                    rec["no_plane_mm"] = checklib.rnd(x["no_plane_mm"], 1)
                if len(worst) < 5:
                    worst.append({**rec, "layer": x["layer"]})
                estimates.append({"aggressor": net, "victim": vnet, "states": states, **x})
                if noise > budget:
                    in_mv = f" ({1000 * swing * budget:.0f} mV)" if len(states) > 1 else ""
                    violations.append(violation(
                        SCRIPT, "warning", x["pos"], x["layer"], vnet, [],
                        f"{net} ({spec['class']}, t_r {x['t_rise_ns']} ns) couples "
                        f"{100 * noise:.1f}% of its {swing:g} V swing "
                        f"(~{1000 * swing * noise:.0f} mV; NEXT {100 * x['next']:.1f}%, "
                        f"FEXT {100 * x['fext']:.1f}%) into {vcls} {vnet} over "
                        f"{x['coupled_mm']:.1f} mm {where_text(x)}; the "
                        f"budget is {100 * budget:.0f}%{in_mv}. {fix_text(x)}",
                        SCRIPT, kind="si_crosstalk", aggressor=net, **rec,
                        budget_pct=100 * budget))
            facts["crosstalk"] = worst
        nets_out.append(facts)

    # 10. class-D outputs into their inputs
    classd_out = classd_aggressors(bg, args.pcb, cons, lm, power_nets, violations,
                                   not_judged)

    # 11. declared pairs into each other
    pairs_out, found, unjudged = pairxtalk.judge(
        bg, lm, cons, lambda n: n in specs, index, _heading,
        impedance.pair_coupling, CROSSTALK_GAP_H, SAMPLE_MM)
    violations += [pair_finding(f) for f in found]
    not_judged += unjudged

    # 7. group timing
    groups = list(si.get("groups") or []) or auto_groups(specs)
    by_net = {f["net"]: f for f in nets_out}
    group_out = []
    for g in groups:
        members = [by_net[n] for n in g.get("nets", []) if n in by_net]
        if len(members) < 2 or not g.get("ui_ns"):
            continue
        delays = {m["net"]: m["delay_ps"] for m in members}
        spread = max(delays.values()) - min(delays.values())
        budget = SKEW_UI * float(g["ui_ns"]) * 1000.0
        group_out.append({"name": g.get("name"), "ui_ns": g["ui_ns"],
                          "spread_ps": checklib.rnd(spread, 1),
                          "budget_ps": checklib.rnd(budget, 1)})
        if spread > budget:
            slow = max(delays, key=delays.get)
            violations.append(violation(
                SCRIPT, "warning", rep_point(bg, slow), None, slow, [],
                f"group {g.get('name')}: flight times spread {spread:.0f} ps, past "
                f"{100 * SKEW_UI:.0f}% of its {g['ui_ns']} ns unit interval "
                f"({budget:.0f} ps); {slow} is the slowest",
                SCRIPT, kind="si_skew", group=g.get("name"),
                spread_ps=checklib.rnd(spread, 1), budget_ps=checklib.rnd(budget, 1)))

    # 8. the worst estimates, simulated
    top = args.xtalk_sim if args.xtalk_sim is not None else si.get("xtalk_sim_top", XTALK_SIM_TOP)
    sim_out = simulate_worst(bg, lm, estimates, int(top), specs, si, power_nets, violations,
                             not_judged)

    payload = checklib.report(SCRIPT, args.pcb, violations, nets=nets_out,
                              groups=group_out, stackup_assumed=bool(bg.stackup.assumed),
                              crosstalk_sim=sim_out, classd=classd_out, pair_crosstalk=pairs_out,
                              not_judged=not_judged,
                              nothing_to_judge=None if nets_out or classd_out or pairs_out else
                              "no classified net is routed" if specs else
                              "no net matches a signal class by name or si.nets")
    return payload, args.out


def classd_aggressors(bg, pcb, cons, lm, power_nets, violations, not_judged) -> list:
    """Module doc item 10. One finding per input net, at its worst output."""
    si = cons.get("si") or {}
    board = classd.board_of(bg, pcb)
    amps, unread = classd.amps(board, cons)
    not_judged += [f"{r} (class-d-amp): no output pin names in the netlist or "
                   "the board, so its outputs' coupling was not judged" for r in unread]
    if not amps:
        return []
    ignore = set(si.get("ignore") or [])
    ignore |= {n for n, v in (si.get("victims") or {}).items() if v == "ignore"}
    outs = {n for a in amps for n in a["outs"]} - ignore
    # the outputs are poured, so they are in power_nets; they shield nothing
    rails = power_nets - outs

    def is_rail(net):
        return is_power(net, rails)

    guards: dict = {}
    for z in bg.zones_of():
        if z.net and not z.teardrop and is_rail(z.net):
            for layer, fills in z.fills.items():
                guards.setdefault(layer, []).extend(fills)
    guards = {ly: unary_union(f) for ly, f in guards.items() if f}
    shapes = {n: classd.copper(bg, n) for n in sorted(outs)}
    swing = {}
    for a in amps:
        a["volts"] = classd.supply_volts(a, cons)
        if a["volts"] is None:
            not_judged.append(
                f"{a['ref']} (class-D amplifier): its supply's volts are in no "
                "`voltages` entry, net name or block, so its outputs' coupling "
                "was not judged")
            continue
        for n in a["outs"]:
            if n not in ignore:
                swing[n] = (a["ref"], a["volts"])
    out = []
    for a in amps:
        if a["volts"] is None:
            continue
        peak, basis = classd.input_volts(board, a, a["volts"], si)
        budget = VICTIM_BUDGET["analog"] * peak
        rec = {"ref": a["ref"], "value": a["value"], "supply_v": a["volts"],
               "outputs": sorted(set(a["outs"]) - ignore),
               "input_v": checklib.rnd(peak, 3), "input_v_from": basis,
               "budget_mv": checklib.rnd(1000 * budget, 1), "inputs": []}
        for vnet, pin in sorted(classd.input_nets(board, a, is_rail).items()):
            if vnet in ignore or vnet in outs:
                continue
            worst, bare = None, 0.0
            for onet, (oref, volts) in sorted(swing.items()):
                blind: dict = {}
                x = classd.coupling(bg, lm, shapes[onet], vnet, guards,
                                    classd.T_RISE_NS * 1000.0, CROSSTALK_GAP_H,
                                    SAMPLE_MM, blind)
                bare = max(bare, blind.get(vnet, 0.0))
                if x and (worst is None or x["noise"] * volts > worst["volts"]):
                    worst = {**x, "volts": x["noise"] * volts, "net": onet,
                             "ref": oref, "swing": volts}
            if bare >= PLANE_GAP_MM:
                not_judged.append(
                    f"{vnet} (into {a['ref']}'s {pin}): {bare:.1f} mm of it beside "
                    "a class-D output has no pour above or below, so more couples in "
                    "than the figure given")
            if worst is None:
                rec["inputs"].append({"net": vnet, "pin": pin, "noise_mv": 0.0})
                continue
            fact = {"aggressor": worst["net"],
                    "noise_mv": checklib.rnd(1000 * worst["volts"], 1),
                    "coupled_mm": checklib.rnd(worst["coupled_mm"], 1),
                    "min_gap_mm": checklib.rnd(worst["min_gap_mm"], 3)}
            rec["inputs"].append({"net": vnet, "pin": pin, **fact})
            if worst["volts"] > budget:
                violations.append(violation(
                    SCRIPT, "warning", worst["pos"], worst["layer"], vnet,
                    sorted({a["ref"], worst["ref"]}),
                    f"{vnet} feeds {a['ref']}'s {pin} and runs {worst['coupled_mm']:.1f} "
                    f"mm beside {worst['net']}, {worst['ref']}'s class-D output "
                    f"({worst['swing']:g} V in ~{classd.T_RISE_NS:g} ns), "
                    f"{worst['min_gap_mm']:.2f} mm apart at the closest on "
                    f"{worst['layer']}: ~{1000 * worst['volts']:.0f} mV couples in, past "
                    f"1% of its {peak:.2g} V peak signal ({1000 * budget:.0f} mV; "
                    f"{basis}). Route the input away from the output, or pour ground "
                    f"between them",
                    SCRIPT, kind="classd_aggressor", **fact,
                    budget_mv=checklib.rnd(1000 * budget, 1)))
        out.append(rec)
    return out


def simulate_worst(bg, lm, estimates, top, specs, si, power_nets, violations,
                   not_judged=None) -> dict:
    """Module doc item 8: estimate vs simulated for the top pairs. A deck that
    runs past its limit (a loaded machine) gets one retry at sim_si's longer
    limit; a pair the simulator still couldn't run goes in not_judged, so a
    lost simulation is never silent (#1377). A deck whose victim peaks pass
    the aggressor's swing ran away (sim_si.implausible): the same note, with
    si_sim_failed, and the pair is judged on the orientations that didn't
    (#1728)."""
    if top <= 0:
        return {"not_run": "off"}
    worst = sorted((e for e in estimates
                    if e["noise"] >= XTALK_SIM_FLOOR * e["budget"]),
                   key=lambda e: (-e["noise"] / e["budget"], e["aggressor"], e["victim"]))[:top]
    if not worst:
        return {"pairs": []}
    import sim_si
    import solvers
    why = sim_si.available()
    if why:
        return {"not_run": why, "pairs_waiting": [[e["aggressor"], e["victim"]] for e in worst]}
    pairs = []
    for e in worst:
        a, v = e["aggressor"], e["victim"]
        rec = {"aggressor": a, "victim": v, **estimate_mv(e)}
        failed = None
        try:
            try:
                r = sim_si.simulate_pair(bg, lm, a, v, specs, si, power_nets)
            except solvers.SolverTimeout as ex:
                rec["retried"] = str(ex)[:200]
                r = sim_si.simulate_pair(bg, lm, a, v, specs, si, power_nets,
                                         timeout=sim_si.DECK_RETRY_S)
        except (CheckError, solvers.SolverError, ValueError, FloatingPointError) as ex:
            failed = str(ex)[:300]
            r = {"not_simulated": failed}
        if failed is not None and not_judged is not None:
            not_judged.append(f"{a} -> {v}: crosstalk not simulated ({failed}); "
                              f"only the estimate judged it")
        rec.update(r)
        # held against the estimate of the state the simulation found worst
        rec.update(next((estimate_mv(x) for x in e["states"]
                         if x["swing"] == r.get("swing_v")), {}))
        if rec.get("sim_failed"):
            rec["si_sim_failed"] = rec.pop("sim_failed")
            if not_judged is not None:
                rest = "the other orientations" if "noise_v" in r \
                    else f"only the estimate ({rec['estimate_mv']:.0f} mV)"
                not_judged.append(
                    f"{a} -> {v}: si_sim_failed, the crosstalk deck ran "
                    f"away ({rec['si_sim_failed']}); {rest} judged it")
        if "noise_v" in r:
            rec.pop("noise_v")
            rec["sim_over_estimate"] = checklib.rnd(r["noise_mv"] / rec["estimate_mv"], 3) \
                if rec["estimate_mv"] else None
            if r["over_budget"]:
                far = max(r["ends"].items(), key=lambda kv: abs(kv[1]["peak_mv"])
                          if kv[1]["receiver"] else -1.0)
                over = "past" if r["over_margin"] else "inside"
                violations.append(violation(
                    SCRIPT, "warning", e["pos"], e["layer"], v, [],
                    f"{a} (t_r {r['t_rise_ns']:g} ns, {r['swing_v']:g} V) puts "
                    f"{r['noise_mv']:.0f} mV on {v} at receiver {far[0]}, simulated with "
                    f"the routed terminations (estimate {rec['estimate_mv']:.0f} mV): over "
                    f"the {r['budget_mv']:.0f} mV budget and {over} the "
                    f"{r['margin_mv']:.0f} mV noise margin, {r['coupled_mm']:.0f} mm "
                    f"coupled {where_text(e)}. {fix_text(e)}", SCRIPT, kind="si_crosstalk_sim",
                    aggressor=a, noise_mv=r["noise_mv"], estimate_mv=rec["estimate_mv"],
                    budget_mv=r["budget_mv"], margin_mv=r["margin_mv"],
                    over_margin=r["over_margin"], coupled_mm=r["coupled_mm"]))
        pairs.append(rec)
    return {"pairs": pairs}


def estimate_mv(x) -> dict:
    return {f"estimate{k}_mv": checklib.rnd(1000 * x["swing"] * x[n], 1)
            for k, n in (("", "noise"), ("_next", "next"), ("_fext", "fext"))}


def auto_groups(specs) -> list[dict]:
    """RMII's TX and RX halves, each with the reference clock."""
    clk = [n for n, s in specs.items() if re.search(r"(REF_?)?CLK", leaf(n))
           and s["class"] == "osc_clock" and re.match(r"(ETH|RMII|REF|PHY|ENET)", leaf(n))]
    out = []
    for half in ("TX", "RX"):
        nets = [n for n, s in specs.items() if s["class"] == "rmii"
                and (leaf(n).startswith(f"RMII_{half}")
                     or (half == "RX" and "CRS" in leaf(n)))]
        if nets:
            out.append({"name": f"rmii_{half.lower()}", "nets": nets + clk,
                        "ui_ns": CLASSES["rmii"]["ui_ns"]})
    return out


def pair_target(bg, p, n, spec, common, pos) -> list[dict]:
    """A transmission-line differential pair against its standard Zdiff."""
    import check_diffpair
    _, _, stats = check_diffpair.coupling_stats(bg, p, n, 1.0)
    gap = stats.get("nominal_gap_mm")
    imp = check_diffpair.pair_impedance(bg, p, n, gap)
    z = imp.get("zdiff_ohm")
    target = float(spec.get("zdiff_ohm", spec["zdiff"]))
    tol = float(spec.get("zdiff_tol_pct", Z_TOL_PCT_DIFF))
    if z is None:
        return [violation(
            SCRIPT, "warning", pos, imp.get("signal_layer"), p, [],
            f"{p}/{n} are a transmission line ({common['length_mm']} mm, critical "
            f"{common['critical_mm']} mm) but are not routed as a coupled pair "
            f"({imp.get('note', 'no gap')}): their {target:.0f} ohm differential "
            f"impedance is not held", SCRIPT, kind="si_pair_uncoupled", pair=[p, n],
            **common)]
    miss = 100.0 * (z - target) / target
    if abs(miss) <= tol:
        return []
    return [violation(
        SCRIPT, "error" if abs(miss) > 2 * tol else "warning", pos,
        imp.get("signal_layer"), p, [],
        f"{p}/{n} is {z:.0f} ohm differential as drawn "
        f"({check_diffpair.as_drawn(imp)}) against "
        f"{target:.0f} ({miss:+.0f}%, tolerance {tol:.0f}%)", SCRIPT,
        kind="si_impedance_target", pair=[p, n], zdiff_ohm=z, target_ohm=target,
        miss_pct=checklib.rnd(miss, 1), **common)]


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
