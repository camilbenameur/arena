"""End-to-end cycle tests (docs/SPEC-MVP.md §11) on a synthetic market, no network."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from arena.cycle import CycleReport, run_cycle
from arena.deciders.llm import DecisionResult, LLMDecider
from arena.journal import Journal, verify
from arena.ledger import equity_ueur, rebuild_sqlite, replay
from arena.sim.executor import SimExecutor
from arena.sim.fills import stop_fill
from arena.types import Instrument
from tests.fakes import (
    DAY,
    H4,
    HAIKU,
    OPUS,
    SONNET,
    SYMBOLS,
    T0,
    Env,
    NoKeyDecider,
    ScriptedDecider,
    action,
    fake_anthropic_client,
    make_deciders,
)

ALL = (HAIKU, SONNET, OPUS, "llm:claude-fable-5-2", "benchmark:basket", "benchmark:6040", "benchmark:e0065", "benchmark:random")


def run_cycles(env: Env, n: int, start: int = 0, deciders=None, **kw) -> list[CycleReport]:
    out = []
    for i in range(start, start + n):
        env.clock.now = env.now_of(i)
        out.append(run_cycle(env.paths, env.clients, env.clock.now, deciders=deciders, **kw))
    return out


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def state_of(env: Env):
    return replay(env.events())


def payloads(env: Env, t: str, portfolio: str | None = None) -> list[dict]:
    return [e["payload"] for e in env.of_type(t) if portfolio is None or e["payload"].get("portfolio") == portfolio]


def alert_codes(env: Env) -> list[tuple[str, str]]:
    return [(a["level"], a["code"]) for a in payloads(env, "alert")]


# ---------------------------------------------------------------------------------------------- 30 cycles


def test_30_cycles_end_to_end(env: Env):
    reps = run_cycles(env, 30, deciders=make_deciders())
    assert [r.status for r in reps] == ["completed"] * 30
    assert verify(env.paths.journal).ok

    # First run: one config, 8 portfolios of 1,000 EUR in paper mode (Fable has no fake decider: skipped).
    assert len(env.of_type("config_loaded")) == 1
    opened = payloads(env, "portfolio_opened")
    assert sorted(o["portfolio"] for o in opened) == sorted(ALL)
    assert {(o["capital_ueur"], o["venue_mode"]) for o in opened} == {(1_000_000_000, "paper")}
    assert len(env.of_type("cycle_started")) == len(env.of_type("cycle_completed")) == 30

    # Deciders: Haiku decides, Sonnet returns invalid JSON, Opus has no key.
    assert len(payloads(env, "decision_received", HAIKU)) == 30
    assert all(d["parse_error"] is None for d in payloads(env, "decision_received", HAIKU))
    assert all(d["parse_error"] and d["parsed"] is None for d in payloads(env, "decision_received", SONNET))
    skipped = payloads(env, "decision_skipped", OPUS)
    assert len(skipped) == 30 and {s["reason"] for s in skipped} == {"no_key"}
    assert not payloads(env, "decision_requested", OPUS)
    assert len(payloads(env, "decision_requested", HAIKU)) == 30

    # Reference benchmarks: built verdict, reason REFERENCE; the basket buys the 6 symbols at cycle 0.
    basket_buys = [f for f in payloads(env, "fill", "benchmark:basket") if f["side"] == "buy"]
    assert {f["symbol"] for f in basket_buys} == set(SYMBOLS) and len(basket_buys) == 6
    verdicts = {v["intent_id"]: v for v in payloads(env, "risk_verdict")}
    basket_ids = [i["intent_id"] for i in payloads(env, "intent", "benchmark:basket")]
    assert all(verdicts[i]["reasons"] == ["REFERENCE"] and verdicts[i]["approved"] for i in basket_ids)
    assert len([f for f in payloads(env, "fill", "benchmark:e0065") if f["side"] == "buy"]) == 3

    # Journal replay = final state: equity of the last cycle == cash + positions at the bid of the last quote.
    st = state_of(env)
    bids = {e["payload"]["symbol"]: e["payload"]["bid"] for e in env.of_type("quote")[-6:]}
    last_eq = {p["portfolio"]: p for p in payloads(env, "equity") if p["cycle"] == T0 + 29 * H4}
    assert set(last_eq) == set(ALL)
    for p in ALL:
        s = st[p]
        assert equity_ueur(s, bids, bids) == last_eq[p]["equity_ueur"]
        assert s.cash_ueur + sum(x.cost_ueur for x in s.positions.values()) == 1_000_000_000 + s.realized_pnl_ueur
    assert reps[-1].equity_ueur == {p: last_eq[p]["equity_ueur"] for p in ALL}

    # Haiku really traded, with API costs journaled.
    assert any(f["side"] == "buy" for f in payloads(env, "fill", HAIKU))
    assert sum(d["cost_uusd"] for d in payloads(env, "decision_received", HAIKU)) == 30 * 1500

    # Idempotence: rerunning the last cycle does not change a single byte.
    before = env.paths.journal.read_bytes()
    again = run_cycle(env.paths, env.clients, env.now_of(29), deciders=make_deciders())
    assert again.status == "already_done" and env.paths.journal.read_bytes() == before

    # Derived SQLite view.
    counts = rebuild_sqlite(Journal(env.paths.journal).iter_events(), env.paths.sqlite)
    assert counts["equity"] == 30 * len(ALL)


def test_determinism(tmp_path: Path):
    heads = []
    for name in ("a", "b"):
        e = Env(tmp_path / name)
        run_cycles(e, 12, deciders=make_deciders())
        heads.append(verify(e.paths.journal).head_hash)
    assert heads[0] == heads[1]


def test_config_change_is_journaled(env: Env, tmp_path: Path):
    run_cycles(env, 1, deciders=make_deciders())
    pol = tmp_path / "policy2.toml"
    pol.write_text(env.paths.policy.read_text() + "\n# changement\n")
    env.paths = replace(env.paths, policy=pol)
    run_cycles(env, 1, start=1, deciders=make_deciders())
    cfgs = payloads(env, "config_loaded")
    assert len(cfgs) == 2 and cfgs[0]["policy_sha256"] != cfgs[1]["policy_sha256"]


# ---------------------------------------------------------------------------------------------- crash


@pytest.mark.parametrize(
    ("crash_cycle", "crash_after"),
    [(0, "benchmark:basket"), (0, "benchmark:e0065"), (1, HAIKU), (1, "benchmark:random")],
)
def test_crash_midway_then_resume_without_double_fill(tmp_path: Path, crash_cycle: int, crash_after: str):
    n = 4
    clean = Env(tmp_path / "clean")
    run_cycles(clean, n, deciders=make_deciders())

    e = Env(tmp_path / "crash")
    run_cycles(e, crash_cycle, deciders=make_deciders())

    def boom(p: str) -> None:
        if p == crash_after:
            raise RuntimeError("simulated crash")

    rep = run_cycles(e, 1, start=crash_cycle, deciders=make_deciders(), on_portfolio_done=boom)[0]
    assert rep.status == "failed" and not rep.ok and "simulated crash" in rep.error
    assert verify(e.paths.journal).ok
    assert len(e.of_type("cycle_started")) == crash_cycle + 1 and len(e.of_type("cycle_completed")) == crash_cycle
    assert ("panic", "cycle_exception") in alert_codes(e)

    rep2 = run_cycles(e, n - crash_cycle, start=crash_cycle, deciders=make_deciders())
    assert rep2[0].status == "completed" and rep2[0].resumed and rep2[0].cycle_ts == T0 + crash_cycle * H4

    ids = [f["payload"]["order_id"] for f in e.of_type("fill")]
    assert len(ids) == len(set(ids)), "double fill after the resume"
    assert sorted(ids) == sorted(f["payload"]["order_id"] for f in clean.of_type("fill"))
    assert state_of(e) == state_of(clean)
    assert verify(e.paths.journal).ok


def test_exception_alert_panic_and_ping_fail(tmp_path: Path):
    env = Env(tmp_path, {"healthcheck_url": "https://hc.example/uuid"})
    env.kraken.fail_ticker = True
    rep = run_cycles(env, 1, deciders=make_deciders())[0]
    assert rep.status == "failed"
    assert ("panic", "cycle_exception") in alert_codes(env)
    assert [str(r.url) for r in env.requests] == ["https://hc.example/uuid/fail"]
    assert not env.of_type("cycle_started")  # the failure happens before the start: nothing half done


def test_stale_data_stops_cleanly(env: Env):
    env.kraken.lag_s = H4  # the last closed bar is not published yet
    rep = run_cycles(env, 1, deciders=make_deciders())[0]
    assert rep.status == "failed" and ("action", "data_stale") in rep.alerts
    assert not env.of_type("cycle_started")


def test_broken_journal_refuses_to_run(tmp_path: Path):
    env = Env(tmp_path, {"ntfy_url": "https://ntfy.example/arena", "healthcheck_url": "https://hc.example/u"})
    run_cycles(env, 1, deciders=make_deciders())
    p = env.paths.journal
    lines = p.read_bytes().split(b"\n")
    lines[3] = lines[3].replace(b'"type"', b'"tYpe"', 1)  # alters a line: broken hash
    p.write_bytes(b"\n".join(lines))
    size = p.stat().st_size
    env.requests.clear()
    rep = run_cycles(env, 1, start=1, deciders=make_deciders())[0]
    assert rep.status == "refused" and p.stat().st_size == size
    sent = [(r.method, str(r.url), r.headers.get("priority")) for r in env.requests]
    assert ("POST", "https://ntfy.example/arena", "5") in sent
    assert ("GET", "https://hc.example/u/fail", None) in sent


# ---------------------------------------------------------------------------------------------- kill switch


def buy_then_hold(idx: int, snap: dict):
    return {0: [action("BTC/EUR")], 1: [action("ETH/EUR")], 10: [action("BTC/EUR")]}.get(idx)


def test_kill_switch_goes_flat_and_blocks_buys(env: Env):
    d = make_deciders(buy_then_hold)
    run_cycles(env, 6, deciders=d)
    assert state_of(env)[HAIKU].positions
    env.paths.kill.parent.mkdir(parents=True, exist_ok=True)
    env.paths.kill.touch()
    n_fills = len(env.of_type("fill"))
    run_cycles(env, 4, start=6, deciders=d)
    st = state_of(env)
    assert not st[HAIKU].positions and not st["benchmark:random"].positions
    assert st["benchmark:basket"].positions  # the references are not flattened
    new = payloads(env, "fill")[n_fills:]
    assert new and all(f["side"] == "sell" for f in new)  # no more buys, from anyone
    assert any(f["reason"] == "kill_switch" and f["portfolio"] == HAIKU for f in new)
    assert [e["active"] for e in payloads(env, "kill_switch")] == [True]
    late = [s for s in payloads(env, "decision_skipped") if s["cycle"] >= T0 + 6 * H4]
    assert {s["reason"] for s in late if s["portfolio"] == HAIKU} == {"kill_switch"}
    assert {s["reason"] for s in late if s["portfolio"] == SONNET} == {"kill_switch"}
    # Released: buying resumes (Haiku buys back at cycle 10).
    env.paths.kill.unlink()
    run_cycles(env, 2, start=10, deciders=d)
    assert [e["active"] for e in payloads(env, "kill_switch")] == [True, False]
    assert state_of(env)[HAIKU].positions


def test_kill_switch_from_the_user_directory(env: Env):
    env.paths.user_kill.touch()
    run_cycles(env, 2, deciders=make_deciders(buy_then_hold))
    assert not payloads(env, "fill")  # even the basket does not buy
    assert payloads(env, "kill_switch")[0]["active"] is True


# ---------------------------------------------------------------------------------------------- freeze, halt


def big_buy(idx: int, snap: dict):
    return [action("BTC/EUR", size=20, stop=25), action("ETH/EUR", size=20, stop=25)] if idx == 0 else None


def test_freeze_then_automatic_resume(env: Env):
    env.kraken.crash("BTC/EUR", T0 + H4, 860)
    env.kraken.crash("ETH/EUR", T0 + H4, 860)
    run_cycles(env, 10, deciders=make_deciders(big_buy))
    fr = payloads(env, "portfolio_frozen", HAIKU)
    assert len(fr) == 1 and fr[0]["until_ts"] == T0 + 2 * H4 + DAY and fr[0]["reason"] == "daily_loss"
    assert not payloads(env, "portfolio_halted", HAIKU)
    skipped = {s["cycle"]: s["reason"] for s in payloads(env, "decision_skipped", HAIKU)}
    assert {skipped.get(T0 + i * H4) for i in range(3, 8)} == {"frozen"}
    got = {d["cycle"] for d in payloads(env, "decision_received", HAIKU)}
    assert {T0 + 8 * H4, T0 + 9 * H4} <= got and T0 + 3 * H4 not in got


def test_drawdown_stop_goes_flat_and_resumes_manually(env: Env):
    env.kraken.crash("BTC/EUR", T0 + H4, 500)
    env.kraken.crash("ETH/EUR", T0 + H4, 500)
    run_cycles(env, 10, deciders=make_deciders(big_buy))
    assert len(payloads(env, "portfolio_halted", HAIKU)) == 1
    st = state_of(env)[HAIKU]
    assert st.halted and not st.positions
    assert len([f for f in payloads(env, "fill", HAIKU) if f["reason"] == "stop"]) == 2
    assert {d["reason"] for d in payloads(env, "decision_skipped", HAIKU) if d["cycle"] >= T0 + 3 * H4} == {"halted"}
    assert ("action", "portfolio_halted") in alert_codes(env)

    # `arena resume`: portfolio_resumed; the peak restarts from the flat equity (no immediate re-halt).
    Journal(env.paths.journal).append(
        "portfolio_resumed", {"portfolio": HAIKU, "reason": "manual", "until_ts": 0}, env.now_of(10)
    )
    run_cycles(env, 3, start=10, deciders=make_deciders(big_buy))
    assert len(payloads(env, "portfolio_halted", HAIKU)) == 1
    assert not state_of(env)[HAIKU].halted
    assert {d["cycle"] for d in payloads(env, "decision_received", HAIKU)} >= {T0 + 10 * H4, T0 + 12 * H4}


@pytest.mark.parametrize("permille, stopped", [(860, "portfolio_frozen"), (500, "portfolio_halted")])
def test_a_resume_within_24_h_of_the_fall_freezes_again(env: Env, permille: int, stopped: str):
    """What docs/RUNBOOK.md says of `arena resume`: the 24 h loss is judged again at the next cycle."""
    env.kraken.crash("BTC/EUR", T0 + H4, permille)
    env.kraken.crash("ETH/EUR", T0 + H4, permille)
    run_cycles(env, 4, deciders=make_deciders(big_buy))
    assert len(payloads(env, stopped, HAIKU)) == 1
    Journal(env.paths.journal).append(
        "portfolio_resumed", {"portfolio": HAIKU, "reason": "manual", "until_ts": 0}, env.now_of(4)
    )
    run_cycles(env, 1, start=4, deciders=make_deciders(big_buy))
    assert payloads(env, "portfolio_frozen", HAIKU)[-1]["until_ts"] == T0 + 4 * H4 + DAY  # a whole new freeze
    assert not state_of(env)[HAIKU].halted


def test_stop_triggered_by_a_gap(env: Env):
    def plan(i, s):
        return [action("SOL/EUR", size=10, stop=5)] if i == 0 else None

    env.kraken.crash("SOL/EUR", T0 + H4, 800)
    run_cycles(env, 3, deciders=make_deciders(plan))
    stops = payloads(env, "stop_set", HAIKU)
    assert len(stops) == 1
    fills = [f for f in payloads(env, "fill", HAIKU) if f["reason"] == "stop"]
    assert len(fills) == 1 and fills[0]["order_id"] == f"stop:{HAIKU}:SOL/EUR:{T0 + H4}"
    bar = env.kraken.bar("SOL/EUR", T0 + H4)
    inst = Instrument("SOL/EUR", "SOLEUR", "SOLUSDT", 10_000, 5_000_000, 450_000)
    expected = stop_fill(stops[0]["stop_ueur"], bar, inst, 5)
    assert fills[0]["price_ueur"] == expected
    assert expected < stops[0]["stop_ueur"]  # exit at the open price after the gap, not at the stop level
    assert "SOL/EUR" not in state_of(env)[HAIKU].positions


# ---------------------------------------------------------------------------------------------- a model that fails


def failing_sonnet(outcome) -> dict:
    """The usual deciders, with a Sonnet whose call ends in `outcome()`."""

    class Failing:
        model, portfolio = "claude-sonnet-5-5", SONNET

        def decide(self, snapshot: dict, spent_today_uusd: int) -> DecisionResult:
            return outcome()

    return {**make_deciders(), SONNET: Failing()}


def assert_only_sonnet_was_skipped(env: Env, rep: CycleReport, detail: str) -> None:
    assert rep.status == "completed"
    (skip,) = payloads(env, "decision_skipped", SONNET)
    assert skip["reason"] == "api_error" and detail in skip["detail"]
    assert not payloads(env, "decision_received", SONNET) and payloads(env, "decision_received", HAIKU)
    (alert,) = [a for a in payloads(env, "alert") if a["code"] == "llm_api_error"]
    assert alert["level"] == "action" and SONNET in alert["message"] and detail in alert["message"]


def test_a_failed_model_call_is_skipped_with_an_alert(env: Env):
    def returned() -> DecisionResult:
        return DecisionResult(skipped_reason="api_error", error="529 overloaded")

    (rep,) = run_cycles(env, 1, deciders=failing_sonnet(returned))
    assert_only_sonnet_was_skipped(env, rep, "529 overloaded")


def test_a_decider_that_raises_is_skipped_with_an_alert(env: Env):
    def raised() -> DecisionResult:
        raise RuntimeError("cli exploded")

    (rep,) = run_cycles(env, 1, deciders=failing_sonnet(raised))
    assert_only_sonnet_was_skipped(env, rep, "RuntimeError: cli exploded")


def test_a_model_that_never_answers_is_cut_and_the_cycle_goes_on(env: Env, monkeypatch):
    monkeypatch.setattr("arena.cycle.LLM_TIMEOUT_S", 1.0)
    released = threading.Event()

    def slow() -> DecisionResult:
        released.wait(30)
        return DecisionResult(raw_text='{"actions": [], "justification": "too late"}', parsed={"actions": []})

    try:
        (rep,) = run_cycles(env, 1, deciders=failing_sonnet(slow))
    finally:
        released.set()
    assert_only_sonnet_was_skipped(env, rep, "timeout of 1 s exceeded")


# ---------------------------------------------------------------------------------------------- dormancy


def test_dormancy_seven_days_then_nine_days(env: Env):
    d = make_deciders(buy_then_hold)
    run_cycles(env, 3, deciders=d)
    assert state_of(env)[HAIKU].positions

    def set_ack(age_days: int, i: int) -> None:
        env.paths.ack.parent.mkdir(parents=True, exist_ok=True)
        env.paths.ack.touch()
        ts = env.now_of(i) - age_days * DAY
        os.utime(env.paths.ack, (ts, ts))

    set_ack(8, 3)  # 7 d exceeded: no entries, no flatten
    n = len(env.of_type("fill"))
    run_cycles(env, 1, start=3, deciders=d)
    assert [s["reason"] for s in payloads(env, "decision_skipped", HAIKU)] == ["kill_switch"]
    assert state_of(env)[HAIKU].positions
    assert not [f for f in payloads(env, "fill")[n:] if f["side"] == "buy"]
    assert ("action", "dormancy_no_entries") in alert_codes(env)

    set_ack(10, 4)  # 9 d: flatten
    run_cycles(env, 1, start=4, deciders=d)
    assert not state_of(env)[HAIKU].positions
    assert any(f["reason"] == "dormancy" for f in payloads(env, "fill", HAIKU))

    set_ack(0, 5)  # fresh ack: back to normal
    run_cycles(env, 6, start=5, deciders=d)
    assert state_of(env)[HAIKU].positions
    assert ("info", "dormancy_ok") in alert_codes(env)


def test_without_ack_dormancy_starts_from_first_event(env: Env):
    run_cycles(env, 1, deciders=make_deciders())
    run_cycles(env, 1, start=6 * 8, deciders=make_deciders())  # 8 days later, never an ack
    assert ("action", "dormancy_no_entries") in alert_codes(env)


# ---------------------------------------------------------------------------------------------- UNKNOWN orders


def _inject_on_haiku(env: Env):
    return lambda oid: any(
        e["type"] == "intent" and e["payload"]["intent_id"] == oid and e["payload"]["portfolio"] == HAIKU
        for e in Journal(env.paths.journal).iter_events()
    )


def test_unknown_order_resolved_on_next_cycle(env: Env):
    run_cycles(env, 3, deciders=make_deciders(buy_then_hold), fault_injector=_inject_on_haiku(env))
    states = [(p["order_id"], p["state"]) for p in payloads(env, "order_state")]
    haiku_ids = {p["intent_id"] for p in payloads(env, "intent", HAIKU)}
    unknown = [o for o, s in states if s == "UNKNOWN" and o in haiku_ids]
    assert unknown and all((o, "CANCELED") in states for o in unknown)
    assert not payloads(env, "portfolio_frozen")


def test_unknown_order_over_two_cycles_freezes(env: Env, monkeypatch):
    monkeypatch.setattr(SimExecutor, "resolve_unknown", lambda self, oid, ts: False)
    plan = make_deciders(lambda i, s: [action("BTC/EUR")] if i == 0 else None)
    run_cycles(env, 5, deciders=plan, fault_injector=_inject_on_haiku(env))
    fr = payloads(env, "portfolio_frozen", HAIKU)
    assert fr and fr[0]["reason"] == "unknown_order"
    assert {d["reason"] for d in payloads(env, "decision_skipped", HAIKU)} == {"frozen"}


# ---------------------------------------------------------------------------------------------- real LLMDecider, fake client


def test_real_llm_decider_with_dummy_client_and_different_model(tmp_path: Path):
    env = Env(tmp_path, {"ntfy_url": "https://ntfy.example/t"})
    text = json.dumps({"actions": [action("BTC/EUR")], "justification": "test"})
    d = LLMDecider(
        "claude-opus-5-5", OPUS, (4, 20), "0.9",
        client_factory=fake_anthropic_client(text, "claude-opus-4-1"), key_reader=lambda: "dummy-key",
        sleep=lambda s: None,
    )  # fmt: skip
    deciders = {HAIKU: NoKeyDecider("claude-haiku-5-5", HAIKU), SONNET: NoKeyDecider("claude-sonnet-5-5", SONNET), OPUS: d}
    run_cycles(env, 2, deciders=deciders)
    rec = payloads(env, "decision_received", OPUS)
    assert len(rec) == 2 and rec[0]["model_requested"] == "claude-opus-5-5" and rec[0]["model_returned"] == "claude-opus-4-1"
    assert rec[0]["input_tokens"] == 2000 and rec[0]["cost_uusd"] == 2000 * 4 + 300 * 20
    assert ("action", "model_mismatch") in alert_codes(env)
    assert any(str(r.url) == "https://ntfy.example/t" and r.headers["priority"] == "3" for r in env.requests)
    assert any(f["side"] == "buy" for f in payloads(env, "fill", OPUS))


def test_daily_spending_is_computed_from_the_journal(env: Env):
    seen = []

    class Spy(ScriptedDecider):
        def decide(self, snapshot, spent_today_uusd):
            seen.append(spent_today_uusd)
            return super().decide(snapshot, spent_today_uusd)

    d = make_deciders()
    d[HAIKU] = Spy("claude-haiku-5-5", HAIKU, lambda i, s: None)
    run_cycles(env, 3, deciders=d)
    assert seen == [0, 1500, 3000]
