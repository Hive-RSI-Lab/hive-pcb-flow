#!/usr/bin/env python
"""eng_calc.py - the reviewer's hand calculations, deterministic and logged.

Each subcommand is one formula from lib/engcalc.py (the same code
sim_board.py uses on a whole board), so a written margin in a review or
design doc cites a command anyone can re-run. Values take schematic
notation (4k7, 2.2u, 100n, 1M). Output is one JSON object.

  divider   --vin 21 --rtop 100k --rbot 10k
  fb        --vref 0.6 --rtop 150k --rbot 33k [--rtol 1%] [--vref-tol 2%]
  rc        --r 10k --c 1u [--fraction 0.7]          corner, tau, t to fraction
  led       --vsupply 3.3 --r 1k [--vf 2.0 | --color red]
  i2c       --vdd 3.3 --rp 2.2k --cb 50p [--khz 400]
  crystal   --c1 18p --c2 18p [--stray 4p]           load capacitance
            (capacitances here and i2c --cb: a bare number is pF)
  ldo       --vin 5 --vout 3.3 --iout 0.3 --theta 180 [--ta 40] [--iq 50u]
  holdup    --c 470u --vstart 20 --vmin 12 (--iload 0.5 | --pload 10)
            (a switching converter: --pload, its input power in W; a linear
            regulator: --iload)
  rpower    --r 100 --v 3.3 [--footprint R_0603_1608Metric]
  cascade   --stage LNA:15:1.2[:oip3] --stage mixer:-7:7:15 ...
            [--bw 10M --snr 10]                      Friis NF/gain/IIP3
            (a passive loss of L dB is --stage name:-L:L)
  rxsens    --nf 4 --bw 1M [--snr 10] [--t 290]      kTB + NF floor
  detector  --bw 1M (--responsivity 5000 --rv 5k | --is 3u [--n 1.05]
            [--ib 0]) [--en 4n] [--rl 100k] [--t 300] square-law NEP/TSS
  pll       --icp 5m --kvco 100M --n 2400 (--fc 100k --pm 50 |
            --r 1k --cser 10n --cshunt 1n) [--fref 10M]
                                                     loop filter, fc, PM
  lmatch    --z 200-j100 --z0 100 --f 500M           L-sections (Pozar
            5.1); pi/T, real parts, MC: hwde rf_synth match
  line      --f 24G (--eeff 3.3 | --er 4.4 [--w 0.3 --h 0.2 [--t 0.035]
            [--bare]]) [--length 12.5]               wavelength, phase
  copper    --power 0.6 [--dt 40] [--layers 2|4] [--area 300]
            [--bottom 300] [--vias 9 --fp 6.3 [--drill 0.3]
            [--board 1.6]]                           heatsink copper by
            check_thermal's own model: the area a rise needs, or the
            theta and rise of an area. 2 layers: --area is the top pour
            on the part's pads, --bottom the back pour (with --vias and
            no --bottom, assumed equal), --fp the pad hull the back pour
            must cover for the vias to count; 4+ layers: --area sums the
            layers, credited with >= 4 vias near the part
  trace     --current 3 [--dt 10] [--oz 1 | --cu 0.035]
                                                     min width by
            check_current's own IPC-2152 table (inner layers: --cu from
            the stackup), and the vias a layer change needs
  (copper and trace call the P8 checks' functions, so the figure here
  is the one the check will judge a copper-model part by in still air.
  A rating, theta_ja_c_w, top slug or heatsink entry replaces the copper
  model, airflow scales theta down, and tj_max_c sets dt to tj_max less
  the air temperature)

The generic modes run any calc in eng/calcs (the domain-neutral core;
`list` shows them with their parameters, parent law and source):

  list                                               every calc, JSON
  calc NAME k=v ...    e.g. calc buck vin_max=28 vout=3.3 iout=3 fsw=570k
  json                 stdin {"calc": NAME, "args": {...}} -> result JSON
  ledger fill FILE     rerun a design ledger (design/calcs.yaml) and write
                       each entry's result and margins back into it
                       (it rewrites the file: YAML comments are lost,
                       so notes go in req, why and reason)
  ledger check FILE    rerun it alone (no design values; check_calcs.py
                       compares it with the schematic)

Exit 0 with the result; 2 with {"status": "error"} on bad input.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import engcalc  # noqa: E402,I001  (puts the repo root on sys.path)
from eng import calcs as eng_calcs  # noqa: E402
from eng import ledger as eng_ledger  # noqa: E402

GENERIC = ("list", "calc", "json", "ledger")


def generic(argv: list[str]) -> int:
    """list / calc / json / ledger over the eng/calcs registry."""
    mode, rest = argv[0], argv[1:]
    try:
        if mode == "list":
            out = {"calcs": eng_calcs.describe()}
        elif mode == "json":
            print(eng_calcs.run_json(sys.stdin.read()))
            return 0
        elif mode == "calc":
            if not rest:
                raise ValueError("calc NAME k=v ...")
            args = {}
            for kv in rest[1:]:
                k, sep, v = kv.partition("=")
                if not sep:
                    raise ValueError(f"not k=v: {kv!r}")
                args[k.strip()] = v.strip()
            out = {"calc": rest[0], "args": args,
                   "result": eng_calcs.run(rest[0], args)}
        else:
            if len(rest) != 2 or rest[0] not in ("fill", "check"):
                raise ValueError("ledger fill|check FILE")
            led = eng_ledger.load(rest[1])
            if rest[0] == "fill":
                eng_ledger.dump(eng_ledger.fill(led), rest[1])
            out = eng_ledger.check(eng_ledger.load(rest[1]))
            out["status"] = "fail" if out["summary"]["errors"] else "pass"
            print(json.dumps(dict(out, script="eng_calc", ledger=rest[1]),
                             indent=1))
            return 1 if out["summary"]["errors"] else 0
    except (KeyError, TypeError, ValueError, ZeroDivisionError,
            OSError) as exc:
        print(json.dumps({"script": "eng_calc", "status": "error",
                          "error": str(exc)}))
        return 2
    print(json.dumps(dict(out, script="eng_calc", status="pass"), indent=1))
    return 0


def num(text: str) -> float:
    """'4k7', '2.2u', '18p', '1%', '20V', '0.5A', '3.3' -> a float."""
    s = str(text).strip()
    if s.endswith("%"):
        return float(s[:-1]) / 100.0
    try:
        return float(s)  # a plain number, even one shaped like "1206"
    except ValueError:
        pass
    for cand in (s, s[:-1] if s[-1:] in "VAWs" else None):
        v = engcalc.parse_value(cand) if cand else None
        if v is not None:
            return v
    raise argparse.ArgumentTypeError(f"not a value: {text!r}")


def pf(text: str) -> float:
    """A small capacitance in farads: '18p', '18pF' or a bare '18' (pF, as
    load and bus capacitances are written; 18 F is never meant). A bare
    number under 1e-6 is already farads ('18e-12')."""
    s = str(text).strip()
    try:
        v = float(s)
        return v if abs(v) < 1e-6 else v * 1e-12
    except ValueError:
        pass
    v = engcalc.parse_value(s)
    if v is None:
        raise argparse.ArgumentTypeError(f"not a capacitance: {text!r}")
    return v


def copper(a) -> dict:
    """Heatsink copper by check_thermal.check_part's own copper model (a
    part with no rating, datasheet theta, top slug or heatsink, in still
    air): with --area, the theta and rise that copper gives; without, the
    smallest area that holds the rise to --dt, or how far short the
    check's A_SAT cap leaves it and what the check then asks.

    2 layers: --area is the top pour connected to the part's pads and
    --bottom the back pour, both within REACH_MM of the part. The area term
    reads both together (the check sums the net's copper on every layer
    within reach); the via network credits the back pour only through
    --vias and only when it is at least the pad hull --fp. 4+ layers:
    --area is the net's copper summed over the layers within reach, which
    the check credits only with VIA_CREDIT_MIN vias near the part (short of
    that, the same area must sit on the part's own layer)."""
    import check_thermal as ct
    if a.power <= 0 or a.dt <= 0:
        raise ValueError("copper needs --power and --dt above 0")
    for name in ("area", "bottom", "fp", "vias"):
        v = getattr(a, name)
        if v is not None and v < 0:
            raise ValueError(f"copper --{name} can't be negative")
    if a.drill <= 0 or a.board <= 0:
        raise ValueError("copper needs --drill and --board above 0")
    if a.layers < 1:
        raise ValueError("copper needs --layers of 1 or more")
    ml = a.layers >= 4
    two = a.layers == 2
    if a.vias is not None and not ml and not two:
        raise ValueError("the check credits vias only on 2 or 4+ layers")
    if two and a.vias and a.fp is None:
        raise ValueError("copper --vias needs --fp, the part's pad hull in "
                         "mm2: the check drops the via path when the back "
                         "pour is smaller than it")
    budget = a.dt / a.power                     # the theta the rise allows
    model = ct.MODEL_ML if ml else ct.MODEL_2L
    sat = ct.A_SAT_MM2
    floor = ct.theta_ja(sat, ml)
    res = {"model": {"theta0_cw": model[0], "theta_floor_cw": model[1],
                     "tau_mm2": model[2], "a_sat_mm2": sat,
                     "reach_mm": ct.REACH_MM, "multilayer": ml},
           "theta_budget_cw": budget}
    vias = int(a.vias or 0)
    r_v = (ct.via_array_r_cw([a.drill] * vias, a.board) if two and vias
           else math.inf)
    fp = a.fp or 0.0

    def bottom(top):
        """The back pour: --bottom, else (with vias) assumed equal to top."""
        if a.bottom is not None:
            return a.bottom
        return top if two and vias else 0.0

    def theta_at(top):
        bot = bottom(top) if two else 0.0
        th = ct.theta_ja(min(sat, top + bot), ml)
        if two and vias:
            th = min(th, ct.theta_2l_network(min(top, sat), min(bot, sat),
                                             r_v, min_bot=fp))
        return th

    if two and vias and a.bottom is None:
        res["bottom_mm2_assumed"] = "equal to the top pour"
    # under the copper floor the check also warns unless the part has its
    # via array (fp / pitch^2, 4..VIA_BENEFIT_CAP), whatever the network says
    if budget < floor:
        res["vias_check_asks"] = min(ct.VIA_BENEFIT_CAP, max(
            4, math.ceil(fp / ct.VIA_PITCH_MM ** 2)))
        if a.fp is None:
            res["vias_check_asks_note"] = "4 assumed; give --fp for the count"
        if vias < res["vias_check_asks"]:
            res["via_warning"] = (
                f"under the copper floor ({floor:.0f} C/W) the check warns "
                f"below {res['vias_check_asks']} thermal vias near the part")
    if ml:
        res["planes_credit_vias"] = ct.VIA_CREDIT_MIN
        res["planes_note"] = (
            f"the area counts the net's planes only with "
            f">= {ct.VIA_CREDIT_MIN} vias to them near the part; with fewer "
            "the same area must be on the part's own layer, connected to "
            "its pads, or the check can't judge it")

    if a.area is not None:
        th = theta_at(a.area)
        res.update(area_mm2=a.area, theta_cw=th, rise_c=a.power * th,
                   meets_dt=a.power * th <= a.dt + 1e-9,
                   counted_mm2=min(a.area, sat))
        if two:
            res["bottom_mm2"] = bottom(a.area)
            if vias and bottom(a.area) < fp:
                res["note"] = ("the back pour is smaller than the pad hull "
                               "(--fp), so the check drops the via path")
        if a.area > sat:
            res["note"] = (f"the check counts copper only up to {sat:g} mm2 "
                           f"within {ct.REACH_MM:.1f} mm of the part")
        return res
    th_sat = theta_at(sat)
    if th_sat > budget:
        res.update(area_mm2=None, theta_at_sat_cw=th_sat,
                   rise_at_sat_c=a.power * th_sat, meets_dt=False)
        if ml:
            res["note"] = (
                "the check already credits the planes and has no via lever "
                "past that: cut the loss, give the part its datasheet "
                "theta_ja_c_w, or add a heatsink or forced air")
            return res
        if not two:
            res["note"] = ("one layer can't hold this rise: go to 2 layers "
                           "with a via array, cut the loss, or add a heatsink")
            return res
        drill = max(ct.BEST_VIA_DRILL_MM, a.drill)
        best = ct.theta_2l_network(sat, sat, ct.via_array_r_cw(
            [drill] * ct.VIA_BENEFIT_CAP, a.board))
        res.update(theta_best_2l_cw=best, rise_best_2l_c=a.power * best,
                   best_drill_mm=drill)
        need = next((n for n in range(1, ct.VIA_BENEFIT_CAP + 1)
                     if ct.theta_2l_network(sat, sat, ct.via_array_r_cw(
                         [a.drill] * n, a.board), min_bot=fp) <= budget),
                    None)
        res["vias_needed_at_sat"] = need
        res["vias_needed_assumes"] = (
            f"{sat:g} mm2 connected on both sides within "
            f"{ct.REACH_MM:.1f} mm of the part")
        res["note"] = (
            "even the best 2-layer case misses: cut the loss, add a "
            "heatsink, or go to 4 layers" if need is None else
            "no copper area alone holds this rise: add the via array "
            "(vias_needed_at_sat, at least vias_check_asks) into a back "
            "pour, or go to 4 layers")
        return res
    lo, hi = 0.0, sat
    if theta_at(0.0) <= budget:
        hi = 0.0
    for _ in range(60):
        if hi - lo < 0.01:
            break
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if theta_at(mid) <= budget else (mid, hi)
    res.update(area_mm2=hi, theta_cw=theta_at(hi),
               rise_c=a.power * theta_at(hi), meets_dt=True)
    if two:
        res["bottom_mm2"] = bottom(hi)
    return res


def trace(a) -> dict:
    """Minimum trace width by check_current's own IPC-2152 table."""
    import check_current as cc
    if a.current <= 0 or a.dt <= 0:
        raise ValueError("trace needs --current and --dt above 0")
    cu = a.cu if a.cu is not None else a.oz * cc.OZ1_MM
    if cu <= 0:
        raise ValueError("trace needs copper thickness above 0")
    return {"width_mm": cc.required_width_mm(a.current, a.dt, cu),
            "cu_mm": cu, "dt_c": a.dt,
            "width_1oz_10c_mm": cc.width_1oz_10c(a.current),
            # the check also wants >= 1 via per VIA_AMPS_DEFAULT at a layer
            # change (an entry's via_amps overrides it)
            "vias_at_layer_change": max(1, math.ceil(
                a.current / cc.VIA_AMPS_DEFAULT))}


def calc(a) -> dict:
    c = a.cmd
    if c == "divider":
        return {"vout": engcalc.divider_out(a.vin, a.rtop, a.rbot),
                "i_a": a.vin / (a.rtop + a.rbot)}
    if c == "fb":
        return engcalc.fb_vout(a.vref, a.rtop, a.rbot, a.rtol, a.vref_tol)
    if c == "rc":
        tau = a.r * a.c
        return {"tau_s": tau, "fc_hz": engcalc.rc_corner_hz(a.r, a.c),
                "fraction": a.fraction,
                "t_to_fraction_s": engcalc.rc_cross_s(tau, a.fraction)}
    if c == "led":
        vf = a.vf if a.vf is not None else engcalc.led_vf(a.color)
        i = max(0.0, (a.vsupply - vf) / a.r)
        return {"vf": vf, "vf_assumed": a.vf is None, "i_a": i,
                "p_r_w": i * i * a.r}
    if c == "i2c":
        return engcalc.i2c_pullup(a.vdd, a.rp, a.cb * 1e12, a.khz)
    if c == "crystal":
        return {"cl_pf": engcalc.crystal_load_pf(a.c1 * 1e12, a.c2 * 1e12,
                                                 a.stray * 1e12)}
    if c == "copper":
        return copper(a)
    if c == "trace":
        return trace(a)
    if c == "ldo":
        return engcalc.ldo_tj(a.vin, a.vout, a.iout, a.theta, a.ta, a.iq)
    if c == "holdup":
        return {"t_s": engcalc.holdup_s(a.c, a.vstart, a.vmin, a.iload,
                                         a.pload)}
    if c == "rpower":
        p = a.v * a.v / a.r
        rating = engcalc.resistor_rating_w(a.footprint) if a.footprint \
            else None
        return {"p_w": p, "rating_w": rating,
                "load": p / rating if rating else None}
    if c == "cascade":
        res = engcalc.friis_cascade([stage(t) for t in a.stage])
        if a.bw is not None:
            res["rx"] = engcalc.rx_sensitivity(res["nf_db"], a.bw, a.snr)
        return res
    if c == "rxsens":
        return engcalc.rx_sensitivity(a.nf, a.bw, a.snr, a.t)
    if c == "detector":
        return engcalc.diode_detector(a.bw, a.responsivity, a.rv, a.i_s, a.n,
                                      a.ib, a.en, a.rl, a.t)
    if c == "pll":
        parts = (a.r, a.cser, a.cshunt)
        if all(v is not None for v in parts):
            return engcalc.pll_loop_analyse(a.icp, a.kvco, a.n, *parts,
                                            f_ref=a.fref)
        if a.fc is None or a.pm is None:
            raise ValueError("give --fc and --pm, or --r --cser --cshunt")
        d = engcalc.pll_loop_design(a.icp, a.kvco, a.n, a.fc, a.pm)
        d["check"] = engcalc.pll_loop_analyse(
            a.icp, a.kvco, a.n, d["r_ohm"], d["c_series_f"], d["c_shunt_f"],
            f_ref=a.fref)
        return d
    if c == "line":
        return line(a)
    if c == "lmatch":
        return lmatch(a)
    raise ValueError(c)


def lmatch(a) -> dict:
    """Every L-section from --z to a real --z0 at --f (Pozar sec. 5.1,
    lib/rfmatch.py); the full design (pi/T, real parts, Monte Carlo) is
    `hwde rf_synth match`."""
    import rfmatch
    z, fz = rfmatch.parse_z(a.z)
    f = a.f or fz
    if not f:
        raise ValueError("no frequency: --f or --z R+jX@f")
    unit = {"L": "H", "C": "F"}
    sols = []
    for n in rfmatch.l_sections(z, a.z0, f):
        sols.append({"form": n["form"], "elements": [
            {"where": e["where"], "kind": e["kind"], "value": e["value"],
             "text": rfmatch.fmt_si(e["value"], unit[e["kind"]]),
             **({"x_ohm": e["x"]} if "x" in e else {"b_s": e["b"]})}
            for e in n["elements"]]})
    return {"z_load": [z.real, z.imag], "z0": a.z0, "f_hz": f,
            "solutions": sols}


def stage(text: str) -> dict:
    """'LNA:15:1.2' or 'mixer:-7:7:15' -> a friis_cascade stage."""
    f = text.split(":")
    if len(f) not in (3, 4):
        raise ValueError(f"stage {text!r}: want name:gain_db:nf_db[:oip3_dbm]")
    st = {"name": f[0], "gain_db": float(f[1]), "nf_db": float(f[2])}
    if len(f) == 4:
        st["oip3_dbm"] = float(f[3])
    return st


def line(a) -> dict:
    """eps_eff given, a stripline/coax er, or a microstrip from w/h/er (the
    field solver's quasi-static eps_eff, JLC mask unless --bare, then
    Getsinger dispersion at f)."""
    extra = {}
    if a.eeff is not None:
        eeff, how = a.eeff, "given"
    elif a.er is None:
        raise ValueError("give --eeff, or --er (stripline) with --w --h "
                         "for microstrip")
    elif a.w is None and a.h is None:
        eeff, how = a.er, "stripline (eps_eff = er)"
    elif a.w is None or a.h is None:
        raise ValueError("microstrip needs both --w and --h (mm)")
    else:
        import impedance
        if impedance.SOLVER_OK:
            ms = impedance.field_microstrip(
                a.w, a.h, a.t, a.er, None,
                None if a.bare else impedance.JLC_MASK)
            how = "microstrip, field solver + Getsinger dispersion"
        else:
            ms = {"eps_eff": engcalc.microstrip_eeff_static(a.w, a.h, a.er),
                  "z0": impedance.microstrip_z0_closed_form(a.w, a.h, a.t,
                                                            a.er)}
            how = "microstrip, Hammerstad (bare, no solver) + Getsinger"
        eeff = engcalc.microstrip_dispersion(a.er, ms["eps_eff"], ms["z0"],
                                             a.h, a.f)
        extra = {"z0": ms["z0"], "eps_eff_static": ms["eps_eff"],
                 "masked": not a.bare and impedance.SOLVER_OK}
    res = engcalc.line_wavelength(a.f, eeff, a.length)
    res["eps_eff_from"] = how
    res.update(extra)
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in GENERIC:
        return generic(argv)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, *specs):
        p = sub.add_parser(name)
        for flag, kw in specs:
            if kw.get("action") != "store_true":
                kw.setdefault("type", num)
            p.add_argument(flag, **kw)
        return p

    req = {"required": True}
    cmd("divider", ("--vin", dict(req)), ("--rtop", dict(req)),
        ("--rbot", dict(req)))
    cmd("fb", ("--vref", dict(req)), ("--rtop", dict(req)),
        ("--rbot", dict(req)), ("--rtol", {"default": 0.01}),
        ("--vref-tol", {"default": 0.02}))
    cmd("rc", ("--r", dict(req)), ("--c", dict(req)),
        ("--fraction", {"default": 1 - math.exp(-1)}))
    cmd("led", ("--vsupply", dict(req)), ("--r", dict(req)),
        ("--vf", {"default": None}), ("--color", {"type": str,
                                                  "default": None}))
    cmd("i2c", ("--vdd", dict(req)), ("--rp", dict(req)), ("--cb", dict(req, type=pf)),
        ("--khz", {"type": int, "default": 400}))
    cmd("crystal", ("--c1", dict(req, type=pf)), ("--c2", dict(req, type=pf)),
        ("--stray", {"type": pf,
                     "default": engcalc.CRYSTAL_STRAY_PF * 1e-12}))
    cmd("ldo", ("--vin", dict(req)), ("--vout", dict(req)),
        ("--iout", dict(req)), ("--theta", dict(req)),
        ("--ta", {"default": 25.0}), ("--iq", {"default": 0.0}))
    cmd("copper", ("--power", dict(req)), ("--dt", {"default": 40.0}),
        ("--layers", {"type": int, "default": 2}), ("--area", {"default": None}),
        ("--vias", {"type": int, "default": None}),
        ("--drill", {"default": 0.3}), ("--bottom", {"default": None}),
        ("--fp", {"default": None}), ("--board", {"default": 1.6}))
    cmd("trace", ("--current", dict(req)), ("--dt", {"default": 10.0}),
        ("--oz", {"default": 1.0}), ("--cu", {"default": None}))
    cmd("holdup", ("--c", dict(req)), ("--vstart", dict(req)),
        ("--vmin", dict(req)), ("--iload", {"default": None}),
        ("--pload", {"default": None}))
    cmd("rpower", ("--r", dict(req)), ("--v", dict(req)),
        ("--footprint", {"type": str, "default": None}))
    opt = {"default": None}
    cmd("cascade", ("--stage", {"type": str, "action": "append",
                                "required": True}),
        ("--bw", dict(opt)), ("--snr", {"type": float, "default": 0.0}))
    cmd("rxsens", ("--nf", {"type": float, "required": True}),
        ("--bw", dict(req)), ("--snr", {"type": float, "default": 0.0}),
        ("--t", {"default": engcalc.T0_K}))
    cmd("detector", ("--bw", dict(req)), ("--responsivity", dict(opt)),
        ("--rv", dict(opt)), ("--is", {"dest": "i_s", "default": None}),
        ("--n", {"default": 1.05}), ("--ib", {"default": 0.0}),
        ("--en", {"default": 0.0}), ("--rl", dict(opt)),
        ("--t", {"default": 300.0}))
    cmd("pll", ("--icp", dict(req)), ("--kvco", dict(req)), ("--n", dict(req)),
        ("--fc", dict(opt)), ("--pm", dict(opt)), ("--r", dict(opt)),
        ("--cser", dict(opt)), ("--cshunt", dict(opt)), ("--fref", dict(opt)))
    cmd("line", ("--f", dict(req)), ("--eeff", dict(opt)), ("--er", dict(opt)),
        ("--w", dict(opt)), ("--h", dict(opt)), ("--t", {"default": 0.035}),
        ("--bare", {"action": "store_true"}),
        ("--length", dict(opt)))
    cmd("lmatch", ("--z", dict(req, type=str)), ("--z0", {"default": 50.0}),
        ("--f", dict(opt)))
    try:
        a = ap.parse_args(argv)
        res = calc(a)
    except (ValueError, ZeroDivisionError, RuntimeError) as exc:
        print(json.dumps({"script": "eng_calc", "status": "error",
                          "error": str(exc)}))
        return 2
    print(json.dumps({"script": "eng_calc", "status": "pass", "calc": a.cmd,
                      "result": res}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
