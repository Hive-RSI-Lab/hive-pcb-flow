"""Mutant: no-way-in-for-iron (blinky2).

LIBRARY fault: R2 and C8, the parts either side of capacitor C9, each gain a
tall connector body (8.5 mm), so C9 stands in a slot under 2 mm wide. The
sidecar requirements.md says the board is soldered by hand. Pads, copper and
courtyards don't change, so the pad-to-pad rule (dfm_iron_room) passes. Must
be caught by check_body_clash (kind "body_blocks_iron", ref C9). Quiet twins:
lower neighbours, a wider slot (tests/test_body_clash.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

TALL = ('(model "${KICAD10_3DMODEL_DIR}/Connector_PinSocket_2.54mm.3dshapes/'
        'PinSocket_1x04_P2.54mm_Vertical.step"\n\t\t\t(offset\n\t\t\t\t(xyz %s 0)'
        '\n\t\t\t)\n\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n\t\t\t)\n\t\t\t(rotate\n'
        '\t\t\t\t(xyz 0 0 %d)\n\t\t\t)\n\t\t)\n\t\t')


def surgery(text):
    for ref, offset, turn in (("R2", "-1.4 3.81", 0), ("C8", "2.91 2.85", 90)):
        i, j = mutlib.footprint_block(text, ref)
        k = text.index('(model "', i, j)
        text = text[:k] + TALL % (offset, turn) + text[k:]
    return text, {"ref": "C9", "sidecars": {
        "requirements.md": "# blinky2\n\n- Hand-soldered: keep room for an "
                           "iron.\n"}}


if __name__ == "__main__":
    sys.exit(mutlib.run("no-way-in-for-iron", "blinky2", surgery))
