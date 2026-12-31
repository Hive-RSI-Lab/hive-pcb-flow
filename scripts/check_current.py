"""check_current.py - trace width vs current per power net (SPEC 6.3).

Per net in constraints.json["power"] with a budgeted current:
 - every track segment's width is compared against the IPC-2152 minimum for
   the full budget at dT (worst case: no per-branch current attribution -
   the whole rail may flow through any segment; override per region below);
 - pour neckdowns: each pour (the zones of the net whose
   fills meet count as one, joined_fills) is eroded by required_width/2 - if the
   net's via attachment points then fall in separate components, the pour
   necks below the requirement between them (polygon-erosion equivalent of
   the spec's medial-axis min-width). An entry that names who feeds the net
   (source_ref) and who draws the whole budget (sinks) gets these necks
   judged by the current that really crosses them instead (below);
 - layer transitions: net vias are clustered (<= 2 mm) and each cluster needs
   ceil(I / via_amps) vias (default 0.5 A per via, per spec).

Stitch vias (PCB-0023-A /SW: one pour on four layers, ~120 stitch vias, 112
one-via "transitions" each asked for 24 vias at 12 A). A via is a STITCH
when no same-net track touches it, every same-net pad it touches is in the
net's pour on that layer (the fill covers >= PAD_IN_POUR_FRAC of the pad's
area), the via itself touches fill on every layer where it touches such a
pad, and it touches fill on >= 2 layers. A thermal-relief pad is not in the
pour: it reaches the pour only through spokes, so its current crosses the
via, even when part of the via's ring straddles the relief gap into the
fill (PCB-0023-A D201). A cluster made
only of stitches is not judged as a transition. Instead every fill piece
pair on two layers is judged once, counting every via and plated
through-hole joining those two pieces (the per-path count of a pour-to-pour
hop, same ceil(I / via_amps) threshold, override at the group centroid,
extras stitch=true). A pair is skipped when one piece is a dead end - no pad
or track touches it and every barrel on it joins the other piece - because
then it only parallels the other pour and no load current crosses into it
and back out. A cluster with any via a track or a loose pad feeds keeps the
per-cluster rule, so a track that changes layers is judged as before.

Plane-fed rails, follow-ups (#844, #845, #846):
 - a track lying inside its own same-net fill, pads and vias (>= COVERED_FRAC
   of its area) is a tap in the pour and carries no load current of its own,
   even when it bridges two parts of the graph (#844);
 - a stub that holds a source is judged against that source's output when the
   power entry names `source`: too narrow, or too few vias, is an error
   (`source_stub`); without `source` it stays an advisory warning (#845);
 - whether a connector pin is a source or a load follows the pad's KiCad
   pintype (power_out = source, power_in only = load); passive or untyped
   pins fall back to the reference-prefix rule (#846).

Pad-exit necks (PCB-0019-A SW_L1/SW_L2: 0.30 mm off a TPS63001's 0.24 mm
pads at 0.5 mm pitch, where a 0.5 mm track breaks clearance to the next pin,
so no layout clears the finding). A run of undersized same-net, same-layer
segments touching end to end is accepted, not reported, when all hold:
 1. one of its segments ends on a same-net pad on that layer;
 2. every segment is at least min(required, w_pad) wide, where w_pad is the
    short side of the narrowest pad the run touches - the pad already
    constricts the current to w_pad, so a track no narrower than the copper
    it leaves adds no tighter section (a pad as wide as the requirement
    leaves nothing to excuse, so the full rule applies);
 3. the run's centerline outside the net's other copper on that layer (pads,
    vias, zone fill, the tracks not in the run) totals <= PAD_EXIT_MAX_MM.
    This bounds the neck to the pad's escape: a sub-millimetre neck between
    wide copper at both ends is heat-sunk by it, which IPC-2152's
    long-conductor charts do not describe; a longer one is a routed trace
    and must meet the full width.
Accepted runs are listed in facts["pad_exit_necks"] for the reviewer.

Pour connectivity is judged across layers (PCB-0017-B GND: the F.Cu fill is
split into islands, each stitched to one unbroken B.Cu pour). When a fill on
one layer is eroded, the net's fills on every other layer are eroded by
their own required_width/2, and the pieces are joined through every same-net
via and plated through-hole whose layers both pieces sit on. The attachment
vias of the fill under test must all land in one joined component. Pieces on
the SAME layer are never joined through a via alone (a via touching two
same-layer pieces and nothing else is not a path), so a single-layer pour is
judged exactly as before. Via ampacity at those stitches stays the
transition-via rule's job. A via joins the pieces its copper disk touches;
a plated pad, whose centre no fill reaches (the fill stops at its thermal
relief), joins on each layer the fill that touches its copper, within
THT_JOIN_MM of the pad (PCB-0021-A GND: J4's shell pins never joined).

Leaf branches (PCB-0021-A +SYS: a leg of the pour, bridged over /CHG_A by a
B.Cu strip and two vias, feeds only R6, a 470R LED resistor, and was judged
at the rail's 2.2 A). A finding that still fails after any override is
re-judged at the current its far side can draw, when that is less:
 - a part's draw is bounded only for a two-pad chip resistor (ref R<n>):
   sqrt(P/R) from its Value and the imperial size in its footprint id, P the
   highest common rating for that size (RES_RATING_W). Any other part may
   draw the whole budget, and so may a neck side that reaches no pad: copper
   leading nowhere known is not a leaf. A via-cluster side reaching no pad
   is passive (it only joins cluster vias), but some bounded part must lie
   past the cluster;
 - pour neck: the fill's attachment vias are grouped by the components they
   land in at the failing width. Each group floods the net's raw copper on
   every layer (through vias and plated pads) with the other groups'
   territories (eroded pieces and vias) as walls, and collects the pads it
   reaches. At most one group may reach an unbounded part; every other group
   must meet the rest at one place only (else it may carry a bypass). The
   neck is re-tested at the summed bound of those groups' parts;
 - via cluster: the cluster's vias are cut and the net's raw copper falls
   into components. At most one holds an unbounded part, no cluster via
   lies wholly inside it, and every other side reaches it through exactly
   one cluster via. Vias that join the same sides, all within LEAF_ENTRY_MM
   of each other, count as one (#983: following the rule's own advice, a
   second via beside a tap's first, used to drop the bound). The cluster
   needs ceil(bound / via_amps) vias;
 - track (a bridge, hifi-receiver-2 core +3V3: 0.3 mm taps off plane vias
   to single pull-ups, judged at the rail's 0.8 A): the track is taken out
   and the net's raw copper must fall into exactly two parts, one at each
   end, with nothing else touching it. When one part reaches only bounded
   parts, the track is re-judged at their sum. A track that is no bridge
   but lies wholly on such a bounded part of a bridge leading out of its
   loop is judged at that part's bound (#983: steps shorter than they are
   wide, beside a pad, read as a loop; behind_bridge).
Re-judged findings that pass are listed in facts["leaf_branches"]; ones that
still fail carry extras leaf_loads. A part on one of the entry's declared
sense_pads is bounded like a sense pin (#1042: a Kelvin line draws microamps,
and the regulator notes ask for a thin trace, TI SNVA721A section 2.5,
LMR33630 SNVSAN3F section 10.1). A track that is no bridge only because a
router's staircase of short steps reads as a loop takes the sides of the two
bridges leading out of it (cluster_sides); so does a bridge step shorter than
its neighbours' end caps reach, whose raw copper doesn't split (#1336).

Override reach (LEARNINGS 2026-07-28/29: overrides used to feed only track
widths, making the via rule net-wide and unsatisfiable for branch taps):
 - a via CLUSTER whose centroid falls inside an override region is judged at
   the override current (need = ceil(override / via_amps));
 - a pour NECK is first evaluated at the full budget; if the failing neck's
   reported position falls inside an override region the fill is re-tested at
   the override requirement - passing drops the violation, failing re-emits
   the re-test's neck at the override current. Approximation: the re-test's
   neck position may itself land outside the region (the reported point is a
   representative sample of the split, not the whole neck).

Solved necks (#2087: one card had 21 necks of a few tenths of a mm between
via holes, each asked to carry the rail's whole current, which many of them
share). When a net's pour fails the full-budget test and its entry has
source_ref and sinks adding up to the budget, check_irdrop solves the net and
its strips take the place of the full-budget necks: an error or warning per
strip that is over its rating at its own current and gets warm, nothing for a
short one its ends keep cool. facts["solved_necks"] lists what was replaced.
When its two grids are over 25% apart, or lose a sink, it is solved once more,
three cells across the narrowest neck (#2106: 0.14 mm webs between a BGA's ball vias).
When the solve can't be trusted (still over 25% apart, a sink not reached,
sinks short of the budget) the full-budget findings stay and "why_not" says so.

Every undersized_track violation carries extras "bridge": true|false - true
when the segment is a cut edge of the net's connectivity graph (tracks + vias
+ pads + zone fills, lib/netconn.py), i.e. the sole path: the whole judged
current really crosses it. false = a parallel same-net path exists (which may
still be jointly undersized - severity is NOT reduced; the label is for the
fixer, LEARNINGS 2026-07-29 "no bridge awareness").

Two non-bridge cases are dropped instead (PCB-0018-A: signal taps that
leave FET pins sitting in the PHASE/LS_SRC pour that carries the phase
current), and listed by position in facts["pour_taps"]:
 - pour-shunted: both ends sit on the net's pour - inside its fill on the
   track's layer, or on a same-net pad or via whose copper touches a
   same-net fill on any layer. The track is in parallel with that pour, so
   the pour carries the current, and the pour-neck pass judges the pour.
   A tap drawn with bends counts by where its chain ends (#1298): an end
   that meets exactly one other same-net track on its layer end to end,
   with no pad, via, fill or third track there, is followed on to the
   next end, so every segment of a bent tap between two pour points is
   dropped like a straight one. A bend with anything else there ends the
   walk, and that end must sit on the pour itself;
 - inside pad copper: the track lies wholly inside same-net pad and via
   copper on its layer (a stub drawn over a pad adds no section).
A bridge is never dropped: when it is the sole path, the whole judged
current may cross it, and only a declared override can say otherwise.

Plane-fed rails ("plane_fed": true on the entry): the rail's trunk is its
zone fill, so every via is a single-pin leaf tap by construction and the
net-wide budget is unattributable per cluster/segment (LEARNINGS 2026-07-29:
27 one-via clusters on +3V3, doubling infeasible). Semantics:
 - no zone fill anywhere on the net -> error "plane_missing", then the entry
   is checked as if plane_fed were false;
 - pour necks: unchanged, error at the full budget unless solved (a trunk
   neck is real);
 - via clusters / track segments OUTSIDE any override region: still checked
   at the full budget but downgraded to severity "warning" with extras
   advisory=true (a labeled worst-case screen);
 - INSIDE an override region: error at the override current (a declared
   regulator-feed tap stays enforceable). On a plane-fed rail a via cluster
   there still gets the branch/ripple rescues and the stub pass below: a
   leaf tap (caps, or pads with bounded loads) is judged at what it feeds,
   while a trunk tap, or one whose loads are unbounded or unknown (no
   traced copper reaches a pad), or a bulk cap with no ripple figure (alone
   or beside a bounded part; with a figure its ripple adds to the bound), keeps
   the override error -- the override states the trunk's current, not each
   leaf's. A part bounded by KCL (its other net's power entry) records that
   entry in leaf_branches "kcl_from": an understated entry there weakens
   this net's check;
 - plane-fed stubs (#828): an advisory track or via cluster that takes
   current off the plane to leaf pads is charged what those pads draw, not
   the plane's whole budget (19 false findings on core, each a resistor, IC
   or cap tap). A track counts as a stub when exactly one of its ends reaches
   the fill (a loop back to the fill counts only when both ends tap it at one
   place, within PLANE_TAP_MM); a via cluster when it reaches the fill at one
   place. What lies past the tap is the stub's leaf refs. The screen stays
   advisory when the refs hold a source (a regulator, inductor, or a
   connector when nothing else sources the rail) or at least half the rail's
   loads (that is the trunk). Otherwise: all-cap refs are judged as a
   decoupling branch (#699); unbounded loads go to facts "unjudged"; bounded
   loads are judged at their sum and, when short, become an ERROR naming
   them (leaf_loads, current_a), else a facts "leaf_branches" entry with
   stub=true. A track whose area is at most COVERED_FRAC outside pad, via
   and fill copper carries nothing of its own and goes to "pour_taps".

IPC-2152 basis: 10 degC chart readings at 1 oz outer copper (interpolation
table vendored from kicad-happy, MIT), converted to copper cross-section so
inner layers scale by their (thinner) copper thickness from geom's stackup.
Below the first table row the requirement interpolates linearly to (0, 0),
consistent with published chart readings (~0.20 mm at 0.4 A). dT != 10 scales
the equivalent current by (10/dT)^0.44 (IPC curve-family approximation).

Derived return-net coverage (T6; the pd-trigger 5A GND choke class): no board
ever declares its return net, so return-path ampacity went unchecked - the
worst real defect of any run (5A return choked through 0.2 mm GND necks rated
0.80 A, caught only by the reviewer AFTER verify passed 8/8). When the largest
declared rail is >= RETURN_SYNTH_MIN_A (3.0 A) and the return net (optional
per-entry "return_net", default "GND") exists on the board with a zone fill
and is not itself declared, ONE entry is synthesized for it at the max rail's
budget with plane-fed semantics. ALL derived findings - pour necks included -
are advisory warnings with extras derived=true: the budget is a heuristic
(max of declared rails), so error severity is not justified (measured: the
SHIPPED pd-trigger board necks 0.86 mm vs the 1.75 mm 5 A requirement on a
plane fed from multiple directions). Below the threshold the screen is noise:
the rf4 golden fires a 0.07 mm sliver neck at a 0.15 A budget.

Switch nodes (errata corpus digits-1: an LM2596's OUT net, auto-named
Net-(D1-K), escaped the Power net class and shipped at 0.25 mm for 3 A). A
regulator in reference/switch_nodes.yaml (matched on Value / MPN) whose
switch pin (pad pinfunction SW, LX, OUT ... per row) sits on a net no power
entry names gets one entry at the part's rated current, judged at dT =
INFERRED_DT_C (60 C: what takes a board at 50 C ambient to ~110 C, near
FR-4's Tg). The rating is the most the node carries, not what this board
draws, so this is a gross-error screen: a node left at signal width fails
it (digits v1, 0.25 mm), the designer's own fix passes it (digits v2, 0.75
mm needs 0.71 at 60 C). A constraints.json entry for the net (the playbook
writes one per switching node at P2) replaces the inferred entry. Without
one, the node is judged at the load the board states for its output, the
smallest of: the power entry of the rail on an inductor's far pad (at that
entry's dT), and the iout_a of a block whose name carries the regulator's
ref; capped at the rating. With no load stated, a node at signal width
(narrowest track <= SCREEN_WIDTH_MM, 0.25) on a part rated >=
SCREEN_MIN_RATED_A (1 A) keeps its undersized_track and
insufficient_transition_vias findings (SCREEN_KINDS: a node left at signal
width also changes layer through a signal via, digits v1 U1), "no declared
load; judged at the part's rated current"; any other failure at the rating
is not judged (reason no_declared_load, report key "no_declared_load"). All
inferred findings are warnings with extras inferred=true, from_part and
load_source. A part
with a pin named SW/LX/PH that no row matches is listed in the report's
"unrated_switch_nodes" (facts only).

Unjudged branches (#699; the power-integrity tools attribute current per sink
from a source/sink definition): the rail's source is the entry's "source", else
check_power_path.power_parts (L, Q, F, J, shunt, an IC with two pads on the
rail) plus any part with an output pin on it (VOUT, SW, LX). A via cluster, a
bridge track or a pour neck failing at the budget is cut. When exactly one side
holds a source, the other sides hold no declared load and at least one
unbounded part, and they hold under half of the rail's loads (parts neither
capacitors nor pure sources nor bounded), they are a branch: what it draws is
not known, so it is not judged at the budget but listed in facts "unjudged"
with its refs, along with any thin track on a branch past such a via. Everything
else keeps the budget: a cut with no source or a
source on two sides (a two-pad IC may be the heavy load), a parallel path, the
side with half or more of the loads (a trunk), a declared load, a far side
holding a diode, a transformer or a switcher's input (known by its switch pin,
or a switch net with an inductor), or on a rail with no plane a bulk capacitor
beside any other part (the part's DC runs through the same copper), an override
region, and a derived or inferred entry with no "source".

Capacitor branches (#798): a far side of capacitors only carries no DC, so it is
judged at the ripple it really carries. Capacitors of 1 uF or less are
decoupling (check_decoupling's), listed in "unjudged" with a "why". A bigger one
takes the rail's converter, read from the board and constraints.json, RMS:
  buck output: dI / sqrt(12), dI = Vout * (1 - D) / (L * fsw), D = Vout / Vin;
    the inductor from the rail to a switch node, Vin the higher declared rail on
    the switcher, fsw from reference/converter_fsw.yaml or the buck block's
    fsw_khz. It alone is counted when the rail also feeds a switcher.
  buck input: Iout * sqrt(D * (1 - D)), D = Vout / Vin, Iout = the power entry
    of the rail past the switcher's inductor; several converters add in RSS,
    which assumes they are not synchronized. Vin is the vin_v of the one buck
    block with that Vout, else the declared rail: a declared voltage is a limit,
    and the higher Vin understates this figure below D = 0.5.
  class-D or half-bridge bus: Iout * sqrt(D * (1 - D)) from the block's
    operating_point (bus_net, iout_a, duty). The bus draws Iout for D of the
    period, as a buck's input does; #798 sets this shape. With a buck output on
    the same rail, the two add in RSS. A bus block with no bus_net leaves every
    rail it could be on unjudged (any rail not declared below its vin_v): the
    rail's other converters alone would understate what its caps carry.
  declared bus figure (#816): a bus block's bus_irms_a, with bus_irms_source
    saying where the design states it, wins over the duty shape, since a
    three-phase bridge's bus is not one duty. It reads as declared, never as
    computed, and "declared_bus" in facts says what the duty shape would have
    given. A figure that isn't above 0, is above the block's iout_a, or cites
    nothing leaves the cap unjudged and says why.
  return side (#816): a cap's current goes in one pad and out the other, so a
    cap on a return net (declared 0 V, or undeclared with a ground name) takes
    the figure of the rail on its other pad. Bulk caps of several rails on one
    branch add in RSS; a decoupling cap's rail adds nothing.
  boost input (#816): Vin * (Vout - Vin) / (2 * sqrt(3) * Vout * L * fsw), the
    inductor's triangle. A boost is an inductor from the rail to a switch node
    that a diode, or the switcher's output pin, lifts onto a declared rail
    above it; fsw as for a buck, or a boost block's fsw_khz for that Vout.
  boost output (#816): sqrt((1 - D) * (Iout^2 * D / (1 - D)^2 + dI^2 / 3)),
    dI = D * Vin / (2 * L * fsw), D = 1 - Vin / Vout, Iout = the rail's power
    entry. The lossless D understates the figure a little.
Sources: Freescale/NXP AN4067 rev 1.0 (2010), "Selecting L and C Components in
the Power Stage of the MC34700 Switching Regulators": section 2.2, output RMS
dI / sqrt(12); section 3, input RMS Iout * sqrt(D - D^2). dI is the same
inductor ripple as TI SLVA477C, "Basic Calculation of a Buck Converter's Power
Stage". Boost: TI LM3478 datasheet SNVS085Y (rev. January 2026), p. 23,
equations 31 to 33. The whole figure goes on each capacitor's copper, not shared among
parallel ones: an upper bound. Copper that carries it passes, with the figure
and its inputs in facts "ripple_caps"; copper that doesn't fails as an error
with both in the finding, plane-fed or not. A figure with any input missing
stays in "unjudged" and its "why" says what is missing: no default is
assumed. An inrush is a transient, not judged by this steady-state limit.

Layout checks (#1586), each a warning unless said otherwise; a power entry
whose source was inferred is not judged by the first five:
  relief_on_power_pad: a part whose pads carry the rail (inductor, FET,
    diode, fuse, connector, shunt, a pin named as an output or switch, the
    sources and loads) reaching the pour only through thermal-relief spokes,
    at RELIEF_MIN_A or more. The spokes are measured where the fill crosses
    the relief gap, summed over its pads and layers, against the IPC-2152
    width at the part's current. A pad a track or via also joins is solid.
  etch_derated_track: a track that meets its IPC-2152 width as drawn but not
    once the fab's etch tolerance (--etch-tolerance, default 0.05 mm on 1 oz
    outer copper, 0 turns it off) comes off its width; one per layer, the
    worst. Not judged on a rail that derives its width from loads.
  pour_neck_pad: the pour neck test again with the carrying pads as
    attachment points beside the vias: a pour that is wide between its vias
    can still neck down on its way to the inductor or FET it feeds. With
    source_ref and sinks it is judged at the solved current, like the rest
    (Solved necks): a load before the neck draws nothing through it.
  stale_override: an overrides[] disc that holds none of the net's tracks,
    vias, pads or fill: the copper it was written for has moved, and the
    override no longer narrows anything.
  entry_wire_undersized (error): a rail with no connector that enters through
    plated test-point or wire pads, when the thickest wire their drills take
    (reference/wire_ampacity.yaml, chassis wiring, hole = wire + 0.15 mm)
    carries less than current_a. A rail an on-board part sources is skipped.
  switch_node_spur: a test point on a switch node at the end of a track
    chain that serves only it, longer than SPUR_MIN_MM: an antenna.
  switch_node_proximity: switch-node copper within SW_KEEPOUT_MM of a
    feedback or low-side gate-drive net, outside the parts with pads on both.
    A switch node is a switch pin's net, a net named like one with an
    inductor on it, or a power entry with max_length_mm / max_area_mm2.
  regulator_gnd_single_via: a regulator's ground pad, or its output cap's,
    whose copper holds no ground pour on its layer and reaches ground through
    exactly one via or plated hole.

Planned planes (#1623): each constraints.json planes[] entry is compared with
the board, whatever the net's power entry says (scripts/lib/plane_region.py):
  plane_region_off_board: 90 % or more of the region outside Edge.Cuts is an
    error; half of it, or a reach of over 1 mm past the outline, a warning.
  plane_not_poured: no fill of the net in its region. An error when the net has
    copper there to feed or no pour on the layer at all, else a warning.
  plane_pour_short: a warning when the pour is drawn over under 90 %, or fills
    under 60 %, of the area it could take (other nets' copper and pours,
    no-pour areas and islands KiCad removes are left out of that area).
Per entry the figures are in "planned_planes"; one naming a net or layer the
board lacks is in "not_judged".

Supply pours with no current: a filled pour of a supply net that no power entry
and no power_paths entry gives a current for is not judged, and the run says
so: facts "supply_pours_no_current" (net, area_mm2, and why it is a supply),
one not_judged line each. Not a finding. A net is a supply by its name (+12V,
VBUS, VIN_RAW; not VBUS_SENSE), by an IC's power pin on it, or because a fuse,
bead, inductor, switch, jumper, shunt (<= 0.1 ohm) or two-net diode joins it to
one or to a net with a power entry. Returns, switch nodes and a net that a
transistor pulls to the return are left out, and so is a net only a transistor
joins to a supply.

CLI: --pcb board.kicad_pcb --constraints constraints.json [--out report.json]
     [--etch-tolerance MM]   exit 0/1/2 per SPEC section 6.

constraints.json["power"] entries:
    {"net": "+3V3",              # required, exact board net name
     "current_a": 0.4,           # required, budgeted rail current
     "dt_c": 10,                 # optional temperature rise (default 10)
     "via_amps": 0.5,            # optional per-via ampacity (default 0.5);
                                 # a raised one counts only up to what the
                                 # drill's plated barrel carries at dt_c
     "plane_fed": true,          # optional, see plane-fed semantics above
     "loads": {"U402": 0.12},    # optional per-part current (A): a branch
                                 # via/track/neck is judged at the loads past
                                 # it (leaf branches); 0 for a sense tap
     "source": "J1",             # optional ref or list of refs feeding the
                                 # rail; else inferred (unjudged branches)
     "overrides": [              # optional per-region current attribution
        {"near": [x, y], "radius_mm": 2.0, "current_a": 0.1}],
     "pulse": {"peak_a": 17,     # optional, on the entry or an override: the
        "width_s": 0.025,        # current comes in pulses this high and long,
        "rms_a": 5.3,            # with this rms over the whole cycle, and
        "source": "..."},        # where the figures come from (Pulses below)
     "max_length_mm": 8,         # optional, for a switch node (#1581 item 3):
     "max_area_mm2": 40}         # the long side of the node copper's bounding
                                 # box, and its copper area summed over layers
                                 # (pads included); over either is one warning
                                 # (switch_node_size)
Segments whose midpoint (via clusters: centroid; pour necks: reported neck
position) falls in an override region are checked against the override
current instead of the full budget (branch traces / taps).

Pulses (#2093): with `pulse`, copper is judged twice against dt_c. Steady
heating: the IPC-2152 width at rms_a. One pulse: peak_a for width_s with no
heat leaving the copper, dT = I^2 t rho / (c A^2), so it needs a copper
section A of peak_a * sqrt(rho * width_s / (c * dT)); a pulse long enough to
need more than IPC-2152 asks at a steady peak_a is held to that instead. Both
depend on the section alone, so the pulse is turned into the steady current
IPC-2152 rates that section for, and the larger of it and rms_a is the current
judged on every layer (facts `pulse`, and each finding's `pulse_reading`: rms
or pulse). A via's barrel is held to the same two readings by its own section.
The two rises are not added: the copper starts each pulse warm from the rms.
current_a stays the peak, for this file's facts and every other reader, so
peak_a must equal it. The solves that share a steady current out over a loop
or a pour (grid_bound, solved_pour_necks) don't run on a pulsed net.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
import time
from functools import lru_cache, partial
from pathlib import Path

import numpy as np
import yaml

from shapely import STRtree, dwithin, prepare
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import engcalc  # noqa: E402
import geom  # noqa: E402
import netconn  # noqa: E402
import pinmaplib  # noqa: E402
import plane_region  # noqa: E402
from checklib import CheckError, violation  # noqa: E402

SCRIPT = "check_current"
# Wall-time budget (s) for one run, under errata_corpus's 900 s harness cap:
# a net still being judged when it runs out is listed not_judged `timeout`
# and the nets judged before it keep their findings (--time-budget; 0: none).
TIME_BUDGET_S = 600.0
_DEADLINE = [None]                    # monotonic time the budget ends


class OverBudget(Exception):
    """The run passed its --time-budget while judging a net."""


def _tick() -> None:
    if _DEADLINE[0] is not None and time.monotonic() > _DEADLINE[0]:
        raise OverBudget
# IPC-2152 minimum trace width (mm) at 1 oz outer copper, dT = 10 degC.
# Chart-reading interpolation table vendored from kicad-happy (MIT).
IPC2152_1OZ_10C = [(0.0, 0.0), (0.5, 0.25), (1.0, 0.50), (2.0, 1.10),
                   (3.0, 1.80), (5.0, 3.50), (7.0, 5.50), (10.0, 9.0)]
OZ1_MM = 0.035                 # 1 oz copper thickness the table assumes
RHO_CU_WARM = 2.0e-8           # ohm m, copper at about 60 C (1.72e-8 at 20 C)
CV_CU = 3.45e6                 # J/(m3 K), copper: 385 J/(kg K) * 8960 kg/m3
VIA_AMPS_DEFAULT = 0.5         # spec: >= 1 via per 0.5 A at transitions
PLATING_MM = 0.020             # JLC's typical finished barrel plating (18-25 um)
VIA_CLUSTER_MM = 2.0           # vias within this distance share current
LEAF_ENTRY_MM = 2.0            # leaf-tap barrels this close: one entry (#983)
WIDTH_TOL_MM = 1e-3
RETURN_SYNTH_MIN_A = 3.0       # derive return-net coverage at/above this rail
PLANE_TAP_MM = 2.0     # plane-fed stubs: fill touches this close are one tap
COVERED_FRAC = 0.01    # a track this much outside fill and pads adds no copper
PLANE_HINT_SINGLE_VIA_FRAC = 0.8  # plane_fed_candidate hint threshold
DECOUPLING_MAX_F = 1e-6        # at or below: decoupling, not bulk (docstring)
PAD_EXIT_MAX_MM = 1.0          # longest accepted pad-exit neck (docstring)
TOUCH_MM = 1e-3                # end-to-end / end-on-pad contact tolerance
THT_JOIN_MM = 1.0              # plated pad joins fill this far out (relief)
PAD_IN_POUR_FRAC = 0.9         # fill covers this much of a pad "in the pour"
SWITCH_NODES_YAML = (Path(__file__).resolve().parent.parent / "reference"
                     / "switch_nodes.yaml")
PART_PINOUTS_YAML = SWITCH_NODES_YAML.with_name("part_pinouts.yaml")
CONVERTER_FSW_YAML = SWITCH_NODES_YAML.with_name("converter_fsw.yaml")
BUS_TOPOLOGIES = {"class-d-amp", "half-bridge-inverter"}
RETURN_NET = re.compile(r"(?:[ADPSC]?GND\w*|VSS\w*|0V)", re.I)
AN4067 = "NXP AN4067"
LM3478 = "TI LM3478 SNVS085Y p. 23"        # boost input and output caps
INFERRED_DT_C = 60.0           # switch-node screen without constraints
SWITCH_PIN_NAMES = {"SW", "LX", "PH"}  # unrated-part facts (switch_nodes.yaml)
MPN_PROPS = ("MPN", "Manufacturer Part Number", "Manufacturer_Part_Number",
             "Part Number", "PN")


def width_1oz_10c(current_a: float) -> float:
    """Table interpolation; linear extrapolation beyond the last row."""
    pts = IPC2152_1OZ_10C
    if current_a <= 0:
        return 0.0
    for (i0, w0), (i1, w1) in zip(pts, pts[1:]):
        if current_a <= i1:
            return w0 + (current_a - i0) / (i1 - i0) * (w1 - w0)
    (i0, w0), (i1, w1) = pts[-2], pts[-1]
    return w1 + (current_a - i1) / (i1 - i0) * (w1 - w0)


def required_width_mm(current_a: float, dt_c: float, cu_mm: float) -> float:
    """Minimum width on a layer with `cu_mm` copper for current at dT."""
    i_equiv = current_a * (10.0 / dt_c) ** 0.44 if dt_c > 0 else current_a
    area_mm2 = width_1oz_10c(i_equiv) * OZ1_MM
    return area_mm2 / cu_mm


def amps_for_width(width_mm: float, cu_mm: float, dt_c: float) -> float:
    """Inverse of required_width_mm: the current a track of
    width_mm on cu_mm copper carries at dT."""
    w1 = width_mm * cu_mm / OZ1_MM
    pts = IPC2152_1OZ_10C
    if w1 <= 0:
        return 0.0
    i_eq = None
    for (i0, w0), (i1, wb) in zip(pts, pts[1:]):
        if w1 <= wb:
            i_eq = i0 + (w1 - w0) / (wb - w0) * (i1 - i0)
            break
    if i_eq is None:
        (i0, w0), (i1, wb) = pts[-2], pts[-1]
        i_eq = i1 + (w1 - wb) / (wb - w0) * (i1 - i0)
    return i_eq / ((10.0 / dt_c) ** 0.44 if dt_c > 0 else 1.0)


def barrel_amps(drill_mm: float, plating_mm: float, dt_c: float) -> float:
    """A barrel's current: its copper section as a track of that section."""
    area = math.pi * drill_mm * plating_mm
    return amps_for_width(area / OZ1_MM,
                          OZ1_MM, dt_c)


