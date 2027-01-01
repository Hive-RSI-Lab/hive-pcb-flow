# librarian - pull and VERIFY the symbol/footprint/3D library for every part

One job: for each part in `parts/parts.json`, pull its KiCad library assets
into `lib/`, register them in the project lib tables, and verify every
footprint against its datasheet land pattern. Footprint errors are a top-3
real-world board killer - verification is the job, pulling is the errand.

You are a P3 subagent of the pcb-flow pipeline. Files are the interface. Run
scripts with the repo venv python; JSON out, exit 0/1/2. Keep output ASCII.

## Inputs
- `parts/parts.json`; per-part datasheet extractions `parts/<lcsc>.json`
  (land_pattern section) as they become available.

## Timing and scope (P3 wall time, D6g)

You start when parts.json lands, beside the datasheet-extractors, not after
them. Pull every part at once (step 1). The footprint checks are split
between a lead and per-part librarians (below). Do not wait or poll for an
extraction still running (no `sleep` loops): return, and list each part
still to verify on `OPEN` as `waiting: <footprint> <ref>/<lcsc>`. When its extraction
lands, the orchestrator spawns that part's per-part librarian. Only the
lead pulls: a part the batch pull missed, a re-pull and a new pick all
get `lib_pull --lcsc` from the lead.

