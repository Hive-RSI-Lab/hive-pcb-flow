## 2026-12-26 [schematic][netlist_audit] Nine schematic faults passed every check we had

Issue #1639 listed faults from reviews of our own boards that no rule here
looked for. `netlist_audit` now warns about nine of them: a gate held only by
its driver chip, a USB pair whose nets aren't named as one, an analog or PLL
supply straight on a digital one, an X7R capacitor on a crystal or in an RF
match, an Arm chip with no way in for a debugger, an open-drain interrupt line
with no pull-up, and on STM32 parts an analog net on a pin with no ADC, a bus
spread over two serial blocks, and two buses that need the same one.

Before landing, the rules ran over 280 netlists, several of them copies of one
board. Fifty-two warnings came up, in four of the nine kinds. No board had the
STM32, dielectric or debug faults, so only the planted faults in tests/golden
show that those rules fire.

ST's pin tables list ADC1_EXTI11 on pins that have no ADC channel. It starts a
conversion and can't read a voltage. The first version of the ADC rule took it
for a channel, and passed PA11 and PA15. The planted fault was on another pin,
so only reading the table for PA11 showed it.

Lesson: when a rule matches names out of a vendor's table, list every name in
the table that it matches, and look at each one once.

Triage: now L2 | target L2 | owner scripts/netlist_audit.py | status done | note tests/test_signal_pins.py
