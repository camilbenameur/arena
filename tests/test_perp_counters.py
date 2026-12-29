"""riskd counters of a perp portfolio (arena/perp/counters.py): the time windows and the peak, on a hand-written journal."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from arena.perp.counters import counters_for

DAY = 86_400
MONTH0 = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp())
NOW = MONTH0 + 10 * DAY
P, OTHER = "P", "Q"


def _opened(capital: int, ts: int = 0) -> dict:
    return {"type": "portfolio_opened", "ts": ts, "payload": {"portfolio": P, "capital_ueur": capital}}


def _fill(ts: int, inst: str, qty: int, fee: int = 0, reason: str = "intent", portfolio: str = P) -> dict:
    p = {"portfolio": portfolio, "instrument": inst, "qty": qty, "fee_ueur": fee, "reason": reason}
    return {"type": "perp_fill", "ts": ts, "payload": p}


def _equity(ts: int, ueur: int, portfolio: str = P) -> dict:
    return {"type": "perp_equity", "ts": ts, "payload": {"portfolio": portfolio, "equity_ueur": ueur}}


def test_openings_count_over_the_last_24_hours():
    c = counters_for(
        [
            _fill(NOW - DAY, "A", 5),  # exactly 24 h old: out
            _fill(NOW - DAY + 1, "B", 5),
            _fill(NOW - 200, "B", 3),  # an increase counts
            _fill(NOW - 150, "B", -8),  # a close does not
            _fill(NOW - 100, "C", -4, reason="stop"),  # nor a fill that no intent asked for
            _fill(NOW - 90, "D", 5, portfolio=OTHER),
            _fill(NOW + 1, "E", 5),  # after `now`: not known yet
        ],
        P,
        NOW,
    )
    assert c.opens_24h == 2
    assert c.last_open_ts == {"A": NOW - DAY, "B": NOW - 200}


def test_orders_of_the_last_minute_count_for_every_portfolio():
    fills = [_fill(NOW - 60, "A", 1), _fill(NOW - 59, "A", 1), _fill(NOW, "B", -1, portfolio=OTHER), _fill(NOW - 5, "A", -2, reason="stop")]
    assert counters_for(fills, P, NOW).orders_last_minute == 2


def test_fees_count_from_the_start_of_the_utc_month():
    fills = [
        _fill(MONTH0 - 1, "A", 5, fee=1_000), _fill(MONTH0, "A", 5, fee=100), _fill(NOW, "A", -10, fee=20, reason="stop"),
        _fill(NOW, "A", 1, fee=5_000, portfolio=OTHER),
    ]  # fmt: skip
    assert counters_for(fills, P, NOW).fees_month_ueur == 120


def test_equity_references_are_the_last_measures_before_their_window():
    events = [
        _opened(1_000), _equity(MONTH0 - 600, 1_300), _equity(MONTH0 - 300, 900), _equity(MONTH0, 910),
        _equity(NOW - DAY - 300, 790), _equity(NOW - DAY, 800), _equity(NOW - DAY + 300, 810), _equity(NOW - 100, 700),
        _equity(NOW - 90, 9_999, portfolio=OTHER), _equity(NOW + 1, 9_999),
    ]  # fmt: skip
    c = counters_for(events, P, NOW)
    assert (c.equity_month_start_ueur, c.equity_24h_ago_ueur, c.equity_peak_ueur) == (900, 800, 1_300)
    young = counters_for([_opened(1_000, NOW - 300), _equity(NOW - 200, 950)], P, NOW)  # no reference yet: its capital
    assert (young.equity_month_start_ueur, young.equity_24h_ago_ueur, young.equity_peak_ueur) == (1_000, 1_000, 1_000)


def _event(type_: str, ts: int, portfolio: str = P) -> dict:
    return {"type": type_, "ts": ts, "payload": {"portfolio": portfolio, "reason": "x", "until_ts": 0}}


def test_the_peak_restarts_from_the_last_equity_when_a_halt_is_lifted():
    halted = [_opened(1_000), _equity(NOW - 900, 1_200), _equity(NOW - 600, 330), _event("portfolio_halted", NOW - 600)]
    assert counters_for(halted, P, NOW).equity_peak_ueur == 1_200
    resumed = [*halted, _equity(NOW - 300, 320), _event("portfolio_resumed", NOW - 200)]
    assert counters_for(resumed, P, NOW).equity_peak_ueur == 320  # neither the old peak nor the capital
    assert counters_for([*resumed, _equity(NOW - 100, 350), _equity(NOW, 340)], P, NOW).equity_peak_ueur == 350
    during_the_tick = [*halted, _equity(NOW, 320), _event("portfolio_resumed", NOW + 2)]  # `NOW` is the tick's start
    assert counters_for(during_the_tick, P, NOW).equity_peak_ueur == 320


def test_lifting_a_mere_freeze_keeps_the_peak():
    frozen = [_opened(1_000), _equity(NOW - 900, 1_200), _equity(NOW - 600, 330), _event("portfolio_frozen", NOW - 600)]
    assert counters_for([*frozen, _event("portfolio_resumed", NOW - 200)], P, NOW).equity_peak_ueur == 1_200


def test_a_freeze_lifted_after_a_resume_keeps_the_new_peak():
    events = [
        _opened(1_000), _equity(NOW - 900, 330), _event("portfolio_halted", NOW - 900), _event("portfolio_resumed", NOW - 800),
        _equity(NOW - 600, 400), _equity(NOW - 300, 350), _event("portfolio_frozen", NOW - 300), _event("portfolio_resumed", NOW - 200),
    ]  # fmt: skip
    assert counters_for(events, P, NOW).equity_peak_ueur == 400


@pytest.mark.parametrize(
    "changes",
    [
        [("portfolio_halted", OTHER), ("portfolio_resumed", OTHER)],
        [("portfolio_halted", P), ("portfolio_resumed", OTHER)],
        [("portfolio_halted", OTHER), ("portfolio_frozen", P), ("portfolio_resumed", P)],
    ],
)
def test_the_halt_and_the_resume_of_another_portfolio_keep_the_peak(changes):
    events = [_opened(1_000), _equity(NOW - 900, 1_200), _equity(NOW - 600, 330)]
    events += [_event(t, NOW - 500, portfolio) for t, portfolio in changes]
    assert counters_for(events, P, NOW).equity_peak_ueur == 1_200


def test_a_halt_lifted_before_any_measure_leaves_the_peak_at_the_capital():
    events = [_opened(1_000), _event("portfolio_halted", NOW - 500), _event("portfolio_resumed", NOW - 400)]
    assert counters_for(events, P, NOW).equity_peak_ueur == 1_000
