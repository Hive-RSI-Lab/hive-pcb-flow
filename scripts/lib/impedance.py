"""impedance.py - controlled-impedance geometry (SPEC P5; V12, V18).

Turns an impedance TARGET (constraints.json / stackups.yaml) into a trace
width + differential gap, and a drawn width/gap back into ohms. Used by
rules_gen.py, route_critical.py, check_diffpair.py and the stackups.yaml
`controlled_impedance` tables (tests/test_board_setup.py regenerates them).

Two methods, chosen per call by `method=` ("field" | "closed_form"), default
"field" whenever numpy + scipy import (they are in requirements.lock, so a
normal venv always has them; check_env probes the solver):

field - a 2D quasi-static finite-volume Laplace solver (below). The cross-
  section is solved twice, with the dielectrics and in air, for the per-unit-
  length capacitance C and C_air; Z0 = 1/(c0*sqrt(C*C_air)), eps_eff =
  C/C_air. Differential pairs are solved in odd mode (+1/-1 V):
  Zdiff = 2*Zodd. Handles what the formulas cannot: finite copper thickness,
  JLC's solder-mask coating on outer layers (JLC_MASK, coated microstrip) and
  inner-layer asymmetric stripline with a different er above and below.
  Accuracy (tests/test_impedance.py): within 1% of Cohn's exact symmetric
  stripline and of Hammerstad-Jensen microstrip, and within JLC's own
  calculator figures recorded in tests/fixtures/jlc_impedance/ to the
  tolerance stated there.

closed_form - the pre-solver fallback, kept verbatim: IPC-2141A surface
  microstrip  Z0 = (87/sqrt(er+1.41))*ln(5.98h/(0.8w+t))  (valid ~0.1 <= w/h
  <= 3) and the published edge-coupled correction
  Zdiff = 2*Z0*(1 - 0.48*exp(-0.96*s/h)). Uncoated, outer layer only.

All lengths mm. No I/O, no toolchain.
"""
from __future__ import annotations

import functools
import math

try:
    import numpy as np
    import scipy.sparse as sp
    import scipy.sparse.linalg as spla
    SOLVER_OK = True
except ImportError:  # pragma: no cover - requirements.lock always has both
    SOLVER_OK = False

# Copper foil finished thickness by weight (mm) - JLC: 1 oz ~= 0.035, 0.5 oz ~= 0.0175.
CU_OZ_MM = {1.0: 0.035, 0.5: 0.0175, 2.0: 0.070}

# JLC's solder-mask coating as its calculator assumes it (jlcpcb.com/impedance,
# "Coating Above Substrate C1: 1.2mil, Coating Above Trace C2: 0.6mil,
# Coating Between Traces C3: 1.2mil, Coating Dielectric CEr: 3.8").
MIL = 0.0254
JLC_MASK = {"c1": 1.2 * MIL, "c2": 0.6 * MIL, "er": 3.8}


def default_method() -> str:
    return "field" if SOLVER_OK else "closed_form"


# ================================================================ closed form

def microstrip_z0_closed_form(w: float, h: float, t: float, er: float) -> float:
    """Single-ended surface-microstrip Z0 (ohms), IPC-2141A. w,h,t in mm."""
    if w <= 0 or h <= 0:
        raise ValueError("w and h must be positive")
    return (87.0 / math.sqrt(er + 1.41)) * math.log(5.98 * h / (0.8 * w + t))


def _zdiff(w: float, s: float, h: float, t: float, er: float) -> float:
    """Closed-form edge-coupled differential microstrip Zdiff (ohms)."""
    return 2.0 * microstrip_z0_closed_form(w, h, t, er) * (1.0 - 0.48 * math.exp(-0.96 * s / h))


# ============================================================ 2D field solver
#
# Quasi-static TEM finite-volume solve on a graded tensor grid. Reference
# plane at y=0, dielectric slabs stacked upward, rectangular conductors,
# rectangular dielectric overrides (the mask coating), and either an upper
# reference plane (stripline) or a far grounded lid (microstrip). Side walls
# are Neumann. Every node-to-node edge is a conductance eps*dual_len/len with
# cell-constant eps, so the discrete energy sum g*dphi^2 at 1 V is C/eps0.
# The discrete solve minimises that energy over a smaller function space, so
# C comes out high and Z low; RICHARDSON corrects the leading term from two
# grids (h and h/2) - measured, not assumed, in tests/test_impedance.py.

EPS0 = 8.8541878128e-12        # F/m
C0 = 299792458.0               # m/s
LID_FACTOR = 30.0              # microstrip lid height / structure height
SIDE_FACTOR = 30.0             # side-wall distance / max(structure height, span)
GROW = 1.3                     # neighbouring-cell size ratio
DMIN_DIV = 6.0                 # finest cell = min(width, gap, dielectric) / DMIN_DIV;
                               # thinner layers (copper, mask) are one cell thick
RICHARDSON = True              # extrapolate from the grid and its half


