"""Renders README.md and PREREGISTRATION.md from results/*.json so that every number in the text is the one evaluate.py uses.
usage: .venv/bin/python docs/lead/axis-12-forward-plan/build_docs.py"""
import json
import datetime as dt
from common import *

S = json.load(open(RES / "stats.json")); P = json.load(open(RES / "power.json")); K = json.load(open(RES / "carry_power.json")); R = json.load(open(RES / "rules.json"))
G = json.load(open(RES / "gap_power.json")); F = json.load(open(RES / "carry_funding.json")); A = json.load(open(RES / "alarms.json")); CAL = json.load(open(RES / "calibration.json"))
TG = ("short", "main", "long")
T0 = 1795861165  # portfolio_opened ts of the three portfolios (journal)
HS = [str(h) for h in HORIZONS_M]
LAB = {"1": "1 month", "3": "3 months", "6": "6 months", "12": "12 months", "24": "24 months"}


def pc(x, d=1, sign=False): return f"{100 * x:+.{d}f}%" if sign else f"{100 * x:.{d}f}%"
def date(days): return dt.datetime.fromtimestamp(T0 + days * 86400, dt.timezone.utc).strftime("%Y-%m-%d")
def table(head, rows): return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


tp, t1, t2, cp = S["trend_pooled"], S["trend_2017_2019"], S["trend_2020_2025"], S["carry_2020_2025"]
stat_rows = []
for nm, d in (("Trend 1x, 2017-09 to 2025-10 (pooled)", tp), ("Trend 1x, 2017-2019", t1), ("Trend 1x, 2020-2025", t2), ("Carry BTC+ETH, 2020-2025", cp)):
    stat_rows.append([nm, d["n"], f"{d['mean_daily_pct']:.3f}%", f"{d['sd_daily_pct']:.3f}%", f"{d['ann_mean_pct']:.1f}% / {d['ann_sd_pct']:.1f}%", f"{d['sharpe']:.2f}",
                      f"{d['skew']:.1f} / {d['ex_kurt']:.0f}", f"{d['acf_r'][0]:+.2f}", f"{d['acf_abs'][0]:+.2f}", f"{d['ljung_box_Q10_r']:.0f}", f"{d['max_dd_pct']:.1f}%"])
stat_tab = table(["Series", "Days", "Mean/day", "Sd/day", "Ann. mean / sd", "Sharpe", "Skew / ex. kurtosis", "ACF(1) r", "ACF(1) abs r", "Ljung-Box Q(10)", "Max DD"], stat_rows)
yr_tab = table(["Year", "Trend 1x", "Carry"], [[y, f"{S['trend_by_year']['A'].get(y, S['trend_by_year']['B'].get(y))['ret_pct']:+.1f}%" if (y in S['trend_by_year']['A'] or y in S['trend_by_year']['B']) else "n/a",
                f"{S['carry_by_year'][y]['ret_pct']:+.1f}%" if y in S["carry_by_year"] else "n/a"] for y in ["2017", "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"]])
vr = S["vr_trend"]; vc = S["vr_carry"]
vr_tab = table(["Mean block length (days)", "Trend: 7 d", "30 d", "91 d", "182 d", "Carry: 7 d", "30 d", "91 d", "182 d"],
               [[L] + [f"{vr[L][h]:.2f}" for h in ("7", "30", "91", "182")] + [f"{vc[L][h]:.2f}" for h in ("7", "30", "91", "182")] for L in vr])
rg = S["trend_regimes"]; rc = S["carry_regimes"]
reg_tab = table(["Condition (previous 30 days)", "Trend: mean bp/day", "Trend: sd/day", "Carry: mean bp/day", "Carry: sd/day"],
                [[k.replace("prev30_", "").replace("_", " "), f"{rg[k]['mean_daily_bp']:+.1f}", f"{rg[k]['sd_daily_pct']:.2f}%", f"{rc[k]['mean_daily_bp']:+.1f}", f"{rc[k]['sd_daily_pct']:.3f}%"] for k in ("prev30_vol_low", "prev30_vol_mid", "prev30_vol_high", "prev30_ret_pos", "prev30_ret_neg")])

pm = P["trend"]["main"]["power"]
trend_power = table(["Horizon", "Date of checkpoint", "P(return > 0), historical edge real (2017-25)", "P(return > 0), 2020-25 edge (about zero)", "Zero-edge 95th pct (the 'distinguishable from zero' bar)",
                     "P(clears the bar) edge real / zero edge", "Edge needed for 80% power (log, per year)"],
                    [[LAB[h], date(R["checkpoint_days"][h]), pc(pm[h]["scen"]["pooled_history"]["p_positive"], 0), pc(pm[h]["scen"]["modern_history"]["p_positive"], 0), pc(pm[h]["null_cum_q95"], 0, True),
                      f"{pc(pm[h]['scen']['pooled_history']['p_gt_null_q95'], 0)} / {pc(pm[h]['scen']['modern_history']['p_gt_null_q95'], 0)}", f"{pm[h]['mde80_annual_log_edge_pct']:.0f}%"] for h in HS])
trend_fp = table(["Horizon", "P(return > 0) if true edge is zero", "Zero-edge 5th / 50th / 95th / 99th pct of the return", "Naive t > 1.645 false positives (nominal 5%)"],
                 [[LAB[h], pc(pm[h]["null_fp_positive"], 0), " / ".join(pc(pm[h]["null_cum_" + k], 0, True) for k in ("q05", "q50", "q95", "q99")), pc(pm[h]["null_fp_naive_t_1p645"], 1)] for h in HS])
trend_fail = table(["Horizon", "Historical-edge 5th pct (RETIRE line)", "25th pct (CAUTION line)", "Median", "P(RETIRE line hit) edge real / zero edge", "P(CAUTION line hit) edge real / zero edge"],
                   [[LAB[h], pc(pm[h]["scen"]["pooled_history"]["cum_q05"], 1, True), pc(pm[h]["scen"]["pooled_history"]["cum_q25"], 1, True), pc(pm[h]["scen"]["pooled_history"]["cum_q50"], 1, True),
                     f"{pc(pm[h]['scen']['pooled_history']['p_below_ref_q05'], 0)} / {pc(pm[h]['scen']['modern_history']['p_below_ref_q05'], 0)}",
                     f"{pc(pm[h]['scen']['pooled_history']['p_below_ref_q25'], 0)} / {pc(pm[h]['scen']['modern_history']['p_below_ref_q25'], 0)}"] for h in HS])
dd = P["trend"]["main"]["dd"]
dd_tab = table(["Horizon", "Median max DD", "P(DD worse than -30%)", "-40%", "-50%", "-60%"],
               [[LAB[h] + " (edge real)", pc(dd["pooled_history"][h]["median"], 0, True)] + [pc(dd["pooled_history"][h]["p_worse_than"][g], 0) for g in ("30", "40", "50", "60")] for h in ("3", "6", "12", "24")] +
               [[LAB[h] + " (zero edge)", pc(dd["null"][h]["median"], 0, True)] + [pc(dd["null"][h]["p_worse_than"][g], 0) for g in ("30", "40", "50", "60")] for h in ("6", "12", "24")])
gk = G["gap"]
def gband(pr, h, tag="main"):
    return (min(gk[pr][k][tag][sn][h]["q025"] for k in gk[pr] for sn in gk[pr][k][tag]), max(gk[pr][k][tag][sn][h]["q975"] for k in gk[pr] for sn in gk[pr][k][tag]))
