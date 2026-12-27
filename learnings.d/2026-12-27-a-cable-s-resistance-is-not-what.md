## 2026-12-27 [power][sim] A cable's resistance is not what stops a plug-in ring
Nine published papers show a supply switched onto a ceramic capacitor. Where a paper
states the resistance of its cable, the ring on its own scope picture loses 1.4 to 7
times what that resistance takes. The supply, the switch, the contacts and the ceramic are
not in the figure. With the cable alone, `hotplug` gave 43.5 V for a real 29.2.

A floor of a tenth of critical damping put that paper, unread until then, at 31.3 V. It
stayed out of the calc all the same: on the two highest rings, where the capacitor shrinks
more than its curve says, it reads 25 and 33 % too low.

Lesson: when `hotplug` fails a part, run it again with r = 0.2 sqrt(L / C). Believe a
fail there. A pass only there is no pass: measure the board. Keep a limit 35 % over the
calc's peak.

Triage: now L2 | target L2 | owner eng/calcs/protect.py | status done | note eng/sim/MEASURED.md, "How fast the ring dies"; six new measurements in eng/sim/cases/plug-*.yaml