def _axis(breaks, dmin: float, dmax: float, grow: float):
    """Grid lines through every breakpoint, dmin next to each, graded by
    `grow` toward the middle of each span and capped at dmax."""
    b = np.unique(np.round(np.asarray(breaks, float), 9))
    pts = [b[0]]
    for a, c in zip(b[:-1], b[1:]):
        half, x, d = [], 0.0, dmin
        while x + d < (c - a) / 2:
            x += d
            half.append(x)
            d = min(d * grow, dmax)
        pts += [a + v for v in half] + [(a + c) / 2] + [c - v for v in half] + [c]
    return np.unique(np.round(np.asarray(pts), 9))


def _energy(xs, ys, eps_cell, fixed, volts):
    """sum g*dphi^2 (C/eps0 x sum V^2) for one excitation. A list of
    excitations shares the one factorisation and gives the matrix of
    sum g*dphi_i*dphi_j."""
    many = isinstance(volts, list)
    nx, ny = len(xs), len(ys)
    dx, dy = np.diff(xs), np.diff(ys)
    idx = np.arange(nx * ny).reshape(ny, nx)
    # horizontal edge (i,j)-(i+1,j): cells below (j-1) and above (j)
    epad = np.zeros((ny + 1, nx - 1))
    epad[1:-1, :] = eps_cell
    hpad = np.zeros(ny + 1)
    hpad[1:-1] = dy
    gh = (epad[:-1] * hpad[:-1, None] + epad[1:] * hpad[1:, None]) / (2 * dx[None, :])
    # vertical edge (i,j)-(i,j+1): cells left (i-1) and right (i)
    epv = np.zeros((ny - 1, nx + 1))
    epv[:, 1:-1] = eps_cell
    wpad = np.zeros(nx + 1)
    wpad[1:-1] = dx
    gv = (epv[:, :-1] * wpad[None, :-1] + epv[:, 1:] * wpad[None, 1:]) / (2 * dy[:, None])
    a = np.concatenate([idx[:, :-1].ravel(), idx[:-1, :].ravel()])
    b = np.concatenate([idx[:, 1:].ravel(), idx[1:, :].ravel()])
    g = np.concatenate([gh.ravel(), gv.ravel()])
    n = nx * ny
    lap = sp.coo_matrix((np.concatenate([-g, -g, g, g]),
                         (np.concatenate([a, b, a, b]), np.concatenate([b, a, a, b]))),
                        shape=(n, n)).tocsr()
    fx = fixed.ravel()
    free = ~fx
    if many:
        phi = np.stack([np.where(fx, v.ravel(), 0.0) for v in volts], axis=1)
        rhs = -(lap[free][:, fx] @ phi[fx])
        phi[free] = spla.splu(lap[free][:, free].tocsc(), permc_spec="MMD_AT_PLUS_A").solve(rhs)
        d = phi[a] - phi[b]
        return d.T @ (g[:, None] * d)
    phi = np.where(fx, volts.ravel(), 0.0)
    rhs = -(lap[free][:, fx] @ phi[fx])
    phi[free] = spla.spsolve(lap[free][:, free].tocsc(), rhs, permc_spec="MMD_AT_PLUS_A")
    return float(np.sum(g * (phi[a] - phi[b]) ** 2))


