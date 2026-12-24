# input_unfused

A power input connector or a battery reaches a load with no fuse, PTC, eFuse or current-limited switch
in series. A warning (#1627): a short on the board is then fed with everything the source can give, a
bench supply's setting, a USB-C charger's 3 to 5 A or a lithium cell's tens of amps, until copper or a
part burns open.

- Emitted by: scripts/check_power_path.py (kind="input_unfused", warning, one per input net; the rules
  are in scripts/lib/input_fuse.py)   Gate: verify (P8, via verify_all.py).
- Fields: net, refs (the input, the first load reached), why (`battery`, `VBUS`, `supply net` or
  `constraints source`), unprotected (every load reached bare), protectors (parts that guard the other
  branches of the same input).
- Read from the netlist: the one beside the board, or `--netlist`. Without one, `inputs.not_judged`
  says so and nothing is judged.
- The walk passes inductors, beads, net ties, jumpers, resistors of 0.1 ohm or less, diodes and
  transistors. A reverse-polarity FET, a load switch without a limit and a TVS are no protection here.
- Not judged: a rail an on-board regulator drives, a connector on a net a protected input feeds, and a
  rail named for 3.6 V or less that comes in on a connector.

## Is it real?
Look at `protectors` first: a fuse there means one branch is guarded and another is not. Then ask what
limits the source. A cell with its own protection board, a fused cable or a supply that is always
current-limited is a limit off the board: waive the finding and write that limit in the reason. An
input that only passes through to a second connector is only a wire on this board: fuse it where the
cable starts, and say so in the waiver.

## Fix ladder (cheapest first)
1. The part that limits is there and was not recognised: give it its full part number in the
   schematic, or an F reference if it is a fuse.
2. Put a fuse or PTC right at the connector, before the first capacitor or load. Rate it above the
   highest normal current at the board's hottest, and for the input's highest voltage. A PTC holds
   less when hot and trips slowly.
3. Where the input is a USB-C contract or must reset by itself, use an eFuse or a current-limited load
   switch, its limit set above the inrush.
4. For a bare lithium cell add a cell protection IC with its FETs, or use a protected cell.

## Do not
- Do not rename a resistor or a jumper to an F reference to silence it.
- Do not count on a regulator's own current limit: it guards its output, not the input copper.

## Verify
```
bin/pcb-flow check_power_path --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```
