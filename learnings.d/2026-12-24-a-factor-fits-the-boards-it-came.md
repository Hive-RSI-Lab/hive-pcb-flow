## 2026-12-24 [power][check] A factor fits the boards it came from

Makers' curves for four ceramics gave a mean of 0.77 kept at small ripple, and
`sim_blocks.py` put that on every part with no curve. On the four boards those
parts came from it looked right. Nine more TI buck boards were then predicted
with and without it, and the rule for keeping it was written down, before any of
their plots was read. Without it six of seven votes are closer, and the average
miss is 0.19 against 0.35. So the factor came out.

Lesson: test a factor on boards that did not supply it, before code uses it.
Freeze both predictions and the rule that decides, then read the measurement.

Triage: now L2 | target L2 | owner eng/sim | status done | note eng/sim/MEASURED.md and tests/test_sim_blocks.py
