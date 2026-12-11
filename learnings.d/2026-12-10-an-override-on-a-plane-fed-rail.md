## 2026-12-10 [layout][current][plane-fed] An override on a plane-fed rail states the trunk's current, not every leaf tap's
Found on PCB-0023-A lumina-par2 P9b, branch fix/override-leaf-taps, 2026-12-10.
The board's GND is plane_fed with 14 `overrides` circles: a current map by
region (8 A pass-through strip, 4 A LED return, 1.5 A per driver cell, 4 A
input band). check_current charged every via cluster inside a circle the
circle's current. The plane-fed rescues (leaf bound by declared loads, the
capacitor branch and its ripple, the stub pass of #828) ran only outside
overrides, so the verify gate failed on 56 GND transitions. Nearly all were
cap, resistor and IC GND pins tapping the In1/B.Cu plane through one via,
judged as 1.5-4 A transitions. The board's notes had already shrunk radii
once to dodge this, which is tuning the map to the checker.

The exclusion was there so that a regulator-feed tap declared by an
override stays enforceable. That guard is kept, but narrower: on a
plane-fed rail a cluster inside an override now gets the same rescues as
one outside. A tap is let off only when what it feeds is known: caps
(ripple, or decoupling left to check_decoupling) or pads with declared
loads. A trunk tap (the stub feeds a source) and a tap to pads of unknown
draw keep the error at the override current. Outside an override such a
tap goes unjudged, but there it was only an advisory warning to begin with.

On the board: 56 to 28 failing, warnings 148 and waived 3 unchanged. The 28
left are 4 trunk taps (Q21-Q24 shunt sources, 2-3 vias at 4 A), 2 vias whose
stub reaches no pad, and 22 power-device GND pins with no declared load
(freewheel diodes D11-D14, LM3409 EPs U11-U14, buck U1, D2-D7, U2/U3, RT1,
R61/U7). Several of those carry real current (a freewheel anode carries
about 0.8 A), so they are not false findings. The board either declares their loads
or adds vias.

Second pass, same branch: what the stub rescue still missed. A two-net part
(diode, TVS) with no load_bound could draw the whole rail, but by KCL it
passes at most the power entry of its other net (current_a or the larger
override). A freewheel SS210 from SWn (1 A entry) to GND is therefore
bounded at 1 A, not at the region's 1.5 A. Its anode pad is also reached by
2-3 single-via clusters, each judged alone. Clusters whose stubs reach the
same parts, one of them by a single pad, share that pad's copper and are now
judged on the pooled via count. Real board: 30 to 21. D11-D13 and D3 clear.
D14 at (21.5, 43.625) has one via for about 0.82 A peak and stays an error (a
real shortfall). Q21-Q24 sources (taken as rail sources and judged as a
trunk), two-tap cap stubs and 13 mA-class parts with no declared `loads`
remain.

Where else it applies: undersized_track inside an override on a plane-fed
rail is still charged the region current with no stub rescue (same shape,
not changed here).

Review pass: opening the override to the stub rescues let two silent passes
in. A cluster whose traced copper reaches no pad (a pour-island stitch, a
source on an island) has unknown loads, and `_stub_loads(...) or 0.0` had
turned that into 0 A; inside an override it now keeps the error. A bulk cap
with no ripple figure inside an override now keeps the error too; only
decoupling is let off. A KCL bound leans on another net's power entry, so
it is recorded as `kcl_from` (ref, net, amps): an understated SW entry
weakens the GND check, and the record shows where. Outside an override, a
source on an island still passes at 0 A when stub_refs finds no pad (base
behaviour, not changed here).

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note override clusters on plane-fed rails get branch/ripple/stub rescues; tests in tests/test_t2_current.py (leaf cap tap inside override passes, unbounded and series taps inside override stay errors; two-net part bounded by KCL with pooled vias, single via short at the bound, no entry stays unjudged; review: pour island and source island inside override stay errors, bulk cap inside override stays error, KCL bound records kcl_from, duplicate and malformed entries)
