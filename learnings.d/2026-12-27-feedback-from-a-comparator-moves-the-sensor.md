## 2026-12-27 [pcb][analog] Feedback from a comparator moves the sensor it reads
#1595 item 3. PCB-0005-A's over-temperature comparators had their feedback
resistors on the thermistors' own nets, so each trip moved the temperature
reading. On one unit the resistor reached the - input, which makes the trip
and release points swap. A schematic review found it; no check read it.

netlist_audit now errors `comparator_feedback_on_sensor` for both. It solves
the resistors around the two inputs with the output low and high, so it can
print the two trip points. It says which comparators it couldn't judge.

Lesson: put a resistor between the sensor and the comparator's + input, and
take the feedback to the input's side of it.

Triage: now L2 | target L2 | owner scripts/lib/comparator_feedback.py | status done | note tests/test_comparator_feedback.py, mutant comparator-feedback-on-sensor
