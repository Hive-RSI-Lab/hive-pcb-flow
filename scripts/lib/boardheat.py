"""boardheat.py - how much one part's heat warms another, from the board's own
copper (thermalfv.LayerStack on a grid of every copper layer).

Steady state, still air at H_AIR on each face, each part's loss entering
through its pads; copper 385 W/mK, FR4 0.8 W/mK along the board and 0.3
through it, plated holes as 25 um barrels. Worked out, never measured: parts
that also lose heat upwards warm their neighbours less than this says.
"""
from __future__ import annotations

import math

import numpy as np
import shapely

import thermalfv

H_AIR = 10.0            # W/m^2K per face, check_thermal's figure
K_FR4_ALONG = 0.8       # W/mK in the plane of the glass
K_FR4_THROUGH = 0.3
BARREL_M = 25e-6        # plating in a hole
GRID_MM = 0.5
MAX_UNKNOWNS = 80_000   # a bigger board gets a coarser grid, not a longer wait


class BoardHeat:
    """The heat paths of one board (a geom.BoardGeom). Raises ValueError when
    it has no outline or stackup to work from."""

    def __init__(self, bg, grid_mm: float = GRID_MM, h: float = H_AIR):
        st, layers = bg.stackup, bg.copper_layers
        if bg.outline is None or bg.outline.is_empty or not layers:
            raise ValueError("the board has no outline")
        if len(layers) > 1 and (len(st.dielectrics) != len(layers) - 1 or
                                any(d["height"] <= 0 for d in st.dielectrics)):
            raise ValueError("the stackup doesn't give every gap's height")
        self.bg = bg
        self.x0, self.y0, x1, y1 = bg.outline.bounds
        need = (x1 - self.x0) * (y1 - self.y0) * len(layers)
        self.grid = s = max(grid_mm, math.sqrt(need / MAX_UNKNOWNS))
        self.X, self.Y = np.meshgrid(np.arange(self.x0 + s / 2, x1, s),
                                     np.arange(self.y0 + s / 2, y1, s))
        self.on = self._hit(bg.outline)
        if not self.on.any():
            raise ValueError("the board is smaller than the grid")
        gaps_m = [d["height"] * 1e-3 for d in st.dielectrics] \
            if len(layers) > 1 else []
        # each layer carries half of the laminate on either side of it
        halves = [0.0, *gaps_m, 0.0] if gaps_m else [st.total_thickness * 1e-3] * 2
        sheets = [np.where(self.on, K_FR4_ALONG * (halves[i] + halves[i + 1]) / 2
                           + thermalfv.K_CU * st.copper_thickness[ly] * 1e-3
                           * self._hit(bg.layer_copper(ly)), 0.0)
                  for i, ly in enumerate(layers)]
        holes = [(v.at, v.drill, v.layers) for v in bg.vias_of()]
        holes += [(p.center, min(p.drill), p.layers) for p in bg.pads_of()
                  if p.drill and p.kind == "thru_hole"]
        barrels = []
        for at, drill, spans in holes:
            row, col = self._cell(at)
            if drill <= 0 or not self.on[row, col]:
                continue
            for i, gap in enumerate(gaps_m):
                if layers[i] in spans and layers[i + 1] in spans:
                    barrels.append((i, row, col, thermalfv.K_CU * math.pi *
                                    drill * 1e-3 * BARREL_M / gap))
        self._stack = thermalfv.LayerStack(
            sheets, [K_FR4_THROUGH / g for g in gaps_m], h, s * 1e-3, barrels)

    def _hit(self, shape) -> np.ndarray:
        shapely.prepare(shape)
        return shapely.contains_xy(shape, self.X, self.Y)

    def _cell(self, at) -> tuple[int, int]:
        ny, nx = self.X.shape
        return (min(max(int((at[1] - self.y0) / self.grid), 0), ny - 1),
                min(max(int((at[0] - self.x0) / self.grid), 0), nx - 1))

    def cells(self, ref: str) -> np.ndarray:
        """The grid cells under a part's pads, on the layers they are on."""
        out = []
        for p in self.bg.pads_of(ref=ref):
            m = self._hit(p.poly) & self.on
            if not m.any():         # a pad smaller than a cell
                m[self._cell(p.copper_center)] = True
                m &= self.on
            for i, ly in enumerate(self.bg.copper_layers):
                if p.on(ly):
                    out.append(np.flatnonzero(m) + i * m.size)
        return np.unique(np.concatenate(out)) if out else np.array([], int)

    def per_watt(self, ref: str, sources) -> dict[str, float]:
        """{source: C that `ref` warms by per watt lost in it}. One solve:
        heat put in at `ref` warms a spot as much as heat put in at that spot
        warms `ref`. A source with no pad on the board is left out."""
        here = self.cells(ref)
        if not here.size:
            return {}
        t = self._stack.rise(here).ravel()
        return {s: float(t[c].mean()) for s in sources
                if (c := self.cells(s)).size}