gap_tab = table(["Brake rate per held contract-bar", "Horizon", "Persistence kappa = 0.5, engine edge real: 2.5th / 50th / 97.5th pct (points of capital)", "same, engine edge zero",
                 "Band used: union over kappa 0 / 0.5 / 0.9 and both engines (L=160)", "Range of the band over L = 40 / 160 / 320"],
                [[f"{100 * float(pr):g}%", LAB[h],
                  f"{gk[pr]['0.5']['main']['engine_history_pooled'][h]['q025']:+.2f} / {gk[pr]['0.5']['main']['engine_history_pooled'][h]['q50']:+.2f} / {gk[pr]['0.5']['main']['engine_history_pooled'][h]['q975']:+.2f}",
                  f"{gk[pr]['0.5']['main']['engine_zero_edge'][h]['q025']:+.2f} / {gk[pr]['0.5']['main']['engine_zero_edge'][h]['q50']:+.2f} / {gk[pr]['0.5']['main']['engine_zero_edge'][h]['q975']:+.2f}",
                  f"[{gband(pr, h)[0]:+.2f}, {gband(pr, h)[1]:+.2f}]", f"[{R['gap'][pr][h]['range_lo']:+.2f}, {R['gap'][pr][h]['range_hi']:+.2f}]"]
                 for pr in gk for h in ("3", "12", "24")])
kh = K["horizons"]
carry_power = table(["Horizon", "No-carry noise: 5th / 50th / 95th pct", "P(return > 0) if funding is 3.3% (2022-25) / 2.1% / 1.3% / 0% a year", "P(clears the noise 95th pct): same four regimes", "Median return: same four regimes"],
                    [[LAB[h], " / ".join(pc(kh[h]["null_q" + k], 2, True) for k in ("05", "50", "95")),
                      " / ".join(pc(kh[h]["scen"][s]["p_positive"], 0) for s in ("recent_2022_2025", "regime_2.1pct", "regime_1.3pct", "regime_0pct")),
                      " / ".join(pc(kh[h]["scen"][s]["p_gt_null_q95"], 0) for s in ("recent_2022_2025", "regime_2.1pct", "regime_1.3pct", "regime_0pct")),
                      " / ".join(pc(kh[h]["scen"][s]["cum_q50"], 2, True) for s in ("recent_2022_2025", "regime_2.1pct", "regime_1.3pct", "regime_0pct"))] for h in HS])
kd = K["dd"]
carry_dd = table(["Scenario (12 months)", "Median max DD", "5th pct", "0.1th pct", "P(DD worse than -1%)", "-2%", "-3%"],
                 [[s, f"{kd[s]['12']['median_pct']:.2f}%", f"{kd[s]['12']['q05_pct']:.2f}%", f"{kd[s]['12']['q001_pct']:.2f}%"] + [pc(kd[s]["12"]["p_worse"][g], 1) for g in ("1", "2", "3")] for s in kd])
tr = K["trailing"]
cp_days = {h: R["checkpoint_days"][h] for h in HS}
chk_tab = table(["Checkpoint", "As-of date (UTC, 10:19 = opening time)", "Days since opening", "What it is for"],
                [["C0", date(14), 14, "Operations check only: journal complete, fills, funding sign, no halt. No statistic is read."]] +
                [[f"C{i + 1}", date(cp_days[h]), cp_days[h], desc] for i, (h, desc) in enumerate(zip(HS, [
                    "Risk and plumbing. Kill rules apply; no return-based decision.", "Risk and plumbing. Kill rules apply; no return-based decision.",
                    "First return-based decision (RETIRE / CAUTION lines). Carry: first test against the no-carry noise.", "Main decision point for both candidates.", "Final evaluation of season-1 candidates."]))])
def rv(r, d=1): return f"{100 * r['value']:+.{d}f}% [{100 * r['lo']:+.{d}f}, {100 * r['hi']:+.{d}f}]"
thr = table(["Checkpoint", "RETIRE line (5th pct, edge real)", "CAUTION line (25th pct)", "SUPPORTED bar (zero-edge 95th pct)", "STRONG bar (99th pct)", "Carry: no-carry noise 95th pct", "Carry: cash hurdle (2%/yr)"],
            [[f"C{i + 1} {LAB[h]}", rv(R["trend"][h]["range"]["hist_q05"]), rv(R["trend"][h]["range"]["hist_q25"]), rv(R["trend"][h]["range"]["null_q95"]), rv(R["trend"][h]["range"]["null_q99"]),
              rv(R["carry"][h]["range"]["null_q95"], 2), pc((1.02) ** (cp_days[h] / 365) - 1, 2, True)] for i, h in enumerate(HS)])
sens_tab = table(["Horizon", "RETIRE line: L=40 / 160 / 320", "CAUTION line", "SUPPORTED bar", "STRONG bar"],
                 [[LAB[h]] + [" / ".join(pc(P["trend"][t]["power"][h]["scen"]["pooled_history"][k], 1, True) for t in TG) for k in ("cum_q05", "cum_q25")] +
                  [" / ".join(pc(P["trend"][t]["power"][h]["null_cum_" + k], 1, True) for t in TG) for k in ("q95", "q99")] for h in HS])
def kt(t): return K["horizons"] if t == "main" else K["sens"][t]["horizons"]
sens_carry = table(["Horizon", "No-carry noise 95th pct: L=40 / 160 / 320", "Median if funding 3.3% / yr", "2.1% / yr", "1.3% / yr", "0% / yr"],
                   [[LAB[h], " / ".join(pc(kt(t)[h]["null_q95"], 2, True) for t in TG)] + [" / ".join(pc(kt(t)[h]["scen"][s_]["cum_q50"], 2, True) for t in TG) for s_ in ("recent_2022_2025", "regime_2.1pct", "regime_1.3pct", "regime_0pct")] for h in HS])
gap_thr = table(["Brake-rate row (per held contract-bar)"] + [LAB[h] for h in HS], [[f"{100 * float(pr):g}%"] + [f"[{R['gap'][pr][h]['lo']:+.2f}, {R['gap'][pr][h]['hi']:+.2f}] (range {R['gap'][pr][h]['range_lo']:+.1f} to {R['gap'][pr][h]['range_hi']:+.1f})" for h in HS] for pr in R["gap"]])
carry_med = table(["Checkpoint", "Median if funding 3.3%/yr", "2.1%/yr", "1.3%/yr", "0%/yr"],
                  [[LAB[h]] + [rv(R["carry"][h]["range"]["scen_median"][s], 2) for s in ("recent_2022_2025", "regime_2.1pct", "regime_1.3pct", "regime_0pct")] for h in HS])

# ---- alarm rates (K1/K2 at any date + D1 at C3, C4, C5)
am = A["by_L"]["main"]
def al(m, w, k): return pc(am[m][w][k], 0)
def alr(w, k, m):
    v = [A["by_L"][t][m][w][k] for t in TG]; return f"{100 * min(v):.0f}% to {100 * max(v):.0f}%"
