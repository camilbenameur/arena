"""Carry F2 (suspend) calibrated on the FUNDING INCOME series, not on total return.
Funding income of the live book, as a fraction of equity: two coins (BTC, ETH), each a short perp leg of 25% of equity (EUR 250 of 1,000), so per 8-hour settlement
income = 0.25 x (rate_BTC + rate_ETH) (Binance 8-hour funding, 2020-01-01..2025-10-31, the same raw files as axis 3; saved to results/funding_income_daily.npz so that this script
does not need the raw data twice). Return = funding income - costs - hedge noise; F1/F2/F3 read the funding income only.
Scenarios: the 2022-2025 part of the daily series (the post-boom regime) is resampled with the stationary bootstrap and shifted so that its mean is a chosen annual level of funding income on equity (1.3%, 2.1%, 3.3%; 0% and -2%
are the 'funding is really gone' cases where suspending is right).
Rule family: SUSPEND when the number of consecutive daily evaluations with a negative trailing-30-day funding income reaches S, or when the 90-day income is <= -X% of equity.
False suspend = the rule fires at a funding level at which the book should be kept (1.3%, 2.1%, 3.3%). -> results/carry_funding.json
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/carry_funding.py"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from common import *

N = 20000; SEED = 20261202; HD = horizon_days(24)
RAW = Path("~/dev/_arena-data/axis-03/raw").expanduser()
LEVELS = [0.013, 0.021, 0.033, 0.0, -0.02]
S_GRID = list(range(10, 181))
X_GRID = [0.25, 0.5, 1.0]
ROUND_TRIP = 0.0055
H8 = 8 * 3600 * 1000


def build_series():
    f = RES / "funding_income_daily.npz"
    if f.exists():
        z = np.load(f); return z["x"], z["ts"]
    parts = []
    for c in ("BTC", "ETH"):
        a = np.array(json.loads((RAW / f"bn_fund_{c}.json").read_text()), dtype=float)
        ts = a[:, 0].astype("int64"); grid = ((ts + H8 // 2) // H8) * H8
        parts.append(pd.Series(a[:, 1], index=pd.to_datetime(grid, unit="ms", utc=True)).groupby(level=0).sum())
    s = 0.25 * (parts[0].add(parts[1], fill_value=0.0))
    s = s[(s.index > pd.Timestamp("2020-01-01", tz="UTC")) & (s.index <= pd.Timestamp("2025-10-31 16:00", tz="UTC"))]
    d = (s.set_axis(s.index - pd.Timedelta(seconds=1))).resample("1D").sum()
    ts = ((d.index - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta("1s")).to_numpy()
    np.savez(f, x=d.to_numpy(), ts=ts); return d.to_numpy(), ts


def max_run(neg):
    """Longest run of True along axis 1 (vectorised over paths)."""
    run = np.zeros(neg.shape[0], int); best = np.zeros(neg.shape[0], int)
    for t in range(neg.shape[1]):
        run = np.where(neg[:, t], run + 1, 0); best = np.maximum(best, run)
    return best


def trailing(c, w):
    """sum of the last w days, c = cumulative sum with a leading zero column; index d -> days d-w+1..d."""
    return c[:, w:] - c[:, :-w]


def main():
    x, ts = build_series()
    yr = np.asarray(ts, dtype="datetime64[s]").astype("datetime64[Y]").astype(int) + 1970
    xr = x[yr >= 2022]  # the post-boom regime is the base of every scenario (as in carry_power.py); 2020-21 funding was several times larger
    cr = np.r_[0, np.cumsum(xr)]; t30r = cr[30:] - cr[:-30]
    out = dict(n_days=int(len(x)), n_days_base=int(len(xr)), base_mean_annual_pct=100 * float(xr.mean() * 365), base_sd_daily_pct=100 * float(xr.std(ddof=1)), base_share_trailing30_negative=float((t30r < 0).mean()),
               base_min_trailing30_income_pct=100 * float(t30r.min()), hist_mean_annual_pct=100 * float(x.mean() * 365), hist_sd_daily_pct=100 * float(x.std(ddof=1)),
               hist_share_trailing30_negative=float((np.convolve(x, np.ones(30), "valid") < 0).mean()), scen={}, policy={})
    c = np.r_[0, np.cumsum(x)]; t30 = c[30:] - c[:-30]; neg = t30 < 0; run = 0; best = 0
    for v in neg: run = run + 1 if v else 0; best = max(best, run)
    out["hist_longest_negative_trailing30_run_days"] = int(best)
    c90 = c[90:] - c[:-90]; out["hist_min_trailing90_income_pct"] = 100 * float(c90.min())
    for tag, L in (("main", 160), ("short", 40), ("long", 320)):
        rng = np.random.default_rng(SEED)
        idx = stationary_idx(len(xr), N, HD, L, rng)
        base = xr[idx] - xr.mean()
        out["scen"][tag] = dict(L=L)
        for lv in LEVELS:
            p = base + lv / 365.0
            cp = np.concatenate([np.zeros((N, 1)), np.cumsum(p, axis=1)], axis=1)
            t30p = trailing(cp, 30)         # column j = trailing 30 days ending day j+30 (1-based day index j+30)
            t90p = trailing(cp, 90)
            row = {}
            for hm in (12, 24):
                H = horizon_days(hm)
                # evaluations start when the portfolio is 30 days old: days 30..H -> t30p columns 0..H-30
                ng = t30p[:, :H - 29] < 0
                mr = max_run(ng)
                rr = {}
                for X in X_GRID:
                    r90 = (t90p[:, :H - 89] <= -X / 100).any(axis=1)
                    rr[str(X)] = r90
                row[str(hm)] = dict(
                    share_days_trailing30_negative=float(ng.mean()), p_any_negative_day=float(ng.any(axis=1).mean()),
                    max_run_q50=float(np.quantile(mr, .5)), max_run_q90=float(np.quantile(mr, .9)), max_run_q99=float(np.quantile(mr, .99)),
                    p_streak_ge={str(S): float((mr >= S).mean()) for S in S_GRID},
                    p_90d_le={str(X): float(rr[str(X)].mean()) for X in X_GRID},
                    p_combined={str(X): {str(S): float(((mr >= S) | rr[str(X)]).mean()) for S in S_GRID} for X in X_GRID})
            out["scen"][tag][str(lv)] = row
            print(tag, lv, {k: round(v, 3) for k, v in row["12"]["p_streak_ge"].items() if k in ("30", "45", "50", "60", "90", "120")}, flush=True)
    # ---- chosen rule: the smallest S in the grid (with X = 0.5% of equity, the existing 90-day leg) such that the false-suspend rate at 2.1% a year over 12 months is <= 10%
    r21 = out["scen"]["main"]["0.021"]["12"]
    Xc = next((X for X in X_GRID if r21["p_90d_le"][str(X)] <= 0.05), X_GRID[-1])  # smallest 90-day loss limit whose own false-suspend rate at 2.1% is <= 5%
    pc = r21["p_combined"][str(Xc)]
    ok = [S for S in S_GRID if pc[str(S)] <= 0.10]
    S_min = ok[0] if ok else None; S_round = 5 * -(-S_min // 5) if ok else None  # the smallest multiple of 5 days that satisfies it
    out["chosen"] = dict(X_pct=Xc, S_min=S_min, S=S_round, false_suspend_12m_at_2p1=pc[str(S_round)] if ok else None, false_suspend_90d_leg_alone_at_2p1=r21["p_90d_le"][str(Xc)],
                         S_for_10pct_at_1p3=next((S for S in S_GRID if out["scen"]["main"]["0.013"]["12"]["p_combined"][str(Xc)][str(S)] <= 0.10), None),
                         rule_text="suspend when the negative trailing-30-day funding-income streak reaches S days, or the 90-day funding income is <= -X% of equity")
    S = out["chosen"]["S"]
    if S is not None:
        rng = np.random.default_rng(SEED); idx = stationary_idx(len(xr), N, HD, 160, rng); base = xr[idx] - xr.mean(); H = horizon_days(12)
        for lv in LEVELS:
            p = base[:, :H] + lv / 365.0; cp = np.concatenate([np.zeros((N, 1)), np.cumsum(p, axis=1)], axis=1)
            on = np.ones(N, bool); inc = np.zeros(N); cost = np.zeros(N); streak = np.zeros(N, int); pos = np.zeros(N, int); off_days = np.zeros(N); n_susp = np.zeros(N, int)
            for d in range(1, H + 1):
                t30 = cp[:, d] - cp[:, d - 30] if d >= 30 else np.zeros(N); t90 = cp[:, d] - cp[:, d - 90] if d >= 90 else np.zeros(N)
                ng = (t30 < 0) if d >= 30 else np.zeros(N, bool)
                streak = np.where(ng, streak + 1, 0)
                fire = on & ((streak >= S) | ((t90 <= -out["chosen"]["X_pct"] / 100) if d >= 90 else False))
                inc += np.where(on, p[:, d - 1], 0.0)
                cost += np.where(fire, ROUND_TRIP / 2, 0.0); n_susp += fire
                pos = np.where((~on) & (t30 > 0) if d >= 30 else np.zeros(N, bool), pos + 1, 0)
                back = (~on) & (pos >= 30)
                cost += np.where(back, ROUND_TRIP / 2, 0.0); pos = np.where(back, 0, pos)
                off_days += (~on) & ~back
                on = np.where(fire, False, np.where(back, True, on))
            alw = p.sum(axis=1); net = inc - cost
            out["policy"][str(lv)] = dict(p_suspend_12m=float((n_susp > 0).mean()), mean_days_off=float(off_days.mean()), mean_cost_pct=100 * float(cost.mean()),
                                          always_on_mean_pct=100 * float(alw.mean()), policy_mean_pct=100 * float(net.mean()), diff_mean_pct=100 * float((net - alw).mean()),
                                          diff_q05_pct=100 * float(np.quantile(net - alw, .05)), diff_q95_pct=100 * float(np.quantile(net - alw, .95)),
                                          p_policy_better=float((net > alw).mean()), always_on_q05_pct=100 * float(np.quantile(alw, .05)))
            print("policy", lv, {k: round(v, 3) for k, v in out["policy"][str(lv)].items()}, flush=True)
    json.dump(out, open(RES / "carry_funding.json", "w"), indent=1)


if __name__ == "__main__":
    main()
