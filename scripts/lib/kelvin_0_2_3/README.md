# Kelvin 0.2.3, for the picture of what changed

[Kelvin](https://github.com/hridaya423/kelvin) (GPL-3.0-or-later) is KiCad
10.0.8 rewritten in Rust. `scripts/board_diff.py` runs one of its commands,
`kelvin pcb diff`, which compares two versions of a board and draws what
changed. Nothing else here uses it, and no check needs it.

It runs as a program of its own. None of its code is copied here.

- `fetch.sh [DIR]`: fetches Kelvin's own Linux release (checked by sha256) and
  puts its command line and licences in `kelvin/` in the tools folder
  (`HWDE_TOOLS_DIR`), or in DIR. x86_64, no root.
- `older_glibc.py`: `fetch.sh` runs it on the program, which asks for glibc 2.35
  for `hypot` and `hypotf` alone. After it the program also starts on glibc 2.34
  (Rocky Linux 9). A routed 6-layer board came out with the same shapes there
  as from the untouched program on glibc 2.35 or newer.
- `kelvin`: the launcher. It runs the program in bubblewrap with no network
  and an empty home folder, able to write only the folder it is started in and
  its cache, `~/.cache/hwde/kelvin`. With the cache a second picture takes
  about 2 s in place of 7.

It needs no graphics card, but it does need a Vulkan driver. Most desktops have one;
a server install often doesn't, and Kelvin then says "no GPU adapter". Mesa's
software driver draws on the processor: `mesa-vulkan-drivers` on Rocky, Fedora,
Debian and Ubuntu, `vulkan-swrast` on Arch. The launcher also needs
`bubblewrap`, which Rocky Linux 9 does not install by default.

## Remove it

when KiCad's own `kicad-cli` can draw two versions of a board side by side.
