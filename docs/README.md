# Designing a board with pcb-flow in the Hive

pcb-flow is the Hive's KiCad design module. It takes a board from a written
brief to checked KiCad files and a JLCPCB fab package, or another
vendor's ([vendors.md](vendors.md): PCBWay, OSH Park, Aisler, Eurocircuits,
Seeed Fusion; their rules, files, sourcing and prices). The way through is
[playbook.md](playbook.md); the agent roles are in [`agents/`](../agents/),
the scripts in [`scripts/`](../scripts/) and their tables, recipes and
knowledge in [`reference/`](../reference/). It began as ihsan-sa/pcb-flow's Claude
Code skill ([where it came from](upstream.md)), but it isn't a skill: nothing
here is loaded by `/hwde`, and nothing needs to stay as upstream has it. This
page covers how an agent runs it inside the Hive.

## Before you start

- Run `pcb-flow check` (`$HIVE_MODULES/hive-hwde/bin/pcb-flow check --quiet`). It must
  exit 0. On first use it builds the module's Python venv in your HOME from
  `requirements.lock`, using the Hive's uv; that takes about 15 s.
- KiCad 10.0.9, freerouting 2.2.4 and KiCadRoutingTools 0.25.3 (for
  `route_critical` and route_auto's KRT finish) are the Hive's, read-only
  in `/hive/tools` (put there through a warden). Java 25 is the system's.
  `bin/pcb-flow` points the skill at that folder
  (`HWDE_TOOLS_DIR`) and the skill's `env.py` finds them all, plus KiCad's
  own python with `pcbnew`, its ngspice, its 3D model loaders and its stock
  symbols (KiCad 10's `.kicad_symdir` libraries, flattened into
  `~/.cache/hwde/symbols` on first use). If `pcb-flow check` can't find one in a
  Hive that has no `/hive/tools` (a fresh install on a laptop), run
  `pcb-flow tools`: it downloads all three into `~/.cache/hwde/tools` (about
  0.6 GB, no root, each file checked against a pinned sha256; Linux x86_64),
  and adds a Java 25 runtime if the system has no Java 25 or newer, uv if
  none is on PATH, and an Xvfb if the system has none (Debian 12's, unpacked
  from its packages, about 17 MB; with a glibc older than 2.35 it says so,
  and `sudo apt install xvfb` is the way). In a Hive that has `/hive/tools`,
  ask a warden; don't install KiCad yourself.
- In another project's test or score check (a fresh HOME, only `/work` and
  `/hive/tools` mounted, no `$HIVE_MODULES`), run pcb-flow as
  `/hive/tools/hwde/bin/pcb-flow`. That's a published copy: `pcb-flow publish <dir>`
  builds it at `<dir>/hwde` with its own Python 3.14 and the lock's packages
  installed, so it starts with no venv to build and no download, and writes
  `<dir>/hwde.version`. The copy runs the installed module's code
  (`/hive/modules/hive-hwde`, which follows main at every merge) with its own
  Python whenever it can see the module and both have the same
  `requirements.lock`, so code changes reach checks with no new publish; a
  warden re-publishes only when the lock changes. Agents see the module now;
  checks see it once the Hive mounts modules in checks (hive task
  261029-140256); until then a check runs the copy's own code. A board's dfm gate still fetches
  LCSC models from EasyEDA (rate-limited, HTTP 403) into a fresh HOME's
  cache, unless the board has an `easyeda/` folder beside its `parts.json`
  (`cpl_verify.default_cache`); commit that folder so a check needs no fetch.
- Boards go in the project you work in, under `boards/<name>/`
  (`HWDE_BOARDS_ROOT`, default `$PWD/boards`). Commit the workspace on your
  branch like any other change. Gate `--commit` isn't needed.

## Running it

- `pcb-flow <script> [args]` runs `scripts/<script>.py` with the venv python
  and the `HWDE_*` pins set. Where the playbook, a recipe or a role prompt
  says `scripts/<x>.py`, run `pcb-flow <x>`. With no X
  display it runs the script under its own Xvfb, with GLX off because H0's
  NVIDIA libraries crash Xvfb.
- `eval "$(pcb-flow env)"` puts the same pins in your shell. Its `HWDE_PY` and
  `HWDE_MODULE` (the module's root) are what a board's own generator script
  (`kicad/gen/*.py`) runs with:
  `PYTHONPATH=$HWDE_MODULE/scripts:$HWDE_MODULE/scripts/lib $HWDE_PY kicad/gen/root.py`.
  `HWDE_SKILL`, its old name, is still set to the same path for boards that
  use it.
- Parts: `pcb-flow parts_search --query ...` (or `--kind`, `--category`;
  `--list-kinds` lists the kinds) finds each part in JLC's parts list, with
  its LCSC code, stock and price (`--batch FILE|-` runs one search per line in
  a single, faster call); then `pcb-flow lib_pull --lcsc Cxxxx`
  brings its symbol (with its pins), footprint and 3D model. Run both for every
  part before the schematic; don't scrape LCSC, JLC or EasyEDA pages, which
  return empty shells or 403 from a sandbox (docs/playbook.md, P3).
- The price: `pcb-flow price_table --bom fab/BOM.csv --boards N` prints one
  table for the person: each part at JLC's listed price with a link to its
  page, every line that is still an estimate, and every part with no price.
- Before a schematic or a board goes to the person for a yes: `pcb-flow
  ignored_list --pro X.kicad_pro` lists every ERC and DRC rule set to
  ignore (marked when pcb-flow or KiCad sets it on every board), every
  excluded violation, every `.kicad_dru` rule set to ignore, and every part
  with no name on the silkscreen. Show the list with the files.
- Before a parts list or a schematic goes to the person: `pcb-flow
  parts_list_check LIST.csv --boards N --sch ROOT.kicad_sch` reads what JLC
  can sell of each part today (the listed stock can be higher) and compares
  each part's pin pitch with the footprint the schematic gives it. For a
  part JLC can't supply it prints what to offer, hand soldering first when
  the package allows. Add `--netlist FILE.net --constraints
  constraints.json` (or `--supply-v 24`) and it also flags a clamp on a
  connector line that conducts below the board's supply where the pin
  behind it is protected to more (reference/protected_inputs.yaml). Say
  "in stock" only when it exits 0.
  Before there is a design, a CSV with the columns
  `Comment,Designator,Footprint,LCSC Part #` is enough. Add the board,
  assembly, shipping and tax with `--extra "Shipping=50"` (an estimate) or
  `--extra "Cable=14.99=https://..."` (a price read on that page), and their
  money with `--currency "CA$" --rate R`. `--top 10` keeps it short.
- Part datasheets: `pcb-flow datasheet_extract --fetch boards/<name>` puts
  each parts.json line's PDF in `parts/datasheets/<lcsc>.pdf` (not
  committed; `index.json` beside them keeps URL and sha256). LCSC's
  wmsc.lcsc.com answers with a 140-byte script redirect, not the PDF;
  the fetch follows it, so don't curl datasheets yourself. Each entry gets a
  status from the PDF, written whenever `check_ratings` or the ledger reads the
  index and again only if the PDF, the MPN or the check changed (`--assess
  boards/<name>` forces it): a datasheet matches by naming the MPN or by an
  ordering table (`reference/ordering_codes.yaml`) that decodes it, else it is
  suspect; a scan with no text layer, or a sheet whose pages 1-2 print no
  part number at all, is not_judged (nothing to judge it by, its facts held
  back all the same). An entry with no PDF on disk stays
  unassessed until `--fetch`.
  A part with no `parts/<lcsc>.json` is rated from pcb-flow's own library,
  `reference/extractions/<lcsc>.json`, when it has an entry (rules in its
  README: every number cited to a datasheet page).
- A passive record (or a JST PH header) with no rating rows
  (rating_unrated): `pcb-flow rating_fill --parts boards/<name>/parts
  --write [--fetch]` (`--fetch` brings a missing datasheet first, paced and
  cited) reads the voltage, power, current and
  temperature from its datasheet PDF, citing page and table (docs/playbook.md).
