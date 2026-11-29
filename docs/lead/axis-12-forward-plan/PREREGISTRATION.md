# Axis 12 pre-registration: forward evaluation of Trend Council 1x, the engine-only shadow and the carry benchmark

STATUS: FROZEN

Written 2026-11-29, 1 day after the three portfolios opened (2026-11-28 10:19 UTC, EUR 1,000 each) and before any checkpoint. It must be committed to git
before the first checkpoint (C1, 2026-12-28), as the process fix of day 1 requires. Numbers below are generated from `results/rules.json` and `evaluate.py` reads the same file.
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

- **Opening time** `t0`: `ts` of its `portfolio_opened` event (1795861165, 2026-11-28 10:19:25 UTC for all three). Capital 1000.
- **Equity** at time `t`: `payload.equity_ueur` / 1e6 of the last `perp_equity` event of `X` with `ts <= t` (one every 5 minutes). For the carry this is the whole book (perp collateral + unrealised + spot leg valuation).
- **Cumulative return** `R(t) = equity(t) / 1000 - 1`. Fees, funding and entry costs are inside it (the carry's entry cost, -0.27%, is inside it and inside the historical series used for the bars).
- **Daily closes**: the last `perp_equity` of each UTC day. **Max drawdown** = the lowest value of `close / running peak - 1` over the daily closes, the peak starting at 1000. Intraday minima are reported but do not trigger rules.
- **Checkpoint value**: `R` at `t0 + days * 86400` with `days` from the table of section 3.
- **Gap** = `(equity_Council - equity_Shadow) / 1000 * 100`, in points of capital, at the same `ts`.
- **Brakes (structured fields only; the free-text justification is never read).** Each Council `agent_decision` carries `payload.trend` with `coefficients` (written by `brakes_payload`, read by `brakes_from_payload` of `arena/perp/trend_council.py`: per contract `c` in {"0", "0.5", "1"} and `until_ts`),
  `targets_bp`, `exposure_bp` and `bar_end_ts`. A **decision with a brake** = a decision with at least one coefficient below 1 whose `until_ts` is later than the decision's `ts`; `n_b` = their number, `n` = all Council `agent_decision` events.
  A **contract-bar** = one contract in one 4-hour bar (`bar_end_ts`); it is **held** if its `targets_bp` or `exposure_bp` is non-zero in at least one decision of that bar, and **braked** if a decision of that bar brakes it. The observed brake rate `p_hat` = braked held contract-bars / held contract-bars.
  LLM cost: sum of `cost_uusd` of the Council's `agent_decision` and `council_opinion` events.
- **Volatility of the engine** `sd_live` = sample standard deviation of the portfolio's daily returns (daily closes, the first from the opening capital); `rho = sd_live / sd_hist`, `sd_hist` = 2.15% a day (pooled 2017-2025, `results/stats.json`). Rule V1 (section 4.1).
- **Carry funding income** over a window: minus the sum of `payload.amount_ueur` of `funding` events of the carry portfolio (`amount_ueur` is what the portfolio pays; positive is a debit). Annualised 30-day yield
  = 30-day income / mean equity x 365 / 30 (shorter windows are scaled to the age of the portfolio). **Negative-funding streak** = number of consecutive daily evaluations, counted back from the as-of date, for which the
  trailing-30-day funding income is below zero (evaluated only once the portfolio is 30 days old).
- **Perp margin ratio** of the carry = (`collateral_ueur` + `unrealized_ueur`) / `gross_ueur` of the last `perp_equity` event (1.0 at opening).
- **Scheduled rounds** are the 4-hour UTC boundaries (00, 04, ... 20), the cadence of the trend rounds; a round's state is read from the last `perp_equity` event of the carry within the hour before it (no event: the round is not counted).
- **Hedge integrity** (coded in `evaluate.py`): at each scheduled round, for each coin, the **spot leg ratio** = `spot_qty` x `spot_marks` and the **perp leg ratio** = |sum of the portfolio's `perp_fill` quantities| x `marks`, both in euros (divide the dollar value by `fx_bid`), over the target `leg_share` x equity (25% of equity per leg per coin).
  A round is **bad** if one of the four ratios is outside 0.8 to 1.25 or the perp margin ratio is below 0.35.
- **Missed rounds**: a 4-hour bar round is **due** one hour after the bar close (UTC multiples of 14,400 s, from the bar of the opening); it is **missing** if the portfolio has no `trend_engine_target` event with that `bar_end_ts`.

## 3. Checkpoints

| Checkpoint | As-of date (UTC, 10:19 = opening time) | Days since opening | What it is for |
|---|---|---|---|
| C0 | 2026-12-12 | 14 | Operations check only: journal complete, fills, funding sign, no halt. No statistic is read. |
| C1 | 2026-12-28 | 30 | Risk and plumbing. Kill rules apply; no return-based decision. |
| C2 | 2027-02-27 | 91 | Risk and plumbing. Kill rules apply; no return-based decision. |
| C3 | 2027-05-30 | 183 | First return-based decision (RETIRE / CAUTION lines). Carry: first test against the no-carry noise. |
| C4 | 2027-11-28 | 365 | Main decision point for both candidates. |
| C5 | 2028-11-27 | 730 | Final evaluation of season-1 candidates. |

Kill rules (section 5) and the carry's funding monitor (section 4.3) are evaluated at every session that looks at the portfolios, at least once a week, and on any date.
The sessions before C1 only run the plumbing checks of C0.

## 4. Decision rules

Notation: `R_h` is the cumulative return at checkpoint h; lines are in the table below (they come from the bootstrap of README sections 2 to 5).

| Checkpoint | RETIRE line (5th pct, edge real) | CAUTION line (25th pct) | SUPPORTED bar (zero-edge 95th pct) | STRONG bar (99th pct) | Carry: no-carry noise 95th pct | Carry: cash hurdle (2%/yr) |
|---|---|---|---|---|---|---|
| C1 1 month | -15.0% [-15.2, -14.9] | -6.3% [-6.3, -6.2] | +21.7% [+21.7, +22.3] | +32.0% [+31.8, +33.5] | +0.10% [+0.09, +0.14] | +0.16% |
| C2 3 months | -24.3% [-24.3, -24.0] | -7.8% [-8.9, -6.9] | +28.3% [+27.7, +34.3] | +43.6% [+43.5, +54.1] | +0.12% [+0.08, +0.28] | +0.49% |
| C3 6 months | -28.8% [-31.0, -27.6] | -9.3% [-11.2, -8.3] | +41.9% [+40.8, +51.2] | +62.3% [+57.6, +80.9] | +0.21% [+0.14, +0.49] | +1.00% |
| C4 12 months | -36.7% [-38.9, -36.0] | -11.1% [-12.9, -10.8] | +62.3% [+55.8, +77.8] | +94.3% [+82.2, +129.4] | +0.31% [+0.17, +0.71] | +2.00% |
| C5 24 months | -43.8% [-47.3, -40.6] | -11.2% [-13.5, -10.7] | +98.5% [+93.9, +124.7] | +152.2% [+137.6, +221.9] | +0.45% [+0.25, +1.03] | +4.04% |

### 4.1 Engine (Shadow), and the Council as an engine portfolio

At C1 and C2: no return-based decision. At C3 (6 months), C4 (12 months), C5 (24 months), in this order of precedence:

- **D1 RETIRE** if `R_h <` the RETIRE line (5th percentile of the "historical edge is real" distribution). Meaning: if the pooled 2017-2025 edge were real this happens 5% of the time; if the edge were zero 7% to 11% of the time. Retire Shadow and Council together
  (`portfolio_retired` with the reason quoting this rule). Nothing is deleted.
- **D2 CAUTION** if `R_h <` the CAUTION line (25th percentile). Action: none on the portfolio; no new engine variant, no capital added; the next checkpoint is read normally.
- **D3 SUPPORTED** if `R_h >` the SUPPORTED bar (zero-edge 95th percentile), STRONG if above the 99th. Action: continue. The wording is "consistent with an edge, 5% false-positive risk", never "proven" before C5.
- **D4 REDUCE** if D2 holds at both C4 and C5. Action: replace the 1x engine by a 0.5x engine (a new pair of portfolios through the same process as the 2x to 1x change, owner approval required).
- Otherwise **CONTINUE**; this is the expected outcome: the band between the CAUTION line and the SUPPORTED bar is where both a real edge and no edge land most of the time.
- **V1 VOLATILITY CHECK** (from C1 on, once the portfolio has at least 30 daily returns; applied before D1 to D3, to each portfolio with its own volatility): `rho = sd_live / sd_hist`. If `|rho - 1| > 0.25` every return line `T` of the table above (RETIRE, CAUTION, SUPPORTED, STRONG) is replaced by
  `T' = exp(rho x ln(1 + T)) - 1` (the log return scales with the volatility), and every bound `B` of the council-versus-shadow bands of 4.2 by `rho x B` (the gap is a fraction of the engine's return). The carry's lines and the drawdown levels are not rescaled. Whatever `rho`, the D rules then apply to the rescaled lines. The formula is fixed here, before any live volatility is known.
- **Council and Shadow are evaluated separately**: each has its own drawdown, volatility, K5 state and level. D1, D2, D3 and D4 are read on the Shadow (the engine) and on the Council; a D1 on either asks the owner to retire both together. A portfolio that is halted by the policy (K0) or already retired
  is at the level HALTED or RETIRED and no further rule is read for it.

### 4.2 Council versus Shadow (the LLM layer)

At each checkpoint compute the gap, the number `n_b` of decisions with a brake (structured fields, section 2), and `p_hat`, the share of held contract-bars that were braked. Row = the smallest brake-rate row (1%, 5%, 20%, 50% of held contract-bars) at or above `p_hat` (50% if above).
Bands (2.5th and 97.5th percentile of the gap if the brakes add nothing; per-contract brakes with persistence, only on held contracts; union of the two engine scenarios and of the persistence values; L=160, with the range over L = 40 and 320), in points of capital:

| Brake-rate row (per held contract-bar) | 1 month | 3 months | 6 months | 12 months | 24 months |
|---|---|---|---|---|---|
| 1% | [-0.80, +0.68] (range -0.8 to +0.7) | [-1.50, +1.22] (range -1.6 to +1.2) | [-2.20, +1.72] (range -2.3 to +1.7) | [-3.44, +2.55] (range -3.7 to +2.5) | [-5.86, +4.18] (range -6.5 to +4.3) |
| 5% | [-2.05, +1.47] (range -2.2 to +1.5) | [-3.57, +2.50] (range -3.7 to +2.5) | [-5.36, +3.59] (range -5.7 to +3.6) | [-8.08, +5.25] (range -9.0 to +5.4) | [-14.95, +8.52] (range -17.0 to +8.5) |
| 20% | [-5.45, +3.29] (range -5.5 to +3.3) | [-8.67, +5.46] (range -9.2 to +5.5) | [-12.51, +7.51] (range -14.3 to +7.5) | [-20.34, +10.48] (range -24.0 to +10.5) | [-37.57, +15.05] (range -46.7 to +15.1) |
| 50% | [-11.51, +6.82] (range -11.6 to +6.9) | [-16.56, +11.04] (range -19.2 to +11.1) | [-24.19, +14.33] (range -30.0 to +14.3) | [-40.15, +18.34] (range -51.7 to +18.6) | [-78.31, +23.98] (range -100.8 to +24.9) |

- **G0 NO EVIDENCE** if `n_b < 10`: the Council is the engine; nothing is concluded about the LLMs at any horizon.
- If `n_b >= 10`: **G1 BRAKES HURT** if the gap is below the band (remove the LLM layer; keep the engine); **G2 BRAKES HELP** if above the band; **G3 ADDS NOTHING** if inside. The bands are multiplied by `rho` when V1 rescales.
- If the Council or the Shadow is at the level PLUMBING, HALTED or RETIRED, the gap is not read.
- At C5, G0 or G3 means: retire the LLM layer and its cost, keep the engine-only portfolio. This follows the axis 8 and 9 results (no edge from LLMs on post-cutoff data); at C4 the same outcomes are only recorded.

### 4.3 Carry

Daily monitor (any session; rule names F1 to F3 are not checkpoint names):
- **F1 ALERT** when the trailing-30-day funding income is negative. Record the start date.
- **F2 SUSPEND** (owner approval; flatten both legs, hold cash, `portfolio_retired` with this reason; a suspension and a resumption cost together about 0.55% of equity, 0.275% each way) when the negative streak of the trailing-30-day **funding income** reaches **50 days**,
  or when the 90-day funding income is at or below **-1.0% of equity**. Both are read on the funding income (`funding` events), not on the portfolio's return. Calibration (README section 5, `carry_funding.py`): over 12 months a book that earns 2.1% a year has a false-suspend probability of 4.3% with this rule (0.2% at 3.3% a year,
  70% at 1.3%, Kraken's own level: at that level a F2 alert means that the funding is about nothing, and the threshold would need 89 days to be a 10% event); range over L = 40 / 320 at 2.1%: 9% / 2%. The longest historical negative run of the trailing-30-day income was 39 days.
  A false suspension costs the round trip plus the income missed while out (-0.03 points a year on average at 2.1%); if funding is gone (0%) the rule does not pay for itself (-0.19 points), it pays only when funding turns negative (+1.19 points at -2% a year).
- **F3 RESUME** (new carry portfolio, owner approval) after the trailing-30-day funding income has been positive for 30 consecutive days.
- `evaluate.py` codes F1 and F2; they set the level of the carry (CAUTION for F1, RETIRE for F2, which still needs the owner's approval).

Checkpoints (C2 to C5, evaluated at C4 and C5 for the return rules): compare `R_h` with the no-carry noise bar (95th percentile) and with the cash hurdle (2% a year, an assumption: replace it by the actual euro money-market yield if the owner provides one, and say so):
- **E1 EARNING** if above the noise bar, **NOT DISTINGUISHABLE** otherwise; **beats cash** if above the hurdle.
- **E2 RETIRE** at C4 or C5 if `R_h <= 0` (a cash substitute that lost money over a year; the reason, funding regime or implementation noise, is stated from the funding sign).
- **E3 KEEP** otherwise. If at C4 it is EARNING but below cash, keep as a benchmark and label it so on the site.

Regime reference at each checkpoint (median of the bootstrap, by funding regime):

| Checkpoint | Median if funding 3.3%/yr | 2.1%/yr | 1.3%/yr | 0%/yr |
|---|---|---|---|---|
| 1 month | -0.06% [-0.06, -0.05] | -0.16% [-0.16, -0.16] | -0.23% [-0.23, -0.22] | -0.34% [-0.34, -0.33] |
| 3 months | +0.40% [+0.40, +0.43] | +0.09% [+0.09, +0.12] | -0.11% [-0.12, -0.08] | -0.43% [-0.44, -0.40] |
| 6 months | +1.16% [+1.14, +1.23] | +0.52% [+0.51, +0.60] | +0.12% [+0.11, +0.21] | -0.53% [-0.54, -0.44] |
| 12 months | +2.79% [+2.77, +2.92] | +1.54% [+1.51, +1.65] | +0.72% [+0.70, +0.85] | -0.57% [-0.60, -0.47] |
| 24 months | +6.33% [+6.31, +6.42] | +3.76% [+3.72, +3.83] | +2.08% [+2.08, +2.19] | -0.51% [-0.51, -0.47] |

## 5. Kill rules (any date)

K1 and K2 are **not automatic retirements**: a drawdown of -40% or -50% is reached by a portfolio whose historical edge is real in 18% / 7% of 12-month runs (42% / 21% of 24-month runs), so they open a **REVIEW** (an owner decision: continue, replace by a 0.5x engine, or retire).
Only the existing policy halt at -60% (K0) stays automatic. Each of Shadow and Council is read on its own drawdown. Probabilities (drawdown on daily closes, L=160, range over L = 40 and 320 in `results/rules.json`):

| Rule | Condition (daily closes) | Action | Within 12 months: history real / zero edge | Within 24 months: history real / zero edge |
|---|---|---|---|---|
| K1 | Shadow or Council max drawdown <= -50% | **REVIEW** (owner decision); no automatic retirement | 7% / 9% | 21% / 29% |
| K2 | Shadow or Council max drawdown <= -40% | **REVIEW** (owner decision) | 18% / 24% | 42% / 52% |
| K0 | Existing policy: drawdown -60% from peak flattens and halts (`drawdown_halt_bp = 6000`) | Automatic (the policy flattens and halts); level HALTED. A drawdown <= -60% without a `portfolio_halted` event is a K5 failure | 1% / 2% | 6% / 12% |
| K3 | Carry max drawdown <= -3% | REVIEW: investigate the hedge (basis, spot valuation, EUR/USD, a leg out of band); flatten if not explained | historical max -1.0%; resampled 0.1th percentile at 12 months: -0.9% to -3.7% | |
| K4 | At **two consecutive scheduled rounds** (section 2): carry perp margin ratio < 0.35, or a leg outside 0.8 to 1.25 of its target | REVIEW: rebalance now (a +50% move in a coin on the short perp leg is the one way this book loses real money). One bad round only is a WATCH line in the report | not in the historical simulator | |
| K5 | Any of: the portfolio is halted by the policy (`portfolio_halted`); a `funding_missing` event of the portfolio (any one, as written: it biases the funding income); two consecutive 4-hour rounds missing (trend portfolios, section 2); journal chain failure (read by the session) | Level PLUMBING: stop; fix the plumbing before reading any statistic (the statistics are printed, not read) | n/a | |

All looks together (K2 at any date, D1 at C3, C4 and C5; README section 6):

| Look (daily closes, any date unless stated) | history real: 12 months | history real: 24 months | zero edge: 12 months | zero edge: 24 months |
|---|---|---|---|---|
| K2 REVIEW: drawdown <= -40% | 18% | 42% | 24% | 52% |
| K1 REVIEW: drawdown <= -50% (a subset of K2) | 7% | 21% | 9% | 29% |
| K0 policy halt: drawdown <= -60% | 1% | 6% | 2% | 12% |
| D1 RETIRE at C3 (6 months) | 5% | 5% | 7% | 7% |
| D1 RETIRE at C4 (12 months) | 5% | 5% | 9% | 9% |
| D1 RETIRE at C5 (24 months) | not yet | 5% | not yet | 11% |
| D1 at any of C3, C4, C5 | 8% | 11% | 12% | 17% |
| **Any of K2 or D1 (all looks combined)** | 19% | 42% | 25% | 53% |
| Same, range over L = 40 / 160 / 320 | 17% to 21% | 42% to 47% | 24% to 28% | 51% to 59% |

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
- The brake calibration is 106 council decisions over 72 bars (both councils), 354 held contract-bars, 0 braked; 95% upper bound on the brake rate per held contract-bar 0.84%; the null for the council-versus-shadow gap is a model (per-contract brakes, persistence kappa and the held/flat chain are assumed, not measured). The band is the widest of the three persistence values.
- The volatility check V1 (section 4.1) assumes the engine's log return scales with its volatility; it is an approximation, fixed in advance.
- K5 as written stops the reading of a portfolio at the first `funding_missing` event, however small; the session reports it and the owner may amend the rule by a dated addition, not retroactively.
- The 4-hour scheduled rounds of K4 and the one-hour grace of the missed-round rule are conventions of this file, not facts of the journal.
