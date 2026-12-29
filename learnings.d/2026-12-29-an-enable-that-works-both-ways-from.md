## 2026-12-29 [em][netlist_audit] An enable that works both ways from ground read as held low

electrometer feeds its negative regulator, an ADP7182, from VNEG5 and ties EN to that input. The datasheet asks for exactly
that: EN is on at 2 V above or below ground. `netlist_audit` knew the pin only by its name, took a net below ground for a low
level, and called the regulator off for good.

Now `reference/pin_states.yaml` has a row for the ADP7182. EN on ground is an error, EN left open a warning, and EN on the
negative input is quiet. A negative regulator with no row of its own still reads as held low: check its EN line in the
datasheet, then give it a row.

Triage: now L2 | target L2 | owner reference/pin_states.yaml | status done | note tests/test_pin_states.py
