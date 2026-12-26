## 2026-12-26 [checks][pcb][parts] The old pass was still on disk after the check broke

On a 290-part coil driver a YAML error stopped check_calcs, and a gate was
called on a file that didn't exist. Each printed its error and exited 2, and
the last run's PASS stayed in the report file for the next gate to read. Any
check that ends in an error now turns its own older report into that error;
a board, a folder or another script's report at that path is not touched. From
the same board: board_init put four plated holes beside the schematic's own
four, sim_run ran its benches one after another, and a regulator's output pin
came typed passive with nothing said. board_init "auto" now adds no holes when
the schematic has some, the benches run side by side, and lib_pull names such a
regulator.

Lesson: a check that stops on an error must also take its last verdict back;
an exit code says nothing to whoever reads the file later.

Triage: now L2 | target L2 | owner scripts/lib/checklib.py | status done | note tests/test_stale_report.py, tests/test_lib_pull_regulator.py, tests/test_sim.py, tests/test_board_setup.py (#1934)
