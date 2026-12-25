# stack_height_unsourced

A `mechanical.board_stack` entry gives a mated height with no `source`.

- Emitted by: scripts/check_body_clash.py (kind="stack_height_unsourced"). Gate: verify.

## Is it real?
Yes if `source` is missing or empty. The height may still be right, but nobody can check it.

## Fix ladder (cheapest first)
1. Find the mated height in the connector maker's datasheet and give the page in `source`.
2. If no datasheet states it, measure a mated pair and write what was measured in `source`.
3. If the figure was wrong, correct `mated_height_mm` too.

## Verify
```
bin/pcb-flow check_body_clash --pcb <ws>/kicad/<board>.kicad_pcb --constraints <constraints.json>
```
