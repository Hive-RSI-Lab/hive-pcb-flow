"""Signal level checks for sim_board (#1642): where a declared signal takes
an op-amp's pins and an analog switch's switched nets.

 - opamp_headroom: at the signal's peak an op-amp stage's + input leaves its
   input common-mode range, or its output leaves the swing the part reaches
   into that load on the supply it has (reference/opamp_cm.yaml `vcm`,
   `vout`; the rails themselves for a part with no row).
 - analog_switch_outside_rails: a switched net of an analog switch or mux
   goes below its negative or above its positive supply pin
   (reference/analog_switches.yaml), where its body diodes conduct.

Signals are the levels the constraints already declare on connector pins:
`line_inputs` (Vrms, dBV or dBu around 0 V), `input_drive` (v_low to
v_high) and `interface_levels` (min to max). Each source pin is taken alone,
the others held at the middle of their range. The network it reaches
through resistors, capacitors, inductors, beads, closed switches and op-amps
with DC feedback to their - input is solved by nodal analysis, once at DC
(capacitors open) and once at 1 kHz with every rail at AC ground. An op-amp
is ideal, so a stage's output is what the resistors ask for; the check is
whether the part can give it. A net another chip's output, a transistor, a
series diode or a pot also drives is not judged, nor is anything that
follows it.
"""
from __future__ import annotations

import cmath
import math
import re

import input_headroom

FREQ_HZ = 1000.0
MAX_NETS = 40
MAX_THROWS = 8
R_SHORT = 1e-3
R_SWITCH = 1.0
GMIN = 1e-12
AMP_TOL_V = 0.005
SWITCH_TOL_V = 0.02
CLAMP_VF = 0.3
VDC_MIN = 1e-6

# ------------------------------------------------------------ op-amp pins

_U = "([A-D1-4])?"
_IN_RE = re.compile(rf"^{_U}(?:V?IN)?{_U}([+-])(?:V?IN)?{_U}$")
_INPN_RE = re.compile(rf"^IN([PN]){_U}$")
_NI_RE = re.compile(rf"^{_U}(NI|INV)$")
_OUT_RE = re.compile(rf"^(?:V?OUT|VO){_U}$|^([A-D1-4])V?OUT$")
_VPOS_RE = re.compile(r"^(?:V\+|VS\+|VCC\+?|VDD|\+VS|V_?POS)$")
_VNEG_RE = re.compile(r"^(?:V-|VS-|VCC-|VEE|VSS|-VS|GND|V_?NEG)$")
# {pin count: [(+, -, out)]}, the standard dual and quad packages
STD_UNITS = {8: [("3", "2", "1"), ("5", "6", "7")],
             14: [("3", "2", "1"), ("5", "6", "7"),
                  ("10", "9", "8"), ("12", "13", "14")]}


def _fn(p) -> str:
    return re.sub(r"[\s_]", "", (p["fn"] or [""])[0])


def _unit(ch: str | None) -> str:
    return {"1": "A", "2": "B", "3": "C", "4": "D"}.get(ch or "", ch or "")


def _pin_role(p) -> tuple[str, str] | None:
    """('+'|'-'|'out', unit letter) of an op-amp pin, '' for no unit."""
    fn = _fn(p)
    m = _IN_RE.match(fn)
    if m:
        return m.group(3), _unit(m.group(1) or m.group(2) or m.group(4))
    m = _INPN_RE.match(fn)
    if m:
        return ("+" if m.group(1) == "P" else "-"), _unit(m.group(2))
    m = _NI_RE.match(fn)
    if m:
        return ("+" if m.group(2) == "NI" else "-"), _unit(m.group(1))
    m = _OUT_RE.match(fn)
    if m:
        return "out", _unit(m.group(1) or m.group(2))
    if fn in ("", "~") and p.get("type") == "output":
        return "out", ""
    return None


_KEY = {"+": "inp", "-": "inn", "out": "out"}


def has_amp_inputs(c) -> bool:
    """The part has a + and a - input pin, paired with an output or not."""
    return {"+", "-"} <= {(_pin_role(p) or ("",))[0]
                          for p in c["pins"].values()}


