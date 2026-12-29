## 2026-12-29 [schematic][erc] The power flags box named its wires with plain labels, and newer KiCad fails that
flex-link's ERC gate passed on 10.0.6 and failed after the pin moved to 10.0.9, with three
`same_local_global_label` warnings and no change to the board. schem_draw wrote them. A cover
page has no part on VBUS, GND or +3V3, and KiCad calls a power symbol unconnected until its
wire has a name, so the box put a plain label with the symbol's own name on the wire.

Taking the label off gives `pin_not_connected` errors on both versions. A global label with
that name passes on both, because a power symbol is a global name already, and the netlist is
the same. The box now ends the wire in that tag. Twenty boards in the board repo have a plain
label named like a power symbol; most came from this box. Draw a board again to clear them.

Triage: now L2 | target L2 | owner scripts/schem_draw.py | status done | note tests/test_schem_draw.py (the flags box writes no plain label, still so after redrawing)
