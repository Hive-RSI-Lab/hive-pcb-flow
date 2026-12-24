## 2026-12-22 [dfm][assembly] A fab package never said who solders its through-hole parts
Found working #1602, 2026-12-22. Reviews of finished packages found five
things dfm_check had no rule for: through-hole parts on an economic (SMT-only)
order that nobody was named to solder, hand-fitted parts with no part number
anyone could order, through-hole pads joined solid to a pour on boards meant
for an iron or a wave, pads heating over 100 mm2 of copper, and pieces of
zone touching nothing of their net.

Now dfm_check has two more families, both warnings: tht_solder (dfm_tht_unowned,
dfm_hand_part_unsourced, dfm_tht_solid_pour, dfm_tht_heavy_pour) and
dead_island (dfm_dead_island). A class or a note in parts.json, or a line in
the fab notes, settles the ownership one; a note on preheat or on a solid
joint chosen for its current settles the pour ones. 100 mm2 is a starting
figure, not a measured one.

Lesson: name who solders each through-hole part and where it is bought before
the order goes out; the board file alone can't show that nobody will.

Triage: now L2 | target L2 | owner scripts/lib/tht_solder.py | status done | note tests/test_tht_solder.py (each kind flags on a small board and is quiet on its twin)
