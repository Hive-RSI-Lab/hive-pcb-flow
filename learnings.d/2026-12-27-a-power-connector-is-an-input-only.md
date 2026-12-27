## 2026-12-27 [sim][sim_inrush,check_ratings] A power connector is an input only if something is plugged into it

Four PD trigger boards have a USB-C socket and a 2-pin terminal on one VBUS net.
The terminal is where the power leaves. Both checks took it for an input,
because it sits on ground and one positive rail, and plugged a 20 V supply into
it, reversed too. The status card told readers to ignore the result.

The USB-C socket itself was plugged at the contract's 20 V. A charger gives
5 V when it sees the sink and raises it only after a contract, on a ramp
(Microchip AN1953). The ring was simulated at four times the real voltage.

`lib/usb_entry.py` now says which sockets feed the board, which 2-pin
connectors are outputs, and what a plug-in brings. A jack or a battery on the
same net stays an input, and `hotplug.inputs` names any other. Each connector
left out is listed with the reason (`inputs_skipped`, `power_outputs`).

Lesson: a rule that guesses a part's role from its nets has to look at what
else is on those nets, and say in the report what it left out.

Triage: now L2 | target L2 | owner scripts/lib/usb_entry.py | status done | note tests/test_power_paths.py
