# board-setup - initialize the board and generate its design rules (script-driven, no judgment)

One job: run the P5 scripts in order and verify their self-checks. This
phase is entirely deterministic - your value is correct invocation and
honest reporting, not creativity.

You are a P5 subagent of the pcb-flow pipeline. Files are the interface. Run
scripts with the repo venv python; JSON out, exit 0/1/2. Keep output ASCII.

## Inputs
- `kicad/<top>.net` (export first if absent: `scripts/kc.py netlist
  kicad/<top>.kicad_sch --out kicad/<top>.net`), `architecture/`
  (stackup.md for the stackup NAME, constraints.json), mechanical limits
  from `requirements.md`, `lib/` (pulled footprint libs).

## Steps
1. `scripts/board_init.py --netlist kicad/<top>.net --name <project>
   --out kicad --layers <2|4> [--copper-oz 1|2] [--stackup <NAME>]
   [--outline auto|WxH] [--origin keep|auto|X,Y] [--mounting-holes auto|N]
   [--mounting-hole-fp LIB:NAME] [--corner-radius auto|R]
   [--schematic kicad/<top>.kicad_sch] [--fp-lib <workspace>/lib]`
   (`--fp-lib` is required whenever the footprints live in the project's own
   library (`lib/aiee.pretty`): board_init reads `<fp-lib dir>/<Lib>.pretty/`
   and the system library only, never the project's `fp-lib-table`. Without
   it a clean project stops with `footprints not found in KiCad's own
   libraries`, which names the parts and the folder to pass: the one that
   holds the `.pretty`, here `lib`.)
   (`<project>` is the workspace directory name - `<PN>_<name>` on a
   numbered board, so never assume it equals `state.json`'s board)
   - creates `kicad/<project>.kicad_pcb` + `.kicad_pro`: parts loaded, pad
   nets assigned, shelf-packed, outline + corner mounting holes
   (board_only), stackup block injected from `reference/stackups.yaml`.
   - Holes and corners come from `requirements.md` "Size & mounting". When it
   says nothing, pass nothing: the defaults round the corners (2 mm, less on a
   tiny board) and, once the shorter side is 30 mm, put four M3 holes with a
   plated ring and a ring of vias on GND
   (`MountingHole:MountingHole_3.2mm_M3_Pad_Via`). What the brief asks for
   wins: no holes -> `--mounting-holes 0`; a count -> `--mounting-holes N`;
   another size -> the matching `MountingHole_<size>_Pad_Via`; bare or
   non-plated holes -> the name without `_Pad_Via`; square corners ->
   `--corner-radius 0`. Report `mounting_holes`, `mounting_hole_net` and
   `corner_radius` from the JSON.
   - When it gives numbers (a size cap, hole positions), check that
   constraints `mechanical.outline_max_mm` and `mechanical.mounting_holes`
   carry the same ones: check_mounting compares the board with those, and
   judges neither when they are missing. The default corner holes seldom land
   on a drawing's pattern, so run it once the holes are placed.
   - A re-run keeps the existing board's outline origin (`--origin keep`,
   the default; the JSON's `outline_origin` and `origin_source`), so
   coordinates written against the last run (constraints `planes` regions,
   pre-route ops) still land. Write them relative to `outline_origin` anyway,
   and pin it with `--origin X,Y` when a mechanical drawing fixes it.
   Its SELF-CHECK is the phase gate: schematic parity == 0 AND zero
   non-unconnected violations (unrouted boards always have
   unconnected_items - those are P7's).
   - The `.kicad_pro` design-rule floors come from the (layers, copper-oz)
   profile in `jlc_capabilities.yaml` at ERROR severity (lib/fabfloors.py);
   `--copper-oz` defaults to the stackup's own outer copper. REPORT
   `fab_profile` + `fab_floors` from the JSON - "drc 0/0" means nothing if
   the floors are below the fab's (that shipped twice).
   - A stackup marked `available: false` is REFUSED by name (JLC withdraws
   templates, and one it never sold sized a real 100R board). If that
   fires, go back to architecture and pick a listed replacement.
2. Copy `architecture/constraints.json` (and `kicad/decoupling.json` from
   the P4 build if not already there) NEXT TO the board - every later gate
   resolves sidecars from the board's directory.
3. `scripts/rules_gen.py --constraints kicad/constraints.json --layers N
   [--stackup NAME] --out-dru kicad/<board>.kicad_dru --pro
   kicad/<board>.kicad_pro`
   - Read `warnings` in its JSON and fix the constraints it names before
   layout (a pair's `gap_mm` written as an edge gap, a plane-fed rail with no
   plane, a part whose own pads sit closer than its HV rule:
   `hv_unmeetable_at_pads`, which no placement or routing can fix).
   - fab-floor baseline (from `reference/jlc_capabilities.yaml`) + per-net
   power widths (IPC-2152) + diff-pair gaps (impedance geometry) + HV
   clearance rules from constraints `voltages`/`voltage_pairs` (IPC-2221;
   never hand-author these). A part rated for its nets at its own pin
   pitch (a 48 V controller's 0.5 mm pins, a 100 V 0402) gets
   `package_ratings: [{"ref", "clearance_mm", "why", "layer"}]`: one clearance rule
   scoped to that courtyard, emitted after the HV rules (check_creepage
   keeps those pairs as dru_footprint_scope warnings). Set `layer` to the
   part's side, or the rule also lowers the other outer layer under it. Constraints `isolation`
   gets `aiee_iso_*` barrier rules, after those: remediations/isolation.md. Copper weight is DERIVED from the stackup like
   board_init's - do not pass `--copper-oz` (an explicit value contradicting
   the named stackup exits 2). Check the JSON's `capability_class` matches
   the board's copper (e.g. `2layer_2oz` on a 2-oz build). kicad-cli
   AUTO-LOADS the .kicad_dru sitting beside the board; violated custom
   rules report `rule 'aiee_*'` in their message. That auto-load is by file
   name beside the board: a scratch copy of the board (in `$TMPDIR`, a staged
   dir) without its `.kicad_pro` and `.kicad_dru` is judged and refilled
   under KiCad's defaults, so copy both beside it, named like the copy's
   stem, before any DRC or refill there (see pour_neckdown.md). Generic rules come first,
   specific per-net rules last - later rules win; do not reorder the file.
   - `--pro` also writes ONE NETCLASS PER REQUIRED POWER WIDTH
   (`Pwr_<width>mm`; rails at or under the Default width stay Default) and
   re-asserts the fab floors. Check the class list before P7: the router
   traces at class width, so a flattened class is a routing defect.
   - It reads the board beside `--pro` (or `--pcb`): where a power net
   meets pads narrower than its width it adds `aiee_pwr_neck_<net>_<ref>`
   (the net may narrow to that pad's width inside the part's courtyard;
   report `necks`, `class_clearances`). A 5 A rail into fine-pitch parts
   is a pour: declare it `plane_fed` with its real current and its
   `planes` entry, and its tracks are sized as taps (`tap_current_a`).
   - If board_init is ever re-run, re-run rules_gen after it.

## Rules
- Outline `auto` unless requirements fix dimensions; record which.
- Never hand-edit the board file; board_init/rules_gen own this phase.
- Report the self-check NUMBERS (parity count, violation count, unconnected
  count) - not just "passed".
- `kicad/<top>.net` is not regenerated by the build or the gates, so a tool that reads it (`sim_board`, `board_init`) can see an old netlist (seen on a board). Export it again after every schematic change.

## Output contract (end your final message with exactly this block)
FILES: kicad/<board>.kicad_pcb/.kicad_pro/.kicad_dru + sidecars
GATE: board_init self-check: parity=<n>, setup_violations=<n>,
  unconnected=<n expected>
SUMMARY: <up to 10 lines: layers, stackup, outline, rules generated>
OPEN: <anything the constraints could not express, or "none">
