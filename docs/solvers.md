# Solvers

pcb-flow's simulators beyond the KiCad-bundled ngspice that `sim_run` and
`sim_board` drive. They come from the Hive's read-only IIC-OSIC-TOOLS tree
(`/opt/eda-toolchain/iic-osic-tools-*`, the chip-flow module's toolchain);
`scripts/lib/solvers.py` finds it (or `HWDE_EDA_TOOLCHAIN`) and runs each
binary through the image's own loader. Nothing is installed, with two exceptions
(`solvers.OWN`), and the tree's own copy is the fallback for both:

- Palace 0.20.0 (`PALACE_VER`), our own build, in `~/tools/versions/palace/0.20.0`.
- openEMS 0.37.0 and its nf2ff (`OPENEMS_VER`), in `~/tools/versions/openems/0.37.0/root`
  (`bin/` and `lib/`). It runs on the tree's loader, hdf5, vtk and boost.

With no tree on the machine, ngspice is the one on `PATH`, if there is one (Ubuntu's
`ngspice` package, say), run with its own init file. The other solvers are missing then.

`HIVE_TOOL_PALACE` and `HIVE_TOOL_OPENEMS` pick another: `image` is the tree's, a
folder is that build. A tree named in `HWDE_EDA_TOOLCHAIN` brings its own.

| solver | kind | version (2026.09 tree) | deck written by |
|---|---|---|---|
| ngspice | circuit | 47 | `sim_solve.py`, `sim_run`, `sim_board` |
| Xyce | circuit (a second engine to cross-check ngspice) | 7.10 | `sim_solve.py` |
| openEMS | full-wave 3D, FDTD | v0.37.0-rc2; v0.37.0 where it is installed apart | `lib/emsolve.py` `Csx` (CSXCAD XML) |
| Palace | full-wave 3D, FEM: eigenmode, driven S-params, electro/magnetostatic | v0.18.1; our own build is v0.20.0 | `lib/emsolve.py` (JSON config + gmsh mesh) |
| gmsh | mesher for Palace | 4.12.1 | `lib/emsolve.py` (`.geo`) |
| OpenVAF | Verilog-A to OSDI compiler, for compact models in ngspice | 20260616 (OpenVAF-reloaded) | `solvers.compile_va` |
| FastHenry2 | quasi-static L / R extraction | 3.0.1 | `lib/emsolve.py` |
| FasterCap | quasi-static C extraction | 6.0.7 | `lib/emsolve.py` |
| thermalfv | board-plane heat spreading, one sheet or every copper layer, + electro-thermal coupling | pcb-flow's own | `lib/thermalfv.py`, `lib/boardheat.py` |

`pcb-flow sim_solve probe` lists them; `pcb-flow sim_solve validate` checks them.

## Trust: every solver earns it on a case with a known answer

A solver's number goes into a board's review only while its validation
case passes. `pcb-flow sim_solve validate` runs each solver on one case whose
answer is closed form and reports the error against a stated tolerance.
Measured on this machine, 2026-10-30:

| case | solver | reference | measured error | tol |
|---|---|---|---|---|
| circuit_ngspice | ngspice | RC low-pass: \|H(fc)\| = 1/√2, step v(τ) = 1 − 1/e | 0.000% | 0.5% |
| circuit_xyce | Xyce | the same deck | +0.017% | 0.5% |
| circuit_xspice | ngspice + XSPICE | d_and truth table + 4-bit ripple counter (exact); adc_bridge -> d_dff -> dac_bridge puts a square wave on the next clock edge + bridge/flop delays; 1st-order sigma-delta ones density = Vin/Vref over 4096 clocks (Vin 0.3137, 0.7071) | logic exact, delay −0.15%, density +0.02% | 0.5% |
| circuit_osdi | ngspice + OpenVAF | Verilog-A 2k over a plain 1k: v = 1/3 | 0.000% | 0.01% |
| circuit_xspice_kicad | KiCad 10.0.9's libngspice (sim_run's engine) | the circuit_xspice decks + the OSDI divider from `.va` source | as circuit_xspice | 0.5% |
| openems_microstrip | openEMS | Hammerstad-Jensen Z0 and ε_eff, 1.5 mm on 0.8 mm of εr 4, 1–2 GHz | −0.1% (Z0), +0.13% (ε_eff) | 2% |
| palace_cavity | Palace + gmsh | closed 40×30×20 mm PEC box, first four modes | +0.025% worst | 0.5% |
| palace_lshape | Palace + gmsh | L-shaped plane cavity, PEC planes, PMC edges, first four modes: Dauge benchmark 2DomA | +0.037% worst | 2% |
| fasthenry_bar | FastHenry | 10×1×0.035 mm Cu bar: R = l/(σwt); L by Ruehli's partial self-inductance | +0.25% (L), 0.00% (R) | 2% |
| fastercap_cube | FasterCap | isolated cube, C = 0.66067813·4πε0·a | −0.10% | 1.5% |
| thermal_fin | thermalfv | 1D fin, θ(tip)/θ0 = cosh(m·dx/2)/cosh(mL) | +0.001% | 0.5% |
| thermal_point | thermalfv | point source on a plate, θ(r) = P/(2πkt)·K0(mr), r = 3, 5, 10 mm | +0.15% worst | 1% |
| electrothermal | thermalfv | strip at fixed volts, R rising with T: hAθ = V²/(R0(1+αθ)) | 0.000% | 1% |

A case that fails is a defect of pcb-flow's deck or reader, or of the tree,
not of a board: fix it before using the solver. Its tolerance is the
reference's own accuracy plus the discretisation a minutes-long solve
allows, and should only tighten.

The openEMS microstrip took two fixes to get there, both kept in
`lib/emsolve.py`. First, the strip-edge mesh follows the thirds rule, with
no line on the edge itself: a line there with thirds lines beside it read
Z0 4.6% low. Second, the reader uses the exact uniform-line identities, so
the probes can sit λ/6 apart instead of one cell apart. At one cell, γ was
ill-conditioned and ε_eff wandered by 10%. Mesh convergence (Z0 at 1.5
GHz): 6×6 cells across w×h 53.20 Ω, 12×8 52.82, 20×12 52.78, 30×16 52.75,
against HJ 52.86. The default is 12×8: about 35k cells, seconds on an idle
machine.

## How each is run

