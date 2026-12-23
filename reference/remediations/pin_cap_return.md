# pin_cap_return

A driver's supply capacitor returns to a pin its datasheet rules out for a FET
with this much gate charge. For an LM3409 with a FET over 30 nC, the VCC
capacitor must return to CSN. On VIN the gate's charging current passes the
sense resistor and can trip the current comparator early, so the output
current jitters or sits low.

Fix, in this order:

1. In the schematic, move the capacitor's far end to the pin in `return_to`
   (CSN), then update the board and route it again. Keep it beside the supply
   pin (`pin_cap_far` measures that).
2. Work the peak current out again: the new return adds a small DC offset to
   the current-sense threshold.
3. Or pick a FET with less gate charge than `limit_nc`, if one meets the
   voltage, current and on-resistance. The datasheet prefers this.

`qg_nc` is Qg from the FET's datasheet record (`parts/<LCSC>.json`), or from
its row in parts.json when the record gives none, and the largest one given.
If the datasheet gives a lower number at the driver's own gate voltage, correct
the record with the page that says so. The parts, pins and limits are in
`reference/cap_returns.yaml`. Add a row only from a datasheet in hand.
