## 2026-12-26 [power][check] A rail was judged at its name, not at what its regulator can make

`check_ratings` held every part on +3V3 to 3.3 V. An adjustable regulator with 5 % feedback
resistors can make 3.6 V, over what some 3.3 V parts take, and nothing said so (#1595). The check
already worked out that range to judge the regulator itself, then dropped it. Of our 25 boards
only one had a range at all, because seven regulators had no reference voltage on record; six
rows read from the makers' datasheets give nine ranges on eight boards, and all of them hold.
The same item list asks for a resistor between a high rail and a line nobody states a voltage
for. It was never judged: a line fed by one resistor was taken to sit at the rail, so the
resistor saw 0 V.

Lesson: when one check works out a range, hold everything on that net to its ends; and count a
voltage that was only inferred as unknown when it is the reason a part looks safe.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note kinds rating_over_voltage and rating_outside_recommended; a TVS clamp or surge across a resistor, and a resistor between two unstated lines, are not judged
