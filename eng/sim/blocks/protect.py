"""Protection testbench: a clamp network under IEC surge and ESD pulses.

Parent: a nonlinear shunt network driven by a standard current pulse
Domains: safety

In full: a nonlinear shunt network driven by a standard current
pulse, read at the node it protects. A TVS diode, an ESD array, a zener,
a series resistor or ferrite and the protected pin's own internal diodes
are all instances; the bench knows none of their topologies, only the
parts list, the stimulus, the line node and the protected node.

Stimuli (each run at + and - polarity, its own analysis):
    esd     IEC 61000-4-2 contact discharge: the standard's two-Heidler
            current (Ed.2 Annex B: 3.75 A/kV first peak, 2 A/kV at 30 ns,
            1 A/kV at 60 ns; this fit peaks at 3.73 A/kV at 1.46 ns) with
            the generator's 330 ohm in parallel; the level in kV
    surge   IEC 61000-4-5 combination wave as a Norton source: the
            standard's analytic 8/20 us short-circuit current (Ed.3
            Annex A), peak kV / z, with z in parallel. Exact for the
            short-circuit current the clamp sees when it clamps well below
            the open-circuit voltage; a clamp near the open-circuit
            voltage sees an 8/20 voltage instead of 1.2/50 (the real
            generator's open-circuit shape), which overstates the energy
            it turns away. z: 2 ohm (power line to line), 12 ohm (line to
            earth), 42 ohm (unshielded signal line, through the 40 ohm
            coupling resistor)

A clamp is a SPICE diode fitted to its datasheet: breakdown vbr at it,
dynamic resistance from the clamp voltage at the rated pulse current,
(vc - vbr_max) / ipp, and junction capacitance cj. At ipp the model's
clamp sits about n Vt ln(ipp / it) above the datasheet's vc (the diode's
own knee on top of the line), a few tenths of a volt: a little
pessimistic. A part that snaps back, whose vc is under vbr_max, is not
modelled: it gets no resistance, and its clamp can sit under vc.
Bidirectional parts are
two such diodes in anti-series. Each sits behind l_pkg (package plus the
trace and via to ground), which sets the ESD overshoot: L di/dt at 30 A per
ns is volts per nH.

An ESD array's I/O line (kind "array") is its two steering diodes and the
central clamp: line to rail through the upper diode, ground to line
through the lower one, and the clamp from rail to ground. A positive strike
goes up into the rail node, where the clamp and the rail's capacitors share
it; a negative one goes through the lower diode alone. The datasheet's
clamp voltage is the line-to-ground path at ipp, so the clamp's dynamic
resistance is what is left after the upper diode's drop there
(steer_vf). The rail is the array's VBUS / VCC pin: a node in rails, or,
with no rail given (the pin left open), a node of its own.

The protected pin is a capacitance plus, when it has a rail, the IC's own
ESD diodes to the rail and to ground, with on-resistance r_on; the rail is
held at its DC level, or, when the pin's rail is a node in rails (rail_node),
it is that node, which the strike can pump. Under ESD the
pin's share of the current is set by r_on against the clamp's dynamic
resistance and the trace inductance between them (give it as an L in
parts). A single guessed r_on fails every directly connected array whose
breakdown is above rail + 0.7 V, so without the IC's own r_on (from its TLP
curve) the ESD is run at both ends of a published range (R_ON_ENDS): a
bound on the pin is a finding only if it fails at both, a pass only if it
passes at both, and reported, saying which end failed, when they straddle
it. A DC absolute maximum is not an ESD limit either, so under ESD the pin
is judged by its current and its voltage only by vmax_esd.

The pin's current is judged like with like (SEED, Industry Council White Paper
3 Part II, 2012, 4.1.2): the strike's second peak, on the ~100 ns timescale of
HBM, against the pin's 100 ns TLP failure current (it2_a; absent, its HBM peak,
kV / 1.5 kohm: a 100 ns TLP pulse "corresponds well to an HBM discharge", ibid.
5.1.2), read as the pin's largest current from TLP_FROM to the run's end, after
the ~1 ns first peak has passed, and reported, not judged, when it is still
rising there. A pulse wider than the TLP's (a series inductor stretches it) is
also read as the 100 ns rectangle of its I2t over that window, and reported,
not judged, when that is over the limit: it needs somewhat more energy than the
TLP's to fail a pin (Wunsch-Bell), so its peak alone does not judge it, nor
does its I2t make it a finding. The first peak is a VF-TLP stress, which an HBM
rating does not describe: it is judged against the pin's VF-TLP failure current
(vf_it2_a) when given. Absent, it passes under the 100 ns limit (a ~1 ns pulse
fails a pin at a higher current than a 100 ns one, ibid. 4.1.2 and 5.1.2) and
is reported, not judged, above it.

p keys (SI units; * = required):
    line*       the node the pulse enters (the connector pin)
    protected*  {"node"*, "rail" (volts; None for a supply input), "vmax",
                 "vmin" (absolute maxima: default rail + 0.3 / -0.3),
                 "c" (5 pF), "r_on" (the pin diodes' on-resistance, ohm,
                 from the IC's TLP curve; absent: 1 ohm under surge, and
                 ESD run at both ends of "r_on_range" ([lo, hi] ohm,
                 default R_ON_ENDS; None: ESD reported, not judged;
                 "r_on_src": where a given range comes from)),
                 "vmax_esd" (the pin's ESD voltage limit, TLP
                 failure voltage), "i_max" (0.1 A, the JESD78 latch-up current
                 the pin's diodes may carry through a surge), "hbm_kv" (2:
                 the pin's HBM rating, whose 1.5 kohm peak current, kV / 1.5
                 A, stands for its 100 ns TLP failure current when it2_a is
                 not given), "it2_a" (the pin's 100 ns TLP failure current,
                 A), "vf_it2_a" (its VF-TLP failure current, A, a few ns:
                 the bound on the first peak), "rail_node"
                 (a node in rails: the pin's diodes go to it), "ref"}
    clamps*     [{"ref", "nodes": [cathode, anode], "vbr" (nominal at it)
                  or "vbr_min" / "vbr_max", "it" (1 mA), "vc", "ipp"
                  (the pulse rating vc is given at), "ipp_wave" ("8/20", or
                  "10/1000": rd and ipp are converted), "cj", "bidir", "vrwm",
                  "v_work" (the voltage it stands off, default p's),
                  "l_pkg" (the loop, H; default from "package", the outline
                  as eng.sim.esd_loop names it, with "loop_mm" (0) of track
                  shared with the line and "loop_vias" (1) to ground; no
                  package: 1 nH), "esd_kv" (its rated contact level),
                  "tc_ppm" (1000: breakdown rises about 0.1 %/K),
                  "tlp" ([V at 8 A, V at 16 A] read off its sheet's 100 ns
                  pulse curve, or "tlp_v16" and "r_dyn" from the table: the
                  ESD runs follow it, a snapback included, and surge keeps
                  vc and ipp; see eng.sim.esd_tlp);
                  kind "array": an ESD array's I/O line, nodes [line,
                  ground], "rail" (its VBUS node; None: open), "rs_steer"
                  (0.5 ohm, each steering diode), cj split between them}]
    rails       [{"node"*, "v"* (its DC level), "c" (the rail's capacitors,
                  lumped at the array's rail pin; none: 0), "c_tol" (0.3:
                  tolerance and DC bias), "esr" (10 mohm), "esl" (1 nH),
                  "l_src" (1 uH: the supply and its trace, which cannot
                  answer inside the pulse), "vmax" (the lowest absolute
                  maximum of the parts on it; default 1.1 v)}]
    parts       R / C / L between nodes (series resistors, ferrites as L,
                filter caps), as in eng.sim.blocks.stage
    strike      {"node"* (the connector's side), "parts"* (the series R / L
                from it to the line, caps on it), "at" (the connector's
                name)}: ESD is run there with the parts holding, and on the
                line with them arced over. A resistor's body can arc over
                at a strike's kilovolts, so a pin bound passes only if it
                passes arced over too, is a finding only if it fails even
                with them holding, and is reported in between
    esd_report  why the strike is more than the line can see (a jack's own
                transformer before it): a failed ESD bound on the pin is
                reported with it, not a finding
    surge_report  why the surge is not judged (nothing states how the port
                is fed): a failed surge bound is reported with it, not a
                finding
    esd         {"kv": 8} or None to skip; surge {"kv": 0.5, "z": 2} or None
    v_work      the line's highest working voltage: the clamp's vrwm must
                stand it off
    temps       [t_min, t_max] (default [-40, 85])
    tolerance   eng.sim.bench "tolerance" (default {"analysis": "wca"})

Measures (s = esd or surge): s_vpin_max and s_vpin_min (the protected node, +
and - pulse), s_vline_max, esd_vline_30 (the line under the + strike 30 ns
after its current passes a tenth of its first peak, where the standard gives
its 30 ns current), s_<clamp>_ipk (the larger of either polarity's peak),
s_iic_pk (the protected pin's diodes; under ESD, up to TLP_FROM: the first
peak) and esd_iic_tlp (their largest current from TLP_FROM to the run's
end), esd_iic_t100 (the current of a TLP_WIDTH rectangle with their I2t over
that window), esd_iic_tend (their current at the run's end over their largest,
either polarity's larger), s_<array>_iz (the array's central clamp, + pulse),
s_<rail>_vpk (the rail's peak) and s_<rail>_vend (the rail's caps at their
highest over the window's second half, under ESD of ESD_HOLD: the charge they
keep, which the supply cannot sink and holds for far longer than the pulse),
esd_<rail>_vend_max (v + the whole ESD charge over the rail's caps: the bound
when the charge's split is not known), and <clamp>_esd_margin_kv (its rated
level less the test level) and <clamp>_standoff = vrwm - v_work; with r_on
ranged, esdhi_vpin_p, esdhi_vpin_n, esdhi_iic_pk, esdhi_iic_tlp, esdhi_iic_t100
and esdhi_iic_tend are the same at the range's high end (the esd_ ones are at
its low end). With a strike node, esdup_ and esduphi_ are the pin's measures
with the parts before the clamp holding, esdup_<part>_vpk the peak across each,
and esdarc_ and esdheld_ the pin's worst arced over and best holding, which its
bounds are judged on. Bounds: under surge vpin within [vmin, vmax] and the pin's diode
current under i_max; under ESD, with r_on given or ranged, esd_iic_tlp under
the pin's 100 ns TLP current (and esd_iic_t100 under it and esd_iic_tend under
TLP_RISING, each reported when not), esd_iic_pk under its VF-TLP current when
given (else under the 100 ns one, reported when not), and vpin under vmax_esd
when given (ranged: each bound carries "ends", eng.sim.bench, and its "why"
names the range and its source); each clamp's surge current under its ipp (a
pass only when the generator's short-circuit current is under it too), both
margins at or above 0; s_<rail>_vend under the rail's vmax (esd_<rail>_vend_max
instead when the protected pin's diodes are guessed; a rail with no caps is
reported, not judged: what holds it is not in the bench). The rail's peak is
reported, not judged: it lasts nanoseconds, and a DC absolute maximum is not a
limit on that.
"""
from __future__ import annotations

