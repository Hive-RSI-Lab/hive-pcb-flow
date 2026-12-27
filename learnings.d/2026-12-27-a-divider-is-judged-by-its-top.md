## 2026-12-27 [schematic][netlist_audit] A divider into an ADC is judged by its highest reading

Issue #1639 asked for two analog checks. `rc_corner_vs_band` warns when the RC
filter before an ADC, op-amp or comparator pin cuts into the signal, whose
highest frequency constraints `analog` states. `adc_divider_range` warns when a
divider or thermistor goes above the ADC's reference, or uses under a fifth of
its range.

The first version of the second rule held every divider's swing to a fifth of
full scale. A lithium cell halved into a 3.3 V ADC moves from 1.5 V to 2.1 V,
which is 18%, and that is an ordinary way to read a cell. A divider now warns
only when its highest reading is under a fifth. A thermistor is still held to
its swing, because its reading has to move to be of use.

The filter rule ran on 280 netlists with every net declared at 20 kHz, since no
board states a band yet. That showed three faults the hand-made tests hadn't:
it gave a corner for a pin with no resistor before it, started its search above
some corners, and judged supplies as signals.

Lesson: when no board states the input a new rule needs, state it on every net
of every board for one trial run, and read what the rule says.

Triage: now L2 | target L2 | owner scripts/netlist_audit.py | status done | note tests/test_analog_range.py
