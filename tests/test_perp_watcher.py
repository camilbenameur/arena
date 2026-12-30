"""Perp league, step 4: the watcher (ticks, minutes, funding, controls, rounds) and the benchmarks. No network."""

from __future__ import annotations

import dataclasses
import os
import signal
from pathlib import Path

import httpx
import pytest

from arena.data import RateLimitedHttp
from arena.paths import Paths
from arena.perp import benchmarks as B
from arena.perp import watcher
from arena.perp.collect import data_root, run_lock
from arena.perp.config import load_perp_config
from arena.perp.counters import counters_for
from arena.perp.journal_reader import CachedJournal
from arena.perp.kraken_futures import KrakenFuturesClient
from arena.perp.ledger import replay
from arena.perp.llm_league import load_llm_league
from arena.perp.policy import load_perp_policy
from arena.perp.store import PerpDataStore, TickerSnapshot
from arena.perp.types import Candle, FundingRate, FxQuote, PerpTicker
from arena.perp.watcher import PerpWatcher, load_specs

FIX = Path(__file__).parent / "fixtures" / "perp"
CFG = load_perp_config()
POLICY = load_perp_policy()
SYMBOLS = [i.kraken_symbol for i in CFG.instruments]
T0 = 1_794_499_200  # a 4-hour scheduled round (16:00 UTC)
PRICES = {
    "PF_XBTUSD": 70_000_000_000,
    "PF_ETHUSD": 2_000_000_000,
    "PF_SOLUSD": 80_000_000,
    "PF_XRPUSD": 1_000_000,
    "PF_LINKUSD": 10_000_000,
    "PF_LTCUSD": 50_000_000,
}
FX = FxQuote(0, 1_100_000, 1_100_100)


def specs():
    body = (FIX / "instruments.json").read_bytes()
    http = RateLimitedHttp(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body))),
        sleep=lambda s: None,
        clock=lambda: 0.0,
    )
    return KrakenFuturesClient(http).instruments(SYMBOLS)


SPECS = specs()


