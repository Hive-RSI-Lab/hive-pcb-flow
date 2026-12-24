## 2026-12-18 [kicad-cli][drc][rules_gen] One condition word KiCad 10 does not know, such as matches, drops a whole .kicad_dru, and kicad-cli says nothing
Found on a routing trial, 2026-12-18; measured on KiCad 10.0.6. A rule added
by hand with (condition "A.NetName matches 'VCC*'") voided the trial's whole
rules file. DRC then reported four hole_clearance errors on a connector whose
waiver rule was in that file, and the messages cited "board setup
constraints". kicad-cli said nothing. Bisecting the file at whole-rule
boundaries found the last rule; `==` already takes wildcards
(A.NetName == 'VCC*').

The evaluator reads a condition as strictly as it reads a value (see
2026-11-15-kicad-10-drops-a-whole-kicad-dru). 36 probe files
(tests/fixtures/dru_values/kicad10_cond_probe.json) give the following.
Outside a '...' string, a condition may hold only these: A.<name>,
B.<name>, L, numbers with or without a unit, == != < > <= >= && || ! + - * /
( ) , . and blanks. Each of these voids the file: matches, and, or, not,
true, in, ~=, a bare property name, a lower-case a., C., a single = & or |, a
tab, an unbalanced (, and $ [ ] % ; ? : ^. An unclosed quote and a backslash
in a string are read.

routelib.dru_condition_errors names each such condition, and
routelib.dru_parse_errors (values, then conditions) now feeds
kc.dru_ignored_row, rules_gen.py --check-dru and route_critical. Pitfall
when bisecting a DRU: cut it at rule boundaries (routelib.dru_forms), not at
line counts. A file cut mid-rule is unbalanced and voids on its own.

Triage: now L2 | target L2 | owner scripts/lib/routelib.py | status done | note conditions now fail the board as values do; a misspelled property or function name after the dot (d66, d67) still needs KiCad's name list, and file-structure drops stay on #1308
