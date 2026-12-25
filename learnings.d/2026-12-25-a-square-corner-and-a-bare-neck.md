## 2026-12-25 [route][style] A square corner and a bare neck on fast pairs passed every check
Nine places on a network card's fast pairs turned 90 degrees in one step, and
its socket lanes jumped from 0.109 to 0.386 mm wide at a bare joint. Both sit on the 45
grid, so DRC was clean, and check_route_style let them by: a fold is a turn
sharper than 90, and a width step was only a finding when it was tiny. The
person pinned both shapes on the board view.

Lesson: a shape that is harmless on a slow net can be wrong on a fast one, so
the style check has to know which nets are fast. It reads them from the
constraints (pairs, rf, impedance), errors there, and only counts the rest.
Triage: now L1 | target L1 | owner scripts/check_route_style.py | status done | note styles `square` and `neck`, an error at one on fast nets; tests/test_route_style.py test_square_* test_neck_*
