## 2026-12-23 [pcb][analog] The signal was never held to the part
Found working #1642, 2026-12-23. Four faults share one cause: a level the design
sets (a gate drive, a crystal's capacitors, an audio signal) and a limit the
part's datasheet states, with nothing comparing the two. The board simulation had
both the netlist and the parts, and checked neither.

Now sim_board errors on a gate driven past its FET's Vgs rating (warns above
85 %), crystal capacitors that miss the rated load by over 10 %, an op-amp whose
input or output leaves its range on the supply it has, and an analog switch whose
signal leaves its rails. Two saved boards, PCB-0001-A and PCB-0002-A, have a
20 pF crystal loaded to 15 pF. Two op-amp rows in reference/opamp_cm.yaml gave
a wider range than the datasheet does and are corrected.

Lesson: write the signal level at each analog connector into constraints
(`line_inputs`, `input_drive`, `interface_levels`): with no level, the op-amp and
switch checks have nothing to judge and only list the part.

Triage: now L2 | target L2 | owner scripts/sim_board.py | status done | note tests/test_analog_limits.py
