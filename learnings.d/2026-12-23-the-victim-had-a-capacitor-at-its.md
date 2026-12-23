## 2026-12-23 [esd][check] The victim had a capacitor at its pin

An enable line ran 2.4 mm beside the USB VBUS stretch between the connector
and its clamp. `check_esd` warned that a strike couples about 9 V into it,
over the pin's 7 V limit. That figure is the open-circuit one, M*dI/dt. The
fix on the board was 1 nF to ground right at the pin, and the warning stayed,
because the check never looked for a capacitor (#1655).

Lesson: coupled volts are what an open line sees; before calling a pin over
its limit, look for a capacitor to ground at that pin and work out what is
left. Count it only when it is at every pin the line reaches, and only for
what couples in ahead of it: a reset line's capacitor beside the button and
125 mm from the controller does not hold the controller's pin.

`check_esd` now gives the pin's volts with the capacitor as the most a
lossless L-C can ring to, so no damping is assumed and the figure is an upper
bound. Under the limit there is no finding; over it, the message shows both
figures.

Triage: now L1 | target L1 | owner scripts/check_esd.py | status done | note tests/test_check_esd.py (a capacitor at the pin clears; far, not to ground, not fitted or too small does not)
