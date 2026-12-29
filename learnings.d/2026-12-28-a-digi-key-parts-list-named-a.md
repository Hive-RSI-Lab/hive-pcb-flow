## 2026-12-28 [bom][parts][fab] A Digi-Key parts list named a cable tie for a 10 mohm shunt
hw-lab's mains-psu and lowpower-node, 2026-12-28. distributor_bom.py took the
first search hit when no hit had the line's part number. The boards' passives
carried their value as the MPN ("10m", "910k"), so Digi-Key's keyword search
answered with whatever was near: a cable tie for R15, a 10k for a 910k. The
row still showed a price and stock, so it looked matched.

A value as MPN also merges lines: rows are merged by MPN, so three 10uF
capacitors of different size and voltage became one row of five.

Now only a hit with the line's own part number is taken, from Products or
ExactMatches (v4 can hold the exact part in ExactMatches only). Anything else
is "no match": the distributor columns stay blank, and the warning names the
line and the nearest hit. Same for Mouser.

Lesson: a search answer is a candidate, not a match; compare the part number
before writing it down. Put the real part number in parts.json, not the value.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (another part number is no match; exact part in Products or ExactMatches, any case)