import math
import re

from eng.sim import esd_loop, esd_tlp, margins
from eng.sim.blocks._common import Defaults, Net, ident, passives, tol_entry

# IEC 61000-4-2 Ed.2 Annex B, at 4 kV: i(t) = I1/k1 h(t/t1) e^(-t/t2) +
# I2/k2 h(t/t3) e^(-t/t4), h(x) = x^n / (1 + x^n)
_ESD = dict(t1=1.1e-9, t2=2e-9, t3=12e-9, t4=37e-9, i1=16.6, i2=9.3, n=1.8)
# IEC 61000-4-5 Ed.3 Annex A short-circuit current: (t/t1)^3 e^(-t/t2),
# normalised here to a peak of 1 (the peak is at t = 3 t2)
_SURGE = dict(t1=3.911e-6, t2=3.913e-6)
# the ESD current's whole charge per kV: the integral of the standard's
# current waveform, 146 nC (near the generator's 150 pF at 1 kV, 150 nC;
# tests/test_sim_blocks.py integrates _esd_expr to check it)
ESD_Q_PER_KV = 1.4619e-7
# when that current passes a tenth of its first peak: the standard counts its
# 30 ns and 60 ns from here
ESD_T10 = 0.171e-9
# the pin's ESD current is read for its 100 ns TLP bound from TLP_FROM to
# the run's end (ESD_END): the strike's second peak (2 A/kV at 30 ns),
# after the first (3.73 A/kV at 1.46 ns in this model, decaying with 2 ns)
# has passed. The IEC current alone peaks at 2.24 A/kV here (at 20 ns),
# near the usual "2 A TLP for 1 kV ESD" (TI SBOA304); its pulse is shorter
# than a 100 ns TLP rectangle at its peak, so for that shape the peak
# against It2 errs safe. A series inductor delays and widens the pin's
# current: 400 ns sees it past its peak (680 nH into a 1.15 ohm pin
# carries more I2t than its 100 ns peak by 400 ns; at 150 ns it did not
# yet), and a pin current still rising at the run's end has a peak the
# run does not see: reported
TLP_FROM, ESD_END = 10e-9, 400e-9
# the rail's caps are read for the charge they keep over the second half
# of the strike's first 150 ns, as before the run went to ESD_END: past
# that a small rail rings back through its supply's inductance (l_src),
# which a longer read would take for the supply sinking the charge
ESD_HOLD = 150e-9
# the pin current at the run's end over its largest in the window, above
# which it is taken as still rising
TLP_RISING = 0.98
TEND_FLOOR = 1e-3  # of the pin's limit: below it, leakage
# the TLP pulse the It2 is rated at: the window's current is also read as
# the 100 ns rectangle of its I2t (esd_iic_t100), so a pulse wider than
# the IEC shape's is not judged by its peak alone
TLP_WIDTH = 100e-9
# the protected pin's ESD diode on-resistance when the IC's TLP curve is
# not given: low end, TI SLAA530B's SEED example model of an MSP430 I/O
# (R_IC,on,min 1.15 ohm, an illustration, not a datasheet value); high end, the small on-chip diode TLP-measured in S. T. Ward,
# "Electrostatic Discharge (ESD) Protection in CMOS", MS thesis, U. Idaho
# (11.3 ohm). A low r_on draws more current into the pin; a high one lets
# the pin rise further
R_ON_ENDS = (1.15, 11.3)
R_ON_SRC = ("pin r_on {lo:g} ohm (TI SLAA530B SEED example, MSP430 I/O, "
            "illustrative) to {hi:g} ohm "
            "(Ward, U. Idaho thesis, small on-chip diode TLP)")


