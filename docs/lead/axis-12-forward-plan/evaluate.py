"""Applies PREREGISTRATION.md mechanically to the arena journal. Read-only. No network.
usage:  .venv/bin/python docs/lead/axis-12-forward-plan/evaluate.py [--journal var-perp/journal/events.jsonl] [--asof 2027-02-27T10:19:25Z] [--json]
--asof defaults to the timestamp of the last journal event. Thresholds come from results/rules.json (made by make_rules.py).
Money in the journal is in micro-euros (ueur). Funding: 'amount_ueur' is what the portfolio PAYS (positive = debit), income = -amount.
Council, Shadow and Carry are evaluated separately; each gets its own level. Level order (the highest wins):
CONTINUE < CAUTION < REVIEW (owner decision: K1, K2, K3, K4) < REDUCE (D4) < RETIRE (D1, F2, E2) < PLUMBING (K5: stop and fix, no statistic is read) < HALTED (the policy halted it) < RETIRED (already retired)."""
import argparse
import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
RULES = json.load(open(HERE / "results/rules.json"))
IDS = dict(council="council-perp:trend-1x", shadow="benchmark-perp:trend-engine-1x", carry="benchmark-perp:carry")
CAP = 1000.0
BAR_S = 14400
GRACE_S = 3600  # a bar round is overdue one hour after its close
LEVEL = ["CONTINUE", "CAUTION", "REVIEW", "REDUCE", "RETIRE", "PLUMBING", "HALTED", "RETIRED"]
LV = {n: i for i, n in enumerate(LEVEL)}
HALVES = {0: "0", 1: "0.5", 2: "1"}
HS = ("1", "3", "6", "12", "24")


def iso(ts): return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ")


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


def load(path, asof):
    D = {k: dict(eq=[], fund=[], fund_missing=[], opened=None, halted=[], retired=[], fills=0, perp_qty=defaultdict(int), bars=set(), dec=0, dec_brake=0,
                 elig_cb=defaultdict(set), brk_cb=defaultdict(set), llm_usd=0.0, blocked=[]) for k in IDS}
    rev = {v: k for k, v in IDS.items()}
    last_ts = 0
    with open(path) as f:
        for line in f:
            if not any(i in line for i in IDS.values()): continue
            e = json.loads(line); p = e["payload"]; k = rev.get(p.get("portfolio"))
            if k is None: continue
            ts = e["ts"]
            if asof is not None and ts > asof: continue
            last_ts = max(last_ts, ts); t = e["type"]; d = D[k]
            if t == "portfolio_opened": d["opened"] = ts
            elif t == "perp_equity":
                d["eq"].append(dict(ts=ts, eq=p["equity_ueur"] / 1e6, col=p.get("collateral_ueur", 0) / 1e6, unr=p.get("unrealized_ueur", 0) / 1e6, gross=p.get("gross_ueur", 0) / 1e6,
                                    spot_qty=p.get("spot_qty") or {}, spot_marks=p.get("spot_marks") or {}, marks=p.get("marks") or {}, fx=(p.get("fx_bid") or 0) / 1e6,
                                    perp_qty=dict(d["perp_qty"])))
            elif t == "funding": d["fund"].append((ts, -p["amount_ueur"] / 1e6))
            elif t == "funding_missing": d["fund_missing"].append((ts, p.get("instrument"), p.get("stamp")))
            elif t == "perp_fill": d["fills"] += 1; d["perp_qty"][p["instrument"]] += p["qty"]
            elif t == "spot_fill": d["fills"] += 1
            elif t == "portfolio_halted": d["halted"].append((ts, p.get("reason")))
            elif t == "portfolio_retired": d["retired"].append((ts, p.get("reason")))
            elif t == "perp_verdict" and not p.get("approved") and "KILL_SWITCH" in (p.get("reasons") or ()): d["blocked"].append(ts)
            elif t == "trend_engine_target": d["bars"].add(p["bar_end_ts"])
            elif t == "council_opinion": d["llm_usd"] += (p.get("cost_uusd") or 0) / 1e6
            elif t == "agent_decision" and k == "council":
                d["llm_usd"] += (p.get("cost_uusd") or 0) / 1e6; d["dec"] += 1
                tr = p.get("trend")
                if isinstance(tr, dict):  # STRUCTURED fields: coefficients (brakes_payload) and the targets / exposure, never the free-text justification
                    be = tr.get("bar_end_ts")
                    for i, v in (tr.get("targets_bp") or {}).items():
                        if v != 0: d["elig_cb"][be].add(i)
                    for i, v in (tr.get("exposure_bp") or {}).items():
                        if v != 0: d["elig_cb"][be].add(i)
                    br = {i: h for i, (h, u) in brakes_from_payload(tr.get("coefficients")).items() if h < 2 and u > ts}
                    if br: d["dec_brake"] += 1
                    d["brk_cb"][be].update(br)
    return D, last_ts


