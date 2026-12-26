## 2026-12-26 [power][check] A boost with its own diode was skipped, and any boost was said never to start

`sim_blocks.py` looked for a regulator's output on the chip's OUT pin. A boost that
rectifies with a separate diode has none, so the 12 V boost on PCB-0018-A (a TPS61040)
sat under `skipped` and no bench ran. The output is now the net behind the diode on the
switch pin, and the feedback divider picks when there are several. With the boost in, two
more things came out. The power-up bench held every rail below its input, so a boost
"never reached power good": a boost now goes above it, and one with a diode follows its
input before it starts. And the TPS61040 has no clock (PFM): the averaged bench drew it a
smooth inductor current and a ripple the chip doesn't have. Such a chip now gets its
output voltage and its start alone, and the rest is listed under `not_checked`, each with
where to look it up. When a check learns to see a new kind of part, run every bench that
part feeds before you trust the green.

Triage: now L2 | target L2 | owner scripts/sim_blocks.py | status done | note tests/test_sim_blocks.py and eng/tests/test_sim_blocks_ngspice.py hold the diode finder, the chip without a clock and the boost's power-up; a chip's most load from its peak current, inductor and off time is still by hand
