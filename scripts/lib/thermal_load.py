"""thermal_load.py - three heat faults check_thermal's copper screen can't see.

A copper screen judges one part's loss against its own copper. These three
were each found by a review and not by a check (#1635).

  thermal_neighbour (warning)
      a part that dissipates NEIGHBOUR_MIN_W or more sits within
      NEIGHBOUR_MM, edge to edge, of a part whose figure drifts or whose life
      shortens with heat: a crystal or oscillator, an NTC, a voltage
      reference, a battery, an electrolytic capacitor. One finding per pair.
      The loss is the thermal entry's power_w, else the loss check_thermal
      worked out from the stated or summed load. Edges are courtyards joined
      with the pads (placelib), whichever side each part is on: a board is
      1.6 mm thick, so the far side is no shelter. A part meant to feel the
      heat (an NTC that watches a regulator) is named in the hot part's
      thermal entry: near_ok {"TH1": "reads U8's case"}. A part named TH is
      taken for an NTC unless its fields or its datasheet record (--parts)
      call it a varistor, MOV, VDR or TVS.
  fet_loss (error)
      a switching FET's loss at the circuit's own V, I and frequency, times
      its theta, plus the air, is over its tj_max:
        P = duty I^2 Rds_on 1.5  +  0.5 V I (tr + tf) fsw  +  Qg Vg fsw
            +  2 Vf I t_dead fsw
      The operating point is the constraints' fet_switching entry; the
      part's figures come from that entry, else from the `loss` block of its
      reference/fet_power.yaml row. Rds_on is the 25 C maximum; 1.5 is its
      rise by 100-125 C. Every term only adds heat, so a FET already over
      with a figure missing is still an error, and one that is under with a
      figure missing is listed in not_judged with what it lacks. All the
      terms are charged to each FET of the pair, which overstates one of
      them: that is the screen's margin, and `duty` takes back the first.
      theta is the part's judged thermal entry (its copper, heatsink and
      airflow), else theta_ja_c_w, else the row's.
      Two FETs in a half bridge that no entry names are listed in not_judged.
  thermal_power_below_rated (error)
      a thermal entry's power_w and power_max_w are both below what the part
      loses at the product's continuous rated output, and no governor is
      named: the entry was judged at a fraction of the output. The entry's
      `rated` block says what that is: output_w with loss_w or efficiency,
      and its source. requirements.md section 3 (beside the board or up to
      two folders above) is read for a line that states a continuous or rated
      output in watts: where the entries' output_w add up to less, the loss
      is scaled up to it when an efficiency was given, and listed in
      not_judged when only a loss was. A rated output no entry answers for is
      listed in not_judged.

NEIGHBOUR_MIN_W and NEIGHBOUR_MM are the review's starting figures, not
measured ones.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

import checklib
from checklib import CheckError, violation

_SCRIPTS = Path(__file__).resolve().parents[1]   # check_esd, check_ratings, check_fw
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

NEIGHBOUR_MIN_W = 0.5
NEIGHBOUR_MM = 10.0
RDS_HOT_FACTOR = 1.5    # Rds_on at a 100-125 C junction over its 25 C figure
FET_TABLE = Path(__file__).resolve().parents[2] / "reference" / "fet_power.yaml"

_PASSIVE_REF = re.compile(r"^(J|P|CN|H|TP|SW|FID)\d", re.I)
_NTC = re.compile(r"NTC|thermistor", re.I)
_NTC_REF = re.compile(r"^(TH|NTC)\d", re.I)
# TH is also the prefix of a surge part, which clamps and measures nothing
_SURGE = re.compile(r"varistor|\bMOV\b|\bVDR\b|\bTVS\b", re.I)
# precision references only: a TL431 in a supply's feedback is a regulator
_VREF = re.compile(r"\bREF\d{2,4}|\bADR\d{2,4}|\bLM40[45]0|\bLT(C)?66\d\d"
                   r"|\bLT1[04]\d\d|\bMAX6[01]\d\d|\bMCP15\d\d|\bISL21\d\d\d"
                   r"|voltage.reference", re.I)
_BATTERY = re.compile(r"\b(CR|LIR|BR|ML)\d{4}\b|battery|coin.?cell", re.I)
_BATTERY_REF = re.compile(r"^BT\d", re.I)

WHAT = {"crystal": "a crystal or oscillator, whose frequency drifts",
        "ntc": "an NTC, which will read the part and not what it is meant to",
        "vref": "a voltage reference, whose output drifts",
        "battery": "a battery, whose life and safe limit fall",
        "electrolytic": "an electrolytic capacitor, whose life halves every "
                        "10 C"}


def heat_sensitive(ref: str, fp: dict, says: str = "") -> str | None:
    """The WHAT class of a footprint, or None. `says` is the description in
    the part's datasheet record, when it has one."""
    import mlcc  # noqa: PLC0415
    from crystallib import is_crystal  # noqa: PLC0415
    value, lib = str(fp.get("value") or ""), str(fp.get("lib") or "")
    if "dnp" in (fp.get("attrs") or ()):
        return None
    props = fp.get("props") or {}
    desc = " ".join(str(props.get(k) or "") for k in
                    ("Description", "MPN", "Manufacturer Part Number"))
    if _BATTERY_REF.match(ref):
        return "battery"
    if _PASSIVE_REF.match(ref):     # a plug to a battery or a sensor off-board
        return None
    if re.match(r"^C\d", ref):
        got = mlcc.classify(value, lib, desc)
        return "electrolytic" if got.get("kind") == "electrolytic" else None
    if re.search(r"hole", f"{value} {lib}", re.I):   # TH1, a tooling hole
        return None
    words = f"{value} {lib} {desc} {says}"
    if _NTC_REF.match(ref) and _SURGE.search(words) and not _NTC.search(words):
        return None
    if _NTC_REF.match(ref) or (re.match(r"^R", ref, re.I)
                               and _NTC.search(f"{value} {lib}")):
        return "ntc"
    if is_crystal(ref, fp):
        return "crystal"
    if re.match(r"^(U|IC|VR|D|Q)\d", ref, re.I) and _VREF.search(value):
        return "vref"
    if _BATTERY.search(lib) and re.match(r"^(B|BAT)", ref, re.I):
        return "battery"
    return None


