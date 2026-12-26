## 2026-12-26 [pcb][signal-integrity] Lanes tied by number made every loop cross
Found working #2104, 2026-12-26. A loopback tester tied each transmit lane to
the receive lane of the same number. On its connectors those pads sit in
opposite rows and at opposite ends, so the eight loops on one connector had to
cross each other 28 times. The order was free, and nobody had asked. It showed
once the board was routed, and the lane map was changed then.

The pads' order is known as soon as the parts are placed. `place_metrics` now
counts the crossings for pairs that share both parts, warns with
`lane_order_crosses`, and gives the order with the fewest. A map that something
outside the board sets goes in constraints `placement.lane_order_fixed`.

Lesson: when several pairs run between the same two parts, ask who set the lane
order before you place them, and tie neighbouring pads if nobody did.

Triage: now L2 | target L2 | owner scripts/lib/lanelib.py | status done | note tests/test_lane_order_2104.py
