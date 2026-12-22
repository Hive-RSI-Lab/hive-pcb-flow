## 2026-12-22 [schematic][layout] A sheet with no block titles makes the reader name each block alone
Found on the schem-readable cold rating, 2026-12-22 (fix V). All three readers
of pd-trigger missed a title over each block.

`_title_blocks` writes them on a redrawn --out-dir copy, for the blocks
`_block_titles` is sure of: power in and out, the PD controller, the
configuration switch, the LEDs. Each is anchored on its main part and what that
part's nets settle, not on a drawn group: one wired VBUS joins most of the
sheet into a single group. A block in any doubt gets none (an unknown
controller on the CC pins takes the power titles with it), and so does a sheet
whose author already wrote notes.

A title that finds no clear spot nearer to its own block than to any other
part, or that raises a schem_lint count, is left out.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (blocks titled from the nets, none in doubt, a title that makes anything worse is left out)
