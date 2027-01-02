"""Every calc against a published worked example (or a hand check where the
source prints formulas only). Revisions are pinned: a later data sheet may
renumber equations."""
import json
import math

import pytest

from eng import calcs
from eng.units import e_nearest, e_series, num, parse_value


def approx(x, rel=0.01):
    return pytest.approx(x, rel=rel)


# -- TI TPS54331 data sheet SLVS839H, 8.2 (28 V -> 3.3 V 3 A, 570 kHz) -----

TPS = dict(vin_max=28, vout=3.3, iout=3, fsw=570e3)


def test_buck_tps54331_lmin():
    r = calcs.run("buck", dict(TPS, ripple=0.3))
    assert r["l_for_ripple_h"] == approx(5.7e-6)            # eq 8: 5.7 uH


def test_buck_tps54331_inductor_currents():
    # eq 9-11 with L = 6.8 uH derated to 80 %
    r = calcs.run("buck", dict(TPS, l=6.8e-6, l_derate=0.8))
    assert r["dil_a"] == approx(0.939)
    assert r["il_rms_a"] == approx(3.01)
    assert r["il_peak_a"] == approx(3.47)


def test_buck_tps54331_input_and_output_caps():
    r = calcs.run("buck", dict(TPS, l=6.8e-6, l_derate=0.8, cin=9.4e-6,
                               cin_esr=1e-3, fco=25e3))
    assert r["dv_in_v"] == approx(0.143)                    # eq 6: 143 mV
    assert r["cout_min_fco_f"] == approx(5.8e-6)            # eq 12: 5.8 uF


def test_buck_input_rms_is_worst_at_half_duty():
    r = calcs.run("buck", dict(vin_max=12, vin_min=4, vout=3.3, iout=3,
                               fsw=1e6))
    assert r["cin_irms_a"] == approx(1.5)                   # Iout / 2 (eq 7)


def test_comp_type2_tps54331():
    r = calcs.run("comp_type2", dict(fco=25e3, vout=3.3, cout=54e-6, pm=70,
                                     gm_ps=12, a_ea=800, roa=8e6, vref=0.8,
                                     pl_deg=-83.52))
    assert r["pb_deg"] == approx(63.52)
    assert r["fz_hz"] == approx(5883)
    assert r["fp_hz"] == approx(106200)
    assert r["rz_ohm"] == approx(29.2e3)
    assert r["cz_f"] == approx(928e-12)    # the sheet prints Fz 6010 by error
    assert r["cp_f"] == approx(51e-12)


def test_comp_type2_phase_loss_from_the_load():
    # PL = atan(2 pi fco ESR Co) - atan(2 pi fco Ro Co), Ro = 3.3 / 3 = 1.1
    r = calcs.run("comp_type2", dict(fco=25e3, vout=3.3, cout=54e-6, pm=70,
                                     gm_ps=12, a_ea=800, roa=8e6, vref=0.8,
                                     esr=0, iout=3))
    pl = -math.degrees(math.atan(2 * math.pi * 25e3 * 1.1 * 54e-6))
    assert pl == approx(-83.88, rel=1e-3)
    assert r["pb_deg"] == approx(70 - 90 - pl)
    with pytest.raises(ValueError):
        calcs.run("comp_type2", dict(fco=25e3, vout=3.3, cout=54e-6, pm=70,
                                     gm_ps=12, a_ea=800, roa=8e6, vref=0.8))


def test_fb_tps54331():
    r = calcs.run("fb", dict(vref=0.8, r_top="10.2k", vout=3.3))
    assert r["r_bot_for_vout_ohm"] == approx(3264)          # eq 4
    assert r["r_bot_e_ohm"] == 3240                          # E96
    assert r["vout_v"] == approx(3.31, rel=0.003)
    assert r["vout_min_v"] < r["vout_v"] < r["vout_max_v"]


def test_uvlo_round_trip():
    # TPS54331 eq 1-2 have no numeric example: the thresholds must come back
    th = calcs.run("uvlo", dict(ven=1.25, i_pull=1e-6, i_hys=3e-6,
                                vstart=6.5, vstop=5.5))
    assert th["r_top_ohm"] == approx(333.3e3)
    assert th["vstart_v"] == approx(6.5, rel=1e-9)
    assert th["vstop_v"] == approx(5.5, rel=1e-9)


