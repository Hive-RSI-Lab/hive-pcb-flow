"""Regulator testbench: start-up, load step and loop phase margin.

Parent: a feedback loop around a plant, broken for its loop gain
Domains: power

In full: a feedback loop around a plant, broken at one point for its
loop gain and driven by large steps for its transient. The switching
regulators use the averaged peak-current-mode model (Ridley 1991): the
inductor current follows the control voltage through the sampling double
pole at fsw/2, so the model is exact below about fsw/3 and says nothing about
subharmonics. A buck in D-CAP2 mode (a fixed on-time, no clock, no error amp)
has a trial loop of its own, `DCAP2` below, only when asked for. A buck's
current loop has its output resistance, pi * Q * l * fsw, behind the inductor's
own; a boost's is left out. The output ripple is worked out beside the model,
from the inductor current and the output capacitors. The LDO is an output-pole-
compensated error amp and pass element. Both run in milliseconds per point, so
the bench can sweep tolerances.

p keys (SI units; * = required):
    topology*   "buck" | "boost" | "ldo"
    vin*        input volts; vin_min / vin_max vary it (default +-0)
    vout*       the rail's target; vout_tol its allowed error (0.03)
    iout*       full load A; i_lo the step's low end (0.1 iout); slew the
                step's edge, A/s (1e6)
    ugf         LDO: the loop's unity-gain frequency, Hz (300e3, generic:
                the step's dip goes as about 1/ugf, down to about ESR times
                the step when the edge is faster than the loop)
    step_sheet  what the part's own data sheet measured on a load step,
                {"step_dip": words, "step_ovs": words}: said beside the
                bench's number, or in "not_checked" where it gives none,
                never used in it
    vref        feedback reference (0.8, assumed for a fixed-output part);
                vref_tol; rtop / rbot the divider (from vout/vref when
                absent: a fixed part's internal divider); r_tol (0.01)
    cff         feed-forward capacitor across rtop (switchers; none unless
                given). A network the bench designs does not allow for it
    rff, cbot, rser   with cff: a resistor in series with it, a capacitor
                across rbot, and a resistor from the output to the top of
                rtop and cff (all none unless given)
    l, dcr, l_tol     inductor (switchers)*
    cout*, esr, cout_tol   output cap after DC-bias derating
    cfast, esr_fast, cfast_tol   ceramics beside a bulk output capacitor,
                as a branch of their own (cout and esr are then the bulk's)
    esl, esl_fast   henries in series with cout and with cfast (0: none). A
                trial, so no report sets it: needle_l.py has the rule
    esr_unknown which capacitors' ESR nothing states: esr is then a stand-in,
                and the load step, phase margin and ripple are reported, not
                judged
    ripple_max  switchers: the most output ripple the rail may have, V peak
                to peak (none: the ripple is a number with no verdict)
    fsw         switching frequency (switchers)*
    gm, ro_ea, rc, cc, chf   transconductance error amp and type II network;
                when rc/cc are absent the bench designs them for crossover
                at fsw/10 (boost: below the RHP zero), says so, and judges
                no phase margin: it would be the bench's own
    c_ea        the error amp's own capacitance, beside chf: gm / (2 pi
                bandwidth). Without it a chip in EA_BW gets its data
                sheet's, any other none
    loop_src    where rc and cc were read when they are the chip's own, off the
                block diagram in its data sheet. No measured loop has checked
                that reading, so the phase margin is reported, not judged
    ri          comp volts per inductor amp (1/ilim); ilim (1.6 iout);
                dmax (0.95 buck, 0.9 boost)
    q_sample    Ridley's sampling Q. Without it a buck whose mpn is in RAMP_A
                gets its chip's own slope ramp, any other switcher Q_SAMPLE
    control     switchers: how the chip's loop works ("peak current", what
                this block models, taken when absent). Any other name
                ("D-CAP2", "constant on-time") gets start-up, steady volts and
                ripple from a stand-in loop, and its load step, loop and
                start-up overshoot are left out and listed in "not_checked".
                "PFM" (no clock, pulses of one peak current) gets start-up and
                the steady volts at light load alone
    dcap2       true: run a "D-CAP2" buck on that mode's own loop, with the
                constants DCAP2 has for its mpn. A trial: it failed both its
                blind tests (MEASURED.md, "A D-CAP2 buck"), so no report sets it
    acp, t_zero, f_int   the same with constants of your own: the loop's gain
                from the feedback pin to the switch node, its zero (s) and its
                integrator's corner (Hz); toff_min its shortest off time (s),
                which sets dmax
    droop       the same loop: how far the output settles lower per amp of
                load, V/A (0), off the sheet's load regulation plot. It moves
                the reference with the load current, so the loop plots stay
    tss, uvlo, vin_ramp, en_delay   start-up timing
    isat        inductor saturation current: bounds the start-up peak
    pm_min (45), step_dv (0.05), overshoot (0.05), settle_band (0.01)
    tol keys    any of the above may arrive pre-varied in p["tol"]

Measures: vout_ss (light load), vout_hi (full load), load_reg, vout_su_max,
t_start, il_pk, iin_pk, vout_dip / step_dip (the step's undershoot below
the full-load level it settles to, a fraction of vout), vout_ovs / step_ovs
(the release's overshoot above the light-load level), ts_step (settling to
1% after the step), ripple (switchers, continuous conduction: peak to peak
at iout, a fraction of vout, without switching spikes), loop_fc_hz,
loop_pm_deg, loop_gm_db. With another "control" there is no vout_su_max, no
vout_dip / vout_ovs / step_* / ts_step and no loop_*, and il_pk is over
start-up and the settled full load, not the step; with "PFM" there is no
ripple, il_pk, vout_hi or load_reg either. Step bounds are deltas, so
load regulation and reference error are not counted twice.
"""
from __future__ import annotations

import math
import re

from eng.sim import margins
from eng.sim.blocks._common import Defaults, tol_entry


