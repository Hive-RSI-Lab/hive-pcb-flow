## 2026-12-25 [sim][step] A lossy deck had no loss in it
A connector launch came back with |S| above 1 at 20 GHz, however long it ran.
The deck asked for tan d 0.02 as Lorentz poles, whose relaxation time there is
2e-13 s. `emsolve.py` wrote every number with 12 decimals, so the file said
0.0: openEMS left the poles undamped, and the slab rang at each one. The poles
themselves were tested in Python and were right; nobody read the file.

Lesson: test the input the solver gets. Parse the deck's text and compute the
material back from it.
Triage: now L1 | target L1 | owner scripts/lib/emsolve.py | status done | note property values keep 12 significant digits; tests/test_emloss.py reads er and tan d back from the XML at 6, 20 and 40 GHz
