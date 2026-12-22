## 2026-12-22 [pcb][power] The brake that charged its own supply
Found working #1634, 2026-12-22. No check knew that a motor feeds its supply
when it slows down. check_surge judged only what comes in by a cable, so a bus
with a clamp and enough decoupling passed, though one hard stop could take it
past the driver's absolute maximum.

constraints surge.regen now declares the motor per bus (its energy, or inertia
and speed), and check_surge puts that into the capacitors it finds on the net:
V = sqrt(V0^2 + 2E/C). Over the lowest of the clamp's standoff, the pins'
absolute maximum, the capacitors' rated voltage and the FETs' Vdss is an error
(regen_bus_overvoltage) with the capacitance that would hold it. No saved board
declares a motor, so it is proven by hand arithmetic, one golden mutant and
test boards, and not yet by a real motor board. A board with a motor and no
declaration is still not judged.

Lesson: a load that stores energy is also a source. Size its supply's
capacitors, clamp and ratings for what it gives back, not only what it draws.

Triage: now L2 | target L2 | owner scripts/check_surge.py | status done | note tests/test_check_surge_1634.py, mutant surge-regen-pumps-vbus in tests/golden/manifest.d/check_surge.yaml
