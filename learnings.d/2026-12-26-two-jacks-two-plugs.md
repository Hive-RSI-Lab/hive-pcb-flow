## 2026-12-26 [pcb][placement] Two barrel jacks can each take a plug and not both

Two reviewers marked down a board whose two PJ-102AH jacks stand 12.2 mm
apart, middle to middle. check_mating passed it: it looks at one connector at
a time. Switchcraft's moulded 5.5 mm plugs are 14.2 mm across, so two of them
don't fit. Two slim ones (Same Sky PP3-002A, 8.2 mm) do. The two ribbon
headers the same reviewers marked down are fine: CnC Tech's 3030 ribbon
sockets are 6.0 mm wide and those headers stand 10.9 mm apart.

Lesson: the reviewers measured body to body, which says nothing about the
plug. Read the plug's drawing.

Triage: now L2 | target L2 | owner scripts/lib/matinglib.py | status done | note tests/test_mating.py
