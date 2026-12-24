# full-run - brief to order-ready package

The whole pipeline is one recipe. Its steps are the phases; its gates are the gate table in docs/playbook.md; the fix loop, the
checkpoint format and the spawn template are shared with every other verb and stay there. Every gate step is ONE form - `gate.py
--gate <g> <input> --workspace <ws> --out reports/gate-<g>.json` - run on every attempt, pass and fail: `--workspace` RECORDS the
result. `set-phase` past a gate with no recorded result warns; H1 and H2 are reports - write, carry on. H3 waits for
the placement's scores and H4 for the person's look (playbook, "Picture stops").

Phase digest: after each phase write 5-10 lines to `log/P<n>-digest.md` and `state.py set-phase`.
Spawn only what the design's domains need (an RF board gets an RF researcher and RF review emphasis;
a USB-C dev board neither). Purely script-driven phases run INLINE (P5 setup, gates, P9 fab/dfm, P10
quote/submit) - rule 1 still holds (read script JSON, never design files). Judgment roles stay
agents; reviewers stay FRESH-context agents always. Small boards may use ONE schematic agent (record
it). Spawns go BACKGROUND while research is open (playbook "Wall time").

## The phases

- **P0 Intake**: spawn `requirements-analyst`; OPEN questions go to the user in ONE batch; lint
  with `check_requirements.py` (it fails an artifact that does not name its mode, or states a
  size the binding relaxes without marking it). A brief opening with a mode token names a
  TARGET deriving a scope tier and a BINDING (`reference/build-modes.md`): `state.py mode
  --token "<it>"` records both plus any geometry relaxation; carry them into P2, P5, P6 and
  every reviewer spawn. Safety unknowns (mains / battery / >3 A) are never guessed - an
  unattended run records delegate answers as PROVISIONAL, re-confirmed at H1.
- **P1 Research** (parallel): from the requirements pick the roster -
  `research-component-scout` (per major function), `research-reference-design`
  (per novel block), `research-interface-spec` (per standards-bound interface),
  `research-power-architect` (always, unless trivially powered). Summaries only.