def _esd_expr() -> str:
    e = _ESD
    k1 = math.exp(-e["t1"] / e["t2"] * (e["n"] * e["t2"] / e["t1"])
                  ** (1 / e["n"]))
    k2 = math.exp(-e["t3"] / e["t4"] * (e["n"] * e["t4"] / e["t3"])
                  ** (1 / e["n"]))

    def term(i, k, ta, tb):
        x = f"pwr(time/{ta:.6g},{e['n']})"
        return f"{i / k:.8g}*{x}/(1+{x})*exp(-time/{tb:.6g})"
    return (f"{term(e['i1'], k1, e['t1'], e['t2'])}+"
            f"{term(e['i2'], k2, e['t3'], e['t4'])}")


def _tlp_meas(s: str, pol: str, agg: str) -> list[str]:
    win = f"FROM={TLP_FROM:g} TO={ESD_END:g}"
    return [f".meas tran {s}_iic_{pol} {agg} i(vic) FROM=0 TO={TLP_FROM:g}",
            f".meas tran {s}_iic_tlp_{pol} {agg} i(vic) {win}",
            f".meas tran {s}_iic_i2t_{pol} INTEG par('i(vic)*i(vic)') {win}",
            f".meas tran {s}_iic_end_{pol} FIND i(vic) AT={ESD_END:g}"]


def _tlp_post(s: str, lim: float) -> list[dict]:
    """The pin's window max, its I2t as a TLP_WIDTH rectangle, and how
    near its window max it still is at the run's end. That last ratio is
    floored at TEND_FLOOR of the pin's limit: a pin whose diodes never
    turn on carries leakage, flat to the end, and is not rising. Its I2t
    is floored at 0: with next to no current ngspice's INTEG rounds to
    about -1e-29, whose root is no number, so the check read as failed."""
    def rise(pol):
        return (f"abs({s}_iic_end_{pol}) / "
                f"max(abs({s}_iic_tlp_{pol}), {TEND_FLOOR * lim:.6g})")
    return [{"expr": f"max({s}_iic_tlp_p, -{s}_iic_tlp_n)",
             "name": f"{s}_iic_tlp"},
            {"expr": f"sqrt(max({s}_iic_i2t_p, {s}_iic_i2t_n, 0) / "
                     f"{TLP_WIDTH:g})",
             "name": f"{s}_iic_t100"},
            {"expr": f"max({rise('p')}, {rise('n')})",
             "name": f"{s}_iic_tend"}]


def _pin_lim(prot) -> tuple[float, str, bool]:
    """The protected pin's 100 ns TLP current: its It2 when given, else its
    HBM peak (kV / 1.5 kohm, 2 kV assumed when not given); what it is, and
    whether it was assumed."""
    it2 = prot.get("it2_a")
    if it2 is not None:
        return float(it2), f"its 100 ns TLP It2 {float(it2):g} A", False
    hbm, hsrc = prot.get("hbm_kv"), "its rating"
    if hbm is None:
        hbm, hsrc = 2.0, "assumed"
    lim = float(hbm) / 1.5
    return lim, (f"its HBM {float(hbm):g} kV ({hsrc}) / 1.5 kohm, "
                 f"{lim:.3g} A, for its 100 ns TLP It2"), hsrc == "assumed"


# MEASURED.md, "How often a pass is wrong"
FIRST_PEAK = ("the first ESD peak is not to be relied on: the real one was up "
              "to 1.5 times the block's on seven data sheets and five times "
              "it on an eighth (eng/sim/MEASURED.md)")
SURGE_I = ("a clamp's surge current is not to be relied on: it was compared "
           "with two plots of one part only. Pick a clamp whose ipp is over "
           "the generator's short-circuit current, its test voltage over its "
           "source resistance")


