## 2026-12-22 [thermal][power] The heat that never reached the thermal list
Found working #1635, 2026-12-22. check_thermal judged each part at the loss
its entry gave and nothing else, so three faults passed it. A crystal, a
thermistor, a voltage reference, a battery or an electrolytic capacitor could
sit against a hot part. A switching FET's loss was whatever somebody typed. An
amplifier could be judged at a tenth of the power it is sold to deliver.

Three kinds close that. thermal_neighbour warns when such a part is within
10 mm, edge to edge, of one losing 0.5 W or more; near_ok on the entry names a
part meant to be there, with its reason. fet_loss works out conduction,
overlap, gate and dead-time loss for each operating point in the new
fet_switching list, and fails a junction past the part's limit.
thermal_power_below_rated fails an entry judged under the loss at its rated
output, unless power_max_w covers it or governor names what holds it down.

A figure nobody gave is listed as not judged, never guessed. A half bridge
with no operating point is listed too. The AO4485 row in fet_power.yaml has its
loss figures from the datasheet; the BSC010N04LS row has none yet.

On 202 saved boards the neighbour rule hit three times: bulk capacitors 4 to
6 mm from class-D amplifiers on two pinned boards. All three are real.

Lesson: a thermal entry is only as good as the power in it. Work the loss out
from the operating point, compare it with what the product is rated to do, and
look at what sits beside the hot part as well as at the part.

Triage: now L2 | target L2 | owner scripts/check_thermal.py | status done | note tests/test_thermal_load.py (mutants thermal-crystal-by-hot-part, fet-loss-past-tj and thermal-below-rated-output)
