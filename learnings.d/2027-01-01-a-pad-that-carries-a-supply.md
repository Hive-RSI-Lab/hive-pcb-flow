## 2027-01-01 [layout] A pad that carries a supply
A planted board fed a connector's -12 V through the pad of one small capacitor:
the two pours met nowhere else. Another had its screw rings under solder mask,
so the ground never reached the case. Every check was quiet.

`dfm_check` now has a `pad_chain` family, and `check_mounting` a finding
`screw_ring_masked`.

The first rule warned 128 times on 92 of 171 finished boards: routers draw
tracks from pad to pad on purpose. What was left after three cuts is the real
fault: a connector on one side, broad copper on both sides, and no lone chip
behind its own capacitor. The last wrong one was a teardrop taken for a pour.

Lesson: run a new rule over finished boards before its tests are written. When
it fires on most of them, the rule describes normal practice.

Triage: now L2 | target L2 | owner scripts/lib/pad_chain.py | status done | note tests/test_dfm_pad_chain.py
