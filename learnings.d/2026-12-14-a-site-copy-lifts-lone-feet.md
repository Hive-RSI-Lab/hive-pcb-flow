## 2026-12-14 [schematic][layout] A site copy lifts lone feet next to their net, and no pass may add a crossing
Found on the schem-readable cold rating, 2026-12-13 (fix K, gaps row 366).
pd-trigger's site copy rated 3: a GND symbol stood on VBUS by D1, VSENSE and
CFG2 ran collinear, the Q1 block detoured round itself (R8, FB_B, D5_A
crossing ZBIAS) and half an A3 page was empty. Three causes: a small group
tied only by a power symbol or a label (J2, a GND/VBUS flag) was packed
wherever it fit, far from the group that carries the same name; the repack
moved groups tied by a signal label apart; and nothing counted a wire
crossing a wire, so a pass could add crossings and still pass its gate.

Now schem_lint counts wire_cross, and every site pass is gated on it with
the netlist and the text counts. `_lift_feet` moves a group whose only ties
are power symbols or labels next to the staying group with the same name
(16 cells round, 2 cells clear, 3 tries). `_repack_plan` moves label-tied
groups with one offset and lands a moved group beside a staying partner.
`_reseat_marks` turns or slides a power symbol (up to 8 cells along its own
wires) off another net's wire. The loop router never crosses another wire:
a run that would cross becomes a label instead. pd-trigger's copy goes from
A3 to A4 with every count 0 but text_part 1 (VIND, there before).

Cost. The gates run kicad-cli once per try, and fix K tries far more. Before
the router stopped crossing, rf-plasma took 873 s and emc-lab 70 s; after,
emc-lab 18 s. On core, `_pull_tails` re-seating its own marks took 212 s
over 14 tries, none cleared; capping it (4 pulls a sheet, 8 places each,
PULL_SEATS / PULL_SEAT_TRIES) cut that to 92 s and core from 521 s to 403 s
(fix J: 146 s). Skipping the late pull when the repack changed nothing looked
free but lost five real pulls on amp_b, so it stays.

On 57 boards (origin/main sources, site copies, all scored with fix K's
lint; source / fix J / fix K): wire crossings 112 / 1005 / 198, gap wires
170 / 264 / 96, marks on other nets' wires 335 / 16 / 7, text on wires
967 / 194 / 215 (fix K leaves as labels the loops fix J wired across
wires). No netlist or ERC change. The sweep took 2.6x fix J's time. The
crossings still above the source (20 boards) are all from the redraw's
own net wiring, which no site pass gates. One regression: on pcb-0028-a
a lift put C4 and C5 between paired Q1 and Q2, because pair_split was
counted only across files and the passes gate on the per-sheet measure.
measure now counts each sheet's split pairs.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (lift feet, tied repack, the router goes round, the pull re-seat cap); tests/test_schem_lint.py (wire_cross)