def test_softstart():
    r = calcs.run("softstart", dict(css=10e-9, iss=2e-6, vref=0.8,
                                    cout=47e-6, vout=3.3))
    assert r["t_ss_s"] == approx(4e-3)                      # eq 3
    assert r["i_inrush_a"] == approx(47e-6 * 3.3 / 4e-3)


# -- TI SLVA372D (boost power stage): formulas only, checked by hand -------

def test_boost_slva372():
    r = calcs.run("boost", dict(vin_min=3.0, vout=5.0, iout=0.5, fsw=1e6,
                                eff=0.9, l=4.7e-6, ilim=2.0))
    d = 1 - 3.0 * 0.9 / 5.0                                  # eq 1: 0.46
    assert r["d"] == approx(d)
    dil = 3.0 * d / (1e6 * 4.7e-6)                           # eq 2
    assert r["dil_a"] == approx(dil)
    assert r["iout_max_a"] == approx((2.0 - dil / 2) * (1 - d))   # eq 3


# -- TI TPS61040 SLVS413L, eq 2, 3 and 7: one pulse of a fixed peak current ----

@pytest.mark.parametrize("vin", [2.4, 3.6, 4.2])
def test_pfm_boost_agrees_with_the_tps61040s_own_equations(vin):
    vout, iout, l, c, vd = 18, 0.02, 10e-6, 1e-6, 0.3
    r = calcs.run("pfm_boost", dict(vin=vin, vout=vout, iout=iout, l=l, cout=c,
                                    ipk=0.4, vd=vd))
    ip = 0.4 + vin / l * 100e-9                                      # eq 2
    fs = 2 * iout * (vout - vin + vd) / (ip ** 2 * l)                # eq 3
    dv = iout / c * (1 / fs - ip * l / (vout + vd - vin))            # eq 7
    assert r["il_peak_a"] == approx(ip, 0.02)
    assert r["fsw_hz"] == approx(fs, 0.05)
    # eq 7 takes evenly spaced pulses, so without the feed-forward capacitor
    assert r["ripple_pp_v"] == approx(dv, 0.05)


def test_pfm_boost_steps_by_little_more_than_its_ripple():
    """No loop to wait for: the next pulse comes when the output is low."""
    r = calcs.run("pfm_boost", dict(vin=3.6, vout=18, iout=0.01, i_lo=0.001,
                                    l=10e-6, cout=1e-6, ipk=0.4, r1=2.2e6,
                                    r2=160e3, cff=22e-12))
    assert 0 < r["step_dip_v"] < r["ripple_pp_v"]
    assert 0 < r["step_ovs_v"] < r["ripple_pp_v"]


def test_pfm_boost_needs_a_higher_output():
    with pytest.raises(ValueError):
        calcs.run("pfm_boost", dict(vin=5, vout=3.3, iout=0.01, l=10e-6,
                                    cout=1e-6, ipk=0.4))


# -- NXP UM10204 Rev 7.0, 7.1 ------------------------------------------------

def test_i2c_um10204():
    r = calcs.run("i2c", dict(vdd=5.5, cb=200e-12, khz=400, rp=2.2e3))
    assert r["rp_min_ohm"] == approx(1.7e3)                 # (5.5-0.4)/3 mA
    assert r["rp_max_ohm"] == approx(300e-9 / (0.8473 * 200e-12))
    assert r["rmin_headroom"] > 0          # 2k2 sinks under 3 mA
    assert r["rmax_headroom"] < 0          # but too slow for 200 pF at 400k


# -- ST AN2867 Rev 25, 3.3-3.4 -----------------------------------------------

def test_crystal_an2867():
    r = calcs.run("crystal", dict(cl=15e-12, cs=5e-12, c1=20e-12,
                                  c2=20e-12))
    assert r["c_each_f"] == approx(20e-12)                  # CL1 = CL2 = 20 pF
    assert r["cl_got_f"] == approx(15e-12)
    g = calcs.run("crystal", dict(cl=10e-12, cs=5e-12, f=8e6, esr=80,
                                  c0=5e-12, gm=5e-3))
    gmc = 4 * 80 * (2 * math.pi * 8e6) ** 2 * (15e-12) ** 2
    assert g["gm_crit_a_v"] == approx(gmc)
    assert g["gain_margin"] == approx(5e-3 / gmc)


# -- textbook ------------------------------------------------------------------

def test_cantilever_steel_beam():
    r = calcs.run("cantilever", dict(e=200e9, b=0.01, h=0.01, length=0.1,
                                     f=100, sigma_allow=250e6))
    assert r["deflection_m"] == approx(0.2e-3)
    assert r["stress_pa"] == approx(60e6)
    assert r["stress_headroom"] == approx(250 / 60 - 1)