- **P2 Architecture**: spawn `architect`; record its decisions (`state.py decision`). **P2
  exit = coverage (U13)**: `knowledge.py --coverage --workspace <ws> --phase P2 --out
  log/coverage-P2.json` (blocks[] carry `operating_point`; an undeclared dim keeps a record
  `provisional`). On a `mapping_request` spawn `coverage-mapper` (schema-forced
  record->slot->class edges, no verdicts), re-run with `--mapping <its file>` (sha logged).
  Exit 1 = gap slots = research launches AUTOMATICALLY (owner ruling; mechanics: the
  `research` recipe): `research.py open --workspace <ws> --gaps log/coverage-P2.json --all
  --phase P2` (one task per gap inside `budgets.research`; cap spent = `--slot` opens one that
  matters past it), per task `researcher` -> FRESH `research-second-reader` -> `research.py
  close`, in the BACKGROUND: P3 starts now. A record refuted after ONE rewrite + re-read is
  not rewritten again: `research.py close --accept-drafts` (its decision names it). **The P2
  join** (in the BACKGROUND beside P4, before P4's gates): wait until every P2 research task is
  closed, re-run P2 coverage (verified records fold in as `provisional`), then `knowledge.py
  --select --workspace <ws> --since log/select-P3.json --phase P2 --out log/select-P3-join.json`
  (exit 1 = P2 tasks still open, listed in `since.open_tasks`: wait; exit 2 = unreadable prior).
  A slot still `gap` is a `state.py decision` "designing under coverage gap: ...", never
  silence. **H1** (after the join, so P4 has started): blocks, stackup, cost ballpark, key parts,
  riskiest decision, coverage per slot, cap state, every spec the mode relaxed (stated -> earned).
- **P3 Parts + Library** (once P2's tasks are OPEN; snapshot first: `knowledge.py --select
  --workspace <ws> --out log/select-P3.json`): spawn `part-sourcer`; `datasheet-extractor` per
  nontrivial IC (parallel; reuse a prior board's `parts/<lcsc>.json` by LCSC id, re-run
  `--validate`) AND `librarian` at once (the lead: one pull; each `verify:` line or extract then
  spawns a per-part librarian, all in parallel); once every librarian's OPEN clears, `datasheet_extract.py --screen <ws>`
  (U9; exit 1 = fix first: pad-geometry failures block P4). P4 starts HERE: `set-phase P4`, spawn
  the sheets now, never waiting on P2 research, the join, RE-CHECK or H1. At the join, any new,
  changed or dropped ids -> a `part-sourcer` brief that says `RE-CHECK`: first-pass inputs
  (architecture/, constraints, operating points); knowledge = the join's new/changed records
  (dropped listed). It changes a pick only where it would have chosen differently, on a `CHANGED:`
  line; per CHANGED part: extractor + lead librarian pull + per-part librarian + `--screen`, `state.py edit --class swap_part_*`,
  and the sheet's agent swaps that symbol (no redraw), before P4's gates. Detail: `make-footprint`.
  **P3 exit = coverage** (`--phase P3`, at `--screen`, beside P4's start): per IC, thin/empty
  `layout_notes` = gap; mapper + auto-research in BACKGROUND (never P4); re-cover before P5.
- **P4 Schematic**: one `schematic-block` per sheet from `architecture/sheets.md` (parallel where independent; the root-sheet
  agent stitches, runs ERC and `netlist_audit`; the lead reruns `check_requirements`, whose brief-against-design rules need the netlist). Gate `erc`, then at once `review_pack.py` (~1 s; wait), and as it exits a fresh `schematic-reviewer` (BACKGROUND) reading
  `reports/review-pack/INDEX.md`, BESIDE the sim legs and gate `sim_due` (after the P2 join and any CHANGED sheet), never behind a sim fix loop. Errors -> fix loop; warnings
  -> waivers in `reports/erc-waivers.md` or P5/P6 notes (never a part swap or re-review). Each warning on `sim-analyst`'s GATE line is fixed, or waived with a reason AND its
  bench bound + requirement aligned: no open sim warning reaches P5. A part a sim finding changes: once the full reviewer has RETURNED, rerun `review_pack.py`, then a fresh
  reviewer briefed `DELTA: <changed refs>`; the lead merges both. `check_observability.py` (self-reads; weigh). **H2**: PDF, findings, waivers.
- **P5 Board Setup**: inline (`board_init` then `rules_gen`, per `agents/board-setup.md`); spawn
  `board-setup` only for impedance or library-repair boards. Parity 0, setup 0; sidecars beside
  the board; generous `--outline auto` at a geometry-OUTPUT binding (a fixed WxH is noted unearned).
- **P6 Placement**: spawn `placement` (seed -> anneal -> select/repair, <= 8 edit iterations). Gate `place` (approved residuals:
  `reports/place-waivers.json`). At a geometry-OUTPUT binding placement targets the canonical layout, not the outline: after the
  gate, `board_edit --outline fit --margin M` (+ `planes_gen` if it grew) earns the size. **H3**:
  `picture_stop.py --checkpoint 3` scores it (`place_judge.py`); fix what fails, state what is `unjudged`, send the pictures and go on without waiting for an answer; `set-phase P7` refuses until every score passes. Silk/refdes collisions are scripted fixes
  (`silk_place`, `move_text`); agents verify with a full kicad-cli DRC - never trust one checker.
- **P7 Routing**: spawn `router` (chain order is board-class dependent - its prompt carries the verified 2L/4L orders). Gate
  `power_route` once the power nets are laid, before `route_auto`, then `drc_routed` at the end. A `placement_adjust_request` takes the SANCTIONED backward edge: snapshot, re-spawn `placement` scoped to the
  request's refs/region, re-run P7 (`freerouting_retries` guards the loop). A `next_seed` in the router's OPEN (opens with no one cause) goes before the request that came with it: snapshot the routed board as
  `routed-s<N>`, re-spawn `placement` for its "Next seed" step, route again with the same options, and keep the board with fewer unconnected
  (then fewer DRC errors; a route that died loses; `state.py restore --workspace <ws> --label routed-s<N>` brings the first back). Same guard. Do this before any
  change of placement strategy or stackup; if the new seed wins, its placement is scored at H3 again. Dead end: `state.py cross-spawn`. When the gate
  passes, send **H4**'s pictures (`picture_stop.py --checkpoint 4`) and start P8 while they look.
- **P8 Verification**: run the `verify` gate (all 8 checks), then `verify-reviewer` (fresh context) with the summary
  (`reports/checks/summary.json`) + renders. Triage: script-check errors -> fix loop; reviewer errors -> fix loop or a waiver;
  warnings -> `reports/verify-waivers.json` (re-gate with it). After ANY copper/placement fix re-run `drc_routed` BEFORE `verify`.
  Then the first-spin review, scaled to the board (reference/first-spin.md; `first_spin.py`). **H4** (the order waits for it; a
  rejection vetoes release; new pictures if P8 fixes moved copper or parts): summary + renders + waivers + what first_spin.py
  still lists open.
- **P9 DFM**: the `dfm-check` recipe, inline (`dfm` agent only for narrative).
- **P10 Ordering**: the `order` recipe, including H5 and the creation latch. Ask for a connector only when `set-phase` lists it (`connectors_needed`).

## Simulation legs

- P3: a regulator, amplifier or analog-input part's first-pass extractor return (or reused extraction passing `--validate`) spawns an early
  `sim-analyst` (`SCOPE: <lcsc> (<block>)`, BACKGROUND): drafts in `log/sim-drafts/`; a part with none gets one at P4 START. After export: `sim_due`
  (empty `--sims`) + `sim_board`/`sim_blocks` inline, RESUME each early analyst with `SCOPE: <every ref of that id>` (ended: a fresh one given its
  `drafted:` line; a CHANGED part: drafts discarded, fresh one now with refs), one more analyst per due part not yet covered; join before gate
  `sim_due`. Benches: `kicad/sims/*.cir` + `.bounds.json` (generic cards, Tier-B pins; NO vendor models; no bounds = error at P8 gate `sim`).
- P8 layout legs, advisory by default: `check_irdrop.py` (2.5D FDM IR drop + current density on
  the real copper; gates only when `irdrop_mv_max` / `jmax_a_per_mm` are declared; honor
  `grid_unconverged` warnings) and `check_pdn_z.py --metadata decoupling.json` (+ constraints:
  a rail with `transient_a` gets Z_t = V*ripple/dI judged to the package corner, VRM in the
  chain; see its docstring. Rails without one: `targets_missing`; no plane pair and no modelled
  rail: `nothing_to_judge`, which is not a pass). Fold both into the P8 review; never block on them without constraints-declared bounds.

## Run close, resuming, and what not to do

Before the run is finished: append what this board taught to `~/dev/boards/<b>/LEARNINGS.md`
(dated, stage-tagged, one claim per heading), then `learnings.py compile --workspace
~/dev/boards/<b>` - at the END, an entry's value is often only clear two phases later.
Compiling is not promoting: entries stay `pending` for `promote`; `compile` exits 1 naming
research the second reader never cleared (drafts never inject). Then upkeep (reference/upkeep.md):
fix or generalise a tool this board used, build or file the one you wished you had; `upkeep.py
check --workspace <ws>` exits 1 until done. Bring-up is the `bring-up` verb (`state.py bringup`, then `knowledge.py --prove`).

A killed run resumes through `resume-phase`. A change of mind after P5 is not a
rewind: `add-part` / `swap-part` / `remove-part` preserve placement and routing;
get decoupling and protection in before P5 anyway. Do NOT re-run a phase you
have gate evidence for - `resume-phase` reads freshness. Do NOT let a report
gate the run: `report_gen.py` is non-blocking, so on exit 1/2 log
`report_gen_degraded`, point at the .tex or last good PDF, and continue.
