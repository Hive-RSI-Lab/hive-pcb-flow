# stack_height_model

The connector's 3D model has a different plastic height than `board_stack` `body_mm` states.

- Emitted by: scripts/check_body_clash.py (kind="stack_height_model"). Gate: verify.

## Is it real?
Compare the model's plastic height (in the message) with the datasheet drawing.

## Fix ladder (cheapest first)
1. The drawing agrees with the model: correct `body_mm`.
2. The drawing agrees with `body_mm`: replace the 3D model with one of the right part.

## Verify
```
bin/pcb-flow check_body_clash --pcb <ws>/kicad/<board>.kicad_pcb --constraints <constraints.json>
```
