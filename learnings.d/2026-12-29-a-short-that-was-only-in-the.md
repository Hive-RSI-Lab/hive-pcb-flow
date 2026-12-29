## 2026-12-29 [em][sim_solve] A short that was only in the simulated copy of the board

A lane was cut out of a board for a solve, and short feed strips were drawn from its pads to the region's edge. One strip
ran over a ground via that sits just past the pad on the real board. In the model that line was grounded at one end. The
solve finished and showed strong mode conversion, so the layout got the blame, and a round of solves was lost. DRC on the
real board has nothing to say about it, and nobody runs DRC on a cut-out.

`sim_solve board` now stops before it meshes when a port's net touches another net's copper or a via barrel, on any layer.
It names both nets, the layer and the place. For a join that is meant (a fitted 0 ohm link, a strap to ground), pass
`--join NETA,NETB`; what touches the joined net is then checked too. Copper with no net isn't judged.

`--deck-only` also says now that it ran no mesh-convergence check. Solve a second `--refine` before you trust a deck's numbers.

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emboard.py; a gap between two nets that is too small but not closed is not caught