def amp_unit_pins(c) -> list[dict]:
    """[{unit, inp, inn, out}] (pin numbers) of an op-amp-shaped part.

    KiCad names every amplifier's pins + and - and leaves the output's name
    empty, so a dual's or quad's pins are told apart by the symbol's units
    (`c["units"]`, [(name, [pin])], written by KiCad 10's export), and by the
    standard package pin numbers in a netlist without them."""
    roles = {pin: r for pin, p in c["pins"].items() if (r := _pin_role(p))}
    clash = len(set(roles.values())) < len(roles)
    units: dict[str, dict] = {}
    groups = [(name, [p for p in pins if p in roles])
              for name, pins in c.get("units") or []]
    groups = [(name, pins) for name, pins in groups if pins]
    if len(groups) > 1 and not any(u for _, u in roles.values()):
        for name, pins in groups:
            got = {_KEY[roles[p][0]]: p for p in pins}
            if len(got) == len(pins) == 3:
                units[name] = got
    if units:
        pass
    elif clash:
        top = max((int(p) for p in c["pins"] if p.isdigit()), default=0)
        # an exposed pad is numbered one past the package's own pins
        for i, trio in enumerate(STD_UNITS.get(top) or
                                 STD_UNITS.get(top - 1) or []):
            if [roles.get(p, ("",))[0] for p in trio] == ["+", "-", "out"]:
                units["ABCD"[i]] = dict(zip(("inp", "inn", "out"), trio))
    else:
        for pin, (role, u) in roles.items():
            units.setdefault(u, {})[_KEY[role]] = pin
    return [{"unit": u, **d} for u, d in sorted(units.items()) if len(d) == 3]


def amp_units(c) -> list[dict]:
    """[{unit, inp, inn, out}] (nets) of an op-amp-shaped part."""
    return [{"unit": u["unit"], **{k: c["pins"][u[k]]["net"]
                                   for k in ("inp", "inn", "out")}}
            for u in amp_unit_pins(c)]


def _supply(c, ctx) -> tuple[float, float, str, str] | None:
    """(V-, V+, V- net, V+ net) from a part's supply pins on known nets."""
    known = {}
    for side, rx in (("pos", _VPOS_RE), ("neg", _VNEG_RE)):
        nets = {p["net"] for p in c["pins"].values() if rx.match(_fn(p))}
        if len(nets) != 1:
            return None
        n = nets.pop()
        if n not in ctx.volts:
            return None
        known[side] = n
    lo, hi = ctx.volts[known["neg"]], ctx.volts[known["pos"]]
    return (lo, hi, known["neg"], known["pos"]) if hi > lo else None


def _match(rows, c, part):
    names = [c["value"], c.get("mpn") or "", (part or {}).get("mpn") or ""]
    return next((r for r in rows for n in names
                 if n and re.search(r["match"], n.strip(), re.I)), None)


# ----------------------------------------------------------------- network