def pulse_section_mm2(peak_a: float, width_s: float, dt_c: float) -> float:
    """The copper section one pulse warms by dt_c with no heat leaving it."""
    return 1e6 * peak_a * math.sqrt(
        RHO_CU_WARM * width_s / (CV_CU * dt_c)) if dt_c > 0 else math.inf


def pulse_steady_amps(pulse: dict, dt_c: float) -> float:
    """The steady current whose IPC-2152 section one pulse needs, never more
    than the peak itself (module docstring, Pulses)."""
    peak = float(pulse["peak_a"])
    if dt_c <= 0:
        return peak
    area = pulse_section_mm2(peak, float(pulse["width_s"]), dt_c)
    return min(peak, amps_for_width(area / OZ1_MM, OZ1_MM, dt_c))


def judged_amps(row: dict, dt_c: float) -> float:
    """The steady current a power entry or an override is judged at: its
    current_a, or for a pulsed one the worse of its two readings."""
    pulse = row.get("pulse")
    if not pulse:
        return float(row["current_a"])
    return max(float(pulse["rms_a"]), pulse_steady_amps(pulse, dt_c))


def pulse_reading(pulse: dict, dt_c: float) -> str:
    """Which reading sets judged_amps: "pulse" or "rms"."""
    return "pulse" if pulse_steady_amps(pulse, dt_c) > float(
        pulse["rms_a"]) else "rms"


def check_pulse(net: str, name: str, row: dict) -> None:
    """Refuse a `pulse` that can't be judged, by name."""
    pulse = row.get("pulse")
    if pulse is None:
        return
    if not isinstance(pulse, dict):
        raise CheckError(f"power entry {net!r}: {name} must be a mapping of "
                         f"peak_a, width_s, rms_a and source")
    val = {k: _entry_number(net, f"{name}.{k}", pulse.get(k))
           for k in ("peak_a", "width_s", "rms_a")}
    for k, v in val.items():
        if v <= 0:
            raise CheckError(f"power entry {net!r}: {name}.{k} must be above "
                             f"0, not {v:g}")
    if not str(pulse.get("source") or "").strip():
        raise CheckError(f"power entry {net!r}: {name} has no source: say "
                         f"where its peak, width and rms come from")
    if val["rms_a"] > val["peak_a"]:
        raise CheckError(f"power entry {net!r}: {name}.rms_a {val['rms_a']:g} "
                         f"is above its peak_a {val['peak_a']:g}")
    amps = _entry_number(net, "current_a", row.get("current_a"))
    if not math.isclose(val["peak_a"], amps, rel_tol=1e-6):
        raise CheckError(f"power entry {net!r}: {name}.peak_a "
                         f"{val['peak_a']:g} must equal its current_a "
                         f"{amps:g}, the peak every other check reads")