def test_divider_and_rc():
    d = calcs.run("divider", dict(vin=5, r_top="10k", r_bot="10k",
                                  r_tol="1%"))
    assert d["vout_v"] == 2.5 and d["vout_min_v"] < 2.5 < d["vout_max_v"]
    rc = calcs.run("rc", dict(r="1k", c="1u", fraction=0.632))
    assert rc["fc_hz"] == approx(159.15)
    assert rc["t_s"] == approx(1e-3, rel=0.01)


def test_ntc_beta_model():
    r = calcs.run("ntc", dict(r25="10k", beta=3950, rbias="10k", vref=3.3,
                              t_lo=0, t_hi=50))
    assert r["v_25_v"] == approx(1.65)
    assert r["r_lo_ohm"] > 10e3 > r["r_hi_ohm"]


def test_fuse_rerate():
    r = calcs.run("fuse", dict(rating=2, iload=1.2, t_amb=70))
    assert r["i_allowed_a"] == approx(2 * 0.9 * 0.75)
    p = calcs.run("fuse", dict(rating=1.1, iload=0.5, t_amb=23,
                               kind="pptc"))
    assert p["headroom"] == approx(1.1 / (1.1 * 0.5) - 1)


# -- the registry and units ----------------------------------------------------

def test_every_calc_names_parent_and_source():
    for d in calcs.describe():
        assert d["parent"] and d["source"] and d["doc"], d["name"]


def test_run_rejects_unknown_and_missing_args():
    with pytest.raises(TypeError, match="unknown"):
        calcs.run("rc", dict(r=1, c=1, bogus=2))
    with pytest.raises(TypeError, match="missing"):
        calcs.run("rc", dict(r=1))
    with pytest.raises(KeyError):
        calcs.run("no_such_calc", {})


def test_run_json_round_trip():
    out = json.loads(calcs.run_json(json.dumps(
        {"calc": "rc", "args": {"r": "4k7", "c": "100n"}})))
    assert out["result"]["tau_s"] == approx(470e-6)
    bad = json.loads(calcs.run_json('{"calc": "rc", "args": {"r": 1}}'))
    assert "error" in bad


def test_units():
    assert parse_value("4k7") == 4700 and parse_value("2R2") == 2.2
    assert parse_value("10uH 8A") == pytest.approx(1e-5)
    assert num("1%") == 0.01 and num("570kHz") == 570e3 and num("20V") == 20
    assert len(e_series(96)) == 96 and len(e_series(24)) == 24
    assert e_nearest(3264, 96) == 3240 and e_nearest(4.6e3, 12) == 4.7e3


def test_ldo_junction_and_dropout():
    # hand check: Pd = (5 - 3.3) 0.3 = 0.51 W, Tj = 40 + 0.51 * 180 = 131.8 C
    r = calcs.run("ldo", dict(vin=5, vout=3.3, iout=0.3, theta_ja=180,
                              t_amb=40, vdrop=0.25))
    assert r["pd_w"] == approx(0.51)
    assert r["tj_c"] == approx(131.8)
    assert r["tj_headroom_c"] == approx(-6.8)
    assert r["dropout_headroom_v"] == approx(1.45)


def test_tvs_headrooms():
    # SMBJ5.0A on a 5.25 V USB rail before a 6.5 V-abs pin (Vc 9.2 V)
    r = calcs.run("tvs", dict(vwm=5.0, v_rail_max=5.25, vc=9.2, v_abs_max=6.5,
                              vbr_min=6.4))
    assert r["standoff_headroom_v"] == approx(-0.25)
    assert r["clamp_headroom_v"] == approx(-2.7)
    assert r["breakdown_headroom_v"] == approx(1.15)


def test_hotplug_rings_a_ceramic_input():
    # 5 V onto 10 uF through 0.6 uH, 0.1 ohm: zeta = 0.05 sqrt(10/0.6)
    # = 0.2041, overshoot exp(-pi 0.2041 / sqrt(1 - 0.0417)) = 0.5193,
    # peak 7.60 V against a 6.5 V-abs pin; zeta 0.5 needs 2 0.5 0.2449 - 0.1
    r = calcs.run("hotplug", dict(v=5.0, c=10e-6, v_abs_max=6.5))
    assert r["zeta"] == approx(0.2041, rel=1e-3)
    assert r["v_peak_v"] == approx(7.597, rel=1e-3)
    assert r["headroom_v"] == approx(-1.097, rel=1e-2)
    assert r["f_ring_hz"] == approx(65.0e3, rel=1e-2)
    assert r["r_damp_ohm"] == approx(0.1449, rel=1e-3)


