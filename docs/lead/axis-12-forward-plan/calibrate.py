"""Calibrates the brake model of the council-vs-shadow null from the STRUCTURED fields of the journal (no free text):
 - `agent_decision.payload.trend.coefficients` (what `brakes_payload` writes; read back as `brakes_from_payload` does: coefficient c in {"0","0.5","1"}, `until_ts`),
 - `trend.targets_bp` / `trend.exposure_bp` (is the contract held, or does the engine want it),
 - `trend_engine_target.payload.targets_bp` (the engine's own position pattern, for how persistent a held contract is).
Unit = one contract in one 4-hour bar ("contract-bar"). ELIGIBLE = the engine target or the account exposure of the contract is non-zero in at least one decision of the bar
(a brake on a contract that is neither wanted nor held changes nothing). BRAKED = a coefficient below 1 whose `until_ts` is after the decision's `ts` appears in a decision of the bar.
Council decisions of both the retired 2x council (`council-perp:trend`) and the 1x council are used (same code and engine; the council layer is the object). -> results/calibration.json
usage: PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/calibrate.py [--journal path]"""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from math import comb

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
INST = ["PF_ETHUSD", "PF_LINKUSD", "PF_LTCUSD", "PF_SOLUSD", "PF_XBTUSD", "PF_XRPUSD"]
HALVES = {0: "0", 1: "0.5", 2: "1"}
COUNCILS = ("council-perp:trend", "council-perp:trend-1x")


def brakes_from_payload(raw):
    """Same reading as arena.perp.trend_council.brakes_from_payload: {instrument: (halves, until_ts)}."""
    out = {}
    if isinstance(raw, dict):
        for inst, b in raw.items():
            try:
                h = next(k for k, v in HALVES.items() if v == b["c"])
                out[str(inst)] = (h, int(b["until_ts"]))
            except (KeyError, TypeError, ValueError, StopIteration):
                continue
    return out


def cp_upper(k, n, alpha=0.05):
    """One-sided Clopper-Pearson upper bound at confidence 1-alpha for k successes in n trials (bisection)."""
    if n == 0: return 1.0
    if k >= n: return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        cdf = sum(comb(n, i) * mid ** i * (1 - mid) ** (n - i) for i in range(k + 1))
        if cdf > alpha: lo = mid
        else: hi = mid
    return hi


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--journal", default=str(REPO / "var-perp/journal/events.jsonl")); a = ap.parse_args()
    bars = defaultdict(lambda: dict(elig=set(), braked=set(), dec=0, brake_dec=0))
    tseq = defaultdict(dict); last_seq = 0
    with open(a.journal) as f:
        for line in f:
            if '"council-perp:trend' not in line: continue
            e = json.loads(line); p = e["payload"]; pf = p.get("portfolio")
            if pf not in COUNCILS: continue
            last_seq = max(last_seq, e["seq"])
            if e["type"] == "trend_engine_target" and p.get("status") == "ok":
                tseq[pf][p["bar_end_ts"]] = [1 if p["targets_bp"].get(i, 0) != 0 else 0 for i in INST]
            elif e["type"] == "agent_decision" and isinstance(p.get("trend"), dict):
                t = p["trend"]; b = bars[(pf, t["bar_end_ts"])]; b["dec"] += 1
                held = [i for i in INST if t.get("targets_bp", {}).get(i, 0) != 0 or t.get("exposure_bp", {}).get(i, 0) != 0]
                b["elig"].update(held)
                br = {i: h for i, (h, u) in brakes_from_payload(t.get("coefficients")).items() if h < 2 and u > e["ts"]}
                if br: b["brake_dec"] += 1
                b["braked"].update(br)
    n_el = sum(len(b["elig"]) for b in bars.values()); n_br = sum(len(b["braked"] & b["elig"]) for b in bars.values())
    n_dec = sum(b["dec"] for b in bars.values()); n_bd = sum(b["brake_dec"] for b in bars.values())
    # persistence of a held contract: two-state chain on the engine's own target pattern (consecutive 4 h bars only)
    on_on = on_tot = off_on = off_tot = 0; hold = tot = 0
    for pf, d in tseq.items():
        ks = sorted(d)
        for k in ks:
            hold += sum(d[k]); tot += len(INST)
        for k0, k1 in zip(ks, ks[1:]):
            if k1 - k0 != 14400: continue
            for x0, x1 in zip(d[k0], d[k1]):
                if x0: on_tot += 1; on_on += x1
                else: off_tot += 1; off_on += x1
    out = dict(journal_last_seq=last_seq, n_bars=len(bars), n_decisions=n_dec, n_decisions_with_brake=n_bd, eligible_contract_bars=n_el, braked_contract_bars=n_br,
               brake_rate_per_eligible_contract_bar=(n_br / n_el if n_el else None), brake_rate_upper95=cp_upper(n_br, n_el),
               engine_hold_share=hold / tot if tot else None, engine_stay_on=on_on / on_tot if on_tot else None, engine_turn_on=off_on / off_tot if off_tot else None,
               engine_bars_used=sum(len(d) for d in tseq.values()))
    json.dump(out, open(HERE / "results/calibration.json", "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
