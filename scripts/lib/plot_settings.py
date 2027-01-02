"""plot_settings.py - what the board file's saved plot settings do to the files.

KiCad keeps the choices of its Plot window in the board file. Nothing checks
them, and whoever plots the board from that window, or with `kicad-cli pcb export
gerbers --board-plot-params`, gets them. pcb-flow's own fab_export names its
layers itself and ignores them, so the first three findings are about plotting by
hand, and say so.

- `plot_layer_left_out`: a copper layer, a solder mask or the outline isn't
  ticked, so its file is missing from the set. The outline may be plotted onto
  the other layers instead. Paste and print may be left out on purpose; the fact
  `plot_leaves_out` lists them.
- `plot_layer_on_all`: a drawing layer is ticked under "Plot on all layers". It
  lands in the copper files too, where a part's outline is a short. The outline
  itself (Edge.Cuts) is commonly added so and isn't named.
- `plot_origin_moved`: the Gerbers count from the drill/place origin, and that
  isn't the page's corner. fab_export's drill and placement files and `kicad-cli pcb
  export drill` count from the corner unless told otherwise. KiCad's Drill window
  starts from the same setting as its Plot window, so a set made wholly in those
  two windows lines up.
- `print_same_colour_as_mask`: the stack gives a side's print and its solder mask
  the same colour. An order may still state another colour.

All are warnings. Not seen: settings kept outside the board file (the placement
window's origin), a project's job sets, and a colour given only on the order.

dfm_check.py runs it as the `plot_settings` family over the board file.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _p in (_SCRIPTS, _SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import checklib  # noqa: E402
import fabmaterial  # noqa: E402

CHECK = "dfm"
SOURCE = "check.dfm"
LEFT_OUT, ON_ALL, ORIGIN, COLOUR = KINDS = (
    "plot_layer_left_out", "plot_layer_on_all", "plot_origin_moved",
    "print_same_colour_as_mask")
SAME_STEP = 32          # of 255 in each channel: two custom colours are one
# KiCad's own values for its named colours (stackup_predefined_prms.cpp)
NAMED = {"green": (60, 150, 80), "red": (128, 0, 0), "blue": (0, 0, 128),
         "purple": (80, 0, 80), "black": (20, 20, 20), "white": (200, 200, 200),
         "yellow": (128, 128, 0)}
BY_HAND = ("pcb-flow's fab_export doesn't use this setting; it counts for "
           "files plotted from KiCad's Plot window")

_LAYER = re.compile(r'\((\d+)\s+"?([^\s"()]+)"?\s+(?:signal|power|mixed|jumper|user)\b')


def block(text: str, name: str) -> str:
    """The first (name ...) of a board file, whole; "" when there is none."""
    m = re.search(rf"\({name}\b", text)
    depth = 0
    for t in re.finditer(r'"(?:[^"\\]|\\.)*"|[()]', text[m.start():]) if m else ():
        depth += {"(": 1, ")": -1}.get(t[0], 0)
        if not depth:
            return text[m.start():m.start() + t.end()]
    return ""


def _value(text: str, key: str) -> str | None:
    m = re.search(rf'\({key}\s+"?([^\s")]+)', text)
    return m and m[1]


def _ticked(plot: str, key: str, numbers: dict[str, int]) -> set[str] | None:
    """The layers of a selection, by the file's own numbers; None if not given."""
    try:
        bits = int((_value(plot, key) or "").replace("_", ""), 16)
    except ValueError:
        return None
    return {name for name, n in numbers.items() if bits >> n & 1}


def colours(text: str) -> dict[str, str]:
    """Layer -> the colour its line in the stack gives."""
    out = {}
    for chunk in re.split(r'(?=\(layer\s+")', block(text, "stackup"))[1:]:
        m = re.search(r'\(color\s+"([^"]+)"\)', chunk)
        if m and m[1].lower() != "not specified":
            out[re.match(r'\(layer\s+"([^"]*)"', chunk)[1]] = m[1]
    return out