def record_words(bg, parts: Path | None) -> dict[str, str]:
    """{ref: its record's description} for each part named TH or NTC."""
    import part_records  # noqa: PLC0415
    out, lines = {}, part_records.bom_lines(parts)
    for ref, fp in bg.footprints.items():
        if not _NTC_REF.match(ref):
            continue
        props = {**(fp.get("props") or {}), "Value": fp.get("value")}
        f = part_records.record_file(parts, props, lines.get(ref))
        if f is not None:
            doc = checklib.load_json(f, f"extraction {f.name}")
            if isinstance(doc, dict):
                out[ref] = str(doc.get("description") or "")
    return out


def hot_parts(entries: list, inferred: list) -> dict[str, tuple[float, str]]:
    """{ref: (watts, where the figure comes from)} at NEIGHBOUR_MIN_W up."""
    out: dict[str, tuple[float, str]] = {}
    for e in entries:
        try:
            p = float(e.get("power_w") or 0)
        except (TypeError, ValueError):
            continue
        if e.get("ref"):
            out[str(e["ref"])] = (p, "its thermal entry")
    for f in inferred:
        p = f.get("power_w")
        if isinstance(p, (int, float)) and f.get("ref") not in out:
            out[f["ref"]] = (float(p), "the load on its rail")
    return {r: v for r, v in out.items() if v[0] >= NEIGHBOUR_MIN_W}


