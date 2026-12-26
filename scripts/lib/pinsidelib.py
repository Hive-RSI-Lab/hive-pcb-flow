"""pinsidelib - do a chip's port pins leave on the side their nets go? (#2103)

A router stalled at the same count on two placements of one board. Of the 22
links it could not close that began at the microcontroller, 15 left the chip on
the side facing away from the part they went to. No placement mends that, but
a plain port pin can be traded for one on the other side, and that is free
until the firmware's pin table is fixed.

For each chip with MIN_PORTS or more port pins (PA3, GPIO12, P07):

  pins_wrong_side   MIN_WRONG or more plain nets whose far ends all lie past
                    the opposite side of the chip. `swaps` gives each a free
                    pin on a side that faces its part, or another plain net to
                    trade with. A net that needs one of a few pins (ADC, clock,
                    USB, debug, a serial bus, a timer) is listed in `fixed`
                    and gets no swap. So is a net on a boot-strap pin.
  expander_far      an I/O expander most of whose nets end more than FAR_MM
                    away, where another place would shorten its lines by
                    GAIN or more, the bus counted. `to` is that place.

What a net needs is read from its name, the pins it reaches and the parts on
it, as the board has no other word on it. A ball grid is not judged: every net
leaves it through a via, so a ball has no side.
"""
from __future__ import annotations

import functools
import math
import re
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import bgalib
import checklib

KINDS = ("pins_wrong_side", "expander_far")
SOURCE = "pinsidelib"
MIN_PORTS = 8       # port pins that make a chip a microcontroller or expander
MIN_WRONG = 4       # plain nets on the wrong side worth a pin-table change
PAST_MM = 1.0       # mm past the opposite side before an end counts
LONG = 1.2          # a pad this much longer than wide points at its side
RAIL_PADS = 13      # a net with this many pads is a rail
FAR_MM = 20.0       # an expander's line longer than this is a long one
MIN_LINES = 4       # expander lines needed to judge where it sits
GAIN = 0.3          # share of its line length a better place must save
REF = Path(__file__).resolve().parents[2] / "reference"

_PORT = re.compile(r"^(P[A-K]_?\d{1,2}|P\d[._]?\d{1,2}|GPIO_?\d+|IO_?\d+(?:_\d)?"
                   r"|GP[AB]?\d+)(?![A-Z0-9])", re.I)
_EXPANDER = re.compile(r"(TCA|PCA|PCAL|XL)95[0-9]{2}|TCA64|PC[AF]857|MCP230"
                       r"|AW9523", re.I)
_SIDES = {"west": (-1, 0), "east": (1, 0), "north": (0, -1), "south": (0, 1)}
_FIXED = {
    "analog": "ADC DAC AIN SENSE ISENSE VSENSE ISNS VSNS VMON IMON NTC THERM",
    "clock": "XIN XOUT XTAL OSC CLK MCLK CLKIN CLKOUT",
    "USB": "USB DP DM",
    "debug": "SWDIO SWCLK SWO SWD JTAG TDI TDO TMS TCK",
    "flash": "QSPI FLASH PSRAM",
    "SPI": "SPI MOSI MISO SCK SCLK SDI SDO COPI CIPO",
    "I2C": "I2C SDA SCL SMB SMBUS PMBUS",
    "serial": "UART USART TX RX TXD RXD RTS CTS CAN I2S BCLK LRCK WS DIN DOUT"
              " SDIO SDMMC CMD DAT ETH RMII MDC MDIO",
    "timer": "PWM TACH ENC ENCA ENCB TIM INH BUZ BUZZER",
    "boot strap": "BOOT STRAP",
}
_NEED = {w: k for k, ws in _FIXED.items() for w in ws.split()}
_PLAIN = set("""EN ENABLE PG PGOOD POK RST RESET NRST RSTN INT IRQ INTL FAULT
 FLT LED SEL DET PRSNT PRS PRES LOS DIS ALERT BUSY RDY READY SW BTN BUTTON KEY
 CS NCS CSN SS NSS STATUS STAT DIR MODE SHDN SLEEP WAKE WP HOLD ABS LOCK DONE
 RELAY ON OFF DISABLE TXDIS TXFAULT RXLOS TXEN""".split())
