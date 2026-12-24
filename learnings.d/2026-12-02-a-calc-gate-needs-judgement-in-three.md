## 2026-12-02 [eng][calcs][check_calcs] A calc gate needs judgement in three places: which parts need a calc, how close a pick may sit, and when to override
Found while building the design ledger and its gate (eng/, scripts/check_calcs.py, D3), 2026-12-02.
Rerunning a calc is mechanical; deciding what the rerun must agree with is
not. Three calls needed judgement and are now written down where the gate
can apply them:

1. Which parts need a calc. Every fitted R, L, F, FB and C that is not 0R
   needs one, except supply caps of 1 uF or less (a cap from ground to a
   rail or a power pin, not a SENSE/ADC/FB/DIV/MON net, or one
   kicad/decoupling.json lists). Decoupling is sized by rule; demanding a
   ledger entry for each 100 nF only buries the entries that matter. Bulk
   caps above 1 uF are sized by ripple, hold-up or loop and need a calc or
   a fixed entry with its why: exempting every cap on a rail would let a
   22 uF output cap pass with no calc. An entry may still set a supply cap,
   and then it is checked.
2. How close a picked value may sit to the calc. A calc returns an exact
   value (R6 = 3.26 k); the schematic carries an E-series pick (3.24 k). A
   `sets` target with `from: <result>` and `tol:` checks the pick against
   the calc's own result within the series step; a bare value is checked as
   drift only. Without the tolerance the gate either flags every E96 pick or
   passes any value at all.
3. When the model's judgement wins. Calcs feed the decision, they do not
   make it: an entry may break a limit with `decision: override` and a
   written reason, and the gate reports it as info, not an error. An
   override with no reason is an error, so the judgement is always on file.

Where else it applies: any ledger that ties chosen numbers to the calcs that
back them - mechanical dimensions (a bolt preload, a cantilever depth: see
eng/calcs/mech.py), RTL parameters (a FIFO depth from a rate mismatch, a
clock divider), firmware timing constants. The three questions are the same
in each: which values are free, how far a standard pick may stray, and how
an override is recorded.

What was missing: a list, per part class, of which values are "by rule" and
which need a calc; check_calcs hard-codes the supply-cap exemption today. A
second board domain (mechanical) will need its own rule list, and the
ledger has no field for it yet.

Triage: now L2 | target L2 | owner scripts/check_calcs.py | status done | note the exemption rule and the sets tolerance are coded and tested (tests/test_check_calcs.py, eng/tests); the per-domain "by rule" list is the open follow-up
