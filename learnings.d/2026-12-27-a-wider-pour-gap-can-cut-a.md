## 2026-12-27 [pcb][rules] A wider pour gap can cut a ground pad off, and nobody hears of it until the refill
rules_gen gives a pour that asks for a wider gap its own rule. The board's
saved copper was filled at the old gap, so DRC on it stays clean. The next
refill opened 4 ground connections on PCB-0007-A, 2 on PCB-0022-A and 1 on the
BANK net of PCB-0024-A.

rules_gen now refills a scratch copy with the rules it has just written,
compares KiCad's open connections before and after, and warns with the pads on
each piece that came apart. Eight other boards lose nothing and get no warning.

Lesson: after changing a rule that moves copper, refill a copy and count the
open connections before anyone refills the board.

Triage: now L2 | target L2 | owner scripts/rules_gen.py | status done | note tests/test_rules_gen_board.py, report key refill_opens
