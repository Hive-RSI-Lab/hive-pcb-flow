## 2026-12-21 [order_submit][impedance][inventory] An order could contradict the board's stackup and lack its Extended parts
Found working #1613, 2026-12-21. order_submit sent impedanceFlag "no" for
every board, and nothing compared the order with the stackup the controlled
nets were sized on. Nothing compared the Extended parts with the account's
parts inventory either, so a build could be short after the order was paid.

Now a board of 4 layers or more whose constraints give nets an impedance is
ordered with impedanceFlag "yes" and the Chosen stackup in the remark, and
order_submit refuses a quote that says otherwise (STACKUP MISMATCH). With
--inventory FILE, each Extended part below its quantity per board times the
build quantity makes the package not order-ready and names how many to buy.
The flag's "yes" has been through mocked sessions only, no live calculate, and
the API documents no stackup field, so the person still checks the web page.

Lesson: write the stackup's exact id under a Chosen heading in
architecture/stackup.md, and buy Extended parts into the inventory before the
board order, from a stock file checked against the build quantity.

Triage: now L2 | target L2 | owner scripts/order_submit.py | status done | note tests/test_orderchecks.py (a quote with the flag off or another stackup is refused, a short Extended part names the quantity to buy)
