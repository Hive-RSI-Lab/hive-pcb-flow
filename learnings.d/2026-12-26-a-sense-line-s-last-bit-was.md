## 2026-12-26 [check][current] A sense line's last bit was sized for the whole rail
A 0.2 mm sense line ended on a capacitor's pad, where the rail's wide track
ends too. Its last 0.14 mm touched the wide track inside the pad, so the
current check read it as a link in the 3 A path and asked for 1.8 mm. A newer
router had only moved that end by half a millimetre.

Lesson: a pad is one node. Two tracks that meet only inside it join through
it, so end each track at the pad before asking what lies past one. When a
check fails after a tool moved some copper, test the exact coordinates that
failed: the next version may draw it elsewhere and hide the fault.
Triage: now L1 | target L1 | owner scripts/check_current.py | status done | note block_sides(trim=True) is check_net's second try; tests/test_t2_current.py test_sense_line_ending_on_the_rail_pad
