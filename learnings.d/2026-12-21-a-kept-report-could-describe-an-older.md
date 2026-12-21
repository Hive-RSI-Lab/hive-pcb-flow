## 2026-12-21 [release][attest] A kept report could describe an older board at release
Found working #1609, 2026-12-21. attest bound only verify_release and
dfm_release to the current board (input_digest, checker_version). Every
other stamped report under reports/ (kc, part_repair, the check reports kept
for the record) could ship in the release package made from an older board,
an older constraints.json or an older checker, and nothing said so. Reports
carried no constraints digest at all, so a constraints edit after a report
left no trace.

Now checklib.stamp records `constraints_digest` (the governing
constraints.json, found as check_current finds it) on every board report,
and releaselib.stale_reports names each stamped report whose schema or
checker version is not current, whose input_digest no longer matches its
input file, whose constraints changed since, or whose input the tree no
longer has. A report made in another checkout is matched to the tree's one
file of that name. attest build and verify list them in `stale_reports`;
it is a warning and changes no exit code. An older report with no
constraints_digest is not judged on constraints.

Lesson: bind every report a release ships, not just the ones a gate reads;
a report that names its inputs must name all of them.

Triage: now L2 | target L2 | owner scripts/lib/releaselib.py | status done | note tests/test_attest.py test_stale_reports_none_on_a_green_board, test_old_checker_report_is_named_not_refused, test_board_edit_names_every_report_made_before_it, test_constraints_edit_names_the_board_reports, test_report_input_found_by_name_or_named_missing
