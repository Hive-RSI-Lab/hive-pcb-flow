## 2026-12-30 [checks] Three checks knew a part by one name only
A hand-soldered power board got three wrong answers from sound checks, each
for the same reason: the check knew the part by one name.

- check_thermal took TH1, a surge part, for a temperature sensor, since its
  reference starts with TH. Its part file says "varistor".
- check_connector_fit looked for a part's file under its LCSC number only. The
  board's files are named by the maker's number, so twelve connectors, switches
  and converters were listed as having no drawing. check_body_clash had the
  same fault.
- check_tombstone sized a chip by its pads. An 0603 on the longer hand-solder
  pads was over the limit, so four of them went unjudged.

Now the part's own words can say it is no sensor, a part file is found by
either number (scripts/lib/part_records.py), and a footprint named 0603 or
smaller is judged on longer pads.

Lesson: when a check picks its parts by a reference, a number or a pad size,
ask what else the board or the part file calls the same part.

Triage: now L2 | target L2 | owner scripts/lib/part_records.py | status done | note tests/test_thermal_load.py, tests/test_connector_fit.py, tests/test_body_clash.py, tests/test_tombstone.py
