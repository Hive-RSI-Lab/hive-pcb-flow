"""simvalues.py - a testbench's copy of a part value against the schematic's.

A *.cir carries its own number for every part it models. When the schematic
value changes and the bench's doesn't, the bench goes on passing for a board
nobody is building. drift() lists those numbers for sim_due.

What is compared: an R, C or L element, or a `.param`, named for a fitted
R/C/L on the board, by the refdes itself (`R76`, `.param c73=10u`) or with
its own SPICE letter in front (`RR76`, `CC73`). `RC12` is not C12: it is a
resistor, usually that capacitor's ESR. An element whose value is one
parameter (`C5 a 0 {cout}`) is read through it.

What is left alone:
  - a line marked `; not schematic: <why>` (the element's or its .param's)
  - a capacitor below its schematic value when the bounds sidecar gives its
    `vdc`: the bench runs it derated
  - anything inside a .subckt: a macromodel's R1 is not the board's
  - when the bench has a `* covers:` line, a bare refdes it doesn't list: a
    bench's own R1 is then a local name (`RR1` still means the board's)
  - an expression, a value either side can't be read as a number, a
    thermistor, a resistor network or a potentiometer
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import engcalc
import simtol

# E192 steps are 1.2 % apart: closer than this is the same part, rounded.
REL_TOL = 0.005
# A 0-ohm link is some milliohms in a deck, which can't hold a 0.
ZERO_OHM = 0.1
# A ceramic keeps at least about this much of its value at its DC bias; a
# bench number between the two is likely derating nobody declared.
BIAS_FLOOR = 0.2

_REF = re.compile(r"^([RCL])(?!N\d|V\d)[A-Z]{0,3}\d+[A-Z]?$")
_COVERS = re.compile(r"^\s*\*\s*covers:(.*)$", re.I | re.M)
_MARKED = re.compile(r"(?:;|\$\s)\s*not schematic:\s*\S", re.I)
_RKM = re.compile(r"^(\d+)([RKUNP])(\d+)$", re.I)
_ONE_PARAM = re.compile(r"^[{'\"]\s*([A-Za-z_]\w*)\s*[}'\"]$")
_ASSIGN = re.compile(r"([A-Za-z_]\w*)\s*=\s*(\{[^}]*\}|'[^']*'|\"[^\"]*\"|[^\s=]+)")


def spice_value(tok: str) -> float | None:
    """A deck's number: SPICE suffixes (m is milli, meg is mega) and the
    letter-for-point form (3k3, 4R7, 2u2)."""
    m = _RKM.match(tok)
    if m:
        letter = m.group(2).lower()
        scale = 1.0 if letter == "r" else simtol.SUFFIX[letter]
        return float(f"{m.group(1)}.{m.group(3)}") * scale
    return simtol.spice_number(tok)


def _lines(text: str, subckts: bool = False):
    """The deck's top-level lines, `+` continuations joined, comments kept
    apart: (body, marked). SUBCKTS adds the lines inside .subckt blocks."""
    joined: list[list] = []
    for raw in text.splitlines()[1:]:         # line 1 is always the title
        s = raw.strip()
        if not s or s.startswith("*"):
            continue
        marked = bool(_MARKED.search(s))
        body = simtol._split_comment(s)[0].strip()
        if s.startswith("+") and joined:
            joined[-1][0] += " " + body[1:]
            joined[-1][1] = joined[-1][1] or marked
        else:
            joined.append([body, marked])
    depth, control = 0, False
    for body, marked in joined:
        word = body.split()[0].lower() if body.split() else ""
        if word == ".subckt":
            depth += 1
        elif word == ".ends":
            depth = max(0, depth - 1)
        elif word in (".control", ".endc"):
            control = word == ".control"
        elif (subckts or not depth) and not control:
            yield body, marked


def deck_values(text: str) -> list[dict]:
    """[{name, value, marked, param}] for the deck's R/C/L elements and
    parameters that hold a plain number."""
    params: dict[str, dict] = {}
    elements = []
    for body, marked in _lines(text):
        toks = body.split()
        if toks and toks[0].lower() == ".param":
            for name, val in _ASSIGN.findall(body[len(".param"):]):
                params[name.upper()] = {
                    "name": name, "value": spice_value(val.strip("{}'\" ")),
                    "marked": marked, "param": True}
        elif body[:1].upper() in ("R", "C", "L") and len(toks) >= 4:
            elements.append((toks[0], " ".join(toks[3:]), marked))
    out = [p for p in params.values() if p["value"] is not None]
    for name, rest, marked in elements:
        rest = re.sub(r"^[RCL]\s*=\s*", "", rest, flags=re.I)
        one = re.match(r"\{[^}]*\}|'[^']*'|\S+", rest)
        tok = one.group(0) if one else ""
        via = _ONE_PARAM.match(tok)
        if via:
            p = params.get(via.group(1).upper())
            if not p:
                continue
            value, marked = p["value"], marked or p["marked"]
        else:
            value = spice_value(tok)
        if value is not None:
            out.append({"name": name, "value": value, "marked": marked,
                        "param": False})
    return out


def _board_ref(entry: dict, parts: dict[str, dict]) -> tuple[str | None, bool]:
    """(the board part an entry is named for, whether it is prefixed)."""
    name = entry["name"].upper()
    if name in parts:
        return name, False
    if name[1:] in parts and name[0] == name[1:2]:
        return name[1:], True
    return None, False


def _derated(sidecar) -> set[str]:
    tol = sidecar.get("tolerance") if isinstance(sidecar, dict) else None
    specs = tol.get("tolerances") if isinstance(tol, dict) else None
    if not isinstance(specs, dict):
        return set()
    return {k.upper() for k, v in specs.items()
            if isinstance(v, dict) and v.get("vdc")}


def _sidecar(cir: Path):
    """The bounds sidecar, or None: a bad one is the sim gate's finding."""
    try:
        return json.loads(cir.with_name(cir.stem + ".bounds.json")
                          .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def drift(sims: Path, components: dict[str, dict],
          is_thermistor=lambda ref, comp: False) -> list[dict]:
    """[{bench, ref, name, bench_value, schematic, schematic_value,
    maybe_bias}] for each bench number in SIMS that differs from its part's
    schematic value. maybe_bias: a capacitor low by no more than DC bias
    takes, with nothing in the bench saying so.
    components is parse_netlist's {ref: {value, dnp, ...}}."""
    parts = {}
    for ref, comp in components.items():
        m = _REF.match(ref.upper())
        if not m or comp.get("dnp") or is_thermistor(ref, comp):
            continue
        value = engcalc.part_value(comp.get("value"), m.group(1))
        if value is not None:
            parts[ref.upper()] = {"ref": ref, "value": value,
                                  "text": str(comp.get("value"))}
    out = []
    for cir in sorted(sims.glob("*.cir")) if sims.is_dir() else []:
        try:
            text = cir.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        covers = {w.upper() for line in _COVERS.findall(text)
                  for w in re.findall(r"\w+", line)}
        derated = _derated(_sidecar(cir))
        seen = set()
        for e in deck_values(text):
            key, prefixed = _board_ref(e, parts)
            if key is None or e["marked"]:
                continue
            if covers and not prefixed and key not in covers:
                continue
            part = parts[key]
            want, got = part["value"], e["value"]
            if abs(got - want) <= (REL_TOL * abs(want) or ZERO_OHM):
                continue
            if key[0] == "C" and got < want and (
                    {key, e["name"].upper()} & derated):
                continue
            if (key, got) in seen:            # the .param and its element
                continue
            seen.add((key, got))
            out.append({"bench": cir.name, "ref": part["ref"],
                        "name": e["name"], "bench_value": got,
                        "schematic": part["text"], "schematic_value": want,
                        "maybe_bias": key[0] == "C"
                        and BIAS_FLOOR * want <= got < want})
    return out
