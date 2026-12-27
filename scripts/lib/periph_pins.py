"""periph_pins.py - netlist_audit's rules for an STM32's analog pins and its
serial blocks (#1639).

ERC sees a bidirectional pin and passes. Three findings, each read from the
alternate functions KiCad's own stock symbol lists (pin_functions.py), so
only STM32 parts with a stock symbol are judged:

- mcu_adc_channel: a net that carries an analog level (a divider's middle
  with nothing driving it, or a name with ADC, NTC, VSENSE or ISENSE in it)
  is on a port with no ADC, comparator or op-amp input.
- mcu_periph_split: the lines of one bus (I2C's SDA and SCL, SPI's SCK, MOSI
  and MISO, a UART's TX and RX) are each on a pin with the function, but no
  one block of the chip has all of them.
- mcu_periph_clash: two buses each fit a block, but the chip has too few
  blocks for both at once, on the pins they were given.

A pin constraints `pin_modes` declares io, output, gpio or od is left out,
and so is a net on two of the chip's own pins.
"""
from __future__ import annotations

import re

import pin_functions as pf

# ADC1_EXTI11 is a trigger, not a channel
_ANALOG_FN = re.compile(r"^((ADC|SDADC)\w*_(A?IN|VIN)|DFSDM|"
                        r"COMP\d*_IN|OPAMP\d*_VIN|TSC|DAC)", re.I)
_ADC_FN = re.compile(r"^(SD)?ADC\w*_(A?IN|VIN)", re.I)
_VBUS_FN = re.compile(r"_VBUS$")
_ANALOG_NET = re.compile(
    r"(?<![A-Z])(ADC\d*|AIN\d*|NTC\d*|THERMISTOR|[VI]_?SENSE?|[VI]_?SNS|"
    r"[VI]_?MEAS|[VI]MON|CURRENT_?SENSE)(?![A-Z])", re.I)
# an ADC chip's own digital lines, and a comparator's or switch's
_DIGITAL_NET = re.compile(
    r"(?<![A-Z])(CS|NCS|SCK|SCLK|CLK|MOSI|MISO|SDA|SCL|SDI|SDO|DIN|DOUT|DRDY|"
    r"RDY|BUSY|CONV\w*|CNV|EN|INT|IRQ|RST|RESET|START|SYNC|ALERT|FAULT|PDN|"
    r"PWDN|OVR|OK|DET|SEL|TX|RX|WS|BCK|LRCK|MCLK|DATA|D\d+)(?![A-Z])", re.I)
_LINES = {"i2c": ("SDA", "SCL"), "spi": ("SCK", "MOSI", "MISO"),
          "uart": ("TX", "RX")}
_BLOCK = {
    "SDA": re.compile(r"^(I2C\d+|FMPI2C\d+|I3C\d+)_SDA"),
    "SCL": re.compile(r"^(I2C\d+|FMPI2C\d+|I3C\d+)_SCL"),
    "SCK": re.compile(r"^(SPI\d+)_SCK"),
    "MOSI": re.compile(r"^(SPI\d+)_MOSI"),
    "MISO": re.compile(r"^(SPI\d+)_MISO"),
    "TX": re.compile(r"^(L?PU?S?ART\d+|U?S?ART\d+)_[TR]XD?$"),
    "RX": re.compile(r"^(L?PU?S?ART\d+|U?S?ART\d+)_[TR]XD?$"),
}
_SCK = re.compile(r"^(?:SPI\d*)?(SCLK|SCK)\d*$")
_SPI_LINE = re.compile(r"QSPI|QUADSPI|OCTOSPI|FLASH|SDMMC|SDIO|I2S|SAI|TFT|"
                       r"LCD|DISPLAY", re.I)


def _role(net):
    got = pf.net_role(net)
    if got:
        return got
    words = pf._TOKEN.findall(net.rsplit("/", 1)[-1].upper())
    while len(words) > 1 and pf._TRAIL.match(words[-1]):
        words.pop()
    if words and _SCK.match(words[-1]) and not set(words) & pf._SOFT:
        return "SCK", "_".join(words[:-1])
    return None


def _assign(groups):
    """The first group with no block left when each takes one of its own, and
    the groups that took its blocks; None when all fit."""
    held = {}

    def seat(g, tried):
        for b in sorted(groups[g]):
            if b in tried:
                continue
            tried.add(b)
            if b not in held or seat(held[b], tried):
                held[b] = g
                return True
        return False

    for g in sorted(groups):
        tried = set()
        if not seat(g, tried):
            return g, sorted({held[b] for b in tried})
    return None


def _divider(net, nets, comps, comp_pins, h, ref):
    """True when NET is a divider's middle that only REF reads: a resistor to
    ground, a resistor to a supply or a connector's net, no driver."""
    low = high = 0
    for m in nets[net]:
        if m["ref"] == ref or (comps.get(m["ref"]) or {}).get("dnp"):
            continue
        pins = comp_pins.get(m["ref"], {})
        kind = h["part_kind"](m["ref"])
        if kind == "R" and len(pins) == 2:
            far = next((n for p, n in pins.items() if p != m["pin"]), net)
            if h["is_ground"](far):
                low += 1
            elif h["supply"](far):
                high += 1
        elif kind not in ("C", "TP") and not m["ref"].startswith("TP"):
            return False
    return bool(low and high)


