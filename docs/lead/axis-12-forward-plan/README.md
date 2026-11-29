# Axis 12: how long must the two live candidates run?

Question: the live derivatives league now runs two candidates, the frozen trend engine at 1x (as "Trend Council 1x", `council-perp:trend-1x`, and as its
engine-only shadow `benchmark-perp:trend-engine-1x`) and always-on BTC+ETH carry (`benchmark-perp:carry`), all opened 2026-11-28 with EUR 1,000.
How long before their live result tells us anything, and what do we conclude at each checkpoint? No new strategy, no parameter fitting: this axis
only resamples the daily returns that axes 3, 10 and 11 already produced, and writes the evaluation rules down before any live result exists.
The binding document is `PREREGISTRATION.md`; `evaluate.py` applies it to the journal.

## Plain conclusions

1. **The trend engine cannot be validated by its live record within 24 months, whatever happens.** Its daily volatility is 2.2% (41% a year) against a historical
   mean of 0.05% a day, a t-statistic of 1.2 over eight years. Even if the pooled 2017-2025 edge is real, a live run is positive only
   50% (1 month), 60% (6 months), 63% (12 months) and 66% (24 months) of the time, and clears the 5% significance bar only
   9% to 13% of the time (the false-positive rate is 5% by construction). To have 80% power at 24 months the true edge would need to be about
   54% a year; the historical edge is 9% a year pooled and -1% on 2020-2025.
   A good live year is therefore not evidence of an edge, and a bad one is weak evidence against it.
2. **What the live trend record can tell us is risk, not edge.** Drawdown and volatility are measurable within weeks. The engine's historical max drawdown at 1x is
   -61% (-63% intraday in axis 10) and, resampled, a -40% drawdown has a 18% (history real) to 24% (zero edge) chance within 12 months and a 42% to 52% chance within 24 months;
   -50% has 7% to 9% within 12 months and 21% to 29% within 24 months. A drawdown of that size is therefore not rare enough to retire a portfolio automatically:
   **K1 (-50%) and K2 (-40%) now open a REVIEW, an owner decision, and retire nothing by themselves**; only the existing -60% policy halt stays automatic. All the engine looks together (K2 at any date, D1 at C3, C4 and C5) raise an alarm
   in 19% of 12-month runs and 42% of 24-month runs if the historical edge is real (all of these are false alarms), and in 25% and 53% if there is no edge
   (section 6). Return-based rules start at 6 months.
3. **The only live results that would change a decision** are: a return below the 5th percentile of the "history is real" distribution (-29% at 6 months,
   -37% at 12 months; retire), or above the zero-edge 95th percentile (+62% at 12 months; "supported", not "proven"). Both lines are crossed rarely under either hypothesis,
   so the most likely outcome at every checkpoint is "continue, uninformative". The return lines assume the engine's historical volatility (2.2% a day): from C1 on, rule V1 compares the live volatility with it and rescales the return lines if it differs by more than 25%.
4. **The council-versus-shadow gap is not testable with the current behaviour.** Read from the structured brake fields of the journal (not from the free-text justification), 106 council decisions over 72 bars (both councils), 354 held contract-bars, 0 braked; 95% upper bound on the brake rate per held contract-bar 0.84%: the Haiku members and the Opus President have never braked.
   If the brakes add nothing, and modelled per contract, only on held contracts and with persistence, the gap stays within -3.4 / +2.5 points of capital over 12 months at a brake rate of 1% of held contract-bars, and widens to
   -8.1 / +5.2 points at 5% and -20 / +10 at 20% (these bands are wider than those of the first version, which brakes every contract-bar independently and including flat contracts).
   The expected gap is not zero even then: braking removes exposure, so the gap is minus the brake share times the engine's own return. Rule: no judgement on the LLM layer before it has braked in at least 10 decisions.
