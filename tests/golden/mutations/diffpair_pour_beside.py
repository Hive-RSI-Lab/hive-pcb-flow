"""Mutant: diffpair-pour-beside (usbbuck4).

SIDECAR + board edit (#2166). constraints.json runs the USB pair at 10 Gb/s and
a GND pour is drawn on F.Cu along 20 mm of it, 0.2 mm from /USB_DP's edge and
tied to the planes by a via. The pour keeps its clearance, so DRC has nothing
to say. Must be caught by check_diffpair (kind "diffpair_pour_beside").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from connector_rate_unread import fast_lane

ZONE, VIA = (f"aaaa0166-dead-beef-0166-0000000000{i:02d}" for i in (1, 2))
X0, Y0, X1, Y1 = 112.0, 135.3, 132.0, 140.0    # /USB_DP's lower edge is 135.275
GAP = 0.2


def surgery(text):
    pour = f"""\t(zone
\t\t(net "GND")
\t\t(layer "F.Cu")
\t\t(uuid "{ZONE}")
\t\t(hatch edge 0.5)
\t\t(connect_pads yes
\t\t\t(clearance {GAP})
\t\t)
\t\t(min_thickness 0.25)
\t\t(fill yes
\t\t\t(thermal_gap 0.5)
\t\t\t(thermal_bridge_width 0.5)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy {X0} {Y0}) (xy {X1} {Y0}) (xy {X1} {Y1}) (xy {X0} {Y1})
\t\t\t)
\t\t)
\t)
"""
    items = pour + mutlib.via_sexpr((122.0, 138.0), "GND", VIA)
    return mutlib.append_items(text, items, "ground pour beside the pair"), {
        "sidecars": {"constraints.json": mutlib.dump_json(fast_lane())},
        "pair": ["/USB_DP", "/USB_DM"], "gap_mm": GAP}


if __name__ == "__main__":
    sys.exit(mutlib.run("diffpair-pour-beside", "usbbuck4", surgery))