class World:
    """A synthetic collector store plus a watcher on a temporary league directory."""

    def __init__(
        self, tmp: Path, *, trend_days: int = 22, llm=None, factory=None, offset: int = 0, trend: int = 1
    ) -> None:
        self.var = tmp / "var-perp"
        self.spot = Paths(var=tmp / "spot-var", user_kill=tmp / "USER_KILL")
        self.store = PerpDataStore(data_root(self.var))
        self.prices = dict(PRICES)
        # one daily close per day, rising (`trend` = 1: the trend benchmark goes long) or falling (-1: short)
        for d in range(trend_days, 0, -1):
            end = (T0 // 86_400 - d + 1) * 86_400
            for s, p in PRICES.items():
                px = p * (100 - trend * d) // 100
                self.candle(s, end - 60, px)
        self.minutes(T0 - 7200, T0)
        self.snapshot(T0)
        for h in range(T0 - 7200, T0 + 1, 3600):
            self.funding(h)
        self.w = PerpWatcher(
            self.var,
            CFG,
            POLICY,
            SPECS,
            spot_paths=self.spot,
            llm=llm,
            decider_factory=factory,
            round_offset_s=offset,
        )

    def candle(self, s: str, ts: int, px: int, low: int | None = None, high: int | None = None) -> None:
        lo, hi = low if low is not None else px, high if high is not None else px
        for kind in ("mark", "trade"):
            self.store.candles(kind, s, 60).add([Candle(s, kind, 60, ts, px, hi, lo, px, 0)])

    def minutes(self, start: int, end: int, prices: dict[str, int] | None = None) -> None:
        for s, p in (prices or self.prices).items():
            for m in range(start, end, 60):
                self.candle(s, m, p)

    def snapshot(
        self,
        ts: int,
        prices: dict[str, int] | None = None,
        rate: int = 10_000_000,
        fx_bid: int = FX.bid_uusd_per_eur,
    ) -> None:
        pr = prices or self.prices
        tickers = tuple(
            PerpTicker(s, ts, p, p + SPECS[s].tick_uusd, p, p, p, 1, 1, rate, rate, 0, False, False)
            for s, p in pr.items()
        )
        self.store.tickers().add([TickerSnapshot(ts, tickers, FxQuote(ts, fx_bid, fx_bid + 100))])

    def funding(self, stamp: int, nusd: int = 700_000) -> None:
        for s in SYMBOLS:
            self.store.funding(s).add([FundingRate(s, stamp, nusd, 10_000_000)])

    def advance(self, to: int, prices: dict[str, int] | None = None) -> None:
        """Market data up to `to` (minutes closed before `to - 15 s`), a snapshot at `to`."""
        if prices:
            self.prices = dict(prices)
        last = max(c.ts for c in self.store.candles("mark", "PF_XBTUSD", 60).load(0, to))
        self.minutes(last + 60, to - 60)
        for ts in range(last // 300 * 300 + 300, to, 300):  # the collector snapshots every 5 minutes
            self.snapshot(ts)
        self.snapshot(to)

    def events(self, type_: str | None = None):
        ev = self.w.journal.events()
        return [e for e in ev if type_ is None or e["type"] == type_]


def test_first_tick_opens_the_league_and_runs_the_rendezvous(tmp_path):
    w = World(tmp_path)
    rep = w.w.tick(T0 + 120)
    assert rep.skipped is None and rep.rounds == [f"rendezvous:{T0}"], rep
    states = replay(w.events())
    assert set(states) == set(B.ALL)
    assert set(states[B.BASKET].positions) == set(SYMBOLS)  # 1/6 of the equity long on each
    assert all(p.qty > 0 for p in states[B.BASKET].positions.values())
    assert set(states[B.TREND].positions) == set(SYMBOLS)  # rising 20-day closes: long everywhere, with stops
    assert all(p.stop_uusd is not None for p in states[B.TREND].positions.values())
    assert len([e for e in w.events("perp_equity")]) == 4 and w.events("perp_tick")
    assert not w.events("perp_verdict")  # the references skip riskd, the random benchmark draws nothing at this round
    for name, acc in states.items():
        assert acc.invariant_ok(), name


def test_tick_is_idempotent(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    n = len(w.events())
    assert w.w.tick(T0 + 200).skipped == "tick already done"  # same 5-minute tick
    assert len(w.events()) == n


def test_minutes_are_caught_up_in_order(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.advance(T0 + 7320)
    rep = w.w.tick(T0 + 7320)
    assert rep.minutes >= 115 and rep.skipped is None
    last = w.events("perp_tick")[-1]["payload"]["last_minute"]
    assert last == (T0 + 7320 - 15) // 60 * 60 - 60


def test_stop_fills_on_the_minute_and_trend_reenters_next_day(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    crash = {s: p * 85 // 100 for s, p in PRICES.items()}  # -15 %: the trend's 10 % stops fill
    w.advance(T0 + 420, crash)
    w.w.tick(T0 + 420)
    states = replay(w.events())
    assert states[B.TREND].positions == {}
    stops = [
        e
        for e in w.events("perp_fill")
        if e["payload"]["reason"] == "stop" and e["payload"]["portfolio"] == B.TREND
    ]
    assert len(stops) == 6
    assert set(states[B.BASKET].positions) == set(SYMBOLS)  # the basket is never stopped
    w.advance(T0 + 4 * 3600 + 120)  # a scheduled round of the same day: no re-entry yet
    w.w.tick(T0 + 4 * 3600 + 120)
    assert replay(w.events())[B.TREND].positions == {}
    w.advance(T0 + 8 * 3600 + 120)  # the first round after 00:00 UTC, the 20-day return is still positive
    w.w.tick(T0 + 8 * 3600 + 120)
    again = replay(w.events())[B.TREND].positions
    assert set(again) == set(SYMBOLS) and all(p.qty > 0 and p.stop_uusd is not None for p in again.values())


def test_funding_settled_pending_then_missing(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.advance(T0 + 3720)
    w.funding(T0 + 3600)
    rep = w.w.tick(T0 + 3720)
    assert rep.funding > 0 and w.events("funding")
    w.advance(T0 + 7320)  # the stamp T0 + 7200 is not published yet: pending
    w.w.tick(T0 + 7320)
    assert w.events("perp_tick")[-1]["payload"]["pending_funding"] == [T0 + 7200]
    w.advance(T0 + 7200 + 3 * 3600 + 120)  # still absent 3 h later: recorded as missing, never invented
    w.w.tick(T0 + 7200 + 3 * 3600 + 120)
    missing = {e["payload"]["stamp"] for e in w.events("funding_missing")}
    assert T0 + 7200 in missing


def settled_fx(w: World) -> dict[int, set[int]]:
    """The EUR/USD bid each funding stamp was settled with."""
    out: dict[int, set[int]] = {}
    for e in w.events("funding"):
        out.setdefault(e["payload"]["stamp"], set()).add(e["payload"]["fx_bid"])
    return out


def test_funding_after_a_eurusd_hole_is_settled_with_the_first_quote_after_the_stamp(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    h1, h2, h3 = (T0 + k * 3600 for k in (1, 2, 3))
    now = T0 + 4 * 3600 + 120  # no collection since T0; the candles and the rates came back, no quote did
    w.minutes(T0, now - 60)
    for h in (h1, h2, h3):
        w.funding(h)
    rep = w.w.tick(now)
    assert w.events("perp_tick")[-1]["payload"]["pending_funding"] == [h1, h2, h3]
    assert f"funding {h1}: no EUR/USD, kept pending" in rep.problems and not w.events("funding")
    w.minutes(now - 60, now + 240)
    w.snapshot(now + 300, fx_bid=1_200_000)
    rep = w.w.tick(now + 300)
    assert settled_fx(w) == {h1: {1_200_000}}, rep.problems  # 3 h old: no longer waited for
    assert w.events("perp_tick")[-1]["payload"]["pending_funding"] == [h2, h3]
    assert any(n.startswith(f"funding {h1}: no EUR/USD") for n in rep.notes)
    assert not w.events("funding_missing")


def test_funding_pending_for_days_is_settled_with_the_quotes_of_its_time(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    now = T0 + 3 * 86_400 + 420
    stamps = [T0 + k * 3600 for k in (1, 2, 3)]
    for k, h in enumerate(stamps):  # the first stamp has no quote before it, the next ones do
        w.funding(h)
        w.snapshot(h + 60, fx_bid=1_200_000 + k * 1000)
        w.snapshot(h + 3000, fx_bid=1_210_000 + k * 1000)
    w.minutes(now - 600, now - 60)
    w.snapshot(now - 300)
    w.snapshot(now)
    last_minute = (now - 600) // 60 * 60
    w.w._append(  # a league that went on for days behind a blocked stamp
        "perp_tick", {"tick": now - 600, "last_minute": last_minute, "pending_funding": stamps}, now - 600
    )
    rep = w.w.tick(now)
    assert settled_fx(w) == {stamps[0]: {1_200_000}, stamps[1]: {1_210_000}, stamps[2]: {1_211_000}}, (
        rep.problems
    )
    assert w.events("perp_tick")[-1]["payload"]["pending_funding"] == []


def test_kill_switch_flattens_the_random_benchmark_only(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.w.sim.market_order(
        "manual",
        B.RANDOM,
        "PF_XBTUSD",
        100_000,
        (70_000_000_000, 70_001_000_000),
        (1_100_000, 1_100_100),
        T0 + 130,
        marks=PRICES,
    )
    (w.var / "KILL").touch()
    w.advance(T0 + 420)
    w.w.tick(T0 + 420)
    states = replay(w.events())
    assert states[B.RANDOM].positions == {}
    assert set(states[B.BASKET].positions) == set(SYMBOLS)


def test_drawdown_halts_and_flattens(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    sim = w.w.sim
    # a deliberately large unstopped long on the random benchmark (written directly, not through riskd)
    sim.market_order(
        "big",
        B.RANDOM,
        "PF_XBTUSD",
        2_500_000,
        (70_000_000_000, 70_001_000_000),
        (1_100_000, 1_100_100),
        T0 + 130,
        marks=PRICES,
    )
    drop = dict(PRICES, PF_XBTUSD=PRICES["PF_XBTUSD"] * 85 // 100)
    w.advance(T0 + 420, drop)
    w.w.tick(T0 + 420)
    acc = replay(w.events())[B.RANDOM]
    assert acc.halted and acc.positions == {}
    assert any(e["payload"]["code"] == "perp_portfolio_halted" for e in w.events("alert"))


def test_wakeup_on_a_crossing_only_once(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.advance(T0 + 3600 + 300)
    w.w.tick(T0 + 3600 + 300)
    up = dict(PRICES, PF_SOLUSD=PRICES["PF_SOLUSD"] * 105 // 100)  # +5 % within the hour
    w.advance(T0 + 3600 + 600, up)
    rep = w.w.tick(T0 + 3600 + 600)
    assert any(r.startswith("wakeup:") for r in rep.rounds), rep
    w.advance(T0 + 3600 + 900)
    rep2 = w.w.tick(T0 + 3600 + 900)
    assert not rep2.rounds  # the level persists: no second wake-up (and the cooldown holds anyway)


def test_counters_from_the_journal(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    c = counters_for(w.events(), B.BASKET, T0 + 200)
    assert c.opens_24h == 6 and c.fees_month_ueur > 0 and c.equity_24h_ago_ueur == 1_000_000_000
    assert c.equity_peak_ueur >= 1_000_000_000


def test_specs_cache(tmp_path):
    class Boom:
        def instruments(self, symbols):
            raise RuntimeError("offline")

    s = load_specs(tmp_path, SYMBOLS, T0, client=type("C", (), {"instruments": lambda self, x: SPECS})())
    assert s == SPECS
    assert load_specs(tmp_path, SYMBOLS, T0 + 2 * 86_400, client=Boom()) == SPECS  # stale cache beats nothing
    with pytest.raises(RuntimeError):
        load_specs(tmp_path / "empty", SYMBOLS, T0, client=Boom())


def test_basket_orders_rebalance_to_equal_parts():
    from arena.perp.ledger import MarginAccount, PerpPosition

    acc = MarginAccount("b", 1_000_000_000, 1_000_000_000)
    acc.positions["PF_XBTUSD"] = PerpPosition("PF_XBTUSD", 500_000, 70_000_000_000, 0, 1)
    orders = dict(B.basket_orders(acc, 1_000_000_000, PRICES, 1_100_000, SPECS))
    assert orders["PF_XBTUSD"] < 0 and all(q > 0 for s, q in orders.items() if s != "PF_XBTUSD")


def test_trend_signals():
    assert B.trend_signals({"x": (110, 100), "y": (90, 100), "z": (100, 100)}) == {"x": 1, "y": -1, "z": 0}
    assert B.trend_signals({"x": (None, 100), "y": (100, None)}) == {"x": None, "y": None}


# ---------------------------------------------------------------------- review findings (step 4)


def test_references_are_never_expired(tmp_path):
    from dataclasses import replace

    w = World(tmp_path)
    w.w.sim.params = replace(w.w.sim.params, max_holding_s=600)
    w.w.tick(T0 + 120)
    w.advance(T0 + 1320)
    w.w.tick(T0 + 1320)
    states = replay(w.events())
    assert set(states[B.BASKET].positions) == set(SYMBOLS) and set(states[B.TREND].positions) == set(SYMBOLS)
    assert not [e for e in w.events("perp_fill") if e["payload"]["reason"] == "max_holding"]


def test_interrupted_round_is_resumed(tmp_path, monkeypatch):
    w = World(tmp_path)
    calls = {"n": 0}
    real = w.w.sim.market_order

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 3:
            raise KeyboardInterrupt  # the process dies mid-round
        return real(*a, **k)

    monkeypatch.setattr(w.w.sim, "market_order", flaky)
    with pytest.raises(KeyboardInterrupt):
        w.w.tick(T0 + 120)
    monkeypatch.setattr(w.w.sim, "market_order", real)
    w.advance(T0 + 420)
    rep = w.w.tick(T0 + 420)
    assert any("resumed" in r for r in rep.rounds), rep
    states = replay(w.events())
    assert set(states[B.BASKET].positions) == set(SYMBOLS) and set(states[B.TREND].positions) == set(SYMBOLS)
    assert w.events("perp_round_done")


@pytest.mark.parametrize("side", [1, -1], ids=["long", "short"])
def test_a_trend_position_cut_before_its_stop_gets_it_back(tmp_path, monkeypatch, side):
    w = World(tmp_path, trend=side)
    real, calls = w.w.sim.set_conditional, []

    def cut(*a, **k):
        calls.append(a)
        if len(calls) == 3:
            raise KeyboardInterrupt  # the process dies between the third fill and its stop
        return real(*a, **k)

    monkeypatch.setattr(w.w.sim, "set_conditional", cut)
    with pytest.raises(KeyboardInterrupt):
        w.w.tick(T0 + 120)
    monkeypatch.setattr(w.w.sim, "set_conditional", real)
    before = replay(w.events())[B.TREND].positions
    [unprotected] = [s for s, p in before.items() if p.stop_uusd is None]
    assert before[unprotected].qty * side > 0
    w.advance(T0 + 420)
    w.w.tick(T0 + 420)
    held = replay(w.events())[B.TREND].positions
    assert set(held) == set(SYMBOLS) and all(p.stop_uusd is not None for p in held.values())
    pos, tick = held[unprotected], SPECS[unprotected].tick_uusd
    away = (pos.entry_uusd - pos.stop_uusd) * side  # below the entry of a long, above that of a short
    assert pos.stop_uusd % tick == 0 and 0 <= away - pos.entry_uusd // 10 <= tick


def test_reference_orders_are_stamped_now_after_minute_fills(tmp_path):
    """A late scheduled round tick after stop fills of the same tick: the trend's new entries still pass."""
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    t1 = T0 + 4 * 3600
    w.advance(t1 - 300)
    w.w.tick(t1 - 300)
    crash = {s: p * 85 // 100 for s, p in PRICES.items()}
    w.advance(t1 + 1500, crash)  # stops hit after the scheduled round time, the tick runs 25 min late
    rep = w.w.tick(t1 + 1500)
    assert not [p for p in rep.problems if "older than the previous fill" in p], rep.problems


def test_stale_market_view_means_no_round_and_an_alert(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    rep = w.w.tick(T0 + 4 * 3600 + 60)  # no snapshot for 4 hours
    assert not rep.rounds and any("stale" in p for p in rep.problems)
    assert any(e["payload"]["code"] == "perp_data_stale" for e in w.events("alert"))


def next_process(w: World) -> PerpWatcher:
    """The next tick in production is a new process on the same state."""
    return PerpWatcher(w.var, CFG, POLICY, SPECS, spot_paths=w.spot, round_offset_s=0)


def killed_tick(w: World, now: int) -> None:
    """A tick whose process gets a real SIGTERM, as systemd sends at TimeoutStartSec."""
    pid = os.fork()
    if pid == 0:
        try:
            p = next_process(w)
            p._tick_data = lambda *a: os.kill(os.getpid(), signal.SIGTERM)
            p.tick(now)
        finally:
            os._exit(0)
    assert os.WIFSIGNALED(os.waitpid(pid, 0)[1])


def test_a_killed_tick_is_reported_by_the_next_one(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    assert not w.events("alert")
    killed_tick(w, T0 + 420)
    w.advance(T0 + 720)
    rep = next_process(w).tick(T0 + 720)
    [alert] = [e["payload"] for e in w.events("alert")]
    assert alert["code"] == "perp_tick_killed" and "started at 2026-11-12 16:07 UTC" in alert["message"]  # T0 + 420
    assert [p for p in rep.problems if "2026-11-12 16:07 UTC" in p]
    w.advance(T0 + 1020)
    rep = next_process(w).tick(T0 + 1020)  # it ended normally: nothing more to say
    assert not rep.problems and len(w.events("alert")) == 1


def test_a_tick_killed_while_the_journal_is_read_is_reported(tmp_path, monkeypatch):
    """The command reads the whole journal, the heaviest step for memory: its marker is there before that."""
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    league = dataclasses.replace(load_llm_league(), enabled=False)  # a league, and no model is ever called
    monkeypatch.setenv("ARENA_VAR", str(w.spot.var))
    monkeypatch.setenv("ARENA_SECRETS", str(tmp_path / "secrets"))
    monkeypatch.setattr(watcher.time, "time", lambda: T0 + 420)
    monkeypatch.setattr(watcher, "load_llm_league", lambda: league)
    monkeypatch.setattr(watcher, "load_specs", lambda *a: SPECS)
    pid = os.fork()
    if pid == 0:
        try:
            monkeypatch.setattr(CachedJournal, "_parse", lambda *a: os.kill(os.getpid(), signal.SIGTERM))
            watcher.main(["tick", "--var", str(w.var)])
        finally:
            os._exit(0)
    assert os.WIFSIGNALED(os.waitpid(pid, 0)[1])
    w.advance(T0 + 720)
    rep = next_process(w).tick(T0 + 720)
    assert [p for p in rep.problems if "2026-11-12 16:07 UTC" in p], rep.problems


def test_a_marker_cut_before_its_time_was_written_still_reports_the_tick(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    (w.var / "watcher.running").write_text("", encoding="utf-8")  # a power cut in the middle of the write
    w.advance(T0 + 420)
    rep = next_process(w).tick(T0 + 420)
    assert [p for p in rep.problems if "started at ? was killed" in p], rep.problems


def test_a_tick_that_fails_or_is_skipped_is_not_a_killed_one(tmp_path, monkeypatch):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    p = next_process(w)
    monkeypatch.setattr(p, "_tick_data", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):  # `main` raises its own alert
        p.tick(T0 + 420)
    with run_lock(w.var):
        assert next_process(w).tick(T0 + 420).skipped == "collector running"
    w.advance(T0 + 720)
    assert not next_process(w).tick(T0 + 720).problems and not w.events("alert")


def test_the_collector_can_run_while_the_journal_is_loaded(tmp_path, monkeypatch):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.advance(T0 + 420)
    p = next_process(w)
    free: dict[str, bool] = {}
    parse, sync = p.journal._parse, p.sim._sync

    def collector_can_run() -> bool:
        with run_lock(w.var) as got:
            return got

    def spy_parse(f, strict):
        if p.journal._offset == 0:
            free["journal"] = collector_can_run()
        return parse(f, strict)

    def spy_sync():
        if p.sim._book.last_seq < 0:
            free["book"] = collector_can_run()
        return sync()

    monkeypatch.setattr(p.journal, "_parse", spy_parse)
    monkeypatch.setattr(p.sim, "_sync", spy_sync)
    assert p.tick(T0 + 420).skipped is None
    assert free == {"journal": True, "book": True}


def test_a_held_minute_without_data_is_waited_for(tmp_path):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    before = w.events("perp_tick")[-1]["payload"]["last_minute"]
    w.snapshot(T0 + 420)  # a snapshot but no new candle: the collector is late
    w.w.tick(T0 + 420)
    assert w.events("perp_tick")[-1]["payload"]["last_minute"] == before
    assert not w.events("minute_incomplete")


def test_no_extra_round_just_before_a_spot_cycle():
    from arena.perp.watcher import spot_cycle_soon

    day = 1_794_441_600  # 00:00 UTC
    assert spot_cycle_soon(day + 4 * 3600)  # 04:00, 5 min before the 04:05 cycle
    assert spot_cycle_soon(day + 4 * 3600 + 299)  # 04:04:59
    assert not spot_cycle_soon(day + 4 * 3600 + 300)  # 04:05: the cycle's lock says whether it still runs
    assert not spot_cycle_soon(day + 3 * 3600 + 3599)  # 03:59:59
    assert not spot_cycle_soon(day + 2 * 3600)  # a perp scheduled round is far from the spot cycles


def test_spot_busy_tests_the_lock_without_keeping_it(tmp_path):
    import fcntl

    from arena.perp.watcher import spot_busy

    lock = tmp_path / "cycle.lock"
    assert not spot_busy(lock) and not lock.exists()  # never created by the perp league
    lock.touch()
    assert not spot_busy(lock)
    with open(lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert spot_busy(lock)
        fcntl.flock(f, fcntl.LOCK_UN)
    with open(lock, "a") as f:  # not kept: the spot league takes it at once
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