class Net:
    """The board's linear network for one switch position."""

    def __init__(self, ctx, amps, closed):
        self.ctx, self.amps = ctx, amps
        self.edges: dict[str, list] = {}
        for e in ctx.elems:
            if e["kind"] in ("R", "L", "C"):
                self._add(e["kind"], *e["nets"], e["value"])
        for a, b in closed:
            if a != b:
                self._add("R", a, b, R_SWITCH)
        self.at_in: dict[str, list] = {}
        self.at_out: dict[str, list] = {}
        for i, a in enumerate(amps):
            for n in {a["inp"], a["inn"]}:
                self.at_in.setdefault(n, []).append(i)
            self.at_out.setdefault(a["out"], []).append(i)

    def _add(self, kind, a, b, v):
        self.edges.setdefault(a, []).append((kind, b, v))
        self.edges.setdefault(b, []).append((kind, a, v))

    def flood(self, start, fixed, broken=()):
        """{net: hops} a signal at START reaches, or None past MAX_NETS."""
        seen, todo = {start: 0}, [start]
        while todo:
            n = todo.pop(0)
            nxt = [b for _, b, _ in self.edges.get(n, ())]
            nxt += [self.amps[i]["out"] for i in self.at_in.get(n, ())
                    if i not in broken]
            for i in self.at_out.get(n, ()):
                if i not in broken:
                    nxt += [self.amps[i]["inp"], self.amps[i]["inn"]]
            for b in nxt:
                if b in seen or b in fixed:
                    continue
                seen[b] = seen[n] + 1
                if len(seen) > MAX_NETS:
                    return None
                todo.append(b)
        return seen

    def tied(self, nets, fixed, broken=()) -> set[str]:
        """The nets whose DC level something sets."""
        ok = {n for n in nets if n in fixed}
        grew = True
        while grew:
            grew = False
            for n in nets:
                if n in ok:
                    continue
                if any(k != "C" and (b in ok or b in fixed)
                       for k, b, _ in self.edges.get(n, ())) or any(
                        i not in broken and (self.amps[i]["inp"] in ok
                                             or self.amps[i]["inp"] in fixed)
                        for i in self.at_out.get(n, ())):
                    ok.add(n)
                    grew = True
        return ok

    def tainted(self, bad, ideal, broken=()) -> set[str]:
        """BAD nets and every net whose level depends on one. IDEAL nets
        (fixed, the source) and op-amp outputs hold their own level."""
        seen = {n for n in bad if n not in ideal}
        todo = list(seen)
        held = {a["out"] for i, a in enumerate(self.amps) if i not in broken}
        while todo:
            n = todo.pop()
            nxt = [b for _, b, _ in self.edges.get(n, ()) if b not in held]
            nxt += [self.amps[i]["out"] for i in self.at_in.get(n, ())
                    if i not in broken]
            for b in nxt:
                if b not in seen and b not in ideal:
                    seen.add(b)
                    todo.append(b)
        return seen

    def solve(self, nets, fixed, omega, broken=()):
        """({net: volts}, {amp index: amps out}) or None when singular.
        FIXED holds every known net's (complex) volts."""
        free = [n for n in nets if n not in fixed]
        amps = [i for i, a in enumerate(self.amps)
                if i not in broken and a["out"] in free]
        at = {n: i for i, n in enumerate(free)}
        size = len(free) + len(amps)
        m = [[0j] * (size + 1) for _ in range(size)]
        for n in free:
            r = m[at[n]]
            r[at[n]] += GMIN
            for kind, b, v in self.edges.get(n, ()):
                if kind == "C":
                    y = 1j * omega * v
                elif kind == "L":
                    y = 1 / complex(R_SHORT, omega * v)
                else:
                    y = 1 / max(v, R_SHORT)
                r[at[n]] += y
                if b in at:
                    r[at[b]] -= y
                else:
                    r[size] += y * fixed.get(b, 0)
        for j, i in enumerate(amps):
            a, row = self.amps[i], m[len(free) + j]
            m[at[a["out"]]][len(free) + j] -= 1     # current out of the amp
            for n, s in ((a["inp"], 1), (a["inn"], -1)):
                if n in at:
                    row[at[n]] += s
                else:
                    row[size] -= s * fixed.get(n, 0)
        x = _gauss(m)
        if x is None:
            return None
        volts = {n: x[at[n]] for n in free}
        volts.update({n: complex(fixed[n]) for n in nets if n in fixed})
        return volts, {i: x[len(free) + j] for j, i in enumerate(amps)}


def _gauss(m):
    n = len(m)
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        if abs(m[p][i]) < 1e-15:
            return None
        m[i], m[p] = m[p], m[i]
        for r in range(i + 1, n):
            f = m[r][i] / m[i][i]
            if f:
                for k in range(i, n + 1):
                    m[r][k] -= f * m[i][k]
    x = [0j] * n
    for i in range(n - 1, -1, -1):
        x[i] = (m[i][n] - sum(m[i][k] * x[k] for k in range(i + 1, n))) \
            / m[i][i]
    return x if all(cmath.isfinite(v) for v in x) else None


# ----------------------------------------------------------------- sources

