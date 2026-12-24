## 2026-12-23 [pcb][schematic] The core rail was called ground

An FPGA card's core supply is 0.85 V and its net is `0V85`. The redraw's ground
pattern took `0V` followed by any letters or digits, so `0V85` and
`PWR_0V85_PG` were ground. The power-good pull-up was joined to GND, the
redraw's self-check refused it, and the generator's raw page of stubs and
labels shipped instead. ERC and the netlist audit were clean throughout.

Lesson: a rail under one volt starts with the same two characters as the
0 V net. A pattern that names ground by `0V` must refuse a digit after it. And
read the layout report of each sheet: a refused redraw is a sheet nobody drew.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (0V85, 0V9, 0V75 are not ground; a core-rail sheet redraws with its nets)
