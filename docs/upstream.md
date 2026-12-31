# Where it came from

pcb-flow began as ihsan-sa/pcb-flow's Claude Code skill, `.claude/skills/hwde/` at
`5d7bbe52483ca0bc6bf28a56e4c1e0d24b5ca4b7`. That skill is frozen: this module
doesn't follow it, copy it over itself, or keep its layout. Change, slim or
rename anything here when it earns it.

What moved where:

- `SKILL.md` (the orchestrator playbook) is [playbook.md](playbook.md), with
  the skill's frontmatter gone.
- `scripts/`, `agents/` and `reference/` are at the module root. The scripts
  find the module root one level above `scripts/` (`env.repo_root()`, and
  each lib's `SKILL`/`REPO`, which are now the same folder).
- Upstream's `/hwde` command, the skill's README, the empty `templates/` and
  check_env's vendored-copy check (whether a copy was behind an ai-ee
  checkout) are gone.
- `reference/knowledge/sources/*.pdf` (36 MB of manufacturers' datasheets
  and application notes) was never brought over. NOTICE says they're
  redistributed under their owners' terms, not MIT.
  `scripts/lib/knowledgelib.py`'s `SOURCES_DIR` reads `HWDE_KNOWLEDGE_SOURCES`.
  `docs/knowledge-sources.txt` pins them at upstream's commit above (git blob
  sha, size, name, from the GitHub contents API for that folder), and
  `bin/sources.py` fetches them from upstream into HOME; `bin/pcb-flow` points
  `HWDE_KNOWLEDGE_SOURCES` there.
- `scripts/parts_search.py --kind/--category` (with
  `reference/part_kinds.yaml` and `category_search` in
  `scripts/lib/partslib.py`): finding a part by what it is, by browsing its
  JLC category, since the keyword search only matches part numbers. Tested
  offline by `tests/test_parts_kind.py`.
- `scripts/parts_search.py --batch/--brief`: many searches in one call, a few
  at a time, and short rows to choose from. The part-sourcer waited 2-3 min on
  one-at-a-time searches. `partslib.live_search(strict=True)` raises on a
  failed request, so a refused search in a batch is an error, not "no match".
  Tested offline in `tests/test_parts.py`.
