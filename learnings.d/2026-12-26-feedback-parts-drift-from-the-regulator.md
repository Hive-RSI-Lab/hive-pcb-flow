## 2026-12-26 [placement][power] Feedback parts drift from the regulator
The seed tied a decoupler to its chip's pin and nothing to a regulator's
feedback pin. On three public FPGA boards the divider and the feed-forward
capacitor ended a median 10 to 14 mm from it, and 2 to 7 feedback nets stayed
unrouted (#2015). On two boards of our own the seed left them 31 to 53 mm away.

Lesson: a divider is part of the regulator. The seed holds the resistors and
capacitors on a feedback net at the feedback pin, found by pin name, with no
entry to write.
Triage: now L2 | target L2 | owner scripts/lib/placelib.py | status done | note feedback_parts; those two boards seed at 1.2 to 1.6 mm; tests/test_place_feedback.py
