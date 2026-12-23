# driver_uvlo_margin

A gate driver's supply, at its lowest, is under 1.10 times the highest voltage its undervoltage
lockout (UVLO) can need to release. A warning (#1629): below the threshold the driver never starts;
just above it, the dip as it charges a gate can lock it out again, and its FETs drop out mid-cycle.
A driver with a 4.65 V maximum threshold on a 5 V rail needs 5.12 V to clear it by 10%.

- Emitted by: scripts/check_ratings.py (kind="driver_uvlo_margin", warning, one per supply net of
  each driver)   Gate: verify (P8, via verify_all.py).
- Fields: refs, net, pin (the supply pin), net_v (the supply judged, from the driver's ground),
  limit_v (1.10 x the threshold), rating (where the threshold came from).
- The threshold is the extraction's `uvlo` entry, else an abs_max row that names the rising lockout
  and states its maximum. A typical, falling or hysteresis figure is never used.
- The supply is constraints `voltages[].min`, else a `rail_budget` source's `vout_min_v`, else the
  rail's nominal (the message says so), followed through one ferrite bead.
- Fact `driver_uvlo` lists each supply judged; a driver with no threshold or no known supply is in
  `not_judged`.

## Is it real?
Open the driver's electrical characteristics table: the MAX column of the rising (turn-on) VDD UVLO
row, over temperature. Then the supply's lowest voltage at the driver's pin: the regulator's minimum
output less any drop to the driver. If the message says no minimum was stated, the true supply is
lower than the one judged. The 10% is a starting figure, not a datasheet limit: a driver with a
large local capacitor and a small gate charge dips less.

## Fix ladder (cheapest first)
1. State the rail's true minimum in constraints (`voltages[].min` with its source) when the
   regulator is tighter than thought, and correct the extraction if the threshold was misread.
2. A driver variant with a lower lockout in the same footprint (many families sell a 4 V and an
   8 V version), if the FETs are fully on at that supply.
3. Raise the driver's supply, keeping it under the driver's and the gates' absolute maximums.
4. More bulk capacitance at the supply pin helps only the dip, not a supply under the threshold.

## Do not
- Do not enter the typical threshold as `rising_max_v`: half the parts are above it.
- Do not raise `voltages[].min` past what the regulator guarantees.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