# Ridley's sampling Q when the chip's slope ramp is not known. This is a fit:
# three buck evaluation boards with a measured Bode plot (eng/sim/cases, group
# "find") lag as a Q of 0.41, 0.45 and 0.53 would, and it is the middle one.
# Compensation equal to the inductor's own downslope would give 2/pi. 1.0 read
# 7 to 28 deg too much phase margin on them. No boost was used, and it does
# not explain why the crossover reads low. The chips in RAMP_A have a steeper
# ramp than this gives them.
Q_SAMPLE = 0.45
# The slope ramp of a buck chip, in A of switch current per whole cycle, and the
# chip whose TI average model it was read in: its own, or its nearest relative's.
# Files, and why these and not the switching models': MEASURED.md, "Buck phase
# margin". Add a chip only with its model in hand.
RAMP_A = {
    "TPS54218": (5, "TPS54418"),
    "TPS54318": (8.56, "TPS54318"),
    "TPS54319": (11, "TPS54319"),
    "TPS54388": (8.56, "TPS54388-Q1"),
    "TPS54418": (5, "TPS54418"),
    "TPS54478": (9, "TPS54478"),
    "TPS54519": (9, "TPS54519"),
    "TPS54618": (8.56, "TPS54618"),
    "TPS54620": (9, "TPS54623"),
    "TPS54622": (9, "TPS54623"),
    "TPS54623": (9, "TPS54623"),
    "TPS54678": (8.56, "TPS54618"),
    "TPS54821": (8, "TPS54821"),
    "TPS57114": (8.56, "TPS54388-Q1"),
}
# An error amp whose data sheet prints its unity gain bandwidth: (gm in S, the
# bandwidth in Hz, the F it was measured with). Its own capacitance follows.
# The TPS54620, TPS54622 and TPS54623 print none: enter theirs in chf.
EA_BW = {
    "LM5155": (2e-3, 7e6, 0),
    "TPS43061": (1.1e-3, 2e6, 0),
    "TPS54331": (92e-6, 2.7e6, 5e-12),
    "TPS54340": (350e-6, 2.5e6, 0),
    "TPS54360": (350e-6, 2.5e6, 0),
    "TPS54361": (350e-6, 2.5e6, 0),
    "TPS54561": (350e-6, 2.5e6, 0),
    "TPS55340": (360e-6, 500e3, 0),
}
# What eng/sim/MEASURED.md asks for on top of a pass, said beside the check: a
# pass with less is listed as thin. The numbers are margins.yaml's.
WANT_BUCK_PM = 45 + margins.degrees("buck_pm")
# A boost's load step, real over predicted, was up to 1.46 on five boards.
BOOST_STEP = margins.room("boost_step")
_OWN_LOOP = ("the bench designed this compensation (rc and cc not given), so "
             "the margin is its own design's, not the board's: give rc, cc, "
             "chf and gm from the sheet and the schematic, or measure the "
             "loop")
_SHEET_LOOP = ("the loop is the one the chip's data sheet draws, and no "
               "measured loop has checked that it can be read this way: "
               "measure the loop")
# MEASURED.md, "A buck with a feed-forward capacitor"
_CFF_LOOP = ("the loop has a feed-forward capacitor and is not to be relied "
             "on: none of four measured buck loops with one came inside (the "
             "real margin was 4 to 23 deg higher than the model's, the crossover "
             "between 37 % lower and 3 % higher). Measure the loop")
_OWN_STEP = ("the bench designed this compensation (rc and cc not given): on "
             "seven measured bucks run this way the real step was worse than "
             "the model's on 10 of 16 numbers, up to 2.6 times it. Measure "
             "the step")
# the control mode the switcher model has
PEAK = "peak current"
# and the one it has for the chips below: gain from the feedback pin to the
# switch node, the zero in s, the integrator's corner in Hz, the shortest off
# time in s. Fitted to six loop plots TI measured on one board (SLVAE93, 12 V
# to 5 V, 2.2 uH, 4.7 to 100 uF), no load step used. Predicted blind, 1 of 12
# load-step numbers on that board came within 30 % and the rule asked for 9, so
# it runs only when a spec says `dcap2: true`, and no report does: MEASURED.md,
# "A D-CAP2 buck". Add a chip only with its own loop plots in hand.
DCAP2_MODE = "D-CAP2"
DCAP2 = {
    "TPS563201": (27.7, 2.61e-6, 6.72e3, 220e-9),
}
# no clock: a pulse whenever the output sags, each up to one peak current
# (TPS61040). The averaged block needs a switching frequency, so all that
# hangs on one is left out for such a chip.
PFM = "PFM"
_NO_CLOCK = {
    "output ripple": "its pulses come as the load needs them, so the "
                     "data sheet's ripple plot is the one to use. The calc "
                     "pfm_boost works it out pulse by pulse: 10 and 16 % "
                     "under two plots of a TPS61040",
    "inductor peak current": "the chip's own current limit sets it, plus what "
                             "the input adds while it turns off; hold the "
                             "inductor's saturation current above that",
    "output at full load": "the most load it can carry comes from its peak "
                           "current, inductor and off time: use the "
                           "maximum-load formula in the data sheet",
}
# what a switcher in another mode gets no number for
_LOOP_SETS = ("vout_su_max", "step_dip", "step_ovs", "loop_pm_deg")
# what an output capacitor's ESR moves
_ESR_SETS = ("step_dip", "step_ovs", "loop_pm_deg", "ripple")
# tr * 2 pi fc up to this: the edge is an instant to the loop. A faster one
# dips under 5 % more on a buck, a boost and an LDO; at 3 it is up to 18 %.
FAST_EDGE = 1.2
_LDO_STEP = "; the LDO's step missed its measurement: measure it"
_BOOST_STEP = ("; the real step was 1.5 times the model's on one of five "
               f"measured boosts: want the limit {BOOST_STEP:g} times over it")
