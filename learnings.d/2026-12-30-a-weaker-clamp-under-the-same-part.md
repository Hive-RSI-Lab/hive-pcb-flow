## 2026-12-30 [bom][parts][fab] A weaker clamp under the same part number
hw-lab's iso-io, 2026-12-30. Its RS-485 clamp D401 is ProTek's PSM712-LF-T7,
600 W and 30 A at 8/20 us. Digi-Key sells UMW's part by that number, 150 W and
7 A. distributor_bom.py put it on the order with only OTHER MAKER in Notes,
the same note as on a harmless copy. The port would have stood a surge of
about 0.3 kV, not 0.9 kV.

Now the line's LCSC `attributes` are compared with Digi-Key's parameters, and a
lower rating says WEAKER with both figures. A maker whose part isn't weaker is
taken first. Two figures for different surge shapes (8/20 and 10/1000 us) are
not compared.

Later that day: clamping voltage, collector and drain current and transistor
power are compared too. Digi-Key marks a drain current (Ta) or (Tc), and LCSC
doesn't say which it gives. A part of 3 W or less has its figure for the air,
since no package gets rid of more than that into air. A clamping voltage is
only compared when the other part's surge current is no higher.

Lesson: a part number doesn't fix the ratings when several makers use it.
Compare what the part must stand before its order number goes on a list.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (D401's two parts; the stronger maker first; 36 rating pairs)