def test_hotplug_overdamped_has_no_overshoot():
    # a 1 ohm resistor in the input line: zeta = 0.55 sqrt(100/0.6) = 7.1
    r = calcs.run("hotplug", dict(v=20.0, c=100e-6, r=0.1, esr=1.0,
                                  v_abs_max=24))
    assert r["zeta"] > 1
    assert r["v_peak_v"] == approx(20.0)
    assert r["headroom_v"] == approx(4.0)
    assert r["r_damp_ohm"] == 0.0


def test_hotplug_bulk_leg_is_parallel_not_series():
    # 10 uF ceramic with a 100 uF bulk beside it. Erickson's optimum for
    # n = 10: sqrt(0.6/10) sqrt(12 34 / (2 100 14)) = 0.0935 ohm.
    base = dict(v=5.0, c=10e-6, v_abs_max=6.5)
    r = calcs.run("hotplug", base)
    assert r["c_bulk_f"] == approx(40e-6)
    r = calcs.run("hotplug", dict(base, c_bulk=100e-6, esr_bulk=0.0935))
    assert r["r_bulk_opt_ohm"] == approx(0.0935, rel=1e-2)
    assert r["headroom_v"] > 1.0
    # a 3 ohm bulk ESR barely loads the ring: the ceramic still rings to
    # about 7.1 V, where reading 3 ohm as series ESR would say no overshoot
    r = calcs.run("hotplug", dict(base, c_bulk=100e-6, esr_bulk=3.0))
    assert r["v_peak_v"] > 7.0
    assert r["headroom_v"] < 0
    assert calcs.run("hotplug", dict(base, esr=3.0))["v_peak_v"] == approx(5.0)
    # a tiny bulk leaves the bare ceramic answer
    r = calcs.run("hotplug", dict(base, c_bulk=1e-9, esr_bulk=1.0))
    assert r["v_peak_v"] == approx(7.597, rel=2e-3)


def test_hotplug_gives_the_cable_current_peak():
    # no loss: v sqrt(c / l) = 24 sqrt(10) = 75.9 A
    base = dict(v=24.0, c=10e-6, l=1e-6)
    r = calcs.run("hotplug", dict(base, r=0.0))
    assert r["i_peak_a"] == approx(75.9, rel=1e-3)
    # critical damping: v / (l w e) at t = 1 / w
    crit = calcs.run("hotplug", dict(base, r=2 * math.sqrt(0.1)))
    assert crit["i_peak_a"] == approx(75.9 / math.e, rel=1e-3)
    # the run in time meets the closed form on both sides of it, and a cable
    # with much more resistance gives v / r
    for ohm in (0.1, 2.0):
        closed = calcs.run("hotplug", dict(base, r=ohm))
        timed = calcs.run("hotplug", dict(base, r=ohm, c_bulk=1e-9,
                                          esr_bulk=1.0))
        assert timed["i_peak_a"] == approx(closed["i_peak_a"], rel=2e-3)
    assert calcs.run("hotplug", dict(base, r=20.0))["i_peak_a"] == approx(
        1.2, rel=0.02)
    # a ceramic that shrinks as it charges draws more at first
    assert calcs.run("hotplug", dict(base, c_nom=20e-6, r=0.1))[
        "i_peak_a"] > calcs.run("hotplug", dict(base, r=0.1))["i_peak_a"]


