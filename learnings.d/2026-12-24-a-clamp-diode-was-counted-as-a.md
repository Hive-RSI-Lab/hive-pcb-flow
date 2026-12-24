## 2026-12-24 [pcb][check_current] A clamp diode was counted as a load
Found on boards/optics-traffic, 2026-12-24. The TVS on the 12 V input and the
Schottky that guards 12 V against reverse polarity sit from the rail to ground.
check_current had no bound for a diode, so each was taken to draw the rail's
whole current and its short branch failed as too thin.

Now a TVS or Schottky with its cathode on the rail, its anode on ground and a
capacitor straight across the two is judged at 50 mA. A freewheel diode (no
capacitor on a switch node), a Zener, a series diode and a diode whose pins are
not named K and A keep the full budget.

Lesson: before widening copper to a part, ask which way it conducts.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_t2_current.py, test_diode_that_may_conduct_keeps_the_budget
