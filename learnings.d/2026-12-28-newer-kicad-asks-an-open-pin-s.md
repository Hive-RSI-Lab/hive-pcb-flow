## 2026-12-28 [gates][kicad-cli][parity] Newer KiCad asks an open pin's pad for a name that 10.0.6 refuses
PCB-0015-B, 2026-12-28, the day the pin moved to 10.0.9. drc_routed failed with 20
parity warnings on a board whose files passed under 10.0.6. Nothing had changed on
the board. For 19 of them the schematic leaves a pin open. The netlist calls such a
pin's net `unconnected-(REF-PIN-PadN)`. On a schematic with sheets 10.0.6 refuses that
name on the pad, so board_init builds those boards without it, and 10.0.9 asks for it.

All 24 boards in the board repo, run with both: 10.0.6 has no parity finding on any.
10.0.9 has them on 8 of the 10 boards that have sheets (12 to 34 each) and on none of the
flat ones. With the names written on the pads, 10.0.9 is quiet and 10.0.6 reports 19.

drc_routed now leaves those rows out and counts them as "open pin names"
(gate.open_pin_name). The name has to be the pad's own. A wired pad on an open pin,
another pin's name and an open pin with no pad still fail. The 20th row was that last
kind: U3's symbol had a pin for a centre pad the footprint leaves out on purpose. So a
refused name still fails on 10.0.9, where it says the schematic has no such pin.

A part drawn in units has the unit letter in the name: `unconnected-(U1A-PA1-Pad11)`.
Only the real boards showed that; the first version of the match missed 38 rows.

Triage: now L2 | target L2 | owner scripts/gate.py | status done | note tests/test_kc_gate.py (5 names that pass, 11 rows that still fail), #2086