5. **Carry is a different kind of test.** Its day-to-day noise is tiny (0.043% a day); over months almost all of its variance is the funding regime (autocorrelation 0.52, its 30- to 182-day variance is 12 to 40 times what independent days would give).
   So the question is not "is it distinguishable from zero", which a funding regime of 2% or more answers within 6 to 12 months, but "what is the funding regime". If funding stays at the
   2022-25 average (3.3% a year) the carry is positive after 3 months in 84% of paths and clears the noise bar in 76%; at the 2024-26 control level (2.1%) it takes
   6 to 12 months (78% positive at 6 months, 87% at 12 months); at Kraken's own recent 1.3% it needs 12 to 24 months (69% and 81% positive). If funding is
   zero, the carry loses its costs and stays near -0.6% a year. Its live monitor is the trailing funding income, not its return. Simulated on the funding income itself, a book that earns 2.1% a year sees its trailing-30-day income negative for 30 days
   in a row at some point of a year in 73% of paths, and for 50 days in 4% (the chosen suspend threshold, set so that this is at most 10%); at 3.3% it is 0.2%, but **at Kraken's own 1.3% it is 70%**: at that level
   the monitor cannot tell the carry from a book earning nothing (a suspension would need 89 days to be a 10% event).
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
They are concatenated (2938 days; January 2020 is missing from the axis 10 series, one seam). Carry: axis 10's recomputation of axis 3's always-on BTC+ETH simulator
(2020-01-01 to 2025-10-31, 2131 days, base cost model, Binance funding). The carry series ends at 2025-10-31: the 2026 control months are known only through axis 3's summary
(+2.1% a year over the 2024-2026 control, +1.3% a year on Kraken's own funding over the last 12 months), which is used as scenarios, not as a series.

| Series | Days | Mean/day | Sd/day | Ann. mean / sd | Sharpe | Skew / ex. kurtosis | ACF(1) r | ACF(1) abs r | Ljung-Box Q(10) | Max DD |
|---|---|---|---|---|---|---|---|---|---|---|
| Trend 1x, 2017-09 to 2025-10 (pooled) | 2938 | 0.048% | 2.152% | 17.5% / 41.1% | 0.43 | 1.6 / 18 | -0.06 | +0.25 | 26 | -60.7% |
| Trend 1x, 2017-2019 | 837 | 0.110% | 1.808% | 40.2% / 34.6% | 1.16 | 2.4 / 30 | -0.02 | +0.27 | 5 | -17.5% |
| Trend 1x, 2020-2025 | 2101 | 0.023% | 2.274% | 8.5% / 43.5% | 0.20 | 1.4 / 15 | -0.07 | +0.24 | 25 | -60.7% |
| Carry BTC+ETH, 2020-2025 | 2131 | 0.019% | 0.043% | 6.9% / 0.8% | 8.36 | -0.3 / 51 | +0.52 | +0.64 | 4193 | -1.0% |

Reading: the trend returns are fat tailed (excess kurtosis 18, skew 1.6: a few big winning days), almost uncorrelated day to day (ACF(1) -0.06) but with strong volatility clustering
(ACF(1) of absolute returns +0.25; Ljung-Box Q(10) of squares 33, against a 5% critical value of 18.3). The mean differs by regime: 40% a year on 2017-2019 against 9% on 2020-2025.
Carry is the opposite: tiny and negatively skewed noise, with strongly autocorrelated returns (ACF(1) +0.52, still +0.26 at lag 20) because the funding regime persists.

Calendar years:

| Year | Trend 1x | Carry |
|---|---|---|
| 2017 | +12.8% | n/a |
| 2018 | +30.9% | n/a |
| 2019 | +48.9% | n/a |
| 2020 | +36.9% | +10.8% |
| 2021 | +5.0% | +18.7% |
| 2022 | -29.5% | +0.6% |
| 2023 | +54.8% | +4.0% |
| 2024 | -15.1% | +6.6% |
| 2025 | -28.1% | +1.9% |

Regime dependence, from the 30 days before each day:

| Condition (previous 30 days) | Trend: mean bp/day | Trend: sd/day | Carry: mean bp/day | Carry: sd/day |
|---|---|---|---|---|
| vol low | +13.7 | 2.22% | +0.7 | 0.014% |
| vol mid | +1.4 | 1.92% | +1.0 | 0.020% |
| vol high | -0.9 | 2.32% | +4.0 | 0.065% |
| ret pos | +2.3 | 2.33% | +2.1 | 0.044% |
| ret neg | +7.3 | 1.97% | +0.1 | 0.023% |

The trend engine earns after calm periods (+14 bp a day when the previous month was in the calmest third) and nothing after turbulent ones; consecutive
30-day blocks are negatively correlated (-0.18: winning months tend to be followed by giving back). 48% of 30-day blocks are negative. Carry earns more in high-volatility (high-funding) regimes;
only 7% of its 30-day blocks are negative, and its trailing 30-day return was negative on 8% of days, never for more than 44 days in a row.

## 2. Bootstrap and block length

Forward paths are drawn with the Politis-Romano stationary bootstrap (random block lengths, geometric, circular) from the daily returns, 20,000 paths of 730 days, fixed seed.
The block length is chosen by a check, not by a rule of thumb: the variance of overlapping h-day returns in the data against the same quantity in the bootstrap, for h = 7, 30, 91 and 182 days
(ratio bootstrap / data, 1.00 is a perfect match):

| Mean block length (days) | Trend: 7 d | 30 d | 91 d | 182 d | Carry: 7 d | 30 d | 91 d | 182 d |
|---|---|---|---|---|---|---|---|---|
| 1 | 1.06 | 1.11 | 1.51 | 1.53 | 0.25 | 0.08 | 0.04 | 0.02 |
| 5 | 1.01 | 1.04 | 1.40 | 1.42 | 0.68 | 0.34 | 0.17 | 0.11 |
| 20 | 1.00 | 1.01 | 1.29 | 1.29 | 0.88 | 0.66 | 0.41 | 0.29 |
| 40 | 1.00 | 1.01 | 1.19 | 1.16 | 0.91 | 0.77 | 0.56 | 0.41 |
| 80 | 1.00 | 1.00 | 1.10 | 1.05 | 0.94 | 0.85 | 0.69 | 0.54 |
| 160 | 1.00 | 0.99 | 1.03 | 0.95 | 0.96 | 0.90 | 0.79 | 0.68 |
| 320 | 1.00 | 0.99 | 1.01 | 0.95 | 0.93 | 0.89 | 0.82 | 0.73 |
| 640 | 1.01 | 1.01 | 1.00 | 0.95 | 1.00 | 0.97 | 0.92 | 0.83 |

With short blocks the trend bootstrap overstates long-horizon variance (the engine's months mean-revert) and the carry bootstrap understates it by up to a factor of 50 (its returns are regime driven).
Every threshold of the pre-registration is the value at **160 days** (trend: ratios within 5% of 1 at every h, also about the length of a regime in the sample; carry: the check would prefer longer blocks, 320 or more, but one value is used everywhere,
and the carry's 6-month variance is still about a third under the data at 160, so its numbers are optimistic about stability). Each threshold is stated with its range over **L = 40, 160 and 320**; the pre-registration quotes "value [low, high]" and uses the L=160 value. No precision beyond that range is claimed.
Trend lines (pooled-history paths for the RETIRE and CAUTION lines, zero-edge paths for the SUPPORTED and STRONG bars):

| Horizon | RETIRE line: L=40 / 160 / 320 | CAUTION line | SUPPORTED bar | STRONG bar |
|---|---|---|---|---|
| 1 month | -14.9% / -15.0% / -15.2% | -6.2% / -6.3% / -6.2% | +22.3% / +21.7% / +21.7% | +33.5% / +32.0% / +31.8% |
| 3 months | -24.2% / -24.3% / -24.0% | -8.9% / -7.8% / -6.9% | +34.3% / +28.3% / +27.7% | +54.1% / +43.6% / +43.5% |
| 6 months | -31.0% / -28.8% / -27.6% | -11.2% / -9.3% / -8.3% | +51.2% / +41.9% / +40.8% | +80.9% / +62.3% / +57.6% |
| 12 months | -38.9% / -36.7% / -36.0% | -12.9% / -11.1% / -10.8% | +77.8% / +62.3% / +55.8% | +129.4% / +94.3% / +82.2% |
| 24 months | -47.3% / -43.8% / -40.6% | -13.5% / -11.2% / -10.7% | +124.7% / +98.5% / +93.9% | +221.9% / +152.2% / +137.6% |

Carry (no-carry noise bar and regime medians):

| Horizon | No-carry noise 95th pct: L=40 / 160 / 320 | Median if funding 3.3% / yr | 2.1% / yr | 1.3% / yr | 0% / yr |
|---|---|---|---|---|---|
| 1 month | +0.14% / +0.10% / +0.09% | -0.05% / -0.06% / -0.06% | -0.16% / -0.16% / -0.16% | -0.22% / -0.23% / -0.23% | -0.33% / -0.34% / -0.33% |
| 3 months | +0.28% / +0.12% / +0.08% | +0.43% / +0.40% / +0.40% | +0.12% / +0.09% / +0.09% | -0.08% / -0.11% / -0.12% | -0.40% / -0.43% / -0.44% |
| 6 months | +0.49% / +0.21% / +0.14% | +1.23% / +1.16% / +1.14% | +0.60% / +0.52% / +0.51% | +0.21% / +0.12% / +0.11% | -0.44% / -0.53% / -0.54% |
| 12 months | +0.71% / +0.31% / +0.17% | +2.92% / +2.79% / +2.77% | +1.65% / +1.54% / +1.51% | +0.85% / +0.72% / +0.70% | -0.47% / -0.57% / -0.60% |
| 24 months | +1.03% / +0.45% / +0.25% | +6.42% / +6.33% / +6.31% | +3.83% / +3.76% / +3.72% | +2.19% / +2.08% / +2.14% | -0.47% / -0.51% / -0.49% |

The council-versus-shadow bands and the drawdown and alarm probabilities are also computed at the three lengths (sections 4 and 6; ranges in `results/rules.json`).

## 3. Power analysis: trend engine at 1x (same for the council, whose brakes have never fired)

Two readings of "the historical edge is real": the pooled 2017-2025 sample (mean 9.3% a year in log terms, dominated by 2017-2019, which includes the 2018 bear market) and the 2020-2025 sample alone
(-0.8%, i.e. no edge). The zero-edge null is the same resampled returns with their mean log return removed (same volatility, tails and clustering).
"Distinguishable from zero" means the live return is above the 95th percentile of that null at the same horizon (one-sided 5%); this is exact for these paths, and is not the naive t-test, which would
reject far less than 5% here because of the engine's negative long-horizon dependence.

| Horizon | Date of checkpoint | P(return > 0), historical edge real (2017-25) | P(return > 0), 2020-25 edge (about zero) | Zero-edge 95th pct (the 'distinguishable from zero' bar) | P(clears the bar) edge real / zero edge | Edge needed for 80% power (log, per year) |
|---|---|---|---|---|---|---|
| 1 month | 2026-12-28 | 50% | 45% | +22% | 6% / 5% | 347% |
| 3 months | 2027-02-27 | 58% | 52% | +28% | 7% / 5% | 156% |
| 6 months | 2027-05-30 | 60% | 50% | +42% | 9% / 5% | 107% |
| 12 months | 2027-11-28 | 63% | 52% | +62% | 9% / 5% | 76% |
| 24 months | 2028-11-27 | 66% | 50% | +99% | 13% / 5% | 54% |

False positives if the true edge is zero:

| Horizon | P(return > 0) if true edge is zero | Zero-edge 5th / 50th / 95th / 99th pct of the return | Naive t > 1.645 false positives (nominal 5%) |
|---|---|---|---|
| 1 month | 46% | -16% / -1% / +22% / +32% | 5.3% |
| 3 months | 53% | -26% / +1% / +28% / +44% | 1.6% |
| 6 months | 51% | -32% / +1% / +42% / +62% | 1.2% |
| 12 months | 53% | -42% / +2% / +62% / +94% | 1.0% |
| 24 months | 51% | -53% / +1% / +99% / +152% | 0.9% |

Failure side (the lines the pre-registration uses to retire or to warn):

| Horizon | Historical-edge 5th pct (RETIRE line) | 25th pct (CAUTION line) | Median | P(RETIRE line hit) edge real / zero edge | P(CAUTION line hit) edge real / zero edge |
|---|---|---|---|---|---|
| 1 month | -15.0% | -6.3% | -0.1% | 5% / 6% | 25% / 27% |
| 3 months | -24.3% | -7.8% | +3.5% | 5% / 6% | 25% / 30% |
| 6 months | -28.8% | -9.3% | +5.3% | 5% / 7% | 25% / 33% |
| 12 months | -36.7% | -11.1% | +12.3% | 5% / 9% | 25% / 35% |
| 24 months | -43.8% | -11.2% | +21.6% | 5% / 11% | 25% / 40% |

Drawdowns (daily closes, from the opening capital):

| Horizon | Median max DD | P(DD worse than -30%) | -40% | -50% | -60% |
|---|---|---|---|---|---|
| 3 months (edge real) | -16% | 5% | 0% | 0% | 0% |
| 6 months (edge real) | -22% | 20% | 5% | 2% | 0% |
| 12 months (edge real) | -30% | 46% | 17% | 7% | 1% |
| 24 months (edge real) | -37% | 74% | 42% | 21% | 6% |
| 6 months (zero edge) | -23% | 29% | 6% | 2% | 0% |
| 12 months (zero edge) | -32% | 59% | 24% | 9% | 2% |
| 24 months (zero edge) | -41% | 85% | 52% | 29% | 12% |

## 4. Power analysis: council versus engine-only shadow

If the brakes add nothing, the council's daily return is the engine's, scaled by (1 - f) where f is the share of the held exposure that is braked that day, independent of the market. The model follows `arena/perp/trend_council.py`:
- the brakes are per **contract** (6) and per 4-hour **bar** (6 a day); a brake is a coefficient of 0.5 or 0 (here equally likely) on a contract and is in force until `Brake.until_ts`, which is at most the next bar close (`validity_h` is 1 to 4 hours): it never outlives its bar, and we take the whole bar, the largest effect, so the bands are conservative;
- a brake only matters on a contract that is **held** (an engine target or an account exposure): a held/flat chain calibrated on the engine's own targets (stationary share 81%, probability of staying held 98.8% per bar; 72 bars, so a rough calibration);
- the brake rate p is **per held contract-bar**, calibrated from the **structured** journal fields (`trend.coefficients` as `brakes_payload` writes them and `brakes_from_payload` reads them, `trend.targets_bp`, `trend.exposure_bp`), never from the free-text justification: 106 council decisions over 72 bars (both councils), 354 held contract-bars, 0 braked; 95% upper bound on the brake rate per held contract-bar 0.84%;
- the President's decisions can persist: P(braked in a bar | braked in the previous bar) = p + kappa (1 - p), with the persistence kappa = 0, 0.5 and 0.9 (no data: nothing has ever been braked), and the band used is the union over the three.

The rows below show how wide the gap could be if the LLM layer starts to brake (rows at 1%, 5%, 20% and 50% of held contract-bars; the 1% row replaces the 0.5% row of the first version, since the data bound the rate only below 0.8%).

| Brake rate per held contract-bar | Horizon | Persistence kappa = 0.5, engine edge real: 2.5th / 50th / 97.5th pct (points of capital) | same, engine edge zero | Band used: union over kappa 0 / 0.5 / 0.9 and both engines (L=160) | Range of the band over L = 40 / 160 / 320 |
|---|---|---|---|---|---|
| 1% | 3 months | -1.13 / +0.00 / +0.85 | -1.08 / +0.02 / +0.85 | [-1.50, +1.22] | [-1.62, +1.22] |
| 1% | 12 months | -2.59 / -0.01 / +1.89 | -2.27 / +0.06 / +1.81 | [-3.44, +2.55] | [-3.70, +2.55] |
| 1% | 24 months | -4.64 / -0.02 / +3.09 | -3.62 / +0.11 / +2.76 | [-5.86, +4.18] | [-6.54, +4.29] |
| 5% | 3 months | -2.89 / -0.00 / +1.97 | -2.72 / +0.08 / +2.01 | [-3.57, +2.50] | [-3.72, +2.53] |
| 5% | 12 months | -7.02 / -0.08 / +3.91 | -5.90 / +0.26 / +3.91 | [-8.08, +5.25] | [-9.05, +5.40] |
| 5% | 24 months | -13.09 / -0.16 / +6.01 | -9.62 / +0.51 / +5.79 | [-14.95, +8.52] | [-17.00, +8.52] |
| 20% | 3 months | -8.02 / -0.23 / +4.83 | -7.42 / +0.13 / +5.00 | [-8.67, +5.46] | [-9.21, +5.46] |
| 20% | 12 months | -18.75 / -0.67 / +8.42 | -15.17 / +0.78 / +8.80 | [-20.34, +10.48] | [-23.97, +10.48] |
| 20% | 24 months | -36.08 / -1.21 / +11.35 | -24.94 / +1.70 / +11.84 | [-37.57, +15.05] | [-46.70, +15.05] |
| 50% | 3 months | -16.41 / -0.82 / +10.57 | -15.00 / +0.06 / +11.04 | [-16.56, +11.04] | [-19.15, +11.11] |
| 50% | 12 months | -40.15 / -2.52 / +16.62 | -31.95 / +1.21 / +17.71 | [-40.15, +18.34] | [-51.69, +18.56] |
| 50% | 24 months | -78.31 / -4.43 / +20.78 | -54.20 / +3.20 / +22.46 | [-78.31, +23.98] | [-100.83, +24.86] |

The gap is not centred on zero when the engine has a trend: it has the sign opposite to the engine's result, since braking removes a share of it.
Under the "LLMs add nothing" null (axis 9) the brakes are noise, and the table says what noise looks like. The checkpoints use the row at or above the observed brake rate per held contract-bar.

## 5. Power analysis: carry

The no-carry null is the carry's own day-to-day noise (returns minus their centred 61-day mean, short blocks) plus the entry cost (-0.28%), i.e. a hedged book that earns no funding. The scenarios resample the carry's
regime with long blocks, shifted to a chosen annual funding level. The 2022-2025 sample (mean 3.3% a year) is used as the "recent regime"; the full 2020-2025 sample (6.9%) was boosted by the
2020-21 boom (+10.8%, +18.7%) which axis 3 shows is not the current regime.

| Horizon | No-carry noise: 5th / 50th / 95th pct | P(return > 0) if funding is 3.3% (2022-25) / 2.1% / 1.3% / 0% a year | P(clears the noise 95th pct): same four regimes | Median return: same four regimes |
|---|---|---|---|---|
| 1 month | -0.67% / -0.29% / +0.10% | 38% / 22% / 16% / 11% | 22% / 14% / 11% / 9% | -0.06% / -0.16% / -0.23% / -0.34% |
| 3 months | -0.91% / -0.29% / +0.12% | 84% / 57% / 40% / 23% | 76% / 47% / 32% / 20% | +0.40% / +0.09% / -0.11% / -0.43% |
| 6 months | -1.03% / -0.30% / +0.21% | 93% / 78% / 57% / 31% | 90% / 69% / 46% / 25% | +1.16% / +0.52% / +0.12% / -0.53% |
| 12 months | -1.23% / -0.33% / +0.31% | 100% / 87% / 69% / 36% | 98% / 82% / 61% / 31% | +2.79% / +1.54% / +0.72% / -0.57% |
| 24 months | -1.60% / -0.45% / +0.45% | 100% / 97% / 81% / 43% | 100% / 94% / 74% / 38% | +6.33% / +3.76% / +2.08% / -0.51% |

Carry drawdown (daily closes), 12 months:

| Scenario (12 months) | Median max DD | 5th pct | 0.1th pct | P(DD worse than -1%) | -2% | -3% |
|---|---|---|---|---|---|---|
| null | -0.83% | -1.63% | -2.47% | 40.8% | 1.1% | 0.0% |
| history_2020_2025 | -0.28% | -1.02% | -1.30% | 15.8% | 0.0% | 0.0% |
| recent_2022_2025 | -0.28% | -0.60% | -0.91% | 0.0% | 0.0% | 0.0% |
| regime_2.1pct | -0.33% | -1.07% | -1.79% | 8.6% | 0.0% | 0.0% |
| regime_1.3pct | -0.48% | -1.67% | -2.49% | 21.7% | 1.0% | 0.0% |
| regime_0pct | -1.08% | -2.70% | -3.72% | 54.1% | 16.8% | 1.8% |

Historical trailing returns: the worst 30-day return was -0.95% and the worst 90-day return -0.42%; the 30-day return was negative on 8% of days (longest unbroken
stretch 44 days) and the 90-day on 5% (longest 92 days). A round trip costs about 0.55% of equity (axis 3).

### Carry: the suspend rule (F2) on the funding income itself

Simulated from the **funding income** series (BTC and ETH Binance funding, each a short perp leg of 25% of equity, 2020-2025; `carry_funding.py`), not from the carry's total return, which also holds costs and valuation noise.
The post-boom 2022-2025 part (mean 3.5% a year) is resampled with 160-day blocks and shifted to a chosen yearly level. In the history the trailing-30-day income was negative on 3.7% of days and never for more than 39 days in a row
(the first version quoted 44 days from the total-return series).

| Funding income level (a year, on equity) | P(trailing-30d income negative for 30 / 45 / 60 / 90 days in a row at some point in 12 months) | Chosen rule (S = 50 days, 90-day income <= -1%): false-suspend rate, 12 months | same, 24 months | L = 40 / 320, 12 months | S needed for 10% in 12 months |
|---|---|---|---|---|---|
| 3.3% | 22% / 1% / 0% / 0% | 0.2% | 0.5% | 1% / 0% | 41 days |
| 2.1% | 73% / 21% / 2% / 0% | 4.3% | 9.4% | 9% / 2% | 49 days |
| 1.3% | 93% / 75% / 37% / 4% | 70.4% | 95.0% | 53% / 76% | 89 days |

The rule: **suspend when the trailing-30-day funding income has been negative for 50 days in a row, or when the 90-day funding income is at or below -1% of equity.** 50 days is the smallest multiple of 5 for which the false-suspend rate over 12 months at 2.1% a year is at most 10% (the exact minimum is 49),
and -1% is the smallest 90-day limit whose own false-suspend rate at 2.1% is at most 5% (the first version's -0.5% alone would have suspended 16% of 2.1% years: the worst 2022 stretch, shifted down to 2.1%, reaches it).
The false-suspend rate at 1.3% a year is high whatever one does (70% over 12 months): at Kraken's own level of funding the book is not distinguishable from zero on 30-day windows, and the owner should read an F2 alert there as "funding is about nothing", not as a regime change.

What a suspension costs (12 months, 20,000 paths; a suspension pays half a round trip, 0.275%, on the way out and half on the way back, which F3 allows after 30 days of positive trailing-30-day income; the income missed while out of the market is counted):

| Funding income level (a year) | P(suspended at least once in 12 months) | Mean days out of the market | Mean round-trip cost paid | Always-on income (12 months) | Policy result minus always-on (mean; 5th to 95th pct) |
|---|---|---|---|---|---|
| 3.3% | 0% | 0 | 0.00% | +3.29% | -0.00 pts (-0.00 to +0.00) |
| 2.1% | 4% | 2 | 0.02% | +2.09% | -0.03 pts (-0.00 to +0.00) |
| 1.3% | 70% | 50 | 0.39% | +1.29% | -0.49 pts (-1.19 to +0.00) |
| 0% | 97% | 158 | 0.58% | -0.01% | -0.19 pts (-1.38 to +1.34) |
| -2% | 99% | 222 | 0.45% | -2.01% | +1.19 pts (-0.79 to +3.02) |

At 2.1% a year the rule costs 0.03 points a year on average (false suspensions: 4% of years), at 3.3% nothing; if funding is gone (0%) it does not pay for itself (-0.19 points: the round trip costs more than the cost it avoids) and
only if funding turns negative (-2% a year) does it help (+1.19 points). F2 is insurance against a sustained negative funding, not a way to add return.

## 6. Overall alarm rate of the engine rules, all looks combined

K2 (drawdown <= -40%) and K1 (<= -50%) can fire at any date, D1 at C3, C4 and C5; each is a separate look at the same path, so the overall rate is not the sum. Simulated on the same paths (20,000, 730 days, L=160), window of 12 months (C3, C4) and of 24 months (C3, C4, C5).
Under "history real" every alarm is a false alarm; under "zero edge" it is what the rule is for (a hit):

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

K1 and K2 now only open a review (owner decision), so their false-alarm rate costs the owner's attention, not the portfolio. D1 (retire) is the only automatic-looking alarm, and it still needs the owner's approval (section 6 of the pre-registration).

## 7. Forward plan (summary; the rules are in PREREGISTRATION.md)

| Checkpoint | As-of date (UTC, 10:19 = opening time) | Days since opening | What it is for |
|---|---|---|---|
| C0 | 2026-12-12 | 14 | Operations check only: journal complete, fills, funding sign, no halt. No statistic is read. |
| C1 | 2026-12-28 | 30 | Risk and plumbing. Kill rules apply; no return-based decision. |
| C2 | 2027-02-27 | 91 | Risk and plumbing. Kill rules apply; no return-based decision. |
| C3 | 2027-05-30 | 183 | First return-based decision (RETIRE / CAUTION lines). Carry: first test against the no-carry noise. |
| C4 | 2027-11-28 | 365 | Main decision point for both candidates. |
| C5 | 2028-11-27 | 730 | Final evaluation of season-1 candidates. |

Numeric lines used at each checkpoint (L=160 value, then [range over L = 40 to 320]):

| Checkpoint | RETIRE line (5th pct, edge real) | CAUTION line (25th pct) | SUPPORTED bar (zero-edge 95th pct) | STRONG bar (99th pct) | Carry: no-carry noise 95th pct | Carry: cash hurdle (2%/yr) |
|---|---|---|---|---|---|---|
| C1 1 month | -15.0% [-15.2, -14.9] | -6.3% [-6.3, -6.2] | +21.7% [+21.7, +22.3] | +32.0% [+31.8, +33.5] | +0.10% [+0.09, +0.14] | +0.16% |
| C2 3 months | -24.3% [-24.3, -24.0] | -7.8% [-8.9, -6.9] | +28.3% [+27.7, +34.3] | +43.6% [+43.5, +54.1] | +0.12% [+0.08, +0.28] | +0.49% |
| C3 6 months | -28.8% [-31.0, -27.6] | -9.3% [-11.2, -8.3] | +41.9% [+40.8, +51.2] | +62.3% [+57.6, +80.9] | +0.21% [+0.14, +0.49] | +1.00% |
| C4 12 months | -36.7% [-38.9, -36.0] | -11.1% [-12.9, -10.8] | +62.3% [+55.8, +77.8] | +94.3% [+82.2, +129.4] | +0.31% [+0.17, +0.71] | +2.00% |
| C5 24 months | -43.8% [-47.3, -40.6] | -11.2% [-13.5, -10.7] | +98.5% [+93.9, +124.7] | +152.2% [+137.6, +221.9] | +0.45% [+0.25, +1.03] | +4.04% |

## 8. Limits of this analysis

- The trend history is on Binance data (5 contracts, axis 10/11 simulator), the live engine trades 6 Kraken contracts with the pessimistic fill model and Kraken funding. The live engine can differ by a few points a year.
- The carry history ends in October 2025 and has no 2026 series; the 2026 regime enters only as scenarios. The live carry also carries valuation noise (spot leg priced at the Kraken index converted at EUR/USD) that
  the historical simulator does not have: on the first day the 5-minute changes of its equity had a standard deviation of about 0.018% of capital for a hedged book (the historical daily sd is 0.043%). `evaluate.py` prints the live daily volatility next to the historical one.
- The engine volatility check (rule V1) assumes that a different volatility is a different leverage or market regime and scales the log-return lines linearly; the engine's returns are not a scaled copy of each other, so this is an approximation, stated in advance.
- The bootstrap only knows the regimes in the series. 2025-11 to 2026-11 (engine -20.8% on the design part, +69.2% on the control part of research v5) is not in it. The engine is a regime bet (axes 10, 11), and a different
  regime could move every number here; read the power figures as optimistic about how much a live year can say.
- Funding in the journal: `funding.amount_ueur` is what the portfolio pays (positive = debit); `evaluate.py` negates it. Money fields are micro-euros.

## Files

- `PREREGISTRATION.md`: the binding rules (generated by `build_docs.py` from the results below).
- `common.py`, `stats.py` (step 1), `power.py` (trend, block lengths 40 / 160 / 320), `calibrate.py` (brake rate and position persistence from the structured journal fields), `gap_power.py` (council versus shadow), `carry_power.py` (carry), `carry_funding.py` (F2 on the funding income),
  `alarms.py` (all looks combined), `make_rules.py` (thresholds), `build_docs.py` (this file and the pre-registration), `evaluate.py` (applies the rules to the journal), `make_synthetic.py` (synthetic journals that trigger each rule, a test of `evaluate.py`).
- `results/`: `stats.json`, `power.json`, `calibration.json`, `gap_power.json`, `carry_power.json`, `carry_funding.json`, `funding_income_daily.npz`, `alarms.json`, `rules.json`, `synthetic_check.txt` (all small).
- Reproduce, one process at a time: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/lead/axis-12-forward-plan/{stats,power,calibrate,gap_power,carry_power,carry_funding,alarms,make_rules,build_docs}.py` (about 10 minutes), then `make_synthetic.py`.