_RAIL = re.compile(r"(^|/)([ADPS]?GND|\+\d|V(CC|DD|SS)\w*$)", re.I)
_XTAL = re.compile(r"^(Y|XTAL)\d", re.I)


def port_name(pad) -> str | None:
    """'PA9' from 'PA9/USART1_TX', None for a pin that is no port."""
    m = _PORT.match((pad.pinfunction or "").strip())
    return m.group(1).upper() if m else None


def _words(name: str) -> list[str]:
    """'/mcu/FAN1_TACH' -> ['FAN', 'TACH']."""
    parts = re.split(r"[^A-Za-z0-9+\-]+", (name or "").rsplit("/", 1)[-1])
    out = [re.sub(r"^D[+]$", "DP", re.sub(r"^D-$", "DM", p.upper()))
           for p in parts]
    return [w for w in (p.strip("+-").rstrip("0123456789") or p for p in out)
            if w]


def needs(names) -> str | None:
    """What kind of pin a net of these names needs, or None for a plain one.
    The last word that says anything decides (LED_PWM, USB_EN); then a word
    for a plain line anywhere in the name; then one for a special pin."""
    kinds = []
    for n in names:
        ws = _words(n)
        if ws and ws[-1] in _PLAIN:
            return None
        if ws and ws[-1] in _NEED:
            return _NEED[ws[-1]]
        if set(ws) & _PLAIN:
            return None
        kinds += [_NEED[w] for w in ws if w in _NEED]
    return kinds[0] if kinds else None


@functools.lru_cache(maxsize=1)
def _tables() -> tuple[list, list]:
    import yaml

    def load(name):
        doc = yaml.safe_load((REF / name).read_text(encoding="utf-8")) or {}
        return doc.get("mcus") or []
    return load("reset_states.yaml"), load("mcu_pins.yaml")


def _canon(name: str) -> str:
    return re.sub(r"^(?:GPIO|IO|GP)_?(\d+)$", r"IO\1", name.upper())


def reserved(texts) -> dict[str, str]:
    """{port: why} for the chip's pins no plain net should be moved to or from:
    boot straps, debug pins and pins it can only read."""
    straps, pins = _tables()

    def rows(table):
        for text in texts:
            hit = [r for r in table if r.get("match")
                   and re.search(r["match"], text or "", re.I)]
            if hit:
                return hit
        return []
    out = {}
    if any(re.match(r"STM32", t or "", re.I) for t in texts):
        out.update(PA13="debug", PA14="debug")      # SWDIO and SWCLK
    for r in rows(straps):
        out.update({_canon(p): "boot strap" for p in r.get("straps") or {}})
    for r in rows(pins):
        out.update({_canon(p): "debug" for p in (r.get("debug") or {}).values()})
        out.update({_canon(p): "input only" for p in r.get("input_only") or []})
        out.update({_canon(p): "boot strap" for p in r.get("shared") or {}})
    return out


class _Nets:
    """What each net reaches, series resistors followed once."""

    def __init__(self, bg, rails=frozenset()):
        self.by_net, self.by_ref = defaultdict(list), defaultdict(list)
        for p in bg.pads_of():
            self.by_ref[p.ref].append(p)
            if p.net:
                self.by_net[p.net].append(p)
        self.count = {r: len({q.number for q in ps})
                      for r, ps in self.by_ref.items()}
        self.rails = set(rails)

    def rail(self, net) -> bool:
        return (not net or net in self.rails
                or len(self.by_net[net]) >= RAIL_PADS
                or bool(_RAIL.search(net)))

    def _passive(self, ref) -> bool:
        return self.count[ref] == 2 and bool(re.match(r"(R|C|L|FB)\d", ref))

    def reach(self, net: str, ref: str) -> tuple[list, list[str], str | None]:
        """(far pads, names of the nets read, what the parts say it needs)."""
        names, series, shunt = [net], [], 0
        far = []
        for p in self.by_net[net]:
            if p.ref == ref or self.count[p.ref] < 2:
                continue            # its own pin, a test point
            if not self._passive(p.ref):
                far.append(p)
                continue
            other = next((q.net for q in self.by_ref[p.ref]
                          if q.net != net), None)
            if self.rail(other):
                shunt += 1
            elif p.ref.startswith("R") or p.ref.startswith("FB"):
                series.append((p, other))
        if not far:
            for p, other in series:
                ends = [q for q in self.by_net[other] if q.ref != p.ref
                        and q.ref != ref and self.count[q.ref] > 1
                        and not self._passive(q.ref)]
                if ends:
                    far += ends
                    names.append(other)
        bigger = [p for p in far if self.count[p.ref] > 2]
        far = bigger or far
        if not far and shunt >= 2:
            # a divider or a filter with nothing else on it is read as a level
            far = [p for p in self.by_net[net]
                   if p.ref != ref and p.ref.startswith("R")]
            return far, names, "analog"
        if any(_XTAL.match(p.ref) for p in far):
            return far, names, "clock"
        return far, names, None