def _esd_pin_bounds(prot, dd, across, ends_of, name) -> list[dict]:
    """The protected pin's ESD current bounds, like with like (SEED): the
    strike's second peak against its 100 ns TLP current, the first peak
    against its VF-TLP current when given."""
    win = f"{TLP_FROM * 1e9:g} to {ESD_END * 1e9:g} ns"
    lim, what, assumed = _pin_lim(prot)
    if assumed:
        dd.assumed.append("protected pin HBM 2 kV: its 100 ns TLP It2 "
                          "taken as the HBM peak, 1.33 A")
    out = [{"measure": name("iic_tlp"), "max": lim,
            "why": across(f"esd: current into the protected pin's own "
                          f"diodes over the strike's second peak ({win}), "
                          f"under {what}"),
            **ends_of("iic_tlp")},
           {"measure": name("iic_t100"), "max": lim,
            "report": f"the pin's current over {win} carries more I2t "
                      f"than a {TLP_WIDTH * 1e9:g} ns pulse at the limit: "
                      f"a pulse wider than the TLP's, which needs somewhat "
                      f"more energy to fail (Wunsch-Bell), so its peak "
                      f"alone does not judge it",
            "why": across(f"esd: the pin's current over {win} as the "
                          f"{TLP_WIDTH * 1e9:g} ns rectangle of its I2t, "
                          f"under {what}"),
            **ends_of("iic_t100")},
           {"measure": name("iic_tend"), "max": TLP_RISING,
            # it guards the window max only: a tail still falling at the
            # run's end may yet add I2t, which 400 ns leaves negligible
            "report": f"the pin's current is still rising at the run's "
                      f"end ({ESD_END * 1e9:g} ns): its peak is later "
                      f"than the run sees",
            "why": across("esd: the pin's current past its peak by the "
                          "run's end (its current there over its "
                          f"largest from {win})"),
            **ends_of("iic_tend")}]
    vf = prot.get("vf_it2_a")
    if vf is None:
        dd.assumed.append("protected pin's ESD first peak (~1 ns): no "
                          "VF-TLP rating, so judged against the 100 ns "
                          "limit, a pass under it and reported over it "
                          "(give vf_it2_a from its VF-TLP curve)")
        out.append({
            "measure": name("iic_pk"), "max": lim,
            "report": "the first peak is over the pin's 100 ns limit; "
                      "a ~1 ns pulse fails it at a higher current, by "
                      "how much its HBM rating does not say (give "
                      "vf_it2_a from its VF-TLP curve)",
            "why": across(f"esd: peak current into the protected pin's "
                          f"own diodes (~1 ns first peak), under {what}"),
            **ends_of("iic_pk")})
        return out
    out.append({"measure": name("iic_pk"), "max": float(vf),
                "why": across(f"esd: peak current into the protected pin's "
                              f"own diodes, under its VF-TLP failure "
                              f"current {float(vf):g} A"),
                "no_pass": FIRST_PEAK,
                **ends_of("iic_pk")})
    return out


def _surge_expr() -> str:
    t1, t2 = _SURGE["t1"], _SURGE["t2"]
    norm = (3 * t2 / t1) ** 3 * math.exp(-3)
    x = f"(time/{t1:.6g})"
    return f"{x}*{x}*{x}*exp(-time/{t2:.6g})/{norm:.8g}"


_DIODE_VF = 0.54  # a diode at 1 mA with IS 1e-12: vt ln(1e-3 / 1e-12)
_STEER_IS = 1e-12
_STEER_RS = 0.5  # an array's steering diode, ohm, when nothing says
_VT_25 = 0.025693  # kT/q at 25 C


def _secs(t: str) -> float:
    """A SPICE time ('150n', '80u') in seconds."""
    m = re.fullmatch(r"([0-9.eE+-]+)([a-zA-Z]*)", t)
    k = {"": 1, "s": 1, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12,
         "f": 1e-15}[m.group(2).lower()]
    return float(m.group(1)) * k


def steer_vf(i: float, rs: float = _STEER_RS) -> float:
    """A steering diode's forward drop at current i (A), at 25 C."""
    return _VT_25 * math.log(i / _STEER_IS) + i * rs


# Two sheets rate their types at both 10/1000 and 8/20 us: Vishay's SM6T
# (600 W, 18 types) and ST's SMAJ (400 W, 26 types). The long pulse heats the
# junction and raises its breakdown, so the same silicon reads a higher
# dynamic resistance there. 8/20 over 10/1000 is 0.31 to 0.47 on SM6T, and on
# SMAJ mostly 0.44 to 0.57 with a median of 0.50: 0.50 is the safe side of the
# first and the middle of the second. The rated current is 5.1 to 5.25 times
# higher at 8/20 on SM6T and only 4.0 to 4.7 times on SMAJ: a limit takes the
# lowest.
RD_8_20 = 0.5
IPP_8_20 = 4.0


def _ipp_wave(c) -> str:
    w = c.get("ipp_wave") or "8/20"
    if w not in ("8/20", "10/1000"):
        raise ValueError(f"{c['ref']}: ipp_wave {w!r}: 8/20 or 10/1000")
    return w


def _clamp(c, nd, dd, params, tol, tc) -> tuple[list[str], dict]:
    r = ident(c["ref"])
    k, a = (nd(x) for x in c["nodes"])
    lo, hi = c.get("vbr_min"), c.get("vbr_max")
    if c.get("vbr") is not None:
        vbr = float(c["vbr"])
    elif lo is not None and hi is not None:
        vbr = (float(lo) + float(hi)) / 2
    elif lo is not None:
        vbr = float(lo) * 1.05
        dd.assumed.append(f"{c['ref']} vbr = 1.05 vbr_min (no max given)")
    else:
        raise ValueError(f"{c['ref']}: vbr or vbr_min")
    vbr_max = float(hi) if hi is not None else vbr
    if lo is not None and hi is not None:
        tol[f"vbr_{r}"] = {"lo": float(lo), "hi": float(hi),
                           "source": "datasheet VBR min / max"}
    elif lo is not None:
        tol[f"vbr_{r}"] = {"lo": float(lo), "hi": vbr,
                           "source": "datasheet VBR min, max assumed"}
    array = c.get("kind") == "array"
    if array and c.get("bidir"):
        raise ValueError(f"{c['ref']}: an ESD array's central clamp is "
                         "unidirectional (bidir is for a single clamp)")
    rs_s = float(c.get("rs_steer") or _STEER_RS)
    if array and c.get("rs_steer") is None:
        dd.assumed.append(f"{c['ref']} steering diodes: IS 1e-12, RS "
                          f"{_STEER_RS:g} ohm each")
    if c.get("vc") is not None and c.get("ipp"):
        ipp = float(c["ipp"])
        vc = float(c["vc"]) - (steer_vf(ipp, rs_s) if array else 0.0)
        rd = max(1e-3, (vc - vbr_max) / ipp)
        if _ipp_wave(c) == "10/1000":
            rd *= RD_8_20
        elif not c.get("ipp_wave"):
            dd.assumed.append(f"{c['ref']} vc and ipp are its 8/20 us rating "
                              "(a TVS sheet's main table is often 10/1000: "
                              "set ipp_wave)")
    else:
        rd = 0.5
        dd.assumed.append(f"{c['ref']} dynamic resistance = 0.5 ohm "
                          "(no vc at ipp)")
    it = float(c.get("it") or 1e-3)
    bidir = bool(c.get("bidir"))
    cj = float(c.get("cj") or 0)
    if not c.get("cj"):
        dd.assumed.append(f"{c['ref']} cj = 0 (none given)")
    lpk, ruled = c.get("l_pkg"), esd_loop.clamp_l(c)
    if lpk is None and ruled:
        lpk = ruled[0]
        dd.assumed.append(f"{c['ref']} l_pkg = {1e9 * lpk:.2g} nH ({ruled[1]}"
                          f"); {FIRST_PEAK}")
    elif lpk is None:
        lpk = 1e-9
        dd.assumed.append(f"{c['ref']} l_pkg = 1 nH (package, trace and "
                          f"via to ground); {FIRST_PEAK}")
    ppm = c.get("tc_ppm")
    if ppm is None:
        ppm = 1000.0
        dd.assumed.append(f"{c['ref']} breakdown tc = 1000 ppm/K")
    params[f"vbr_{r}"] = vbr
    params[f"rd_{r}"] = rd
    params[f"lpk_{r}"] = float(lpk)
    tc[f"vbr_{r}"] = float(ppm)
    if array:
        return _array(c, r, k, a, nd, it, cj, rs_s, vbr, rd)
    # each diode of a bidirectional pair carries vbr less the other's vf
    bv = f"{{vbr_{r}-{_DIODE_VF}}}" if bidir else f"{{vbr_{r}}}"
    rs = f"{{rd_{r}/2}}" if bidir else f"{{rd_{r}}}"
    model = (f".model dc_{r} D(IS=1e-12 N=1 BV={bv} IBV={it:.6g} RS={rs} "
             f"CJO={cj:.6g} TT=0)")
    lines = [f"* {c['ref']}: clamp, {'bi' if bidir else 'uni'}directional",
             model,
             f"Lp{r} {k} {r}_l {{lpk_{r}}}",
             f"Vs{r} {r}_l {r}_s 0"]
    if bidir:
        lines += [f"D{r}a {r}_m {r}_s dc_{r}", f"D{r}b {r}_m {a} dc_{r}"]
    else:
        lines.append(f"D{r} {a} {r}_s dc_{r}")
    info = {"ref": c["ref"], "r": r, "bidir": bidir, "vbr": vbr, "rd": rd}
    return lines, info