def sources(ctx) -> list[dict]:
    """[{ref, pin, net, lo, mid, hi, said}] of the declared connector
    levels, one per net."""
    out, seen = [], set()

    def add(key, e, lo, hi, said):
        ref = str(e.get("ref") or "").strip()
        c = ctx.comps.get(ref)
        if c is None:
            return
        want = {str(p).upper() for p in e.get("pins") or []}
        for pin in sorted(c["pins"], key=lambda p: (len(p), p)):
            p = c["pins"][pin]
            if p["net"] in ctx.volts or p["net"] in seen or (
                    want and pin.upper() not in want
                    and not want & set(p["fn"])):
                continue
            seen.add(p["net"])
            out.append({"ref": ref, "pin": pin, "net": p["net"], "lo": lo,
                        "hi": hi, "mid": (lo + hi) / 2,
                        "said": f"{said} at {ref}.{pin}", "key": key})

    cons = ctx.cons if isinstance(ctx.cons, dict) else {}
    for e in cons.get("line_inputs") or []:
        if isinstance(e, dict):
            vrms, said = input_headroom.level_vrms(e)
            if vrms:
                pk = vrms * math.sqrt(2)
                add("line_inputs", e, -pk, pk, said)
    for key, klo, khi in (("input_drive", "v_low", "v_high"),
                          ("interface_levels", "min", "max")):
        for e in cons.get(key) or []:
            if not isinstance(e, dict):
                continue
            lo, hi = e.get(klo, 0.0), e.get(khi)
            if all(isinstance(v, (int, float)) and not isinstance(v, bool)
                   for v in (lo, hi)) and hi >= lo:
                add(key, e, float(lo), float(hi), f"{lo:g} to {hi:g} V")
    return out


# -------------------------------------------------------------- the checks

_DRIVEN_TYPES = ("output", "tri_state", "open_collector", "open_emitter",
                 "power_out")
_QUIET_KINDS = {"R", "C", "L", "FB", "D", "LED", "TP", "J", "P", "CN", "CON",
                "U", "IC", "H", "MH", "Y", "X"}


def barrier_nets(ctx, amp_refs, switch_refs) -> dict[str, str]:
    """{net: part} where a part the network leaves out sets or loads the
    level: a chip's output, a transistor, a pot, a switch, a relay, a
    diode or passive that did not read."""
    out: dict[str, str] = {}
    modelled = {e.get("comp") or e["ref"] for e in ctx.elems}
    for ref in ctx.refs:
        c = ctx.comps[ref]
        kind = c["kind"]
        for p in c["pins"].values():
            if p["net"] in ctx.volts:
                continue
            if kind in ("U", "IC"):
                if ref in switch_refs or (ref in amp_refs
                                          and p["net"] in amp_refs[ref]):
                    continue
                if (p.get("type") or "").split("+")[0] in _DRIVEN_TYPES or \
                        re.match(r"^(?:V?OUT|VO\d?$|DOUT|AOUT)", _fn(p)):
                    out.setdefault(p["net"], ref)
            elif kind == "Q":
                if _fn(p) not in ("G", "G1", "G2"):
                    out.setdefault(p["net"], ref)
            elif kind not in _QUIET_KINDS or (
                    kind in ("R", "C", "L", "FB", "D", "LED")
                    and ref not in modelled):
                out.setdefault(p["net"], ref)
    for e in ctx.elems:
        if e["kind"] == "D" and not any(n in ctx.volts for n in e["nets"]):
            for n in e["nets"]:
                out.setdefault(n, e["ref"])
    return out


def _clamped(levels, ctx) -> dict[str, str]:
    """{net: diode} where a diode to a known net conducts at this level."""
    out = {}
    for n, (lo, hi) in levels.items():
        for e in ctx.by_net.get(n, ()):
            if e["kind"] != "D":
                continue
            o = e["k"] if e["a"] == n else e["a"]
            if o not in ctx.volts:
                continue
            v, bv = ctx.volts[o], e.get("bv")
            zen = bv if e.get("type") in ("zener", "tvs") and bv else None
            up = hi - v > (CLAMP_VF if e["a"] == n else zen or math.inf)
            dn = v - lo > (zen or math.inf if e["a"] == n else CLAMP_VF)
            if up or dn:
                out[n] = e["ref"]
    return out


def _vout_limits(row, z):
    """The datasheet swing row for an effective load of Z ohms."""
    rows = sorted((row or {}).get("vout") or [], key=lambda r: r["rl_ohm"])
    if not rows:
        return None
    fit = [r for r in rows if r["rl_ohm"] <= z * 1.001]
    return fit[-1] if fit else rows[0]