class _Chip:
    """The chip's pads in its own frame, with the side each leaves on."""

    def __init__(self, bg, ref: str, pads):
        fp = bg.footprints.get(ref, {})
        self.ref = ref
        self.at, self.angle = fp.get("at") or (0, 0), fp.get("angle") or 0.0
        self.text = [str(fp.get("value") or ""), str(fp.get("lib") or "")]
        pts = [self.loc(p.center) for p in pads]
        self.x = min(x for x, _ in pts), max(x for x, _ in pts)
        self.y = min(y for _, y in pts), max(y for _, y in pts)
        gaps = [self._gaps(p) for p in pads]
        self.row = {s: sum(g[s] < 0.1 for g in gaps) for s in _SIDES}

    def loc(self, pt):
        return bgalib._local(SimpleNamespace(center=pt), self.at, self.angle)

    def _gaps(self, pad) -> dict[str, float]:
        """How far a pad is from each edge of the pad field."""
        x, y = self.loc(pad.center)
        return {"west": round(x - self.x[0], 3),
                "east": round(self.x[1] - x, 3),
                "north": round(y - self.y[0], 3),
                "south": round(self.y[1] - y, 3)}

    def side(self, pad) -> str:
        """The side a pad leaves on: the way a long pad points, else the edge
        it is nearest to, else (a corner) the edge with more pads."""
        gap = self._gaps(pad)
        w, h = pad.size
        if max(w, h) >= LONG * min(w, h):
            turn = round(((pad.angle - self.angle) % 180) / 90) % 2
            flat = (w > h) != bool(turn)
            gap = {s: g for s, g in gap.items()
                   if (s in ("west", "east")) == flat}
        return min(gap, key=lambda s: (gap[s], -self.row[s]))

    def wrong(self, side: str, far) -> bool:
        """True when every far end lies past the opposite side, more across
        the chip than along it."""
        nx, ny = _SIDES[side]
        for p in far:
            x, y = self.loc(p.center)
            if nx:
                past = self.x[0] - x if nx > 0 else x - self.x[1]
                along = max(self.y[0] - y, y - self.y[1], 0)
            else:
                past = self.y[0] - y if ny > 0 else y - self.y[1]
                along = max(self.x[0] - x, x - self.x[1], 0)
            if past < PAST_MM or along > past:
                return False
        return bool(far)

    def board_side(self, side: str) -> str:
        """The side's name on the board, the chip's turn counted."""
        nx, ny = _SIDES[side]
        a = math.radians(self.angle)
        v = (nx * math.cos(a) + ny * math.sin(a),
             -nx * math.sin(a) + ny * math.cos(a))
        return max(_SIDES, key=lambda s: _SIDES[s][0] * v[0]
                   + _SIDES[s][1] * v[1])


_OPPOSITE = {"west": "east", "east": "west", "north": "south",
             "south": "north"}


def _length(pad, far) -> float:
    return min(math.dist(pad.center, q.center) for q in far)


