## 2026-12-25 [route][style] A trace that turned back at the pad passed every check
Eleven receive traces on a network card left their FPGA pads at 45 degrees and
then ran straight back past them, a 135-degree turn with bare board in the
notch. Every segment sat on the 45 grid, DRC was clean and check_route_style
scored the board well. The acid-trap warning only looks below 35 degrees. The
person saw the first one on the board view.

Lesson: a grid rule judges one piece at a time, so also judge the angle two
pieces make where they meet. A turn sharper than 90 degrees is an error unless
the net's own copper fills the notch or the traces only share a pad or via.
Triage: now L1 | target L1 | owner scripts/check_route_style.py | status done | note style `fold`, an error at one; tests/test_route_style.py test_fold_*