- Every board with a netlist gets `pcb-flow sim_board --workspace boards/<name>
  --out boards/<name>/reports/sim_board.json`: ngspice over the board's own
  passives and discretes (KiCad 10's bundled libngspice, found by this
  wrapper), with the hand calcs a reviewer would do and a `known_unknowns`
  list. It also errors on a gate driven past its FET's Vgs rating, crystal
  caps that miss the rated load by over 10 %, and an op-amp or analog switch
  whose signal leaves the range its supply allows (#1642). Give the signal
  levels at the connectors in constraints (`line_inputs`, `input_drive`,
  `interface_levels`), or the last two have nothing to judge. A review answers each known unknown from a datasheet or states the
  margin it rests on; `pcb-flow eng_calc <calc> ...` gives the numbers a written
  margin cites.
- Every board with a power input also gets its power paths checked:
  `pcb-flow sim_inrush --workspace boards/<name> --out boards/<name>/reports/sim_inrush.json`
  (load switches against a USB PD source: inrush, a switch that conducts
  with firmware off, turn-on SOA as a peak junction temperature, hard
  reset, and a cable plugged in live: a ring over a part's limit names the
  damper to fit, out of `reference/dampers.yaml`), `pcb-flow check_power_path` (in the verify suite: the current each
  pad-track-via chain carries, against the budget, `power_paths` and the
  PD contract; and any power input or battery that reaches a load with no
  fuse, PTC, eFuse or current-limited switch in series) and
  `pcb-flow mlcc_dcbias --workspace boards/<name>` (ceramics
  at their DC bias). Put the PD contract in constraints.json as
  `"pd_source": {"contract_v": .., "contract_a": ..}` and the real current
  of each high-current run in `power_paths`; `pcb-flow soa_check` gives a FET's
  Tj for a written margin. These are what hifi-receiver-2's first-spin
  power review did by hand (its docs/review-2/power.md).
- A board with analog or audio stages gets its hand numbers from
  `pcb-flow analog_calc <calc>`: stage noise (`noise`), line levels and
  bridging (`level`, `bridge`, `damping`), coupling corners (`hpf`),
  slew (`fpbw`), op-amp phase margin into a cap load and the Riso that
  fixes it (`riso`), class-D LC filters and output power (`lc`,
  `classd`), and a SAR ADC's charge-bucket settling (`sar`).
  `pcb-flow analog_verify` re-proves each one against ngspice.
  netlist_audit errors on an op-amp/comparator/in-amp input with no DC
  path for its bias current (`opamp_input_no_dc_path`), and warns on one
  held only by a connector and on a reverse-biased electrolytic
  (`polarized_cap_reverse`). Which rules of thumb held up, which are
  folklore, and the ngspice traps (`x^3` drops the sign; THD needs a
  max timestep) are in
  [reference/ingest/analog-audio.md](../reference/ingest/analog-audio.md).
- To check a schematic before any layout, run `pcb-flow prelayout
  boards/<name>` (or a `.kicad_sch`, or a `.net` alone, without ERC). It runs
  ERC, the checks that read the netlist and the board's documents, the
  circuit simulations (`--no-sim` leaves them out), and the verify checks
  that judge parts and nets: those run on a board with nothing placed, made
  from the netlist in a temporary folder. It lists what it found, which
  checks had nothing to judge, which did not run and why, and which wait for
  a placed or routed board; `--list` prints the checks. Exit 1 means an
  error, 2 that a check failed. A clean run doesn't replace `pcb-flow doubt`
  or the schematic reviewer (#2237).
- netlist_audit's datasheet-table rules (pin states, MCU pins, I2C
  addresses, pin leakage, I/O levels, supply ratings) only know the
  parts in their `reference/*.yaml` tables. Add a part with `bin/hwde
  part_rows PART --pdf DATASHEET.pdf`: it drafts rows from the PDF, each
  with a `cite` (page, table and a quote), and lists the pages an
  address table or AF matrix is on as leads. A reader fixes the draft,
  and `bin/hwde part_rows --verify reference/*.yaml --pdf ...` checks
  every quote is on its cited page and table and every cited number is
  in its quote before the part gets `verified: true`. Until then a
  finding that needs the row is reported as not judged, not as a fault.
- Five netlist_audit rules catch faults a schematic can carry past ERC
  (#2236): a net named SDA, TX, MOSI ... on an STM32 pin that has no such
  function in KiCad's own symbol (`mcu_pin_function`); a linear regulator
  whose lowest input leaves less than its dropout (`ldo_dropout`, rows in
  `reference/ldo_dropout.yaml`; it reads `voltages[].min` and
  `power[].loads` from constraints when they are there); an op-amp whose
  only feedback goes to its + input (`opamp_feedback_to_plus`); a relay,
  solenoid or motor switched by a transistor with no flyback path
  (`flyback_missing`); and more than 10 uF straight on a USB device's VBUS
  (`vbus_bulk_cap`). The report's `ldo_dropouts_unlisted` names the
  regulators the table has no row for.
- netlist_audit warns when a transistor's circuit fits only with two of its
  pins exchanged (`transistor_pins_swapped`): a gate or base straight on the
  source's or emitter's rail, an NPN's collector on ground, or the load on
  the gate and the drive on the drain. It reads the symbol's pin names, so
  the names have to be there and the part's value has to say N or P. A
  source and drain exchanged between two supplies isn't caught, because a
  reverse-protection FET looks the same.
- netlist_audit warns when a diode or a polarized capacitor is drawn
  backwards (`part_backwards`): for example a boost diode that points at the
  switch node, a supply with only a diode's anode on it, or a capacitor with
  its + on ground. It needs the diode's pins named A and K (or C). LEDs, zeners and
  TVS parts are left out.
- `netlist_audit` also warns when a chip is on only part of a serial bus
  (`bus_incomplete`): on SCL and not on SDA, on both SPI data lines and not on
  the clock, or a flash with a data pin that goes nowhere. It pairs nets by
  name, so give both lines of a bus the same prefix.
- `netlist_audit` also warns when a line needs a pull resistor and has none
  (`pull_missing`): an ESP32's EN, a power-good output another chip reads, or
  a 74-series buffer's output enable set only by an MCU or FPGA. It says
  nothing about sleep, reset and chip-select lines set only by an MCU, so
  check those against the datasheet.
- `netlist_audit` also warns when a charge amplifier has an X7R, Y5P or other
  high-permittivity ceramic on its input (`charge_amp_dielectric`). These are
  piezoelectric, so vibration reads as signal. Write the dielectric in the
  capacitor's value or part number, or the check can't see it.
- `netlist_audit` checks which pads of a 4-pad push switch are joined inside
  it (`switch_terminal_pairing`). The pairs are in
  `reference/switch_pairs.yaml`. A switch that isn't there gets the warning
  `switch_pairing_unverified`: look at the contact diagram in its datasheet
  and add a row.
- `netlist_audit` also warns when a microcontroller's reset pin has no
  capacitor (`reset_cap_missing`), when a tantalum or electrolytic capacitor
  has the plain symbol (`polar_cap_symbol`), and when an encoder or Hall line
  from a connector has no pull-up (`offboard_input_floating`).
- A linear charger with a row under `chargers` in
  `reference/source_limits.yaml` adds the charge current its resistor sets to
  the USB port's load (`vbus_over`). The same rule warns when a USB-C socket
  with only its two 5.1k resistors feeds a net whose constraints `power`
  `current_a` is over 0.9 A, unless a chip reads the CC pins or a PTC holds
  the draw to 0.9 A (#1662).
- `netlist_audit` also warns when an enable pin's only pull holds the part off
  and nothing else drives the line (`enable_held_off`), such as an ESP32's EN
  pulled to ground. The same fault on a reset pin is the error
  `idle_pull_asserted`; a debug probe's connector doesn't count as a driver
  there.
- `enable_held_off` also covers an enable input tied straight to its off
  level, and a 74x245 or 74x3245 whose pin 19 is tied to a supply.
  `idle_pull_asserted` also warns when a chip select or a shared I2C line that
  a chip drives has its only pull to ground.
- `netlist_audit` also warns about nine wiring faults that ERC passes (#1639).
  On any board: a transistor's gate that only a gate-driver chip holds
  (`gate_pulldown_missing`); a chip's D+ and D- on nets that nothing takes as a
  pair (`diffpair_pins_unpaired`); an analog, reference or PLL supply pin
  straight on a digital chip's supply (`analog_supply_unfiltered`); an X5R, X7R
  or Y5V capacitor on a crystal or in an RF match (`tuning_cap_dielectric`); an
  Arm chip whose SWDIO or SWCLK no probe can reach (`debug_access_missing`);
  and an open-drain interrupt, alert or fault line with no pull-up
  (`irq_line_floating`). On an STM32, from KiCad's own symbol: an analog net on
  a pin with no ADC (`mcu_adc_channel`), a bus spread over two serial blocks
  (`mcu_periph_split`), and two buses that need the same block
  (`mcu_periph_clash`). If firmware makes the bus in software or only reads a
  pin as high or low, state that pin in constraints `pin_modes`. The dielectric
  has to be in the capacitor's value or part number.
- `netlist_audit` also checks what an ADC pin gets (#1639). `adc_divider_range`
  warns when a divider or thermistor goes above the ADC's reference at the top
  voltage's `max` in constraints `voltages`, or uses under 20% of its range. It
  takes a thermistor as 3950 K from 0 to 85 C where nothing says otherwise, and
  the warning says so. `rc_corner_vs_band` warns when the RC filter before an
  ADC, op-amp or comparator pin starts to cut the signal. It needs the signal's
  highest frequency, so add the net to constraints `analog` with `band_hz`.
- `netlist_audit` also looks at what a buck can put on the parts it feeds
  (#1639). `rail_no_ov_cutoff` warns when one failed feedback resistor would
  put the buck's input on a connector or a microcontroller, and no eFuse with
  its overvoltage pin set, clamp or crowbar is in the way.
  `sense_idle_branch_high` warns when a regulator senses at the end of one
  branch and so lifts the branches that draw nothing over their limit. Give
  the limit as `max_v` on the rail's constraints `power` entry; without it the
  first rule takes 1.3 times the rail and the second says it can't judge.
- `netlist_audit` also judges a supply that a DAC or a filtered PWM pin sets
  through its feedback pin (#1662). `fb_dac_fails_high` warns when the output
  with the DAC dead at 0 V is over the rail's `max_v`. With no `max_v` it
  takes 1.3 times the rail, or 1.3 times the lowest output the DAC can set.
- `analog_input_on_digital_net` is an error when an ADC's, amplifier's or
  comparator's input shares a net with an SPI, I2C or audio data pin, or with
  a net named for one (#1662).
- `netlist_audit` also follows a comparator's feedback resistors (#1595).
  `comparator_feedback_on_sensor` is an error when one lands on a net with a
  thermistor or one an ADC reads, because the reading then steps each time the
  output switches, and when the output moves the - input further than the +
  input, because the comparator then oscillates near its threshold. With known
  supplies it prints both trip points. The cure is a resistor between the
  sensor and the input, with the feedback on the input's side. A step under
  0.5% of the output's swing is left alone. Waive one you meant.
- The checks that read a netlist take the `.net` beside the board when there is
  one. `verify_all` warns when that file no longer joins the same pins as the
  board (`netlist_stale`): export it again with `kicad-cli sch export netlist`.
  A renamed net doesn't count.
- A board that runs firmware gets `pcb-flow check_fw --board boards/<name>`,
  run at every schematic change, not first at bring-up. It runs hive-fw's
  `fw constraints` (with `fw pins` inside it) for each firmware target whose
  board is this one in fw's `targets.json` (or `--target`), reading the
  firmware beside the board in your checkout. It reports fw's own problems
  with fw's code (PIN-NET a firmware pin on the wrong net, STRAP-0/2/12 a
  strap pulled the wrong way at reset, BOARD-* the module's flash or
  PSRAM) and the ones only the board side can see: the ESP32's supply
  budgeted under the radio's peak current in `constraints.json`, an
  input-only GPIO 34-39 nothing drives or pulls, and an I2C line with no
  pull-up. For any STM32, ESP32 or nRF it also reads which external clock the
  firmware (`firmware/<board>/`) or constraints `mcu_clocks` turns on, and
  errors when no crystal or oscillator reaches that pin (#1643).
  Its `targets[].needs` are what
  a netlist can't settle (antenna keep-out, address straps); weigh each.
  Exit 0 pass, 1 problems, 2 when an ESP32 board's fw (one with
  `constraints`) isn't found: it looks at `--fw`, `$HWDE_FW`, then the fw
  module's `bin/fw` (named hive-fw or fw) in `$HIVE_MODULES` or beside this
  module. A board with no ESP32 and no `--target`, or one that no target
  names, passes with `nothing_to_judge` and needs no fw. A check sandbox
  sees no fw, so on an ESP32 board it is an agent's check, not a per-PR one.
  It also judges the module against the firmware the board's
  `requirements.md` names (or `--requirements`), with no fw at all:
  `reference/esp32_fw_needs.yaml` says what each needs (squeezelite-esp32
  4 MB PSRAM, cspot none, a Bluetooth A2DP sink a chip with Classic BT),
  each row quoted from its source. "Spotify Connect" on an
  ESP32-WROOM-32E-N4 is `fw_module_need` (error), suggesting the
  ESP32-WROVER-E-N8R8; a module whose PSRAM its value doesn't say is not
  judged. The verify suite runs it as `--pcb` (this part only, never fw);
  with `--board` and a firmware named, a missing fw or target is not judged,
  not exit 2.
- Start from `pcb-flow task_router --task "<the ask>" --workspace boards/<name>`
  and follow its recipe (`reference/recipes/<verb>.md`). The whole pipeline
  is `full-run`.
- The playbook's roles run as helper agents: `hive agent spawn --role worker
  --brief @<file>`, or your harness's own subagent tool for a short
  read-and-report role ([playbook.md](playbook.md), "Agent spawn template").
  Give each one its role prompt (`agents/<role>.md`), the workspace paths, and
  the `pcb-flow` command line in place of the venv python. Record each spawn with
  `pcb-flow state spawn`. Reviewers always get fresh context.

## Documents: the design doc and the board guide

`pcb-flow report_gen --workspace boards/<name>` builds the board's design doc
(`--kind highlight` and `--kind full` the shorter and longer ones), and the
`board-guide` agent writes the owner's guide. Both are set in the
pdf-material-builder skill's house style. `bin/pcb-flow` finds that skill in
`~/.claude/skills/`, then `/opt/pdf-material-builder` (where this machine has
it), then `$HIVE_PROJECTS/pdf-material-builder`, and `pcb-flow env` prints it as
`HWDE_PDF_MATERIAL_BUILDER`. Where none is installed, `HWDE_HOUSE_STYLE` points
at the module's plainer stand-in (`bin/house-style-fallback/`), so report_gen
still builds the PDF rather than stopping at `--tex-only`, and the guide is
built with lualatex directly and skips the skill's style check. The stand-in
has every command of the house style, so a guide written with the skill also
rebuilds on a machine without it.

report_gen reads each stage's report from the name the recipes give it
(`reports/verify_all.json`, `reports/fab_export.json`, `reports/bom_cpl.json`,
`reports/gate-dfm.json`). It also takes the names earlier runs used:
verify_all's own `reports/checks/summary.json`, `verify-summary.json`,
`fab-export.json`, `bom-cpl.json` and `dfm-gate.json`.

It also holds the documents to the layout: a pin table in `requirements.md`
or a connector's pole list that disagrees with the pads is a violation
(exit 1), and a part number that `parts.json` does not have at that refdes is
a warning. `doc_check` in its payload lists each one with its file and line.

## Checkpoints are reports, except two looks at the board

pcb-flow's checks are tools you run, not a stage machine: `set-phase` warns
instead of refusing (except into routing before H3's scores pass, below), the fix-loop and cross-stage budgets count past zero
(`over: true`), `board_init` notes a fixed outline instead of refusing it, and
release (`attest.py`) needs the gates passed, not the person's sign-off. Going
past a default is your judgment; record why with `pcb-flow state decision`.

H1 (architecture) and H2 (schematic) are reports you write and keep going. H3
(parts placed, before routing) waits for the tools: `pcb-flow picture_stop` runs
`place_judge.py`, routing starts when every score passes, and the person looks
at the pictures when they have time. H4 (routed, before an order) waits for
their answer (docs/playbook.md, "Picture stops"). Beyond those, bring the
person only what is theirs: waiving an error-severity finding on a board that
will be built, a cost or feature trade the brief didn't settle, and the order
itself (H5, money). That goes as a short
packet to the project's lead: the files to read on your branch, a digest of 10
lines or fewer, and the exact question with your recommended answer; the lead
puts it to the person. Don't use a warden request for it, and, H3 and H4
apart, don't wait on it: carry on with your recommendation, say so in the
packet, and rework if the answer is no. Record answers with `pcb-flow state human` (a rejected H4 blocks
release until reworked).

## Know what the board doesn't know

Every board keeps `ledger.json`: each fact its design relies on (per BOM code:
JLC stock, the part JLC will really place, whether JLC still sells it; per
part: pin ratings, pinout, footprint), verified with its source and date,
failed, or unknown. A rating compared with a distributor's or a package table's
number, no datasheet read, is listed, and that doesn't stop an order. The checks fill it in as they run, and one that can't
tell writes unknown. `bin/pcb-flow ledger report --workspace <ws>` lists the gaps.
`bin/pcb-flow ledger set ... --source "..."` records a fact you checked yourself;
verified is refused over a suspect or placeholder datasheet unless
`--force "why"` says why.
A board isn't ready to order (attest refuses, order-ready drops) while any
fact is failed or unknown. Stock is good for 72 hours, so run
`bin/pcb-flow stock_check --workspace <ws>` right before the order packet; the
person's flow is "I order it, it arrives, I plug it in", with no surprise at
JLC's BOM review. A row JLC is short of or doesn't know, whose MPN a
distributor holds, comes back `global_sourcing` (exit 3): JLC can buy it in,
at 9-20 business days and a one-hour, no-cancel payment, or you consign it. A BOM bought by MPN (a US-sourced one, no LCSC column, no
DigiKey or Mouser keys) is checked with `stock_check --mpn --bom <BOM.csv>`
against the distributor pages that answer without a key; a row no page
answers for is not judged and blocks, never "in stock".

## Checklists count without the person's sign-off

A coverage checklist (`reference/knowledge/checklists/<id>.yaml`, or one a
research task drafts under `<ws>/research/checklists/`) says which knowledge
classes a block needs before pcb-flow claims it knows enough to design one.
Upstream, a checklist counted only once the person approved it. Here a
checklist also counts once an independent agent has ruled it:

    bin/pcb-flow checklist_verify packet --checklist <id> --packet <dir> --key <file>
    # spawn agents/checklist-verifier.md (fresh context, not the checklist's
    # author) on <dir> only; it writes a verdicts JSON
    bin/pcb-flow checklist_verify rule --checklist <id> --packet <dir> --key <file> \
        --verdicts <its JSON> --write
    bin/pcb-flow checklist_verify status        # which checklists count, and why not

The packet hides the checklist among at least three planted mutants of it: a
required class dropped or swapped, an unrelated class added, a number in a
note changed. The ruling counts only when the verifier names every planted
fault for the reason it was planted and calls the real checklist sound. Each
required class must also rest on an active record that holds the class and
applies to the checklist's own blocks, or on a cited source file that exists.
`rule` checks that itself rather than taking the verifier's word. A verifier
that misses one planted fault proves nothing, so its whole ruling is refused.
`--write` sets the checklist to `verified` with a `verification` block pinned
to a digest of what it decides (applies, requires, sources). Coverage then
counts it as it counts an approved one, at any floor up to `approved`. An
edit to what it decides breaks the digest, and the checklist reads draft
again until it is ruled again. The person's `approval` still works and still
ranks above this.

Planted faults don't catch a verifier that diffs the items and votes on the
majority. The basis check does, because it is mechanical.

## Works first time, watches itself, brought up by the Hive

The person, 10-28: they give the spec, order the board, plug it in, run one
script and leave it; the Hive brings it up, updates its firmware, tests it
and tells them when it is ready. "This should be the flow for all board
designs." Take it as far as each board needs, and record how far:

- Design the board to see itself (`reference/self-observation.md`): rail
  dividers into spare ADC pins, status pins to GPIO, output loopback taps, a
  USB console. `bin/pcb-flow check_observability --workspace <ws>` lists each
  rail as self / test_point / blind, each PG/FAULT/INT as watched or not, and
  each LED with what lights it (no_indicator: a board with none).
- Before the order, a first-spin review (`reference/first-spin.md`): one
  `domain-reviewer` per domain, every margin a number, contingencies on the
  board, every blocker and major answered. `bin/pcb-flow first_spin --workspace
  <ws>` says what is still open and merges the tools the reviewers wanted;
  file those to hive-pcb-flow.
- Doubt the board (`reference/doubt.md`, `agents/doubter.md`): `bin/pcb-flow
  doubt ask|add|fact|run|dispose|status|promote --workspace <ws>`. The
  agent forms its own questions about how this board could fail, writes a
  check for each under `<ws>/doubts/checks/`, and closes every unknown with
  a cited fact; general checks are promoted into `scripts/doubts/`, which
  every board is asked.
- Boards in hand: the `bring-up` verb and `reference/remote-bringup.md`.
  `bin/pcb-flow state bringup --workspace <ws> --results bringup/results.json`
  closes it with the measurements (a project bench's session.json converts);
  a bare `bringup_passed` is refused, and `bring-up-passed` cites the file.

hifi-receiver-2 is the first instance (its `docs/review-2/`, `docs/remote.md`
and `bench/`).

## Every board gets its own docs

A board's `README.md`, at the root of its workspace, says what the board is,
the design decisions and why they were made, how to rebuild and re-check it,
and how to test a built one. It has to make sense to someone who has never
heard of pcb-flow. Write it when the run starts and keep it current at every
stage: a decision recorded in `state.json` belongs in the README the same day.
A run isn't finished until its README matches the board.
[`boards/hwde-led-test/README.md`](../boards/hwde-led-test/README.md) shows
the shape.

## Be critical of the tools

The module improves the way the rest of the Hive does: by changing it, not by
working around it. When a script, check, prompt or recipe gets in the way or
gets something wrong (a false finding, a missing case, an agent role that left
out a field, a path that only works upstream), note it with the file it lives
in. Fix it in this module if it's small and yours to make. Otherwise file it
as its own change: `hive agent brief --project hive-pcb-flow --title ...
--done ...`. Board-local workarounds are the failure mode. List what you hit
in your account.

Every run ends with this as a step, not a hope: the upkeep step in
[upkeep.md](../reference/upkeep.md) has the board fix or
generalise a tool it used, build or file the one it wished for, and write the
lesson, and `scripts/upkeep.py check --workspace <ws>` fails the run close
until it has. What pcb-flow can compute or check is listed in
[eng/CAPABILITIES.md](../eng/CAPABILITIES.md) (`bin/pcb-flow capmap --write`
regenerates it; CI fails while it is stale), grouped by general parent. A new
tool names its parent and has a known-answer test
([agents/tool-reviewer.md](../agents/tool-reviewer.md)). Across boards,
[agents/gap-miner.md](../agents/gap-miner.md) ranks the tools still missing and
[agents/requestion.md](../agents/requestion.md) questions one that exists.

A fix to a script goes in with a test under `tests/` (run them with
`eval "$(bin/pcb-flow env)"; $HWDE_PY -m pytest -q tests`), and a line in
[upstream.md](upstream.md) so an update from upstream keeps it.

A workaround you can't avoid gets a row in [workarounds.md](workarounds.md)
naming the gate steps it touched, and a probe in `tests/workarounds/` that
exits 0 while its cause stands. The test (`bin/pcb-flow test`) fails while a row
and its probe disagree. A shim in `bin/pcb-flow` checks its row (`wa <id>`), so
it runs only while it's listed. When you fix a cause, its probe starts exiting
10: take the workaround out, delete the row, and keep the probe as a guard.

The score (`bin/pcb-flow score`, [score.md](score.md)) doesn't read that table:
it re-runs the gates on the boards pinned in `pinned/`, with every shim off,
and counts what they find plus each board-local stand-in script. A fix in
pcb-flow that clears a finding on those boards raises it at once. When a product
board you build in another project drops a stand-in script or changes in
another way worth measuring, re-pin it: `bin/pcb-flow pin <board> --from <clone>
--commit <sha>`, classify any new script in `pinned/<board>.json`, run
`bin/pcb-flow pin --digests`, and name the commit in the commit message.

Research is held to the same standard: a paper is a lead to check, not a
fact. `pcb-flow papers` ([research/README.md](research/README.md)) follows the
topics in `reference/research/watch.yaml`. It keeps every paper it has seen
in `reference/research/papers.yaml`, reads only legitimate open copies (the
rest go on the person's list, [research/paywalled.md](research/paywalled.md)),
and gives each claim pcb-flow's own verdict, with the test that reached it. Only
claims pcb-flow reproduced become [guidelines](research/guidelines.md). When
`pcb-flow papers due` lists topics, scan them; when a design leans on a rule of
thumb nobody has checked, add a topic.

Record each run's wall time per stage (the `phase` events in
`state.json` history) and the gate attempts and fix loops per gate. That way
a later board shows whether the module got faster or cleaner.

## Stackup copper

`check_stackup` (verify suite, #728) reads the board's stackup block as written.
It fails a copper layer outside 0.009 to 0.21 mm (0.25 to 6 oz) and F.Cu and B.Cu
that differ by over 0.05 oz, the tolerance `order_submit --api-create` refuses at,
since an order's copper weight is one value for both outer layers. A board with
no stackup block is nothing to judge, not a pass. What a fab offers stays with
`dfm_check`.

It also compares the three thicknesses a board carries (#745): the stackup's
layer sum, `(general (thickness))` and `fab/quote.json`'s `spec.thickness_mm`.
Any pair over 10 % apart (of the larger) is an error. 10 % is over twice the
spread of 47 of 48 boards (4.4 %: mask and silk make the sum 1.674 against 1.6).
`order_submit --api-create` takes the stack sum as the board's thickness when it
and the general thickness are over that apart, since the layers are what is built.

`--api-create` holds the quote's `thickness` to the same rule: within 10 % of the
larger of quote and board, not 0.005 mm. A fab quotes the laminate's nominal
(1.52 for RO4350B 60 mil, 1.6 for FR-4, about +-10 %), so a corrected
rf-kit-ro4350b (stack 1.6, quote 1.52) orders, and a quote of 1.0 against 1.6
is refused (#753). Mask and silk layers must be 0.005 to 0.05 mm
(`mask_thickness_range`, `silk_thickness_range`); the 48 boards' mask is 0.01.

## Straps, reset states and the antenna

Two verify checks do what the first-spin review of hifi-receiver-2's boards
did by hand (its `docs/review-2/digital.md`, DIGITAL-1/2 and 18/19), on
every board:

- `check_straps` resolves each strapping pin of an MCU (ESP32, -S3, -C3)
  from the board's netlist at power-on and on an MCU-only reset: external
  pulls, the internal pulls of attached parts, series resistors, an
  oscillator's output while its enable reads high or floating, and an IO
  expander whose outputs hold through the MCU's reset. It fails a strap that
  can read the wrong level, a mid-band level or a clock, and an expander pin
  whose pull fights an external one. What each part does at reset is in
  `reference/reset_states.yaml`; a pin it doesn't know is a warning naming
  the pin. Add the part (with its datasheet) rather than ignoring it.
  It also works out the resistance on a pin that a resistor to ground sets
  (a USB-PD sink's CFG pin; the legal values are in the same file, under
  `set_pins`) for each solder jumper on it, and warns when bridging one with
  the default resistor still fitted, or taking the default off with none
  bridged, gives a value the datasheet has no setting for.
  And it warns when nobody could get at the pin that enters an MCU's
  bootloader (`boot_entry_unreachable`) or its reset (`reset_unreachable`):
  no switch, jumper, connector pin, test point, or USB-UART DTR/RTS circuit
  on the net or one resistor or diode away. A reachable debug port stands in
  for the boot pin, not for reset. Which pins those are is each family's
  `way_in` line in the same file; a family without one isn't judged.
  `check_pinouts` looks at the debug header itself: on a 10-pin Cortex or
  TC2030 SWD header, a supply pin that is open (`debug_vtref_open`) or on a
  rail at other volts than the MCU's (`debug_vtref_rail`) is an error,
  because the probe takes its signal level from that pin.
  Two more tables in that file hold what a chip assumes before anything has
  written its registers. `pd_straps`: a TPS25750 or TPS25751's two ADCIN
  dividers are decoded to the mode they pick, and a pair the datasheet
  doesn't list, or a mode it gives for another board (one with no EEPROM, or
  with a host that runs the charger), is a warning. `sense_reset`: a BQ257xx
  charger whose sense resistor isn't the value it assumes from power-on is a
  warning; if firmware writes the bit first, say so in a waiver.
  `pd_strap_voltage` works out what a USB-PD sink's strap asks a charger for
  (CH224 CFG1-3 or its set resistor, CH221K CFG, HUSB238 VSET, IP2721 SEL)
  and is an error when that isn't constraints `pd_source.contract_v`, or the
  volts in its supply net's name (`VBUS_20V`). With neither stated, the
  report says what the chip asks for. A set resistor the datasheet doesn't
  list is a warning.
- `check_reset_drive` builds beside it with the same resolver: every FET
  gate, BJT base and part enable (EN, ON, SHDN, SDZ...) an MCU pin reaches,
  directly or through one resistor, must sit at its off level at power-on
  with the pin undriven. A floating FET gate or a mid-band enable fails, a
  floating enable or base warns (the part may pull it), and a load on a pin
  the chip itself drives during power-up (`glitch` in reset_states.yaml:
  the ESP32-S3's GPIO1-17 low for ~60 us, its USB_D+ high for up to
  ~170 ms, U0TXD's boot log) fails whatever pull it has. Pins the chip
  pulls at reset stay check_straps' `load_on_at_reset`.
- `check_antenna` finds a module's PCB antenna end from its footprint (the
  body beyond the pad field), and fails copper of any kind under it on any
  layer. It warns when the end is more than 1 mm inside the board edge, or
  copper starts less than 15 mm beside it. The modules are in
  `reference/rf_modules.yaml`; a board can name its own in constraints.json
  (`"antennas": {"U7": "pcb"}`).

On hifi-receiver-2's main at 66891e8, `check_straps` fails core's GPIO0
(the 50 MHz oscillator's OE at 1.65 V from the TCA9555, and held through an
ESP32 reset) and six of its expander pins, and `check_antenna` fails core's
U7 (GND or +3V3 fill under the antenna on all four layers). lite-main
passes both, with warnings: 2.2 mm cleared beside the antenna, and ES8388
MCLK on GPIO0 with no known reset state.

## Signal integrity

`check_si` (verify suite) finds the nets that need signal-integrity care by
interface rather than by declaration: oscillator and MCU clocks, RMII, I2S,
SPI, USB, Ethernet MDI and crystal nets, by name and by what drives them (an
oscillator part on the net or behind its series resistor makes a 1 ns edge,
an MCU pin 2 ns). Two nets named like a fast pair that no class fits
(`J1_DP` / `J1_DN`) are named in `not_judged`. For each it solves the board's own stackup (the field
solver in `lib/impedance.py`) for Z0 and delay, and holds the net's longest
pad-to-pad path against its critical length, t_rise / 6 (Johnson). Past it
the net is a transmission line, and:

- a clock with no series resistor is `si_unterminated_clock`, and one whose
  resistor plus a ~20 ohm driver misses Z0 is `si_series_mismatch`;
- two long parts of the net more than 0.10 apart in reflection coefficient
  are `si_impedance_step`; a declared `z0_ohm`, or a pair's standard Zdiff
  (USB 90, 100BASE-TX 100), missed is `si_impedance_target`;
- the net goes through `check_return_path`'s corridor and return-via tests
  with its own rise time (findings keep that check's kinds).

Whatever the net's length, a branch that leaves its longest pad-to-pad path
and dead-ends more than t_rise / 6 away is `si_stub_long`, unless it ends in
a terminating resistor. A class-D amplifier's outputs are also held against
its own audio inputs: more than 1% of the input's peak signal coupled in is
`classd_aggressor` (`lib/classd.py`; `si.classd_input_v` sets the signal).

Every fast net is also an aggressor: each near-parallel neighbour on its layer
is solved as a coupled pair (`impedance.coupling`: Bogatin's kb and kf from
the even and odd modes). So is one on another layer wherever no pour lies
between the two (`impedance.lc_layers`, a 2x2 L, C of the two traces between
the planes really there), and what one net picks up on several layers adds up.
The plane is the nearest pour above and below at each point, however many layers
off, so a run over a cut-out is solved against the pour under the cut-out, with a
wider search to match. A run with no pour on either side is named in
`not_judged`, and its figure is "at least": what it would couple if the layer
next to it were poured. Z0 and delay follow the pours too, bridging gaps under
2 mm such as a via's antipad.
NEXT and FEXT over the coupled run are held to
5% of the swing for a digital victim and 1% for an analog one or a crystal
(`si_crosstalk`). Declared `diff_pairs` with a rate of 1 Gb/s or more, an edge
or an `f_max_ghz` are judged pair to pair instead (`lib/pairxtalk.py`): all four
wires are solved together, and NEXT and FEXT at the lane's top frequency are
held to -30 dB each and -26 dB summed (`si_pair_crosstalk`; `crosstalk_db`
overrides). Pads, vias and connectors aren't in it, so FEXT can read 3 to 6 dB
under a full-wave solve. A declared pair it can't judge is named in
`not_judged`. RMII's halves are held to 10% of their 20 ns interval in
flight-time spread (`si_skew`). The report lists every SI net's length,
delay, Z0, critical length, termination and worst neighbours, pass or fail.
`constraints.json` `si` declares, corrects or ignores nets
(`reference/constraints_schema.md`).

The three worst crosstalk estimates are also simulated (`pcb-flow sim_si --pcb B
--xtalk --aggressor A --victim V` runs one by hand): both nets' routed paths as
T lines and coupled sections with a 2x2 L, C from the same field solver, the
driver's R and any series R behind a ramp, the receiver's R and C at the far end
(`si_crosstalk_sim`; `crosstalk_sim` holds estimate vs simulated). Without
ngspice the estimates stand and `not_run` says so.

On the pinned boards it finds core's I2S_BCK (98 mm from the ESP32 to three
converters with no series resistor), three core B.Cu runs over In2's +3V3
plane where tracks on In2 cut it right under them, and lite-main's I2S_DOUT
0.13 mm from BCLK for 47 mm on a 2-layer board. The planted fault
`si-unterminated-clock` stretches usbbuck4's MCO past its critical length;
`si-layer-below-clock` lays a track on the layer next to it.
`si-pair-beside-pair` runs two 25 Gb/s pairs side by side, and
`si-beside-plane-gone` cuts the plane away under two tracks that pass over it.

## Length-matched groups (DDR)

`check_length_groups` (verify suite) holds groups of nets to a reference
length, the way DDR layout rules are written: a byte lane's data and mask
within +/-0.635 mm of its DQS, address/command within a window of the clock.
Each net's length is its copper path between its two farthest terminal pads
(a stub or test-point branch doesn't count) plus the via barrel wherever the
path changes layer, from the board's stackup: the barrel below the exit
layer is a stub and isn't counted. `constraints.json` `length_groups`
declares the groups: `nets` (globs), `ref_net`/`ref_nets` (else the group's
longest member), `tol_mm` or `window_mm`, and `max_mm`, `min_mm`,
`not_longer_than` bounds (`reference/constraints_schema.md`). Each mismatch
(`length_group_mismatch`, `length_group_bound`) says how much the net needs;
an unrouted or open member is a warning, and a board with DDR-named nets but
no groups warns that nothing was matched. route_cleanup's snap and
route_improve leave every net a group names as routed.

`route_tune` (P7, after the snap) lengthens the short ones: trombone bumps on
the straight runs of each single-ended member's measured path, legs three
track widths apart, the tallest that clears the board's clearance and edge
rule, until the net sits in the middle of its range. It measures with the
check's own function, so what it tunes to is what verify judges, and works
on any copper (Freerouting's, KRT's, hand-routed). KRT's own matcher
(`route.py --length-match-group`) tunes only nets it routes in the same run,
and only to the group's longest. A net that is too long and a run with no
room are reported, not forced; DRC that grows rolls the board back.

Diff pairs (#476): a pair in a length group gets coupled bumps on both legs
(the inner bump nests inside the outer one at the pair pitch, so both gain
the same and the skew stays), and any pair over its skew gets bumps on the
short leg next to the bend that built the skew, facing away from the
partner and low enough that the leg stays coupled. `check_diffpair` judges
the running skew too (`diffpair_phase`): P's trunk is sampled every 0.1 mm
against the point of N's trunk abreast of it, and a stretch over
`max_phase_skew_mm` (default `max_skew_mm`) lasting `phase_window_mm`
(else `rise_ps`/10 as distance, else 5 mm) is flagged even when the end
skew is 0 (+1 mm at one bend, -1 mm at the next).

`check_ddr_timing` (verify suite, #487) turns the same paths into time and
puts them in a budget, as a memory-interface timing report does. Each
track's delay comes from the field solver's eps_eff for its layer and width
(check_si's line model); a pair's reference is the mean of its legs. The
constraints `ddr` block names the controller and DRAM, the rate and which
length groups are byte lanes (`dq`, members vs their DQS), address/command
(`addr`, vs CK) or strobes (`dqs`, vs the CK group). The DRAM's base
tDS/tDH/tIS/tIH come from `reference/ddr_timing.yaml` (Micron 4Gb DDR3L Rev. P,
with the slew-derating tables, interpolated bilinearly) and are referred to
VREF, which reproduces every "VREF @ 1 V/ns" row in Micron's Table 58 but
one, a misprint. The controller terms are what NXP still publishes for the
i.MX 6ULL (pad tSKD 100 ps, 400 MHz max; NXP dropped the MMDC output window in
datasheet Rev. 1.1) plus its write calibration (the lane is re-centred) and
write leveling (DQS can only be delayed, so DQS must not reach the DRAM after
CK). Each group reports setup and hold margin in ps with every term, the
read eye left at the controller, tDQSS, and the leveling margin. Findings:
`ddr_setup_violation`, `ddr_hold_violation`, `ddr_dqss_violation`,
`ddr_leveling_out_of_range` (a warning while the 6ULL's leveling range is
unverified), `ddr_rate_over`, `ddr_part_unknown`, `ddr_slew_clamped`,
`ddr_unrouted`. At DDR3L-800 the budget is wide (about 270 ps of setup on a
matched lane), so a single DQ 15 mm long still passes timing and only
check_length_groups' HDG window flags it; at DDR3L-1600 without calibration
the same fault is a `ddr_setup_violation`.
## Repeated channels: lay out one, stamp the rest

A board with N identical channels (one sheet instanced N times: an 8-input
DAQ, per-cell balancers, per-port ESD, the L and R amps) gets one layout.
`constraints.json` `channels` names the source channel and its targets (by
sheet instance, or ref lists) and the transform: a grid pitch, or explicit
offsets with a 0/90/180/270 turn. `place_replicate --stage place` (P6, after
the source channel is laid out) puts every target's parts where the
source's land under the transform and locks them; `--stage route` (P7, once
the source is routed) copies its tracks and vias with each net mapped
through the pad table (the source's MID becomes the target's MID, GND stays
GND). Copy that would touch another net is dropped and listed; the nets
between channels are route_auto's. Parts pair by symbol uuid, which is the
same in every instance of a sheet file, so R101 pairs with R201 because it
is the same symbol; two copies of a sheet file pair by ref number mod 100.
A part only one channel has is reported and keeps normal placement.
place_metrics and route_quality report `channel_symmetry`: the share of each
target's parts and copper sitting exactly where the source's land (1.0 = an
exact stamp). KiCad 10's own Repeat Layout needs the GUI, so pcb-flow does the
transform itself.

## A gate driver's supply and its lockout

A gate driver holds its outputs off until its supply passes the undervoltage
lockout, and the threshold has a spread. `check_ratings` (#1629) takes the
highest rising threshold and warns `driver_uvlo_margin` when the lowest supply
is under 1.10 times it. The threshold comes from the extraction's `uvlo` field
(`{pins, rising_max_v, source}`), the supply from constraints `voltages[].min`,
else a `rail_budget` source's `vout_min_v`, else the rail's nominal, and then
the message says no minimum was stated. Fact `driver_uvlo` lists every supply
judged; a driver that could not be judged is named in `not_judged` with what
to add.

## Where a regulator senses its output

A regulator holds the voltage where its feedback is taken, not at the load. A
sense resistor beside the inductor leaves the plane's whole drop to the load;
one at the load takes it out. `check_rail_budget` reads that from
`rail_budget.sources.<ref>.sense`, the refdes of the sense resistor or of the
divider's top one: what lies before that point, the inductor included, costs
the load nothing, and only the copper beyond it does. The ground's drop is not
counted.

## A least value, for a gate resistor and for any part

A gate driver can ask for a least series resistance at its output. The
extraction carries it as `gate_r_min` ({pins, min_ohm, optional, source}), and
`check_ratings` (#1595) raises `gate_r_below_floor`, an error, when the
resistors between one output and the gates it drives come to less, taken
together. Two 3.3 ohm resistors to two FETs are 1.65 ohm at the driver. A driver
with no `gate_r_min` is named in `not_judged`.

A parts.json line can carry `value_min`, the least value the circuit needs there
("1uF", "4k7"). `value_below_minimum`, an error, is a part whose value less its
tolerance is under it. The loss of a capacitor under DC voltage is not in that
figure; `check_decoupling` and `check_ldo_esr` have it.

## A capacitor's ESR and ripple current, in words and in data

The checks read a capacitor's attributes, not its `role`. `check_ratings`
(#1595) looks for a figure that is only in the words: an ESR ("ESR
30mOhm@100kHz"), a ripple current ("1.51A RMS ripple") or "low ESR" in the
parts.json line's `value` or `role` or in the board's value field. With no such
attribute or extraction row, or a worse one, it raises `cap_claim_unbacked`, a
warning. A window the regulator asks for is not a claim, and a ceramic called
low-ESR with no figure passes. Figures at two frequencies are compared only
where ESR falling and the ripple rating rising with frequency settles it; the
rest are in `not_judged`.

## A short in the cable

`check_ratings` (#1595) takes each IC input that meets a connector pin with no
series resistor and no clamp between, and asks what a short to any other pin of
that connector would put on it. Over the input's absolute maximum is
`harness_short_unprotected`, an error. The volts are the declared, named or
clamp volts of the other pins. Connectors inside the product are left out, by
constraints `esd.internal` or by their kind, and an input tied to a supply rail
is listed in the fact `harness_shorts` and not raised. `netlist_audit`'s
`offboard_input_unprotected`, a warning, asks a wider question from a table of
common parts (reference/pin_abs_max.yaml); this one needs the part's own
extraction.

## An LED driver whose off-timer stops

A constant-off-time LED driver ends its off-time when a resistor from the LED
output has charged a capacitor to a trip voltage. A FET across the LEDs, there
to dim them, takes that output to 0 V. `check_ratings` (#1595) finds such a
FET, works out what else charges the pin at its worst corner, and holds it to
the trip voltage's maximum, the extraction's `off_timer`. Under it is
`coff_never_trips`, an error. A driver whose output no FET shorts is listed in
the fact `off_timers` and not raised.

## A part that holds itself in reset

A supervisor or a brown-out reset lets go once its rail passes a threshold, and
both have a spread. `check_rail_budget` (#1628) takes the threshold's highest
value and raises `reset_threshold_in_range`, an error, when the rail's lowest
voltage does not pass it. The threshold is `rail_budget.loads.<ref>.reset_max_v`,
else the part's extraction (`uvlo`, or a threshold row in volts). The rail's
lowest is constraints `voltages[].min` or the source's low limit less the drops
the budget knows, whichever is lower, else the nominal. A part with several
selectable levels is named in `not_judged` until `reset_max_v` says which one
is set; a gate driver's lockout stays with `driver_uvlo_margin`.

## A connector and the speed of its lane

A connector family comes in speed classes that look alike, and the faster one
can have different host pads. `check_ratings` (#2153) takes each `diff_pairs`
entry with a `data_rate_mbps`, follows it through its series parts, and holds
every connector on it to the extraction's `lane_rating`
(`{rated_gbps_per_lane, rated_gbd, modulation, source}`):
`connector_rate_low` (error) when the part is rated under the lane, in bits or
in symbols, and `connector_rate_unread` (warning) when a lane over 5 Gb/s has
no rating to compare. Classes are named a little under their line rates (25
for 25.78), so up to 7 % over passes. `datasheet_extract --screen` does the
same at P3 for pairs that name their `connectors`, and stops there when one is
too slow; what it can't judge is in `lane_notes`.

## A braking motor and its supply

A motor that slows down is a generator, and a supply that can't take current
back leaves the bus capacitors to hold what it returns. Declare the motor in
`surge.regen` and `check_surge` (#1634) works out where the bus goes, V =
sqrt(V0^2 + 2E/C), and holds it against the lowest limit on that net: a surge
clamp's standoff, an IC pin's absolute maximum, a capacitor's rated voltage or
a FET's Vdss. Over one is `regen_bus_overvoltage` (error), with the
capacitance that would hold it. A board with a motor and no `surge.regen` is
not judged, and nothing warns that it is missing.

## Amplifier input capacitors and the DC-detect fault

`check_amp_input` (#1612) finds a class-D amplifier with a row in
`reference/amp_inputs.yaml` on the board's netlist, reads its gain from the
divider on the gain pin, and works out how long each input's coupling
capacitor takes to settle: C x Zi x ln(bias / input threshold), with the
capacitor and the input impedance at the top of their tolerance. Pull the
audio plug and one input of a pair ramps for that long while the other sits
still, which the part reads as DC on the speaker. Longer than the part's
DC-detect window is a warning with the largest capacitor that fits. The
supply is the lower of constraints.json `voltages` and the rail's name; a
supply or gain it can't read is taken at the slowest case, and the finding
says so. Planted fault: 2.2 uF +/-20 % on a TPA3118 at 20 dB and 12 V, up to
465 ms against 420 ms.

## Op-amp outputs into a cable or a big capacitor

`check_cap_load` follows every op-amp output on the board's netlist through
0 ohm links, beads and coupling caps (100 nF and up are shorts at MHz) to
its load: caps to ground or a rail, and a cable on each connector reached
(constraints.json `"cable_pf": {"J3": 1000}`, else 1000 pF, 10 m of audio
cable). It works out the noise gain from the feedback network and runs
`analogcalc.cap_load_pm` with the part's GBW and open-loop Ro from
`reference/opamp_drive.yaml`. Under 45 deg of phase margin is an error,
under 60 a warning, each with the build-out resistor that reaches 60 deg:
the calculation picks the value, not the 47-100 ohm rule of thumb. A series
resistor already there is checked as the build-out with the load beyond
it. An op-amp the table doesn't know is a warning when it drives a load
with no build-out. Ro is the datasheet's open-loop output impedance at the
crossover (its Zo plot), not the closed-loop figure in the spec table; the
rows typed from memory say so in the finding until someone reads the plot.

On hifi-receiver-2's core, the OPA1678 drives nothing capacitive and the
INA186 drives its 10 nF filter through 1 kohm: no findings.

## ESD at the connectors, and what the ingest runs found

`bin/pcb-flow check_esd --pcb <board> [--constraints c.json]` (run by hand for
now; it joins the verify suite once its findings on the pinned boards are
judged) checks that every line leaving the board through a connector reaches
a TVS / ESD clamp first, with no via or branch before it, the clamp near the
pin and a ground via at its ground pad. On a supply it walks on through a fuse,
a diode or a switch, and warns when an IC stands before the clamp along the
copper (`esd_clamp_after_load`; a supply made on the board is passed over, and
2 mm either way is a tie). It also prints an L·dI/dt estimate
of the overshoot for each line, and for each connector-to-clamp stretch what
runs beside it in a corridor (same or adjacent layer): the volts the strike
couples in (M·dI/dt, Grover's partial mutual, by images over a ground plane)
against the victim pins' abs max (`--parts`, `esd.victim_abs_max_v`). A
capacitor to ground right at each of the victim's pins is counted
(`terminated`): the pin is held to the most a lossless L-C can ring to, so
a line it keeps under its limit is not reported. A button's contacts are no
such pin. The
corridor's width is a judgement derived from those volts (`esd.corridor_mm`,
`esd.corridor_v`). A pin header or small JST counts as internal by its
footprint, but one of up to 10 pins with signal pins straight on an IC and
no clamp gets one warning (`esd_header_unclamped`) until `esd.internal` says
it stays inside a housing; programming headers are left out. A clamp behind
a series capacitor (an AC-coupled SMA input) counts when the capacitor's
rating holds the strike's charge (12 V on 100 nF, 1.2 kV on 1 nF); with no
rating given the line is listed under `not_judged`. The pin beside
those signals that is a regulator's bare output is `check_backfeed`'s
(`regulator_output_on_connector`: a host may drive it from its own supply;
`backfeed.load_only` clears it). `check_backfeed` also warns when a pull-up
or an output that stays on feeds a connector whose own supply is switched off
(`backfeed_unpowered`; list a presence pin in `backfeed.safe_while_off`).
`constraints.json` `esd.internal`, `esd.exempt_nets`,
`esd.clamps` and `esd.level_kv` tune the rest. Each clamp is also rated
from its datasheet row in `reference/esd_clamps.yaml`: its capacitance
against the interface's per-line budget (USB full and high speed,
SuperSpeed, CC; `esd.interfaces`), its stand-off voltage against the line's
working voltage (`esd.line_v`), and the two clamps of a USB D+/D- pair
matched. A clamp with no row, and an interface with no cited limit (HDMI,
Ethernet, RF), is not judged. The rules behind
it, and which EMC, ESD and thermal rules of thumb are verified, disputed or
folklore, are in [`reference/ingest/emc-thermal.md`](../reference/ingest/emc-thermal.md),
with the scripts that reproduce them.

## 3D models on their pads

`check_model_fit` (verify suite) reads every footprint's 3D model, VRML or
STEP, with no CAD kernel (`scripts/lib/modelgeom.py`). It places the model
the way KiCad's 3D viewer does, by the board's own `(model (offset) (scale)
(rotate))`, front or back, and lays the model's contact features against
the footprint's pads. Leads are flat geometry at the seating plane that
isn't the body's underside. Pins, shell legs and pegs are geometry below the
board, scored at each hole's centre. The fit is a pad-coverage score,
worked out at once for every slide within ±5 mm on a 0.05 mm grid by
cross-correlating rasters, at the model's own turn and at +90/180/270°.
A slide or turn that covers clearly more pads, meets no fewer and keeps the
leads on copper, is a `model_offset` or `model_rotation` error. The finding gives the
`(offset)`/`(rotate)` to write in the footprint library. `model_scale`
(not 1 1 1), `model_floats` (lowest point above the board) and
`model_in_board` (geometry inside the board's material, within the outline,
where the footprint has no hole) are errors too. `model_unmatched` (no
placement meets half the pads: a wrong model) is a warning. A missing or
hidden model is skipped.

`check_body_clash` (verify suite, #608) reads the same models as solids in board
coordinates, on a 0.1 mm lattice, and fails when two parts share material
(`body_clash`), pin tails against the far side's parts included, or a body stands
in a mounting hole's screw column (`body_over_hole`). It warns on a body past its
own courtyard, tall bodies under 0.3 mm apart, a non-connector overhanging the
edge, and a connector with no readable model. State the room an enclosure, a
shim or a heatsink leaves in constraints `mechanical.height_limits` (per side,
or per rect) and a body or pin tail past it fails (`body_over_height`); with no
limits declared, no height is judged. A part with no model is judged by the
largest closed outline on its footprint's Fab layer, at the board only, for
`body_clash` and `body_over_hole` (`judged_by_outline`); how tall it is and what
sticks out higher up stay unknown. A part with neither is listed in
`not_judged`: a board with few models is hardly judged, so read that list. A
`.wrl` that isn't there is read from the `.step` or `.stp` of its name
(`read_from_step`), unless that one stands off the part's pads. On a board or a
part soldered by hand (as `check_iron_room` decides, or `--hand-built`) it tries
the shape of a long conical iron tip on each pad, from every side, and warns
when the bodies round it leave no way in (`body_blocks_iron`; the tip, the 0.5 mm
of room and their sources are in `scripts/lib/iron_reach.py`). The
visual half is `agents/mech-reviewer.md` with `render.py --views mech`.

`check_silk` reads what the board says as well as where the ink lies (#1599). It
warns when a connector's pins, an LED's meaning, or the board's name and revision
aren't printed (`pin_labels_missing`, `led_legend_missing`,
`board_marking_missing`), and when a reference sits on a neighbouring part
(`silk_misattributed`; a name beside its own part's printed outline is fine, as
long as it stands 0.25 mm nearer to that than to anything of another part). It
warns when a via or an unplated hole takes half a
letter or more, like the minus of "-12V" (`silk_cut_by_hole`; the letters are
drawn by `scripts/lib/silk_ink.py`, and `silk_place` keeps part names off such
spots). When a side's whole print sits off its parts it says so once, first in
the report, with the move that puts it back, and leaves out the findings that go
away with that move (`silk_layer_shifted`, an error; `scripts/lib/print_shift.py`,
which `dfm_check` uses on the Gerbers too). `check_wicking` gives one finding when
the board's vias all lie bare, with no solder mask (`vias_all_open`), and one
when mask is to cover via holes over 0.5 mm, which it can't close for sure
(`via_hole_too_big_for_mask`). `verify_all`
and `cluster_violations` put such findings about the whole board first.
`check_silk` also checks each diode's and LED's mark against the pad it
stands by (`silk_polarity_wrong`, an error; `silk_polarity_conflict` when two
marks disagree), warns when a diode's or LED's two ends are printed alike, so
nothing says which is the cathode (`polarity_mark_missing`; a two-way clamp needs
no mark), and finds a connector's pin 1 mark that the fitted part hides, or
any part's with a quarter or more of it under the part next to it
(`pin1_cue_hidden`). Bare metal at 48 V or more needs its volts, HV or DANGER
within 10 mm (`hazard_marking_missing`; an error above 60 V). `silk.required`
lists text the brief or a waiver asks for, and `silk.hazard_refs` adds parts to
the voltage rule (`reference/constraints_schema.md`).
A one- or two-row connector whose every pin 1 mark stands at the far end's pins is
`silk_polarity_wrong` too: a cable plugged in by that mark goes in backwards.
A name printed beside the wrong connector pin is `pin_label_wrong`, a warning. A
supply's or ground's name counts up to 5 mm from the pins, past a screw terminal's
body and the small resistors in between, when two or more stand in a line along
the pins. One name alone may be the connector's title and isn't judged.
A line of ratings that also names a supply the connector doesn't carry
(`+12V 1A  +5V 0.5A`) names no pin. A connector with two supplies and no ground
needs its pins named too.
When a tenth of the parts or fewer have no reference on the silk, on a board that
prints the others, they were forgotten: `refdes_missing`, a warning. A connector,
switch or light with a word beside it, and a part that isn't fitted, need none.
A word on the other side of the board, or one that stands by a connector and
names nothing the LED is wired to, isn't the LED's label. Nor is a connector
pin's own name, a word with another part's reference in it, or the lone name of
a supply the LED isn't lit from. An LED lit from one
supply with another supply's name nearer it than its own, `+12V` beside the -12 V
light, gets `led_legend_other_rail`.
A connector or battery holder with one supply and one ground on it needs a mark
that says which wire is + (`power_polarity_unmarked`, a warning, #1595): a `+`, a
`-`, or either net's name, in sight and nearer its own pad than the other. Pole
numbers aren't one, and a plug with a key is asked too, because its cable can be
made backwards. A `+` or `-` by the other pole is `silk_polarity_wrong`. Between
two connectors, a `+` and a `-` belong to the one whose two poles they line up
with. A
mounting leg tied to ground isn't a pole: a pad under half the size of the
connector's biggest is left out. USB connectors and `mating_pairs` are left out.
`check_silk` holds three printed ratings to the board itself
(`scripts/lib/print_values.py`). A sign after CENTRE, TIP or SLEEVE goes against the
nets on the barrel jack's pins (`print_centre_sign`, an error). Amps printed for a
fuse go against its Value or its part data (`print_fuse_size`: an error when the print
is bigger, else a warning). Amps printed for an input go against the outputs printed on
the same board, with no loss counted (`print_input_current`: an error when one output
alone takes more at the input's highest volts, a warning when all together take more
at its lowest). What was read, and what couldn't be held to anything, is in the
`printed_ratings` fact. Drawn polarity symbols aren't read.
It reads three kinds of words for whoever builds the board too
(`scripts/lib/builder_words.py`; what it read is in the `builder_words` fact). A solder
link that is closed as made, between two nets, needs words within 4 mm on its side, or a
text elsewhere that names it (`link_words_missing`, a warning; drawn scissors aren't
read). TOP in the back copper, BOT in the front copper, or layer numbers that count wrong
are an error (`side_word_wrong`); the silk is judged only when both sides are turned
round. Print that asks for a coat or potting and excepts nothing is an error on a board
with a resettable fuse or a sensor with an opening, and a warning when it is for the whole
board and there are connectors or switches on it (`coat_over_part`).

`check_words` (verify suite) judges every text on the board and its drawing layers,
of any kind, against what the board is. Run it in two steps, after the board's last
change:

    check_words.py --pcb kicad/<board>.kicad_pcb --read   # a fresh model reads the sheet
    check_words.py --pcb kicad/<board>.kicad_pcb          # the check; verify runs this one

The first step writes a sheet: the brief, the parts with each pin's net, the holes, the
stack, and every text with its place and the pins nearest to it (`--sheet FILE` shows
it). From the parts' datasheet records (`parts/`, or `--parts DIR`) it adds how high
each part stands, the air it works in, what it gives up in warm air (`derating`), the
most capacitance a converter starts into (`max_load_capacitance`) and the wire a terminal
takes (`mechanical.wire`). It names the parts with no figure for the height, the air or the
strip length. A model that gets nothing but that sheet gives each text a verdict, in
`reports/words.json`. The second step asks no model. It turns the verdicts into
warnings: `words_wrong` (a fact says otherwise), `words_harmful` (following it ruins
something), `words_unclear` (nobody can act on it) and `words_missing` (a person must do
or choose something at a place, and no word says so). The reading holds the sheet's
sha256, so after a change to a text, a part, a record, a net or the brief it no longer
counts, and the check says that nobody has read the board. A reader can be wrong: read
each finding, and judge it against the fact it names.

`check_mounting` (verify suite, #1088, #1593, #1644) asks how the board is held and
whether it fits its case. It warns when a board big enough to need screws has no
place for one (`no_mounting_holes`), and when copper on a net other than ground
or the hole's own lies under a screw's head or washer (`copper_under_washer`): a
washer is as wide as ISO 7089 makes it for the hole's screw (7 mm for an M3), or
one drill diameter in radius when no one names the screw, unless a
`placement.keepouts` rect that names the hole says otherwise. It fails when a
part's pin sits in a hole with a copper ring on both sides and no plating
(`pin_hole_not_plated`): KiCad drops that pad's net, so its DRC sees nothing. It warns too when a plated mounting hole, or a
connector's metal shell pin, is on no net (`plated_hole_no_net`, #1775), unless
`mechanical.floating_holes` says why. An open signal pin is only counted. And it warns
when a mounting hole is smaller than ISO 273's fine clearance for its screw
(`screw_hole_tight`: an M3 hole under 3.2 mm). The screw is the one
`mechanical.screws` or the brief gives the hole, or the M size in the footprint's
name or value. A hole nobody names a screw for isn't judged. And it warns when
solder mask covers the ground ring of a screw hole on both sides
(`screw_ring_masked`): the screw head then sits on mask, and the case isn't
joined to ground. State the case in constraints and it is compared
too: `mechanical.outline_max_mm` (`outline_over_cap`, a warning) and
`mechanical.mounting_holes` (`mounting_pattern_mismatch`, an error). Neither is
judged when it isn't declared. On a board of any size it also warns about each
ceramic capacitor of 0805 or longer, and each BGA, with a pad under 5 mm from the
board's outer edge or a mounting hole (`mlcc_flex_zone`): the board bends there
and the part cracks. A slot between the part and the edge clears it, and so does
a soft-termination capacitor, named in its value or in parts.json.

`check_brief` (verify suite, #1706) reads the words of requirements.md and of
the design notes, and compares them with the finished board. It fails
when a corner the brief wants a mounting hole in has none (`brief_hole_missing`), when
a corner hole's centre is over 0.2 mm off the edge distance in the brief or no four
holes stand the "92 x 22 mm apart" it gives (`brief_hole_off`), when a part is on the
side the brief keeps empty ("every part on the front", "all SMT parts on the top side
only", `brief_part_side`), when
the board has fewer of a named part or a channel than asked (`brief_part_count`, with
the channel parts in `reference/brief_counts.yaml`), when the outline, layer count,
thickness (0.1 mm slack) or corner radius (0.3 mm) is not what section 5 allows
(`brief_fact_off`; a size that opens a line with the board's layers or corner radius
is the board's, also without the word board), when the copper weight, finish or
laminate in the board file's stackup isn't the one section 5 asks for (`brief_fact_off`
too; a plain HASL counts as not chosen yet, as in `order_submit`, and is listed), when
the silk by an input promises volts outside the input range the
brief gives (`brief_volts_label`: "15-30V IN" on a 15 to 20 V input), when it prints AC at an input the
brief gives as DC and never speaks of AC (`brief_ac_label`) or more amps for an output than the brief gives
for those volts (`brief_current_label`), when a header the brief wants keyed or shrouded
("two 16-pin keyed ribbon headers (J7, J8)") is a strip of bare pins, which takes its
plug turned round (`brief_header_unkeyed`, read from the drawing, the part number and the
part's own words; `reference/header_walls.yaml`), and when the notes give a count of bottom
parts or of open connections that the board doesn't have (`notes_count_off`). Two
temperatures for one trip point are a warning (`notes_two_values`). Only a
plain demand can fail a board, a sentence made of words the check knows ("four MAX31856
converters", "4 x M3 corner holes"). A target, an option, a range or a sentence about
something else (the enclosure, spares) is listed when the board doesn't match it. So is
a plain one with an unknown word above it (a heading, the line that leads its list in,
the item it is nested under, its table's head) or after a sentence about another thing
("The enclosure is a Hammond 1455. Size 120 x 80 mm."), and
a line on holes, size, layers, thickness, corners or a counted part in a form the check
can't read. A layer count or thickness given outside section 5 that the board doesn't have,
and an input label the brief gives only one voltage or a doubtful range for, are listed too.
Every HARD, must, shall or required line of the file is in `not_judged` with what was
judged in it: the verify reviewer reads those against the board.

`check_isolation` also fails a barrier above 50 V rms (60 V DC) graded `functional`
with no reason of three words or more in `grade_why` (`iso_grade_low`), because that grade protects no one from shock, and warns
when a gap has under 10 % to spare over the tables (`iso_thin_margin`); a gap drawn to
the board's own larger floor is no thin margin. A `functional` barrier with under 10 % to
spare gets `iso_at_floor` when the two sides' parts stand 1.5 times the rule or more
apart, so the copper could go further apart (#1775). Each barrier's `smallest` gives its
tightest gap, the rule and the room.

`lib_pull` runs the same fit on every footprint it pulls
(`check_model_fit.fit_footprint`) and writes the fitted `(offset)`,
`(rotate)` and `(scale)` into the library's `(model ...)`, so a model
EasyEDA misplaced is fixed before any board takes the footprint (the
pull's `model_fit` report; `--no-model-fit` skips it). A model no
placement fits is left as it was and listed in `model_fit.left`.

Footprints name the `.wrl`, but the STEP export draws the `.step` of the same
name, and EasyEDA's two files often have different origins (31 of 59 parts on
three boards, a TO-252 by 5.1 mm). `lib_pull` moves such a STEP onto its
`.wrl` (`step_refit.py`; report `step_refit`, `--no-step-refit` skips it), and
`check_model_fit` fails a board that names one (`model_step_off`; only a
warning when the STEP is another body than the `.wrl`'s). For a library pulled
earlier, run `step_refit.py --lib lib/<name>.pretty`.

The hit: EasyEDA's TYPE-C-31-M-12 model, as `lib_pull` fetches it for
lite-main J1, sits 2.2 mm off its footprint. Its shell legs and pegs miss
every hole, so renders, the STEP and an enclosure fitted to it put the
connector in the wrong place. The check reports `model_offset` with a fit of
`(offset (xyz 0 -2.2 0)) (rotate (xyz 0 0 180))`. `fpfix.body_flags`
still flags a pulled library footprint at pull time (THT pins only). This
check runs on the board, every time.

## Placement type against the pads

A footprint's `(attr smd)` or `(attr through_hole)` is how KiCad's position
export, `kicad-cli pcb export stats` and bom_cpl's assembly class say the
part is fitted. EasyEDA's XR0850 8x8 mm power inductor ships
`(attr through_hole)` on two SMD pads, so pinned lite-main's
`bom-cpl.json` sent L1-L4, four reflowed inductors, to JLC's THT step.
`scripts/lib/fpattr.py` reads the type off the pads: SMD pads only make it
`smd`, plated pins only make it `through_hole`, and both (USB-C shell legs,
pin-in-paste, THT parts with SMD tabs) leave its own type standing. A plated
hole inside an SMD pad is a thermal via, not a pin, so U8's exposed-pad
HTSSOP-32 stays `smd`. Parts marked `board_only`, `exclude_from_bom` or
`virtual` aren't judged.

- `fpfix` rule G writes the type the pads give into the library, so
  `lib_pull` fixes it on every pull. `pcb-flow fpfix --pcb` does the same for
  footprints already placed on a board. A footprint with both kinds of pad
  and no type at all is residue: only the part's drawing settles it.
- `bom_cpl` classes a part by its pads where the attr contradicts them,
  and lists each one under `attr_mismatch` in its report (and on stderr).
- `bom_cpl` also draws `fab/<board>_assembly.pdf` (`assembly_drawing.py`):
  each side with refdes, pin 1 and polarity, hand-fitted parts shaded and DNP
  lands crossed out, then a table of the parts that aren't machine-placed SMT.
  `attest` names those parts in `assembly_drawing` when the drawing is missing
  or shows an older board; it doesn't refuse.
- `bom_cpl` holds the parts lists against every footprint on the board
  (#1775). A fitted part the position file lacks fails
  (`assembly_unplaced_smt`). It warns about a part with a number that is
  marked `exclude_from_bom` (`bom_excluded_part`), and about a hand-fitted
  part with no number to buy it by (`bom_hand_unsourced`).
- `check_fp_attr` (verify suite) fails each placed footprint whose attr its
  pads contradict (`fp_attr_mismatch`), or that has both kinds of pad and no
  type (`fp_attr_unspecified`, which the position export drops). Planted
  fault `attr-tht-on-smd`: blinky2's SOT-223 U2 marked through_hole.
- `check_fp_package` (verify suite) judges each footprint against the
  package of the part it names: the LCSC or JLC number on the footprint
  (parts.json's `refdes` wins over a stale field), read from parts.json or
  `reference/lcsc_packages.json`. It compares mount, family (SOD-123 vs
  SOD-323, DO-41 vs SMD), pin count, pitch, SOIC body width, QFN/DFN body,
  and a passive's case size (`footprint_package_mismatch`), and an R/C/L
  Value against the record's value, 2 % apart or more
  (`lcsc_value_mismatch`). A maker's part number that spells its value
  (`reference/mpn_values.yaml`: Taiyo Yuden, Coilcraft, Samsung, Murata, Yageo,
  Uni-Royal, Bourns) is held to the Value without a record, and a resistor's
  number on a capacitor is caught too (`mpn_value_mismatch`). Planted fault
  `mpn-of-another-value`. A name that gives only a mount, or a package name
  equal to the footprint name, is not judged. `--live` asks JLC for codes
  it has no record of, and looks up an MPN (or a D/Q/U Value) when every
  JLC row of that exact model agrees on one package; that's a warning, for
  sweeps, not the gate. With no record, or one that names no package, the
  package is read from the MPN's ordering code (`reference/mpn_packages.yaml`:
  TI, ST, Microchip, onsemi, Nexperia, Vishay and Infineon tables, each row
  cited to a datasheet page). An MPN that matches no entry in full is not
  judged, never guessed (#1202). Each C or R on a chip footprint is also
  held to its case (`passive_case_limit`, a warning):
  `reference/case_limits.yaml` holds the Yageo and KEMET lineup charts
  (largest C per case, dielectric and voltage; resistor power per case).
  It flags a capacitor above 2.5x its case's largest, or a resistor above
  2x its case's rating. A Y5V, electrolytic, tantalum or film part, or a
  resistor with no stated power, is not judged. `facts.judged` counts the
  parts it judged, `facts.case_limits_judged` the passives. A capacitor's
  dielectric (C0G/NP0, X5R, X7R...) named in its Value, a Dielectric or
  Temperature Coefficient field, its parts.json value, an MPN field beside
  its LCSC code, or its row in `architecture/sheets.md` (`--sheets`) must be
  the one it is bought as: the record's Temperature Coefficient or
  description, else the dielectric code in its model or MPN (Murata,
  Samsung, KEMET, AVX, Walsin, Fenghua, or a name such as X7R written in it).
  A mismatch is `dielectric_mismatch`, a warning (#1588), that names any
  second LCSC/JLC field holding another part (`other_codes`: a stale twin
  of the code bought, the usual cause);
  `facts.dielectrics_judged` counts the capacitors both sides were read for.
  Miss class 1 in [miss-taxonomy.md](miss-taxonomy.md). Planted fault
  `lcsc-0402-on-0603`: blinky2's C3 (C_0603) given C1525, an 0402 part.

## Net ties and their bridges

A net-tie footprint (KiCad's `net_tie_pad_groups`: a Bridged solder jumper,
a NetTie, a part whose own copper ties two of its pads) joins each group's
pads with copper it draws itself. KiCad's connectivity doesn't read footprint
graphics and each pad keeps its own net, so DRC passes the board the same
with that copper or without it.

- KiCadRoutingTools 0.19.0's writer moves every copper graphic with no net
  to silkscreen when it saves a board, so a stray logo can't short nets. A
  footprint's graphics never carry a net in the file, so it moved net-tie
  bridges too (#1008). `scripts/lib/krt_launch.py` keeps the graphics of a
  footprint with `net_tie_pad_groups` where they are, and every KRT run that
  writes a board goes through it (`route_critical`, `route_escape`, and
  `route_auto`'s finish pass). Other copper with no net still moves, a
  footprint's logo included. KRT 0.25.3, the pin now, keeps
  a part's own bridge copper too, so ours is the backstop. KRT's own KiCad plugin isn't covered.
- `check_net_tie` (verify suite) fails each group whose pads the footprint's
  own copper (its pads and its copper graphics, layer by layer) leaves in
  more than one piece (`net_tie_open`). The finding names the footprint, the
  pads and the layer the bridge belongs on. `moved_to` names the silkscreen
  layer of a drawing of the footprint's that spans the pieces: the bridge,
  moved off copper. A group with fewer than two of its pads on the board
  isn't judged.
- `check_net_tie` also judges any copper a footprint draws beside its pads,
  net tie or not (`etched_copper_no_net`, #1645). KiCad gives a drawing no
  net, and one written into the file changes nothing. A piece that joins
  pads of two or more nets is an error, unless one net-tie group holds all
  of those pads. A piece on one net's pads is a warning (DRC reports it
  against its own pad), and so is a floating one, which DRC passes. Copper
  inside a pad's own shape is the pad's: draw a tab, a heatsink or an
  antenna as a custom pad. Logos, with no pads, aren't judged.
- `net_tie_gap` (the same check, an error) is a slot inside one piece of a
  net tie's copper, such as between two turns of a printed coil, narrower
  than the fab's clearance for the board's layer count and copper weight.
  The fab can leave it closed, which shorts the turn. DRC and the gerber
  clearance check compare separate pieces, so neither measures it. Edges
  count as a slot when the way between them along the outline is over 3
  times that clearance. The fault is in the footprint: widen the slot there.
- A solder link that ships closed is there to be cut, and one stroke of a knife
  between its pads has to part them. `link_bar_past_pads` (the same check, a
  warning) is a copper bar that runs past the ends of its pads, so the cut
  leaves the rest of it under the mask; a printed cut line over all of the bar
  clears it. `cut_line_off_bar` (a warning) is a dashed cut line none of which
  stands over the gap. Judged by the footprint's name (a SolderJumper, a JP),
  never a NetTie. A cut line drawn in one stroke, or on the board and not in
  the footprint, isn't read.
- `net_tie_crossed` (`check_tie_path`, on the routed board) is a tied net's track, via or pour that
  lands on the tie's drawn copper more than 1 mm from the net's own pad. DRC
  lets every net of a tie touch that copper anywhere, so it passes. It is an
  error where the copper is nearer another net's pad than its own, else a
  warning. The hit: on hc-power the sense trace from one end of a 40 mm shunt
  bar ran along inside the bar and left it by the other end, so the amplifier
  would have read about 6 % of the drop. Run the trace round the bar, or past
  it on a layer the bar doesn't use. `route_finish`, and the scripts that
  route on its map, hold each net off its tie's copper past the same 1 mm;
  Freerouting gets the copper as a keepout.
- A fab's E-test knows a net by its IPC-D-356 name, and kicad-cli names the
  nets of a tie apart, so the tester reads the tie's copper as a short and
  fails a good board. `fab_export` gives the nets of each tie one name where
  the shipped copper joins them (`ipc_tie_renames` in its manifest): of the
  tie's names, the one with the most records stays. A tie whose copper is
  cut keeps its names, and a tie whose nets sit in a short with other nets
  isn't renamed. `dfm_check`'s netlist compare reports a tie still named
  apart as `dfm_net_short` with `tie` set: re-export the package, or, where
  one of the names also stands for a net outside the tie (kicad-cli keeps
  the last 14 characters), rename the nets first. A tie's one name isn't a
  `dfm_netlist_name_clash`. A tie whose nets the copper leaves in pieces is
  `dfm_net_tie_open`: each net is whole, so the tester can't see it.
  Re-export a stale package, and if `check_net_tie` fails too, put the
  bridge back.

The hit: two SolderJumper-3 Bridged12 boot straps on a 6-layer board lost
their bridges to F.SilkS at the escape step, and a later silk clean-up
deleted them. Both boot pins were left floating with every gate green.
Update the footprint from its library to put the bridge back. A jumper
meant to be open takes an Open variant, which has no `net_tie_pad_groups`.
Planted fault `net-tie-open`: blinky2 gains a jumper strapping /BOOT0 to GND
with its bridge on F.SilkS. `etched-copper-no-net` is the same jumper with
its bridge on copper and no `net_tie_pad_groups`, and `net-tie-gap` a printed
hairpin with a 0.10 mm slot on a 2-layer board, where the fab needs 0.127 mm.
`net-tie-crossed` is a copper bar with a track of its own net along inside it.

## Slots and cutouts the fab can't make

Two findings of `dfm_check` in its `drill` family; KiCad's DRC passes both:

- `dfm_cutout_width`: a cutout drawn on Edge.Cuts, or a neck or notch of one,
  is narrower than the fab mills. JLC's capabilities page gives 1.0 mm for a
  non-plated slot (`min_npth_slot_width_mm`); a round cutout is held to the
  smallest non-plated hole, 0.5 mm. A sharp inner corner is left alone, since
  the cutter only rounds it. Widen the slot.
- `dfm_hole_to_slot`: a round hole runs into a slot or sits closer to it than
  the fab's smallest hole-to-hole gap (JLC 0.2 mm), also when both are one net.
  Under the gap it asks between pad holes (0.45 mm) it is a warning, and so is
  one pad drawn with both a hole and a slot. The usual case is a GND via beside
  the shell slot of a USB socket. Move the via.

Planted faults `slot-too-narrow` and `via-into-slot`, both on blinky2.

## The shape of the board

Eight findings of `dfm_check` in its `board_shape` family
(`scripts/lib/board_shape.py`); KiCad's DRC passes all of them. The limits and
the JLC pages they come from are in the `board_shape` block of
`reference/jlc_capabilities.yaml`. A fab whose file has no such block isn't
judged.

- `dfm_thin_strip`: under 0.7 mm of board left between a cutout and the edge,
  or between two cutouts. An error under 0.3 mm to the edge, JLC's least. The
  0.7 mm is ours: 0.3 mm plus 0.2 mm of milling error on each side. Move the
  cutout in, or open it to the edge.
- `dfm_square_corner`: a rectangular opening or notch over 2 mm wide with sharp
  inside corners. JLC's smallest cutter is 0.8 mm, so a square rib or tongue
  doesn't go in all the way. Draw a relief in the corners, or round them when
  nothing square goes there. Narrower slots count only when a note on the board
  asks for square corners or names a tongue. One warning per board.
- `dfm_solid_rail`: a strip with no part on it, up to 15 mm wide, hangs on tabs
  without break holes, and no note says V-score. Put a row of unplated holes
  across each tab.
- `dfm_countersink_depth`: a countersink leaves 0.2 mm of straight hole wall or
  less. An error. Use a smaller one, a thicker board or a pan-head screw.
- `dfm_counterbore`: a flat-bottomed recess. An error, since JLC makes cones
  only.
- `dfm_narrow_board`: a finger or neck of the outline under 2 mm wide, JLC's
  least after milling. A finger counts when it is at least as long as it is
  wide. A tab with break holes is left out. One warning per board. Make it
  wider, or take it away. JLC asks for more on very large boards, without a
  number, so the limit stays 2 mm there.
- `dfm_second_outline`: a closed shape on Edge.Cuts outside the board. An error
  when it lies apart: JLC charges extra for a second design, Sierra Circuits
  takes one per order, and every check looks at the largest outline only. A
  warning when it overlaps the board or shares a side with it, and quiet there
  when a note says V-score.
- `dfm_outline_width`: the outline is drawn with a line over 0.4 mm wide. JLC
  cuts along its middle, to within 0.2 mm, and asks for a line of 0.15 to
  0.2 mm. A warning, with the three sizes the board could be read as.

It doesn't see a strip of 0.7 to 2 mm between a cutout and the edge, a panel
whose pieces all carry parts, or a countersink that is only asked for in a
note. Planted faults `slot-by-the-edge`, `square-notch`,
`rail-without-break-holes`, `countersink-too-deep`, `counterbore`,
`board-finger`, `second-board-outline` and `outline-line-too-wide`, all on
blinky2.

## Notes on the board

Four warnings of `dfm_check` in its `board_notes` family
(`scripts/lib/board_notes.py`). It reads the texts drawn on the board file, on
every layer. KiCad never compares them with the file.

- `note_stack_differs`: a note gives a board thickness, a copper weight, a
  finish, a laminate or a number of layers that the file doesn't have. The
  words are read as `check_brief` reads a brief. A phrase with an unknown word
  in it is left alone.
- `note_holes_differ`: a note gives a distance between screw holes, or a hole
  size, that no hole on the board has. 0.1 mm of rounding is allowed.
- `note_lines_differ`: a note asks for a line width that the tracks it names
  don't have, or for ohms that such a line can't have on this stack. The ohms
  are held to the widest range the stack allows. Notes on pairs and ohms over
  75 are held to their width only.
- `printed_revision_differs`: the revision printed on the board isn't the one
  in the title block (the schematic's, when the board has none), or isn't the
  letter in a `PCB-0008-B` file name. A printed letter isn't held to a figure.
- `vcut_round_corner` (`scripts/lib/vcut_lines.py`): the notes, or the lines drawn
  for them, ask for V-cuts along two sides that meet in a rounded corner. The cut
  is straight, so the corner stays square and sticks out. A note that has the
  corners milled or drilled keeps it quiet, and so do cuts on two opposite sides.

Either side may be the right one, so correct the note or the file. It doesn't
see a note inside a footprint, a dimension whose number was typed over, or a
drawing outside the board file. Planted faults `note-other-thickness`,
`note-other-hole-distance`, `note-other-line-width`, `old-revision-printed` and
`vcut-round-corners`, all on blinky2.

## Two test points too close together

`tp_too_close`, a warning of `check_testpoints`: two test points of different nets
on one side have less than 1.27 mm between their middles (`testpoints.pitch_mm`).
Common spring probes don't fit side by side there, and a meter tip that slips joins
the two nets. A row of them gives one warning. Two pads of one footprint are left
alone. Planted fault `tp-too-close`, on blinky2.

## A supply through one small pad

`supply_through_pad`, a warning of `dfm_check` in its `pad_chain` family
(`scripts/lib/pad_chain.py`). A pour or a track of 0.5 mm or more ends on the pad
of a small capacitor or resistor, and another one starts there and goes on to a
connector. That pad is the only copper between them, so the connector loses its
supply when the part cracks, lifts or is taken off. A chip behind its own
capacitor is left alone, and so is a pad over 3 mm². Tracks thinner than 0.5 mm
that go from pad to pad are only listed in the facts (`supply_through_pad_thin`).
Copper that meets under the pad counts as joined. Planted fault
`supply-through-a-pad`, on blinky2.

## Parts that don't go on by hand, or go on wrong

`dfm_check`'s `pin_rows` family (`scripts/lib/pin_rows.py`) reads the board's
2.54 mm pin headers, and warns about two things. `pin_row_off_line`: the holes of
a row stand more than 0.1 mm further from their line than a 0.64 mm square pin has
room for, so a straight header can't go in. A zigzag of 0.005 inch, which holds a
header for soldering, passes. `key_gap_wrong_side`: the print or the Fab drawing of
a two-row box header opens for the cable's key on the side away from pin 1. Other
connector families aren't judged.

`iron_pad_hidden`, a warning of `check_iron_room`: on a board or a part soldered by
hand, a two-pad part's pad shows under 0.2 mm past the body on the Fab layer. An
iron can't heat the pad and the part's end together then. Parts with no body drawn
are listed in the facts (`no_body_drawn`). Planted faults `header-off-its-line`,
`key-gap-away-from-pin-1` and `pads-hidden-under-a-coil`, all on blinky2.

## Saved plot settings, and a print nobody can read

KiCad keeps the choices of its Plot window in the board file. `dfm_check`'s
`plot_settings` family (`scripts/lib/plot_settings.py`) warns about three of them:
`plot_layer_left_out` (a copper, mask or outline file is missing from the set),
`plot_layer_on_all` (a drawing layer is added to every file, the copper ones too)
and `plot_origin_moved` (the Gerbers count from the drill/place origin, and the
drill and placement files of `fab_export` don't). `fab_export` ignores all three, so
they count for whoever plots by hand, and the findings say so. Left out paste and
print layers are only listed (`plot_leaves_out`).

`print_same_colour_as_mask`: the stack gives a side's print and its mask the same
colour. Planted faults `plot-without-back-mask`, `drawing-on-every-layer`,
`gerbers-from-another-origin` and `white-print-on-white`, all on blinky2.

The same family holds every other saved setting to a list of good values
(`scripts/lib/file_settings.py`, `GOOD`): plot window, mask and paste expansion,
stack-up options and the numbers of the stack's layers.

- `plot_setting_spoils_files`: the drawing sheet in every file, a negative plot, or
  another format than Gerber. For plotting by hand, like the first three.
- `mask_covers_pads`, an error: a mask expansion under zero.
- `stack_option_without_use`: the stack asks for plated edges, castellated pads or an
  edge connector, and the board has no copper there. `fab_export` passes the first and
  the last on, in the job file.
- `layer_name_wrong_side`: a layer's own name says the other side ("Bottom" on F.Cu), or
  the copper layers' own numbers run out of order. KiCad names the files after them.
- `setting_not_usual`: every other value off the list, in one warning.

A setting KiCad adds later is the fact `settings_not_known`, until it gets a row in
`GOOD`. Margins set on one footprint or pad aren't read. Planted faults
`gerbers-with-drawing-sheet`, `mask-over-every-pad`, `plated-edges-without-copper`,
`copper-names-swapped` and `mask-webs-left-out`, all on blinky2.

## A chip's own capacitors

`check_pin_caps` (verify suite) finds, by pin name in the board's netlist, the
pins that need a capacitor close by, and measures pad to pad to the nearest one
on the net. `check_decoupling` judges only the pairs in `decoupling.json`; this
check works without the pair being listed. Kind `pin_cap_far`, with a `role`:

- `supply`: VCC, INTVCC, VREG, VCAP, DVDD, BST or BOOT where the net joins only
  that chip, capacitors and test points, so the chip makes the supply itself.
  A warning past 5 mm, an error past 10 mm. A bootstrap pin counts only when
  its capacitor's other end isn't ground, so an MCU's BOOT0 is left alone.
- `timing`: COFF, CT, SS, TIMER on a net of passives. A warning past 8 mm.
- `filter`: AIN, ADC, INA+ and IN+ with a capacitor to ground. A warning past
  7.5 mm. A port pin with several functions is listed in `not_judged`.

A pair with its own `max_dist_mm` in `decoupling.json` is judged there instead.
Planted fault `bst-cap-far`: usbbuck4's bootstrap capacitor moved past the
inductor (issues #2124, #1624).

`check_decoupling` also warns (`filter_cap_past_pin`) when an inductor or
ferrite filters a chip's supply and its copper reaches the pin before the
filter's capacitor, so the ripple meets the chip first. It stays
quiet when the capacitor's branch leaves the line before the pin by a third of
the pin-to-capacitor length or more, or when the capacitor is within 2 mm of
that branch. Both numbers are ours, not a datasheet's. Planted fault
`filter-cap-past-pin`.

Its `gnd_stub_long` (a warning) wants a ground via, a plated ground pin or the
chip's own ground pad within 5 mm of the capacitor's ground pad. It measures
the straight line to the nearest via and the shortest way over the copper of
the pad's own layer, so a via 2 mm off behind a gap in the pour doesn't pass.
A ground net with no via at all is left alone. The 5 mm is ours. Planted fault
`cap-ground-long-way`.

Kind `pin_cap_return` (a warning) is about where a driver's supply capacitor
returns to. An LM3409's VCC capacitor goes to VIN, but with a FET of more than
30 nC of gate charge it goes to CSN, or the gate current trips the peak
current comparator. The parts, pins, limits and pages are rows in
`reference/cap_returns.yaml`, and the FET's gate charge comes from its
datasheet record or its parts.json row (`--parts`). A FET with neither is
listed in `not_judged`. Planted fault `vcc-cap-return` (issue #2126).

## A crystal's distance to its chip

`crystal_far` (a warning) says a crystal sits over 12 mm from the chip it
clocks. The longer of its two lines counts, in a straight line between pad
centres. The number is Microchip's: the crystal and its capacitors go within
half an inch of the oscillator pins, on the chip's side of the board
(dsPIC33AK512MPS512 Family Data Sheet, 2.7). A longer line adds capacitance and
picks up noise, so the clock can run off frequency or not start.

The place gate reports it while moving the part is still cheap, and
`check_crystal` (verify suite) finds a crystal that moved later. Both gates pass
with it, but `place_judge.py` fails a placement that has one. The rule is
`scripts/lib/crystallib.py`:

- A crystal is a Y, XTAL or OSC part, or an X part whose value or footprint
  says so, with two lines that reach one U or IC part, straight or through one
  series resistor. Any other is listed in `not_judged`.
- An oscillator (it has a supply pin) drives a logic level, so it may sit
  further off and isn't measured.
- `crystals` lists every crystal measured, and `same_side` says whether it is
  on its chip's side. The other side isn't a finding by itself.

To have the seed put it there, give `placement.groups` a second entry that ties
the crystal to its chip at an oscillator pin (`pin`,
`reference/constraints_schema.md`). On our `usbbuck4` test board that takes the
crystal from 15.2 mm to 4.5 mm.

A guard ring and signals under the crystal aren't checked. Planted fault
`crystal-far`: blinky2 gains a watch crystal 13.9 mm from its pins, which
KiCad's own rule check passes.

## A coil that goes one way round

Most power coils work either way round. The one on an RP2350's own regulator
doesn't. The chip is laid out for the field of a coil wound one way, so its
datasheet asks for a coil with a mark, and puts the mark at the output end,
away from VREG_LX. `reference/polarized_inductors.yaml` lists such chips, each
row copied from a datasheet with its page. Only the RP2350 family is in it so
far.

Three tools read that table. Each takes the two-pad L part on the chip's
switching pin as the coil.

- `check_inductor_polarity` (verify suite) reads the silkscreen round the coil.
  A mark at the wrong end is the error `inductor_reversed`. Nothing there that
  tells the two ends apart is the error `inductor_unmarked`; an outline that is
  the same at both ends doesn't count as a mark.
- `dfm_check` reads the placement file. A coil that JLC would fit back to front
  is the error `cpl_rotation`. Where LCSC has no drawing that shows the part's
  mark, or the maker isn't JLC, the run gets one warning, `cpl_coil_unchecked`,
  which says what to do before the order goes out.
- The assembly drawing puts its dot at the end where the coil's mark goes.

A chip whose coil can't be found, such as a module that carries its own, is
listed in `not_judged` with the reason. Whether the coil you picked has a mark
on its body isn't checked: the datasheet names Abracon's
AOTA-B201610S3R3-101-T, which has one. A chip that isn't in the table isn't
judged either, so when a datasheet asks for a marked coil, add its row.

Planted faults `coil-reversed` and `coil-unmarked`: blinky2 gains an RP2354A
whose coil has its dot printed at the wrong end, or has no dot. KiCad's own rule
check passes both.

## A USB device's PHY

`check_usb_phy` (verify suite) reads the board's netlist from each connector
pin named D+/D-/DP/DM/DP1... to the first IC, through 0 R and ferrites. A
stacked dual USB-A's D+1/D-1 and D+2/D-2 are two ports, read one by one:
each D+ is paired with the D- that reaches the same PHY on the pin named as
its partner (a hub's USBDP_DN2 with USBDM_DN2, a SoC's USB0_DP with
USB0_DM). A link from IC to IC (a SoC to a hub's upstream port) isn't read.
A resistor of 100 ohm or less on the way is a series element, and a larger
one is a pull. A 4-pad common-mode choke (L, FL, CMC, T or FB with four pins) is
walked through by its `chokes` row's windings (Murata DLW21HN): D+ on a
winding's one end carries on from its other end. A choke with no row is a
warning `usb_choke_unknown` (add its windings), and a choke wired so D+
reaches D- through one winding, as one turned on its footprint, is an error
`usb_choke_shorts_pair`. Faults `usb-choke-pullup-weak` and
`usb-choke-turned` (issue #647). It holds the IC to what its own vendor's document says, row by
row in `reference/usb_phys.yaml` (WCH CH340, the STM32 lines of AN4879
Rev 5, NXP LPC per AN11392, RP2040, ESP32-S3, Microchip's USB2512B/13B/14B
hubs per DS00001692C, TI AM62x per SPRADO3B and the Octavo OSD62x-PM SiP
built on it):

- series resistors only where the PHY wants them: an error for a series R
  on ST's, WCH's, Microchip's hub or TI's AM62x PHYs, which embed USB 2.0's
  28-44 ohm driver impedance, and an error for none on an LPC (33 ohm) or
  RP2040 (27 ohm). The "22-27 ohm always" rule is folklore.
- the D+ pull-up where the PHY has none: 1.5 k +/-5% to 3.0-3.6 V (USB 2.0
  pull-up ECN, 7.1.5.1). A Blue Pill's 10 k fails, and so does a pull-up to
  VBUS. An extra pull-up beside a PHY's own is a warning, and a pull-up on
  D- is an error.
- the connector's D+ on the PHY's D+ pin and D- on its D- pin. Crossed is
  an error `usb_dp_dm_swapped`: the board powers up and the host never sees
  it. The pin's line comes from its name (UD+, USB_DP, USBDM_DN1) or, for a
  pin named for its port, from the row's `dp_pin`/`dm_pin` (PA12 and PA11 on
  an STM32, IO20 and IO19 on an ESP32-S3). A part that can swap the pair
  itself (Microchip's USB251xB hubs, register FAh) has a `pair_swap` in its
  row and gets a warning. Fault `usb-pair-swapped` (issue #1636).
- on USB-C (a connector with CC pins), both D+ pins (and both D-) joined,
  and on a sink each CC pin's total Rd 5.1 k +/-20%, internal Rd included
  (Type-C R2.5 Table 4-28). That catches a bare receptacle with none, and a
  CH224K/A/Q or an Infineon CYPD3177 (Rd inside) with an external 5.1 k
  beside it. Outside +/-10% is a warning: the sink attaches but can't read
  the source's current. A CC with an Rp is a source port and isn't judged.
  CC1 and CC2 joined, with one resistor for both, is an error `usb_cc_tied`
  (a source's too): a plain cable works, and a cable with a marker chip gets
  no VBUS. Fault `usb-cc-one-resistor` (issue #2232).

An IC the file doesn't know is a warning naming it. Add its row with the
datasheet's section rather than copying another vendor's habit. lite-main
and core (CH340B, CH224A/Q) pass clean, and so does a voice SBC (an
OSD6254-1G-IPM, a USB2514B hub on a stacked dual USB-A, a CYPD3177) that
had four warnings before those rows.

## A transformer's phasing

`check_transformer` (verify suite) reads each transformer in the board's
netlist against its maker's drawing, row by row in
`reference/transformers.yaml` (each winding's dotted pin, other end and
turns, the pins the drawing bridges, and the topology the part is built
for). hw-lab mains-psu passed erc, verify and attest with its flyback wired
as a forward: bulk on the dotted primary pin, the drain on the other, the
rectifier's anode on the dotted secondary pin. Its output and aux diodes
then conduct in the on-time, and VDD heads for 103 V against the
controller's 38 V.

- phasing: the switch end is the primary pin on a transistor's drain or
  collector (or an IC's DRAIN/SW/LX pin), and each other winding's
  rectifier is the diode on its switching end (the end with fewer parts,
  through series resistors of 100 ohm or less). A flyback wants the switch
  and the anode on like-dotted pins; a forward, unlike. A mismatch is
  `xfmr_phase`. constraints.json `transformers` may declare the topology.
- bridges: a bridge the drawing puts on the board joins two windings in
  series and nothing else. Pins on two nets are `xfmr_bridge_missing`, and a
  bridge node tied to other parts (mains-psu's 10 and 11 on its return) is
  `xfmr_bridge_loaded`.
- windings: both ends on one net is `xfmr_winding_shorted`; one end wired
  and the other open is a warning, `xfmr_winding_open`.
- turns: windings joined on a net count as one, from its outer ends.
  constraints.json `transformers: {T1: {turns: {"8-13": 7}}}` fails
  (`xfmr_turns`) when 8 and 13 aren't that winding's two ends or its turns
  differ, naming what the wiring uses (mains-psu had 8-11, 5 turns).

A T-part with no row, a primary with no switch found, or a winding
rectified by a FET goes in not_judged. Add a part's row from its drawing,
with the revision. Planted fault `xfmr-forward`: a 750314727 added to
usbbuck4 wired as mains-psu had it.

## A copper keep-out nobody drew

`placement.keepouts` only steers placement; the router and DRC know of an
area once `keepout_gen` draws it, and it draws only entries with
`"copper": true`. lumina-carrier wrote "no copper on any layer" at its
ESP32 antenna in words, so no rule area was drawn and tracks, vias and pours
went in unnoticed. `check_keepout` (verify suite, #1608) takes every entry
with `"copper": true`, and every entry that says antenna or no copper and has
no `copper` key, cuts it to the board, and warns `keepout_uncovered` when
rule areas leave part of it open on a layer or a track, via or pour lies
inside. `"copper": false` says an area is about parts only. Pads are not
counted. `check_antenna` judges the module's own datasheet area; this one
judges what the board declared. Planted fault `keepout-words-only`.

### Under an SFP, QSFP-DD or OSFP cage

The module standards hatch areas under the cage where the host board may run
no trace, or only ground. The areas are in the standard's drawing and not in
the footprint, so twelve slow nets ran through them on an optics test board
and no check spoke (#2154). `trace_keepouts` in
`reference/connector_mating.yaml` holds them, a row per family, with the
figure and page they were read from. `lib/connkeep.py` finds the connector's
own frame from its two pegs and pad 1, so any footprint of the family fits, at
any origin, angle or side.

- `keepout_gen` draws the areas without being asked. Areas named
  `aiee_keepout__conn_*` bar all copper. Areas named `aiee_keepout__conngnd_*`
  bar nothing by themselves, because a KiCad rule area can't let one net in.
- `rules_gen --pcb` writes the rule `aiee_connector_keepout`, which holds every
  net but ground and the cage legs' own out of the second kind.
- `route_finish`, the maze router and `route_auto` keep to them too.
- `check_keepout` warns `keepout_uncovered` once per connector when an area
  isn't drawn, holds foreign copper or lacks the rule, and `keepout_unread`
  when a cage or pluggable connector has no row or its pegs don't fit it. A new
  row needs the drawing; planted fault `keepout-connector-unread`.
- `placement.connector_keepouts: false` turns all of it off for a board.

## Holes and planes under the gold fingers

The factory grinds the finger edge of a plug-in card to a slope, so a via or
an inner plane there can be cut open, and a plane under a finger adds
capacitance to a fast pair. optics-traffic, a PCIe card, was poured and
stitched with both and KiCad's DRC had nothing to say. `keepout_gen` now finds
the fingers (`check_mounting.edge_finger_sets`) and draws the strip itself:
nothing on the inner layers and no via from the fingers' board end to the
card edge. An outer pour may cover their first 0.5 mm to reach a ground
finger. `placement.finger_strip: false` leaves it out.

## Custom DRC rules that can't fire

A clean DRC proves only the rules that can fire. A `.kicad_dru` rule whose
condition matches nothing on the board (`A.Reference == 'U1'` on a track,
which has no reference), or that a later rule overrides, passes exactly like
a rule the board meets. `check_dru_probe` (verify suite, #2003) runs
`kc.run_drc_probe` on a scratch copy: every rule's min is raised past the
board and each DRC hit is credited to the rule it names. A gap rule still
without a hit gets one more run at +25 mm, since two nets that sit 2 mm apart
never reach a +1 mm probe. A rule with no hit then is a `rule_cannot_fire`
warning. Fix its condition, reorder it, or delete it. One kind of silent rule
is left alone: a floor with no condition (the fab's minimum clearance) that
later rules override with as much or more. Nothing gets past it, so its entry
in the report's `rules` names them in `covered_by`. `rules_gen` writes a
vendor-footprint rule only for a part that is on the board. A rules
file DRC would ignore (unit errors) is a `rules_file_ignored` error. With no
rules file, or no kicad-cli, there is nothing to judge. Planted fault
`dru-rule-dead`.

## Finishing a dense board's routing

`route_auto` ends with `route_finish`, so a dense board needs no copper
scripts of its own. After the Freerouting ladder (and KRT, when it is
found), `route_finish` rips what DRC names in a short or clearance error,
then routes what is still unconnected. It is a grid maze router that works
at the board's own rules: it joins pads, stubs and cut-off pour pieces (with
a via into the plane), and frees a walled-in pad by ripping the fewest
signal nets in the way. It never rips pour nets or nets with a width rule.
Once a pass has all its routes, each is straightened: a staircase of
one-cell steps becomes one diagonal and one straight piece where the search
could have gone that way for no more cost, round every other route.
Run it alone on any routed board (`pcb-flow route_finish --pcb ... --dry-run`
first). Its `failed` connections have no path at the rules, which makes
them a placement or topology finding, unless the reason names `--max-nodes`:
then the search ran out of nodes, so raise that, or set `--search-weight`
(2 to 3 reaches far ends across pours with far fewer nodes, not always by the
shortest route). `no path` is within the search window, which `--margin` sets
and the board's outline limits, so a large margin costs search time, not a
grid over empty space.

When a pin stays open because several finished tracks box it in, use
`pcb-flow route_spot --pcb ... --window x0,y0,x1,y1` on a window of 10 to 50 mm
round it. It searches the open connections and every movable track in the
window together, so the tracks in the way find another path instead of being
ripped a few at a time. It swaps the board only when fewer connections are
open and there is no new DRC error, and it names the copper round a pin it
couldn't get out. For two vias both routers use the `.kicad_dru`'s own
`hole_to_hole` figure when a rule holds `A.Type == 'via' && B.Type == 'via'`
alone; a plain floor after it wins again.

When a net is joined but far longer than it has to be (`check_detours`), use
`pcb-flow route_detours --pcb ... --constraints ...`: the same search lays the
whole net again, or moves the signal tracks that fill its short way, first on a
strip along the net's new way and then on a box round its pads. It keeps a
reroute only when KiCad's DRC gets no worse and no other net comes out long.
`route_improve` runs it first by itself; `docs/route-quality.md` has the
steps, when it opens an inner `power` layer, and what it did on three boards.

When a single `route_finish` run can't finish in the time you have, or stalls
on the same failures, use `pcb-flow route_close --pcb ... --budget 3600` with the
same routing options, and no loop of your own. It runs `route_finish` in chunks
and keeps each good one, and every open connection gets a try each round. It
resumes from its state on disk if run again, undoes a chunk that changes
protected copper (`constraints.json` diff pairs by default), and stops when a
round closes nothing. Before it stops it routes the failing connections and
the open ones near them together (`route_edit`'s `route_group`), and keeps
that only if fewer stay open (`facts.grouped`). Its `facts` give the count left, the failing connections
and nets, and what to try next, so there is no chunk log to read. Both scripts
also keep what each run of a board ended with in `route_runs.jsonl` beside it.
When two runs in a row end within 10% of the one before, `facts.stalled` says
another run won't help: change the placement, or the nets and loops that cross
there. It also says how many of the open ones are shut in at their own pad by
fixed copper (review the parts and clearance rules there) and how many aren't
(review what crosses further out, or add a routing layer). The count goes on in
a copy in the folder next to it and when some parts moved, and leaves out runs
that tried only part of what is open. Each chunk goes through `--runner`
(`heavy --quick` where `heavy` exists, else run directly).

When what is left is a few connections you can name, route them by hand
with the same maze router (`scripts/lib/mazeroute.py`) through `route_edit`.
The edit is applied atomically and DRC-checked like any other op.
- `route` takes a net and its two ends. An end is `REF.PAD`, `REF`,
  `x,y@Layer`, or several of these joined by `|`.
- `route_group` routes several jobs together (PathFinder). Use it for a
  channel that two nets both need, which greedy one-at-a-time order can't
  fill.
- `reroute` takes a net and a region. It rips the other signal tracks
  crossing the region, routes the net, then routes each ripped net back.
  It is refused if any ripped net ends with more copper islands than it
  started with.

`zone_patch --from END --to END --half-width W` draws a pour strip along
the path the router finds. Use it for a corridor of plane between two
pads, or one that dodges a via fence.

On hifi-receiver-2's core (278 parts, 4 layers), with every signal track
ripped, one Freerouting rung left 54 unconnected and 16 DRC errors.
`route_auto` with `route_finish` then took it to a handful unconnected with
no DRC errors. What remained was a 0.4 mm-pitch QFN pocket walled in by a
VBUS_IN track and a 77 mm long haul.

Once a BGA's signals have escaped and the planes are poured, give its power
and ground balls their vias: `pcb-flow supply_balls --pcb ... --ref U1`. It
chooses every via together, because at 1.0 mm pitch with 0.5 mm between holes
the balls compete for the same spots. A power ball outranks a ground ball, and
a ball that can't be reached is a `supply_ball_open` warning naming the nets
in its way. `--dry-run` only plans; `--width NET=MM` sets a net's wire width.

When a part's slow lines are left crossing each other, let them trade pins:
`pcb-flow pin_swap --pcb ... --ref U1 --group A14,E13,A13`. Each `--group`
(repeat it) is a list of pins you say are interchangeable: one FPGA bank at
one I/O voltage, without its clock-capable, configuration and strap pins. The
tool gives the open lines of a group the pins that leave the least length to
route, and a pin's stub and via go with the pin. Connected pins, pairs, locked
copper and other net classes stay out of it. It keeps the board only if DRC
got no worse. Then make the report's `swaps` in the schematic, and check that
`board_update` finds nothing to change. `--dry-run` only plans.

Before the planes go in, fan out the power and ground pins that need a via:
`pcb-flow route_escape --pcb ... --pads U5.3,U5.7,L1.1` puts a via next to
each named pad of any part (a QFN or SOT pin, an inductor's pad) where it
clears every other net's copper and hole at the board's rules, with a stub on
the pad's own layer. It looks outward first, never under the part, and skips
a pad that already has a via of its net nearby. A pad with no spot is joined
to its own copper close by, or is reported as a `pad_fanout_incomplete`
warning. `--via-in-pad` puts that pad's via at its centre instead, when the
pad holds the whole via, and sets it filled and capped so `fab_export`'s
`VIA-FILL.md` asks the fab for it; it stops on a board whose layer count the
fab doesn't fill vias on, and says so (`via_fill_stopped`) on one JLC has
stopped selling the filling for. `--plan` only reports, `--out-ops` writes the
`route_edit` ops.

## Boards from other EDA tools, and back

`pcb-flow eda_io import <file> --out <dir>` brings in a board from Altium
(.PcbDoc), Allegro/OrCAD PCB Editor (a Fabmaster extract .txt), Eagle and
Fusion's EAGLE export (.brd), EasyEDA Std (.json) and PADS (.asc) through
KiCad's own importer. KiCad says "Successfully saved" even when it skips a
layer, and its JSON report keeps `warnings: []`. So eda_io reads the source
file itself (`scripts/lib/edasrc.py`; the Altium reader is a small
compound-file reader, `lib/cfb.py`) and compares it with the import: copper
objects per layer, parts by reference, nets by name, vias, the outline. It
also refills the zones, runs DRC at the imported rules, and writes
`losses.md`: **Lost** (copper, parts or the outline, exit 1), **Check**
(renames, unrouted, netless pads, layers with drawings that were dropped)
and **Note**, then what the path never carries. Then `pcb-flow intake --source
<dir>` makes it a workspace. It lands at P6/P8 with no schematic:
kicad-cli has no schematic importer, so the schematic comes in through
Eeschema's GUI importer or is redrawn.

On KiCad's own QA boards with KiCad 10.0.6:

- Altium 4 and 6 layers, Eagle, Allegro 4 layers, EasyEDA Std 4 layers and
  PADS all import. The 14 to 16 Altium "Internal Plane N" and Allegro
  subclasses KiCad skips are empty in the source, so they're a note.
  Allegro's 16 drawing layers (fab notes, dimensions, DXF imports) are gone
  and named.
- Eagle: KiCad writes the parts' name texts on a layer called `UNDEFINED`,
  then refuses to load its own board. eda_io moves them to Cmts.User and
  says so. It renames a part with no number (`PWR` -> `PWR0`).
- EasyEDA Pro (.epro) crashes kicad-cli (`bad_function_call`). Export
  Altium from EasyEDA Pro instead. Allegro's binary .brd and OrCAD Capture
  have no importer at all. eda_io says so and exits 2.

`pcb-flow eda_io export <board>.kicad_pcb --to altium,allegro,orcad,pads,eagle,fusion,easyeda,neutral`
writes what each tool reads: the KiCad project (Altium's Import Wizard,
EasyEDA), IPC-2581 and ODB++ (Allegro/OrCAD, PADS, CAM), Allegro Telesis,
OrCAD and PADS netlists, GenCAD, IPC-D-356 and STEP (`--step`). It reads the
IPC-2581 and ODB++ back and checks every part, net and copper layer is in
them. The netlists are checked against the board's nets. Per target,
`losses.md` says how to bring it in and what doesn't carry. Rules never
carry. Allegro/PADS need their own footprints by name. Eagle and Fusion
Electronics have no editable path from anything KiCad writes, so only
IPC-2581 and STEP go. None of those other tools runs here, so the steps on
their side are their makers' documented imports, not tested. `pcb-flow eda_io
formats` prints the table.

## What it never does

It never orders or pays. P10 (quote, order, payment) is the person's: stop
after the `dfm` gate with the package in `fab/` (gerber zip, BOM.csv,
CPL.csv, prebuy.csv) and say so. JLCPCB's API keys never reach a sandbox, and
nothing in the Hive should ask for them.

## What doesn't work here yet

- `route_escape`, `route_critical` and KRT's finishing pass need KiCadRoutingTools 0.25.3.
  Its place is `/hive/tools/kicad-routing-tools/KiCadRoutingTools-0.25.3`,
  but nothing points the skill at it yet (brief 261028-141924). A board with
  diff pairs, high-current power or RF needs it.
- DigiKey/Mouser price lookups need API keys and stay off.
- The knowledge records cite manufacturer PDFs that the module doesn't carry
  (see NOTICE). `docs/knowledge-sources.txt` pins them at upstream's commit;
  `bin/pcb-flow` fetches them into `$HOME/.cache/hwde/knowledge-sources` the first
  time `knowledge`, `research`, `check-all` or `pcb-flow sources` runs (37 MB,
  each checked against its git blob sha) and points `HWDE_KNOWLEDGE_SOURCES`
  there. A record `research promote` adds with a new PDF puts that PDF in the
  same cache, so it isn't in the module or upstream's list.
- Knowledge records the Hive adds start at `verified`, which means a
  fresh-context second reader has checked them against the cited pages.
  Coverage still counts only `approved` records, which is the person's
  sign-off, so their slots read `provisional`, not `gap`.

## The first board

[`boards/hwde-led-test/`](../boards/hwde-led-test/) is the first board pcb-flow
made in the Hive: a 2-layer, 13.4 x 10.5 mm board with a 5 V header, a bulk
cap and a green LED with its resistor. It went through every stage up to P9,
and ERC, place, drc_routed, verify and dfm all pass. Read its `log/P*-digest.md`
for what each stage did and `LEARNINGS.md` for what it taught.

## Ingestion notes

What each EE ingestion run found, with every rule marked verified, disputed
or folklore, and its ranked gap list: [dfm-assembly](../reference/ingest/dfm-assembly.md),
[analog-audio](../reference/ingest/analog-audio.md).
`pcb-flow check_paste --pcb <board> [--stencil-mm 0.10]` (stencil area ratio,
exposed-pad paste) came from it; run it in the DFM/assembly review. It is
not in the verify suite yet (task 261031-013753-d3238414d5).

- [reference/ingest/tools-ecosystem.md](../reference/ingest/tools-ecosystem.md):
  open-source EDA and EE tools against pcb-flow. The Hive already has openEMS,
  FasterCap, FastHenry, Palace and ngspice-47 in its IIC-OSIC-TOOLS tree;
  pcb-flow's impedance solver checked against two independent methods; KLC and
  kicad-happy run on lite-main; a ranked gap list.
