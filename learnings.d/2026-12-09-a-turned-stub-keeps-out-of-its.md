## 2026-12-09 [schematic][layout] A turned stub keeps out of its neighbours name rooms
Found on step 3b of the readability sweep of the boards-site boards,
2026-12-09, fix 2 of the text-touch causes (a label on a label). On a row
of pins, `_plan_stub` could turn a stub level off its pin when the straight
name hit something. The turned stub and its name then ran under the
neighbouring pins, whose names were drawn later straight out from the row
and landed on the first one's text. The planner only checked text already
placed, so it could not see names still to come.

Now `_reserve_pins` records, for every labelled pin, the cells its stub
and name may still take (`Drawing.rooms`), and a turned plan pays one hit
for each other pin whose room its stub or name box crosses, the same weight
as one text hit. A first version paid one per crossed cell: a long name then
paid 10 or more and dodged a room by landing on a part's value instead
(lite-main I2C labels on a 0R), so it counts pins, not cells.

On 52 boards: text_text down 23, text_wire down 21, 11 boards better, ERC
errors 0 to 0 on the 12 changed boards, no netlist failure. One board worse:
flex-link, text_part 1 to 2. Its LED_STAT_A label turned left into the spot
where D1's reference sat, and D1's reference, placed after every wire and
label, moved below and clips its own body by about 0.6 mm. The planner does
not reserve part fields; that is fix 3 (labels on values).

Left for their own fixes: names facing each other across a gap, rows 1.27 mm
apart, and names chained along one run.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (a turned stub keeps out of its neighbours name room)
