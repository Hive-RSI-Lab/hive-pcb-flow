## 2026-12-24 [power][check] A rail does not send its whole current through every neck

`check_current` asked each narrow place in a pour to carry the net's full
budget. Under a 676-ball FPGA the pour is a mesh of webs between via clearance
holes, so one placed card had 21 pour errors at 1 to 16 A for webs of 0.24 to
0.7 mm that dozens of others run beside (#2087). Overriding them one by one
would have hidden a real one.

The entry already said who feeds the rail and who draws from it, and
`check_irdrop` already solved the net in seconds. Now the pour's strips are
judged at the current that crosses each of them, and by the voltage along them:
between ends at one temperature a conductor of any shape rises by at most
V^2 / (8 rho k). On that card's 12 A core rail 53 strips are over their IPC
rating and the warmest gains 0.03 C over its ends.

Lesson: IPC-2152 describes a long trace. For a web shorter than it is wide, use
the voltage along it. Give each rail of 1 A or more `source_ref` and `sinks`
that add up to `current_a`, or the full-current test stays.

Triage: now L2 | target L2 | owner scripts/check_irdrop.py | status done | note tests/test_layout_sim.py strips
