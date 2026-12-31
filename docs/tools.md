# Tools and credits

Every external tool pcb-flow runs or can run, what it is for, its licence, and how a fresh
Hive gets it. pcb-flow's own code is MIT; the tools below are other people's work and keep
their own licences. Nothing below is copied into this repository except the patched
Freerouting files and the patch to KRB-Renderer listed in [NOTICE](../NOTICE). The rest
are fetched or found at run time.

`bin/pcb-flow check` reports which of them a machine has and says how to get the rest.

## Board tools (the pipeline needs these)

| tool | version | licence | what for | how it gets there |
|---|---|---|---|---|
| [KiCad](https://www.kicad.org/) (`kicad-cli`, `pcbnew`, its stock symbol and footprint libraries, 3D loaders) | 10.0.9 | GPL-3.0-or-later (libraries CC-BY-SA-4.0 with an exception) | ERC, DRC, plots, Gerbers, the SWIG board edits, the symbols a schematic places | Hive: the shared tools folder. Fresh Hive: `bin/pcb-flow tools` unpacks the official AppImage (sha256 pinned, no root, no FUSE; the unpack runs with an 8 MB DwarFS cache, one worker and `MALLOC_CONF=dirty_decay_ms:0,muzzy_decay_ms:0`: with the runtime's own sizing, up to 1.5 GB, it held about 1.8 GB and was OOM-killed in a 1500 MB job, and a 32 MB cache was OOM-killed in 4 of 7 such jobs; with these, ten unpacks in a row in 1500 MB jobs with no swap on a busy machine all finished, 96 to 162 s each, with brief peaks of 0.59 to 1.16 GB of anonymous memory; a caller's own values win). Linux aarch64: KiCad 10 from KiCad's PPA (one root step, which `pcb-flow tools` prints). Other OS: see Platforms below |
| [KiCadRoutingTools](https://github.com/drandyhaas/KiCadRoutingTools) by Andy Haas (KRT) | 0.25.3 pinned in `bin/tools.py`; newer ones live side by side in the Hive (`projects/tool-versions`) | MIT | `route_escape`, `route_critical`, `route_auto`'s finishing pass: Rust grid router, BGA fanout, differential pairs. Called through `scripts/lib/krt_launch.py`, which carries our local patches | Hive: shared tools folder. Fresh Hive: `bin/pcb-flow tools` (zip and `.so` from the GitHub release, sha256 pinned; on aarch64, where the release has no `.so`, the router is built from the pinned source with `cargo`, which rustup installs with no root). `HWDE_KRT_DIR` points at another plugins dir |
| [Freerouting](https://github.com/freerouting/freerouting) | 2.2.4 (two classes patched here) | GPL-3.0 | bulk autorouting in `route_auto` | Hive: shared tools folder. Fresh Hive: `bin/pcb-flow tools` (jar, sha256 pinned). `HWDE_FREEROUTING_JAR`. Another version as a second try: `route_auto --second-jar` |
| Java runtime ([Eclipse Temurin](https://adoptium.net/)) | 25 or newer on PATH, else Temurin 25.0.5.1 | GPL-2.0 with Classpath Exception | runs Freerouting | `bin/pcb-flow tools` fetches it (sha256 pinned, no root) when no Java 25 or newer is found; an older one on PATH is left alone. `HWDE_JAVA` |
| [KRB-Renderer](https://github.com/kagurasanagi/KRB-Renderer) | 0.2.3 (patched here to build on Linux and draw several views of a loaded board) | MIT; it loads OpenCascade (LGPL-2.1 with an exception) and Intel's Open Image Denoise (Apache-2.0) | optional: `render.py --ray`, a board drawn like a photo for a person to look at. Needs a graphics card with Vulkan ray tracing | Linux x86_64: `scripts/lib/krb_renderer_0_2_3/build.sh` builds it into the tools folder, no root, about 5 minutes. `HWDE_KRBR` |
| [Kelvin](https://github.com/hridaya423/kelvin) | 0.2.3 | GPL-3.0-or-later | optional: `board_diff.py`, a picture and a list of what changed between two versions of a board. Run as a program of its own (`kelvin pcb diff`) | Linux x86_64: `scripts/lib/kelvin_0_2_3/fetch.sh` fetches its release into the tools folder (sha256 pinned, no root; needs bubblewrap, a Vulkan driver such as `mesa-vulkan-drivers`, and glibc 2.34 or newer). `HWDE_KELVIN` |
| [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) | 1.0.1 (`requirements.lock`) | AGPL-3.0 | symbols, footprints and 3D models from LCSC/EasyEDA | the Python venv |
| Xvfb, xauth | the OS's, else Debian 12's (xvfb 21.1.7-3+deb12u13) | X11 licences; the libraries it loads keep their own (each package's copyright file) | a private X display for KiCad's SWIG paths | the OS's when it has them. Fresh Hive with none: `bin/pcb-flow tools` unpacks Debian 12's packages (36 `.deb`s from deb.debian.org or snapshot.debian.org, each sha256 pinned from Debian's signed indexes; no root, no dpkg; glibc 2.35 or newer) into `xvfb/` with xkbcomp, the keymaps and the libraries, and `bin/pcb-flow` puts it on PATH. With an older glibc: `sudo apt install xvfb`. `bin/xvfb-private` runs it |
| [uv](https://github.com/astral-sh/uv) (Astral) | the Hive's, else 0.13.12 | MIT or Apache-2.0 | builds the Python venv from `requirements.lock` | Hive: on PATH or the shared tools folder. Fresh Hive: `bin/pcb-flow` fetches it into `~/.cache/hwde/tools/uv` the first time it needs it, as `bin/pcb-flow tools` does (release tarball, sha256 pinned) |
| git | any | GPL-2.0 | boards, pins, the errata corpus | the OS |

## Platforms

`bin/pcb-flow tools` fetches for Linux on x86_64 and aarch64. `.github/workflows/platforms.yml` runs
`tools`, `check` and the smoke flows on the platforms below, weekly and on each PR that touches the tool path.

| platform | designs boards? | what `pcb-flow tools` does there |
|---|---|---|
| Linux x86_64 (the Hive's own, an Intel Mac's Hive VM) | yes | fetches everything, no root |
| Windows 10/11 on x86_64, through WSL 2 (the Hive's Windows install) | yes | fetches everything, no root, as on Linux x86_64 (checked on a fresh Ubuntu 24.04 in WSL 2, as a plain user). WSLg owns `/tmp/.X11-unix`, so the board runs' private Xvfb listens on Linux's abstract socket there |
| Linux aarch64 (an Apple silicon Mac's Hive VM, Windows on ARM through WSL 2, an ARM server) | yes, after one root step | fetches freerouting, Java 25 and uv, builds the router with `cargo`, and prints the root step for KiCad 10 and Xvfb (`sudo add-apt-repository -y ppa:kicad/kicad-10.0-releases && sudo apt install -y --no-install-recommends kicad kicad-symbols kicad-footprints xvfb xauth` on Ubuntu). KiCad publishes no aarch64 AppImage, so there is no rootless KiCad here. The PPA carries the newest 10.0.x, which can be another one than the 10.0.9 pin: the flows run, and the tests recorded on 10.0.9 skip on any other. From 10.0.8 on, the ERC rule `same_local_global_label` fails the ERC gate on boards whose local label shares a power symbol's name (sheets `schlib` writes avoid it, #1549) |
| macOS itself, Windows itself (no VM, no WSL) | no, not tested | installs nothing and says so: on Windows use WSL 2, elsewhere a Linux VM. A KiCad 10 of the platform's own with `HWDE_KICAD_CLI` set may run parts of the flow, but nothing here tests it |

## Simulators and solvers (the sim and verify stages use these; each is optional, the stage says so when one is missing)

| tool | version (2026.09 tree) | licence | what for |
|---|---|---|---|
| [ngspice](https://ngspice.sourceforge.io/) | 47; KiCad 10 also bundles `libngspice` | BSD-3-Clause | `sim_run`, `sim_board`, `sim_solve` |
| [Xyce](https://xyce.sandia.gov/) (Sandia) | 7.10 | GPL-3.0 | a second SPICE engine to cross-check ngspice |
| [openEMS](https://www.openems.de/) + CSXCAD | v0.37.0-rc2; v0.37.0 where it is installed apart | GPL-3.0 | full-wave 3D FDTD |
| [Palace](https://github.com/awslabs/palace) (AWS) | v0.18.1; v0.20.0 where our own build is installed | Apache-2.0 | full-wave 3D FEM: eigenmode, driven S-parameters, electro- and magnetostatics |
| [gmsh](https://gmsh.info/) | 4.12.1 | GPL-2.0-or-later | the mesher Palace reads |
| [FastHenry2](https://www.fastfieldsolvers.com/fasthenry2.htm) | 3.0.1 | see upstream | quasi-static inductance and resistance |
| [FasterCap](https://www.fastfieldsolvers.com/fastercap.htm) | 6.0.7 | see upstream | quasi-static capacitance |
| [OpenVAF](https://github.com/pascalkuthe/OpenVAF) (reloaded) | 20260616 | see upstream | Verilog-A to OSDI, compact models for ngspice |
| Ansys HFSS | | commercial | not driven: it needs a licence, which is money and the person's call. Palace and openEMS stand in ([solvers.md](solvers.md)) |

These all come from one place (Palace and openEMS can have a newer build apart from it, [solvers.md](solvers.md)): the unpacked [IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS)
image (by Harald Pretl's group at JKU Linz and contributors, mostly Apache-2.0 for the
image itself; each tool inside keeps its own licence). `scripts/lib/solvers.py` finds the tree
at `HWDE_EDA_TOOLCHAIN` (or `EDA_TOOLCHAIN`), else the newest `/opt/eda-toolchain/iic-osic-tools-*` or
`~/.cc/toolchains/iic-osic-tools-*`, and runs each binary through the image's own loader.
**Fresh Hive:** unpack the `hpretl/iic-osic-tools` image (pinned by digest, no docker daemon and
no root) into one of those directories; the [chip-flow](https://github.com/Hive-RSI-Lab/hive-chip-flow)
module does the same for its own tests (`.github/actions/toolchain`), so installing chip-flow
shows how. `bin/pcb-flow check` reports this tree as `solvers`, with this instruction when it is
absent. pcb-flow's own field solvers (`lib/impedance.py`, `lib/thermalfv.py`, ...) need nothing
beyond the Python venv.

Further tools pcb-flow's scripts call when present, each optional: `pdftotext`, `pdftoppm`
(poppler-utils, GPL-2.0, for datasheet PDFs), `tesseract` (Apache-2.0, OCR of scanned
datasheets), `lualatex` or `pdflatex` (TeX Live, for the PDF reports), `node` (MIT, a few
checks), and the JLCPCB DFM rules, which are tables in `reference/`, not a program. Ordering
at JLCPCB or anywhere else is never done by a tool here.

## Python packages

Pinned in [`requirements.lock`](../requirements.lock), built into a venv with `uv` (the row above) on first use.
The ones the pipeline is built on: kicad-python (MIT), kiutils (GPL-3.0), kicad-sch-api (MIT),
skidl (MIT), InSpice (GPL-3.0), shapely (BSD-3-Clause), numpy and scipy (BSD-3-Clause),
matplotlib (matplotlib licence, BSD-style), gerbonara (Apache-2.0), pypdf (BSD-3-Clause),
sexpdata (BSD-2-Clause), PyYAML (MIT), jsonschema (MIT), pytest (MIT), easyeda2kicad
(AGPL-3.0). `pip show NAME` gives the exact licence of any other line in the lock.

## Where pcb-flow came from

pcb-flow began as [ihsan-sa/pcb-flow](https://github.com/ihsan-sa/pcb-flow)'s Claude Code
skill ([docs/upstream.md](upstream.md)), MIT.
