## 2026-12-22 [P0][requirements] The brief was read once and never again
Found working #1630, 2026-12-22. check_requirements looked at the shape of
requirements.md: its place, its nine sections, its open questions. Nothing
asked whether the design still answered to it. A number could sit in the brief
with no calculation behind it, two documents could give two outlines, a named
function could have no part, and section 4 could leave out the temperature.

It now warns on each, once the files it compares exist. On 25 saved boards it
named 3 outline facts that differ (two outlines, one layer count), 4 boards
with no operating range, 2 whose range is not the one the parts were judged at,
19 whose constraints give no ambient so the parts were judged at 25 C, and 14
sections on 12 boards with numbers nothing repeats. No saved board lacks a
function it names, so that rule has only fired on test boards. The number match
is by value and unit: a report that holds 5 A for something else hides a miss.

Lesson: run the brief against the design again after the netlist, not only at
intake. Every number in it needs a calculation, and every function a part.

Triage: now L2 | target L2 | owner scripts/check_requirements.py | status done | note tests/test_reqtrace.py; the function table is reference/requirement_functions.yaml
