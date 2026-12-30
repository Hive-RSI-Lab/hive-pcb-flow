## 2026-12-30 [pcb][signal-integrity] A cut-out plane was still counted as ground

check_si took the return plane of a track from the stackup: the next copper
layer, poured or not. Where that layer is cut away on purpose, to make a fast
track wider, or by accident, the real plane is a layer deeper and the same two
tracks couple several times more. On a 10-layer card whose 25 Gb/s lanes run
over a cut In1, it looked for neighbours within 0.7 mm instead of 1.9 mm and
found one close pair of the seven over the limit. On usbbuck4 a clock and a
data track 0.6 mm apart read 1.3 % with and without the ground under them; it
is 1.6 % with it and 6.5 % without.
Now every Z0, delay and crosstalk figure is solved against the nearest pour
above and below at that point. With none, the report says so, and gives the
crosstalk over the next layer as the least it can be.
Lesson: how far to look is a figure of the plane too. A search window set from
the wrong height hides the neighbours it should have measured.

Triage: now L2 | target L2 | owner scripts/check_si.py | status done | note tests/test_check_si.py