def check_neighbours(script: str, pcb: Path, bg, entries: list,
                     inferred: list, parts: Path | None = None
                     ) -> tuple[list[dict], list[dict]]:
    """(violations, facts): module doc, thermal_neighbour. `parts` is the
    workspace's folder of datasheet records."""
    hot = {r: v for r, v in hot_parts(entries, inferred).items()
           if r in bg.footprints}
    if not hot:
        return [], []
    says = record_words(bg, parts)
    soft = {r: k for r, fp in sorted(bg.footprints.items())
            if r not in hot and (k := heat_sensitive(r, fp, says.get(r, "")))}
    if not soft:
        return [], []
    import placelib  # noqa: PLC0415
    fps = placelib.PlaceModel(pcb).footprints
    ok = {}
    for e in entries:
        near = e.get("near_ok") or {}
        if not isinstance(near, dict) or not all(
                str(v or "").strip() for v in near.values()):
            raise CheckError(f"thermal {e.get('ref')}: near_ok is a map of "
                             'ref to reason, like {"TH1": "reads U8\'s case"}')
        ok[str(e.get("ref"))] = near
    out, facts = [], []
    for h in sorted(hot):
        if h not in fps:
            continue
        a = fps[h].judge_extents_abs()
        for s, kind in soft.items():
            if s not in fps:
                continue
            gap = a.distance(fps[s].judge_extents_abs())
            if gap > NEIGHBOUR_MM:
                continue
            watts, src = hot[h]
            fact = {"ref": h, "near": s, "class": kind,
                    "gap_mm": checklib.rnd(gap), "power_w": checklib.rnd(watts)}
            facts.append(fact)
            if s in ok.get(h, {}):
                fact["near_ok"] = str(ok[h][s])
                continue
            x, y = fps[s].center_abs()
            out.append(violation(
                script, "warning", (x, y), None, None, [h, s],
                f"{s} is {WHAT[kind]} with heat; {h} loses {watts:.2f} W "
                f"({src}) {gap:.1f} mm away, edge to edge (under "
                f"{NEIGHBOUR_MM:g} mm): move it off, or name it in "
                f"thermal[{h}].near_ok with the reason", script,
                kind="thermal_neighbour", near=s, near_class=kind,
                gap_mm=checklib.rnd(gap), power_w=checklib.rnd(watts)))
    return out, facts


# --------------------------------------------------------------- fet_loss

FIGURES = ("rds_on_mohm", "qg_nc", "tr_ns", "tf_ns", "vf_v")
SYMBOLS = ("Rds_on", "Qg", "tr", "tf", "Vf")     # the same, as a reader knows them


def fet_row(fp: dict, rows: list | None = None) -> dict | None:
    """The fet_power.yaml row whose match is found in the MPN or Value."""
    if rows is None:
        rows = (yaml.safe_load(FET_TABLE.read_text(encoding="utf-8")) or {}
                ).get("fets") or []
    props = fp.get("props") or {}
    texts = [str(fp.get("value") or "")] + [
        str(props.get(k) or "") for k in ("MPN", "Manufacturer Part Number")]
    for r in rows:
        if any(t and re.search(r["match"], t, re.I) for t in texts):
            return r
    return None


def _figure(entry: dict, key: str, where: str, least: float = 0.0):
    v = entry.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < least:
        raise CheckError(f"{where}: {key} must be a number >= {least:g}")
    return float(v)


def fet_loss_w(vds: float, amps: float, fsw_hz: float, *, rds_ohm=None,
               qg_c=None, vg=None, tr_s=None, tf_s=None, vf=None, dead_s=None,
               duty: float = 1.0) -> dict[str, float | None]:
    """Each term of the module doc's sum in watts; None where a figure it
    needs is missing. rds_ohm is the 25 C figure."""
    def term(f, *need):
        return None if any(n is None for n in need) else f()
    return {
        "conduction": term(lambda: duty * amps ** 2 * rds_ohm * RDS_HOT_FACTOR,
                           rds_ohm),
        "overlap": term(lambda: 0.5 * vds * amps * (tr_s + tf_s) * fsw_hz,
                        tr_s, tf_s),
        "gate": term(lambda: qg_c * vg * fsw_hz, qg_c, vg),
        "dead_time": term(lambda: vf * amps * dead_s * 2 * fsw_hz, vf, dead_s),
    }


