## 2026-12-26 [sim][power-entry] The board check had its own copy of the fault

`sim_inrush.py` plugs a supply into a whole board with a deck of its own, so mending the
`hotplug` calc left it reading 35.3 V where TI measured 56.3. With each ceramic on the
plugged net following its DC-bias curve it reads 55.5 V, and the 50 V capacitor there is
now named as over its rating.

Lesson: when a model in a calc is found wrong, search for the same physics in the
whole-board checks before calling it fixed.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py test_hotplug_ceramic_shrinks_as_it_rings
