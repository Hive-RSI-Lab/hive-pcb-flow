"""adc_range.py - netlist_audit's rule for a divider or thermistor whose
middle doesn't fit the ADC pin that reads it (#1639).

adc_divider_range, two cases:

- over: the middle goes above the ADC's reference at the top net's highest
  voltage, or at one end of a thermistor's temperature range. Readings stop
  at full scale there.
- small: a divider's highest reading is under 20% of full scale, or a
  thermistor's reading moves less than 20% of full scale from cold to hot.
  Most of the ADC's codes are never used.

A divider's own swing isn't held to 20%: a 3.0 to 4.2 V cell halved into a
3.3 V ADC moves 18% and is an ordinary design.

The middle: a net with resistors to ground and to one net of known voltage,
which an ADC pin is on or behind one series resistor. Resistors in a chain
count as one. A port pin whose name doesn't say it has an ADC (an ESP32's
IO7) counts when the net has a thermistor or an analog name (NTC, VSENSE).

The top net's highest voltage is constraints `voltages` max, else 5.5 V for
USB VBUS, else its nominal volts. A thermistor (TH, RT or NTC in the
reference, or a resistor with NTC in its value) has R25 from its value and B
from its value or part number, else 3950 K; its range is constraints
`analog` temp_min_c and temp_max_c, else 0 to 85 C. The message says which
were assumed. R(T) = R25 x exp(B x (1/T - 1/298.15)).

The reference is the volts on the chip's VREF+ pin, else VDDA or AVDD, else
VDD. "small" is judged on a microcontroller only, because a separate ADC
chip can have a gain stage. A resistor pair fed from the reference itself is
a strap or a board ID, whose level is fixed, and isn't judged.
"""
from __future__ import annotations

import math
import re

import periph_pins
import pin_contracts
import pin_functions as pf

LOW_SHARE = 0.20
OVER = 1.005
T_COLD, T_HOT, B_USUAL = 0.0, 85.0, 3950.0
_NTC_REF = re.compile(r"^(TH|RT|NTC)\d")
_NTC = re.compile(r"\bNTC|THERMISTOR", re.I)
# a note that says what a plain resistor is for: 22k 1% (NTC top)
_NOTE = re.compile(r"\((?!(?:NTC|THERMISTOR|B?[\d.]+[kK%]*(?![\d.])|[\s,/=]|B)+\))[^)]*\)",
                   re.I)
_B = re.compile(r"(?<![A-Z0-9])B\s*(?:25/\d+)?\s*[=:]?\s*([2-5]\d{3})(?!\d)|"
                r"(?<!\d)([2-5]\d{3})\s?K(?![A-Z0-9])")
_ADC_NAME = re.compile(r"(?<![A-Z])(ADC\d*|AIN\d*|AN\d+)(?![A-Z])", re.I)
_PORT = re.compile(r"^(P[A-K]\d|GPIO_?\d|IO_?\d|GP\d|P\d)")
_REFS = (re.compile(r"^(VREF\+?|VREFP|VREFH|AREF|ADC_?VREF)\d*$"),
         re.compile(r"^(VDDA|AVDD|AVCC|VCCA|ADC_AVDD|VDD_?ANA)\d*$"),
         re.compile(r"^(VDD|VCC|3V3|VDD33|VDD3P3|IOVDD|VDDIO|VDD_?IO|DVDD)"
                    r"\d*$"))


def _name(m):
    return re.split(r"[ ,(]", re.sub(r"[~{}]", "", m.get("pinfunction")
                                     or "").upper().strip())[0]


def ntc_ohms(r25, b, t_c):
    return r25 * math.exp(b * (1 / (t_c + 273.15) - 1 / 298.15))


