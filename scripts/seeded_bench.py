#!/usr/bin/env python3
"""seeded_bench.py - plant known schematic bugs in clean netlists and score
how many the netlist checks catch, and how many findings they raise on the
clean netlists.

Parent: mutation testing of checks (eng/mutation.py). This file is its pcb-flow
adapter: the artifacts are KiCad netlists (each corpus board's fixed
revision, <cache>/runs/<board>/rev_b.net, where errata_corpus.py writes
them), the checker is netlist_audit's audit(), and the
operators below plant the bug shapes the errata corpus records at the
netlist level (reference/errata_corpus.yaml, docs/miss-taxonomy.md).

    seeded_bench.py run [--boards a,b] [--per-op 3] [--seed 0]
                        [--workers 4] [--out report.json]
    seeded_bench.py table REPORT
    seeded_bench.py compare BEFORE AFTER

A rev B netlist is "clean" only in that its designer fixed the errata they
knew of: a finding on it can still be real. Each clean finding is false
unless reference/seeded_bench_triage.yaml judges it real with a reason (the
model's call, written down). An info finding (a note, not a claim of a
defect) is counted apart from the false ones, as info. Only the boards
errata_corpus.py fetched into the cache's runs/ folder are read
($HWDE_ERRATA_CACHE names the cache); a held-out split is never there.

A mutant is caught when audit() raises a finding on the mutant that it did
not raise on the clean netlist, of a kind the bug's class allows, at the
pin the bug touches (or naming a net it touches, or the part for a
whole-part bug: a swapped transistor, a ground island, a rail). A part the bench takes off leaves no net named after it
(_remove_part gives such a net the name KiCad would have, had the part never
been drawn), so the bench's own edit is never what a check finds. A mutant
that crashes the check counts as a miss. An operator that plants something a careful designer might do on
purpose (an equivalent mutant) shows up as a miss; the per-op table is
where to look before trusting a low rate.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _d in (HERE.parent, HERE / "lib", HERE):
    sys.path.insert(0, str(_d))

from eng import mutation  # noqa: E402
import pin_contracts  # noqa: E402

CACHE = Path(os.environ.get("HWDE_ERRATA_CACHE",
                            Path.home() / ".cache" / "hwde-errata-corpus"))
TRIAGE = HERE.parent / "reference" / "seeded_bench_triage.yaml"

# How often each class shows among the corpus errata that live in the
# netlist (reference/errata_corpus.yaml, counted by hand when the bench was
# built): the weights of the class-weighted catch rate.
CLASS_WEIGHTS = {
    "pull_missing": 3,         # ambient-1 SWD, fc980c-2 OC, pdlc-3 EN
    "pin_floating": 1,         # a floating nRESET
    "strap_wrong_rail": 4,     # strap on the wrong domain, ID grounded, nSCS to GND, AICOM
    "external_missing": 2,     # minuet-1's cap; app-circuit externals lead the miss taxonomy
    "pin_net_swap": 1,         # SDA/SCL
    "uart_direction": 1,
    "ground_island": 1,
    "sot23_pinout": 1,
    "polarity": 1,             # power-path body diode, reversed parts
    "supply_overvoltage": 2,   # VREF at 5 V, io_overvoltage
    "bus_member_dropped": 1,
}

# ---------------------------------------------------------------- names

_CTRL_RE = re.compile(
    r"^(?:N|X)?(?:EN|ENABLE|CE|RST|RESET|NRST|MR|SHDN|SD|PD|PDN|PWDN|STBY|"
    r"SLEEP|SLP|OE|WP|HOLD|CS|SS|NSS|SCS|BOOT\d?|MODE\d?|PS|PWRKEY|"
    r"FAULT|INT|IRQ|PGOOD|PG|UVLO|ON|OFF|ONOFF|RUN|WAKE|CHIP_?EN)"
    r"(?:\d|_?B|_?N|#)?$")
_STRAP_RE = re.compile(
    r"^(?:N)?(?:EN|ENABLE|CE|RST|RESET|NRST|SHDN|PD|PDN|STBY|BOOT\d?|"
    r"MODE\d?|CFG\d?|SEL\d?|PS\d?|MS\d?|ID|ADDR\d?|AD\d|A[0-2]|STRAP\d?|"
    r"TEST|TST)(?:_?B|_?N|#)?$")
_EXT_CAP_RE = re.compile(
    r"^(?:BST|BOOT|BOOST|CB|CBOOT|BTST|VCAP\d?|VREG\d*|REGOUT|VCORE|"
    r"VDDCORE|DCAP|DECOUPLE|VOUT_?INT|LDO_?OUT|SS|TSS|SS_?TR|TR|CSS|NR|"
    r"NR_?SS|BYP|BYPASS|CPOUT|CP|CAP|C\+|C-|CFLY\w*|VDDA_?CAP|VBG|VCM|"
    r"REFCAP|VREFCAP|DVDD_?CAP)$")
_EXT_RES_RE = re.compile(
    r"^(?:RT|RT_?CLK|FREQ|ISET|IREF|RREF|REXT|RSET|RBIAS|BIAS|PROG|ILIM|"
    r"ICHG|ILIM_?SET|RLIM|R_?SET|RCS|SETI|TIMER|RI|ADJ)$")
_PAIRS = [
    ("pin_net_swap", re.compile(r"SDA|SDIO"), re.compile(r"SCL|SCK")),
    ("pin_net_swap", re.compile(r"D\+|DP|USB_?P"), re.compile(r"D-|DM|USB_?N")),
    ("uart_direction", re.compile(r"TXD?|TX_?OUT"), re.compile(r"RXD?|RX_?IN")),
]
_BUS_RE = re.compile(r"(?<![A-Z0-9])(SDA|SCL|MOSI|MISO|SCK|SCLK|COPI|CIPO|"
                     r"SDI|SDO|SDIO|DQ\d*)(?![A-Z])")
_GND_FUNC_RE = re.compile(r"^(?:P?GND\w*|VSS\w*|AGND|DGND|EP|PAD|EPAD|"
                          r"THERMAL_?PAD|0V)$")
_SUPPLY_FUNC_RE = re.compile(r"^(?:VDD\w*|VCC\w*|AVDD\w*|DVDD\w*|IOVDD|"
                             r"VDDIO\w*|VIO|V\+|VS|VBAT|VIN)$")


def _func(m: dict) -> str:
    """A pin's name, upper-case, overbars and a trailing number suffix of
    a doubled name dropped: '~{RESET}' -> 'RESET', 'nCS' -> 'NCS'."""
    f = m.get("pinfunction") or ""
    pin = m.get("pin") or ""
    if pin and f.endswith(f"_{pin}"):
        f = f[: -len(pin) - 1]
    f = f.replace("~{", "").replace("{", "").replace("}", "")
    f = f.replace("/", "").replace(" ", "").upper()
    return f[1:] if f.startswith("~") else f


def _is_ic(ref: str) -> bool:
    return pin_contracts.is_ic(ref)


def _kind(ref: str) -> str:
    m = re.match(r"^([A-Z]+)", ref or "")
    return m.group(1) if m else ""


_GND_NET_RE = re.compile(r"(^|[^A-Z])(P?GND|VSS|0V|AGND|DGND|GNDA|GNDD)"
                         r"([^A-Z]|$)")


def _is_gnd_net(name: str) -> bool:
    return bool(_GND_NET_RE.search(name.lstrip("/").upper()))


def _net_volts(name: str) -> float | None:
    """Volts a rail's name states: '+3V3' 3.3, '/5V_USB' 5, 'VBUS' 5,
    '+1.8V' 1.8, '12V' 12; None when it states none."""
    n = name.lstrip("/").upper()
    if n.startswith("UNCONNECTED") or n.startswith("NET-("):
        return None
    if re.search(r"(^|[^A-Z])VBUS([^A-Z]|$)", n):
        return 5.0
    m = re.search(r"(?<![0-9.])(\d{1,2})V(\d{1,2})(?![0-9])", n)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.search(r"(?<![0-9.])(\d{1,2}(?:\.\d{1,2})?)\s?V(?![A-Z0-9])", n)
    if m:
        return float(m.group(1))
    return None


def _supplyish(name: str, members: list[dict]) -> bool:
    if _is_gnd_net(name):
        return False
    if _net_volts(name) is not None:
        return True
    return any((m.get("pintype") or "").startswith("power_")
               for m in members)


# ---------------------------------------------------------------- edits

def _comp_pins(parsed: dict) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for net, members in parsed["nets"].items():
        for m in members:
            out.setdefault(m["ref"], {})[m["pin"]] = net
    return out


def _clone(parsed: dict) -> dict:
    """A copy whose nets dict and member lists can be edited; member
    dicts and components are shared (edits replace, never change, them)."""
    return {**parsed, "nets": {k: list(v) for k, v in parsed["nets"].items()},
            "components": dict(parsed["components"])}


def _member(parsed: dict, net: str, ref: str, pin: str) -> dict:
    return next(m for m in parsed["nets"][net]
                if m["ref"] == ref and m["pin"] == pin)


def _move(p: dict, ref: str, pin: str, src: str, dst: str) -> None:
    m = _member(p, src, ref, pin)
    p["nets"][src] = [x for x in p["nets"][src] if x is not m]
    if not p["nets"][src]:
        del p["nets"][src]
    p["nets"].setdefault(dst, []).append(m)


def _float_name(ref: str, pin: str) -> str:
    return f"unconnected-({ref}-Pad{pin})"


def _auto_of(net: str, ref: str) -> bool:
    """KiCad named this net after a pin of REF (Net-(REF-Pad1), on any
    sheet), because no label names it."""
    return net.rsplit("/", 1)[-1].startswith(f"Net-({ref}-")


def _remove_part(p: dict, ref: str) -> dict:
    """Take REF off the board as if it had never been drawn. A net KiCad
    named after one of REF's pins would carry another name then (the bench
    must not leave a trace of its own edit for a check to find): with one
    pin left it is that pin's unconnected-(REF-PadN), else Net-( ) after
    the first part left on it. Returns {new name: old name}."""
    p["components"].pop(ref, None)
    renamed = {}
    for net in list(p["nets"]):
        kept = [m for m in p["nets"][net] if m["ref"] != ref]
        if not kept:
            del p["nets"][net]
            continue
        if not _auto_of(net, ref):
            p["nets"][net] = kept
            continue
        del p["nets"][net]
        if len(kept) == 1:
            new = _float_name(kept[0]["ref"], kept[0]["pin"])
        else:
            m = min(kept, key=lambda x: (x["ref"], x["pin"]))
            new = f"Net-({m['ref']}-Pad{m['pin']})"
        p["nets"][new] = kept
        renamed[new] = net
    return renamed


def _rail_for(ref: str, cp: dict, nets: dict, want_gnd: bool) -> str | None:
    """A ground net, or the supply net one of REF's own supply pins sits
    on (the rail a strap on REF would be tied to)."""
    if want_gnd:
        for net in cp.get(ref, {}).values():
            if _is_gnd_net(net):
                return net
        return next((n for n in nets if _is_gnd_net(n)), None)
    for pin, net in cp.get(ref, {}).items():
        m = _member({"nets": nets}, net, ref, pin)
        if (_SUPPLY_FUNC_RE.match(_func(m))
                or (m.get("pintype") or "").startswith("power_in")) \
                and not _is_gnd_net(net) and _supplyish(net, nets[net]):
            return net
    return None


# ---------------------------------------------------------------- operators

# The finding kinds that count as catching each class. A finding of
# another kind that merely lands on the same part or connection is
# collateral, not a catch. Each list is the kinds that name the fault
# itself: the dedicated rule, the datasheet-contract kinds (pin_*) that
# see the same pin, and dangling_net where the fault leaves a connection
# with one end.
CLASS_KINDS = {
    "pin_floating": ["dangling_net", "pin_state", "pin_open", "pin_level",
                     "pin_undriven", "idle_pull_asserted"],
    "pull_missing": ["dangling_net", "pin_state", "pin_open", "pin_undriven",
                     "pin_level", "idle_pull_asserted", "pull_missing"],
    "strap_wrong_rail": ["dangling_net", "pin_state", "pin_level",
                         "pin_undriven", "strap_wrong_rail",
                         "idle_pull_asserted", "enable_held_off"],
    "external_missing": ["dangling_net", "pin_part_missing", "pin_open",
                         "pin_undriven"],
    "pin_net_swap": ["pin_net_swap", "pair_polarity_swap", "mcu_i2c_role",
                     "pin_net_direction", "pin_level", "pin_contention"],
    "uart_direction": ["uart_direction", "pin_net_direction", "pin_net_swap",
                       "pin_contention"],
    "ground_island": ["ground_island", "dangling_net", "pin_part_missing",
                      "pin_open", "pin_level"],
    "sot23_pinout": ["power_path_body_diode", "power_switch_reversed",
                     "pin_net_swap", "pin_level",
                     "transistor_pins_swapped"],
    "polarity": ["polarized_cap_reverse", "diode_forward_short",
                 "offboard_input_rail_absent", "pin_level",
                 "part_backwards"],
    "supply_overvoltage": ["io_domain_overdrive", "io_domain_underdrive",
                           "pin_level", "abs_max"],
    "bus_member_dropped": ["dangling_net", "pin_open", "pin_undriven",
                           "bus_incomplete"],
}


class Op:
    name = ""
    cls = ""

    def sites(self, p: dict) -> list:
        raise NotImplementedError

    def apply(self, p: dict, site) -> mutation.Mutant | None:
        raise NotImplementedError

    def _m(self, site, art, refs, nets, note, *, at=(), gone=(),
           renamed=None) -> mutation.Mutant:
        """`refs` only for a whole-part bug; a pin-level bug names its pins
        in `at` ('U1.5'), so a finding elsewhere on a big IC is no catch."""
        expect = {"refs": sorted(set(refs)), "nets": sorted(set(nets)),
                  "at": sorted(set(at))}
        if self.cls in CLASS_KINDS:
            expect["kinds"] = CLASS_KINDS[self.cls]
        return mutation.Mutant(self.name, self.cls, str(site), art, expect,
                               note, gone=sorted(set(gone)),
                               renamed=dict(renamed or {}))


def _ic_pins(p: dict, pat: re.Pattern, *, skip_power=True):
    for net, members in p["nets"].items():
        for m in members:
            if not _is_ic(m["ref"]):
                continue
            pt = m.get("pintype") or ""
            if skip_power and pt.startswith(("power_", "no_connect")):
                continue
            f = _func(m)
            if pat.match(f) or (f.startswith("N") and pat.match(f[1:])):
                yield net, m


class FloatPin(Op):
    """An IC control input left open: its net is cut away from the pin
    (a floating nRESET, an EN nobody drives)."""
    name, cls = "float_control_pin", "pin_floating"

    def sites(self, p):
        out = []
        for net, m in _ic_pins(p, _CTRL_RE):
            if net.startswith("unconnected-") or len(p["nets"][net]) < 2:
                continue
            if (m.get("pintype") or "") not in ("input", "bidirectional",
                                                 "passive", ""):
                continue
            out.append((m["ref"], m["pin"], net))
        return sorted(out)

    def apply(self, p, site):
        ref, pin, net = site
        q = _clone(p)
        _move(q, ref, pin, net, _float_name(ref, pin))
        return self._m(site, q, [], [net, _float_name(ref, pin)],
                       f"{ref}.{pin} cut from {net}", at=[f"{ref}.{pin}"])


class DropPull(Op):
    """The pull resistor on an IC control or strap pin left off (the most
    common netlist erratum in the errata corpus)."""
    name, cls = "drop_pull", "pull_missing"

    def sites(self, p):
        cp = _comp_pins(p)
        out = set()
        for net, m in list(_ic_pins(p, _CTRL_RE)) + list(_ic_pins(p, _STRAP_RE)):
            if _is_gnd_net(net) or _supplyish(net, p["nets"][net]):
                continue
            for o in p["nets"][net]:
                if _kind(o["ref"]) != "R" or len(cp.get(o["ref"], {})) != 2:
                    continue
                far = next(n for pn, n in cp[o["ref"]].items()
                           if pn != o["pin"])
                if _is_gnd_net(far) or _supplyish(far, p["nets"].get(far, [])):
                    out.add((o["ref"], m["ref"], m["pin"], net))
        return sorted(out)

    def apply(self, p, site):
        r, ic, pin, net = site
        q = _clone(p)
        ren = _remove_part(q, r)
        return self._m(site, q, [], [net, *ren],
                       f"{r} (pull on {ic} {net}) removed",
                       at=[f"{ic}.{pin}"], gone=[r], renamed=ren)


class RetieStrap(Op):
    """A control or strap pin tied to the other rail: straight to ground
    or a supply, or through its pull resistor."""
    name, cls = "retie_strap", "strap_wrong_rail"

    def sites(self, p):
        cp = _comp_pins(p)
        out = set()
        for net, m in list(_ic_pins(p, _STRAP_RE)):
            gnd = _is_gnd_net(net)
            if gnd or _supplyish(net, p["nets"][net]):
                out.add(("pin", m["ref"], m["pin"], net, m["ref"], gnd,
                         m["pin"]))
                continue
            for o in p["nets"][net]:
                if _kind(o["ref"]) != "R" or len(cp.get(o["ref"], {})) != 2:
                    continue
                fp, far = next((pn, n) for pn, n in cp[o["ref"]].items()
                               if pn != o["pin"])
                if _is_gnd_net(far):
                    out.add(("res", o["ref"], fp, far, m["ref"], True,
                             m["pin"]))
                elif _supplyish(far, p["nets"].get(far, [])):
                    out.add(("res", o["ref"], fp, far, m["ref"], False,
                             m["pin"]))
        return sorted(out)

    def apply(self, p, site):
        how, ref, pin, net, ic, was_gnd, icpin = site
        cp = _comp_pins(p)
        dst = _rail_for(ic, cp, p["nets"], want_gnd=not was_gnd)
        if not dst or dst == net:
            return None
        q = _clone(p)
        _move(q, ref, pin, net, dst)
        # the pull resistor is the moved part; the IC pin is where it shows
        # a rail is on every finding of the board: name it only when the
        # strap net itself (not the rail) is what the bug changed
        nets = [n for n in (net, dst) if not _is_gnd_net(n)
                and not _supplyish(n, p["nets"].get(n, []))]
        return self._m(site, q, [ref] if how == "res" else [], nets,
                       f"{ref}.{pin} moved {net} -> {dst}",
                       at=[f"{ic}.{icpin}"])


class DropExternal(Op):
    """A part the datasheet's application circuit requires left off: the
    bootstrap, VCAP or soft-start cap, the RT/ISET resistor."""
    name, cls = "drop_external", "external_missing"

    def sites(self, p):
        cp = _comp_pins(p)
        out = set()
        for pat, kind in ((_EXT_CAP_RE, "C"), (_EXT_RES_RE, "R")):
            for net, m in _ic_pins(p, pat, skip_power=False):
                if _is_gnd_net(net) or net.startswith("unconnected-"):
                    continue
                parts = [o["ref"] for o in p["nets"][net]
                         if _kind(o["ref"]) == kind
                         and len(cp.get(o["ref"], {})) == 2]
                if len(parts) == 1:
                    out.add((parts[0], m["ref"], m["pin"], net))
        return sorted(out)

    def apply(self, p, site):
        part, ic, pin, net = site
        q = _clone(p)
        ren = _remove_part(q, part)
        return self._m(site, q, [], [net, *ren],
                       f"{part} on {ic} {net} removed", at=[f"{ic}.{pin}"],
                       gone=[part], renamed=ren)


class SwapPair(Op):
    """Two paired nets swapped at one part: SDA/SCL, D+/D-, TX/RX."""
    name, cls = "swap_pair", "pin_net_swap"

    def __init__(self, cls_filter: str):
        self.cls = cls_filter
        self.name = "swap_uart" if cls_filter == "uart_direction" else "swap_pair"

    def sites(self, p):
        cp = _comp_pins(p)
        out = set()
        for ref, pins in cp.items():
            # at a connector a swap can be the mate's convention: only an
            # IC's pins say which line is which
            if not _is_ic(ref):
                continue
            for cls, a, b in _PAIRS:
                if cls != self.cls:
                    continue
                an = [(pn, n) for pn, n in pins.items()
                      if a.search(n.upper().rsplit("/", 1)[-1])]
                bn = [(pn, n) for pn, n in pins.items()
                      if b.search(n.upper().rsplit("/", 1)[-1])]
                if len(an) == 1 and len(bn) == 1 and an[0][1] != bn[0][1]:
                    out.add((ref, an[0][0], an[0][1], bn[0][0], bn[0][1]))
        return sorted(out)

    def apply(self, p, site):
        ref, pa, na, pb, nb = site
        q = _clone(p)
        _move(q, ref, pa, na, nb)
        _move(q, ref, pb, nb, na)
        return self._m(site, q, [], [na, nb],
                       f"{ref}.{pa}/{pb} swapped ({na} <-> {nb})",
                       at=[f"{ref}.{pa}", f"{ref}.{pb}"])


class GroundIsland(Op):
    """An IC's ground pins on a ground net that joins nothing else."""
    name, cls = "ground_island", "ground_island"

    def sites(self, p):
        cp = _comp_pins(p)
        out = []
        for ref, pins in cp.items():
            if not _is_ic(ref):
                continue
            g = sorted({n for n in pins.values() if _is_gnd_net(n)})
            if len(g) == 1 and len(p["nets"][g[0]]) > len(
                    [1 for n in pins.values() if n == g[0]]) + 1:
                out.append((ref, g[0]))
        return sorted(out)

    def apply(self, p, site):
        ref, gnd = site
        q = _clone(p)
        island = f"/GND_ISO_{ref}"
        for pin, net in _comp_pins(p)[ref].items():
            if net == gnd:
                _move(q, ref, pin, gnd, island)
        return self._m(site, q, [ref], [gnd, island],
                       f"{ref}'s ground pins moved onto {island}",
                       renamed={island: gnd})


