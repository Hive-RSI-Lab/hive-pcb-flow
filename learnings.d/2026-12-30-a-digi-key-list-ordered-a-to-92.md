## 2026-12-30 [bom][parts][fab] A Digi-Key list ordered a TO-92 for a SOT-23
hw-lab's mains-psu, 2026-12-30. Its U3 is UMW's TL431 in a SOT-23. Digi-Key
sells EVVO's TL431 by that number, a leaded TO-92 (5272-TL431-ND), and the
list took it: distributor_bom.py compared the number and the maker, never the
body. The same list ordered D2, D3 and D6 in packs of 500, 10,000 and 3,000,
$1,475 for three diodes, since it had no place to name another maker's part.

Now a hit whose mount or package contradicts the line's footprint is passed
over, read by lib/pkgname.py as check_fp_package reads a listing. With no
other hit the row says WRONG PACKAGE and has no order number. A parts.json
line can carry `digikey` {mpn, manufacturer, why}: that part is looked up and
ordered on the Digi-Key list only.

Lesson: a part number and a maker still don't name a body. Read the package
before the order number goes on a list.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (the TO-92 gets no order number; the hit in our package wins; 13 package pairs; the second part on the Digi-Key list only)