def _refs(entry: dict) -> list[str]:
    r = entry.get("refs")
    r = r.split(",") if isinstance(r, str) else (r or [])
    return [str(x).strip() for x in r if str(x).strip()]


def check_fet_loss(script: str, bg, cons: dict, judged: list, air: float
                   ) -> tuple[list[dict], list[dict], list[str]]:
    """(violations, facts, not_judged): module doc, fet_loss."""
    out, facts, unjudged = [], [], []
    theta_of = {f["ref"]: f["theta_ja"] for _, f in judged}
    named: set[str] = set()
    for entry in cons.get("fet_switching") or []:
        refs = _refs(entry)
        where = f"fet_switching {','.join(refs) or '?'}"
        if not refs:
            raise CheckError(f"{where}: name the FETs in refs")
        point = {k: _figure(entry, k, where) for k in
                 ("vds_v", "current_a", "fsw_khz", "vg_v", "dead_ns", "duty")}
        for k in ("vds_v", "current_a", "fsw_khz"):
            if point[k] is None:
                raise CheckError(f"{where}: needs {k}")
        if point["duty"] is not None and point["duty"] > 1:
            raise CheckError(f"{where}: duty is 0 to 1")
        given = {k: _figure(entry, k, where) for k in
                 (*FIGURES, "theta_ja_c_w", "tj_max_c")}
        if any(v is not None for v in given.values()) and not str(
                entry.get("source") or "").strip():
            raise CheckError(f"{where}: a part figure needs a source naming "
                             "the datasheet and its table")
        for ref in refs:
            named.add(ref)
            fp = bg.footprints.get(ref)
            if fp is None:
                raise CheckError(f"{where}: {ref} is not on the board")
            row = fet_row(fp) or {}
            loss_row = row.get("loss") or {}
            fig = {k: given[k] if given[k] is not None else loss_row.get(k)
                   for k in FIGURES}
            theta = theta_of.get(ref) or given["theta_ja_c_w"] or row.get(
                "rth_ja")
            tj_max = given["tj_max_c"] or row.get("tj_max")

            def s(v, k):
                return None if v is None else v * k
            terms = fet_loss_w(
                point["vds_v"], point["current_a"], point["fsw_khz"] * 1e3,
                rds_ohm=s(fig["rds_on_mohm"], 1e-3), qg_c=s(fig["qg_nc"], 1e-9),
                vg=point["vg_v"], tr_s=s(fig["tr_ns"], 1e-9),
                tf_s=s(fig["tf_ns"], 1e-9), vf=fig["vf_v"],
                dead_s=s(point["dead_ns"], 1e-9),
                duty=1.0 if point["duty"] is None else point["duty"])
            power = sum(v for v in terms.values() if v is not None)
            lacks = [n for k, n in zip(FIGURES, SYMBOLS) if fig[k] is None]
            lacks += [n for k, n in (("vg_v", "vg_v"), ("dead_ns", "dead_ns"))
                      if point[k] is None]
            fact = {"ref": ref, "fet_loss_w": checklib.rnd(power),
                    "terms_w": {k: None if v is None else checklib.rnd(v)
                                for k, v in terms.items()},
                    "theta_ja": theta, "tj_max_c": tj_max,
                    "air_c": checklib.rnd(air)}
            facts.append(fact)
            if not theta or not tj_max:
                unjudged.append(
                    f"{ref}: ~{power:.2f} W of switching and conduction loss, "
                    "but no theta_JA or tj_max to hold it against (a thermal "
                    "entry, theta_ja_c_w and tj_max_c in fet_switching, or a "
                    "reference/fet_power.yaml row)")
                continue
            tj = air + power * float(theta)
            fact["tj_c"] = checklib.rnd(tj)
            if tj > float(tj_max) + 1e-6:
                pads = bg.pads_of(ref=ref)
                pos = ((sum(p.center[0] for p in pads) / len(pads),
                        sum(p.center[1] for p in pads) / len(pads))
                       if pads else tuple(fp["at"][:2]))
                parts = ", ".join(f"{k.replace('_', ' ')} {v:.2f}"
                                  for k, v in terms.items() if v is not None)
                out.append(violation(
                    script, "error", pos, None, None, [ref],
                    f"{ref} loses ~{power:.2f} W at {point['vds_v']:g} V, "
                    f"{point['current_a']:g} A, {point['fsw_khz']:g} kHz "
                    f"({parts} W"
                    + (f"; not counted for want of {', '.join(lacks)}"
                       if lacks else "")
                    + f"): x {float(theta):.0f} C/W over {air:.0f} C air is "
                    f"~{tj:.0f} C, past its {float(tj_max):.0f} C limit. "
                    "Lower fsw, a FET with less Rds_on or Qg, faster edges, "
                    "or a better heat path", script, kind="fet_loss",
                    power_w=checklib.rnd(power), tj_c=checklib.rnd(tj),
                    tj_max_c=tj_max, theta_ja=theta))
            elif lacks:
                unjudged.append(
                    f"{ref}: ~{tj:.0f} C from the losses that can be worked "
                    f"out, under its {float(tj_max):.0f} C, but "
                    f"{', '.join(lacks)} is not given, so the rest of the "
                    "loss is unknown")
    for hi, lo, net in half_bridges(bg):
        if not {hi, lo} <= named:
            unjudged.append(
                f"{hi}/{lo}: a half bridge on {net} with no fet_switching "
                "entry, so its switching and conduction loss is not worked "
                "out")
    return out, facts, unjudged