class SwapTransistor(Op):
    """Two pins of a three-terminal transistor swapped (a SOT-23 pinout
    taken from the wrong variant)."""
    name, cls = "swap_transistor_pins", "sot23_pinout"

    def sites(self, p):
        cp = _comp_pins(p)
        out = []
        for ref, pins in cp.items():
            if _kind(ref) != "Q" or len(pins) != 3:
                continue
            nets = list(pins.items())
            if len({n for _, n in nets}) < 3:
                continue
            for i in range(3):
                for j in range(i + 1, 3):
                    out.append((ref, nets[i][0], nets[i][1],
                                nets[j][0], nets[j][1]))
        return sorted(out)

    def apply(self, p, site):
        ref, pa, na, pb, nb = site
        q = _clone(p)
        _move(q, ref, pa, na, nb)
        _move(q, ref, pb, nb, na)
        return self._m(site, q, [ref], [na, nb],
                       f"{ref} pins {pa}/{pb} swapped")


class ReversePolarized(Op):
    """A diode or polarized capacitor fitted backwards."""
    name, cls = "reverse_polarized", "polarity"

    def sites(self, p):
        cp = _comp_pins(p)
        out = []
        for ref, pins in cp.items():
            if len(pins) != 2 or len(set(pins.values())) != 2:
                continue
            comp = p["components"].get(ref, {})
            lib = " ".join(comp.get("libsource") or ()).upper()
            if _kind(ref) == "D" and "LED" not in lib and "ZENER" not in lib:
                pass
            elif _kind(ref) == "C" and re.search(r"CP|POLAR|ELEC|TANT", lib):
                pass
            else:
                continue
            (pa, na), (pb, nb) = sorted(pins.items())
            out.append((ref, pa, na, pb, nb))
        return sorted(out)

    apply = SwapTransistor.apply


