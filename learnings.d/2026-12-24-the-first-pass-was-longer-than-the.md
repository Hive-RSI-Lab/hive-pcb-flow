## 2026-12-24 [route_auto][freerouting][timeout] The first pass was longer than the stall limit
boards/optics-traffic (10 layers, a 676-ball FPGA, 484 open connections) came
back from route_auto twice with not one track added. Freerouting logs a pass
only when the pass ends, and pass 1 was still going at 15 minutes, so the
`--stall-s` kill ended it and its work was lost. The report called it a wedge.
Thread dumps on a copy showed it inside `BatchAutorouter.autoroute_pass` the
whole time.

Now a silent run is asked for a thread dump first. One inside the autorouter
goes on until Freerouting's own job timeout, where it writes what it has; one
stuck anywhere else is killed as before.

Lesson: silence is not a hang. Ask the process what it is doing before killing
it, and don't report a wedge you haven't seen.

Triage: now L3 | target L3 | owner scripts/lib/routelib.py | status done | note _jvm_routing; tests/test_route_auto.py pins the slow first pass, the wedged reader and the hard cap