def daily_closes(eq):
    out = {}
    for r in eq: out[r["ts"] // 86400] = r
    return [out[k] for k in sorted(out)]


def stats(eq):
    """cum return, max drawdown on daily closes (peak starts at the opening capital), daily returns."""
    dly = daily_closes(eq); vals = [CAP] + [r["eq"] for r in dly]
    peak, mdd, dd_now = CAP, 0.0, 0.0
    for v in vals:
        peak = max(peak, v); dd_now = v / peak - 1; mdd = min(mdd, dd_now)
    rets = [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))]
    intr = min((r["eq"] for r in eq), default=CAP)
    return dict(cum=eq[-1]["eq"] / CAP - 1 if eq else 0.0, equity=eq[-1]["eq"] if eq else None, max_dd_daily=mdd, dd_now=dd_now, n_days=len(dly), rets=rets, intraday_min_vs_cap=intr / CAP - 1)


def sd(x):
    if len(x) < 2: return None
    m = sum(x) / len(x); return (sum((r - m) ** 2 for r in x) / (len(x) - 1)) ** .5


def cp_value(eq, t0, days):
    cut = t0 + days * 86400; last = None
    for r in eq:
        if r["ts"] <= cut: last = r
    return last["eq"] / CAP - 1 if last else None


def vol_rho(rets, age):
    """Volatility check (rule V1). rho = live daily sd of the engine / historical daily sd, from C1 on (>= min_days daily returns)."""
    V = RULES["vol_check"]
    if age < V["min_days"] or len(rets) < V["min_days"]: return dict(applies=False, rho=None, sd_live=None, sd_hist=V["hist_sd_daily"], rescaled=False)
    s = sd(rets); rho = s / V["hist_sd_daily"]
    return dict(applies=True, rho=rho, sd_live=s, sd_hist=V["hist_sd_daily"], rescaled=abs(rho - 1) > V["tolerance"])


def scale_ret(T, vr):
    """V1: return thresholds are scaled in log terms by rho when the live volatility differs by more than 25%."""
    return math.expm1(vr["rho"] * math.log1p(T)) if vr["rescaled"] else T


