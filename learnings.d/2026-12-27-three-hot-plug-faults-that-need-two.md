## 2026-12-27 [schematic][check_backfeed,netlist_audit] Three hot-plug faults that need two rails to see

Issue #1639 named three faults from a board with four plug-in modules. All
three are now warnings. `backfeed_unpowered`: a module whose supply is off is
fed through a signal line held up from a supply that is on.
`rail_no_ov_cutoff`: one failed feedback resistor puts a buck's input on a
module. `sense_idle_branch_high`: a regulator that senses at a loaded module
lifts the idle one over its limit.

The first run of the overvoltage rule covered 280 netlists. It raised 6
warnings on 5 boards. 40 regulators were not judged, because nothing in their
netlist or constraints gives the input's volts.

No board states a limit for its loads yet, so the third rule stayed quiet on
all of them. A trial run with a limit put on every rail showed that it read
boosts as bucks: a boost's coil is on its input, so the rule held the input
rail to the boosted output. Boosts are left out now. None of the 280 boards
senses remotely, so no real board has tested this rule.

Lesson: a rule about a supply that can be off or fail has to name both rails:
the one that is off and the one that is still on.

Triage: now L2 | target L2 | owner scripts/netlist_audit.py | status done | note tests/test_rail_faults.py