def half_bridges(bg) -> list[tuple[str, str, str]]:
    """(high side, low side, switch net) of every pair of N FETs stacked on a
    net: one's source and the other's drain, gates apart, not ground."""
    from check_ratings import is_ground  # noqa: PLC0415
    on: dict[str, dict[str, set]] = {}
    gate: dict[str, set] = {}
    for ref in bg.footprints:
        if not re.match(r"^Q\d", ref):
            continue
        for p in bg.pads_of(ref=ref):
            f = re.sub(r"_\d+$", "", str(p.pinfunction or "").upper())
            if not p.net or p.net.startswith("unconnected-"):
                continue
            if f in ("G", "GATE"):
                gate.setdefault(ref, set()).add(p.net)
            elif f in ("S", "SOURCE", "D", "DRAIN") and not is_ground(p.net):
                on.setdefault(p.net, {"S": set(), "D": set()})[f[0]].add(ref)
    out = []
    for net, ends in sorted(on.items()):
        for hi in sorted(ends["S"] - ends["D"]):
            for lo in sorted(ends["D"] - ends["S"]):
                if gate.get(hi) and gate.get(lo) and not gate[hi] & gate[lo]:
                    out.append((hi, lo, net))
    return out


# ------------------------------------------------- thermal_power_below_rated

_SECTION3 = re.compile(r"^#+\s*3\b.*?$(.*?)(?=^#+\s*4\b|\Z)", re.M | re.S)
_WATTS = re.compile(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:\.\d+)?)\s*W\b(?!/)")
_NOT_RATED = re.compile(r"\b(peak|burst|music|typical|average|idle|standby"
                        r"|input|charger|adapter|supply|loss|dissipat\w*)\b",
                        re.I)


