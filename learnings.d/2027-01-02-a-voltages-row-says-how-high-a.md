## 2027-01-02 [sim_inrush] A voltages row says how high a net goes, not what feeds it
The plug-in check failed the motor driver board PCB-0018-A 23 times: 5 to 24 mA through the
motor FETs with the firmware off, and 25.9 A out of a 3 A supply. Both came from the check.

The board's constraints list 57 V for each high side's gate net, because spacing and ratings
need the most the net reaches. The check held every listed net at its voltage with an ideal
source, so it turned the motor FETs on itself. It also took 45 V, where the input TVS clamps,
as the supply, and gave it the 3 A limit of a USB charger. The board has no USB.

Now a gate that a chip drives sits at its FET's source until the firmware is on. A supply that
is no USB VBUS comes from `hotplug.supplies` and has no current limit unless one is stated. The
input's ideal-diode FET is no load switch, and the fuse is in every run. The motor FETs pass
0 A with the firmware off. On 24 other boards with a netlist, 22 kept their findings,
PCB-0008-B went from 8 to 1 (105 A at plug-in through a 60 A FET) and PCB-0020-A gained one.
All of this is simulated.

Lesson: before a simulation holds a net at a listed voltage, ask what drives that net. A limit
and a supply look the same in the list.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py
