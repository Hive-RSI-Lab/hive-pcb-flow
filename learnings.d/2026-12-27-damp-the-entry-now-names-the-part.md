## 2026-12-27 [pcb][power] "Damp the entry" now names the part to fit

`sim_inrush.py` told three boards to damp the entry and gave no value. It now
puts each part of `reference/dampers.yaml` across the entry, runs the plug-in
again and names the smallest one that keeps every pin and capacitor limit 35 % over
the peak.

PCB-0016-A and PCB-0016-B get one: three 10 uF 50 V ceramics in series with a
resistor. PCB-0010-A gets none, because U1's 38 V is under 1.35 times the 30 V
source before anything rings. There the finding asks for a higher-rated part.

The fourth board, PCB-0022-A, had five false errors. Its USB socket was plugged
at 26 V, the voltage of the load switch on another connector. An entry with no
load switch behind it is now plugged at its own rail's voltage, and the socket's
5 V peaks at 6.7 V on a 7 V pin.

Lesson: before you size a cure for a finding, check that the finding used this
connector's own voltage.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py; the parts' values are from their data sheets and none was measured on a bench
