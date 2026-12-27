## 2026-12-27 [verify][gate,waiver_prune] Waivers outlive the faults they excused, and nothing took them out

A read of 462 verify waivers on nine boards found 333 that matched no finding.
One board had 325 of them: its copper had been widened, and the waivers for the
thin tracks stayed. The gate had named every one as `waivers_unmatched` on each
run. It is only a warning before release, so nobody acted on it. A waiver left
behind can excuse a new fault that lands on the same net and place.

`waiver_prune.py` takes out exactly the entries a gate result names. It refuses
a result older than the files it judged. The board with 325 showed why: its
committed gate result was older than its own schematic.

"Matches nothing" has three causes, and only one of them is a fixed fault. The
check may not have run or may have had nothing to judge, and the fault may have
moved. The script leaves those entries in and says why.

Lesson: a list of exceptions needs a tool that shortens it, run on a result
that is newer than the design.

Triage: now L2 | target L2 | owner scripts/waiver_prune.py | status done | note tests/test_waiver_prune.py
