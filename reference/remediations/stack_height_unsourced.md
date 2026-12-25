# stack_height_unsourced

A `mechanical.board_stack` entry gives a mated height with no `source`.

- Emitted by: scripts/check_body_clash.py (kind="stack_height_unsourced"). Gate: verify.

## Is it real?
Read both connectors' datasheets for the seated height, or measure a mated pair. The other board is
only judged when its own constraints carry the entry.

## Fix ladder (cheapest first)
1. A wrong figure in `mechanical.board_stack`: correct it and say where it came from.
2. Spacers of the right length.
3. A connector pair with a height that matches the spacers.

## Verify
```
bin/pcb-flow check_body_clash --pcb <ws>/kicad/<board>.kicad_pcb --constraints <constraints.json>
```
