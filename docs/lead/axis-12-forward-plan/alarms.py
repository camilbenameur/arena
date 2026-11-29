"""Overall alarm rate of the engine rules, all looks combined, under the 'history is real' model (pooled 2017-2025 drift) and the zero-edge model.
Looks: K2 (daily-close drawdown <= -40%, review) and K1 (<= -50%, review) at ANY date, K0 (<= -60%: the policy halt), and D1 (retire line, the 5th percentile of the history-real
distribution at the pre-registered value) at C3 (6 months), C4 (12 months) and C5 (24 months). Windows: first 12 months (C3, C4) and first 24 months (C3, C4, C5).
Under the history-real model every alarm is a false alarm by construction; under the zero-edge model it is what the rule exists to catch.
Block lengths 40 / 160 / 320 (160 = the value cited; the others are the sensitivity). The D1 thresholds are the L=160 ones whatever L the paths use.
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/alarms.py  -> results/alarms.json (run power.py first)"""
import json
import numpy as np
from common import *

N = 20000; SEED = 20261203; HMAX = horizon_days(24)
P = json.load(open(RES / "power.json")); T = load_trend(); tm = T["all"]; lr = np.log1p(tm); mu = lr.mean()
D1 = {h: P["trend"]["main"]["power"][str(h)]["scen"]["pooled_history"]["cum_q05"] for h in (6, 12, 24)}
res = dict(N=N, d1_lines=D1, dd_levels=[-0.40, -0.50, -0.60], by_L={})
for tag, L in (("main", 160), ("short", 40), ("long", 320)):
    idx = stationary_idx(len(tm), N, HMAX, L, np.random.default_rng(SEED + L)); base = np.cumsum(lr[idx], axis=1)
    res["by_L"][tag] = dict(L=L)
    for mname, drift in (("history_real", mu), ("zero_edge", 0.0)):
        lp = base - np.arange(1, HMAX + 1) * mu + np.arange(1, HMAX + 1) * drift
        pk = np.maximum.accumulate(np.concatenate([np.zeros((N, 1)), lp], axis=1), axis=1)[:, 1:]
        dd = np.exp(lp - pk) - 1
        out = {}
        for win, H in (("12", horizon_days(12)), ("24", horizon_days(24))):
            m = dd[:, :H].min(axis=1)
            k2, k1, k0 = m <= -0.40, m <= -0.50, m <= -0.60
            d1 = {h: np.expm1(lp[:, horizon_days(h) - 1]) < D1[h] for h in (6, 12, 24)}
            hs = [6, 12] if win == "12" else [6, 12, 24]
            any_d1 = np.any([d1[h] for h in hs], axis=0)
            out[win] = dict(K2_dd40_any_date=float(k2.mean()), K1_dd50_any_date=float(k1.mean()), K0_dd60_any_date=float(k0.mean()),
                            D1_at={str(h): float(d1[h].mean()) for h in hs}, D1_any=float(any_d1.mean()),
                            any_review_or_retire_K2_or_D1=float((k2 | any_d1).mean()), any_K1_or_D1=float((k1 | any_d1).mean()),
                            K2_and_D1_both=float((k2 & any_d1).mean()))
        res["by_L"][tag][mname] = out
        print(tag, mname, {w: (round(o["K2_dd40_any_date"], 3), round(o["K1_dd50_any_date"], 3), round(o["D1_any"], 3), round(o["any_review_or_retire_K2_or_D1"], 3)) for w, o in out.items()}, flush=True)
json.dump(res, open(RES / "alarms.json", "w"), indent=1)
