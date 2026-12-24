## 2026-12-24 [pcb][routing] Signal wires cut the switch pours
Found on boards/optics-traffic, 2026-12-24. The maze finish took the card from
413 open joins to 78 with no DRC error, and among the 78 were joins on SW_CORE
and VSW_QSFP that had been whole before it. route_finish let any signal through
another net's pour at a higher price. PMBUS_ALERT_L went through the core
regulator's switch pour and took the coil's capacitors off it. The next pass
can't mend that: a switch net is short and wide, and there is no way round.

A switch net's pour is now a wall to other nets' tracks, and to vias on any
layer, because a through via cuts it too. check_current's switch_nets says
which nets they are. A switched rail has no such name, so --wall-pours VSW_QSFP
names it. Other pours still only cost more, since a ground or supply pour has
other ways to join.

Lesson: DRC counts a cut pour as one more open join, not as an error. After a
routing run, look at which nets are open, not only at how many.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_mazeroute.py -k switch_nets_pour
