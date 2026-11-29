"""Carry power analysis. Different null from the trend: the carry's daily noise is tiny (hedged) and almost all of its variance
over months is the drift of the funding regime (autocorrelation of daily returns 0.5, variance ratio at 6 months far from iid). Demeaning the
whole sample would turn low-funding periods into a loss and make the 'zero-edge' null meaningless. So:
 - NULL ('no carry earned'): day-to-day noise only = returns minus their centred 61-day mean, plus the entry cost;
 - SCENARIOS (what the funding regime may be): block bootstrap of (a) 2020-2025, (b) 2022-2025 only (post-boom regime),
   (c) 2022-2025 shifted to 2.1 %/yr (axis 3 control, 2024-2026), (d) shifted to 1.3 %/yr (Kraken's own funding, last 12 months),
   (e) shifted to 0 %/yr (funding gone: only costs and noise).
 All at block length 160 (the value the pre-registration cites); 40 and 320 are the sensitivity range (results/carry_power.json, key `sens`).
 -> results/carry_power.json"""
import json
import numpy as np
from common import *

N = 20000; HMAX = horizon_days(24); rng = np.random.default_rng(20261130)
C = load_carry(); r_all = C["r"]
entry = float(r_all[0]); r_all = r_all[1:]; ts = C["ts"][1:]
yr = np.asarray(ts, dtype="datetime64[s]").astype("datetime64[Y]").astype(int) + 1970
r_rec = r_all[yr >= 2022]
lr_rec = np.log1p(r_rec)
def q(x, p): return float(np.quantile(x, p))
def cum_paths(r, L, shift_ann=None):
    lr = np.log1p(r)
    if shift_ann is not None: lr = lr - lr.mean() + shift_ann / 365.0
    idx = stationary_idx(len(lr), N, HMAX, L, rng)
    return np.cumsum(lr[idx], axis=1)
def local_demean(r, w=61):
    k = np.ones(w) / w; m = np.convolve(r, k, mode="same")
    return (r - m)[w:-w]
E0 = np.log1p(entry)
noise = local_demean(r_all)
def dd(lp):
    pk = np.maximum.accumulate(np.concatenate([np.zeros((len(lp), 1)), lp], axis=1), axis=1)[:, 1:]
    return (np.exp(lp - pk) - 1).min(axis=1)
def analyse(L):
    """Everything at block length L (the same L for the null and the scenarios)."""
    null = cum_paths(noise, L) + E0
    scen = {"history_2020_2025": cum_paths(r_all, L) + E0, "recent_2022_2025": cum_paths(r_rec, L) + E0,
            "regime_2.1pct": cum_paths(r_rec, L, 0.021) + E0, "regime_1.3pct": cum_paths(r_rec, L, 0.013) + E0, "regime_0pct": cum_paths(r_rec, L, 0.0) + E0}
    hz = {}
    for h in HORIZONS_M:
        H = horizon_days(h) - 1
        c0 = np.expm1(null[:, H]); q95 = q(c0, .95)
        out = dict(null_q05=q(c0, .05), null_q50=q(c0, .5), null_q95=q95, null_q99=q(c0, .99), null_p_positive=float((c0 > 0).mean()), scen={})
        for sn, p in scen.items():
            c = np.expm1(p[:, H])
            out["scen"][sn] = dict(p_positive=float((c > 0).mean()), p_gt_null_q95=float((c > q95).mean()), cum_q05=q(c, .05), cum_q50=q(c, .5), cum_q95=q(c, .95))
        hz[h] = out
    ddr = {}
    for sn, p in dict(null=null, **scen).items():
        ddr[sn] = {}
        for h in (3, 6, 12, 24):
            d = dd(p[:, :horizon_days(h)])
            ddr[sn][h] = dict(median_pct=100 * q(d, .5), q05_pct=100 * q(d, .05), q01_pct=100 * q(d, .01), q001_pct=100 * q(d, .001),
                              p_worse={str(g): float((d < -g / 100).mean()) for g in (0.5, 1, 1.5, 2, 3, 5)})
    return hz, ddr
res = dict(entry_cost_pct=100 * entry, ann_log_pct=dict(history=100 * np.log1p(r_all).mean() * 365, recent=100 * lr_rec.mean() * 365),
           noise_sd_daily_pct=100 * float(noise.std()), L=dict(main=160, short=40, long=320), sens={})
res["horizons"], res["dd"] = analyse(160)
for tag, L in (("short", 40), ("long", 320)):
    hz, ddr = analyse(L); res["sens"][tag] = dict(L=L, horizons=hz, dd=ddr)
# funding-collapse monitor: trailing 30-day return distribution in the history (the carry's own return, incl. costs)
lc = np.log1p(r_all); cs = np.cumsum(np.r_[0, lc]); r30 = np.expm1(cs[30:] - cs[:-30]); r90 = np.expm1(cs[90:] - cs[:-90])
res["trailing"] = dict(r30_q01_pct=100 * q(r30, .01), r30_min_pct=100 * float(r30.min()), share_r30_neg=float((r30 < 0).mean()),
                       r90_min_pct=100 * float(r90.min()), share_r90_neg=float((r90 < 0).mean()),
                       r30_neg_2022_2025=float((r30[(yr[29:] >= 2022)] < 0).mean()),
                       r90_neg_2022_2025=float((r90[(yr[89:] >= 2022)] < 0).mean()))
json.dump(res, open(RES / "carry_power.json", "w"), indent=1)
for h, o in res["horizons"].items():
    print(h, "null q05/q50/q95/q99 %.2f %.2f %.2f %.2f ppos %.2f" % (100 * o["null_q05"], 100 * o["null_q50"], 100 * o["null_q95"], 100 * o["null_q99"], o["null_p_positive"]),
          {sn: (round(v["p_positive"], 2), round(v["p_gt_null_q95"], 2), round(100 * v["cum_q50"], 2)) for sn, v in o["scen"].items()})
print(res["trailing"], res["ann_log_pct"], res["noise_sd_daily_pct"])
for sn in res["dd"]: print(sn, {h: (round(v["median_pct"], 2), round(v["q05_pct"], 2), round(v["q001_pct"], 2)) for h, v in res["dd"][sn].items()})
