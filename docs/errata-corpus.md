# The real-errata corpus

Public boards whose next revision fixed a defect the first one shipped with,
quoted from the designer's own errata (`reference/errata_corpus.yaml`), and
what pcb-flow's checks do with the first revision. Written by
`bin/pcb-flow errata_corpus table` after `fetch`, `run` and `sweep`.

Two sets. **Training**: most of its catches were written from the defect
they catch, so its count says how well the checks fit what they were built
from, not how they do on a new board. **Holdout**: boards no rule was written
from, swept with every check before their findings were read against the
errata; the *blind* column is that first judgement and never changes. It is
the number that says how the flow does on a board it has never seen, and
only for the round's first reading: each round is swept once.

## Count

- Training: 50 of 54 caught (50 caught, 1 missed, 3 not_static; 1 not_pinnable left out). With the not_pinnable defect counted, as before #1498: 50 of 55.
- Holdout round 1, blind: 1 of 4 caught (1 caught, 3 missed).
- Holdout round 1, with the rules written since: 2 of 4 caught (2 caught, 2 missed).
- Holdout round 2, blind: 1 of 21 caught (1 caught, 20 missed).
- Holdout round 2, with the rules written since: 12 of 21 caught (12 caught, 9 missed).
- Holdout round 3, blind: 1 of 29 caught (1 caught, 28 missed).
- Holdout round 3, with the rules written since: 1 of 29 caught (1 caught, 28 missed).
- Holdout round 4, blind: 1 of 33 caught (1 caught, 30 missed, 2 not_static).
- Holdout round 4, with the rules written since: 1 of 33 caught (1 caught, 30 missed, 2 not_static).

## A new holdout round

A holdout board stays blind only until its findings are read against its
errata; after that its defects are known, and a rule written later is no
longer tested by it. So each round of rules is scored on a fresh holdout
round, pinned and swept before those rules are:

1. Before the round's rules are scored, an agent who has not read the
   boards picks about 20 errata from boards nobody here has read, chosen as
   the earlier rounds were: a public KiCad repository with a licence
   (`fetch` upgrades a pre-KiCad-6 board with kicad-cli), where a later
   revision fixes a defect the designer's own errata quote, both revisions
   pinned to a commit, and no repository an earlier round or the training
   set holds. `errata_corpus.py known URL...` screens candidates without
   reading those rounds: it prints `new` or `taken` per URL, matching the
   repository (a fork or a same-named mirror reads taken), and names no board.
2. Each goes in the round's own sealed file, `holdout/round-N.yaml`
   (a `holdout:` list), with `swept: {flow: SHA, date, round: N}`, SHA
   being main as it stands, and its defects with the designer's quote,
   before anyone reads the findings. `errata_corpus.py sweep --sealed N
   ID...` runs every check on both revisions; `load` merges the sealed
   files, so `run` and `table` see them too. A sealed round's boards are
   left out of `fetch`, `run` and `sweep` unless `--sealed N` asks for them.
   Every holdout round's boards, sealed or not, live in the holdout cache
   (`--sealed-cache`, default ~/.cache/hwde-holdout), apart from the
   training cache, which holds training boards only. To have
   check_ratings read the round's ICs' absolute-maximum ratings, run
   `errata_corpus.py fetch` for the round's boards first, then
   `abs_max_batch.py --round N` (`--sealed N` for a sealed round), before
   the sweep: it reads the
   fetched checkouts, prints counts only, and the sweep reads its folder.
   Run before the fetch, it stops and says so.
   `land_batch.py --round N` (`--sealed N`) does the same for fp_verify's
   pad numbering, read from the datasheets' pin drawings (#1288).
3. Each defect's `blind` is then judged from that sweep alone and never
   changes. Rules written after it may still catch it (`verdict`, with the
   rule in `caught_by`); a rule seeded from a holdout defect moves its board
   to `boards:`.
4. Report three numbers: training, the earlier rounds with the rules
   written since (known boards, not an independent test), and round N
   blind. Round N is known once read: the next round of rules gets round
   N+1.
5. Add the round's misses to `docs/miss-taxonomy.md`, one class per check,
   and re-rank it: the next rules go to the top classes. While the round is
   sealed, its member lines go in `holdout/round-N-members.md`, and the
   taxonomy says only how many members each class has from it.

**Keeping a sealed round blind.** Until a round is unsealed, its defects
live only in the repo's top `holdout/` folder: `holdout/round-N.yaml`,
`holdout/round-N-members.md` and `holdout/round-N-errata.md` (written by
`table`). It is outside `reference/` and `docs/`, so a grep there for a part
or a check doesn't reach them. Rule builders open none of these, nor the round's
boards or errata upstream, and their briefs quote only the taxonomy's
Ranked table. Only the round's scorers read them. A builder's own corpus
sweep globs the training cache's `repos/` or `runs/`, which hold training
boards only, and never passes `--sealed` or opens the holdout cache.
`tests/test_holdout_sealed.py` fails if a sealed defect id appears in any
other tracked file, if a sealed board is reachable from the default sweep,
or if any holdout board sits in the training cache. Every command also
stops, with a count and no ids, when its training cache (`--cache`,
HWDE_ERRATA_CACHE or the default) holds any holdout board's checkout or
report, or a holdout round's part set (`abs-max/round-N`, `land/round-N`):
a copy of the cache taken before the holdout had its own cache still
carries those boards, and a glob over it can seed a rule from their hits.
Unsealing a
round (when a newer round replaces it as the blind test) moves its boards
into `reference/errata_corpus.yaml` (their files stay in the holdout
cache) and its members into the taxonomy.

## Training set

### digits: v1 -> v2

