## 2026-12-22 [pcb][mcu] A clock the board does not carry
Found working #1643, 2026-12-22. Firmware that turns on an external clock waits
for it. On a board with no crystal on that pin the part hangs at boot, or falls
back and loses its RTC or USB, and it looks like a dead board. No check compared
the clock the firmware picks with what is wired to the pin.

Now check_fw reads the selection from the firmware folder (CubeMX .ioc,
sdkconfig, Zephyr config, STM32 C sources) or from constraints `mcu_clocks`,
follows the oscillator pin's net, and errors `clock_source_absent` when it meets
no crystal or oscillator. The firmware of four saved boards picks an external
clock, and all four boards carry it.

Lesson: declare `mcu_clocks` when the schematic is drawn, before any firmware
exists: that is when a missing crystal is still free to add.

Triage: now L2 | target L2 | owner scripts/lib/mcu_clocks.py | status done | note tests/test_check_fw_1643.py, mutant clock-hse-no-crystal