alarm_tab = table(["Look (daily closes, any date unless stated)", "history real: 12 months", "history real: 24 months", "zero edge: 12 months", "zero edge: 24 months"],
                  [["K2 REVIEW: drawdown <= -40%"] + [al(m, w, "K2_dd40_any_date") for m in ("history_real", "zero_edge") for w in ("12", "24")]]
                  + [["K1 REVIEW: drawdown <= -50% (a subset of K2)"] + [al(m, w, "K1_dd50_any_date") for m in ("history_real", "zero_edge") for w in ("12", "24")]]
                  + [["K0 policy halt: drawdown <= -60%"] + [al(m, w, "K0_dd60_any_date") for m in ("history_real", "zero_edge") for w in ("12", "24")]]
                  + [[f"D1 RETIRE at C{i} ({LAB[str(h)]})"] + [(pc(am[m][w]["D1_at"][str(h)], 0) if str(h) in am[m][w]["D1_at"] else "not yet") for m in ("history_real", "zero_edge") for w in ("12", "24")] for i, h in ((3, 6), (4, 12), (5, 24))]
                  + [["D1 at any of C3, C4, C5"] + [al(m, w, "D1_any") for m in ("history_real", "zero_edge") for w in ("12", "24")]]
                  + [["**Any of K2 or D1 (all looks combined)**"] + [al(m, w, "any_review_or_retire_K2_or_D1") for m in ("history_real", "zero_edge") for w in ("12", "24")]]
                  + [["Same, range over L = 40 / 160 / 320"] + [alr(w, "any_review_or_retire_K2_or_D1", m) for m in ("history_real", "zero_edge") for w in ("12", "24")]])
# ---- carry funding (F2)
fc = F["chosen"]; FS = fc["S"]; FX = str(fc["X_pct"]); fm = F["scen"]["main"]
def fl(lv, w, t="main"): return F["scen"][t][lv][w]["p_combined"][FX][str(FS)]
def smin(lv, w="12", t="main"): return next(S_ for S_ in range(10, 181) if F["scen"][t][lv][w]["p_combined"][FX][str(S_)] <= 0.10)
f2_tab = table(["Funding income level (a year, on equity)", "P(trailing-30d income negative for 30 / 45 / 60 / 90 days in a row at some point in 12 months)", f"Chosen rule (S = {FS} days, 90-day income <= -{fc['X_pct']:g}%): false-suspend rate, 12 months",
                "same, 24 months", "L = 40 / 320, 12 months", f"S needed for 10% in 12 months"],
               [[f"{100 * float(lv):g}%"] + [" / ".join(pc(fm[lv]["12"]["p_streak_ge"][str(S_)], 0) for S_ in (30, 45, 60, 90)), pc(fl(lv, "12"), 1), pc(fl(lv, "24"), 1),
                f"{pc(fl(lv, '12', 'short'), 0)} / {pc(fl(lv, '12', 'long'), 0)}", f"{smin(lv)} days"] for lv in ("0.033", "0.021", "0.013")])
f2_pol = table(["Funding income level (a year)", "P(suspended at least once in 12 months)", "Mean days out of the market", "Mean round-trip cost paid", "Always-on income (12 months)", "Policy result minus always-on (mean; 5th to 95th pct)"],
               [[f"{100 * float(lv):g}%", pc(F["policy"][lv]["p_suspend_12m"], 0), f"{F['policy'][lv]['mean_days_off']:.0f}", f"{F['policy'][lv]['mean_cost_pct']:.2f}%", f"{F['policy'][lv]['always_on_mean_pct']:+.2f}%",
                 f"{F['policy'][lv]['diff_mean_pct']:+.2f} pts ({F['policy'][lv]['diff_q05_pct']:+.2f} to {F['policy'][lv]['diff_q95_pct']:+.2f})"] for lv in ("0.033", "0.021", "0.013", "0.0", "-0.02")])
cal_txt = (f"{CAL['n_decisions']} council decisions over {CAL['n_bars']} bars (both councils), {CAL['eligible_contract_bars']} held contract-bars, {CAL['braked_contract_bars']} braked; "
           f"95% upper bound on the brake rate per held contract-bar {100 * CAL['brake_rate_upper95']:.2f}%")

