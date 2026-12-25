## 2026-12-24 [checks] A shared footprint keeps the first part's code
`prelayout` on PCB-0022-A gave 12 errors that R10 to R16 were bought as the 5.1k part. The order file had them right. A footprint pulled for one part keeps that part's `LCSC Part` field, and the schematic's own `LCSC` is written after it. `bom_cpl` orders the last field; `check_fp_package` and `check_fp_geometry` read the first.
Rule: a check that asks what a footprint is bought as calls `bom_cpl.lcsc_ordered`, the rule the order file uses. Don't pick a field in the check.
Triage: now L2 | target L2 | owner scripts/bom_cpl.py | status done | note tests/test_check_fp_package.py holds the judged part to the ordered one
