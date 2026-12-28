"""What a measured buck's loop lags by, beyond the simulated one.

Parent: validation of a numerical model against measured plots
Domains: power

    python -m eng.sim.lag      per board and frequency: measured phase, the
                               averaged block's, the lag missing from it,
                               the switched circuit's; then which one-number
                               shape fits it (about 10 s), plus a
                               separate estimate from any load-step areas

loop_phase.yaml holds the phase read off each published plot. The rule for
where it was read and what counts as a fit is in MEASURED.md, "The missing
lag"; it was committed before the plots were read for this.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import yaml

from eng.sim import switched
from eng.sim.blocks.regulator import PEAK, comp_cap, sampling_q

READ = Path(__file__).with_name("loop_phase.yaml")
FIT = 3.0        # deg: a shape fits when no point is further off than this
NOTHING = 5.0    # deg: less than this at every point needs no explaining


def boards() -> dict:
    """{case: {khz, phase}}; phase is above -180 deg."""
    return yaml.safe_load(READ.read_text())["boards"]


def spec_of(cid: str) -> dict:
    """The case's circuit as its loop plot was taken."""
    from eng.sim import measured
    c = measured.load_case(cid)
    row = next(r for r in c["rows"] if r["key"] == "pm")
    s = {**c["spec"], **row.get("with", {})}
    s = {"ro_ea": 10e6, **s}
    return {**s, "q_sample": s.get("q_sample") or sampling_q(s)[0]}


def step_gain(s: dict, delta_a: float, area_vs: float) -> float:
    """Estimate the product gm/ri from one settled load step on a buck.

    The error amp delivers gm * divider * area_vs of charge to both
    compensation capacitors. The change in COMP voltage is about ri times
    the load change. This neglects finite output resistance, DCR and DC
    regulation error. Only the product is identifiable. See MEASURED.md.
    """
    if (s["topology"] != "buck" or s.get("control", PEAK) != PEAK
            or s.get("cff") or not all(s.get(k) for k in
                                        ("rtop", "rbot", "cc", "rc", "chf"))):
        raise ValueError("need a peak-current buck with a resistive divider "
                         "and known type II compensation")
    if not all(np.isfinite(x) and x > 0 for x in (delta_a, area_vs)):
        raise ValueError("need positive finite step and area magnitudes")
    beta = s["rbot"] / (s["rtop"] + s["rbot"])
    return delta_a * (s["cc"] + comp_cap(s)) / (beta * area_vs)


def step_loop(spec: dict, delta_a: float, dip_vs: float, release_vs: float):
    """Run only the loop comparison, with each edge and their mean area.

    Neither the loop plot nor the nominal score enters this calculation.
    Keep ri fixed and represent the whole effective gain change in gm.
    """
    from eng.sim import measured
    rows = [{"key": k, "metric": "loop_" + m} for k, m in
            (("fc", "fc_hz"), ("pm", "pm_deg"), ("gm", "gm_db"))]
    results = {}
    for name, area in (("dip", dip_vs), ("release", release_vs),
                       ("mean", (dip_vs + release_vs) / 2)):
        gain = step_gain(spec, delta_a, area)
        trial = {**spec, "gm": gain * spec["ri"]}
        got = measured.predict({"block": "regulator", "spec": trial,
                                "rows": rows, "id": "step estimate"})
        results[name] = {"gain": gain, **got}
    return results


def _above_180(t) -> np.ndarray:
    """Phase above -180 deg of loop gains in rising order of frequency."""
    return np.degrees(np.unwrap(np.angle(-np.asarray(t))))


def block_phase(specs: list[dict], tones: list) -> list:
    """The averaged block's phase above -180 deg at each spec's tones."""
    from eng import sim
    from eng.sim import blocks
    from eng.sim.bench import decks_for
    decks = []
    for s in specs:
        b = blocks.bench("regulator", {**s, "temps": [25],
                                       "tolerance": {"analysis": None}})
        i = [a["name"] for a in b["analyses"]].index("loop")
        decks.append(decks_for(b, {})[i])
    out = []
    for f, r in zip(tones, sim.get("ngspice").run_many(
            decks, vectors=["frequency", "v(out)", "v(fbt)"])):
        v = {k: np.array([complex(*x) if isinstance(x, list) else x
                          for x in y]) for k, y in r["vectors"].items()}
        ph = _above_180(-v["v(out)"] / v["v(fbt)"])
        out.append(np.interp(np.log(f), np.log(v["frequency"].real), ph))
    return out


