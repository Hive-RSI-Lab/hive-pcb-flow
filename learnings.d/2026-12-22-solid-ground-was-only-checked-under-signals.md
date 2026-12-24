## 2026-12-22 [layout][emc][verify] Solid ground was only checked under signals

Found working #1631, 2026-12-22. check_return_path followed the signals and
asked whether each had a plane under it. A buck inductor over a hole in the
ground, a clock running along the last millimetres of its plane, and two ground
planes tied together by a handful of vias in one corner all passed.

Now the same script judges the ground itself. `power_loop_no_plane`: too little
ground on the layer next to a switching inductor, or next to the parts named in
`switch_node.hot_loop`. `plane_edge_near`: a fast net that runs beside the edge
of its own plane, within 20 times the height above it, 5 mm at most.
`stitch_pitch_sparse`: ground on two layers with a wide area further from any
stitching via than a twentieth of a wavelength at the board's fastest edge.

The limits are starting points from the usual layout rules, not measurements,
and the last two only warn.

Lesson: a plane check that starts from the signal nets never looks at the
copper no signal crosses. Start one from the ground, under the power loops and
between the planes, and state the hot loop's parts in constraints so a script
knows where it is.

Triage: now L2 | target L2 | owner scripts/check_return_path.py | status done | note tests/test_return_path_ground.py, mutants plane-cut-under-inductor, plane-edge-beside-feed, stitching-too-sparse
