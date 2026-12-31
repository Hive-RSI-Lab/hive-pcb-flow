"""Mutant: filter-cap-past-pin (usbbuck4).

A chip (U97), the inductor that filters its supply (L97) and the filter's
capacitor (C97) join usbbuck4 in an empty corner, wired legally. The track
runs from L97 to U97's pin and on to C97, 4.5 mm further, so the ripple meets
the pin before the capacitor. DRC sees nothing wrong, and C97 is well inside
its distance and loop limits. Must be caught by check_decoupling (kind
"filter_cap_past_pin", ref C97).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

VIN, VDD, GND = "/FILT_IN", "/FILT_VDD", "GND"
# ref: (x, value, [(pad, y, net)])
PARTS = {
    "L97": (124, "2.2uH", [("2", 139, VIN), ("1", 141, VDD)]),
    "U97": (126, "IC", [("1", 141, VDD), ("2", 143, GND)]),
    "C97": (130.5, "10uF", [("1", 141, VDD), ("2", 143, GND)]),
}


def _u(k):
    return f"aaaa0097-dead-beef-0097-{k:012d}"


def _prop(name, value, k, uid):
    return (f'\t\t(property "{name}" "{value}"\n\t\t\t(at 0 0 0)\n'
            f'\t\t\t(layer "F.Fab")\n\t\t\t(hide yes)\n'
            f'\t\t\t(uuid "{uid(k)}")\n\t\t)\n')


def footprints(table=PARTS, uid=_u):
    out = []
    for i, (ref, (x, value, pads)) in enumerate(table.items(), 1):
        k = i * 100
        out.append(
            f'\t(footprint "t:{ref}"\n\t\t(layer "F.Cu")\n'
            f'\t\t(uuid "{uid(k)}")\n\t\t(at {x} 141)\n'
            + _prop("Reference", ref, k + 1, uid) + _prop("Value", value, k + 2, uid)
            + mutlib.footprint_fields(uid(k + 90)[:35])
            + "".join(
                f'\t\t(pad "{num}" smd rect\n\t\t\t(at 0 {y - 141})\n'
                '\t\t\t(size 0.5 0.5)\n'
                '\t\t\t(layers "F.Cu" "F.Mask" "F.Paste")\n'
                f'\t\t\t(net "{net}")\n\t\t\t(uuid "{uid(k + 10 + j)}")\n\t\t)\n'
                for j, (num, y, net) in enumerate(pads))
            + '\t)\n')
    return "".join(out)


def surgery(text):
    seg = mutlib.segment_sexpr
    items = (seg((124, 141), (126, 141), 0.25, "F.Cu", VDD, _u(1))
             + seg((126, 141), (130.5, 141), 0.25, "F.Cu", VDD, _u(2)))
    for k, x in ((3, 126), (5, 130.5)):  # to the ground pour on B.Cu
        items += (seg((x, 143), (x - 1, 143), 0.25, "F.Cu", GND, _u(k))
                  + mutlib.via_sexpr((x - 1, 143), GND, _u(k + 1)))
    dec = mutlib.golden_json("usbbuck4", "decoupling.json")
    dec["associations"].append({"cap": "C97", "ic": "U97", "pin": "1",
                                "rail": VDD, "value": "10uF"})
    return mutlib.append_items(text, footprints() + items, "filtered chip"), {
        "ref": "C97", "inductor": "L97", "target_pin": "U97.1",
        "pin_to_cap_mm": 4.5,
        "sidecars": {"decoupling.json": mutlib.dump_json(dec)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("filter-cap-past-pin", "usbbuck4", surgery))