_MARGIN = {
    ("buck", "loop_pm_deg"): "; read up to 29 deg high on measured boards, "
                             "8 with the chip's own slope ramp: want 90",
    ("boost", "loop_pm_deg"): "; the boost loop missed its measurement by "
                              "27 to 49 deg on three of five boards, all "
                              "TPS55340: measure it",
    ("boost", "step_dip"): _BOOST_STEP,
    ("boost", "step_ovs"): _BOOST_STEP,
    ("ldo", "step_dip"): _LDO_STEP,
    ("ldo", "step_ovs"): _LDO_STEP,
}


def q_of_ramp(p: dict, amps: float) -> float:
    """A buck's sampling Q for a slope ramp of `amps` of switch current per
    whole cycle (Ridley 1991)."""
    x = 0.5 - p["vout"] / p["vin"] + amps * p["fsw"] * p["l"] / p["vin"]
    if x <= 0:
        raise ValueError(f"a slope ramp of {amps:g} A per cycle is too small "
                         f"for {p['l']:g} H at this duty: the current loop "
                         "oscillates at half the switching frequency")
    return 1 / (math.pi * x)


def _chip(p: dict) -> str:
    """The chip a part name starts with: TPS54318 of TPS54318RTER."""
    m = re.match(r"[A-Z]+\d+", str(p.get("mpn") or "").strip().upper())
    return m[0] if m else ""


def comp_cap(p: dict) -> float:
    """What sits from COMP to ground beside rc and cc: chf and the error
    amp's own. Without chf, the default pole at half the switching frequency
    stands for both."""
    c_ea = p.get("c_ea")
    if c_ea is None:
        gm, bw, load = EA_BW.get(_chip(p), (0, 1, 0))
        c_ea = gm / (2 * math.pi * bw) - load
    if p.get("chf"):
        return p["chf"] + c_ea
    return max(c_ea, 1 / (math.pi * p["rc"] * p["fsw"]))


def sampling_q(p: dict) -> tuple[float, str]:
    """(Q, where it comes from) for a switcher whose p has no q_sample."""
    chip = _chip(p)
    if p["topology"] == "buck" and chip in RAMP_A:
        amps, model = RAMP_A[chip]
        return q_of_ramp(p, amps), (f"slope ramp of {amps:g} A per cycle, "
                                    f"TI's average model of the {model}")
    return Q_SAMPLE, "sampling Q, slope compensation unknown" + (
        "" if p["topology"] == "buck" else ", fitted on bucks only")


def _two_banks(cout, esr, cfast, esr_fast, f, fmax):
    """(ceq, fpole) for a loop that is to cross once, at f, with ceramics
    beside a bulk capacitor. ceq is the plain capacitor whose impedance the
    amp's gain should be set for; fpole is where the amp's own pole goes:
    on the bulk's ESR zero while that is what flattens the gain at f, out at
    fmax when the ceramics have taken over below f."""
    w, esr = 2 * math.pi * f, max(esr, 1e-6)
    z = 1 / (1 / (esr + 1 / (1j * w * cout)) +
             1 / (esr_fast + 1 / (1j * w * cfast)))
    fz = 1 / (2 * math.pi * esr * cout)
    f_cer = fz * (cout + cfast) / cfast
    fpole = fmax if f_cer < f else min(fmax, fz)
    lift = abs(1 + 1j * f / fz) if fpole == fz else 1.0
    return lift / (w * abs(z)), fpole


def _settle_tau(rc, cc, gm, ri, beta, cout, share=1.0) -> float:
    """The slowest time constant of the closed loop, s, from above. With the
    output capacitor and the network's own integrator the loop closes on
    s^2 tz/w + s tz + 1, tz = rc cc and w its crossover in rad/s: a slow tail
    of up to tz when the zero lies well under the crossover, 2/w when it
    doesn't. share: the part of the inductor current that reaches the output."""
    return max(rc * cc, 2 * cout * ri / (gm * rc * beta * share))


def _dcap2(p: dict):
    """(acp, t_zero, f_int, toff_min) of a buck to run on the trial D-CAP2
    loop, or None: the spec has to ask for it, or bring the constants."""
    if p["topology"] != "buck" or p.get("control") != DCAP2_MODE:
        return None
    none = (None, None, None, 0.0)
    row = DCAP2.get(_chip(p), none) if p.get("dcap2") else none
    got = tuple(p.get(k) or v for k, v in zip(
        ("acp", "t_zero", "f_int", "toff_min"), row))
    return None if None in got else got


def _dcap2_law(acp, tz, fi, t_on):
    """The duty law's numbers: (k, r, ti, tz). The chip compares the feedback
    pin with its reference and with a ramp it makes from its own switch node:
    the node through a fast RC (tz) less the same through a slow one (ti). Then
      sw = x_slow + k * (ref - fb) - r * (x_fast - x_slow)
    is, solved for sw, exactly
      sw = acp (1 + s tz)(1 + 1/(s ti)) / (1 + s t_on/2) * (ref - fb):
    TI's loop, with its delay of half an on-time as a pole. Both RCs follow the
    node as it really is, so nothing winds up at the duty or current limit."""
    ti, tp = 1 / (2 * math.pi * fi), t_on / 2
    if not tp < tz < ti:
        raise ValueError(f"D-CAP2: the zero ({tz:.3g} s) has to lie between "
                         f"half the on-time ({tp:.3g} s) and the integrator "
                         f"({ti:.3g} s)")
    return acp * tz / tp, (tz / tp - 1) / (1 - tz / ti), ti, tz


