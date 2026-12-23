"""Mutant: vcc-cap-return (usbbuck4).

An LM3409 (U98), its P-FET (Q98) and its VCC capacitor (C98) join usbbuck4 in
an empty corner, wired legally. C98 returns to VIN, as the datasheet shows for
a small FET, and Q98's parts.json row lists 44 nC. Over 30 nC the capacitor
belongs on CSN, because the gate's charging current through the sense resistor
trips the current comparator (issue #2126). DRC and ERC see nothing wrong. The
FET's code (C9999926) is planted. Must be caught by check_pin_caps (kind
"pin_cap_return", ref C98).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LCSC = "C9999926"
NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"
VCC, VIN, GATE, CSN, SW = ("/LED_VCC", "/LED_VIN", "/LED_GATE", "/LED_CSN",
                           "/LED_SW")
# ref: (x, value, [(pad, y, net, pin name)])
PARTS = {
    "U98": (126, "LM3409MY", [("10", 139, VIN, "VIN"), ("9", 140, VCC, "VCC"),
                              ("6", 141, GATE, "PGATE"),
                              ("7", 142, CSN, "CSN")]),
    "C98": (124, "1uF", [("2", 139, VIN, ""), ("1", 140, VCC, "")]),
    "Q98": (128, "P-FET", [("1", 141, GATE, "G"), ("3", 142, CSN, "S"),
                           ("2", 143, SW, "D")]),
}


def _u(k):
    return f"aaaa2126-dead-beef-2126-{k:012d}"


def _prop(name, value, k):
    return (f'\t\t(property "{name}" "{value}"\n\t\t\t(at 0 0 0)\n'
            f'\t\t\t(layer "F.Fab")\n\t\t\t(hide yes)\n'
            f'\t\t\t(uuid "{_u(k)}")\n\t\t)\n')


def footprints():
    out = []
    for i, (ref, (x, value, pads)) in enumerate(PARTS.items(), 1):
        k = i * 100
        out.append(
            f'\t(footprint "t:{ref}"\n\t\t(layer "F.Cu")\n'
            f'\t\t(uuid "{_u(k)}")\n\t\t(at {x} 140)\n'
            + _prop("Reference", ref, k + 1) + _prop("Value", value, k + 2)
            + (_prop("LCSC", LCSC, k + 3) if ref == "Q98" else "")
            + mutlib.footprint_fields(_u(k + 90)[:35])
            + "".join(
                f'\t\t(pad "{num}" smd rect\n\t\t\t(at 0 {y - 140})\n'
                '\t\t\t(size 0.5 0.5)\n'
                '\t\t\t(layers "F.Cu" "F.Mask" "F.Paste")\n'
                f'\t\t\t(net "{net}")\n\t\t\t(uuid "{_u(k + 10 + j)}")\n\t\t)\n'
                for j, (num, y, net, _) in enumerate(pads))
            + '\t)\n')
    return "".join(out)


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    comps = "".join(f'\t\t(comp\n\t\t\t(ref "{ref}")\n'
                    f'\t\t\t(value "{value}")\n\t\t)\n'
                    for ref, (_, value, _) in PARTS.items())
    nets = "".join(
        f'\t\t(net\n\t\t\t(code "{900 + i}")\n\t\t\t(name "{net}")\n'
        + "".join(f'\t\t\t(node\n\t\t\t\t(ref "{ref}")\n\t\t\t\t(pin "{num}")\n'
                  f'\t\t\t\t(pinfunction "{fn}")\n\t\t\t)\n'
                  for ref, (_, _, pads) in PARTS.items()
                  for num, _, n, fn in pads if n == net)
        + "\t\t)\n" for i, net in enumerate((VCC, VIN, GATE, CSN, SW)))
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + comps, "components")
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + nets, "nets")


PARTS_JSON = {"parts": [{
    "ref_prefix_hint": "Q", "mpn": "PLANTED-PFET", "lcsc": LCSC,
    "value": "P-FET", "package": "t",
    "attributes": [{"name": "Gate Charge(Qg)", "value": "44nC@10V"}],
    "role": "Q98 buck switch"}]}


def surgery(text):
    seg = mutlib.segment_sexpr
    tracks = "".join(
        seg((x, y), (x + 2, y), 0.25, "F.Cu", net, _u(k))
        for k, (x, y, net) in enumerate(((124, 139, VIN), (124, 140, VCC),
                                         (126, 141, GATE), (126, 142, CSN)), 1))
    return mutlib.append_items(text, footprints() + tracks, "LED driver"), {
        "ref": "C98", "driver": "U98", "fet": "Q98", "qg_nc": 44,
        "sidecars": {"usbbuck4.net": netlist(),
                     "parts/parts.json": mutlib.dump_json(PARTS_JSON)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("vcc-cap-return", "usbbuck4", surgery))
