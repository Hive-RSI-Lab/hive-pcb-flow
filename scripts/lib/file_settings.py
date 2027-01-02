"""file_settings.py - every saved setting of the board file against a list of good values.

A board file carries some sixty settings next to its copper: the choices of KiCad's Plot
window, the solder mask and paste expansion, and the options of its stack-up. One
odd value spoils every file, and it is easy to miss one that nobody thought of. So
each setting is held to `GOOD`, and any other value is named:

- `plot_setting_spoils_files`: the drawing sheet plotted into every file, the files
  plotted in negative, or saved in another format than Gerber.
- `mask_covers_pads` (an error): a mask expansion under zero, so mask lies on the
  edges of every pad.
- `stack_option_without_use`: the stack orders plated board edges, castellated pads
  or an edge connector, and the board has no copper there. KiCad writes the first and
  the last into the job file that goes to the fab.
- `layer_name_wrong_side`: a layer whose own name says the other side of the board, or
  copper layers numbered out of order. KiCad names the files after these names.
- `setting_not_usual`: all other values that aren't on the list, in one finding.

What a setting does was measured on a real board with KiCad 10.0.9: each was changed
alone and the board plotted with its own settings. Settings whose value changed no
copper, mask, paste or print file, or changed only how the same picture is written,
are `ANY`.

Not seen: a mask or paste margin given by one footprint or pad, and a wrong value
that is a usual one. `plot_settings` judges the ticked layers and the origin,
`check_wicking` the via covers, `fabmaterial` and `vendor` the materials. Names this list
doesn't know are the fact `settings_not_known`.

dfm_check.py runs it with `plot_settings`, as one family.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _p in (_SCRIPTS, _SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import checklib  # noqa: E402
import geom  # noqa: E402
import plot_settings  # noqa: E402

CHECK = plot_settings.CHECK
SOURCE = plot_settings.SOURCE
SPOILS, COVERS, UNUSED, NAMED, UNUSUAL = KINDS = (
    "plot_setting_spoils_files", "mask_covers_pads", "stack_option_without_use",
    "layer_name_wrong_side", "setting_not_usual")
ANY = None
YES, NO = ("yes", "true"), ("no", "false")
FORMATS = {"0": "HPGL", "2": "PostScript", "3": "DXF", "4": "PDF", "5": "SVG"}
AT_EDGE_MM = 0.05       # copper this close to the outline is meant to reach it
FINGER_MM = 1.0         # an edge connector's fingers start this close to the edge
FINGERS = 3

# A tuple of words, a (low, high) pair of numbers, or ANY.
GOOD = {
    "plot": {
        "plotframeref": NO, "psnegative": NO, "outputformat": ("1",),
        # 4.6 or 4.5: the last digit is 1 or 10 nm, both far under what a fab holds
        "gerberprecision": ("5", "6"), "disableapertmacros": NO,
        **dict.fromkeys((
            # judged by plot_settings or check_wicking
            "layerselection", "plot_on_all_layers_selection", "useauxorigin",
            "excludeedgelayer", "viasonmask",
            # the same picture written another way, or nothing at all
            "usegerberextensions", "usegerberattributes",
            "usegerberadvancedattributes", "creategerberjobfile",
            "subtractmaskfromsilk", "mode", "mirror", "drillshape", "scaleselection",
            "sketchpadsonfab", "plotpadnumbers", "hidednponfab", "sketchdnponfab",
            "crossoutdnponfab", "plotreference", "plotvalue", "plotfptext",
            "plotothertext", "plotinvisibletext", "padsonsilk", "linewidth",
            "dashed_line_dash_ratio", "dashed_line_gap_ratio",
            "plot_black_and_white", "outputdirectory",
            # other formats than Gerber
            "svgprecision", "svguseinch", "hpglpennumber", "hpglpenspeed",
            "hpglpendiameter", "hpglpenoverlay", "psa4output", "pscolor",
            "dxfpolygonmode", "dxfimperialunits", "dxfusepcbnewfont",
            "pdf_front_fp_property_popups", "pdf_back_fp_property_popups",
            "pdf_metadata", "pdf_single_document"), ANY)},
    "setup": {
        "pad_to_mask_clearance": (0.0, 0.1), "solder_mask_min_width": (0.0, 0.1),
        "allow_soldermask_bridges_in_footprints": NO,
        "pad_to_paste_clearance": (-0.1, 0.0),
        "pad_to_paste_clearance_ratio": (-0.25, 0.0),
        **dict.fromkeys(("stackup", "pcbplotparams", "aux_axis_origin",
                         "grid_origin", "tenting", "covering", "plugging",
                         "capping", "filling", "zone_defaults"), ANY)},
    "stackup": {
        "edge_plating": NO, "castellated_pads": NO, "edge_connector": ("no", "none"),
        **dict.fromkeys(("layer", "copper_finish", "dielectric_constraints"), ANY)},
    "layer": {
        "epsilon_r": (1.0, 12.0), "loss_tangent": (0.0, 0.05),
        **dict.fromkeys(("type", "color", "material", "thickness", "addsublayer",
                         "spec_frequency", "dielectric_model"), ANY)},
}
# by the layer's type in the stack; anything that isn't copper, mask, print or paste is
# a dielectric
THICK = {"copper": (0.005, 0.21), "mask": (0.0, 0.05), "dielectric": (0.01, 3.3)}

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+')


def kids(block: str) -> list[tuple[str, str, str]]:
    """(name, first value, whole text) of each list straight inside a block. The value
    is "" when there is none or it is a list itself."""
    out, depth, start, words, nested = [], 0, 0, [], False
    for t in _TOKEN.finditer(block):
        if t[0] == "(":
            depth += 1
            if depth == 2:
                start, words, nested = t.start(), [], False
            nested = nested or depth > 2
        elif t[0] == ")":
            if depth == 2 and words:
                value = "" if nested or len(words) < 2 else words[1].strip('"')
                out.append((words[0], value, block[start:t.end()]))
            depth -= 1
        elif depth == 2:
            words.append(t[0])
    return out


def good(value: str, want) -> bool:
    if want is ANY:
        return True
    if isinstance(want[0], str):
        return value.lower() in want
    try:
        return want[0] - 1e-9 <= float(value) <= want[1] + 1e-9
    except ValueError:
        return False


def usual(want) -> str:
    if isinstance(want[0], str):
        return want[0]
    return f"{want[0]:g} to {want[1]:g}"


def _thick(kind: str):
    kind = kind.lower()
    if kind == "copper":
        return THICK["copper"]
    if "mask" in kind:
        return THICK["mask"]
    return ANY if "silk" in kind or "paste" in kind else THICK["dielectric"]


def _layers(stack: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Values off the list in the stack's layers, and names the list doesn't know."""
    odd, unknown = [], []
    for name, _, text in kids(stack):
        if name != "layer":
            continue
        layer = text.split('"')[1] if '"' in text else "a layer"
        rows = kids(text)
        want_thick = _thick(next((v for n, v, _ in rows if n == "type"), ""))
        for key, value, _ in rows:
            want = want_thick if key == "thickness" else GOOD["layer"].get(key)
            if key not in GOOD["layer"]:
                unknown.append(key)
            elif not good(value, want):
                odd.append((f"{layer} {key}", value, usual(want)))
    return odd, unknown