def findings(nets, comps, comp_pins, h, symdir, pin_modes=None):
    checked = 0
    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        got = None if comp.get("dnp") else pf.part_functions(
            [comp.get("value"), comp.get("mpn"), lib[1]], symdir)
        if not got:
            continue
        checked += 1
        stock, ports = got
        modes = {str(k).upper(): str(x).lower() for k, x in
                 ((pin_modes or {}).get(ref) or {}).items()}
        mine, count = [], {}
        for num, net in sorted(comp_pins.get(ref, {}).items()):
            func = next((m.get("pinfunction") for m in nets[net]
                         if m["ref"] == ref and m["pin"] == num), "") or ""
            m = pf._PORT.match(func)
            if m and ports.get(m.group(1).upper()):
                port = m.group(1).upper()
                count[net] = count.get(net, 0) + 1
                if modes.get(port) not in pf._SOFT_MODES \
                        and modes.get(str(num)) not in pf._SOFT_MODES:
                    mine.append((str(num), port, net))
        mine = [x for x in mine if count[x[2]] == 1
                and not x[2].startswith("unconnected-")
                and not h["supply"](x[2]) and not h["is_ground"](x[2])]
        has_adc = any(_ANALOG_FN.match(a) for p in ports.values() for a in p)
        for num, port, net in mine:
            tail = net.rsplit("/", 1)[-1]
            if not has_adc or any(_ANALOG_FN.match(a) or _VBUS_FN.search(a)
                                  for a in ports[port]):
                continue
            mid = _divider(net, nets, comps, comp_pins, h, ref)
            named = _ANALOG_NET.search(tail) and not _DIGITAL_NET.search(tail)
            driven = any(m["ref"] != ref and (m.get("pintype") or "").split(
                "+")[0] in ("open_collector",) for m in nets[net])
            if driven or not (mid or named):
                continue
            yield {"kind": "mcu_adc_channel", "ref": ref, "pin": num,
                   "port": port, "net": net, "stock": stock, "mid": mid,
                   "free": sorted({p for n, p, x in mine if p != port and any(
                       _ADC_FN.match(a) for a in ports[p])})}
        buses = {}
        for num, port, net in mine:
            role = _role(net)
            if not role:
                continue
            fam = next(f for f, ls in _LINES.items() if role[0] in ls)
            if fam == "spi" and _SPI_LINE.search(net):
                continue
            has = {m.group(1) for a in ports[port]
                   for m in [_BLOCK[role[0]].match(a)] if m}
            if has:
                buses.setdefault((fam, role[1]), {}).setdefault(
                    role[0], []).append((num, port, net, has))
        fits = {}
        for (fam, stem), lines in sorted(buses.items()):
            if len(lines) < 2 or any(len(x) > 1 for x in lines.values()):
                continue
            rows = [lines[r][0] for r in _LINES[fam] if r in lines]
            both = set.intersection(*(x[3] for x in rows))
            if both:
                fits.setdefault(fam, {})[stem] = (both, rows)
            else:
                yield {"kind": "mcu_periph_split", "ref": ref, "fam": fam,
                       "stock": stock, "net": rows[0][2], "rows": rows}
        for fam, groups in sorted(fits.items()):
            bad = _assign({s: g[0] for s, g in groups.items()})
            if bad:
                yield {"kind": "mcu_periph_clash", "ref": ref, "fam": fam,
                       "stock": stock, "net": groups[bad[0]][1][0][2],
                       "rows": groups[bad[0]][1],
                       "blocks": sorted(groups[bad[0]][0]),
                       "with": [(s, groups[s][1]) for s in bad[1]]}
    yield {"checked": checked}


_CALL = {"i2c": "I2C", "spi": "SPI", "uart": "UART"}


def message(hit, value):
    ref = hit["ref"]
    src = (f" (alternate functions as KiCad's stock symbol {hit['stock']} "
           f"lists them)")
    if hit["kind"] == "mcu_adc_channel":
        what = "a divider's middle" if hit["mid"] else "an analog line"
        more = (f". Used pins of {ref} that have one: "
                f"{', '.join(hit['free'][:6])}" if hit["free"] else "")
        return (f"'{hit['net']}', {what}, is on {ref} ({value}) {hit['port']} "
                f"(pin {hit['pin']}), which has no ADC input{src}. The chip "
                f"can read it only as high or low{more}. Move it to a pin "
                f"with an ADC channel, or, if high or low is all you need, "
                f"state the pin in constraints `pin_modes` (io)")
    if hit["kind"] == "mcu_periph_split":
        each = ", ".join(f"'{n}' on {p} ({'/'.join(sorted(b))})"
                         for _, p, n, b in hit["rows"])
        return (f"{ref} ({value}): no one {_CALL[hit['fam']]} block has all "
                f"the lines of this bus: {each}{src}. Move the lines to pins "
                f"of one block, or, if firmware makes the bus in software, "
                f"state the pins in constraints `pin_modes` (io)")
    other = "; ".join(", ".join(f"'{r[2]}' on {r[1]}" for r in rows)
                      for _, rows in hit["with"])
    mine = ", ".join(f"'{r[2]}' on {r[1]}" for r in hit["rows"])
    return (f"{ref} ({value}): {mine} fit only {'/'.join(hit['blocks'])}, "
            f"and {other} need{'s' if len(hit['with']) == 1 else ''} the "
            f"same{src}. The two can't run at the same time. Move one to "
            f"pins of another block")
