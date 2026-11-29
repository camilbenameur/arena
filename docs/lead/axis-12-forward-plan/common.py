"""Shared loaders and the stationary bootstrap for axis 12 (forward plan). Read-only on the earlier axes' results."""
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
LEAD = HERE.parent
RES = HERE / "results"
RES.mkdir(exist_ok=True)
DAYS_PER_MONTH = 30.4375
HORIZONS_M = [1, 3, 6, 12, 24]


def horizon_days(m):
    return int(round(m * DAYS_PER_MONTH))


def _ret(eq, start=None):
    eq = np.asarray(eq, float)
    prev = np.r_[eq[0] if start is None else start, eq[:-1]]
    return eq / prev - 1.0


def load_trend():
    """Daily simple returns of the frozen trend engine at 1x.
    seg A: 2017-09-16..2019-12-31 (axis 11, Binance spot data); seg B: 2020-02-01..2025-10-31 (axis 10, Binance perps).
    The month of January 2020 is not covered (axis 10 'fresh' series starts 2020-02-01)."""
    a = np.load(LEAD / "axis-11-pre2020/results/trend_1x_daily.npz")
    b = np.load(LEAD / "axis-10-long-history/results/trend_1x_daily.npz")
    ra = _ret(a["eq"], start=1.0)
    rb = _ret(b["eq"], start=1.0)
    # axis-10 first value is already the first day's return from 1.0
    return dict(A=ra, B=rb, ts_A=a["ts"], ts_B=b["ts"], all=np.r_[ra, rb])


def load_carry():
    """Daily simple returns of always-on BTC+ETH carry, 2020-01-01..2025-10-31 (axis 10 recomputation with axis 3's
    simulator, Binance funding, base cost model). Starts from the entry cost (EUR 997.2 on 1000)."""
    c = np.load(LEAD / "axis-10-long-history/results/carry_daily.npz")
    eq = c["eq"]
    r = _ret(eq, start=1000.0)
    return dict(r=r, ts=c["ts"], eq=eq)


def stationary_idx(n, N, H, L, rng):
    """Politis-Romano stationary bootstrap indices, shape (N,H); mean block length L, circular."""
    idx = np.empty((N, H), dtype=np.int64)
    idx[:, 0] = rng.integers(0, n, N)
    p = 1.0 / L
    for t in range(1, H):
        new = rng.random(N) < p
        nxt = (idx[:, t - 1] + 1) % n
        idx[:, t] = np.where(new, rng.integers(0, n, N), nxt)
    return idx


def paths(r, N, H, L, rng):
    return r[stationary_idx(len(r), N, H, L, rng)]


def cum_and_dd(R):
    """R (N,H) daily simple returns -> (cumulative return at H, max drawdown from peak incl. start=1)"""
    eq = np.cumprod(1.0 + R, axis=1)
    peak = np.maximum.accumulate(np.concatenate([np.ones((len(eq), 1)), eq], axis=1), axis=1)[:, 1:]
    dd = (eq / peak - 1.0).min(axis=1)
    return eq[:, -1] - 1.0, dd, eq
