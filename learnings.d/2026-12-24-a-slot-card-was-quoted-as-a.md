## 2026-12-24 [pcb][ordering] A slot card was quoted as a plain board
Found on boards/optics-traffic, 2026-12-24. The board is a PCIe card with 98
gold finger pads. order_submit sent `goldFinger: 0` for every board and no
quote or order step named the fingers or the bevel, so the card would have come
back with a square edge and no finger plating, and nothing would have said so.

The board file now decides, as it does for castellated pads. order_quote writes
the count and says the price leaves them out. order_submit adds a step that
names the option, the bevel and ENIG, and a quote made without them is not
order-ready. JLC publishes no API code for "required", so the API leg refuses
rather than guess.

Lesson: a fixed default in an order payload is a claim about every board. Read
it from the board, or refuse.

Triage: now L2 | target L2 | owner scripts/order_submit.py | status done | note tests/test_gold_fingers.py
