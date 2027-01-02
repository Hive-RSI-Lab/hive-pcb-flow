"""Mutant: white-print-on-white (blinky2).

FAB fault: blinky2 gains a stack that gives both prints and both solder masks the
colour White, so nothing printed on the board can be read. KiCad's DRC passes it.
Must be caught by dfm_check (kind "print_same_colour_as_mask"). Quiet twin: white
on blue (tests/test_dfm_plot_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, silk="White", mask="White"):
    def coat(layer, kind, colour, thick=""):
        return (f'\t\t\t(layer "{layer}"\n\t\t\t\t(type "{kind}")\n'
                f'\t\t\t\t(color "{colour}")\n{thick}\t\t\t)\n')

    def copper(layer):
        return (f'\t\t\t(layer "{layer}"\n\t\t\t\t(type "copper")\n'
                "\t\t\t\t(thickness 0.035)\n\t\t\t)\n")
    film = "\t\t\t\t(thickness 0.01)\n"
    stack = ("\t\t(stackup\n" + coat("F.SilkS", "Top Silk Screen", silk)
             + coat("F.Mask", "Top Solder Mask", mask, film) + copper("F.Cu")
             + '\t\t\t(layer "dielectric 1"\n\t\t\t\t(type "core")\n'
             "\t\t\t\t(thickness 1.51)\n\t\t\t\t(material \"FR4\")\n"
             "\t\t\t\t(epsilon_r 4.5)\n\t\t\t\t(loss_tangent 0.02)\n\t\t\t)\n"
             + copper("B.Cu") + coat("B.Mask", "Bottom Solder Mask", mask, film)
             + coat("B.SilkS", "Bottom Silk Screen", silk)
             + '\t\t\t(copper_finish "None")\n'
             "\t\t\t(dielectric_constraints no)\n\t\t)\n")
    return mutlib.replace_once(text, "\t(setup\n", "\t(setup\n" + stack,
                               "setup"), {"silk": silk, "mask": mask}


if __name__ == "__main__":
    sys.exit(mutlib.run("white-print-on-white", "blinky2", surgery))
