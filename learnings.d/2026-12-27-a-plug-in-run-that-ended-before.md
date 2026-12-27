## 2026-12-27 [pcb][power] A plug-in run that ended before the peak
sim_inrush stopped every plug-in at 100 us. A board with a big input capacitor
is still charging then, so the run read a low peak and passed: PCB-0018-A's
45 V supply read 33 V, and 43 V once the run was long enough. No finding on
our boards changed.

The run now gets 4 times longer, up to 25.6 ms, until the entry has reached
the source or stopped moving. An entry that stays under its source names the
part that holds it there. A run the simulator gave up on says so.

Lesson: a transient check has to show that the thing it looks for has already
happened. A fixed stop time can't show that.

Triage: now L1 | target L1 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py, five plug-in tests
