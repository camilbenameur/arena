"""Step 1: descriptive statistics, regime dependence and block-length choice. -> results/stats.json"""
import json
import numpy as np
from common import *

rng = np.random.default_rng(12)


def acf(x, k):
    x = x - x.mean()
    return float((x[:-k] * x[k:]).sum() / (x * x).sum())


def desc(r, name):
    n = len(r)
    m, s = r.mean(), r.std(ddof=1)
    z = (r - m) / s
    lb = n * (n + 2) * sum(acf(r, k) ** 2 / (n - k) for k in range(1, 11))
    lb2 = n * (n + 2) * sum(acf(r ** 2, k) ** 2 / (n - k) for k in range(1, 11))
    eq = np.cumprod(1 + r)
    return dict(n=n, mean_daily_pct=100 * m, sd_daily_pct=100 * s, ann_mean_pct=100 * m * 365, ann_sd_pct=100 * s * 365 ** .5,
                sharpe=m / s * 365 ** .5, t_mean=m / s * n ** .5, skew=float((z ** 3).mean()), ex_kurt=float((z ** 4).mean() - 3),
                worst_day_pct=100 * r.min(), best_day_pct=100 * r.max(),
                acf_r=[acf(r, k) for k in (1, 2, 3, 5, 10, 20)], acf_abs=[acf(np.abs(r), k) for k in (1, 5, 10, 20)],
                ljung_box_Q10_r=lb, ljung_box_Q10_r2=lb2, chi2_10_crit_5pct=18.31,
                total_pct=100 * (eq[-1] - 1), max_dd_pct=100 * float((eq / np.maximum.accumulate(eq) - 1).min()),
                pct_days_zero=100 * float((r == 0).mean()))


def vr_table(r, Ls, hs=(7, 30, 91, 182), reps=300):
    """Variance of overlapping h-day sums of log returns, data vs stationary bootstrap, per mean block length L."""
    lr = np.log1p(r)
    def v(x, h):
        c = np.cumsum(np.r_[0, x]); return np.var(c[h:] - c[:-h])
    data = {h: v(lr, h) for h in hs}
    out = {}
    for L in Ls:
        ratio = {h: [] for h in hs}
        for _ in range(reps // 10):
            idx = stationary_idx(len(lr), 10, len(lr), L, rng)
            for row in idx:
                x = lr[row]
                for h in hs: ratio[h].append(v(x, h))
        out[L] = {h: float(np.mean(ratio[h]) / data[h]) for h in hs}
    return out


def by_year(r, ts):
    yrs = (np.asarray(ts, dtype="datetime64[s]").astype("datetime64[Y]").astype(int) + 1970)
    return {int(y): dict(n=int((yrs == y).sum()), ret_pct=100 * float(np.prod(1 + r[yrs == y]) - 1), sd_daily_pct=100 * float(r[yrs == y].std(ddof=1)))
            for y in np.unique(yrs)}


def regimes(r):
    """Mean daily return conditional on the previous 30 days: own vol tercile and own return sign."""
    n = len(r); w = 30
    pv = np.array([r[i - w:i].std() for i in range(w, n)]); pr = np.array([np.prod(1 + r[i - w:i]) - 1 for i in range(w, n)])
    nx = r[w:]
    q = np.quantile(pv, [1 / 3, 2 / 3])
    out = {}
    for nm, msk in (("prev30_vol_low", pv <= q[0]), ("prev30_vol_mid", (pv > q[0]) & (pv <= q[1])), ("prev30_vol_high", pv > q[1]),
                    ("prev30_ret_pos", pr > 0), ("prev30_ret_neg", pr <= 0)):
        out[nm] = dict(n=int(msk.sum()), mean_daily_bp=1e4 * float(nx[msk].mean()), sd_daily_pct=100 * float(nx[msk].std(ddof=1)))
    # persistence of 30-day blocks: correlation between consecutive non-overlapping 30-day returns
    m = n // 30
    blk = np.array([np.prod(1 + r[i * 30:(i + 1) * 30]) - 1 for i in range(m)])
    out["corr_consecutive_30d_blocks"] = float(np.corrcoef(blk[:-1], blk[1:])[0, 1])
    out["n_30d_blocks"] = m
    out["share_30d_blocks_negative"] = float((blk < 0).mean())
    return out


T = load_trend(); C = load_carry()
res = dict(
    trend_pooled=desc(T["all"], "trend"), trend_2017_2019=desc(T["A"], "A"), trend_2020_2025=desc(T["B"], "B"),
    carry_2020_2025=desc(C["r"], "carry"),
    trend_by_year=dict(A=by_year(T["A"], T["ts_A"]), B=by_year(T["B"], T["ts_B"])),
    carry_by_year=by_year(C["r"], C["ts"]),
    trend_regimes=regimes(T["all"]), carry_regimes=regimes(C["r"]),
)
Ls = [1, 5, 20, 40, 80, 160, 320, 640]
res["vr_trend"] = vr_table(T["all"], Ls); res["vr_carry"] = vr_table(C["r"], Ls)
for k in ("vr_trend", "vr_carry"):
    best = min(Ls, key=lambda L: sum(np.log(v) ** 2 for v in res[k][L].values()))
    res[k + "_best_L"] = best
# carry: rolling 30/90-day returns, longest stretch of negative trailing-30d return
r = C["r"]; lc = np.log1p(r); cs = np.cumsum(np.r_[0, lc])
for h in (30, 90):
    roll = np.exp(cs[h:] - cs[:-h]) - 1
    neg = roll < 0
    runs = []; c = 0
    for x in neg:
        c = c + 1 if x else 0; runs.append(c)
    res[f"carry_roll{h}"] = dict(min_pct=100 * float(roll.min()), p5_pct=100 * float(np.quantile(roll, .05)), median_pct=100 * float(np.median(roll)),
                                 share_negative=float(neg.mean()), longest_negative_run_days=int(max(runs)))
json.dump(res, open(RES / "stats.json", "w"), indent=1)
print(json.dumps({k: res[k] for k in ("vr_trend_best_L", "vr_carry_best_L")}))
print(json.dumps(res["vr_trend"], indent=0)); print(json.dumps(res["vr_carry"], indent=0))
for k in ("trend_pooled", "trend_2017_2019", "trend_2020_2025", "carry_2020_2025"): print(k, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in res[k].items() if a not in ("acf_r", "acf_abs")}, [round(x, 3) for x in res[k]["acf_r"]], [round(x, 3) for x in res[k]["acf_abs"]])
print(res["trend_by_year"], res["carry_by_year"]); print(res["trend_regimes"]); print(res["carry_regimes"]); print(res["carry_roll30"], res["carry_roll90"])
