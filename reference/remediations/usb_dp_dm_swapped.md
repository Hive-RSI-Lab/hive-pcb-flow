# usb_dp_dm_swapped

The connector's D+ reaches the PHY's D- pin, or its D- the PHY's D+ pin (#1636). ERC, DRC and the
resistor rules all pass, the board powers up, and the host never sees the device.

- Emitted by: scripts/check_usb_phy.py (kind="usb_dp_dm_swapped", one per PHY and connector; an error,
  or a warning on a part that can swap the pair itself)   Gate: verify (P8, via verify_all.py).
- Fields: refs (the PHY, the connector), net, pins (the PHY pins that are crossed), msg (which net goes
  to which pin).
- Read from the netlist beside the board, through 0 R, ferrites, series resistors and known chokes. The
  PHY pin's line comes from its name, or from `dp_pin`/`dm_pin` in its row of reference/usb_phys.yaml.

## Is it real?
Open the PHY's datasheet at its pin table and read the two pins in the message. If they agree with the
message, it is real. If the datasheet has them the other way, the symbol's pin names or the row in
usb_phys.yaml are wrong: fix that, with the datasheet's section.

## Fix ladder (cheapest first)
1. Swap the two nets in the schematic at the end where they cross: the PHY's pins, a series pair's far
   side, or a choke's two windings.
2. Update the board from the schematic, then re-route the crossed stretch as a pair. If the pair now has
   to cross on the board, turn the series parts or the choke round, or use the other row of a USB-C
   receptacle's pins, before adding vias.
3. On a part with a `pair_swap` (Microchip's USB251xB hubs), the swap may be kept for a cleaner route.
   Then the setting must be loaded before the hub attaches: say in the waiver what loads it.

## Do not
- Do not rename the nets to match: the copper stays crossed.
- Do not swap D+ and D- in the footprint or the symbol to quiet it, which breaks the next board.
- Do not count on firmware to fix it: most PHYs have no such setting.

## Verify
```
bin/pcb-flow check_usb_phy --pcb <ws>/kicad/<board>.kicad_pcb --netlist <ws>/kicad/<board>.net
```
