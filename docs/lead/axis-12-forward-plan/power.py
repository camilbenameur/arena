"""Steps 1-2: block bootstrap of forward paths, power / false-positive tables, drawdown tables (block lengths 40 / 160 / 320; 160 is the one the thresholds use).
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/power.py  -> results/power.json
Null = the same returns with their mean log-return removed (same vol, fat tails, clustering, regime shape)."""
import json
import numpy as np
from common import *

N = 20000
HMAX = horizon_days(24)
SEED = 20261129
T = load_trend(); 
DD_GRID_TREND = [10, 20, 30, 40, 50, 60]
DD_GRID_CARRY = [0.5, 1, 1.5, 2, 3, 5]


def q(x, p): return float(np.quantile(x, p))


def dd_of_logpaths(lp):
    """lp: (N,H) cumulative log equity; max drawdown from running peak (start=0)."""
    pk = np.maximum.accumulate(np.concatenate([np.zeros((len(lp), 1)), lp], axis=1), axis=1)[:, 1:]
    return (np.exp(lp - pk) - 1).min(axis=1)


def run(name, r, scen, L, rng, dd_grid):
    """scen: dict name -> annual log drift to impose (None = keep sample drift, 'null' = 0)."""
    lr = np.log1p(r); m = lr.mean()
    idx = stationary_idx(len(r), N, HMAX, L, rng)
    base = np.cumsum(lr[idx], axis=1) - np.arange(1, HMAX + 1) * m  # demeaned cumulative log paths (the null)
    out = {}
    for h in HORIZONS_M:
        H = horizon_days(h)
        x0 = base[:, H - 1]
        c0 = np.expm1(x0)
        q95, q99, q05, q80lo = q(c0, .95), q(c0, .99), q(c0, .05), q(x0, .20)
        # naive t-test on daily log returns would need the daily path: use cum / (sd_daily*sqrt(H)) with the sample sd of the history
        sd = lr.std(ddof=1); tn = x0 / (sd * H ** .5)
        out[h] = dict(days=H, null_cum_q05=q05, null_cum_q50=q(c0, .5), null_cum_q95=q95, null_cum_q99=q99,
                      null_fp_positive=float((c0 > 0).mean()), null_fp_naive_t_1p645=float((tn > 1.645).mean()),
                      null_fp_naive_t_1p96=float((tn > 1.96).mean()),
                      mde80_annual_log_edge_pct=100 * (q(x0, .95) - q80lo) / H * 365, scen={})
        ref = None
        for sn, drift in scen.items():
            mu = (m if drift is None else drift / 365.0)
            x = x0 + mu * H
            c = np.expm1(x)
            if ref is None: ref = (q(c, .05), q(c, .25))  # the first scenario is the 'edge is real' reference
            out[h]["scen"].setdefault(sn, {})
            out[h]["scen"][sn].update(p_below_ref_q05=float((c < ref[0]).mean()), p_below_ref_q25=float((c < ref[1]).mean()), mean_ann_log_pct=100 * mu * 365, p_positive=float((c > 0).mean()), p_gt_null_q95=float((c > q95).mean()),
                                      p_gt_null_q99=float((c > q99).mean()), cum_q05=q(c, .05), cum_q25=q(c, .25), cum_q50=q(c, .5), cum_q75=q(c, .75), cum_q95=q(c, .95),
                                      p_below_null_q05=float((c < q05).mean()))
    # drawdowns over 6, 12 and 24 months under the null and each scenario (full daily path)
    dd = {}
    for sn, drift in dict(null=0.0, **scen).items():
        mu = 0.0 if sn == "null" else (m if drift is None else drift / 365.0)
        lp = base + np.arange(1, HMAX + 1) * mu
        dd[sn] = {}
        for h in (3, 6, 12, 24):
            d = dd_of_logpaths(lp[:, :horizon_days(h)])
            dd[sn][h] = dict(median=q(d, .5), q05=q(d, .05), q01=q(d, .01),
                             p_worse_than={str(g): float((d < -g / 100).mean()) for g in dd_grid})
    return out, dd, base


rng = np.random.default_rng(SEED)
res = dict(N=N, seed=SEED, days_per_month=DAYS_PER_MONTH)
tm = T["all"]; mod = T["B"]
lrm_mod = np.log1p(mod).mean() * 365; lrm_all = np.log1p(tm).mean() * 365
res["trend_hist_ann_log_pct"] = dict(pooled=100 * lrm_all, modern=100 * lrm_mod, a=100 * np.log1p(T["A"]).mean() * 365)
Lt = {"main": 160, "short": 40, "long": 320}
res["trend"] = {}
for tag, L in Lt.items():
    r1, d1, b = run("trend-pooled", tm, dict(pooled_history=None, modern_history=lrm_mod), L, rng, DD_GRID_TREND)
    res["trend"][tag] = dict(L=L, power=r1, dd=d1)
# modern-only resample (its own null, its own vol)
r2, d2, _ = run("trend-modern", mod, dict(modern_history=None), 160, rng, DD_GRID_TREND)
res["trend_modern_only"] = dict(L=160, power=r2, dd=d2)

# (carry: see carry_power.py, its null is different)

# (council-versus-shadow gap: see gap_power.py)
json.dump(res, open(RES / "power.json", "w"), indent=1)

# ---- console summary ---------------------------------------------------------------------------------------------------------
print("hist ann log %", res["trend_hist_ann_log_pct"])
for h in HORIZONS_M:
    P = res["trend"]["main"]["power"][h]
    print("trend", h, "null q05/q50/q95/q99 %.1f %.1f %.1f %.1f" % tuple(100 * P["null_cum_" + s] for s in ("q05", "q50", "q95", "q99")),
          "FP>0 %.3f naive t1.645 %.3f MDE80 %.1f" % (P["null_fp_positive"], P["null_fp_naive_t_1p645"], P["mde80_annual_log_edge_pct"]),
          {sn: (round(v["p_positive"], 2), round(v["p_gt_null_q95"], 2)) for sn, v in P["scen"].items()})