def _esd_lines(c, lines, info, nd):
    """The clamp's lines for the ESD runs: moved onto its sheet's pulse
    curve when it gives one, with the breakdown's tolerance and temperature
    carried over. Surge, far slower, keeps vc and ipp."""
    on = esd_tlp.on_curve(c)
    if on is c:
        return lines
    par: dict = {}
    new, ninfo = _clamp(on, nd, Defaults({}), par, {}, {})
    r = info["r"]
    shift = par[f"vbr_{r}"] - info["vbr"]
    info["curve"] = esd_tlp.points(c)
    return [ln.replace(f"vbr_{r}", f"vbr_{r}+({shift:.6g})")
            .replace(f"rd_{r}", f"{par[f'rd_{r}']:.6g}") for ln in new]


def _array(c, r, line, gnd, nd, it, cj, rs_s, vbr, rd):
    """An ESD array's I/O line: the upper steering diode into its rail
    node, the lower one from ground, and the central clamp from the rail
    node to ground. The line current is sensed in Vs<r>, the clamp's in
    Vz<r>."""
    vb = nd(c["rail"]) if c.get("rail") is not None else f"{r}_vb"
    lines = [f"* {c['ref']}: ESD array I/O line, steering diodes to "
             + (f"rail {c['rail']}" if c.get("rail") is not None
                else "its own rail pin (open)"),
             f".model dc_{r} D(IS=1e-12 N=1 BV={{vbr_{r}}} IBV={it:.6g} "
             f"RS={{rd_{r}}} CJO=0 TT=0)",
             f".model ds_{r} D(IS={_STEER_IS:g} N=1 RS={rs_s:g} "
             f"CJO={cj / 2:.6g} TT=0)",
             f"Lp{r} {line} {r}_l {{lpk_{r}}}",
             f"Vs{r} {r}_l {r}_s 0",
             f"D{r}u {r}_s {vb} ds_{r}",
             f"D{r}d {gnd} {r}_s ds_{r}",
             f"Vz{r} {vb} {r}_z 0",
             f"D{r}z {gnd} {r}_z dc_{r}"]
    if c.get("rail") is None:
        # the central clamp's own junction, far larger than a steering
        # diode's: the line still sees about cj to ground
        lines += [f"Rvb{r} {vb} 0 1e9",
                  f"Cvb{r} {vb} 0 {max(20 * cj, 1e-12):.6g}"]
    info = {"ref": c["ref"], "r": r, "bidir": False, "vbr": vbr, "rd": rd,
            "array": True, "rs_steer": rs_s}
    return lines, info


def _rails(p, nd, dd, params, tol) -> tuple[list[str], list[dict]]:
    """Each rail in p["rails"]: its DC source behind l_src and a diode (a
    regulator sources but cannot sink the charge a strike pumps in), and
    its caps lumped at the node with their ESR and ESL."""
    lines, out = [], []
    for rl in p.get("rails") or []:
        rr = ident(rl["node"])
        n = nd(rl["node"])
        if n == "0":
            raise ValueError(f"rail {rl['node']} is ground")
        v = float(rl["v"])
        params[f"vsup_{rr}"] = v
        l_src = rl.get("l_src")
        if l_src is None:
            l_src = 1e-6
            dd.assumed.append(f"rail {rl['node']} supplied through 1 uH (the "
                              "supply and its trace): it does not source "
                              "inside the pulse")
        lines += [f"* rail {rl['node']}: its supply cannot sink",
                  f".model dsup_{rr} D(IS=1e-9 N=1 RS=1e-3 CJO=0 TT=0)",
                  f"Vsup{rr} {rr}_src 0 DC {{vsup_{rr}}}",
                  f"Lsup{rr} {rr}_src {rr}_d {float(l_src):.6g}",
                  f"Dsup{rr} {rr}_d {n} dsup_{rr}"]
        c = float(rl.get("c") or 0)
        if c > 0:
            esr, esl = rl.get("esr"), rl.get("esl")
            if esr is None or esl is None:
                esr = 0.01 if esr is None else float(esr)
                esl = 1e-9 if esl is None else float(esl)
                dd.assumed.append(f"rail {rl['node']} caps: ESR "
                                  f"{1e3 * esr:g} mohm, ESL {1e9 * esl:g} nH")
            params[f"crail_{rr}"] = c
            ct = rl.get("c_tol")
            tol[f"crail_{rr}"] = tol_entry(
                0.3 if ct is None else ct, "rail caps: tolerance and DC "
                "bias" if ct is None else "rail caps", ct is None)
            # ESL at the rail node and the cap to ground: with the cap
            # first, its node to the ESL has nothing else on it and an
            # ESD array's steering diode into the rail stalls the step
            lines += [f"Lr{rr} {n} {rr}_c1 {float(esl):.6g}"
                      if float(esl) > 0 else f"Vr{rr} {n} {rr}_c1 0",
                      f"Rr{rr} {rr}_c1 {rr}_c2 {max(float(esr), 1e-6):.6g}",
                      f"Cr{rr} {rr}_c2 0 {{crail_{rr}}}"]
        vmax = rl.get("vmax")
        if vmax is None:
            vmax = round(1.1 * v, 4)
            dd.assumed.append(f"rail {rl['node']} vmax = 1.1 x {v:g} = "
                              f"{vmax:g} V (give the lowest absolute maximum "
                              "of the parts on it)")
        # vend is read on the cap itself: at the rail node it carries the
        # pulse's tail current times the ESR too
        out.append({"node": rl["node"], "n": n, "r": rr, "v": v, "c": c,
                    "nc": f"{rr}_c2" if c > 0 else n,
                    "vmax": float(vmax)})
    return lines, out


