"""rail_faults.py - a regulator's rail above what its loads take (#1639,
#1662): netlist_audit's rail_no_ov_cutoff, sense_idle_branch_high and
fb_dac_fails_high.

A regulator here is an IC with a switch pin (SW, LX, PH) and a feedback pin
(FB, ADJ, VSENSE) on a divider of its own: one resistor leg to ground and one
to the output. A fixed part with FB straight on its rail has no divider to
fail and is left out. So is a boost, whose coil sits on its input: the coil's
far net feeds the IC, or a diode leads from the switch node to a rail.

rail_no_ov_cutoff. One open or shorted divider resistor turns a buck fully
on, and its input goes to the output. The rail is followed from the inductor
through beads, shunts, fuses, jumpers, transistors and load switches to the
connectors and microcontrollers it supplies. It is quiet when something on the
way limits the voltage:
  - an IC with an overvoltage pin (OV, OVP, OVLO, OVSET) that is wired and
    not on ground, or a transistor whose gate such an IC drives;
  - an eFuse with a clamp inside (CLAMP_IC_RE; no figure is read for it);
  - a TVS or zener to ground whose part number gives no more volts than the
    load takes, or an SCR crowbar.
Another regulator ends the walk: its own output is what its loads see. The
load takes constraints `power` max_v where the rail's entry gives it, else
OVER x the rail's volts (3.3 V: 4.3 V, over the 3.6 to 4.0 V absolute maximum
such parts give). Only an input above that warns; a rail or input with no
known volts is a not_judged row.

sense_idle_branch_high. A regulator that senses at the far end of one branch
holds that end at its set point, so its own output, and every branch that
draws nothing, sits higher by the loaded branch's drop. Remote sense is read
as a divider whose top end
  - lies past a shunt, fuse, bead, transistor or load switch from the
    inductor, or
  - is a sense line: a net with nothing but the divider and a net tie to the
    rail, or a resistor of TIE_OHM or less when the net's name says sense
    (SENSE_NET). Without the name that resistor is as likely the one a loop
    test injects across, next to the regulator.
The set point's top corner (Vref and resistor tolerance, engcalc.fb_vout)
plus the drop is held to max_v of each rail the regulator feeds, when it
feeds two or more loads. The drop is the series parts' ohms x the sensed
rail's current_a, plus that entry's irdrop_mv_max for the copper. With no
copper figure it also warns when less than MARGIN of the limit is left.

fb_dac_fails_high. A DAC, or a filtered PWM pin, that sets a supply through a
third resistor on the feedback pin works backwards: the output is highest
with the DAC at 0 V, Vref x (1 + Rh/Rl + Rh/Rd). A dead or unprogrammed DAC
then gives full output. The regulator may be a buck, a boost or linear. It
warns when that voltage is above
  - constraints `power` max_v of a rail it reaches, else
  - OVER x the rail's known volts, else
  - OVER x the lowest output the DAC can set (case unstated): state max_v.
A buck or a linear part gives no more than its input, unless a USB PD chip
can raise that. The walk and what stops
it are rail_no_ov_cutoff's. An enable pin a microcontroller holds off doesn't
quiet it: the output still goes to the top once enabled.
"""
from __future__ import annotations

import re

import engcalc
import input_fuse as inf

OVER = 1.3
MARGIN = 0.01
TIE_OHM = 100.0
SENSE_OHM = 0.1
MAX_HOPS = 8
SENSE_NET = re.compile(r"SENSE|SNS|REMOTE|KELVIN|(?<![A-Z])VS(?![A-Z])", re.I)
FB_PIN = re.compile(r"V?FB\d?|ADJ|VSENSE")
OV_PIN = re.compile(r"OV|OVP|OVLO|OVSET|VOVP|OV[P_]?SET|OV\d|OVLO_?\w*")
CLAMP_IC_RE = re.compile(r"(?<![A-Z0-9])(?:STEF\d|NIS[56]\d\d\d|TPS2592[3-7])",
                         re.I)
SWITCH_RE = re.compile(
    r"(?<![A-Z0-9])(?:TPS22[89]\d|TPS2[012]\d\d|AP2[12]\d\d[A-Z]?|SIP32\d|"
    r"MIC94\d|NCP3[348]\d|FPF[12]\d\d\d|SY62\d|LM66\d\d\d|load.?switch|"
    r"power.?mux)", re.I)
