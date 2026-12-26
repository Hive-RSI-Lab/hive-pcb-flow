"""Mutant: keepout-connector-unread (blinky2).

Declaration fault: J2 is said to be an XFP module's connector. Its standard
hatches areas of the host board where no trace may run, and nobody has copied
them into reference/connector_mating.yaml, so nothing drew or checked them
(issue #2154). Must be caught by check_keepout (kind "keepout_unread" at J2).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    return mutlib.edit_footprint(
        text, "J2", '(property "Value" "SWD"', '(property "Value" "XFP"',
        "J2 becomes an XFP connector"), {"ref": "J2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("keepout-connector-unread", "blinky2", surgery))
