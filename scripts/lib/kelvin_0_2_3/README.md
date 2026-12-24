# Kelvin 0.2.3, for the picture of what changed

[Kelvin](https://github.com/hridaya423/kelvin) (GPL-3.0-or-later) is KiCad
10.0.8 rewritten in Rust. `scripts/board_diff.py` runs one of its commands,
`kelvin pcb diff`, which compares two versions of a board and draws what
changed. Nothing else here uses it, and no check needs it.

It runs as a program of its own. None of its code is copied here.

- `fetch.sh [DIR]`: fetches Kelvin's own Linux release (checked by sha256) and
  puts its command line and licences in `kelvin/` in the tools folder
  (`HWDE_TOOLS_DIR`), or in DIR. x86_64, no root.
- `kelvin`: the launcher. It runs the program in bubblewrap with no network
  and an empty home folder, able to write only the folder it is started in and
  its cache, `~/.cache/hwde/kelvin`. With the cache a second picture takes
  about 2 s in place of 7.

It draws on the processor: no graphics card needed.

## Remove it

when KiCad's own `kicad-cli` can draw two versions of a board side by side.
