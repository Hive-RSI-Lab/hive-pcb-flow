## 2026-12-26 [ordering][cost] The quote priced one side of a two-sided board
One capacitor on the bottom of a finished board moved the order from the cheap
assembly service to the dear one: the cheap one solders a single side. The
quote table knew the dear service, but only for castellated boards, so it
showed a little over half the real assembly price. A parts list with no
reference names also came out as free parts.

Lesson: the assembly service follows from the board: castellated pads or placed
parts on both sides make it Standard PCBA, with a setup fee and a stencil for
each side. Keep every part on one side unless the board needs the second one.
Triage: now L1 | target L1 | owner scripts/order_quote.py | status done | note spec.both_sides and the *_both_sides fees in jlc_pricing.yaml; components.unpriced lists what the total leaves out; tests/test_order_quote_both_sides.py
