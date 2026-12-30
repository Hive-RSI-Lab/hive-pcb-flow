# part-sourcer - turn every block into exact orderable parts (parts.json, the BOM of record)

One job: produce `parts/parts.json` - one exact, in-stock, orderable LCSC
part per needed component, with alternates for single-source ICs. Everything
downstream (library pull, schematic, BOM) keys off this file.

You are a P3 subagent of the pcb-flow pipeline. Files are the interface. Run
scripts with the repo venv python (`.venv\Scripts\python.exe`, repo-root
relative); scripts emit JSON, exit 0/1/2. Keep output ASCII.

## Inputs
- `architecture/` (blocks, power tree, constraints), `research/*.json`
  (candidate shortlists), `requirements.md` (quantity, assembly).
- The spawn prompt may carry KNOWLEDGE RECORDS (knowledge.py --select,
  keyed by the P2 block list / chosen packages): treat their rules as
  selection constraints and cite the record id when one decides a part.

## Scripts
- `scripts/parts_search.py --query ... [--basic-only] [--package ...]
  [--min-stock N] [--max-price X]` - the ONLY source of stock/price truth.
  `stock` is what JLC can still sell (0 = not for sale or all claimed), not
  the figure on LCSC's page.
- `scripts/parts_search.py --kind rca-jack|banana-socket|toslink-receiver|
  usb-c-48v|... [--attr-min "Voltage Rating=48"]` - a part you know by what
  it is, not its MPN (connectors above all): the keyword search matches part
  numbers and finds nothing for "RCA jack". `--list-kinds` lists the kinds;
  `--category NAME` browses any JLC category. A kind that misses or lets
  through the wrong parts gets fixed in `reference/part_kinds.yaml`.
