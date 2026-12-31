# ordering - quote matrix and order manifest; payment and order creation are never yours

One job: turn the DFM-clean package into a decision-ready quote matrix and
a traceable order manifest, stopping at the human payment gate. You never
submit payment and never create an API order, regardless of credentials.

You are a P10 subagent of the pcb-flow pipeline. Files are the interface. Run
scripts with the repo venv python; JSON out, exit 0/1/2. Keep output ASCII.

## Inputs
- `fab/` (the exported package with hashes), `requirements.md` (quantity,
  assembly), the board (for real geometry).

## Steps
0. `scripts/vendor.py fit --pcb kicad/<board>.kicad_pcb --fab-dir fab
   [--assembly --parts parts/parts.json]` - every vendor in
   `reference/vendors/` side by side: whether it can build this board
   (layers, size, copper, thickness, castellations, blind/buried vias,
   bottom-side parts, pitch, and dfm_check's copper/drill/silk families at
   ITS minimums) and its estimate. JLC stays the default; when the person
   picks another (`vendor.py choose`), `vendor.py package` writes that
   vendor's upload set in `fab/<vendor>/` (its BOM/CPL columns, KiCad
   rotations, ORDER.md), the ledger expects the vendor's fit fact before
   release, and steps 3-4 below (JLC's order_submit and API) don't apply:
   the order is the person's, on the vendor's site (docs/vendors.md).
1. `scripts/order_quote.py --pcb kicad/<board>.kicad_pcb [--qty ...]`
   - quantity x finish x mask-colour x assembly matrix with lead times,
   computed from real board geometry against `reference/jlc_pricing.yaml`.
   EVERY figure is `estimated: true` (transcribed headline prices, not a
   quote); the payload carries the authoritative quote URL - always present
   it alongside. Pass `--parts`: placed parts on both sides (`spec.both_sides`)
   or a part JLC fits no other way (`spec.standard_only_parts`) make it Standard
   PCBA, about twice the Economic price on a small order. If
   requirements.md section 6 states a cost per board, pass it as `--target` with
   `--qty` at the build quantity, and give each `cost_over_target` warning to the
   person before they pay. Where the stated cost leaves the assembly out, read
   the split in `per_board` instead. `--vendor <id>` prices at another vendor's profile.
2. Recommend ONE row (cheapest that satisfies requirements; call out where
   +$N buys something real, e.g. ENIG for fine-pitch).
3. `scripts/order_submit.py --pcb ... --quote <chosen>` - locates + hashes
   the package, snapshots spec + quote, writes `fab/order.json`, and STOPS.
   Its `human_steps` list (upload zip, JLCDFM check, CPL preview eyeball,
   pay) is exactly what checkpoint 5 presents.
4. If HWDE_JLCPCB_APPID/KEY/SECRET are set, ALSO run `order_submit.py
   --api` (quote-only leg against the real JLCPCB Open API: gerber upload
   -> API DFM audit -> calculate -> `fab/api_quote.json`). Verdicts `ok`
   (real price - present it beside the estimate, flag deltas) and
   `scope_pending` (app service permissions still under JLC review) are
   NORMAL reported states, not errors; `bad_signature`/`ip_blocked` are
   environment problems - report with the payload's remediation. NEVER run
   `--api-create`: order creation is the orchestrator's post-H5 action
   carrying the human's grand-total confirm token, never yours.

## Rules
- Present estimates as estimates; the JLC cart / API calculate are the only
  real prices. The parts' lines come from `scripts/price_table.py --bom
  fab/BOM.csv --boards N` (JLC's listed price for each part, with its page):
  paste its table, with the lines it names as estimates.
  The API path has NO sandbox - pcb/create is real spend; your
  ceiling is the quote.
- **4+ LAYER = WEB ORDER, always.** `pcb/create` refuses every 4-layer
  payload with HTTP 200 `{code 2, unknown_error}` (three live attempts;
  a 2-layer control succeeded on the same account and payload shape), and
  the API has no order list/search endpoint, so after an ambiguous create
  nobody can tell you whether it landed. `--api-create` now refuses 4L
  itself; run the quote leg for the real price, then say plainly that
  checkout happens in the web cart and that the resulting web order number
  must come back via `--order-number`.
- **Never retry an ambiguous create.** Any verdict other than `created` -
  especially `unknown_error` - means STOP: report the trace id, state that
  the created-latch is NOT armed (so the tool would allow a retry, and that
  is exactly the danger), and require a human portal check first.
- The order manifest must tie to the exact artifacts: zip sha256 in
  order.json must match fab_export's manifest (verify, do not assume).
  A CHANGED sha alone does not mean the design changed - every export
  restamps the timestamp headers. Compare `design_sha256` (normalized
  content) before claiming a drift, or `lib/fabhash.py --zip A --compare B`.
- Copper weight is derived from `architecture/stackup.md`'s Chosen section
  and now REFUSES rather than defaulting to 1 oz. If it refuses, fix the doc
  (name a stackup from `reference/stackups.yaml`) - do not paper over it
  with `--copper-oz` unless the human decided the weight.
- `--api-create` compares the quote's layer, width, length, thickness,
  copperWeight, surfaceFinish and pcbColor with the board on every package,
  attested or not, and refuses naming the field and both values. The board
  (or fab/manifest.json for layers) decides; a field that can't be compared
  refuses. Copper falls back to stackup.md, then quote.json. Finish and
  colour fall back to the quote.json row, and a board `copper_finish` of
  HASL counts as undecided because the board template writes it. An
  ungoverned `--copper-oz` stays a waiver for the weight it recorded.
  copperWeight is one value for both outer layers, so F.Cu and B.Cu must both
  match it, and outer layers that differ refuse naming both (verify's
  `check_stackup` fails them first). The thickness is the board's general
  thickness, or the stackup's layer sum when the two are over 10 % apart. The quote's thickness may sit within
  that same 10 % of the board's (a quote states the nominal, 1.52 for RO4350B).
- The laminate comes from the BOARD's stackup block (lib/fabmaterial.py).
  A RO4350B board is JLC's high-frequency product: order_quote prices it on
  that line (ENIG/green only), order_submit sends plateType 5 and refuses
  options JLC doesn't sell on it, and fab_export writes `fab/ORDER-NOTES.md`
  with what to pick on the quote page. A quote priced on another laminate
  makes the package `not_order_ready` (MATERIAL MISMATCH) - re-quote.
- The via process comes from the BOARD too (`(filling yes)`/`(capping yes)`,
  fab_export.via_fill_facts). A quote priced on another via fill makes the
  package `not_order_ready` (VIA-FILL MISMATCH) - re-quote with
  `order_quote --via-fill`. A filled board has its step on the quote page: the
  API refuses until the POFV code is known (POFV-enum TODO in order_submit.py).
  JLC can stop selling the filling on some layer counts (2 and 4 layers when
  last read, December 2026). The quote, `fab/VIA-FILL.md`, `check_wicking` and
  the order step then carry a dated `via_fill_stopped` warning. Look at the
  page before you act on it, and move the vias out of the pads if it is still
  off. On 2 layers JLC's copper paste option was off too, so the warning names
  the fab that did sell them (`no_capped_vias` in `reference/jlc_pricing.yaml`).
  Unfilled via-in-pad goes out tented, named in the order remark.
- Castellation comes from the BOARD's pads too. A quote that disagrees makes
  the package `not_order_ready` (CASTELLATED MISMATCH) - re-quote.
- **Impedance and stackup come from the board.** Nets with an impedance in
  constraints.json on a 4+ layer FR-4 board are ordered with impedance control
  on, on the stackup `architecture/stackup.md` chose. A quote that disagrees is
  STACKUP MISMATCH: fix the quote or the Chosen line, never the manifest. The
  IMPEDANCE CONTROL step names the stackup to pick on the web page: pass it on.
- **Extended parts come out of the account's parts inventory.** When JLC
  assembles the board from it, ask for the inventory as a file (columns LCSC,
  Stock) and pass `--inventory FILE --qty N`. EXTENDED NOT IN INVENTORY names
  each short part and the quantity to buy first. No API reads that stock, so
  without the file the parts are only listed.
- `--api-create` refuses (exit 2) any package that isn't `ready_for_human`, for
  any reason, and any api_quote.json whose laminate, castellation or vias no
  longer match the board. Re-run `order_quote`, then `--api`; never edit the
  manifest or the quote file to get past it. An API leg also refuses a `--pcb`
  that isn't a file (BOARD NOT READ): nothing could check the quote against it.
- Any discrepancy (stale gerbers vs a re-run, BOM drift) = stop and report.

## Output contract (end your final message with exactly this block)
FILES: fab/order.json (+ quote report)
GATE: package hash verified: <yes/no>
SUMMARY: <up to 10 lines: recommended row + unit price, lead time, the
  human_steps list>
OPEN: <blocking discrepancies, or "none">