class _Case:
    """One source (or none) in one switch position, solved."""

    def __init__(self, ctx, net, src, fixed, bad, broken=()):
        self.ok, self.why = False, None
        self.levels, self.dc, self.ac, self.iout = {}, {}, {}, {}
        dcfix = {**ctx.volts, **fixed}
        if src:
            dcfix[src["net"]] = src["mid"]
            self.hops = net.flood(src["net"], {n for n in dcfix
                                               if n != src["net"]}, broken)
        else:
            self.hops = None
        if self.hops is None:
            self.why = f"it reaches more than {MAX_NETS} nets"
            return
        nets = list(self.hops)
        # an op-amp on the edge needs both its inputs solved
        mid = net.solve(nets, dcfix, 0.0, broken)
        acfix = {n: 0.0 for n in dcfix}
        acfix[src["net"]] = (src["hi"] - src["lo"]) / 2
        ac = net.solve(nets, acfix, 2 * math.pi * FREQ_HZ, broken)
        sols = [mid]
        if src["key"] != "line_inputs":
            for v in (src["lo"], src["hi"]):
                sols.append(net.solve(nets, {**dcfix, src["net"]: v}, 0.0,
                                      broken))
        if ac is None or None in sols:
            self.why = "its network does not solve"
            return
        tied = net.tied(nets, dcfix, broken)
        ideal = set(dcfix)
        drop = net.tainted(bad, ideal, broken)
        for n in nets:
            pk = abs(ac[0][n])
            vs = [s[0][n].real for s in sols]
            self.levels[n] = (min(vs + [vs[0] - pk]), max(vs + [vs[0] + pk]))
            self.dc[n], self.ac[n] = vs[0], pk
        clamp = _clamped({n: v for n, v in self.levels.items()
                          if n in tied and n not in drop}, ctx)
        # a clamp on the source's own net holds what everything after it sees
        if src["net"] in clamp:
            drop = set(nets)
        drop |= net.tainted(clamp, ideal, broken)
        self.clamp = clamp
        self.good = {n for n in nets if n in tied and n not in drop}
        for i, amps in ac[1].items():
            self.iout[i] = (abs(amps), max(abs(s[1].get(i, 0)) for s in sols))
        self.ok = True


def run(ctx, amp_rows, switch_rows) -> None:
    facts = ctx.facts
    facts["opamp_headroom"], facts["analog_switches"] = [], []
    amps, amp_refs = _find_amps(ctx, amp_rows)
    switches = _find_switches(ctx, switch_rows)
    if not amps and not switches:
        return
    srcs = sources(ctx)
    sw_refs = {s["ref"] for s in switches}
    bad = barrier_nets(ctx, amp_refs, sw_refs)
    n_pos = min(MAX_THROWS, max((len(t["throws"]) for s in switches
                                 for t in s["sections"]), default=1))
    worst: dict[tuple, dict] = {}
    reached_amps, reached_sw, left = set(), set(), {}
    held = {s["net"]: s["mid"] for s in srcs}
    for src in srcs:
        others = {n: v for n, v in held.items() if n != src["net"]}
        for k in range(n_pos):
            closed = [(t["com"], t["throws"][k % len(t["throws"])])
                      for s in switches for t in s["sections"] if t["throws"]]
            net = Net(ctx, amps, closed)
            _judge_source(ctx, net, src, others, bad, amps, switches, worst,
                          reached_amps, reached_sw, left)
            if not _touches_switch(net, src, ctx, others, switches):
                break
    _static_switches(ctx, amps, switches, bad, held, worst, reached_sw)
    for _, w in sorted(worst.items(), key=lambda x: str(x[0])):
        w["emit"]()
    _unreached(ctx, amps, switches, srcs, reached_amps, reached_sw, left)


def _touches_switch(net, src, ctx, others, switches) -> bool:
    seen = net.flood(src["net"], set(ctx.volts) | set(others)) or {}
    return any(n in seen for s in switches for n in s["nets"])


