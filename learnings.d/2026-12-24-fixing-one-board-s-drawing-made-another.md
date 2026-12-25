## 2026-12-24 [schematic][process] Fixing one board's drawing made another board's worse

Most layout fixes were made for the board that showed the fault and looked at on
that board. A spacing rule that cleared a name off a wire on one sheet pushed a
name onto a wire on another board, and nobody saw it until a later sweep: lite-main
went from 6 names on wires to 11 in one merged change. The total over all boards
hid others, because it still went down. Each author who did sweep the boards wrote
a script for it and threw it away.

`scripts/schem_compare.py` draws the boards listed in
`reference/schem_compare.yaml` with the layout before and
after the change and compares the lint sheet by sheet. CI runs it on each PR that
touches the scripts. A sheet that got worse fails the PR by board, sheet and count,
unless the PR writes down why it is worth it.

Lesson: when one program draws many boards, compare every sheet before and after a
change, never the total: a gain on one board hides the loss on another.

Triage: now L2 | target L2 | owner scripts/schem_compare.py | status done | note tests/test_schem_compare.py::test_a_planted_name_on_a_wire_fails_by_board_sheet_and_count
