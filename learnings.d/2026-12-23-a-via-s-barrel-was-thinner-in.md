## 2026-12-23 [sim] A via's barrel was thinner in openEMS than on the board

Found working the via surrogate (projects/via-surrogate, V27a), 2026-12-23.
`emboard.deck` draws a barrel as a square post of the drill's area. A post
fills only the cells that lie whole inside it, and `merge_lines` drops a face
that lands within fine/3 above another line. The barrel then shrank by up to a
cell a side, with no word about it: over the 600 vias of the training set it
acted at 0.69 to 1.08 of its true size, 0.97 in the middle, and 92 of them
were more than 10 % too thin. The worst one's stub notch read 18.5 GHz on that
grid; with the barrel put right it reads 19.9, 20.1 and 20.2 on grids 1, 1.5
and 2 times as fine.

Pinning the faces at the drawn width was not the answer either. From outside, a
conductor acts like its logarithmic-capacity radius, and a square of the
drill's area acts 4.6 % wider than the round barrel, before the grid adds about
0.07 cell a side of its own. `barrel_half` now sizes the square to act like the
round one, `_barrel_pins` holds its faces on the grid, and `_barrels_on_lines`
moves a face to a mesh line where a conductor's edge is already in its place. Palace's mesh follows the
shape, so its post gets the same square without the grid's share.

The known answer that let this through is a coaxial via held to a closed form
within 8 and 12 %. The old grid was inside that, at 4.7 and 6.7 %; it also
moved 9 % in delay when the cells were halved, and nothing looked at that. The
fixed one moves 0.4 % and is still 6 to 7 % off the closed form, so that gap is
not the barrel's.

Lesson: a closed form with a loose limit can pass on a grid that has lost part
of the shape. Solve the same case on a grid twice as fine too, and check the
drawn shape against the mesh lines it fills, not only against the drawing.

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emvia.py
