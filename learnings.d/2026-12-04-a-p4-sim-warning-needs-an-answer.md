## 2026-12-04 [sim][P4][waivers][full-run] A P4 sim warning needs an answer, and an aligned bound, before P5
Found checking D6 (#1696) usbc_ldo against main, branch a972f/design-speed, 2026-12-04.
D6 picked a +-3% LDO (LDL1117S33R). Its ldo_startup_step bench read 3.198 V
at the worst-case corner against a 3.2 V warning floor, and the run went on
to P5 with that warning live in reports/sim.json. The run did answer it, in a
state.py decision, in reports/erc-waivers.md and as an H2 accept item, by
loosening the requirement to the part's datasheet window (3.186-3.414 V).
But it left the bench bound and the requirement text at 3.2 V "to align at
P8", so every later reader of sim.json saw an open violation. Main picked a
tighter LDO and had no warning to answer. Neither flow asked for an answer:
the sim gate fails on errors only, and the P4 recipe sent only the
schematic reviewer's warnings to erc-waivers.md.

The fix (reference/recipes/full-run.md, P4): each warning on sim-analyst's
GATE line is fixed, or waived in reports/erc-waivers.md with a reason AND its
bench bound and requirement aligned to the waiver, so no open sim warning
reaches P5. A waiver that loosens a requirement is a requirement change, and
it lands at once, not at P8.

Where else it applies: a warning-severity bound is still a promise someone
wrote down. When the gate does not fail on it, the recipe has to say who
answers it and when.

Triage: now L1 | target L1 | owner reference/recipes/full-run.md | status done | note P4 bullet; tests/test_sim_due.py::test_full_run_answers_every_p4_sim_warning_before_p5
