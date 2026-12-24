## 2026-12-24 [power][check] A ceramic is rated at half a volt AC, and a loop sees millivolts

All four measured buck boards crossed over 1.3 to 2.1 times higher than
`eng/sim` predicted. We took the output ceramics' DC-bias loss from a generic
curve and did not count a second loss: makers rate a class-II ceramic at
0.5 Vrms, and at 10 mVrms it has another 21 to 29 % less. With both losses read
off makers' curves three of the four crossovers are within 25 %, one of them
on a board held back from every fix. The fourth is still 33 % low.

Lesson: for a loop, ripple or small load step, derate a ceramic twice: by the
maker's DC-bias curve at the rail's voltage and by its AC-voltage curve at
10 mVrms. `reference/mlcc_dcbias.yaml` holds four parts with both; add yours.
`mlcc.c_eff` applies only the DC one, so enter `cout` yourself.

Triage: now L2 | target L2 | owner eng/sim | status done | note tests/test_measured_cout.py
