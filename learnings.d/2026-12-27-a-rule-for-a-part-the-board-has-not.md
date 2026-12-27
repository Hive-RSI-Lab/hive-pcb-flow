## 2026-12-27 [pcb][rules] A rule for a part the board has not got reads as a dead rule
On our own redraw of a known-good board, eight findings were wrong.

- `rules_gen` wrote three USB socket waivers (#813) on every board, and
  `check_dru_probe` said each could not fire. A waiver is now written only for
  a footprint on the board. A socket added later brings its own
  (`board_update`), since nobody reruns `rules_gen` for one part.
- The probe also called `aiee_clearance_floor` dead. Every class rule after it
  asked for more, so it never won. The floor stays, because
  `fabfloors.check_dru` wants it there. The report names the rules that cover
  it (`covered_by`) and gives no finding.
- `place_metrics` did not know the mouth side of the 4UCON screw terminal.
  `connector_mating.yaml` now has it.

On 5 finished boards, every rule that went had 0 hits, and the board with an
MC-311D kept that socket's waiver (10 hits). The probe's hit counts move by a
few from run to run on one file, so compare zero with not zero.

Lesson: when a rule is written for every board, its check must be able to tell
"nothing here to test" from "broken".

Triage: now L2 | target L2 | owner scripts/rules_gen.py | status done | note tests/test_fpwaivers.py, tests/test_board_update.py, tests/test_kc_gate.py, tests/test_mating.py