LDO_RE = re.compile(r"\bLDO\b|linear.?reg|AP21(?:12|27|38)", re.I)
SCR_RE = re.compile(r"\bSCR\b|thyristor|crowbar", re.I)
TVS_RE = re.compile(r"\bTVS|zener|SM[A-F]*J\d|SMF\d|P[46][KS]|PESD|"
                    r"BZ[TXV]\d|MMSZ|1N47\d\d", re.I)
MCU_RE = re.compile(r"(?<![A-Z0-9])(?:STM32|STM8|ESP32|ESP8266|RP20[45]0|"
                    r"RP235\d|NRF5\d|ATMEGA|ATTINY|ATSAM|SAM[DE]\d|PIC\d\d|"
                    r"DSPIC|MSP430|MSPM0|GD32|CH32|LPC\d|MIMXRT|MK\d\d|EFR32|"
                    r"CC26\d|CC13\d|R7FA)", re.I)
DAC_RE = re.compile(r"(?<![A-Z0-9])(?:DAC\w*|MCP47\w+|MCP48\w+|MCP49\w+|"
                    r"AD5[3-7]\d\d|LTC26\d\d|MAX58\d\d|MAX55\d\d|TLV56\d\d|"
                    r"GP8\d\d\d|TPC116\w+)(?![A-Z])", re.I)
DAC_PIN = re.compile(r"V?OUT_?[A-H\d]?|DAC\w*|IOUT\d?")
DAC_NET = re.compile(r"(?:^|[/_.])V?(?:DAC|PWM)(?:$|[_\d])|[_.](?:DAC|PWM)\d?$",
                     re.I)
DAC_VDD = 3.3


