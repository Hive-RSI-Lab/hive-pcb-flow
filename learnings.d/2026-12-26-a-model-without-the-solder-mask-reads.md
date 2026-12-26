## 2026-12-26 [sim][em] A model without the solder mask reads a good pair as a mismatch
A 100 ohm pair (0.2718 mm wide, 0.20 mm gap) showed a poor return loss in the
field simulation. The board was right. The model has no solder mask and no
copper thickness, so the same pair is 117 ohm in it, and the S-parameters were
read against 100. Nothing in the report said so, and it took several rounds to find.

Lesson: when a model leaves something out, print what that does to the number
the reader will judge by, next to the result. Read a match against the model's
own equivalent of the real line.
Triage: now L1 | target L1 | owner scripts/lib/emboard.py | status done | note #2101: sim_solve board reports as_built per port (z_drawn, z_built, z_ref) and warns over 5 %; tests/test_emboard.py test_a_pair_reports_its_drawn_and_built_impedance_and_warns
