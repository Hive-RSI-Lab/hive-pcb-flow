#!/usr/bin/env python3
"""sim_solve.py - hwde's open solvers: what is there, whether each one is
right, and the board-facing studies built on them.

    hwde sim_solve probe [--json]
        every solver lib/solvers.py drives (ngspice, Xyce, openEMS, Palace,
        gmsh, FastHenry, FasterCap) and its version, from the Hive's
        IIC-OSIC-TOOLS tree.

    hwde sim_solve validate [--only NAME,...] [--json] [--out FILE] [--strict]
        run each solver on a case with a closed-form answer and compare.
        A solver is trusted for board work only while its case passes (a
        result from a solver whose case fails, or never ran, is a guess).
        A missing solver is reported as missing, not failed, unless
        --strict. Exit 1 when a case that ran is outside its tolerance.

    hwde sim_solve line --w W --h H --er ER [--t T] [--f-max HZ]
                        [--z-target OHM] [--json]
        full-wave (openEMS) characteristic impedance and eps_eff of a
        bare microstrip (mm), beside impedance.py's 2D quasi-static field
        solve of the same cross-section. The two answer the same question
        two ways: a disagreement past 3% means one of them is wrong for
        this geometry. --z-target adds the error against the target.

    hwde sim_solve planar --geom GEOM.json [--excite all|0,1] [--f-max HZ]
                          [--f-min HZ] [--points N] [--fine MM]
                          [--out RES.json] [--touchstone FILE] [--keep DIR]
        full-wave (openEMS) S-parameters of a planar microstrip circuit:
        top copper polygons over an infinite ground, ports at reference
        planes with straight 50 ohm-terminated feeds, waves split from
        three voltage probes per feed. GEOM.json: {"h", "er", "tand"?,
        "polys": [[[x, y], ...], ...], "ports": [{"x", "y", "dir", "w"}]}
        (mm; dir "+x"|"-x"|"+y"|"-y", pointing out of the circuit). One
        openEMS run per excited port, one at a time. Every port excited
        (the default) gives S = B A^-1, exact whatever the 50 ohm ends
        reflect; fewer gives those columns with the ends' reflection left
        in. The S it writes is
        checked by lib/sparam (IEEE P370 passivity/reciprocity/causality,
        failing points; `quality` in the result): exit 1 when it fails.

    hwde sim_solve planar-geom --pcb BOARD --region X0,Y0,X1,Y1
                          --port X,Y,DIR,W [--port ...] [--layer F.Cu]
                          [--h MM --er ER --tand TD] [--out GEOM.json]
        cut the copper of one layer inside a region of a board (all nets,
        custom pads as drawn) into a GEOM.json for `planar`; h/er default
        to the board's own stackup (dielectric under the layer).

    planar and board carry loss by default (lib/emloss, #553): [--loss line|none]
    (board also deck: dielectric poles in the deck) [--foil std|rtf|vlp|hvlp|smooth]
    [--roughness hammerstad|huray] [--loss-length L1,L2 mm per port]. `line` adds
    each port's uniform section's dielectric (Djordjevic-Sarkar from er and tan d)
    and conductor (skin, roughness) loss to the lossless S; `loss` in the result
    and the Touchstone's comments say what went on, and warn about copper off
    the through path, which keeps its lossless Q.

    hwde sim_solve board --pcb BOARD --region X0,Y0,X1,Y1 [--refine R]
                         [--refine-max R] [--no-converge]
                         --port X,Y,DIR[,LAYER[,W]] [--port ...]
                         [--part REF=OHMS ...] [--f-max HZ] [--f-min HZ]
                         [--points N] [--symmetric] [--pair I,J ...] [--fine MM]
                         [--touchstone FILE] [--out RES.json] [--keep DIR]
                         [--deck-only DIR] [--join NETA,NETB ...] [--json]
                         [--cross-check palace [--cross-refine K] [--cross-order P]
                          [--cross-np N] [--cross-timeout S]]
        full-wave (openEMS) S-parameters of a region of a board with every
        copper layer of its stackup (lib/emboard.py): CPWG and coplanar
        ground, reference-plane cut-outs, via fences and plated holes as
        drawn, 2-pad parts as lumped resistors (--part). Each port sits on
        the region's edge (the region is cut at its plane) and the line
        leaving there is carried out as a feed with V/I probes, so S is
        referenced to 50 ohm at the plane whatever the line's own Z.
        --symmetric: a mirror-symmetric 2-port is excited once. --pair I,J:
        ports I and J (0-based) are the two feeds of a coupled pair, read
        as even and odd modes; without it each feed is read as a lone line,
        which on a coupled pair blends the modes (SDD11 3 to 7 dB off on a
        0.27/0.20 mm pair). --deck-only
        writes the deck(s) and the probe map without running. A port's net
        that touches another net's copper or barrel in the region is refused
        before meshing (a feed strip drawn over a ground via shorts the line
        in the model only); --join NETA,NETB allows a join that is meant.
        Its S is
        checked by lib/sparam like planar's (`quality`; exit 1 on a fail).
        --cross-check palace solves the same geometry and planes by FEM
        (lib/empalace.py) and exits 1 when the S-matrices disagree: rms
        |dS| over 0.05, a transmission notch more than 1% apart, or a feed
        Z more than 3% apart. A reflection dip is printed, not judged.

The cases (docs/solvers.md has the measured errors):

    circuit_ngspice     RC low-pass |H(fc)| = 1/sqrt2 and v(tau) = 1 - 1/e
    circuit_xyce        the same deck in Xyce
    circuit_xspice      XSPICE code models: d_and truth table and a 4-bit
                        counter (exact), adc_bridge -> d_dff -> dac_bridge
                        delay, 1st-order sigma-delta density = Vin/Vref
    circuit_osdi        an OpenVAF-compiled Verilog-A resistor vs a plain R
    circuit_xspice_kicad  the XSPICE decks (and the OSDI divider) through
                        KiCad's libngspice, the engine sim_run uses
    openems_microstrip  openEMS Z0 vs impedance.py's field solver (and
                        Hammerstad-Jensen), 1.5 mm on 0.8 mm of er 4
    palace_cavity       Palace eigenmodes of a 40x30x20 mm PEC box vs
                        f = c/2 sqrt((m/a)^2 + (n/b)^2 + (p/d)^2)
    palace_lshape       Palace eigenmodes of an L-shaped plane cavity (PEC
                        planes, PMC edges) vs Dauge's published benchmark
    fasthenry_bar       a 10 x 1 x 0.035 mm copper bar: R = l/(sigma w t),
                        L vs Ruehli's partial self-inductance
    fasthenry_pair      two parallel 10 x 0.2 x 0.035 mm bars 0.2 mm apart:
                        partial mutual M vs Grover's filament formula at
                        the bars' GMD (check_esd's corridor coupling)
    fastercap_cube      a 1 mm cube's capacitance vs 0.66067813 * 4 pi eps0 a
    thermal_fin         thermalfv's 1D fin vs 1/cosh(mL)
    thermal_point       thermalfv's point source on a plate vs P/(2 pi kt) K0(mr)
    electrothermal      the coupled strip (copper's R rising with T under
                        held voltage) vs its closed-form quadratic

    hwde sim_solve via (--pcb BOARD --via X,Y [--radius R] | --stackup NAME
                       --in-layer L --out-layer L --w-in W --w-out W
                       [--drill D --pad P --antipad A --returns N --return-r R
                        --blind]) [--f-max HZ] [--fine MM] [--points N]
                       [--knee-ghz G] [--refine] [--touchstone F] [--out F]
                       [--deck-only DIR]
        A via with its pads, antipads, return vias and stub as an openEMS 3D
        deck (lib/emvia, #479): S at the ports, its L, C and TDR Z, the stub's
        notch against c / (4 L sqrt(er)) (the ratio is the pads' loading), cells
        and dt. --refine runs a second mesh a step finer (every cell / 1.5) and
        exits 1 if S or the notch moved past emboard.CONV_TOL. --knee-ghz judges the rule: a
        notch under 2 x it, the nearest return via past lambda/10 at it.
    hwde sim_solve launch --stackup NAME --w W --pad-w W --pad-l L --pad-in D
                       --gap G --antipad A --gnd-y Y [--cut-in2] [--run L]
                       [--f-max HZ] [--fine MM] [--refine] [--touchstone F]
        An edge SMA onto a line (assumed connector model, lib/emvia): S from
        the line's plane to the jack's mating face.

Solves go through `hive heavy` (bin/hwde lists sim_solve as heavy), so a
full-wave run never lands beside another heavy job on the machine.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

from lib import emloss  # noqa: E402
from lib import emsolve as em  # noqa: E402
from lib import solvers  # noqa: E402

SCRIPT = "sim_solve"


def _case(name, solver, quantity, measured, expected, tol_pct, reference, **extra):
    err = (measured - expected) / expected * 100 if expected else math.inf
    return {"name": name, "solver": solver, "quantity": quantity,
            "measured": measured, "expected": expected,
            "err_pct": round(err, 4), "tol_pct": tol_pct,
            "status": "pass" if abs(err) <= tol_pct else "fail",
            "reference": reference, **extra}


def _worst(name, solver, quantity, pairs, tol_pct, reference, **extra):
    """One case from several (measured, expected) pairs: the worst error rules."""
    errs = [(m - e) / e * 100 for m, e in pairs]
    k = max(range(len(errs)), key=lambda i: abs(errs[i]))
    return _case(name, solver, quantity, pairs[k][0], pairs[k][1], tol_pct,
                 reference, all=[{"measured": m, "expected": e} for m, e in pairs],
                 **extra)


# ---------------------------------------------------------------- circuit

RC_R, RC_C = 1e3, 159.1549e-9          # fc = 1/(2 pi R C) = 1.0000 kHz
RC_TAU = RC_R * RC_C


def _rc_body() -> str:
    return (f"V1 in 0 DC 0 AC 1 PULSE(0 1 0 1n 1n 1 2)\n"
            f"R1 in out {RC_R}\nC1 out 0 {RC_C}\n")


def _interp(xs, ys, x):
    for i in range(1, len(xs)):
        if xs[i] >= x:
            f = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + f * (ys[i] - ys[i - 1])
    raise ValueError(f"{x} past the data")


def _rc_expected():
    return 1 / math.sqrt(2), 1 - math.exp(-1)


def case_circuit_ngspice(work: Path) -> dict:
    deck = ("* hwde rc\n" + _rc_body() +
            ".control\ntran 1u 2m\nwrdata tran.txt v(out)\n"
            "ac lin 3 500 1500\nwrdata ac.txt vm(out)\n.endc\n.end\n")
    (work / "rc.cir").write_text(deck)
    r = solvers.run("ngspice", ["-b", "rc.cir"], cwd=work, timeout=1200)
    if not (work / "ac.txt").exists():
        raise solvers.SolverError(f"ngspice wrote nothing: {r.stderr[-300:]}")

    def cols(p):
        rows = [list(map(float, ln.split())) for ln in p.read_text().splitlines() if ln.strip()]
        return [r_[0] for r_ in rows], [r_[1] for r_ in rows]
    fa, ha = cols(work / "ac.txt")
    tt, vt = cols(work / "tran.txt")
    h_fc = _interp(fa, ha, 1000.0)
    v_tau = _interp(tt, vt, RC_TAU)
    e_h, e_v = _rc_expected()
    return _worst("circuit_ngspice", "ngspice", "|H(fc)|, v(tau)",
                  [(h_fc, e_h), (v_tau, e_v)], 0.5,
                  "RC low-pass: |H(1/(2 pi RC))| = 1/sqrt(2), step v(RC) = 1 - 1/e")


def _xyce_csv(p: Path):
    lines = p.read_text().splitlines()
    rows = [list(map(float, ln.split(","))) for ln in lines[1:] if ln.strip()]
    return [r_[0] for r_ in rows], [r_[1] for r_ in rows]


def case_circuit_xyce(work: Path) -> dict:
    (work / "tran.cir").write_text("* hwde rc tran\n" + _rc_body() +
                                   ".tran 1u 2m\n.print tran format=csv file=tran.csv v(out)\n.end\n")
    (work / "ac.cir").write_text("* hwde rc ac\n" + _rc_body() +
                                 ".ac lin 3 500 1500\n.print ac format=csv file=ac.csv vm(out)\n.end\n")
    for deck in ("tran.cir", "ac.cir"):
        r = solvers.run("xyce", [deck], cwd=work, timeout=1200)
        if not r.ok:
            raise solvers.SolverError(f"Xyce {deck}: {(r.stdout + r.stderr)[-300:]}")
    fa, ha = _xyce_csv(work / "ac.csv")
    tt, vt = _xyce_csv(work / "tran.csv")
    e_h, e_v = _rc_expected()
    return _worst("circuit_xyce", "xyce", "|H(fc)|, v(tau)",
                  [(_interp(fa, ha, 1000.0), e_h), (_interp(tt, vt, RC_TAU), e_v)], 0.5,
                  "RC low-pass: |H(1/(2 pi RC))| = 1/sqrt(2), step v(RC) = 1 - 1/e")


# ---------------------------------------------------------------- mixed-signal (XSPICE, OSDI)

# One clock for the digital decks: rising edges at 0.5 us + k us (1 ns ramps).
XS_CLK = "vc clk 0 pulse(0 5 0.5u 1n 1n 0.5u 1u)\n"
XS_MODELS = (".model adc1 adc_bridge(in_low=1 in_high=2)\n"
             ".model and1 d_and(rise_delay=1n fall_delay=1n)\n"
             ".model ff1 d_dff(clk_delay=10n set_delay=10n reset_delay=10n "
             "rise_delay=1n fall_delay=1n)\n"
             ".model dac1 dac_bridge(out_low=0 out_high=1)\n")
# a = 0101 and b = 0011 over 0-8 us (2 us each): AND sampled mid-slot.
XS_AND = {"and1": (1e-6, 0), "and2": (3e-6, 0), "and3": (5e-6, 0), "and4": (7e-6, 1)}
# the ripple counter's value just after edge n (edges at 0.5 + k us)
XS_CNT = {f"cnt{n}": (n + 0.2, n % 16) for n in (5, 11, 16, 21)}
# d_dff clocked at 1 MHz: q follows a's 2nd rise (6 us) and 2nd fall (8 us)
# at the next clock edge (6.5, 8.5 us) plus the bridge and flop delays:
# clock to adc threshold 0.4 ns + adc 1 ns + clk_delay 10 ns + the flop's
# rise/fall 1 ns + dac to half swing 0.5 ns; a's 2.5 V point is 0.5 ns into
# its ramp. One clock late (or early) would be 1 us off: 200% here.
XS_DELAY = 0.5e-6 + (0.4 + 1 + 10 + 1 + 0.5 - 0.5) * 1e-9
SD_VIN = (0.3137, 0.7071)              # first-order sigma-delta inputs, Vref = 1
SD_CLOCKS = 4096


def xspice_logic_deck() -> str:
    meas = [f".meas tran {k} find v(yand) at={t}" for k, (t, _) in XS_AND.items()]
    meas += [f".meas tran {k} find v(cnt) at={t}u" for k, (t, _) in XS_CNT.items()]
    meas += [".meas tran tdr when v(a)=2.5 rise=2", ".meas tran tqr when v(yq)=0.5 rise=2",
             ".meas tran tdf when v(a)=2.5 fall=2", ".meas tran tqf when v(yq)=0.5 fall=2"]
    return ("* hwde xspice: d_and truth table, d_dff, 4-bit ripple counter\n"
            "va a 0 pulse(0 5 2u 1n 1n 2u 4u)\nvb b 0 pulse(0 5 4u 1n 1n 4u 8u)\n" + XS_CLK +
            "aadc [a b clk] [da db dclk] adc1\n"
            "aand [da db] dand and1\n"
            "aff da dclk null null dq dqb ff1\n"
            "* each stage toggles (d = qbar) on the falling q of the one before\n"
            "a0 q0b dclk null null q0 q0b ff1\na1 q1b q0b null null q1 q1b ff1\n"
            "a2 q2b q1b null null q2 q2b ff1\na3 q3b q2b null null q3 q3b ff1\n"
            "adac [dand dq q0 q1 q2 q3] [yand yq c0 c1 c2 c3] dac1\n"
            "bcnt cnt 0 v = v(c0) + 2*v(c1) + 4*v(c2) + 8*v(c3)\n" + XS_MODELS +
            ".tran 1n 22u 0 1n\n" + "\n".join(meas) + "\n.end\n")


def sigma_delta_deck(vin: float) -> str:
    """First-order sigma-delta: an ideal integrator of (vin - fb), a
    comparator, a d_dff sampling it at 1 MHz and a 1-bit DAC (0/1 V) as fb.
    The integrator stays bounded, so over N clocks the ones density is
    vin/Vref within ~(swing/step)/N; the mean of fb is that density."""
    t_end = 10 + SD_CLOCKS
    return ("* hwde xspice: first-order sigma-delta on DC\n"
            f"vin in 0 dc {vin}\n" + XS_CLK.replace("pulse(0 5", "pulse(0 1") +
            "bint 0 int i = 1e-6*(v(in) - v(fb))\ncint int 0 1n\n"
            "bcmp cmp 0 v = v(int) > 0 ? 1 : 0\n"
            "aadc [cmp clk] [dcmp dclk] adcsd\n"
            ".model adcsd adc_bridge(in_low=0.4 in_high=0.6)\n"
            "aff dcmp dclk null null dq dqb ff1\nadac [dq] [fb] dac1\n" +
            XS_MODELS + ".ic v(int)=0\n"
            f".tran 0.1u {t_end}u 0 0.1u uic\n"
            f".meas tran dens avg v(fb) from=10u to={t_end}u\n.end\n")


OSDI_VA = """`include "disciplines.vams"
module hwde_res(p, n);
  inout p, n; electrical p, n;
  parameter real r = 1k from (0:inf);
  analog I(p, n) <+ V(p, n) / r;
endmodule
"""


def osdi_deck(osdi: Path | str) -> str:
    """A 2k Verilog-A resistor over a plain 1k: v(b) = 1/3 of v(a)."""
    return ("* hwde osdi: Verilog-A resistor divider\n"
            f".control\npre_osdi {osdi}\n.endc\n"
            "v1 a 0 dc 1\nn1 a b rva\n.model rva hwde_res r=2k\nr2 b 0 1k\n"
            ".dc v1 0 1 0.5\n.meas dc vb find v(b) at=1\n.end\n")


def _xspice_pairs(meas: dict, tag: str) -> list[tuple[str, float, float]]:
    """(what, measured, expected) from the logic deck's measures."""
    def get(k):
        if k not in meas:
            raise solvers.SolverError(f"{tag}: measure {k} missing")
        return meas[k]
    bits = [(k, e) for k, (_, e) in XS_AND.items()] + [(k, e) for k, (_, e) in XS_CNT.items()]
    right = sum(1 for k, e in bits if abs(get(k) - e) < 0.05)
    return [("logic samples right", right / len(bits), 1.0),
            ("d_dff rise delay", get("tqr") - get("tdr"), XS_DELAY),
            ("d_dff fall delay", get("tqf") - get("tdf"), XS_DELAY)]


def _ngspice_measures(work: Path, name: str, deck: str) -> dict:
    import simlib
    (work / f"{name}.cir").write_text(deck)
    r = solvers.run("ngspice", ["-b", f"{name}.cir"], cwd=work, timeout=1200)
    meas = simlib.parse_measures(r.stdout)
    if not meas:
        raise solvers.SolverError(f"ngspice {name}: no measures: {(r.stdout + r.stderr)[-400:]}")
    return meas


def _xspice_case(name, solver, measure) -> dict:
    """The XSPICE checks through one engine: measure(tag, deck) -> {name: value}."""
    pairs = _xspice_pairs(measure("logic", xspice_logic_deck()), name)
    for k, vin in enumerate(SD_VIN):
        d = measure(f"sd{k}", sigma_delta_deck(vin))["dens"]
        pairs.append((f"sigma-delta density, vin {vin}", d, vin))
    c = _worst(name, solver, "logic, d_dff delay, sigma-delta density",
               [(m, e) for _, m, e in pairs], 0.5,
               "d_and truth table + 4-bit counter (exact); adc_bridge -> d_dff -> dac_bridge "
               "delays a square wave to the next clock edge + bridge/flop delays; "
               f"1st-order sigma-delta ones density = Vin/Vref over {SD_CLOCKS} clocks")
    c["checks"] = [{"what": w, "measured": m, "expected": e} for w, m, e in pairs]
    return c


def case_circuit_xspice(work: Path) -> dict:
    return _xspice_case("circuit_xspice", "ngspice",
                        lambda tag, deck: _ngspice_measures(work, tag, deck))


def case_circuit_osdi(work: Path) -> dict:
    (work / "hwde_res.va").write_text(OSDI_VA)
    osdi = solvers.compile_va(work / "hwde_res.va", work / "hwde_res.osdi")
    vb = _ngspice_measures(work, "osdi", osdi_deck(osdi))["vb"]
    return _case("circuit_osdi", "ngspice", "v(b) of a Verilog-A 2k over 1k", vb, 1 / 3,
                 0.01, "OpenVAF-compiled resistor matches a plain R: 1k/(2k + 1k)")


def _kicad_measures(work: Path, dll: Path, tag: str, deck: str) -> dict:
    """One deck through sim_run's worker on KiCad's libngspice."""
    import subprocess
    cir = work / f"kicad_{tag}.cir"
    cir.write_text(deck)
    p = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "sim_run.py"),
                        "--exec-one", str(cir), "--dll", str(dll)],
                       capture_output=True, text=True, timeout=1200)
    try:
        res = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise solvers.SolverError(f"KiCad ngspice {tag}: {(p.stderr or p.stdout)[-400:]}")
    if res.get("status") != "ok" or not res.get("measures"):
        raise solvers.SolverError(f"KiCad ngspice {tag}: {res.get('error') or res.get('log_tail', '')[-300:]}")
    return res["measures"]


def case_circuit_xspice_kicad(work: Path) -> dict:
    """The same decks through KiCad's bundled libngspice (sim_run's engine),
    which gets its code models from simlib.codemodel_files; plus the OSDI
    divider when the tree's OpenVAF is there to compile it."""
    from lib import env as hwenv
    dll = hwenv.find_ngspice_dll()
    if dll is None:
        return {"name": "circuit_xspice_kicad", "solver": "kicad-ngspice", "status": "missing",
                "detail": "no KiCad libngspice (install KiCad 10 or set HWDE_NGSPICE_DLL)"}
    c = _xspice_case("circuit_xspice_kicad", "kicad-ngspice",
                     lambda tag, deck: _kicad_measures(work, dll, tag, deck))
    c["dll"] = str(dll)
    if solvers.tool_path("openvaf") is not None:
        (work / "hwde_res.va").write_text(OSDI_VA)
        vb = _kicad_measures(work, dll, "osdi", osdi_deck("hwde_res.va"))["vb"]
        c["checks"].append({"what": "OSDI divider (pre_osdi .va)", "measured": vb, "expected": 1 / 3})
        err = (vb - 1 / 3) * 3 * 100
        if abs(err) > abs(c["err_pct"]):
            c.update(measured=vb, expected=1 / 3, err_pct=round(err, 4),
                     status="pass" if abs(err) <= c["tol_pct"] else "fail")
    return c

# ---------------------------------------------------------------- full-wave

def openems_line(work: Path, w, h, er, t=0.0, f_max=4e9, freqs=None) -> dict:
    csx, where = em.microstrip_line(w, h, er, t=t, f_max=f_max)
    (work / "line.xml").write_text(csx.xml())
    t0 = time.time()
    r = solvers.run("openems", ["line.xml"], cwd=work, timeout=3600)
    if not (work / "u2").exists():
        raise solvers.SolverError(f"openEMS wrote no probes: {(r.stdout + r.stderr)[-400:]}")
    # the band's upper half carries the pulse's energy; below f_max/4 the
    # probes' DFT is noise-limited (eps_eff wanders)
    freqs = freqs or [f_max * k / 8 for k in (2, 3, 4)]
    rows = em.microstrip_z0_from_probes(work, where, freqs)
    return {"rows": rows, "cells": where["cells"], "seconds": round(time.time() - t0, 1),
            "z0": sum(r_["z0"] for r_ in rows) / len(rows),
            "eps_eff": sum(r_["eps_eff"] for r_ in rows) / len(rows)}


def _loss_args(p, modes) -> None:
    p.add_argument("--loss", choices=modes, default="line")
    p.add_argument("--foil", choices=sorted(emloss.FOILS), default=emloss.FOIL_DEFAULT)
    p.add_argument("--roughness", choices=("hammerstad", "huray"), default="hammerstad")
    p.add_argument("--loss-length", help="mm per port, comma separated, in place of the measured path")


def _lengths(s):
    return [float(v) for v in s.split(",")] if s else None


def _port_arg(s: str) -> dict:
    x, y, d, w = s.split(",")
    if d not in ("+x", "-x", "+y", "-y"):
        raise SystemExit(f"--port {s}: dir must be +x, -x, +y or -y")
    return {"x": float(x), "y": float(y), "dir": d, "w": float(w)}


def _no_holes(poly) -> list:
    """A shapely polygon as hole-free pieces (CSXCAD's Polygon has no holes):
    cut along x at each hole's centre, recursively."""
    from shapely.geometry import box as sbox
    from shapely.ops import split
    from shapely.geometry import LineString
    if not poly.interiors:
        return [poly]
    cx = poly.interiors[0].centroid.x
    x0, y0, x1, y1 = poly.bounds
    out = []
    for piece in split(poly, LineString([(cx, y0 - 1), (cx, y1 + 1)])).geoms:
        out += _no_holes(piece)
    return out


def planar_geom(pcb, region, ports, layer="F.Cu", h=None, er=None, tand=None) -> dict:
    """GEOM.json for `planar` from a board: every copper item on `layer`
    (tracks, pads incl. custom ones, vias, zone fill; any net) clipped to
    the region. h/er/tand: the dielectric below the layer in the board's
    stackup unless given."""
    from lib import geom as G
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    bg = G.load_board(pcb)
    items = [t.poly for t in bg.tracks_of(layer=layer)]
    items += [p.poly for p in bg.pads_of(layer=layer) if p.kind != "np_thru_hole"]
    items += [v.poly for v in bg.vias_of(layer=layer)]
    items += [z.fill_on(layer) for z in bg.zones_of(layer=layer)]
    cu = unary_union([g for g in items if g is not None and not g.is_empty])
    cut = cu.intersection(sbox(*region))
    polys = []
    for g in (cut.geoms if hasattr(cut, "geoms") else [cut]):
        if g.geom_type != "Polygon" or g.area < 1e-4:
            continue
        for piece in _no_holes(g.simplify(0.005)):
            polys.append([[round(x, 4), round(y, 4)] for x, y in list(piece.exterior.coords)[:-1]])
    st = bg.stackup
    above, below = st.adjacent(layer)
    other = below or above
    f_ref = None
    if other:
        h = h if h is not None else st.height_between(layer, other)
        er = er if er is not None else st.epsilon_between(layer, other)
        board_tand, material = st.tand_between(layer, other)
        if tand is None:
            tand = board_tand
            f_ref = emloss.df_ref_hz(material)
    if h is None or er is None:
        raise SystemExit("planar-geom: no dielectric found under the layer; pass --h and --er")
    return {"source": str(pcb), "layer": layer, "region": region, "h": h, "er": er,
            "tand": tand, "f_ref": f_ref or emloss.DF_F_REF,
            "t": st.copper_thickness.get(layer, 0.035), "polys": polys, "ports": ports}


def _features(freqs, s11, s21) -> dict:
    """Where the response's features sit: |S21| peak (band-pass centre),
    its -3 dB points from the peak, the deepest |S21| (a notch) and the
    deepest |S11| (best match)."""
    import math as m
    db = lambda v: 20 * m.log10(max(abs(v), 1e-12))
    d21 = [db(v) for v in s21] if s21 else []
    d11 = [db(v) for v in s11]
    out = {"s11_min": {"f": freqs[d11.index(min(d11))], "db": round(min(d11), 2)}}
    if d21:
        k = d21.index(max(d21))
        out["s21_max"] = {"f": freqs[k], "db": round(d21[k], 2)}
        lo = next((freqs[i] for i in range(k, -1, -1) if d21[i] < d21[k] - 3), None)
        hi = next((freqs[i] for i in range(k, len(d21)) if d21[i] < d21[k] - 3), None)
        out["s21_3db"] = {"lo": lo, "hi": hi}
        j = d21.index(min(d21))
        out["s21_min"] = {"f": freqs[j], "db": round(d21[j], 2)}
    return out


def _loss_note(sections, warnings, freqs) -> dict:
    return {"model": "Djordjevic-Sarkar dielectric, skin + roughness conductor (lib/emloss)",
            "ports": emloss.summary(sections, freqs), "warnings": warnings}


def _loss_comments(loss: dict) -> list[str]:
    """Touchstone comment lines: what loss this file carries."""
    out = [f"loss: {loss['model']}"]
    for k, p in enumerate(loss.get("ports") or []):
        if p:
            out.append(f"loss port {k + 1}: {p['kind']} {p['length_mm']} mm, er {p['er']}, tan d "
                       f"{p['tand']} at {p['f_ref']:.3g} Hz, foil {p['foil']} (assumed), "
                       f"{p['roughness']}")
    return out + [f"loss warning: {w}" for w in loss.get("warnings", [])]


def planar_with_loss(geo, freqs, cols, foil, roughness, lengths):
    """cols with lib/emloss's line loss on, and what was done. A column not
    run takes reciprocity and the excited port's reflection for its terms in
    the cascade's denominators; only the columns run come back."""
    import numpy as np
    n = len(geo["ports"])
    got = emloss.sections_for_planar(geo, foil=foil, roughness=roughness, lengths=lengths)
    s = np.zeros((len(freqs), n, n), dtype=complex)
    for j, col in cols.items():
        for m, row in enumerate(col):
            s[m, :, j] = row
    for j in range(n):
        if j not in cols:
            e = next(iter(cols))
            s[:, j, j] = s[:, e, e]
            for i in cols:
                s[:, i, j] = s[:, j, i]
    zref = float(np.mean([x["z0"] for x in got["sections"]]))
    s = emloss.add_line_loss(s, freqs, got["sections"], zref=zref)
    out = {j: [[complex(s[m, i, j]) for i in range(n)] for m in range(len(freqs))] for j in cols}
    return out, _loss_note(got["sections"], got["warnings"], freqs)


def planar(geo: dict, excites, f_max, f_min=None, points=201, fine=None, keep=None,
           loss="line", foil=emloss.FOIL_DEFAULT, roughness="hammerstad", lengths=None) -> dict:
    from lib import emboard as eb
    n = len(geo["ports"])
    f_min = f_min or f_max / 40
    freqs = [f_min + (f_max - f_min) * i / (points - 1) for i in range(points)]
    cols, runs, kept = {}, [], []
    scratch = tempfile.TemporaryDirectory(prefix="hwde-planar-") if not keep else None
    full = sorted(excites) == list(range(n))
    for e in excites:
        # the deck's own tand is a conductivity, flat in frequency (#553):
        # the loss goes on afterwards
        csx, where = em.planar_deck(geo["polys"], geo["ports"], geo["h"], geo["er"], f_max,
                                    excite=e, tand=0.0, fine=fine)
        work = Path(keep or scratch.name) / f"port{e}"
        work.mkdir(parents=True, exist_ok=True)
        # The deck sets the record, as on the board path (#606): openEMS tests
        # its energy only every 4 s of wall clock, so load would set the length.
        csx.fdtd["endCriteria"] = eb.RUN_ALL_STEPS
        csx.fdtd["NumberOfTimesteps"] = eb.record_steps({a: sorted(csx.lines[a]) for a in "xyz"},
                                                        f_max, geo["er"])
        t0 = time.time()
        while True:
            (work / "planar.xml").write_text(csx.xml())
            r = solvers.run("openems", ["planar.xml"], cwd=work, timeout=4 * 3600)
            if r.returncode:
                raise solvers.SolverError(f"openEMS exited {r.returncode} in {work}: "
                                          f"{(r.stdout + r.stderr)[-400:]}")
            if not (work / f"p{e}u0").exists():
                raise solvers.SolverError(f"openEMS wrote no probes: {(r.stdout + r.stderr)[-400:]}")
            tail = eb.record_tail(work, where)
            steps = csx.fdtd["NumberOfTimesteps"]
            if tail <= eb.TAIL_MAX or steps >= eb.STEPS_MAX:
                break
            csx.fdtd["NumberOfTimesteps"] = min(eb.STEPS_MAX, 2 * steps)
        if not full:
            cols[e] = em.planar_sparams(work, where, e, freqs)
        kept.append((e, work))
        runs.append({"excite": e, "cells": where["cells"], "steps": steps, "tail": tail,
                     "rang_down": tail <= eb.TAIL_MAX, "seconds": round(time.time() - t0, 1)})
    if full:
        sims = [w for _, w in sorted(kept)]
        cols = em.planar_s_matrix(sims, where, freqs)
        # the fitted feed phase: passivity can't see it with alpha held
        feed_eps = [[round((g.imag * em.C0 / (2 * math.pi * f)) ** 2, 4) for g, f in zip(gam, freqs)]
                    for gam in em.planar_gammas(sims, where, freqs)]
    if scratch:
        scratch.cleanup()
    loss_note = {"model": "none (--loss none): the S of lossless metal and dielectric"}
    if loss == "line":
        cols, loss_note = planar_with_loss(geo, freqs, cols, foil, roughness, lengths)
    e0 = excites[0]
    s11 = [c[e0] for c in cols[e0]]
    s21 = [c[1 - e0] for c in cols[e0]] if n == 2 else None
    res = {"script": SCRIPT, "cmd": "planar", "ports": n, "freqs": freqs, "runs": runs,
           "s": {f"S{i + 1}{j + 1}": [[round(cols[j][m][i].real, 6), round(cols[j][m][i].imag, 6)]
                                       for m in range(len(freqs))]
                 for j in cols for i in range(n)},
           "features": _features(freqs, s11, s21),
           "quality": _quality(freqs, cols, n), "loss": loss_note,
           "_touchstone": "".join(f"! {c}\n" for c in _loss_comments(loss_note))
           + em.touchstone(freqs, cols, n)}
    if full:
        res["feed_eps_eff"] = feed_eps  # per port, per frequency
    return res


def board_dielectric(pcb, f_lo, f_hi):
    """deck(dielectric=): each slab's DS as poles in the deck (--loss deck)."""
    from lib import geom as G
    st = G.load_board(pcb).stackup

    def hook(csx, i, er):
        d = st.dielectrics[i]
        tand = d.get("loss_tangent")
        ds = emloss.DS(er, 0.02 if tand is None else tand, emloss.df_ref_hz(d.get("material")))
        return emloss.dielectric_props(csx, f"slab{i}", ds, f_lo, f_hi)
    return hook


def board_feed_alpha(pcb, geo):
    """study(feed_alpha=): the dielectric alpha of each port's feed, known from DS."""
    from lib import geom as G
    st = G.load_board(pcb).stackup

    def alpha(ports, freqs):
        secs = emloss.sections_for_ports(geo, ports, st, lengths=[0.0] * len(ports))["sections"]
        return [emloss.line_gamma_z(s, freqs, True, False)[0].real for s in secs]
    return alpha


def board_mask_openings(pcb) -> dict:
    """{outer copper layer: its solder-mask opening}, for emboard.as_built."""
    import check_thermal
    import sexpdata
    from lib import geom as G
    masked = G.load_board(pcb).stackup.masked
    root = sexpdata.loads(Path(pcb).read_text(encoding="utf-8")) if masked else None
    return {layer: check_thermal.mask_openings(root, layer[0]) for layer in masked}


def _print_as_built(rows, file) -> None:
    for r in rows:
        name = "port" + "s"[:len(r["ports"]) - 1] + " " + ",".join(map(str, r["ports"]))
        if r["z_built"] is not None:
            print(f"{name} {r['kind']}: {r['z_drawn']} ohm as drawn in the deck, {r['z_built']} as built "
                  f"(mask: {r['mask']})", file=file)
        elif r["z_drawn"] is not None:
            print(f"{name} {r['kind']}: {r['z_drawn']} ohm as drawn in the deck", file=file)
        else:
            print(f"{name}: impedance not solved", file=file)
        for k in ("warning", "note"):
            if k in r:
                print(f"  {k}: {r[k]}", file=file)


DECK_ONLY_NOTE = ("mesh convergence: not run (--deck-only, refine {:g}): one mesh doesn't show that "
                  "the S has settled. Write the deck at a second --refine and compare the two")


def board_study(pcb, region, ports, parts=None, f_max=6e9, f_min=None, points=201,
                symmetric=False, fine=None, keep=None, deck_only=None,
                refine=1.0, refine_max=None, converge=True, loss="line",
                foil=emloss.FOIL_DEFAULT, roughness="hammerstad", lengths=None, cross_check=None,
                cross_refine=1.5, cross_order=3, cross_np=4, cross_timeout=3600, pairs=(),
                steps_max=None, joined=()) -> dict:
    """`hwde sim_solve board`: extract -> deck -> openEMS -> S (lib/emboard),
    refining the mesh until two runs agree unless converge is False, then the
    loss (lib/emloss). loss: line = dielectric and conductor added per port's
    uniform section; deck = dielectric poles in the deck (stubs and resonators
    lose too), the conductor added per section; none.
    cross_check="palace" solves the same deck's geometry by FEM (lib/empalace)
    and adds the verdict as res["cross_check"]. Palace's deck is lossless, so
    the verdict reads openEMS's S from before the loss; a deck with dielectric
    poles has no such S, so loss="deck" with a cross-check is refused."""
    if cross_check and loss == "deck":
        raise ValueError("--cross-check compares lossless solves; --loss deck puts loss "
                         "in the openEMS deck: use --loss line or none")
    from lib import emboard as eb
    from lib import geom as G
    geo = eb.extract(pcb, region, parts)
    geo["joined"] = [tuple(j) for j in joined]
    openings = board_mask_openings(pcb)     # before the run: a bad board fails here, not after it
    kw = {}
    if loss == "deck":
        kw = {"dielectric": board_dielectric(pcb, f_min or f_max / 20, f_max)}
        if not deck_only:       # read with the probes, after a run: eb.deck doesn't take it
            kw["feed_alpha"] = board_feed_alpha(pcb, geo)
    if steps_max and not deck_only:
        kw["steps_max"] = steps_max
    if deck_only:
        out = Path(deck_only)
        out.mkdir(parents=True, exist_ok=True)
        n = len(ports)
        decks = []
        for e in ([0] if symmetric and n == 2 else range(n)):
            csx, where = eb.deck(geo, ports, f_max, e, fine=fine, refine=refine, **kw)
            d = out / f"port{e}"
            d.mkdir(exist_ok=True)
            (d / "deck.xml").write_text(csx.xml())
            (d / "where.json").write_text(json.dumps(where, indent=1) + "\n")
            decks.append({"excite": e, "dir": str(d), "cells": where["cells"], "mesh": where["mesh"]})
        return {"script": SCRIPT, "cmd": "board", "decks": decks, "ports": where["ports"],
                "loose": where["loose"],
                "convergence": None, "note": DECK_ONLY_NOTE.format(refine),
                "as_built": eb.as_built(geo, where["ports"], G.load_board(pcb).stackup, pairs, openings)}
    if converge:
        res = eb.study_converged(geo, ports, f_max, f_min, points, refine=refine,
                                 refine_max=refine_max or eb.REFINE_MAX, keep=keep,
                                 symmetric=symmetric, fine=fine, pairs=pairs, **kw)
    else:
        res = eb.study(geo, ports, f_max, f_min, points, symmetric=symmetric, keep=keep,
                       fine=fine, refine=refine, pairs=pairs, **kw)
    S, freqs = res.pop("S"), res["freqs"]
    n = len(res["ports"])
    lossless = S
    res["loss"] = {"model": "none (--loss none): the S of lossless metal and dielectric"}
    if loss != "none":
        got = emloss.sections_for_ports(geo, res["ports"], G.load_board(pcb).stackup, foil=foil,
                                        roughness=roughness, lengths=lengths)
        S = emloss.add_line_loss(S, freqs, got["sections"], dielectric=loss == "line").tolist()
        res["loss"] = _loss_note(got["sections"], got["warnings"], freqs)
        res["loss"]["mode"] = loss
    res["s"] = {f"S{i + 1}{j + 1}": [[round(s[i][j].real, 6), round(s[i][j].imag, 6)] for s in S]
                for i in range(n) for j in range(n)}
    res["features"] = _features(freqs, [s[0][0] for s in S], [s[1][0] for s in S] if n > 1 else None)
    res["_touchstone"] = eb.touchstone(freqs, S, [f"hwde sim_solve board, openEMS: {pcb} region {region}",
                                                  "ports: " + "; ".join(
                                                      f"{p['x']},{p['y']},{p['dir']} {p['layer']} ref {p['ref']} "
                                                      f"net {p['net']} w {p['w']}" for p in res["ports"])]
                                       + _loss_comments(res["loss"]))
    res["quality"] = _quality(freqs, {j: [[s[i][j] for i in range(n)] for s in S] for j in range(n)}, n)
    res.update(script=SCRIPT, cmd="board", source=str(pcb),
               as_built=eb.as_built(geo, res["ports"], G.load_board(pcb).stackup, pairs, openings))
    if cross_check:
        from lib import empalace, sparam
        kw = {"fine": fine} if fine else {}
        other = empalace.study(geo, ports, f_max, f_min, points, symmetric=symmetric,
                               keep=str(Path(keep) / "palace") if keep else None, refine=cross_refine,
                               order=cross_order, np_=cross_np, timeout=cross_timeout, **kw)
        cols = [r["excite"] for r in other["runs"]]
        pal_q = sparam.check(freqs, other["S"])
        verdict = empalace.compare(freqs, lossless, other.pop("S"), columns=None if symmetric else cols,
                                   z_feed=(res["runs"][0]["z_feed"], other["z_feed"]))
        verdict["setting"] = {"refine": cross_refine, "order": cross_order, "compared": "lossless S, before any added loss"}
        verdict["palace"] = {k: other[k] for k in ("runs", "z_feed", "eps_eff_feed", "seconds")}
        verdict["palace"]["quality_ok"] = pal_q["ok"]
        verdict["estimator_check"] = empalace.compare(freqs, other.pop("S_lumped"), lossless,
                                                      names=("Palace lumped", "openEMS"))["terms"]
        res["cross_check"] = verdict
    return res


def _net_pair(text: str) -> tuple[str, str]:
    nets = [n.strip() for n in text.split(",")]
    if len(nets) != 2 or not all(nets):
        raise ValueError(f"--join takes two nets, NETA,NETB: {text!r}")
    return nets[0], nets[1]


def _rang_down(runs: list) -> bool:
    """False, and said, when a run was cut off while it still rang."""
    cut = [r for r in runs if not r.get("rang_down", True)]
    for r in cut:
        print(f"port {r['excite']}: cut off at {r['steps']} steps still ringing at {r['tail']:.1e} of its peak "
              f"(limit 1e-3): the S has a ripple that is not the board's. Raise --steps-max, or solve it "
              f"with --loss deck", file=sys.stderr)
    return not cut


def _s2p_quality(res: dict) -> dict:
    S, freqs = res["S"], res["freqs"]
    return _quality(freqs, {j: [[s[i][j] for i in range(2)] for s in S] for j in range(2)}, 2)


def _finish_em(res: dict, args, comments: list[str]) -> int:
    """Write the s2p and the JSON, print, exit by the quality check and the gate."""
    from lib import emboard as eb
    from lib import sparam
    S, freqs = res.pop("S"), res["freqs"]
    res.pop("S_shifted", None)
    for k in ("z_feed", "gamma_feed", "z_coax"):
        res.pop(k, None)
    if args.touchstone:
        Path(args.touchstone).write_text(eb.touchstone(freqs, S, comments))
    res["s21_db"] = [round(20 * math.log10(max(abs(s[1][0]), 1e-12)), 3) for s in S]
    res["s11_db"] = [round(20 * math.log10(max(abs(s[0][0]), 1e-12)), 3) for s in S]
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1, default=str) + "\n")
    if args.json:
        print(json.dumps(res, indent=1, default=str))
    else:
        st = res["stats"]
        print(f"{st['cells']} cells {st['mesh']}, smallest cell {st['min_cell_mm']} mm, "
              f"Courant dt {st['dt_courant_s']:.3g} s")
        for r_ in res["runs"]:
            print(f"run: {r_['steps']} steps, dt {r_['dt_log_s']}, {r_['seconds']} s, "
                  f"tail {r_['tail']:.1e}" + ("" if r_["rang_down"] else "  NOT RUNG DOWN"))
        rep = res.get("report") or {}
        for k in ("stub", "notch_ghz", "notch_s21_db", "loading", "lc", "tdr_z_ohm", "return_nearest_mm"):
            if k in rep:
                print(f"  {k}: {rep[k]}")
        for f in rep.get("findings", []):
            print(f"  {f['severity']}: {f['kind']}: {f['message']}")
        if "refine" in res:
            print(f"  refine: {res['refine']}")
    q = res["quality"]
    if not args.json or not q["ok"]:
        print(sparam.summary({**q, "file": args.touchstone or args.cmd}), file=sys.stdout if q["ok"] else sys.stderr)
    bad = not q["ok"]
    if "refine" in res and not res["refine"]["converged"]:
        print(f"not converged: {res['refine']}", file=sys.stderr)
        bad = True
    if any(f["severity"] == "error" for f in (res.get("report") or {}).get("findings", [])):
        bad = True
    if not all(r_["rang_down"] for r_ in res["runs"]):
        print("a run never rang down: STEPS_MAX reached", file=sys.stderr)
        bad = True
    return 1 if bad else 0


def _via_cmd(args, ap) -> int:
    from lib import emvia as ev
    if bool(args.pcb) == bool(args.stackup):
        ap.error("via: give --pcb and --via, or --stackup and the geometry")
    if args.pcb:
        if not args.via:
            ap.error("via: --pcb needs --via X,Y")
        x, y = (float(v) for v in args.via.split(","))
        geo, ports = ev.from_board(args.pcb, x, y, args.radius)
        shift = [abs(ports[0].plane - geo["via"]["x" if ports[0].axis == 0 else "y"]),
                 abs(ports[1].plane - geo["via"]["x" if ports[1].axis == 0 else "y"])]
        label = f"{args.pcb} via {args.via}"
    else:
        if not (args.w_in and args.w_out):
            ap.error("via: --stackup needs --w-in and --w-out")
        spec = ev.ViaSpec(stack=ev.stack_named(args.stackup), in_layer=args.in_layer, out_layer=args.out_layer,
                          w_in=args.w_in, w_out=args.w_out, drill=args.drill, pad=args.pad, antipad=args.antipad,
                          returns=ev.ring(args.returns, args.return_r, 45) if args.returns else [],
                          barrel_bot=args.out_layer if args.blind else None)
        geo, ports = ev.synth(spec)
        shift = [spec.run, spec.run]
        label = f"{args.stackup} {args.in_layer}->{args.out_layer}"
    f_max = args.f_max or 20e9
    if args.deck_only:
        out = Path(args.deck_only)
        decks = []
        for e in (0, 1):
            csx, where, stats = ev.build(geo, ports, f_max, e, fine=args.fine)
            d = out / f"port{e}"
            d.mkdir(parents=True, exist_ok=True)
            (d / "deck.xml").write_text(csx.xml())
            (d / "where.json").write_text(json.dumps(where, indent=1) + "\n")
            decks.append({"excite": e, "dir": str(d), **stats})
        print(json.dumps({"script": SCRIPT, "cmd": "via", "decks": decks, "ports": where["ports"]}, indent=1))
        return 0
    def run(refine):
        return ev.study(geo, ports, f_max, args.f_min, args.points, fine=args.fine, refine=refine, shift=shift,
                        keep=args.keep and f"{args.keep}/refine{refine:g}", timeout=args.timeout)
    res = ev.refined(run, f_max) if args.refine else run(1.0)
    res["report"] = ev.report(res, geo, args.knee_ghz)
    res["quality"] = _s2p_quality(res)
    res.update(script=SCRIPT, cmd="via", source=label, via=geo["via"])
    return _finish_em(res, args, [f"hwde sim_solve via, openEMS: {label}"])


def _launch_cmd(args) -> int:
    from lib import emvia as ev
    spec = ev.LaunchSpec(stack=ev.stack_named(args.stackup), layer="F.Cu", w=args.w, pad_w=args.pad_w,
                         pad_l=args.pad_l, pad_in=args.pad_in, gap=args.gap, antipad=args.antipad,
                         gnd_y=args.gnd_y, cut_in2=args.cut_in2, run=args.run)
    f_max = args.f_max or 6e9
    if args.deck_only:
        out = Path(args.deck_only)
        decks = []
        for shorted in (False, True):
            csx, where, stats = ev.launch_build(spec, f_max, shorted=shorted, fine=args.fine)
            d = out / ("short" if shorted else "match")
            d.mkdir(parents=True, exist_ok=True)
            (d / "deck.xml").write_text(csx.xml())
            (d / "where.json").write_text(json.dumps(where, indent=1) + "\n")
            decks.append({"coax_end": d.name, "dir": str(d), **stats})
        print(json.dumps({"script": SCRIPT, "cmd": "launch", "decks": decks, "ports": where["ports"]}, indent=1))
        return 0
    def run(refine):
        return ev.launch_study(spec, f_max, args.f_min, args.points, fine=args.fine, refine=refine,
                               keep=args.keep and f"{args.keep}/refine{refine:g}", timeout=args.timeout)
    res = ev.refined(run, f_max) if args.refine else run(1.0)
    res["quality"] = _s2p_quality(res)
    res.update(script=SCRIPT, cmd="launch", source=args.stackup)
    return _finish_em(res, args, [f"hwde sim_solve launch, openEMS: edge SMA on {args.stackup}, port 1 the line, port 2 the jack face",
                                  "the connector's pin and body are assumed (KU-VV-1)"])

def _convergence_summary(conv: dict) -> str:
    """The convergence table, and the verdict against its tolerances."""
    t = conv["tol"]
    out = [f"mesh convergence: {'ok' if conv['ok'] else 'FAIL'} (limits |dS| {t['ds']}, "
           f"notch {t['notch_pct']} %, against the previous mesh)"]
    for r in conv["steps"]:
        line = f"  refine {r['refine']:g}: {r['cells']} cells, {r['seconds']} s"
        c = r.get("compare")
        if c:
            line += f": |dS| {c['ds']}, notch {c['notch_pct']} %"
            line += "".join(f" [{n['was'] / 1e9:.4f} -> {n['f'] / 1e9:.4f} GHz]"
                            for n in c["notches"] if n["was"] and n["f"])
        out.append(line)
    if not conv["ok"]:
        out.append("  this S has not settled; raise --refine-max, or find what the mesh misses")
    return "\n".join(out)


def _quality(freqs, cols: dict, n: int) -> dict:
    """lib/sparam.check on the solve's own S (#483): only the excited
    columns hold data, so passivity is judged per column and reciprocity
    only once both S_ij and S_ji were run."""
    import numpy as np
    from lib import sparam
    s = np.zeros((len(freqs), n, n), dtype=complex)
    for j, col in cols.items():
        for m, row in enumerate(col):
            s[m, :, j] = row
    q = sparam.check(freqs, s, terms=[(i, j) for j in cols for i in range(n)])
    return json.loads(json.dumps(q, default=float))


def _quasi_static(w, h, er, t):
    from lib import impedance as imp
    return imp.field_microstrip(w, h, max(t, 1e-4), er, mask=None)


def _hammerstad(w, h, er):
    """Hammerstad-Jensen zero-thickness microstrip (accurate to ~0.2%)."""
    u = w / h
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 \
        + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    ee = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    f = 6 + (2 * math.pi - 6) * math.exp(-(30.666 / u) ** 0.7528)
    z_air = 60 * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))
    return z_air / math.sqrt(ee), ee


MS_W, MS_H, MS_ER = 1.5, 0.8, 4.0


def case_openems_microstrip(work: Path) -> dict:
    got = openems_line(work, MS_W, MS_H, MS_ER)
    qs = _quasi_static(MS_W, MS_H, MS_ER, 0.0)
    hj_z, hj_e = _hammerstad(MS_W, MS_H, MS_ER)
    c = _worst("openems_microstrip", "openems", "Z0 (ohm), eps_eff",
               [(got["z0"], hj_z), (got["eps_eff"], hj_e)], 2.0,
               f"Hammerstad-Jensen, {MS_W} mm on {MS_H} mm of er {MS_ER}, 1-2 GHz",
               quasi_static={"z0": qs["z0"], "eps_eff": qs["eps_eff"]},
               rows=got["rows"], cells=got["cells"], seconds=got["seconds"])
    return c


CAV = (40.0, 30.0, 20.0)


def case_palace_cavity(work: Path) -> dict:
    a, b, d = CAV
    ref = em.cavity_modes(a, b, d, 4)
    (work / "box.geo").write_text(em.box_mesh_geo(a, b, d, size=6.0))
    r = solvers.run("gmsh", ["box.geo", "-3", "-o", "box.msh"], cwd=work, timeout=1200)
    if not (work / "box.msh").exists():
        raise solvers.SolverError(f"gmsh: {(r.stdout + r.stderr)[-300:]}")
    (work / "cavity.json").write_text(json.dumps(
        em.palace_eigen_config("box.msh", len(ref), ref[0] * 0.9), indent=1))
    t0 = time.time()
    r = solvers.run("palace", ["cavity.json"], cwd=work, timeout=1800)
    if not (work / "postpro" / "eig.csv").exists():
        raise solvers.SolverError(f"Palace: {(r.stdout + r.stderr)[-400:]}")
    got = em.palace_eigs(work / "postpro")[:len(ref)]
    return _worst("palace_cavity", "palace", "eigenfrequency (GHz)",
                  list(zip(got, ref)), 0.5,
                  f"closed PEC box {a}x{b}x{d} mm: TM110, TE101, TE/TM111 ...",
                  seconds=round(time.time() - t0, 1))


# Neumann eigenvalues of the L of three unit squares, corners (0,0) (1,0) (1,1)
# (-1,1) (-1,-1) (0,-1): Dauge's Maxwell benchmark, domain 2DomA
# (dauge.pages.math.cnrs.fr/benchmax.html), 11 digits claimed. The third and
# fourth are pi^2 exactly.
DAUGE_L = (1.47562182408, 3.53403136678, 9.86960440109, 9.86960440109)
L_SIDE_MM = 50.0


def dauge_l_ghz(side_mm: float = L_SIDE_MM, eps_r: float = 1.0) -> list[float]:
    return [math.sqrt(v) / (side_mm * 1e-3) * em.C0 / (2 * math.pi)
            / math.sqrt(eps_r) * 1e-9 for v in DAUGE_L]


def l_polygon(side_mm: float = L_SIDE_MM):
    from shapely.geometry import Polygon  # noqa: PLC0415
    s = side_mm
    return Polygon([(0, 0), (2 * s, 0), (2 * s, s), (s, s), (s, 2 * s), (0, 2 * s)])


def palace_plane_modes(work: Path, poly, eps_r: float, n: int, f1_ghz: float,
                       size: float, order: int = 2, timeout: int = 1800) -> dict:
    """Palace eigenmodes of one plane cavity: {f_ghz, seconds, size, order}.
    The slab is one mesh cell thick: its modes are uniform in z, so they do not
    depend on the thickness, and a real 0.2 mm gap only spoils the elements."""
    work.mkdir(parents=True, exist_ok=True)
    rings = [list(poly.exterior.coords)[:-1]] + [list(r.coords)[:-1]
                                                 for r in poly.interiors]
    (work / "plane.geo").write_text(em.plane_slab_geo(rings, size, size))
    r = solvers.run("gmsh", ["plane.geo", "-3", "-o", "plane.msh"], cwd=work,
                    timeout=min(timeout, 600))
    if not (work / "plane.msh").exists():
        raise solvers.SolverError(f"gmsh: {(r.stdout + r.stderr)[-300:]}")
    (work / "plane.json").write_text(json.dumps(
        em.palace_plane_config("plane.msh", n + 1, f1_ghz * 0.8, eps_r, order),
        indent=1))
    t0 = time.time()
    r = solvers.run("palace", ["plane.json"], cwd=work, timeout=timeout)
    if not (work / "postpro" / "eig.csv").exists():
        raise solvers.SolverError(f"Palace: {(r.stdout + r.stderr)[-400:]}")
    # The uniform E_z mode sits at 0 and may come back: it is not one of ours.
    got = [f for f in em.palace_eigs(work / "postpro") if f > 0.3 * f1_ghz][:n]
    return {"f_ghz": got, "seconds": round(time.time() - t0, 1),
            "size_mm": size, "order": order}


def case_palace_lshape(work: Path) -> dict:
    ref = dauge_l_ghz()
    coarse = palace_plane_modes(work / "a", l_polygon(), 1.0, len(ref), ref[0], 6.0)
    got = palace_plane_modes(work / "b", l_polygon(), 1.0, len(ref), ref[0], 3.0)
    if len(got["f_ghz"]) < len(ref):
        raise ValueError(f"Palace found {len(got['f_ghz'])} of {len(ref)} modes")
    return _worst("palace_lshape", "palace", "eigenfrequency (GHz)",
                  list(zip(got["f_ghz"], ref)), 2.0,
                  "L-shaped plane cavity, PMC edges: Dauge benchmark 2DomA",
                  seconds=got["seconds"], mesh_coarse_ghz=coarse["f_ghz"],
                  mesh_mm=[coarse["size_mm"], got["size_mm"]])


# ---------------------------------------------------------------- extraction

BAR = (10.0, 1.0, 0.035)


def case_fasthenry_bar(work: Path) -> dict:
    l, w, t = BAR
    (work / "bar.inp").write_text(em.fasthenry_bar(l, w, t, f=1e3, nw=3))
    r = solvers.run("fasthenry", ["bar.inp"], cwd=work, timeout=1200)
    if not (work / "Zc.mat").exists():
        raise solvers.SolverError(f"FastHenry: {(r.stdout + r.stderr)[-300:]}")
    f, z = em.read_zc(work / "Zc.mat")
    L = z.imag / (2 * math.pi * f)
    R_dc = l * 1e-3 / (5.8e7 * w * 1e-3 * t * 1e-3)
    return _worst("fasthenry_bar", "fasthenry", "R (ohm), L (H)",
                  [(z.real, R_dc), (L, em.bar_partial_inductance(l, w, t))], 2.0,
                  f"{l}x{w}x{t} mm Cu bar at 1 kHz: R = l/(sigma w t); "
                  "L = mu0 l/2pi (ln(2l/(w+t)) + 1/2 + 0.2235 (w+t)/l)")


PAIR = (10.0, 0.2, 0.035, 0.2)


def case_fasthenry_pair(work: Path) -> dict:
    l, w, t, gap = PAIR
    (work / "pair.inp").write_text(em.fasthenry_pair(l, w, t, gap, f=1e3))
    r = solvers.run("fasthenry", ["pair.inp"], cwd=work, timeout=1200)
    if not (work / "Zc.mat").exists():
        raise solvers.SolverError(f"FastHenry: {(r.stdout + r.stderr)[-300:]}")
    f, z = em.read_zc_matrix(work / "Zc.mat")
    w_ = 2 * math.pi * f
    return _worst("fasthenry_pair", "fasthenry", "M (H), L (H)",
                  [(z[0][1].imag / w_, em.bar_pair_mutual(l, w, t, gap)),
                   (z[0][0].imag / w_, em.bar_partial_inductance(l, w, t))],
                  5.0, f"two {l}x{w}x{t} mm Cu bars {gap} mm apart at 1 kHz: "
                  "M = Grover's filament mutual at the GMD")


def case_fastercap_cube(work: Path) -> dict:
    a = 1.0
    (work / "cube.txt").write_text(em.fastercap_cube(a, 4))
    r = solvers.run("fastercap", ["-b", "cube.txt", "-a0.001"], cwd=work, timeout=1200)
    got = em.read_fastercap(r.stdout)
    ref = em.CUBE_C * 4 * math.pi * em.EPS0 * a * 1e-3
    return _case("fastercap_cube", "fastercap", "C (F)", got, ref, 1.5,
                 "isolated cube: C = 0.66067813 * 4 pi eps0 a (Hwang & Mascagni 2004)")


# ---------------------------------------------------------------- thermal

def case_thermal_fin(work: Path) -> dict:
    import numpy as np
    from lib import thermalfv as th
    dx, L, h = 0.25e-3, 50e-3, 20.0
    nx = int(round(L / dx)) + 1
    ks = th.K_CU * 35e-6 + th.K_FR4 * 1.6e-3
    fixed = np.full((1, nx), np.nan)
    fixed[0, 0] = 10.0
    T = th.solve_plane(np.full((1, nx), ks), h, np.zeros((1, nx)), dx, fixed=fixed)
    # the base cell's centre is x=0 and the last cell ends half a cell past
    # its centre, so the fin is (nx - 1/2) dx long; the tip cell sits dx/2 in
    exact = math.cosh(math.sqrt(h / ks) * dx / 2) / math.cosh(math.sqrt(h / ks) * (nx - 0.5) * dx)
    return _case("thermal_fin", "thermalfv", "theta(tip)/theta(base)",
                 float(T[0, -1] / 10.0), exact, 0.5,
                 "1D fin, adiabatic tip: theta(x)/theta0 = cosh(m(L-x))/cosh(mL)")


def case_thermal_point(work: Path) -> dict:
    import numpy as np
    from lib import thermalfv as th
    dx, n, P, h = 0.5e-3, 401, 1.0, 20.0
    ks = th.K_CU * 35e-6 + th.K_FR4 * 1.6e-3
    q = np.zeros((n, n))
    c = n // 2
    q[c, c] = P
    T = th.solve_plane(np.full((n, n), ks), h, q, dx)
    pairs = [(float(T[c, c + k]), th.point_source_theta(P, k * dx, ks, h)) for k in (6, 10, 20)]
    return _worst("thermal_point", "thermalfv", "theta at r = 3, 5, 10 mm (K)",
                  pairs, 1.0, "1 W on a 1 oz + 1.6 mm FR4 plate, h 20: P/(2 pi kt) K0(mr)")


def case_electrothermal(work: Path) -> dict:
    import numpy as np
    from lib import thermalfv as th
    dx, W, Ls, h = 0.2e-3, 2e-3, 40e-3, 15.0
    ny, nx = int(round(W / dx)), int(round(Ls / dx))
    cu = np.ones((ny, nx), bool)
    R0 = th.RHO_CU * (nx - 1) * dx / (35e-6 * W)
    V = 5.0 * R0                     # 5 A cold
    v = np.full((ny, nx), np.nan)
    v[:, 0], v[:, -1] = V, 0.0
    ks = th.K_CU * 35e-6 + th.K_FR4 * 1.6e-3
    r = th.joule(cu, 35e-6, v, np.full((ny, nx), ks), h, dx, t_amb=20.0, t0=20.0)
    rise = float(r["T"].mean() - 20.0)
    exact = th.strip_selfheat_v(V, R0, h * W * nx * dx)
    return _case("electrothermal", "thermalfv", "mean rise (K)", rise, exact, 1.0,
                 "2x40 mm 1 oz strip held at 5 A-cold volts, h 15: "
                 "hA theta = V^2/(R0(1 + alpha theta))",
                 iterations=r["iterations"], current_a=r["current"])


CASES = {
    "circuit_ngspice": ("ngspice", case_circuit_ngspice),
    "circuit_xyce": ("xyce", case_circuit_xyce),
    "circuit_xspice": ("ngspice", case_circuit_xspice),
    "circuit_osdi": ("openvaf", case_circuit_osdi),
    "circuit_xspice_kicad": (None, case_circuit_xspice_kicad),
    "openems_microstrip": ("openems", case_openems_microstrip),
    "palace_cavity": ("palace", case_palace_cavity),
    "palace_lshape": ("palace", case_palace_lshape),
    "fasthenry_bar": ("fasthenry", case_fasthenry_bar),
    "fasthenry_pair": ("fasthenry", case_fasthenry_pair),
    "fastercap_cube": ("fastercap", case_fastercap_cube),
    "thermal_fin": (None, case_thermal_fin),
    "thermal_point": (None, case_thermal_point),
    "electrothermal": (None, case_electrothermal),
}
NEEDS = {"palace_cavity": ("gmsh",), "palace_lshape": ("gmsh",), "circuit_osdi": ("ngspice",)}


def validate(only=None, strict=False) -> dict:
    root = solvers.toolchain_root()
    out = []
    for name, (tool, fn) in CASES.items():
        if only and name not in only:
            continue
        missing = [t for t in (tool, *NEEDS.get(name, ())) if t and solvers.tool_path(t, root) is None]
        if missing:
            out.append({"name": name, "solver": tool, "status": "missing",
                        "detail": f"{', '.join(missing)} not found (no IIC-OSIC-TOOLS tree, "
                                  "or set HWDE_EDA_TOOLCHAIN)"})
            continue
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix=f"hwde-{name}-") as d:
            try:
                c = fn(Path(d))
            except (solvers.SolverError, ValueError, OSError) as e:
                c = {"name": name, "solver": tool, "status": "error", "detail": str(e)}
        c.setdefault("seconds", round(time.time() - t0, 1))
        out.append(c)
    bad = [c for c in out if c["status"] in ("fail", "error") or (strict and c["status"] == "missing")]
    return {"script": SCRIPT, "toolchain": str(root) if root else None,
            "cases": out, "ok": not bad}


def _print_validate(res: dict) -> None:
    print(f"toolchain: {res['toolchain'] or '(none)'}")
    for c in res["cases"]:
        if c["status"] in ("pass", "fail"):
            print(f"  {c['status']:5} {c['name']:20} {c['quantity']}: {c['measured']:.6g} vs "
                  f"{c['expected']:.6g} ({c['err_pct']:+.3f}%, tol {c['tol_pct']}%) "
                  f"[{c['seconds']} s]")
        else:
            print(f"  {c['status']:5} {c['name']:20} {c.get('detail', '')}")
    print("ok" if res["ok"] else "FAILED")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hwde sim_solve", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--json", action="store_true")
    v = sub.add_parser("validate")
    v.add_argument("--only", default="")
    v.add_argument("--json", action="store_true")
    v.add_argument("--out")
    v.add_argument("--strict", action="store_true")
    ln = sub.add_parser("line")
    ln.add_argument("--w", type=float, required=True)
    ln.add_argument("--h", type=float, required=True)
    ln.add_argument("--er", type=float, required=True)
    ln.add_argument("--t", type=float, default=0.0)
    ln.add_argument("--f-max", type=float, default=4e9)
    ln.add_argument("--z-target", type=float)
    ln.add_argument("--json", action="store_true")
    pl = sub.add_parser("planar")
    pl.add_argument("--geom", required=True)
    pl.add_argument("--excite", default="all")
    pl.add_argument("--f-max", type=float, default=6e9)
    pl.add_argument("--f-min", type=float)
    pl.add_argument("--points", type=int, default=201)
    pl.add_argument("--fine", type=float)
    pl.add_argument("--out")
    pl.add_argument("--touchstone")
    pl.add_argument("--keep")
    pl.add_argument("--json", action="store_true")
    _loss_args(pl, ("line", "none"))
    pg = sub.add_parser("planar-geom")
    pg.add_argument("--pcb", required=True)
    pg.add_argument("--region", required=True)
    pg.add_argument("--port", action="append", required=True)
    pg.add_argument("--layer", default="F.Cu")
    pg.add_argument("--h", type=float)
    pg.add_argument("--er", type=float)
    pg.add_argument("--tand", type=float)
    pg.add_argument("--out")
    bd = sub.add_parser("board")
    bd.add_argument("--pcb", required=True)
    bd.add_argument("--region", required=True)
    bd.add_argument("--port", action="append", required=True)
    bd.add_argument("--part", action="append", default=[])
    bd.add_argument("--f-max", type=float, default=6e9)
    bd.add_argument("--f-min", type=float)
    bd.add_argument("--points", type=int, default=201)
    bd.add_argument("--symmetric", action="store_true")
    bd.add_argument("--pair", action="append", default=[], metavar="I,J",
                    help="ports I and J (0-based, in --port order) are a coupled pair's two feeds: "
                         "read them as even and odd modes")
    bd.add_argument("--fine", type=float)
    bd.add_argument("--refine", type=float, default=1.0)
    bd.add_argument("--refine-max", type=float)
    bd.add_argument("--no-converge", action="store_true")
    bd.add_argument("--touchstone")
    bd.add_argument("--out")
    bd.add_argument("--steps-max", type=int, help="time steps a run may grow to while it still rings "
                    "(default 200000)")
    bd.add_argument("--keep")
    bd.add_argument("--deck-only")
    bd.add_argument("--join", action="append", default=[], metavar="NETA,NETB",
                    help="these two nets touch on purpose; any other net touching a port's net is refused")
    bd.add_argument("--cross-check", choices=["palace"],
                    help="solve it by a second solver too; exit 1 when they disagree")
    bd.add_argument("--cross-refine", type=float, default=1.5)
    bd.add_argument("--cross-order", type=int, default=3)
    bd.add_argument("--cross-np", type=int, default=4)
    bd.add_argument("--cross-timeout", type=float, default=3600)
    bd.add_argument("--json", action="store_true")
    _loss_args(bd, ("line", "deck", "none"))
    vi = sub.add_parser("via")
    vi.add_argument("--pcb")
    vi.add_argument("--via")
    vi.add_argument("--radius", type=float, default=6.0, help="region half-size, mm: 3 mm kept only two of a coupon via's returns and read 4x the loss")
    vi.add_argument("--stackup")
    vi.add_argument("--in-layer", default="F.Cu")
    vi.add_argument("--out-layer", default="B.Cu")
    vi.add_argument("--w-in", type=float)
    vi.add_argument("--w-out", type=float)
    vi.add_argument("--drill", type=float, default=0.3)
    vi.add_argument("--pad", type=float, default=0.6)
    vi.add_argument("--antipad", type=float, default=1.0)
    vi.add_argument("--returns", type=int, default=4)
    vi.add_argument("--return-r", type=float, default=1.0)
    vi.add_argument("--blind", action="store_true", help="stop the barrel at the out layer: no stub")
    lc = sub.add_parser("launch")
    lc.add_argument("--stackup", required=True)
    lc.add_argument("--w", type=float, required=True)
    lc.add_argument("--pad-w", type=float, required=True)
    lc.add_argument("--pad-l", type=float, required=True)
    lc.add_argument("--pad-in", type=float, required=True)
    lc.add_argument("--gap", type=float, required=True)
    lc.add_argument("--antipad", type=float, required=True)
    lc.add_argument("--gnd-y", type=float, required=True)
    lc.add_argument("--cut-in2", action="store_true")
    lc.add_argument("--run", type=float, default=7.0)
    for q in (vi, lc):
        q.add_argument("--f-max", type=float, default=None)
        q.add_argument("--f-min", type=float)
        q.add_argument("--points", type=int, default=201)
        q.add_argument("--fine", type=float)
        q.add_argument("--knee-ghz", type=float)
        q.add_argument("--refine", action="store_true")
        q.add_argument("--touchstone")
        q.add_argument("--out")
        q.add_argument("--keep")
        q.add_argument("--deck-only")
        q.add_argument("--timeout", type=float, default=7200)
        q.add_argument("--json", action="store_true")
    an = sub.add_parser("antenna", help="a board's PCB antenna: S11, Zin, gain pattern, efficiency (#481)")
    an.add_argument("--pcb", required=True)
    an.add_argument("--feed", required=True, help="X,Y[,LAYER[,REF]] between layers, "
                    "or X,Y,X2,Y2[,LAYER[,W]] across a gap")
    an.add_argument("--band", required=True, help="F_LO,F_HI in Hz: where the answer is read")
    an.add_argument("--region", help="X0,Y0,X1,Y1: the antenna's own copper; ground nets stay whole")
    an.add_argument("--ground", default="GND", help="ground nets, comma-separated")
    an.add_argument("--outline", help="X0,Y0,X1,Y1: stop the board here (one coupon of a panel)")
    an.add_argument("--deck-only", help="write the deck here and stop")
    an.add_argument("--cut", action="append", default=[],
                    help="X0,Y0,X1,Y1[,LAYER]: drop non-ground copper here (what lies behind the feed)")
    an.add_argument("--short", action="append", default=[],
                    help="X0,Y0,X1,Y1,LAYER: add copper here (a 0 ohm part, a net tie's join)")
    an.add_argument("--fine", type=float, help="the cell over the antenna's copper, mm")
    an.add_argument("--air", type=float, help="air gap to the NF2FF box, mm (default lambda/4)")
    an.add_argument("--loss", action="store_true", help="copper and dielectric loss at the band's centre")
    an.add_argument("--tand", type=float, help="loss tangent over the stackup's")
    an.add_argument("--converge", action="store_true", help="also solve on a finer mesh and say what moved")
    an.add_argument("--min-efficiency", type=float)
    an.add_argument("--max-cells", type=int, default=8_000_000)
    an.add_argument("--threads", type=int, default=4, help="openEMS threads (it would take every core)")
    an.add_argument("--out", default=".", help="directory: result.json, antenna.s1p, pattern.csv, pattern.png")
    an.add_argument("--keep", help="keep the runs here")
    an.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "antenna":
        from lib import emantenna as ea
        band = tuple(float(v) for v in args.band.split(","))
        region = [float(v) for v in args.region.split(",")] if args.region else None

        def box_arg(t):
            f = t.split(",")
            return [float(v) for v in f[:4]] + f[4:]
        outline = [float(v) for v in args.outline.split(",")] if args.outline else None
        geo = ea.board_geo(args.pcb, region, tuple(args.ground.split(",")),
                           [box_arg(t) for t in args.cut], [box_arg(t) for t in args.short], outline)
        loss = ea.Loss(tand=args.tand) if args.loss else None
        if args.deck_only:
            f0 = sum(band) / 2
            csx, where = ea.deck(geo, args.feed, f0, f0 / 2, [f0], fine=args.fine, air=args.air, loss=loss,
                                 max_cells=args.max_cells)
            d = Path(args.deck_only)
            d.mkdir(parents=True, exist_ok=True)
            (d / "deck.xml").write_text(csx.xml())
            (d / "where.json").write_text(json.dumps(where, indent=1) + "\n")
            print(f"{where['cells']} cells {where['mesh']}, fine {where['fine']}, min cell {where['min_cell']} -> {d}")
            return 0
        kw = {"air": args.air, "loss": loss, "max_cells": args.max_cells, "threads": args.threads}
        if args.converge:
            res = ea.converge(geo, args.feed, band, fine=args.fine, keep=args.keep, **kw)
        else:
            res = ea.study(geo, args.feed, band, fine=args.fine, keep=args.keep, **kw)
        found = ea.findings(res, band, args.min_efficiency)
        res["findings"] = found
        rep = ea.write_outputs(res, Path(args.out), Path(args.pcb).stem)
        if args.json:
            print(json.dumps(rep, indent=1))
        else:
            ft, far = rep["features"], rep["at_band"]
            print(f"{rep['where']['cells']} cells {rep['where']['mesh']}, fine {rep['where']['fine']} mm, "
                  f"{rep['steps']} steps, {rep['seconds']} s")
            print(f"resonance {ft['f_res'] / 1e9:.4f} GHz, S11 {ft['s11_db']} dB, Z {ft['z_res']} ohm, "
                  f"-10 dB {ft['bw_10db']}")
            print(f"at {far['f'] / 1e9:.4f} GHz: D {far['dmax_dbi']} dBi, efficiency {far['efficiency']}, "
                  f"gain {far['gain_dbi']} dBi, realized {far['realized_gain_dbi']} dBi"
                  + ("" if loss else " (lossless deck: efficiency is a check on the NF2FF, not a prediction)"))
            if rep.get("convergence"):
                print(f"mesh study: {rep['convergence']['moved']} -> "
                      f"{'converged' if rep['convergence']['converged'] else 'NOT converged'}")
            else:
                print("mesh study: not run (--converge)")
            for f_ in found:
                print(f"  {f_['kind']}: {f_['message']}")
        return 1 if found else 0

    if args.cmd == "board":
        parts = {}
        for s_ in args.part:
            ref, _, ohm = s_.partition("=")
            parts[ref] = float(ohm)
        res = board_study(args.pcb, [float(v) for v in args.region.split(",")], args.port, parts,
                          args.f_max, args.f_min, args.points, args.symmetric, args.fine,
                          args.keep, args.deck_only, args.refine, args.refine_max,
                          not args.no_converge, args.loss, args.foil, args.roughness,
                          _lengths(args.loss_length), args.cross_check, args.cross_refine,
                          args.cross_order, args.cross_np, args.cross_timeout,
                          [tuple(int(v) for v in s_.split(",")) for s_ in args.pair], args.steps_max,
                          [_net_pair(s_) for s_ in args.join])
        ts = res.pop("_touchstone", None)
        if args.touchstone and ts:
            Path(args.touchstone).write_text(ts)
        if args.out:
            Path(args.out).write_text(json.dumps(res, indent=1) + "\n")
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            for p in res["ports"]:
                print(f"port {p['x']},{p['y']},{p['dir']}: {p['layer']} over {p['ref']} "
                      f"(h {p['h']}, er {p['er']}), net {p['net']}, w {p['w']}")
            _print_as_built(res["as_built"], sys.stdout)
            if res.get("loose"):
                from lib import emboard as eb
                print("no port reads these strips beside the feeds, and power on them is not counted: "
                      + eb.loose_text(res["loose"]))
            for d in res.get("decks", []):
                print(f"deck port{d['excite']}: {d['cells']} cells {d['mesh']} -> {d['dir']}")
            for w_ in res.get("loss", {}).get("warnings", []):
                print(f"loss warning: {w_}")
            for r_ in res.get("runs", []):
                skip = set(r_.get("z_feed_unused", ()))
                zf = ["pair" if k in skip else z for k, z in enumerate(r_["z_feed"])]
                print(f"run port{r_['excite']}: {r_['cells']} cells, {r_['seconds']} s, "
                      f"feed Z {zf} ohm")
                for pr in r_.get("pairs", []):
                    print(f"  pair {pr['ports']}: Zeven {pr['z_even']} / Zodd {pr['z_odd']} ohm, "
                          f"eps_eff {pr['eps_eff_even']} / {pr['eps_eff_odd']}")
            for name, ft in res.get("features", {}).items():
                print(f"  {name}: {ft}")
        q = res.get("quality")
        if q is None:   # --deck-only
            print(res["note"], file=sys.stderr)
            return 0
        from lib import sparam
        if not args.json or not q["ok"]:
            print(sparam.summary({**q, "file": args.touchstone or "board"}),
                  file=sys.stdout if q["ok"] else sys.stderr)
        why = (res.get("reciprocity") or {}).get("message")
        if why:
            print(why, file=sys.stderr)
        cc = res.get("cross_check")
        if cc and not args.json:
            print(f"cross-check {' against '.join(cc['solvers'])}: {'AGREE' if cc['ok'] else 'DISAGREE'} "
                  f"(limits: rms |dS| {cc['limits']['rms_ds']}, S21-type notch {cc['limits']['notch_pct']}%, "
                  f"feed Z {cc['limits'].get('z_pct', '-')}%; "
                  f"Palace refine {cc['setting']['refine']:g} order {cc['setting']['order']}; lossless S; "
                  f"Palace's own sparam check {'ok' if cc['palace']['quality_ok'] else 'FAILS'})")
            ghz = lambda hit: f"{hit['f'] / 1e9:.4f}" if hit else "none in band"  # noqa: E731
            if cc.get("z_feed"):
                z = cc["z_feed"]
                print(f"  feed Z mid band: {z[cc['solvers'][0]]} / {z[cc['solvers'][1]]} ohm, {z['gap_pct']}% apart")
            for name, t in cc["terms"].items():
                nt, dp = t.get("notch"), t.get("dip")
                a, b = cc["solvers"]
                extra = (f", notch {ghz(nt.get(a))} / {ghz(nt.get(b))} GHz" if nt else
                         f", dip {ghz(dp.get(a))} / {ghz(dp.get(b))} GHz (not judged)" if dp else "")
                print(f"  {name}: rms |dS| {t.get('rms_ds_off_notch', t['rms_ds'])}, worst {t['max_ds']}{extra}")
        for why in (cc or {}).get("disagree", []):
            print(f"cross-check: {why}", file=sys.stderr)
        ok = _rang_down(res["runs"]) and q["ok"] and (not cc or cc["ok"])
        conv = res.get("convergence")
        if conv is None:
            print("mesh convergence: not run (--no-converge): this S has not been shown to "
                  "settle under refinement", file=sys.stderr)
            return 0 if ok else 1
        if not args.json or not conv["ok"]:
            print(_convergence_summary(conv), file=sys.stdout if conv["ok"] else sys.stderr)
        return 0 if ok and conv["ok"] else 1

    if args.cmd == "via":
        return _via_cmd(args, ap)
    if args.cmd == "launch":
        return _launch_cmd(args)

    if args.cmd == "planar":
        geo = json.loads(Path(args.geom).read_text())
        excites = (list(range(len(geo["ports"]))) if args.excite == "all"
                   else [int(k) for k in args.excite.split(",")])
        res = planar(geo, excites, args.f_max,
                     args.f_min, args.points, args.fine, args.keep, args.loss, args.foil,
                     args.roughness, _lengths(args.loss_length))
        if args.touchstone:
            Path(args.touchstone).write_text(res.pop("_touchstone"))
        else:
            res.pop("_touchstone")
        if args.out:
            Path(args.out).write_text(json.dumps(res, indent=1) + "\n")
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            for run in res["runs"]:
                print(f"port {run['excite']}: {run['cells']} cells, {run['seconds']} s")
            for name, ft in res["features"].items():
                print(f"  {name}: {ft}")
        from lib import sparam
        q = res["quality"]
        if not args.json or not q["ok"]:
            print(sparam.summary({**q, "file": args.touchstone or "planar"}),
                  file=sys.stdout if q["ok"] else sys.stderr)
        return 0 if _rang_down(res["runs"]) and q["ok"] else 1

    if args.cmd == "planar-geom":
        geo = planar_geom(args.pcb, [float(v) for v in args.region.split(",")],
                          [_port_arg(p) for p in args.port], args.layer,
                          args.h, args.er, args.tand)
        txt = json.dumps(geo, indent=1) + "\n"
        if args.out:
            Path(args.out).write_text(txt)
        else:
            print(txt)
        return 0

    if args.cmd == "probe":
        res = solvers.probe()
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            print(f"toolchain: {res['toolchain'] or '(none: set HWDE_EDA_TOOLCHAIN)'}")
            for k, t in res["tools"].items():
                print(f"  {k:10} {t['version'] or 'missing':28} {t['kind']}")
            for k, prog in res["fronts"].items():
                print(f"front: {k} runs through {prog}")
        return 0 if res["toolchain"] else 1

    if args.cmd == "validate":
        only = {s.strip() for s in args.only.split(",") if s.strip()} or None
        unknown = (only or set()) - set(CASES)
        if unknown:
            ap.error(f"unknown case(s): {', '.join(sorted(unknown))}; have {', '.join(CASES)}")
        res = validate(only, args.strict)
        if args.out:
            Path(args.out).write_text(json.dumps(res, indent=1) + "\n")
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            _print_validate(res)
        return 0 if res["ok"] else 1

    # line
    with tempfile.TemporaryDirectory(prefix="hwde-line-") as d:
        got = openems_line(Path(d), args.w, args.h, args.er, args.t, args.f_max)
    qs = _quasi_static(args.w, args.h, args.er, args.t)
    diff = (got["z0"] - qs["z0"]) / qs["z0"] * 100
    res = {"script": SCRIPT, "geometry": {"w": args.w, "h": args.h, "er": args.er, "t": args.t},
           "full_wave": got, "quasi_static": qs, "z0_diff_pct": round(diff, 3),
           "agree": abs(diff) <= 3.0}
    if args.z_target:
        res["z0_target"] = args.z_target
        res["z0_err_pct"] = round((got["z0"] - args.z_target) / args.z_target * 100, 3)
    if args.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"openEMS: Z0 {got['z0']:.2f} ohm, eps_eff {got['eps_eff']:.3f} "
              f"({got['cells']} cells, {got['seconds']} s)")
        for r_ in got["rows"]:
            print(f"   {r_['f'] / 1e9:5.2f} GHz  Z0 {r_['z0']:.2f}  eps_eff {r_['eps_eff']:.3f}")
        print(f"quasi-static: Z0 {qs['z0']:.2f} ohm, eps_eff {qs['eps_eff']:.3f}; "
              f"full-wave is {diff:+.2f}% ({'agree' if res['agree'] else 'DISAGREE'})")
        if args.z_target:
            print(f"target {args.z_target} ohm: {res['z0_err_pct']:+.2f}%")
    return 0 if res["agree"] else 1


if __name__ == "__main__":
    sys.exit(main())
