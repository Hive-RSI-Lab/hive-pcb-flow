## 2026-12-26 [pcb][waivers][board_update] A waiver pinned to a point died when the copper beside it moved

Finishing a two-layer mains controller left 14 notes (#1772). Eight are fixed
on main already. What was still missing:

- check_current reports a pour neck at a sample point, and the point moves with
  the copper around it. A signed waiver with `pos` went unmatched and the same
  neck failed again. The finding now names its `split`, the parts on each side,
  and a waiver can carry `split`, `neck_mm` and `current_a` in place of `pos`.
  It stops matching when the neck gets narrower or has to carry more.
- board_update wrote the netlist's `unconnected-(...)` names on a hierarchical
  board, where parity refuses them. It now does what the board's other open
  pads do, and goes by the sheet count when there are none.
- The dfm gates read no waiver file unless one was passed. They now read
  `reports/dfm-waivers.json`, and its hash is part of their freshness. attest
  still counts no dfm waiver (#625), and dfm_release says so.
- A pcbnew script that changed Edge.Cuts and pads in one run segfaulted on KiCad
  10.0.6. Do the two in separate runs.

Lesson: tie a waiver to what the finding is about (the parts, the net, the size
that was accepted), never to where the checker happened to sample it.

Triage: now L2 | target L2 | owner scripts/gate.py | status done | note tests/test_gate_record.py, tests/test_t2_current.py, tests/test_board_update.py, tests/test_waiver_bind.py
