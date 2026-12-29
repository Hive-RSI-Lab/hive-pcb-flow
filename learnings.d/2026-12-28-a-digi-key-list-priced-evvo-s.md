## 2026-12-28 [bom][parts][fab] A Digi-Key list priced EVVO's TL431 for UMW's
hw-lab's mains-psu, 2026-12-28. distributor_bom.py took the first hit with the
line's part number, whoever made it. Several makers sell a TL431, a US1M, an
SMBJ15A or a DF10S, and their pinouts and ratings can differ. The list named
Suntsu's capacitor for C15 while Digi-Key also lists Samsung's, the one on the
board, and nothing on the row said so.

Now the hit from the line's own maker is taken when there is one. Without one
the row names the other maker, and Notes and a warning say it isn't ours. A
line with no maker on record says so when several makers sell its number.
Maker names are compared through reference/datasheet_makers.yaml, then by
their opening words; an unsure pair counts as two makers.

Lesson: a part number names a part only together with its maker. Put `brand`
in parts.json.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (our maker's hit first; another maker's named in the row; same_maker name pairs)
