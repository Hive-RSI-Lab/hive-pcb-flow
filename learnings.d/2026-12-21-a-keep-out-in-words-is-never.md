## 2026-12-21 [keepout_gen][antenna][constraints] A keep-out in words is never drawn
Found working #1608, 2026-12-21. lumina-carrier's constraints.json keeps
the ESP32 antenna end clear with "no copper on any layer" in the entry's
reason, but without "copper": true. keepout_gen draws only entries with the
flag, so the board got no rule area, the router and DRC knew of nothing,
and the shipped board has 13 F.Cu tracks, 7 B.Cu tracks and 2 vias in the
220 mm2 area.

keepout_gen runs before routing, so it can't see the copper that comes
later. The verify suite now runs check_keepout: every entry with "copper",
and every entry that says antenna or no copper and has no "copper" key, is
cut to the board and compared with the rule areas and the copper on each
layer. What is open or filled is one keepout_uncovered warning.

Lesson: a constraint that lives only in a sentence is not enforced; give it
the field a tool reads, and check the finished copper against it.

Triage: now L2 | target L2 | owner scripts/check_keepout.py | status done | note tests/test_check_keepout.py (worded and flagged entries, half-drawn area, copper inside, off-board area); golden mutant keepout-words-only
