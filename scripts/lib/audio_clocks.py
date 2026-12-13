"""audio_clocks.py - netlist_audit's audio clock-domain rule (#1568).

 - i2s_mclk_domain: an I2S/TDM converter that takes its bit clock (BCK)
   and frame clock (LRCK) from another IC, so it is the clock slave, while
   its master clock (MCLK, SCKI, SCK, SYSCLK) comes from a free-running
   oscillator or crystal that doesn't also clock that IC. The two clocks
   drift: the converter's modulator runs off one, the frames arrive on
   the other, and it drops or repeats samples (a click every few seconds
   at a few ppm). The PCM1808 says it outright: "In slave mode, the
   PCM1808 device operates under LRCK (pin 7), synchronized with system
   clock SCKI (pin 6)" (SLES177B 7.3.5).

A converter is a part with all three of an MCLK, a BCK and an LRCK pin by
name (SCKI/SCK/MCLK/SYSCLK, BCK/BCLK/SCLK, LRCK/LRCLK/WS/FSYNC/WCLK); an
MCU's I2S pins carry port names (GPIO25, PB12/I2S2_WS) and don't match.
Whether it is the slave comes from its datasheet where _MODES lists it
(PCM510xA is always the slave; PCM1808 is the slave with MD1 = MD0 = low,
its 50 kohm pull-downs make an open pin low, SLES177B table 2), else from
the symbol's pin types (BCK and LRCK both inputs). A part neither says is
not_judged when the rest of the fault is there. The nets are followed
through series resistors of 1 kohm or less. The host is every other IC on
the BCK or LRCK line that isn't itself a slave converter; MCLK is shared
when its line reaches one of them, or when the oscillator also drives a
line that reaches one. An MCLK pin on a ground or supply net is tied off
(a PCM510xA's SCK to ground runs its PLL off BCK) and passes. A line that reaches no other IC (a header) isn't
judged: the host is off the board.
"""
from __future__ import annotations

import re

_MCLK = re.compile(r"^(MCLK|MCLKI|MCLK_?IN|SCKI|SCK|SYSCLK|SCLKI|MCK)$")
_BCK = re.compile(r"^(BCK|BCLK|BCKIN|BCLK_?IN|BITCLK|SCLK)$")
_LRCK = re.compile(r"^(LRCK|LRCLK|LRCIN|WS|FSYNC|WCLK|LRC)$")
_IC_REF = re.compile(r"^(U|IC)\d")
_OSC_REF = re.compile(r"^(Y|X|XO|OSC|XTAL)\d")
MAX_SERIES = 1000.0

# part regex -> how its mode is set. "slave": always the clock slave.
# ("straps", {pin: level}): the slave when every named pin sits at its
# level, else the master; "low_open": an open pin reads low (internal
# pull-down). Sources: PCM510xA SLAS859C 9.3.5 (clock slave, SCK or BCK
# PLL); PCM1808 SLES177B table 2 and note (3) on pins 10-12 (50 kohm
# typical pull-down).
_MODES = [
    (re.compile(r"^PCM510[0-2]A"), "slave", "PCM510xA SLAS859C 9.3.5"),
    (re.compile(r"^PCM1808"), ("straps", {"MD0": "low", "MD1": "low"},
                               "low_open"), "PCM1808 SLES177B table 2"),
]


def _func(m, h):
    return re.sub(r"[\s/]", "", h["norm_pin"](m.get("pinfunction")))


def _group(net, nets, comps, comp_pins, h):
    """The net and the nets one or more series resistors of MAX_SERIES or
    less join it to (a ground or supply never joins)."""
    seen, todo = [net], [net]
    while todo:
        n = todo.pop()
        for m in nets.get(n, []):
            xp = comp_pins.get(m["ref"], {})
            if h["part_kind"](m["ref"]) != "R" or len(xp) != 2:
                continue
            ohm = h["parse_value"](comps.get(m["ref"], {}).get("value"))
            if ohm is None or ohm > MAX_SERIES:
                continue
            far = next((x for p, x in xp.items() if p != m["pin"]), None)
            if far and far not in seen and not h["is_ground"](far) \
                    and not h["supply"](far):
                seen.append(far)
                todo.append(far)
    return seen


def _refs(group, nets, rx, skip):
    return {m["ref"] for n in group for m in nets.get(n, [])
            if rx.match(m["ref"] or "") and m["ref"] != skip}


def _strap(ref, pin_func, nets, comps, comp_pins, h, open_low):
    """'low', 'high', or None (driven or unknown) for REF's pin PIN_FUNC."""
    net = next((n for n, ms in nets.items() for m in ms
                if m["ref"] == ref and _func(m, h) == pin_func), None)
    if net is None or net.startswith("unconnected-") or \
            all(m["ref"] == ref for m in nets.get(net, [])):
        return "low" if open_low else None
    if h["is_ground"](net):
        return "low"
    if h["supply"](net):
        return "high"
    pulls = set()
    for m in nets[net]:
        if m["ref"] == ref:
            continue
        xp = comp_pins.get(m["ref"], {})
        if h["part_kind"](m["ref"]) == "R" and len(xp) == 2:
            far = next((x for p, x in xp.items() if p != m["pin"]), "")
            if h["is_ground"](far):
                pulls.add("low")
            elif h["supply"](far):
                pulls.add("high")
            continue
        if _IC_REF.match(m["ref"] or ""):
            return None
    return pulls.pop() if len(pulls) == 1 else None