def _section_once(conductors, slabs, masks, top_plane, excite, refine, full=False):
    """(C, C_air) in eps0-units per line for one grid resolution. full=True
    meshes both sides of x=0 for a section with no mirror symmetry (two
    lines of different widths, or on different layers); excite is then a list
    of excitations and each result the matrix of their energies, Vi' C Vj.

    Every cross-section here is mirror-symmetric about x=0 (_traces), so only
    x >= 0 is meshed: the mirror plane is Neumann for a single trace or the
    even mode and a 0 V wall for the odd mode (+1/-1). Half the nodes, and
    the energy of the full section is twice the half's."""
    odd = not full and len(excite) == 2 and excite[0] == -excite[1]
    struct = max([s[1] for s in slabs] + [c[3] for c in conductors]
                 + [m[3] for m in masks])
    ytop = top_plane if top_plane is not None else struct * LID_FACTOR
    span = max(max(abs(c[0]), abs(c[1])) for c in conductors) * 2
    side = SIDE_FACTOR * max(top_plane or struct, span) + span / 2
    feat = [c[1] - c[0] for c in conductors] + [s[1] - s[0] for s in slabs]
    xe = sorted({x for c in conductors for x in c[:2]})
    feat += [b - a for a, b in zip(xe[:-1], xe[1:])]
    dmin = min(f for f in feat if f > 1e-9) / (DMIN_DIV * refine)
    grow = GROW ** (1.0 / refine)
    x_lo = -side if full else 0.0
    xb = [x_lo, 0.0, side] + xe + [x for m in masks for x in m[:2]]
    yb = [0.0, ytop] + [y for s in slabs for y in s[:2]] \
        + [y for c in conductors for y in c[2:]] + [y for m in masks for y in m[2:]]
    xs = _axis([x for x in xb if x_lo <= x <= side], dmin, side / 10, grow)
    ys = _axis([y for y in yb if 0.0 <= y <= ytop], dmin, ytop / 10, grow)
    xm, ym = (xs[:-1] + xs[1:]) / 2, (ys[:-1] + ys[1:]) / 2
    eps = np.ones((len(ym), len(xm)))
    for y0, y1, er in slabs:
        eps[(ym > y0) & (ym < y1), :] = er
    for x0, x1, y0, y1, er in masks:
        eps[np.ix_((ym > y0) & (ym < y1), (xm > x0) & (xm < x1))] = er
    gx, gy = np.meshgrid(xs, ys)
    fixed = (gy <= 1e-12) | (gy >= ytop - 1e-12)
    if odd:
        fixed |= gx <= 1e-12
    tol = 1e-9
    if full:
        volts = [np.zeros_like(gx) for _ in excite]
        for i, (x0, x1, y0, y1) in enumerate(conductors):
            inside = (gx >= x0 - tol) & (gx <= x1 + tol) & (gy >= y0 - tol) & (gy <= y1 + tol)
            fixed |= inside
            for v, ex in zip(volts, excite):
                v[inside] = ex[i]
        return (_energy(xs, ys, eps, fixed, volts),
                _energy(xs, ys, np.ones_like(eps), fixed, volts))
    volts = np.zeros_like(gx)
    for (x0, x1, y0, y1), v in zip(conductors, excite):
        if x1 <= tol:
            continue  # the mirrored half
        inside = (gx >= x0 - tol) & (gx <= x1 + tol) & (gy >= y0 - tol) & (gy <= y1 + tol)
        fixed |= inside
        volts[inside] = v
    nv = sum(v * v for v in excite) / 2.0
    return (_energy(xs, ys, eps, fixed, volts) / nv,
            _energy(xs, ys, np.ones_like(eps), fixed, volts) / nv)


@functools.lru_cache(maxsize=4096)
def _section(conductors, slabs, masks, top_plane, excite):
    """Per-line (Z, eps_eff) for one cross-section. Tuple args (cacheable)."""
    c1, a1 = _section_once(conductors, slabs, masks, top_plane, excite, 1)
    if RICHARDSON:
        c2, a2 = _section_once(conductors, slabs, masks, top_plane, excite, 2)
        c1, a1 = 2 * c2 - c1, 2 * a2 - a1
    return 1.0 / (C0 * EPS0 * math.sqrt(c1 * a1)), c1 / a1


def _r(v: float) -> float:
    return round(float(v), 7)


def _traces(w: float, s: float | None, y0: float, t: float):
    if s is None:
        return ((_r(-w / 2), _r(w / 2), _r(y0), _r(y0 + t)),)
    return ((_r(-s / 2 - w), _r(-s / 2), _r(y0), _r(y0 + t)),
            (_r(s / 2), _r(s / 2 + w), _r(y0), _r(y0 + t)))


def _result(conductors, slabs, masks, top_plane, even: bool) -> dict:
    if len(conductors) == 1:
        z, ee = _section(conductors, slabs, masks, top_plane, (1.0,))
        return {"z0": z, "eps_eff": ee}
    zo, eo = _section(conductors, slabs, masks, top_plane, (1.0, -1.0))
    out = {"zdiff": 2 * zo, "zodd": zo, "eps_eff_odd": eo}
    if even:
        ze, ee = _section(conductors, slabs, masks, top_plane, (1.0, 1.0))
        out.update(zeven=ze, zcommon=ze / 2, eps_eff_even=ee)
    return out


def field_microstrip(w: float, h: float, t: float, er: float, s: float | None = None,
                     mask: dict | None = JLC_MASK, even: bool = False) -> dict:
    """Outer-layer (coated) microstrip, single (s=None) or edge-coupled pair
    with edge gap s (odd mode; even=True adds the even/common mode).
    mask: {c1: on substrate, c2: on trace, er} or None for bare copper."""
    if w <= 0 or h <= 0 or (s is not None and s <= 0):
        raise ValueError("w, h (and s) must be positive")
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    cond = _traces(w, s, h, t)
    masks = ()
    if mask:
        c1, c2, mer = float(mask["c1"]), float(mask["c2"]), float(mask["er"])
        # substrate coating everywhere, plus a conformal cap c2 thick over
        # each trace's top and sides (JLC's C1/C2/C3 model with C3 = C1)
        masks = ((-1e3, 1e3, _r(h), _r(h + c1), mer),) + tuple(
            (_r(x0 - c2), _r(x1 + c2), _r(h), _r(h + t + c2), mer)
            for x0, x1, _, _ in cond)
    return _result(cond, ((0.0, _r(h), float(er)),), masks, None, even)