README = f"""# Axis 12: how long must the two live candidates run?

Question: the live derivatives league now runs two candidates, the frozen trend engine at 1x (as "Trend Council 1x", `council-perp:trend-1x`, and as its
engine-only shadow `benchmark-perp:trend-engine-1x`) and always-on BTC+ETH carry (`benchmark-perp:carry`), all opened 2026-11-28 with EUR 1,000.
How long before their live result tells us anything, and what do we conclude at each checkpoint? No new strategy, no parameter fitting: this axis
only resamples the daily returns that axes 3, 10 and 11 already produced, and writes the evaluation rules down before any live result exists.
The binding document is `PREREGISTRATION.md`; `evaluate.py` applies it to the journal.

## Plain conclusions

1. **The trend engine cannot be validated by its live record within 24 months, whatever happens.** Its daily volatility is {tp['sd_daily_pct']:.1f}% ({tp['ann_sd_pct']:.0f}% a year) against a historical
   mean of {tp['mean_daily_pct']:.2f}% a day, a t-statistic of {tp['t_mean']:.1f} over eight years. Even if the pooled 2017-2025 edge is real, a live run is positive only
   {pc(pm['1']['scen']['pooled_history']['p_positive'],0)} (1 month), {pc(pm['6']['scen']['pooled_history']['p_positive'],0)} (6 months), {pc(pm['12']['scen']['pooled_history']['p_positive'],0)} (12 months) and {pc(pm['24']['scen']['pooled_history']['p_positive'],0)} (24 months) of the time, and clears the 5% significance bar only
   {pc(pm['6']['scen']['pooled_history']['p_gt_null_q95'],0)} to {pc(pm['24']['scen']['pooled_history']['p_gt_null_q95'],0)} of the time (the false-positive rate is 5% by construction). To have 80% power at 24 months the true edge would need to be about
   {pm['24']['mde80_annual_log_edge_pct']:.0f}% a year; the historical edge is {P['trend_hist_ann_log_pct']['pooled']:.0f}% a year pooled and {P['trend_hist_ann_log_pct']['modern']:.0f}% on 2020-2025.
   A good live year is therefore not evidence of an edge, and a bad one is weak evidence against it.
2. **What the live trend record can tell us is risk, not edge.** Drawdown and volatility are measurable within weeks. The engine's historical max drawdown at 1x is
   {tp['max_dd_pct']:.0f}% (-63% intraday in axis 10) and, resampled, a -40% drawdown has a {al('history_real','12','K2_dd40_any_date')} (history real) to {al('zero_edge','12','K2_dd40_any_date')} (zero edge) chance within 12 months and a {al('history_real','24','K2_dd40_any_date')} to {al('zero_edge','24','K2_dd40_any_date')} chance within 24 months;
   -50% has {al('history_real','12','K1_dd50_any_date')} to {al('zero_edge','12','K1_dd50_any_date')} within 12 months and {al('history_real','24','K1_dd50_any_date')} to {al('zero_edge','24','K1_dd50_any_date')} within 24 months. A drawdown of that size is therefore not rare enough to retire a portfolio automatically:
   **K1 (-50%) and K2 (-40%) now open a REVIEW, an owner decision, and retire nothing by themselves**; only the existing -60% policy halt stays automatic. All the engine looks together (K2 at any date, D1 at C3, C4 and C5) raise an alarm
   in {al('history_real','12','any_review_or_retire_K2_or_D1')} of 12-month runs and {al('history_real','24','any_review_or_retire_K2_or_D1')} of 24-month runs if the historical edge is real (all of these are false alarms), and in {al('zero_edge','12','any_review_or_retire_K2_or_D1')} and {al('zero_edge','24','any_review_or_retire_K2_or_D1')} if there is no edge
   (section 6). Return-based rules start at 6 months.
3. **The only live results that would change a decision** are: a return below the 5th percentile of the "history is real" distribution (-{abs(100*R['trend']['6']['hist_q05']):.0f}% at 6 months,
   {pc(R['trend']['12']['hist_q05'],0,True)} at 12 months; retire), or above the zero-edge 95th percentile ({pc(R['trend']['12']['null_q95'],0,True)} at 12 months; "supported", not "proven"). Both lines are crossed rarely under either hypothesis,
   so the most likely outcome at every checkpoint is "continue, uninformative". The return lines assume the engine's historical volatility ({R['vol_check']['hist_sd_daily']*100:.1f}% a day): from C1 on, rule V1 compares the live volatility with it and rescales the return lines if it differs by more than 25%.
4. **The council-versus-shadow gap is not testable with the current behaviour.** Read from the structured brake fields of the journal (not from the free-text justification), {cal_txt}: the Haiku members and the Opus President have never braked.
   If the brakes add nothing, and modelled per contract, only on held contracts and with persistence, the gap stays within {R['gap']['0.01']['12']['lo']:+.1f} / {R['gap']['0.01']['12']['hi']:+.1f} points of capital over 12 months at a brake rate of 1% of held contract-bars, and widens to
   {R['gap']['0.05']['12']['lo']:+.1f} / {R['gap']['0.05']['12']['hi']:+.1f} points at 5% and {R['gap']['0.2']['12']['lo']:+.0f} / {R['gap']['0.2']['12']['hi']:+.0f} at 20% (these bands are wider than those of the first version, which brakes every contract-bar independently and including flat contracts).
   The expected gap is not zero even then: braking removes exposure, so the gap is minus the brake share times the engine's own return. Rule: no judgement on the LLM layer before it has braked in at least 10 decisions.
5. **Carry is a different kind of test.** Its day-to-day noise is tiny ({cp['sd_daily_pct']:.3f}% a day); over months almost all of its variance is the funding regime (autocorrelation {cp['acf_r'][0]:.2f}, its 30- to 182-day variance is 12 to 40 times what independent days would give).
   So the question is not "is it distinguishable from zero", which a funding regime of 2% or more answers within 6 to 12 months, but "what is the funding regime". If funding stays at the
   2022-25 average (3.3% a year) the carry is positive after 3 months in {pc(kh['3']['scen']['recent_2022_2025']['p_positive'],0)} of paths and clears the noise bar in {pc(kh['3']['scen']['recent_2022_2025']['p_gt_null_q95'],0)}; at the 2024-26 control level (2.1%) it takes
   6 to 12 months ({pc(kh['6']['scen']['regime_2.1pct']['p_positive'],0)} positive at 6 months, {pc(kh['12']['scen']['regime_2.1pct']['p_positive'],0)} at 12 months); at Kraken's own recent 1.3% it needs 12 to 24 months ({pc(kh['12']['scen']['regime_1.3pct']['p_positive'],0)} and {pc(kh['24']['scen']['regime_1.3pct']['p_positive'],0)} positive). If funding is
   zero, the carry loses its costs and stays near {pc(kh['12']['scen']['regime_0pct']['cum_q50'],1,True)} a year. Its live monitor is the trailing funding income, not its return. Simulated on the funding income itself, a book that earns 2.1% a year sees its trailing-30-day income negative for 30 days
   in a row at some point of a year in {pc(fm['0.021']['12']['p_streak_ge']['30'],0)} of paths, and for {FS} days in {pc(fl('0.021','12'),0)} (the chosen suspend threshold, set so that this is at most 10%); at 3.3% it is {pc(fl('0.033','12'),1)}, but **at Kraken's own 1.3% it is {pc(fl('0.013','12'),0)}**: at that level
   the monitor cannot tell the carry from a book earning nothing (a suspension would need {smin('0.013')} days to be a 10% event).
6. **Warning on the live carry:** after the first day its funding income is slightly negative (-0.013 EUR, an annualised -0.5%), the current Kraken funding being about zero in a falling market, and the
   equity is EUR 997.1 (-0.3%, the entry costs). One day means nothing, but this is the regime the monitor is built for.
7. **Every threshold is the value at a mean block length of 160 days, with its range over 40 and 320 days** (section 2): the ranges are wide in the tails (for example the 24-month SUPPORTED bar), and the thresholds carry no more precision than that range.

## Informative horizons at a glance

| | Trend 1x / Trend Council | Council vs shadow | Carry |
|---|---|---|---|
| Plumbing and risk visible | 1 month (C1) | 1 month | 1 month |
| First meaningful return-based rule | 6 months (C3) | Not before 10 braked decisions, then 12 months | 3 months (funding regime), 12 months (return vs cash) |
| Edge statistically confirmable | Not within 24 months unless the live edge is several times the historical one | Only if brakes fire often (5%+ of contract-bars) and matter by several points | Yes in 6 to 24 months, if funding stays above about 2% a year |
| Most likely verdict at 12 months | continue, uninformative | no evidence | earning or not, depending on funding |

## 1. Historical series and their statistics

Sources (read only): trend engine at 1x, daily equity, axis 11 (2017-09-16 to 2019-12-31, Binance spot data, preregistered) and axis 10 (2020-02-01 to 2025-10-31, Binance perpetuals).
They are concatenated ({tp['n']} days; January 2020 is missing from the axis 10 series, one seam). Carry: axis 10's recomputation of axis 3's always-on BTC+ETH simulator
(2020-01-01 to 2025-10-31, {cp['n']} days, base cost model, Binance funding). The carry series ends at 2025-10-31: the 2026 control months are known only through axis 3's summary
(+2.1% a year over the 2024-2026 control, +1.3% a year on Kraken's own funding over the last 12 months), which is used as scenarios, not as a series.

{stat_tab}

Reading: the trend returns are fat tailed (excess kurtosis {tp['ex_kurt']:.0f}, skew {tp['skew']:.1f}: a few big winning days), almost uncorrelated day to day (ACF(1) {tp['acf_r'][0]:+.2f}) but with strong volatility clustering
(ACF(1) of absolute returns {tp['acf_abs'][0]:+.2f}; Ljung-Box Q(10) of squares {tp['ljung_box_Q10_r2']:.0f}, against a 5% critical value of 18.3). The mean differs by regime: {t1['ann_mean_pct']:.0f}% a year on 2017-2019 against {t2['ann_mean_pct']:.0f}% on 2020-2025.
Carry is the opposite: tiny and negatively skewed noise, with strongly autocorrelated returns (ACF(1) {cp['acf_r'][0]:+.2f}, still {cp['acf_r'][5]:+.2f} at lag 20) because the funding regime persists.

Calendar years:

{yr_tab}

Regime dependence, from the 30 days before each day:

{reg_tab}

The trend engine earns after calm periods (+{rg['prev30_vol_low']['mean_daily_bp']:.0f} bp a day when the previous month was in the calmest third) and nothing after turbulent ones; consecutive
30-day blocks are negatively correlated ({rg['corr_consecutive_30d_blocks']:+.2f}: winning months tend to be followed by giving back). {pc(rg['share_30d_blocks_negative'],0)} of 30-day blocks are negative. Carry earns more in high-volatility (high-funding) regimes;
only {pc(rc['share_30d_blocks_negative'],0)} of its 30-day blocks are negative, and its trailing 30-day return was negative on {pc(tr['share_r30_neg'],0)} of days, never for more than {S['carry_roll30']['longest_negative_run_days']} days in a row.

## 2. Bootstrap and block length

Forward paths are drawn with the Politis-Romano stationary bootstrap (random block lengths, geometric, circular) from the daily returns, {P['N']:,} paths of 730 days, fixed seed.
The block length is chosen by a check, not by a rule of thumb: the variance of overlapping h-day returns in the data against the same quantity in the bootstrap, for h = 7, 30, 91 and 182 days
(ratio bootstrap / data, 1.00 is a perfect match):

{vr_tab}

With short blocks the trend bootstrap overstates long-horizon variance (the engine's months mean-revert) and the carry bootstrap understates it by up to a factor of 50 (its returns are regime driven).
Every threshold of the pre-registration is the value at **160 days** (trend: ratios within 5% of 1 at every h, also about the length of a regime in the sample; carry: the check would prefer longer blocks, 320 or more, but one value is used everywhere,
and the carry's 6-month variance is still about a third under the data at 160, so its numbers are optimistic about stability). Each threshold is stated with its range over **L = 40, 160 and 320**; the pre-registration quotes "value [low, high]" and uses the L=160 value. No precision beyond that range is claimed.
Trend lines (pooled-history paths for the RETIRE and CAUTION lines, zero-edge paths for the SUPPORTED and STRONG bars):

{sens_tab}

Carry (no-carry noise bar and regime medians):

{sens_carry}

The council-versus-shadow bands and the drawdown and alarm probabilities are also computed at the three lengths (sections 4 and 6; ranges in `results/rules.json`).

## 3. Power analysis: trend engine at 1x (same for the council, whose brakes have never fired)

Two readings of "the historical edge is real": the pooled 2017-2025 sample (mean {P['trend_hist_ann_log_pct']['pooled']:.1f}% a year in log terms, dominated by 2017-2019, which includes the 2018 bear market) and the 2020-2025 sample alone
({P['trend_hist_ann_log_pct']['modern']:.1f}%, i.e. no edge). The zero-edge null is the same resampled returns with their mean log return removed (same volatility, tails and clustering).
"Distinguishable from zero" means the live return is above the 95th percentile of that null at the same horizon (one-sided 5%); this is exact for these paths, and is not the naive t-test, which would
reject far less than 5% here because of the engine's negative long-horizon dependence.

{trend_power}

False positives if the true edge is zero:

{trend_fp}

Failure side (the lines the pre-registration uses to retire or to warn):

{trend_fail}

Drawdowns (daily closes, from the opening capital):

{dd_tab}

## 4. Power analysis: council versus engine-only shadow

If the brakes add nothing, the council's daily return is the engine's, scaled by (1 - f) where f is the share of the held exposure that is braked that day, independent of the market. The model follows `arena/perp/trend_council.py`:
- the brakes are per **contract** (6) and per 4-hour **bar** (6 a day); a brake is a coefficient of 0.5 or 0 (here equally likely) on a contract and is in force until `Brake.until_ts`, which is at most the next bar close (`validity_h` is 1 to 4 hours): it never outlives its bar, and we take the whole bar, the largest effect, so the bands are conservative;
- a brake only matters on a contract that is **held** (an engine target or an account exposure): a held/flat chain calibrated on the engine's own targets (stationary share {100 * CAL['engine_hold_share']:.0f}%, probability of staying held {100 * CAL['engine_stay_on']:.1f}% per bar; {CAL['engine_bars_used']} bars, so a rough calibration);
- the brake rate p is **per held contract-bar**, calibrated from the **structured** journal fields (`trend.coefficients` as `brakes_payload` writes them and `brakes_from_payload` reads them, `trend.targets_bp`, `trend.exposure_bp`), never from the free-text justification: {cal_txt};
- the President's decisions can persist: P(braked in a bar | braked in the previous bar) = p + kappa (1 - p), with the persistence kappa = 0, 0.5 and 0.9 (no data: nothing has ever been braked), and the band used is the union over the three.

The rows below show how wide the gap could be if the LLM layer starts to brake (rows at 1%, 5%, 20% and 50% of held contract-bars; the 1% row replaces the 0.5% row of the first version, since the data bound the rate only below {100 * CAL['brake_rate_upper95']:.1f}%).

{gap_tab}

The gap is not centred on zero when the engine has a trend: it has the sign opposite to the engine's result, since braking removes a share of it.
Under the "LLMs add nothing" null (axis 9) the brakes are noise, and the table says what noise looks like. The checkpoints use the row at or above the observed brake rate per held contract-bar.

## 5. Power analysis: carry

The no-carry null is the carry's own day-to-day noise (returns minus their centred 61-day mean, short blocks) plus the entry cost ({pc(K['entry_cost_pct']/100,2,True)}), i.e. a hedged book that earns no funding. The scenarios resample the carry's
regime with long blocks, shifted to a chosen annual funding level. The 2022-2025 sample (mean {K['ann_log_pct']['recent']:.1f}% a year) is used as the "recent regime"; the full 2020-2025 sample ({K['ann_log_pct']['history']:.1f}%) was boosted by the
2020-21 boom (+10.8%, +18.7%) which axis 3 shows is not the current regime.

{carry_power}

Carry drawdown (daily closes), 12 months:

{carry_dd}

Historical trailing returns: the worst 30-day return was {tr['r30_min_pct']:.2f}% and the worst 90-day return {tr['r90_min_pct']:.2f}%; the 30-day return was negative on {pc(tr['share_r30_neg'],0)} of days (longest unbroken
stretch {S['carry_roll30']['longest_negative_run_days']} days) and the 90-day on {pc(tr['share_r90_neg'],0)} (longest {S['carry_roll90']['longest_negative_run_days']} days). A round trip costs about 0.55% of equity (axis 3).

### Carry: the suspend rule (F2) on the funding income itself

Simulated from the **funding income** series (BTC and ETH Binance funding, each a short perp leg of 25% of equity, 2020-2025; `carry_funding.py`), not from the carry's total return, which also holds costs and valuation noise.
The post-boom 2022-2025 part (mean {F['base_mean_annual_pct']:.1f}% a year) is resampled with 160-day blocks and shifted to a chosen yearly level. In the history the trailing-30-day income was negative on {pc(F['hist_share_trailing30_negative'],1)} of days and never for more than {F['hist_longest_negative_trailing30_run_days']} days in a row
(the first version quoted 44 days from the total-return series).

{f2_tab}

The rule: **suspend when the trailing-30-day funding income has been negative for {FS} days in a row, or when the 90-day funding income is at or below -{fc['X_pct']:g}% of equity.** {FS} days is the smallest multiple of 5 for which the false-suspend rate over 12 months at 2.1% a year is at most 10% (the exact minimum is {fc['S_min']}),
and -{fc['X_pct']:g}% is the smallest 90-day limit whose own false-suspend rate at 2.1% is at most 5% (the first version's -0.5% alone would have suspended {pc(fm['0.021']['12']['p_90d_le']['0.5'],0)} of 2.1% years: the worst 2022 stretch, shifted down to 2.1%, reaches it).
The false-suspend rate at 1.3% a year is high whatever one does ({pc(fl('0.013','12'),0)} over 12 months): at Kraken's own level of funding the book is not distinguishable from zero on 30-day windows, and the owner should read an F2 alert there as "funding is about nothing", not as a regime change.

What a suspension costs (12 months, 20,000 paths; a suspension pays half a round trip, 0.275%, on the way out and half on the way back, which F3 allows after 30 days of positive trailing-30-day income; the income missed while out of the market is counted):

{f2_pol}

At 2.1% a year the rule costs {abs(F['policy']['0.021']['diff_mean_pct']):.2f} points a year on average (false suspensions: {pc(F['policy']['0.021']['p_suspend_12m'],0)} of years), at 3.3% nothing; if funding is gone (0%) it does not pay for itself ({F['policy']['0.0']['diff_mean_pct']:+.2f} points: the round trip costs more than the cost it avoids) and
only if funding turns negative (-2% a year) does it help ({F['policy']['-0.02']['diff_mean_pct']:+.2f} points). F2 is insurance against a sustained negative funding, not a way to add return.

## 6. Overall alarm rate of the engine rules, all looks combined

K2 (drawdown <= -40%) and K1 (<= -50%) can fire at any date, D1 at C3, C4 and C5; each is a separate look at the same path, so the overall rate is not the sum. Simulated on the same paths (20,000, 730 days, L=160), window of 12 months (C3, C4) and of 24 months (C3, C4, C5).
Under "history real" every alarm is a false alarm; under "zero edge" it is what the rule is for (a hit):

{alarm_tab}

K1 and K2 now only open a review (owner decision), so their false-alarm rate costs the owner's attention, not the portfolio. D1 (retire) is the only automatic-looking alarm, and it still needs the owner's approval (section 6 of the pre-registration).

## 7. Forward plan (summary; the rules are in PREREGISTRATION.md)

{chk_tab}

Numeric lines used at each checkpoint (L=160 value, then [range over L = 40 to 320]):

{thr}

## 8. Limits of this analysis

- The trend history is on Binance data (5 contracts, axis 10/11 simulator), the live engine trades 6 Kraken contracts with the pessimistic fill model and Kraken funding. The live engine can differ by a few points a year.
- The carry history ends in October 2025 and has no 2026 series; the 2026 regime enters only as scenarios. The live carry also carries valuation noise (spot leg priced at the Kraken index converted at EUR/USD) that
  the historical simulator does not have: on the first day the 5-minute changes of its equity had a standard deviation of about 0.018% of capital for a hedged book (the historical daily sd is {cp['sd_daily_pct']:.3f}%). `evaluate.py` prints the live daily volatility next to the historical one.
- The engine volatility check (rule V1) assumes that a different volatility is a different leverage or market regime and scales the log-return lines linearly; the engine's returns are not a scaled copy of each other, so this is an approximation, stated in advance.
- The bootstrap only knows the regimes in the series. 2025-11 to 2026-11 (engine -20.8% on the design part, +69.2% on the control part of research v5) is not in it. The engine is a regime bet (axes 10, 11), and a different
  regime could move every number here; read the power figures as optimistic about how much a live year can say.
- Funding in the journal: `funding.amount_ueur` is what the portfolio pays (positive = debit); `evaluate.py` negates it. Money fields are micro-euros.

## Files

- `PREREGISTRATION.md`: the binding rules (generated by `build_docs.py` from the results below).
- `common.py`, `stats.py` (step 1), `power.py` (trend, block lengths 40 / 160 / 320), `calibrate.py` (brake rate and position persistence from the structured journal fields), `gap_power.py` (council versus shadow), `carry_power.py` (carry), `carry_funding.py` (F2 on the funding income),
  `alarms.py` (all looks combined), `make_rules.py` (thresholds), `build_docs.py` (this file and the pre-registration), `evaluate.py` (applies the rules to the journal), `make_synthetic.py` (synthetic journals that trigger each rule, a test of `evaluate.py`).
- `results/`: `stats.json`, `power.json`, `calibration.json`, `gap_power.json`, `carry_power.json`, `carry_funding.json`, `funding_income_daily.npz`, `alarms.json`, `rules.json`, `synthetic_check.txt` (all small).
- Reproduce, one process at a time: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/{{stats,power,calibrate,gap_power,carry_power,carry_funding,alarms,make_rules,build_docs}}.py` (about 10 minutes), then `make_synthetic.py`.
"""
open(HERE / "README.md", "w").write(README)