class RailUp(Op):
    """An IC supply pin on a higher rail than the one it was on (a 3.3 V
    part's VDD on the 5 V net)."""
    name, cls = "supply_rail_up", "supply_overvoltage"

    def sites(self, p):
        rails = {n: v for n in p["nets"]
                 if (v := _net_volts(n)) is not None and not _is_gnd_net(n)}
        if not rails:
            return []
        out = set()
        for net, members in p["nets"].items():
            v = rails.get(net)
            if v is None or v > 3.6:
                continue
            higher = [n for n, w in rails.items() if w >= max(5.0, v + 1.4)]
            if not higher:
                continue
            dst = min(higher, key=lambda n: (rails[n], n))
            for m in members:
                if _is_ic(m["ref"]) and _SUPPLY_FUNC_RE.match(_func(m)):
                    out.add((m["ref"], net, dst))
        return sorted(out)

    def apply(self, p, site):
        ref, net, dst = site
        q = _clone(p)
        # every pin of REF on that rail moves, as a wrong rail label would
        moved = [pn for pn, n in _comp_pins(p)[ref].items() if n == net]
        for pn in moved:
            _move(q, ref, pn, net, dst)
        at = [f"{ref}.{pn}" for pn in moved]
        mu = self._m(site, q, [ref], [net, dst],
                     f"{ref} supply moved {net} -> {dst}", at=at)
        # only the moved part's own consequence counts: it now drives its
        # receivers too high, its drivers now reach too low for it, or a
        # finding names it; a finding on another part sharing a rail does
        # not (#1677 review)
        mu.expect["by_kind"] = {
            "io_domain_overdrive": {"refs": [ref], "role": "driver"},
            "io_domain_underdrive": {"refs": [ref], "role": "receiver"},
            "pin_level": {"refs": [ref], "at": at},
            "abs_max": {"refs": [ref], "at": at}}
        return mu