def missing_rounds(d, t0, asof):
    """K5 third leg: bar rounds (4 hours, UTC multiples of 14400) due by `asof` (close + 1 h) without a `trend_engine_target` of the portfolio; longest run of consecutive missing rounds."""
    b = (t0 // BAR_S) * BAR_S; due = []
    while b + GRACE_S <= asof:
        due.append(b); b += BAR_S
    miss = [x not in d["bars"] for x in due]; run = best = 0
    for m in miss: run = run + 1 if m else 0; best = max(best, run)
    return dict(due=len(due), missing=sum(miss), longest_run=best, missing_ts=[iso(x) for x, m in zip(due, miss) if m][:6])


def plumbing(d, t0, asof, with_rounds):
    """K5: policy halt, funding_missing events, two consecutive missed 4-hour rounds (trend portfolios). Returns (reasons, detail)."""
    why = []; det = dict(halted=[dict(ts=iso(ts), reason=r) for ts, r in d["halted"]], funding_missing=len(d["fund_missing"]))
    if d["halted"]: why.append(f"K5: halted by policy at {iso(d['halted'][0][0])} ({d['halted'][0][1]})")
    if d["fund_missing"]: why.append(f"K5: {len(d['fund_missing'])} funding_missing event(s), first at {iso(d['fund_missing'][0][0])} ({d['fund_missing'][0][1]})")
    if with_rounds:
        m = missing_rounds(d, t0, asof); det["rounds"] = m
        if m["longest_run"] >= 2: why.append(f"K5: {m['longest_run']} consecutive 4-hour rounds missing ({m['missing']} of {m['due']} due; first {', '.join(m['missing_ts'][:3])})")
    return why, det


def warnings(d):
    """Orders refused with KILL_SWITCH (kill switch or absence pause). A warning only: no threshold, level or statistic depends on it."""
    b = d["blocked"]
    if not b: return []
    return [f"{len(b)} order(s) refused with KILL_SWITCH (kill switch or absence pause, first {iso(b[0])}, last {iso(b[-1])}): days without entries are inside the statistics below; check `arena ack` / `arena unkill`"]


def state_level(d, level, why):
    """halted / retired states override the statistical level."""
    if d["retired"]: return LV["RETIRED"], [f"already retired at {iso(d['retired'][-1][0])} ({d['retired'][-1][1]}): nothing further to decide"] + why
    return level, why


def trend_verdict(name, d, asof):
    R = RULES["trend"]; t0 = d["opened"]; age = (asof - t0) / 86400
    S = stats(d["eq"]); vr = vol_rho(S["rets"], age); DD = RULES["dd"]
    out = dict(portfolio=IDS[name], opened=iso(t0), age_days=round(age, 1), equity=S["equity"], cum_pct=100 * S["cum"], max_dd_daily_pct=100 * S["max_dd_daily"], dd_now_pct=100 * S["dd_now"],
               intraday_min_pct=100 * S["intraday_min_vs_cap"], halted=d["halted"], retired=d["retired"], vol=vr, checkpoints={})
    level = 0; why = []
    p = DD["p_dd"]
    txt = lambda g: (f"history-real {100*p['history_real']['12'][g]['main']:.0f}% / zero-edge {100*p['zero_edge']['12'][g]['main']:.0f}% within 12 m, "
                     f"{100*p['history_real']['24'][g]['main']:.0f}% / {100*p['zero_edge']['24'][g]['main']:.0f}% within 24 m")
    if S["max_dd_daily"] <= DD["review50"]: level = LV["REVIEW"]; why.append(f"K1 REVIEW: daily-close drawdown {100*S['max_dd_daily']:.1f}% <= -50% (owner decision: retire, reduce or continue; reached by {txt('50')})")
    elif S["max_dd_daily"] <= DD["review40"]: level = LV["REVIEW"]; why.append(f"K2 REVIEW: daily-close drawdown {100*S['max_dd_daily']:.1f}% <= -40% (owner decision; reached by {txt('40')})")
    if S["max_dd_daily"] <= DD["halt"] and not d["halted"]: why.append("K0: drawdown <= -60% but no portfolio_halted event: the policy halt did not fire (plumbing)"); level = max(level, LV["PLUMBING"])
    if vr["rescaled"]: why.append(f"V1: live daily sd {100*vr['sd_live']:.2f}% vs historical {100*vr['sd_hist']:.2f}% (rho {vr['rho']:.2f}): return thresholds rescaled")
    cautions = []
    for h in HS:
        days = RULES["checkpoint_days"][h]
        if age < days: continue
        c = cp_value(d["eq"], t0, days); th = {k: scale_ret(R[h][k], vr) for k in ("hist_q05", "hist_q25", "null_q95", "null_q99")}
        if int(h) < 6: v = "INFORMATIVE ONLY (no return-based decision before 6 months)"; lv = 0
        elif c < th["hist_q05"]: v = "D1 RETIRE (live below the 5th percentile of the historical-edge distribution)"; lv = LV["RETIRE"]
        elif c < th["hist_q25"]: v = "D2 CAUTION (below the 25th percentile of the historical-edge distribution)"; lv = LV["CAUTION"]; cautions.append(h)
        elif c > th["null_q99"]: v = "D3 SUPPORTED strongly (above the 99th percentile of the zero-edge distribution)"; lv = 0
        elif c > th["null_q95"]: v = "D3 SUPPORTED (above the 95th percentile of the zero-edge distribution)"; lv = 0
        else: v = "CONTINUE (uninformative: inside the band that a zero-edge and a real-edge engine both produce)"; lv = 0
        out["checkpoints"][h] = dict(days=days, cum_pct=100 * c, thresholds_pct={k: 100 * x for k, x in th.items()}, verdict=v)
        if lv > 0 or v.startswith("D3"): why.append(f"checkpoint {h} m: {v}")
        level = max(level, lv)
    if "12" in cautions and "24" in cautions and level < LV["REDUCE"]: level = LV["REDUCE"]; why.append("D4 REDUCE: CAUTION at both 12 and 24 months (replace by 0.5x, owner approval)")
    pw, det = plumbing(d, t0, asof, True); out["plumbing"] = det
    if pw: level = max(level, LV["PLUMBING"]); why = pw + ["statistics below are shown, not read (K5)"] + why
    if d["halted"]: level = max(level, LV["HALTED"])
    level, why = state_level(d, level, why)
    out["level"] = LEVEL[level]; out["reasons"] = why or ["no rule triggered"]; out["warnings"] = warnings(d)
    return out, S


def gap_verdict(D, asof, vr_shadow):
    c, s = D["council"], D["shadow"]
    sm = {r["ts"]: r["eq"] for r in s["eq"]}; cm = {r["ts"]: r["eq"] for r in c["eq"]}
    ts_all = sorted(t for t in cm if t in sm)
    t0 = c["opened"]; age = (asof - t0) / 86400
    if not ts_all: return dict(note="no aligned equity points")
    gap_pts = 100 * (cm[ts_all[-1]] - sm[ts_all[-1]]) / CAP  # percentage points of the EUR 1,000 capital
    el = sum(len(v) for v in c["elig_cb"].values()); br = sum(len(c["brk_cb"][b] & c["elig_cb"][b]) for b in c["elig_cb"])
    p_hat = br / el if el else 0.0
    rows = sorted(float(k) for k in RULES["gap"]); row = next((r for r in rows if r >= p_hat), rows[-1])  # smallest row at or above the observed rate (conservative)
    n_b, n_dec = c["dec_brake"], c["dec"]; kmin = RULES["brake_row_min_decisions_with_brake"]
    key = next(k for k in RULES["gap"] if float(k) == row)
    out = dict(gap_pts=gap_pts, n_council_decisions=n_dec, n_decisions_with_a_brake=n_b, eligible_contract_bars=el, braked_contract_bars=br, brake_rate_per_held_contract_bar=p_hat, band_row=row,
               llm_cost_usd=c["llm_usd"], vol_rho=vr_shadow, checkpoints={})
    sc = vr_shadow["rho"] if vr_shadow["rescaled"] else 1.0
    for h in HS:
        days = RULES["checkpoint_days"][h]
        if age < days: continue
        cut = t0 + days * 86400; ok = [t for t in ts_all if t <= cut]
        g = 100 * (cm[ok[-1]] - sm[ok[-1]]) / CAP if ok else None
        band = RULES["gap"][key][h]; lo, hi = band["lo"] * sc, band["hi"] * sc
        if n_b < kmin: v = f"G0 NO EVIDENCE (fewer than {kmin} decisions with a brake: the council is the engine, the LLM layer is untested)"
        elif g < lo: v = "G1 BRAKES HURT (gap below the 2.5th percentile of the brakes-add-nothing distribution): remove the LLM layer"
        elif g > hi: v = "G2 BRAKES HELP (gap above the 97.5th percentile of the brakes-add-nothing distribution)"
        else: v = "G3 ADDS NOTHING (inside the brakes-add-nothing band)" + ("; at 24 months: retire the LLM layer, keep the engine" if h == "24" else "")
        out["checkpoints"][h] = dict(gap_pts=g, band=dict(lo=lo, hi=hi), verdict=v)
    return out


def carry_legs(d, t0, asof):
    """Hedge integrity at the scheduled rounds (every 4 hours, UTC): per round the margin ratio and the four leg ratios (leg notional in EUR / (leg_share x equity)), from the last perp_equity
    event within the hour before the round. Spot leg = spot_qty x spot_mark; perp leg = |sum of the perp fills| x perp mark. Returns the list of rounds, oldest first."""
    X = RULES["carry_rules"]; lo, hi = X["hedge_band"]; rounds = []
    eq = d["eq"]; j = 0; last = None; b = (t0 // BAR_S + 1) * BAR_S
    while b <= asof:
        while j < len(eq) and eq[j]["ts"] <= b: last = eq[j]; j += 1
        if last is not None and b - last["ts"] <= GRACE_S and last["fx"] > 0 and last["eq"] > 0:
            legs = {}
            for inst, q in last["spot_qty"].items():
                tgt = X["leg_share"] * last["eq"] * last["fx"]  # target in USD
                legs[inst + ":spot"] = (q / 1e8) * (last["spot_marks"].get(inst, 0) / 1e6) / tgt
                legs[inst + ":perp"] = abs(last["perp_qty"].get(inst, 0) / 1e8) * (last["marks"].get(inst, 0) / 1e6) / tgt
            margin = (last["col"] + last["unr"]) / last["gross"] if last["gross"] else None
            out_band = {k: v for k, v in legs.items() if not (lo <= v <= hi)}
            rounds.append(dict(round=iso(b), margin=margin, legs=legs, out_of_band=out_band, bad=bool(out_band) or (margin is not None and margin < X["margin_ratio_alert"])))
        b += BAR_S
    return rounds


def carry_verdict(d, asof):
    C = RULES["carry"]; X = RULES["carry_rules"]; t0 = d["opened"]; age = (asof - t0) / 86400
    S = stats(d["eq"])

    def fund(days):
        cut = asof - days * 86400
        return sum(a for ts, a in d["fund"] if cut < ts <= asof)
    f30, f90 = fund(30), fund(90)
    eq_mean = sum(r["eq"] for r in d["eq"]) / max(1, len(d["eq"]))
    ann30 = 100 * f30 / eq_mean * 365 / min(30, max(age, 1)) if eq_mean else 0.0
    streak = 0; byday = defaultdict(float)
    for ts, a in d["fund"]: byday[ts // 86400] += a
    days = sorted({r["ts"] // 86400 for r in d["eq"]})
    for dday in reversed(days):  # consecutive daily evaluations, back from the as-of date, with a negative trailing-30-day funding income (portfolio at least 30 days old)
        if dday * 86400 < t0 + 30 * 86400: break
        inc = sum(byday.get(x, 0.0) for x in range(dday - 29, dday + 1))
        if inc < 0: streak += 1
        else: break
    rounds = carry_legs(d, t0, asof)
    last = d["eq"][-1] if d["eq"] else None
    margin = (last["col"] + last["unr"]) / last["gross"] if last and last["gross"] else None
    s = sd(S["rets"]); s = s * 100 if s is not None else None
    out = dict(portfolio=IDS["carry"], opened=iso(t0), age_days=round(age, 1), equity=S["equity"], cum_pct=100 * S["cum"], max_dd_daily_pct=100 * S["max_dd_daily"], intraday_min_pct=100 * S["intraday_min_vs_cap"],
               funding_income_30d_eur=f30, funding_income_90d_eur=f90, funding_annualised_30d_pct=ann30, negative_funding_streak_days=streak, perp_margin_ratio=margin, daily_sd_pct=s,
               hist_noise_sd_pct=X["noise_sd_daily_pct"], halted=d["halted"], retired=d["retired"], scheduled_rounds_checked=len(rounds), last_rounds=rounds[-2:], checkpoints={})
    level = 0; why = []
    if S["max_dd_daily"] <= RULES["dd"]["carry_alert"]: level = LV["REVIEW"]; why.append(f"K3 REVIEW: daily-close drawdown {100*S['max_dd_daily']:.2f}% <= -3% (investigate the hedge, flatten if not explained)")
    if len(rounds) >= 2 and rounds[-1]["bad"] and rounds[-2]["bad"]:
        level = max(level, LV["REVIEW"]); bits = []
        for r in rounds[-2:]:
            bits.append(f"{r['round']}: margin {r['margin']:.2f}" + (f", legs out of band {', '.join(f'{k} {v:.2f}' for k, v in r['out_of_band'].items())}" if r["out_of_band"] else ""))
        why.append("K4 REBALANCE NOW (two consecutive scheduled rounds with a margin ratio < 0.35 or a leg outside 0.8 to 1.25): " + " | ".join(bits))
    elif rounds and rounds[-1]["bad"]: why.append(f"K4 WATCH: round {rounds[-1]['round']} has a margin ratio < 0.35 or a leg outside the band (one round; K4 needs two in a row)")
    if streak >= X["streak_days_suspend"]: level = max(level, LV["RETIRE"]); why.append(f"F2 SUSPEND: trailing-30d funding income negative for {streak} days (>= {X['streak_days_suspend']}; history max {X['historical_longest_negative_30d_run_days']})")
    elif streak > 0: level = max(level, LV["CAUTION"]); why.append(f"F1 ALERT: trailing-30d funding income negative for {streak} days")
    if age >= 90 and eq_mean and 100 * f90 / eq_mean <= X["funding90_suspend_pct_equity"]: level = max(level, LV["RETIRE"]); why.append(f"F2 SUSPEND: 90-day funding income {100*f90/eq_mean:.2f}% of equity <= {X['funding90_suspend_pct_equity']}%")
    for h in HS:
        dd_ = RULES["checkpoint_days"][h]
        if age < dd_: continue
        c = cp_value(d["eq"], t0, dd_); th = C[h]
        hurdle = (1 + X["hurdle_annual_cash"]) ** (dd_ / 365) - 1
        v = ("E1 EARNING (above the 95th percentile of the no-carry noise)" if c > th["null_q95"] else "NOT DISTINGUISHABLE from the no-carry noise") + ("; beats the cash hurdle" if c > hurdle else "; below the cash hurdle")
        if h in ("12", "24") and c <= 0: v += " -> E2 RETIRE (a cash substitute that lost money over a year)"; level = max(level, LV["RETIRE"]); why.append(f"checkpoint {h} m: return {100*c:.2f}% <= 0 (E2)")
        out["checkpoints"][h] = dict(cum_pct=100 * c, null_q95_pct=100 * th["null_q95"], hurdle_pct=100 * hurdle, regime_median_pct={k: 100 * x for k, x in th["scen_median"].items()}, verdict=v)
    pw, det = plumbing(d, t0, asof, False); out["plumbing"] = det
    if pw: level = max(level, LV["PLUMBING"]); why = pw + ["statistics below are shown, not read (K5)"] + why
    if d["halted"]: level = max(level, LV["HALTED"])
    level, why = state_level(d, level, why)
    out["level"] = LEVEL[level]; out["reasons"] = why or ["no rule triggered"]; out["warnings"] = warnings(d)
    return out


def evaluate(path, asof_iso=None):
    asof = int(dt.datetime.fromisoformat(asof_iso.replace("Z", "+00:00")).timestamp()) if asof_iso else None
    D, last = load(path, asof)
    asof = asof or last
    res = dict(asof=iso(asof), source=Path(path).name)
    for k in ("council", "shadow"):
        if D[k]["opened"] is None: res[k] = dict(error="portfolio_opened not found"); continue
        res[k], _ = trend_verdict(k, D[k], asof)
    if "level" in res.get("shadow", {}) and "level" in res.get("council", {}):
        g = gap_verdict(D, asof, res["shadow"]["vol"])
        bad = [k for k in ("council", "shadow") if LV[res[k]["level"]] >= LV["PLUMBING"]]
        if bad: g["not_read"] = f"{' and '.join(bad)} {', '.join(res[k]['level'] for k in bad)}: the gap is not read"
        res["gap"] = g
    res["carry"] = carry_verdict(D["carry"], asof) if D["carry"]["opened"] else dict(error="portfolio_opened not found")
    if "level" in res.get("shadow", {}): res["engine_decision"] = res["shadow"]["level"]  # the Shadow is the engine; the Council carries its own level
    return res


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--journal", default=str(REPO / "var-perp/journal/events.jsonl")); ap.add_argument("--asof"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = evaluate(a.journal, a.asof)
    if a.json: print(json.dumps(res, indent=1, default=str)); return
    print(f"as of {res['asof']}  ({res['source']})")
    for k in ("shadow", "council", "carry"):
        r = res[k]
        if "error" in r: print(k, r["error"]); continue
        print(f"\n[{k}] {r['portfolio']} opened {r['opened']} age {r['age_days']} d  equity {r['equity']:.2f}  cum {r['cum_pct']:+.2f}%  maxDD(daily) {r['max_dd_daily_pct']:.2f}%  -> {r['level']}")
        for w in r["reasons"]: print("   -", w)
        for w in r["warnings"]: print("   WARNING:", w)
        for h, c in r["checkpoints"].items(): print(f"   checkpoint {h} m: {c['cum_pct']:+.2f}%  {c['verdict']}")
        if k != "carry":
            v = r["vol"]
            print("   volatility check V1: " + (f"live daily sd {100*v['sd_live']:.2f}% vs historical {100*v['sd_hist']:.2f}% (rho {v['rho']:.2f})" + ("  -> thresholds rescaled" if v["rescaled"] else "  -> within 25%, not rescaled") if v["applies"] else f"not applicable yet (needs 30 daily returns; historical sd {100*v['sd_hist']:.2f}%)"))
        pl = r["plumbing"]
        print(f"   plumbing: halts {len(pl['halted'])}, funding_missing {pl['funding_missing']}" + (f", 4-hour rounds due {pl['rounds']['due']}, missing {pl['rounds']['missing']} (longest run {pl['rounds']['longest_run']})" if "rounds" in pl else ""))
        if k == "carry":
            print(f"   funding income 30d {r['funding_income_30d_eur']:+.3f} EUR (annualised {r['funding_annualised_30d_pct']:+.2f}%), 90d {r['funding_income_90d_eur']:+.3f}; negative streak {r['negative_funding_streak_days']} d; "
                  f"margin ratio {r['perp_margin_ratio']}; daily sd {r['daily_sd_pct']} vs hist {r['hist_noise_sd_pct']:.3f}%; intraday min {r['intraday_min_pct']:.2f}%; scheduled rounds checked {r['scheduled_rounds_checked']}")
            for rd in r["last_rounds"]: print(f"   round {rd['round']}: margin {rd['margin']:.2f}, legs " + ", ".join(f"{kk} {vv:.2f}" for kk, vv in rd["legs"].items()) + ("  BAD" if rd["bad"] else ""))
    g = res.get("gap")
    if g:
        print(f"\n[gap] council - shadow = {g.get('gap_pts', float('nan')):+.3f} points of capital; council decisions {g.get('n_council_decisions')}, with a brake {g.get('n_decisions_with_a_brake')}; "
              f"braked {g.get('braked_contract_bars')} of {g.get('eligible_contract_bars')} held contract-bars (band row {g.get('band_row'):g}); LLM cost ${g.get('llm_cost_usd', 0):.2f}")
        if g.get("not_read"): print("   " + g["not_read"])
        for h, c in g.get("checkpoints", {}).items(): print(f"   checkpoint {h} m: gap {c['gap_pts']:+.3f}  band [{c['band']['lo']:+.2f}, {c['band']['hi']:+.2f}]  {c['verdict']}")


if __name__ == "__main__":
    main()