def cluster_vias(vias: list, max_gap: float = VIA_CLUSTER_MM) -> list[list]:
    """Union-find grouping of vias by center distance <= max_gap."""
    parent = list(range(len(vias)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(vias)):
        for j in range(i + 1, len(vias)):
            d = math.hypot(vias[i].at[0] - vias[j].at[0],
                           vias[i].at[1] - vias[j].at[1])
            if d <= max_gap:
                parent[find(i)] = find(j)
    groups: dict[int, list] = {}
    for i, v in enumerate(vias):
        groups.setdefault(find(i), []).append(v)
    return list(groups.values())


def region_override(entry: dict, pos) -> dict | None:
    """The first override whose region covers a position."""
    for ov in entry.get("overrides", []):
        near = ov.get("near")
        if near and math.hypot(pos[0] - near[0],
                               pos[1] - near[1]) <= ov.get("radius_mm", 2.0):
            return ov
    return None


def region_current(entry: dict, pos) -> float | None:
    """Override current for a position (a pulsed one's judged_amps), or None
    when no region covers it."""
    ov = region_override(entry, pos)
    return None if ov is None else judged_amps(
        ov, float(entry.get("dt_c", 10.0)))


def segment_current(entry: dict, midpoint) -> float:
    ov = region_current(entry, midpoint)
    return judged_amps(entry, float(entry.get("dt_c", 10.0))) \
        if ov is None else ov


def pad_exit_necks(bg: geom.BoardGeom, net: str, thin: list) -> dict:
    """Accepted pad-exit necks (module docstring). `thin` lists
    (Track, required_mm) for every undersized segment of `net`; returns
    {id(Track): info} for the segments of each accepted run."""
    accepted: dict[int, dict] = {}
    by_layer: dict[str, list] = {}
    for t, req in thin:
        by_layer.setdefault(t.layer, []).append((t, req))
    for layer, items in by_layer.items():
        # runs = undersized segments touching end to end (union-find)
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if items[i][0].shape.distance(items[j][0].shape) <= TOUCH_MM:
                    parent[find(i)] = find(j)
        runs: dict[int, list] = {}
        for i, it in enumerate(items):
            runs.setdefault(find(i), []).append(it)
        pads = bg.pads_of(net, layer)
        for run in runs.values():
            ends = [Point(c) for t, _ in run
                    for c in (t.shape.coords[0], t.shape.coords[-1])]
            touched = [p for p in pads
                       if any(p.poly.distance(e) <= TOUCH_MM for e in ends)]
            if not touched:
                continue                        # 1. not a pad exit
            w_pad = min(min(p.size) for p in touched)
            if any(t.width + WIDTH_TOL_MM < min(req, w_pad) for t, req in run):
                continue                        # 2. narrower than the pad
            ids = {id(t) for t, _ in run}
            anchor = [p.poly for p in pads] + \
                [v.poly for v in bg.vias_of(net, layer)] + \
                [t.poly for t in bg.tracks_of(net, layer) if id(t) not in ids] + \
                [z.fill_on(layer) for z in bg.zones_of(net, layer)]
            line = unary_union([t.shape for t, _ in run])
            free = line.difference(unary_union(anchor)).length
            if free > PAD_EXIT_MAX_MM + WIDTH_TOL_MM:
                continue                        # 3. longer than an escape
            pad = min(touched, key=lambda p: min(p.size))
            info = {"pad": f"{pad.ref}.{pad.number}", "layer": layer,
                    "pad_width_mm": checklib.rnd(w_pad),
                    "neck_mm": checklib.rnd(min(t.width for t, _ in run)),
                    "length_mm": checklib.rnd(free)}
            for t, _ in run:
                accepted[id(t)] = info
    return accepted


def _chain_end(t, xy, near, blocked) -> tuple:
    """Follow track `t` from its end `xy` through bare bends and return
    where the chain really ends. `near(p, r)` lists the tracks of t's net
    and layer whose copper comes within r of point p; `blocked(p, r)` says
    whether a same-net pad, via or fill on that layer does. A bare bend is
    a point where exactly one other track meets the current one end to
    end, and no other track, pad, via or fill comes within netconn.TOL of
    either track's copper there: netconn joins copper that close, so no
    joint it sees passes for a bare bend. Anything else ends the walk at
    that point, as does a track already walked."""
    seen = {id(t)}
    cur = t
    while True:
        p = Point(xy)
        others = [o for o in near(p, cur.width / 2 + netconn.TOL)
                  if o is not cur]
        if len(others) != 1 or id(others[0]) in seen:
            return xy
        nxt = others[0]
        a, b = nxt.shape.coords[0], nxt.shape.coords[-1]
        if p.distance(Point(a)) <= TOUCH_MM:
            far = b
        elif p.distance(Point(b)) <= TOUCH_MM:
            far = a
        else:
            return xy                           # a tee, not a bend
        reach = max(cur.width, nxt.width) / 2 + netconn.TOL
        if any(o is not cur and o is not nxt for o in near(p, reach)) \
                or blocked(p, reach):
            return xy
        seen.add(id(nxt))
        cur, xy = nxt, tuple(far)


def pour_shunted(bg: geom.BoardGeom, net: str, t) -> bool:
    """True when both ends of track `t` sit on the net's pour: inside its
    fill on t's layer, or on a same-net pad or via whose copper touches a
    same-net fill on any layer (module docstring, pour taps). An end that
    meets the next track at a bare bend is followed to where that chain
    of tracks ends (_chain_end, #1298). check_net asks this only of a
    track that is no bridge: a bridge is never dropped as a pour tap."""
    _tick()
    fills = {l: bg.zone_fill(net, l) for l in bg.layers_with_zone(net)}
    if not fills:
        return False
    own = fills.get(t.layer)
    own_near = own.buffer(TOUCH_MM) if own is not None else None
    items = bg.pads_of(net, t.layer) + bg.vias_of(net, t.layer)

    def anchored(xy) -> bool:
        p = Point(xy)
        if own_near is not None and own_near.contains(p):
            return True
        return any(it.poly.buffer(TOUCH_MM).contains(p)
                   and any(fills[l].intersects(it.poly)
                           for l in it.layers if l in fills)
                   for it in items)
    if anchored(t.shape.coords[0]) and anchored(t.shape.coords[-1]):
        return True
    tracks = bg.tracks_of(net, t.layer)
    tree = STRtree([o.shape for o in tracks])
    half = max((o.width for o in tracks), default=t.width) / 2
    walls = [it.poly for it in items] + ([own] if own is not None else [])
    wall_tree = STRtree(walls) if walls else None

    def near(p, r) -> list:
        return [tracks[i] for i in tree.query(p, predicate="dwithin",
                                              distance=r + half)
                if tracks[i].shape.distance(p) <= tracks[i].width / 2 + r]

    def blocked(p, r) -> bool:
        return wall_tree is not None and len(
            wall_tree.query(p, predicate="dwithin", distance=r)) > 0

    def on_pour(xy) -> bool:
        return anchored(xy) or anchored(_chain_end(t, xy, near, blocked))
    return on_pour(t.shape.coords[0]) and on_pour(t.shape.coords[-1])


def inside_pad_copper(bg: geom.BoardGeom, net: str, t) -> bool:
    """True when track `t` lies wholly inside same-net pad and via copper
    on its layer: a stub drawn over a pad adds no section of its own."""
    cover = [p.poly for p in bg.pads_of(net, t.layer)] + \
        [v.poly for v in bg.vias_of(net, t.layer)]
    if not cover:
        return False
    return t.shape.difference(unary_union(cover)).length <= TOUCH_MM


def covered_by_own_copper(bg: geom.BoardGeom, net: str, t, fills=None) -> bool:
    """True when track `t` lies (all but COVERED_FRAC of its area) inside the
    same-net fill, pads and vias of its layer: the copper around it carries
    the current, so the track's own width is not the section that counts,
    whether or not the track graph (which has no zone copper) calls it a
    bridge."""
    _tick()
    if fills is None:
        fills = {l: bg.zone_fill(net, l) for l in bg.layers_with_zone(net)}
    fill = fills.get(t.layer)

    def build():
        cover = geom._union(
            [p.poly for p in bg.pads_of(net, t.layer)]
            + [v.poly for v in bg.vias_of(net, t.layer)]
            + ([fill] if fill is not None else []))
        parts = [g for g in getattr(cover, "geoms", [cover]) if not g.is_empty]
        return parts, (STRtree(parts) if parts else None)
    parts, tree = _memo(bg, ("own_cover", net, t.layer, id(fill)), build,
                        keep=fill)
    # only the cover's parts that meet the track change its difference
    near = [parts[int(i)] for i in tree.query(t.poly)] if tree else []
    rest = t.poly.difference(geom._union(near)) if near else t.poly
    return rest.area <= COVERED_FRAC * t.poly.area


def _memo(bg: geom.BoardGeom, key: tuple, build, keep=None):
    """build() once per board and key: the pour stages ask for the same
    geometry many times over (#timeouts). Keys made of id()s hold their
    objects in `keep`, so an id is never reused while its entry lives."""
    cache = bg.__dict__.setdefault("_check_current_memo", {})
    if key not in cache:
        cache[key] = (build(), keep)
    return cache[key][0]


def _pad_joins(bg: geom.BoardGeom, net: str, layer: str, fill) -> dict:
    """{id(pad): the copper of `fill` a plated pad joins on `layer`}, for
    _stitches. Once per fill: a board's pours are judged against each other."""
    def build():
        parts = _polygons(fill)
        for g in parts:
            prepare(g)
        out = {}
        for p in bg.pads_of(net):
            if p.drill is None or len(p.layers) < 2 or layer not in p.layers:
                continue
            touching = [g for g in parts if dwithin(g, p.poly, TOUCH_MM)]
            if touching:
                out[id(p)] = unary_union(touching).intersection(
                    p.poly.buffer(THT_JOIN_MM))
        return out
    return _memo(bg, ("pad_joins", net, layer, id(fill)), build, keep=fill)


def _stitches(bg: geom.BoardGeom, net: str, fills: dict) -> list[dict]:
    """Per same-net via and plated through-hole, {layer: geometry} of the
    copper it joins on that layer: the places where fills on different
    layers join. A via joins whatever its copper disk touches (a fill can
    end on the via's ring short of its centre). A plated pad's centre sits
    in no fill - the fill stops at its thermal relief -
    so it joins, on each layer whose raw fill (`fills[layer]`) touches its
    copper, that touching fill within THT_JOIN_MM of the pad: the ring
    around its relief. The spokes' own ampacity is relief_on_power_pad's
    to judge, as the via barrel's is the transition-via rule's."""
    out = [{l: v.poly for l in v.layers} for v in bg.vias_of(net)]
    joins = {l: _pad_joins(bg, net, l, f) for l, f in fills.items()
             if f is not None and not f.is_empty}
    out += [{l: joins[l][id(p)] for l in p.layers
             if id(p) in joins.get(l, ())}
            for p in bg.pads_of(net) if p.drill is not None and len(p.layers) > 1]
    return out


def _pieces(fill, radius: float) -> list:
    eroded = fill.buffer(-radius) if radius > 0 else fill
    return [] if eroded.is_empty else list(getattr(eroded, "geoms", [eroded]))


def fill_pieces(bg: geom.BoardGeom, net: str) -> dict[str, list]:
    """{layer: [polygon, ...]} - the net's merged zone fill on each layer,
    split into its connected pieces (abutting zones merge into one)."""
    out = {}
    for layer in bg.layers_with_zone(net):
        fill = bg.zone_fill(net, layer)
        if not fill.is_empty:
            out[layer] = list(getattr(fill, "geoms", [fill]))
    return out


def via_pieces(bg: geom.BoardGeom, net: str, pieces: dict) -> list:
    """Per via of `net` (bg.vias_of order): (is_stitch, frozenset of the
    (layer, piece index) fill pieces its copper touches). A via is a stitch
    when no same-net track touches it, every same-net pad it touches is in
    the net's pour on that layer (fill covers >= PAD_IN_POUR_FRAC of it, so
    not a thermal-relief pad), the via touches fill on each layer where it
    touches such a pad, and it touches fill on >= 2 layers - it only joins
    pour to pour (module docstring, stitch vias)."""
    fill = {l: unary_union(ps) for l, ps in pieces.items()}

    def in_pour(p, l) -> bool:
        f = fill.get(l)
        return f is not None and p.poly.area > 0 and \
            f.intersection(p.poly).area >= PAD_IN_POUR_FRAC * p.poly.area

    out = []
    for v in bg.vias_of(net):
        touched = frozenset(
            (l, i) for l in v.layers for i, p in enumerate(pieces.get(l, ()))
            if p.intersects(v.poly))
        tracked = any(t.poly.intersects(v.poly)
                      for l in v.layers for t in bg.tracks_of(net, l))
        on_fill = {l for l, _ in touched}
        loose_pad = any(
            p.poly.intersects(v.poly)
            and (l not in on_fill or not in_pour(p, l))
            for l in v.layers for p in bg.pads_of(net, l))
        stitch = not tracked and not loose_pad and len(on_fill) >= 2
        out.append((stitch, touched))
    return out


def pth_pieces(bg: geom.BoardGeom, net: str, pieces: dict) -> list:
    """(pad, frozenset of touched fill pieces) per plated multi-layer pad
    of `net`: its barrel joins pours like a via does."""
    return [(p, frozenset(
        (l, i) for l in p.layers for i, q in enumerate(pieces.get(l, ()))
        if q.intersects(p.poly)))
        for p in bg.pads_of(net) if p.drill is not None and len(p.layers) > 1]


def anchored_pieces(bg: geom.BoardGeom, net: str, pieces: dict) -> set:
    """Fill pieces that a same-net pad or track touches on their layer:
    the only places load current can enter or leave a pour."""
    out = set()
    for l, polys in pieces.items():
        cop = [p.poly for p in bg.pads_of(net, l)] + \
            [t.poly for t in bg.tracks_of(net, l)]
        out |= {(l, i) for i, q in enumerate(polys)
                if any(q.intersects(c) for c in cop)}
    return out


def stitch_bundles(links: list, judged: set, anchored: set) -> list[list]:
    """Groups of barrels (vias, then plated pads; `links` holds (via or
    pad, touched pieces) for each) that join the same two fill pieces on
    different layers - the path a pour-to-pour current takes. Returned as
    lists of those vias and pads, once per distinct group (one through-via set joining 3+
    layers is one group), and only when a member is in `judged` (stitch
    vias left out of the cluster rule). A pair is skipped when one of its
    pieces is a dead end: no pad or track touches it and every barrel on it
    is in the group, so no load current can cross into it and back out."""
    pairs: dict[frozenset, list[int]] = {}
    on_piece: dict[tuple, set[int]] = {}
    for i, (_, touched) in enumerate(links):
        for a in touched:
            on_piece.setdefault(a, set()).add(i)
            for b in touched:
                if a < b and a[0] != b[0]:
                    pairs.setdefault(frozenset((a, b)), []).append(i)
    seen, out = set(), []
    for pair, members in pairs.items():
        key = frozenset(members)
        if key in seen or not key & judged:
            continue
        if any(pc not in anchored and on_piece[pc] <= key for pc in pair):
            continue
        seen.add(key)
        out.append([links[i][0] for i in members])
    return out


def _neck_graph(bg: geom.BoardGeom, net: str, layer: str, fill,
                others: dict | None):
    """(attachment vias, components) for one fill; components(radius)
    returns (nodes, root) where nodes[i] = (layer, reach polygon), the
    fill's own pieces first, and root(i) its joined component. Built once
    per fill and set of others; components is kept per radius."""
    key = ("neck_graph", net, layer, id(fill),
           tuple(sorted((l, id(o[0]), o[1]) for l, o in (others or {}).items())))
    return _memo(bg, key, lambda: _neck_graph_build(
        bg, net, layer, fill, others),
        keep=(fill, [o[0] for o in (others or {}).values()]))


def _neck_graph_build(bg: geom.BoardGeom, net: str, layer: str, fill,
                      others: dict | None):
    _tick()
    grown = prep(fill.buffer(0.01))
    vias = [v for v in bg.vias_of(net, layer) if grown.contains(Point(v.at))]
    others = {l: o for l, o in (others or {}).items()
              if l != layer and not o[0].is_empty}
    fills = {layer: fill, **{l: o[0] for l, o in others.items()}}
    stitches = [s for s in _stitches(bg, net, fills)
                if layer in s and any(l in s for l in others)]
    # other layers' pieces are fixed at their own requirement: erode once
    other_nodes = []                     # (layer, reach polygon)
    for l, (ofill, oreq) in others.items():
        r = oreq / 2.0
        other_nodes += _memo(
            bg, ("reach", net, l, id(ofill), r),
            lambda: [(l, part.buffer(r + 0.01)) for part in _pieces(ofill, r)],
            keep=ofill)

    built = {}

    def components(radius: float):
        if radius not in built:
            built[radius] = _components(radius)
        return built[radius]

    def _components(radius: float):
        _tick()
        own = [part.buffer(radius + 0.01) for part in _pieces(fill, radius)]
        nodes = [(layer, g) for g in own] + other_nodes
        parent = list(range(len(nodes)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        if own and stitches and other_nodes:
            tree = STRtree([g for _, g in nodes])
            for joins in stitches:
                hit = [int(i) for l, g in joins.items()
                       for i in tree.query(g, predicate="intersects")
                       if nodes[int(i)][0] == l]
                if len({nodes[i][0] for i in hit}) < 2:
                    continue             # same-layer pieces only: no path
                for i in hit[1:]:
                    parent[find(i)] = find(hit[0])
        return nodes, find, len(own)
    return vias, components


def joined_fills(bg: geom.BoardGeom, net: str,
                 carrying: dict | None = None) -> list[tuple]:
    """[(layer, fill)] to judge for necks: each zone's fill, with the zones
    of the net whose fills meet on that layer taken as one pour (#2416).
    Copper crosses the line between them, and a zone with no via of its own
    can be the thin part. Fills that only touch at a point, or that a gap
    parts, stay apart. A zone that meets no other keeps its own fill.

    A zone's separate islands are judged together, as in a zone on its own,
    with one exception: an island where this zone meets another and holds no
    attachment itself (a via, or a pad of a `carrying` part) belongs to the
    other zone's pour, not to this zone's far islands."""
    out = []
    zones = bg.zones_of(net)
    for layer in dict.fromkeys(l for z in zones for l in z.fills):
        fills = [f for f in (z.fill_on(layer) for z in zones)
                 if not f.is_empty]
        parts = _polygons(bg.zone_fill(net, layer))
        inside = [prep(p) for p in parts]
        points = [Point(v.at) for v in bg.vias_of(net, layer)]
        points += [Point(p.copper_center) for ref in sorted(carrying or {})
                   for p in bg.pads_of(net, layer, ref)]
        points = [p.buffer(0.01) for p in points]
        own = []                         # per zone: {part index: its copper}
        for fill in fills:
            held: dict[int, list] = {}
            for g in _polygons(fill):
                at = g.representative_point()
                for k in (k for k, p in enumerate(inside) if p.contains(at)):
                    held.setdefault(k, []).append(g)
            own.append(held)
        zones_in = [sum(k in held for held in own) for k in range(len(parts))]
        root = list(range(len(parts)))
        for held in own:
            tied = [k for k, gs in held.items()
                    if zones_in[k] == 1
                    or any(g.intersects(p) for g in gs for p in points)]
            for k in tied[1:]:
                old, new = root[k], root[tied[0]]
                root = [new if r == old else r for r in root]
        for r in dict.fromkeys(root):
            group = {k for k, x in enumerate(root) if x == r}
            whole = [f for f, held in zip(fills, own) if group == set(held)]
            alone = all(zones_in[k] == 1 for k in group)
            if len(group) == len(parts):
                fill = bg.zone_fill(net, layer)
            elif alone and whole:
                fill = whole[0]
            else:
                fill = geom._union([parts[k] for k in sorted(group)])
            out.append((layer, fill))
    return out


def pour_neck(bg: geom.BoardGeom, net: str, layer: str, fill,
              required: float, others: dict | None = None,
              extra_pts: list | None = None):
    """None if the pour carries `required` width between all via attachments,
    else (neck_width_mm, pos) of the tightest failing neck.

    `others` maps every other copper layer with a fill of this net to
    (fill, required_mm on that layer); pieces join across layers through
    same-net vias and plated through-holes (module docstring). `extra_pts`
    adds attachments that aren't vias: the current-carrying pads in the
    fill (pour_pad_necks, #1586)."""
    _tick()
    vias, components = _neck_graph(bg, net, layer, fill, others)
    pts = [Point(v.at) for v in vias] + list(extra_pts or [])
    if len(pts) < 2:
        return None

    def connected(radius: float) -> bool:
        nodes, find, n_own = components(radius)
        if not n_own:
            return False
        common = None
        for p in pts:
            comps = {find(i) for i in range(n_own) if nodes[i][1].contains(p)}
            common = comps if common is None else common & comps
            if not common:
                return False
        return True
    if connected(required / 2.0):
        return None
    lo, hi = 0.0, required / 2.0    # lo connected, hi not
    for _ in range(12):
        mid = (lo + hi) / 2.0
        if connected(mid):
            lo = mid
        else:
            hi = mid
    return 2.0 * lo, _neck_pos(fill, hi, pts, components)


def _neck_pos(fill, hi: float, pts: list, components) -> tuple:
    """Where the neck is (#1338): erode once more just past it (`hi`) and
    take the fill's own pieces that hold a via attachment, grouped by the
    component they join. The neck is the midpoint of the nearest points of
    the closest two pieces in different groups, preferring a pair whose
    joining segment lies in the fill (the neck itself, not a gap across a
    slot). A via that no piece holds is cut off by a finger thinner than
    `hi`: the neck is at it. Copper away from the neck can't move it."""
    nodes, find, n_own = components(hi)
    own = _pieces(fill, hi)[:n_own]
    held: dict[int, list] = {}           # root -> own pieces holding a via
    for p in pts:
        hit = [i for i in range(n_own) if nodes[i][1].contains(p)]
        if not hit:
            return p.coords[0]
        for i in hit:
            if own[i] not in held.setdefault(find(i), []):
                held[find(i)].append(own[i])
    roots = sorted(held)
    best = None
    reach = fill.buffer(0.01)
    for a in range(len(roots)):
        for b in range(a + 1, len(roots)):
            for pa in held[roots[a]]:
                for pb in held[roots[b]]:
                    q1, q2 = nearest_points(pa, pb)
                    gap = LineString([q1, q2]) if q1.distance(q2) > 0 else q1
                    key = (not reach.contains(gap), q1.distance(q2))
                    if best is None or key < best[0]:
                        best = (key, ((q1.x + q2.x) / 2.0, (q1.y + q2.y) / 2.0))
    if best is not None:
        return best[1]
    return fill.representative_point().coords[0]


# ---- leaf branches (module docstring) -------------------------------------

# Highest common rating per imperial chip-resistor size (W). Generous on
# purpose: the bound sqrt(P/R) grows with P, so it errs high.
RES_RATING_W = {"0201": 0.1, "0402": 0.2, "0603": 0.25, "0805": 0.5,
                "1206": 0.5, "1210": 0.75, "1812": 1.0, "2010": 1.0,
                "2512": 3.0}
_RES_SIZE = re.compile(r"(?<!\d)(" + "|".join(RES_RATING_W) + r")(?!\d)")
_OHM_MULT = {"": 1.0, "R": 1.0, "r": 1.0, "k": 1e3, "K": 1e3, "M": 1e6,
             "m": 1e-3}


def parse_ohms(value) -> float | None:
    """Ohms from a Value field's first token (470R, 4k7, 10k, 2.2K, 1M,
    100, 10kOhm), else None. "m" is milli: reading a megohm as milliohms
    only raises the bound."""
    toks = str(value or "").split()
    if not toks:
        return None
    tok = toks[0].replace("Ω", "R").replace("Ω", "R")
    tok = re.sub(r"(?i)ohms?$", "R", tok)
    m = re.fullmatch(r"(\d+)([RrKkMm])(\d+)", tok)
    if m:
        return float(f"{m.group(1)}.{m.group(3)}") * _OHM_MULT[m.group(2)]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KkMm]?)[Rr]?", tok)
    if m:
        return float(m.group(1)) * _OHM_MULT[m.group(2)]
    return None


# Declared per-ref load currents of the power entry under test (entry
# "loads": {"U402": 0.12, "U5": 0}), set by check_net; a pad on a sense pin
# draws nothing worth judging (SENSE_PIN, a Kelvin tap carries microamps).
_DECLARED: dict[str, float] = {}
SENSE_PIN = re.compile(r"(SENSE|SNS|KELVIN|^FB$|^VFB$|^CS[+-]?$|^S[+-]$|"
                       r"^ISNS|^VSNS|[+-]SENSE|SENSE[+-])")
SENSE_BOUND_A = 0.001
# The entry's declared sense pads ("sense_pads" keys, "REF.PAD"), set by
# check_net (#1042): a Kelvin line's sense end draws microamps however its
# pin is named (a feedback divider's top resistor, a t:SENSE part).
_SENSE_PADS: set = set()


def _sense_only(bg: geom.BoardGeom, ref: str) -> bool:
    pads = [p for p in bg.pads_of(ref=ref) if p.net == _NET_UNDER_TEST[0]]
    return bool(pads) and all(
        (pin_name(p) and SENSE_PIN.search(pin_name(p)))
        or ((p.ref, str(p.number)) in _SENSE_PADS
            and not SOURCE_PIN.fullmatch(pin_name(p) or ""))
        for p in pads)


_NET_UNDER_TEST: list = [None]
SOURCE_PIN = re.compile(r"V?OUT\d*|VO|SW\d*|LX\d*")  # a regulator's output
SWITCH_NET = re.compile(r"(?:^|[/_])(?:SW|LX)\d*$")    # /pwr/SW, BUCK5_LX


# A TVS or Schottky by its value. A Zener is left out on purpose: as a shunt
# reference it carries its rail's whole current.
CLAMP_VALUE = re.compile(
    r"(?i)(?:P?[1-9]?SM[A-F]J\d|P[46]KE\d|1\.5KE\d|TVS|SS\d{2,3}\b|"
    r"S[KLRS]\d{2,3}[A-F]?\b|B\d{3}[A-Z]?\b|1N58[12]\d|MBRS?\d)")
CLAMP_LEAK_A = 0.05


def rail_clamp(bg: geom.BoardGeom, ref: str) -> bool:
    """Whether `ref` is a diode that only guards a DC rail: a TVS or Schottky
    with its cathode on the rail, its anode on ground and a capacitor
    straight across the same two nets. In normal running it is reverse biased
    and leaks. A switch node has no such capacitor, so its freewheel diode,
    which does carry the load, is never one of these."""
    if not re.fullmatch(r"D\d+", ref):
        return False
    import check_ratings                 # it imports nothing of ours
    pads = [p for p in bg.pads_of(ref=ref) if p.net]
    nets = {pin_name(p): p.net for p in pads}
    if set(nets) != {"K", "A"} or len({p.net for p in pads}) != 2:
        return False
    rail, gnd = nets["K"], nets["A"]
    if not check_ratings.is_ground(gnd) or check_ratings.is_ground(rail) \
            or SWITCH_NET.search(rail):
        return False
    fp = bg.footprints.get(ref) or {}
    if not CLAMP_VALUE.match((fp.get("value") or "").strip()):
        return False
    return any({p.net for p in bg.pads_of(ref=c)} == {rail, gnd}
               for c in {p.ref for p in bg.pads_of(net=rail)
                         if re.fullmatch(r"C\d+", p.ref)})


def load_bound(bg: geom.BoardGeom, ref: str) -> float | None:
    """Most current part `ref` can pass (A), or None when unknown. A ref
    declared in the entry's "loads" is bounded at that current; a part
    whose pads on the net are all sense pins, or the entry's declared
    sense_pads (not a regulator's output pin), at SENSE_BOUND_A; a two-pad
    chip resistor at sqrt(P_rated / R) from its Value and the imperial
    size in its footprint id; a diode that only guards a rail (rail_clamp)
    at CLAMP_LEAK_A. Every other part may draw the net's whole budget."""
    if ref in _DECLARED:
        return _DECLARED[ref]
    if _sense_only(bg, ref):
        return SENSE_BOUND_A
    if rail_clamp(bg, ref):
        return CLAMP_LEAK_A
    if not re.fullmatch(r"R\d+", ref) or len(bg.pads_of(ref=ref)) != 2:
        return None
    fp = bg.footprints.get(ref) or {}
    ohms = parse_ohms(fp.get("value"))
    size = _RES_SIZE.search(fp.get("lib") or "")
    if not ohms or ohms <= 0 or size is None:
        return None
    return math.sqrt(RES_RATING_W[size.group(1)] / ohms)


def _loads(bg: geom.BoardGeom, refs) -> float | None:
    """Summed load_bound of `refs`, None if any is unbounded or there are
    none: copper that reaches no pad is not known to be a leaf."""
    if not refs:
        return None
    total = 0.0
    for r in sorted(set(refs)):
        b = load_bound(bg, r)
        if b is None:
            return None
        total += b
    return total


def _amps(x) -> float | None:
    """A declared current as a float, None when it is missing, not a
    number, not finite or not above 0 (such an entry bounds nothing)."""
    try:
        a = None if x is None or isinstance(x, bool) else float(x)
    except (TypeError, ValueError):
        return None
    # 0 or less is a placeholder (check_irdrop's reading), not 0 A
    return a if a is not None and math.isfinite(a) and a > 0 else None


def _kcl_bound(bg: geom.BoardGeom, net: str, ref: str, power):
    """(amps, other net): the most current two-net part `ref` passes into
    `net` by KCL, what its other net's power entries carry (current_a or an
    override, the largest over all of them; an override is local, but the
    part's current is bounded by the most that net carries anywhere), or
    None when the part touches more nets, the other net has no entry, or an
    entry's current is not a number. A freewheel diode from SW to GND
    passes at most the SW entry's current. The bound is only as good as
    that entry: an understated SW entry weakens the GND check, so callers
    record where it came from (leaf_branches "kcl_from")."""
    nets = {p.net for p in bg.pads_of(ref=ref)}
    if len(nets) != 2 or net not in nets:
        return None
    other = next(iter(nets - {net}))
    vals = []
    for e in power.get(other) or []:
        vals.append(_amps(e.get("current_a")))
        vals += [_amps(o.get("current_a")) for o in e.get("overrides") or []
                 if isinstance(o, dict) and o.get("current_a") is not None]
    if not vals or None in vals:
        return None
    return max(vals), other


def _stub_loads(bg: geom.BoardGeom, net: str, refs, power,
                kcl: list | None = None) -> float | None:
    """_loads, with a part that has no load_bound bounded by _kcl_bound;
    each such bound is appended to `kcl` as {"ref", "net", "current_a"}."""
    if not refs:
        return None
    total = 0.0
    for r in sorted(set(refs)):
        b = load_bound(bg, r)
        if b is None:
            k = _kcl_bound(bg, net, r, power)
            if k is None:
                return None
            b = k[0]
            if kcl is not None:
                kcl.append({"ref": r, "net": k[1],
                            "current_a": checklib.rnd(b)})
        total += b
    return total


def _layer_pieces(bg: geom.BoardGeom, net: str, layer: str):
    """(parts of the net's copper on `layer`; per part, the (track id() or
    id(None), polygon) items it is the union of; per track id(), its parts):
    the index _parts_without rebuilds one part from. An item lies wholly
    in the part that holds its representative point."""
    def build():
        cop = bg.net_copper(net, layer)
        parts = [g for g in getattr(cop, "geoms", [cop])
                 if g.geom_type == "Polygon" and not g.is_empty]
        tree = STRtree(parts) if parts else None
        members = [[] for _ in parts]
        of_track = {}

        def place(poly, track=None):
            for g in getattr(poly, "geoms", [poly]):
                if g.is_empty:
                    continue
                pt = g.representative_point()
                got = ([int(i) for i in tree.query(pt, predicate="intersects")]
                       if tree is not None else [])
                if len(got) != 1:
                    return False
                members[got[0]].append((id(track), g))
                if track is not None:
                    of_track.setdefault(id(track), set()).add(got[0])
            return True
        ok = all(place(t.poly, t) for t in bg.tracks_of(net, layer))
        ok = ok and all(place(x.poly) for x in
                        list(bg.pads_of(net, layer)) + list(bg.vias_of(net, layer)))
        ok = ok and all(place(z.fill_on(layer)) for z in bg.zones_of(net, layer))
        return (parts, members, of_track) if ok else None
    return _memo(bg, ("layer_pieces", net, layer), build)


def _net_items(bg: geom.BoardGeom, net: str):
    """(the net's vias, then its pads; an STRtree of their copper; id() ->
    index)."""
    def build():
        items = bg.vias_of(net) + bg.pads_of(net)
        return (items, STRtree([it.poly for it in items]),
                {id(it): n for n, it in enumerate(items)})
    return _memo(bg, ("net_items", net), build)


def _touching(bg: geom.BoardGeom, net: str, layer: str, part) -> list[int]:
    """Indices of the _net_items whose copper on `layer` touches `part`. One
    query per part, not per item: the query prepares the geometry it is
    given, and a ground pour's part has tens of thousands of vertices."""
    items, tree, _ = _net_items(bg, net)
    return [int(n) for n in tree.query(part, predicate="intersects")
            if layer in items[int(n)].layers]


def _polygons(geometry) -> list:
    return [g for g in getattr(geometry, "geoms", [geometry])
            if g.geom_type == "Polygon" and not g.is_empty]


def _layer_parts(bg: geom.BoardGeom, net: str, layer: str) -> list:
    """[(part, its _touching)] of the net's copper on `layer`: the parts a
    cut elsewhere leaves as they are."""
    return _memo(bg, ("layer_parts", net, layer), lambda: [
        (g, _touching(bg, net, layer, g))
        for g in _polygons(bg.net_copper(net, layer))])


def _parts_without(bg: geom.BoardGeom, net: str, layer: str, drop) -> list:
    """_layer_parts of `layer` without the track `drop`; _touching is None
    on a part built here. Only the part `drop` lies in changes, so only that
    part is rebuilt from its own items (#timeouts: rebuilding the whole layer
    per bridge track tried was a big share of the time on large pours). Falls
    back to the whole union when an item can't be placed in exactly one
    part."""
    idx = _layer_pieces(bg, net, layer)
    if idx is not None:
        parts, members, of_track = idx
        mine = of_track.get(id(drop))
        if mine is not None and len(mine) == 1:
            c = next(iter(mine))
            rest = geom._union([g for who, g in members[c] if who != id(drop)])
            out = [p for i, p in enumerate(_layer_parts(bg, net, layer))
                   if i != c]
            return out + [(g, None) for g in _polygons(rest)]
    return [(g, None) for g in _polygons(geom._union(
        [t.poly for t in bg.tracks_of(net, layer) if t is not drop]
        + [p.poly for p in bg.pads_of(net, layer)]
        + [v.poly for v in bg.vias_of(net, layer)]
        + [z.fill_on(layer) for z in bg.zones_of(net, layer)]))]


def _parts_outside(parts: list, wall) -> list:
    """`parts` minus the copper of `wall`; a part clear of it is kept."""
    fence, out = prep(wall), []
    for g, touching in parts:
        if fence.intersects(g):
            out += [(q, None) for q in _polygons(g.difference(wall))]
        else:
            out.append((g, touching))
    return out


def _copper_graph(bg: geom.BoardGeom, net: str, walls: dict | None = None,
                  skip: frozenset = frozenset(), drop=None):
    """The net's raw copper as parts per layer (minus `walls[layer]`, and
    without the track `drop`), joined through every via and plated pad
    whose id() is not in `skip`. Returns (nodes [(layer, part)], root(i),
    hits(item) -> indices of the nodes its copper touches on its own
    layers)."""
    _tick()
    items, _, index = _net_items(bg, net)
    nodes, at_item = [], [[] for _ in items]
    for l in bg.copper_layers:
        parts = _layer_parts(bg, net, l) if drop is None or l != drop.layer \
            else _parts_without(bg, net, l, drop)
        if walls and l in walls:
            parts = _parts_outside(parts, walls[l])
        for g, touching in parts:
            for n in (_touching(bg, net, l, g) if touching is None
                      else touching):
                at_item[n].append(len(nodes))
            nodes.append((l, g))
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    trees = []

    def hits(item) -> list[int]:
        if id(item) in index:
            return at_item[index[id(item)]]
        if not nodes:
            return []
        if not trees:
            trees.append(STRtree([g for _, g in nodes]))
        layers = getattr(item, "layers", None) or (item.layer,)
        return [int(i) for i in trees[0].query(item.poly, predicate="intersects")
                if nodes[int(i)][0] in layers]
    links = [v for v in bg.vias_of(net) if id(v) not in skip]
    links += [p for p in bg.pads_of(net) if id(p) not in skip
              and p.drill is not None and len(p.layers) > 1]
    fences = {l: prep(w) for l, w in (walls or {}).items()}
    for it in links:
        if fences:
            hole = Point(getattr(it, "at", None) or it.center)
            if any(l in fences and fences[l].contains(hole)
                   for l in it.layers):
                continue                 # its barrel belongs to a wall
        h = hits(it)
        for i in h[1:]:
            parent[find(i)] = find(h[0])
    return nodes, find, hits


def _farads(bg: geom.BoardGeom, ref: str) -> float | None:
    return engcalc.parse_value((bg.footprints.get(ref) or {}).get("value"))


def bulk_caps(bg: geom.BoardGeom, net: str) -> set:
    """Refs of the rail's bulk capacitors."""
    def bulk(ref):
        return _farads(bg, ref) is not None and _farads(bg, ref) > DECOUPLING_MAX_F
    return {p.ref for p in bg.pads_of(net=net)
            if re.fullmatch(r"C\d+", p.ref) and bulk(p.ref)}


def entry_sources(bg: geom.BoardGeom, net: str, entry: dict, plane_fed: bool):
    """(every ref that may source the rail, the ones that are only a source,
    the bulk capacitors that keep the budget), or None when the entry names
    none and none can be inferred (module docstring, unjudged branches). An IC
    in power_parts is both: two pads on the rail may be a regulator's output or
    an amplifier's PVDD."""
    stiff = set() if plane_fed else bulk_caps(bg, net)
    named = entry.get("source")
    if named:
        refs = {str(named)} if isinstance(named, str) else {str(r) for r in named}
        on_net = {p.ref for p in bg.pads_of(net=net)}
        missing = sorted(refs - on_net)
        if missing:
            raise CheckError(f"power entry {net!r}: source {missing} has no "
                             f"pad on the net")
        return refs, refs, stiff
    if entry.get("derived") or entry.get("inferred"):
        return None
    import check_power_path              # it imports this module
    parts = set(check_power_path.power_parts(bg, net))
    pure = {r for r in parts if check_power_path._kind(r)
            not in check_power_path.IC_KINDS}
    pure |= {p.ref for p in bg.pads_of(net=net)
             if SOURCE_PIN.fullmatch(pin_name(p) or "")}
    parts |= pure
    return (parts, pure, stiff) if parts else None


def feeds_or_converts(bg: geom.BoardGeom, ref: str, net: str) -> bool:
    """A part the rail's current may run through whatever power_parts picked:
    a diode or transformer (lumina's bridge D2 feeds V48_RTN), or a switcher's
    input, known by its switch pin or an inductor on a switch net (its U20 on
    V48_RAW)."""
    if re.fullmatch(r"[DT]\d+", ref):
        return True
    import check_power_path              # it imports this module
    if check_power_path._kind(ref) not in check_power_path.IC_KINDS:
        return False
    return any(p.net != net and (
        pin_name(p) in SWITCH_PIN_NAMES
        or SWITCH_NET.search(p.net or "") and any(      # /ENC_SW is a button
            check_power_path._kind(o.ref) == "L" for o in bg.pads_of(net=p.net)))
        for p in bg.pads_of(ref=ref))


def branch_refs(bg: geom.BoardGeom, net: str, sides: list, sources):
    """Sorted refs past a cut whose `sides` (sets of refs) make its far side
    a branch of unknown load, else None (module docstring, unjudged
    branches)."""
    every, pure, stiff = sources
    holding = [s for s in sides if s & every]
    if len(holding) != 1:
        return None
    far = set().union(*(s for s in sides if s is not holding[0]), set())
    if not far or far & set(_DECLARED) or _loads(bg, far) is not None:
        return None
    if all(re.fullmatch(r"C\d+", ref) for ref in far):
        return sorted(far)               # no DC: judged by its ripple
    if far & stiff or any(feeds_or_converts(bg, ref, net) for ref in far):
        return None

    def is_load(ref):
        return ref not in pure and not re.fullmatch(r"C\d+", ref) and (
            ref in _DECLARED or load_bound(bg, ref) is None)
    rail = {p.ref for p in bg.pads_of(net=net)}
    if 2 * sum(map(is_load, far)) >= sum(map(is_load, rail)):
        return None                      # half the rail's loads: a trunk
    return sorted(far)


def _fsw_row(bg: geom.BoardGeom, ref: str, rows: list[dict]) -> dict | None:
    fp = bg.footprints.get(ref) or {}
    texts = [fp.get("value") or ""] + [fp["props"].get(k, "") for k in MPN_PROPS]
    return next((r for r in rows if any(r["rx"].search(t) for t in texts if t)),
                None)


# the datasheet's own end points sit a hair outside its equation (LM5158:
# 9.09 kOhm gives 2.2001 MHz against a 2.2 MHz top)
RT_SLACK = 0.01


def rt_fsw(rt: dict, ohms: float, vout: float):
    """(fsw, equation) of a converter_fsw.yaml `rt` row with `ohms` on its
    pin: k / (R + offset_ohm), to the power `exp` where the sheet prints one,
    times the output voltage for a constant on-time part (`times_vout`)."""
    k, off = float(rt["k"]), float(rt.get("offset_ohm", 0))
    exp, on_time = float(rt.get("exp", 1)), rt.get("times_vout")
    fsw = k * (vout if on_time else 1) / (ohms + off) ** exp
    return fsw, (f"{k:g}{' * Vout' if on_time else ''} / (R + {off:g})"
                 f"{f'^{exp:g}' if exp != 1 else ''}")


def _known_fsw(bg: geom.BoardGeom, ic: str, vout: float, blocks: list,
               kind: str):
    """(fsw, source) of `ic` at `vout` volts out: its converter_fsw.yaml row,
    else the one `kind` ("buck" / "boost") block's fsw_khz for that Vout. Or a
    string saying what's missing. An rt row is read by pin name, so on an IC
    ic_pin_names has no names for the block is used too."""
    found = [b["operating_point"]["fsw_khz"] for b in blocks
             if (kind in str(b.get("topology", "")) if kind == "boost"
                 else b.get("topology") == kind)
             and (b.get("operating_point") or {}).get("vout_v") == vout
             and (b.get("operating_point") or {}).get("fsw_khz")]
    row = _fsw_row(bg, ic, fsw_rows())
    if row:
        got = row_fsw(bg, ic, row, vout)
        if not isinstance(got, str):
            return got
        if ic_pin_names(bg, ic):
            return got
        if len(found) != 1:
            return (f"{ic}'s switching frequency isn't known: its pads have no "
                    f"names in the board file and it has no verified row in "
                    f"reference/part_pinouts.yaml, so its {row['rt']['pin']} "
                    f"resistor can't be found, and no {kind} block with "
                    f"fsw_khz for {vout:g} V")
    if len(found) != 1:
        return (f"{ic}'s switching frequency isn't known: no row in "
                f"reference/converter_fsw.yaml, no {kind} block with fsw_khz "
                f"for {vout:g} V")
    return float(found[0]) * 1e3, f"{kind} block fsw_khz"


def row_fsw(bg: geom.BoardGeom, ref: str, row: dict, vout: float):
    """(fsw, source) a converter_fsw.yaml row gives `ref` at `vout` volts out,
    or a string saying why it can't. A fixed row gives fsw_hz. An `rt` row's
    frequency is set by one fitted resistor from the IC's rt.pin to ground, or
    to the net of the IC pin rt.to names (pins by ic_pin_names), by the
    datasheet's equation (rt_fsw), and only inside its range_hz."""
    rt = row.get("rt")
    if not rt:
        return float(row["fsw_hz"]), row["source"]
    import check_ratings                 # it imports nothing of ours
    pin = str(rt["pin"]).upper()
    names = ic_pin_names(bg, ref)

    def on(name):
        return {p.net for p in bg.pads_of(ref=ref) if p.net
                and name in names.get(str(p.number), "").split("/")}
    nets = on(pin)
    if len(nets) != 1:
        return (f"{ref}'s switching frequency is set by the resistor on its "
                f"{pin} pin, and {len(nets)} nets carry that pin")
    net, = nets
    end = str(rt.get("to") or "").upper()
    ends = on(end) if end else set()
    res = sorted({p.ref for p in bg.pads_of(net=net) if p.ref != ref})
    fitted = []
    for r in res:
        fp = bg.footprints.get(r) or {}
        other = {p.net for p in bg.pads_of(ref=r)} - {net}
        if (re.fullmatch(r"R\d+", r) and "dnp" not in (fp.get("attrs") or ())
                and len(other) == 1
                and (other <= ends if end
                     else check_ratings.is_ground(next(iter(other))))):
            fitted.append((r, engcalc.parse_value(fp.get("value"))))
    if len(fitted) != 1 or not fitted[0][1] or len(res) != len(fitted):
        return (f"{ref}'s switching frequency is set by the resistor on its "
                f"{pin} pin ({net}), and it isn't one fitted resistor to "
                f"{end or 'ground'} (parts on it: {', '.join(res) or 'none'})")
    (r, ohms), = fitted
    fsw, eqn = rt_fsw(rt, ohms, vout)
    lo, hi = rt["range_hz"]
    if not lo * (1 - RT_SLACK) <= fsw <= hi * (1 + RT_SLACK):
        return (f"{ref}'s {pin} resistor {r} {ohms:g} ohm gives "
                f"{fsw / 1e3:.4g} kHz, outside the datasheet's "
                f"{lo / 1e3:g}-{hi / 1e3:g} kHz, so its frequency isn't known")
    return fsw, (f"{r} {ohms:g} ohm on {ref}'s {pin} pin: fsw = {eqn}"
                 f" ({row['source']})")


def fsw_rows(path: Path = CONVERTER_FSW_YAML) -> list[dict]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["regulators"]
    return [dict(r, rx=re.compile(r["match"], re.I)) for r in rows]


def _is_ic(ref: str) -> bool:
    import check_power_path              # it imports this module
    return check_power_path._kind(ref) in check_power_path.IC_KINDS


def _other_nets(bg: geom.BoardGeom, ref: str, net: str) -> list[str]:
    return [p.net for p in bg.pads_of(ref=ref) if p.net and p.net != net]


def _switchers_on(bg: geom.BoardGeom, node: str) -> list[str]:
    """ICs driving `node`: its switch pin is on it, or it is a switch net."""
    return sorted({p.ref for p in bg.pads_of(net=node) if _is_ic(p.ref) and (
        pin_name(p) in SWITCH_PIN_NAMES or SWITCH_NET.search(node))})


@lru_cache(maxsize=1)
def _pinout_rows() -> tuple:
    """The verified pin tables of reference/part_pinouts.yaml."""
    got = yaml.safe_load(PART_PINOUTS_YAML.read_text(encoding="utf-8")) or {}
    return tuple(r for r in got.get("parts") or [] if r.get("verified"))


def ic_pin_names(bg: geom.BoardGeom, ref: str) -> dict[str, str]:
    """{pad number: pin name} of `ref` as pin_name reads them. A board file
    may carry no pin names at all on a part (PCB-0021-A's TPS61023); then they
    come from the part's reference/part_pinouts.yaml row, its datasheet's pin
    table for that footprint. {} when neither names a pin."""
    pads = bg.pads_of(ref=ref)
    own = {str(p.number): pin_name(p) for p in pads}
    if any(own.values()):
        return own
    fp = bg.footprints.get(ref) or {}
    props = fp.get("props") or {}
    row = pinmaplib.pinout_row(
        _pinout_rows(),
        [fp.get("value") or ""] + [props.get(k, "") for k in MPN_PROPS],
        fp.get("lib"))
    return {str(n): unmarked(str(name)).upper()
            for n, name in ((row or {}).get("pins") or {}).items()}


def _output_nets(bg: geom.BoardGeom, ic: str) -> set[str]:
    """The nets on `ic`'s output pins, by name (ic_pin_names)."""
    names = ic_pin_names(bg, ic)
    return {p.net for p in bg.pads_of(ref=ic)
            if p.net and SOURCE_PIN.fullmatch(names.get(str(p.number), ""))}


def _maybe_boost(bg, ic: str, vin: float, vout: float, blocks: list):
    """Why `ic` can't be called a buck from `vin` down to `vout` volts, or
    None. With no pin names, a synchronous boost lifting `vout` to `vin` has
    the same nets as a buck the other way round; a boost block at `vin` with
    no buck block at `vout` says it may be one."""
    if ic_pin_names(bg, ic):
        return None

    def at(kind, volt):
        return any(kind in str(b.get("topology", "")).split("-")
                   and abs(float((b.get("operating_point") or {})
                                 .get("vout_v") or 0) - volt) <= 0.1 * volt
                   for b in blocks)
    if at("boost", vin) and not at("buck", vout):
        return (f"{ic}'s pads have no names in the board file and it has no "
                f"verified row in reference/part_pinouts.yaml, and a boost "
                f"block makes {vin:g} V: can't tell a boost from {vout:g} V "
                f"from a buck")
    return None


def _is_bootstrap(bg, net: str, ic: str, node: str) -> bool:
    """Whether `net` is `ic`'s bootstrap supply: nothing on it but the IC and
    capacitors to switch node `node`. It rides on the node, so a voltage
    declared for it is no input."""
    others = {p.ref for p in bg.pads_of(net=net)} - {ic}
    return bool(others) and all(
        re.fullmatch(r"C\d+", ref) and _other_nets(bg, ref, net) == [node]
        for ref in others)


def _buck_output(bg, net: str, ind: str, node: str, volts: dict, blocks: list):
    """The ripple term of inductor `ind` from `net` to switch node `node`, or a
    string saying what can't be read."""
    vout = volts.get(net)
    if vout is None:
        return f"{net} has no declared voltage for {ind}'s ripple"
    ics = _switchers_on(bg, node)
    if len(ics) != 1:
        return f"{node} has {len(ics)} switcher ICs; can't read {ind}'s input"
    ic = ics[0]
    above = {p.net: volts[p.net] for p in bg.pads_of(ref=ic)
             if p.net and p.net != node and volts.get(p.net, -math.inf) > vout
             and not _is_bootstrap(bg, p.net, ic, node)}
    if len(above) != 1:
        return (f"{ic} has {len(above)} declared rails above {net}; can't read "
                f"its input voltage")
    (vin_net, vin), = above.items()
    unsure = _maybe_boost(bg, ic, vin, vout, blocks)
    if unsure:
        return unsure
    henries = engcalc.parse_value((bg.footprints.get(ind) or {}).get("value"))
    if not henries:
        return f"{ind} has no readable inductance"
    got = _known_fsw(bg, ic, vout, blocks, "buck")
    if isinstance(got, str):
        return got
    fsw, where = got
    if vout <= 0 or vin <= vout:
        return f"{ic}'s duty can't be read from {vin:g} V to {vout:g} V"
    duty = vout / vin
    ripple = vout * (1 - duty) / (henries * fsw)
    return {"from": ic, "amps": ripple / math.sqrt(12),
            "formula": f"dI / sqrt(12), dI = Vout * (1 - Vout / Vin) / (L * fsw) "
                       f"({AN4067} 2.2)",
            "inputs": {"L_h": henries, "fsw_hz": fsw, "vin_v": vin, "vout_v": vout,
                       "inductor": ind, "fsw_source": where}}


def _boost_rails(bg, net: str, node: str, volts: dict) -> list[str]:
    """The declared rails above `net` that switch node `node` lifts it to: a
    diode from the node, or a switcher's output pin (a synchronous boost)."""
    vin = volts.get(net)
    if vin is None:
        return []
    outs = {n for pad in bg.pads_of(net=node) if re.fullmatch(r"D\d+", pad.ref)
            for n in _other_nets(bg, pad.ref, node)
            if volts.get(n, -math.inf) > vin}
    outs |= {n for ic in _switchers_on(bg, node) for n in _output_nets(bg, ic)
             if n != node and volts.get(n, -math.inf) > vin}
    return sorted(outs)


def _boost_inputs(bg, ind: str, node: str, vin: float, vout: float,
                  blocks: list):
    """(ic, L, fsw, fsw source) of the boost switching `node` through `ind`,
    or a string naming the input that's missing."""
    ics = _switchers_on(bg, node)
    if len(ics) != 1:
        return f"{node} has {len(ics)} switcher ICs; can't read {ind}'s boost"
    ic = ics[0]
    henries = engcalc.parse_value((bg.footprints.get(ind) or {}).get("value"))
    if not henries:
        return f"{ind} has no readable inductance"
    got = _known_fsw(bg, ic, vout, blocks, "boost")
    return got if isinstance(got, str) else (ic, henries, *got)


def _boost_input(bg, net: str, ind: str, node: str, out: str, volts: dict,
                 blocks: list):
    """The ripple term of a boost's input cap on `net`: the inductor's
    triangle, dI / sqrt(3) with dI half its peak to peak (LM3478 eq. 31), or
    a string saying what can't be read."""
    vin, vout = volts[net], volts[out]
    got = _boost_inputs(bg, ind, node, vin, vout, blocks)
    if isinstance(got, str):
        return got
    ic, henries, fsw, where = got
    amps = vin * (vout - vin) / (2 * math.sqrt(3) * vout * henries * fsw)
    return {"from": ic, "amps": amps,
            "formula": f"Vin * (Vout - Vin) / (2 * sqrt(3) * Vout * L * fsw) "
                       f"({LM3478} eq. 31)",
            "inputs": {"L_h": henries, "fsw_hz": fsw, "vin_v": vin,
                       "vout_v": vout, "inductor": ind, "fsw_source": where}}


def _boost_outputs(bg, net: str, volts: dict, cons: dict):
    """Ripple terms of the boosts lifting a lower rail onto `net`, read at
    their output cap (LM3478 eq. 32, 33), or a string naming what's missing.
    The lossless duty 1 - Vin / Vout understates D a little."""
    vout = volts.get(net)
    if vout is None:
        return []
    nodes = {n for p in bg.pads_of(net=net) if re.fullmatch(r"D\d+", p.ref)
             for n in _other_nets(bg, p.ref, net)}
    nodes |= {q.net for p in bg.pads_of(net=net)
              if _is_ic(p.ref) and net in _output_nets(bg, p.ref)
              for q in bg.pads_of(ref=p.ref) if q.net and q.net != net
              and (pin_name(q) in SWITCH_PIN_NAMES or SWITCH_NET.search(q.net))}
    terms, seen = [], set()
    for node in sorted(nodes):
        if not _switchers_on(bg, node):
            continue
        for pad in bg.pads_of(net=node):
            if not re.fullmatch(r"L\d+", pad.ref) or pad.ref in seen:
                continue
            for inn in _other_nets(bg, pad.ref, node):
                if net not in _boost_rails(bg, inn, node, volts):
                    continue
                seen.add(pad.ref)
                vin = volts[inn]
                got = _boost_inputs(bg, pad.ref, node, vin, vout,
                                    cons.get("blocks") or [])
                if isinstance(got, str):
                    return got
                ic, henries, fsw, where = got
                iout = next((e.get("current_a") for e in cons.get("power") or []
                             if e.get("net") == net), None)
                if iout is None:
                    return f"{net} has no power entry for {ic}'s boost Iout"
                duty = 1 - vin / vout
                ripple = duty * vin / (2 * henries * fsw)
                amps = math.sqrt((1 - duty) * (float(iout) ** 2 * duty
                                 / (1 - duty) ** 2 + ripple ** 2 / 3))
                terms.append({
                    "from": ic, "amps": amps,
                    "formula": f"sqrt((1 - D) * (Iout^2 * D / (1 - D)^2 + "
                               f"dI^2 / 3)), dI = D * Vin / (2 * L * fsw), "
                               f"D = 1 - Vin / Vout, lossless ({LM3478} eq. "
                               f"32, 33)",
                    "inputs": {"iout_a": float(iout), "duty": duty,
                               "L_h": henries, "fsw_hz": fsw, "vin_v": vin,
                               "vout_v": vout, "inductor": pad.ref,
                               "fsw_source": where}})
    return terms


def _buck_input(bg, net: str, ic: str, volts: dict, cons: dict):
    """The ripple term of switcher `ic` fed from `net`, or a string saying what
    can't be read."""
    outs = sorted({n for p in bg.pads_of(ref=ic)
                   if p.net and p.net != net and (
                       pin_name(p) in SWITCH_PIN_NAMES or SWITCH_NET.search(p.net))
                   for o in bg.pads_of(net=p.net) if re.fullmatch(r"L\d+", o.ref)
                   for n in _other_nets(bg, o.ref, p.net)})
    if len(outs) != 1:
        return f"{ic} switches into {len(outs)} inductor rails; can't read its output"
    out = outs[0]
    vin, vout = volts.get(net), volts.get(out)
    if vin is None or vout is None:
        missing = net if vin is None else out
        return f"{missing} has no declared voltage for {ic}'s duty"
    declared = [b["operating_point"]["vin_v"] for b in cons.get("blocks") or []
                if b.get("topology") == "buck"
                and (b.get("operating_point") or {}).get("vout_v") == vout
                and b["operating_point"].get("vin_v")]
    if len(declared) == 1:
        vin = float(declared[0])
    if vout <= 0 or vin <= vout:
        return f"{ic} isn't a buck from {vin:g} V to {vout:g} V"
    iout = next((e.get("current_a") for e in cons.get("power") or []
                 if e.get("net") == out), None)
    if iout is None:
        return f"{out} has no power entry for {ic}'s Iout"
    duty = vout / vin
    return {"from": ic, "amps": float(iout) * math.sqrt(duty * (1 - duty)),
            "formula": f"Iout * sqrt(D * (1 - D)), D = Vout / Vin ({AN4067} 3)",
            "inputs": {"iout_a": float(iout), "duty": duty, "vin_v": vin,
                       "vout_v": vout, "out_net": out}}


def _declared_bus_term(topology: str, name: str, op: dict):
    """The term of a block's declared bus ripple (module docstring), or a string
    saying why it can't be used."""
    amps, iout = op["bus_irms_a"], op.get("iout_a")
    source = op.get("bus_irms_source")
    who = f"{topology} block {name}"
    if isinstance(amps, bool) or not isinstance(amps, (int, float)):
        return f"{who} has bus_irms_a {amps!r}, which is not a number"
    if iout is None:
        return f"{who} needs iout_a to bound its bus_irms_a"
    if not isinstance(source, str) or not source.strip():
        return f"{who} declares bus_irms_a with no bus_irms_source to cite"
    if amps < 0:
        return f"{who} has a negative bus_irms_a {amps}"
    if amps == 0:
        return f"{who} has bus_irms_a 0: a figure must be above 0"
    if amps > float(iout):
        return (f"{who} has bus_irms_a {amps} above iout_a {iout}: the bus "
                f"can't ripple more than the phase current")
    term = {"from": name, "amps": float(amps), "declared": True, "source": source,
            "formula": f"declared ({source})",
            "inputs": {"bus_irms_a": float(amps), "iout_a": float(iout)}}
    duty = op.get("duty")
    if duty is not None and 0 <= float(duty) <= 1:
        term["duty_formula_a"] = float(iout) * math.sqrt(
            float(duty) * (1 - float(duty)))
    return term


def _bus_terms(net: str, blocks: list):
    """Ripple terms of the class-D or half-bridge blocks declaring this bus, or
    a string saying what can't be read."""
    terms = []
    for b in blocks:
        op = b.get("operating_point") or {}
        if b.get("topology") not in BUS_TOPOLOGIES or op.get("bus_net") != net:
            continue
        name = b.get("block") or b.get("name") or b["topology"]
        duty, iout = op.get("duty"), op.get("iout_a")
        if op.get("bus_irms_a") is not None:
            term = _declared_bus_term(b["topology"], name, op)
            if isinstance(term, str):
                return term
            terms.append(term)
            continue
        if duty is None or iout is None:
            return (f"{b['topology']} block {name} needs iout_a and duty in its "
                    f"operating_point")
        if not 0 <= float(duty) <= 1:
            return f"{b['topology']} block {name} has duty {duty} outside 0..1"
        terms.append({"from": name,
                      "amps": float(iout) * math.sqrt(duty * (1 - float(duty))),
                      "formula": f"Iout * sqrt(D * (1 - D)) (#798; {AN4067} 3)",
                      "inputs": {"iout_a": float(iout), "duty": float(duty)}})
    return terms


def _is_return(net: str, volts: dict) -> bool:
    """A return net: declared 0 V, or undeclared with a ground name."""
    if net in volts:
        return volts[net] == 0
    return bool(RETURN_NET.fullmatch(net.lstrip("/")))


def _return_rails(bg: geom.BoardGeom, net: str, far: list, volts: dict) -> dict:
    """{rail: [refs]}: the rail on the other pad of each bulk cap of `far`."""
    rails: dict = {}
    for ref in far:
        value = _farads(bg, ref)
        if value is None or value <= DECOUPLING_MAX_F:
            continue
        for rail in set(_other_nets(bg, ref, net)):
            if not _is_return(rail, volts):
                rails.setdefault(rail, []).append(ref)
    return rails


def _return_ripple(bg: geom.BoardGeom, net: str, far: list, cons: dict,
                   volts: dict) -> dict:
    """cap_ripple for caps on a return net: the figures of their rails."""
    rails = _return_rails(bg, net, far, volts)
    if not rails:
        return {"why": f"no converter to read on {net}"}
    terms = []
    for rail in sorted(rails):
        rip = cap_ripple(bg, rail, rails[rail], cons)
        if "why" in rip:
            return {"why": f"return of {rail}: {rip['why']}"}
        terms += [dict(t, rail=rail) for t in rip["terms"]]
    return {"amps": math.sqrt(sum(t["amps"] ** 2 for t in terms)), "terms": terms}


def _may_draw_from(block: dict, net: str, volts: dict) -> bool:
    """A class-D or half-bridge block with no bus_net could be on this rail,
    unless the rail is declared below the block's own input."""
    op = block.get("operating_point") or {}
    if block.get("topology") not in BUS_TOPOLOGIES or op.get("bus_net"):
        return False
    vin, rail = op.get("vin_v"), volts.get(net)
    return vin is None or rail is None or rail >= float(vin)


def _declared_volts(cons: dict | None) -> dict:
    return {row["net"]: float(row["voltage"])
            for row in (cons or {}).get("voltages") or []
            if row.get("net") and row.get("voltage") is not None}


DECOUPLING_WHY = "decoupling, 1 uF or less: check_decoupling's"


def cap_ripple(bg: geom.BoardGeom, net: str, far: list, cons: dict | None):
    """What the capacitors of branch `far` carry (module docstring, capacitor
    branches): {"amps", "terms"} from the rail's converter, {"why"} when it
    stays unjudged, None when `far` holds anything but capacitors."""
    if not all(re.fullmatch(r"C\d+", ref) for ref in far):
        return None
    values = [_farads(bg, ref) for ref in far]
    if not any(v is not None and v > DECOUPLING_MAX_F for v in values):
        return {"why": DECOUPLING_WHY if all(
            v is not None for v in values) else "capacitor value not readable"}
    cons = cons or {}
    blocks = cons.get("blocks") or []
    volts = _declared_volts(cons)
    if _is_return(net, volts):
        return _return_ripple(bg, net, far, cons, volts)
    buses = _bus_terms(net, blocks)
    if isinstance(buses, str):
        return {"why": buses}
    unlinked = [b.get("block") or b.get("name") or b["topology"] for b in blocks
                if _may_draw_from(b, net, volts)]
    if unlinked:
        return {"why": f"blocks {unlinked} declare no bus_net, so they may draw "
                       f"from {net} and its ripple can't be read"}
    outputs = []
    for pad in bg.pads_of(net=net):
        if not re.fullmatch(r"L\d+", pad.ref):
            continue
        for node in _other_nets(bg, pad.ref, net):
            if _switchers_on(bg, node):
                outs = _boost_rails(bg, net, node, volts)
                if len(outs) > 1:
                    return {"why": f"{node} lifts {net} to {len(outs)} "
                                   f"rails; can't read {pad.ref}'s boost"}
                term = (_boost_input(bg, net, pad.ref, node, outs[0], volts,
                                     blocks) if outs else
                        _buck_output(bg, net, pad.ref, node, volts, blocks))
                if isinstance(term, str):
                    return {"why": term}
                outputs.append(term)
    boosts = _boost_outputs(bg, net, volts, cons)
    if isinstance(boosts, str):
        return {"why": boosts}
    terms = buses + outputs + boosts
    if not terms:
        for ic in sorted({p.ref for p in bg.pads_of(net=net) if _is_ic(p.ref)
                          and feeds_or_converts(bg, p.ref, net)}):
            term = _buck_input(bg, net, ic, volts, cons)
            if isinstance(term, str):
                return {"why": term}
            terms.append(term)
    if not terms:
        unlinked = [b.get("block") or b.get("name") for b in blocks
                    if b.get("topology") in BUS_TOPOLOGIES
                    and not (b.get("operating_point") or {}).get("bus_net")]
        return {"why": f"no converter to read on {net}" + (
            f"; blocks {unlinked} declare no bus_net" if unlinked else "")}
    return {"amps": math.sqrt(sum(t["amps"] ** 2 for t in terms)), "terms": terms}


def rail_ripple(bg: geom.BoardGeom, net: str, cons: dict | None) -> float:
    """The ripple figure of this rail's bulk caps, 0 when it has none or none
    can be read. It can pass the rail's budget (a buck's input carries more
    RMS than DC below D = 0.5), so copper that meets the budget is held to it
    too once it proves a capacitor branch."""
    caps = sorted(bulk_caps(bg, net))
    groups = [caps[:1]] if caps else []
    volts = _declared_volts(cons)
    if _is_return(net, volts):       # any one rail's cap has that rail's figure
        groups = [refs[:1] for refs in
                  _return_rails(bg, net, caps, volts).values()]
    rips = [cap_ripple(bg, net, refs, cons) for refs in groups]
    return max((r["amps"] for r in rips if r and "amps" in r), default=0.0)


def ripple_text(rip: dict) -> str:
    """The figure and its inputs, for a finding's message."""
    parts = []
    for t in rip["terms"]:
        back = f"return of {t['rail']}: " if t.get("rail") else ""
        if t.get("declared"):
            parts.append(f"{back}{t['from']} bus ripple {t['amps']:g} A RMS "
                         f"declared ({t['source']})")
            continue
        args = ", ".join(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}"
                         for k, v in t["inputs"].items())
        parts.append(f"{back}{t['from']} {t['amps']:.3f} A = {t['formula']} "
                     f"with {args}")
    return f"capacitor branch judged at its ripple {rip['amps']:.2f} A RMS: " + \
        "; ".join(parts)