def field_cpwg(w: float, g: float, h: float, t: float, er: float,
               ground_w: float | None = None, mask: dict | None = None) -> dict:
    """Grounded coplanar waveguide on an outer layer: a w-wide strip with a
    coplanar ground ground_w wide (default 5 w, and at least 1 mm) g away
    on each side, over the reference plane h below. The coplanar grounds
    are conductors held at 0 V with the plane. mask as field_microstrip
    (None for bare copper, the usual RF opening)."""
    if w <= 0 or g <= 0 or h <= 0:
        raise ValueError("w, g and h must be positive")
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    gw = ground_w or max(5 * w, 1.0)
    a, b = w / 2, w / 2 + g
    cond = ((_r(-b - gw), _r(-b), _r(h), _r(h + t)),
            (_r(-a), _r(a), _r(h), _r(h + t)),
            (_r(b), _r(b + gw), _r(h), _r(h + t)))
    masks = ()
    if mask:
        c1, c2, mer = float(mask["c1"]), float(mask["c2"]), float(mask["er"])
        masks = ((-1e3, 1e3, _r(h), _r(h + c1), mer),) + tuple(
            (_r(x0 - c2), _r(x1 + c2), _r(h), _r(h + t + c2), mer) for x0, x1, _, _ in cond)
    z, ee = _section(cond, ((0.0, _r(h), float(er)),), masks, None, (0.0, 1.0, 0.0))
    return {"z0": z, "eps_eff": ee}


def stripline_sides(up: tuple, dn: tuple) -> tuple[tuple[float, float], tuple[float, float]]:
    """((h_base, er_base), (h_fill, er_fill)) of an inner trace from its two
    neighbouring dielectrics, each (height, epsilon_r, kind) with kind "core",
    "prepreg" or "" (#663). A core is bought with copper on its faces, so the
    trace was etched on the CORE side: h_base is the core, whichever is
    thicker. Two cores (OSH Park 6L calls its 0.93 mm centre a core too): the
    thinner, since a laminate between two cores holds a bonding prepreg and
    the thin 2113 is the one carrying the copper; OSH Park's own table agrees
    within ~3 % this way and ~11 % the other. No core on either side: the
    thicker, the old convention."""
    cu, cd = up[2] == "core", dn[2] == "core"
    if cu != cd:
        base, fill = (up, dn) if cu else (dn, up)
    else:
        thick, thin = sorted([up, dn], key=lambda x: x[0], reverse=True)
        base, fill = (thin, thick) if cu else (thick, thin)
    return (base[0], base[1]), (fill[0], fill[1])


def field_stripline(w: float, h_base: float, h_fill: float, t: float,
                    er_base: float, er_fill: float, s: float | None = None,
                    even: bool = False) -> dict:
    """Inner-layer asymmetric stripline. The trace sits on the dielectric it
    was etched on (h_base, er_base - the core) and is embedded in the one
    pressed over it (h_fill, er_fill - prepreg, measured from the trace's base
    to the far plane, so the trace top clears that plane by h_fill - t)."""
    if w <= 0 or h_base <= 0 or h_fill <= t or (s is not None and s <= 0):
        raise ValueError("w, h_base, s must be positive and h_fill > t")
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    slabs = ((0.0, _r(h_base), float(er_base)),
             (_r(h_base), _r(h_base + h_fill), float(er_fill)))
    return _result(_traces(w, s, h_base, t), slabs, (), _r(h_base + h_fill), even)


def _pair_traces(w1: float, w2: float, s: float, y0: float, t: float):
    return ((_r(-s / 2 - w1), _r(-s / 2), _r(y0), _r(y0 + t)),
            (_r(s / 2), _r(s / 2 + w2), _r(y0), _r(y0 + t)))


def _lc_unequal(cond, slabs, masks, top_plane) -> dict:
    """2x2 Maxwell C and L (F/m, H/m) of two lines with no mirror symmetry."""
    def solve(refine):
        return _section_once(cond, slabs, masks, top_plane, [(1.0, 0.0), (0.0, 1.0)],
                             refine, full=True)
    c, a = solve(1)
    if RICHARDSON:
        c2, a2 = solve(2)
        c, a = 2 * c2 - c, 2 * a2 - a
    return _lc_from_caps(*((float(m[0, 0]), float(m[1, 1]), float(m[0, 1])) for m in (c, a)))


def _lc_from_caps(c, a) -> dict:
    """(c11, c22, c12) of the section and of the same section in air, in eps0
    units, to matrices: L = mu0 eps0 inv(C_air), so L and C share the solve."""
    det = a[0] * a[1] - a[2] * a[2]
    k = 1.0 / (C0 * C0 * EPS0)
    return {"C": [[EPS0 * c[0], EPS0 * c[2]], [EPS0 * c[2], EPS0 * c[1]]],
            "L": [[k * a[1] / det, -k * a[2] / det], [-k * a[2] / det, k * a[0] / det]]}


