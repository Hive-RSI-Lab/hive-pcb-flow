## 2026-12-27 [bom][power] A capacitor's ESR written in words holds nothing
#1595 item 9. A parts line said "3 ohm@100kHz ESR" in its role and carried no
ESR attribute. The checks read attributes, so nothing held the part to the
figure, and a swap for a worse can would have passed them all. The same holds
for a ripple current and for "low ESR".

check_ratings now warns `cap_claim_unbacked` when a capacitor's words state one
of these and its data doesn't, or states a worse one. On our boards it raises
two: the RVT63V100M10X10 on rf-de-20m (ripple, C101 and C102) and the
CA45-A010K226T on g0-sense (ESR, C3).

Lesson: when a part is chosen for its ESR or its ripple current, put the
datasheet's figure in the line's attributes, with its frequency, and let the
words explain why.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_1595.py, mutant cap-claim-unbacked