[https://github.com/justinlindh/digits](https://github.com/justinlindh/digits) at `9807030c8411`, AGPL-3.0; errata `hardware/pcb/v1/ERRATA.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| digits-1: LM2596 switching node Net-(D1-K) routed at 0.25 mm (default class) for 3 A | PI (track width vs current) | caught on rev A, gone on rev B (`check_current` undersized_track) | With no constraints.json, check_current finds U1's OUT pin (an LM2596, reference/switch_nodes.yaml) and screens its net at the part's rated 3 A at dT=60C: 0.25 mm fails (needs 0.72 mm); v2's 0.75 mm passes. |
| digits-2: J1 2x20 Pi header on B.Cu rotated 180 deg, so odd/even columns swap against the Pi below | MECH (mating orientation) | caught on rev A, gone on rev B (`check_mate_pins` mate_mirrored_pinout) | J1 is the stock PinHeader_2x20 (numbered for F.Cu) on B.Cu, so KiCad's flip mirrors it; a mirror survives any rotation, so the 180 deg turn the errata blames is not what swaps the rows. check_mate_pins knows the Pi header by its supply pins (2 +5V, 6 GND) and compares the pattern's handedness, seen from above, with the Pi's face up below. v2 puts J1 on F.Cu for a Pi face down above, which the rule does not judge. |
| digits-3: MIC_GND is a local label, not the GND symbol; the mic return floats | SCH (net connectivity) | caught on rev A, gone on rev B (`netlist_audit` ground_island) |  |
| digits-4: J7 bell terminal on single-pin nets BELL_1/BELL_2, wired to nothing | SCH (net connectivity) | caught on rev A, gone on rev B (`netlist_audit` dangling_net) |  |

### oasis: v0.2 -> mainboard-v0.3

[https://github.com/justbuchanan/oasis](https://github.com/justbuchanan/oasis) at `3462f162f80e`, Apache-2.0; errata `pcb/fabricated-boards/v0.2/errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| oasis-1: Q1/Q3 SI2328DS on Q_NMOS_GDS + stock SOT-23-3, so gate and source are swapped | LIB (symbol pin map vs package) | caught on rev A, gone on rev B (`netlist_audit` sot23_pinout) | v0.3 keeps the GDS symbol and moves to lib:SOT-23-3-pinswapped-mosfet, so the rule is quiet there. |
| oasis-2: Rfbb1 BOM part an 0402 resistor (C844504) on an 0603 footprint | DFA (BOM part vs footprint package) | caught on rev A, gone on rev B (`check_bom_sync` bom_package_mismatch) | check_bom_sync --live reads each LCSC number off the board and JLC's package for it; on a pcb-flow fab package stock_check makes the same comparison against BOM.csv's footprint. v0.3 buys C844759, an 0603. |
| oasis-3: MISTER1 connector placed 180 deg off at JLC assembly | DFA (CPL rotation) | caught on rev A, gone on rev B (`dfm` cpl_rotation) | The board published the CPL it sent JLC (v0.2/positions.csv). dfm's shipped-CPL check fits each part's LCSC model to the board's pads: mister1 (a keyed JST-PH) is at 119 deg where the model needs 299, the 180 the designer had JLC fix. v0.3's CPL puts it on the bottom at a rotation that fits, and the finding is gone. The same run flags more, judged by hand: PS1 (LDD-700LS) and U4 (SHT30) on v0.2 and PS1 on v0.3 are real, 90 deg off (the LCSC model's pin rows run along x, KiCad's along y, and the Fabrication-Toolkit CPL adds no offset; JLC's own placement review most likely fixed them, as the boards work). J2's 1.48 mm offset on v0.3 is real too: the footprint origin sits on the shield pad, not the body. Q1/Q3's no_fit on v0.3 is false: the board's lib:SOT-23-3-pinswapped-mosfet renumbers the pads, so a fit by pad number fails where one by geometry holds (sent to cpl_verify's owner). |
| oasis-4: J1 power-input wire holes too big (SolderWire-2.5sqmm, 3.0 mm drill) | DFA (THT hole vs lead) | caught on rev A, gone on rev B (`check_connector_fit` tht_hole_loose) | J1 is a solder-wire footprint with no part to hold it to, so check_connector_fit sizes the wire from the copper feeding the pads: +18V's only feed is a pour's four 0.5 mm thermal spokes, about 5.4 A at a 20 degC rise (IPC-2221), a 0.75 mm^2 wire with a 1.25 mm conductor, which leaves 1.75 mm in the 3.0 mm hole. v0.3 drops the solder-wire pads for a header, and the finding is gone. |

### minuet: v3 -> v4

[https://github.com/brown-studios/minuet](https://github.com/brown-studios/minuet) at `1e43aa3df01b`, MIT; errata `hardware/minuet/v3/design-and-errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| minuet-1: no 1 uF capacitor FB_BK to GND_BK, which the MCF8316D datasheet asks for | PI (datasheet-required pin capacitor) | caught on rev A, gone on rev B (`netlist_audit` pin_part_missing) | reference/pin_requirements.yaml carries the MCF8316D's Table 10-1 (SLLSFX9A). v3's +3.3V rail has caps, all drawn on other sheets for other parts, so the finding is a warning that none was drawn for FB_BK; v4 draws C20 1u on /fan/ with the IC and the rule is quiet. |
| minuet-2: LMV331IDCK comparator's input common mode (Vcc-0.7 = 2.6 V) below the 3.1 V rain-sensor signal | ANA (input common-mode range) | caught on rev A, gone on rev B (`netlist_audit` input_common_mode) | netlist_audit solves each input's DC level from the resistors to known rails and compares it with reference/opamp_cm.yaml: U2's - input rests at 3.09 V on the 68K/1M divider and + at 3.3 V (J3 open, dry), both above 2.6 V. v4 drops the comparator, so the rule is quiet there. |
| minuet-3: board areas over 50 C at 4 A per motor phase | TH (copper area under a power IC) | caught on rev A, gone on rev B (`check_thermal` thermal_area) | With no constraints.json check_thermal screens the power ICs reference/thermal_parts.yaml knows (#884): v3's MCF8316D (U5) sheds heat into 2-layer copper that gives 58 C/W against the datasheet's 25.7, so its 135 C thermal warning comes at ~4.2 A peak per phase from 25 C ambient (6.4 A on the datasheet's board). v4's 4-layer pours give U4 42 C/W (1.65x, under the 2x bar) and the finding is gone. |
| minuet-4: ESP32-C3 GPIO6 (MTCK) pulled up by the ROM at reset turns the LED strip on before firmware runs | FW-HW (reset-state pull on a load enable) | caught on rev A, gone on rev B (`check_straps` reset_pull_offboard) | check_straps reads the C3's reset_pulls (MTMS/MTDI/MTCK pull-ups) from reset_states.yaml: v3's GPIO6 leaves the board on the EXPANSION header J4.5 with only the chip's pull-up, so the light accessory's strip sees it high from reset. It also warns on GPIO5 (J4.6), bare the same way. v4 (ESP32-C6) puts R13 100 k to 3V3 on GPIO6, a pull the accessory is designed for, and the finding is gone. On a board whose load is on the board itself, load_on_at_reset names the gate or enable instead. |
| minuet-5: an access-point WiFi connect resets the ESP32-C3 at full TX power | FW (radio power) | not_static |  |
| minuet-6: fan motor connector J8 has no A/B/C phase labels on silk | DFA (connector pin labels) | caught on rev A, gone on rev B (`check_silk` pin_labels_missing) | J8's three pins carry /fan/A, /fan/B and /fan/C; check_silk reads a connector whose nets name three motor phases (A/B/C or U/V/W, bare or after PH/OUT/MOTOR) and looks for silk within 5 mm of its pads that names each one. On J8 only its refdes and two capacitors' are there; v4 labels the phases and the finding is gone. Two-pin power inputs are not judged: which pin is + is a polarity mark, not a pin label. |
| minuet-7: IR receiver U1's 3D model raised 17 mm where the built standoff is 16 mm | MECH (3D model height) | missed | a stated mounting height (constraints or a mech block) for raised THT parts (#980) |

### glasgow: revD0 -> revD1

[https://github.com/GlasgowEmbedded/glasgow](https://github.com/GlasgowEmbedded/glasgow) at `70cb38c9b034`, 0BSD; errata `https://github.com/GlasgowEmbedded/glasgow/issues/1184`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| glasgow-1: U24/U25 nRESET left floating | SCH (datasheet pin state) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml (#1033): TCA6416A/PCA6416A RESET must not be open (TI SCPS194F, NXP PCA6416A Table 3). revD0 leaves both on unconnected-* nets; revD1 ties them up. |
| glasgow-2: U3 TMP112 and U21 DAC43204 answer on the same I2C address | SCH (I2C address map) | caught on rev A, gone on rev B (`netlist_audit` i2c_address_collision) | reference/i2c_addresses.yaml (#1034): TMP112 ADD0 and DAC43204 A0 both on GND put both at 0x48 on /SCL (SBOS473L Table 7-4, SLASEX3A Table 7-16). revD1 moves ADD0 to V+ (0x49). |
| glasgow-3: U25 ADDR strap tied to the wrong power domain | SCH (strap supply domain) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml's ADDR row with rail_pin VDD_P (#1034): the PCA6416A reads ADDR against VCCP (VIH 0.7 x VCCP, TI SCPS194F), so a tie to +3V3 while VDD_P is +5V5 reads low and lands on U24's 0x20. revD1 ties it to VDD_P's rail. |
| glasgow-4: U4 FUSB302 SCL and SDA swapped on the schematic | SCH (bus pin map) | caught on rev A, gone on rev B (`netlist_audit` pin_net_swap) | netlist_audit's pin_net_swap reads U4's SCL pin on /SDA and its SDA pin on /SCL; revD1 swaps them back and the finding is gone. |
| glasgow-5: STM32G031 MCU_nRST held near 1.2 V by an unprogrammed FX2/FPGA | ANA (pull vs pin leakage) | caught on rev A, gone on rev B (`netlist_audit` pull_vs_leakage) | reference/pin_leakage.yaml (#1026): R26 47k and the STM32's own 25-55k pull-up against the unconfigured ECP5's 150 uA pull-down and the FX2's and ECP5's 10 uA leakage solves to 0 V, below the NRST VIL (an error). revD1 gates NRST through a 74LVC1G08 and the old net carries a 10k pull-down that holds the gate input at 0.15 V. |
| glasgow-6: FX2 U8B and U2 can both drive MCU_nRST | SCH (driver contention) | caught on rev A, gone on rev B (`netlist_audit` driver_contention) | reference/pin_leakage.yaml (#1026) marks the STM32G031 PF2-NRST as a reset input; revD0 puts FX2 PD3 and ECP5 PT13B, both bidirectional, on it (a warning). revD1 drives NRST from a 74LVC1G08 alone. |
| glasgow-7: R9 100k pull-up loses to the unconfigured FPGA's 150 uA pull-down, so nALERT sits asserted | ANA (pull vs pin leakage) | caught on rev A, gone on rev B (`netlist_audit` pull_vs_leakage) | reference/pin_leakage.yaml (#1026): R9 100k against the ECP5's 150 uA IPD (FPGA-DS-02012 Table 3.7) and 20 uA of leakage solves to 0 V (an error). revD1's 2.2k holds 2.9 V, above the FX2's 2 V VIH. |
| glasgow-8: INTB/DRDY lines on U6 pins that cannot take an interrupt | FW-HW (pin function) | not_static | every STM32G0 GPIO can take an EXTI line, so no pin table rules a pin out; which pins the firmware wants for interrupts is its own choice (#1032). |
| glasgow-9: ADC AICOM pin left off GND though single-ended mode is referenced to it | SCH (datasheet pin state) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml (#1033): NAFE71388 AICOM belongs on ground, directly or through its series resistor (section 7.3.2.2.1). revD0 runs it through R34 to /ADC/REMOTE_COM; revD1 takes it to GND. A warning. |
| glasgow-10: BUSY/CSSPIN on RD instead of a FLAG pin | FW-HW (pin function) | caught on rev A, gone on rev B (`netlist_audit` mcu_input_only_drive) | reference/mcu_pins.yaml (#1032): the FX2's RDY0/SLRD is input-only (38-08032 Rev. *K Table 4-1), and revD0 joins flash U9's ~{CS} to it over 0R R40. revD1 moves it to a FLAG pin. A warning. |

### echoplayer: r1-rev1 -> r1-rev1.1

[https://github.com/amachronic/echoplayer](https://github.com/amachronic/echoplayer) at `50f31a141c4c`, CERN-OHL-S-2.0; errata `r1-rev1/docs/errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| echoplayer-1: USB3320C ID pin grounded on a device-only board, so the core starts as a host | SCH (datasheet pin state) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml (#1033): USB3320 ID grounded makes an A-device (DS00001792F Table 2-1, 5.6.1), a warning as a host board may mean it. rev1.1 ties U8's ID to 3V3, as the datasheet allows. |
| echoplayer-2: HP/LO 3.5 mm jacks wired against the standard headphone pinout | LIB (standard connector pinout) | caught on rev A, gone on rev B (`check_pinouts` pinout_mismatch) | check_pinouts reads J4's pads T/R1/R2/S from their names: rev1 has the tip on /audio/hp_com and left on R1 (J5, the line out, has its tip on GND and fires too); rev1.1 has both in the CTIA order. |
| echoplayer-3: ESD diodes D1-D4 load the SDMMC lines past the bus's capacitance limit | SI (bus capacitive load) | caught on rev A, gone on rev B (`netlist_audit` bus_cap_load) | reference/bus_load.yaml (#1031): a CESD3V3AP is 120 pF typ at 0 V (JSCJ rev C), four times the 30 pF an SD host side may add (NXP AN10911 Table 2). rev A is pinned at e14b09d, the board as built: the errata commit a0d0b02 also marked D1-D4 DNP in r1-rev1, and the rule leaves a DNP part out, as it isn't fitted. r1-rev1.1 has no clamps on the SDMMC lines. |

### bedlift: v0.2 -> v1

[https://github.com/j9brown/bed-lift](https://github.com/j9brown/bed-lift) at `6b5053345233`, MIT; errata `hardware/v0.2/design-and-errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| bedlift-1: lift actuator connectors J8/J9 pins 2 and 3 swapped, reversing the hall sensors' supply | SCH (off-board connector pinout) | caught on rev A, gone on rev B (`check_pinouts` pinout_mismatch, with constraints) | v0.2 has pin 2 on VHALL and pin 3 on GND; v1 has pin 2 on GND and pin 3 on +5V. Only the actuator's own pinout says which is right, so the catch states the mate (reference/connector_pinouts.yaml bedlift-lift-actuator) on J8 (v1's actuator connector is J10). |
| bedlift-2: DRV8434S nSCS tied to GND, but the part needs a falling edge to start each SPI frame | SCH (datasheet pin state) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml (#1033): DRV8434S nSCS must be driven, as each frame needs it high between (SLOSE70 7.5.1.2). v0.2 ties U7-U10's nSCS to GND; v1 drives them from the MCU. |
| bedlift-3: DRV8434S STEP not on a hardware-timer pin, so stall detection sees jitter | FW-HW (pin function) | not_static | the DRV8434S also takes steps over SPI, and which timer the firmware gives STEP is its own choice; no pin table rules the wiring out (#1032). |
| bedlift-4: DRV8434S VREF wired straight to DVDD, 5 V where 3.3 V is recommended | SCH (datasheet pin range) | caught on rev A, gone on rev B (`netlist_audit` pin_state) | reference/pin_states.yaml (#1033): DRV8434S VREF is limited to 3.3 V and DVDD is 5 V (SLOSE70 6.3, 8.2.2.2), so VREF on the part's own DVDD fires. v1 feeds it through a divider. |
| bedlift-5: LIFT1 IN2 on an MCU pin with no timer channel, so the motor cannot be driven by PWM | FW-HW (pin function) | caught on rev A, gone on rev B (`netlist_audit` mcu_pwm_timer) | reference/mcu_pins.yaml (#1032): with PMODE high both DRV8874s are in PWM mode (SLVSF66A Table 2), and v0.2's four inputs (PB0, PA15, PC6, PA8) fit no single timer of the STM32C031. v1's PA0-PA3 all sit on TIM1 of its STM32C051. A warning. |
| bedlift-6: actuator hall sensors powered at 3.3 V where they are meant for 5 V | SCH (off-board part supply) | caught on rev A, gone on rev B (`check_pinouts` pinout_supply_volts, with constraints) | /VHALL is U4's output (a 74LVC1G17 on +3.3V), so check_pinouts puts it at 3.3 V against the 5 V the actuator row asks on its supply pin; v1 feeds pin 3 from +5V. |

### pdlc: v1 -> v2

[https://github.com/brown-studios/pdlc](https://github.com/brown-studios/pdlc) at `423481719bae`, MIT; errata `hardware/v1/design-and-errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| pdlc-1: the driver does not wait for power-good before driving the panel | PI (power-good sequencing) | caught on rev A, gone on rev B (`netlist_audit` power_good_unused) | #1030: v1's LM5158 PGOOD reaches only R1 2.2k and the D2 power LED, so nothing holds the half-bridge off until the boost is in regulation; v2 takes every PG (/HV_PG, /PDLC_PG_A, /PDLC_PG_B) into a 74LVC1G08 and STM32 inputs. |
| pdlc-2: no current limit on the panel drive, so large panels drain the output capacitor | PI (load current limit) | missed | a switched capacitive load against the boost's output charge and current limit: needs the load's capacitance, which no schematic carries (#1030, survey) |
| pdlc-3: the EN input is too sensitive when left floating | SCH (input pull strength) | caught on rev A, gone on rev B (`netlist_audit` offboard_input_weak_pull) | #1079: v1's EN terminal (J1.3) is held only by R4 100k to +12V, with no clamp, into Q1's base through R5 20k (C7 100n at the base did not save it): above TI SPRACK9's 10k for a line that may be disconnected, and no TVS as Microchip AN2587 asks on external I/O. v2's /~{CTRL_EN_IN} has 22k to +3.3V and the D4 PESD3V3L5UY array; it is the clamp that keeps v2 quiet. |

### megabuzz: revA -> revA1

[https://github.com/andykarpov/karabas-megabuzz](https://github.com/andykarpov/karabas-megabuzz) at `b3a026f15f44`, MIT; errata `ERRATA.en.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| megabuzz-1: OPL3 at 5 V drives the FPGA's 3.3 V inputs through dropping resistors only | SCH (I/O supply domain) | caught on rev A, gone on rev B (`netlist_audit` io_overvoltage) | reference/io_levels.yaml (#1029): the YMF262's VOH min VDD-1.0 V on its 5 V rail is 4 V at the Spartan-6 IO_ pins through R13-R16 27 ohm, over DS162's 3.95 V VIN max (YM_DATA, YM_DCLK, YM_SMP1, YM_SMP2); revA1 runs it from +3V3. The errata's /RST items are fixed in the revA files at this commit, and the revA1 items have no next revision here, so only this one is judged. |

### sizif: rev.C -> rev.C1

[https://github.com/UzixLS/zx-sizif-512](https://github.com/UzixLS/zx-sizif-512) at `d9b1f4d71383`, MIT; errata `pcb/rev.C/ERRATA.txt`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| sizif-1: JTAG header pinout differs from the Altera standard | SCH (standard connector pinout) | caught on rev A, gone on rev B (`check_pinouts` pinout_mismatch) | A KiCad 5 legacy schematic, read through lib/legacy_net. J11's net names follow the Altera pinout on both revisions; the fault is at the FPGA end (rev.C puts /TCK on U6's TDO, /TDI on its TCK, /TDO on its TDI). check_pinouts judges each header pin by the JTAG pin function it meets on the IC, so rev.C fires and rev.C1 is clean. |
| sizif-2: J3 header's silkscreen is wrong | DFA (silk labels) | caught on rev A, gone on rev B (`check_silk` pin_label_wrong) |  |

### ambient: rev_c -> rev_d

[https://github.com/lab11/signpost](https://github.com/lab11/signpost) at `f8f9efe01185`, Apache-2.0; errata `modules/ambient/rev_c/errata.txt`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| ambient-1: no pull-ups on SWDIO and SWDCLK | SCH (datasheet pin state) | not_pinnable | Not pinnable: the fix is present in every commit. The only commit that touches rev_c's ambient.sch (a0fae20) already has R7 and R8, so no revision holds the defect and it is left out of the count (#1498). At the pinned commit rev_c's own files already carry the fix: its ambient.sch, kicad_pcb, shipped .net and BOM all have R7 and R8, 100k from /SAM4L_SWDIO and /SAM4L_SWDCLK to +3V3, as rev_d has R1 and R2. The files were patched after the boards were made, so none holds the defect and no check can see it (#1044). The errata's other line, "Random trace on pin32?", is a question with no stated fix, so it is not judged. |

### one-rom-fire28: fire-28-a2 -> fire-28-a3

[https://github.com/piersfinlayson/one-rom](https://github.com/piersfinlayson/one-rom) at `1b189260d85a`, CERN-OHL-W-2.0; errata `hardware/pcb/verified/fire-28-a2/README.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| one-rom-1: SWD header silk labels CLK and DIO swapped | SILK (pin label vs net) | caught on rev A, gone on rev B (`check_silk` pin_label_wrong) | Swept blind as a holdout board (missed, with the flow at db43cb8), then moved here: check_silk's per-pin pin_label_wrong form (#1028) was written knowing this defect, so its catch is a training catch. The blind and swept fields are kept as the record. |

### byte-hamr: Rev 2 -> Rev 3

[https://github.com/robertrico/project_byte_hamr](https://github.com/robertrico/project_byte_hamr) at `f3e105fb7585`, MIT; errata `hardware/byte_hamr/rev2_errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| byte-hamr-1: U14 SN74LVC8T245 drives the Apple II slot's wired-OR lines (IRQ, NMI, DMA, INH, RES) push-pull, DIR and OE tied to GND | SCH (driver type on a shared line) | caught on rev A, gone on rev B (`check_pinouts` wired_or_push_pull) | Swept blind as a holdout board (missed, with the flow at db43cb8), then moved here: check_pinouts' wired_or_push_pull (#1087) was seeded from the I2C specification, the Apple II manual's open-collector slot lines and TI's 74LVC8T245 function table, but written knowing this defect, so its catch is a training catch. Rev 3 drives the slot lines through open-drain 74LVC07s and is clean. The blind and swept fields are kept as the record. |

### identidem-breakout: MRF-Pro-v7.5 breakout -> MRF-Pro-v8 breakout

[https://github.com/acornelissen/IDENTIDEM.design-MRF2](https://github.com/acornelissen/IDENTIDEM.design-MRF2) at `e495d6494dc6`, GPL-3.0; errata `Documentation/hardware-errata/lidar-stage1-decoupling.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| identidem-1: pulsed-laser LiDAR on J7 fed 3.3 V over a long path with no decoupling capacitor near it | PI (local decoupling) | caught on rev A, gone on rev B (`check_pinouts` pulsed_load_no_bulk) | Swept blind as a holdout board (missed, with the flow at db43cb8), then moved here: check_pinouts' pulsed_load_no_bulk (#1090) was seeded from makers' supply notes for pulsed loads (Garmin's LIDAR-Lite, SIMCom's SIM800), but written knowing this defect, so its catch is a training catch. J7's supply, /3.3V, has no capacitor of 10 uF or more; v8 feeds J7 from its own filtered rail with 47 uF on it and is clean. The blind and swept fields are kept as the record. |

### smart-lcc: Rev A -> Rev B

[https://github.com/magnusnordlander/smart-lcc](https://github.com/magnusnordlander/smart-lcc) at `8f4f0c26a3d1`, CERN-OHL-P-2.0; errata `pcb/errata.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| smart-lcc-1: auxiliary UART RX and TX crossed the wrong way | SCH (signal direction) | caught_with_constraints (not run here), since #1137 (`netlist_audit` uart_direction, with constraints) | off-board and standard connector pinouts, with the mate stated (#1027) |
| smart-lcc-2: no zener/diode protection on the RX and TX ports | SCH (port protection) | caught on rev A, gone on rev B (`netlist_audit` offboard_input_unprotected) | check_esd counting a bare zener to ground as a port clamp, seeded from a training board |

### fc980c: rev1 -> rev2

[https://github.com/wlhlm/fc980c-controller](https://github.com/wlhlm/fc980c-controller) at `6e5bdc90e227`, CERN-OHL-S-2.0; errata `README.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| fc980c-1: SWD header's SWDIO routed to PA15 instead of the STM32's SWDIO pin PA13 | SCH (pin function vs datasheet) | caught on rev A, gone on rev B (`netlist_audit` debug_pin_wrong) | SWD header rows, and the MCU's own SWDIO/SWCLK pins (#1070) |
| fc980c-2: KEY_STATE open-collector line has no 5V pull-up | SCH (missing pull-up) | caught on rev A, gone on rev B (`netlist_audit` offboard_input_floating) | an off-board control input left floating needs a stiff pull (#1079) |

### zxdiag-v11: v1.1 -> v1.2

[https://github.com/derekfountain/zx-spectrum-diagnostics](https://github.com/derekfountain/zx-spectrum-diagnostics) at `1d701d1ba594`, GPL-3.0; errata `pcb/errata.txt`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| zxdiag-v11-1: /IORQ not connected to the Pico | SCH (missing connection) | caught (not run here), since #1137 (`netlist_audit` bus_member_dropped) | a named bus checked complete at the MCU: a Z80 control line the target needs left off the Pico (#1137) |
| zxdiag-v11-2: 1N4148 clamps on the -5V input let -0.7 V reach the Pico ADC, whose minimum is -0.5 V | SCH (input beyond absolute maximum) | caught on rev A, gone on rev B (`netlist_audit` offboard_input_clamp) | a clamp diode's forward drop against the clamped pin's negative abs-max (-0.5 V on the RP2040 ADC) |
| zxdiag-v11-3: Top of the -5V divider fed from the system-under-test +5V, not a reliable reference | SCH (reference from an unreliable rail) | caught on rev A, gone on rev B (`netlist_audit` offboard_input_rail_absent) | a measurement divider whose reference comes from an off-board rail |

### netscore-main: main-board v3.0 -> main-board v3.1

[https://github.com/arcticlula/Netscore](https://github.com/arcticlula/Netscore) at `4426f309aab5`, MIT; errata `hardware/docs/versions.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| netscore-1: Q3 power-mux FET source and drain swapped, body diode VCC to +BATT | SCH (part orientation) | caught on rev A, gone on rev B, since #1085 (`netlist_audit` power_path_body_diode) | Not an independent catch: the rule was written after this defect was read, though seeded from datasheets (TI SLVA139, Microchip AN1149), not from this board. The warning is on v3.0 and gone on v3.1. |
| netscore-2: BMS1 FS312MH GND (cell negative) and BAT- (load negative) swapped | SCH (pin function vs datasheet) | caught on rev A, gone on rev B (`netlist_audit` protector_cell_side) | Caught by protector_cell_side (class 6), which reads FS312-style GND/BAT- pin names; #1085's protector_orientation reads only VDD/VSS/VM/DO/CO protectors, and the two rules together cover both pin styles. Not an independent catch: written after this defect was read. |

### flexgrid-v4: V4 as ordered -> V4-2

[https://github.com/Open-Muscle/OpenMuscle-FlexGrid](https://github.com/Open-Muscle/OpenMuscle-FlexGrid) at `d3529287a899`, CERN-OHL-S-2.0; errata `KiCad/OM-FlexGrid V4/README.md`.

| defect | class | pcb-flow on rev A | follow-up |
|---|---|---|---|
| flexgrid-v4-1: USBLC6 with pin 2 on VBUS and pin 5 on GND; the part has pin 2 GND, pin 5 VCC | SCH (pin function vs datasheet) | caught on rev A, gone on rev B (`netlist_audit` pin_role_net) | pin maps of common TVS arrays (USBLC6: pin 2 GND, pin 5 VBUS) in check_pinouts |
| flexgrid-v4-2: 29 vias inside SMD pads that wick solder in reflow | DFM (via in pad) | caught on rev A, gone on rev B, since #1088 (`check_wicking` wick_via_in_pad) | Not an independent catch: check_wicking's via-in-pad rule (#475) is older than this round, but it joined the corpus runners (#1088) after this defect was read. 29 open vias in SMD pads on V4 as ordered (the erratum's 29), across 18 parts, and none on V4-2. |

## Checks no defect here tests

No defect in the training set is a footprint whose pads carry the wrong
pin numbers, so the training corpus can't score fp_verify's pad numbering
(#1102, #1285): its caught and missed counts say nothing about it. Its tests are synthetic (`tests/test_parts.py`,
`tests/test_fp_verify_board.py`) and its sweep is the records' own land
drawings against their KiCad footprints.

What it catches:

- pads numbered from the bottom view, read three ways: the record's land
  drawing (`land_pattern.pads`) fits only the mirror image
  (`bottom_view_numbering`); the pads themselves fit the drawing only
  mirrored (`mirrored_footprint`); or, with no drawing, a perimeter
  package (SOIC, QFP, QFN, SOT and the like) runs clockwise seen from the
  top (`pad_numbering_direction`, a warning, an error when the record
  says `numbering: ccw_top`);
- numbers shifted one step round the body (`numbering_rotated`) or
  shuffled (`numbers_differ`), and a counter-clockwise footprint for a
  part the record numbers `cw_top`;
- a ball grid numbered as its mirror image;
- a pin the record places on a pad the footprint numbers otherwise, as a
  warning to check (`pad_numbering_tied`: the record's EP on a tab the
  footprint calls 2, or a pin the record lists twice).

What it misses or leaves unjudged:

- a part whose land is its own mirror image or turns onto itself (a row
  of three, a ring numbered one step round its symmetry), and a drawing
  the footprint's pads can't be placed on within 0.4 x the drawing's
  closest pin spacing or half a pad: these go to `not_judged`;
- connectors and through-hole parts with no drawing, whose direction
  varies by maker;
- a record copied wrongly from the datasheet: the check compares the
  footprint with the record, so a record mirrored the same way as the
  footprint passes both.

## Holdout round 1

### netscore-big: display-board-big v2.0 -> display-board-big v3.0

[https://github.com/arcticlula/Netscore](https://github.com/arcticlula/Netscore) at `4426f309aab5`, MIT; errata `hardware/docs/versions.md`. Holdout round 1, swept blind with pcb-flow `db43cb8459ff` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| netscore-big-1: 0.8 in score digits placed with the 0.2 in digit symbol, so common anode and two segments land wrong | LIB (symbol pin map vs part) | missed | caught on rev A, gone on rev B, since #1134 (`netlist_audit` symbol_value_mismatch) | Not an independent catch: the rule (#1086) was written after this defect was read. It reads the symbol's own size or part number against the Value, not this board. The warning names all four 0.8 in digits on v2.0 and is gone on v3.0. |

### cmm2-jlc: Rev.A -> Rev.B

[https://github.com/Manawyrm/CMM2-JLC](https://github.com/Manawyrm/CMM2-JLC) at `318b012b10ac`, GPL-3.0; errata `README.md`. Holdout round 1, swept blind with pcb-flow `db43cb8459ff` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| cmm2-1: no mounting holes | MECH (mounting) | missed | missed | a board with no mounting holes (#1088) |
| cmm2-2: SDRAM address line A12 not connected | SCH (net connectivity) | caught | caught on rev A, gone on rev B (`netlist_audit` dangling_net) | PG2 is the STM32H743's FMC_A12. Rev.A labels it on U1 pin 106 alone, and Rev.B joins it to U2 (SDRAM) A12. The finding is one of 33 dangling_net warnings on Rev.A (32 stay on Rev.B, PG3 among them), so the flow names the fault, but a reader has to pick it out of the list. |

### lofence: rev_a -> rev_b

[https://github.com/kiu/lofence](https://github.com/kiu/lofence) at `9a1d09bd57b8`, MIT; errata `rev_b/errata.txt`. Holdout round 1, swept blind with pcb-flow `db43cb8459ff` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| lofence-1: ISP header silk marks RES where 3V3 is | SILK (pin label vs net) | missed | missed | check_silk reading a header's labels against its pins' nets (#1028) |

## Holdout round 2

### ice1usb-r01: icE1usb r0.1 -> icE1usb r1.0

[https://github.com/osmocom/osmo-e1-hardware](https://github.com/osmocom/osmo-e1-hardware) at `85acea8b6d65`, CERN-OHL-S-2.0; errata `hardware/icE1usb/ecn.md`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| ice1usb-r01-1: SPI flash footprint is the wide SO8; the part is the narrow one | LIB (wrong footprint variant) | missed | missed | the footprint against the part's package: a SPI flash MPN in SOIC-8 150 mil on a 208 mil SO8 footprint |
| ice1usb-r01-2: NT/TE selection pin header wired wrongly | SCH (wrong header wiring) | missed | missed | a stated jumper map for configuration headers, so their wiring can be checked |

### ice1usb-r10: icE1usb r1.0 -> icE1usb r1.1

[https://github.com/osmocom/osmo-e1-hardware](https://github.com/osmocom/osmo-e1-hardware) at `85acea8b6d65`, CERN-OHL-S-2.0; errata `hardware/icE1usb/ecn.md`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| ice1usb-r10-1: GPS I2C shares the extension port's lines and the GPS module drives them as a master; r1.1 adds jumpers | SCH (bus conflict, no isolation) | missed | missed | I2C masters per bus: a module that drives I2C as a master (from its datasheet) sharing lines with an off-board port |

### zxdiag-v10: v1.0 -> v1.1

[https://github.com/derekfountain/zx-spectrum-diagnostics](https://github.com/derekfountain/zx-spectrum-diagnostics) at `a6d874e92e14`, GPL-3.0; errata `pcb/errata.txt`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| zxdiag-v10-1: Edge connector footprint has its rows about 2.5 mm apart instead of 5 mm | LIB (wrong footprint geometry) | missed | caught on rev A, gone on rev B, since #1124 (`check_mate_pins` mate_row_spacing, with constraints) | Not an independent catch: the rule was written after this holdout defect was read (#1124), though the row spacings come from the Sullins ABC card-edge socket datasheet, not from this board. v1.0's Z101 has its rows 2.54 mm apart; v1.1's Spectrum_Edge_Connector 5.08 mm, which the edge socket takes. Only the stated mate says which is right. |
| zxdiag-v10-2: Edge connector header holes too small for the pins | PCB (drill size) | missed | caught on rev A, gone on rev B, since #1123 (`check_connector_fit` tht_pin_tight) | Not an independent catch: the rule was written after this holdout defect was read (#1123). v1.0 is a KiCad 6 board, whose footprints placelib read no reference from until intake's kicad-cli upgrade was applied here; Z101 is a project-library pin header (2.54 mm holes apart) drilled 0.76 mm for a 0.64 mm square post (Samtec TSW), 0.91 mm across its corners. v1.1's edge connector has no such holes. |

### pico-if1-v10: v1.0 -> v1.1

[https://github.com/derekfountain/zx-spectrum-pico-interface-one](https://github.com/derekfountain/zx-spectrum-pico-interface-one) at `7d1be0cb53fe`, GPL-2.0; errata `errata.txt`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| pico-if1-v10-1: Transistor Q1 footprint rotated 90 degrees | PCB (part rotation) | caught | caught on rev A, gone on rev B (`netlist_audit` sot23_pinout) | The erratum calls it a rotation; the flow names the same part's fault as pin order (an E-B-C symbol on a B-E-C SOT-23), and the finding is gone on rev B. Counted caught on the part and the fault. |
| pico-if1-v10-2: Data bus level shifter direction on /RD instead of ROM_READ_INV | SCH (wrong net) | missed | caught (not run here), since #1137 (`netlist_audit` transceiver_drives_host_bus) | a level shifter's DIR pin checked against a stated direction (read strobe) net |
| pico-if1-v10-3: GND via for U4 pin 19 (/OE) sits under the chip where it can't be reached | PCB (via placement) | missed | missed | a via under a part's body tying one of its own pins, on a hand-built board |

### pico-if1-v13: v1.3 -> v1.4

[https://github.com/derekfountain/zx-spectrum-pico-interface-one](https://github.com/derekfountain/zx-spectrum-pico-interface-one) at `7d1be0cb53fe`, GPL-2.0; errata `errata.txt`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| pico-if1-v13-1: OLED CLK and SDA transposed | SCH (swapped signals) | missed | caught on rev A, gone on rev B, since #1134 (`netlist_audit` mcu_i2c_role) | Not an independent catch: the rule was written after this defect was read, from the RP2040's I2C pin functions (pico-sdk io_bank0.h), not from this board. It sees the swap on the Pico side: GPIO4 (I2C0 SDA) on OLED_SCK and GPIO5 (I2C0 SCL) on OLED_SDA. It fires on v1.0 and v1.1 too (the same wiring, before the erratum was written) and is gone on v1.4. |
| pico-if1-v13-2: SD card reader card-detect pin not connected | SCH (missing connection) | missed | missed | a per-part list of pins that must be connected (SD socket card-detect) |

### gcm-v50: V5.0 -> V5.1

[https://github.com/JonathSpirit/GCM](https://github.com/JonathSpirit/GCM) at `d33fcd27bed2`, CERN-OHL-W-2.0; errata `CHANGELOG`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| gcm-v50-1: U12 on the BWRITE1 bus, in conflict with U40; V5.1 moves it to BWRITE2 | SCH (bus conflict) | missed | missed | bus contention: two drivers enabled by one bus strobe (U12 and U40 on BWRITE1) |
| gcm-v50-2: A symbol's pins flipped and out of order, causing a clock problem | LIB (symbol pinout) | missed | caught on rev A, gone on rev B, since #1134 (`netlist_audit` bus_order_flipped) | Not an independent catch: the rule was written after this defect was read. On V5.0 one unit of each SN74LV393A divider chain counts its QA..QD outputs onto the clock nets the other way round from its twin unit. The warning is gone on V5.1. |
| gcm-v50-3: J7 on the wrong footprint | LIB (wrong footprint) | missed | missed | the footprint against the part's MPN package |
| gcm-v50-4: J12 the wrong gender; V5.1 uses a male connector | PCB (connector gender) | missed | caught on rev A, gone on rev B, since #1124 (`check_mate_pins` mate_gender_mismatch, with constraints) | Not an independent catch: the rule was written after this holdout defect was read (#1124). V5.0's J12 is a PinSocket_2x21 where it mates with a socket; V5.1's is a PinHeader. Only the stated mate says which gender is right. A KiCad 5 board, read through intake's upgrade. |

### gp8b-v50: V5.0 -> V5.1

[https://github.com/JonathSpirit/GP8B](https://github.com/JonathSpirit/GP8B) at `6335b5a59bfc`, CERN-OHL-W-2.0; errata `CHANGELOG`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| gp8b-v50-1: J1 not a male connector | PCB (connector gender) | missed | caught on rev A, gone on rev B, since #1124 (`check_mate_pins` mate_gender_mismatch, with constraints) | Not an independent catch: the rule was written after this holdout defect was read (#1124). V5.0's J1 is a PinSocket_1x06 where it mates with a socket; V5.1's is a PinHeader. A KiCad 5 board, read through intake's upgrade. |
| gp8b-v50-2: ADDSCR_CLK not sending the right pulses to the motherboard | SCH (wrong net) | missed | missed | the erratum does not name the fault; read the v5.0 to v5.1 ADDSCR_CLK change to find a rule |

### mdbt-micro-50q: 50q-v1.1 -> 50q-v1.2

[https://github.com/siderakb/mdbt-micro](https://github.com/siderakb/mdbt-micro) at `7821d9046258`, MIT; errata `Changelog.md`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| mdbt-micro-50q-1: Pro Micro 2.54 mm header holes 0.7 mm, too small; 1 mm in v1.2 | DFM (hole size) | missed | caught on rev A, gone on rev B, since #1123 (`check_connector_fit` tht_pin_tight) | Not an independent catch: the rule was written after this holdout defect was read (#1123). J1 is the project's Pro Micro footprint, which no stock lead row knew; it now takes a 2.54 mm header's 0.64 mm square post (Samtec TSW) when its holes stand 2.54 mm apart. v1.1 drills 0.80 mm (the erratum says 0.7), too small for the post's 0.91 mm corners; v1.2's 1.00 mm holes fit, with an IPC-2222 warning only. |

### flexgrid-v3: V3 -> V4

[https://github.com/Open-Muscle/OpenMuscle-FlexGrid](https://github.com/Open-Muscle/OpenMuscle-FlexGrid) at `d3529287a899`, CERN-OHL-S-2.0; errata `KiCad/OM-FlexGrid V4/README.md`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| flexgrid-v3-1: 1N5819 and 1N4007 on D_SOD-123F; the fab stocks the SOD-123 W parts | LIB (wrong footprint variant) | missed | missed | the footprint against the stocked part's package (SOD-123F against SOD-123W) |
| flexgrid-v3-2: C9 (100 uF) on an 0603 footprint that cannot hold the part | LIB (footprint too small for part) | missed | caught on rev A, gone on rev B, since #1129 (`check_fp_package` lcsc_value_mismatch) | Not an independent catch: the rule was written after this defect was read. It sees C9 through its JLC number, C12530, a 2.2 uF 0402 part (also footprint_package_mismatch, 0402 on 0603), not through the case size a 100 uF part needs. Needs --live (JLC's record). On V3, not on V4. |

### healthmonitor: HM-Rev1 -> HM-Rev2

[https://github.com/konstantinosfragkoulis/HealthMonitor](https://github.com/konstantinosfragkoulis/HealthMonitor) at `2d22f3d8d10c`, MIT; errata `hardware/HM-Rev1/ERRATA.md`. Holdout round 2, swept blind with pcb-flow `4540a94bce11` on 2026-11-14.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| healthmonitor-1: AD8232 missing its 4.7 uF capacitor between IOUT and SW | SCH (missing component) | missed | caught on rev A, gone on rev B, since #1158 (`netlist_audit` pin_part_missing) | Not an independent catch: the rows were written after this defect was read, from the AD8232 datasheet (Rev. A, Table 3 pin 6 and Figure 55), not from this board. HM-Rev1 ties SW straight to IAOUT, which the rule's `distinct` check reports as an error; HM-Rev2's C28 between them is quiet. |
| healthmonitor-2: AD8232 resistor and capacitor between REFIN and GND wired wrongly | SCH (wrong connectivity) | missed | caught on rev A, gone on rev B, since #1158 (`netlist_audit` pin_part_missing) | Not an independent catch: the rows were written after this defect was read, from the AD8232 datasheet (Rev. A, Figure 47 and Application Circuits). HM-Rev1 has only the upper 10 M from REFIN to +VS: the missing lower resistor is an error and the missing filter capacitor a warning. HM-Rev2's 10 M / 10 M / 100 n divider is quiet. A REFIN driven by another part is not judged (`when: undriven`). |

## Holdout round 3

### scanlight-driver: bsl_driver v1_a -> bsl_driver v1_b

[https://github.com/jackw01/scanlight](https://github.com/jackw01/scanlight) at `889b7e06159a`, CERN-OHL-W-2.0; errata `pcb/bsl_driver_v1_a/errata.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| scanlight-driver-1: J101 pin 9 is on net TH where it should be TH+ | SCH (wrong net) | caught | caught (not run here) (`netlist_audit` dangling_net) | Caught blind with the flow at ba7c056: netlist_audit sees /TH with one pin (J101.9) on v1_a; v1_b has no such net. |

### thermometer-hw: v1.0 -> v2.0

[https://github.com/sullin/thermometer-hw](https://github.com/sullin/thermometer-hw) at `609fc2459e17`, GPL-3.0; errata `v1.0/ERRATA.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| thermometer-hw-1: R9 must be left off, it stops the module booting | SCH (datasheet pin state) | missed | missed | a module's boot straps against what the board hangs on them (R9 on an ESP8266 strap pin; reset_states.yaml has no ESP-12 row) |
| thermometer-hw-2: 1-wire bus on D8, a boot strap that cannot take a pull-up; move it to D0 | SCH (pin function vs datasheet) | missed | missed | a bus pull-up on a boot strap that must idle low (1-wire on ESP8266 GPIO15/D8) |
| thermometer-hw-3: 1-wire sensors powered from 5 V while the bus runs at 3.3 V | SCH (off-board part supply) | missed | missed | a sensor's supply against the logic level of the bus it drives (5 V DS18B20s on a 3.3 V bus) |

### kharon386-main: main rev.A -> main rev.A1

[https://github.com/UzixLS/pc-kharon-386](https://github.com/UzixLS/pc-kharon-386) at `83f08c6beea1`, CC-BY-SA-4.0; errata `pcb_main/rev.A/ERRATA.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| kharon386-1: BIOS PLCC socket collides with the CF card slot | MECH (part collision) | missed | missed | courtyard overlap between a socketed part's full body and a card slot (PLCC socket against CF slot) |
| kharon386-2: U15 is the wrong part; it should be a TXS0104PW | LIB (wrong part) | missed | missed | a level-shifter part number against the direction and voltage of the lines it sits on (U15 should be TXS0104) |
| kharon386-3: COM3 and COM4 IRQs routed to the wrong lines | SCH (wiring against design intent) | missed | missed | ISA IRQ lines against the port each UART is assigned (COM3/COM4) |
| kharon386-4: ESP8266 CTS and RTS connected the wrong way round | SCH (swapped signals) | missed | missed | UART flow-control pairs crossed between DTE and DCE (ESP8266 CTS/RTS) |

### karabas-pro: revA -> revB

[https://github.com/andykarpov/karabas-pro](https://github.com/andykarpov/karabas-pro) at `bcbf68d5f493`, MIT; errata `ERRATA-REVA.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| karabas-pro-1: no 10k pull-ups on the FDC inputs RDATA, WPRT, TR00, INTRQ, DRQ | SCH (missing pull-up) | missed | missed | the pulls a floppy controller's open-collector inputs need from its datasheet (RDATA, WPRT, TR00, INTRQ, DRQ) |
| karabas-pro-2: ESP-12 module has no keep-out under its antenna | PCB (antenna keep-out) | missed | missed | copper and parts inside a module's antenna keep-out (ESP-12) |
| karabas-pro-3: CF card footprint holes do not match the connector | LIB (footprint vs part) | missed | missed | a connector footprint's holes against its maker's drawing (CF card socket) |

### rosco-m68k: r0 (KiCad import) -> r1

[https://github.com/rosco-m68k/rosco_m68k](https://github.com/rosco-m68k/rosco_m68k) at `ec229f9e64b4`, CERN-OHL-1.2; errata `design/r0/r0-errata.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| rosco-m68k-1: MC68901 MFP address lines wired in reverse order | SCH (bus pin map) | missed | missed | bus-indexed nets on a peripheral against its address pins (MC68901 register-select lines in reverse order) |
| rosco-m68k-2: top silkscreen labels expansion pin 2 as pin 64 | SILK (pin label vs net) | missed | missed | silk pin-number labels against the pad they sit next to (expansion pin 2 labelled 64) |

### libcm-motherboard: Motherboard RevB -> Motherboard RevC

[https://github.com/doppelhub/Honda_Insight_LiBCM](https://github.com/doppelhub/Honda_Insight_LiBCM) at `16e12d8ae7f1`, CC-BY-SA-4.0; errata `Electronics/PCB (KiCAD)/Motherboard/RevB/CARs/CAR028 - Errata.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| libcm-1: D5 diode silkscreen drawn backwards | SILK (polarity mark) | missed | missed | a diode's silk polarity mark against its cathode pad (D5) |

### switch-v5: 5.0.0 -> 5.1.0

[https://github.com/ben5049/switch-v5-hardware](https://github.com/ben5049/switch-v5-hardware) at `05c302550e90`, AGPL-3.0; errata `docs/errata.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| switch-v5-1: SJA1105Q switch 1 ports 3 and 4 I/O supply on 3.3 V where the link needs 1.8 V | SCH (I/O supply domain) | missed | missed | a switch port's I/O supply against the interface standard it is strapped for (SJA1105Q ports 3/4 need 1.8 V) |

### spitfire: Rev 1 -> Rev 2

[https://github.com/rob-smallshire/spitfire](https://github.com/rob-smallshire/spitfire) at `5ba22d2acb77`, GPL-3.0; errata `docs/spitfire-rev-1-errata.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| spitfire-1: custom male DE-9 footprint for J13 is mirrored | LIB (footprint vs part) | missed | missed | a male D-sub footprint's pin order against the mating face (J13 mirrored) |
| spitfire-2: SPI MISO has no pull-up, so it floats with no device selected | SCH (missing pull-up) | missed | missed | a tri-state shared line with no pull (SPI MISO with no device selected) |
| spitfire-3: decoder Y7, the resting all-ones state, selects expansion header J9 instead of nothing | SCH (wiring against design intent) | missed | missed | a decoder's idle output against what it selects (74HC138 Y7, the all-ones state, enables J9) |
| spitfire-4: crystal load capacitors C2 and C6 on 0201 footprints with no value | LIB (footprint vs part) | missed | missed | a crystal's load capacitors with no value and an implausible case size (C2/C6 0201) |

### k30-sbc: Rev 1 -> Rev 2

[https://github.com/transistorfet/computie](https://github.com/transistorfet/computie) at `2dd38015045b`, GPL-3.0; errata `hardware/k30-SBC/revisions/k30-SBC-rev1-errata.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| k30-sbc-1: 74HC253s on a 4.9 mm SSOP-16 footprint; the parts are 6.2 mm wide | LIB (footprint vs part) | missed | missed | an SSOP footprint's body width against the part's (74HC253 4.9 mm against 6.2 mm) |
| k30-sbc-2: ATA DSACK output not inverted into an active-low NAND input | SCH (signal polarity) | missed | missed | an active-low output into a gate input without the inversion the logic needs (ATA DSACK) |
| k30-sbc-3: spare DTACK input on the NAND gate left floating | SCH (floating input) | missed | missed | an unused logic gate input left floating (NAND spare DTACK input) |

### z280-sbc: Rev 1 -> Rev 1 fixed

[https://github.com/transistorfet/z280](https://github.com/transistorfet/z280) at `483d8537dfc0`, GPL-3.0; errata `hardware/Z280-SBC/revisions/Z280-SBC-rev1-errata.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| z280-sbc-1: power connectors upside down (ground on top) and unlabelled | PCB (connector vs mate) | missed | missed | power connector pin order and markings against the convention (ground on top, no labels) |
| z280-sbc-2: flash chip footprint rotated, pin 1 in the wrong corner | LIB (footprint vs part) | missed | missed | a footprint's pin 1 against the part's pin-1 corner (flash rotated) |
| z280-sbc-3: 74HC573 LE driven by /AS directly where it needs the inverse | SCH (signal polarity) | missed | missed | a latch enable's polarity against the strobe that drives it (74HC573 LE on /AS) |
| z280-sbc-4: CTIN1 and CTIN2 on CPLD input-only pins where the CPLD must drive them | SCH (pin function vs datasheet) | missed | missed | CPLD input-only pins carrying nets the CPLD must drive (CTIN1/CTIN2) |

### relaymux: first layout -> smaller LED holes

[https://github.com/PetteriAimonen/relaymux](https://github.com/PetteriAimonen/relaymux) at `77163be0b735`, BSD-2-Clause; errata `pcb/errata.txt`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| relaymux-1: reverse-mount LED footprint hole too large | LIB (footprint vs part) | missed | missed | a reverse-mount LED's hole size against the LED body |

### mmm-v1-alpha: V1 Alpha -> V1 Alpha fixed

[https://github.com/techy-robot/Mighty-Micro-Motors](https://github.com/techy-robot/Mighty-Micro-Motors) at `f2471eab10ce`, CERN-OHL-S-2.0; errata `Design Errata.md`. Holdout round 3, swept blind with pcb-flow `ba7c0560553c` on 2026-11-15.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| mmm-1: MOSFETs bought for the footprint are far smaller than it (PowerPAK size mix-up) | LIB (footprint vs part) | missed | missed | a MOSFET's package size against its footprint (PowerPAK size mix-up) |
| mmm-2: LED circuit designed for a tri-state output, but the driver's status pin is not tri-state | SCH (pin function vs datasheet) | missed | missed | an LED driven from a status pin whose output type does not suit it (the LED circuit assumes a tri-state output; the status pin is not) |

## Holdout round 4

Sealed: its boards and defects are in `holdout/round-4-errata.md`, for the round's scorers only. Rule builders don't open it, or the round's boards and errata; see "A new holdout round".
