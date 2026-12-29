"""The perp watcher's safety net: the locks, the 24 h loss freeze, the margin close-out
and the operator's absence. No network, no model."""

from __future__ import annotations

import fcntl
from dataclasses import replace

import pytest

import arena.perp.watcher as W
from arena.ops import dormancy
from arena.perp import benchmarks as B
from arena.perp.ledger import replay
from tests.test_perp_watcher import POLICY, PRICES, T0, World

DAY = 86_400
FX = (1_100_000, 1_100_100)
XBT = "PF_XBTUSD"
QUOTE = (70_000_000_000, 70_001_000_000)


def _hold(w: World, qty: int, stop: int = 7_000_000_000) -> None:
    """A long of the random benchmark written directly (not through riskd), with a stop far away by default."""
    w.w.sim.market_order("big", B.RANDOM, XBT, qty, QUOTE, FX, T0 + 130, marks=PRICES)
    w.w.sim.set_conditional(B.RANDOM, XBT, "stop", stop, T0 + 130)


def _at(percent: int) -> dict[str, int]:
    return dict(PRICES, PF_XBTUSD=PRICES[XBT] * percent // 100)


def _tick(w: World, ts: int, prices: dict[str, int] | None = None) -> W.TickReport:
    w.advance(ts, prices)
    return w.w.tick(ts)


def _payloads(w: World, type_: str) -> list[dict]:
    return [e["payload"] for e in w.events(type_) if e["payload"].get("portfolio") == B.RANDOM]


def _alerts(w: World, code: str) -> list[str]:
    return [e["payload"]["level"] for e in w.events("alert") if e["payload"]["code"] == code]


# ---------------------------------------------------------------------- the locks


@pytest.mark.parametrize("lock", ["watcher.lock", "collect.lock"])
def test_a_tick_does_nothing_while_another_process_holds_a_lock(tmp_path, lock):
    w = World(tmp_path)
    with open(w.var / lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert w.w.tick(T0 + 120).skipped
        assert w.events() == []
    assert w.w.tick(T0 + 121).skipped is None and w.events("perp_tick")  # released: the tick runs


# ---------------------------------------------------------------------- the 24 h loss freeze


def test_a_loss_of_five_percent_in_a_day_freezes_the_portfolio_once_and_for_24_hours(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    _hold(w, 2_500_000)
    _tick(w, T0 + 420, _at(98))  # about -3 %: under the limit
    assert _payloads(w, "portfolio_frozen") == []
    _tick(w, T0 + 720, _at(96))  # about -6.5 %
    _tick(w, T0 + 1020, _at(96))
    _tick(w, T0 + 1320, PRICES)  # the loss is recovered: still frozen
    until = T0 + 720 + POLICY.freeze_duration_s
    assert _payloads(w, "portfolio_frozen") == [{"portfolio": B.RANDOM, "reason": "daily_loss", "until_ts": until}]
    acc = replay(w.events())[B.RANDOM]
    assert acc.frozen_until_ts == until and not acc.halted and XBT in acc.positions
    assert _alerts(w, "perp_portfolio_frozen") == ["info"]


def test_the_same_loss_does_not_freeze_the_portfolio_again_when_its_freeze_ends(tmp_path):
    w = World(tmp_path)
    w.w.policy = replace(POLICY, freeze_duration_s=300)
    w.w.tick(T0 + 120)
    _hold(w, 2_500_000)
    for ts in (T0 + 420, T0 + 720, T0 + 1020):
        _tick(w, ts, _at(96))
    assert [p["until_ts"] for p in _payloads(w, "portfolio_frozen")] == [T0 + 720]


# ---------------------------------------------------------------------- the margin close-out


@pytest.mark.parametrize("crash", [False, True])
def test_a_margin_closeout_gets_one_freeze_and_one_panic_alert_even_after_a_crash(tmp_path, monkeypatch, crash):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    _hold(w, 2_500_000)
    write = w.w.sim.append_event

    def dies(type_, payload, ts):
        if type_ == "portfolio_frozen":
            raise KeyboardInterrupt
        return write(type_, payload, ts)

    if crash:  # the process dies right after the close-out, before its freeze and its alert
        with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
            m.setattr(w.w.sim, "append_event", dies)
            _tick(w, T0 + 420, _at(45))
        assert _payloads(w, "portfolio_frozen") == []
        _tick(w, T0 + 720)
    else:
        _tick(w, T0 + 420, _at(45))
    (closed,) = _payloads(w, "margin_closeout")
    freeze = {
        "portfolio": B.RANDOM, "reason": "margin_closeout", "minute": closed["minute"],
        "until_ts": closed["minute"] + POLICY.freeze_duration_s,
    }  # fmt: skip
    assert _payloads(w, "portfolio_frozen") == [freeze] and _alerts(w, "perp_margin_closeout") == ["panic"]
    _tick(w, T0 + 1020)
    assert _payloads(w, "portfolio_frozen") == [freeze] and _alerts(w, "perp_margin_closeout") == ["panic"]


# ---------------------------------------------------------------------- the operator's absence


@pytest.mark.parametrize(
    ("absent_s", "blocked", "flat"),
    [(7 * DAY - 1, False, False), (7 * DAY, True, False), (9 * DAY - 1, True, False), (9 * DAY, True, True)],
)
def test_an_absent_operator_stops_the_entries_after_7_days_and_the_positions_after_9(tmp_path, absent_s, blocked, flat):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    _hold(w, 100_000)
    now = T0 + 4 * 3600 + 120  # a scheduled round where the random benchmark draws two entries
    dormancy.write_ack(w.spot, now - absent_s)
    rep = _tick(w, now)
    verdicts = _payloads(w, "perp_verdict")
    assert len(verdicts) == 2 and all(("KILL_SWITCH" in v["reasons"]) is blocked for v in verdicts)
    assert any("dormancy" in n for n in rep.notes) is blocked
    states = replay(w.events())
    assert (XBT not in states[B.RANDOM].positions) is flat
    assert _alerts(w, "perp_flattened") == (["action"] if flat else [])
    assert states[B.BASKET].positions and states[B.TREND].positions  # the references are never flattened
