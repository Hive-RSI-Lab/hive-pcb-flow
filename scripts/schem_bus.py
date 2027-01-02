"""Groups of wires that cross pages as one line: KiCad's buses, read and written.

A plan, the lint and everything else that reads a sheet through schem_draw sees
single wires, whatever the file holds. Only three things become one on the page:
the pin of a sheet box, the line between two boxes, and the name on the other
sheet that leads back to the box.

A group is called DATA[0..7] when its wires are DATA0 to DATA7, and {NAME} when
they are called anything else; the file then lists the wires under that name."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import schem_layout as sl  # noqa: E402

_STR = r'"((?:[^"\\]|\\.)*)"'
_VECTOR = re.compile(r"(.*[^\s\[\]{}])\[(\d+)\.\.(\d+)\]$")
_ALIAS = re.compile(r"\{([^\s{}\"\\]+)\}$")
PORT = "(fields_autoplaced yes)"     # on a wire's plain name that stands where its name to the other pages would
AWAY = -400                          # where the single pins of a group go while a sheet is read, grid cells


def told(wires: list[str]) -> str:
    """The wires of a group in words: A0 to A3, and every run of numbers in
    another group the same way: CH1_F to CH8_F, CHREF_F."""
    runs: list[list[str]] = []
    for w in wires:
        if runs and _next(runs[-1][-1]) == w:
            runs[-1].append(w)
        else:
            runs.append([w])
    return ", ".join(f"{r[0]} to {r[-1]}" if len(r) > 2 else ", ".join(r) for r in runs)


def _next(wire: str) -> str | None:
    """The name one number on, counting the last number in it."""
    m = re.match(r"(.*?)(\d+)(\D*)$", wire)
    return m and f"{m[1]}{int(m[2]) + 1}{m[3]}"


def members(name: str, aliases: dict[str, list[str]]) -> list[str] | None:
    """The wires of a group, or None when the name is a plain wire's."""
    if m := _VECTOR.match(name):
        a, b = int(m[2]), int(m[3])
        return [f"{m[1]}{i}" for i in range(a, b + (1 if a <= b else -1), 1 if a <= b else -1)]
    if m := _ALIAS.match(name):
        return aliases.get(m[1])
    return None


def alias_form(name: str, wires: list[str]) -> str:
    """What the file needs to know of a group; nothing for DATA[0..7]."""
    m = _ALIAS.match(name)
    return f"(bus_alias {sl.q(m[1])} (members {' '.join(map(sl.q, wires))}))" if m else ""


def _name(form: str) -> str:
    return re.match(r"\(\w+\s+" + _STR, form)[1].replace('\\"', '"').replace("\\\\", "\\")


def unbundle(text: str) -> tuple[str, dict[str, tuple[list[str], str]]]:
    """(the sheet with every group as single wires, {group: (its wires, the shape of its name)}).
    The groups returned are those that lead to the sheet above. A sheet drawn by hand, with
    wires that branch off a bus, comes back as it is."""
    _h, a0, b0 = next(sl.forms(text))
    top = [(h, text[a:b], a, b) for h, a, b in sl.forms(text, a0 + 1, b0 - 1)]
    kinds = {h for h, *_ in top}
    if "bus" not in kinds or "bus_entry" in kinds:
        return text, {}
    aliases = {}
    for h, t, *_ in top:
        if h == "bus_alias":
            words = re.findall(_STR, t)
            aliases[words[0]] = words[1:]
    found, new, n = {}, {}, 0
    for i, (h, t, *_ab) in enumerate(top):
        if h in ("bus", "bus_alias"):
            new[i] = ""
        elif h in ("label", "hierarchical_label") and (wires := members(_name(t), aliases)):
            new[i] = ""
            if h == "hierarchical_label":
                shape = re.search(r"\(shape (\w+)\)", t)
                found[_name(t)] = (wires, shape[1] if shape else "passive")
        elif h == "sheet":
            out, last, tags = [], 0, []
            uid = next(t[a:b] for k, a, b in sl.forms(t, 1, len(t) - 1) if k == "uuid")
            for k, a, b in sl.forms(t, 1, len(t) - 1):
                if k != "pin" or not (wires := members(_name(t[a:b]), aliases)):
                    continue
                way = re.match(r"\(pin\s+" + _STR + r"\s+(\w+)", t[a:b])[2]
                pins = []
                for w in wires:
                    n += 1
                    at = f"(at {sl.fmt(AWAY * 1.27)} {sl.fmt((AWAY - 2 * n) * 1.27)} 0)"
                    font = "(effects (font (size 1.27 1.27)) (justify left))"
                    pins.append(f'(pin {sl.q(w)} {way} {at} (uuid "{sl._uuid("group", uid, w)}") {font})')
                    tags.append(f'(label {sl.q(w)} {at} {font} (uuid "{sl._uuid("group", uid, w, "name")}"))')
                out += [t[last:a], "\n".join(pins)]
                last = b
            if out:
                new[i] = "".join(out) + t[last:] + "\n" + "\n".join(tags)
    ways = {w: shape for wires, shape in found.values() for w in wires}
    ports: dict[str, list[int]] = {}
    for i, (h, t, *_ab) in enumerate(top):
        if h == "label" and _name(t) in ways:
            ports.setdefault(_name(t), []).append(i)
    for w, where in ports.items():
        marked = [i for i in where if PORT in top[i][1]] or where[:1]
        for i in marked:
            t = top[i][1].replace(PORT, "")
            new[i] = re.sub(r"\(label\s+" + _STR, lambda m, w=w: f"(hierarchical_label {m[0][len('(label'):].strip()} (shape {ways[w]})", t, count=1)
    out, last = [], 0
    for i, (_h, _t, a, b) in enumerate(top):
        if i in new:
            out += [text[last:a], new[i]]
            last = b
    return "".join(out) + text[last:], found

