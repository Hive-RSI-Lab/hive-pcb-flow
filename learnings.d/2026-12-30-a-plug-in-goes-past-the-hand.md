## 2026-12-30 [sim][sim_inrush,sim_board] A plug-in goes past the hand switch, and an input with no voltage is no pass

A supply board with a jack, a slide switch and three converters got a pass from
`sim_inrush` with nothing plugged in. A simulation done by hand put 48 V on a
converter whose maker allows 36 V. Three things hid it.

- The jack's net had no declared voltage, so the jack was left out and the
  report did not say so. It is now named in `nothing_to_judge`.
- The switch stood open in the model, so nothing behind it was charged. A
  switch or jumper that holds its position is now closed. Switched on with the
  supply live or plugged in with the switch on, the edge is the same.
- The converter had no LCSC number and its data sheet gives an allowed range
  and no absolute maximum, so it read "no extraction". Records are now found by
  MPN too, `load_parts` reads `refs` like the other scripts, and a peak over
  the allowed range is a warning.

Lesson: when a check finds nothing to test, it has to say what it saw and what
it lacked. A pass with an empty list of runs looks the same as a good board.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py
