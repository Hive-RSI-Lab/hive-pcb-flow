"""Mutant: k-beside-anode (blinky2).

A "K" is printed on the board beside D1's pad 2, its anode. Fitted to that
letter, the LED goes on backwards. Must be caught by check_silk (kind
"silk_polarity_wrong", form "text", ref D1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (129.3, 129.5)


def surgery(text):
    text = mutlib.append_items(text, mutlib.silk_text_sexpr(
        "K", AT, "aaaa0010-dead-beef-1599-000000000003"), "K at the anode")
    return text, {"ref": "D1", "pos": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("k-beside-anode", "blinky2", surgery))