def lc_from_modes(res: dict) -> dict:
    """2x2 L, C (H/m, F/m, Maxwell: C12 < 0) of two identical lines from an
    even=True field solve, with the same mode-to-capacitance step as coupling()."""
    def caps(z, ee):
        cc = math.sqrt(ee) / (C0 * z) / EPS0
        return cc, cc / ee
    co, ao = caps(res["zodd"], res["eps_eff_odd"])
    ce, ae = caps(res["zeven"], res["eps_eff_even"])
    c11, a11 = (co + ce) / 2.0, (ao + ae) / 2.0
    return _lc_from_caps((c11, c11, (ce - co) / 2.0), (a11, a11, (ae - ao) / 2.0))


def lc_microstrip(w1: float, w2: float, s: float, h: float, t: float, er: float,
                  mask: dict | None = JLC_MASK) -> dict:
    """2x2 L, C per metre of two edge-coupled outer-layer lines, gap s."""
    if abs(w1 - w2) < 1e-6:
        return lc_from_modes(field_microstrip(w1, h, t, er, s, mask, even=True))
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    cond = _pair_traces(w1, w2, s, h, t)
    masks = ()
    if mask:
        c1, c2, mer = float(mask["c1"]), float(mask["c2"]), float(mask["er"])
        masks = ((-1e3, 1e3, _r(h), _r(h + c1), mer),) + tuple(
            (_r(x0 - c2), _r(x1 + c2), _r(h), _r(h + t + c2), mer) for x0, x1, _, _ in cond)
    return _lc_unequal(cond, ((0.0, _r(h), float(er)),), masks, None)


def lc_stripline(w1: float, w2: float, s: float, h_base: float, h_fill: float, t: float,
                 er_base: float, er_fill: float) -> dict:
    """2x2 L, C per metre of two edge-coupled inner-layer lines, gap s."""
    if abs(w1 - w2) < 1e-6:
        return lc_from_modes(field_stripline(w1, h_base, h_fill, t, er_base, er_fill, s, even=True))
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    slabs = ((0.0, _r(h_base), float(er_base)),
             (_r(h_base), _r(h_base + h_fill), float(er_fill)))
    return _lc_unequal(_pair_traces(w1, w2, s, h_base, t), slabs, (), _r(h_base + h_fill))


@functools.lru_cache(maxsize=4096)
def lc_layers(w1: float, y1: float, w2: float, y2: float, offset: float, t1: float,
              t2: float, slabs: tuple, top_plane: float | None,
              mask: tuple | None = None) -> dict:
    """2x2 L, C per metre of two lines, centres `offset` apart in plan: on
    different layers (0 = one straight over the other) or side by side on one.
    The reference plane is
    y = 0; y1 and y2 are the undersides of the two traces; slabs is
    ((y0, y1, er), ...) from the plane up, top_plane the second plane's height
    or None for air above the last slab. mask is (c1, c2, er) as JLC_MASK, laid
    over a trace that stands on the last slab with air above."""
    for w, y, t in ((w1, y1, t1), (w2, y2, t2)):
        if w <= 0 or t <= 0 or y <= 0 or (top_plane is not None and y + t >= top_plane):
            raise ValueError("a trace must have a width and stand clear of both planes")
    (lo, lt), (hi, _) = sorted(((y1, t1), (y2, t2)))
    if hi - lo - lt <= 0 and abs(offset) - (w1 + w2) / 2 <= 1e-6:
        raise ValueError("the two traces touch")
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    # x = 0 midway between the outer edges, so both side walls stand as far off
    a0, a1, b0, b1 = -w1 / 2, w1 / 2, offset - w2 / 2, offset + w2 / 2
    mid = (min(a0, b0) + max(a1, b1)) / 2
    cond = ((_r(a0 - mid), _r(a1 - mid), _r(y1), _r(y1 + t1)),
            (_r(b0 - mid), _r(b1 - mid), _r(y2), _r(y2 + t2)))
    return _lc_unequal(cond, tuple((_r(a), _r(b), float(e)) for a, b, e in slabs),
                       _laid_mask(cond, slabs, top_plane, mask),
                       None if top_plane is None else _r(top_plane))


def line_layers(w: float, y: float, t: float, slabs: tuple, top_plane: float | None,
                mask: tuple | None = None) -> dict:
    """{z0, eps_eff} of one line in the section lc_layers describes."""
    if w <= 0 or t <= 0 or y <= 0 or (top_plane is not None and y + t >= top_plane):
        raise ValueError("a trace must have a width and stand clear of both planes")
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    cond = ((_r(-w / 2), _r(w / 2), _r(y), _r(y + t)),)
    return _result(cond, tuple((_r(a), _r(b), float(e)) for a, b, e in slabs),
                   _laid_mask(cond, slabs, top_plane, mask),
                   None if top_plane is None else _r(top_plane), False)