def _swaps(chip: _Chip, wrong: list[dict], free: list, plain: list[dict]
           ) -> list[dict]:
    """A better pin for each net of `wrong`: a free one, one another wrong net
    leaves, or that of a plain net which is no worse off on the pin it gets.
    The pins are shared out for the least total length."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    if not wrong:
        return []
    seats = [(p, None) for p in free] + [(w["pad"], w["net"]) for w in wrong]
    stay = 1e4
    cost = np.full((len(wrong), len(seats)), 1e7)
    for i, w in enumerate(wrong):
        for j, (pad, _net) in enumerate(seats):
            if pad is w["pad"]:
                cost[i, j] = stay
            elif not chip.wrong(chip.side(pad), w["far"]):
                cost[i, j] = _length(pad, w["far"])
    out, left = [], []
    for i, j in zip(*linear_sum_assignment(cost)):
        w, (pad, _net) = wrong[i], seats[j]
        (out if cost[i, j] < stay else left).append((w, pad, None))
    taken = set()
    for w, _pad, _ in left:
        best = None
        for m in plain:
            if m["net"] in taken or chip.wrong(chip.side(m["pad"]), w["far"]) \
                    or chip.wrong(chip.side(w["pad"]), m["far"]):
                continue
            gain = (_length(w["pad"], w["far"]) + _length(m["pad"], m["far"])
                    - _length(m["pad"], w["far"]) - _length(w["pad"], m["far"]))
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, m)
        if best:
            m = best[1]
            taken.add(m["net"])
            out += [(w, m["pad"], m["net"]), (m, w["pad"], w["net"])]
    return [{"net": w["net"], "from": w["pin"], "to": _pin(pad),
             **({"with": other} if other else {})}
            for w, pad, other in sorted(out, key=lambda s: s[0]["net"])]


def _pin(pad) -> str:
    return f"{port_name(pad)} (pad {pad.number})"


def _chip_rows(chip: _Chip, nets: _Nets, ports: list, expander: bool):
    """(wrong, fixed, plain, free) of the chip's port pins."""
    held = {} if expander else reserved(chip.text)
    wrong, fixed, plain, free = [], [], [], []
    for pad in ports:
        why = held.get(_canon(port_name(pad)))
        if not pad.net or pad.net.startswith("unconnected-"):
            if not why:
                free.append(pad)
            continue
        if nets.rail(pad.net) or sum(
                q.ref == chip.ref for q in nets.by_net[pad.net]) > 1:
            continue
        far, names, need = nets.reach(pad.net, chip.ref)
        if not far:
            continue
        if not expander:
            pins = [q.pinfunction for q in far
                    if q.pinfunction and not port_name(q)]
            why = (why or need or needs(names)
                   or (needs(pins) if not _says_plain(names) else None))
        side = chip.side(pad)
        row = {"net": pad.net, "pin": _pin(pad), "pad": pad, "far": far}
        if not chip.wrong(side, far):
            if not why:
                plain.append(row)
            continue
        row.update(side=chip.board_side(side),
                   toward=chip.board_side(_OPPOSITE[side]),
                   to=sorted({q.ref for q in far}))
        if why:
            fixed.append({**row, "why": why})
        else:
            wrong.append(row)
    return wrong, fixed, plain, free


def _says_plain(names) -> bool:
    return any(set(_words(n)) & _PLAIN for n in names)


def _public(rows: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if k not in ("pad", "far")}
            for r in rows]


def _better_place(chip: _Chip, nets: _Nets, ports: list) -> dict | None:
    """Where the expander's lines would be shortest, and what that saves."""
    lines, bus = [], []
    for pad in nets.by_ref[chip.ref]:
        if nets.rail(pad.net) or (pad.net or "").startswith("unconnected-"):
            continue
        if port_name(pad):
            far, _, _ = nets.reach(pad.net, chip.ref)
            if far:
                lines.append((pad, [q.center for q in far]))
        else:
            far = [q.center for q in nets.by_net[pad.net]
                   if q.ref != chip.ref and nets.count[q.ref] > 2]
            if far:
                bus.append((pad, far))
    if len(lines) < MIN_LINES:
        return None

    def total(at=None):
        return sum(min(math.dist(at or pad.center, q) for q in far)
                   for pad, far in lines + bus)
    ends = [min(far, key=lambda q: math.dist(pad.center, q))
            for pad, far in lines + bus]
    at = [sum(e[k] for e in ends) / len(ends) for k in (0, 1)]
    for _ in range(60):             # the point with the least total distance
        w = [1 / max(math.dist(at, e), 0.5) for e in ends]
        at = [sum(a * e[k] for a, e in zip(w, ends)) / sum(w) for k in (0, 1)]
    now, then = total(), total(tuple(at))
    long = sum(min(math.dist(pad.center, q) for q in far) > FAR_MM
               for pad, far in lines)
    return {"lines": len(lines), "long": long, "mm": checklib.rnd(now),
            "to": [checklib.rnd(v) for v in at], "to_mm": checklib.rnd(then)}