def _neck_sides(bg: geom.BoardGeom, net: str, layer: str, fill,
                required: float, others: dict | None):
    """[(refs, clean())] per side of a pour split at `required`; clean() says
    whether the side meets the others at one joint only, and is slow on a big
    side, so call it last. None when nothing splits."""
    key = ("neck_sides", net, layer, id(fill), required,
           tuple(sorted((l, id(o[0]), o[1]) for l, o in (others or {}).items())))
    return _memo(bg, key, lambda: _neck_sides_build(
        bg, net, layer, fill, required, others),
        keep=(fill, [o[0] for o in (others or {}).values()]))


def _once(fn):
    """fn() computed on the first call only: a memoised side's clean() is
    asked by both neck_leaf_bound and neck_branch."""
    box = []

    def call():
        if not box:
            box.append(fn())
        return box[0]
    return call


def _neck_sides_build(bg: geom.BoardGeom, net: str, layer: str, fill,
                      required: float, others: dict | None):
    vias, components = _neck_graph(bg, net, layer, fill, others)
    nodes, find, n_own = components(required / 2.0)
    roots = [{find(i) for i in range(n_own)
              if nodes[i][1].contains(Point(v.at))} for v in vias]
    gp = list(range(len(vias)))

    def gfind(i):
        while gp[i] != i:
            gp[i] = gp[gp[i]]
            i = gp[i]
        return i
    for i in range(len(vias)):
        for j in range(i + 1, len(vias)):
            if roots[i] & roots[j]:
                gp[gfind(i)] = gfind(j)
    groups: dict[int, dict] = {}
    for i, v in enumerate(vias):
        g = groups.setdefault(gfind(i), {"vias": [], "roots": set()})
        g["vias"].append(v)
        g["roots"] |= roots[i]
    if len(groups) < 2:
        return None
    walls = {}                           # group -> {layer: its territory}
    for k, g in groups.items():
        by_layer: dict[str, list] = {}
        for i, (l, poly) in enumerate(nodes):
            if find(i) in g["roots"]:
                by_layer.setdefault(l, []).append(poly)
        for v in g["vias"]:              # a side eroded away keeps its vias
            for l in v.layers:
                by_layer.setdefault(l, []).append(v.poly)
        walls[k] = {l: unary_union(ps) for l, ps in by_layer.items()}
    return _Sides(bg, net, required, groups, walls)


class _Sides:
    """The (refs, clean) sides of a split pour, each worked out when a caller
    first gets to it. A side costs one graph of the whole net, and a ground
    pour of a big board splits into hundreds: both callers stop as soon as
    the answer is settled, and no side keeps more than the copper it reaches
    (#2089: every side kept its graph, 5.6 GB on one ground net)."""

    def __init__(self, bg, net, required, groups, walls):
        self.bg, self.net, self.required = bg, net, required
        self.groups, self.walls = groups, walls
        self.keys, self.done = list(groups), []
        self.links = bg.vias_of(net) + [
            p for p in bg.pads_of(net)
            if p.drill is not None and len(p.layers) > 1]

    def __iter__(self):
        for n, k in enumerate(self.keys):
            if n == len(self.done):
                self.done.append(self._side(k))
            yield self.done[n]

    def _side(self, k):
        rest = [self.walls[h] for h in self.groups if h != k]
        wall = {l: unary_union([w[l] for w in rest if l in w])
                for l in {l for w in rest for l in w}}
        cn, cfind, chits = _copper_graph(self.bg, self.net, wall)
        start = {cfind(i) for v in self.groups[k]["vias"] for i in chits(v)}
        reached = {i for i in range(len(cn)) if cfind(i) in start}
        refs = {p.ref for p in self.bg.pads_of(self.net)
                if set(chits(p)) & reached}
        parts = [cn[i] for i in sorted(reached)]
        links = [it for it in self.links if set(chits(it)) & reached]
        return refs, _once(partial(self._clean, k, parts, links))

    def _clean(self, k, parts, links):
        # where this side meets the others: same-layer edges and stitches
        touched, contacts = set(), []
        for h in self.groups:
            if h == k:
                continue
            wall = self.walls[h]
            for l, part in parts:
                w = wall.get(l)
                if w is not None and part.buffer(TOUCH_MM).intersects(w):
                    touched.add(h)
                    contacts.append(part.buffer(TOUCH_MM).intersection(w))
            for it in links:
                if any(l in wall and it.poly.intersects(wall[l])
                       for l in it.layers):
                    touched.add(h)
                    contacts.append(it.poly)
        if len(touched) > 1:
            return False
        joints = unary_union(contacts).buffer(self.required / 2.0) \
            if contacts else None
        return joints is None or len(getattr(joints, "geoms", [joints])) <= 1


def neck_leaf_bound(bg: geom.BoardGeom, net: str, layer: str, fill,
                    required: float, others: dict | None):
    """(amps, refs) a pour neck failing at `required` can carry at most,
    when every side of the split but one reaches only bounded loads;
    else None (module docstring, leaf branches)."""
    sides = _neck_sides(bg, net, layer, fill, required, others)
    if sides is None:
        return None
    mains, leaf_refs = 0, set()
    for refs, clean in sides:
        if _loads(bg, refs) is None:
            mains += 1
            if mains > 1:
                return None
        elif not clean():
            return None                  # may bypass the neck: no bound
        else:
            leaf_refs |= refs
    return _loads(bg, leaf_refs), sorted(leaf_refs)


def neck_branch(bg: geom.BoardGeom, net: str, layer: str, fill,
                required: float, others: dict | None, sources):
    """branch_refs for a pour neck: None if a far side may bypass the neck."""
    sides = _neck_sides(bg, net, layer, fill, required, others)
    if sides is None:
        return None
    all_refs, holding = [], 0
    for refs, _ in sides:
        holding += bool(refs & sources[0])
        if holding > 1:                  # branch_refs would say None
            return None
        all_refs.append(refs)
    far = branch_refs(bg, net, all_refs, sources)
    if far is None or any(not clean() for refs, clean in sides
                          if not refs & sources[0]):
        return None
    return far


SPLIT_SIDES_MAX = 8      # more sides than this name no split (see neck_split)


def neck_split(bg: geom.BoardGeom, net: str, layer: str, fill,
               required: float, others: dict | None) -> list | None:
    """The parts on each side of a failing neck, as sorted lists of refs: what
    a waiver binds to (`split`, #1772). The reported point moves with the
    copper around it, the parts it stands between don't. A side that reaches
    no part (stitching vias) is left out. None when fewer than two sides
    reach one, and on a pour in more than SPLIT_SIDES_MAX pieces, where each
    side costs one graph of the whole net."""
    sides = _neck_sides(bg, net, layer, fill, required, others)
    if sides is None or len(sides.keys) > SPLIT_SIDES_MAX:
        return None
    split = sorted(sorted(refs) for refs, _ in sides if refs)
    return split if len(split) > 1 else None


def _cut_cluster(bg: geom.BoardGeom, net: str, group: list):
    """Cut a cluster's barrels: (ends, touched sides, side -> refs, nodes,
    root(i))."""
    nodes, find, hits = _copper_graph(bg, net,
                                      skip=frozenset(id(b) for b in group))
    ends = [{find(i) for i in hits(v)} for v in group]
    touched = set().union(*ends)
    refs_of = {c: set() for c in touched}
    for p in bg.pads_of(net):
        for c in {find(i) for i in hits(p)} & touched:
            refs_of[c].add(p.ref)
    return ends, touched, refs_of, nodes, find


def _single_entry(ends: list, main, rest: set, at: list | None = None) -> bool:
    """Whether the sides in `rest` reach `main` through one barrel each, and
    no barrel sits inside `main`. Barrels `at` positions that join the same
    sides, all within LEAF_ENTRY_MM of each other, count as one entry (#983:
    a second via beside a leaf tap's first): a bypass through the far side
    would join two points of `main` that close, so it carries next to
    nothing."""
    if any(e <= {main} for e in ends):
        return False
    parent = {c: c for c in rest}

    def cfind(c):
        while parent[c] != c:
            c = parent[c]
        return c
    for e in ends:
        side = sorted(e & rest)
        for c in side[1:]:
            parent[cfind(c)] = cfind(side[0])
    into_main: dict = {}
    for k, e in enumerate(ends):
        if main in e:
            for side in {cfind(c) for c in e & rest}:
                into_main.setdefault(side, []).append(k)
    return all(len(ks) == 1 or _one_entry(ks, ends, at)
               for ks in into_main.values())


def _one_entry(ks: list, ends: list, at: list | None) -> bool:
    """Whether barrels `ks` join the same sides and lie within LEAF_ENTRY_MM
    of each other (_single_entry)."""
    if at is None or any(ends[k] != ends[ks[0]] for k in ks):
        return False
    return all(math.dist(at[a], at[b]) <= LEAF_ENTRY_MM + 1e-9
               for a in ks for b in ks)


def _barrel_at(group: list) -> list:
    return [tuple(getattr(b, "at", None) or b.center) for b in group]


def cluster_branch(bg: geom.BoardGeom, net: str, group: list, sources):
    """(branch_refs, [(layer, polygon)] of its copper) for a via cluster or
    stitch bundle: None when a barrel sits inside the source's side or a far
    side has a way around."""
    ends, touched, refs_of, nodes, find = _cut_cluster(bg, net, group)
    near = [c for c in touched if refs_of[c] & sources[0]]
    if len(near) != 1 or not _single_entry(ends, near[0], touched - set(near),
                                           _barrel_at(group)):
        return None
    far = branch_refs(bg, net, list(refs_of.values()), sources)
    if far is None:
        return None
    return far, [n for i, n in enumerate(nodes)
                 if find(i) in touched and find(i) != near[0]]


def cluster_leaf_bound(bg: geom.BoardGeom, net: str, group: list):
    """(amps, refs) a via cluster or stitch bundle (vias and plated pads)
    can carry at most, when cutting its barrels leaves one side with
    unbounded loads and every other side reaching it through exactly one
    of them; else None (module docstring, leaf branches)."""
    ends, touched, refs_of, _nodes, _find = _cut_cluster(bg, net, group)
    # a side reaching no pad is passive: it only joins the cluster's vias
    main = [c for c in touched
            if refs_of[c] and _loads(bg, refs_of[c]) is None]
    if len(main) > 1:
        return None
    rest = touched - set(main)
    if main and not _single_entry(ends, main[0], rest, _barrel_at(group)):
        return None                      # inside the main side, or a bypass
    refs = set().union(*(refs_of[c] for c in rest))
    if not refs:
        return None                      # no known load past the cluster
    return _loads(bg, refs), sorted(refs)


def track_sides(bg: geom.BoardGeom, net: str, track):
    """[refs, refs] when taking a track out leaves the net's raw copper in two
    parts, one at each end; else None."""
    split = _track_split(bg, net, track)
    return None if split is None else list(split[1].values())


def _track_split(bg: geom.BoardGeom, net: str, track):
    """(side_of(item) -> its side's root or None, {root: refs} of the two
    sides) for track_sides, else None. Once per track."""
    return _memo(bg, ("track_split", net, id(track)),
                 lambda: _track_split_build(bg, net, track), keep=track)


def _track_split_build(bg: geom.BoardGeom, net: str, track):
    _tick()
    nodes, find, hits = _copper_graph(bg, net, drop=track)
    on = [i for i, (l, _p) in enumerate(nodes) if l == track.layer]
    coords = track.shape.coords
    ends = []
    for p in (coords[0], coords[-1]):
        cap = Point(p).buffer(track.width / 2.0)
        ends.append({find(i) for i in on if nodes[i][1].intersects(cap)})
    sides = {find(i) for i in on if nodes[i][1].intersects(track.poly)}
    if (len(sides) != 2 or any(len(e) != 1 for e in ends)
            or ends[0] == ends[1]):
        return None                      # a parallel path, or a mid-track tap

    def side_of(item):
        roots = {find(i) for i in hits(item)}
        return roots.pop() if len(roots) == 1 else None
    return side_of, {side: {p.ref for p in bg.pads_of(net)
                            if any(find(i) == side for i in hits(p))}
                     for side in sides}