def _laid_mask(cond, slabs, top_plane, mask) -> tuple:
    """The solder mask over the traces that stand on the last slab in air."""
    if not mask or top_plane is not None:
        return ()
    c1, c2, mer = mask
    surface = max(s[1] for s in slabs)
    return ((-1e3, 1e3, _r(surface), _r(surface + c1), mer),) + tuple(
        (_r(x0 - c2), _r(x1 + c2), _r(surface), _r(yt + c2), mer)
        for x0, x1, yb, yt in cond if yb >= surface - 1e-6)


@functools.lru_cache(maxsize=4096)
def pair_coupling(lines: tuple, slabs: tuple, top_plane: float | None,
                  mask: tuple | None = None, fine: bool = True) -> dict:
    """What one differential pair puts on another, from one field solve of all
    four wires. lines is ((centre x, width, underside y, thickness), ...) for
    A+, A-, B+, B-; the rest is as lc_layers. With each pair driven in its
    differential mode and matched in its own Zdiff,
        kn = (Cm Z + Lm / Z) / 2     kf = (Cm Z - Lm / Z) / 2     (s/m, signed)
    where Cm, Lm are the mutual C and L between the two differential modes and
    Z = sqrt(Za Zb). At w rad/s a run of length l then couples w kf l forward,
    and w kn l backward until it saturates at kn over the mean delay `tpd` (`sat`).

    The four wires are solved together because each pair's own wires carry
    most of the return: adding up four two-wire solves reads a pair 0.2 mm
    away 13 dB too high at the far end. fine=False solves one grid, not two:
    within about 0.5 dB of the finer answer (Z 4 % low) in a fifth of the time."""
    if not SOLVER_OK:
        raise RuntimeError("field solver needs numpy + scipy")
    lo = min(x - w / 2 for x, w, _, _ in lines)
    mid = (lo + max(x + w / 2 for x, w, _, _ in lines)) / 2
    cond = tuple((_r(x - w / 2 - mid), _r(x + w / 2 - mid), _r(y), _r(y + t))
                 for x, w, y, t in lines)
    for i, a in enumerate(cond):
        if a[1] <= a[0] or a[2] <= 0 or (top_plane is not None and a[3] >= top_plane):
            raise ValueError("a trace must have a width and stand clear of both planes")
        for b in cond[:i]:
            if a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]:
                raise ValueError("two traces touch")
    unit = [tuple(float(i == j) for j in range(4)) for i in range(4)]
    dielectric = tuple((_r(a), _r(b), float(e)) for a, b, e in slabs)
    masks = _laid_mask(cond, slabs, top_plane, mask)
    top = None if top_plane is None else _r(top_plane)
    c, air = _section_once(cond, dielectric, masks, top, unit, 1, full=True)
    if RICHARDSON and fine:
        c2, air2 = _section_once(cond, dielectric, masks, top, unit, 2, full=True)
        c, air = 2 * c2 - c, 2 * air2 - air
    c, ind = c * EPS0, np.linalg.inv(air) / (C0 * C0 * EPS0)
    a, b = np.array([1.0, -1, 0, 0]), np.array([0, 0, 1.0, -1])
    ca, cb, cm = a @ c @ a / 4, b @ c @ b / 4, -(a @ c @ b) / 4
    la, lb, lm = a @ ind @ a, b @ ind @ b, a @ ind @ b
    za, zb = math.sqrt(la / ca), math.sqrt(lb / cb)
    z = math.sqrt(za * zb)
    kn, kf = (cm * z + lm / z) / 2, (cm * z - lm / z) / 2
    tpd = (math.sqrt(la * ca) + math.sqrt(lb * cb)) / 2
    return {"za": za, "zb": zb, "kn": float(kn), "kf": float(kf), "tpd": float(tpd),
            "sat": float(abs(kn) / tpd)}


# ============================================================ public helpers

def microstrip_z0(w: float, h: float, t: float, er: float, method: str | None = None,
                  mask: dict | None = JLC_MASK) -> float:
    """Single-ended outer-layer Z0 (ohms). w,h,t in mm."""
    if (method or default_method()) == "closed_form":
        return microstrip_z0_closed_form(w, h, t, er)
    return field_microstrip(w, h, t, er, None, mask)["z0"]


def zdiff(w: float, s: float, h: float, t: float, er: float, method: str | None = None,
          mask: dict | None = JLC_MASK) -> float:
    """Edge-coupled differential outer-layer Zdiff (ohms); s = edge gap."""
    if (method or default_method()) == "closed_form":
        return _zdiff(w, s, h, t, er)
    return field_microstrip(w, h, t, er, s, mask)["zdiff"]


