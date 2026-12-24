## 2026-12-23 [route][tooling] A net name is not a file name

`route_escape` names its log and work files after the net it moves. It took the
slash off the front of the name only, so a net on a sub-sheet
(`/charger/CSN`) named a folder that isn't there, and the re-escape died
part way (#2092).

Lesson: a net name carries its sheets' names, with a slash between them, and
may hold any other character. A file named after a net takes
`routelib.net_stem(net)`: safe characters, a length limit, and a few digits of
the name's hash so that two nets never share a file.

Triage: now L2 | target L2 | owner scripts/route_escape.py | status done | note tests/test_route_escape.py test_reescape_of_a_net_with_a_slash_inside_its_name