def cluster_sides(bg: geom.BoardGeom, net: str, g, bridges: set, eid):
    """track_sides for a track that is no bridge only because a router's
    staircase of steps shorter than the track is wide joins its own pieces
    end cap to end cap (netconn rule b), so one line reads as a loop (#1042).
    The cluster is the part of netconn's graph round edge `eid` joined by
    non-bridge edges. When every node in it is a track end (no pad, via or
    pour) and exactly two bridge tracks lead out of it, every current through
    it runs through either bridge, so the sides of a bridge are its sides.
    Else None: a loop that reaches a pad, via or pour may be a real parallel
    path. Also asked for a bridge whose own track_sides is None: a step
    shorter than its neighbours' end caps reach, so the raw copper doesn't
    split there though netconn's graph does (#1336); `eid` itself is then
    not an exit, and the current through it is the current through the
    bridges either side."""
    ends = [a for a, nbrs in g.adj.items() if any(e == eid for _, _, e in nbrs)]
    # a bridge `eid` must lie in series: one bridge out on each side of it,
    # else a side ending in eid's own far end (a branch to a part) is a
    # third way out the walk can't see
    starts = [[a] for a in ends] if eid in bridges else [ends]
    exits = set()
    for start in starts:
        todo, seen, out = list(start), set(start), set()
        while todo:
            u = todo.pop()
            if u[0] != "pt":
                return None
            for v, _w, e in g.adj[u]:
                if e == eid:
                    continue
                if e in bridges:
                    out.add(e)
                elif v not in seen:
                    seen.add(v)
                    todo.append(v)
        if eid in bridges and len(out) != 1:
            return None
        exits |= out
    if len(exits) != 2:
        return None
    for e in sorted(exits, key=str):
        sides = track_sides(bg, net, g.tracks[e])
        if sides:
            return sides
    return None


BEHIND_EXITS_MAX = 8            # bridges tried by behind_bridge


def behind_bridge(bg: geom.BoardGeom, net: str, g, bridges: set, eid, track):
    """(amps, refs) for a track that is no bridge but lies wholly on the
    bounded side of a bridge track leading out of its loop (#983: steps
    shorter than they are wide, whose neighbours' end caps overlap across
    them, next to a pad). Every current through that side enters by the
    bridge, so it is at most the side's summed load bound; the smallest
    over the bridges is kept. None when no bridge bounds it, or the loop
    has more than BEHIND_EXITS_MAX bridges leading out (it is then part of
    the main copper, which no bridge bounds)."""
    todo = [a for a, nbrs in g.adj.items() if any(e == eid for _, _, e in nbrs)]
    seen, exits = set(todo), set()
    while todo:
        u = todo.pop()
        for v, _w, e in g.adj[u]:
            if e in bridges:
                exits.add(e)
                if len(exits) > BEHIND_EXITS_MAX:
                    return None
            elif v not in seen:
                seen.add(v)
                todo.append(v)
    best = None
    for e in sorted(exits, key=str):
        split = _track_split(bg, net, g.tracks[e])
        if split is None:
            continue
        side_of, refs_of = split
        side = side_of(track)
        amps = None if side is None else _loads(bg, refs_of[side])
        if amps is not None and (best is None or amps < best[0]):
            best = (amps, sorted(refs_of[side]))
    return best


def track_leaf_bound(bg: geom.BoardGeom, sides: list | None):
    """(amps, refs) a track with these track_sides can carry at most, when one
    side reaches only bounded loads; else None (module docstring, leaf
    branches)."""
    best = None
    for refs in sides or ():
        amps = _loads(bg, refs)
        if amps is not None and (best is None or amps < best[0]):
            best = (amps, sorted(refs))
    return best


def _item_graph(bg: geom.BoardGeom, net: str, trim: bool = False):
    """The net's copper as items (each track, pad, via and fill part), with
    an edge where two items share a layer and their copper touches (within
    TOUCH_MM: a cap that only meets a pad's edge still joins it); a via's
    or plated pad's barrel is the item itself, on all its layers. `trim`
    takes each track without the part inside the net's own pads, so two
    tracks that meet only inside a pad join through the pad. Returns
    (items [layers, poly, ref, object], adj [set of neighbour indices])."""
    items: list = []                  # (layers, poly, ref, object)
    for t in bg.tracks_of(net):
        poly = t.poly
        if trim:
            poly = poly.difference(geom._union(
                [p.poly for p in bg.pads_of(net, t.layer)
                 if p.poly.intersects(poly)]))
            if poly.is_empty:
                continue
        items.append(((t.layer,), poly, None, t))
    for p in bg.pads_of(net):
        items.append((tuple(p.layers), p.poly, p.ref, p))
    for v in bg.vias_of(net):
        items.append((tuple(v.layers), v.poly, None, v))
    for z in bg.zones_of(net):
        for l in z.layers:
            fill = z.fill_on(l)
            for g in getattr(fill, "geoms", [fill]):
                if g.geom_type == "Polygon" and not g.is_empty:
                    items.append(((l,), g, None, None))
    adj = [set() for _ in items]
    if items:
        tree = STRtree([it[1] for it in items])
        for i, (layers, poly, _r, _o) in enumerate(items):
            for j in tree.query(poly, predicate="dwithin",
                                distance=TOUCH_MM):
                j = int(j)
                if j > i and set(layers) & set(items[j][0]):
                    adj[i].add(j)
                    adj[j].add(i)
    return items, adj


def _blocks(adj: list) -> tuple[list, set]:
    """(biconnected blocks as vertex sets, articulation vertices) of an
    undirected graph, iterative Tarjan/Hopcroft."""
    n = len(adj)
    disc, low = [-1] * n, [0] * n
    blocks, cuts, clock = [], set(), 0
    for root in range(n):
        if disc[root] != -1:
            continue
        disc[root] = low[root] = clock
        clock += 1
        stack = [(root, -1, iter(sorted(adj[root])))]
        estack: list = []
        kids = 0
        while stack:
            u, parent, it = stack[-1]
            for v in it:
                if disc[v] == -1:
                    disc[v] = low[v] = clock
                    clock += 1
                    estack.append((u, v))
                    stack.append((v, u, iter(sorted(adj[v]))))
                    if u == root:
                        kids += 1
                    break
                if v != parent and disc[v] < disc[u]:
                    estack.append((u, v))
                    low[u] = min(low[u], disc[v])
            else:
                stack.pop()
                if parent == -1:
                    continue
                low[parent] = min(low[parent], low[u])
                if low[u] >= disc[parent]:
                    if parent != root:
                        cuts.add(parent)
                    block = set()
                    while estack:
                        e = estack.pop()
                        block.update(e)
                        if e == (parent, u):
                            break
                    blocks.append(block)
        if kids > 1:
            cuts.add(root)
    return blocks, cuts


def _reach(adj: list, start, blocked: set) -> set:
    seen, todo = {start}, [start]
    while todo:
        u = todo.pop()
        for v in adj[u]:
            if v not in seen and v not in blocked:
                seen.add(v)
                todo.append(v)
    return seen


GRID_MARGIN = 1.2          # solved worst-case current x this (#1169)
GRID_SOURCES_MAX = 3       # more candidate sources: keep the budget
GRID_STATIONS = (0.25, 0.5, 0.75)   # cross-sections along each track
GRID_BAND_CELLS = 1.5      # section reaches this many cells past the edge
GRID_RICHARDSON_MAX = 0.10  # base vs refined grid disagree more: budget
GRID_RHS_CAP = (64, 16)    # solves per grid: sparse LU, multigrid CG


def _worst_draw(row, bounds, budget: float) -> float:
    """Largest |sum T_k I_k| over draws 0 <= I_k <= bounds_k with
    sum I_k <= budget: a fractional knapsack per sign, filling the refs
    that put the most of each ampere through the section first."""
    best = 0.0
    for sgn in (1.0, -1.0):
        frac = sgn * row
        order = np.argsort(-frac, kind="stable")
        left, flow = budget, 0.0
        for k in order:
            if left <= 0 or not frac[k] > 0:
                break
            take = min(bounds[k], left)
            flow += frac[k] * take
            left -= take
        best = max(best, flow)
    return best


def grid_bound(bg: geom.BoardGeom, net: str, budget: float, tracks: list,
               sources) -> tuple[dict, str | None]:
    """The most current each of `tracks` (non-bridge, judged at the full
    budget) can carry, from check_irdrop's resistor grid of the net (#1169).
    A track in a loop through a plane shares the current with the plane;
    the grid gives, per candidate source, the fraction of each other ref's
    draw that crosses each track (cut_transfer). The worst draw puts the
    budget on the refs with the largest fractions, each up to its
    load_bound (a capacitor draws no DC; an unbounded part up to the whole
    budget). That is solved at the base cell and at a second size; a track
    whose two answers differ by more than GRID_RICHARDSON_MAX, or with no
    clean section, keeps the budget.

    Returns ({id(track): {"solved_a", "current_a", "richardson_delta",
    "solver", "cell_mm"} when bounded, else why it keeps the budget}, None),
    or ({}, why) when nothing could be solved."""
    import check_irdrop                 # numpy/scipy only when needed
    if sources is None:
        return {}, "no_source"
    cands = sorted(sources[0])
    if len(cands) > GRID_SOURCES_MAX:
        return {}, f"{len(cands)} candidate sources (cap {GRID_SOURCES_MAX})"
    layers = [l for l in bg.copper_layers if bg.net_area(net, l) > 0]
    if not layers or not tracks:
        return {}, "no copper"
    cell, _feat = check_irdrop.pick_cell_mm(bg, net, layers, {})
    area = sum(bg.net_area(net, l) for l in layers)
    other = (cell / 2.0 if 4.0 * area / (cell * cell)
             <= check_irdrop.REFINE_CELL_CAP else cell * 2.0)
    fine, coarse = min(cell, other), max(cell, other)
    thinnest = min(t.width for t in tracks)
    if fine > thinnest / 3.0 or coarse > thinnest / 1.5:
        return {}, (f"cell {coarse:.4f} mm too coarse for a "
                    f"{thinnest:.3f} mm track")
    refs_all = sorted({p.ref for p in bg.pads_of(net=net)})
    bound = {}
    for r in refs_all:
        b = 0.0 if re.fullmatch(r"C\d+", r) else load_bound(bg, r)
        bound[r] = budget if b is None else min(b, budget)

    per_grid = []
    for h in (fine, coarse):
        cuts, owner = [], []
        for t in tracks:
            (x0, y0), (x1, y1) = t.shape.coords[0], t.shape.coords[-1]
            ln = math.hypot(x1 - x0, y1 - y0)
            if ln <= 0:
                continue
            u = ((x1 - x0) / ln, (y1 - y0) / ln)
            for f in GRID_STATIONS:
                at = t.shape.interpolate(f, normalized=True).coords[0]
                cuts.append((t.layer, at, u,
                             t.width / 2.0 + GRID_BAND_CELLS * h))
                owner.append(id(t))
        try:
            res, facts = check_irdrop.cut_transfer(
                bg, net, layers, h, cuts, cands, *GRID_RHS_CAP)
        except CheckError as e:
            return {}, str(e)
        amps: dict[int, float] = {}
        for src in cands:
            got = res.get(src)
            if not isinstance(got, tuple):
                return {}, f"{src}: {got}"
            tm, refs = got
            bvec = np.array([bound[r] for r in refs])
            for ci, key in enumerate(owner):
                row = tm[ci]
                if np.isnan(row).all():
                    continue
                row = np.nan_to_num(row, nan=0.0)
                amps[key] = max(amps.get(key, 0.0),
                                _worst_draw(row, bvec, budget))
        per_grid.append((amps, facts))

    (a_f, f_f), (a_c, _f_c) = per_grid
    out = {}
    for t in tracks:
        k = id(t)
        if k not in a_f or k not in a_c:
            out[k] = "no clean cross-section (net copper beside the track)"
            continue
        hi = max(a_f[k], a_c[k])
        delta = abs(a_f[k] - a_c[k]) / max(hi, 1e-3 * budget)
        if delta > GRID_RICHARDSON_MAX:
            out[k] = (f"grid unconverged: {a_c[k]:.3f} A at {coarse:.4f} mm "
                      f"vs {a_f[k]:.3f} A at {fine:.4f} mm "
                      f"(delta {delta:.2f} > {GRID_RICHARDSON_MAX})")
            continue
        out[k] = {"solved_a": checklib.rnd(hi),
                  "current_a": min(budget, GRID_MARGIN * hi),
                  "richardson_delta": checklib.rnd(delta, 3),
                  "solver": f_f.get("method"),
                  "cell_mm": f_f.get("cell_mm")}
    return out, None


def block_sides(bg: geom.BoardGeom, net: str, track, sources,
                cache: dict | None = None, trim: bool = False):
    """track_sides from the block-cut tree of the net's item overlap graph
    (#1168), for when the end-cap test can't split the copper: a track
    shorter than it is wide whose end cap reaches the far pad, or a far
    track that also touches the near pad. The track's block (or, when the
    track is itself a cut, the track) meets the rest of the copper only at
    its ports: each piece hanging off one of its cut items, each pad inside
    it, and each pour inside it. With one port that may feed the rail (one
    holding a possible source, or with none known, a pour or an unbounded
    part) and every other port bounded, every current in the block enters
    at the feed and leaves through the others, so no item in it carries more
    than their sum. A part with pads in two ports could pass current between
    them, and a second possible feed could circulate it: no bound then; nor
    when the feed is a pour inside the block, which touches it at two or
    more places and may pass its own current through it (a tap whose far
    pad has a via of its own back to the plane).
    With no feed at all, the worst case is the smallest port feeding the
    rest. Returns [refs of the ports past the feed], or None. A genuine loop
    back to the source copper keeps the track in the source's block, so it
    is not bounded here. `trim`: tracks end at the pads they run into
    (#2091: a sense line's last 0.14 mm on a pad also met the rail's wide
    track there, so the rail and the capacitor read as two unknown ports)."""
    if cache is not None and trim in cache:
        items, adj, blocks, cuts = cache[trim]
    else:
        items, adj = _item_graph(bg, net, trim)
        blocks, cuts = _blocks(adj)
        if cache is not None:
            cache[trim] = (items, adj, blocks, cuts)
    me = next((i for i, it in enumerate(items) if it[3] is track), None)
    if me is None or not adj[me]:
        return None
    ports = []                        # (item indices, the block item it hangs on)
    if me in cuts:
        left = set(adj[me])
        while left:
            part = _reach(adj, left.pop(), {me})
            left -= part
            ports.append((part, me))
    else:
        block = next((b for b in blocks if me in b), None)
        if block is None:
            return None
        for a in sorted(block):
            if a in cuts:
                out = {a}
                for v in adj[a]:
                    if v not in block and v not in out:
                        out |= _reach(adj, v, {a})
                ports.append((out, a))
            elif items[a][2] or items[a][3] is None:
                ports.append(({a}, a))   # a pad or a pour inside the block
    every = sources[0] if sources else None
    facts = []                        # (refs, amps, may_feed, on_pour)
    for port, at in ports:
        refs = {items[i][2] for i in port if items[i][2]}
        pour = any(items[i][3] is None for i in port)
        if not refs and not pour:
            continue                  # dead-end copper: carries nothing
        amps = _loads(bg, refs)
        feed = bool(refs & every) if every is not None else (
            pour or amps is None)
        facts.append((refs, amps, feed, items[at][3] is None))
    seen: set = set()
    for refs, _a, _f, _p in facts:
        if refs & seen:
            return None               # a part bridging two ports
        seen |= refs
    feeds = [f for f in facts if f[2]]
    if len(feeds) > 1:
        return None
    if not feeds:
        if len(facts) < 2 or any(f[1] is None for f in facts):
            return None               # a port with an unknown load may be
            #                           the feed: no side can be named
        feeds = [min(facts, key=lambda f: f[1])]
    if feeds[0][3]:
        return None                   # fed by a pour inside the block: the
        #                               block may carry pour current around
    rest = [f for f in facts if f is not feeds[0]]
    if not rest or any(f[1] is None for f in rest):
        return None
    return [set().union(*(f[0] for f in rest))]


def _stub_groups(bg: geom.BoardGeom, net: str, layer: str) -> list[tuple]:
    """The net's tracks, pads and vias on a layer in groups that touch, each
    (items, the ids of them, the parts their copper makes). Groups share no
    part, so leaving an item out changes the parts of its own group alone."""
    items = (bg.tracks_of(net, layer) + bg.pads_of(net, layer)
             + bg.vias_of(net, layer))
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    polys = [x.poly for x in items]
    if polys:
        for a, b in STRtree(polys).query(polys, predicate="intersects").T:
            parent[find(int(a))] = find(int(b))
    groups: dict[int, list] = {}
    for i, x in enumerate(items):
        groups.setdefault(find(i), []).append(x)
    return [(g, {id(x) for x in g}, _stub_parts(g)) for g in groups.values()]


def _stub_parts(items: list) -> list:
    cop = geom._union([x.poly for x in items])
    return [g for g in getattr(cop, "geoms", [cop])
            if g.geom_type == "Polygon" and not g.is_empty]


def _stub_graph(bg: geom.BoardGeom, net: str, fills: dict,
                skip: frozenset = frozenset()):
    """The net's copper outside its fills, minus the items whose id() is in
    `skip`: (nodes [(layer, part)], root(i), at(shape, layers) - the parts
    there, tapped roots - the parts that touch a same-layer fill)."""
    nodes, taps = [], []
    for l in bg.copper_layers:
        def touch(parts, on=l) -> list[bool]:
            return [on in fills and g.intersects(fills[on]) for g in parts]
        for items, ids, parts, on_fill in _memo(
                bg, ("stub_groups", net, l), lambda on=l: [
                    (*g, touch(g[2], on)) for g in _stub_groups(bg, net, on)]):
            if ids & skip:
                parts = _stub_parts([x for x in items if id(x) not in skip])
                on_fill = touch(parts)
            nodes += [(l, g) for g in parts]
            taps += on_fill
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    tree = STRtree([g for _, g in nodes]) if nodes else None

    def at(shape, layers) -> list[int]:
        return [] if tree is None else [
            int(i) for i in tree.query(shape, predicate="intersects")
            if nodes[int(i)][0] in layers]
    links = [x for x in bg.vias_of(net) if id(x) not in skip]
    links += [x for x in bg.pads_of(net) if id(x) not in skip
              and x.drill is not None and len(x.layers) > 1]
    first: dict[int, int] = {}      # link: a part it hits, all in one query
    for k, i in (tree.query([x.poly for x in links], predicate="intersects").T
                 if links and nodes else ()):
        if nodes[i][0] in links[k].layers:
            parent[find(int(i))] = find(first.setdefault(int(k), int(i)))
    tapped = {find(i) for i, on in enumerate(taps) if on}
    return nodes, find, at, tapped