def readers(nets, comps, comp_pins, symdir):
    """(fitted, ntc, adc_pin): the fitted pins of a net, whether a part is a
    thermistor, and the ADC pin on a net. comparator_feedback uses them too."""
    def fitted(net):
        return [m for m in nets[net] if not m["ref"].startswith(("#", "TP"))
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    def ntc(ref):
        c = comps.get(ref) or {}
        text = " ".join(str(x or "") for x in (c.get("value"), c.get("mpn"),
                                               *(c.get("libsource") or ())))
        return bool(_NTC_REF.match(ref)
                    or re.match(r"^R\d", ref) and _NTC.search(_NOTE.sub("", text)))

    def adc_pin(net, analog):
        for m in fitted(net):
            ref = m["ref"]
            if not pin_contracts.is_ic(ref) or (m.get("pintype") or
                                                "").split("+")[0] in (
                    "output", "power_in", "power_out", "no_connect"):
                continue
            func = m.get("pinfunction") or ""
            c = comps.get(ref) or {}
            got = pf.part_functions(
                [c.get("value"), c.get("mpn"),
                 (c.get("libsource") or ("", ""))[1]], symdir) \
                if symdir else None
            port = pf._PORT.match(func)
            alts = got[1].get(port.group(1).upper(), ()) \
                if got and port else ()
            if any(periph_pins._ADC_FN.match(a) for a in alts) \
                    or _ADC_NAME.search(func) \
                    or analog and not alts and _PORT.match(_name(m)):
                return ref, m["pin"], func
        return None

    return fitted, ntc, adc_pin


def findings(nets, comps, comp_pins, h, symdir, entries=None):
    """Yield hits, then {'checked': n}, middles judged. h: rails (nominal
    volts), tops (highest volts), ohms, part_kind, is_ground, supply."""
    checked = 0
    temps = {e.get("net"): e for e in entries or []}
    fitted, ntc, adc_pin = readers(nets, comps, comp_pins, symdir)

    def is_r(ref):
        return len(comp_pins.get(ref, {})) == 2 and (
            h["part_kind"](ref) == "R" or ntc(ref))

    def ends(net):
        return h["is_ground"](net) or net in h["rails"]

    def chain(m, net):
        """(refs, far net) following resistors in a row away from NET."""
        refs, ref, pin = [m["ref"]], m["ref"], m["pin"]
        while True:
            far = next((n for p, n in comp_pins[ref].items() if p != pin),
                       net)
            on = [x for x in fitted(far)
                  if h["part_kind"](x["ref"]) != "C" and x["ref"] != ref]
            if ends(far) or len(refs) > 8 or len(on) != 1 \
                    or not is_r(on[0]["ref"]) or on[0]["ref"] in refs:
                return refs, far
            ref, pin = on[0]["ref"], on[0]["pin"]
            refs.append(ref)

    def reference(ref):
        """(volts, pin name) of REF's ADC reference, None when unknown."""
        mine = [(_name(m), n) for n in set(comp_pins[ref].values())
                for m in nets[n] if m["ref"] == ref]
        for pat in _REFS:
            hit = {(round(h["rails"][n], 3), f) for f, n in mine
                   if pat.match(f) and h["rails"].get(n, 0) > 0}
            if len({v for v, _ in hit}) == 1:
                return min(hit)
            if any(pat.match(f) for f, n in mine):
                return None
        return None

    def micro(ref):
        return sum(bool(_PORT.match(_name(m)))
                   for n in set(comp_pins[ref].values())
                   for m in nets[n] if m["ref"] == ref) >= 4

    for net in sorted(nets):
        tail = net.rsplit("/", 1)[-1]
        if net.startswith("unconnected-") or ends(net) or h["supply"](net) \
                or periph_pins._DIGITAL_NET.search(tail):
            continue
        res = [m for m in fitted(net) if is_r(m["ref"])]
        if len(res) < 2:
            continue
        low, high, side, odd = [], {}, [], False
        for m in res:
            refs, far = chain(m, net)
            if h["is_ground"](far):
                low.append(refs)
            elif h["rails"].get(far, 0) > 0:
                high.setdefault(far, []).append(refs)
            elif far != net and len(refs) == 1 and all(
                    h["part_kind"](x["ref"]) in ("C", "D")
                    or pin_contracts.is_ic(x["ref"]) or x["ref"] == m["ref"]
                    for x in fitted(far)):
                side.append(far)
            else:
                odd = True
        if odd or not low or len(high) != 1:
            continue
        analog = bool(periph_pins._ANALOG_NET.search(tail)) or any(
            ntc(m["ref"]) for m in res)
        read = next((x for n in (net, *side) for x in [adc_pin(n, analog)]
                     if x), None)
        if not read or any((m.get("pintype") or "").split("+")[0] in (
                "output", "power_out", "open_collector")
                for n in (net, *side) for m in fitted(n)):
            continue
        ref, pin, func = read
        scale = reference(ref)
        (top, highs), = high.items()
        strings = [*low, *highs]
        parts = [r for refs in strings for r in refs]
        therm = [r for r in parts if ntc(r)]
        vals = {r: h["ohms"](r) for r in parts}
        if not scale or len(therm) > 1 or any(not x for x in vals.values()) \
                or not therm and top in {
                    n for n in comp_pins[ref].values()
                    if h["rails"].get(n) == scale[0]}:
            continue
        checked += 1

        def middle(volts, t_c=None, b=None):
            def ohms(refs):
                return sum(ntc_ohms(vals[r], b, t_c) if r in therm
                           else vals[r] for r in refs)
            g_low = sum(1 / ohms(x) for x in low)
            g_high = sum(1 / ohms(x) for x in highs)
            return volts * g_high / (g_low + g_high)
        volts = max(h["tops"].get(top, 0), h["rails"][top])
        hit = {"net": net, "ref": ref, "pin": pin, "func": func, "top": top,
               "volts": volts, "vref": scale[0], "ref_pin": scale[1],
               "low": [r for x in low for r in x],
               "high": [r for x in highs for r in x], "ntc": None}
        if therm:
            c, e = comps[therm[0]], temps.get(net) or {}
            text = f"{c.get('value') or ''} {c.get('mpn') or ''}".upper()
            got = _B.search(text)
            b = float(got.group(1) or got.group(2)) if got else B_USUAL
            cold = e.get("temp_min_c", T_COLD)
            hot = e.get("temp_max_c", T_HOT)
            if cold >= hot:
                continue
            # the middle against an ADC run from the same rail doesn't move
            # with the rail, so both are taken at nominal
            same = scale[0] == h["rails"][top]
            at = [middle(h["rails"][top] if same else volts, t, b)
                  for t in (cold, hot)]
            hit.update(ntc=therm[0], b=b, b_read=bool(got), cold=cold,
                       hot=hot, stated={"temp_min_c", "temp_max_c"} <= set(e),
                       at=at)
            peak, use = max(at), abs(at[0] - at[1])
        else:
            peak = use = middle(volts)
        hit.update(peak=peak, use=use)
        if peak > scale[0] * OVER:
            yield {**hit, "case": "over"}
        elif use < LOW_SHARE * scale[0] and micro(ref):
            yield {**hit, "case": "small"}
    yield {"checked": checked}


def message(hit, comps):
    def named(refs):
        return " + ".join(f"{r} ({comps[r].get('value')})" for r in refs[:4])
    pin = f"{hit['ref']} pin {hit['pin']}" + (
        f" ({hit['func']})" if hit["func"] else "")
    full = f"{hit['vref']:g} V ({hit['ref_pin']})"
    pair = (f"{named(hit['high'])} to '{hit['top']}' and "
            f"{named(hit['low'])} to ground")
    if hit["ntc"]:
        guess = [] if hit["b_read"] else [f"B {hit['b']:g} K"]
        if not hit["stated"]:
            guess.append(f"{hit['cold']:g} to {hit['hot']:g} C")
        note = (f" Assumed here: {' and '.join(guess)}; constraints `analog` "
                f"takes the range as temp_min_c and temp_max_c."
                if guess else "")
        head = (f"'{hit['net']}' at {pin}: {pair} give {hit['at'][0]:.2f} V "
                f"at {hit['cold']:g} C and {hit['at'][1]:.2f} V at "
                f"{hit['hot']:g} C")
        if hit["case"] == "over":
            return (f"{head}. The ADC reads up to {full}, so part of the "
                    f"range reads as full scale. Feed the thermistor from "
                    f"the ADC's reference.{note}")
        return (f"{head}, {hit['use'] / hit['vref'] * 100:.0f}% of the ADC's "
                f"{full}. Use a fixed resistor near the thermistor's own "
                f"resistance in the middle of that range.{note}")
    head = (f"'{hit['net']}' at {pin}: {pair} give {hit['peak']:.2f} V with "
            f"'{hit['top']}' at {hit['volts']:g} V")
    if hit["case"] == "over":
        return (f"{head}. The ADC reads up to {full}, so everything above "
                f"{hit['volts'] * hit['vref'] / hit['peak']:.3g} V reads the "
                f"same. Divide by {hit['volts'] / hit['vref']:.2g} or more")
    return (f"{head}, {hit['use'] / hit['vref'] * 100:.0f}% of the ADC's "
            f"{full}, so most of its codes are never used. Divide less, or "
            f"state the highest voltage in constraints `voltages` max if "
            f"'{hit['top']}' goes higher than this")
