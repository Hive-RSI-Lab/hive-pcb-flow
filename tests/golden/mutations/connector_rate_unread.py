"""Mutant: connector-rate-unread (usbbuck4).

SIDECAR + board edit (#2153). constraints.json runs the USB pair at 10 Gb/s
and J1, the connector on it, is extracted with no lane rating. Must be caught by check_ratings (kind "connector_rate_unread", on J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

CONN = {"mpn": "SEEDED-CONN", "lcsc": "C992153",
        "description": "receptacle connector"}


def fast_lane():
    """The golden's constraints with its USB pair run at 10 Gb/s."""
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    pair = {"p": "/USB_DP", "n": "/USB_DM"}
    rest = [d for d in cons.get("diff_pairs") or []
            if {d.get("p"), d.get("n")} != set(pair.values())]
    own = [d for d in cons.get("diff_pairs") or [] if d not in rest]
    cons["diff_pairs"] = rest + [{**(own[0] if own else pair),
                                  "data_rate_mbps": 10000}]
    return cons


def extracted(text, what):
    """The board with J1 carrying the LCSC number its extraction is under."""
    lcsc = ('(property "LCSC" "C992153"\n'
            '\t\t\t(at 0 0 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            '\t\t\t(hide yes)\n'
            '\t\t\t(uuid "aaaa0010-dead-beef-2153-000000000001")\n'
            '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
            '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
    return mutlib.edit_footprint(text, "J1", '(property "Reference" "J1"',
                                 lcsc + '(property "Reference" "J1"', what)


def surgery(text):
    return extracted(text, "connector-rate-unread"), {"sidecars": {
        "parts/C992153.json": mutlib.dump_json(CONN),
        "constraints.json": mutlib.dump_json(fast_lane())},
        "ref": "J1", "net": "/USB_DP"}


if __name__ == "__main__":
    sys.exit(mutlib.run("connector-rate-unread", "usbbuck4", surgery))