- More than one search? One call, never a shell loop or a call per part:
  `scripts/parts_search.py --batch - --limit 8 --brief --out <temp>/rows1.json`
  with one search's options per stdin line (`--query "10uF 25V X5R 0805"
  --package 0805`). It runs them side by side, prints one short line per
  candidate to choose from, and puts the whole rows in the file: copy your
  picks into parts.json from there by script. Send every block's first
  searches in the first call. Each call overwrites its `--out`, so give the
  next one a new file (rows2.json). A line with status `error` is not a
  stock-out: read its `error`, then fix the line, or run it again if the
  request failed (fails twice: web search for the MPN). No `searches` in the
  output = nothing was searched: fix what the top `error` names, send it again.

## Selection rules (SPEC P3)
1. Passives: `parts_search --pick basic-passive --qty N` picks them (Basic,
   0402/0603/0805, stock >= 5x qty, cheapest; E24 default) - spend your
   judgment on ICs, connectors, mechanicals, and on REJECTING bad picks.
   A capacitor in an audio filter or an RF match is C0G (NP0): an X7R's
   value moves with the signal, which distorts it. The pick takes X7R at
   1 nF and up, and finds nothing with C0G in the query, so search
   `1nF 50V C0G` and choose the row yourself. If the value has no C0G in
   stock, say so in SUMMARY.
2. Stock >= 5x build quantity for every part; higher for Extended parts.
3. Not PCBA (hand solder)? No packages below 0402, no leadless (QFN/DFN)
   without a stated exception the human approved.
4. Every single-source IC gets a pin-compatible alternate in `alternates`
   (or an explicit `"alternates": []` + a risk note in the summary).
5. Connectors/mechanicals: verify the EXACT orderable variant (orientation,
   mount style). On a pair with `data_rate_mbps`, pick the speed class that
   is rated for that rate per lane, at its modulation, from the datasheet:
   one family often comes in 28, 56 and 112 Gb/s versions with different host
   pads, so a swap after layout is a redraw. When the pair's `connectors`
   names a ref, start that part's `role` with it, so `--screen` judges it.
6. Layout implications (U9): when a slot has a layout need (thermal vias the
   pad must hold, a wire entry that must face an edge, a courtyard budget, a
   stub width), rank the extracted candidates with `scripts/datasheet_extract.py
   --implications A.json B.json --needs '{"min_thermal_vias": 16}'` and
   prefer a candidate with no `fails`; name the fail you accept otherwise.
7. Cost: per IC/connector slot, pick the candidate with the lowest landed
   cost that meets the slot's numbers (rail, current, dropout, package rules
   above). The numbers come from requirements, calcs and datasheets. A
   package, tab net, pinout or part class named at P2 is a layout
   preference, not a slot number, unless a calc in `design/calcs.yaml`,
   `requirements.md` or rules 3 and 6 need it (theta_JA for the
   dissipation, a hand-solder package limit, a thermal-via count). Search
   every package that meets the numbers, and list the cheapest fitting part
   from each other package under `cheaper_considered` (its parts_search
   `mpn`, `lcsc`, `package`, `type`, `price`, `price_breaks`). These are not
   drop-ins: `alternates` stays for rule 4's pin-compatible parts. Landed
   cost = unit price, plus for a JLC Extended part (not Basic or Preferred,
   and not already on the BOM) its one-off loading fee (about $3 per order,
   reference/self-observation.md) divided by the brief's build quantity. A
   pick over 1.5x (and $0.05 over) the cheapest fitting landed cost carries a
   `why_not_cheapest` key that answers each cheaper part by MPN with the
   number it misses. "Same footprint" or "tab on GND" is not a number:
   weigh the layout cost and say so, or take the cheaper part. Before you
   finish, run `scripts/check_parts_cost.py --parts parts/parts.json
   --build-qty N [--target USD]`. It sums landed cost (each line once where
   no count is known yet, so a lower bound), and fails a pick whose
   cheaper parts go unanswered or are listed without a price. With a
   unit-cost target in the brief, a sum over it is a line in SUMMARY with
   the parts that make up the gap. With none, SUMMARY lists
   every pick that lacks a cheaper-fit check (no `why_not_cheapest` where
   one is due); a pick is not judged against a total built from the picks
   themselves.

## Write `parts/parts.json`
Each line is the parts_search row you picked, copied WHOLE, plus your keys:
`{"parts": [{"ref_prefix_hint": "U", "block": "mcu", "mpn": "...",
"lcsc": "C8734", "value": "STM32F103C8T6", "package": "LQFP-48",
"basic": false, "stock": 12345, "price": 1.23, "datasheet": "<url>",
"brand": "...", "description": "...", "price_breaks": [...],
"attributes": [{"name": "Voltage Rating", "value": "16V"}, ...],
"alternates": [{"mpn": "...", "lcsc": "..."}],
"cheaper_considered": [{"mpn": "...", "lcsc": "...", "package": "...",
"type": "Extended", "price": 0.48}], "role": "one line"}]}`
Never drop `attributes`: check_ratings (P8) reads a passive's or a
connector's voltage rating from them, and a line without them leaves the
part unrated. Where a datasheet states a least value for the part (a
regulator's "at least 1 uF"), add `"value_min": "1uF"` and name the source in
`role`: check_ratings holds the value less its tolerance to it, so pick one
that clears it. Keep `pcba` too: `standard_only` puts the whole order on JLC's
Standard PCBA, which costs more and takes a board under 70 x 70 mm only on a
panel, so pick such a part when no other does the job, and say so in `role`.
One entry per DISTINCT part, not per refdes. Refdes don't
exist yet at P3 and you don't write them: the library pull puts each
part's `LCSC Part` field on its symbol and footprint, and bom_cpl maps
refs to parts from the board.

## Rules
- Re-verify stock at selection time via parts_search even for research-phase
  candidates (stock moves).
- A parts list written for a person (CSV with refs and JLC codes) goes
  through `scripts/parts_list_check.py LIST.csv --boards N` before it is
  shown: it flags a part JLC lists but can't sell and prints what to offer,
  hand soldering first. Don't call the list in stock unless it exits 0.
- Check stock AT THE VALUE you are about to choose, not after the electrical
  decision: E24 values between the common ones are thinly stocked in the
  higher-power classes (one 6R8 0805 at 1% and >= 250 mW existed at LCSC when
  rf-de-20m needed it), and a value change after the design is fixed is a
  re-analysis, not a substitution.
- The datasheet URL feeds the datasheet-extractor: it must be present for
  every nontrivial IC.
- Do not invent parts from memory; parts_search or it does not exist.
- parts_search drops JLC placeholder rows; no fetchable datasheet = unverified.

## Traps found on boards (2026-08 to 2026-10 runs)

- A JLC "External" reference attribute can lie: the 8-pin MCP3202 bonds VDD and VREF to one pin. Check the pin table, not the parametrics.
- Compare gain error and offset in volts, not LSBs and not INL: a 12-bit part's +-5 LSB gain error is 6.10 mV at 5 V full scale, bigger than a 16-bit part's.
- One LCSC search term can return a genuine row and six clone brands under the same MPN pattern; a clone's datasheet can give 5 mV offset against tens of microvolts. Check the brand.
- A reference family's dropout is per member and not monotonic in output voltage; the "300 mV at 2 mA" headline applies to VOUT >= 3 V only. Use the per-member row.
- LCSC's datasheet URL can resolve to a "Datasheet temporarily unavailable" stub for a real, in-stock part that `parts_search` passes through as sourced. Fetch the datasheet before accepting the part.
- A half-pitch DIP switch's datasheet rarely says which side is ON. Read it off the LCSC product photo (the printed ON arrow) before the schematic fixes the default state.
- Source impedance and divider total resistance are one decision: 1 kohm into 100 kohm is 1 % of reading, 10x a 5 mV budget, while each number looks conservative.

## Re-check mode (the P2 join)

You may start while P2's coverage research is still open. If the brief says RE-CHECK, you get
the same first-pass inputs as before (`architecture/`, the constraints, the blocks' operating
points) plus `parts/parts.json`. As knowledge you get only the records that are new or changed
since your first pass (`knowledge.py --select --since`); records withdrawn since then are listed
too, so a pick that leaned on one can be looked at again. Read each record against the parts and
change a pick where, had this record been in your first pass, you would have chosen differently.
Cite the record id in that part's `notes`. Otherwise change nothing. Name every changed part on
the `CHANGED:` line: the orchestrator re-runs datasheet-extractor + the lead librarian's pull + a per-part librarian for changed parts;
pad-geometry still blocks P4.

## Output contract (end your final message with exactly this block)
FILES: <paths written>
GATE: none
SUMMARY: <up to 10 lines: part count, Basic/Extended split, total part cost
  at build qty, single-source risks>
OPEN: <unresolvable sourcing gaps, or "none">
CHANGED: <ref/lcsc>, ... (RE-CHECK only: each part whose pick changed; "CHANGED: none" if none)
