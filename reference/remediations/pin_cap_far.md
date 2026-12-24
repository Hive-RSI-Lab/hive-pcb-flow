# pin_cap_far

A chip's own capacitor sits too far from its pin. `role` says which:

- `supply`: the pin makes the chip's internal supply (VCC, INTVCC, VREG, BST)
  and nothing but this capacitor feeds its switching current. Past 5 mm is a
  warning, past 10 mm an error.
- `timing`: the capacitor sets a time or a ramp (COFF, CT, SS) on a high
  impedance node.
- `filter`: the capacitor filters an analog input (AIN, ADC, INA+).

Fix, in this order:

1. Move the capacitor beside the pin on the same side of the board
   (`place_edit.py`), with its other pad toward the pin it returns to: the
   ground pin, or SW for a bootstrap capacitor, or VIN for a driver supply
   referred to the input. Then route it again.
2. List the pair in `decoupling.json`, so `check_decoupling` judges its loop
   and copper too. A new association goes in at P4, before placement.
3. If the datasheet allows the distance, give the pair a `max_dist_mm` in
   `decoupling.json` with the page that says so. `check_decoupling` then
   judges it against that number and this check stays quiet.
