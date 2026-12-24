# KRB-Renderer 0.2.3, built for Linux with a `serve` command

[KRB-Renderer](https://github.com/kagurasanagi/KRB-Renderer) (MIT, `LICENSE`)
is a path tracer for KiCad boards: it reads a `.kicad_pcb` and its part models
and draws them with real light on a Vulkan ray-tracing card. Upstream ships it
for Windows. `render.py --ray` (`scripts/lib/raytrace.py`) uses the build
described here. Nothing is needed for any other picture or check.

- `linux.patch`: our changes, against upstream commit `2744430`.
- `build.sh [DIR]`: fetches that commit, applies the patch, builds it and puts
  it in `krb-renderer/` in the tools folder (`HWDE_TOOLS_DIR`), or in DIR.
- `krbr`: the launcher. It runs the program in bubblewrap with no network,
  able to write only the folder it is started in and its shader cache.

## Build it

    scripts/lib/krb_renderer_0_2_3/build.sh

No root. It needs x86_64 Linux with Ubuntu 26.04's packages (glslc 2026.1 and
OpenCascade 7.9 are downloaded by name and unpacked, not installed), plus git,
curl, g++, bubblewrap and cargo from [rustup](https://rustup.rs). The denoiser
is Intel's own release of Open Image Denoise 2.5.0, checked by sha256.

To use it: a card and driver with Vulkan 1.3 and its ray tracing
(`bin/krbr probe` lists what it finds), and KiCad 10's `kicad-cli`, which it
asks for the lettering.

## What the patch changes

- **It builds on Linux.** The window and the file dialogs are Windows only, so
  the crates for them are now asked for on Windows only. The Rust version is
  pinned.
- **The STEP reader and the denoiser load as `.so`** from `bin/dll/`, and the
  reader compiles against OpenCascade 7.9.
- **`krbr serve BOARD`** keeps one board on the card and draws it from each
  camera position that arrives on stdin. The protocol is at the top of
  `rust/crates/krbr-app/src/serve.rs` in the patch. `--real` gives it the
  lamps and colours of a live three.js view, `--desk` a dark desk to lie on.
- **`--include-dnp`** draws the parts marked "do not populate", `--fresh`
  ignores what the Windows viewer remembered for a board.

## Remove it

when upstream builds for Linux and can draw several views of a loaded board.