PRE = f"""# Axis 12 pre-registration: forward evaluation of Trend Council 1x, the engine-only shadow and the carry benchmark

STATUS: FROZEN

Written 2026-11-29, 1 day after the three portfolios opened (2026-11-28 10:19 UTC, EUR 1,000 each) and before any checkpoint. It must be committed to git
before the first checkpoint (C1, {date(30)}), as the process fix of day 1 requires. Numbers below are generated from `results/rules.json` and `evaluate.py` reads the same file.
The analysis behind them is in `README.md`. Amendments are allowed only as dated additions at the end of this file; no threshold may be changed after a checkpoint has been computed.

## 1. Objects

| Name | Portfolio id | Role |
|---|---|---|
| Council | `council-perp:trend-1x` | Trend engine at 1x, with 3 Haiku members and an Opus President who may only brake (coefficients 1, 0.5 or 0 per contract) |
| Shadow | `benchmark-perp:trend-engine-1x` | The same engine alone, same stop, bar, band and policy numbers. This is the **engine** for every question about the engine's edge |
| Carry | `benchmark-perp:carry` | Always-on BTC + ETH cash-and-carry, EUR 250 per leg per coin, rebalanced only outside 0.8 to 1.25 of target |

Frozen code: the engine (`trend-frozen-2026-11-17`, params hash in the `trend_engine_target` events), the council files and policy. No parameter of the live portfolios is to be changed to improve a
checkpoint. A change is allowed only as the outcome of a decision below (retire, replace by a 0.5x engine, flatten the carry).

## 2. Data and exact statistics

Source: `var-perp/journal/events.jsonl` (hash-chained; run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c "from arena.journal import verify; r=verify('var-perp/journal/events.jsonl'); print(r.ok, r.n_records, r.head_hash)"` first and stop if it is not True). All money fields are micro-euros (divide by 1e6). `ts` is epoch seconds UTC.
For portfolio `X`:

- **Opening time** `t0`: `ts` of its `portfolio_opened` event ({T0}, 2026-11-28 10:19:25 UTC for all three). Capital 1000.
- **Equity** at time `t`: `payload.equity_ueur` / 1e6 of the last `perp_equity` event of `X` with `ts <= t` (one every 5 minutes). For the carry this is the whole book (perp collateral + unrealised + spot leg valuation).
- **Cumulative return** `R(t) = equity(t) / 1000 - 1`. Fees, funding and entry costs are inside it (the carry's entry cost, -0.27%, is inside it and inside the historical series used for the bars).
- **Daily closes**: the last `perp_equity` of each UTC day. **Max drawdown** = the lowest value of `close / running peak - 1` over the daily closes, the peak starting at 1000. Intraday minima are reported but do not trigger rules.
- **Checkpoint value**: `R` at `t0 + days * 86400` with `days` from the table of section 3.
- **Gap** = `(equity_Council - equity_Shadow) / 1000 * 100`, in points of capital, at the same `ts`.
- **Brakes (structured fields only; the free-text justification is never read).** Each Council `agent_decision` carries `payload.trend` with `coefficients` (written by `brakes_payload`, read by `brakes_from_payload` of `arena/perp/trend_council.py`: per contract `c` in {{"0", "0.5", "1"}} and `until_ts`),
  `targets_bp`, `exposure_bp` and `bar_end_ts`. A **decision with a brake** = a decision with at least one coefficient below 1 whose `until_ts` is later than the decision's `ts`; `n_b` = their number, `n` = all Council `agent_decision` events.
  A **contract-bar** = one contract in one 4-hour bar (`bar_end_ts`); it is **held** if its `targets_bp` or `exposure_bp` is non-zero in at least one decision of that bar, and **braked** if a decision of that bar brakes it. The observed brake rate `p_hat` = braked held contract-bars / held contract-bars.
  LLM cost: sum of `cost_uusd` of the Council's `agent_decision` and `council_opinion` events.
- **Volatility of the engine** `sd_live` = sample standard deviation of the portfolio's daily returns (daily closes, the first from the opening capital); `rho = sd_live / sd_hist`, `sd_hist` = {pc(R['vol_check']['hist_sd_daily'],2)} a day (pooled 2017-2025, `results/stats.json`). Rule V1 (section 4.1).
- **Carry funding income** over a window: minus the sum of `payload.amount_ueur` of `funding` events of the carry portfolio (`amount_ueur` is what the portfolio pays; positive is a debit). Annualised 30-day yield
  = 30-day income / mean equity x 365 / 30 (shorter windows are scaled to the age of the portfolio). **Negative-funding streak** = number of consecutive daily evaluations, counted back from the as-of date, for which the
  trailing-30-day funding income is below zero (evaluated only once the portfolio is 30 days old).
- **Perp margin ratio** of the carry = (`collateral_ueur` + `unrealized_ueur`) / `gross_ueur` of the last `perp_equity` event (1.0 at opening).
- **Scheduled rounds** are the 4-hour UTC boundaries (00, 04, ... 20), the cadence of the trend rounds; a round's state is read from the last `perp_equity` event of the carry within the hour before it (no event: the round is not counted).
- **Hedge integrity** (coded in `evaluate.py`): at each scheduled round, for each coin, the **spot leg ratio** = `spot_qty` x `spot_marks` and the **perp leg ratio** = |sum of the portfolio's `perp_fill` quantities| x `marks`, both in euros (divide the dollar value by `fx_bid`), over the target `leg_share` x equity (25% of equity per leg per coin).
  A round is **bad** if one of the four ratios is outside 0.8 to 1.25 or the perp margin ratio is below 0.35.
- **Missed rounds**: a 4-hour bar round is **due** one hour after the bar close (UTC multiples of 14,400 s, from the bar of the opening); it is **missing** if the portfolio has no `trend_engine_target` event with that `bar_end_ts`.

## 3. Checkpoints

{chk_tab}

Kill rules (section 5) and the carry's funding monitor (section 4.3) are evaluated at every session that looks at the portfolios, at least once a week, and on any date.
The sessions before C1 only run the plumbing checks of C0.

## 4. Decision rules

Notation: `R_h` is the cumulative return at checkpoint h; lines are in the table below (they come from the bootstrap of README sections 2 to 5).

{thr}

### 4.1 Engine (Shadow), and the Council as an engine portfolio

At C1 and C2: no return-based decision. At C3 (6 months), C4 (12 months), C5 (24 months), in this order of precedence:

- **D1 RETIRE** if `R_h <` the RETIRE line (5th percentile of the "historical edge is real" distribution). Meaning: if the pooled 2017-2025 edge were real this happens 5% of the time; if the edge were zero {pc(pm['6']['scen']['modern_history']['p_below_ref_q05'],0)} to {pc(pm['24']['scen']['modern_history']['p_below_ref_q05'],0)} of the time. Retire Shadow and Council together
  (`portfolio_retired` with the reason quoting this rule). Nothing is deleted.
- **D2 CAUTION** if `R_h <` the CAUTION line (25th percentile). Action: none on the portfolio; no new engine variant, no capital added; the next checkpoint is read normally.
- **D3 SUPPORTED** if `R_h >` the SUPPORTED bar (zero-edge 95th percentile), STRONG if above the 99th. Action: continue. The wording is "consistent with an edge, 5% false-positive risk", never "proven" before C5.
- **D4 REDUCE** if D2 holds at both C4 and C5. Action: replace the 1x engine by a 0.5x engine (a new pair of portfolios through the same process as the 2x to 1x change, owner approval required).
- Otherwise **CONTINUE**; this is the expected outcome: the band between the CAUTION line and the SUPPORTED bar is where both a real edge and no edge land most of the time.
- **V1 VOLATILITY CHECK** (from C1 on, once the portfolio has at least {R['vol_check']['min_days']} daily returns; applied before D1 to D3, to each portfolio with its own volatility): `rho = sd_live / sd_hist`. If `|rho - 1| > {R['vol_check']['tolerance']}` every return line `T` of the table above (RETIRE, CAUTION, SUPPORTED, STRONG) is replaced by
  `T' = exp(rho x ln(1 + T)) - 1` (the log return scales with the volatility), and every bound `B` of the council-versus-shadow bands of 4.2 by `rho x B` (the gap is a fraction of the engine's return). The carry's lines and the drawdown levels are not rescaled. Whatever `rho`, the D rules then apply to the rescaled lines. The formula is fixed here, before any live volatility is known.
- **Council and Shadow are evaluated separately**: each has its own drawdown, volatility, K5 state and level. D1, D2, D3 and D4 are read on the Shadow (the engine) and on the Council; a D1 on either asks the owner to retire both together. A portfolio that is halted by the policy (K0) or already retired
  is at the level HALTED or RETIRED and no further rule is read for it.

### 4.2 Council versus Shadow (the LLM layer)

At each checkpoint compute the gap, the number `n_b` of decisions with a brake (structured fields, section 2), and `p_hat`, the share of held contract-bars that were braked. Row = the smallest brake-rate row (1%, 5%, 20%, 50% of held contract-bars) at or above `p_hat` (50% if above).
Bands (2.5th and 97.5th percentile of the gap if the brakes add nothing; per-contract brakes with persistence, only on held contracts; union of the two engine scenarios and of the persistence values; L=160, with the range over L = 40 and 320), in points of capital:

{gap_thr}

- **G0 NO EVIDENCE** if `n_b < {R['brake_row_min_decisions_with_brake']}`: the Council is the engine; nothing is concluded about the LLMs at any horizon.
- If `n_b >= {R['brake_row_min_decisions_with_brake']}`: **G1 BRAKES HURT** if the gap is below the band (remove the LLM layer; keep the engine); **G2 BRAKES HELP** if above the band; **G3 ADDS NOTHING** if inside. The bands are multiplied by `rho` when V1 rescales.
- If the Council or the Shadow is at the level PLUMBING, HALTED or RETIRED, the gap is not read.
- At C5, G0 or G3 means: retire the LLM layer and its cost, keep the engine-only portfolio. This follows the axis 8 and 9 results (no edge from LLMs on post-cutoff data); at C4 the same outcomes are only recorded.

### 4.3 Carry

Daily monitor (any session; rule names F1 to F3 are not checkpoint names):
- **F1 ALERT** when the trailing-30-day funding income is negative. Record the start date.
- **F2 SUSPEND** (owner approval; flatten both legs, hold cash, `portfolio_retired` with this reason; a suspension and a resumption cost together about 0.55% of equity, 0.275% each way) when the negative streak of the trailing-30-day **funding income** reaches **{R['carry_rules']['streak_days_suspend']} days**,
  or when the 90-day funding income is at or below **{R['carry_rules']['funding90_suspend_pct_equity']}% of equity**. Both are read on the funding income (`funding` events), not on the portfolio's return. Calibration (README section 5, `carry_funding.py`): over 12 months a book that earns 2.1% a year has a false-suspend probability of {pc(fl('0.021','12'),1)} with this rule ({pc(fl('0.033','12'),1)} at 3.3% a year,
  {pc(fl('0.013','12'),0)} at 1.3%, Kraken's own level: at that level a F2 alert means that the funding is about nothing, and the threshold would need {smin('0.013')} days to be a 10% event); range over L = 40 / 320 at 2.1%: {pc(fl('0.021','12','short'),0)} / {pc(fl('0.021','12','long'),0)}. The longest historical negative run of the trailing-30-day income was {R['carry_rules']['historical_longest_negative_30d_run_days']} days.
  A false suspension costs the round trip plus the income missed while out ({F['policy']['0.021']['diff_mean_pct']:+.2f} points a year on average at 2.1%); if funding is gone (0%) the rule does not pay for itself ({F['policy']['0.0']['diff_mean_pct']:+.2f} points), it pays only when funding turns negative ({F['policy']['-0.02']['diff_mean_pct']:+.2f} points at -2% a year).
- **F3 RESUME** (new carry portfolio, owner approval) after the trailing-30-day funding income has been positive for 30 consecutive days.
- `evaluate.py` codes F1 and F2; they set the level of the carry (CAUTION for F1, RETIRE for F2, which still needs the owner's approval).

Checkpoints (C2 to C5, evaluated at C4 and C5 for the return rules): compare `R_h` with the no-carry noise bar (95th percentile) and with the cash hurdle (2% a year, an assumption: replace it by the actual euro money-market yield if the owner provides one, and say so):
- **E1 EARNING** if above the noise bar, **NOT DISTINGUISHABLE** otherwise; **beats cash** if above the hurdle.
- **E2 RETIRE** at C4 or C5 if `R_h <= 0` (a cash substitute that lost money over a year; the reason, funding regime or implementation noise, is stated from the funding sign).
- **E3 KEEP** otherwise. If at C4 it is EARNING but below cash, keep as a benchmark and label it so on the site.

Regime reference at each checkpoint (median of the bootstrap, by funding regime):

{carry_med}

## 5. Kill rules (any date)

K1 and K2 are **not automatic retirements**: a drawdown of -40% or -50% is reached by a portfolio whose historical edge is real in {al('history_real','12','K2_dd40_any_date')} / {al('history_real','12','K1_dd50_any_date')} of 12-month runs ({al('history_real','24','K2_dd40_any_date')} / {al('history_real','24','K1_dd50_any_date')} of 24-month runs), so they open a **REVIEW** (an owner decision: continue, replace by a 0.5x engine, or retire).
Only the existing policy halt at -60% (K0) stays automatic. Each of Shadow and Council is read on its own drawdown. Probabilities (drawdown on daily closes, L=160, range over L = 40 and 320 in `results/rules.json`):

| Rule | Condition (daily closes) | Action | Within 12 months: history real / zero edge | Within 24 months: history real / zero edge |
|---|---|---|---|---|
| K1 | Shadow or Council max drawdown <= -50% | **REVIEW** (owner decision); no automatic retirement | {al('history_real','12','K1_dd50_any_date')} / {al('zero_edge','12','K1_dd50_any_date')} | {al('history_real','24','K1_dd50_any_date')} / {al('zero_edge','24','K1_dd50_any_date')} |
| K2 | Shadow or Council max drawdown <= -40% | **REVIEW** (owner decision) | {al('history_real','12','K2_dd40_any_date')} / {al('zero_edge','12','K2_dd40_any_date')} | {al('history_real','24','K2_dd40_any_date')} / {al('zero_edge','24','K2_dd40_any_date')} |
| K0 | Existing policy: drawdown -60% from peak flattens and halts (`drawdown_halt_bp = 6000`) | Automatic (the policy flattens and halts); level HALTED. A drawdown <= -60% without a `portfolio_halted` event is a K5 failure | {al('history_real','12','K0_dd60_any_date')} / {al('zero_edge','12','K0_dd60_any_date')} | {al('history_real','24','K0_dd60_any_date')} / {al('zero_edge','24','K0_dd60_any_date')} |
| K3 | Carry max drawdown <= -3% | REVIEW: investigate the hedge (basis, spot valuation, EUR/USD, a leg out of band); flatten if not explained | historical max -1.0%; resampled 0.1th percentile at 12 months: {kd['recent_2022_2025']['12']['q001_pct']:.1f}% to {kd['regime_0pct']['12']['q001_pct']:.1f}% | |
| K4 | At **two consecutive scheduled rounds** (section 2): carry perp margin ratio < {R['carry_rules']['margin_ratio_alert']}, or a leg outside 0.8 to 1.25 of its target | REVIEW: rebalance now (a +50% move in a coin on the short perp leg is the one way this book loses real money). One bad round only is a WATCH line in the report | not in the historical simulator | |
| K5 | Any of: the portfolio is halted by the policy (`portfolio_halted`); a `funding_missing` event of the portfolio (any one, as written: it biases the funding income); two consecutive 4-hour rounds missing (trend portfolios, section 2); journal chain failure (read by the session) | Level PLUMBING: stop; fix the plumbing before reading any statistic (the statistics are printed, not read) | n/a | |

All looks together (K2 at any date, D1 at C3, C4 and C5; README section 6):

{alarm_tab}

Level order used by `evaluate.py` for each portfolio, highest wins: CONTINUE, CAUTION (D2, F1), REVIEW (K1, K2, K3, K4), REDUCE (D4), RETIRE (D1, F2, E2; each still needs the owner's approval), PLUMBING (K5), HALTED (policy halt), RETIRED (a `portfolio_retired` event exists: nothing further to decide).

## 6. Procedure for a session applying this file

1. `git log` shows this file committed before C1. If not, say so in the report: the checkpoint is then exploratory.
2. Verify the journal chain (command in section 2). Stop on failure.
3. Run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/evaluate.py --asof <checkpoint date>T10:19:25Z` (use `--json` to store it). Without `--asof` it evaluates as of the last event.
4. Write the result in `docs/lead/LOG.md` as a dated entry: statistic, line crossed, rule fired, action, for the Shadow, the Council and the Carry separately. Do not reinterpret a rule after seeing the number. If a rule requires owner approval (REVIEW, REDUCE, RETIRE, SUSPEND), ask.
5. Report the plumbing figures (decisions, brakes, fills, LLM cost) even when nothing triggers.
6. Never choose a checkpoint date because the result looks good; the dates are those of section 3.

## 7. Declared limits

- D1 to D4 have almost no power to separate "real edge" from "no edge" (README section 3); they bound the downside and avoid over-reading luck. A session may not call the trend engine "validated" on live data before C5, and not even then unless D3 STRONG holds.
- The historical trend series is from Binance and ends 2025-10-31; the live market (2025-11 to 2026-11) already contained both a -20.8% stretch and a +69.2% one for this engine (research v5). The live regime may differ.
- If the engine moves to a regime in which it simply keeps winning (a long bear market), a SUPPORTED reading at 6 to 12 months is the regime, not the engine's skill: the engine's yearly results swing from +55% (2023) to -30% (2022) and -28% (2025, axis 10), so a good first year says little about the next.
- Thresholds were computed once, on 2026-11-29, from the series named in `README.md`; no live data entered them. Each is the value at a mean block length of 160 days; the pre-registration quotes the range over 40 and 320 days and claims no precision beyond it.
- The brake calibration is {cal_txt}; the null for the council-versus-shadow gap is a model (per-contract brakes, persistence kappa and the held/flat chain are assumed, not measured). The band is the widest of the three persistence values.
- The volatility check V1 (section 4.1) assumes the engine's log return scales with its volatility; it is an approximation, fixed in advance.
- K5 as written stops the reading of a portfolio at the first `funding_missing` event, however small; the session reports it and the owner may amend the rule by a dated addition, not retroactively.
- The 4-hour scheduled rounds of K4 and the one-hour grace of the missed-round rule are conventions of this file, not facts of the journal.
"""
open(HERE / "PREREGISTRATION.md", "w").write(PRE)
print(len(README), len(PRE))
