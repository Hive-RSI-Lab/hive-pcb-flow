"""comparator_feedback.py - netlist_audit's rule for a comparator whose
feedback resistor sits on its sensor or works backwards (#1595, item 3).

comparator_feedback_on_sensor, two cases:

- inverted: the output moves - further than it moves +, so the comparator
  releases on the wrong side of its trip point and oscillates between the two.
- sensor: a feedback resistor lands on a net that has a thermistor or that an
  ADC reads. The reading then steps when the output switches.

The rule takes the resistors around the comparator's two inputs as a network
and solves it with the output low and high. The sign comes from one ratio, how
far + and - each move for a volt at the output, which needs no supply voltage.
That ratio depends on the thermistor, so it is taken at the resistance where
the comparator trips. With no volts to find that from, the ratio has to be
backwards at every resistance tried.

Held at a fixed level: ground, supplies, another part's output, a connector.
Left open: inputs, capacitors, diodes, transistors, and a connector pin on a
net named for an ADC. A connector pin on a net named NTC or THERM is taken as
a thermistor to ground, or to the supply when the net's resistor goes to
ground.

Quiet: a move under 0.5% of the output's swing; a sensor behind its own
resistor from the net the feedback lands on (the usual cure, though a small
feedback resistor still gets through it: the size isn't judged); an RC
oscillator, whose - has a capacitor and a resistor from the output; a
comparator with an unread resistor value in its network.
"""
from __future__ import annotations

import math
import re

import adc_range
import opamp_feedback
import pin_contracts

SMALL = 0.005           # of the output's swing
COPY = 0.8              # a net that follows the output this closely is no
#                         analog input, it's the output behind a resistor
_SENSOR_NET = re.compile(r"NTC|THERM(?!AL)|TEMP_?SENS", re.I)
_ADC_NET = re.compile(r"(?<![A-Z])A(DC|IN)\d*(?![A-Z])", re.I)
_CONN = re.compile(r"^(J|P|CN|X|CON)\d", re.I)
_DRIVES = ("output", "power_out", "tri_state")
_LOW_PIN = re.compile(r"^(V-|VEE|VSS|GND|V_?NEG)", re.I)
TRY_OHMS = (1e3, 1e4, 1e5)
_KILO = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?([kM])(?![A-Za-z0-9])")


def solve(edges, held):
    """{net: volts} of the resistor network EDGES [(a, b, ohms)] with the
    nets HELD {net: volts}. Nets with no way to a held one are left out."""
    near = {}
    for a, b, _ in edges:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    live, todo = set(), [n for n in held if n in near]
    while todo:
        n = todo.pop()
        if n not in live:
            live.add(n)
            todo += near[n]
    free = sorted(live - set(held))
    at = {n: i for i, n in enumerate(free)}
    size = len(free)
    m = [[0.0] * (size + 1) for _ in free]
    for a, b, r in edges:
        for x, y in ((a, b), (b, a)):
            if x not in at:
                continue
            m[at[x]][at[x]] += 1 / r
            if y in at:
                m[at[x]][at[y]] -= 1 / r
            else:
                m[at[x]][size] += held[y] / r
    for i in range(size):
        p = max(range(i, size), key=lambda k: abs(m[k][i]))
        m[i], m[p] = m[p], m[i]
        for k in range(size):
            if k != i and m[k][i]:
                f = m[k][i] / m[i][i]
                m[k] = [x - f * y for x, y in zip(m[k], m[i])]
    return {**held, **{n: m[i][size] / m[i][i] for n, i in at.items()}}


def _root(f):
    """The thermistor's ohms where F crosses zero, None with no crossing."""
    lo, hi = math.log(10.0), math.log(1e7)
    a, b = f(math.exp(lo)), f(math.exp(hi))
    if a is None or b is None or a * b >= 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if a * f(math.exp(mid)) > 0:
            lo = mid
        else:
            hi = mid
    return math.exp(lo)


