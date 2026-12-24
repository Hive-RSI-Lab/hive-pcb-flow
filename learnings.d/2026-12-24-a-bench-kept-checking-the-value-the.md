## 2026-12-24 [sim][schematic] A bench kept checking the value the schematic had dropped
Found on a pulsed LED driver's review (#2097), 2026-12-24.

The snubber resistor went from 1.0 to 3.3 ohm in the schematic. The bench
still worked out its pulse power at 1.0, passed, and gave a figure that was
too low. A reviewer found it by hand. sim_due asked only that a bench names the
part, and sim_run never reads the netlist.

sim_due now compares each R, C and L a bench names with the netlist and warns
with both values (`bench_value_drift`). On the benches already on disk it
found a generator whose parts had been renumbered after its bench was written:
the bench's C91 is the 10 nF soft-start capacitor, and the board's C91 is now a
10 uF input capacitor.

Two things kept it quiet enough to read. A bench has local names, so a bare R1
that its `* covers:` line doesn't list is not the board's R1. One bench did
list a C12 that was its own, so the warning also says to rename. And most of what
differed was capacitors entered at their DC-bias value with only a header
comment to say so, which is one line per bench, not one per part.

Triage: now L2 | target L2 | owner scripts/sim_due.py | status done | note tests/test_sim_due.py (a changed schematic value names both values; an agreeing, marked or derated value and a bench-local name are silent)
