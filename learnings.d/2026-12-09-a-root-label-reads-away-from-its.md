## 2026-12-09 [schematic][layout] A root label reads away from its sheet box
Found on step 3b of the readability sweep of the boards-site boards,
2026-12-09. On a root sheet, a hierarchical stub's net label sat at angle 0,
so its text ran right, into the sheet box, over the box's own pin names. It
was the largest single cause of text touching text (lumina-carrier 15, bldc
12, pwm-fpga-8ch 11, led-panel-12v-v2 11).

Root cause: old boards, not the flow. A fresh `schlib.Project.add_sheet`
root writes these labels at 180, and regenerating the bldc root with
today's schlib gives all 77 at 180. The stored roots were saved by eeschema
with 0 in their first commit, and no current script writes 0.

Now `schem_layout` runs `face_root_labels` on sheet-box schematics after
`_fit`: a label on a stub wire that touches a sheet pin turns to face away
from the box (180 for a pin on the box's left edge, 0 on its right), only
when its text box at the new angle hits no wire other than its own stub, no
other label and stays inside the page frame. Otherwise it stays. The pass
changes no connection; the netlist check still restores the file if the
netlist differs.

On 52 boards: 253 labels turned on 9 boards, text_text down 36 in total, no
board worse on any lint count, ERC 0 to 0 on the 9.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (turns away, idempotent, a neighbour's wire blocks, page frame blocks, fresh add_sheet writes 180, netlist kept)