class Rails(inf.Walk):
    """input_fuse's walk of the netlist, and what these rules add."""

    def __init__(self, nl: dict, volts: dict, tops: dict):
        super().__init__(nl)
        self.volts, self.tops = volts, tops
        for ref, c in self.b.comps.items():     # not fitted: not there
            if c.get("dnp"):
                for net in self.of.pop(ref, ()):
                    self.on[net].discard(ref)

    def ohm(self, ref: str) -> float | None:
        if inf._kind(ref) != "R" or len(self.of.get(ref, ())) != 2:
            return None
        return engcalc.parse_value(self.b.comps[ref].get("value") or "")

    def far(self, ref: str, net: str) -> str:
        (o,) = self.of[ref] - {net}
        return o

    def nets_of(self, ref: str, rx: re.Pattern) -> set[str]:
        return {n for n in self.of.get(ref, ()) if not self.is_ground(n)
                and self._has(ref, rx, n)}

    def ics(self) -> list[str]:
        return sorted(r for r in self.of if inf._kind(r) in inf.IC_KINDS)

    def ov_limited(self, ref: str) -> bool:
        """Does this IC cut or clamp its output on overvoltage?"""
        return inf._kind(ref) in inf.IC_KINDS and (
            bool(CLAMP_IC_RE.search(self.text(ref)))
            or bool(self.nets_of(ref, OV_PIN)))

    def switch_out(self, ref: str, net: str) -> set[str]:
        """The nets a load switch or eFuse passes `net` on to."""
        if inf._kind(ref) not in inf.IC_KINDS or self._has(ref, inf.SW_PIN) \
                or self._has(ref, FB_PIN) or LDO_RE.search(self.text(ref)) \
                or not self._has(ref, inf.IN_PIN, net):
            return set()
        outs = {n for n in self.nets_of(ref, inf.OUT_PIN) if n != net}
        if SWITCH_RE.search(self.text(ref)) or \
                inf.LIMITER_RE.search(self.text(ref)):
            return outs
        v = self.volts.get(net)
        return {n for n in outs if v and self.volts.get(n) == v}

    def onward(self, ref: str, net: str) -> set[str]:
        if inf._kind(ref) in inf.FUSES and len(self.of[ref]) == 2:
            return {self.far(ref, net)}
        return self.through(ref, net) | self.switch_out(ref, net)

    def gate_ov(self, ref: str) -> bool:
        gate = self.cb._roles(self.b, ref).get("G") \
            if inf._kind(ref) == "Q" else None
        return bool(gate) and any(self.ov_limited(r)
                                  for r in self.on.get(gate, ()))

    def clamp_v(self, ref: str, net: str) -> float | None:
        """Volts of a clamp from `net` to ground; 0 for a crowbar, None when
        the part is no clamp or its number gives no volts."""
        if not any(self.is_ground(n) for n in self.of[ref]):
            return None
        text = self.text(ref)
        if SCR_RE.search(text):
            return 0.0
        if inf._kind(ref) not in ("D", "TVS", "ZD", "Z") \
                or not TVS_RE.search(text):
            return None
        m = re.search(r"C(\d+)V(\d*)|(\d+)V(\d+)|(\d+(?:\.\d+)?)\s*V\b|"
                      r"SM[A-F]*J?(\d+(?:\.\d+)?)", text, re.I)
        if not m:
            return None
        a, b, c, d, e, f = m.groups()
        whole, frac = (a, b) if a else (c, d)
        return float(e or f or f"{whole}.{frac or 0}")

    def leg(self, ref: str, net: str, caps: bool = True
            ) -> tuple[list[str], float, str] | None:
        """(resistors, ohms, end net) of a divider leg away from `net`,
        through nets only two resistors touch; without `caps` a capacitor
        there, an RC filter's, is looked past."""
        refs, ohms = [], 0.0
        while True:
            v = self.ohm(ref)
            if v is None or ref in refs or len(refs) > MAX_HOPS:
                return None
            refs.append(ref)
            ohms += v
            net = self.far(ref, net)
            rest = [r for r in self.on[net] if r != ref
                    and not r.startswith("TP")
                    and (caps or inf._kind(r) != "C")]
            if self.is_ground(net) or net in self.volts or len(rest) != 1 \
                    or self.ohm(rest[0]) is None:
                return refs, ohms, net
            ref = rest[0]

    def stage(self, ref: str, sws: set[str]) -> tuple[set, set, bool]:
        """(nets past the coil, input nets, is it a boost)."""
        coil = {self.far(r, n) for n in sws for r in self.on[n]
                if inf._kind(r) == "L" and len(self.of[r]) == 2} - sws
        coil = {n for n in coil if not self.is_ground(n)}
        ins = self.nets_of(ref, inf.IN_PIN)
        boost = bool(coil & ins) or any(
            inf._kind(r) == "D" and len(self.of[r]) == 2
            and not self.is_ground(self.far(r, n))
            for n in sws for r in self.on[n])
        return coil, ins - coil - sws, boost

    def bucks(self) -> list[dict]:
        """Every IC with a switch node and a two-leg feedback divider."""
        out = []
        for ref in self.ics():
            sws, fbs = self.nets_of(ref, inf.SW_PIN), self.nets_of(ref, FB_PIN)
            if not sws or len(fbs) != 1:
                continue
            (fb,) = fbs
            legs = [self.leg(r, fb) for r in sorted(self.on[fb])
                    if self.ohm(r) is not None]
            low = [g for g in legs if g and self.is_ground(g[2])]
            high = [g for g in legs if g and not self.is_ground(g[2])]
            coil, vins, boost = self.stage(ref, sws)
            if len(low) == len(high) == 1 and len(coil) == 1 and not boost:
                out.append({"ref": ref, "fb": fb, "high": high[0],
                            "low": low[0], "tap": coil.pop(), "vins": vins})
        return out

    def dac(self, net: str) -> str | None:
        """The DAC or PWM source that drives `net`, else None."""
        for r in sorted(self.on.get(net, ())):
            if inf._kind(r) not in inf.IC_KINDS:
                continue
            if DAC_RE.search(self.text(r)) and self._has(r, DAC_PIN, net) or \
                    any(re.search(r"DAC", n) for n, _ in self.pins(r, net)):
                return r
            if DAC_NET.search(net) and MCU_RE.search(self.text(r)):
                return r
        return None

    def dac_set(self) -> list[dict]:
        """Every regulator whose feedback pin a DAC pulls on: the resistors
        from it to ground, the DAC and the output."""
        out = []
        for ref in self.ics():
            fbs = self.nets_of(ref, FB_PIN)
            if len(fbs) != 1:
                continue
            (fb,) = fbs
            legs = [self.leg(r, fb, caps=False) for r in sorted(self.on[fb])
                    if self.ohm(r) is not None]
            if None in legs:
                continue
            low = [g for g in legs if self.is_ground(g[2])]
            dac = [g for g in legs if g not in low and self.dac(g[2])]
            high = [g for g in legs if g not in low and g not in dac]
            if len(dac) != 1 or len(high) != 1 or len(low) > 1:
                continue
            sws = self.nets_of(ref, inf.SW_PIN)
            coil, vins, boost = self.stage(ref, sws)
            out.append({"ref": ref, "fb": fb, "high": high[0], "dac": dac[0],
                        "low": low[0] if low else ([], None, ""),
                        "by": self.dac(dac[0][2]), "vins": vins,
                        "step_down": not boost,
                        "tap": coil.pop() if len(coil) == 1 and not boost
                        else high[0][2]})
        return out

    def is_mcu(self, ref: str, net: str) -> bool:
        return bool(MCU_RE.search(self.text(ref))) and self.is_load(ref, net)

    def spread(self, start: str, source: str, stop=lambda r, n: False):
        """{net: [parts on the way]} the rail reaches from `start`."""
        way, todo = {start: []}, [start]
        while todo:
            net = todo.pop(0)
            for ref in sorted(self.on.get(net, ())):
                if ref == source or ref in way[net] or stop(ref, net) \
                        or len(way[net]) >= MAX_HOPS:
                    continue
                for n in sorted(self.onward(ref, net) - set(way)):
                    if not self.is_ground(n):
                        way[n] = [*way[net], ref]
                        todo.append(n)
        return way


