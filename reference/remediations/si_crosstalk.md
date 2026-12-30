# si_crosstalk

A fast net (the `aggressor`) runs beside another signal net (`net`, the
victim) on the same layer, or over or under it on another layer with no pour
between the two, close enough and long enough that its estimated
near- or far-end noise passes the victim's budget: 5% of the aggressor's
swing for a digital victim, 1% for an analog one or a crystal.

- Emitted by: scripts/check_si.py   Gate: verify (warning)
- Fields: aggressor, net (victim), victim_class, next_pct, fext_pct,
  noise_mv, coupled_mm, min_gap_mm (in plan, below zero where one lies over
  the other), budget_pct, pos (closest point), layer, victim_layer.
- Model: each 0.25 mm of the aggressor, the nearest near-parallel victim
  track's edge gap is solved as a coupled pair over the nearest pours above
  and below that point (lib/impedance.coupling); NEXT = min(max kb, sum(kb dx) / (v t_r / 2)),
  FEXT = |sum(kf dx)| / (v t_r) (Bogatin ch. 10). Two layers are solved from
  their own 2x2 L, C (lib/impedance.lc_layers) between the same pours. A long
  run with no pour either side is a not_judged line: there is no return path to
  solve against. On one layer it still counts, as if the layer next to it were
  poured, so the figure is the least it can be and the text says "at least".

## Is it real?
- The victim class comes from the name (analog: audio, ADC/DAC, VREF,
  sense) or constraints si.victims. A digital net named like an analog one
  takes `"victims": {"/NET": "digital"}`.
- The swing is 3.3 V unless si.nets[aggressor].swing_v says otherwise.

## Fix ladder
0. The text says there is no plane, or the plane under the run is cut away
   (check_return_path's corridor_void at the same place): pour ground under the
   run first. Spreading the tracks helps little without it.
1. Spread them: at 3x the height to the plane the coupling falls to a few
   percent; route_edit the victim or aggressor apart over the coupled run.
2. Shorten the parallel run (below v t_r / 2 the NEXT is proportional to
   length).
3. Put a ground trace or pour stitched to the plane between them.
4. Move one to another layer with a plane between.
5. Two layers (`layer` and `victim_layer` differ): fill the plane between them
   again, often it only stepped back around a track laid in it. Without one,
   let them cross at a right angle, or move one sideways. The coupling falls
   slowly there: with the plane 1.4 mm off, 1.6 mm aside still leaves a
   quarter of it.