def _dcap2_fc(acp, tz, beta, l, cout, esr, cfast, esr_fast):
    """About where that loop crosses unity, Hz: the last crossing."""
    fc = 1e3
    for i in range(400):
        w = 2 * math.pi * 1e3 * 10 ** (i / 100)
        y = 1 / (esr + 1 / (1j * w * cout))
        if cfast:
            y += 1 / (esr_fast + 1 / (1j * w * cfast))
        if beta * acp * abs((1 + 1j * w * tz) / (1 + 1j * w * l * y)) >= 1:
            fc = w / (2 * math.pi)
    return fc


def _design_comp(top, d, vin, vout, vref, iout, l, cout, fsw, gm, ri, esr,
                 cfast=0.0, esr_fast=0.0):
    """Type II values that put crossover at fsw/10 (and below a quarter of
    a boost's RHP zero), zero at fc/8, pole at fsw/2 or on the output cap's
    ESR zero when that is lower: the textbook peak-current-mode design, used
    only when the design gives none. Without the pole on the ESR zero the
    gain of a large bank goes flat above it and never crosses unity."""
    beta = vref / vout
    fc = fsw / 10
    duty = 1 - vin / vout if top == "boost" else vout / vin
    if top == "boost":
        rload = vout / iout
        frhp = rload * (1 - duty) ** 2 / (2 * math.pi * l)
        fc = min(fc, frhp / 4)
    fp = min(fsw / 2, 1 / (2 * math.pi * esr * cout)) if esr else fsw / 2
    if cfast:
        cout, fp = _two_banks(cout, esr, cfast, esr_fast, fc, fsw / 2)
    if top == "boost":
        rc = 2 * math.pi * fc * cout * ri / (beta * gm * (1 - duty))
    else:
        rc = 2 * math.pi * fc * cout * ri / (beta * gm)
    cc = 1 / (2 * math.pi * rc * fc / 8)
    chf = 1 / (2 * math.pi * rc * fp)
    d.assumed.append(f"compensation designed by the bench: Rc {rc:.4g} ohm, "
                     f"Cc {cc:.4g} F, Chf {chf:.4g} F for crossover "
                     f"{fc:.4g} Hz (the part's own network was not given)")
    return rc, cc, chf, fc


_SW_COMMON = """
Rsrc vs vin {rsrc}
Cin vin 0 {cin}
Rtop fbt fb {rtop}
Rbot fb 0 {rbot}
Gea 0 comp ref fb {gm}
Roea comp 0 {ro_ea}
Rc comp cz {rc}
Cc cz 0 {cc}
Chf comp 0 {chf}
Dhi comp chi dclamp
Vchi chi 0 {ri*(1.2*ilim+(vout+dcr*ilim)*k_out/l)}
Dlo clo comp dclamp
Vclo clo 0 0
.model dclamp D(IS=1e-12 N=0.05)
Bicr icr 0 V=min({ilim}, max(0, V(comp)/{ri}-V(lx)*{k_out/l}))
Rf icr icn {rf}
Lf icn icf {lf}
Cf icf 0 {cf}
Bd d 0 V=max(0, min({dmax}, {kp}*(V(icf)-I(VL))))
Bil ilm 0 V=I(VL)
Biin iin 0 V=-I(Vsrc)
Cout out ce {cout}
Resr ce 0 {esr}
"""

# the controller of a D-CAP2 buck, in place of the error amp and current loop.
# The current limit holds the inductor current as the peak one does.
_DCAP2_LOOP = """
Rsrc vs vin {rsrc}
Cin vin 0 {cin}
Rtop fbt fb {rtop}
Rbot fb 0 {rbot}
Bd d 0 V=max(0, min({dmax}, min({kp}*({ilim}-I(VL)), (V(xs)+{k_fb}*(V(ref)-{k_droop}*V(ild)-V(fb))-{k_rp}*(V(xf)-V(xs)))/max(1, V(vin)))))
Rxf sw xf 1e3
Cxf xf 0 {tz*1e-3}
Rxs sw xs 1e3
Cxs xs 0 {ti*1e-3}
Bil ilm 0 V=I(VL)
Biin iin 0 V=-I(Vsrc)
Cout out ce {cout}
Resr ce 0 {esr}
"""

_BUCK = """
Bsw sw 0 V=V(d)*V(vin)
Bdraw vin 0 I=V(d)*I(VL)
L1 sw lx {l}
Rl lx lm {dcr}
VL lm out DC 0
"""

_BOOST = """
L1 vin lx {l}
Rl lx lm {dcr}
VL lm sw DC 0
Bsw sw 0 V=(1-V(d))*V(out)
Bfeed out 0 I=-(1-V(d))*I(VL)
"""

_LDO = """
Rsrc vs vin {rsrc}
Cin vin 0 {cin}
Rtop fbt fb {rtop}
Rbot fb 0 {rbot}
Gea 0 g ref fb {gea}
Rea g 0 {rea*100}
Rz g gz {rea}
Ci gz 0 {ci}
Cea g 0 {cea}
Dhi g chi dclamp
Vchi chi 0 {1.2*ilim}
Dlo clo g dclamp
Vclo clo 0 0
.model dclamp D(IS=1e-12 N=0.05)
Bpass vin pm I=min({ilim}, min(max(0, V(g)), max(0, V(vin)-V(out))/{rdo}))
VL pm out DC 0
Bil ilm 0 V=I(VL)
Biin iin 0 V=-I(Vsrc)
Cout out ce {cout}
Resr ce 0 {esr}
"""

_FAST = """
Cfast out cf {cfast}
Rfast cf 0 {esr_fast}
"""

# an inductance in series with an output capacitor: (the capacitor's line, the
# two that take its place)
_ESL = ("Cout out ce {cout}", "Lesl out cl {esl}\nCout cl ce {cout}")
_ESL_FAST = ("Cfast out cf {cfast}",
             "Leslf out clf {esl_fast}\nCfast clf cf {cfast}")

_FF = """
Cff fbt fb {cff}
"""

# the same with a resistor in series, a capacitor across rbot, and a resistor
# above both rtop and cff
_FF_NET = """
Cff fbd ffm {cff}
Rff ffm fb {rff}
Cbot fb 0 {cbot}
Rser fbt fbd {rser}
"""