- Fixes from building boards here (issue #5, hwde-led-test), each tested in
  `tests/test_sourcer_records.py`:
  - `scripts/bom_cpl.py` reads a footprint's LCSC number from `LCSC Part`
    (what lib_pull's easyeda2kicad writes) as well as `LCSC`, and gives a
    refdes-less parts.json line the board refs with its LCSC number.
  - `scripts/check_ratings.py` reads LCSC's resistor rating names
    ("Voltage-Supply(Max)", "Working Voltage") and says which parts.json
    lines carry no attributes.
  - `scripts/check_pdn.py` counts a cap the board puts straight across a rail
    and ground when decoupling.json records none for that rail (since
    widened: such caps join the recorded ones, below).
  - `agents/part-sourcer.md` copies the parts_search row whole (attributes
    included) and writes no refdes.
- Knowledge the Hive added (offer upstream once approved):
  `reference/knowledge/checklists/led-indicator.yaml`, its covering record
  `reference/knowledge/records/led-indicator-series-resistor-sizing.yaml`, and
  `reference/knowledge/sources/APT1608SGC.pdf.not-redistributed.md`, the
  sidecar (url + sha256) for the Kingbright datasheet they cite, which may
  not be copied and so isn't in `docs/knowledge-sources.txt`.
  Also `reference/knowledge/checklists/hv-detector-front-end.yaml`, its four
  `hv-detector-front-end-*` records and the nine
  `*.pdf.not-redistributed.md` notes for the Vishay and TI documents they
  cite, and the audit rule beside them (`scripts/lib/charge_amp.py`).
- Fixes the Hive made while building boards, worth offering upstream:
  `scripts/check_courtyard.py` (+ `checks.d/check_courtyard.yaml`), a verify
  check that fails a courtyard that misses its own pads; `scripts/lib/fpfix.py`
  rule E, which `lib_pull` runs on every pull, and its `--pcb` mode for placed
  copies; `scripts/board_edit.py`, whose `--outline fit` counts silk and whose
  edits refuse to clip it; `scripts/check_silk.py`, whose silk items carry
  their footprint's reference. From the first product board
  (hifi-receiver-2 lite-main): `fpfix` rule F numbers an exposed pad's
  unnumbered thermal vias and drops their paste, and `fpfix.body_flags`
  reads each part's 3D model for a peg with no hole, a body outside the
  courtyard or a model off its footprint (`lib_pull` lists them in
  `autofix.flags`); `lib_pull --budget-s` stops before a 10-minute call
  runs out, and a re-run skips parts already whole in the library;
  `schlib.Sheet` registers the project's own symbol libraries from its
  `sym-lib-table`; the ERC gate reports `pin_types` and warns when every pin
  is passive, or most of an IC's are; `board_init --origin` keeps a re-run's outline where the board
  had it; the schematic role prompts give `kc.py`'s positional input. From routing lite-main (hifi-receiver-2), a
  dense 2-layer power board: `stitch_vias` and `planes_gen` read KiCad's
  hole_to_hole as drill edge to drill edge; `route_auto` carries the hole
  rules into the DSN (`routelib.dsn_hole_floor`, `ses_restore_vias`,
  `dsn_npth_keepouts`) and keeps the best of `--tries` shuffled-order routes
  (`routelib.dsn_shuffle`); `rules_gen` sizes plane_fed taps, writes
  neck-down rules; `planes_gen` merges touching same-net pours; `scripts/keepout_gen.py`
  (new, with route_swig's `set_rule_areas`) draws copper keep-outs;
  `route_critical` rips only the nets whose copper broke DRC; `lib/geom.py`
  lists NPTH holes (`npth`).
- Two verify checks from hifi-receiver-2's first-spin review (issue #130):
  `scripts/check_straps.py` (+ `reference/reset_states.yaml`), an MCU's
  strapping pins and IO expander pins at power-on and on an MCU-only reset,
  and `scripts/check_antenna.py` (+ `reference/rf_modules.yaml`), copper
  under a module's PCB antenna and its place at the board edge, each with its
  `checks.d` fragment.
- Power-path checks from hifi-receiver-2's first-spin power review, which
  did each by hand: `scripts/check_power_path.py` (+
  `checks.d/check_power_path.yaml`, mutant `power-path-under-contract`), the
  current each pad-track-via chain carries as a max-flow over the copper;
  `scripts/sim_inrush.py` and `scripts/lib/pdsource.py`, a board's load
  switches against a USB PD source; `scripts/soa_check.py` and
  `scripts/lib/soa.py` with `reference/fet_power.yaml`, a FET's peak
  junction temperature through a pulse; `scripts/mlcc_dcbias.py` and
  `scripts/lib/mlcc.py` with `reference/mlcc_dcbias.yaml`, ceramics at DC
  bias (sim_board's DC-bias warning reports the derated value).
- Checks a reviewer of hifi-receiver-2's first spin did by hand (10-29):
  `scripts/check_connector_fit.py` holds each part's leads, locating posts
  and front edge to its mechanical drawing (the extraction's new
  `mechanical` block; `fp_verify` applies the lead and post rules to a
  library footprint), and reports every mating connector's overhang;
  `scripts/check_ep_paste.py` measures each exposed pad's paste coverage and
  fails paste printed over its vias. `datasheet_extract.py --render` renders
  scanned and drawing pages for the extractor (OCR'd with tesseract when
  installed).
- A live stock-and-match check on every BOM row (the person, 10-28: "didn't
  the hive pull the JLC and LCSC?"): `scripts/stock_check.py` and
  `scripts/lib/stocklib.py` read JLC's and LCSC's own record for each code
  (what JLC can still sell, whether it sells the code at all and what its BOM
  review would swap in, whether the model is the BOM's part), and `bom_cpl.py`
  fails a row JLC would not place as written (`dfm_check`'s scratch run and
  `--offline` skip it and say so).
- A fact ledger per board ("know what we dont know", the person 10-28):
  `scripts/lib/ledgerlib.py` and `scripts/ledger.py` keep `ledger.json`,
  every fact the design relies on as verified (source, date), failed or
  unknown; `stock_check`, `bom_cpl`, `check_ratings` (rating, and a new pinout
  comparison against the extraction) and `cpl_verify` (footprint) write it,
  and `lib/releaselib.py` refuses an attestation, and drops order-ready,
  while any fact is not verified now.
- Two looks wait for the person (the person, 12-21: they want to be more
  involved, some layouts look weird): `set-phase` refuses to enter P7 until H3
  is answered, and `order_submit.py` and the router hold the order until H4 is,
  each against pictures from `picture_stop.py` and bound to the board they
  showed (`lib/stoplib.py`). This narrows the 10-28 rule below; everything else
  in it stands. Changed 12-23 for H3 (the person: they have no time to judge a
  layout, the Hive has to build tools that are certain, and they look
  afterwards): `place_judge.py`'s scores open P7, and their no still holds it.
- The Hive's rules are judgment, not refusals (the person, 10-28): `state.py`
  `set-phase` warns instead of refusing an unrecorded gate, `budget
  --consume` and `cross-spawn` count past zero (`over: true`), `research.py
  open --slot` opens past the per-run cap, `board_init` notes a fixed outline
  under a geometry-as-output mode instead of refusing it, and the release
  attestation no longer needs an approved H4 (a rejected one still vetoes).
  `playbook.md`, `full-run.md`, `fix-finding.md`, `build-modes.md` and
  `tasks.yaml` say so: H1-H4 are reports (H3 and H4 wait since 12-21), and only error waivers, cost/feature
  trades and the order go to the person.
- A coverage checklist counts on an independent ruling, not only on the
  person's approval (the person, 10-30: "the hive must be fully
  autonomous"). `scripts/checklist_verify.py` and `lib/checklistverify.py`
  build a blinded packet of the checklist and planted mutants of it, and
  grade a fresh-context `agents/checklist-verifier.md` ruling against the
  key. `knowledgelib.checklist_meets_floor` counts a `verified` checklist
  whose `verification` block is intact (by someone other than the author,
  every planted fault caught, a basis per class, digest current) at floors
  up to `approved`. `researchlib` takes a verified research checklist too.
- A shared tools folder (`HWDE_TOOLS_DIR`, the Hive's `/hive/tools`) is
  searched the way upstream searches its own `tools/`, so the scripts find
  the Hive's tools themselves and `bin/pcb-flow` needs no wrappers:
  - `scripts/lib/env.py`: `kicad_installs` takes KiCad AppImage AppDirs at
    `<tools>/kicad-*/` (`bin/kicad-cli` runs as is); `find_kicad_python`
    takes the AppDir's `bin/python3.<n>`; `find_ngspice_dll` its
    `lib/libngspice.so`; `find_krt` also looks under
    `<tools>/kicad-routing-tools/KiCadRoutingTools-*/plugins` and picks the
    newest by version, not by string.
  - KiCad 10 ships its stock symbols as one-file-per-symbol `.kicad_symdir`
    folders, which kicad-sch-api 0.5.6 can't read. `env.py` flattens a
    library into `~/.cache/hwde/symbols/<key>/` the first time it's needed
    (`stock_symbol_lib`, again when the symdir is newer):
    `export_kicad_symbol_dir` does `power` and `Device` and points
    `KICAD_SYMBOL_DIR` there; `register_stock_libs` adds any other.
    `schlib.py` calls it before each placement and `--pins`, and
    `schem_refdes.py` before its round trip (whose save drops symbols the
    cache can't resolve).
  - `scripts/kc.py`: a comment only. The AppDir's 3D loaders match
    `render_env`'s `usr/lib/*/kicad/plugins/3d` through the AppImage's own
    link once kicad-cli is the AppDir's, not a wrapper.
  - `scripts/check_env.py` checks the stock `power`/`Device` symbols
    (fail), the 3D loaders (warn) and KiCadRoutingTools (warn).
  - `scripts/route_critical.py`: the missing-KRT message names the shared
    layout.
- `agents/board-guide.md` finds pdf-material-builder through
  `HWDE_PDF_MATERIAL_BUILDER` before `~/.claude/skills/`, and says how to
  build the guide on a machine without it.
- `scripts/report_gen.py` (`STAGE_REPORTS`) and `scripts/guide_facts.py`
  read a stage's report under the names runs have used as well as the
  recipes' one, and `agents/dfm.md`, `recipes/dfm-check.md` and
  `recipes/full-run.md` give each report's name (dfm.md's command lines also
  had `--out` for `--out-dir` and `--parts-json` for `--parts`).

  `tests/test_env_lookups.py` covers these lookups (`$HWDE_PY -m pytest
  tests`). They're meant to go upstream.
- Part datasheets: `scripts/lib/researchlib.py` `http_transport` follows a short HTML
  redirect stub (`stub_redirect`) like an HTTP redirect, because
  wmsc.lcsc.com now answers with one. `scripts/datasheet_extract.py`
  gains `--fetch` to download a workspace's part datasheets through it.
  `agents/datasheet-extractor.md` and `reference/recipes/research.md` say so.
  Offer these upstream.
- KRT's writer (KiCadRoutingTools 0.19.0) moved a net tie's copper bridge to
  silkscreen with every other net-less copper graphic (#1008).
  `scripts/lib/krt_launch.py` keeps net-tie footprints out of that move, and
  `scripts/route_critical.py` `run_krt` now starts every KRT run through it
  (`tests/test_check_net_tie.py`). `scripts/check_net_tie.py` (+ its
  `checks.d` fragment and the `net-tie-open` mutant) fails a net tie whose
  pads its copper doesn't join. Nothing to offer KRT: upstream had already
  fixed it (KRT issue #908, closed Sep 11, first released in 0.22.1; its
  writer half, which keeps a component's own copper, covers the net-tie
  bridge), two months before
  #1008 was found on 0.19.0, the pin of the day. KRT 0.25.3, the pin now,
  keeps the bridges by itself; ours stays as a backstop. Before writing a KRT patch or an
  "offer upstream" line, check KRT's issues and releases first (#1545).
  The same move opened normally closed solder jumpers (`*_Jumper_NC`),
  whose net-less bridge touches its own pads but which declare no
  `net_tie_pad_groups`: all six on ulx3s (DRC's shorting_items 6 to 0).
  `krt_launch.held_footprints` now holds every footprint whose copper
  graphic touches one of its own pads too; logos still move. KRT #908
  covers this as well (a component's own copper), so nothing to offer.
- KRT 0.19.0 keeps a track off an NPTH hole at max(`--clearance`, a flat
  `routing_defaults.NPTH_TO_TRACK_CLEARANCE` = 0.20) and never reads the
  board's `min_hole_clearance`. On a 0.25 board the finish laid tracks
  0.233 mm from mounting holes and DRC threw the batch away.
  `scripts/lib/krt_launch.py --npth-clearance MM` raises that floor to the
  board's rule (never lowers it), and `route_auto`'s KRT finish passes it
  from the staged `.kicad_pro` (`scripts/route_critical.py` `hole_floor`,
  `tests/test_krt_npth_floor.py`). KRT 0.24 and later read the rule from the
  board's `.kicad_pro` themselves, so there is nothing to offer.
- KRT 0.24.x keeps a power track sqrt(2) times its extra half-width away from
  other copper, for its 45-degree moves (KRT #505,
  `routing_config._snap_to_lattice_reach`); 0.19.0 did not. On a straight run
  that refuses legal room: a 2.7 mm track 0.35 mm from a GND via (0.152
  asked) found no route, and KRT's rescue then drew it at the `.kicad_dru`
  minimum, 1.8 mm, which `check_current`'s `etch_derated_track` warns about
  (#2091). KRT prints "Power widths: ... under the requested" when it does.
- KRT 0.24.5 and later route each net of a finished pair again alone (the
  "#444 seam re-ask") and keep that when it is shorter, however far apart P
  and N end up: a 100 ohm pair on In2 read 110 ohm. `scripts/lib/krt_launch.py
  --hold-pairs`, set for pairs with layer widths, refuses a re-ask that leaves
  the pair's gap (98 ohm on 0.25.3). 0.19.0 has no such step.
- KRT 0.25.0 and later plan a run's nets together (on by default from 0.25.1)
  and join each planned route to its net's copper at full width without asking
  the board edge: two 0.5 mm joints on oasis came 0.25 mm from an edge that
  asks for 0.3. `krt_launch.edge_safe_joints` narrows such a joint to fit.
- KRT 0.25's `bga_fanout.py` spaces drills by the board's own
  `min_hole_to_hole`, so a field whose courtyard rule is finer (0.2 for filled
  0.25/0.15 vias on a 0.5 board) lost four more balls. `krt_launch.py
  --hole-to-hole` passes it as `--hole-to-hole-clearance`. Its underpad
  engine also routes round a via that overhangs its pad, where 0.19.0 laid
  stubs under it, so `scripts/route_escape.py` gives it the small in-pad via
  from the start (60 of 64 balls to 64, `tests/test_route_escape.py`).
- `scripts/check_thermal.py` holds an entry's `min_vias` on every part,
  rated and datasheet-theta ones too, not only where the copper estimate
  already wanted vias, and on 4+ layers credits the inner planes only to a
  part with vias into them (#1047, `tests/test_thermal_via_floor.py`).
- `scripts/check_straps.py` and `scripts/check_reset_drive.py` know the TI
  AM62x (and an Octavo OSD62x SiP that carries one): a
  `reference/reset_states.yaml` row whose BOOTMODE straps, unpulled during
  reset, need a defined level each (`want: defined`), VIL/VIH from the
  bank's rail, and a net tie's copper joining the nets it bridges
  (`tests/test_antenna_straps.py`).
- `reference/reset_states.yaml` has a WCH CH32V003 row: no boot pin (the start
  area is an option bit), reset on PD7, loading over PD1 (SWIO), so
  `check_straps.py` judges the chip where it said `mcu_unknown`
  (`tests/test_straps_modules.py`).
- Every script that imports a `scripts/` module, at the top or lazily inside
  a function, puts `scripts/` on `sys.path` itself, and every one that
  imports a `scripts/lib` module puts `lib/` there, so each runs under
  `python -I`. `check_ratings` put only `lib/` there and died on its lazy
  `import datasheet_extract`; `check_creepage` and `check_pdn` died at their
  first import. `tests/test_scripts_isolated_imports.py` reads every
  module's imports, the lazy ones too.
- `scripts/check_body_clash.py` and `scripts/check_isolation.py` take
  `--parts`, as the gate passes it to every check. In body_clash a part
  whose drawing puts its front past the PCB edge (its extraction's
  `mechanical.edge.overhang_mm`, as `check_connector_fit` reads it) may
  stand out that far. In isolation `--parts` only names each crossing part's
  MPN; a rating still comes only from `isolation.parts`.
- `scripts/cpl_verify.py` reads KiCad's own placement file
  (`Ref,Val,Package,PosX,PosY,Rot,Side`) as well as a CPL; it raised
  KeyError 'Mid X' on one. A placement file's Rot is taken with no fab
  correction, and the report's `cpl_note` says what a wrong_rotation then
  means (`tests/test_cpl_verify.py`).
- `scripts/check_pdn.py` counts the caps the board puts straight across a
  rail and ground together with the ones decoupling.json records, not only
  when it records none. The file records a cap against an IC pin, so a
  rail's bulk cap at its regulator output or connector was never in it, and
  any rail with one recorded 100 nF read as "no bulk reservoir". A footprint
  KiCad marks `dnp` (a contingency) ships empty and is not counted; `geom`
  now carries each footprint's `attr` flags for that
  (`tests/test_false_pass.py`, `tests/test_sourcer_records.py`). The `core`
  pin's ledger had judged two such findings real (+5VA, +3V3E); the board
  holds 10 uF caps across both rails, so they are judged false now, a new
  score baseline.
- `scripts/check_fw.py` exits 2 only where fw is needed and missing: on a
  board with an ESP32 (a part whose value, footprint or symbol names one).
  A board with none, or one that no target in `targets.json` names, passes
  with `nothing_to_judge`. It finds fw as `hive-fw` or `fw`, in
  `$HIVE_MODULES` or the modules folder it is installed in
  (`tests/test_check_fw.py`).
- `scripts/check_fw.py` also judges a board with no fw target (#1569): the
  firmware its `requirements.md` names, against the ESP32 module's PSRAM
  and Bluetooth, from `reference/esp32_fw_needs.yaml`. A Spotify Connect
  board on an ESP32-WROOM-32E-N4 is `fw_module_need`. It joins the verify
  suite as `--pcb` (`scripts/checks.d/check_fw.yaml`), which never runs
  fw; `--board` with a firmware named reports a missing fw as not judged,
  not exit 2 (`tests/test_check_fw.py`).
- The playbook's P3 and docs/README.md name `parts_search` then `lib_pull`
  as every part's first step, and warn off scraping LCSC, JLC or EasyEDA
  pages, which return empty shells or 403 from a sandbox (#1566,
  `tests/test_docs_parts.py`).
- `scripts/rules_gen.py` writes one `A.hasNetclass` clearance rule per net
  class wider than Default, right after the fab floor: KiCad lets the
  unconditioned `aiee_clearance_floor` win over every class clearance, so
  a 0.2 mm class was graded at 0.127. It reads the classes `--pro` writes,
  else the `.kicad_pro` beside the board, and lists zones whose own
  clearance a rule still overrides (#1563, `tests/test_rules_gen_board.py`).
  A Default class set wider than the one `--pro` writes gets a rule too,
  and so does every class above the floor beside it: a board with all its
  classes at 0.2 mm got no rule, and its pours filled at 0.127.
  A pour set wider than the floor gets a rule on its net, name and layer,
  sorted in with the class rules so the wider of the two wins; before, a
  pour asking for 0.3 mm filled at its class's 0.2. KiCad's own 0.5 mm
  counts only when constraints `planes` asks for it, and is listed under
  `zone_clearance_overridden` otherwise. `--pro` keeps a Default raised by
  hand after its last run, and constraints `layout_limits` puts a brief's
  own smallest gap and track in the floor rules, the `.kicad_pro` and
  `--check-dru` (#2358).
  When the board's pours are already filled, it refills a scratch copy with
  the new rules and warns of every net that comes apart: how many connections
  open, and the pads on each piece cut off (`refill_opens` in the report,
  `tests/test_rules_gen_board.py`). A connection that was open before is not
  counted, and the board file is not changed.
- `zrules.layer_geometry` and `routelib.dru_barriers` read each
  `.kicad_dru` rule as its own balanced form. A rule closed inline, as
  KiCad allows, no longer runs on into the rules after it, which used to
  drop their per-layer widths or give one net another's layer and width
  (#1564, `tests/test_zroute.py`).
- Freerouting 2.2.4's CLI could miss the end of a job that hit
  `--router.job_timeout` and wait for ever with no SES, about 1 run in 4.
  The overlay in `scripts/lib/freerouting_2_2_4/` now patches
  `Freerouting.class` as well: the wait ends on TIMED_OUT too and writes
  that job's SES, as 2.4.1 does. `run_freerouting` kills a CLI still up
  past its job timeout once a whole SES has sat unchanged for 10 s, and
  keeps the SES
  (`kill_reason: after_session`). A route where every rung's session ended
  at the job timeout with no SES reports `route_session_unwritten`, not
  `route_timeout`, since more time would not help (#1565,
  `tests/test_route_auto.py`, `tests/test_fr_fixed_overlap.py`).
- Freerouting 2.6 renamed its log lines ("Auto-routing pass", "Auto-routing
  stage completed"). `parse_fr_log` in `scripts/lib/routelib.py` reads both
  wordings; before, every finished 2.6 run counted as cut off mid-pass and its
  session could be refused.
- Freerouting 2.2.4's queue thread loops with no pause while a job runs, so
  every route used one core for nothing, and its router recounts every net
  after every item for a trace message. The overlay now patches
  `RoutingJobScheduler.class` and `BatchAutorouter.class` too. The routes are
  the same, byte for byte, when they finish inside their time limit
  (`tests/test_fr_fixed_overlap.py`).
- Freerouting 2.2.4 gives each tidy-up after a connection 1 s of wall clock, so
  a slow or busy machine cuts ordinary ones short and routes the same file to a
  different board. The overlay patches `PullTightAlgo.class` to 30 s and logs a
  line when a tidy-up still reaches it (`tests/test_fr_fixed_overlap.py`).
- `scripts/first_spin.py` exits 0 with `nothing_to_judge`, not 2, while a
  workspace has no `reports/first-spin/` review yet. The schematic and
  board reviewers' `reports/review-*.json`, if there, are still classed and
  judged, with `not_judged` saying the first-spin review is missing. An
  explicit `--dir` that is missing or empty, or a missing workspace, still
  exits 2 (`tests/test_first_spin.py`).
- `scripts/check_irdrop.py` solves a net of more than 50k unknowns with CG
  and a smoothed-aggregation multigrid preconditioner on the grid's 2x2 cell
  blocks, in place of the sparse LU. The LU's fill grew past linear: a
  795k-cell net took 4.5 GB and exited 2 with SUPERLU_MALLOC under a 2.5 GB
  address-space limit. Smaller systems keep the LU, and a CG that stalls
  falls back to it. Each net's `grid.solver` says which ran. The grid keeps
  node ids for its in-copper cells only (a dense int64 id per frame cell was
  300 MB a layer on a thin net), the rasterizer tests a block of rows at a
  time, and current density is summed per node; `check_kelvin` uses the same
  numbering. On a board with that net the whole check went from a 4.5 GB
  peak to 0.75 GB with the same report, and runs in a 1.5 GB cgroup
  (`tests/test_layout_sim.py`).
- `scripts/gate.py`'s dfm stage checked every board at JLC's minimums. It
  now takes the board's fab: the vendor `vendor choose` recorded in
  `state.json`, else the fab of the `reference/stackups.yaml` build the
  board's (stackup) block matches, else JLC. The payload's `vendor` and
  `vendor_from` say which (`tests/test_vendors.py`).
- `scripts/check_bom_sync.py` reads the fab files a board ships under other
  names. Its fab leg read only `BOM.csv`, `CPL.csv` and `BOM-full.csv` in
  the fab dir, so a board whose package is a KiCad pos export and a
  distributor BOM in a folder of `fab/` had the leg skipped as if it had no
  fab files. Each role now takes its own name first, else the one
  `*bom*.csv`, `*cpl*.csv` or `*-pos.csv` (order_submit's patterns, in any
  case) in the fab dir or a folder directly in it; a `-top-`/`-bottom-pos`
  pair is read as one CPL. Two files that fit a role leave it unread and the
  report names them; `--bom` and `--cpl` name the files outright. The
  designators come from a Designator, Designators, Ref, Reference or RefDes
  column, split on commas, spaces or semicolons, and a kicad-cli range
  (`C1-C4`) is each ref in it. Another maker's file is judged on unknown and
  missing refs only: a KiCad export lists DNP parts unless told not to, so
  the DNP refs it lists go to `not_judged`, while bom_cpl's own `BOM.csv`
  and `CPL.csv` are still held to `bom_dnp_populated`. The report's
  `fab_files` says which file each role read
  (`tests/test_check_bom_sync.py`).
- `scripts/fab_export.py` gives the nets of each net tie
  (`net_tie_pad_groups`) one IPC-D-356 name where the shipped copper joins
  them (`lib/ipcd356.py` `merge_net_ties`), after the jumper islands are
  named apart. kicad-cli named them apart, and a fab's tester read the tie
  as a short. A tie whose copper is cut keeps its names, and `dfm_check`
  reports it as `dfm_net_tie_open`, which the tester can't see. A tie still
  named apart is a `dfm_net_short` with `tie` set and says how to fix it
  (`tests/test_netlist_compare.py`).
- `scripts/constraints_lint.py` knows every key the checkers read. Its
  shapes were a hand-kept copy that fell behind: one real board's
  constraints.json drew 30 warnings, each about a key some checker reads.
  `tests/_constraint_reads.py` scans `scripts/` statically for every
  constant key read off a constraints document (`d["k"]`, `d.get("k")`,
  `"k" in d`, through helpers and across modules).
  `tests/fixtures/constraints_all_keys.json` holds every path read and the
  lint passes it with no error or warning, and
  `reference/constraints_schema.md` names every key, so a new `.get("key")`
  fails a test until all three know it. `note` and `notes` are prose on any
  entry or object except the strict sections (`planes[]`,
  `length_groups[]`, `teardrops`); a `<word>_notes` key warns as unknown,
  not as a misspelling. A top-level object may be null, meaning none, except
  `enclosure`. That board now draws no warning
  (`tests/test_constraints_consumer_keys.py`,
  `tests/test_constraints_lint.py`).
- `scripts/check_ratings.py`, `scripts/parts_enrich.py`, `scripts/intake.py`
  (#2176): a rated two-net part on a line nothing gives a voltage for was
  passed over in silence. A board from outside had ten capacitors rated below
  the battery and solar lines they sit on, and the report named none of them.
  `check_ratings` now names such parts by line in `not_judged`, the lines that
  look like supplies first, and lists the lines in `lines_needing_volts`. It is
  a note, never a finding: a voltage nobody stated is not guessed. Where the
  known lines bound the unstated one, the part is compared with that bound.
  `parts_enrich.py --pcb` makes a parts list from the part codes on a board's
  own footprints, and `intake.py` runs it on import, so the ratings a shop
  lists are there to compare. A search the shop refuses is no longer cached as
  "no such part" (`tests/test_silent_pass.py`, `tests/test_parts_enrich.py`,
  `tests/test_intake.py`).
- `kc.render_env` points each unset `KICAD<n>_3DMODEL_DIR` at KiCad's own
  models beside the kicad-cli in use. With KiCad unpacked into a folder,
  KiCad drew its stock parts, but `render.py` looked for them in
  `/usr/share/kicad` only: `models_missing` listed them, and the edge views
  wrote "no 3D model in this picture" across pin headers that were in it
  (`tests/test_kc_gate.py`).
- `scripts/render.py --ray` adds a ray-traced picture of each view, drawn by
  KRB-Renderer (`scripts/lib/raytrace.py`, built by
  `scripts/lib/krb_renderer_0_2_3/build.sh`; `tests/test_ray_render.py`).
- `scripts/lib/krb_renderer_0_2_3/build.sh`: OpenImageDenoise's own libraries
  look for each other in `../lib`, so in the folder krbr reads them from they
  did not load, and every ray-traced picture came out grainy. krbr only said so
  in a log. The build now links `../lib` and stops when the denoiser would not
  load, and `render.py --ray` passes krbr's warning on in `stderr_tail`
  (`tests/test_ray_render.py`).
- `scripts/board_diff.py` draws and lists what changed between two versions of
  a board. Kelvin does both (fetched by `scripts/lib/kelvin_0_2_3/fetch.sh`;
  `tests/test_board_diff.py`). Its release needs glibc 2.35 for `hypot` alone, so
  `older_glibc.py` there lets it start on 2.34 (`tests/test_older_glibc.py`).
- `scripts/check_crystal.py` and the place gate's `crystal` family
  (`scripts/lib/crystallib.py`): a crystal over 12 mm from the chip it clocks
  (`tests/test_check_crystal.py`).
- `scripts/check_inductor_polarity.py` and `reference/polarized_inductors.yaml`:
  a coil that works one way round (an RP2350's), with its mark printed at the
  wrong end or no mark at all (`tests/test_check_inductor_polarity.py`).
  `scripts/cpl_verify.py`, `dfm_check.py`, `cpl_render.py` and
  `assembly_drawing.py` read the same table (`tests/test_cpl_verify.py`,
  `tests/test_assembly_drawing.py`).
- `scripts/check_route_style.py`: a bend drawn as short straight pieces and
  rounded corners that touch pass, and a piece wholly inside a pad or via is
  not judged. `scripts/route_cleanup.py` leaves such a bend alone
  (`tests/test_route_style.py`, `tests/test_route_snap45.py`).
- `scripts/check_silk.py`: an unfilled rectangle is its outline, so a stock
  connector body doesn't cover the pads inside it (`tests/test_checks_s5.py`).
- `scripts/order_quote.py`: a ref nobody places (a `board_feature` jumper, a
  DNP footprint) is not counted or priced
  (`tests/test_order_quote_standard.py`).
- `scripts/cpl_render.py`: the pin 1 outline is drawn over the part, not under
  it (`tests/test_cpl_verify.py`).
- `scripts/cpl_verify.py`: a diagonal no longer than its own line width is the
  joint of two outline strokes, not a pin-1 chamfer
  (`tests/test_cpl_verify.py`).
- `scripts/check_return_path.py`: a stripline with a plane on one side returns
  on that plane; the signal layer on its other side is not a missing reference
  (`tests/test_t2_returnpath.py`).
- `scripts/lib/signal_domains.py`: a latch's enable is found under the names
  KiCad's stock symbols use, with the level that part wants
  (`tests/test_signal_domains.py`).
- `scripts/design_bench.py`: a sandboxed run doesn't start when its login ends
  before the run would (`--min-login`; `tests/test_design_bench.py`).
- `scripts/check_observability.py`: DP1/DP2 and DN1/DN2 on a JLC USB-C
  receptacle count as D+ and D- (`tests/test_first_spin.py`).
- `scripts/doubts/gdt_tvs_order.py` and `inductor_saturation.py`: two more
  doubt checks, and `scripts/lib/doubtlib.py` reads their cited tables
  (`tests/test_doubt.py`).
- `scripts/route_critical.py`: a power segment that can't be full width at a pad
  with a courtyard neck rule necks there and is full width past it
  (`tests/test_route_critical.py`).
- `scripts/check_diffpair.py`: a pair with one matched terminal is reported as
  that, not as an open trunk (`tests/test_t2_diffpair.py`).
- `scripts/check_esd.py`: a pull-up to a clamped rail is not a clamp on the
  line (`tests/test_check_esd.py`).
- `scripts/check_esd.py`: a soldered-on module is known by its footprint's
  own name or its castellated pads, not by the library's name. SparkFun's Pro
  Micro RP2040 keeps its USB-C socket in a library called
  `SparkFun_ProMicro-RP2040`, so the check judged no connector on that board
  (`tests/test_check_esd.py`).
- `scripts/lib/pkgname.py`: a 5- or 6-lead TSSOP is the SC-70 body
  (`tests/test_check_fp_package.py`).
- `matinglib.soldered_edges`: a row of castellated pads is soldered down and
  has no mouth, so `check_mating`, `check_connector_fit`, the place gate and
  `render --views edge` don't call it a connector nobody judged. SparkFun's
  Pro Micro RP2040 could pass the release gate only on waivers. A row with
  plain holes beside its half-holes still needs its drawing for the fit
  check (`tests/test_connector_gate.py`, `tests/test_edge_render.py`).
- `reference/connector_mating.yaml` and `layoutimpl.WIRE_ENTRY_FAMILIES` know
  Dorabo's DB301V screw terminal size by size, since its footprints are drawn
  both ways round. A size nobody measured has no row, so `check_mating` lists
  it as not judged (`tests/test_mating.py`).

`requirements.lock`, `LICENSE` and `NOTICE` came from upstream's repo root,
and so did `docs/failure-modes.yaml` (`bench --scorecard-corpus` maps
findings to failure modes through it). `tests/` began as upstream's `tests/`,
without `check.sh` and the tests of what stayed upstream: evals
(`test_e2e_electrical`, `test_eval_sandbox`, `test_eval_writeset`), the
showcase (`test_showcase_gallery`), `LEARNINGS.md` and its triage
(`test_learnings`, `test_remediations`), the docker and CI pins
(`test_kicad_pin`), `docs/check-scorecard.jsonl` (`test_check_scorecard`)
and the vendored-copy check (`test_skill_copy_current`). `tests/conftest.py`
adds `KNOWN_FAILING`; `tests/test_workarounds.py`, `tests/workarounds/` and
`tests/test_parts_kind.py`, `tests/test_env_lookups.py` and `pytest.ini` (upstream's pytest settings from its `pyproject.toml`) are the
module's own. The plans, docker setup and design notes stayed upstream.

Everything else that's specific to the Hive is in `bin/` and `docs/`:

- `bin/pcb-flow` wraps the Hive's KiCad AppImage (kicad-cli, KiCad's python with
  pcbnew, ngspice, the 3D model loaders the render preflight looks for).
  It also builds the venv and runs scripts under Xvfb with GLX off.
- `bin/flatten-symdirs.py` exists because KiCad 10 ships its stock symbols
  as one-file-per-symbol `.kicad_symdir` folders, and kicad-sch-api 0.5.6
  can't read those. It writes flat `power` and `Device` libraries into HOME,
  and `bin/pcb-flow` points `KICAD_SYMBOL_DIR` at them.
- `bin/house-style-fallback/housestyle.sty` defines every house-style command
  on stock LaTeX, for machines without the pdf-material-builder skill. When the
  real style gains a command, `tests/test_house_style_fallback.py` names it.