def _rgb(colour: str) -> tuple | None:
    if m := re.match(r"#([0-9a-f]{6})(?:[0-9a-f]{2})?$", colour, re.I):
        return tuple(bytes.fromhex(m[1]))
    return NAMED.get(colour.lower())


def same_colour(a: str, b: str) -> bool:
    if a.lower() == b.lower():
        return True
    x, y = _rgb(a), _rgb(b)
    return bool(x and y) and all(abs(p - q) <= SAME_STEP for p, q in zip(x, y))


def _list(names) -> str:
    names = list(names)
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def check(pcb: Path) -> tuple[list[dict], dict]:
    """-> (violations, facts) from a .kicad_pcb."""
    text = Path(pcb).read_text(encoding="utf-8", errors="replace")
    numbers = {name: int(n) for n, name in _LAYER.findall(block(text, "layers"))}
    setup = block(text, "setup")
    plot = block(setup, "pcbplotparams")
    vios: list[dict] = []
    facts: dict = {}

    def add(kind, msg, layer=None, pos=None, **extras):
        vios.append(checklib.violation(CHECK, "warning", pos, layer, None, [],
                                       msg, SOURCE, kind=kind, **extras))

    ticked = _ticked(plot, "layerselection", numbers)
    everywhere = _ticked(plot, "plot_on_all_layers_selection", numbers) or set()
    if ticked is None:
        facts["not_judged"] = ["the board file has no saved plot settings"]
    else:
        missing = [n for n in numbers if n not in ticked]
        gone = [n for n in missing
                if n.endswith((".Cu", ".Mask"))
                or n == "Edge.Cuts" and n not in everywhere
                and _value(plot, "excludeedgelayer") not in ("no", "false")]
        if gone:
            add(LEFT_OUT, f"the saved plot settings leave out {_list(gone)}, so the "
                "Gerbers come without "
                f"{'those files' if gone[1:] else 'that file'}. Tick "
                f"{'them' if gone[1:] else 'it'} in the Plot window. {BY_HAND}",
                layer=gone[0], layers=gone)
        if rest := [n for n in missing if n.endswith((".Paste", ".SilkS"))]:
            facts["plot_leaves_out"] = rest
    if extra := [n for n in numbers if n in everywhere
                 and n not in ("Edge.Cuts", "Margin")]:
        add(ON_ALL, f"the saved plot settings add {_list(extra)} to every layer's "
            "file, so its lines become copper in the copper files and short what "
            "they cross. Untick it under \"Plot on all layers\" in the Plot "
            f"window. {BY_HAND}", layer=extra[0], layers=extra)
    m = re.search(r"\(aux_axis_origin\s+(-?[\d.]+)\s+(-?[\d.]+)\)", setup)
    at = (float(m[1]), float(m[2])) if m else (0.0, 0.0)
    if _value(plot, "useauxorigin") in ("yes", "true") and any(at):
        add(ORIGIN, "the saved plot settings count the Gerbers from the drill/place "
            f"origin at ({at[0]:g}, {at[1]:g}). fab_export's drill and placement "
            "files and `kicad-cli pcb export drill` count from the page's corner, so "
            "mixed with them the holes and parts are off by that much. Untick \"Use "
            "drill/place file origin\" in the Plot window, or make all the files "
            f"from that origin. {BY_HAND}", pos=at)

    had = colours(text)
    for side in "FB":
        silk, mask = had.get(f"{side}.SilkS"), had.get(f"{side}.Mask")
        if silk and mask and same_colour(silk, mask):
            add(COLOUR, f"the stack gives {side}.SilkS the colour {silk} and "
                f"{side}.Mask the colour {mask}, so no print can be read on that "
                "side. Give one of them another colour", layer=f"{side}.SilkS",
                colours=[silk, mask])
    return vios, facts