_TRAN = """
Vsrc vs 0 PWL(0 0 {vin_ramp} {vin})
Bref ref 0 V={vref}*min(1, max(0, (time-{ten})/{tss}))
Vinj out fbt DC 0
Vild ild 0 PWL(0 {i_lo} {tstep} {i_lo} {tstep+tr} {iout} {tstep2} {iout} {tstep2+tr} {i_lo})
Bload out 0 I=V(ild)*max(0, min(1, V(out)/{0.5*vout}))
.param ten={vin_ramp*min(1, uvlo/vin)+en_delay}
.tran {tmax} {tstop} 0 {tmax}
.meas tran vout_ss AVG v(out) FROM={tstep-0.25*thold} TO={tstep}
.meas tran t_90 WHEN v(out)={0.9*vout} RISE=1
.meas tran iin_pk MAX v(iin) FROM=0 TO={tstep}
"""

# what full load decides: not for a chip without a clock, whose most load is
# its peak current and off time, which the block does not have
_TRAN_FULL = """
.meas tran vout_hi AVG v(out) FROM={tstep2-0.25*thold} TO={tstep2}
"""

# what the loop decides: only for a chip whose loop the block has
_TRAN_LOOP = """
.meas tran vout_su_max MAX v(out) FROM=0 TO={tstep}
.meas tran il_pk MAX v(ilm) FROM=0 TO={tstop}
.meas tran vout_dip MIN v(out) FROM={tstep} TO={tstep2}
.meas tran vout_ovs MAX v(out) FROM={tstep2} TO={tstop}
"""

# a stand-in loop: the inductor's peak away from the step
_TRAN_STAND_IN = """
.meas tran il_up MAX v(ilm) FROM=0 TO={tstep}
.meas tran il_full MAX v(ilm) FROM={tstep2-0.25*thold} TO={tstep2}
"""

_AC = """
Vsrc vs 0 DC {vin}
Vref ref 0 DC {vref}
Vinj out fbt DC 0 AC 1
Vild ild 0 DC {iout}
Bload out 0 I=V(ild)*max(0, min(1, V(out)/{0.5*vout}))
.ac dec 40 {fmin} {fmax}
"""


