## 2026-12-24 [schematic][layout] A class-D amplifier lost one channel to names
Found on the schem-readable rating of five new boards, 2026-12-24.

A fresh reader gave the redrawn stereo amplifier 3 of 5. The left channel ran
on wires from the chip; the right one stopped at the chip's pins and started
again elsewhere by name, so nobody could see that both are the same circuit.
The general layout gives wires to whichever nets it reaches first, and an
amplifier's outputs are too close together at the chip for all of them.

`_ClassD` in schem_layout.py now draws the whole part as its datasheet does:
line input, chip, then every output through its inductor to the speaker's
plug, each bootstrap capacitor on the output it lifts. The wires turn off
beside the chip in pin order, so none crosses another. If a row would start in line with the end of another
net's pin wire, all the rows on that side move a step: GAIN and LINP sat end to
end at one height and read as one wire. It places nothing
unless every output and every pin on the input side is one it knows; another
wiring of the same chip keeps the general layout.

Channels that are the same circuit must be drawn the same. When one of several
is cut into names, give the shape its own rule instead of nudging the wires.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_class_d.py (every output is wired from the chip to its speaker, and an amplifier wired another way is not drawn as one)
