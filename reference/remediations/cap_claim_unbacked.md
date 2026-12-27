# cap_claim_unbacked

A capacitor's words state an ESR or a ripple current, or call it "low ESR", and its data doesn't.
A warning (#1595). The checks read the attribute and never the prose, so a figure that is only in the
words holds nothing: swap the part for a worse one and every check still passes.

- Emitted by: scripts/check_ratings.py (kind="cap_claim_unbacked", warning, one per part and quantity)
  Gate: verify (P8, via verify_all.py).
- Fields: refs, quantity (`esr` or `ripple`), claim (the words), claimed (ohm or A; null for "low
  ESR"), stated (what the data says; null when it says nothing), rating (where that came from).
- The words are the parts.json line's `value` and `role`, and the board's own value field.
- The data is an attribute on the parts.json line ("Equivalent Series Resistance(ESR)", "Ripple
  Current"), else an `abs_max` row of the part's extraction. An ESR claim needs an ESR, a ripple claim
  a ripple current: one doesn't stand in for the other.
- Data that is worse than the claim (a higher ESR, a lower ripple current) is this finding too.
- Not a claim: a window or a minimum ("ESR window 0.3-22 ohm"), another part's ripple ("12 A channel
  ripple"), and "not a low-ESR part". A ceramic called low-ESR with no figure passes.
- Fact `cap_claims` lists each claim judged. Two figures at frequencies that can't be compared are in
  `not_judged`.

## Is it real?
Open the datasheet's table for this exact part number: ESR and ripple differ between cans of one
series. If the figure is in the constraints (`ldo_caps`) with its source, the part still wants the
attribute.

## Fix ladder (cheapest first)
1. The datasheet or the listing has the figure: copy it into the line's `attributes`, with its
   frequency ("30mOhm@100kHz").
2. The words are wrong: correct them to what the datasheet says, then see whether the circuit still
   works with it.
3. The part is worse than the circuit needs: pick another.

## Do not
- Do not copy the claim into the attribute without the datasheet open. That turns the warning off
  and leaves the part unchecked.
- Do not delete the words to clear it, if the circuit needs that figure.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
