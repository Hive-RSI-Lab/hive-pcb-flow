"""Mutant: trace-detour (blinky2).

The golden routes /SWDIO 25.4 mm from J2.2 (143.96, 110.5) to U1.34; its pads
need 14.2 mm. Here the last leg turns back 1.7 mm short of its own first run,
goes to x = 135, and comes back to the pin: 43.3 mm, 3.1 times the shortest
route. DRC stays clean, so only check_detours can catch it (kind
"trace_detour", net /SWDIO).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LEG = "\t\t(start 143.96 120.2)\n\t\t(end 143.96 110.5)\n"
SHORT = "\t\t(start 143.96 120.2)\n\t\t(end 143.96 118.5)\n"
LOOP = [(143.96, 118.5), (135.0, 118.5), (135.0, 116.8), (143.96, 116.8),
        (143.96, 110.5)]


def surgery(text):
    text = mutlib.replace_once(text, LEG, SHORT, "/SWDIO leg to J2.2")
    text = mutlib.append_items(text, "".join(
        mutlib.segment_sexpr(a, b, 0.25, "F.Cu", "/SWDIO",
                             f"de70c000-0000-4000-8000-{i:012d}")
        for i, (a, b) in enumerate(zip(LOOP, LOOP[1:]), 1)), "/SWDIO loop")
    return text, {"net": "/SWDIO"}


if __name__ == "__main__":
    sys.exit(mutlib.run("trace-detour", "blinky2", surgery))
