"""Turns results/*.json into results/rules.json: the numeric thresholds the pre-registration cites and evaluate.py applies.
Every threshold is the value at block length L=160 and carries its range over L = 40 / 160 / 320 (README section 2).
usage: .venv/bin/python docs/lead/axis-12-forward-plan/make_rules.py"""
import json
from common import *

P = json.load(open(RES / "power.json")); K = json.load(open(RES / "carry_power.json")); G = json.load(open(RES / "gap_power.json"))
F = json.load(open(RES / "carry_funding.json")); A = json.load(open(RES / "alarms.json")); S = json.load(open(RES / "stats.json")); CAL = json.load(open(RES / "calibration.json"))
TAGS = ("short", "main", "long")


def rng3(vals): return dict(value=vals["main"], lo=min(vals.values()), hi=max(vals.values()))


rules = dict(version=2, block_length_main=160, block_lengths=[40, 160, 320], checkpoint_days={str(h): horizon_days(h) for h in HORIZONS_M}, trend={}, gap={}, carry={})
for h in HORIZONS_M:
    pw = {t: P["trend"][t]["power"][str(h)] for t in TAGS}
    po = {t: pw[t]["scen"]["pooled_history"] for t in TAGS}; mo = {t: pw[t]["scen"]["modern_history"] for t in TAGS}
    m = pw["main"]
    rules["trend"][str(h)] = dict(null_q95=m["null_cum_q95"], null_q99=m["null_cum_q99"], null_q05=m["null_cum_q05"],
                                  hist_q05=po["main"]["cum_q05"], hist_q25=po["main"]["cum_q25"], hist_q50=po["main"]["cum_q50"], modern_q05=mo["main"]["cum_q05"], modern_q25=mo["main"]["cum_q25"],
                                  power_pooled=po["main"]["p_gt_null_q95"], p_positive_pooled=po["main"]["p_positive"], p_positive_modern=mo["main"]["p_positive"],
                                  range=dict(null_q95=rng3({t: pw[t]["null_cum_q95"] for t in TAGS}), null_q99=rng3({t: pw[t]["null_cum_q99"] for t in TAGS}),
                                             hist_q05=rng3({t: po[t]["cum_q05"] for t in TAGS}), hist_q25=rng3({t: po[t]["cum_q25"] for t in TAGS})))
    hk = {t: (K["horizons"][str(h)] if t == "main" else K["sens"][t]["horizons"][str(h)]) for t in TAGS}
    rules["carry"][str(h)] = dict(null_q95=hk["main"]["null_q95"], null_q99=hk["main"]["null_q99"], null_q05=hk["main"]["null_q05"],
                                  scen_median={k: v["cum_q50"] for k, v in hk["main"]["scen"].items()}, scen_q05={k: v["cum_q05"] for k, v in hk["main"]["scen"].items()},
                                  range=dict(null_q95=rng3({t: hk[t]["null_q95"] for t in TAGS}),
                                             scen_median={s: rng3({t: hk[t]["scen"][s]["cum_q50"] for t in TAGS}) for s in hk["main"]["scen"]}))
# gap bands: at L=160, union over the two engine scenarios and the persistence values kappa; range over the three block lengths
for pr in G["gap"]:
    rules["gap"][pr] = {}
    for h in HORIZONS_M:
        u = {t: dict(lo=min(G["gap"][pr][k][t][s][str(h)]["q025"] for k in G["gap"][pr] for s in G["gap"][pr][k][t]),
                     hi=max(G["gap"][pr][k][t][s][str(h)]["q975"] for k in G["gap"][pr] for s in G["gap"][pr][k][t])) for t in TAGS}
        rules["gap"][pr][str(h)] = dict(lo=u["main"]["lo"], hi=u["main"]["hi"], range_lo=min(v["lo"] for v in u.values()), range_hi=max(v["hi"] for v in u.values()))
dd12 = {t: P["trend"][t]["dd"] for t in TAGS}
rules["dd"] = dict(review40=-0.40, review50=-0.50, halt=-0.60, carry_alert=-0.03,
                   alarms=dict(main=A["by_L"]["main"], short=A["by_L"]["short"], long=A["by_L"]["long"]),
                   p_dd=dict({m: {w: {g: {t: P["trend"][t]["dd"][sn][w]["p_worse_than"][g] for t in TAGS} for g in ("40", "50", "60")} for w in ("12", "24")}
                              for m, sn in (("history_real", "pooled_history"), ("zero_edge", "null"))}))
ch = F["chosen"]
rules["carry_rules"] = dict(streak_days_suspend=ch["S"], funding90_suspend_pct_equity=-ch["X_pct"], historical_longest_negative_30d_run_days=F["hist_longest_negative_trailing30_run_days"],
                            margin_ratio_alert=0.35, hedge_band=[0.8, 1.25], leg_share=0.25, hurdle_annual_cash=0.02, noise_sd_daily_pct=K["noise_sd_daily_pct"], round_trip_cost=0.0055)
rules["vol_check"] = dict(hist_sd_daily=S["trend_pooled"]["sd_daily_pct"] / 100, tolerance=0.25, min_days=30,
                          formula="rho = sd_live / sd_hist; if |rho - 1| > 0.25: every return threshold T (D1 to D3) and every gap band bound B is replaced by exp(rho * ln(1 + T)) - 1 and B * rho")
rules["brake_calibration"] = dict(CAL)
rules["brake_row_min_decisions_with_brake"] = 10
json.dump(rules, open(RES / "rules.json", "w"), indent=1)
print(json.dumps(rules["trend"]["12"], indent=1)); print(json.dumps(rules["gap"]["0.05"]["12"])); print(rules["carry_rules"]); print(rules["vol_check"])
