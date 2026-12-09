## 2026-12-09 [schematic][layout] A transistor pair reads as one block
Found on step 4 of the readability sweep of the 54 boards-site boards,
2026-12-09. `schem_layout` laid each part out as its own block, so
transistors sharing a gate drive and a source could land with other parts
between them, and the reader could not see they work together.

Now `_pair_groups` joins transistors of one polarity whose gates (bases)
share a net and whose sources (emitters) share a net that is not a supply,
and `_join_blocks` puts each group side by side on one row before block
ordering, with room for the net names that face each other. Pin names count
in full (GATE, SOURCE, DRAIN) as well as G, S, D. A supply here means ground
or a supply-like name, not the layout's `rail` flag: that flag also marks a
net several power pins share, which is exactly the common source of a
back-to-back load switch (pd-trigger-epr Q1/Q2), and a redraw draws such a
net with power symbols, so the flag differs before and after a redraw.

`schem_lint` counts `pair_split`: one per break in a group's chain. Two
members are neighbours when they are on one sheet, within 38.1 mm body to
body, and no other part's body lies in the box spanning them. A stacked pair
25 mm apart with nothing between reads fine and is not a break.

On the 54 boards the count is the same before and after (lite-main 1,
its hand-wired sheet left alone; pd-trigger-epr 0, already stacked). The
planted three-FET test is the case it moves: without grouping the redraw
puts a part between two of them.

It covers parallel and back-to-back sets only. A differential pair (shared
tail, separate gates) or a mirror off a rail never matches, so `pair_split`
0 says nothing about them; they are a later rung.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (planted three FETs through the real redraw, unrelated and rail-sourced FETs left alone, parts between is a break)