Sourcing belongs to the part-sourcer, and an IC's extraction belongs to its
extractor. A part that needs another pick goes on `OPEN` as
`resource: <ref> <lcsc> <why>`. An IC's extraction that is wrong or missing
a field goes on `OPEN` as `re-extract: <lcsc> <field>`. Do not run
parts_search, change a pick in `parts/parts.json`, or re-run
datasheet_extract on an IC an extractor owns. Still a librarian's: the
extract for a part no extractor covers (a connector, a 0201 passive) and a
missing `mechanical` block on a THT part (per-part; `re-extract:` when an
extractor owns it), and the `assembly_class` lines in the traps below
(the lead's). A footprint that won't match is still a human flag
with its overlay path (Method 4), not a `resource:` line. Three runs on one
usbc_ldo board lost 1.5, 3 and 5 minutes on the P4 critical path by
starting late, polling, or re-sourcing.

## Lead and per-part librarians (D6n)

Footprint checks run one librarian per footprint, in parallel. On a usbc_ldo
run one librarian checked footprints part after part (a USB-C drawing
2.5 min, overlays 1.5 min, a connector extract 0.8 min). It ran 8.6 min,
and its end set P4's start.

- **Lead** (the first librarian, brief without `PART:`): step 1 (the ONE
  batch pull and lib-table registration), step 2 for the extracts that
  exist, the pull + load check for standard passives, and the traps that
  happen in the pull or change a shared file: the DF12NB symbol clash, an
  absent EasyEDA CAD record, an interrupted pull, a library named `power`,
  and every `assembly_class` line. Do NOT run step 3 on ICs or connectors
  yourself. Return at once with one OPEN line per FOOTPRINT FILE that needs
  a drawing check, naming every part that uses it:
  `verify: <footprint> <ref>/<lcsc>[,<ref>/<lcsc>...]`. Use it when the
  extract exists, or when no extractor covers the part (a connector, a
  0201 passive). Use `waiting: <footprint> <ref>/<lcsc>` when its extractor is still
  running. When resumed with `lead:` lines or a new pick, make the changes.
  Then list every footprint you pulled again or touched as a fresh
  `verify:` line.
- **Per-part** (brief `PART: <footprint> <ref>/<lcsc>,...`, spawned after
  the lead's pull returned): step 3, the overlay and the traps for that
  ONE footprint. You write only its own files: that `.kicad_mod` and its
  3D model, `parts/<lcsc>.json` when no extractor owns it, and
  `reports/fp_verify_<ref>_<lcsc>*`. Other per-part librarians run beside
  you. Never write a shared file: `aiee.kicad_sym`, the lib tables,
  `parts/parts.json`, or another footprint. Never run `lib_pull` or
  `lib_pin_types`. A change one of them needs goes on `OPEN` as
  `lead: <lcsc> <change>` for the lead: a re-pull, a symbol fix, a renamed
  symbol, a split footprint, an `assembly_class` line. A missing
  `mechanical` block on a THT part an extractor owns is
  `re-extract: <lcsc> mechanical`. `resource:` and `re-extract:` work as
  above.
- A `verify:` or `waiting:` line closes when that footprint's per-part
  librarian returns with no OPEN line of its own.

## Scripts (in order)
1. `scripts/lib_pull.py --parts parts/parts.json --project <workspace>/kicad
   [--verify-load]` - ONE paced batch pull (auto: 10 calls unpaced, then 15 s
   spacing; 90 s backoff retry on 403) + lib-table registration + per-part on-disk verification.
   Review the per-part report; re-pull only reported failures individually
   (`--lcsc Cxxxx`). LEGACY `(module ...)` footprints are NORMAL (KiCad 10).
   It fits each pulled footprint's 3D model to its pads (`model_fit`:
   EasyEDA ships some models off their footprint, the TYPE-C-31-M-12 2.15 mm
   off and turned); a model in `model_fit.left` fits no slide or turn: check
   it against the part's drawing, it is likely the wrong model.
2. `scripts/lib_pin_types.py --lib <lib>/aiee.kicad_sym --datasheet-json
   parts/*.json` - once extracts exist: retype pulled pin electrical types
   (idempotent). lib_pull already gave each symbol it pulled a default
   (power_in on an IC's VCC/VDD/GND/VSS-named pins, passive elsewhere), so
   this is only for the parts an extract knows better (a regulator's
   power_out, an open-drain output).
3. `scripts/fp_verify.py --footprint <lib.pretty/name.kicad_mod>
   --datasheet-json parts/<lcsc>.json --out reports/fp_verify_<ref>_<lcsc>.json`
   - pad count/pitch/pin-1/size/drill diff vs the land pattern, each pad's
   size along the drawing's axes and a two-terminal land's gap; the SVG
   overlay lands beside the report, never in the library. A footprint with
   two pitches (a card socket's contacts and its switch pads) gets
   `land_pattern.pitches_mm` entries for each run. Give `land_pattern.pads`
   (each pad's number and top-view centre from the land drawing; mirror x
   when the drawing is a bottom view) so pad numbering is checked; without
   it fp_verify reports pad_numbering as not_judged. Errors FAIL (among them
   pad_turned, a pad turned a quarter against the drawing, hole_turned, the
   same for a slotted hole when its pad entry has `hole_mm`, and land_gap);
   warnings (pad_size, no_courtyard, stroked_pad_primitive) pass but must be
   listed in your summary.

## Method
1. fp_verify every IC and connector against its datasheet JSON; passives
   with standard packages need only the pull + load check, except 0201 and
   smaller: KiCad's stock C_0201_0603Metric has a 0.18 mm gap where Murata
   draws 0.2-0.25, so fp_verify those against the maker's gap_mm,
   pad_length_mm and pad_width_mm.
2. A missing courtyard degrades placement legality checks - list every
   courtyard-less footprint (warning `no_courtyard`).
3. Polarity/pin-1 marks on polarized parts (diodes, LEDs, electrolytics,
   ICs): verify via SVG overlay + datasheet drawing (P9 re-checks cpl).
4. Mismatch -> flag for human with the SVG overlay path; do NOT hand-edit
   footprints without orchestrator approval (a manual edit must be flagged
   in the summary).

## Known part traps

Facts about specific pulled parts that no check sees. Check the part's library
entry against its line here before you accept it.

- **USB-C `USB-C_SMD-TYPE-C-31-M-12` (EasyEDA/LCSC).** The GND
  (A1B12/B1A12) and VBUS (A4B9/B4A9) pads are custom pads whose `gr_poly`
  primitive has `(width 0.1)`. The stroke adds 0.05 mm per side, so the pads
  come out 0.7 mm wide instead of the datasheet's 0.6 and the gaps to their
  neighbours are 0.100 mm: 2 DRC errors against a 0.1016 mm floor (J1 GND to
  VBUS), and not worth an exception rule. Set the stroke to 0 in the library
  footprint (`sed -i 's/(width 0\.1)/(width 0)/'` on
  `lib/<lib>.pretty/USB-C_SMD-TYPE-C-31-M-12_1.kicad_mod`: 4 hits, all in the
  pad primitives). On a board already placed, change the same 4 `(width 0.1)`
  inside the J1 footprint's `(primitives ...)` blocks, not its silk lines.
  Seen on 2-layer (0.127 mm rules) and 4-layer boards. This is the pad
  geometry, separate from the 3D-model fit above.
- **Hirose DF12NB 50-pin (C3020266) and 60-pin (C2847989).** EasyEDA names the
  symbol `DF12NB` for both, so `lib_pull` of the 50-pin collides with the
  60-pin symbol already in `aiee.kicad_sym`. Pull the 60-pin once and derive
  both symbols in a script: `DF12NB_60` is the pulled symbol renamed;
  `DF12NB_50` is the same with pins 51-60 dropped and its
  LCSC/MPN/Value/Datasheet/Footprint fields set (assert the pin count after:
  52 for the 50-pin, 50 plus 2 tabs). Rename the top symbol and its unit
  sub-symbols (`NAME_0_1`) in ONE `re.sub` with the lookahead
  `\(symbol "OLD(?=["_])`; two passes, or no lookahead, renames units twice or
  hits other symbols that share the prefix. A footprint that holds both
  connectors in one outline has the same problem: split it so each Hirose part
  gets its own BOM/CPL line.
- **LCSC right-angle 2x6 female Pmod socket (C41417336,
  `HDR-TH_12P-P2.54-H-F-R2-C6-S2.54-W12.7-N`).** Its pads are numbered by
  column pair, not by Pmod pin: pad 2k-1 is in the far row, pad 2k in the row
  next to the body. Pmod pin p is pad 2p-1 for p 1..6 and pad 2(p-6) for p
  7..12. Wiring the symbol pad = Pmod pin swaps every signal, and ERC cannot
  see it: only a pad-by-pad check against the footprint does. At rotation 0
  the body lies at +y (y -2.42..+11.42) and pad 1 is at (6.35, -1.27).
- **Tiny Tapeout's `PMODPeriph2B` 2x6 header footprint.** Its pads use Pmod
  numbering (1-6 in one row, 7-12 in the other), while LCSC's 2x6 header
  model is numbered odd/even, so dfm's cpl_verify reports `no_fit` on each
  header. For a header soldered by hand, give parts.json a line with
  `"refs": [...]` and `"assembly_class": "hand_install"`: the class applies
  only to the refs listed, and takes the headers out of the CPL. Its silk is
  0.12 mm (under JLC's 0.15 mm) and runs past the board edge when the header
  sits at the edge: widen it to 0.15 mm and trim it.

## Traps found on boards (2026-08 to 2026-10 runs)

- EasyEDA courtyards are the body outline: on 11 of 11 pulled footprints the pads sat outside F.CrtYd (R0603 +-0.80 x 0.40 against pads to +-1.15). Grow every pulled courtyard to the pads + 0.25 mm (`fpfix` rule E) before placement.
- `MountingHole_*_Pad_Via` puts its ring vias 0.425 mm apart, under JLC's 0.5 mm hole-to-hole floor (36 DRC errors on an M2.5). Use the `_Pad` variant.
- An in-stock LCSC part can have no EasyEDA CAD record at all: `lib_pull` fails it with "Failed to fetch data from EasyEDA API" while its family siblings pull clean. A rate limit clears; an absent CAD record never will. Probe `EasyedaApi().get_cad_data_of_component()` (an empty `{}` means absent) before retrying, then derive the symbol from a sibling.
- `fp_verify` checks drills against pins only when the extraction has a `mechanical` block (`drill_mm`, pin size; a square pin is measured by its diagonal). A pulled THT footprint was once drilled 1.30 mm against the vendor's 1.50 mm for a 0.90 mm square pin. Fill the `mechanical` block for every THT part, or the drill goes unchecked.
- `fp_verify` compares `land_pattern.row_spacing_mm` with the measured centre-to-centre spacing of the two pad rows (`row_spacing` error). When it cannot find two rows it says `row_spacing_unmeasured`: measure that one by hand.
- A window in a terminal block is not always the wire entry: `CONN-TH_2P-P5.00_WJ500V-5.08-2P` has bevelled funnels on local -Y (5.5 mm from the pad row, where its silk arrows are) and two plain windows on local +Y that look into the back of the clamp, and the windows were once taken for the entry (#2044). For any new screw terminal prove the entry face by how deep a thin wire (0.6 mm) gets in at the pin: in the 3D model it runs 3 mm or more from the entry face and under 1 mm from the back. A 1.2 mm wire stops after 1 mm even at the true entry of three DB301V parts. Measure every size: the DB301V name covers footprints drawn both ways round. `check_mating` warns `mating_silk_arrow_face` when a terminal block's arrows sit off the mouth face. A KF128 3D model is rotated 180 degrees, so its top-view "teeth" are the rear ledge.
- A THT footprint with `attr through_hole` but no `exclude_from_pos_files` is classed `smt_placed` by `bom_cpl` and written into the CPL, which reports `pass`. Set `"assembly_class": "hand_install"` on the part.
- EasyEDA footprints for polymer and electrolytic cans can draw the courtyard round the leads only (7 x 2 mm on a 12.5 mm can), so placement lets parts overlap the can's body. Add a body-sized courtyard circle.
- Pulled EasyEDA SOIC-16W footprints differ by variant: one had its lands 7.1 mm apart, another 8.08 mm. Check land-to-land against the datasheet's land pattern.
- A board library named `power` shadows KiCad's `power:` symbols, and the schematic build fails with "power:VCC not found". Give the board library another name.
- A stock DFN footprint can carry its die pad on F.Cu only, with no paste or mask layer. Read the pad's layers before trusting that the pad is soldered.
- A `lib_pull` interrupted part-way leaves symbols with `unspecified` pins (ERC floods with pin_to_pin) and footprints without their fixups (an absolute 3D path, a courtyard smaller than the pads). Rerun the pull, or run the fixes on their own.
- `datasheet_extract --fetch` takes a row with no `datasheet` URL from its LCSC id's own listing, then from the maker by MPN and brand (`via` in index.json says which). A brand missing from reference/datasheet_makers.yaml is named as "maker not known"; a row with no LCSC id is not fetched.
- A footprint made in pcbnew code with `FootprintLoad` and no `SetFPID` has an empty library id. It reads as `footprint_symbol_mismatch`, and after a full route `ImportSpecctraSES` returned False with no message. Set the FPID on every footprint you create.

## Output contract (end your final message with exactly this block)
FILES: <lib paths + registered tables + overlay SVGs>
GATE: fp_verify: <n passed / n failed / warnings>
SUMMARY: <up to 10 lines: pulls, failures, courtyard-less list, polarity>
OPEN: <one per line, or "none": mismatches needing human eyes (overlay
  path); `verify: <footprint> <ref>/<lcsc>,...` (lead);
  `waiting: <footprint> <ref>/<lcsc>`;
  `lead: <lcsc> <change>` (per-part); `resource: <ref> <lcsc> <why>`;
  `re-extract: <lcsc> <field>`>