def _entries(cons: dict) -> dict[str, dict]:
    return {e["net"]: e for e in cons.get("power") or []
            if isinstance(e, dict) and e.get("net")}


def _num(e: dict | None, key: str) -> float | None:
    v = (e or {}).get(key)
    return float(v) if isinstance(v, (int, float)) and \
        not isinstance(v, bool) and v > 0 else None


def no_cutoff(w: Rails, cons: dict) -> tuple[list[dict], dict]:
    """rail_no_ov_cutoff: (hits, facts), one hit per regulator."""
    ent, hits, facts = _entries(cons), [], {"checked": [], "not_judged": []}
    for b in w.bucks():
        ref, tap = b["ref"], b["tap"]
        vin = max((w.tops.get(n, 0.0) for n in b["vins"]), default=0.0)
        way = w.spread(tap, ref, lambda r, n: w.ov_limited(r) or w.gate_ov(r))
        rail = next((w.volts[n] for n in way if w.volts.get(n)), None)
        loads = [(r, n) for n in way for r in sorted(w.on[n])
                 if r != ref and (inf._kind(r) in inf.CONNECTORS
                                  or w.is_mcu(r, n))]
        if not loads:
            continue
        if not vin or not rail:
            facts["not_judged"].append(
                f"rail_no_ov_cutoff: {ref}'s "
                f"{'input' if not vin else 'output'} has no known volts")
            continue
        facts["checked"].append(ref)
        open_ = []
        for r, n in loads:
            stated = _num(ent.get(n), "max_v")
            top = stated or OVER * rail
            clamps = [c for m in way if set(way[m]) <= set(way[n])
                      for x in w.on[m]
                      if (c := w.clamp_v(x, m)) is not None]
            if vin > top and not any(c <= top for c in clamps):
                open_.append({"ref": r, "net": n, "top": top,
                              "stated": stated is not None})
        if open_:
            hits.append({"ref": ref, "net": tap, "vin": vin, "rail": rail,
                         "vin_net": max(b["vins"],
                                        key=lambda n: w.tops.get(n, 0.0)),
                         "divider": [*b["high"][0], *b["low"][0]],
                         "loads": open_})
    return hits, facts


def _names(refs: list[str], most: int = 4) -> str:
    refs = list(dict.fromkeys(refs))
    more = f" and {len(refs) - most} more" if len(refs) > most else ""
    return ", ".join(refs[:most]) + more