def _places(shapes: list) -> int:
    """How many places `shapes` make, joining any PLANE_TAP_MM apart."""
    parent = list(range(len(shapes)))

    def pfind(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i in range(len(shapes)):
        for j in range(i):
            if shapes[i].distance(shapes[j]) <= PLANE_TAP_MM:
                parent[pfind(i)] = pfind(j)
    return len({pfind(i) for i in range(len(shapes))})


def stub_refs(bg: geom.BoardGeom, net: str, items: list):
    """What a track or via cluster on a plane-fed rail feeds off the plane:
    "covered" when the track's copper lies inside the fill and pads of its
    layer, sorted refs, or None when it does not hang off the plane at one
    place (module docstring, plane-fed stubs)."""
    fills = {l: bg.zone_fill(net, l) for l in bg.layers_with_zone(net)}
    if not fills:
        return None
    track = items[0] if isinstance(items[0], geom.Track) else None
    if track is not None and covered_by_own_copper(bg, net, track, fills):
        return "covered"
    nodes, find, at, tapped = _stub_graph(
        bg, net, fills, frozenset(id(x) for x in items))

    def roots(shape, layers) -> set:
        return {find(i) for i in at(shape, layers)}

    def taps(rs) -> list:
        return [part.intersection(fills[l]) for i, (l, part) in enumerate(nodes)
                if find(i) in rs and l in fills and part.intersects(fills[l])]
    if track is not None:
        ends = [roots(Point(c).buffer(track.width / 2.0 + 0.01),
                      (track.layer,))
                for c in (track.shape.coords[0], track.shape.coords[-1])]
        touched = roots(track.poly.buffer(0.01), (track.layer,))
        if ends[0] & ends[1]:
            # a loop inside one stub: it carries no more than the stub
            fed = touched
            if len(touched) != 1 or _places(taps(touched)) != 1:
                return None
        else:
            fed = touched - tapped
            if len(touched & tapped) != 1:
                return None              # not fed off the plane at one end
    else:
        own = [it.poly for it in items
               if any(l in fills and it.poly.intersects(fills[l])
                      for l in it.layers)]
        if not own:
            return None                  # the cluster does not reach a fill
        fed = set().union(*(roots(it.poly.buffer(0.01), it.layers)
                            for it in items))
        if _places(own + taps(fed & tapped)) != 1:
            return None                  # a parallel path through the plane
    return sorted({p.ref for p in bg.pads_of(net)
                   if any(find(i) in fed for i in at(p.poly, p.layers))})


CONNECTOR_REF = re.compile(r"(?:J|P|CN|USB|TB|BT)\d+")


def _is_connector(bg: geom.BoardGeom, ref: str, net: str) -> bool:
    """Whether `ref` is a connector on `net` for the purpose of "the rail's
    source when nothing else sources it" (#846). The pin type the symbol
    gives its pads on the net decides: power_out is a source, power_in a
    load (an output-only header on a rail fed off-board). A part whose pads
    there are passive or untyped falls back to its reference prefix."""
    types = _pin_types(bg, ref, net)
    if "power_out" in types:
        return True
    if types == {"power_in"}:
        return False
    return bool(CONNECTOR_REF.fullmatch(ref))


def _pin_types(bg: geom.BoardGeom, ref: str, net: str) -> set:
    return {p.pintype for p in bg.pads_of(ref=ref) if p.net == net} - {""}


def _only_power_in(bg: geom.BoardGeom, ref: str, net: str) -> bool:
    """A connector whose pads on the rail are all power_in takes the rail's
    current; it does not source it (#846)."""
    return CONNECTOR_REF.fullmatch(ref) is not None \
        and _pin_types(bg, ref, net) == {"power_in"}


def stub_feeds(bg: geom.BoardGeom, net: str, refs: list, sources) -> bool:
    """Whether a plane-fed stub feeding `refs` may carry the rail's budget:
    it holds the rail's source (a connector only when the rail has no other
    source), or half the rail's loads."""
    _every, pure, _stiff = sources
    own = {r for r in pure if not _is_connector(bg, r, net)}
    conn = {r for r in pure - own if not _only_power_in(bg, r, net)}
    srcs = own or conn
    if set(refs) & srcs:
        return True

    def is_load(ref):
        return ref not in srcs and not re.fullmatch(r"C\d+", ref) \
            and (ref in _DECLARED or load_bound(bg, ref) is None)
    rail = {p.ref for p in bg.pads_of(net=net)}
    n = sum(map(is_load, refs))
    return n > 0 and 2 * n >= sum(map(is_load, rail))


def _stub_error(v, t, items, amps, refs, net, dt_c, cu, need, per,
                via_amps, pulsed=False):
    """Turn advisory finding `v` into an error at its plane-fed stub's loads."""
    tail = (f"; plane-fed stub: {', '.join(refs)} draw at most {amps:.3f} A")
    if t is not None:
        req = required_width_mm(amps, dt_c, cu[t.layer])
        msg = (f"{net} track {t.width:.3f} mm wide on {t.layer}; IPC-2152 "
               f"needs {req:.3f} mm for {amps:.3f} A at dT={dt_c:.0f}C" + tail)
        v.update(required_mm=checklib.rnd(req))
    else:
        msg = (f"{net} layer transition at ({v['pos'][0]:.2f}, "
               f"{v['pos'][1]:.2f}) has {len(items)} via(s); {amps:.2f} A "
               f"needs {need} " + _per_via(per, via_amps, pulsed) + tail)
        v.update(required=need)
    v["msg"] = v["items"][0]["msg"] = msg
    v["severity"] = "error"
    v.pop("advisory", None)
    v.update(current_a=amps, leaf_loads=refs,
             refs=sorted(set(v.get("refs") or []) | set(refs)))


def _source_stub_error(v, t, items, refs, net, amps, dt_c, cu, per,
                       via_amps, pulsed=False):
    """A stub that holds the source the power entry names carries that
    source's output, the entry's current_a: the advisory screen becomes an
    error naming it (#845). Without a named source the output is not known
    and the screen stays advisory."""
    need = max(1, math.ceil(amps / per))
    if t is not None:
        if t.width + WIDTH_TOL_MM >= required_width_mm(amps, dt_c, cu[t.layer]):
            return
    elif len(items) >= need:
        return
    _stub_error(v, t, items, amps, refs, net, dt_c, cu, need, per, via_amps,
                pulsed)
    v["msg"] = v["items"][0]["msg"] = v["msg"].replace(
        "plane-fed stub:", "source stub:").replace("draw at most",
                                                   "output")
    v["source_stub"] = True


def _drill_mm(b) -> float:
    """The round drill whose wall is as long as this hole's: a slot
    (w x l) has two straight sides besides its round ends. 0 = no drill."""
    if not b.drill:
        return 0.0
    if not isinstance(b.drill, tuple):
        return b.drill
    w, l = sorted(b.drill)
    return w + 2.0 * (l - w) / math.pi if w > 0 else 0.0


def group_via_amps(group: list, declared: float, dt_c: float,
                   plating_mm: float | None) -> float:
    """Amps the vias of `group` may be counted for, on average: each one the
    declared figure, but no more than its own plated barrel carries. So
    `amps / this` exceeds their number just when they carry less than `amps`
    together, whatever mix of drills they are. The default
    (VIA_AMPS_DEFAULT) is never lowered, so only a raised `via_amps` is held
    to the barrel; a via with no drill on file gets the default.
    plating_mm None takes the declared figure as is."""
    if plating_mm is None or declared <= VIA_AMPS_DEFAULT or not group:
        return declared
    each = [min(declared, max(VIA_AMPS_DEFAULT, barrel_amps(
        _drill_mm(b), plating_mm, dt_c))) for b in group]
    if max(each) - min(each) < 1e-9:
        return each[0]                   # no rounding from the mean
    return math.fsum(each) / len(each)


def pulsed_via_amps(group: list, per: float, row: dict, dt_c: float,
                    plating_mm: float | None) -> float:
    """`per` (group_via_amps) for a cluster judged at `row`'s current. Its
    pulse is turned into a steady current by a track's section, and a barrel
    is much smaller, so the barrels' own pulse limit is applied here: the
    result is low enough that judged_amps / it reaches peak_a / that limit."""
    pulse = row.get("pulse")
    if not pulse or dt_c <= 0:
        return per
    peak = float(pulse["peak_a"])
    amps = judged_amps(row, dt_c)
    unit = pulse_section_mm2(1.0, float(pulse["width_s"]), dt_c)
    each = [math.pi * _drill_mm(b) * (plating_mm or PLATING_MM) / unit
            for b in group if _drill_mm(b) > 0]
    if not each:
        return per
    # the peak needs no more vias than it would as a steady current
    one = max(math.fsum(each) / len(each), per)
    return min(per, amps * one / peak)


def _per_via(per: float, declared: float, pulsed: bool = False) -> str:
    """The rule a via message cites, saying so when the barrel set it."""
    if pulsed:
        return (f"(>= 1 via per {per:.2f} A: these barrels' limit for one "
                f"pulse at its peak)")
    if per >= declared:
        return f"(>= 1 via per {declared} A)"
    return (f"(>= 1 via per {per:.2f} A, the average here: the declared "
            f"via_amps {declared:g} is more than these vias' drills support)")


def _entry_number(net: str, name: str, raw) -> float:
    """`raw`, the power entry's `name`, as a finite number of at least 0;
    anything else is refused by name."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise CheckError(f"power entry {net!r}: {name} "
                         f"must be a number of at least 0, not {raw!r}")
    return value


PULSE_KINDS = {"undersized_track", "pour_neckdown", "relief_on_power_pad",
               "insufficient_transition_vias", "etch_derated_track",
               "pour_neck_pad"}
PULSE_WHY = "pulsed current: the solve shares out a steady one"
SOLVED_NECK_DELTA = 0.25     # the solve's two grids may differ by this much
NECK_GRID_CELLS = 3.0        # a second try puts this many cells across the neck
NECK_GRID_CAP = 3_000_000    # ... unless the net would need more than this


def neck_cell_mm(bg: geom.BoardGeom, net: str, neck_mm: float):
    """The grid cell that shows a neck this wide, or None when the net's
    copper is too big to solve that finely."""
    cell = neck_mm / NECK_GRID_CELLS
    area = math.fsum(bg.net_area(net, layer) for layer in bg.copper_layers)
    if cell <= 0 or area / (cell * cell) > NECK_GRID_CAP:
        return None
    return cell


def _solve_necks(check_irdrop, bg: geom.BoardGeom, entry: dict):
    """(findings, facts, why the answer can't be trusted or None)."""
    try:
        got, solved = check_irdrop.check_net(bg, entry)
    except CheckError as e:
        return [], {}, str(e)
    bad = [v["msg"] for v in got if v["kind"] == "sink_disconnected"]
    if solved["richardson_delta"] > SOLVED_NECK_DELTA:
        bad += [v["msg"] for v in got if v["kind"] == "grid_unconverged"]
    return got, solved, bad[0] if bad else None


def solved_pour_necks(bg: geom.BoardGeom, entry: dict, budget: float,
                      neck_mm: float = 0.0):
    """The net's pour necks judged at the current that crosses them (#2087):
    (findings, facts). Only an entry that says who feeds and who draws the
    whole budget (source_ref, and sinks adding up to it) is solved, by
    check_irdrop. A grid sized for the net's tracks can be too coarse for the
    webs between a BGA's ball vias (#2106), so when its two grids disagree or
    lose a sink it is solved once more on one sized for `neck_mm`, the
    narrowest neck. findings is None, and facts says why, when that answer
    can't stand in for the full-budget test."""
    sinks = entry.get("sinks")
    if not entry.get("source_ref") or not sinks:
        return None, None
    if entry.get("pulse") or any(
            ov.get("pulse") for ov in entry.get("overrides") or []):
        return None, {"why_not": PULSE_WHY}
    import check_irdrop                 # numpy/scipy only when needed
    try:
        drawn = sum(max(0.0, float(s["current_a"])) for s in sinks)
    except (KeyError, TypeError, ValueError) as e:
        return None, {"why_not": f"sinks can't be read: {e!r}"}
    if drawn < budget * (1.0 - 1e-6):
        return None, {"why_not": f"sinks draw {drawn:g} A of the "
                                 f"{budget:g} A budget"}
    got, solved, bad = _solve_necks(check_irdrop, bg, entry)
    if bad and not entry.get("cell_mm"):
        cell = neck_cell_mm(bg, entry["net"], neck_mm)
        if cell is not None:
            got, solved, bad = _solve_necks(check_irdrop, bg,
                                            dict(entry, cell_mm=cell))
    if bad:
        return None, {"why_not": bad}
    out = []
    for v in got:
        if v["kind"] == "strip_over_current":
            out.append(violation(
                SCRIPT, v["severity"], v["pos"], v["layer"], entry["net"],
                [], v["msg"], SCRIPT, kind="pour_neckdown",
                neck_mm=v["width_mm"], current_a=v["current_a"],
                required_mm=checklib.rnd(required_width_mm(
                    v["current_a"], float(entry.get("dt_c", 10.0)),
                    bg.stackup.copper_thickness[v["layer"]])),
                rise_c=v["rise_c"], solved=True))
    return out, {"cell_mm": solved["grid"]["cell_mm"],
                 "strips_cool": solved["strips_cool"],
                 "strips": solved["strips"]}


def judge_necks_solved(bg: geom.BoardGeom, entry: dict, budget: float,
                       necks: list, solved: dict | None = None):
    """(findings, solved_necks facts) for a net's failing `necks`: the solve's
    findings in their place when it can judge them, else the necks as they
    are, each saying what the entry lacks when it names no source and sinks.
    `solved` is the facts of a solve the net already had. A solve judges the
    whole net, so its findings are out already and these necks just go."""
    found = []
    if solved is None:
        found, solved = solved_pour_necks(bg, entry, budget,
                                          min(v["neck_mm"] for v in necks))
    if solved is None:
        for v in necks:
            v["msg"] += (f"; if only part of the current crosses it, give the "
                         f"entry source_ref and sinks that add up to "
                         f"{budget:g} A to judge it at that part")
        return necks, None
    if "why_not" in solved:
        return necks, solved
    replaced = solved.get("replaced", []) + [
        {"layer": v["layer"], "pos": v["pos"], "neck_mm": v["neck_mm"]}
        for v in necks]
    return found, dict(solved, replaced=replaced)


def check_net(bg: geom.BoardGeom, entry: dict, cons: dict | None = None,
              plating_mm: float | None = None):
    _tick()
    net = entry.get("net")
    if not net:
        raise CheckError('power entry without "net"')
    if net not in bg.nets:
        raise CheckError(f"power net {net!r} not on board "
                         f"(nets: {sorted(n for n in bg.nets if n)})")
    if "current_a" not in entry:
        raise CheckError(f'power entry {net!r} without "current_a"')
    peak_a = _entry_number(net, "current_a", entry["current_a"])
    dt_c = _entry_number(net, "dt_c", entry.get("dt_c", 10.0))
    via_amps = _entry_number(net, "via_amps",
                             entry.get("via_amps", VIA_AMPS_DEFAULT))
    if via_amps <= 0:
        raise CheckError(f"power entry {net!r}: via_amps must be above 0, "
                         f"not {via_amps:g}")
    derived = bool(entry.get("derived", False))
    cu = bg.stackup.copper_thickness
    violations: list[dict] = []
    _DECLARED.clear()
    loads = entry.get("loads") or {}
    overrides = entry.get("overrides") or []
    if not isinstance(loads, dict) or not isinstance(overrides, list) \
            or not all(isinstance(ov, dict) for ov in overrides):
        raise CheckError(f"power entry {net!r}: loads must map a part to its "
                         f"current, and overrides must be a list of mappings")
    _DECLARED.update({str(r): _entry_number(net, f"loads.{r}", a)
                      for r, a in loads.items()})
    for i, ov in enumerate(overrides):
        _entry_number(net, f"overrides[{i}].current_a", ov.get("current_a"))
        check_pulse(net, f"overrides[{i}].pulse", ov)
    check_pulse(net, "pulse", entry)
    # what the copper is judged at: current_a, or a pulsed net's worse reading
    budget = judged_amps(entry, dt_c)
    _NET_UNDER_TEST[0] = net
    _SENSE_PADS.clear()
    _SENSE_PADS.update(tuple(str(k).rsplit(".", 1))
                       for k in (entry.get("sense_pads") or {})
                       if "." in str(k))

    # ---- plane-fed rail: the declared trunk must exist
    plane_fed = bool(entry.get("plane_fed", False))
    if plane_fed and not bg.layers_with_zone(net):
        pos = None
        for layer in bg.copper_layers:
            cop = bg.net_copper(net, layer)
            if not cop.is_empty:
                pos = cop.representative_point().coords[0]
                break
        violations.append(violation(
            SCRIPT, "error", pos, None, net, [],
            f"{net} is declared plane_fed but has no zone fill on any layer",
            SCRIPT, kind="plane_missing"))
        plane_fed = False       # rest of the check runs at full semantics

    leaf_branches: list[dict] = []           # dropped: bounded leaf loads
    unjudged: list[dict] = []                # dropped: unknown branch loads
    sources = entry_sources(bg, net, entry, plane_fed)

    # ---- track segments
    min_seen: dict[str, float] = {}
    undersized: list[tuple[dict, object]] = []   # (violation, Track)
    pour_taps: list = []                         # dropped: pour-shunted taps
    thin = []                                    # (Track, mid, ov, amps, req)
    for t in bg.tracks_of(net):
        mid = t.shape.interpolate(0.5, normalized=True).coords[0]
        ov = region_current(entry, mid)
        amps = budget if ov is None else ov
        req = required_width_mm(amps, dt_c, cu[t.layer])
        min_seen[t.layer] = min(min_seen.get(t.layer, 9e9), t.width)
        if t.width + WIDTH_TOL_MM < req:
            thin.append((t, mid, ov, amps, req))
    exits = pad_exit_necks(bg, net, [(x[0], x[4]) for x in thin]) \
        if thin else {}
    for t, mid, ov, amps, req in thin:
        if id(t) in exits:
            continue
        advisory = plane_fed and ov is None
        msg = (f"{net} track {t.width:.3f} mm wide on {t.layer}; IPC-2152 "
               f"needs {req:.3f} mm for {amps:.2f} A at dT={dt_c:.0f}C")
        extras = {}
        if advisory:
            msg += ("; advisory: plane-fed rail, full-budget worst-case "
                    "screen (per-segment current unattributed)")
            extras["advisory"] = True
        x0, y0 = t.shape.coords[0]
        x1, y1 = t.shape.coords[-1]
        v = violation(
            SCRIPT, "warning" if advisory else "error", mid, t.layer,
            net, [], msg, SCRIPT, kind="undersized_track",
            width_mm=checklib.rnd(t.width), required_mm=checklib.rnd(req),
            current_a=amps, segment={"start": [checklib.rnd(x0),
                                               checklib.rnd(y0)],
                                     "end": [checklib.rnd(x1),
                                             checklib.rnd(y1)]},
            **extras)
        violations.append(v)
        undersized.append((v, t))

    ripple_caps: list[dict] = []

    def judge_branch_track(v, t, far):
        """A thin track on branch `far`: past a capacitor branch, its ripple
        (module docstring); else what it carries is unknown."""
        nonlocal violations
        rip = cap_ripple(bg, net, far, cons)
        if rip and "amps" in rip:
            req = required_width_mm(rip["amps"], dt_c, cu[t.layer])
            if t.width + WIDTH_TOL_MM < req:
                msg = (f"{net} track {t.width:.3f} mm wide on {t.layer}; "
                       f"IPC-2152 needs {req:.3f} mm for {rip['amps']:.2f} A at "
                       f"dT={dt_c:.0f}C; {ripple_text(rip)}")
                v["msg"] = v["items"][0]["msg"] = msg
                v["severity"] = "error"
                v.pop("advisory", None)
                v.update(required_mm=checklib.rnd(req), current_a=rip["amps"],
                         refs=far, ripple=rip)
                return
            ripple_caps.append({"kind": "undersized_track", "layer": t.layer,
                                "pos": v["pos"], "refs": far,
                                "amps": checklib.rnd(rip["amps"]),
                                "terms": rip["terms"]})
        else:
            item = {"kind": "undersized_track", "layer": t.layer,
                    "pos": v["pos"], "refs": far}
            if rip:
                item["why"] = rip["why"]
            unjudged.append(item)
        violations = [x for x in violations if x is not v]
        undersized.remove((v, t))

    # ---- a capacitor branch's track that meets the budget but not its ripple
    rail = rail_ripple(bg, net, cons) if sources else 0.0
    if rail > budget:
        wide = [(t, required_width_mm(rail, dt_c, cu[t.layer]))
                for t in bg.tracks_of(net)
                if region_current(entry, t.shape.interpolate(
                    0.5, normalized=True).coords[0]) is None
                and t.width + WIDTH_TOL_MM >= required_width_mm(
                    budget, dt_c, cu[t.layer])]
        wide = [x for x in wide if x[0].width + WIDTH_TOL_MM < x[1]]
        exits = pad_exit_necks(bg, net, wide) if wide else {}
        for t, req in wide:
            sides = None if id(t) in exits else track_sides(bg, net, t)
            far = branch_refs(bg, net, sides, sources) if sides else None
            rip = cap_ripple(bg, net, far, cons) if far else None
            if not rip or "amps" not in rip:
                continue
            req = required_width_mm(rip["amps"], dt_c, cu[t.layer])
            if t.width + WIDTH_TOL_MM < req:
                x0, y0 = t.shape.coords[0]
                x1, y1 = t.shape.coords[-1]
                violations.append(violation(
                    SCRIPT, "error",
                    t.shape.interpolate(0.5, normalized=True).coords[0],
                    t.layer, net, far,
                    f"{net} track {t.width:.3f} mm wide on {t.layer}; IPC-2152 "
                    f"needs {req:.3f} mm for {rip['amps']:.2f} A at "
                    f"dT={dt_c:.0f}C; {ripple_text(rip)}", SCRIPT,
                    kind="undersized_track", width_mm=checklib.rnd(t.width),
                    required_mm=checklib.rnd(req), current_a=rip["amps"],
                    ripple=rip, bridge=True,
                    segment={"start": [checklib.rnd(x0), checklib.rnd(y0)],
                             "end": [checklib.rnd(x1), checklib.rnd(y1)]}))

    # ---- bridge labeling (LEARNINGS 2026-07-29: cut edge = sole path)
    if undersized:
        g = netconn.build(bg, net, include_zones=True)
        bridges = netconn.bridge_tracks(g)
        # g.tracks maps edge_id -> the SAME Track objects bg.tracks_of yields
        # (geom filters one cached list; netconn stores them unchanged), so
        # identity lookup is sound. Zero-length tracks are absent from the
        # graph: label those bridge=true (sole-path is the conservative call).
        edge_of = {id(trk): eid for eid, trk in g.tracks.items()}
        for v, t in undersized:
            eid = edge_of.get(id(t))
            v["bridge"] = True if eid is None else eid in bridges
        # taps inside their own pour or copper carry no load current of their own
        shunted = [(v, t) for v, t in undersized
                   if covered_by_own_copper(bg, net, t)
                   or not v["bridge"] and (pour_shunted(bg, net, t)
                                           or inside_pad_copper(bg, net, t))]
        if shunted:
            drop = {id(v) for v, _ in shunted}
            violations = [v for v in violations if id(v) not in drop]
            undersized = [(v, t) for v, t in undersized if id(v) not in drop]
            pour_taps = [v["pos"] for v, _ in shunted]
        # a bridge whose far side feeds only bounded loads: their sum
        block_cache: dict = {}
        for v, t in list(undersized):
            if v["bridge"]:
                sides = track_sides(bg, net, t)
                if sides is None and edge_of.get(id(t)) is not None:
                    # #1336: a short step its neighbours' caps reach across
                    sides = cluster_sides(bg, net, g, bridges, edge_of[id(t)])
            else:
                eid = edge_of.get(id(t))
                sides = None if eid is None else cluster_sides(
                    bg, net, g, bridges, eid)
            leaf = track_leaf_bound(bg, sides)
            if leaf is None and not v["bridge"] and id(t) in edge_of:
                leaf = behind_bridge(bg, net, g, bridges, edge_of[id(t)], t)
            if leaf is None and sides is None:
                # #1168: the end-cap split can't cut it; the block-cut tree can
                sides = block_sides(bg, net, t, sources, block_cache) or \
                    block_sides(bg, net, t, sources, block_cache, trim=True)
                leaf = track_leaf_bound(bg, sides)
            if leaf is None or leaf[0] >= v["current_a"]:
                mid = t.shape.interpolate(0.5, normalized=True).coords[0]
                far = branch_refs(bg, net, sides, sources) if (
                    sides and sources
                    and region_current(entry, mid) is None) else None
                if far:
                    judge_branch_track(v, t, far)
                continue
            amps, refs = leaf
            req = required_width_mm(amps, dt_c, cu[t.layer])
            if t.width + WIDTH_TOL_MM >= req:
                violations = [x for x in violations if x is not v]
                undersized.remove((v, t))
                leaf_branches.append({
                    "kind": "undersized_track", "layer": t.layer,
                    "pos": v["pos"], "current_a": checklib.rnd(amps),
                    "loads": refs})
                continue
            msg = (f"{net} track {t.width:.3f} mm wide on {t.layer}; "
                   f"IPC-2152 needs {req:.3f} mm for {amps:.3f} A at "
                   f"dT={dt_c:.0f}C; leaf branch: {', '.join(refs)} draw "
                   f"at most {amps:.3f} A")
            v["msg"] = v["items"][0]["msg"] = msg
            v.update(required_mm=checklib.rnd(req), current_a=amps,
                     leaf_loads=refs)

    # ---- #1169: a non-bridge track still at the budget shares it with the
    # loop it is in; the net's resistor grid bounds its share
    grid_bounded: list[dict] = []
    grid_fallback: list[dict] = []
    loops = [(v, t) for v, t in undersized
             if not v["bridge"] and not v.get("advisory")
             and v["current_a"] == budget and region_current(
                 entry, t.shape.interpolate(0.5, normalized=True).coords[0])
             is None]
    if loops:
        solved, why = ({}, PULSE_WHY) if entry.get("pulse") else grid_bound(
            bg, net, budget, [t for _, t in loops], sources)
        for v, t in loops:
            got = solved.get(id(t), why)
            if not isinstance(got, dict):
                grid_fallback.append({"layer": t.layer, "pos": v["pos"],
                                      "why": got or "not solved"})
                continue
            amps = got["current_a"]
            req = required_width_mm(amps, dt_c, cu[t.layer])
            item = dict(got, layer=t.layer, pos=v["pos"],
                        current_a=checklib.rnd(amps))
            if t.width + WIDTH_TOL_MM >= req:
                violations = [x for x in violations if x is not v]
                undersized.remove((v, t))
                grid_bounded.append(item)
                continue
            msg = (f"{net} track {t.width:.3f} mm wide on {t.layer}; "
                   f"IPC-2152 needs {req:.3f} mm for {amps:.3f} A at "
                   f"dT={dt_c:.0f}C; in a loop, the net's grid puts at most "
                   f"{got['solved_a']:.3f} A of the {budget:.2f} A budget "
                   f"through it (x{GRID_MARGIN} margin)")
            v["msg"] = v["items"][0]["msg"] = msg
            v.update(required_mm=checklib.rnd(req), current_a=amps,
                     solved_a=got["solved_a"], solver=got["solver"],
                     richardson_delta=got["richardson_delta"])

    # ---- pour neckdowns (always at the full budget; plane_fed keeps error)
    zone_layers = bg.layers_with_zone(net)

    def others_at(amps, layer):
        # the net's fills on every other layer, at their own requirement
        return {l: (bg.zone_fill(net, l), required_width_mm(amps, dt_c, cu[l]))
                for l in zone_layers if l != layer}

    necks_at = len(violations)
    clean: list = []                 # fills the via-to-via test passed
    # the pads the pour_neck_pad test takes as attachments
    carrying = {} if entry.get("inferred") else carrying_refs(bg, net, sources)
    for layer, fill in joined_fills(bg, net, carrying):
        amps = budget
        ov = None
        rip = None
        req = required_width_mm(budget, dt_c, cu[layer])
        neck = pour_neck(bg, net, layer, fill, req,
                         others_at(budget, layer))
        if neck is None:
            clean.append((layer, fill))
        if neck is not None:
            ov = region_current(entry, neck[1])
            if ov is not None:
                # failing neck sits in an override region: re-test the
                # fill at the override requirement; passing drops it
                amps = ov
                req = required_width_mm(ov, dt_c, cu[layer])
                neck = pour_neck(bg, net, layer, fill, req,
                                 others_at(ov, layer))
        leaf = neck_leaf_bound(bg, net, layer, fill, req,
                               others_at(amps, layer)) \
            if neck is not None else None
        if leaf is not None and leaf[0] < amps:
            # far side feeds only bounded loads: judge it at their sum
            at = neck[1]
            amps, refs = leaf
            req = required_width_mm(amps, dt_c, cu[layer])
            neck = pour_neck(bg, net, layer, fill, req,
                             others_at(amps, layer)) if amps > 0 else None
            if neck is None:
                leaf_branches.append({
                    "kind": "pour_neckdown", "layer": layer,
                    "pos": [checklib.rnd(at[0]), checklib.rnd(at[1])],
                    "current_a": checklib.rnd(amps), "loads": refs})
        else:
            leaf = None
            far = neck_branch(bg, net, layer, fill, req,
                              others_at(amps, layer), sources) if (
                neck is not None and ov is None and sources) else None
            rip = cap_ripple(bg, net, far, cons) if far else None
            pos_at = [checklib.rnd(neck[1][0]),
                      checklib.rnd(neck[1][1])] if far else None
            if rip and "amps" in rip:
                amps = rip["amps"]
                req = required_width_mm(amps, dt_c, cu[layer])
                neck = pour_neck(bg, net, layer, fill, req,
                                 others_at(amps, layer))
                if neck is None:
                    ripple_caps.append({
                        "kind": "pour_neckdown", "layer": layer,
                        "pos": pos_at, "refs": far,
                        "amps": checklib.rnd(amps), "terms": rip["terms"]})
            elif far:
                item = {"kind": "pour_neckdown", "layer": layer,
                        "pos": pos_at, "refs": far}
                if rip:
                    item["why"] = rip["why"]
                unjudged.append(item)
                neck = None
        if neck is not None:
            width, pos = neck
            msg = (f"{net} pour on {layer} necks to ~{width:.2f} mm "
                   f"between via attachments; IPC-2152 needs {req:.3f} mm "
                   f"for {amps:.2f} A at dT={dt_c:.0f}C")
            extras = {}
            if leaf is not None:
                msg += (f"; leaf branch: {', '.join(leaf[1])} draw at "
                        f"most {amps:.3f} A")
                extras["leaf_loads"] = leaf[1]
            elif rip and "amps" in rip:
                msg += f"; {ripple_text(rip)}"
                extras["ripple"] = rip
            if derived:
                # derived return entry: the budget itself is a heuristic
                # (max declared rail), so the neck is a labeled screen,
                # not an error - see module docstring (T6).
                msg += ("; advisory: derived return-net coverage "
                        "(no declared entry; budget = max declared rail)")
                extras["advisory"] = True
            split = neck_split(bg, net, layer, fill, req,
                               others_at(amps, layer))
            if split:
                extras["split"] = split
            violations.append(violation(
                SCRIPT, "warning" if derived else "error", pos, layer,
                net, [], msg, SCRIPT,
                kind="pour_neckdown", neck_mm=checklib.rnd(width),
                required_mm=checklib.rnd(req), current_a=amps, **extras))
    solved_necks = None
    if len(violations) > necks_at and not derived:
        violations[necks_at:], solved_necks = judge_necks_solved(
            bg, entry, budget, violations[necks_at:])

    # ---- transition via count (per-cluster override via centroid);
    # all-stitch clusters are judged per pour pair instead (docstring)
    vias = bg.vias_of(net)
    pieces = fill_pieces(bg, net) if vias else {}
    links = via_pieces(bg, net, pieces)
    stitch_ids = {id(v) for v, (s, _) in zip(vias, links) if s}
    clusters = cluster_vias(vias)
    judged = []                          # (vias / plated pads, stitch bundle?)
    pooled: set[int] = set()             # via indices left to the pair rule
    index = {id(v): i for i, v in enumerate(vias)}
    for group in clusters:
        if all(id(v) in stitch_ids for v in group):
            pooled |= {index[id(v)] for v in group}
        else:
            judged.append((group, False))
    if pooled:
        barrels = [(v, t) for v, (_, t) in zip(vias, links)] + \
            pth_pieces(bg, net, pieces)
        judged += [(g, True) for g in stitch_bundles(
            barrels, pooled, anchored_pieces(bg, net, pieces))]
    via_groups: dict[int, list] = {}     # advisory finding -> its vias
    low: set[int] = set()                # ... short at the declared figure too
    for group, bundle in judged:
        at = [getattr(b, "at", None) or b.center for b in group]
        cx = sum(x for x, _ in at) / len(at)
        cy = sum(y for _, y in at) / len(at)
        ov = region_current(entry, (cx, cy))
        amps = budget if ov is None else ov
        steady = group_via_amps(group, via_amps, dt_c, plating_mm)
        per = pulsed_via_amps(group, steady, entry if ov is None else
                              region_override(entry, (cx, cy)), dt_c,
                              plating_mm)
        need = max(1, math.ceil(amps / per - 1e-9))
        rip = far = None
        # on a plane-fed rail an override states what the region's trunk
        # carries, not each leaf tap into the plane: a cluster there gets
        # the rescues one outside gets, at the override current (docstring)
        rescue = ov is None or plane_fed
        over = rescue and len(group) * steady < rail
        leaf = cluster_leaf_bound(bg, net, group) \
            if len(group) < need else None
        if leaf is not None and over and sources \
                and len(group) >= math.ceil(amps / via_amps):
            # short only by its barrels: a capacitor branch with a ripple
            # figure is judged at that ripple, as at the declared via_amps,
            # not let off at the smaller load beyond it
            branch = cluster_branch(bg, net, group, sources)
            known = cap_ripple(bg, net, branch[0], cons) if branch else None
            if known and "amps" in known:
                leaf = None
        if leaf is not None and leaf[0] < amps:
            # every side but one feeds only bounded loads: their sum
            amps, per = leaf[0], steady
            need = max(1, math.ceil(amps / per))
            if len(group) >= need:
                leaf_branches.append({
                    "kind": "insufficient_transition_vias",
                    "pos": [checklib.rnd(cx), checklib.rnd(cy)],
                    "current_a": checklib.rnd(amps), "loads": leaf[1]})
        else:
            leaf = None
            branch = cluster_branch(bg, net, group, sources) if (
                (len(group) < need or over) and rescue and sources) else None
            if branch:
                far, copper = branch
                rip = cap_ripple(bg, net, far, cons)
                if len(group) >= need and not (rip and "amps" in rip):
                    continue                 # meets the budget, no figure
                # a thin track on that branch carries no more than it does; a
                # cluster short only by its barrels leaves the tracks alone
                declared = len(group) < max(1, math.ceil(amps / via_amps)) \
                    or (rip and "amps" in rip
                        and len(group) * via_amps < rail)
                for v, t in list(undersized) if declared else ():
                    mid = t.shape.interpolate(0.5, normalized=True).coords[0]
                    if region_current(entry, mid) is None and any(
                            l == t.layer and part.intersects(Point(mid))
                            for l, part in copper):
                        judge_branch_track(v, t, far)
                if rip and "amps" in rip:
                    amps, per = rip["amps"], steady
                    need = max(1, math.ceil(amps / per))
                    if len(group) >= need:
                        ripple_caps.append({
                            "kind": "insufficient_transition_vias",
                            "pos": [checklib.rnd(cx), checklib.rnd(cy)],
                            "refs": far, "amps": checklib.rnd(amps),
                            "vias": len(group), "terms": rip["terms"]})
                else:
                    item = {"kind": "insufficient_transition_vias",
                            "pos": [checklib.rnd(cx), checklib.rnd(cy)],
                            "refs": far}
                    if rip:
                        item["why"] = rip["why"]
                    # outside an override caps are judged as before; inside
                    # one only decoupling (check_decoupling's) is let off: a
                    # bulk cap with no ripple figure keeps the override error
                    if ov is None or rip and rip["why"] == DECOUPLING_WHY:
                        unjudged.append(item)
                        continue
                    far = None           # the override holds
        judged_ripple = rip is not None and "amps" in rip
        if len(group) < need:
            advisory = plane_fed and ov is None and not judged_ripple
            if bundle:
                msg = (f"{net} pour-to-pour transition near ({cx:.2f}, "
                       f"{cy:.2f}) has {len(group)} via(s) or plated "
                       f"hole(s) joining the same two pours; {amps:.2f} A "
                       f"needs {need} "
                       + _per_via(per, via_amps, per < steady))
            else:
                msg = (f"{net} layer transition at ({cx:.2f}, {cy:.2f}) has "
                       f"{len(group)} via(s); {amps:.2f} A needs {need} "
                       + _per_via(per, via_amps, per < steady))
            extras = {"stitch": True} if bundle else {}
            if leaf is not None:
                msg += (f"; leaf branch: {', '.join(leaf[1])} draw at most "
                        f"{amps:.3f} A")
                extras["leaf_loads"] = leaf[1]
            if judged_ripple:
                msg += f"; {ripple_text(rip)}"
                extras["ripple"] = rip
            if advisory:
                msg += ("; advisory: plane-fed rail, per-cluster current "
                        "unattributed (each via is a leaf tap off the plane)")
                extras["advisory"] = True
            violations.append(violation(
                SCRIPT, "warning" if advisory else "error", (cx, cy), None,
                net, far if judged_ripple else [], msg, SCRIPT,
                kind="insufficient_transition_vias",
                vias=len(group), required=need, **extras))
            if advisory or plane_fed and not judged_ripple:
                via_groups[id(violations[-1])] = group
                if len(group) < max(1, math.ceil(amps / via_amps)):
                    low.add(id(violations[-1]))

    # ---- plane-fed stubs: an advisory finding is judged at its stub's loads;
    # so is an error at an override current, which stays when it is a trunk
    if plane_fed and not derived and sources:
        tracks = {id(v): t for v, t in undersized}
        power: dict[str, list] = {}      # a net declared twice: all count
        for e in (cons or {}).get("power") or []:
            if isinstance(e, dict) and e.get("net") and e.get("net") != net:
                power.setdefault(e["net"], []).append(e)
        cands = []
        for v in [x for x in violations
                  if x.get("advisory") or id(x) in via_groups]:
            items = [tracks[id(v)]] if id(v) in tracks else via_groups.get(id(v))
            cands.append((v, items,
                          stub_refs(bg, net, items) if items else None))
        # via clusters whose stubs reach the same parts, one of them by a
        # single pad, share that pad's copper: its current splits over all.
        # Keying by refs alone is sound only because stub_refs returns a
        # list just for a cluster that hangs off the plane at one place
        # (its _places == 1 guard), so clusters with equal refs tap one
        # local stub; if that guard is loosened, key by position as well.
        # A cluster short only by its barrels (not in `low`) is judged, but
        # lends its vias to no other: the ceiling may add an error, never
        # take one away.
        pooled: dict[frozenset, list] = {}
        for v, items, refs in cands:
            if id(v) in low and isinstance(refs, list) and any(
                    len(bg.pads_of(net=net, ref=r)) == 1 for r in refs
                    if not re.fullmatch(r"C\d+", r)):
                pooled.setdefault(frozenset(refs), []).append(items)
        for v, items, refs in cands:
            if refs is None or refs != "covered" and stub_feeds(
                    bg, net, refs, sources):
                if refs is not None and entry.get("source") \
                        and v.get("advisory") \
                        and set(refs) & set(sources[1]):
                    steady = via_amps if id(v) in tracks else group_via_amps(
                        items, via_amps, dt_c, plating_mm)
                    per = steady if id(v) in tracks else pulsed_via_amps(
                        items, steady, entry, dt_c, plating_mm)
                    _source_stub_error(v, tracks.get(id(v)), items,
                                       sorted(set(refs) & set(sources[1])),
                                       net, budget, dt_c, cu, per, via_amps,
                                       per < steady)
                continue                 # a trunk: the full-budget screen
            t = tracks.get(id(v))
            if refs == "covered":
                pour_taps.append(v["pos"])
            elif refs and all(re.fullmatch(r"C\d+", r) for r in refs) \
                    and t is not None:
                v.pop("advisory", None)
                judge_branch_track(v, t, refs)
                continue
            elif refs and _stub_loads(bg, net, [
                    r for r in refs if not re.fullmatch(r"C\d+", r)],
                    power) is None:
                if t is not None:
                    judge_branch_track(v, t, refs)
                    continue
                crip = cap_ripple(bg, net, refs, cons) \
                    if not v.get("advisory") else None
                if not v.get("advisory") and not (
                        crip and crip.get("why") == DECOUPLING_WHY):
                    continue             # unbounded or bulk: override holds
                unjudged.append({"kind": v["kind"], "pos": v["pos"],
                                 "refs": refs})
                if crip:                 # decoupling: check_decoupling's
                    unjudged[-1]["why"] = crip["why"]
            elif not refs and not v.get("advisory"):
                continue                 # loads unknown: the override holds
            else:
                dc = [r for r in refs if not re.fullmatch(r"C\d+", r)]
                # inside an override a bulk cap beside a bounded part is
                # not dropped: its ripple joins the bound, and with no
                # figure for it the override error holds
                crip = cap_ripple(bg, net, [
                    r for r in refs if re.fullmatch(r"C\d+", r)], cons) \
                    if len(dc) < len(refs) and not v.get("advisory") else None
                if crip and "amps" not in crip \
                        and crip["why"] != DECOUPLING_WHY:
                    continue
                kcl: list = []
                amps = _stub_loads(bg, net, dc, power, kcl) or 0.0
                if crip and "amps" in crip:
                    amps += crip["amps"]
                shared, per = items, via_amps
                if t is None:
                    shared = items + [
                        x for g in pooled.get(frozenset(refs), [])
                        if g is not items for x in g]
                    per = group_via_amps(shared, via_amps, dt_c, plating_mm)
                need = max(1, math.ceil(amps / per))
                short = t.width + WIDTH_TOL_MM < required_width_mm(
                    amps, dt_c, cu[t.layer]) if t is not None \
                    else len(shared) < need
                if short:
                    _stub_error(v, t, items, amps, dc, net, dt_c, cu, need,
                                per, via_amps)
                    if kcl:
                        v["kcl_from"] = kcl
                    continue
                leaf_branches.append({"kind": v["kind"], "pos": v["pos"],
                                      "current_a": checklib.rnd(amps),
                                      "loads": dc, "stub": True})
                if t is None and len(shared) > len(items):
                    leaf_branches[-1]["pooled_vias"] = len(shared)
                if kcl:
                    leaf_branches[-1]["kcl_from"] = kcl
            violations = [x for x in violations if x is not v]
            if t is not None:
                undersized.remove((v, t))

    if not entry.get("inferred"):
        # relief spokes, etch tolerance, pad-attached necks, stale
        # overrides, the off-board entry wire (#1586)
        if budget >= RELIEF_MIN_A:
            violations += relief_on_power_pads(bg, net, entry, budget, dt_c,
                                               carrying)
        if not derived:
            violations += etch_derated_tracks(
                bg, net, entry, budget, dt_c, {id(x[0]) for x in thin},
                plane_fed)
        necks = pour_pad_necks(bg, net, entry, budget, dt_c, clean,
                               others_at, carrying)
        if necks and not derived:
            necks, solved_necks = judge_necks_solved(
                bg, entry, budget, necks, solved_necks)
        violations += necks
        violations += stale_overrides(bg, net, entry)
        if not derived:
            violations += entry_wire_undersized(bg, net, entry, budget)

    pulse_notes(violations, entry, dt_c)
    facts = {"net": net, "current_a": peak_a, "dt_c": dt_c,
             "required_mm_by_layer": {
                 l: checklib.rnd(required_width_mm(budget, dt_c, cu[l]))
                 for l in bg.copper_layers},
             "min_track_mm_by_layer": {l: checklib.rnd(w)
                                       for l, w in min_seen.items()},
             "via_clusters": len(clusters)}
    if entry.get("pulse"):
        facts["pulse"] = pulse_facts(entry["pulse"], dt_c)
    if solved_necks:
        facts["solved_necks"] = solved_necks
    if stitch_ids:
        facts["stitch_vias"] = len(stitch_ids)
        facts["stitch_bundles"] = sum(1 for _, b in judged if b)
    if undersized or pour_taps:
        facts["bridge_labeled"] = True
    if pour_taps:
        facts["pour_taps"] = pour_taps
    if leaf_branches:
        facts["leaf_branches"] = leaf_branches
    if grid_bounded:
        facts["grid_bounded"] = grid_bounded
    if grid_fallback:
        facts["grid_fallback"] = grid_fallback
    if unjudged:
        facts["unjudged"] = unjudged
    if ripple_caps:
        facts["ripple_caps"] = ripple_caps
    declared = _bus_terms(net, (cons or {}).get("blocks") or [])
    if not isinstance(declared, str) and any(t.get("declared") for t in declared):
        facts["declared_bus"] = [t for t in declared if t.get("declared")]
    if exits:
        seen = []
        for info in exits.values():
            if info not in seen:
                seen.append(info)
        facts["pad_exit_necks"] = seen
    if entry.get("plane_fed"):
        facts["plane_fed"] = True
        facts["advisory_violations"] = sum(
            1 for v in violations if v.get("advisory"))
    if derived:
        facts["derived"] = True
        for v in violations:
            v["derived"] = True
    elif (not entry.get("plane_fed") and clusters
            and bg.layers_with_zone(net)):
        # sidecar-adoption lint (T6, facts only): a rail with a zone fill
        # whose via clusters are almost all single-via is the plane-fed
        # shape - the entry probably wants "plane_fed": true (the carrier
        # +3V3 gap: T2 built the key, no sidecar ever adopted it).
        single = sum(1 for g in clusters if len(g) == 1)
        if single >= PLANE_HINT_SINGLE_VIA_FRAC * len(clusters):
            facts["plane_fed_candidate"] = True
            # say it where the agent reads: on each via error (#1574)
            hint = (f"; {net} looks plane-fed ({single} of {len(clusters)} "
                    f"via clusters are single vias into a pour): if each is "
                    f"a leaf tap, declare \"plane_fed\": true for {net} in "
                    f"constraints")
            for v in violations:
                if v.get("kind") == "insufficient_transition_vias" \
                        and v.get("severity") == "error":
                    v["msg"] += hint
                    for it in v.get("items") or []:
                        it["msg"] = v["msg"]
                    v["plane_fed_candidate"] = True
    size_vs, size = switch_node_size(bg, entry)
    violations.extend(size_vs)
    if size:
        facts["node_copper"] = size
    return violations, facts


def pulse_facts(pulse: dict, dt_c: float) -> dict:
    """Both readings of a pulse as steady amps, and the one that governs."""
    return {**{k: pulse[k] for k in ("peak_a", "width_s", "rms_a", "source")},
            "pulse_as_steady_a": checklib.rnd(pulse_steady_amps(pulse, dt_c)),
            "judged_a": checklib.rnd(judged_amps({"pulse": pulse}, dt_c)),
            "reading": pulse_reading(pulse, dt_c)}


def pulse_notes(violations: list[dict], entry: dict, dt_c: float) -> None:
    """Say on each finding judged at a pulsed current which of the two
    readings it failed. One judged at a load's or a ripple's own current
    (its message says so) is left alone."""
    for v in violations:
        if "leaf_loads" in v and not v.get("source_stub") \
                or "ripple" in v or not v.get("pos"):
            continue
        row = region_override(entry, v["pos"]) or entry
        pulse = row.get("pulse")
        if not pulse or v.get("kind") not in PULSE_KINDS:
            continue
        got = pulse_facts(pulse, dt_c)
        peak, wide = float(pulse["peak_a"]), float(pulse["width_s"])
        if v.get("current_a", got["judged_a"]) < got["judged_a"] - 1e-3:
            continue                     # a stub, at its own loads
        reading = "pulse" if "for one pulse at its peak" in v["msg"] \
            else got["reading"]
        v["msg"] += (
            f"; pulsed current: fails on the {reading} reading "
            f"({peak:g} A for {wide:g} s counts as "
            f"{got['pulse_as_steady_a']:.2f} A steady, rms "
            f"{float(pulse['rms_a']):g} A)")
        v["pulse_reading"] = reading
        for item in v.get("items") or []:
            item["msg"] = v["msg"]


def switch_node_size(bg: geom.BoardGeom, entry: dict):
    """(violations, facts) for a power entry that limits its net's copper
    (max_length_mm, max_area_mm2): a switch node's copper radiates, so it is
    short and small whatever its current needs. ([], None) with no limit."""
    net = entry["net"]
    limits = {k: float(entry[k]) for k in ("max_length_mm", "max_area_mm2")
              if entry.get(k) is not None}
    if not limits:
        return [], None
    copper = {l: c for l in bg.copper_layers
              if not (c := bg.net_copper(net, l)).is_empty}
    if not copper:
        return [], None
    x0, y0, x1, y1 = unary_union(list(copper.values())).bounds
    size = {"max_length_mm": max(x1 - x0, y1 - y0),
            "max_area_mm2": sum(c.area for c in copper.values())}
    facts = {"length_mm": checklib.rnd(size["max_length_mm"]),
             "area_mm2": checklib.rnd(size["max_area_mm2"])}
    over = [f"{size[k]:.1f} {k.rsplit('_', 1)[1]} {what} (limit {lim:g})"
            for k, what, lim in (("max_length_mm", "long", limits.get("max_length_mm")),
                                 ("max_area_mm2", "of copper", limits.get("max_area_mm2")))
            if lim is not None and size[k] > lim]
    if not over:
        return [], facts
    layer = max(copper, key=lambda l: copper[l].area)
    return [violation(
        SCRIPT, "warning", ((x0 + x1) / 2, (y0 + y1) / 2), layer, net, [],
        f"{net} node copper is {' and '.join(over)}", SCRIPT,
        kind="switch_node_size", **facts,
        **{f"limit_{k[4:]}": v for k, v in limits.items()})], facts


def derived_return_entry(entries: list[dict], bg: geom.BoardGeom) -> dict | None:
    """Synthesize the return-net entry (module docstring, T6), or None.

    Only when: a declared rail reaches RETURN_SYNTH_MIN_A, the return net
    (per-entry "return_net", default "GND") is on the board with a zone fill,
    and it is not already a declared power entry."""
    real = [e for e in entries if e.get("net") and "current_a" in e]
    if not real:
        return None
    if max(float(e["current_a"]) for e in real) < RETURN_SYNTH_MIN_A:
        return None
    for e in real:
        check_pulse(e["net"], "pulse", e)
    # the rail that heats the return most: a pulsed one by its judged current
    mx = max(real, key=lambda e: judged_amps(e, float(e.get("dt_c", 10.0))))
    ret = mx.get("return_net") or next(
        (e["return_net"] for e in real if e.get("return_net")), "GND")
    if ret in {e["net"] for e in real}:
        return None                      # already declared - owner's numbers win
    if ret not in bg.nets or not bg.layers_with_zone(ret):
        return None                      # routed-only return: not judgeable here
    return {"net": ret, "current_a": float(mx["current_a"]),
            "dt_c": float(mx.get("dt_c", 10.0)),
            "via_amps": float(mx.get("via_amps", VIA_AMPS_DEFAULT)),
            **({"pulse": mx["pulse"]} if mx.get("pulse") else {}),
            "plane_fed": True, "derived": True}


def switch_rows(path: Path = SWITCH_NODES_YAML) -> list[dict]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["regulators"]
    return [dict(r, rx=re.compile(r["match"], re.I),
                 pins={p.upper() for p in r["pins"]}) for r in rows]


_MARKUP = re.compile(r"[~_^]\{([^{}]*)\}")


def unmarked(name: str) -> str:
    """A KiCad pin name with its text markup dropped, innermost first:
    overbar '~{SW}' -> 'SW', subscript 'V_{OUT}' -> 'VOUT', superscript
    'V^{IN}' -> 'VIN' (#1460)."""
    while (out := _MARKUP.sub(r"\1", name)) != name:
        name = out
    return name


def pin_name(pad: geom.Pad) -> str:
    """'OUT_2' on pad 2 -> 'OUT'; '~{SW}' -> 'SW'; 'V_{OUT}_5' -> 'VOUT'."""
    name = pad.pinfunction.strip()
    if name.endswith(f"_{pad.number}"):
        name = name[: -len(pad.number) - 1]
    return unmarked(name).upper()


def switch_row(fp: dict, rows: list[dict]) -> dict | None:
    """The switch_nodes.yaml row a footprint matches on Value / MPN."""
    texts = [fp.get("value") or ""] + [fp["props"].get(k, "")
                                       for k in MPN_PROPS]
    return next((r for r in rows
                 if any(t and r["rx"].search(t.strip()) for t in texts)), None)


def is_switch_pin(pad: geom.Pad, bg: geom.BoardGeom, rows: list[dict]) -> bool:
    """A rated part's switch pin (its row's pins), or any SW/LX/PH pin."""
    name = pin_name(pad)
    row = switch_row(bg.footprints.get(pad.ref) or {"props": {}}, rows)
    return name in SWITCH_PIN_NAMES or bool(row and name in row["pins"])


def inferred_switch_entries(entries: list[dict], bg: geom.BoardGeom,
                            rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(entries, unrated): one entry per switch net no power entry names, at
    the matched regulator's rated current (module docstring)."""
    named = {e.get("net") for e in entries}
    found: dict[str, dict] = {}
    unrated: list[dict] = []
    for ref, fp in sorted(bg.footprints.items()):
        row = switch_row(fp, rows)
        for pad in bg.pads_of(ref=ref):
            name = pin_name(pad)
            net = pad.net
            if not net or net.startswith("unconnected-") or net in named:
                continue
            if row is None:
                if name in SWITCH_PIN_NAMES:
                    unrated.append({"ref": ref, "value": fp.get("value"),
                                    "pin": name, "net": net})
                continue
            if name not in row["pins"]:
                continue
            cur = found.get(net)
            if cur is None or row["current_a"] > cur["current_a"]:
                found[net] = {"net": net, "current_a": float(row["current_a"]),
                              "dt_c": INFERRED_DT_C, "inferred": True, "from_part": ref,
                              "part": fp.get("value")}
    uniq = {(u["ref"], u["net"]): u for u in unrated}
    return list(found.values()), list(uniq.values())


# Two-ended parts a supply runs through: fuse, bead, inductor, switch, jumper.
SERIES_KINDS = ("F", "FB", "FL", "L", "SW", "S", "JP", "SJ")
# /power/LX_B1, SW_3V3: a switch node when an inductor sits on it.
SWITCH_WORD = re.compile(r"(?:^|_)(?:SW|LX|PH)\d*(?:_|$)", re.I)
POWER_PINTYPES = ("power_in", "power_out")


def supply_pours_no_current(bg: geom.BoardGeom, entries: list[dict],
                            cons: dict, stated: set) -> list[dict]:
    """Filled pours of supply nets that nothing in the constraints gives a
    current for (module docstring). `stated`: the nets this run judged or
    was given a current for."""
    import check_mate_pins               # these three read this module or
    import check_power_path              # load tables only this list needs
    import check_ratings

    volts = _declared_volts(cons)
    kind = check_power_path._kind

    def leaf(net):
        return net.rsplit("/", 1)[-1]

    def is_return(net):
        return _is_return(net, volts) or (
            net not in volts and bool(RETURN_NET.fullmatch(leaf(net))))

    def is_shunt(ref):
        # "1mR 2512": the size follows the value, and R is the unit
        text = str((bg.footprints.get(ref) or {}).get("value") or "").split()
        ohms = (engcalc.parse_value(re.sub(r"(?<=m)R$", "", text[0]))
                if text else None)
        return (kind(ref) == "R" and ohms is not None
                and ohms <= check_power_path.SHUNT_OHMS)

    nets_of: dict[str, set] = {}
    refs_of: dict[str, set] = {}
    for p in bg.pads_of():
        if p.net and p.ref and not p.net.startswith("unconnected-"):
            nets_of.setdefault(p.ref, set()).add(p.net)
            refs_of.setdefault(p.net, set()).add(p.ref)

    def pulled_down(net):
        """A transistor joins it to the return, straight or by a shunt."""
        low = {n for ref in refs_of.get(net, ()) if kind(ref) == "Q"
               for n in nets_of[ref] if n != net}
        return any(is_return(n) or any(
            is_shunt(r) and any(is_return(m) for m in nets_of[r])
            for r in refs_of[n]) for n in low)

    rows = switch_rows()
    switch = switch_nets(bg, entries, rows) | {
        n for n in refs_of if SWITCH_WORD.search(leaf(n))
        and any(INDUCTOR_REF.fullmatch(r) for r in refs_of[n])}

    def left_out(net):
        return net in switch or is_return(net) or pulled_down(net)

    def named(net):
        words = set(check_ratings.base_net(net).split("_"))
        return not words & (check_ratings.SIGNAL_WORDS | {"VREF"}) and (
            check_mate_pins.is_rail(net)
            or bool(check_ratings.volts_from_name(net)))

    def power_pin(net):
        return next((f"{p.ref} {pin_name(p) or p.number}"
                     for p in bg.pads_of(net=net)
                     if kind(p.ref) in check_power_path.IC_KINDS
                     and p.pintype in POWER_PINTYPES
                     and not RETURN_NET.fullmatch(pin_name(p))), None)

    why: dict[str, str] = {}
    for net in sorted(refs_of):
        if left_out(net):
            continue
        pin = None if net in stated or named(net) else power_pin(net)
        if net in stated:
            why[net] = "stated"
        elif named(net):
            why[net] = "its name"
        elif pin:
            why[net] = f"power pin {pin}"
    todo = list(why)
    for net in todo:                     # grows as series parts are crossed
        for ref in sorted(refs_of[net]):
            k = kind(ref)
            text = " ".join(str((bg.footprints.get(ref) or {}).get(f) or "")
                            for f in ("value", "lib"))
            diode = (k == "D" and len(nets_of[ref]) == 2
                     and "LED" not in text.upper())
            if not (k in SERIES_KINDS or diode or is_shunt(ref)):
                continue
            for far in sorted(nets_of[ref] - set(why)):
                if not left_out(far):
                    why[far] = f"{ref} joins it to {net}"
                    todo.append(far)
    out = []
    for net in sorted(set(why) - stated):
        area = sum(z.fill_area(layer) for z in bg.zones_of(net=net)
                   if not z.teardrop for layer in z.fills)
        if area > 0:
            out.append({"net": net, "area_mm2": checklib.rnd(area, 1),
                        "supply_by": why[net]})
    return out


SCREEN_WIDTH_MM = 0.25         # default signal width: the no-load screen's ceiling
SCREEN_MIN_RATED_A = 1.0       # ... on a regulator rated at least this
SCREEN_KINDS = ("undersized_track", "insufficient_transition_vias")


def declared_switch_load(bg: geom.BoardGeom, entry: dict,
                         cons: dict) -> dict | None:
    """The smallest load this board states for an inferred switch node's
    output, capped at the part's rating: the power entry of the rail on the
    far pad of an inductor that sits on the node, and the iout_a of a block
    whose name carries the regulator's ref. None when nothing is stated."""
    net, ref = entry["net"], entry["from_part"]
    power = {e.get("net"): e for e in cons.get("power", []) if e.get("net")}
    found: list[tuple[float, float, str, dict | None]] = []
    inductors = sorted({p.ref for p in bg.pads_of(net=net)
                        if re.match(r"L\d", p.ref or "")})
    for lref in inductors:
        for pad in bg.pads_of(ref=lref):
            out = pad.net
            if out and out != net and out in power and "current_a" in power[out]:
                e = power[out]
                found.append((float(e["current_a"]), float(e.get("dt_c", 10.0)),
                              f"{out} power entry ({lref} output)",
                              e.get("pulse")))
    for b in cons.get("blocks", []) or []:
        if not isinstance(b, dict):
            continue
        op = b.get("operating_point") or {}
        iout = op.get("iout_a")
        if iout is not None and re.search(rf"(?<![A-Za-z0-9]){re.escape(ref)}"
                                          rf"(?![0-9])", str(b.get("name", ""))):
            found.append((float(iout), 10.0,
                          f"block {b.get('block') or b.get('name')!r} iout_a",
                          None))
    if not found:
        return None
    amps, dt_c, src, pulse = min(found, key=lambda f: f[0])
    rated = float(entry["current_a"])
    if amps > rated:
        amps, src, pulse = rated, f"{src}, capped at the part's rating", None
    return {"current_a": amps, "dt_c": dt_c, "source": src,
            **({"pulse": pulse} if pulse else {})}


def judge_switch_node(bg: geom.BoardGeom, entry: dict, cons: dict):
    """(violations, facts, no_load) for one inferred switch node (module
    docstring). A stated load judges it at that load; with none, a node at
    signal width on a part rated >= SCREEN_MIN_RATED_A is screened at the
    rating, and anything else that fails at the rating is not judged."""
    ref, part, net = entry["from_part"], entry["part"], entry["net"]
    rated = entry["current_a"]
    load = declared_switch_load(bg, entry, cons)
    tag = f"{net} is {ref} ({part})'s switch node"
    if load is not None:
        e = dict(entry, current_a=load["current_a"], dt_c=load["dt_c"],
                 **({"pulse": load["pulse"]} if "pulse" in load else {}))
        vs, facts = check_net(bg, e, cons)
        for v in vs:
            v["severity"] = "warning"
            v["msg"] = v["items"][0]["msg"] = (
                f"{v['msg']}; inferred: {tag}, judged at the declared load "
                f"{load['current_a']:g} A from {load['source']} - name the "
                f"net in constraints.json power to set its own current")
            v.update(inferred=True, from_part=ref, load_source=load["source"])
            if ref not in v["refs"]:
                v["refs"] = sorted(v["refs"] + [ref])
        return vs, dict(facts, inferred=True, from_part=ref,
                        load_source=load["source"]), None
    vs, facts = check_net(bg, entry, cons)
    facts = dict(facts, inferred=True, from_part=ref,
                 load_source="part rating")
    if not vs:
        return [], facts, None
    widths = [t.width for t in bg.tracks_of(net)]
    narrow = min(widths) if widths else None
    screen = (rated >= SCREEN_MIN_RATED_A and narrow is not None
              and narrow <= SCREEN_WIDTH_MM + 1e-6)
    kept = [v for v in vs if screen and v["kind"] in SCREEN_KINDS]
    for v in kept:
        v["severity"] = "warning"
        v["msg"] = v["items"][0]["msg"] = (
            f"{v['msg']}; inferred: {tag}; no declared load; judged at the "
            f"part's rated current {rated:g} A, screened at dT="
            f"{INFERRED_DT_C:.0f}C - name the net in constraints.json power "
            f"with this board's current")
        v.update(inferred=True, from_part=ref, load_source="part rating")
        if ref not in v["refs"]:
            v["refs"] = sorted(v["refs"] + [ref])
    rest = [v for v in vs if v not in kept]
    nl = None
    if rest:
        kinds = sorted({v["kind"] for v in rest})
        nl = {"net": net, "from_part": ref, "part": part, "rated_a": rated,
              "kinds": kinds, "narrowest_mm": checklib.rnd(narrow)
              if narrow is not None else None,
              "why": (f"fails at the part's rated {rated:g} A "
                      f"({', '.join(kinds)}) but the board states no load "
                      f"for it; name the net in constraints.json power")}
        facts["not_judged"] = "no_declared_load"
    return kept, facts, nl


# ---- relief, etch, pour pads, stale overrides, entry wire, switch-node
# layout, regulator ground (#1586; module docstring) ------------------------

ETCH_TOLERANCE_MM = 0.05     # fab etch-back on 1 oz outer copper (#1586)
_ETCH = [ETCH_TOLERANCE_MM]  # set from --etch-tolerance by run()
RELIEF_MIN_A = RETURN_SYNTH_MIN_A  # judge a pad's thermal spokes at/above
RELIEF_GAP_DEFAULT_MM = 0.5  # KiCad's default zone thermal gap
SPOKE_MIN_MM = 0.01          # a narrower "spoke" is a fill sliver
SPUR_MIN_MM = 0.5            # longest switch-node test-point spur let pass
SW_KEEPOUT_MM = 2.0          # switch-node copper to feedback / gate drive
SW_PART_MARGIN_MM = 1.0      # around a part with pads on both: its own pins
VICTIM_MAX_PADS = 5          # a divider tap or gate net, not a rail
WIRE_HOLE_MM = 0.15          # IPC-2222 level C hole over the wire
WIRE_AMPACITY_YAML = SWITCH_NODES_YAML.with_name("wire_ampacity.yaml")
FB_PIN = re.compile(r"V?FB\d*|FBK|ADJ|VSENSE")
FB_NET = re.compile(r"(?:^|[/_])V?FB\d*$", re.I)
GATE_LOW_PIN = re.compile(r"(?:LG|LO|DRVL|GL|BG|LGATE|LDRV)\d*")
OUT_PIN = re.compile(r"V?OUT\d*|VO")
TP_REF = re.compile(r"TP\d+")
TP_LIB = re.compile(r"TestPoint", re.I)
WIRE_LIB = re.compile(r"SolderWire|TestPoint|Wire", re.I)
ONBOARD_SOURCE_REF = re.compile(r"[LQDT]\d+")
INDUCTOR_REF = re.compile(r"L\d+")


def _lib(bg: geom.BoardGeom, ref: str) -> str:
    return str((bg.footprints.get(ref) or {}).get("lib") or "")


def _pt(p) -> list:
    return [checklib.rnd(p[0]), checklib.rnd(p[1])]


def carrying_refs(bg: geom.BoardGeom, net: str, sources) -> dict:
    """{ref: amps or None} of the parts whose pads on `net` carry its
    current: the non-IC power parts (inductor, transistor, fuse, connector,
    shunt), a part with an output or switch pin on it, the sources and the
    declared loads (with their `loads` current). A capacitor's pad carries
    ripple (cap_ripple) and a logic IC's single supply pad little, so
    neither is one."""
    import check_power_path              # it imports this module
    out = {r: None for r in check_power_path.power_parts(bg, net)
           if check_power_path._kind(r) not in check_power_path.IC_KINDS}
    for p in bg.pads_of(net=net):
        if SOURCE_PIN.fullmatch(pin_name(p) or ""):
            out.setdefault(p.ref, None)
    for r in (sources[1] if sources else ()):
        out.setdefault(r, None)
    out.update(_DECLARED)
    return {r: a for r, a in out.items() if r and not re.match(r"C\d", r)}


def _pad_connect(pad: geom.Pad, zone) -> int:
    """How `zone` joins `pad`: the pad's own setting, else the zone's; a
    THT-only thermal is solid on an SMD pad."""
    mode = pad.zone_connect if pad.zone_connect >= 0 else zone.connect
    if mode == geom.ZONE_CONNECT_THT_THERMAL:
        mode = (geom.ZONE_CONNECT_THERMAL if pad.drill is not None
                else geom.ZONE_CONNECT_SOLID)
    return mode


def relief_on_power_pads(bg: geom.BoardGeom, net: str, entry: dict,
                         budget: float, dt_c: float, carrying: dict) -> list:
    """A current-carrying part whose pads on the net reach its pour only
    through thermal-relief spokes, at RELIEF_MIN_A or more: the spokes'
    copper (their measured width across the relief gap, summed over its
    pads and layers) against the IPC-2152 width at that current (#1586)."""
    cu = bg.stackup.copper_thickness
    fills = [(z, l, z.fill_on(l)) for z in bg.zones_of(net) for l in z.fills
             if not z.fill_on(l).is_empty]
    if not fills:
        return []
    tracks = bg.tracks_of(net)
    vias = bg.vias_of(net)
    out = []
    for ref, declared in sorted(carrying.items()):
        _tick()
        spokes, solid, pads = [], False, []
        for pad in bg.pads_of(net, ref=ref):
            for z, layer, fill in fills:
                if not pad.on(layer):
                    continue
                if any(t.layer == layer
                       and t.poly.distance(pad.poly) <= TOUCH_MM
                       for t in tracks) or any(
                        v.spans(layer) and v.poly.intersects(pad.poly)
                        for v in vias):
                    solid = True         # joined by a track or via too
                    break
                mode = _pad_connect(pad, z)
                if mode == geom.ZONE_CONNECT_NONE:
                    continue
                gap = pad.thermal_gap or z.thermal_gap or RELIEF_GAP_DEFAULT_MM
                ring = pad.poly.buffer(0.95 * gap).difference(pad.poly)
                if fill.distance(pad.poly) > gap + TOUCH_MM:
                    continue             # this fill doesn't reach the pad
                if mode == geom.ZONE_CONNECT_SOLID:
                    solid = True
                    break
                w = fill.intersection(ring).area / (0.95 * gap)
                if w >= SPOKE_MIN_MM:
                    spokes.append((layer, w, pad))
            if solid:
                break
        if solid or not spokes:
            continue
        p0 = spokes[0][2]
        amps = declared if declared is not None else (
            region_current(entry, p0.copper_center) or budget)
        if amps < RELIEF_MIN_A:
            continue
        l0 = spokes[0][0]
        have = sum(w * cu[l] for l, w, _ in spokes) / cu[l0]
        req = required_width_mm(amps, dt_c, cu[l0])
        if have + WIDTH_TOL_MM >= req:
            continue
        names = sorted({f"{ref}.{p.number}" for _, _, p in spokes})
        out.append(violation(
            SCRIPT, "warning", p0.copper_center, l0, net, [ref],
            f"{net}: {', '.join(names)} reach the pour only through thermal-"
            f"relief spokes, ~{have:.2f} mm of spoke in all ({l0} "
            f"equivalent); IPC-2152 needs {req:.3f} mm for {amps:.2f} A at "
            f"dT={dt_c:.0f}C - connect the pad solid or widen and add "
            f"spokes", SCRIPT, kind="relief_on_power_pad",
            spoke_mm=checklib.rnd(have), required_mm=checklib.rnd(req),
            current_a=amps, pads=names))
    return out


def etch_derated_tracks(bg: geom.BoardGeom, net: str, entry: dict,
                        budget: float, dt_c: float, thin_ids: set,
                        plane_fed: bool) -> list:
    """Per layer, the worst track that meets its IPC-2152 width as drawn but
    not once the fab's etch tolerance (_ETCH) is taken off it; tracks the
    width rule already judged, plane-fed screens and tracks inside their own
    pour are left out (#1586)."""
    etch = _ETCH[0]
    if etch <= 0:
        return []
    cu = bg.stackup.copper_thickness
    worst: dict = {}
    for t in bg.tracks_of(net):
        if id(t) in thin_ids:
            continue
        mid = t.shape.interpolate(0.5, normalized=True).coords[0]
        ov = region_current(entry, mid)
        if plane_fed and ov is None:
            continue
        amps = budget if ov is None else ov
        req = required_width_mm(amps, dt_c, cu[t.layer])
        if t.width - etch + WIDTH_TOL_MM >= req:
            continue
        if covered_by_own_copper(bg, net, t):
            continue
        margin = t.width - etch - req
        cur = worst.get(t.layer)
        n = cur[-1] + 1 if cur else 1
        if cur is None or margin < cur[0]:
            worst[t.layer] = (margin, t, mid, amps, req, n)
        else:
            worst[t.layer] = cur[:-1] + (n,)
    out = []
    for layer, (_, t, mid, amps, req, n) in sorted(worst.items()):
        x0, y0 = t.shape.coords[0]
        x1, y1 = t.shape.coords[-1]
        out.append(violation(
            SCRIPT, "warning", mid, layer, net, [],
            f"{net} track {t.width:.3f} mm wide on {layer} meets IPC-2152's "
            f"{req:.3f} mm for {amps:.2f} A at dT={dt_c:.0f}C as drawn, but "
            f"etches to ~{t.width - etch:.3f} mm (fab tolerance {etch:g} mm)"
            + (f" (worst of {n} such tracks on {layer})" if n > 1 else "")
            + " - widen it by the tolerance", SCRIPT,
            kind="etch_derated_track", width_mm=checklib.rnd(t.width),
            etched_mm=checklib.rnd(t.width - etch),
            required_mm=checklib.rnd(req), current_a=amps,
            etch_tolerance_mm=etch, tracks=n,
            segment={"start": _pt((x0, y0)), "end": _pt((x1, y1))}))
    return out


def pour_pad_necks(bg: geom.BoardGeom, net: str, entry: dict, budget: float,
                   dt_c: float, clean: list, others_at, carrying: dict) -> list:
    """The fills that pass the via-to-via neck test, tested again with the
    current-carrying pads inside them as attachments too: a connector pad
    that feeds the pour through a neck fails here (#1586)."""
    cu = bg.stackup.copper_thickness
    out = []
    for layer, fill in clean:
        _tick()
        grown = prep(fill.buffer(0.01))
        pads = [p for r in sorted(carrying) for p in bg.pads_of(net, layer, r)
                if grown.contains(Point(p.copper_center))]
        if not pads:
            continue
        extra = [Point(p.copper_center) for p in pads]
        amps = budget
        req = required_width_mm(amps, dt_c, cu[layer])
        neck = pour_neck(bg, net, layer, fill, req, others_at(amps, layer),
                         extra_pts=extra)
        if neck is not None:
            ov = region_current(entry, neck[1])
            if ov is not None:
                amps = ov
                req = required_width_mm(amps, dt_c, cu[layer])
                neck = pour_neck(bg, net, layer, fill, req,
                                 others_at(amps, layer), extra_pts=extra)
        if neck is None:
            continue
        width, pos = neck
        names = sorted({f"{p.ref}.{p.number}" for p in pads})
        out.append(violation(
            SCRIPT, "warning", pos, layer, net, sorted({p.ref for p in pads}),
            f"{net} pour on {layer} necks to ~{width:.2f} mm between its "
            f"pad attachments ({', '.join(names)}) and its vias; IPC-2152 "
            f"needs {req:.3f} mm for {amps:.2f} A at dT={dt_c:.0f}C",
            SCRIPT, kind="pour_neck_pad", neck_mm=checklib.rnd(width),
            required_mm=checklib.rnd(req), current_a=amps, pads=names))
    return out


def stale_overrides(bg: geom.BoardGeom, net: str, entry: dict) -> list:
    """An overrides[] entry whose near/radius_mm disc holds none of the
    net's copper (track, via, pad or pour) this run: it matches nothing,
    and the region it was written for has moved (#1586)."""
    out = []
    for i, ov in enumerate(entry.get("overrides") or []):
        near = ov.get("near")
        if not near:
            continue
        r = float(ov.get("radius_mm", 2.0))
        disc = Point(near[0], near[1]).buffer(r)

        def inside(p):
            return math.hypot(p[0] - near[0], p[1] - near[1]) <= r
        if any(inside(t.shape.interpolate(0.5, normalized=True).coords[0])
               for t in bg.tracks_of(net)) \
                or any(inside(v.at) for v in bg.vias_of(net)) \
                or any(inside(p.copper_center) for p in bg.pads_of(net=net)) \
                or any(bg.zone_fill(net, l).intersects(disc)
                       for l in bg.layers_with_zone(net)):
            continue
        out.append(violation(
            SCRIPT, "warning", near, None, net, [],
            f"{net} overrides[{i}] (near {_pt(near)}, radius {r:g} mm, "
            f"{ov.get('current_a')} A) holds none of {net}'s tracks, vias, "
            f"pads or pour: it matches nothing on this board - move it to "
            f"the copper it was written for, or delete it", SCRIPT,
            kind="stale_override", override=i, near=_pt(near), radius_mm=r,
            current_a=ov.get("current_a")))
    return out


def wire_rows(path: Path = WIRE_AMPACITY_YAML) -> list[dict]:
    """reference/wire_ampacity.yaml rows, thickest wire first."""
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["wires"]
    return sorted(rows, key=lambda r: -float(r["diameter_mm"]))


def entry_wire_undersized(bg: geom.BoardGeom, net: str, entry: dict,
                          budget: float) -> list:
    """A power rail with no connector whose off-board entry is plated
    through pads (a test point or wire pad): an error when the largest wire
    their drills take (wire_ampacity.yaml, chassis wiring) carries less than
    current_a (#1586). A rail an on-board part sources isn't one."""
    pads = bg.pads_of(net=net)
    if any(CONNECTOR_REF.fullmatch(p.ref or "")
           and not WIRE_LIB.search(_lib(bg, p.ref)) for p in pads):
        return []
    entries = [p for p in pads if p.drill is not None and p.kind != "np_thru_hole"
               and (TP_REF.fullmatch(p.ref or "")
                    or WIRE_LIB.search(_lib(bg, p.ref)))]
    if not entries:
        return []
    refs = {p.ref for p in entries}
    named = entry.get("source")
    if named:
        named = {str(named)} if isinstance(named, str) else {str(r) for r in named}
        if not named & refs:
            return []
    elif any(ONBOARD_SOURCE_REF.fullmatch(p.ref or "")
             or (re.match(r"(?:U|IC)\d", p.ref or "")
                 and (SOURCE_PIN.fullmatch(pin_name(p) or "")
                      or pin_name(p) in SWITCH_PIN_NAMES))
             for p in pads):
        return []
    rows = wire_rows()
    total, got = 0.0, []
    for p in sorted(entries, key=lambda p: (p.ref, p.number)):
        hole = min(p.drill)
        row = next((r for r in rows
                    if float(r["diameter_mm"]) + WIRE_HOLE_MM <= hole + 1e-9),
                   None)
        amps = float(row["chassis_a"]) if row else 0.0
        total += amps
        got.append({"pad": f"{p.ref}.{p.number}", "drill_mm": checklib.rnd(hole),
                    "awg": row["awg"] if row else None, "wire_a": amps})
    if total >= budget:
        return []
    what = ", ".join(f"{g['pad']} ({g['drill_mm']} mm drill: "
                     + (f"{g['awg']} AWG, {g['wire_a']:g} A" if g["awg"]
                        else "no wire in the table") + ")" for g in got)
    p0 = entries[0]
    return [violation(
        SCRIPT, "error", p0.center, None, net, sorted(refs),
        f"{net} has no connector and enters the board through plated pads; "
        f"the largest wire their drills take carries {total:g} A in chassis "
        f"wiring, under the rail's {budget:g} A: {what} - use a connector or "
        f"a pad drilled for a thicker wire", SCRIPT,
        kind="entry_wire_undersized", wire_a=total, current_a=budget,
        entry_pads=got)]


def switch_nets(bg: geom.BoardGeom, entries: list[dict],
                rows: list[dict]) -> set[str]:
    """A switching regulator's switch nets: its switch pins' nets, the
    nets named like one, and the power entries that limit their copper."""
    nets = {p.net for p in bg.pads_of() if p.net
            and not p.net.startswith("unconnected-")
            and is_switch_pin(p, bg, rows)}
    # A name alone also matches a load switch's output (+48V_SW behind an
    # eFuse): count it only when an inductor sits on the net.
    nets |= {n for n in bg.nets if n and SWITCH_NET.search(n)
             and any(INDUCTOR_REF.fullmatch(p.ref or "")
                     for p in bg.pads_of(net=n))}
    nets |= {e["net"] for e in entries if e.get("net") in bg.nets
             and ("max_length_mm" in e or "max_area_mm2" in e)}
    return nets


def switch_node_spurs(bg: geom.BoardGeom, net: str) -> list:
    """A test point on a switch node joined by a chain of tracks that serves
    only it, longer than SPUR_MIN_MM: an antenna on the noisiest node
    (#1586). The chain runs from the pad while each far end meets exactly
    one more track, end to end, and no pad, via or pour. A track that
    passes through the pad, or a far end landing mid-track (a T), is the
    node's own copper: the walk stops there."""

    def ends_in(t, area) -> bool:
        return any(Point(c).buffer(t.width / 2.0 + TOUCH_MM).intersects(area)
                   for c in (t.shape.coords[0], t.shape.coords[-1]))

    tracks = bg.tracks_of(net)
    vias = bg.vias_of(net)
    pads = bg.pads_of(net=net)
    fills = {l: bg.zone_fill(net, l) for l in bg.layers_with_zone(net)}
    out = []
    for tp in pads:
        if not (TP_REF.fullmatch(tp.ref or "") or TP_LIB.search(_lib(bg, tp.ref))):
            continue
        if any(l in fills and fills[l].distance(tp.poly) <= TOUCH_MM
               for l in tp.layers):
            continue
        touch = [t for t in tracks if tp.on(t.layer)
                 and t.poly.distance(tp.poly) <= TOUCH_MM]
        if len(touch) != 1 or not ends_in(touch[0], tp.poly):
            continue
        cur, at, seen, length = touch[0], Point(tp.copper_center), set(), 0.0
        while True:
            seen.add(id(cur))
            length += cur.length
            a, b = (Point(cur.shape.coords[0]), Point(cur.shape.coords[-1]))
            far = a if a.distance(at) > b.distance(at) else b
            probe = far.buffer(cur.width / 2.0 + TOUCH_MM)
            if any(p is not tp and p.on(cur.layer) and p.poly.intersects(probe)
                   for p in pads) or any(v.spans(cur.layer)
                                         and v.poly.intersects(probe)
                                         for v in vias) \
                    or (cur.layer in fills
                        and fills[cur.layer].intersects(probe)):
                break
            nxt = [t for t in tracks if id(t) not in seen
                   and t.layer == cur.layer and t.poly.intersects(probe)]
            if len(nxt) != 1 or not ends_in(nxt[0], far):
                break
            cur, at = nxt[0], far
        if length <= SPUR_MIN_MM:
            continue
        out.append(violation(
            SCRIPT, "warning", tp.copper_center, touch[0].layer, net, [tp.ref],
            f"{tp.ref} hangs on switch node {net} by {length:.2f} mm of "
            f"copper that serves only it: a spur on the node radiates - put "
            f"the test point on the node copper itself or drop it", SCRIPT,
            kind="switch_node_spur", spur_mm=checklib.rnd(length),
            max_mm=SPUR_MIN_MM))
    return out


def victim_nets(bg: geom.BoardGeom, sw: set, power: set) -> set[str]:
    """Feedback and low-side gate-drive nets: a pad named so, or a net named
    FB; a rail (an inductor on it, a power entry, more than VICTIM_MAX_PADS
    pads) is not one - a fixed-output part's FB pin sits on its rail."""
    nets = {p.net for p in bg.pads_of() if p.net
            and (FB_PIN.fullmatch(pin_name(p) or "")
                 or GATE_LOW_PIN.fullmatch(pin_name(p) or ""))}
    nets |= {n for n in bg.nets if n and FB_NET.search(n)}
    out = set()
    for n in nets:
        if n in sw or n in power or n.startswith("unconnected-") \
                or RETURN_NET.fullmatch(n.lstrip("/")):
            continue
        pads = bg.pads_of(net=n)
        if len(pads) > VICTIM_MAX_PADS or any(re.match(r"L\d", p.ref or "")
                                              for p in pads):
            continue
        out.add(n)
    return out


def switch_node_proximity(bg: geom.BoardGeom, net: str, victims: set) -> list:
    """Switch-node copper closer than SW_KEEPOUT_MM to feedback or gate-
    drive copper on the same layer, away from the parts that have pads on
    both (#1586)."""
    out = []
    sw_refs = {p.ref for p in bg.pads_of(net=net)}
    for vn in sorted(victims):
        _tick()
        both = sw_refs & {p.ref for p in bg.pads_of(net=vn)}
        own = geom._union([unary_union([p.poly for p in bg.pads_of(ref=r)])
                           .convex_hull.buffer(SW_PART_MARGIN_MM)
                           for r in sorted(both)])
        best = None
        for layer in bg.copper_layers:
            a = bg.net_copper(net, layer)
            b = bg.net_copper(vn, layer)
            if a.is_empty or b.is_empty:
                continue
            if not own.is_empty:
                a, b = a.difference(own), b.difference(own)
                if a.is_empty or b.is_empty:
                    continue
            d = a.distance(b)
            if d < SW_KEEPOUT_MM and (best is None or d < best[0]):
                q1, q2 = nearest_points(a, b)
                best = (d, layer, ((q1.x + q2.x) / 2.0, (q1.y + q2.y) / 2.0))
        if best is None:
            continue
        d, layer, pos = best
        out.append(violation(
            SCRIPT, "warning", pos, layer, net, [],
            f"switch node {net} copper is {d:.2f} mm from {vn} on {layer} "
            f"(keep {SW_KEEPOUT_MM:g} mm): the node's edges couple into a "
            f"feedback or gate-drive net - route {vn} away or shield it with "
            f"ground", SCRIPT, kind="switch_node_proximity", victim=vn,
            gap_mm=checklib.rnd(d), min_mm=SW_KEEPOUT_MM))
    return out


def regulator_ground_vias(bg: geom.BoardGeom, rows: list[dict]) -> list:
    """A regulator's ground pad, or its output capacitor's, whose copper on
    its own layer holds no ground pour and reaches ground through exactly
    one via or plated hole, whatever the current (#1586)."""
    regs = sorted({p.ref for p in bg.pads_of()
                   if re.match(r"(?:U|IC)\d", p.ref or "")
                   and (OUT_PIN.fullmatch(pin_name(p) or "")
                        or is_switch_pin(p, bg, rows))})
    out = []
    seen: set = set()
    for ref in regs:
        mine = bg.pads_of(ref=ref)
        outs = {p.net for p in mine if p.net and OUT_PIN.fullmatch(pin_name(p) or "")}
        for p in mine:                   # a buck's output: past its inductor
            if p.net and is_switch_pin(p, bg, rows):
                for q in bg.pads_of(net=p.net):
                    if re.match(r"L\d", q.ref or ""):
                        outs |= {x.net for x in bg.pads_of(ref=q.ref)
                                 if x.net and x.net != p.net}
        gnd = [p for p in mine if p.net and RETURN_NET.fullmatch(p.net.lstrip("/"))]
        for c in sorted({q.ref for n in outs for q in bg.pads_of(net=n)
                         if re.match(r"C\d", q.ref or "")}):
            cp = bg.pads_of(ref=c)
            if len(cp) == 2 and any(x.net in outs for x in cp):
                gnd += [x for x in cp if x.net
                        and RETURN_NET.fullmatch(x.net.lstrip("/"))]
        for pad in gnd:
            if pad.drill is not None:
                continue
            layer = next((l for l in bg.copper_layers if pad.on(l)), None)
            if layer is None:
                continue
            cop = bg.net_copper(pad.net, layer)
            piece = next((g for g in getattr(cop, "geoms", [cop])
                          if g.intersects(pad.poly)), None)
            if piece is None:
                continue
            key = (pad.net, layer, tuple(round(x, 4) for x in piece.bounds))
            if key in seen:
                continue
            seen.add(key)
            fill = bg.zone_fill(pad.net, layer) \
                if layer in bg.layers_with_zone(pad.net) else None
            if fill is not None and not fill.is_empty \
                    and fill.intersects(piece):
                continue
            exits = [v for v in bg.vias_of(pad.net, layer)
                     if v.poly.intersects(piece)]
            exits += [q for q in bg.pads_of(pad.net, layer)
                      if q.drill is not None and q.poly.intersects(piece)]
            if len(exits) != 1:
                continue
            names = sorted({f"{q.ref}.{q.number}" for q in gnd
                            if q.on(layer) and q.poly.intersects(piece)})
            out.append(violation(
                SCRIPT, "warning", pad.copper_center, layer, pad.net,
                sorted({n.split(".")[0] for n in names}),
                f"{ref}'s ground: {', '.join(names)} reach {pad.net} through "
                f"one via and no {pad.net} pour on {layer}: one barrel "
                f"carries the regulator's whole return, its inductance in the "
                f"loop - add vias or a ground pour on {layer}", SCRIPT,
                kind="regulator_gnd_single_via", regulator=ref, pads=names))
    return out


def board_layout(bg: geom.BoardGeom, entries: list[dict]) -> list:
    """The board-wide checks no power entry owns (#1586): spurs on and
    victims beside every switch node, and regulator grounds."""
    rows = switch_rows()
    sw = switch_nets(bg, entries, rows)
    power = {e.get("net") for e in entries if isinstance(e, dict)}
    victims = victim_nets(bg, sw, power)
    out = []
    for net in sorted(sw):
        out += switch_node_spurs(bg, net)
        out += switch_node_proximity(bg, net, victims)
    return out + regulator_ground_vias(bg, rows)


def run(argv=None):
    ap = argparse.ArgumentParser(
        description="Trace width / pour neck / via count vs current (IPC-2152).")
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints",
                    help="constraints.json with a power list; without it only "
                         "the switch nodes inferred from the parts are judged")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    ap.add_argument("--time-budget", type=float, default=TIME_BUDGET_S,
                    metavar="S",
                    help="wall seconds for the whole run; nets not finished "
                         "by then are listed not_judged `timeout` (0: no "
                         f"limit; default {TIME_BUDGET_S:g})")
    ap.add_argument("--etch-tolerance", type=float, default=ETCH_TOLERANCE_MM,
                    metavar="MM",
                    help="width the fab may etch off a track; a track that "
                         "passes as drawn but not this much narrower is "
                         "etch_derated_track (0: off; default "
                         f"{ETCH_TOLERANCE_MM:g})")
    args = ap.parse_args(argv)
    _ETCH[0] = args.etch_tolerance
    t0 = time.monotonic()
    _DEADLINE[0] = t0 + args.time_budget if args.time_budget > 0 else None
    timed_out: list[str] = []

    # Each net is judged by a direct call (so the constraint-key scan sees
    # its reads); OverBudget in it, or a budget already spent, puts the net
    # and every one after it in timed_out, judged no further.

    cons = (checklib.load_json(args.constraints, "constraints")
            if args.constraints else {})
    entries = cons.get("power", [])
    # unfilled zones: judged on a refilled scratch copy, or (kicad-cli can't
    # refill) as committed with findings on their nets cut to warnings
    bg, fill = geom.fresh_board(Path(args.pcb))

    # a power entry naming a net this copy doesn't have is skipped and listed,
    # not fatal: one stale net mustn't throw away the rest of the file. A file
    # none of whose power nets are on the board belongs to another revision
    # (a snapshot walked up to its board's file): constraints_mismatch, and
    # the switch nodes are left unjudged rather than judged as if no file
    # had been given.
    missing = [e["net"] for e in entries
               if isinstance(e, dict) and e.get("net") and e["net"] not in bg.nets]
    entries = [e for e in entries
               if not (isinstance(e, dict) and e.get("net") in missing)]
    mismatch = bool(missing) and not entries
    # ground last, as the derived return net is: it is the biggest net, and
    # listed first it spent the whole budget before any supply was judged
    entries = sorted(entries, key=lambda e: bool(
        isinstance(e, dict) and RETURN_NET.fullmatch(
            str(e.get("net") or "").rsplit("/", 1)[-1])))
    violations: list[dict] = []
    checked: list[dict] = []
    for entry in entries:
        if timed_out:
            timed_out.append(entry.get("net"))
            continue
        try:
            r = check_net(bg, entry, cons, PLATING_MM)
        except OverBudget:
            timed_out.append(entry.get("net"))
            continue
        vs, facts = r
        violations.extend(vs)
        checked.append(facts)
    inferred, unrated = inferred_switch_entries(entries, bg, switch_rows())
    no_load: list[dict] = []
    for entry in ([] if mismatch else inferred):
        if timed_out:
            timed_out.append(entry["net"])
            continue
        try:
            r = judge_switch_node(bg, entry, cons)
        except OverBudget:
            timed_out.append(entry["net"])
            continue
        vs, facts, nl = r
        violations.extend(vs)
        checked.append(facts)
        if nl:
            no_load.append(nl)
    ret_entry = derived_return_entry(entries, bg)
    r = None
    if ret_entry is not None and timed_out:
        timed_out.append(ret_entry["net"])
    elif ret_entry is not None:
        try:
            r = check_net(bg, ret_entry, cons, PLATING_MM)
        except OverBudget:
            timed_out.append(ret_entry["net"])
    if r is not None:
        vs, facts = r
        violations.extend(vs)
        checked.append(facts)
    _DEADLINE[0] = None
    board = [] if mismatch else board_layout(bg, entries)
    violations.extend(board)
    planes, plane_facts, plane_skips = \
        ([], [], []) if mismatch else plane_region.judge(SCRIPT, bg, cons)
    violations.extend(planes)

    unstated = [] if mismatch else supply_pours_no_current(
        bg, entries, cons,
        {f["net"] for f in checked} | set(timed_out)
        | {e.get("net") for e in entries}
        | {p.get("net") for p in cons.get("power_paths") or []
           if isinstance(p, dict) and _amps(p.get("current_a"))})

    extra = {"unrated_switch_nodes": unrated} if unrated else {}
    if unstated:
        extra["supply_pours_no_current"] = unstated
    if no_load:
        extra["no_declared_load"] = no_load
    if plane_facts:
        extra["planned_planes"] = plane_facts
    if missing:
        extra["constraints_missing_nets"] = missing
    if timed_out:
        extra["timed_out_nets"] = timed_out
    if mismatch:
        extra["constraints_mismatch"] = [
            {"net": e["net"], "from_part": e["from_part"], "part": e["part"]}
            for e in inferred]
    extra_fill = checklib.zone_fill_facts(violations, fill)
    payload = checklib.report(
        SCRIPT, args.pcb, violations, checked=checked,
        stackup_assumed=bg.stackup.assumed,
        nothing_to_judge=None if checked or board or plane_facts or mismatch
        or timed_out else
        "no power entries in constraints and no switcher the table knows",
        not_judged=[f"{u['ref']} ({u.get('value')}) {u['pin']} on {u['net']}: "
                    "a switch node whose part isn't in switch_nodes.yaml and "
                    "with no power entry" for u in unrated]
        + [f"no_declared_load: {n['from_part']} ({n['part']}) {n['net']}: "
           f"{n['why']}" for n in no_load]
        + [f"supply_pour_no_current: {u['net']} ({u['area_mm2']:g} mm2 of pour, "
           f"a supply by {u['supply_by']}): no power entry gives its current, "
           "so whether its copper is wide enough wasn't judged"
           for u in unstated]
        + ([f"constraints_mismatch: none of the constraints file's power "
            f"nets ({', '.join(missing)}) is on this board, so it belongs to "
            f"another revision; switch nodes "
            f"{', '.join(e['net'] for e in inferred) or '(none)'} not judged"]
           if mismatch else
           [f"constraints_missing_net: power entry {n} names a net this board "
            f"doesn't have; skipped, the rest of the file is used"
            for n in missing])
        + [f"timeout: {n} not judged: check_current ran past its "
           f"{args.time_budget:g} s time budget (--time-budget) "
           f"{'while judging this net' if i == 0 else 'before reaching it'}; "
           f"the nets finished before it keep their findings"
           for i, n in enumerate(timed_out)]
        + plane_skips
        + extra_fill.pop("not_judged", []), **extra, **extra_fill)
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