def coupling(res: dict) -> dict:
    """Crosstalk coefficients of two identical edge-coupled lines from an
    even=True field solve (field_microstrip / field_stripline with s and
    even=True). Each mode's per-line C and C_air come back out of its Z and
    eps_eff (Z = 1/(c0*sqrt(C*C_air)), eps_eff = C/C_air), and
        kC = Cm/C = (C_odd - C_even) / (C_odd + C_even)
        kL = Lm/L = (Ca_odd - Ca_even) / (Ca_odd + Ca_even)   (L = 1/(c0^2 Ca))
    Bogatin's near- and far-end coefficients (Signal and Power Integrity -
    Simplified, ch. 10) follow: kb = (kC + kL)/4 is the saturated NEXT as a
    fraction of the aggressor's step; kf = (kC - kL)/2 is the FEXT per unit of
    coupled delay over rise time, FEXT = kf * (Len / v) / t_r. In a homogeneous
    dielectric (stripline) kC = kL and kf = 0."""
    def caps(z, ee):
        c = math.sqrt(ee) / (C0 * z)
        return c, c / ee
    co, cao = caps(res["zodd"], res["eps_eff_odd"])
    ce, cae = caps(res["zeven"], res["eps_eff_even"])
    kc = (co - ce) / (co + ce)
    kl = (cao - cae) / (cao + cae)
    return {"kC": kc, "kL": kl, "kb": (kc + kl) / 4.0, "kf": (kc - kl) / 2.0}


def coupling_lc(lc: dict, aggressor: int = 0) -> dict:
    """coupling() for two lines that needn't be alike, from their 2x2 L and C.
    With the victim (2) and the aggressor (1) each matched in its own Z, a step
    travelling on 1 injects Cm dV/dt and (Lm / Z1) dV/dt per length into 2:
        kb = (Cm Z2 + Lm / Z1) / (2 (1/v1 + 1/v2))
        kf = (v1 / 2) (Cm Z2 - Lm / Z1)
    used as coupling()'s are. For identical lines these are (kC + kL) / 4 and
    (kC - kL) / 2."""
    i, j = (0, 1) if aggressor == 0 else (1, 0)
    li, lj, ci, cj = lc["L"][i][i], lc["L"][j][j], lc["C"][i][i], lc["C"][j][j]
    cm, lm = -lc["C"][0][1], lc["L"][0][1]
    zi, zj = math.sqrt(li / ci), math.sqrt(lj / cj)
    si, sj = math.sqrt(li * ci), math.sqrt(lj * cj)     # s/m
    return {"kb": (cm * zj + lm / zi) / (2.0 * (si + sj)),
            "kf": (cm * zj - lm / zi) / (2.0 * si)}


def _bisect(f, lo: float, hi: float, tol: float = 1e-4) -> float:
    flo = f(lo)
    if flo * f(hi) > 0:  # target unreachable in range: clamp to nearer endpoint
        return lo if abs(flo) < abs(f(hi)) else hi
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if flo * f(mid) <= 0:
            hi = mid
        else:
            lo, flo = mid, f(mid)
        if hi - lo < tol:
            break
    return 0.5 * (lo + hi)


def _secant_log(z_of, target: float, x0: float, lo: float, hi: float,
                rel: float = 1e-4) -> float:
    """Solve z_of(x) == target for a monotonic decreasing z, secant in
    log-log space from the closed-form guess x0 (each z_of is a field solve,
    so this converges in ~4 solves where bisection would take ~15)."""
    x0 = min(max(x0, lo), hi)
    x1 = min(max(x0 * 1.1, lo), hi)
    if x1 == x0:
        x1 = x0 * 0.9
    f0 = math.log(z_of(x0) / target)
    f1 = math.log(z_of(x1) / target)
    for _ in range(30):
        if f1 == f0:
            break
        x2 = math.exp(math.log(x1) - f1 * (math.log(x1) - math.log(x0)) / (f1 - f0))
        x2 = min(max(x2, lo), hi)
        x0, f0, x1 = x1, f1, x2
        f1 = math.log(z_of(x1) / target)
        if abs(f1) < 1e-5 or abs(x1 - x0) <= rel * x1 or (x1 in (lo, hi) and x0 in (lo, hi)):
            break
    return x1


def solve_width(z0_target: float, h: float, t: float, er: float,
                lo: float = 0.02, hi: float = 20.0, tol: float = 1e-4,
                method: str | None = None, mask: dict | None = JLC_MASK) -> float:
    """Trace width (mm) whose single-ended outer Z0 == z0_target.

    Out of reach within [lo, hi]: clamps to the nearer endpoint rather than
    raise (callers want a usable width)."""
    cf = functools.partial(microstrip_z0_closed_form, h=h, t=t, er=er)
    w_cf = _bisect(lambda w: cf(w) - z0_target, lo, hi, tol)
    if (method or default_method()) == "closed_form":
        return w_cf
    hi = min(hi, 30 * h)
    return _secant_log(lambda w: microstrip_z0(w, h, t, er, "field", mask),
                       z0_target, w_cf, lo, hi)


