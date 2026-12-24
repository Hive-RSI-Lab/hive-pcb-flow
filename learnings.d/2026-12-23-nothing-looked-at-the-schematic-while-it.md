## 2026-12-23 [schematic][tools] Nothing looked at the schematic while it was drawn
Found working #1658, 2026-12-23. The placement is rendered and looked at; the
schematic was drawn only for the reviewer's PDF, after the last edit. ERC and the
netlist do not see a drawing, so on the PCB-0018-A schematic net labels are printed
over sheet labels and pin numbers, and a gate driver's part number over a pin name.

Now scripts/sch_crops.py draws each sheet after a rebuild, compares it with the
last one and cuts pictures of what changed, at most 150 x 110 mm of paper each. A
moved value gives one crop of 32 x 19 mm. agents/schematic-block.md opens them
after every rebuild. Which overlaps the look catches is up to the agent:
nothing gates on it.

Lesson: look at the drawing after every edit, cut to what changed, so that the
look is cheap enough to do each time.

Triage: now L1 | target L1 | owner scripts/sch_crops.py | status done | note tests/test_sch_crops.py (the tool; the look itself is the agent's)
