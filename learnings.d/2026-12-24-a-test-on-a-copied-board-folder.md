## 2026-12-24 [tests][prelayout] A test on a copied board folder took the files git ignores along

`prelayout` says it writes nothing in the board's folder. Its live test passed
on the tower and failed in GitHub's fresh clone: kicad-cli makes a
`<project>.kicad_prl` beside a schematic that has none. The tower's copy of the
board already had one, and git ignores it.

`prelayout` now removes the `.kicad_prl` its own run made, after a crash too,
and leaves one that was there (mcp_server.py does the same).

Lesson: a test that copies a repo folder to see what a command writes leaves
the ignored files out, so it starts where a fresh clone does.

Triage: now L2 | target L2 | owner scripts/prelayout.py | status done | note tests/test_prelayout.py starts without the file and holds the clean-up