def findings(nets, comps, comp_pins, h, symdir):
    """Yield a hit per fault, then {"checked": comparators with feedback
    judged, "unread": those with a resistor value it can't read}. H: rails
    (nominal volts), ohms, part_kind, is_ground, supply."""
    fitted, ntc, adc_pin = adc_range.readers(nets, comps, comp_pins, symdir)
    checked, unread, seen = 0, [], {}

    def is_r(ref):
        return len(comp_pins.get(ref, {})) == 2 \
            and len(set(comp_pins[ref].values())) == 2 \
            and (h["part_kind"](ref) == "R" or ntc(ref))

    def ohms_of(ref):
        """A thermistor often has its part number first: NCP18XH103 10k."""
        got = h["ohms"](ref)
        if not got and ntc(ref):
            m = _KILO.search(comps[ref].get("value") or "")
            got = m and float(m.group(1)) * {"k": 1e3, "M": 1e6}[m.group(2)]
        return got

    def end(net):
        return h["is_ground"](net) or h["supply"](net) or net in h["rails"]

    def tail(net):
        return net.rsplit("/", 1)[-1]

    def plugs(net):
        return [m for m in fitted(net) if _CONN.match(m["ref"])]

    def held(net):
        """Something with a low resistance sets this net's level."""
        return end(net) or any(
            (m.get("pintype") or "").split("+")[0] in _DRIVES
            for m in fitted(net)) or bool(
            plugs(net) and not _SENSOR_NET.search(tail(net))
            and not _ADC_NET.search(tail(net)))

    def volts(net):
        return 0.0 if h["is_ground"](net) else h["rails"].get(net)

    def network(starts, out, supply):
        """({ref: (net, net)}, nets held) of the resistors around STARTS."""
        edges, done, stops, todo = {}, set(), set(), list(starts)
        while todo and len(done) < 80:
            net = todo.pop()
            if net in done:
                continue
            done.add(net)
            if net != out and held(net):
                stops.add(net)
                continue
            for m in fitted(net):
                if is_r(m["ref"]):
                    a, b = sorted(set(comp_pins[m["ref"]].values()))
                    edges[m["ref"]] = (a, b)
                    todo += [a, b]
            if plugs(net) and _SENSOR_NET.search(tail(net)):
                far = [n for m in fitted(net) if is_r(m["ref"])
                       for n in comp_pins[m["ref"]].values() if n != net]
                up = [n for n in far if end(n) and not h["is_ground"](n)]
                low = [n for n in far if h["is_ground"](n)]
                top = supply if low and not up else "GND"
                if top:
                    plug = plugs(net)[0]
                    edges[f"{plug['ref']}.{plug['pin']}"] = (net, top)
                    stops.add(top)
        return edges, stops

    def nearest(edges, starts, out, stops):
        """The thermistor fewest resistors away from the inputs, not
        through the output or a held net."""
        done, todo = {out, *stops}, list(starts)
        while todo:
            net = todo.pop(0)
            if net in done:
                continue
            done.add(net)
            on = [r for r, e in edges.items() if net in e]
            for r in on:
                if "." in r or ntc(r):
                    return r
            todo += [n for r in on for n in edges[r] if n != net]
        return None

    def adc_on(net):
        """What reads NET as an analog level: a pin on it, or behind one
        resistor with nothing else there but capacitors."""
        analog = bool(_SENSOR_NET.search(tail(net))) or any(
            ntc(m["ref"]) for m in fitted(net))
        near = [net]
        for m in fitted(net):
            if is_r(m["ref"]):
                far = next(n for n in comp_pins[m["ref"]].values()
                           if n != net)
                if not end(far) and all(
                        x["ref"] == m["ref"]
                        or h["part_kind"](x["ref"]) in ("C", "D")
                        or pin_contracts.is_ic(x["ref"])
                        or _CONN.match(x["ref"]) for x in fitted(far)):
                    near.append(far)
        for n in near:
            got = adc_pin(n, analog)
            if got:
                return f"{got[0]} pin {got[1]}" + (
                    f" ({got[2]})" if got[2] else "")
            if plugs(n) and _ADC_NET.search(tail(n)):
                return f"{plugs(n)[0]['ref']} pin {plugs(n)[0]['pin']} " \
                       f"('{n}')"
        return None

    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        if comp.get("dnp") or not pin_contracts.is_ic(ref) \
                or not opamp_feedback.is_comparator(
                    [str(x or "").strip() for x in
                     (comp.get("value"), comp.get("mpn"), lib[1])], lib[0]):
            continue
        pins = {m["pin"]: ((m.get("pinfunction") or "").replace("\u2212",
                                                                "-"),
                           (m.get("pintype") or "").split("+")[0])
                for net in set(comp_pins.get(ref, {}).values())
                for m in nets[net] if m["ref"] == ref}
        for out, non, inv in opamp_feedback.units(pins):
            nout, plus, minus = (comp_pins[ref][p] for p in (out, non, inv))
            # a voltage stated for the output itself doesn't make it a supply
            if len({nout, plus, minus}) < 3 or h["is_ground"](nout) or any(
                    (m.get("pintype") or "").startswith("power_")
                    for m in fitted(nout)):
                continue
            ways = {}
            for goal in (plus, minus):
                if not held(goal):
                    ways[goal] = opamp_feedback._walk(
                        nout, goal, nets, comp_pins,
                        lambda n: held(n), lambda r: is_r(r) and not ntc(r)
                        and not comps[r].get("dnp"))
            ways = {g: w for g, w in ways.items() if w}
            if not ways:
                continue
            supply = next((comp_pins[ref][p] for p, (_, kind) in pins.items()
                           if kind == "power_in" and end(comp_pins[ref][p])
                           and not h["is_ground"](comp_pins[ref][p])), None)
            edges, stops = network([nout, plus, minus], nout, supply)
            var = nearest(edges, (plus, minus), nout, stops)
            ohms = {r: 1e4 if "." in r else ohms_of(r) for r in edges}
            if any(not x for x in ohms.values()):
                unread.append(f"{ref}.{out}")
                continue
            checked += 1
            lows = [volts(comp_pins[ref][p]) for p, (name, _) in pins.items()
                    if _LOW_PIN.match(name)]
            tops = [volts(comp_pins[ref][p]) or 0 for p, (_, kind)
                    in pins.items() if kind == "power_in"]
            pulled = pins[out][1] == "open_collector" or any(
                n != nout and end(n) and not h["is_ground"](n)
                for e in edges.values() if nout in e for n in e)
            known = {n: volts(n) for n in stops}

            def level(state, t=None, net=None, edges=edges, ohms=ohms,
                      known=known, var=var, nout=nout, plus=plus,
                      minus=minus, lows=lows, tops=tops, pulled=pulled):
                """V+ - V- (or NET's volts) with the output low, high, or
                with a volt there and all else at 0 ("gain")."""
                fix = dict.fromkeys(known, 0.0) if state == "gain" \
                    else dict(known)
                if None in fix.values():
                    return None
                if state == "gain":
                    fix[nout] = 1.0
                elif state == "low":
                    fix[nout] = min([v for v in lows if v is not None]
                                    or [0.0])
                elif not pulled:
                    if not any(tops):
                        return None
                    fix[nout] = max(tops)
                got = solve([(*e, t if r == var and t else ohms[r])
                             for r, e in edges.items()], fix)
                if net:
                    return got.get(net, 0.0)
                if state != "gain" and not {plus, minus} <= set(got):
                    return None
                return got.get(plus, 0.0) - got.get(minus, 0.0)

            trip = release = None
            if var:
                trip = _root(lambda t: level("high", t))
                release = _root(lambda t: level("low", t))
            tries = [trip] if trip else TRY_OHMS if var and "." in var \
                else [adc_range.ntc_ohms(ohms[var], adc_range.B_USUAL, t)
                      for t in (adc_range.T_COLD, 25, adc_range.T_HOT)] \
                if var else [None]
            base = {"ref": ref, "out": out, "plus": non, "minus": inv,
                    "out_net": nout, "plus_net": plus, "minus_net": minus,
                    "ntc": var, "r25": ohms.get(var), "trip": trip,
                    "release": release}

            # an input with no source but the output is an RC oscillator's,
            # or one this can't see
            no_out = {n for n in edges.values() if nout not in n}
            alive = solve([(*e, 1.0) for e in no_out],
                          dict.fromkeys(known, 0.0))
            rc = any(h["part_kind"](m["ref"]) == "C" for m in fitted(minus)) \
                and not var
            gains = [level("gain", t) for t in tries]
            swapped = minus in ways and minus in alive and not rc \
                and max(gains) < -SMALL
            if swapped:
                yield {**base, "case": "inverted", "way": ways[minus],
                       "net": minus, "gain": gains[0], "reads": None}

            for goal, way in ways.items():
                net = nout
                for r in way:
                    net = next(n for n in comp_pins[r].values() if n != net)
                    move = max(level("gain", t, net) for t in tries)
                    if not SMALL <= move <= COPY or (
                            swapped and net == minus):
                        continue
                    therm = next((m["ref"] for m in fitted(net)
                                  if ntc(m["ref"])), None) or next(
                        (f"{m['ref']} pin {m['pin']}" for m in plugs(net)
                         if _SENSOR_NET.search(tail(net))), None)
                    reads = adc_on(net)
                    key = (net, tuple(way[:way.index(r) + 1]))
                    if not (therm or reads) or key in seen:
                        continue
                    seen[key] = True
                    yield {**base, "case": "sensor", "net": net,
                           "way": list(key[1]), "gain": move,
                           "therm": therm, "reads": reads,
                           "input": "+" if goal == plus else "-"}
    yield {"checked": checked, "unread": unread}


