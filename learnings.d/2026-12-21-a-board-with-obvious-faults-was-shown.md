## 2026-12-21 [route-style][power][pinout][process] A board with obvious faults was shown as routed because nothing said it was not
An OSFP/QSFP-DD tester was called routed and shown to its owner, who
found it full of tiny steps and stubs at first sight. The file had never
been through drc_routed or verify. Four separate gaps let it out:

- Nothing answers "is this board routed?" for the file as it is now, so
  an unrun gate read the same as a passed one.
- check_route_style only warned: 199 needless jogs on that board, no error.
- check_power_path judged the parts constraints named, so a load behind
  an eFuse, bead or shunt was never sized: 21 joins were too thin.
- check_pinouts passed a barrel jack whose sleeve pin was left open and
  whose rating was a tenth of the current.

Now scripts/routed.py answers from both gates' recorded input hashes (the
router and the report print its line); style errors past 2 findings per
net and layer or 5 % of a board's pieces; power paths carry through
series parts; check_pinouts errors jack_contact_open and
connector_over_current. route_cleanup --dejog also slides a run onto the
line it resumes, and never draws a slanted track to remove a jog.

Lesson: "not checked" has to look different from "passed", and a fault
anyone can see must fail a gate, not warn. A clean pass of these checks
still does not say the layout is a good one: look at the picture.

Triage: now L2 | target L2 | owner scripts/routed.py | status done | note tests/test_routed.py, tests/test_route_style.py, tests/test_route_snap45.py; mutants in tests/golden/manifest.yaml and manifest.d/
