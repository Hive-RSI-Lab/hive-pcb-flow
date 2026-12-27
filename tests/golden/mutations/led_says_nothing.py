"""Mutant: led-says-nothing (rf4).

blinky2's LED, D1, is added on an empty part of the board with nothing but
its reference beside it: nobody can tell what the light shows. Must be caught
by check_silk (kind "led_legend_missing", ref D1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (140.0, 104.0)


def surgery(text):
    donor = mutlib.load_golden("blinky2")
    start, end = mutlib.footprint_block(donor, "D1")
    led = donor[start:end].replace("(at 131.5 129.5 180)", "(at %g %g 180)" % AT)
    led = led.replace('(net "/LED_A")', '(net "+3V3")')
    return mutlib.append_items(text, "\t" + led.strip() + "\n", "D1"), {"ref": "D1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("led-says-nothing", "rf4", surgery))
