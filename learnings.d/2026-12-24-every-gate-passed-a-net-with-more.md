## 2026-12-24 [routing][verify] Every gate passed a net with more than three times the copper it needed
A finished network switch had 79 mm of track on an RMII line whose pads need 22,
and five more nets like it. DRC, the style check and the gates passed the board.
route_quality had scored those nets badly, but nothing read the score: it was a
number in a report, not a finding.

check_detours now fails a signal net over twice its shortest route and 20 mm or
more longer than it. On 8 finished public boards five have no such net and three
have 2 of 141, 5 of 318 and 13 of 298, so a finding is rare and worth opening. Two kinds of
long trace are right and are not failed: a net tuned to its set's longest
member, and a power rail's second path. A loop that is long on purpose is
declared in detours_ok with its reason.

The first planted fault ran the detour over the next pin of the header. The new
check caught it, and so would DRC have, as a short: a planted fault has to pass
every other check to prove anything.

Lesson: a score stops nothing. When a report holds a number that would make a
person send the board back, give it a limit and make it a finding.

A review then found four ways past the new check, each silent: a 2 mm zone on
one pad took the net out, a signal named `/SDIO_3V3_D0` counted as a rail, a
rail nine times too long gave no finding, and a `detours_ok` entry with no
limit excused any length. So a check has to say what it left out (`unjudged`),
and an excuse needs a limit.

The first fix for the rail names went too far the other way: it failed three
supply nets on boards that ship (`P_1V2_FPGA`, `VCCRAM`). The recount on the
public boards showed it, the tests did not. Rerun the calibration after every
change to a rule, not only after the first. And read how many nets each board
had judged: two of the 8 were KiCad 5 files whose pads the reader doesn't see,
so they passed with 0 nets and I had counted them as clean.

Triage: now L2 | target L2 | owner scripts/check_detours.py | status done | note tests/test_check_detours.py; mutants trace-detour and detour-entry-stale; limits measured on 8 public boards