def _judge_source(ctx, net, src, others, bad, amps, switches, worst,
                  reached_amps, reached_sw, left):
    broken: set[int] = set()
    cut: set[str] = set()
    while True:
        case = _Case(ctx, net, src, others, set(bad) | cut, broken)
        if not case.ok:
            left.setdefault(src["said"], case.why)
            return
        for n in case.hops:
            if n in bad and n != src["net"]:
                left.setdefault(src["said"], f"{bad[n]} also sets {n}")
        for n, d in case.clamp.items():
            left.setdefault(src["said"], f"{d} clamps {n}")
        # the devices in the order the signal meets them: once one is out of
        # its range, what follows it is not judged
        todo = []
        for i, a in enumerate(amps):
            if i not in broken and a["out"] in case.good and \
                    (a["inp"] in case.good or a["inp"] in ctx.volts):
                todo.append((case.hops[a["out"]], 1, i, a))
        for j, s in enumerate(switches):
            for n in s["nets"]:
                if n in case.good and (s["ref"], n) not in cut:
                    todo.append((case.hops[n], 0, j, (s, n)))
        fresh = False
        for hop, kind, i, what in sorted(todo, key=lambda t: t[:3]):
            if kind:
                reached_amps.add(i)
                out = _judge_amp(ctx, what, i, case, src, worst)
                if out:
                    broken.add(i)
                    cut.add(what["out"])
                    fresh = True
                    break
            else:
                s, n = what
                reached_sw.add(s["ref"])
                if _judge_switch(ctx, s, n, case.levels[n], src["said"],
                                 worst):
                    cut |= {(s["ref"], n)}
                    # what the switch passes on is clipped by its diodes
                    after = [x for t in s["sections"] if n in
                             (t["com"], *t["throws"])
                             for x in (t["com"], *t["throws"]) if x != n]
                    cut |= {x for x in after if x not in cut
                            and case.hops.get(x, 0) > hop}
                    fresh = True
                    break
        if not fresh:
            return


def _find_amps(ctx, rows):
    amps, refs = [], {}
    for ref in ctx.refs:
        c = ctx.comps[ref]
        if c["kind"] not in ("U", "IC"):
            continue
        part = ctx.parts.get(ref)
        row = _match(rows, c, part)
        text = (part or {}).get("description") or ""
        if row and row.get("kind") != "opamp" or \
                not row and re.search(r"comparator", text, re.I):
            continue
        sup = _supply(c, ctx)
        for u in amp_units(c):
            if u["out"] in ctx.volts or not _dc_feedback(u, ctx):
                continue
            refs.setdefault(ref, set()).add(u["out"])
            amps.append({**u, "ref": ref, "row": row, "supply": sup,
                         "value": c["value"]})
    return amps, refs


def _dc_feedback(u, ctx) -> bool:
    """The output reaches the - input through resistors or inductors."""
    seen, todo = {u["out"]}, [u["out"]]
    while todo:
        n = todo.pop()
        if n == u["inn"]:
            return True
        for e in ctx.by_net.get(n, ()):
            if e["kind"] in ("R", "L"):
                for b in e["nets"]:
                    if b not in seen and b not in ctx.volts and \
                            (b == u["inn"] or len(seen) < 6):
                        seen.add(b)
                        todo.append(b)
    return False


def _keep(worst, key, over, emit):
    if key not in worst or over > worst[key]["over"] + 1e-9:
        worst[key] = {"over": over, "emit": emit}


def _name(a) -> str:
    return a["ref"] + (f" unit {a['unit']}" if a["unit"] else "")


