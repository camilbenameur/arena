"""Builds synthetic journals that trigger each rule of PREREGISTRATION.md and runs evaluate.py on them (a test of the mechanical rules, not an analysis).
Each scenario is a small journal in the real event format (only the fields evaluate.py reads: the hash chain is NOT built, so `arena.journal.verify` would reject them).
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/make_synthetic.py [--out DIR] [--keep]
It prints, per scenario, the expectation, the level of each portfolio and the reasons, and exits non-zero if an expected rule did not fire."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evaluate as EV  # noqa: E402

T0 = 1795861165
INST = ["PF_ETHUSD", "PF_LINKUSD", "PF_LTCUSD", "PF_SOLUSD", "PF_XBTUSD", "PF_XRPUSD"]
PF = EV.IDS
MARKS = {"PF_ETHUSD": 1650.0, "PF_XBTUSD": 59500.0}
FX = 1.0927


def path_from_anchors(anchors, days, sd, seed):
    """Daily closes C[0..days]: log-linear between anchors (day, equity) plus a Brownian bridge of daily sd `sd` that returns to the anchor on every anchor day (shape and checkpoint values stay as stated)."""
    rng = np.random.default_rng(seed)
    pts = [(d, np.log(v)) for d, v in anchors if d <= days]
    if pts[-1][0] < days:
        d0, v0 = pts[-1]; nxt = [(d, np.log(v)) for d, v in anchors if d > days]
        pts.append((days, np.interp(days, [d0, nxt[0][0]], [v0, nxt[0][1]]) if nxt else v0))
    ad = [p[0] for p in pts]; mean = np.interp(np.arange(days + 1), ad, [p[1] for p in pts])
    w = np.r_[0, np.cumsum(sd * rng.standard_normal(days))]; lc = mean.copy()
    for lo, hi in zip(ad[:-1], ad[1:]):
        seg = w[lo:hi + 1] - w[lo]; lc[lo:hi + 1] += seg - (w[hi] - w[lo]) * (np.arange(lo, hi + 1) - lo) / (hi - lo)
    return np.exp(lc)


def build(sc):
    days = sc["days"]; ev = []
    seq = [0]

    def add(ts, typ, p):
        seq[0] += 1; ev.append(dict(seq=seq[0], ts=int(ts), type=typ, payload=p))

    paths = {}
    eng = path_from_anchors(sc["engine"], days, sc.get("engine_sd", 0.0215), 11)
    paths["shadow"] = eng
    paths["council"] = eng * (1 + sc["council_delta"](np.arange(days + 1))) if "council_delta" in sc else eng
    paths["carry"] = path_from_anchors(sc["carry"], days, sc.get("carry_sd", 0.0002), 12)
    for k, pid in PF.items():
        add(T0, "portfolio_opened", dict(portfolio=pid, capital_ueur=10**9, kind="synthetic", league="perp", venue_mode="paper"))
    # equity events every 6 hours
    for k in ("shadow", "council", "carry"):
        pid = PF[k]; C = paths[k]; step = 3600 if k == "carry" else 21600  # the carry is sampled hourly so that every 4-hour round has an event within the hour before it
        for i in range(1, days * 86400 // step + 1):
            t = T0 + i * step; d = (i * step) / 86400.0
            eq = C[min((t // 86400) - (T0 // 86400), days)]  # a step function: the last event of each UTC day is that day's close
            p = dict(portfolio=pid, equity_ueur=int(eq * 1e6), ts=t)
            if k == "carry":
                scale = sc.get("spot_scale", lambda day: 1.0)(d)
                col_share = sc.get("col_share", lambda day: 0.5)(d)
                tgt = 0.25 * eq * FX
                p.update(collateral_ueur=int(col_share * eq * 1e6), unrealized_ueur=0, gross_ueur=int(0.5 * eq * 1e6), fx_bid=int(FX * 1e6), fx_ask=int(FX * 1e6 + 100),
                         marks={i_: int(MARKS[i_] * 1e6) for i_ in MARKS}, spot_marks={i_: int(MARKS[i_] * 1e6) for i_ in MARKS},
                         spot_qty={i_: int(scale * tgt0(sc, i_) ) for i_ in MARKS}, spot_ueur=int(0.5 * eq * 1e6))
            add(t, "perp_equity", p)
    # carry legs at opening and funding
    for i_ in MARKS:
        add(T0, "perp_fill", dict(portfolio=PF["carry"], instrument=i_, qty=-int(tgt0(sc, i_)), price_uusd=int(MARKS[i_] * 1e6), fee_ueur=0, reason="intent"))
        add(T0, "spot_fill", dict(portfolio=PF["carry"], instrument=i_, qty=int(tgt0(sc, i_)), price_uusd=int(MARKS[i_] * 1e6), fee_ueur=0, reason="intent"))
    fr = sc["funding"]  # day -> daily funding income as a fraction of equity
    for j in range(1, 3 * days + 1):
        t = T0 + j * 28800; day = j / 3.0
        inc = fr(day) / 3.0 * 1000.0
        for i_ in MARKS:
            add(t, "funding", dict(portfolio=PF["carry"], instrument=i_, amount_ueur=-int(inc * 1e6 / 2), stamp=t))
    for day in sc.get("funding_missing", []):
        add(T0 + day * 86400, "funding_missing", dict(portfolio=PF["carry"], instrument="PF_XBTUSD", stamp=T0 + day * 86400, qty_seconds=1))
    # trend bar rounds
    b0 = (T0 // EV.BAR_S) * EV.BAR_S; nb = (T0 + days * 86400 - b0) // EV.BAR_S
    skip = sc.get("skip_bars", {})  # portfolio key -> set of bar indexes without a round
    brake_bars = sc.get("brake_bars", set())
    for n in range(nb + 1):
        be = b0 + n * EV.BAR_S; ts = max(be + 600, T0)
        for k in ("shadow", "council"):
            if n in skip.get(k, ()): continue
            tg = {i_: (-2000 if i_ in ("PF_XBTUSD", "PF_ETHUSD", "PF_SOLUSD") else 0) for i_ in INST}
            add(ts, "trend_engine_target", dict(portfolio=PF[k], bar_end_ts=be, bar_ts=be - 60, status="ok", targets_bp=tg, engine_version="synthetic"))
        coef = {}
        if n in brake_bars:
            coef = {"PF_XBTUSD": {"c": "0.5", "until_ts": ts + 10000, "why": "synthetic brake"}}
        just = "no brake" if n in brake_bars else "a brake was discussed but the coefficients stayed 1"  # the free text is deliberately the opposite of the structured field
        add(ts, "agent_decision", dict(portfolio=PF["council"], round=be, kind="bar", cost_uusd=70000, parsed=dict(justification=just, actions=[]),
                                       trend=dict(kind="bar", bar_end_ts=be, bar_ts=be - 60, coefficients=coef, targets_bp={i_: (-2000 if i_ in ("PF_XBTUSD", "PF_ETHUSD", "PF_SOLUSD") else 0) for i_ in INST},
                                                  exposure_bp={i_: (-1900 if i_ in ("PF_XBTUSD", "PF_ETHUSD", "PF_SOLUSD") else 0) for i_ in INST}, final_bp={})))
    for key, day in sc.get("halt", {}).items(): add(T0 + day * 86400, "portfolio_halted", dict(portfolio=PF[key], reason="drawdown", until_ts=0))
    for key, day in sc.get("retire", {}).items(): add(T0 + day * 86400, "portfolio_retired", dict(portfolio=PF[key], reason="synthetic test", ts=T0 + day * 86400))
    ev.sort(key=lambda e: (e["ts"], e["seq"]))
    return ev


def tgt0(sc, inst):
    return 0.25 * 1000.0 * FX / MARKS[inst] * 1e8


def flat(v): return lambda d: v


S = {}
ENG_FLAT = [(0, 1000), (400, 1000)]
CARRY_UP = [(0, 997), (800, 997 + 800 * 0.06)]
F_GOOD = flat(0.021 / 365)


def sc(name, expect, asof_day, **kw):
    base = dict(days=asof_day + 2, engine=ENG_FLAT, carry=CARRY_UP, funding=F_GOOD)
    base.update(kw); S[name] = dict(expect=expect, asof_day=asof_day, spec=base)


# ---- trend engine: kill rules, checkpoints, volatility, plumbing
sc("k2_review_dd44", {"shadow": ["K2 REVIEW"], "council": ["K2 REVIEW"]}, 100, engine=[(0, 1000), (60, 560), (100, 600)])
sc("k1_review_dd55", {"shadow": ["K1 REVIEW"], "council": ["K1 REVIEW"]}, 100, engine=[(0, 1000), (70, 450), (100, 480)])
sc("d1_retire_c3", {"shadow": ["D1 RETIRE"], "council": ["D1 RETIRE"]}, 183, engine=[(0, 1000), (183, 700), (200, 700)])
sc("d2_caution_c3", {"shadow": ["D2 CAUTION"]}, 183, engine=[(0, 1000), (183, 880), (200, 880)])
sc("d3_supported_c3", {"shadow": ["D3 SUPPORTED"]}, 183, engine=[(0, 1000), (183, 1500), (200, 1500)])
sc("d4_reduce", {"shadow": ["D4 REDUCE"]}, 730, engine=[(0, 1000), (183, 950), (365, 850), (730, 860), (740, 860)], carry=[(0, 997), (760, 1100)])
sc("v1_vol_high", {"shadow": ["V1: live daily sd"]}, 60, engine=[(0, 1000), (60, 1000)], engine_sd=0.04)
sc("v1_vol_low", {"shadow": ["V1: live daily sd"]}, 60, engine=[(0, 1000), (60, 1000)], engine_sd=0.008)
sc("k0_halt_and_retired", {"council": ["halted by policy", "already retired"], "shadow": ["already retired"]}, 80, engine=[(0, 1000), (50, 380), (82, 380)], halt={"council": 50}, retire={"council": 51, "shadow": 52})
sc("k5_missed_rounds", {"shadow": ["consecutive 4-hour rounds missing"]}, 20, skip_bars={"shadow": {20, 21, 22}})
sc("k5_funding_missing", {"carry": ["funding_missing"]}, 20, funding_missing=[10])
# ---- council vs shadow (structured brakes; free text says the opposite)
BR = set(range(8, 8 + 12 * 20, 20))  # 12 braked decisions (bars), 1 contract each
sc("g0_no_evidence", {"gap": ["G0 NO EVIDENCE"]}, 365, brake_bars=set(range(10, 60, 10)), council_delta=lambda d: 0.0 * d)
sc("g1_brakes_hurt", {"gap": ["G1 BRAKES HURT"]}, 365, brake_bars=BR, council_delta=lambda d: -0.06 * d / 365)
sc("g2_brakes_help", {"gap": ["G2 BRAKES HELP"]}, 365, brake_bars=BR, council_delta=lambda d: 0.05 * d / 365)
sc("g3_adds_nothing", {"gap": ["G3 ADDS NOTHING"]}, 365, brake_bars=BR, council_delta=lambda d: 0.005 * d / 365)
# ---- carry
sc("f1_f2_streak", {"carry": ["F2 SUSPEND: trailing-30d"]}, 130, funding=lambda d: (0.021 / 365) if d < 20 else -0.00004)
sc("f1_alert_short", {"carry": ["F1 ALERT"]}, 55, funding=lambda d: (0.021 / 365) if d < 25 else -0.00006)
sc("f2_90d_leg", {"carry": ["F2 SUSPEND: 90-day"]}, 100, funding=lambda d: (0.021 / 365) if d < 40 else (-0.0005 if d < 70 else 0.00006))
sc("k3_carry_dd", {"carry": ["K3 REVIEW"]}, 40, carry=[(0, 997), (30, 955), (50, 960)])
sc("k4_legs_two_rounds", {"carry": ["K4 REBALANCE NOW"]}, 12, spot_scale=lambda d: 1.0 if d < 5 else 1.5)
sc("k4_margin_two_rounds", {"carry": ["K4 REBALANCE NOW"]}, 12, col_share=lambda d: 0.5 if d < 5 else 0.12)
sc("k4_one_round_only", {"carry": ["K4 WATCH"]}, 12, spot_scale=lambda d: 1.5 if d >= 11.8 else 1.0)
sc("e2_carry_retire_12m", {"carry": ["E2 RETIRE"]}, 365, carry=[(0, 997), (365, 990)], funding=flat(0.00001))
sc("e1_earning_12m", {"carry": ["E1 EARNING"]}, 365, carry=[(0, 997), (365, 1050)])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=None); ap.add_argument("--keep", action="store_true"); a = ap.parse_args()
    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="axis12-synth-"))
    out.mkdir(parents=True, exist_ok=True); failed = []
    for name, s in S.items():
        spec = dict(s["spec"]); spec["skip_bars"] = spec.get("skip_bars", {})
        ev = build(spec); f = out / f"{name}.jsonl"
        with open(f, "w") as fh:
            for e in ev: fh.write(json.dumps(e) + "\n")
        asof = EV.iso(T0 + s["asof_day"] * 86400 + 60).replace(" ", "T").replace("Z", ":00Z")
        res = EV.evaluate(str(f), asof)
        print(f"\n=== {name}  (as of day {s['asof_day']}: {res['asof']})")
        txt = {k: " | ".join(res[k]["reasons"]) + " | " + " | ".join(c["verdict"] for c in res[k]["checkpoints"].values()) for k in ("shadow", "council", "carry")}
        if "gap" in res: txt["gap"] = " | ".join(c["verdict"] for c in res["gap"].get("checkpoints", {}).values())
        for k in ("shadow", "council", "carry"): print(f"   {k:8s} {res[k]['level']:9s} {'; '.join(res[k]['reasons'])[:230]}")
        if "gap" in res: print(f"   gap      braked decisions {res['gap']['n_decisions_with_a_brake']}, row {res['gap']['band_row']:g}, gap {res['gap']['gap_pts']:+.2f}: " + " / ".join(c['verdict'][:20] for c in res['gap']['checkpoints'].values()))
        for who, needles in s["expect"].items():
            for nd in needles:
                if nd not in txt[who]: failed.append((name, who, nd)); print(f"   !! expected {nd!r} in {who}")
    print("\nALL EXPECTED RULES FIRED" if not failed else f"\nFAILED: {failed}")
    if not a.keep and not a.out:
        for f in out.glob("*.jsonl"): f.unlink()
        out.rmdir()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