def bench(p: dict) -> dict:
    d = Defaults(p)
    top = p["topology"]
    if top not in ("buck", "boost", "ldo"):
        raise ValueError(f"regulator topology {top!r}: buck, boost or ldo")
    vin, vout, iout = float(p["vin"]), float(p["vout"]), float(p["iout"])
    if top == "boost" and vout <= vin:
        raise ValueError("boost with vout <= vin")
    if top != "boost" and vout >= vin:
        raise ValueError(f"{top} with vout >= vin")
    vref = d.get("vref", 0.8, "fixed-output part: internal divider")
    rbot = d.get("rbot", 100e3, "internal divider")
    rtop = p.get("rtop") or rbot * (vout / vref - 1)
    cout = float(p["cout"])
    esr = d.get("esr", 5e-3, "ceramic output cap")
    cfast = float(p.get("cfast") or 0)
    esr_fast = d.get("esr_fast", 5e-3, "ceramics beside the bulk") \
        if cfast else 0.0
    # the limit acts on the inductor (switchers) or pass device current;
    # a boost's inductor carries iout / (1 - D)
    il_full = iout * vout / vin if top == "boost" else iout
    ilim = d.get("ilim", 1.6 * il_full, "no current limit given")
    params = {"vin": vin, "vout": vout, "iout": iout,
              "i_lo": d.get("i_lo", 0.1 * iout, "load step 10%-100%"),
              "vref": vref, "rtop": rtop, "rbot": rbot, "cout": cout,
              "esr": esr, "ilim": ilim,
              "rsrc": d.get("rsrc", 0.01, "source impedance"),
              "cin": d.get("cin", 10e-6, "input cap"),
              "uvlo": d.get("uvlo", 0.7 * min(p.get("vin_min", vin), vin),
                            "UVLO"),
              "vin_ramp": d.get("vin_ramp", 1e-3, "input ramp"),
              "en_delay": d.get("en_delay", 0.0, "enable at UVLO"),
              "tss": d.get("tss", 1e-3 if top != "ldo" else 2e-4,
                           "soft start"),
              "tr": 1e-6}
    params["tr"] = max(1e-7, (iout - params["i_lo"]) / d.get(
        "slew", 1e6, "load slew A/s"))
    if cfast:
        params.update(cfast=cfast, esr_fast=esr_fast)
    # a control mode the block does not have, else None
    other = p.get("control") if top != "ldo" else None
    other = None if other == PEAK else other
    dcap2 = _dcap2(p)
    if dcap2:
        other = None
    if p.get("droop") and not dcap2:
        raise ValueError("droop goes with the D-CAP2 loop (dcap2: true)")
    no_clock = other == PFM
    models = [{"ref": p.get("ref", ""), "mpn": p.get("mpn", ""),
               "source": "generic",
               "model": "output-pole LDO" if top == "ldo"
               else f"start-up and steady state only: no {other} model"
               if other else "averaged D-CAP2" if dcap2
               else "averaged peak current mode"}]
    if top == "ldo":
        ugf = d.get("ugf", 300e3, "LDO loop unity gain, generic: the dip "
                                 "goes as 1/ugf, enter the part's")
        beta = vref / vout
        # the amp's pole sits on the output capacitor's ESR zero when that
        # comes first: without it the gain went flat above the zero and
        # never crossed one, so `ugf` was not the unity gain and a dip came
        # out below ESR times the load step
        ceq, f_ea = cout, min(3 * ugf, 1 / (2 * math.pi * cout
                                            * max(esr, 1e-6)))
        if cfast:
            ceq, f_ea = _two_banks(cout, esr, cfast, esr_fast, ugf, 3 * ugf)
        a0gm = 2 * math.pi * ugf * ceq / beta
        rea = 1e6
        params.update(gea=a0gm / rea, rea=rea,
                      cea=1 / (2 * math.pi * rea * f_ea),
                      # high gain at DC, handed over a decade under ugf:
                      # with a flat gain the rail sagged and stayed there,
                      # and the step showed no dip at all
                      ci=1 / (2 * math.pi * rea * ugf / 10),
                      rdo=d.get("vdo", 0.3, "dropout at full load") / iout)
        fc_est = ugf
        body_dut = _LDO
    elif dcap2:
        fsw, l = float(p["fsw"]), float(p["l"])
        own_loop = False
        acp, tz, fi, toff = dcap2
        t_on = vout / vin / fsw
        k_fb, k_rp, ti, tz = _dcap2_law(acp, tz, fi, t_on)
        fc_est = _dcap2_fc(acp, tz, vref / vout, l, cout, esr, cfast, esr_fast)
        if p.get("acp") is None:
            d.assumed.append(
                f"D-CAP2 loop of the {_chip(p)}: gain {acp:g}, zero "
                f"{tz * 1e6:.3g} us, integrator to {fi / 1e3:.3g} kHz, fitted "
                "to loop plots TI measured at 12 V to 5 V")
        params.update(fsw=fsw, l=l,
                      dcr=d.get("dcr", 0.03, "inductor DCR"),
                      # the on-time is fixed: more duty is a shorter off time
                      dmax=p.get("dmax") or t_on / (t_on + toff),
                      kp=2 * math.pi * 4 * fsw * l / vin,
                      k_fb=k_fb, k_rp=k_rp, tz=tz, ti=ti,
                      k_droop=float(p.get("droop") or 0) * vref / vout)
        body_dut = _DCAP2_LOOP + _BUCK
        models[0]["duty_nom"] = round(vout / vin, 4)
    else:
        fsw, l = float(p["fsw"]), float(p["l"])
        own_loop = bool(other) or not (p.get("rc") and p.get("cc"))
        # a stand-in loop's values are no claim about the chip
        dl = d
        if other:
            dl = Defaults(p)
            d.assumed.append(
                f"{other} control: the block has no such mode. A stand-in "
                "loop holds the rail for start-up" + (
                    " and the steady volts at light load; nothing else is "
                    "checked" if no_clock else
                    ", steady volts and ripple; the load step, the loop and "
                    "the start-up overshoot are not checked"))
        gm = dl.get("gm", 200e-6, "error amp gm, generic")
        ri = dl.get("ri", 1.0 / ilim, "comp 1 V at the current limit")
        duty = vout / vin if top == "buck" else 1 - vin / vout
        if not own_loop:
            rc, cc, chf = p["rc"], p["cc"], comp_cap(p)
            fc_est = fsw / 10
        else:
            rc, cc, chf, fc_est = _design_comp(top, dl, vin, vout, vref, iout,
                                               l, cout, fsw, gm, ri, esr,
                                               cfast, esr_fast)
        q = p.get("q_sample") or dl.get("q_sample", *sampling_q(p))
        wn = math.pi * fsw
        cf = 1e-9
        lf = 1 / (wn * wn * cf)
        vk = vin if top == "buck" else vout
        params.update(fsw=fsw, l=l, dcr=d.get("dcr", 0.03, "inductor DCR"),
                      gm=gm, ro_ea=dl.get("ro_ea", 10e6, "error amp ro"),
                      rc=rc, cc=cc, chf=chf, ri=ri,
                      dmax=d.get("dmax", 0.95 if top == "buck" else 0.9,
                                 "max duty"),
                      kp=2 * math.pi * 4 * fsw * l / vk,
                      rf=math.sqrt(lf / cf) / q, lf=lf, cf=cf,
                      # l over the current loop's output resistance: it
                      # holds a peak, and the ripple and the ramp under the
                      # peak grow with V(lx), the output plus the DCR's drop
                      k_out=1 / (math.pi * q * fsw) if top == "buck" else 0)
        body_dut = _SW_COMMON + (_BUCK if top == "buck" else _BOOST)
        models[0]["duty_nom"] = round(duty, 4)
    if top != "ldo" and p.get("cff"):
        params["cff"] = float(p["cff"])
        net = [float(p.get(k) or 0) for k in ("rff", "cbot", "rser")]
        if any(net):
            # a value left out is one too small to matter
            params.update(zip(("rff", "cbot", "rser"), (
                max(v, tiny) for v, tiny in zip(net, (1e-3, 1e-18, 1e-3)))))
            body_dut = body_dut.replace("Rtop fbt fb", "Rtop fbd fb")
            body_dut += _FF_NET
        else:
            body_dut += _FF
    elif top != "ldo" and any(p.get(k) for k in ("rff", "cbot", "rser")):
        raise ValueError("rff, cbot and rser go with cff: give cff")
    if cfast:
        body_dut += _FAST
    for key, swap in (("esl", _ESL), ("esl_fast", _ESL_FAST)):
        if p.get(key):
            params[key] = float(p[key])
            body_dut = body_dut.replace(*swap)
    ten = params["vin_ramp"] * min(1, params["uvlo"] / vin) + \
        params["en_delay"]
    missing = []
    if p.get("slew") is None and not other:
        # an edge much faster than the loop is as deep as a dip gets
        fast = params["tr"] * 2 * math.pi * fc_est < FAST_EDGE
        say = ("a real edge can only be slower next to this loop, and dips "
               "less" if fast else "a slower edge dips less, a faster one "
               "more")
        missing.append({
            "input": "slew", "taken": "1 A/us",
            "say": f"the load step's edge; {say}",
            "effects": dict.fromkeys(("step_dip", "step_ovs"),
                                     "high" if fast else "either")})
    if top != "ldo" and own_loop and not other:
        missing.append({
            "input": "rc, cc", "taken": "a network the bench designed",
            "say": "the loop's compensation; a slower real loop dips more, "
                   "no phase margin is judged, and the bench designs a new "
                   "network for each cout, so don't pick output capacitors "
                   "by this dip",
            "effects": dict.fromkeys(("step_dip", "step_ovs", "loop_pm_deg"),
                                     "either")})
    if top != "ldo" and not (own_loop or dcap2) and p.get("gm") is None:
        missing.append({
            "input": "gm", "taken": f"{gm * 1e6:.4g} uA/V", "inverse": gm,
            "say": "the error amplifier's gm, A/V; the dip goes as about "
                   "1/gm",
            "effects": dict.fromkeys(("step_dip", "step_ovs", "loop_pm_deg"),
                                     "either")})
    if p.get("esr_unknown") and not other:
        missing.append({
            "input": "esr", "taken": f"{esr:.3g} ohm",
            "say": f"nothing states the ESR of {p['esr_unknown']}; a load "
                   "step dips by up to ESR times the step before the loop "
                   "answers, so give the data sheet's",
            "effects": {m: "either" for m in _ESR_SETS
                        if m != "ripple" or top != "ldo"}})
    if top == "ldo" and p.get("ugf") is None:
        missing.append({
            "input": "ugf", "taken": "300 kHz", "inverse": 300e3,
            "say": "the LDO's loop bandwidth, Hz; the dip goes as about "
                   "1/ugf, but an edge faster than the loop dips by "
                   + ("up to " if cfast else "about ")
                   + "the output capacitor's ESR times the step "
                   f"({esr * (iout - params['i_lo']):.2g} V) at any ugf",
            "effects": dict.fromkeys(("step_dip", "step_ovs"), "either")})
    thold = max(40 / fc_est, 20 * params["tr"])
    params["tmax"] = thold / 400
    if dcap2:
        # the integrator's tail, slower where the loop gain is low
        thold = max(thold, 12 * ti * (1 + vout / (vref * acp)))
    elif top != "ldo":
        # a chip's own network can be far slower than one for fsw/10: read the
        # rail once it has settled (the last quarter of the hold is averaged)
        thold = max(thold, 12 * _settle_tau(
            rc, cc, gm, ri, vref / vout, cout + cfast,
            1.0 if top == "buck" else 1 - duty))
    params["thold"] = thold
    rise = params["tss"]
    if top == "ldo" and ilim > params["i_lo"]:
        # a small LDO's current limit, not its soft start, can set how long
        # the output cap takes to charge: wait for it before measuring
        rise = max(rise, 1.2 * (cout + cfast) * vout / (ilim - params["i_lo"]))
    params["tstep"] = ten + 1.5 * rise + thold
    params["tstep2"] = params["tstep"] + thold
    params["tstop"] = params["tstep2"] + thold
    # Start under the error amp's own pole. Above it, that pole and the
    # load's already turn T by up to 180 deg, and post.py cannot tell that
    # from positive feedback: the margins came back empty.
    # The LDO's amp pole is at ugf/1000 by construction (100 rea and ci).
    params["fmin"] = fc_est / 2e4 if top == "ldo" else fi / 100 \
        if dcap2 else min(
        fc_est / 1e3, 1 / (60 * math.pi * params["ro_ea"] * (cc + chf)))
    params["fmax"] = p.get("fsw", 30 * fc_est) / 2 if top != "ldo" \
        else 30 * fc_est
    tol = dict(p.get("tol") or {})
    if p.get("vin_min") is not None or p.get("vin_max") is not None:
        lo, hi = p.get("vin_min", vin), p.get("vin_max", vin)
        tol.setdefault("vin", {"lo": lo, "hi": hi, "source": "input range"})
    if p.get("l_tol"):
        tol.setdefault("l", tol_entry(p["l_tol"], "inductor tolerance"))
    tol.setdefault("cout", tol_entry(d.get("cout_tol", 0.2, "MLCC"),
                                     "output cap tolerance",
                                     p.get("cout_tol") is None))
    if cfast:
        tol.setdefault("cfast", tol_entry(
            d.get("cfast_tol", 0.2, "MLCC"), "ceramics' tolerance",
            p.get("cfast_tol") is None))
    tol.setdefault("vref", tol_entry(d.get("vref_tol", 0.015, "Vref"),
                                     "reference tolerance",
                                     p.get("vref_tol") is None))
    if p.get("rtop") is not None:
        rt = d.get("r_tol", 0.01, "divider resistors")
        tol.setdefault("rtop", tol_entry(rt, "divider"))
        tol.setdefault("rbot", tol_entry(rt, "divider"))
    vt, dv = d.get("vout_tol", 0.03, "rail accuracy"), d.get(
        "step_dv", 0.05, "load-step window")
    ovs = d.get("overshoot", 0.05, "start-up overshoot")
    band = d.get("settle_band", 0.01, "settle band")
    bounds = [
        {"measure": "vout_ss", "min": f"vout*{1 - vt}",
         "max": f"vout*{1 + vt}", "why": f"rail within +-{vt:.0%}"},
        {"measure": "vout_su_max", "max": f"vout*{1 + ovs}",
         "why": f"start-up overshoot under {ovs:.0%}"},
        {"measure": "vout_hi", "min": f"vout*{1 - vt}",
         "max": f"vout*{1 + vt}",
         "why": f"rail within +-{vt:.0%} at full load"},
        {"measure": "step_dip", "max": dv,
         "why": f"load step dip under {dv:.0%} of vout"},
        {"measure": "step_ovs", "max": dv,
         "why": f"load release overshoot under {dv:.0%} of vout"},
        {"measure": "loop_pm_deg", "min": d.get("pm_min", 45, "PM floor"),
         "why": "phase margin"},
        {"measure": "t_start", "min": 0, "why": "the rail comes up"},
    ]
    if p.get("ripple_max") is not None and top != "ldo" and not no_clock:
        bounds.append({"measure": "ripple", "max": float(p["ripple_max"]),
                       "why": "output ripple, without the switching spikes, "
                              "under the rail's limit",
                       "want": {"max": margins.want(
                           "ripple", float(p["ripple_max"]))}})
    if other:
        bounds = [b for b in bounds if b["measure"] not in _LOOP_SETS
                  and not (no_clock and b["measure"] == "vout_hi")]
    sheet = p.get("step_sheet") or {}
    for b in bounds:
        b["why"] += _MARGIN.get((top, b["measure"]), "")
        if said := sheet.get(b["measure"]):
            b["why"] += f"; {said}"
        if top == "ldo" and b["measure"] in ("step_dip", "step_ovs"):
            b["no_pass"] = ("the model's LDO load step is not proven (on "
                            "eighteen measured parts the real one was from a "
                            "fifteenth of it to 34 times it): use the load-step plot in "
                            "the part's data sheet, and measure the step")
        elif top == "buck" and b["measure"] == "loop_pm_deg":
            b["want"] = {"min": WANT_BUCK_PM}
            if _chip(p) == "TPS54424":
                # MEASURED.md, "The TPS54424 load step". The gain from
                # one board's transient cannot be assumed on another.
                b["no_pass"] = ("the TPS54424 model gave 63.6 deg on the "
                                "evaluation board where TI measured 49.5 "
                                "deg (SLVUB56A Fig 2-7). Measure the loop")
        elif top == "boost" and b["measure"] == "loop_pm_deg":
            b["no_pass"] = ("the model's boost loop is not proven (27 to 49 "
                            "deg too low and 1.4 to 7.8 times too fast on "
                            "three of five measured boards, all TPS55340): "
                            "measure the loop")
        elif top == "boost" and b["measure"] in ("step_dip", "step_ovs"):
            b["want"] = {"max": margins.want("boost_step", str(dv))}
        elif top == "buck" and b["measure"] in ("step_dip", "step_ovs"):
            b["want"] = {"max": margins.want(
                "buck_step_sheet" if p.get("loop_src") else "buck_step",
                str(dv))}
        if top != "ldo" and own_loop and b["measure"] == "loop_pm_deg":
            # neither a finding nor a pass
            b["report"] = b["no_pass"] = _OWN_LOOP
        elif top != "ldo" and own_loop and b["measure"] in ("step_dip",
                                                            "step_ovs"):
            b["no_pass"] = _OWN_STEP
        elif p.get("loop_src") and b["measure"] == "loop_pm_deg":
            b["report"] = b["no_pass"] = _SHEET_LOOP
        elif p.get("esr_unknown") and b["measure"] in _ESR_SETS:
            # a pass or a failure would be the stand-in's own
            b["report"] = b["no_pass"] = (
                f"the ESR of {p['esr_unknown']} is not known ({esr:.3g} ohm "
                "stands in): give the data sheet's")
        if top == "buck" and "cff" in params and b["measure"] == "loop_pm_deg":
            b["report"] = b["no_pass"] = "; ".join(
                s for s in (_CFF_LOOP, b.get("no_pass")) if s)
    if p.get("isat") and not no_clock:
        bounds.append({"measure": "il_pk", "max": p["isat"],
                       "why": "inductor peak under its saturation current"
                       + (" at start-up and full load, not in the step"
                          if other else "")})
    if p.get("t_start_max"):
        bounds.append({"measure": "t_start", "max": p["t_start_max"],
                       "why": "start-up time"})
    post_tran = [
        {"expr": "t_90 - (vin_ramp*min(1, uvlo/vin) + en_delay)",
         "name": "t_start"}]
    if not no_clock:
        post_tran.append({"expr": "(vout_ss - vout_hi) / vout",
                          "name": "load_reg"})
    if other and not no_clock:
        post_tran.append({"expr": "max(il_up, il_full)", "name": "il_pk"})
    elif not other:
        post_tran += [
            {"expr": "(vout_hi - vout_dip) / vout", "name": "step_dip"},
            {"expr": "(vout_ovs - vout_ss) / vout", "name": "step_ovs"},
            {"settle": {"vector": "v(out)", "final": "vout_hi",
                        "band": f"{band}*vout", "t0": "tstep",
                        "t1": "tstep2"}, "name": "ts_step"}]
    if top != "ldo" and not no_clock:
        post_tran.append({"ripple": top, "name": "ripple"})
    analyses = [
        {"name": "tran", "deck": body_dut + _TRAN
         + ("" if no_clock else _TRAN_FULL
            + (_TRAN_STAND_IN if other else _TRAN_LOOP)),
         "vectors": ["time", "v(out)"], "post": post_tran, "timeout": 60}]
    if not other:
        analyses.append(
            {"name": "loop", "deck": body_dut + _AC,
             "vectors": ["frequency", "v(out)", "v(fbt)"],
             "post": [{"loop": {"ret": "v(out)", "inj": "v(fbt)"},
                       "name": "loop"}]})
    why = f"not checked, the block has no such mode ({other})"
    whys = {"load step": "; ".join(
        [why, *(f"{m[5:]}: {w}" for m, w in sheet.items())])}
    unchecked = ["load step", "loop", "start-up overshoot"]
    if no_clock:
        unchecked += _NO_CLOCK
        whys.update({w: f"{why}: {say}" for w, say in _NO_CLOCK.items()})
    return {
        "id": p.get("id", f"{p.get('ref', 'U?')}:regulator"),
        "kind": "regulator",
        "analyses": analyses,
        "params": params, "tol": tol,
        "tolerance": p.get("tolerance", {"analysis": "wca"}),
        "bounds": bounds, "models": models, "assumed": d.assumed,
        "missing": missing,
        **({"not_checked": [{"what": w, "why": whys.get(w, why)}
                            for w in unchecked]} if other else {}),
    }