def _held(src, up_lines, up_ser, body, tran, n_pin, rons, pin, lim) -> dict:
    """The strike at the connector's side of the series parts before the
    clamp, those parts holding, at each r_on (rons, one or two): esdup_ and
    esduphi_ measures, the peak across each part, and each pin measure at
    its worst arced over (esdarc_, from the runs on the clamp) and its best
    holding (esdheld_)."""
    out, volts = [], {}
    names = ("esdup", "esduphi")[:len(rons)]
    arc = ("esd", "esdhi")[:len(rons)]
    meas = ["iic_pk", "iic_tlp", "iic_t100", "iic_tend"] if pin else []
    for s, ron in zip(names, rons):
        for pol, sign in (("p", 1), ("n", -1)):
            agg = "MAX" if sign > 0 else "MIN"
            m = [f".param pol={sign}", f".param ron_ic={float(ron):g}", src,
                 *up_lines, body, tran,
                 f".meas tran {s}_vpin_{pol} {agg} v({n_pin})"]
            if s == "esdup":
                m += [f".meas tran esdup_{ident(r).lower()}_v{pol} {agg} "
                      f"par('v({a})-v({b})')" for r, a, b in up_ser]
            post = []
            if pin:
                m += _tlp_meas(s, pol, agg)
            if sign < 0:
                if pin:
                    post += [{"expr": f"max({s}_iic_p, -{s}_iic_n)",
                              "name": f"{s}_iic_pk"}, *_tlp_post(s, lim)]
                if s == "esdup":
                    for r, *_ in up_ser:
                        i = ident(r).lower()
                        volts[r] = f"esdup_{i}_vpk"
                        post.append({"expr": f"max(esdup_{i}_vp, "
                                             f"-esdup_{i}_vn)",
                                     "name": volts[r]})
            out.append({"name": f"{s}_{pol}", "deck": "\n".join(m),
                        "vectors": [], "post": post, "timeout": 60})
    for x, worst, best in [("vpin_p", "max", "min"), ("vpin_n", "min", "max"),
                           *((x, "max", "min") for x in meas)]:
        for new, fn, runs in (("esdarc", worst, arc), ("esdheld", best,
                                                       names)):
            args = [f"{r}_{x}" for r in runs]
            out[-1]["post"].append({
                "expr": f"{fn}({', '.join(args)})" if len(args) > 1
                else args[0], "name": f"{new}_{x}"})
    return {"analyses": out, "volts": volts}


