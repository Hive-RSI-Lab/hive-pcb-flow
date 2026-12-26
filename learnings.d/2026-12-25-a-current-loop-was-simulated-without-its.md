## 2026-12-25 [sim][check] A current loop was simulated without its load cable
A flash board's op-amp current sinks drive an LED array on a harness. Their
loop bench read 87 degrees of phase margin. It had no inductor between the
drain and the LEDs, because the brief said board parasitics are out of scope,
and it guessed 50 ohm for the op-amp's output resistance. With the datasheet's
150 ohm the margin fell from 60 degrees at 10 nH of wiring to 13 at 500 nH and
-18 at 1 uH, about a metre of cable.

Lesson: when a current sink or source has its load behind a connector, the
wiring is part of the loop. Run it at 0, 300 nH and 1 uH or at the stated
length, take the op-amp's output resistance from its datasheet, and run the
pulse bench again after any change to the loop.
Triage: now L1 | target L1 | owner scripts/lib/loadwiring.py | status done | note sim_due warns load_wiring_missing and names the net; agents/sim-analyst.md has the corners; tests/test_sim_due.py test_a_sink_*, test_a_channel_in_a_subckt_*