class DropBusMember(Op):
    """One part's pin left off a shared bus line (it reads as a dangling
    pin on that part)."""
    name, cls = "drop_bus_member", "bus_member_dropped"

    def sites(self, p):
        out = []
        for net, members in p["nets"].items():
            if net.startswith(("Net-(", "unconnected-")) or not _BUS_RE.search(
                    net.upper().rsplit("/", 1)[-1]):
                continue
            ics = [m for m in members if _is_ic(m["ref"])]
            if len(ics) < 2:
                continue
            for m in ics:
                out.append((m["ref"], m["pin"], net))
        return sorted(out)

    def apply(self, p, site):
        ref, pin, net = site
        q = _clone(p)
        _move(q, ref, pin, net, _float_name(ref, pin))
        return self._m(site, q, [], [net, _float_name(ref, pin)],
                       f"{ref}.{pin} left off {net}", at=[f"{ref}.{pin}"])


OPERATORS = [FloatPin(), DropPull(), RetieStrap(), DropExternal(),
             SwapPair("pin_net_swap"), SwapPair("uart_direction"),
             GroundIsland(), SwapTransistor(), ReversePolarized(), RailUp(),
             DropBusMember()]

# ---------------------------------------------------------------- adapter


def boards(cache: Path = CACHE) -> list[str]:
    runs = cache / "runs"
    return sorted(d.name for d in runs.iterdir()
                  if (d / "rev_b.net").is_file()) if runs.is_dir() else []