def test_hotplug_ceramic_that_shrinks_rings_past_twice_the_supply():
    # TI SLLY019 Fig 3: 18 V through 1.5 uH onto a 1 uF 50 V part, 56.3 V
    base = dict(v=18.0, c=0.545e-6, l=1.5e-6, r=0.042)
    held = calcs.run("hotplug", dict(base, v_abs_max=50))
    real = calcs.run("hotplug", dict(base, v_abs_max=50, c_nom=1e-6))
    assert held["v_peak_v"] < 36 and held["headroom_v"] > 0
    assert real["v_peak_v"] == approx(56.3, rel=0.03)
    assert real["headroom_v"] < 0
    # the small-signal ring is that of c either way
    assert real["f_ring_hz"] == held["f_ring_hz"]
    # without loss the energy fixes the peak: with C = c0 / (1 + (u/h)^2),
    # (h^2 / 2) ln(1 + (p/h)^2) = v h atan(p/h)
    h = 18 / math.sqrt(1 / 0.545 - 1)
    p = calcs.run("hotplug", dict(base, r=0.0, c_nom=1e-6))["v_peak_v"]
    assert h * h / 2 * math.log(1 + (p / h) ** 2) == approx(
        18 * h * math.atan(p / h), rel=1e-4)
    # a capacitor that keeps its value gives the closed form's answer
    same = calcs.run("hotplug", dict(base, c_nom=0.545e-6))
    assert same["v_peak_v"] == held["v_peak_v"]
    near = calcs.run("hotplug", dict(base, c_nom=0.545001e-6))
    assert near["v_peak_v"] == approx(held["v_peak_v"], rel=1e-3)
    with pytest.raises(ValueError):
        calcs.run("hotplug", dict(base, c_nom=0.5e-6))


def test_hotplug_bulk_inputs_go_together():
    with pytest.raises(ValueError):
        calcs.run("hotplug", dict(v=5.0, c=10e-6, c_bulk=100e-6))


def test_bolt_preload():
    # F = T / (K d): 1 N m on an M3 at K = 0.2 is 1667 N
    r = calcs.run("bolt_preload", dict(torque=1.0, d=3e-3, k=0.2, f_need=1e3))
    assert r["preload_n"] == approx(1666.7)
    assert r["headroom"] == approx(0.6667)


# -- Textbook laws, checked by hand: every remaining calc has a pinned case --

def test_antialias_rc_ahead_of_a_12_bit_sar():
    r = calcs.run("antialias", dict(r="1k", c="10n", fs=100e3, bits=12,
                                    t_acq=100e-6))
    assert r["fc_hz"] == approx(15915.5)            # 1/(2 pi 1k 10n)
    assert r["atten_nyquist_db"] == approx(-10.36)  # 50 kHz vs 15.9 kHz
    assert r["t_settle_s"] == approx(90.1e-6)       # 10 us * ln(2^13)
    assert r["settle_headroom"] == approx(100 / 90.1 - 1)


def test_battery_coin_cell_duty_cycle():
    r = calcs.run("battery", dict(capacity_ah=0.225, i_active=10e-3,
                                  t_active=10e-3, i_sleep=2e-6, period=1.0,
                                  hours_need=1000))
    assert r["i_avg_a"] == approx(101.98e-6)        # 1e-4 + 2e-6 * 0.99
    assert r["hours"] == approx(0.225 * 0.8 / 101.98e-6)
    assert r["headroom"] == approx(0.765)


def test_bjt_switch_forced_beta():
    r = calcs.run("bjt_switch", dict(vdrive=3.3, ic=0.1, hfe_min=100,
                                     rb="1k"))
    assert r["ib_a"] == approx(2.6e-3)
    assert r["ib_needed_a"] == approx(2e-3)         # 1 mA * overdrive 2
    assert r["headroom"] == approx(0.3)
    assert r["rb_max_ohm"] == approx(1300)
    s = calcs.run("bjt_switch", dict(vdrive=3.3, ic=0.1, hfe_min=100,
                                     rb="1k", rbe="10k"))
    assert s["ib_a"] == approx(2.6e-3 - 70e-6)      # Rbe takes Vbe/Rbe


def test_bootstrap_charge_and_droop():
    r = calcs.run("bootstrap", dict(qg=30e-9, dv_max=0.3, i_leak=100e-6,
                                    fsw=100e3, d_max=0.9, cboot="220n"))
    assert r["cboot_min_f"] == approx(103e-9)       # (30n + 100u * 9u) / 0.3
    assert r["dv_v"] == approx(30.9e-9 / 220e-9)
    assert r["headroom"] == approx(220 / 103 - 1)


def test_gate_drive_peak_time_and_power():
    r = calcs.run("gate_drive", dict(qg=20e-9, vdrive=12, rg=4.7, r_drv=1.3,
                                     rg_int=1.0, fsw=100e3, i_drv_max=2.0))
    assert r["i_peak_a"] == approx(12 / 7)
    assert r["t_sw_s"] == approx(20e-9 / (12 / 7 / 2))
    assert r["p_drive_w"] == approx(24e-3)          # Qg V fsw
    assert r["p_rg_w"] == approx(24e-3 * 4.7 / 7)
    assert r["i_headroom"] == approx(2 / (12 / 7) - 1)