- **Loader.** The tree's ELFs are built against glibc 2.39; the host's is
  newer. Each runs as `$T/lib64/ld-linux-x86-64.so.2 --library-path ... exe`.
  The tree's `liblapack.so.3`/`libblas.so.3` are absolute symlinks into
  `/etc/alternatives` (the host's, which need GLIBC_2.43), so the library
  path names `usr/lib/x86_64-linux-gnu/openblas-pthread` first.
- **Front program.** A machine can put its own program before a tool, for
  example one that runs openEMS on a graphics card. Name it in
  `~/.config/hwde/solver-fronts.json` (or the file `HWDE_SOLVER_FRONTS` names;
  set that empty to switch fronts off for one run):
  `{"openems": "/path/to/program"}`. `solvers.run` then starts
  `program ARGS` in the tool's place, in the same folder and environment, with
  the tree's own command in `HWDE_SOLVER_STOCK` (a JSON argv, to fall back on)
  and the time limit in `HWDE_SOLVER_TIMEOUT` (seconds). It must write the
  same files and printout. A version check and `mpi_command` go to the tree's
  tool. `sim_solve probe` names the fronts in use. The trust rule holds for a
  front too: run `sim_solve validate` and `pcb-flow test-em` through it first.
- **Palace's error estimate is off.** It only steers Palace's own mesh
  refinement, which no case here asks for, and it took 49 to 57% of three runs
  of 21 to 29 minutes. `emsolve.PALACE_NO_ESTIMATE` cuts it to one step in
  every config. One case went from 75 to 53 s, and S, V, I and the probes came
  out the same to the last digit. Take it out of a config that sets
  `Model.Refinement`; until then `error-indicators.csv` says nothing.
- **MPI.** Xyce and Palace are Open MPI programs. `OPAL_PREFIX=$T/usr` and
  `OMPI_MCA_ess_singleton_isolated=1` let them start as a single rank
  without spawning `orted`. hwloc warns that `/sys` is missing (the
  sandbox), which is harmless. Several ranks go through
  `solvers.mpi_command`. `mpirun` listens on every interface, and
  `oob_tcp_if_include` doesn't stop it, so it runs under
  `bwrap --unshare-net`: a network with only loopback in it. Where `bwrap` is
  missing or refused, it says so once and runs one rank without `mpirun`, which
  opens no port. That is slower, so `empalace` allows it as many times longer
  as it asked for ranks. Our own Palace build has a newer Open MPI than the
  tree, so `mpi_command` starts it under that build's `mpirun`, in the same
  loopback-only network.
- **Heavy.** `bin/pcb-flow` runs `sim_solve` under `hive heavy`, one heavy
  job on the machine at a time. Palace and the thermal cases take seconds;
  openEMS takes minutes.
- **Load.** Xyce loads Trilinos's large shared libraries. With the disk
  saturated (load 244, 10-30) its 4 s RC deck took 290 s, almost all of it
  spent waiting, not computing. Each case allows 20 minutes, and OpenBLAS runs one
  thread (its pool busy-waits). The live-solver tests are in test-slow, the long
  full-wave ones in test-em.
- **XSPICE and OSDI (#499).** The tree's own `spinit` names
  `/foss/tools/...` for its code models, which isn't here, so `solvers.command`
  points ngspice's `SPICE_SCRIPTS` at pcb-flow's spinit
  (`~/.cache/hwde/ngspice-init/<tree>/spinit`) with a `codemodel` line per
  `lib/ngspice/*.cm` the tree really has (analog, digital, spice2poly, table,
  tlines, xtradev, xtraevt). `A` devices, `d_*` gates and flops, `adc_bridge`
  / `dac_bridge` then parse. KiCad's bundled libngspice finds no spinit either:
  `simlib` loads the `*.cm` beside it (`lib/ngspice/`) into every engine it
  starts, so `sim_run` and `sim_board` benches may use `A` devices too.
  OSDI: a deck loads its model itself, `.control` / `pre_osdi FILE` / `.endc`,
  in both engines. In a sim_run bench a relative FILE is beside the bench,
  and a `.va` FILE is compiled first with the tree's OpenVAF
  (`solvers.compile_va`, cached in `~/.cache/hwde/osdi/` by source hash).
  The tree's prebuilt `.osdi` (psp103_nqs, r3_cmc, bsimcmg) are in
  `lib/ngspice/`; vacask's under `foss/tools/vacask/lib/vacask/mod/` are for
  VACASK. `bin/openvaf` is an absolute symlink into `/foss`: pcb-flow runs
  `openvaf-r`. Gotcha: an integrator cap with no DC path needs `uic` and an
  `.ic`, or the operating point is singular and the loop starts saturated.

## Studies for boards

- `pcb-flow sim_solve line --w W --h H --er ER [--t T] [--z-target OHM]`: a
  bare microstrip in openEMS, read by three voltage and two current probes
  (Z0 = √(V·dV/dx ⁄ I·dI/dx), exact on a uniform line whatever its standing
  wave). It is set beside impedance.py's 2D quasi-static solve of the same
  cross-section. A disagreement past 3% exits 1: one of the two is wrong
  for that geometry. A JLC-style 0.34 mm line on 0.2 mm of εr 4.4:
  53.34 Ω full-wave against 53.70 Ω quasi-static (−0.68%). This is the check for an RF board's controlled
  impedance before the fab's calculator is trusted.

- `pcb-flow sim_solve planar-geom --pcb B --region X0,Y0,X1,Y1 --port X,Y,DIR,W ...`
  then `pcb-flow sim_solve planar --geom G.json [--excite all|0,1] [--touchstone F.s2p]`:
  S-parameters of a planar microstrip circuit cut from a board. planar-geom
  takes every copper item on one layer in the region (any net; custom pads
  as drawn, via geom.py's new `_custom_pad`; NPTH skipped; holes split since
  CSXCAD polygons have none) and the dielectric under it from the board's
  stackup. planar draws the copper as PEC polygons over an infinite ground,
  adds a straight feed per port (half a wavelength) ending in a 50 Ω lumped
  port, and splits each feed's three voltage probes into the wave going in
  and the wave coming out, moved to the reference plane, with the feed's gamma
  fitted over the band so a standing-wave null can't upset it. One openEMS run
  per excited port. Measured on a 30 mm 50 Ω thru (FR4 1.53 mm, 6 GHz): |S21|
  within 0.04 dB from 1 to 6 GHz, |S11| below −19 dB (the probe split's
  floor), phase within 2% of the quasi-static line; 80 s, 44 MB. hw-lab
  rf-kit's F5 open-stub notch (designed for 2.45 GHz): notch at 2.466 GHz,
  −56 dB, 3 min. Below f_max/8 the pulse carries little energy and the
  answer is noise. Limits: infinite ground (so not antennas, nor a coupon's
  finite ground), ports must leave the circuit straight.

- `pcb-flow sim_solve board --pcb B --region X0,Y0,X1,Y1 --port X,Y,DIR[,LAYER[,W]] ...
  [--part REF=OHMS] [--symmetric] [--touchstone F.s2p] [--deck-only DIR]
  [--join NETA,NETB]`
  (#455, `lib/emboard.py`): S-parameters of a region of a board with
  every copper layer of its stackup, not one layer over an infinite
  ground. `emboard.extract` cuts the region into plain data (each layer's
  z from the board's stackup, copper per net, via and plated-pad barrels,
  2-pad parts as lumped resistors); `emboard.deck` builds the openEMS deck,
  and refuses one where a port's net touches another net's copper or barrel
  (`emboard.shorts`: a feed strip drawn over a ground via shorts the line in
  the model only; `--join NETA,NETB` allows a join that is meant);
  `emboard.waves`/`sparams` read it; `emboard.study` runs it. A port sits
  on the region's edge (the region is cut at its plane). Its net, width and
  reference layer (the nearest layer with copper under it) come from the
  copper. Every layer's copper crossing the edge near it is carried out
  as a feed, half a wavelength long: signal, coplanar ground (stitched to
  the reference layer) and the plane. The feed ends in a 50 Ω lumped port.
  Three voltage and two current probes on the feed give its own Z and γ
  exactly, so V and I are moved to the plane and S is referenced to 50 Ω
  there: a line drawn at the wrong width reads as mismatched, which PR 442's
  voltage-only split cannot see (its S is referenced to the feed's own Z).
  With every port excited S = B·A⁻¹, exact whatever the far ends reflect.
  The three openEMS traps from hw-lab vna-verify are built in:
  1. every copper plane is a pinned z line, and `Csx.xml()` refuses to write
     a deck whose zero-thickness metal is off the mesh
     (`Csx.sheets_off_mesh`; CSXCAD would drop it with "Unused primitive");
  2. MUR walls, never PML_8 (it grew without bound there);
  3. a derivative-of-Gaussian pulse (`Csx.dgauss`: no DC, f0 = f_max as
     the probe sampling rate).
  The deck's dielectric is lossless, because a conductivity is a loss
  tangent at one frequency only; the loss goes on afterwards (below).
  The mesh uses openEMS's thirds rule on the signal's edges: a line on the
  edge read 48.2 Ω for a 50 Ω line, the thirds rule reads 50.6–51.1 Ω.
  Known answers (tests/test_emboard.py, test-slow; synthetic 2-layer
  coupon, 0.5 mm of εr 4.4, w 0.959 mm = 50 Ω quasi-static, 6 GHz, about
  5–13 s each):
  | case | measured | tolerance |
  |---|---|---|
  | 30 mm thru vs ABCD of the line (impedance.py Z0, ε_eff), f_max/10–f_max (phase, ε_eff from f_max/5) | \|S21\| within 0.05 dB; phase within 0.7% of βl; Z0 back from S 49.7–51.3 Ω; ε_eff +0.4..+1.2%; \|S11\| ≤ −35 dB | 0.1 dB, 1.5%, 3%, 2.5%, −25 dB |
  | open stub 13 mm from the line's centre | notch 3.110 GHz vs c/(4(L+ΔL_open)√ε_eff) = 3.112 GHz (−0.07%) | 2% |
  | mutant: the line twice as wide | Z0 31.2 Ω (its own quasi-static 31.5), so 38% off 50 Ω: the thru check fails | must fail |
  On hw-lab vna-verify's thru row (4 layers JLC04161H-1080B, CPWG 0.43/0.25
  bare over In1, via fences, 30 mm cut between the SMAs; 634k cells, 8 min
  on the loaded tower): ε_eff 2.83–2.87 against field_cpwg's 2.851,
  S21 phase within 1.2° of the line, \|S21\| within 0.05 dB, Z0 53.6–54.7 Ω
  against 53.05 Ω, \|S11\| peaks −22 dB (a 53 Ω line on a 50 Ω reference).
  `line_from_s` cannot read Z0 where βl is a multiple of π, nor phase or
  ε_eff where βl is small (under ~70°).
  The default cell is min(w/5, h/2.5, λ/40) across the signal: at h/1.5 a
  w/h = 3.8 line read ε_eff 4.1 against 3.55, at h/2.5 3.60.
  **Second solver (#616).** `--cross-check palace` solves the same geometry
  and planes by Palace FEM (`lib/empalace.py`, `lib/empalace_mesh.py`) with
  lumped ports at the deck's feed ends, reading V and I at the deck's own probe
  planes through `emboard.feed_lines` and `feed_vi`. It exits 1 on rms |dS| over
  0.05 (off a notch on transmission terms), a transmission notch more than 1 %
  apart or seen by one solver only (unless within 1 % of the band's edge), or a
  feed Z more than 3 % apart at mid band. A reflection dip is printed, not judged:
  a reflection zero moves with the port reference and a transmission zero doesn't.
  On one openEMS S for F5, S11's dip reads 5.00, 4.95 and 4.83 GHz at a 50 ohm,
  51 ohm and own-line reference, while S21's notch stays at 2.4891 GHz. Both solves
  are lossless: the verdict reads openEMS's S from before the added loss, and
  `--loss deck` with a cross-check is refused. The default is refine 1.5, order 3,
  the first setting with F5 shown settled; it took 4.5 GB and 21 to 30 min at 4
  ranks, and two such runs were killed when all `heavy` jobs together hit their
  shared 12 GB cap, so expect to retry.
  Live on rf-kit F5, the full command with `--symmetric` (0.125-5 GHz): S21 notch
  2.4891 (openEMS) / 2.4874 GHz (Palace), rms |dS| S11 0.017, S21 0.011, feed Z
  51.89 / 50.82 ohm (2.1 %), S11 dip beyond the band / 4.92 GHz. The first such
  run judged S11's dip and exited 1 on it; this reading of it is a replay of that
  run's kept output under the rule above, not a second solve, and the rule was
  changed after seeing that result. It is the same rule the mesh gate already
  used (transmission dips only). The same Palace S replayed at a planted
  reference: 52 ohm still agrees, 55 and 60 ohm disagree.
  Palace's own notch, against refinement: 2.4721 (refine 1.5, order 2), 2.4860
  (refine 2, order 2), 2.4869 (refine 1, order 3), 2.4874 GHz (refine 1.5, order 3).
  The thru passes its limits at refine 1.5 and fails Z0 at refine 1 (4.2 % at
  order 3). The 13 mm stub is 1.90 % off with a 2 % limit, and isn't moving toward
  the closed form.
  Known gaps: the two solvers' line Z differs by about 1 ohm and which is right is
  open: Palace's feed Z on the thru reads low and rises with refinement (48.4,
  48.8, 49.3 ohm at order 2, against 50 quasi-static). The F5 run at the default
  fails `sparam check` slightly (sigma_max 1.0023 under 0.63 GHz) while Palace's
  own lumped S passes. Lowering the feed fit's f_max/8 hold doesn't change it, and
  the far and driven probes' power differs by about 0.2 % there with a sign that
  changes with the mesh, so read it as probe accuracy; the output prints that
  check beside the verdict. `estimator_check` in the JSON (Palace's lumped S
  shifted to the planes) agrees on the notch and passivity only: its S21 runs a
  constant extra delay, about 1 mm per port on F5, so don't read its rms |dS|. The
  cause isn't traced; the port's end discontinuity is a guess. Checked on 2-layer
  microstrip only.
  A sheet with a hole (rf-kit's S3 ring) needs the hole wound the same way as
  its outer loop: wound the other way, as shapely gives it, OCC's fragment with
  a port face returns the solid under the sheet with no faces, the floor gets no
  boundary condition, and the run still solves (S21 about -500 dB). `surface()`
  now winds it right, and `physical()` refuses any volume left with no faces.

  **Drawn and built impedance (#2101).** The deck draws copper as sheets and
  leaves the solder mask out, so an outer line reads high: a pair 0.2718 mm
  wide with a 0.20 mm gap is 117.5 ohm in the deck and 100.0 ohm on the board.
  `emboard.as_built` solves every port's cross-section both ways with
  `lib/impedance` (the built one with the stackup's copper and the coating the
  width rules use) and warns over 5 %. `z_ref` is the deck's equivalent of
  50 ohm (100 ohm for a pair): renormalise S to it before you judge a match.
  A line under a mask opening is built bare. If the stackup names no mask, the
  built figure isn't solved and the report says so.

  **Mesh convergence (#616).** `sim_solve board` refines the mesh by 1.5 until
  two runs in a row agree (`emboard.study_converged`): largest |dS| 0.05, a
  transmission dip within 0.5 %, from f_max/8 up. It stops at `--refine-max`
  (2.25 by default) and exits 1 if they still disagree. `--refine R` starts
  finer; `--no-converge` runs one mesh and says so on stderr, and a result
  from it hasn't been shown to settle. Each step costs about 5x the one before.
  **A run cut off while it rings.** A run's record doubles until its last tenth
  is under 1e-3 of the peak, up to `--steps-max` (200000). A run still ringing
  there prints `cut off at N steps` and exits 1, and its row in `runs` has
  `rang_down: false`: the cut puts a ripple on S that can read as gain
  (one 13 mm stub board: sigma_max 1.081 cut at a tail of 5.9e-2, 1.000 once
  it rang down). Raise `--steps-max`, or solve with `--loss deck`: the board's
  own loss damps the ringing.
  `refine` divides every cell in all three axes; `--fine` moves only the
  cells at the signal's edges, so don't use it to judge convergence.
  Two traps this found, on rf-kit's F5 (2.853 mm stub on 1.53 mm of FR4):
  1. A mesh line inside a thirds-rule cell widens the sheet, which takes the
     whole cell it starts in: the notch read 2.319 GHz at the default mesh.
     Those cells are now kept clear (`mesh_axis(edges=)`):
     | refine | cells | notch | sigma_max | feed Z, eps_eff at 2.5 GHz |
     |---|---|---|---|---|
     | 1 | 125k | 2.489 GHz | 1.0007 | 51.8, 3.45 |
     | 1.5 | 284k | 2.489 GHz | 1.0007 | 51.6, 3.45 |
  2. Per-frequency Z and gamma on a feed are noise where its probes see no
     wave (the far port at a notch read 58 ohm, eps_eff 3.3 for 3.65, and a
     real gamma of 1.3 Np/m on a lossless line, which read as sigma_max 1.006).
     `fit_feed` fits Z(f) and eps_eff(f) over the band with gamma imaginary, and
     `feed_vi` solves (a, b) over all five probes. The fit is read only over the
     band that carried the line, is held at its end values outside, and is
     refitted at a lower degree (then clipped) if it leaves 1 <= eps_eff <= 1.05 er
     or half to twice the drawn line's impedance (#1648). With gamma imaginary, passivity
     says nothing about the fitted phase, so eps_eff was checked on its own: a
     30 mm thru's probe-to-probe phase over the long baseline averages within
     about 1 % of the fit (it ripples, on a 51-53 ohm line in a 50 ohm system).
  3. A driven feed's standing wave near a stopband pulls that fit too.
     `feed_lines` fits a port's line from the runs that don't drive it, if they
     carry the line over at least half the band (fit weight at least a tenth of
     the feed's peak; F5's far feed covers 91 %). Otherwise, as on a filter's or
     an isolated port's far feed, every run's probes go in. A mirror 2-port
     excited once uses its far feed's read for both ports. Replayed on F5 at
     refine 1, with no new solve:
     | excitation | fit from | Z at 0.6 / 1.5 / 5 GHz | sigma_max | points over 1.001 |
     |---|---|---|---|---|
     | two runs | all runs (was) | 51.95 / 51.30 / 52.70 | 1.0007 | 0 |
     | two runs | undriven (now) | 51.41 / 51.61 / 53.34 | 1.0007 | 0 |
     | one, `--symmetric` | each port's own read (was) | port 0 driven: 52.14 / 51.08 / 51.58 | 1.0032 | 50 |
     | one, `--symmetric` | far feed for both (now) | 51.41 / 51.61 / 53.34 | 1.0006 | 0 |
     The notch stays at 2.4894 GHz: this moves S phase and the band edge
     (two runs, was against now: rms |dS| 0.0065, max 0.029 at 5 GHz), not a dip.
     The bandpass fallback is tested on synthetic probes only, not on a solved
     filter.
  The stub's answer is not a closed form: 2.24 to 2.44 GHz depending on
  whether L runs from the line's centre or edge, since a T-junction this wide
  is in neither. Settled is not the same as right: the check on 2.49 GHz is the
  Palace cross-check.
  `impedance.field_cpwg(w, g, h, t, er, ground_w)` is the public CPWG
  solve (vna-verify's 0.43/0.25 on 0.2444 mm of 3.91: 53.05 Ω bare).
  Hooks for 3D studies (#479, #481): `deck(..., extra=fn)` gets the Csx
  and a context (stack, ports, fixed/pinned mesh lines) before the mesh
  is smoothed. Limits: ports must be axis-aligned on the region's edge;
  connector bodies (SMA) are not modelled (#479).
  `waves` and `port_vi` still read per frequency; `study` doesn't use them.

- **Loss on `planar` and `board` (#553, `lib/emloss.py`).** Both Touchstones
  now carry loss by default. `--loss line` adds it per port's uniform section,
  `--loss none` gives the old lossless S, and `board --loss deck` puts the
  dielectric in the deck as overdamped Lorentz poles fitted to the model, so
  stubs and resonators lose too (the conductor still goes on per section).
  `--foil std|rtf|vlp|hvlp|smooth`, `--roughness hammerstad|huray`,
  `--loss-length L1,L2`. The result's `loss` and the Touchstone's comments say
  what went on.
  - Dielectric: Djordjevic-Sarkar from er and tan δ at one frequency (`DS`);
    tan δ comes from the board's stackup block, by height across a gap, at
    1 GHz, or 10 GHz for Rogers (`df_ref_hz`). No value in the block: 0.02,
    with a warning.
  - Conductor: `Rdc sqrt(1 + j f/fc)` with Wheeler's incremental-inductance
    factor from the field solver; roughness multiplies R and the reactance
    that goes with it comes from a Kramers-Kronig integral (`causal_x`).
  - Applied as lossy(l) · lossless(l)⁻¹ at each port, with a through path split
    l/2, l/2 (measured on the copper). On a uniform line that is exactly the
    lossy line. **Copper off the through path keeps its lossless Q** in `line`
    mode (a warning says how much): a notch or filter's depth is still
    overstated by the conductor, and by the dielectric unless `--loss deck`.
  - **Assumed, not measured:** no fab here publishes its foil, so `std` (rms
    2 µm) is a typical value and `foil_assumed` says so; FR-4's tan δ 0.02 in
    stackups.yaml is also assumed. Not modelled: solder mask, roughness per
    surface, return-current crowding in the plane below about 3 MHz (up to 40%
    of a 0.2 Ω/m R, nothing at RF).
  Known answers (tests/test_emloss.py):
  | case | measured | tolerance |
  |---|---|---|
  | DS from FR408HR's 3.68 / 0.0092 at 2 GHz vs its table at 0.1–10 GHz (Isola's values as listed on Knowde, a secondary source) | Dk within 0.7%; Df within 7% from 1 GHz (at 100 MHz 26%: the laminate's Df falls, DS's does not) | 1%, 7%, 30% |
  | Kramers-Kronig on DS, 10 MHz–60 GHz | ε′ within 2e-3 (7e-5 at 0.1–10 GHz) | 2e-3 |
  | α_d, 3.06 mm on 1.6 mm of 4.4, tan δ 0.02 at 1 GHz | 2.98 dB/m vs Pozar's 3.01 (field solver's true filling factor vs the secant) | 2% |
  | smooth α_c vs Wheeler on Hammerstad-Jensen's closed form with thickness, 4 geometries | within 4% | 10% |
  | series R vs FastHenry (live) | 1 kHz: the two Rdc's exactly; 10 MHz +2%, 100 MHz −10% | 1%, 15% |
  | vna-verify thru, dielectric vs its bands.py (no openEMS) | within 0.6%; rough copper adds 0.27 dB to 0.47 dB at 4.4 GHz on 40 mm | 2% |
  | add_line_loss on a lossless line's S vs the lossy line's | 1e-15 | 1e-12 |
  | the two ways on a 30 mm openEMS thru, tan δ 0.02, 0.3–6 GHz (live): poles in the deck vs add_line_loss | +5.9% at 6 GHz (0.03 dB) at refine 1, +5.1% at 1.5, the worst point; the pole fit is about 1% of it, the rest isn't traced | 8% |
  | the permittivity computed back from the deck's XML, top at 6, 20 and 40 GHz (no openEMS) | er within 2e-3, tan δ within 8% (before 2026-12-25 the relaxation time was rounded to 12 decimals: 0.0 at 20 GHz, so no loss at all) | 2e-3, 8% |
  | a conductivity in the same deck at 3 GHz (live) | matches the line at 3 GHz; flat, so about 10× too much at 300 MHz (0.26 vs 0.027 dB) | 5% |
  | `sim_solve board` end to end on that thru (live) | `sparam check` passes with the loss on; 0.66 dB at 6 GHz | must pass |
  | kb/em-solvers' 3.46 dB/m, same deck rerun with and without tan δ | 0.243 dB at 1 GHz = 3.04 dB/m over the 80 mm between its planes vs 3.01; the 3.46 divided by 70 mm | explained |
  A lossy deck must tell the feed fit its alpha (`study(feed_alpha=)`; `--loss deck`
  does): it holds γ imaginary, so otherwise the feeds' length between plane and
  probes stays in S (12 mm on a 30 mm thru read +40%).
  Not run: a real board with loss, a stub's depth in `--loss deck` against a
  closed form, Palace as the second solver for loss, vna-verify's measured S21.
  | planted tan δ ×10 | 10× the dielectric dB | 3% |

## S-parameter files: quality and macromodel (#483)

`pcb-flow sparam check F.sNp` and `pcb-flow sparam fit F.sNp --out F.cir`
(`scripts/sparam.py`, `lib/sparam.py`).

- **check** gives the IEEE P370-2020 frequency-domain quality metrics,
  each 0-100 % with the standard's quality level. The code is a
  line-by-line port of the standard's open code
  (opensource.ieee.org/elec-char/ieee-370, TG3/qualityCheckFrequencyDomain.m,
  BSD-3). The metrics:
  - passivity: largest singular value of S per point;
  - reciprocity: mean |S_ij - S_ji|;
  - causality: the turning direction of each S_ij in the complex plane.

  A metric is an average, so check also lists every frequency point that
  fails. The verdict fails on any of them (exit 1):
  - sigma_max > 1 + 1e-3;
  - |S_ij - S_ji| > 1e-2;
  - a counter-clockwise turn more than 30x the median turn of its 21
    neighbours;
  - or a P370 level below "acceptable".

  Warnings cover what a transient sim needs from the band: a DC point or a
  start within 1.5 steps of it, a uniform grid, a real DC point, a step
  under 90 degrees of transmission phase, and a phase that extrapolates
  to 0 at DC.
- **fit** runs scikit-rf's VectorFitting (Gustavsen & Semlyen). It is
  imported from the tree's dist-packages, so pcb-flow's lock doesn't change.
  It takes the lowest order whose rms |dS| is under `--target-error`
  (default 1e-3), enforces passivity, and writes `.SUBCKT NAME p1 .. pN`
  (ground-referenced, z0 from the file). `--verify` runs that subckt
  through ngspice AC (port k behind 2 V and z0, the others in z0, so
  S_ik = V_i and S_kk = V_k - 1) and compares the result with the file.

Measured, 2026-11-01:

| case | result |
|---|---|
| 5-section RLC ladder, exact S (ABCD), 0-6 GHz, 401 points | 100 / 100 / 99.98 %, no failing point |
| the same with Im(S21) conjugated at 1.5, 3, 4.5 GHz | nonreciprocal and noncausal at exactly those points |
| the same with \|S11\| = 1.05 at 0.75, 3.75 GHz | passive_violation at exactly those; noncausal turns at the points next to them |
| P370 sample S5_M1_plugandplay.s2p (VNA, 6 MHz-60 GHz) | 100 / 99.29 / 53.69 %, passes (sigma_max 1.0004, \|S21-S12\| <= 2.8e-3) |
| P370 sample Test8_afterAFR_42p5.s4p (de-embedded) | fails: passivity 95.13 % (inconclusive), sigma_max 1.14 above 45 GHz |
| ladder fit -> subckt -> ngspice AC | 4 complex pole pairs; fit rms 5.22e-4, max 3.73e-3; ngspice rms 5.23e-4, max 3.73e-3 |
| S5_M1 cut to 6 MHz-18 GHz (2992 points), `--target-error 5e-3 --verify` | 16 pairs + 2 real poles, passive as fitted (sigma_max 0.995); rms 2.68e-3, max 2.67e-2; ngspice the same to 4 digits |

scikit-rf gotchas, worked around in lib/sparam.py:
- With a DC point in the data its fit is 1e-2 worse, so the DC point is
  dropped before fitting.
- auto_fit is unstable (a 1e-13 change in the data moved it from 6 to 8
  poles). pcb-flow does its own order search on a copy decimated to 400
  points, then fits the chosen order on every point.
- The fit leaves real poles at 1e14-1e30 rad/s. Written as SPICE, they
  become sub-pOhm resistors that ngspice clamps, which wrecks the model.
  They are folded into the constant term.
- `is_passive()` has no tolerance, and a ladder's S(inf) = diag(1, -1)
  sits on the unit circle. pcb-flow judges passivity itself on 0..10 f_max and
  at infinity, with a 1e-6 tolerance.
- `Network.passivity` is an element-wise sqrt of S^H S. Only its diagonal
  means anything.

A long channel (ns of delay over tens of GHz) needs hundreds of poles
without delay extraction. The fit reports `target_met: false` instead of
pretending.

`sim_solve planar` runs check on its own S. It judges only the excited
columns: passivity per column, and reciprocity once both S_ij and S_ji
ran. The result is `quality` in the output, and the command exits 1 when
the check fails. Excite every port (its default): S = B A^-1 and the 30 mm
thru passes (sigma_max 1.0008, no failing point, 0.125-5 GHz, tests/
test_solvers.py). One column leaves the far 50 ohm end's reflection in it,
about -19 dB on a thru, and that fails.

## Plane cavities on real shapes (#498)

`check_pdn_z` keeps the closed form on a plane that fills its bounding box and
cuts any other shape into rectangles, joined by segmentation
(`scripts/lib/planecav.py`). Mode frequencies come from a count of modes below a
frequency, so a degenerate pair or a mode with a node on every port is not
missed. `--palace-check` runs Palace eigenmode on the true polygon, with PEC
planes and PMC open edges, which is the same physics as the modal sum.

| case | reference | measured error |
|---|---|---|
| one rectangle, modes | closed form | under 0.001% |
| rectangle cut in 2, then 4 off-centre, first six modes | the rectangle whole | under 0.5% at 2 and 1 mm strips |
| L, first four modes, 50 mm squares | Dauge's benchmark 2DomA | 0.77%, 0.48%, 0.27%, 0.15% worst at 12.5, 6.25, 3.1, 1.6 mm strips |
| right triangle, first four modes, staircase | exact sqrt(m^2 + n^2) | 2.3%, 0.8%, 0.4% worst at 16, 32, 64 cells |
| Z12 across a join, 10 kHz to 200 MHz | `cavity_z` on the whole rectangle | under 1% (Z11 under 2%) |
| Palace L, first four modes | Dauge's benchmark 2DomA | +0.088% worst at 6 mm mesh, +0.037% at 3 mm |
| segmentation on network-switch's `+3V3/GND` polygons, first four modes | Palace eigenmode, 6.8 mm mesh, one mesh only | 1.4% worst |

What it does not model: fringing at open edges (PMC, like the closed form); vias
or stitching between the planes; antipad fields, which only count if they empty
half a raster cell. Each pair's `shape.convergence` compares a run with cells and
strips halved. A ragged pour cut up by traces does not settle: on hi-fi `core`
the first mode of `+3V3/GND In2/B.Cu` moves 14% (warning
segmentation_unconverged). Treat a plane like that as not yet modelled.

## PCB antennas (#481, #371)

`pcb-flow sim_solve antenna` solves a board's own antenna copper in openEMS on its
finite ground, with a PML_8 box and NF2FF: S11, Zin, gain pattern, directivity,
radiation efficiency (`scripts/lib/emantenna.py`). The port is lumped, in the
plane across a gap or between layers:

```
pcb-flow sim_solve antenna --pcb B --feed X,Y,F.Cu,B.Cu --band 2.3e9,2.6e9 \
    --region X0,Y0,X1,Y1 --ground GND_A9 [--outline X0,Y0,X1,Y1] [--cut BOX] \
    [--short BOX] [--fine MM] [--loss] [--converge] [--threads 4] --out DIR
```

`--region` is the antenna's own copper: other nets stop there, ground nets stay
whole. `--outline` cuts one coupon out of a panel. A ground net matches with or
without KiCad's sheet slash, and one with no copper is an error (a deck without
its ground plane still runs and looks like an answer). `--deck-only DIR` writes
the deck and prints its size. Run `--deck-only` under `heavy --quick` first.

Known answers, new mesh (#622), 2026-11-02, lossless decks:

| case | reference | measured | moved under refinement |
|---|---|---|---|
| dipole, X = 0 | none, strip dipole: reported, not judged | 936.1 / 939.1 MHz at 2 / 1 mm | 0.3% |
| dipole, R at X = 0 | about 70 ohm, the thin-wire 73 less the shortening | 70.4 / 70.3 ohm | 0.1% |
| dipole, directivity at 0.95 GHz | 2.15 dBi | 2.184 / 2.176 dBi | 0.008 dB |
| dipole, efficiency | 1 | 0.995 or better | |
| patch 38 x 29.5 mm, TM010 | 2.328 GHz (earlier openEMS, kb/em-solvers.md); 2.394 GHz (cavity + Hammerstad, usual error a few %) | 2.332 / 2.332 GHz at 2 / 1 mm | under 0.1% |
| patch, Dmax at 2.35 GHz | none, 6.85 is reported | 6.854 / 6.856 dBi | 0.002 dB |
| patch TM010, Palace eigenmode on a quarter patch, order 2 | openEMS 2.332 GHz | 2.293 / 2.302 GHz, Q 55 / 54.8, at 2.5 / 1.6 mm mesh | rising, not converged; 1.3% low |

The dipole at 1 GHz reads about 90+j50 ohm against the thin wire's 73+j42. A strip
is a thick dipole, which is the likely reason; that is reasoned, not checked
against a table. Efficiency reads 1 on these decks because they have no loss. No
known answer has checked `--loss`'s efficiency on an antenna.

Three things decided the numbers:

- **The boundary.** `emboard` uses MUR because PML_8 grew on vna-verify. Here
  PML_8 is stable on the dipole and tracks MUR, so antennas use it.
- **The mesh.** Without #622's clear thirds cells the patch read 2.226 GHz at 2 mm
  and 2.274 at 1 mm. Lines nearer than 0.6 of `fine` merge, because the time step
  follows the least cell: the 1 mm dipole went from about 16e9 to 5e9 cell-steps.
  A feed's line outranks pinned and edge lines in that merge, so a feed
  within 0.6 of `fine` of a conductor edge's line keeps its line and the edge
  line gives way. Two feeds that close on one axis can't both stay, so
  `emantenna` refuses before the run and names the feed that is off the mesh
  (#904). Before that fix the edge line won, the port drove nothing, its V
  and I came back exactly 0, and the solve stopped with a ZeroDivisionError
  only after the whole run.
- **The record.** Three corner-to-corner trips of the domain after the pulse. A
  run whose last tenth is over 1e-3 of its peak reruns from zero for a length
  extrapolated from its decay. So `converge` starts the finer mesh on the record
  the coarser one ended with, and `record=` sets the first one when it's known
  (the patch: 26 ns, against a first guess of 10).

**TI's AN043 IFA tunes only on a thinner board.** Same copper, TI's 15.2 x 30 mm
ground, er 4.4, lossless, against TI's match across 2.4-2.48 GHz:

| board | mesh | S11 minimum | -10 dB band |
|---|---|---|---|
| 1.6 mm | 0.25 / 0.17 mm | -7.4 dB at 2.291 GHz / -8.2 dB at 2.309 GHz | none |
| 1.0 mm | 0.25 mm | -10.4 dB at 2.389 GHz | 2.377-2.413 GHz |
| 0.8 mm | 0.25 / 0.17 mm | -12.7 dB at 2.438 GHz / -14.4 dB at 2.456 GHz | 2.395-2.487 / 2.401-2.517 GHz |

This is a fit, not a passed known answer: AN043 states no thickness, 0.8 mm is
the value tried that works, and the search for TI's real board found none. TI's
dongle is described as 4-layer, so its ground may also not sit a full board below
the antenna. The tuning still moves about 0.7% between these meshes, so read it
to about 20 MHz. Copying this antenna onto a plain 1.6 mm board puts it well below
the band, which is what rf-kit's A9 coupon is there to measure.

Real board, rf-kit A9 (`--feed` between the feed and B.Cu, past the ground edge,
with loss, 1.53 mm, er 4.5, tan d 0.02): 2.260 / 2.248 GHz at 0.25 / 0.17 mm (0.5%,
converged), S11 -9.8 dB, efficiency 0.85 and Dmax 2.14 dBi at 2.45 GHz. A prediction
until the coupon is measured; nothing has compared it with hardware.

`check_antenna`'s `pcb_antennas` row (`reference/constraints_schema.md`) judges
the copper itself: keep-out on every layer, feed and short on the copper, ground
edge, the copy against `reference/pcb_antennas.yaml`, and a `sim` result against
its band. The `feed` of a row with a reference is where the reference's anchor
goes, so it sits on the ground edge: 0.08 mm off reads as a 10% copper difference.

## Vias and launches in 3D (#479, #599)

`pcb-flow sim_solve via` solves one via in openEMS, cut from a board
(`--pcb B --via X,Y`) or from a stack (`stackups.yaml`): signal barrel, pads,
antipads, return vias, stub. It writes an s2p and reports S, effective Z from a
TDR of S11, the stub notch against `check_via_stubs`'s closed form, and the power
lost, 1-(|S11|^2+|S22|^2)/2-|S21 S12|. `pcb-flow sim_solve launch` does an edge SMA on a line: a
coax port on the jack's face and two runs, the coax absorbing and then shorted
(`scripts/lib/emvia.py`). The Palace cross-check on one via is
`emvia.palace_run`, not a flag. `check_via_stubs` gains `via_return_far` and
`via_no_return` (nearest return via over a tenth of a wavelength at the knee, a
rule of thumb) and prints `f_em_est_ghz` beside its bound.

For differential pairs the check can also print what a trained model expects
(#1991). Set `PCBFLOW_VIA_SURROGATE` to the model's command, for example
`"/path/.venv/bin/python /path/via-surrogate/model/pair_predict.py"`, and the
report gains `via_pairs`: per via pair the frequency its stub blocks, with a
range, beside the pair's own top frequency; what the two vias lose and reflect
at that top frequency, each with a range, or why there is no such number; the
pairs it left out and why; and how many fast vias have no speed in constraints.
The loss is of the vias alone, into lines of the pair's own impedance: the
tracks' loss comes on top. Its range is the model's worst miss on pairs it had
not seen, so a new pair can fall outside it. The ground vias within 4 mm are
sent along (through vias on nets with a pour); a ground pad with a hole is not. It is a note and never a
finding: a model that fails or hangs leaves `via_pairs.error`. What the command
reads and prints is in `scripts/lib/pairvia.py`. It uses the line width that
gives the pair its `impedance_ohm`, not the board's own tracks.

The same command answers the other fast vias, and the report gains
`via_singles`: per via whether it blocks a frequency under 30 GHz and where, and
the lowest and highest impedance a fast edge sees through it, each with a
range, or why there is no answer. These use the board's own track widths. A
command that only knows pairs leaves `via_singles.error` and the pairs as they
were. What is sent and read is in `scripts/lib/singlevia.py`.

Read these before relying on a number:

- Give a deck the antipad the board really has. In KiCad a
  plane's hole around a signal via is the larger of the antipad and the
  zone's clearance, and that clearance has the netclass clearance as its
  floor: a smaller zone local clearance or a `.kicad_dru` rule on its own
  did not shrink the hole on a 6-layer coupon. Measure the hole on the
  filled board or its gerber, not from the rule you wrote.
- The closed form c/(4 L sqrt(er)) is an upper bound. The pads load the stub: a
  2.4 mm stub reads as 2.8 mm, a 1.15 mm one as 1.6 mm. `viastub.EM_LOAD_MM` is
  0.45 mm from those two stacks, a figure to read beside the bound; the check's
  ratios do not use it.
- Power lost is the figure to compare between decks. These decks are lossless, so
  it is what leaves the walls as a parallel-plate mode, and it does not depend on
  the reference. S11 and S21 at 50 ohm carry the line's own step: the deck has no
  mask and zero-thick copper, so JLC's 50 ohm microstrip reads 54 ohm (Hammerstad on
  the same geometry gives 53.7), a ripple up to -22 dB in S11 and 0.025 dB in S21
  that moves with the region's length. A coarse grid under a zero-thick strip reads
  low, and falls as the square root of the cell: zcoupon's deck reads 50 on a 0.08 mm
  grid, where a static 2D solve of its section gives 49.9 (53.1 at 0.005 mm). A line
  that reads the real board's figure without mask is a warning, not a pass.
- A launch's extracted |S21| and |S12| differ by a little, and it is not the structure:
  S21/S12 is .99752, .9977, .99811 at 4.4 GHz with refinement, about f^2, and worst
  .50, .47, .39% to 6 GHz. It is in the raw probes (the reciprocity products of the two
  runs, with no reference plane in them), it shrinks with the mesh, and its cause is not
  found. It was 1.8% before the coax's probes got their distance's sign: they sit on the
  board side of the mating face, so a positive distance put the plane 10.4 mm off the face
  and fitted nearly as well. Every launch S from before that fix has the wrong phase in
  S21 and S22, and S21 and S11 about 0.01 and 1.5 dB off. `launch_study` still returns
  S21 = S12 = sqrt(S21 S12) and says how much that took out (`imbalance`), and power lost
  uses the product. A via's two ports are alike and its S is reciprocal to the digit, so
  neither changes it.
  On a board deck the same kind of miss was the reading (next bullet). That was not tried
  on a launch, whose far side has other loads.
- **When a board deck misses reciprocity, read the ports' own ends before you doubt the
  solve.** `sim_solve board` reads V and I on each port's feed strip and takes them for all
  the power that crosses there. A strip nobody gave a port, or a wave wider than the
  current loop, carries some past it, and S21 and S12 miss by different amounts. Every
  port now also has voltage probes across its own 50 ohm end, where a sound solve is
  reciprocal whatever the feeds do, and `reciprocity` in the result has both scores
  (`emboard.terminal_s`; it needs every port driven). On a network card's sockets
  (P370, 99 is acceptable):

  | deck | on the strips | at the ends |
  |---|---|---|
  | SFP, coarse | 99.060 | 99.995 |
  | SFP, fine | 98.816 | 99.994 |
  | QSFP, coarse, 8 ports | 97.809 | 99.989 |

  Record length, mesh and loss were not the cause. On the QSFP deck three narrow wires beside
  the lanes carried most of what was missing. The run and `--deck-only` now
  name each such strip (`loose`): give it a port. A sound solve doesn't make S right: its
  terms are still off by about the miss, so take that off the margins. The verdict is
  still read on S as the strips give it.
  Both scores need a record that has died out: an open strip with no loss beside a 4 mm pair
  rang to the step limit and left 95.997 on the strips and 98.10 at the ends.
- A thru's S11 at 50 ohm hangs on what the deck's line reads, more than on the launch.
  Two launches and 6 mm of ideal line read -21 dB worst to 4.4 GHz at Z 54, -25 at Z 50.
- The excess against the deck's own Zc depends on the jack's plane when that Zc is not
  50 ohm. From the face, 54 ohm runs through 9.4 mm of 50.6 ohm coax, which alone can read
  -22 dB against 54 (-20.1 dB at 4.4 GHz here), so move the plane to the board edge first
  (table). Power lost does not move with either plane.
- Region radius matters: 3 mm kept two of a coupon via's returns and read 4x the
  loss, so the default is 6 mm.
- The walls absorb what a real board's plane edges reflect. A one-via figure is
  not the coupon's whole cavity.

Known answers, openEMS (no loss, no mask, zero-thick copper). Cells and dt grow
fast: the z mesh and small features are where the timestep goes.

| case | refine | cells | dt, fs | wall, s | result |
|---|---|---|---|---|---|
| coax via, 8 returns, 2.4 mm | 1 / 1.5 / 2.25 | 276k / 769k / 2.83M | 78.1 / 49.4 / 28.0 | 94 / 471 / 903 | Z 50.6 / 49.0 / 48.7, delay 17.39 / 15.94 / 15.59 ps |
| 2.4 mm stub, er 4.3 | 1 / 1.5 / 2.25 | 376k / 1.05M / 3.55M | 74.9 / 44.8 / 29.2 | 87 / 534 / 1808 | notch 12.44 / 12.96 / 12.85 GHz, closed form 15.06 |
| #599, 1.15 mm stub | 1 / 1.3 / 1.69 / 2.2 | 962k / 1.73M / 3.48M / 7.34M | 37.6 / 27.5 / 20.2 / 14.9 | 1182 / 966 / 2065 / 3453 | notch 21.24 / 21.73 / 21.94 / 22.36 GHz, closed form 31.43 |
| #599 blind twin | 1 / 1.3 | 962k / 1.73M | 37.6 / 27.5 | 1411 / 884 | no notch to 40 GHz |
| zcoupon VIA2X via | 1 / 1.5 | 540k / 1.29M | 63.5 / 38.5 | 542 / 1081 | power lost -0.015 / -0.014 dB at 4.4 GHz, -0.048 at 8 |
| zcoupon SMA launch | 1 / 1.25 / 1.5 | 790k / 1.37M / 2.37M | 69.4 / 54.6 / 38.4 | 278 / 486 / 1765 | at 4.4 GHz S21 -0.053 / -0.052 / -0.054 dB, S11 -23.0 / -23.5 / -22.8 dB, lost 0.72 / 0.73 / 0.72%; excess against the deck's own line, jack plane at the board edge, -28.4 / -28.2 / -28.6 dB |

The coax via's closed form (cage, `cage_lc`) is 54.2 ohm and 16.6 ps; the converged
deck is 10% low in Z and 7% low in delay, the pads' capacitance. Palace (driven,
`palace_run`) agrees within 1 dB of |S21| to 20 GHz on the coax via (62k elements,
order 2, 954 s), within 0.49 dB in 2 to 10 GHz on the stub, and puts its notch at
13.1 GHz on two meshes (76k, 98k elements), 1 to 2% above openEMS.

The notches are not converged in openEMS to the 0.5% the other studies hold to. The
stub's last step is 0.85% and not monotonic. #599 still climbs at 7.3M cells: its steps
are 0.49, 0.21, 0.42 GHz, so a fit through the first three (22.1 GHz) was wrong. Palace
puts #599's notch at 22.75 GHz on 79k and 101k elements (a 0.25 GHz grid; 484 s and
674 s), 1.7% above the finest openEMS, which is climbing toward it. Take the loading
factor as 0.71 to 0.72 for #599 and 0.85 to 0.87 for the stub, from the two solvers'
spread. Add the pads as 0.36 to 0.47 mm of stub; `EM_LOAD_MM`, 0.45, is near the high end of that.

The launch's other reference is a second openEMS deck, not a second solver: zcoupon's
own (`boards/zcoupon/sim/ems.py` in hw-lab; PML ends, PEC side walls, stitching vias,
line reading 50.5 ohm off its grid) gives a launch excess of -38.9, -33.0, -29.7 dB at 2, 3, 4.4 GHz
against -49.6, -38.9, -28.4 here, each against its deck's own line, here with the jack's plane
at the board edge. The figures agree at 4.4 GHz and not below. An earlier, closer match at all
three (-39.8, -34.4, -29.6) was read at the wrong plane, 1 mm into the board. That deck's own
plane is not checked here, and at 54 ohm the low figures swing with where the plane sits.
It loses 0.40% per
launch at 4.4 GHz with conductor loss in, against 0.72% here with none; the walls differ,
and which one is right is not settled.

Not run: the launch has no second solver, and the jack is an assumed coax model, not
a connector's real body. No loss, no mask anywhere. zcoupon's measured S21 on the
hw-lab VNA is the reference still to come.

## What is not here yet

- A connector's real body (`sim_solve launch` has a coax model of the jack);
  Palace for launches and for `sim_solve board` decks.
  Palace on a board's own antenna: only the bare patch has been run.
- `thermalfv` on a board's real copper. check_irdrop already rasterises a
  net into a grid; feeding its grid and current into `thermalfv.joule`
  gives the self-heated trace and neck temperatures check_thermal's
  calibrated curve only estimates.
- Thermal FEM (Elmer is not in the tree), and coupled mechanical stress.
- Palace's electrostatic and magnetostatic modes for capacitance and
  inductance matrices of real structures, cross-checked against
  FasterCap/FastHenry on the same geometry.

## HFSS

Ansys HFSS is the commercial full-wave reference. A licence is money and
the person's call. pcb-flow does not drive it, and nothing here assumes it.
Palace (FEM, the same method as HFSS) and openEMS (FDTD) are the open
stand-ins, each held to its validation case. If the person buys a licence,
a deck exporter beside `lib/emsolve.py`'s would let HFSS check the same
cases.