def judge(bg, rails=frozenset()) -> tuple[list[dict], list[dict]]:
    """(violations, facts): one fact per chip with many port pins."""
    nets = _Nets(bg, rails)
    chips = {}
    for ref, pads in nets.by_ref.items():
        ports = [p for p in pads if port_name(p)]
        if len({p.number for p in ports}) >= MIN_PORTS:
            chips[ref] = ports
    if not chips:
        return [], []
    grids = {b.ref for b in bgalib.find_bgas(bg, sorted(chips))}
    out, facts = [], []
    for ref in sorted(chips):
        fact = {"ref": ref, "ports": len(chips[ref])}
        facts.append(fact)
        if ref in grids:
            fact["not_judged"] = "ball grid"
            continue
        chip = _Chip(bg, ref, nets.by_ref[ref])
        expander = any(_EXPANDER.search(t) for t in chip.text)
        wrong, fixed, plain, free = _chip_rows(chip, nets, chips[ref],
                                               expander)
        fact.update(wrong_side=_public(wrong), fixed=_public(fixed))
        if len(wrong) >= MIN_WRONG:
            fact["swaps"] = _swaps(chip, wrong, free, plain)
            out.append(_wrong_side(chip, fact))
        if expander:
            spot = _better_place(chip, nets, chips[ref])
            if spot:
                fact["expander"] = spot
                if 2 * spot["long"] > spot["lines"] \
                        and spot["to_mm"] <= (1 - GAIN) * spot["mm"]:
                    out.append(_far(chip, spot))
    return out, facts


def _wrong_side(chip: _Chip, fact: dict) -> dict:
    rows, swaps = fact["wrong_side"], fact["swaps"]
    msg = (f"{len(rows)} plain nets leave {chip.ref} on the side facing away "
           "from the part they go to: "
           + ", ".join(f"{r['net']} on {r['pin']} leaves {r['side']}, "
                       f"{'/'.join(r['to'])} is {r['toward']}" for r in rows))
    if swaps:
        msg += (". Pins that suit them better: "
                + ", ".join(f"{s['net']} to {s['to']}" for s in swaps)
                + ". Change the schematic and the firmware's pin table "
                "together, before routing")
    else:
        msg += (". No free or tradable pin faces those parts: try the chip "
                "turned round or placed on their other side")
    if fact["fixed"]:
        msg += ("; left where they are, as they need a certain pin: "
                + ", ".join(f"{r['net']} ({r['why']})" for r in fact["fixed"]))
    return checklib.violation(
        "place", "warning", chip.at, None, None, [chip.ref], msg, SOURCE,
        kind="pins_wrong_side", count=len(rows), nets=rows, swaps=swaps,
        fixed=fact["fixed"])


def _far(chip: _Chip, spot: dict) -> dict:
    msg = (f"{spot['long']} of the {spot['lines']} lines of expander "
           f"{chip.ref} are over {FAR_MM:g} mm long. Near "
           f"({spot['to'][0]:g}, {spot['to'][1]:g}) its lines add up to "
           f"{spot['to_mm']:g} mm in place of {spot['mm']:g} mm, the bus "
           "counted. Place it beside the parts it serves, or split it in two")
    return checklib.violation(
        "place", "warning", chip.at, None, None, [chip.ref], msg, SOURCE,
        kind="expander_far", **spot)


def stall_note(bg, open_nets) -> str:
    """What to say when a router stops with these nets open: the chip whose
    plain pins on the wrong side start MIN_WRONG - 1 or more of them. '' when
    there is none."""
    want = set(open_nets)
    best = ("", [])
    for f in judge(bg)[1]:
        hit = [r["net"] for r in f.get("wrong_side", []) if r["net"] in want]
        if len(hit) > len(best[1]):
            best = (f["ref"], hit)
    ref, hit = best
    if len(hit) < MIN_WRONG - 1:
        return ""
    return (f" {len(hit)} of the open nets leave {ref} on the side facing away"
            f" from the part they go to ({', '.join(sorted(hit))}). Another"
            " placement or more rounds won't mend that: trade those pins in"
            " the schematic and the firmware's pin table. place_metrics"
            " pins_wrong_side names the pins to use.")