def no_cutoff_msg(h: dict) -> str:
    x = min(h["loads"], key=lambda x: x["top"])
    limit = f"constraints power max_v, {x['top']:g} V" if x["stated"] else \
        f"{x['top']:.2g} V, taken as {OVER:g} x the rail"
    return (
        f"nothing cuts {h['ref']}'s {h['rail']:g} V output off when its "
        f"feedback fails: one open or shorted part of "
        f"{'/'.join(h['divider'])} can put {h['vin_net']}'s {h['vin']:g} V on "
        f"{_names([x['ref'] for x in h['loads']])} (limit {limit}). Feed "
        f"them through an eFuse or a switch with its overvoltage pin set, "
        f"or add a clamp or crowbar that holds the rail under the limit")


def _sensed(w: Rails, b: dict) -> tuple[str, bool]:
    """(the rail net the divider reads, whether over a sense line)."""
    refs, _, top = b["high"]
    if len(refs) > 1 and w.ohm(refs[-1]) <= TIE_OHM and \
            SENSE_NET.search(w.far(refs[-1], top)):
        return top, True                    # the leg ran on through the tie
    if top == b["tap"]:
        return top, False
    ties = {}
    for r in w.on[top]:
        if r == b["high"][0][-1] or r.startswith("TP") \
                or inf._kind(r) == "C":
            continue
        v = 0.0 if inf._kind(r) == "NT" and len(w.of[r]) == 2 else w.ohm(r)
        if v is None or v > TIE_OHM or (v and not SENSE_NET.search(top)):
            return top, False               # a rail with parts of its own
        ties[w.far(r, top)] = v
    far = [n for n in ties if n != b["tap"]] or list(ties)
    return (far[0], True) if len(far) == 1 else (top, False)


def idle_branch(w: Rails, cons: dict, vrefs: list[dict], find_vref,
                r_tol=lambda ref: 0.01) -> tuple[list[dict], dict]:
    """sense_idle_branch_high: (hits, facts), one per regulator."""
    ent, hits, facts = _entries(cons), [], {"checked": [], "not_judged": []}
    for b in w.bucks():
        ref, tap = b["ref"], b["tap"]
        way = w.spread(tap, ref)
        at, line = _sensed(w, b)
        if at not in way or not (way[at] or line):
            continue
        loads = {(r, n) for n in way for r in w.on[n]
                 if r != ref and w.is_load(r, n) and not w.switch_out(r, n)}
        if len({r for r, _ in loads}) < 2:
            continue
        # past the parts the regulator senses across, a rail sits at the set
        # point; only the others are lifted
        lifted = {n for _, n in loads
                  if not way[at] or not set(way[at]) <= set(way[n])}
        if not lifted:
            continue
        limits = {n: v for n in lifted if (v := _num(ent.get(n), "max_v"))}
        c = w.b.comps[ref]
        vr = find_vref([str(c.get(k) or "") for k in ("value", "mpn")], vrefs)
        if not limits or vr is None:
            facts["not_judged"].append(
                f"sense_idle_branch_high: {ref} senses at {at}, but "
                + (f"no other rail it feeds has a power max_v in constraints"
                   if not limits else
                   "its Vref isn't in reference/regulator_vref.yaml"))
            continue
        facts["checked"].append(ref)
        amps = _num(ent.get(at), "current_a") or 0.0
        ohms = sum(w.ohm(r) or 0.0 for r in way[at])
        copper = _num(ent.get(at), "irdrop_mv_max")
        drop = ohms * amps + (copper or 0.0) / 1000
        tol = max(r_tol(r) for r in b["high"][0] + b["low"][0])
        fbv = engcalc.fb_vout(vr[0], b["high"][1], b["low"][1], tol, vr[1])
        worst = min(limits, key=lambda n: (limits[n], n))
        left = limits[worst] - fbv["max"] - drop
        if left < (0 if copper else MARGIN * limits[worst]):
            hits.append({"ref": ref, "net": worst, "sense": at, "tap": tap,
                         "limit": limits[worst], "set": fbv, "drop": drop,
                         "copper": copper, "left": left,
                         "divider": [*b["high"][0], *b["low"][0]],
                         "loads": sorted(r for r, n in loads if n == worst)})
    return hits, facts