def test_holdup_constant_current():
    r = calcs.run("holdup", dict(c="1000u", v_start=12, v_min=9, i_load=0.5,
                                 t_need=5e-3))
    assert r["t_s"] == approx(6e-3)                 # C dV / I
    assert r["headroom"] == approx(0.2)
    assert r["c_needed_f"] == approx(833.3e-6)


def test_holdup_switching_converter_draws_constant_power():
    v = dict(c="470u", v_start=20, v_min=12)
    r = calcs.run("holdup", dict(v, p_load=10, t_need=5e-3))
    assert r["t_s"] == approx(6.016e-3)             # C (V1^2 - V2^2) / 2P
    assert r["headroom"] == approx(0.2032)
    assert r["c_needed_f"] == approx(390.6e-6)
    # the same 10 W read as its 0.5 A at 20 V says 25% longer
    assert calcs.run("holdup", dict(v, i_load=0.5))["t_s"] == approx(7.52e-3)
    # stepped discharge at I = P / V, no closed form
    vc, t, dt = 20.0, 0.0, 1e-7
    while vc > 12:
        vc -= 10 / vc * dt / 470e-6
        t += dt
    assert t == approx(r["t_s"], rel=1e-3)


@pytest.mark.parametrize("load", [{}, dict(i_load=0.5, p_load=10),
                                  dict(p_load=0), dict(i_load=0)])
def test_holdup_takes_exactly_one_positive_load(load):
    with pytest.raises(ValueError):
        calcs.run("holdup", dict(c="470u", v_start=20, v_min=12, **load))


def test_inrush_resistive_and_ramped():
    r = calcs.run("inrush", dict(c="100u", v=12, r=1.0))
    assert r["i_peak_a"] == approx(12)
    assert r["tau_s"] == approx(100e-6)
    assert r["energy_j"] == approx(7.2e-3)          # 1/2 C V^2
    assert calcs.run("inrush", dict(c="100u", v=12, t_rise=1e-3))[
        "i_peak_a"] == approx(1.2)                  # C V / t


def test_led_series_resistor():
    r = calcs.run("led_r", dict(vs=5, vf=2, i=10e-3, r=330, rating_w=0.1))
    assert r["r_for_i_ohm"] == approx(300)
    assert r["i_a"] == approx(9.09e-3)
    assert r["p_r_w"] == approx(27.3e-3)
    assert r["p_headroom"] == approx(0.1 / 27.27e-3 - 1)
    with pytest.raises(ValueError):
        calcs.run("led_r", dict(vs=1.8, vf=2, i=10e-3))


def test_opamp_gain_bandwidth_and_slew():
    r = calcs.run("opamp", dict(rf="9k", rg="1k", gbw=1e6, vin_pk=0.1,
                                vout_swing=3.0, slew=0.5e6))
    assert r["gain"] == approx(10) and r["bw_hz"] == approx(100e3)
    assert r["vout_pk_v"] == approx(1.0)
    assert r["swing_headroom_v"] == approx(2.0)
    assert r["fpbw_hz"] == approx(0.5e6 / (2 * math.pi))
    i = calcs.run("opamp", dict(rf="9k", rg="1k", inverting=True, gbw=1e6))
    assert i["gain"] == approx(-9) and i["noise_gain"] == approx(10)


def test_rail_input_switcher_and_linear():
    s = calcs.run("rail_input", dict(vout=3.3, iout=1.0, vin=12, eff=0.9))
    assert s["pin_w"] == approx(3.667) and s["iin_a"] == approx(0.3056)
    lin = calcs.run("rail_input", dict(vout=3.3, iout=0.1, vin=5, iq=1e-3))
    assert lin["iin_a"] == approx(0.101)
    assert lin["ploss_w"] == approx(5 * 0.101 - 0.33)


def test_shunt_drop_power_and_full_scale():
    r = calcs.run("shunt", dict(r="10m", imax=5, vfs=3.3, gain=50,
                                rating_w=0.5))
    assert r["v_drop_v"] == approx(0.05) and r["p_w"] == approx(0.25)
    assert r["ifs_a"] == approx(6.6) and r["headroom"] == approx(0.32)
    assert r["r_for_fs_ohm"] == approx(13.2e-3)
    assert r["load"] == approx(0.5)


def test_thermal_junction_rise():
    r = calcs.run("thermal", dict(p=1.0, theta=62.5))
    assert r["tj_c"] == approx(87.5) and r["headroom_c"] == approx(37.5)
    assert r["p_max_w"] == approx(1.6)
