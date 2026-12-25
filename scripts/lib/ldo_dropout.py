"""ldo_dropout.py - netlist_audit's rule for a linear regulator's headroom.

A linear regulator holds its output only while its input stands above the
output by the dropout voltage. An AMS1117-3.3 on a 3.7 V battery rail has
0.4 V where the part needs 1 V, so its output follows the battery down.

The input's volts are the low end the board states (constraints `voltages`,
`min`), else that entry's `voltage`, else what the net's name says (+5V).
The output's are the net's, else the fixed output in the part's name
(-3.3). With either unknown the regulator isn't judged.

The dropout comes from reference/ldo_dropout.yaml, a few loads per part:
 - with `loads` in the output's constraints `power` entry, the largest listed
   load those reach together;
 - otherwise the lightest listed load, which the real one is likely to pass.
Below the typical dropout is an error, between typical and maximum a
warning. So is anything found at a listed load over 0.1 A when the board
states no load, or over the load it states: the part needs less there, and
the datasheet doesn't say how much less. An input at or under the output is
an error for any linear regulator, table row or not.
"""
from __future__ import annotations

import re

_IN = re.compile(r"^(V_?IN\d?|IN\d?|VI|VCC|VDD|VS|\+?VIN\+?)$", re.I)
_OUT = re.compile(r"^(V_?OUT\d?|OUT\d?|VO)$", re.I)
_FIXED = re.compile(r"[-_](\d\.\d{1,2})V?(?![\d.])|[-_](\d)V(\d)(?!\d)")
_LIGHT_A = 0.1


def fixed_output(names):
    """The output volts in a fixed regulator's part number, else None."""
    for n in names:
        m = _FIXED.search(n or "")
        if m:
            return float(m.group(1) or f"{m.group(2)}.{m.group(3)}")
    return None


def _pins(ref, nets, comp_pins, rx, kinds):
    """The one net REF's pins named RX sit on, else None."""
    out = set()
    for num, net in comp_pins.get(ref, {}).items():
        for m in nets[net]:
            if m["ref"] != ref or str(m["pin"]) != str(num):
                continue
            kind = (m.get("pintype") or "").split("+")[0]
            if rx.match(m.get("pinfunction") or "") and kind in kinds:
                out.add(net)
    return out.pop() if len(out) == 1 else None


def _points(names, table, vout):
    """The rows that hold for the part at this output, lightest load first.
    The first name with a row decides."""
    for n in names:
        rows = [r for r in table if n and re.match(r["match"], n, re.I)]
        if rows:
            return sorted((r for r in rows
                           if r.get("vout_from_v", 0) <= vout + 1e-6
                           and vout < r.get("vout_below_v", 1e9) - 1e-6),
                          key=lambda r: r["iout_a"])
    return []


def _load(net, power):
    """Amps the board states for NET: the parts in its constraints `power`
    entry's `loads`, None with none stated. The entry's `current_a` is a
    copper budget, often the regulator's full rating, so it isn't read."""
    amps = [float(a) for e in power or [] if e.get("net") == net
            for a in (e.get("loads") or {}).values()
            if isinstance(a, (int, float)) and not isinstance(a, bool)]
    return sum(amps) if amps else None


def findings(nets, comps, comp_pins, h, table, voltages=None, power=None):
    """Yield a hit per regulator, then {"checked": judged, "unlisted": [...]}
    where unlisted holds the regulators whose volts are known but whose
    dropout no row gives."""
    volts, low = h["rail_volts"], {}
    for ent in voltages or []:
        if isinstance(ent.get("min"), (int, float)):
            low[ent.get("net")] = float(ent["min"])
    checked, unlisted = 0, []
    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        names = [str(x or "").strip() for x in
                 (comp.get("value"), comp.get("mpn"), lib[1])]
        listed = any(n and re.match(r["match"], n, re.I)
                     for r in table for n in names)
        if comp.get("dnp") or not (listed or lib[0] == "Regulator_Linear"):
            continue
        vin_net = _pins(ref, nets, comp_pins, _IN,
                        ("power_in", "input", "passive"))
        out_net = _pins(ref, nets, comp_pins, _OUT,
                        ("power_out", "output", "passive"))
        if not vin_net or not out_net or vin_net == out_net \
                or h["is_ground"](vin_net) or h["is_ground"](out_net):
            continue
        nominal = volts.get(vin_net)
        vin = low.get(vin_net, nominal)
        named = fixed_output(names)
        vout = volts.get(out_net, named)
        if vin is None or not vout or vout <= 0 or vin <= 0 \
                or (named and abs(named - vout) > 0.11):
            # the part's own volts and its rail's disagree: another rule's
            continue
        room = vin - vout
        base = {"kind": "ldo_dropout", "ref": ref, "in": vin_net,
                "out": out_net, "vin": vin, "vout": vout, "room": room,
                "low": vin_net in low, "row": None}
        points = _points(names, table, vout)
        if room <= 1e-6:
            checked += 1
            yield dict(base, severity="error")
            continue
        if not points:
            unlisted.append(ref)
            continue
        checked += 1
        load = _load(out_net, power)
        row = points[0]
        for r in points:
            if load is not None and r["iout_a"] <= load:
                row = r
        need = row.get("vdo_typ_v", row.get("vdo_max_v"))
        over = row["iout_a"] > (_LIGHT_A if load is None else load) + 1e-9
        if room < need - 1e-6:
            sure = not over
        elif room < row.get("vdo_max_v", need) - 1e-6:
            need, sure = row["vdo_max_v"], False
        else:
            continue
        yield dict(base, severity="error" if sure else "warning", row=row,
                   need=need, load=load,
                   typ=need == row.get("vdo_typ_v"))
    yield {"checked": checked, "unlisted": unlisted}


def message(hit, value):
    """The finding's text."""
    ref, vin, vout = hit["ref"], hit["vin"], hit["vout"]
    low = " at its stated low end" if hit["low"] else ""
    head = (f"{ref} ({value}) makes {vout:g} V on '{hit['out']}' from "
            f"'{hit['in']}', {vin:g} V{low}")
    fix = ("Feed it from a higher rail, pick a part with less dropout, or "
           "use a buck-boost if the input really gets that low")
    if hit["row"] is None:
        return (f"{head}: a linear regulator can't make an output at or "
                f"above its input. {fix}")
    row = hit["row"]
    what = "typically" if hit["typ"] else "up to"
    at = (f" at {row['iout_a'] * 1e3:g} mA" if row["iout_a"] else
          " at any load")
    text = (f"{head}: {hit['room']:.2f} V of headroom, where the part needs "
            f"{what} {hit['need']:g} V{at}, so the output sags with the "
            f"input")
    if hit["load"] is not None:
        text += f" (constraints state {hit['load'] * 1e3:g} mA on the output)"
    elif row["iout_a"] > _LIGHT_A:
        text += " (no load is stated; a lighter one needs less)"
    return f"{text}. {fix} [{row.get('source') or row.get('mpn')}]"