def rated_output(text: str) -> tuple[float, str] | None:
    """(watts, line) of requirements.md's continuous rated output, from its
    section 3: a clause that says rated or continuous, and output, with a
    figure in W. "2 x 50 W" is 100. The largest one stated."""
    m = _SECTION3.search(text)
    best = None
    for line in (m.group(1) if m else "").splitlines():
        for part in re.split(r"[;,(]|\.\s", line):
            if not (re.search(r"\b(rated|continuous(ly)?)\b", part, re.I)
                    and re.search(r"\boutput\b", part, re.I)) \
                    or _NOT_RATED.search(part):
                continue
            for w in _WATTS.finditer(part):
                p = float(w.group(1) or 1) * float(w.group(2))
                if best is None or p > best[0]:
                    best = (p, line.strip())
    return best


def check_rated(script: str, bg, pcb: Path, entries: list
                ) -> tuple[list[dict], list[dict], list[str]]:
    """(violations, facts, not_judged): module doc, thermal_power_below_rated."""
    import check_fw  # noqa: PLC0415
    rated = []
    for e in entries:
        r = e.get("rated")
        if r is None:
            continue
        where = f"thermal {e.get('ref')}: rated"
        if not isinstance(r, dict):
            raise CheckError(f"{where} is a map: output_w, loss_w or "
                             "efficiency, source")
        out_w = _figure(r, "output_w", where)
        loss, eff = _figure(r, "loss_w", where), _figure(r, "efficiency", where)
        if not out_w or (loss is None) == (eff is None):
            raise CheckError(f"{where} needs output_w and one of loss_w, "
                             "efficiency")
        if eff is not None and not 0 < eff <= 1:
            raise CheckError(f"{where}: efficiency is a fraction, 0 to 1")
        if not str(r.get("source") or "").strip():
            raise CheckError(f"{where} needs a source: the datasheet figure "
                             "or the measurement")
        rated.append((e, out_w, loss, eff))
    req = check_fw.find_requirements(None, Path(pcb).resolve())
    said = rated_output(req.read_text(encoding="utf-8", errors="replace")
                        ) if req else None
    vs, facts, unjudged = [], [], []
    if said and not rated:
        if entries:
            unjudged.append(
                f"requirements.md states a rated output of {said[0]:g} W "
                f"(\"{said[1][:90]}\") and no thermal entry says what its "
                "part loses there: give one a `rated` block (output_w, "
                "loss_w or efficiency, source)")
        return vs, facts, unjudged
    total = sum(o for _, o, _, _ in rated)
    scale = max(1.0, said[0] / total) if said and total else 1.0
    for e, out_w, loss, eff in rated:
        ref = str(e["ref"])
        if eff is not None:
            out_w *= scale
            loss = out_w * (1 / eff - 1)
        elif scale > 1 + 1e-6:
            unjudged.append(
                f"{ref}: its rated loss is given at {out_w:g} W, and "
                f"requirements.md rates the product at {said[0]:g} W against "
                f"{total:g} W over all the entries; the loss there is not "
                "given")
        have = max(float(e.get("power_w") or 0),
                   float(e.get("power_max_w") or 0))
        gov = str(e.get("governor") or "").strip()
        facts.append({"ref": ref, "rated_output_w": checklib.rnd(out_w),
                      "rated_loss_w": checklib.rnd(loss), "judged_at_w": have,
                      **({"governor": gov} if gov else {})})
        if gov or loss <= have * 1.02 + 1e-9:
            continue
        pads = bg.pads_of(ref=ref)
        pos = ((sum(p.center[0] for p in pads) / len(pads),
                sum(p.center[1] for p in pads) / len(pads)) if pads else None)
        vs.append(violation(
            script, "error", pos, None, e.get("net"), [ref],
            f"{ref} loses ~{loss:.1f} W at the continuous rated output "
            f"({out_w:g} W), but its thermal entry is judged at {have:g} W: "
            "the copper and heatsink were passed at a fraction of the "
            "output. Raise power_max_w (or power_w) to it, or name the "
            "firmware or duty limit that holds it lower in governor", script,
            kind="thermal_power_below_rated", rated_loss_w=checklib.rnd(loss),
            rated_output_w=checklib.rnd(out_w), power_w=have))
    return vs, facts, unjudged
