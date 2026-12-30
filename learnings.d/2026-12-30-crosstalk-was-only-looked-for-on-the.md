## 2026-12-30 [pcb][signal-integrity] Crosstalk was only looked for on the track's own layer

check_si took a clock's neighbours from its own copper layer. A track on the
next layer, right over the clock, got no line at all: not a finding, not an
estimate, not a "not judged". On usbbuck4, a /NRST track laid in In2's ground
pour over a 0.5 ns clock picks up 10.9 % of the swing, twice its budget. The
pour steps back around the new track, so the plane that would have hidden it is
gone exactly where it was needed.
Now each point of a fast track sees every layer up to the first pour above and
below it. A track found there is solved with the clock as two unlike lines on
their own heights (`impedance.lc_layers`), and the worst are simulated as
before. Against Cohn's 1960 formula for one strip over another, the even mode
is within 0.3 % and the odd mode within 1.2 %.
Lesson: a layer the stackup calls a plane is only a plane where its pour is.
Read the pour at the point, and say so when a run can't be judged.

Triage: now L2 | target L2 | owner scripts/check_si.py | status done | note tests/test_check_si.py
