# classd_aggressor

A class-D amplifier's output (it swings the whole supply in about 10 ns, at
the switching rate) runs beside an analog input net of an amplifier with no
ground between, and the coupled step is over 1% of the input's peak signal.
It is heard as whine or hum, or read as DC or RF at the input.

- Emitted by: scripts/check_si.py (rule 10, scripts/lib/classd.py)
  Gate: verify (warning)
- Fields: net (the input, or a net behind its coupling capacitor), aggressor
  (the output net), noise_mv, budget_mv, coupled_mm, min_gap_mm, refs. The
  report's `classd` list has the figure for every input, passing ones too.

## Is it real?
- noise_mv takes both ends of the input as matched. They are not, so the
  noise on the board is at least this.
- The budget needs the input's level. With no known gain it is 1 V rms line
  level; set `constraints.json` si.classd_input_v (peak volts) to the source's.
- The output after its LC filter is a different net and is not counted.

## Fix ladder
1. Move the input away: inputs leave the package on the opposite side from the
   outputs, so keep them there and place the filter inductors by the outputs.
2. Pour ground between the two, stitched to the plane.
3. Run the input pair together (P beside N, same length), so what is left is
   common mode.
4. Shorten the output copper: inductor and bootstrap capacitor at the pins.
