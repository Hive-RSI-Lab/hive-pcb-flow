## 2026-12-25 [sim][palace] Palace read an inner trace to one plane only
A pair of vias left the board on an inner trace. Palace read that trace at a
dielectric constant of 4.35 to 4.48; the trace's own cross-section gives 4.21
and no material on the board is above 4.31. A finer mesh around the trace
hardly moved it. The FDTD deck reads an inner strip's voltage to both planes and
weighs the two, because a wave that runs between the planes cancels in that sum.
The Palace reader took the same probe planes but measured to one plane, so that
wave was counted as part of the trace's own. One solve of the board read both
ways: the part of the voltage no wave on the trace explains fell from 0.46 % to
0.10 % rms over 5 to 30 GHz, and the mean constant from 4.48 to 4.23. The weight
that fits that solve best is 0.385; the deck's formula gives 0.407. On the trace
alone the same change took that part from 2.0 % to 0.15 % at 30 GHz.

Not cured: with one end driven, the board's fitted constant still swings from
3.9 to 4.4 over frequency, and its impedance reads 2.6 % low. On the trace alone
smaller elements at its edges halved that second error.

Lesson: when two solvers disagree, compare how each one reads its fields before
you refine a mesh. A line constant outside what its materials allow points at
the reading. Same probe places are not the same reading.
Triage: now L1 | target L1 | owner scripts/lib/empalace.py | status done | note mesh_spec's voltage column runs to both planes with the deck's own weights; outer traces keep the same probes; tests/test_empalace.py test_inner_strip_voltage_rejects_the_wave_between_the_planes
