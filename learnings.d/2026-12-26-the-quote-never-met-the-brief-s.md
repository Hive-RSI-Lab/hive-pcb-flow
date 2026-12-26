## 2026-12-26 [ordering][cost] The quote never met the brief's cost per board

Lesson: a brief can say what a board may cost, and nothing compared the finished quote with it. `order_quote.py --target N` now does, at every quantity, with a `cost_over_target` warning that splits the cost into PCB, assembly and parts. The totals had to be right first: a one-sided board's total left its parts out even when the list was given, so it would have passed almost any target. Every assembled quote with a parts list now has them in. When a comparison leaves something out, say what: a quote with no assembly, or with lines that have no price, is a lower bound.
Triage: now L1 | target L1 | owner scripts/order_quote.py | status done | note tests/test_order_quote_target.py
