## 2026-12-26 [calc][power-entry] A ceramic shrinks as it rings

The `hotplug` calc held the input ceramic at its DC-bias value, so its peak could never
pass twice the supply. Three of ten published scope pictures do: TI measured 56.3 V from
18 V where the calc gave 35.3. `c_nom` now lets the capacitor shrink along the ring
(55.5 V there). It reads high on boards whose losses aren't stated, by 11 to 76 % on six
of the ten.

Lesson: for a stress check put the part's change with voltage inside the time solution. A
value taken at the resting voltage reads low exactly where the ring is highest.

Triage: now L2 | target L2 | owner eng/calcs/protect.py | status done | note c_nom on hotplug; sim_inrush.py's board check still holds the capacitor at one value