def _judge_amp(ctx, a, i, case, src, worst) -> bool:
    if a["supply"] is None:
        return False
    vneg, vpos, _, pnet = a["supply"]
    row = a["row"]
    sev = "error" if not row or row.get("verified") else "warning"
    note = "" if sev == "error" else " (typed from memory, not re-read)"
    bad = False
    rec = {"ref": a["ref"], "unit": a["unit"], "source": src["said"],
           "supply": [vneg, vpos]}
    inp = a["inp"]
    if row and inp in case.good and case.ac[inp] > VDC_MIN:
        lo, hi = case.levels[inp]
        lim = vneg + row["vcm"][0], vpos + row["vcm"][1]
        rec["in_v"], rec["in_limit"] = _r(lo, hi), _r(*lim)
        dc_in = lim[0] - 1e-6 <= case.dc[inp] <= lim[1] + 1e-6
        over = max(lim[0] - lo, hi - lim[1])
        # a DC level already outside is netlist_audit input_common_mode's
        if dc_in and over > AMP_TOL_V:
            bad = True
            low = lim[0] - lo >= hi - lim[1]

            def emit(lo=lo, hi=hi, lim=lim, low=low):
                ctx.vio("opamp_headroom", sev, [a["ref"]], inp,
                        f"{src['said']} takes the + input of {_name(a)} "
                        f"({a['value']}) {'down' if low else 'up'} to "
                        f"{lo if low else hi:.3g} V and its input range on "
                        f"{vneg:g} to {vpos:g} V is {lim[0]:.3g} to "
                        f"{lim[1]:.3g} V ({_src(row)}{note}): bias it nearer "
                        "the middle, attenuate the signal or raise the "
                        "supply", side="input", unit=a["unit"],
                        level_v=_r(lo, hi), limit_v=_r(*lim))
            _keep(worst, ("amp", a["ref"], a["unit"], "in"), over, emit)
    out = a["out"]
    lo, hi = case.levels[out]
    iac, idc = case.iout.get(i, (0.0, 0.0))
    if case.ac[out] > VDC_MIN or hi - lo > VDC_MIN:
        z = max(case.ac[out] / iac if iac > 1e-12 else math.inf, 1e-3)
        r = _vout_limits(row, z)
        lim = (vneg + r["lo"], vpos + r["hi"]) if r else (vneg, vpos)
        rec.update(out_v=_r(lo, hi), out_limit=_r(*lim),
                   load_ohm=round(z) if z < 1e9 else None)
        over = max(lim[0] - lo, hi - lim[1])
        if over > AMP_TOL_V:
            bad = True
            low = lim[0] - lo >= hi - lim[1]
            osev = sev if r else "error"
            what = (f"swings {lim[0]:.3g} to {lim[1]:.3g} V into "
                    f"{r['rl_ohm'] / 1e3:g} kohm ({_src(row)}{note})" if r
                    else "cannot pass its supply pins")

            def emit(lo=lo, hi=hi, lim=lim, low=low):
                ctx.vio("opamp_headroom", osev, [a["ref"]], out,
                        f"{src['said']} asks the output of {_name(a)} "
                        f"({a['value']}) for {lo if low else hi:.3g} V and on "
                        f"{vneg:g} to {vpos:g} V it {what}: it clips; lower "
                        "the stage's gain, centre its bias or raise the "
                        "supply", side="output", unit=a["unit"],
                        level_v=_r(lo, hi), limit_v=_r(*lim))
            _keep(worst, ("amp", a["ref"], a["unit"], "out"), over, emit)
    if len(ctx.facts["opamp_headroom"]) < 60 and \
            rec not in ctx.facts["opamp_headroom"]:
        ctx.facts["opamp_headroom"].append(rec)
    return bad


def _src(row) -> str:
    return str(row.get("source") or "").split(";")[0].split(" (")[0].strip()


def _r(*v):
    return [round(x, 3) for x in v]


# ---------------------------------------------------------------- switches

def _find_switches(ctx, rows):
    out = []
    for ref in ctx.refs:
        c = ctx.comps[ref]
        if c["kind"] not in ("U", "IC"):
            continue
        row = _match(rows, c, ctx.parts.get(ref))
        if row is None:
            continue

        def leave(why, ref=ref):
            ctx.unknowns.append({"ref": ref, "what": "analog switch range",
                                 "why": why})
        volts = {}
        for side in ("neg", "pos"):
            pin, names = row[side]["pin"], row[side]["names"]
            p = c["pins"].get(str(pin))
            if p is None or p["fn"] and not set(p["fn"]) & set(names):
                leave(f"pin {pin} is not its {'/'.join(names)}: another "
                      "package than reference/analog_switches.yaml has")
                break
            if p["net"] not in ctx.volts:
                leave(f"the volts of its supply {p['net']} are not known")
                break
            volts[side] = ctx.volts[p["net"]]
        if len(volts) < 2:
            continue
        nets = {pin: p["net"] for pin, p in c["pins"].items()}
        secs = [{"com": nets[str(s["com"])],
                 "throws": [nets[str(t)] for t in s["throws"]
                            if str(t) in nets]}
                for s in row["sections"] if str(s["com"]) in nets]
        ends = sorted({n for s in secs for n in (s["com"], *s["throws"])})
        out.append({"ref": ref, "value": c["value"], "row": row,
                    "sections": secs, "nets": ends,
                    "lo": volts["neg"] + row["range"][0],
                    "hi": volts["pos"] + row["range"][1],
                    "supply": (volts["neg"], volts["pos"])})
    return out