def _mode(ref, pins, nets, comps, comp_pins, h):
    """('slave' | 'master' | None, why)."""
    part = str(comps.get(ref, {}).get("value") or "").upper()
    for rx, how, src in _MODES:
        if not rx.match(part):
            continue
        if how == "slave":
            return "slave", src
        _, want, opn = how
        got = {p: _strap(ref, p, nets, comps, comp_pins, h, opn == "low_open")
               for p in want}
        if any(g is None for g in got.values()):
            return None, (f"{src}: {', '.join(p for p, g in got.items() if g is None)}"
                          f" is driven or its level isn't known")
        lv = ", ".join(f"{p} {g}" for p, g in sorted(got.items()))
        return ("slave" if got == want else "master"), f"{src}, {lv}"
    types = {h["base_type"](pins[r].get("pintype")) for r in ("bck", "lrck")}
    if types == {"input"}:
        return "slave", "its symbol's BCK and LRCK pins are inputs"
    if types == {"output"}:
        return "master", "its symbol's BCK and LRCK pins are outputs"
    return None, "neither a datasheet row nor its pin types say which end clocks"


def _converters(nets, h):
    by_ref: dict[str, dict] = {}
    for net, ms in nets.items():
        for m in ms:
            if not _IC_REF.match(m["ref"] or ""):
                continue
            f = _func(m, h)
            for role, rx in (("mclk", _MCLK), ("bck", _BCK), ("lrck", _LRCK)):
                if rx.match(f):
                    by_ref.setdefault(m["ref"], {}).setdefault(
                        role, dict(m, net=net, func=f))
    return {r: p for r, p in by_ref.items() if len(p) == 3}


def findings(nets, comps, comp_pins, h):
    """Yield hits ({'kind': 'i2s_mclk_domain', ...} or {'kind':
    'not_judged', 'msg': ...}), then {'checked': n}: converters whose
    clocking was judged."""
    convs = _converters(nets, h)
    modes = {r: _mode(r, p, nets, comps, comp_pins, h) for r, p in convs.items()}
    slaves = {r for r, (md, _) in modes.items() if md == "slave"}
    checked = 0
    for ref, pins in sorted(convs.items()):
        md, why = modes[ref]
        if md == "master":
            checked += 1
            continue
        clk = set()
        for role in ("bck", "lrck"):
            clk |= _refs(_group(pins[role]["net"], nets, comps, comp_pins, h),
                         nets, _IC_REF, ref)
        hosts = clk - slaves
        mnet = pins["mclk"]["net"]
        if h["is_ground"](mnet) or h["supply"](mnet):
            # tied off: no oscillator clocks it (a PCM510xA with SCK to
            # ground runs its PLL off BCK, SLAS859C 9.3.5). Not the MCLK
            # line: an oscillator's ground pin is on that net too.
            checked += 1 if md == "slave" else 0
            continue
        mgroup = _group(mnet, nets, comps, comp_pins, h)
        oscs = sorted(_refs(mgroup, nets, _OSC_REF, ref))
        if not hosts or not oscs:
            checked += 1 if md == "slave" else 0
            continue
        if _refs(mgroup, nets, _IC_REF, ref) & hosts:
            checked += 1 if md == "slave" else 0
            continue
        # the oscillator may also clock the host on another line
        osc_nets = {n for n, ms in nets.items() for m in ms
                    if m["ref"] in oscs and not h["is_ground"](n)
                    and not h["supply"](n)}
        if any(_refs(_group(n, nets, comps, comp_pins, h), nets, _IC_REF, ref)
               & hosts for n in osc_nets):
            checked += 1 if md == "slave" else 0
            continue
        mp = pins["mclk"]
        if md is None:
            yield {"kind": "not_judged",
                   "msg": (f"i2s_mclk_domain on {ref}: {mp['func']} comes from "
                           f"{', '.join(oscs)} while BCK/LRCK reach "
                           f"{', '.join(sorted(hosts))}, but whether {ref} is "
                           f"the clock slave isn't known: {why}")}
            continue
        checked += 1
        yield {"kind": "i2s_mclk_domain", "ref": ref, "net": mp["net"],
               "pin": mp["pin"], "func": mp["func"], "oscs": oscs,
               "hosts": sorted(hosts), "why": why,
               "bck": pins["bck"]["net"], "lrck": pins["lrck"]["net"],
               "by_table": not why.startswith("its symbol")}
    yield {"checked": checked}
