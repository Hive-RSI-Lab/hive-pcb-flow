## 2026-12-31 [checks][dfm] A check nobody ran on the test board
A pad under solder mask and a hand-soldered pin joined solid to both ground
pours were planted in a finished board, and the count said pcb-flow missed
both. It didn't: dfm_check reported each. The test ran every `check_*.py` and
never dfm_check, which gate.py runs on its own. The board's "0 findings open"
had missed three pin-1 dots printed on capacitor pads for the same reason.

What dfm_check did miss: the covered pad's report named no part, and a
through-hole pin under mask passed, since the rule read paste apertures and a
pin has none. dfm_pad_covered reads the pads themselves.

The solid-joint rule had no source. It is IPC-2221A 9.1.3; IPC gives no size
for a joint, so the 100 mm2 limit is still ours and the message says which.

Lesson: to score a tool, run what its release gate runs, not a file pattern.

Triage: now L2 | target L2 | owner scripts/dfm_check.py | status done | note tests/test_pad_covered.py
