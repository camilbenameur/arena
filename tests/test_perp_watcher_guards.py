"""The perp watcher's safety net: the locks, the 24 h loss freeze, the margin close-out, the operator's absence and the
entry point. No network, no model."""

from __future__ import annotations

import fcntl
from dataclasses import replace

import pytest

import arena.perp.watcher as W
from arena.ops import dormancy
from arena.perp import benchmarks as B
from arena.perp.ledger import replay
from tests.test_perp_watcher import POLICY, PRICES, SPECS, T0, World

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


@pytest.mark.parametrize(
    ("a_day_ago", "percent", "frozen"),
    [(1_060, 100, True), (950, 96, False)],  # -5.7 % in a day, back at the capital; under the capital, -1.6 % in a day
)
def test_the_loss_is_counted_from_the_equity_of_24_hours_ago_not_from_the_capital(tmp_path, a_day_ago, percent, frozen):
    w = World(tmp_path)
    w.w.sim.open_portfolio(B.RANDOM, "benchmark", T0 - 2 * DAY)
    measure = {"portfolio": B.RANDOM, "ts": T0 - DAY, "equity_ueur": a_day_ago * 1_000_000}
    w.w.sim.append_event("perp_equity", measure, T0 - DAY)
    _hold(w, 2_500_000)
    _tick(w, T0 + 420, _at(percent))
    assert [p["reason"] for p in _payloads(w, "portfolio_frozen")] == (["daily_loss"] if frozen else [])


# ---------------------------------------------------------------------- the margin close-out


@pytest.mark.parametrize(
    ("crash", "alerts"),  # `crash`: the process dies when it writes this event of the close-out
    [(None, ["panic"]), ("alert", ["panic"]), ("portfolio_frozen", ["panic", "panic"])],
)
def test_a_crash_never_loses_the_freeze_nor_the_panic_alert_of_a_margin_closeout(tmp_path, monkeypatch, crash, alerts):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    _hold(w, 2_500_000)
    write = w.w.sim.append_event

    def dies(type_, payload, ts):
        if type_ == crash:
            raise KeyboardInterrupt
        return write(type_, payload, ts)

    if crash:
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
    assert _payloads(w, "portfolio_frozen") == [freeze] and _alerts(w, "perp_margin_closeout") == alerts
    _tick(w, T0 + 1020)
    assert _payloads(w, "portfolio_frozen") == [freeze] and _alerts(w, "perp_margin_closeout") == alerts


# ---------------------------------------------------------------------- the operator's absence


# The random benchmark here; the AI models in test_perp_llm_league.py, the trend council in test_trend_council.py.


@pytest.mark.parametrize(
    ("absent_s", "acked", "blocked", "flat"),
    [
        (7 * DAY - 1, True, False, False), (7 * DAY, True, True, False),
        (9 * DAY - 1, True, True, False), (9 * DAY, True, True, True),
        (7 * DAY - 1, False, False, False), (7 * DAY, False, True, False),  # never acked: from the opening of the league
    ],
)  # fmt: skip
def test_an_absent_operator_stops_the_entries_after_7_days_and_the_positions_after_9(
    tmp_path, absent_s, acked, blocked, flat
):
    w = World(tmp_path)
    now = T0 + 4 * 3600 + 120  # a scheduled round where the random benchmark draws two entries
    if acked:
        dormancy.write_ack(w.spot, now - absent_s)
    else:
        w.w.sim.open_portfolio(B.RANDOM, "benchmark", now - absent_s)
    w.w.tick(T0 + 120)
    _hold(w, 100_000)
    rep = _tick(w, now)
    verdicts = _payloads(w, "perp_verdict")
    assert len(verdicts) == 2 and all(("KILL_SWITCH" in v["reasons"]) is blocked for v in verdicts)
    assert any("dormancy" in n for n in rep.notes) is blocked
    states = replay(w.events())
    assert (XBT not in states[B.RANDOM].positions) is flat
    assert _alerts(w, "perp_flattened") == (["action"] if flat else [])
    assert states[B.BASKET].positions and states[B.TREND].positions  # the references are never flattened


@pytest.mark.parametrize("reason", [None, "kill switch", "dormancy"])
def test_the_kill_switch_and_the_absence_flatten_even_on_stale_market_data(tmp_path, reason):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    _hold(w, 100_000)
    now = T0 + 1200  # no snapshot since T0
    if reason == "kill switch":
        (w.var / "KILL").touch()
    elif reason == "dormancy":
        dormancy.write_ack(w.spot, now - 9 * DAY)
    rep = w.w.tick(now)
    assert any("market view missing or stale" in p for p in rep.problems)
    states = replay(w.events())
    assert (XBT in states[B.RANDOM].positions) is (reason is None) and states[B.BASKET].positions
    messages = [e["payload"]["message"] for e in w.events("alert") if e["payload"]["code"] == "perp_flattened"]
    assert messages == ([] if reason is None else [f"{B.RANDOM}: flattened ({reason})"])


# ---------------------------------------------------------------------- the entry point


@pytest.fixture
def entry(tmp_path, monkeypatch):
    """`main` on temporary directories, contract specs from the fixtures; `sent`: the alerts sent out."""
    sent: list[tuple[str, str]] = []
    monkeypatch.setenv("ARENA_VAR", str(tmp_path / "spot-var"))
    monkeypatch.setenv("ARENA_SECRETS", str(tmp_path / "secrets"))
    monkeypatch.setenv("ARENA_USER_KILL", str(tmp_path / "KILL"))
    monkeypatch.setattr(W, "load_specs", lambda *a, **k: SPECS)
    monkeypatch.setattr(W.Notifier, "send", lambda self, level, code, message: sent.append((level, code)))
    return tmp_path, sent


def _main(var) -> int:
    return W.main(["tick", "--var", str(var)])


@pytest.mark.parametrize(("problems", "code"), [([], 0), (["no EUR/USD"], 3)])
def test_the_exit_code_tells_a_tick_with_problems(entry, monkeypatch, problems, code):
    monkeypatch.setattr(W.PerpWatcher, "tick", lambda self, now: W.TickReport(now, problems=problems))
    assert _main(entry[0] / "var-perp") == code and entry[1] == []


def test_a_crash_is_sent_journaled_and_raised(entry, monkeypatch):
    def boom(self, now):
        raise RuntimeError("disk full")

    monkeypatch.setattr(W.PerpWatcher, "tick", boom)
    var = entry[0] / "var-perp"
    with pytest.raises(RuntimeError, match="disk full"):
        _main(var)
    assert entry[1] == [("panic", "perp_watcher_crash")]
    (alert,) = W.CachedJournal(var / "journal" / "events.jsonl").events()
    assert alert["type"] == "alert" and alert["payload"] == {
        "level": "panic", "code": "perp_watcher_crash", "message": "RuntimeError: disk full",
    }  # fmt: skip


@pytest.mark.parametrize("sub", ["", "perp"])
def test_the_state_directory_of_the_spot_league_is_refused(entry, monkeypatch, sub):
    monkeypatch.setattr(W.PerpWatcher, "tick", lambda self, now: pytest.fail("the tick must not run"))
    assert _main(entry[0] / "spot-var" / sub) == 2
    assert not (entry[0] / "spot-var").exists()  # nothing written there
