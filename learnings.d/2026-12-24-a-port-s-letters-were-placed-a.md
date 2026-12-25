## 2026-12-24 [schematic][layout] A port's letters were placed a millimetre from where KiCad prints them
Found on the schem-readable redraw of a brushless motor driver, 2026-12-24.

On the processor sheet LED_STATUS was printed over UART_TX, and on the gate
driver sheet BSTB touched PHASE_A. The layout believed both spots were free.

Three causes. The layout took a port's text to start 2.54 mm past its tip; on
38 drawn ports it starts at 1.48 mm, so the first letter's cells looked empty.
UART_TX had also been pushed 14 cells out by a neighbour that only shared its
rounded cells, into the room another pin needed. And a wired net's label did
not count the room kept for a pin that was still waiting for its own name.

`PORT_TEXT` now holds the measured start for every place that needs it.
`_plan_stub` keeps the near spot when the name is clear on paper and the far
one takes another pin's room. `_label_spot` counts the rooms of pins not named
yet, and may use the pin's own stub when no open wire holds the name clear as
drawn. Counting rounded cells was not enough there: on a mains supply sheet it
moved BLEED_X to its pin, and the bridge's wire went all the way round it.
By a pin the name also has to fit its wire: on two short ones NB started on
R1's pin number and LED_A ran onto D1's pin (the blinky2 smoke tests found it).

Seventeen other sheets, drawn before and after, then showed wires through four
names. An upright wire was missed or blamed by its rounded column, so
`_wire_in_name` now asks whether it meets the letters. Two stubs with equal
hits go to the one with no wire through its name. A wired net's label also
counts the first cells past a waiting pin, which live in `stub_cells`.
`schem_lint` counts a wire through a port's letters and not one through its
arrow (vna mcu's RX_LF had one at a count of 0), so look at the picture too.

Lesson: measure where the tool prints a word before reasoning about room for
it. A wrong offset passes every check that uses the same offset.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_name_room.py (each name keeps clear of its neighbour, and does not without the rule)
