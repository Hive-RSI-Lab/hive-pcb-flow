## 2026-12-26 [check][thermal] A thin strip passed for a wide pour
The thermal check counted every square millimetre of same-net copper near a
part as if it touched the part. Copper behind a 0.4 mm strip got full credit,
and a second hot part at the far end of the strip added nothing. A layout that
could not cool its part passed.

Lesson: before a check credits an area, ask what the heat or current has to
cross to get there. Put the narrowest place in the path in the sum, name it in
the message with its position, and compare the new figures with the old on real
boards: a rise above the heat source's own is a bug in the check.
Triage: now L1 | target L1 | owner scripts/lib/heatpath.py | status done | note check_thermal counts copper past a strip under 3 mm through the strip's resistance and names the strip to widen; tests/test_thermal_neck.py
