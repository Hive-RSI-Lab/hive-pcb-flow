## 2026-12-21 [bom][stock][fab] A placed part no distributor stocks at the build quantity was named only as a bare MPN
Found working #1603, 2026-12-21. distributor_bom.py priced each MPN at
Digi-Key and Mouser and listed a short line in the cost file's
short_stock, by MPN only and per distributor. A part neither one could
supply at the build quantity looked the same as one only one was short
of, and nothing named its refs or value, so a forced substitute reached
the build without a review.

Now the fab step warns, with each placed line's refs, value and quantity,
when no distributor that was looked up holds it in stock at the build
quantity (no match, or stated stock below the buy quantity), and the
report and cost file carry the list as no_stock. One distributor in stock
is enough; a hit with no stated stock counts as an offer; off_board and
customer-supplied lines are left out; without a lookup nothing is judged.

Lesson: say which parts the build cannot get anywhere, by ref and value,
not which distributor is short of an MPN.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (Mouser-only short at 4 boards and 1; one distributor in stock enough; miss vs unstated stock)