def _judge_switch(ctx, s, n, level, said, worst) -> bool:
    lo, hi = level
    rec = {"ref": s["ref"], "net": n, "source": said, "level_v": _r(lo, hi),
           "limit_v": _r(s["lo"], s["hi"])}
    if len(ctx.facts["analog_switches"]) < 60 and \
            rec not in ctx.facts["analog_switches"]:
        ctx.facts["analog_switches"].append(rec)
    over = max(s["lo"] - lo, hi - s["hi"])
    if over <= SWITCH_TOL_V:
        return False
    low = s["lo"] - lo >= hi - s["hi"]
    note = "" if s["row"].get("verified") else " (typed from memory, not " \
        "re-read)"

    def emit():
        ctx.vio("analog_switch_outside_rails", "error", [s["ref"]], n,
                f"{said} takes {n} {'down' if low else 'up'} to "
                f"{lo if low else hi:.3g} V and {s['ref']} ({s['value']}) "
                f"switches {s['lo']:.3g} to {s['hi']:.3g} V on its "
                f"{s['supply'][0]:g} to {s['supply'][1]:g} V supply "
                f"({_src(s['row'])}{note}): past it the switch clips and "
                "leaks into its other channels; bias or attenuate the "
                "signal, or give the switch a supply that covers it",
                level_v=_r(lo, hi), limit_v=_r(s["lo"], s["hi"]))
    _keep(worst, ("switch", s["ref"]), over, emit)
    return True


def _static_switches(ctx, amps, switches, bad, held, worst, reached):
    """Switched nets with a level no declared signal is needed for: a rail,
    or a net a divider between rails sets."""
    net = Net(ctx, amps, [])
    for s in switches:
        for n in s["nets"]:
            if n in ctx.volts:
                if n not in ctx.grounds:
                    reached.add(s["ref"])
                _judge_switch(ctx, s, n, (ctx.volts[n],) * 2, "its rail",
                              worst)
                continue
            fixed = {**ctx.volts, **held}
            if n in fixed:
                continue
            seen = net.flood(n, fixed)
            if seen is None or n not in net.tied(list(seen), ctx.volts) \
                    or n in net.tainted(set(bad), set(fixed)):
                continue
            if any(b in held for x in seen
                   for _, b, _ in net.edges.get(x, ())):
                continue
            sol = net.solve(list(seen), fixed, 0.0)
            if sol is None:
                continue
            v = sol[0][n].real
            lev = {n: (v, v)}
            if _clamped(lev, ctx):
                continue
            _judge_switch(ctx, s, n, (v, v), "its DC bias", worst)


def _unreached(ctx, amps, switches, srcs, reached_amps, reached_sw, left):
    keys = "line_inputs, input_drive or interface_levels"
    a = sorted({x["ref"] for i, x in enumerate(amps) if i not in reached_amps})
    s = sorted({x["ref"] for x in switches if x["ref"] not in reached_sw})
    if a:
        ctx.not_judged.append(
            f"opamp_headroom on {', '.join(a)}: no declared signal level "
            f"reaches it (constraints {keys})")
    if s:
        ctx.not_judged.append(
            f"analog_switch_outside_rails on {', '.join(s)}: no declared "
            f"signal level reaches it (constraints {keys})")
    if a or s:
        for said, why in sorted(left.items()):
            ctx.not_judged.append(
                f"signal {said}: not followed all the way, {why}")
    for x in sorted({x["ref"] for i, x in enumerate(amps)
                     if i in reached_amps and x["supply"] is None}):
        ctx.unknowns.append({"ref": x, "what": "op-amp supply",
                             "why": "a signal reaches it and the volts of its "
                                    "supply pins are not known"})
    for x in sorted({(x["ref"], x["value"]) for i, x in enumerate(amps)
                     if i in reached_amps
                     and not (x["row"] or {}).get("vout")}):
        ctx.unknowns.append({
            "ref": x[0], "what": "op-amp output swing",
            "why": f"no `vout` row for {x[1]} in reference/opamp_cm.yaml: "
                   "judged against its supply pins only"})
