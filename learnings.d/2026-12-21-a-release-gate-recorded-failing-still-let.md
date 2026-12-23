## 2026-12-21 [fab][gates][release] A release gate recorded failing still let fab_export write the upload zip
Found working #1604, 2026-12-21. fab_export's stale check (#684) reads
only the release gates that passed, comparing their recorded board digest
with the board on disk. A gate recorded 'fail' was skipped, so a board
whose verify or dfm had stayed failing exported a release zip with
nothing said; the carrier shipped with gates.verify permanently 'fail'.

Now stale_gates also lists each release gate (drc_routed, verify, dfm,
verify_release, dfm_release) whose recorded status is not pass, and
fab_export refuses the upload zip while any is listed
(ReleaseGateFailing, exit 2, before anything is written) unless
--allow-unreleased is given; the manifest then records failing_gates and
allow_unreleased, as it records stale_gates for --allow-stale. A
--no-zip export (dfm_check's and vendor's scratch packages) is never
refused, so the failing gate can still be re-run.

Lesson: a guard that reads only passes says nothing about a failure;
check the failures too.

Triage: now L2 | target L2 | owner scripts/fab_export.py | status done | note tests/test_fab_stale.py (failing gate refuses the zip; --allow-unreleased zips and is recorded; --no-zip not refused)