def _used(option: str, bg) -> bool:
    """Whether the board has the copper a stack-up option is for."""
    pads = [p for p in bg.pads_of() if p.layers]
    edge = bg.outline.boundary
    if option == "castellated_pads":    # marked so, or a plated hole cut by the edge
        return any(p.castellated or p.drill and p.drill_poly.intersects(edge)
                   for p in pads)
    if option == "edge_connector":
        rows = collections.Counter(p.ref for p in pads if p.drill is None
                                   and p.poly.distance(edge) <= FINGER_MM)
        return max(rows.values(), default=0) >= FINGERS
    copper = [p.poly for p in pads] + [t.poly for t in bg.tracks_of()]
    copper += [f for z in bg.zones_of() for fills in z.fills.values() for f in fills]
    return any(c.distance(edge) <= AT_EDGE_MM for c in copper)


DOES = {
    "pad_to_mask_clearance": "the mask opens this far past every pad",
    "solder_mask_min_width": "strips of mask thinner than this are left out",
    "allow_soldermask_bridges_in_footprints": "KiCad's DRC then passes lost mask "
                                              "between a part's pads",
    "pad_to_paste_clearance": "every paste opening changes by this much a side",
    "pad_to_paste_clearance_ratio": "every paste opening changes by this share of "
                                    "the pad",
    "gerberprecision": "digits after the point in the Gerbers",
}
STACK_SAYS = {
    "edge_plating": ("plated board edges", "no copper reaches the outline"),
    "castellated_pads": ("castellated pads", "no plated hole on it is cut by the outline"),
    "edge_connector": ("an edge connector", "no row of pads stands at the outline"),
}


SIDES = {"F": ("front", {"f", "front", "top", "upper", "dessus"}),
         "B": ("back", {"b", "back", "bottom", "bot", "lower", "dessous"})}
_LAYER = re.compile(r'\(\s*(\d+)\s+("(?:[^"\\]|\\.)*"|[^\s()"]+)\s+\w+'
                    r'(?:\s+hide)?(?:\s+"((?:[^"\\]|\\.)*)")?')
_COUNTED = re.compile(r"(?:l|lay|layer|in|inner)[ _-]?(\d+)", re.I)


def layer_names(text: str) -> dict[str, str]:
    """KiCad's layer name -> the board's own name for it, where the two differ. Before
    KiCad 6 a renamed copper layer has only its own name, and number 0 or 31."""
    out = {}
    for n, name, own in _LAYER.findall(plot_settings.block(text, "layers")):
        name = name.strip('"')
        if "." not in name and n in ("0", "31"):
            name, own = {"0": "F.Cu", "31": "B.Cu"}[n], name
        if own and own != name:
            out[name] = own
    return out


