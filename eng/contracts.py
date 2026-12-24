"""Terminal contracts: what each terminal of a part needs from the network
around it, checked on a graph of nodes, terminals and two-terminal elements.

Parent: interface contract checking on a connection graph
Domains: requirements, digital

It is design by contract on a graph: the same check as "every input port of
a block is driven" in RTL lint, "every valve pilot line has a defined
pressure" in hydraulics, "every service a container needs is wired" in a
deployment graph.

The graph:

- a Node has a `role`: `ground` (the reference), `supply` (a fixed source;
  `level` gives its value) or `signal`;
- a Terminal is one named connection point of an owner (a part's pin, a
  block's port) on a node, with a `direction`: `out` (can set the node),
  `in`, `bidir`, `passive`, `power` or `port` (the edge of the system:
  something outside may set the node, or may not be there);
- an Element joins two nodes and has a `kind` (R, C, L, D, switch, ... any
  names) and an optional numeric `value`. `momentary` elements (a push
  button) are left out of the static level. A `oneway` element (a diode, a
  check valve) passes flow only from `a` to `b`; one that feeds a node from
  a supply pulls it to that side; one that feeds it from a signal (a
  diode-OR of enables) adds no level, so a diode-OR with no pull of its
  own is left undefined when every source idles (a real fault: `defined`
  flags it), and `level` does not judge such a node.

A Contract names the terminals it applies to (`applies(terminal) -> bool`)
and the rules they must meet. Rules:

- `connected`: the node has something on it besides the terminal itself;
- `defined`: when idle the node sits at a known level: it is a supply or
  ground, another owner's out/bidir terminal drives it, or a chain of up to
  three static series elements (not C) joins it to a supply, a ground or
  such a driver (a pull, a series resistor). `ports=True` lets a port
  count, on the node or at the chain's end;
- `level` (want `high` or `low`): when no other owner drives the node, the
  level its ties and pulls give it is `want`. A node pulled both ways (a
  divider) gives no level and is not judged. `ports=True` skips a node a
  port is on (something outside may set it);
- `element` (kind, to, lo, hi): an element of `kind` joins the node to
  `to` (`ground`, `supply`, `any`, or `terminal:NAME` of the same owner),
  with `lo <= value <= hi` when given;
- `not_tied` (to): the node is not `to` (same targets as `element`).

Two checks need no contract, only the graph: `contention(graph)` finds a
node two owners' `out` terminals both set, and `forward_paths(graph)` a
oneway element that passes flow from a higher fixed level to a lower one:
`a` on a positive supply and `b` on ground, or `a` on ground and `b` on a
negative supply (a diode across a rail the wrong way round is a short; so
is a check valve from the pressure line straight to tank).

`check(graph, contracts)` gives findings: dicts with `rule`, `owner`,
`terminal`, `node`, `msg` and the contract's `why` and `source`, so the
reviewer (a model or a person) sees the claim, the reason and where it
came from, and may overrule it with a reason of its own.

Domain adapters: pcb-flow's is scripts/lib/pin_contracts.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

SCHEMA = "eng-contracts/1"

DRIVING = ("out", "bidir")


@dataclass
class Node:
    name: str
    role: str = "signal"          # ground | supply | signal
    level: float | None = None    # a supply's value (volts, bar, ...)


@dataclass
class Terminal:
    owner: str
    name: str
    node: str | None              # None: not connected at all
    direction: str = "passive"    # out | in | bidir | passive | power | port


@dataclass
class Element:
    name: str
    kind: str
    a: str
    b: str
    value: float | None = None
    momentary: bool = False
    oneway: bool = False          # passes a -> b only


@dataclass
class Rule:
    rule: str                     # connected | defined | level | element | not_tied
    want: str | None = None       # level: high | low
    kind: str | None = None       # element: the element kind
    to: str = "any"               # element / not_tied target
    lo: float | None = None
    hi: float | None = None
    ports: bool = False           # defined: a port counts as a driver
    rail: bool = False            # level: judge a pin tied straight to a
                                  # rail though other pins drive the rail
    severity: str = "error"


@dataclass
class Contract:
    name: str
    applies: Callable[[Terminal], bool]
    rules: list[Rule]
    why: str = ""
    source: str = ""


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    terminals: list[Terminal] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)

    def __post_init__(self):
        self._on: dict[str, list[Terminal]] = {}
        self._el: dict[str, list[Element]] = {}
        for t in self.terminals:
            if t.node is not None:
                self._on.setdefault(t.node, []).append(t)
        for e in self.elements:
            self._el.setdefault(e.a, []).append(e)
            if e.b != e.a:
                self._el.setdefault(e.b, []).append(e)

    def node(self, name: str) -> Node:
        return self.nodes.get(name) or Node(name)

    def terminals_on(self, node: str) -> list[Terminal]:
        return self._on.get(node, [])

    def elements_on(self, node: str) -> list[Element]:
        return self._el.get(node, [])

    def terminal(self, owner: str, name: str) -> Terminal | None:
        return next((t for t in self.terminals
                     if t.owner == owner and t.name == name), None)


def _far(e: Element, node: str) -> str:
    return e.b if e.a == node else e.a


def drivers(g: Graph, t: Terminal) -> list[Terminal]:
    """Other owners' terminals that can set T's node."""
    return [o for o in g.terminals_on(t.node)
            if o.owner != t.owner and o.direction in DRIVING]


def _side(n: Node) -> str:
    return "low" if n.role == "ground" or (n.level is not None
                                           and n.level <= 0) else "high"


@dataclass
class Reach:
    """What a node meets through static series elements (not C, not
    momentary, not oneway), up to `depth` hops: the supply/ground sides it
    is pulled to, and whether an owner's driving terminal or a port sits on
    the way (a series resistor from an output still drives the node)."""
    sides: set = field(default_factory=set)
    driven: bool = False
    port: bool = False
    fed: bool = False             # a oneway element feeds the node from a
                                  # source that may push it (a diode-OR)


def reach(g: Graph, node: str, owner: str | None = None,
          depth: int = 3) -> Reach:
    r = Reach()
    seen = {node}
    frontier = [node]
    for _ in range(depth):
        nxt = []
        for cur in frontier:
            for e in g.elements_on(cur):
                if e.oneway and e.b == cur and e.a != cur and cur == node:
                    up = g.node(e.a)
                    if up.role == "supply":
                        r.sides.add(_side(up))
                    elif up.role != "ground":
                        r.fed = True
                    continue
                if e.momentary or e.oneway or e.kind == "C":
                    continue
                far = g.node(_far(e, cur))
                if far.name in seen:
                    continue
                seen.add(far.name)
                if far.role in ("supply", "ground"):
                    r.sides.add(_side(far))
                    continue
                for t in g.terminals_on(far.name):
                    if t.owner != owner and t.direction in DRIVING:
                        r.driven = True
                    if t.owner != owner and t.direction == "port":
                        r.port = True
                nxt.append(far.name)
        frontier = nxt
    return r


def static_level(g: Graph, node: str, owner: str | None = None) -> str | None:
    """`high` or `low` when the node's ties and pulls (through series
    elements) give it one level with no other owner driving it; None when
    they give none or two, or a driver sits behind a series element."""
    n = g.node(node)
    if n.role in ("ground", "supply"):
        return _side(n)
    r = reach(g, node, owner)
    if r.driven or r.fed:
        return None
    return next(iter(r.sides)) if len(r.sides) == 1 else None


def _target(g: Graph, t: Terminal, node: str, to: str) -> bool:
    n = g.node(node)
    if to == "any":
        return True
    if to in ("ground", "supply"):
        return n.role == to
    if to.startswith("terminal:"):
        other = g.terminal(t.owner, to.split(":", 1)[1])
        return other is not None and other.node == node
    return node == to


def _alone(g: Graph, t: Terminal) -> bool:
    return t.node is None or (
        len([o for o in g.terminals_on(t.node) if o is not t]) == 0
        and not g.elements_on(t.node))


def check_terminal(g: Graph, t: Terminal, c: Contract) -> list[dict]:
    out = []

    def f(rule: Rule, msg: str):
        out.append({"rule": rule.rule, "contract": c.name, "owner": t.owner,
                    "terminal": t.name, "node": t.node, "severity": rule.severity,
                    "msg": msg, "why": c.why, "source": c.source})

    for r in c.rules:
        if r.rule == "connected":
            if _alone(g, t):
                f(r, f"{t.owner}.{t.name} is not connected")
            continue
        if _alone(g, t):
            continue                  # `connected` speaks for an open pin
        n = g.node(t.node)
        driven = drivers(g, t)
        ports = [o for o in g.terminals_on(t.node)
                 if o.owner != t.owner and o.direction == "port"]
        if r.rule == "defined":
            if n.role in ("supply", "ground") or driven or (r.ports and ports):
                continue
            far = reach(g, t.node, t.owner)
            if far.sides or far.driven or (r.ports and far.port):
                continue
            f(r, f"{t.owner}.{t.name} on {t.node}: nothing sets its level "
                 "(no driver, no pull, no tie)")
        elif r.rule == "level":
            # tied straight to a rail, the rail is the level: other parts'
            # pins on it (a GND pad drawn passive, a regulator's output, the
            # connector that feeds it) don't drive it anywhere else. A
            # supply rail counts only when it is the part's own (another of
            # its pins is on it): a comparator enable (the LM66100's CE
            # against VIN) tied to another rail is a design, not a level
            tied = r.rail and (n.role == "ground" or (
                n.role == "supply" and any(
                    o.owner == t.owner and o is not t
                    for o in g.terminals_on(t.node))))
            if not tied and (driven or (r.ports and (
                    ports or reach(g, t.node, t.owner).port))):
                continue
            lv = static_level(g, t.node, t.owner)
            if lv is not None and lv != r.want:
                how = "tied" if n.role in ("supply", "ground") else "pulled"
                f(r, f"{t.owner}.{t.name} is {how} {lv} on {t.node} with "
                     f"nothing else driving it; it must sit {r.want} to run")
        elif r.rule == "element":
            ok = any(e.kind == r.kind
                     and _target(g, t, _far(e, t.node), r.to)
                     and (r.lo is None or (e.value is not None and e.value >= r.lo))
                     and (r.hi is None or (e.value is not None and e.value <= r.hi))
                     for e in g.elements_on(t.node))
            if not ok:
                rng = "" if r.lo is None and r.hi is None else \
                    f" ({r.lo if r.lo is not None else ''}..{r.hi if r.hi is not None else ''})"
                f(r, f"{t.owner}.{t.name} on {t.node}: no {r.kind}{rng} to {r.to}")
        elif r.rule == "not_tied":
            if _target(g, t, t.node, r.to):
                f(r, f"{t.owner}.{t.name} is tied to {r.to} ({t.node})")
    return out


def contention(g: Graph) -> list[dict]:
    """Signal nodes that two or more owners' `out` terminals both set (two
    outputs fighting: TX joined to TX). Supply and ground nodes are left
    out: parallel sources there are a design choice this cannot judge."""
    out = []
    for node, ts in sorted(g._on.items()):
        outs = [t for t in ts if t.direction == "out"]
        owners = sorted({t.owner for t in outs})
        if len(owners) < 2 or g.node(node).role != "signal":
            continue
        out.append({"rule": "contention", "contract": "one_driver",
                    "owner": owners[0], "owners": owners,
                    "terminal": outs[0].name, "node": node,
                    "terminals": [f"{t.owner}.{t.name}" for t in outs],
                    "severity": "error",
                    "msg": f"{node}: set by {len(owners)} outputs ("
                           + ", ".join(f"{t.owner}.{t.name}" for t in outs)
                           + ")",
                    "why": "two outputs on one node fight; one of them "
                           "is likely the wrong pin", "source": ""})
    return out


def forward_paths(g: Graph) -> list[dict]:
    """Oneway elements that pass flow straight from a source to the
    reference: `a` on a positive supply and `b` on ground, or `a` on
    ground and `b` on a negative supply."""
    out = []
    for e in g.elements:
        if not e.oneway:
            continue
        a, b = g.node(e.a), g.node(e.b)
        if (a.role == "supply" and (a.level is None or a.level > 0)
                and b.role == "ground") or (
                a.role == "ground" and b.role == "supply"
                and b.level is not None and b.level < 0):
            out.append({"rule": "forward", "contract": "oneway",
                        "owner": e.name, "terminal": None, "node": e.a,
                        "nodes": [e.a, e.b], "severity": "error",
                        "msg": f"{e.name} ({e.kind}) passes {e.a} straight "
                               f"to {e.b}: it is the wrong way round, or "
                               "it shorts the supply",
                        "why": "a oneway element across a source and its "
                               "reference conducts all the time",
                        "source": ""})
    return out


def check(g: Graph, contracts: Iterable[Contract]) -> list[dict]:
    """Every terminal against the first contract that applies to it."""
    cs = list(contracts)
    out = []
    for t in g.terminals:
        c = next((c for c in cs if c.applies(t)), None)
        if c is not None:
            out.extend(check_terminal(g, t, c))
    return out