def diff_pair(zdiff_target: float, h: float, t: float, er: float,
              width: float | None = None, gap: float | None = None,
              method: str | None = None, mask: dict | None = JLC_MASK) -> tuple[float, float]:
    """(width, gap) mm for an edge-coupled differential outer-layer pair.

    Real pairs are drawn tightly coupled (small gap for noise immunity), so the
    default pins a manufacturable gap = clamp(h, 0.13, 0.30) mm and solves the
    width for the target - NOT the loosely-coupled "width for Z0=Zdiff/2, huge
    gap" solution, which is impedance-valid but nobody routes it. Pin `width`
    to solve the gap instead, or pin `gap` to solve the width explicitly.
    """
    field = (method or default_method()) == "field"
    if width is not None and gap is None:
        smin, smax = max(h * 0.1, 0.05), h * 5.0
        s = _bisect(lambda ss: _zdiff(width, ss, h, t, er) - zdiff_target, smin, smax)
        if field:  # Zdiff grows with the gap
            s = _secant_log(lambda ss: 1.0 / zdiff(width, ss, h, t, er, "field", mask),
                            1.0 / zdiff_target, s, smin, smax)
        return round(width, 4), round(s, 4)
    s = gap if gap is not None else min(max(h, 0.13), 0.30)
    w = _bisect(lambda ww: _zdiff(ww, s, h, t, er) - zdiff_target, 0.05, 5.0)
    if field:
        w = _secant_log(lambda ww: zdiff(ww, s, h, t, er, "field", mask),
                        zdiff_target, w, 0.02, 5.0)
    return round(w, 4), round(s, 4)


def diff_pair_at_pitch(zdiff_target: float, h: float, t: float, er: float,
                       pitch: float) -> tuple[float, float]:
    """diff_pair with the pair held at a centre-to-centre `pitch`: the gap is
    what the width leaves of it (0.05 mm at least), so a wider pitch asks for
    a wider track."""
    w, s = diff_pair(zdiff_target, h, t, er)
    for _ in range(8):
        s = max(pitch - w, 0.05)
        w, s = diff_pair(zdiff_target, h, t, er, gap=s)
    return w, s


def is_edge_gap(pitch: float, width: float) -> bool:
    """True when a pair's `pitch` can't be centre to centre: at or under the
    solved track width the two tracks would touch, so somebody wrote the
    edge-to-edge gap."""
    return pitch <= width


def pitch_problem(dp: dict, width: float, gap: float) -> str | None:
    """What is wrong with a diff_pairs entry's `gap_mm` (centre to centre)
    against the pair's solved outer width and edge gap, or None (#1986).
    Under width + gap the pair is drawn closer than the diff_pair_gap minimum
    rules_gen writes; short by less than 10 % of the gap is let pass. A pair
    pinned to inner `layers` only is left out: its geometry is another."""
    if dp.get("gap_mm") is None:
        return None
    layers = dp.get("layers") or ["F.Cu"]
    pitch, want = float(dp["gap_mm"]), width + gap
    if pitch >= want - 0.1 * gap or all(ly.startswith("In") for ly in layers):
        return None
    text = (f"diff pair {dp['p']}/{dp['n']}: gap_mm {pitch:g} is centre to centre, but the "
            f"pair solves to {width:.4f} mm tracks with a {gap:.4f} mm edge gap "
            f"(the .kicad_dru diff_pair_gap minimum)")
    if is_edge_gap(pitch, width):
        text += ("; no pitch is that small, so it reads as an edge-to-edge gap "
                 "and routing ignores it")
    else:
        text += (f"; a {pitch:g} mm pitch draws the pair closer than that "
                 "minimum")
    return text + f". Write gap_mm {want:.4f}, or leave it out"


def geometry_for(profile: dict, h: float, er: float, cu_oz: float = 1.0,
                 method: str | None = None) -> dict:
    """Resolve one impedance profile against a physical stackup gap.

    profile: {impedance_ohm, kind: "single"|"diff", [width_mm]}. Returns the
    profile augmented with computed width_mm (+ gap_mm for diff).
    """
    t = CU_OZ_MM.get(cu_oz, 0.035)
    z = float(profile["impedance_ohm"])
    out = dict(profile)
    if profile.get("kind") == "diff":
        w, s = diff_pair(z, h, t, er, profile.get("width_mm"), method=method)
        out["width_mm"], out["gap_mm"] = w, s
    else:
        out["width_mm"] = round(solve_width(z, h, t, er, method=method), 4)
    return out


def solver_status() -> dict:
    """check_env probe: solve Cohn's exact symmetric stripline and report the
    error. ok iff numpy+scipy import and the error is under 1%."""
    if not SOLVER_OK:
        return {"ok": False, "detail": "numpy/scipy not importable"}
    from scipy.special import ellipk
    w, b, er, t = 0.2, 0.5, 4.3, 0.001
    k = 1.0 / math.cosh(math.pi * w / (2 * b))
    exact = 30 * math.pi / math.sqrt(er) * ellipk(k * k) / ellipk(1 - k * k)
    got = field_stripline(w, (b - t) / 2, (b + t) / 2, t, er, er)["z0"]
    err = abs(got - exact) / exact * 100
    return {"ok": err < 1.0, "z0": round(got, 3), "exact": round(exact, 3),
            "err_pct": round(err, 3)}
