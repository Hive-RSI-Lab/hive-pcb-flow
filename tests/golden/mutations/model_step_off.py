"""Mutant: model-step-off (blinky2).

LIBRARY fault (the hit: Q10 on a real board, whose re-pulled STEP stood 5 mm
from its WRL, #1657). U2's footprint names a .wrl that stands on its pads,
and the .step of the same name beside it stands 1.33, 4.96 mm away. The 3D
view draws the .wrl and looks right; the STEP export swaps in the .step, so
an enclosure is fitted to a part that isn't there. Copper is untouched.
Must be caught by check_model_fit (kind "model_step_off", ref U2, at U2's
origin).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

OLD = ('(model "${KICAD10_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/'
       'SOT-223.step"')
STEM = "lib/parts.3dshapes/SOT-223"
NEW = f'(model "${{KIPRJMOD}}/{STEM}.wrl"'
SHIFT = (1.33, 4.96, 0.0)
HEIGHT = 1.6
# A SOT-223 from above, mm: three leads on the left, the tab on the right.
OUTLINE = [(-1.75, -3.25), (1.75, -3.25), (1.75, -1.5), (3.5, -1.5),
           (3.5, 1.5), (1.75, 1.5), (1.75, 3.25), (-1.75, 3.25),
           (-1.75, 2.65), (-3.5, 2.65), (-3.5, 1.95), (-1.75, 1.95),
           (-1.75, 0.35), (-3.5, 0.35), (-3.5, -0.35), (-1.75, -0.35),
           (-1.75, -1.95), (-3.5, -1.95), (-3.5, -2.65), (-1.75, -2.65)]
CORNERS = [(x, y, z) for z in (0.0, HEIGHT) for x, y in OUTLINE]


def wrl() -> str:
    n = len(OUTLINE)
    faces = [range(n), range(n, 2 * n)] + [
        (i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    points = ", ".join(" ".join(f"{v / 2.54:.6f}" for v in p) for p in CORNERS)
    index = ", ".join(",".join(map(str, f)) + ",-1" for f in faces)
    return ("#VRML V2.0 utf8\nShape { geometry IndexedFaceSet {\n"
            f" coord Coordinate {{ point [ {points} ] }}\n"
            f" coordIndex [ {index} ]\n}} }}\n")


def step() -> str:
    rows = ["#1 = CARTESIAN_POINT ( 'NONE',  ( 0., 0., 0. ) ) ;",
            "#2 = DIRECTION ( 'NONE',  ( 0., 0., 1. ) ) ;",
            "#4 = DIRECTION ( 'NONE',  ( 1., 0., 0. ) ) ;",
            "#3 = AXIS2_PLACEMENT_3D ( 'NONE', #1, #2, #4 ) ;",
            "#5 = ADVANCED_BREP_SHAPE_REPRESENTATION ( 'SOT-223', "
            "( #90, #3 ), #6 ) ;",
            "#6 = ( LENGTH_UNIT ( ) NAMED_UNIT ( * ) "
            "SI_UNIT ( .MILLI., .METRE. ) ) ;"]
    for i, p in enumerate(CORNERS):
        at = ", ".join(f"{a + b:.6f}" for a, b in zip(p, SHIFT))
        rows += [f"#{100 + i} = CARTESIAN_POINT ( 'NONE',  ( {at} ) ) ;",
                 f"#{200 + i} = VERTEX_POINT ( 'NONE', #{100 + i} ) ;"]
    return ("ISO-10303-21;\nDATA;\n" + "\n".join(rows)
            + "\nENDSEC;\nEND-ISO-10303-21;\n")


def surgery(text):
    text = mutlib.edit_footprint(text, "U2", OLD, NEW, "U2 model path")
    return text, {"sidecars": {f"{STEM}.wrl": wrl(), f"{STEM}.step": step()},
                  "ref": "U2", "step_shift": list(SHIFT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("model-step-off", "blinky2", surgery))
