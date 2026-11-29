"""Council-versus-shadow null, version 2 (replaces the per-day Binomial of version 1).
If the LLM brakes add nothing, the council's day return is the engine's day return times (1 - f_t), where f_t is the share of the HELD exposure that is braked on day t,
independent of the market. Brakes are modelled as in arena/perp/trend_council.py:
 - per CONTRACT (6 of them) and per 4-hour BAR (6 a day), and only when the contract is held (a brake on a flat contract changes nothing);
 - a contract is held or flat following a two-state chain calibrated on the engine's own target pattern (results/calibration.json: stay-on probability, stationary share);
 - a brake placed in bar b is in force until `until_ts = min(next bar, now + validity_h)`, validity_h in 1..4 (VALIDITY_MAX_H), i.e. it never outlives its bar: we take the full bar
   (the largest effect, hence the widest band: conservative). A contract braked in one bar can be braked again in the next: P(braked | braked in the previous bar) = p + kappa (1 - p),
   P(braked | not) = p (1 - kappa), which keeps the per-held-contract-bar rate at p; kappa is the persistence of the President's decisions (0 = independent, 0.9 = strongly clustered);
 - the coefficient is 0.5 or 0 with equal chance (as before: nothing has ever been observed);
 - p = the brake rate per HELD contract-bar, calibrated from the structured journal fields (calibrate.py; nothing observed so far, upper 95% bound in calibration.json).
Bands for the pre-registration = union over the two engine scenarios (history real, zero edge) and kappa in {0, 0.5, 0.9}, at block length 160; the range over block lengths 40/160/320 is stored too.
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/gap_power.py  -> results/gap_power.json"""
import json
import time
import numpy as np
from common import *

N = 20000; HMAX = horizon_days(24); SEED = 20261201
PROBS = [0.01, 0.05, 0.20, 0.50]; KAPPAS = [0.0, 0.5, 0.9]; LS = {"main": 160, "short": 40, "long": 320}
CAL = json.load(open(RES / "calibration.json"))
Q = CAL["engine_hold_share"]; A_ON = CAL["engine_stay_on"]; B_ON = (1 - A_ON) * Q / (1 - Q)  # stationary share Q
NC = 6; NB = 6
def q(x, p): return float(np.quantile(x, p))


def f_paths(p, kappa, rng, n=N, chunk=5000):
    """(n, HMAX) float32: share of the held exposure braked, averaged over the 6 bars of each day."""
    out = np.empty((n, HMAX), dtype=np.float32)
    for c0 in range(0, n, chunk):
        m = min(chunk, n - c0)
        held = rng.random((m, NC)) < Q; brk = np.zeros((m, NC), bool)
        for d in range(HMAX):
            u = rng.random((NB, 3, m, NC)); acc = np.zeros(m)
            for b in range(NB):
                held = np.where(held, u[b, 0] < A_ON, u[b, 0] < B_ON)
                pb = np.where(brk, p + kappa * (1 - p), p * (1 - kappa))
                brk = (u[b, 1] < pb) & held
                cut = np.where(u[b, 2] < 0.5, 1.0, 0.5)  # coefficient 0 (exposure cut 1) or 0.5 (cut 0.5)
                k = held.sum(1)
                acc += np.where(k > 0, (brk * cut).sum(1) / np.maximum(k, 1), 0.0)
            out[c0:c0 + m, d] = acc / NB
    return out


def main():
    T = load_trend(); tm = T["all"]; lr = np.log1p(tm); mu = lr.mean()
    res = dict(N=N, seed=SEED, probs=PROBS, kappas=KAPPAS, hold_share=Q, stay_on=A_ON, turn_on=B_ON, gap={})
    rng_f = np.random.default_rng(SEED)
    # engine paths per block length (shared by every brake configuration)
    eng = {}
    for tag, L in LS.items():
        idx = stationary_idx(len(tm), N, HMAX, L, np.random.default_rng(SEED + L))
        R = tm[idx]
        for sn, dr in (("engine_history_pooled", None), ("engine_zero_edge", 0.0)):
            Rs = R if dr is None else np.expm1(np.log1p(R) - mu + dr / 365.0)
            eng[(tag, sn)] = (Rs.astype(np.float64), np.cumprod(1 + Rs, axis=1))
    for p in PROBS:
        for kap in KAPPAS:
            t0 = time.time(); f = f_paths(p, kap, rng_f)
            for (tag, sn), (R, E) in eng.items():
                C = np.cumprod(1 + (1 - f) * R, axis=1)
                for h in HORIZONS_M:
                    H = horizon_days(h); g = 100 * (C[:, H - 1] - E[:, H - 1])
                    res["gap"].setdefault(str(p), {}).setdefault(str(kap), {}).setdefault(tag, {}).setdefault(sn, {})[str(h)] = dict(
                        q025=q(g, .025), q50=q(g, .5), q975=q(g, .975), mean_f=float(f[:, :H].mean()))
            print(f"p={p} kappa={kap} done in {time.time() - t0:.0f}s", flush=True)
    json.dump(res, open(RES / "gap_power.json", "w"), indent=1)


if __name__ == "__main__":
    main()
