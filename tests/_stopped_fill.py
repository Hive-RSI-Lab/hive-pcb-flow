"""A price table where JLC has stopped selling filled, capped vias on 2 and 4
layers (jlc_pricing.yaml options.via_fill_epoxy_stopped). Tests plant it, so
they say the same thing whether or not the real page sells the option today."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAYS = "Epoxy Filled & Capped is temporarily unavailable (planted)."
INSTEAD = "Otherfab (planted): tick 'All vias filled and capped'."


def table(layers=(2, 4)) -> dict:
    """The real table with the stop on `layers`; none at all for ()."""
    t = yaml.safe_load((ROOT / "reference" / "jlc_pricing.yaml")
                       .read_text(encoding="utf-8"))
    t["options"].pop("via_fill_epoxy_stopped", None)
    if layers:
        t["options"]["via_fill_epoxy_stopped"] = {
            "layers": list(layers), "seen": "2026-12-27", "says": SAYS,
            "no_capped_vias": {"layers": [2], "seen": "2026-12-30",
                               "instead": INSTEAD}}
    return t


def plant(monkeypatch, tmp_path, layers=(2, 4)) -> dict:
    """Point order_quote (and all who ask it) at that table."""
    import order_quote
    f = tmp_path / "planted_pricing.yaml"
    t = table(layers)
    f.write_text(yaml.safe_dump(t), encoding="utf-8")
    monkeypatch.setattr(order_quote, "PRICING", f)
    return t