def _sampling_lag(f, fsw: float, q: float) -> np.ndarray:
    x = 2 * np.asarray(f) / fsw
    return np.degrees(np.arctan2(x / q, 1 - x * x))


def fits(f, lag, fsw: float, q: float) -> dict:
    """{shape: (its one number, the worst point's distance in deg)} by least
    squares. delay: s, pole: Hz, ramp: the sampling Q the board would have."""
    f, lag = np.asarray(f, float), np.asarray(lag, float)
    here = _sampling_lag(f, fsw, q)
    shapes = {
        "delay": (np.linspace(0, 2e-6, 4001), lambda td: 360 * f * td),
        "pole": (np.geomspace(1e4, 1e9, 4001),
                 lambda fp: np.degrees(np.arctan(f / fp))),
        "ramp": (np.geomspace(0.02, 5, 4001),
                 lambda qq: _sampling_lag(f, fsw, qq) - here)}
    out = {}
    for name, (grid, shape) in shapes.items():
        best = min(grid, key=lambda n: float(((shape(n) - lag) ** 2).sum()))
        out[name] = (float(best), float(np.abs(shape(best) - lag).max()))
    return out


def verdict(lag, fit: dict) -> str:
    if max(lag) < NOTHING:
        return "nothing"
    ok = [name for name, (_, off) in fit.items() if off <= FIT]
    return " or ".join(ok) or "none"


def table() -> list[dict]:
    got = boards()
    specs = [spec_of(cid) for cid in got]
    tones = [np.array(b["khz"]) * 1e3 for b in got.values()]
    block = block_phase(specs, tones)
    five = block_phase([{**s, "esr": switched.ESR} for s in specs], tones)
    ref = switched.loop_gain(specs, [s["esr"] for s in specs],
                             points=len(tones[0]), tones=tones)
    out = []
    for (cid, b), s, f, ph, p5, (_, t) in zip(
            got.items(), specs, tones, block, five, ref):
        lag = ph - b["phase"]
        fit = fits(f, lag, s["fsw"], s["q_sample"])
        out.append({"id": cid, "f": f, "measured": b["phase"], "block": ph,
                    "lag": lag, "esr": p5 - ph,
                    "switched": _above_180(t) - b["phase"], "fits": fit,
                    "verdict": verdict(lag, fit)})
    return out


def main() -> int:
    rows = table()
    for r in rows:
        print(r["id"])
        for name, v in (("kHz", r["f"] / 1e3), ("measured", r["measured"]),
                        ("block", r["block"]), ("missing lag", r["lag"]),
                        ("  switched", r["switched"]),
                        ("  5 mOhm adds", r["esr"])):
            print(f"  {name:14}" + "".join(f"{x:8.1f}" for x in v))
        (td, a), (fp, b), (q, c) = r["fits"].values()
        print(f"  delay {td * 1e9:.0f} ns, off by {a:.1f}; pole "
              f"{fp / 1e3:.0f} kHz, off by {b:.1f}; ramp of Q {q:.2f}, off "
              f"by {c:.1f}: {r['verdict']}")
    need = [r["verdict"] for r in rows if r["verdict"] != "nothing"]
    print(f"{len(need)} of {len(rows)} boards lag by {NOTHING:g} deg or more "
          "somewhere: " + ", ".join(
              f"{n} fits {sum(n in v for v in need)}"
              for n in ("delay", "pole", "ramp")))
    for cid, b in boards().items():
        if "step" in b:
            spec = spec_of(cid)
            print(f"{cid} from load-step area (outside the score), "
                  f"nominal gm/ri {spec['gm'] / spec['ri']:.4g}")
            for edge, result in step_loop(spec, **b["step"]).items():
                print(f"  {edge:8}", {k: None if v is None else round(v, 5)
                                      for k, v in result.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
