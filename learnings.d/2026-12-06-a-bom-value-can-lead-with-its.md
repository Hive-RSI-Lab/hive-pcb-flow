## 2026-12-06 [parts][engcalc] A BOM value can lead with its case code, and R-notation can put the R first
Found on a round-3 rescore (shape only), 2026-12-06. A pull-up valued
`0805,R4K7` parsed as 805 ohm: parse_value read the first token, and the
first token was the chip size. A bare `R4K7` read as nothing. The strap
verdict held, but the divider volts in its message were false (3.05 V where
the board gives 2.24 V).

The fix (eng/units.py parse_value) skips a leading case code, imperial or
metric (`0805`, `1608`, also `R0402`), when a separator (`,`, space, `/`,
`_`) and a value follow. It reads `R47` as 0.47 ohm and `R4K7` as 4.7k, and
returns None for a field that is only a case code, so a caller says not
judged instead of using a size as a value.

Where else it applies: any reader of a free-text Value. A four-digit number
with no unit is a chip size before it is a value.

Triage: now L2 | target L2 | owner eng/units.py | status done | note tests/test_parse_value_case_code.py (case codes, R-notation, plain values unchanged, strap divider volts)