def load(name: str) -> dict:
    import netlist_audit as na  # noqa: PLC0415
    return na.parse_netlist(CACHE / "runs" / name / "rev_b.net")


def check(parsed: dict) -> list[dict]:
    """netlist_audit's findings as the corpus runs it: no constraints, so
    power_undeclared is dropped."""
    import netlist_audit as na  # noqa: PLC0415
    v, _ = na.audit(parsed, {}, None)
    out = [x for x in v if x.get("kind") != "power_undeclared"]
    for x in out:
        # a pin finding from a check that predates `at`: its one part's pin
        if not x.get("at") and x.get("pin_number") \
                and len(x.get("refs") or ()) == 1:
            x["at"] = [f"{x['refs'][0]}.{x['pin_number']}"]
    return out


def load_triage(path: Path = TRIAGE) -> list[dict]:
    if not path.is_file():
        return []
    import yaml  # noqa: PLC0415
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(
        "verdicts", [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--boards", help="comma list (default: every board in "
                   "the cache)")
    r.add_argument("--per-op", type=int, default=3)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--label", default="")
    r.add_argument("--out")
    r.add_argument("--brief", action="store_true", help="print only "
                   "{caught, seeded, rate, false, info} (for design_bench --seeded)")
    t = sub.add_parser("table")
    t.add_argument("report")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    a = ap.parse_args(argv)
    if a.cmd == "table":
        return mutation.main(["table", a.report])
    if a.cmd == "compare":
        return mutation.main(["compare", a.before, a.after])
    names = a.boards.split(",") if a.boards else boards()
    if not names:
        print(f"seeded_bench: no boards under {CACHE}/runs "
              "(run errata_corpus.py first)", file=sys.stderr)
        return 2
    rep = mutation.run(names, load, OPERATORS, check, per_op=a.per_op,
                       seed=a.seed, triage=load_triage(), workers=a.workers,
                       weights=CLASS_WEIGHTS, label=a.label)
    text = json.dumps(rep, indent=1, default=str)
    if a.brief:
        if a.out:
            Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"caught": rep["caught"], "seeded": rep["mutants"],
                          "rate": rep["catch_rate"],
                          "rate_weighted": rep["catch_rate_weighted"],
                          "false": rep["false_findings"],
                          "info": rep["info_findings"]}))
    elif a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(mutation.table(rep))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
