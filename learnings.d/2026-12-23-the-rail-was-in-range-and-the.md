## 2026-12-23 [pcb][analog] The rail was in range and the reset was not

An MCU's brown-out reset let go between 1.8 and 2.0 V, on a harvester rail that
sits at 2 V. The MCU works from 1.7 V and the rail was inside its supply range,
so the budget check passed. The reset threshold is a second, higher floor, and
nothing compared the two (#1628).

Lesson: a part's lowest supply is the larger of its operating minimum and the
highest voltage its reset, brown-out or undervoltage lockout can need. Hold the
rail's lowest voltage, not its nominal, against both. Take the threshold's
maximum over temperature: a typical figure passes a board that half the parts
will not start on.

Triage: now L2 | target L2 | owner scripts/check_rail_budget.py | status done | note tests/test_check_rail_budget.py; mutant reset-threshold-over-rail
