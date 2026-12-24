# order - quote, approve, and place the fab order

Real money, no sandbox. Every safety property here exists because the failure is
expensive and silent: a board fabbed from a design that is not the one that
passed the gates.

## Preconditions are the point

The router blocks this recipe unless `dfm` is passed AND hash-fresh AND
unmarked, no issues are open, and the person has seen this routing
(H4, `picture_stop.py --checkpoint 4`; playbook, "Picture stops"). "Passed" alone is not enough: a gate result
recorded before the last edit is provenance, not verification. If `state.py
resume` reports `gates_stale` or `gates_freshness_unknown`, re-run those gates
first - that is the whole reason freshness exists.

Phase is workflow position, never a release certificate (codex C1). `state.py
resume` also reports `release_disposition` - the DERIVED disposition (draft,
engineering-validated, release-candidate, order-ready, ordered, built,
bring-up-passed, derated, rework-required, blocked). Only a valid release
attestation confers order-ready, and ordering consumes ONLY that attestation.

## The sequence

1. `report_gen.py` - the design doc is what the human approves against.
   Then `check_requirements.py --workspace <ws>` again: with a placed board it
   warns where the doc or the brief puts a part on the wrong side
   (`doc_part_side_drift`). Fix the sentence, or the board, before H4. It also
   warns on a number no calculation holds (`req_untraced`), an outline fact two
   documents state differently (`req_fact_drift`), a named function with no
   part (`req_block_missing`) and air the ratings were not judged at
   (`req_environment_unstated`): settle each, or say in the doc why it stands.
2. `order_quote.py` - the quote matrix. `estimated: true` on every figure:
   transcribed headline prices, no panelization, no promotions. The JLC cart is
   the only real quote.
3. `attest.py build --workspace <ws>` - the release attestation (U5). It
   refuses with the FULL problem list unless: every applicable pipeline gate
   (erc, place, drc_routed, verify, dfm, plus sim when kicad/sims exists) is
   recorded pass AND hash-fresh; no open issues; H4 not rejected (the order itself, not the attestation,
   waits for H4's answer);
   strict `verify_release`/`dfm_release` reports (verify_all --strict /
   dfm_check --strict, saved to reports/verify_release.json and
   reports/dfm_release.json) are stamped, current against the pcb, and pass
   under DURABLE waivers (each waiver binds artifact hash + checker version +
   expiry, and matches a finding in the report), and the `verify_release` gate
   also needs a written `bringup/plan.md` (reference/recipes/bring-up.md); the fab package (zip, BOM, CPL, BOM-full) is present; and the
   copper weight derives from architecture/stackup.md; and every fact in the
   board's ledger (`ledger.json`: stock, part match and lifecycle per BOM
   code, rating, pinout and footprint per part) reads verified now - run
   `stock_check.py --workspace <ws>` first (stock is good for 72 h) and
   `ledger.py report --workspace <ws>` for the gaps. Fix what it lists -
   never route around it. The attestation is immutable and self-sealed; ANY
   bound-input change invalidates it (`attest.py verify` re-checks, and
   reads the ledger fresh: stock gone stale takes order-ready away until
   `stock_check.py` asks again). A refusal carries `cause`: whether the
   board's files changed (named by path), the checker did, or both, and what
   the record can't speak for. It is there to read, not a way past the
   refusal: either way the board is released again. A build whose attestation still verifies
   answers `action: unchanged` and keeps the old file, so its `git_head` is
   the commit it was first built on; the result gives that and `head` (the
   commit now) and a `note` when they differ. When the release must name its
   own commit, rebuild with `--force`; note that a squash merge leaves the
   attested commit off main.
4. `order_submit.py` - assembles the manifest, the fab package paths, and the
   `human_steps` list. If the person hasn't answered H4 for this board as it is
   now, the status is `not_order_ready` and the first step says `LAYOUT NOT
   SEEN`; an answer recorded after attesting means attesting again. A governed workspace (state.json present) whose
   attestation is missing/invalid gets `not_order_ready` and the API legs
   refuse before any network call; `--api-create` refuses anything but
   `ready_for_human`, whatever the reason. With `HWDE_JLCPCB_*` credentials, `--api`
   adds upload + the API's own DFM audit + a real `calculate` (a
   `scope_pending` response is normal) - at the ATTESTED manufacturing
   options. A `--copper-oz` that contradicts the attested value REFUSES
   instead of waiving: that override is exactly how pd-trigger shipped 1 oz
   copper under a 2 oz design basis.
5. **H5, always blocking.** Present: the quote row, the API audit findings beside
   the estimate, `order.json`, and the human steps (upload the zip, JLCDFM second
   opinion, eyeball the CPL polarity preview for polarized parts, pay).

## Creation

Only AFTER approval, and only the ORCHESTRATOR - never an agent:

    order_submit.py --api-create --confirm "<board> <N>pcs <grand total>"

The confirm string must carry the grand total INCLUDING freight exactly as
`api_quote.json` records it. One latched order per workspace, bound to the
normalized design hash AND to the attestation: the on-disk package must be the
attested design, and the quoted copper weight must equal the attested one.
A changed design refuses rather than ordering the wrong board. Payment itself
is never automated.

Four-layer boards are the WEB path: JLC's Open API refuses them (unclassified
code 2 on `pcb/create` while `calculate` accepts them), so `--api-create` guards
on layer count and tells you to order in the browser. Record the resulting
web order number in `fab/order.json` by hand - nothing else will.

## Assembly

There is no PCBA API. BOM/CPL ordering is the JLC web flow, end of story.

## Do not

- Do not re-export the fab package between approval and creation. The latch
  binds to the design hash of what was approved.
- Do not skip the CPL polarity preview because dfm passed. They are different
  checks: ours reads pad geometry, theirs renders what the machine will place.