def _point(hit, ohms, comps):
    """A trip point as degrees for a thermistor on the board, else ohms."""
    if "." in hit["ntc"]:
        return f"{ohms / 1e3:.3g}k"
    text = f"{comps[hit['ntc']].get('value') or ''} " \
           f"{comps[hit['ntc']].get('mpn') or ''}".upper()
    got = adc_range._B.search(text)
    b = float(got.group(1) or got.group(2)) if got else adc_range.B_USUAL
    kelvin = 1 / (1 / 298.15 + math.log(ohms / hit["r25"]) / b)
    return f"{kelvin - 273.15:.1f} C"


def message(hit, comps):
    way = " + ".join(f"{r} ({comps[r].get('value')})" for r in hit["way"])
    leads = "lead" if len(hit["way"]) > 1 else "leads"
    head = (f"{hit['ref']} ({comps[hit['ref']].get('value')}): {way} {leads} "
            f"from the output (pin {hit['out']}, '{hit['out_net']}') to "
            f"'{hit['net']}'")
    at = ""
    if hit["trip"] and hit["release"]:
        at = (f" It switches at {_point(hit, hit['trip'], comps)} with the "
              f"output high and {_point(hit, hit['release'], comps)} with it "
              f"low.")
    if hit["case"] == "inverted":
        return (f"{head}, the - input (pin {hit['minus']}). The output moves "
                f"- further than + ({-hit['gain'] * 100:.1f}% of its swing), "
                f"so the comparator undoes its own switching and oscillates "
                f"near the threshold.{at} Take the feedback to the + input "
                f"(pin {hit['plus']}, '{hit['plus_net']}') only")
    what = " and ".join(x for x in (
        hit["therm"] and f"has the thermistor {hit['therm']}",
        hit["reads"] and f"is read by {hit['reads']}") if x)
    return (f"{head}, which {what}. Each time the output switches, that net "
            f"steps by {hit['gain'] * 100:.1f}% of the output's swing.{at} "
            f"Put a resistor between the sensor's net and the comparator's "
            f"{hit['input']} input, take the feedback to the comparator's side "
            f"of it, and raise the feedback resistor to keep the same gap "
            f"between the two points")
