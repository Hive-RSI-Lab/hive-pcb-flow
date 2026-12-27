## 2026-12-27 [pcb][analog] A dead DAC is full output, and a label can join any two nets
#1662. Two boards from outside passed ERC and DRC with faults no check spoke of. On
one, a DAC sets a bench supply through a resistor into the buck's feedback pin. The
output is highest with the DAC at 0 V, so a dead or unprogrammed DAC gives 12.4 V. On
the other, both ADCs' negative inputs carried the label of the SPI data line.

netlist_audit now warns `fb_dac_fails_high` and errors `analog_input_on_digital_net`,
and `vbus_over` warns when a USB-C socket with only its CC resistors is given more
than 0.9 A. The two boards give one warning and two errors, all real. Our 22 board
netlists give none. The first draft called the DAC supply's top 5.5 V: it took the
USB input as the ceiling on a board whose PD chip raises that input to 20 V.

Lesson: work out what a set point does when the part that sets it is dead.

Triage: now L2 | target L2 | owner scripts/netlist_audit.py | status done | note tests/test_dac_and_bus.py, mutants fb-dac-fails-high, analog-in-on-bus, usb-rd-only-over