def bench(p: dict) -> dict:
    dd = Defaults(p)
    prot = dict(p["protected"])
    rail = prot.get("rail")
    net = Net(p.get("ac_ground"))
    nd = net.node
    params: dict = {}
    tol: dict = {}
    tc: dict = {}
    lines = passives(p.get("parts", []), nd, dd, params, tol, tc)
    rlines, rails = _rails(p, nd, dd, params, tol)
    lines += rlines
    infos = []
    on_curve = []  # (a clamp's lines, the same for the ESD runs)
    for c in p.get("clamps") or []:
        cl, info = _clamp(c, nd, dd, params, tol, tc)
        lines += cl
        on_curve.append(("\n".join(cl),
                         "\n".join(_esd_lines(c, cl, info, nd))))
        infos.append((c, info))
    if not infos:
        raise ValueError("a protection bench needs clamps")
    n_line, n_pin = nd(p["line"]), nd(prot["node"])
    up = p.get("strike")
    n_up, up_lines = None, []
    if up and p.get("esd", True):
        n_up = nd(up["node"])
        up_lines = passives(up["parts"], nd, dd, params, tol, tc)
        up_ser = [(x["ref"], *(nd(y) for y in x["nodes"]))
                  for x in up["parts"]
                  if "0" not in {nd(y) for y in x["nodes"]}]
        if n_up in ("0", n_line) or not up_ser:
            raise ValueError("strike needs a node of its own and series "
                             "parts from it to the line")
        up_refs = ", ".join(r for r, *_ in up_ser)
    if "0" in (n_line, n_pin):
        raise ValueError("line and protected node must not be ground")
    cin = prot.get("c")
    if cin is None:
        cin = 5e-12
        dd.assumed.append("protected pin c = 5 pF")
    lines.append(f"Cpin {n_pin} 0 {float(cin):.6g}")
    r_on = prot.get("r_on")
    rnode = prot.get("rail_node")
    if rnode is not None and rnode not in {x["node"] for x in rails}:
        raise ValueError(f"protected rail_node {rnode} is not in rails")
    ends = None
    if rail is not None and r_on is None:
        ends = prot.get("r_on_range", R_ON_ENDS)
        if ends is not None:
            ends = (float(ends[0]), float(ends[1]))
            if not 0 < ends[0] < ends[1]:
                raise ValueError(f"r_on_range {ends} needs 0 < lo < hi")
    src_ends = R_ON_SRC.format(lo=ends[0], hi=ends[1]) if ends else ""
    if "r_on_range" in prot and ends:
        src_ends = (f"pin r_on {ends[0]:g} to {ends[1]:g} ohm (r_on_range: "
                    f"{prot.get('r_on_src') or 'source not given'})")
    if rail is not None:
        # RS per analysis (.param ron_ic): ESD runs at each end of the range
        lines += [".model dic D(IS=1e-14 N=1 RS={ron_ic})",
                  f"Vic {n_pin} pin_s 0", "Diclo 0 pin_s dic"]
        if rnode is not None:
            lines.append(f"Dichi pin_s {nd(rnode)} dic")
        else:
            params["vrail"] = float(rail)
            lines += ["Dichi pin_s pin_r dic", "Vrail pin_r 0 DC {vrail}"]
        if r_on is None and ends:
            dd.assumed.append(
                "protected pin's ESD diodes: generic, IS 1e-14, rail held "
                "at its level, RS 1 ohm under surge; ESD run at both ends "
                f"of {src_ends}: a pin bound is judged only where both "
                "ends agree, else reported (give r_on from its TLP curve)")
        elif r_on is None:
            dd.assumed.append("protected pin's ESD diodes: generic, IS "
                              "1e-14, RS 1 ohm, rail held at its level; "
                              "its ESD voltage and current are reported, "
                              "not judged (give r_on from its TLP curve)")
    vmax, vmin = prot.get("vmax"), prot.get("vmin")
    if vmax is None and rail is not None:
        vmax = float(rail) + 0.3
        dd.assumed.append(f"protected vmax = rail + 0.3 = {vmax:g} V")
    if vmin is None:
        vmin = -0.3 if rail is not None else None
        if vmin is not None:
            dd.assumed.append("protected vmin = -0.3 V")
    body = "\n".join(lines)
    stims = {}
    esd = p.get("esd", {"kv": 8})
    if "esd" not in p:
        dd.assumed.append("esd = 8 kV contact (IEC 61000-4-2 level 4)")
    if esd:
        params["esd_kv"] = float(esd["kv"])
        tol["esd_kv"] = tol_entry([0.0, 0.15], "61000-4-2 generator: "
                                  "peak current +-15%")
        stims["esd"] = (f"Bstim 0 {n_line} I={{pol*esd_kv/4*("
                        f"{_esd_expr()})}}\nRgen {n_line} 0 330",
                        f".tran 20p {ESD_END * 1e9:g}n 0 20p")
    surge = p.get("surge", {"kv": 0.5, "z": 2})
    if "surge" not in p:
        dd.assumed.append("surge = 0.5 kV into 2 ohm (IEC 61000-4-5 "
                          "level 1; set it from the product standard)")
    if surge:
        z = float(surge.get("z", 2))
        params["surge_kv"] = float(surge["kv"])
        params["surge_z"] = z
        tol["surge_kv"] = tol_entry([0.0, 0.10], "61000-4-5 generator: "
                                    "peak +-10%")
        stims["surge"] = (f"Bstim 0 {n_line} I={{pol*surge_kv*1000/surge_z"
                          f"*({_surge_expr()})}}\nRgen {n_line} 0 "
                          "{surge_z}", ".tran 20n 80u 0 20n")
    if not stims:
        raise ValueError("no stimulus: give esd or surge")
    analyses = []
    bounds = []
    surge_body = body
    held = {}  # the ESD source at the connector's side of the series parts
    for s, (src, tran) in stims.items():
        body = surge_body
        for a, b in on_curve if s == "esd" else ():
            body = body.replace(a, b)
        for pol, sign in (("p", 1), ("n", -1)):
            ron = (r_on if r_on is not None else ends[0]
                   if ends and s == "esd" else 1.0)
            m = [f".param pol={sign}", f".param ron_ic={float(ron):g}",
                 src, body, tran]
            agg = "MAX" if sign > 0 else "MIN"
            m.append(f".meas tran {s}_vpin_{pol} {agg} v({n_pin})")
            if sign > 0:
                m.append(f".meas tran {s}_vline_max MAX v({n_line})")
                if s == "esd":
                    m.append(f".meas tran esd_vline_30 FIND v({n_line}) "
                             f"AT={ESD_T10 + 30e-9:.6g}")
            for _, info in infos:
                r = info["r"]
                m.append(f".meas tran {s}_{r}_i{pol} {agg} i(vs{r})")
                if info.get("array") and sign > 0:
                    m.append(f".meas tran {s}_{r}_iz MAX i(vz{r})")
            if sign > 0:
                t_end = (f"{ESD_HOLD:g}" if s == "esd"
                         else tran.split()[2])
                t_mid = f"{_secs(t_end) / 2:.6g}"
                for rl in rails:
                    m += [f".meas tran {s}_{rl['r']}_vpk MAX v({rl['n']})",
                          f".meas tran {s}_{rl['r']}_vend MAX v({rl['nc']})"
                          f" FROM={t_mid} TO={t_end}"]
            if rail is not None and s == "esd":
                m += _tlp_meas("esd", pol, agg)
            elif rail is not None:
                m.append(f".meas tran {s}_iic_{pol} {agg} i(vic)")
            post = []
            if sign > 0 and s == "esd":
                post = [{"expr": f"vsup_{rl['r']} + {ESD_Q_PER_KV:.6g}"
                                 f"*esd_kv/crail_{rl['r']}",
                         "name": f"esd_{rl['r']}_vend_max"}
                        for rl in rails if rl["c"]]
            if sign < 0:
                post = [{"expr": f"max({s}_{i['r']}_ip, -{s}_{i['r']}_in)",
                         "name": f"{s}_{i['r']}_ipk"} for _, i in infos]
                if rail is not None:
                    post.append({"expr": f"max({s}_iic_p, -{s}_iic_n)",
                                 "name": f"{s}_iic_pk"})
                if rail is not None and s == "esd":
                    post += _tlp_post("esd", _pin_lim(prot)[0])
            analyses.append({"name": f"{s}_{pol}", "deck": "\n".join(m),
                             "vectors": [], "post": post, "timeout": 60})
            if s == "esd" and ends:  # the same strike at the range's top
                hi = [f".param pol={sign}", f".param ron_ic={ends[1]:g}",
                      src, body, tran,
                      f".meas tran esdhi_vpin_{pol} {agg} v({n_pin})",
                      *_tlp_meas("esdhi", pol, agg)]
                hpost = [{"expr": "max(esdhi_iic_p, -esdhi_iic_n)",
                          "name": "esdhi_iic_pk"},
                         *_tlp_post("esdhi", _pin_lim(prot)[0])
                         ] if sign < 0 else []
                analyses.append({"name": f"esdhi_{pol}",
                                 "deck": "\n".join(hi), "vectors": [],
                                 "post": hpost, "timeout": 60})
        ranged = s == "esd" and bool(ends)
        if s == "esd" and up_lines:
            held = _held(src.replace(f" {n_line} ", f" {n_up} "), up_lines,
                         up_ser, body, tran, n_pin,
                         ends or (r_on if r_on is not None else 1.0,),
                         rail is not None, _pin_lim(prot)[0])
            analyses += held["analyses"]
        judged = s == "surge" or (rail is not None
                                  and (r_on is not None or ranged))

        two = s == "esd" and bool(held)

        def name(meas):
            return f"esdarc_{meas}" if two else f"{s}_{meas}"

        def ends_of(meas):
            if two:
                return {"ends": {
                    "measure": f"esdheld_{meas}",
                    "what": f"{up_refs} between {up.get('at') or up['node']} "
                            "and the clamp, arced over or holding" + (
                                f"; each at the {src_ends} end that is worse "
                                "arced over and kinder holding" if ranged
                                else ""),
                    "at": [f"{up_refs} arced over (the whole strike on the "
                           "clamp)", f"{up_refs} holding"]}}
            return ({"ends": {"measure": f"esdhi_{meas}", "what": src_ends,
                              "at": [f"r_on {ends[0]:g} ohm",
                                     f"r_on {ends[1]:g} ohm"]}}
                    if ranged else {})

        def across(why):  # the verdict names the range it assumed
            if two:
                return (f"{why}; judged with {up_refs} arced over and with "
                        f"{up_refs} holding" + (f", over {src_ends}"
                                                if ranged else ""))
            return f"{why}; judged at both ends of {src_ends}" \
                if ranged else why
        if s == "esd":
            vhi = prot.get("vmax_esd") if judged else None
            vlo = -float(prot["vmax_esd"]) if vhi is not None else None
        else:
            vhi, vlo = vmax, vmin
        if vhi is not None:
            bounds.append({"measure": name("vpin_p"), "max": float(vhi),
                           "why": across(f"{s}: protected node under its "
                                         + ("ESD limit" if s == "esd" else
                                            "absolute maximum")),
                           **({"no_pass": FIRST_PEAK} if s == "esd" else
                              {"want": {"max": margins.want(
                                  "surge_clamp", float(vhi))}}),
                           **ends_of("vpin_p")})
        elif s == "surge":
            dd.assumed.append("protected vmax not given: the clamp voltage "
                              "is reported, not judged")
        if vlo is not None:
            bounds.append({"measure": name("vpin_n"), "min": float(vlo),
                           "why": across(f"{s}: protected node above its "
                                         + ("ESD limit" if s == "esd" else
                                            "absolute minimum")),
                           **({"no_pass": FIRST_PEAK} if s == "esd" else
                              {"want": {"min": margins.want(
                                  "surge_clamp", float(vlo))}}),
                           **ends_of("vpin_n")})
        if rail is not None and judged and s == "esd":
            bounds += _esd_pin_bounds(prot, dd, across, ends_of, name)
        elif rail is not None and judged:
            imax = prot.get("i_max")
            if imax is None:
                imax = 0.1
                dd.assumed.append("protected i_max = 0.1 A through a "
                                  "surge (JESD78 latch-up current)")
            bounds.append({"measure": "surge_iic_pk", "max": imax,
                           "why": "surge: current into the protected "
                                  "pin's own diodes"})
        if s == "esd" and p.get("esd_report"):
            for b in bounds:  # this strike is more than the line can see
                b.setdefault("report", p["esd_report"])
        for rl in rails:
            # the strike's charge splits between this rail and the
            # protected pin's own diodes: the sim's split is only as good
            # as the pin's r_on, so without it the rail is judged on all of
            # the charge (esd) or reported (surge)
            known = (rail is None or r_on is not None
                     or rnode == rl["node"])
            mname = f"{s}_{rl['r']}_vend"
            if not rl["c"]:
                dd.assumed.append(f"rail {rl['node']} under {s}: no caps, so "
                                  "its rise is reported, not judged (what "
                                  "else holds it is not in the bench)")
                continue
            if not known and s == "esd" and rl["c"]:
                mname = f"esd_{rl['r']}_vend_max"
                dd.assumed.append(
                    f"rail {rl['node']} judged as if it took all of the "
                    "ESD charge (its share against the protected pin's "
                    "diodes needs their r_on); the simulated rise is "
                    "reported")
            elif not known:
                dd.assumed.append(f"rail {rl['node']} under {s}: reported, "
                                  "not judged (its share of the charge "
                                  "needs the protected pin's r_on)")
                continue
            bounds.append({"measure": mname, "max": rl["vmax"],
                           "why": f"{s}: rail {rl['node']} left under its "
                                  "parts' absolute maximum (the charge its "
                                  "caps keep)"})
        for c, info in infos:
            if s == "surge" and c.get("ipp"):
                most = float(c["ipp"]) * (
                    IPP_8_20 if _ipp_wave(c) == "10/1000" else 1)
                # no clamp can carry more than the generator's short circuit
                short = 1100 * float(surge["kv"]) / float(surge.get("z", 2))
                bounds.append({"measure": f"surge_{info['r']}_ipk",
                               "max": most,
                               **({} if short <= most else
                                  {"no_pass": SURGE_I}),
                               "why": f"{c['ref']} 8/20 current under its "
                                      "rated ipp" + (
                                   f" ({IPP_8_20:g} x its 10/1000 one)"
                                   if _ipp_wave(c) == "10/1000"
                                   else "")})
    if p.get("surge_report"):
        for b in bounds:  # nobody said this port gets a surge at all
            if b["measure"].startswith("surge_"):
                b.setdefault("report", p["surge_report"])
    for c, info in infos:
        r = info["r"]
        if c.get("esd_kv") is not None and esd:
            # against the nominal test level: the generator's tolerance
            # is inside the part's rating test too
            params[f"esdm_{r}"] = float(c["esd_kv"]) - float(esd["kv"])
            analyses[0]["post"].append({"expr": f"esdm_{r}",
                                        "name": f"{r}_esd_margin_kv"})
            bounds.append({"measure": f"{r}_esd_margin_kv", "min": 0,
                           "why": f"{c['ref']} rated for the ESD level"})
        vw = c.get("v_work", p.get("v_work"))
        if c.get("vrwm") is not None and vw is not None:
            params[f"vrwm_{r}"] = float(c["vrwm"])
            params[f"vwork_{r}"] = float(vw)
            analyses[0]["post"].append({"expr": f"vrwm_{r} - vwork_{r}",
                                        "name": f"{r}_standoff"})
            bounds.append({"measure": f"{r}_standoff", "min": 0,
                           "why": f"{c['ref']} stands off the working "
                                  "voltage (else it leaks or conducts)"})
    models = [{"ref": c["ref"], "mpn": c.get("mpn", ""), "source": "generic",
               "model": f"diode fit: vbr {i['vbr']:.4g} V, rd "
                        f"{i['rd']:.3g} ohm"
                        + (", bidirectional" if i["bidir"] else "")
                        + (f", steering diodes RS {i['rs_steer']:g} ohm"
                           if i.get("array") else "")
                        + ("; under ESD on its pulse curve, {:.4g} V at 8 A "
                           "and {:.4g} V at 16 A".format(*i["curve"])
                           if i.get("curve") else "")}
              for c, i in infos]
    return {
        "id": p.get("id", f"{p.get('ref') or infos[0][0]['ref']}:protect"),
        "kind": "protect", "analyses": analyses, "params": params,
        "tol": tol, "tc": tc, "temps": p.get("temps", [-40, 85]),
        "tolerance": p.get("tolerance", {"analysis": "wca"}),
        "bounds": bounds, "models": models, "assumed": dd.assumed,
        **({"upstream": {"at": up.get("at") or up["node"],
                         "measures": held["volts"]}} if held else {}),
    }
