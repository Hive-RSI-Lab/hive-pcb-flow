# regen_bus_overvoltage

A motor on this net returns its stored energy when it brakes, the supply can't
take current back, and the bus capacitors end up above the lowest limit on the
net: V = sqrt(v_bus^2 + 2 E / C). Over an IC's or a FET's rating the driver
fails, usually shorted. Over a clamp's standoff the clamp conducts for the
whole stop, tens of milliseconds or more, where it is rated for a pulse of a
millisecond or less, and burns.

- Emitted by: scripts/check_surge.py (surge.regen)   Gate: verify (error)
- Fields: net, ref (the part with the lowest limit), limit_v, v_peak,
  energy_j, c_uf, c_needed_uf (none when v_bus alone is over the limit). The
  report's `regen` list has every declared bus, passing ones too, with all
  limits found and the parts on it that nothing rates (`unrated`).

## Is it real?
- The energy is declared, not measured. With inertia_kgm2 and max_rpm it is
  all the kinetic energy. The winding and the load's friction burn some of it:
  set `returned` to the share that comes back, with its reason.
- A battery with no diode or ideal-diode switch in the way takes the current
  back: set `held_v` to its highest charging voltage.
- Capacitors count at their nominal value. A ceramic at its rated voltage can
  hold less than half of that, so the real peak is higher than v_peak.
- Capacitors in the harness or on another board on the same bus:
  `extra_cap_uf`.

## Fix ladder
1. Brake slower, or coast: firmware that limits the returned current costs no
   parts. Declare the smaller energy_j, and make the limit hold on a fault stop.
2. More bus capacitance, at least c_needed_uf, electrolytic, by the driver.
3. A brake chopper: a FET and a power resistor across the bus, switched on
   under the lowest limit. Set `held_v` to its turn-on voltage plus hysteresis.
4. Parts rated higher: driver, FETs, capacitors and the clamp together.
A larger TVS alone is not a fix: it still takes the whole stop's energy.
