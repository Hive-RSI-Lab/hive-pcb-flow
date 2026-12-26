## 2026-12-26 [pcb][routing] Port pins faced away from their parts, so the router stalled
Found working #2103, 2026-12-26. A router stopped at the same count on two
placements of one board. Of the 22 open links that began at the
microcontroller, 15 left the chip on the side facing away from the part they
went to. The pins had been given out by number before any part was placed, and
most were plain on/off lines that any port pin could carry.

No placement mends that. `place_metrics` now compares each port pin's side
with where its net goes. It warns with `pins_wrong_side`, offers a better pin
for each plain net, and leaves the nets that need a certain pin alone.
`expander_far` says when an I/O expander sits far from the parts it serves.
When route_close stalls on such nets, its next step names the chip.

Lesson: give out the plain port pins after the parts are placed, by the side
each part is on, and change the firmware's pin table in the same change.

Triage: now L2 | target L2 | owner scripts/lib/pinsidelib.py | status done | note tests/test_pin_sides_2103.py
