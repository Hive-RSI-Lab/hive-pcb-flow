## 2026-12-27 [power][sim] A ceramic past its rated voltage has no curve
`sim_inrush` lets an X7R shrink as a plug-in rings it up, and on seven boards the ring
went past the capacitor's own rating. Makers' DC-bias curves stop there, and no
measured one past it was found, so "180 V on a 100 V part" was a number with
nothing under it. The finding stays, since the rating is passed on the way
up. It now says "past the rating, size unknown" and lists the capacitors in
`past_rating`.

The same look found that `engcalc.parse_volts` could not read "1kV": 56 pF 1 kV
C0G parts on PCB-0007-A were reported as having no rating and were never judged.

Lesson: when a model runs outside the range its data covers, keep the verdict the
data supports and say the size is unknown.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py
