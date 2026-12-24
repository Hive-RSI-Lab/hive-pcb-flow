## 2026-12-24 [sim][openems] A solve cut off while it still rang read as gain
Found on boards/optics-traffic, 2026-12-24. The SFP28 socket's solve failed its
quality check with sigma_max 1.078 at 4.8 GHz. All four runs had stopped at the
200000-step limit with their last tenth still at 4.4e-3 to 4.8e-3 of the peak
(limit 1e-3). `sim_solve board` kept that tail in its JSON and said nothing, so
the failure looked like a wrong port or a wrong mesh.

Checked on one small board (30 mm line, 13 mm open stub), same deck and mesh,
only the record's length changed:

| steps | tail | sigma_max | quality check |
|---|---|---|---|
| 10616 | 5.9e-2 | 1.081 | fails |
| 18200 | 1.4e-3 | 1.001 | passes |
| 30334 | 5.7e-6 | 1.000 | passes |

`board` and `planar` now print "cut off at N steps" and exit 1 when a run ends
still ringing, also when the quality check passes. `board --steps-max` lets the
record grow further.

Lesson: when S shows gain, read the run's tail before you change the ports or
the mesh.

Triage: now L2 | target L2 | owner scripts/sim_solve.py | status done | note tests/test_emboard.py -k cut_off
