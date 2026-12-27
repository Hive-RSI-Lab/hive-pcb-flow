"""Mutant: brick-beside-header (usbbuck4).

PLACEMENT fault (the hit: a synth power board with a 10.4 mm converter brick
0.5 mm from its Eurorack power header; a reviewer marked it down and
check_mating said nothing). A shrouded 2x5 header, J4, is added on the free
bottom edge with a converter, U4, 1 mm from its side. J4's plug goes in, but no
finger fits beside it. U4 has no 3D model and no height in its name: only its
extraction (parts/P78E12-1000.json, `mechanical.height.max_mm`) says it is
10.9 mm tall. Their pads carry no net and stand clear of every track. Must be
caught by check_mating (kind "mating_zone_blocked", refs J4 and U4).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

MPN = "P78E12-1000"
Y = 139.7
UUID = "3ac5d1e0-0000-4000-8000-0000000{n}{i:03d}"
FONT = "(effects (font (size 1 1) (thickness 0.15)))"
EXTRACTION = {
    "mpn": MPN,
    "pinout": [{"pin": "1", "name": "VIN", "type": "power_in"},
               {"pin": "2", "name": "GND", "type": "ground"},
               {"pin": "3", "name": "VOUT", "type": "power_out"}],
    "mechanical": {"height": {"max_mm": 10.9, "source": "planted fault"}},
}


def part_sexpr(n: str, ref: str, value: str, name: str, x: float,
               pads: list[tuple[float, float]], half: tuple[float, float],
               fields: str = "") -> str:
    """A through-hole part at (x, Y) with a courtyard +/- `half` round it."""
    def uid(i: int) -> str:
        return UUID.format(n=n, i=i)
    body = "".join(
        f'\t\t(pad "{i}" thru_hole circle (at {px:g} {py:g}) (size 1.6 1.6) '
        f'(drill 0.9) (layers "*.Cu" "*.Mask") (uuid "{uid(100 + i)}"))\n'
        for i, (px, py) in enumerate(pads, 1))
    w, h = half
    return (
        f'\t(footprint "{name}"\n\t\t(layer "F.Cu")\n\t\t(uuid "{uid(1)}")\n'
        f'\t\t(at {x} {Y})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") '
        f'(uuid "{uid(2)}") {FONT})\n'
        f'\t\t(property "Value" "{value}" (at 0 2 0) (layer "F.Fab") '
        f'(uuid "{uid(3)}") {FONT})\n' + fields.replace("UID", uid(4))
        + mutlib.footprint_fields(uid(10)[:-1]) +
        '\t\t(attr through_hole)\n'
        f'\t\t(fp_rect (start {-w} {-h}) (end {w} {h}) '
        '(stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") '
        f'(uuid "{uid(5)}"))\n' + body + '\t)\n')


def surgery(text):
    header = part_sexpr(
        "04", "J4", "Eurorack", "Synth:Eurorack_Power_2x5_Shrouded", 116.0,
        [(2.54 * (c - 2), 2.54 * r - 1.27) for c in range(5)
         for r in range(2)], (6.5, 3.0))
    brick = part_sexpr(
        "05", "U4", MPN, "Converter:Converter_DCDC_THT", 128.0,
        [(2.54 * (c - 1), -2.0) for c in range(3)], (4.5, 3.0),
        f'\t\t(property "MPN" "{MPN}" (at 0 0 0) (layer "F.Fab") (hide yes) '
        f'(uuid "UID") {FONT})\n')
    return mutlib.append_items(text, header + brick, "header and brick"), {
        "refs": ["J4", "U4"], "gap_mm": 1.0, "height_mm": 10.9,
        "sidecars": {f"parts/{MPN}.json": mutlib.dump_json(EXTRACTION)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brick-beside-header", "usbbuck4", surgery))