def _says(own: str) -> set[str]:
    words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", own)}
    return {side for side, (_, said) in SIDES.items() if words & said}


def wrong_names(text: str) -> tuple[str, list[list[str]]] | None:
    """(what is wrong, the [layer, own name] pairs) of the layers' own names."""
    names = layer_names(text)
    bad = [[k, v] for k, v in names.items()
           if k[:2] in ("F.", "B.") and _says(v) == {"B" if k[0] == "F" else "F"}]
    if bad:
        return ("the board's own layer names say the wrong side: "
                + ", ".join(f'{k} is the {SIDES[k[0]][0]} and is called "{v}"'
                            for k, v in bad)), bad
    copper = [(k, v, int(m[1])) for k, v in names.items()
              if k.endswith(".Cu") and (m := _COUNTED.match(v))]
    place = {k: 0 if k[0] == "F" else 99 if k[0] == "B" else int(k[2:-3])
             for k, _, _ in copper}
    copper.sort(key=lambda c: place[c[0]])
    if any(a[2] >= b[2] for a, b in zip(copper, copper[1:])):
        bad = [[k, v] for k, v, _ in copper]
        return ("the board's own names number the copper layers out of order, from the "
                "top down: " + ", ".join(f'{k} is "{v}"' for k, v in bad)), bad
    return None


def check(pcb: Path, bg=None) -> tuple[list[dict], dict]:
    """-> (violations, facts) from a .kicad_pcb."""
    text = Path(pcb).read_text(encoding="utf-8", errors="replace")
    setup = plot_settings.block(text, "setup")
    blocks = {"plot": plot_settings.block(setup, "pcbplotparams"), "setup": setup,
              "stackup": plot_settings.block(setup, "stackup")}
    vios: list[dict] = []
    facts: dict = {}
    odd, unknown = _layers(blocks["stackup"])

    def add(kind, msg, severity="warning", layer=None, **extras):
        vios.append(checklib.violation(CHECK, severity, None, layer, None, [], msg,
                                       SOURCE, kind=kind, **extras))

    def plot(key, value):
        does = {
            "plotframeref": ("draw the drawing sheet into every file, so its frame and "
                             "title block land in the copper, the mask and the print",
                             'Untick "Plot drawing sheet"'),
            "psnegative": ("plot in negative. In a Gerber KiCad then lays one filled "
                           "rectangle over the whole board, and nothing else is left "
                           "to see in any file",
                           'Untick "Negative plot"'),
            "outputformat": (f"are for {FORMATS.get(value, 'format ' + value)} files, "
                             "which a board house can't make the board from",
                             "Choose Gerber"),
        }.get(key)
        if not does:
            return False
        add(SPOILS, f"the saved plot settings {does[0]}. {does[1]} in the Plot window. "
            f"{plot_settings.BY_HAND}", setting=key, value=value)
        return True

    def ordered(key, value):
        nonlocal bg
        what, lacks = STACK_SAYS[key]
        bg = bg or geom.load_board(pcb)
        if bg.outline is None or bg.outline.is_empty:
            facts.setdefault("not_judged", []).append(
                f"{key}: the board has no closed outline")
        elif not _used(key, bg):
            add(UNUSED, f'the stack-up asks for {what} ({key} "{value}"), and {lacks}. '
                "The fab would ask, or charge for work the board doesn't need. Untick "
                "it in Board Setup, or add the copper it is for", setting=key,
                value=value)

    for where, body in blocks.items():
        for key, value, _ in kids(body):
            if key not in GOOD[where]:
                unknown.append(key)
            elif good(value, GOOD[where][key]):
                continue
            elif where == "plot" and plot(key, value):
                continue
            elif key in STACK_SAYS:
                ordered(key, value)
            elif key == "pad_to_mask_clearance" and value.startswith("-"):
                add(COVERS, f"the board's solder mask expansion is {value} mm, under "
                    "zero, so solder mask lies on the edges of every pad and the "
                    "solder gets less of it. Set it to 0 in Board Setup, or to what the "
                    "fab asks (about 0.05)", "error", "F.Mask", setting=key,
                    value=value)
            else:
                odd.append((key, value, usual(GOOD[where][key])))
    if wrong := wrong_names(text):
        add(NAMED, f"{wrong[0]}. KiCad puts these names on the files it makes, so a fab "
            "that goes by the names swaps the layers, and the board is scrap. Correct the names in Board Setup, under Board Editor Layers",
            layer=wrong[1][0][0], names=wrong[1])
    if odd:
        said = [f"{k} is {v or 'not readable'} (usual: {u}"
                + (f"; {DOES[k]})" if k in DOES else ")") for k, v, u in odd]
        add(UNUSUAL, "the board file has "
            + ("settings with values that aren't" if odd[1:]
               else "a setting with a value that isn't")
            + f" usual: {', '.join(said)}. Check that "
            + ("each is meant" if odd[1:] else "it is meant"),
            settings=[[k, v] for k, v, _ in odd])
    if unknown:
        facts["settings_not_known"] = sorted(set(unknown))
    return vios, facts
