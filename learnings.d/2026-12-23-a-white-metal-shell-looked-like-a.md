## 2026-12-23 [render][review] A white metal shell looked like a hole in the board
A test user asked for a product, got the board picture, and wrote "the socket
itself isn't drawn". The USB-C model was there and placed right. LCSC paints
metal shells 0.85 grey, kicad-cli's lights clip that to pure white (255), and on
a white page the socket became an empty notch. Weaker lights, and lower ambient
and specular colours, all still gave 255; only the diffuse colour helped. The
render now draws from dimmed copies of such models. The library stays as it is.
Lesson: look at a picture on the background its reader will see, and when one
part of it is pure white or pure black, check that it isn't clipped.
Triage: now L1 | target L1 | owner scripts/kc.py | status done | note tests/test_kc_gate.py (tone_pale, models_toned); #2130
