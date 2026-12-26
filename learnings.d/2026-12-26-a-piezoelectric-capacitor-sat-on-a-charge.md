## 2026-12-26 [pcb][schematic] A piezoelectric capacitor sat on a charge amplifier's input
Found working #2099, 2026-12-26. High-voltage ceramic capacitors in the
nanofarad range are often Y5P, and a listing leads with the voltage, not the
dielectric. Y5P, X7R and similar ceramics are piezoelectric. On the input of a
charge amplifier a tap on the board then looks like a detected particle, and
nothing in the flow said so. The flow also had no checklist for a detector's
front end, so nobody was asked what an arc at full bias does to the series
resistor.

`netlist_audit` now warns with `charge_amp_dielectric` when such a capacitor
is on a charge amplifier's input or feedback. An AC-coupled audio stage stays
quiet. The checklist `hv-detector-front-end` asks for the arc energy, the
dielectric, the guard round the input net, and the feedback resistor and
capacitor. A blinded reader found the last one missing.

Lesson: on a charge amplifier's input use C0G or film capacitors, write the
dielectric in the value, and work out the arc energy at full bias against the
series resistor's pulse and voltage limits.

Triage: now L2 | target L2 | owner scripts/lib/charge_amp.py | status done | note tests/test_charge_amp.py