def idle_branch_msg(h: dict) -> str:
    drop = f" plus {h['drop'] * 1000:.0f} mV of drop on the way there" \
        if h["drop"] else ""
    if h["left"] < 0:
        what = f"{-h['left'] * 1000:.0f} mV over"
    else:
        what = (f"{h['left'] * 1000:.0f} mV under, and that has to cover the "
                f"copper's drop as well")
    return (
        f"{h['ref']} senses at {h['sense']}, so a branch that draws nothing "
        f"sits above the set point: up to {h['set']['max']:.3f} V "
        f"({'/'.join(h['divider'])} and the reference at their tolerance)"
        f"{drop}, {what} the {h['limit']:g} V limit of {h['net']} "
        f"({_names(h['loads'])}). Lower the set point, use a tighter "
        f"divider, or sense nearer the regulator"
        + ("" if h["copper"] else f"; state the copper's drop as "
           f"irdrop_mv_max on {h['sense']}'s power entry"))


def dac_fails_high(w: Rails, cons: dict, vrefs: list[dict], find_vref,
                   usb_pd: bool = False) -> tuple[list[dict], dict]:
    """fb_dac_fails_high: (hits, facts), one per regulator. With `usb_pd` a
    USB input can be raised to 20 V or more, so only a stated max_v on the
    input bounds the output."""
    ent, hits, facts = _entries(cons), [], {"checked": [], "not_judged": []}
    for b in w.dac_set():
        ref, c = b["ref"], w.b.comps[b["ref"]]
        vr = find_vref([str(c.get(k) or "") for k in ("value", "mpn")], vrefs)
        if vr is None:
            facts["not_judged"].append(
                f"fb_dac_fails_high: {b['by']} sets {ref}'s output, but its "
                f"Vref isn't in reference/regulator_vref.yaml")
            continue
        facts["checked"].append(ref)
        rh, rd, rl = b["high"][1], b["dac"][1], b["low"][1]
        top = vr[0] * (1 + rh / rd + (rh / rl if rl else 0))
        vdd = max((w.volts.get(n) or 0 for n in w.nets_of(b["by"], inf.IN_PIN)
                   ), default=0) or DAC_VDD
        least = max(top - vdd * rh / rd, 0.0)
        vin = max((_num(ent.get(n), "max_v") or
                   (0.0 if usb_pd else w.tops.get(n) or 0.0)
                   for n in b["vins"]), default=0.0)
        if vin and b["step_down"]:
            top = min(top, vin)
        way = w.spread(b["tap"], ref,
                       lambda r, n: w.ov_limited(r) or w.gate_ov(r))
        rail = next((w.volts[n] for n in way if w.volts.get(n)), None)
        over = []
        for net in way:
            loads = sorted(r for r in w.on[net] if r != ref
                           and w.is_load(r, net) and not w.switch_out(r, net))
            if not loads:
                continue
            stated = _num(ent.get(net), "max_v")
            most = stated or OVER * (rail or least)
            clamps = [v for m in way if set(way[m]) <= set(way[net])
                      for x in w.on[m]
                      if (v := w.clamp_v(x, m)) is not None]
            if top > most and not any(
                    v <= (most if stated or rail else top) for v in clamps):
                over.append({"net": net, "loads": loads, "most": most,
                             "case": "stated" if stated else
                             "rail" if rail else "unstated"})
        if over:
            worst = min(over, key=lambda x: (x["case"] == "unstated",
                                             x["most"], x["net"]))
            hits.append({**b, **worst, "top": top, "least": least,
                         "rail": rail})
    return hits, facts


def dac_fails_high_msg(h: dict) -> str:
    limit = {"stated": f"over its constraints power max_v, {h['most']:g} V",
             "rail": f"over {h['most']:.3g} V, taken as {OVER:g} x the rail",
             "unstated": f"and the DAC can set it as low as {h['least']:.2g} "
             f"V. If the loads take {h['top']:.3g} V, state it as max_v on "
             f"the net's constraints power entry"}[h["case"]]
    return (
        f"{h['by']} sets {h['ref']}'s output through "
        f"{'/'.join(h['dac'][0])} into its feedback pin, so the output is "
        f"highest with {h['by']} at 0 V: a dead or unprogrammed DAC puts "
        f"{h['top']:.3g} V on {h['net']} ({_names(h['loads'])}), {limit}. "
        f"Pick the divider so that 0 V gives a safe output, or cut the "
        f"output off above the limit (an eFuse with its overvoltage pin "
        f"set). Holding the enable off doesn't help once it is on")
