## 2026-12-13 [layout][ddr][length] A routed length counts the terminal via-in-pad barrels and the overlap joins its path crosses
Found on an 80 x 55 mm i.MX6ULL board (6 layers, BGA via-in-pad DDR3L fanout), branch a7fdd/length-terminal-barrel, 2026-12-13.
check_length_groups disagreed with a separate length tool on 23 DDR nets
while that tool had the whole bus inside the NXP windows. Two causes, both
in net_length:

1. Via in a terminal pad. A BGA ball with a via in its pad and the run on
   B.Cu or an inner layer has no track on the pad's layer. Barrels were
   counted only where the path changed layer between two tracks, so each such
   end lost its barrel (about 1.47 mm on this 1.6 mm stackup). Now, when the
   path's end track is on another layer than its SMD pad, the barrel from
   that layer up to the pad counts. A via in the pad that the path doesn't
   use adds nothing.
2. Overlap joins. Dijkstra's path may cross a same-layer cap-overlap join
   (two track ends whose round caps overlap) instead of the short tracks it
   skips: a router's 0.05 mm staircase, a corner jog, a small spike. The
   join's weight steered the path, but the length added only path tracks, so
   each skipped jog vanished. One net read 0.97 mm short. The join's endpoint
   distance now counts as track on that layer.

On the board: 23 errors to 12 after (1), and to 0 after collapsing the
staircases into straight segments plus (2). Both tools then agree to within
0.02-0.43 mm per net, which is what the joins legitimately shortcut. Where
else it applies: check_diffpair's trunk length uses the Dijkstra distance,
so it already counted join weights (and pad-join weights). Not changed
here.

Triage: now L2 | target L2 | owner scripts/check_length_groups.py | status done | note terminal via-in-pad barrel and pt-pt join distance count in net_length; tests in tests/test_length_groups.py (via-in-pad counts its barrel, same-layer terminal adds none, overlap join on the path counts its distance)
