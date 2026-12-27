"""analog_supply.py - netlist_audit's rule for an analog supply, reference or
PLL supply pin straight on a digital supply (#1639).

Digital switching current makes ripple on the supply it comes from. On an
ADC's reference pin that ripple is error, and on a PLL's supply it is jitter.
A ferrite bead, an inductor or a few ohms with a capacitor after it, or a
regulator of its own, keeps it out.

Two hits, each a "case":

- shared: the pin is on the same net as another chip's digital supply pin.
  Judged only where the board uses the analog side: a PLL supply always; a
  VDDA, AVDD, AVCC or VREF+ pin when the chip has a pin with an analog
  signal on it, by the net's name. The other chip must be a digital one: a
  pin named for digital supply (DVDD, VDDIO) or four or more port pins.
- bare: the pin has its own net, fed through a bead, inductor or resistor,
  and no capacitor to ground is on it.
"""
from __future__ import annotations

import re

import pin_contracts

_ANALOG = re.compile(r"^(VDDA|AVDD|AVCC|VCCA|ANA_?VDD|VDD_?ANA|VREF\+|VREFP|"
                     r"VREFH|AREF|ADC_AVDD|ADC_VREF)\d*$")
_PLL = re.compile(r"^(A?VDD_?A?_?PLL\w*|A?VCC_?A?_?PLL\w*|VDDPLL\w*|"
                  r"VCCPLL\w*|PLL_?A?V(DD|CC)\w*|VDD_?VCO\w*|VCC_?VCO\w*|"
                  r"VCO_?V(DD|CC)\w*|AVDD_?PLL\w*)$")
_SUPPLY = re.compile(r"^(VDD|VCC|DVDD|DVCC|VDD_?IO\d*|IOVDD|VDDIO\d*|"
                     r"VCC_?IO\d*|VCCIO\d*|VDD\d|VCC\d|VCCINT|VDD_?CORE)$")
_DIGITAL = re.compile(r"^(DVDD|DVCC|VDD_?IO|IOVDD|VCC_?IO|VCCINT)")
_PORT = re.compile(r"^(P[A-K]\d|GPIO\d|IO\d|IO_|GP\d|P\d)")
_IN = ("power_in", "passive", "unspecified", "input")
_SIGNAL = re.compile(r"(?<![A-Z])(ADC\w*|AIN\d*|[VI]_?SENSE?|[VI]SNS|ISNS\w*|"
                     r"NTC\d*|THERM\w*|MIC\w*|AUDIO\w*|VMEAS|IMEAS|IMON|"
                     r"SENSOR_?OUT)(?![A-Z])", re.I)


# a converter's own digital lines
_LOGIC = re.compile(r"(?<![A-Z])(N?CS|SCK|SCLK|CLK|MOSI|MISO|SDA|SCL|SDI|"
                    r"SDO|DIN|DOUT|N?DRDY|N?RDY|BUSY|CONV\w*|CNV|EN|INT|IRQ|"
                    r"N?RST|N?RESET|START|SYNC|ALERT|WS|LRCK|BCK|BCLK|MCLK|"
                    r"SD|DATA|OK|DET|SEL|TX|RX|BUTTON)(?![A-Z])", re.I)


def _name(m):
    f = re.sub(r"[~{}]", "", m.get("pinfunction") or "").upper().strip()
    return re.split(r"[/ ,(]", f)[0]


def findings(nets, comps, comp_pins, h):
    checked = 0

    def fitted(net):
        return [m for m in nets[net] if not m["ref"].startswith("#")
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    def far(m):
        pins = comp_pins.get(m["ref"], {})
        return next((n for p, n in pins.items() if p != m["pin"]), None) \
            if len(pins) == 2 else None

    def signal(ref):
        for n in sorted(set(comp_pins[ref].values())):
            tail = re.sub(r"[~{}]", "", n.rsplit("/", 1)[-1])
            if _SIGNAL.search(tail) and not _LOGIC.search(tail) \
                    and not n.startswith("unconnected-") \
                    and not h["supply"](n) and not h["is_ground"](n):
                return n
        return None

    def digital(ref):
        names = [_name(m) for n in set(comp_pins[ref].values())
                 for m in nets[n] if m["ref"] == ref]
        return any(_DIGITAL.match(x) for x in names) \
            or sum(bool(_PORT.match(x)) for x in names) >= 4

    for ref in sorted(comps):
        if not pin_contracts.is_ic(ref) or comps[ref].get("dnp"):
            continue
        told = set()
        for pin, net in sorted(comp_pins.get(ref, {}).items()):
            m = next(x for x in nets[net]
                     if x["ref"] == ref and x["pin"] == pin)
            name = _name(m)
            pll = bool(_PLL.match(name))
            if not (pll or _ANALOG.match(name)) or net in told \
                    or (m.get("pintype") or "").split("+")[0] not in _IN \
                    or net.startswith("unconnected-") or h["is_ground"](net):
                continue
            told.add(net)
            on = fitted(net)
            use = None if pll else signal(ref)
            checked += 1
            others = sorted({(x["ref"], x["pin"], _name(x)) for x in on
                             if x["ref"] != ref
                             and pin_contracts.is_ic(x["ref"])
                             and _SUPPLY.match(_name(x))
                             and digital(x["ref"])
                             and (x.get("pintype") or "").split("+")[0]
                             == "power_in"})
            if others:
                if pll or use:
                    yield {"case": "shared", "ref": ref, "pin": pin,
                           "name": name, "net": net, "pll": pll,
                           "use": use, "others": others}
                continue
            feed = [x["ref"] for x in on if h["part_kind"](x["ref"])
                    in ("L", "FB", "R") and far(x)
                    and h["supply"](far(x)) and not h["is_ground"](far(x))]
            if feed and not any(
                    h["part_kind"](x["ref"]) == "C" and far(x)
                    and h["is_ground"](far(x)) for x in on):
                yield {"case": "bare", "ref": ref, "pin": pin, "name": name,
                       "net": net, "feed": feed[0]}
    yield {"checked": checked}


def message(hit, comps):
    ref = hit["ref"]
    head = (f"{ref} ({comps[ref].get('value')}) pin {hit['pin']} "
            f"({hit['name']})")
    if hit["case"] == "bare":
        return (f"{head} is fed through {hit['feed']} on '{hit['net']}' with "
                f"no capacitor to ground after it, so {hit['feed']} filters "
                f"nothing. Put 100 nF, and 1 uF if the datasheet asks, from "
                f"the pin to ground")
    o = ", ".join(f"{r} {n}" for r, _, n in hit["others"][:3])
    why = ("Ripple on a PLL's supply is jitter on its clock" if hit["pll"]
           else f"'{hit['use']}' is an analog line of the same chip, and "
                f"their switching ripple shows up on it")
    return (f"{head} is straight on '{hit['net']}' with the digital supply "
            f"of {o}. {why}. Feed the pin through a ferrite bead or a few "
            f"ohms, with 1 uF and 100 nF after it")
