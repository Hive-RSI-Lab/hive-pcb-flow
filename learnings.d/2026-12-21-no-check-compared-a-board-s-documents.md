## 2026-12-21 [report-gen][documents][connectors] No check compared a board's documents with its pads
Found working #1617, 2026-12-21. Reviews of finished boards found a
requirements.md pin table with a net on the wrong connector pin, a
connector's poles listed in another order than its pads, and a part number
at a refdes that parts.json had since changed. A cable is made from such a
list, and report_gen.py copied it into the design document without reading
the board.

Now lib/docboard.py runs in every report_gen build (payload `doc_check`).
req_pin_table_mismatch and connector_pole_order_mismatch exit 1;
doc_part_number_mismatch is a warning. The first tries on seven real boards
gave false part-number warnings from a chip's short name (the C3 of
ESP32-C3), a refdes range (U5-U9) and the BOM table's package column. Those
are skipped, and one true warning is left: a block list with an older
infrared receiver's number. No pin table or pole list on the seven was wrong.

Lesson: a document's connector list is an input to a cable, so compare it
with the pads each time the document is built. Judge only a line that ties
itself to one refdes, and try the rule on finished boards before it fails a
build.

Triage: now L2 | target L2 | owner scripts/report_gen.py | status done | note tests/test_docboard.py (a fault and an agreeing document for each of the three, through report_gen's exit code)
