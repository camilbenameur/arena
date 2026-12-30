"""The council v4, the "Trend Council" (docs/SPEC-TREND-COUNCIL.md): the engine decides, the LLMs may only brake, the code
executes. A stub `claude` (no model, no network), the real watcher, synthetic 1-minute candles."""

from __future__ import annotations

import dataclasses
import json
import shutil
import threading
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from arena.ops import dormancy
from arena.perp import benchmarks as B
from arena.perp import trend_council as TC
from arena.perp.agent import INSTRUMENTS
from arena.perp.agent_round import run_intents
from arena.perp.collect import data_root
from arena.perp.council import (
    TREND_KIND,
    CouncilConfigError,
    CouncilsLeague,
    TrendSettings,
    load_council,
    load_councils_league,
)
from arena.perp.lab import backtest as bt
from arena.perp.lab import trend as trend_lab
from arena.perp.ledger import replay
from arena.perp.llm_league import load_llm_league
from arena.perp.margin import leveraged
from arena.perp.market import market_view
from arena.perp.policy import AGGRESSIVE, load_perp_policy
from arena.perp.riskd import PerpIntent
from arena.perp.types import Candle
from tests.test_perp_watcher import PRICES, SPECS, SYMBOLS, T0, World

CONFIG = Path("config/perp-council-trend-1x.toml")  # the live one since axis 10 (the 2x file is the retired record)
COUNCIL = load_council(CONFIG)
NAME = COUNCIL.portfolio
BENCH = COUNCIL.trend.benchmark
DAY = 86_400
ROLES = {
    "the News Watcher": "news_watcher",
    "the Data Controller": "controller",
    "the Risk Advocate": "risk_advocate",
    "the President": "president",
}
BASE = dataclasses.replace(load_llm_league(), cadence_min=0, rounds_per_day=48, models=())
LEAGUE = dataclasses.replace(BASE, councils=CouncilsLeague(True, 4, (COUNCIL,), (), "league-sha"))
SETTINGS = COUNCIL.trend
assert SETTINGS is not None


# ---------------------------------------------------------------------- synthetic data and a stub `claude`


def seed_history(
    w: World, end: int = T0 - 7200, days: int = 16, drift: float = 0.03, drop: dict[str, set[int]] | None = None
) -> None:
    """`days` of 1-minute trade candles ending at `end` (exclusive) on the world's last prices, rising by
    `drift` a day with a little noise (a trend the engine goes long on). `drop`: minutes left out per contract."""
    start = (end // DAY - days) * DAY
    ts = np.arange(start, end, 60)
    for k, (inst, last) in enumerate(PRICES.items()):
        rng = np.random.default_rng(100 + k)
        noise = np.cumsum(rng.normal(0, 0.0004, len(ts)))
        noise -= noise[-1]  # ends on the world's price
        px = last * np.exp(-drift * (end - ts) / DAY + noise)
        cs = [
            Candle(inst, "trade", 60, int(t), int(p), int(p), int(p), int(p), 100_000_000)
            for t, p in zip(ts, px, strict=True)
            if int(t) not in (drop or {}).get(inst, set())
        ]
        w.store.candles("trade", inst, 60).add(cs)


def world(tmp_path: Path, runner=None, league=LEAGUE, **seed) -> World:
    w = World(tmp_path, trend_days=0, llm=league)
    seed_history(w, **seed)
    if runner is not None:
        w.w.trend_runner = runner
    return w


def stub_runner(proposals=None, president=None, fail=(), calls=None):
    """A `claude -p` that answers by role. `proposals`: {role: [(instrument, coefficient, reason)]};
    `president`: the structured output of the President (default: nothing to brake); `fail`: roles without a result."""
    lock = threading.Lock()

    def run(cmd, stdin, env, cwd, timeout):
        system = cmd[cmd.index("--system-prompt") + 1]
        role = next(k for name, k in ROLES.items() if f"## Your role: {name}\n" in system)
        with lock:
            if calls is not None:
                calls.append(role)
        if role in fail:
            return 1, [], "boom"
        if role == "president":
            out = president if president is not None else {"coefficients": [], "validity_h": 4, "justification": "nothing abnormal"}
        else:
            props = [{"instrument": i, "coefficient": c, "reason": r} for i, c, r in (proposals or {}).get(role, [])]
            out = {"proposals": props, "resume": "nothing abnormal" if not props else "brake proposed"}
        ev = {"type": "result", "subtype": "success", "is_error": False, "structured_output": out,
              "total_cost_usd": 0.004, "num_turns": 1, "usage": {"input_tokens": 10, "output_tokens": 5}}  # fmt: skip
        return 0, [json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}}), json.dumps(ev)], ""

    return run


def pres(*items, validity=4):
    return {"coefficients": [{"instrument": i, "coefficient": c, "reason": r} for i, c, r in items],
            "validity_h": validity, "justification": "president's decision"}  # fmt: skip


def bar0(w):
    """The first tick after the bar close at T0, outside the guard of the spot league (HH:00 to HH:05)."""
    w.advance(T0 + 420)
    return w.w.tick(T0 + 420)


def evs(w, type_):
    return [e for e in w.events(type_)]


def fills(w, name):
    return {e["payload"]["instrument"]: e["payload"]["qty"] for e in w.events("perp_fill") if e["payload"]["portfolio"] == name}


# ---------------------------------------------------------------------- the engine, live


def test_live_engine_equals_the_bench_targets_on_the_same_bars(tmp_path):
    w = world(tmp_path)
    data = bt.load(data_root(w.var))
    full = trend_lab.targets(data, TC.ENGINE_PARAMS)
    rows, _ = trend_lab.bar_weights(data, TC.ENGINE_PARAMS)
    assert data.ts[rows[-1]] == T0 - 60  # the bars close at 03:59, 07:59, ..., 23:59
    names = list(data.instruments)
    nonzero = 0
    for back in (0, 1, 5, 12):  # the last bar and earlier ones: the live path reads only what was closed then
        end = T0 - back * 14_400
        live = TC.engine_target(w.store, end + 120)
        assert (live.end_ts, live.bar_ts) == (end, end - 60)
        row = full[int(np.searchsorted(data.ts, end - 60))]
        for j, inst in enumerate(names):
            assert live.target_bp[inst] == round(float(row[j]) * 10_000), (back, inst)
            nonzero += live.target_bp[inst] != 0
    assert nonzero > 10  # the fixture does produce positions
    assert all(abs(t) <= 40_000 for t in live.target_bp.values())  # the cap 2 x the scale 2
    assert TC.params_sha256() == TC.params_sha256(trend_lab.TrendParams(scale=2.0))
    assert TC.ENGINE_PARAMS == dataclasses.replace(trend_lab.FROZEN, scale=2.0)  # the frozen engine, only scaled


def test_the_1x_engine_is_the_frozen_engine_at_half_the_weights_and_the_2x_one_is_kept(tmp_path):
    w = world(tmp_path)
    one = TC.engine_target(w.store, T0 + 120, TC.engine_params(COUNCIL))
    two = TC.engine_target(w.store, T0 + 120)  # the default stays the first council's 2x
    assert (one.scale, two.scale) == ("1.0", "2.0") and TC.ENGINE_PARAMS_1X.scale == 1.0
    assert any(two.target_bp.values()) and all(abs(2 * one.target_bp[i] - two.target_bp[i]) <= 1 for i in one.target_bp)
    assert all(abs(t) <= 20_000 for t in one.target_bp.values())  # the cap 2 x the scale 1
    assert one.payload(NAME)["scale"] == "1.0" and two.payload(NAME)["scale"] == "2.0"
    assert TC.EngineTarget.from_payload(one.payload(NAME)).scale == "1.0"
    old = {k: v for k, v in one.payload(NAME).items() if k != "scale"}  # a journal event written before axis 10
    assert TC.EngineTarget.from_payload(old).scale == "2.0"


def test_a_contract_with_too_many_missing_minutes_keeps_its_position(tmp_path):
    gap = {"PF_XRPUSD": {t for t in range(T0 - 7200 - 5 * 3600, T0 - 7200 - 3600 - 60, 60)}}  # 4 h = 17% of 24 h
    w = world(tmp_path, drop=gap)
    t = TC.engine_target(w.store, T0 + 120)
    assert set(t.held) == {"PF_XRPUSD"} and t.missing_pct["PF_XRPUSD"] > 5
    ok = TC.engine_target(world(tmp_path / "b").store, T0 + 120)
    assert ok.held == {} and max(ok.missing_pct.values()) == 0
    actions = TC.plan_actions(TC.final_targets(t.target_bp, {}), {}, t.held, SETTINGS)
    assert "PF_XRPUSD" not in {a["instrument"] for a in actions}  # held: no order at all, whatever the target


def test_a_short_history_fails_closed_and_is_journaled(tmp_path):
    w = world(tmp_path, days=5)
    with pytest.raises(TC.EngineError):
        TC.engine_target(w.store, T0 + 120)
    rep = bar0(w)
    ev = w.events("trend_engine_target")
    assert {e["payload"]["portfolio"] for e in ev} == {NAME, BENCH} and all(e["payload"]["status"] == "error" for e in ev)
    assert any("trend engine" in p for p in rep.problems)
    assert not [e for e in w.events("perp_fill") if e["payload"]["portfolio"] in (NAME, BENCH)]  # no engine, no order
    assert any(e["payload"].get("code") == "perp_trend_engine_failed" for e in w.events("alert"))
    assert not w.events("agent_decision")


# ---------------------------------------------------------------------- coefficients and orders


def test_a_coefficient_can_only_lower_an_exposure_never_raise_or_invert_it():
    for target in range(-40_000, 40_001, 997):
        for halves in range(-3, 6):
            f = TC.apply_coefficient(target, halves)
            assert abs(f) <= abs(target) and f * target >= 0  # never farther from 0, never the other side
            assert (halves >= 2) == (f == target) or target == 0 or halves < 2
    assert TC.apply_coefficient(1000, 1) == 500 and TC.apply_coefficient(-1000, 0) == 0
    assert TC.apply_coefficient(1000, 2) == 1000 and TC.apply_coefficient(1000, 9) == 1000  # clamped at 1
    brakes = {"PF_XBTUSD": TC.Brake(1, 9, "x")}
    final = TC.final_targets({"PF_XBTUSD": -8000, "PF_ETHUSD": 3000}, brakes)
    assert final == {"PF_XBTUSD": -4000, "PF_ETHUSD": 3000}


def test_the_president_cannot_send_a_coefficient_above_1_nor_a_negative_one_nor_one_without_a_reason():
    for bad in (1.5, 2, -1, -0.5, 0.3, "0.5", True, None):
        d, err = TC.parse_president(pres(("PF_XBTUSD", bad, "reason")))
        assert err is None and d["halves"] == {}  # the item is dropped: the contract keeps 1
    d, _ = TC.parse_president(pres(("PF_XBTUSD", 0.5, ""), ("PF_ETHUSD", 0, "maintenance announced")))
    assert d["halves"] == {"PF_ETHUSD": (0, "maintenance announced")}
    d, _ = TC.parse_president(pres(("PF_XBTUSD", 1, "")))
    assert d["halves"] == {"PF_XBTUSD": (2, "")}
    assert TC.parse_president({"coefficients": [], "validity_h": 9, "justification": ""})[0] is None
    assert TC.parse_president("not JSON")[0] is None
    assert TC.parse_president({"coefficients": [], "validity_h": 4, "justification": "", "x": 1})[0] is None
    # a member can only propose a brake (0 or 0.5), never 1
    p, _ = TC.parse_proposals({"proposals": [{"instrument": "PF_XBTUSD", "coefficient": 1, "reason": "x"}], "resume": "r"})
    assert p["proposals"] == []


def test_rebalance_band_is_five_percent_of_the_equity():
    s = SETTINGS
    assert s.rebalance_band_bp == 500
    assert TC.plan_actions({"PF_XBTUSD": 10_000}, {"PF_XBTUSD": 9_500}, {}, s) == []  # exactly 5%: no order
    a = TC.plan_actions({"PF_XBTUSD": 10_000}, {"PF_XBTUSD": 9_499}, {}, s)
    assert [(x["action"], x["size_pct"]) for x in a] == [("open_long", Decimal("5.01"))]  # the missing 501 bp
    # in: open the difference, out: reduce by the part of the position, zero: close, other side: close then open
    final = {"PF_XBTUSD": 20_000, "PF_ETHUSD": -10_000, "PF_SOLUSD": 0, "PF_XRPUSD": 4_000, "PF_LINKUSD": -6_000, "PF_LTCUSD": 0}
    cur = {"PF_XBTUSD": 8_000, "PF_ETHUSD": -20_000, "PF_SOLUSD": 700, "PF_XRPUSD": 0, "PF_LINKUSD": 7_000}
    acts = TC.plan_actions(final, cur, {}, s)
    assert [(a["instrument"], a["action"]) for a in acts] == [
        ("PF_ETHUSD", "reduce"), ("PF_SOLUSD", "close"), ("PF_LINKUSD", "close"),  # the exits first
        ("PF_XBTUSD", "open_long"), ("PF_XRPUSD", "open_long"), ("PF_LINKUSD", "open_short"),
    ]  # fmt: skip
    by = {(a["instrument"], a["action"]): a for a in acts}
    assert by["PF_ETHUSD", "reduce"]["size_pct"] == 50  # half of the position goes
    assert by["PF_XBTUSD", "open_long"]["size_pct"] == 120 and by["PF_LINKUSD", "open_short"]["size_pct"] == 60
    e = by["PF_XBTUSD", "open_long"]  # every entry carries the 5% stop and the measured expected move
    assert e["stop_pct"] == 5 and e["expected_move_pct"] == Decimal("2.47") and e["horizon_h"] == 168
    assert all("stop_pct" not in a for a in acts if a["action"] in ("close", "reduce"))


# ---------------------------------------------------------------------- the decider: the veto council


def decider(w, kind="bar", prior=None, veto=True, runner=None, exposure=None, engine=None, now=T0 + 120):
    eng = engine or TC.engine_target(w.store, now, TC.engine_params(COUNCIL))
    exp = exposure if exposure is not None else {}
    return TC.TrendDecider(
        COUNCIL, w.var / "claude-empty", eng, now, lambda: exp, kind=kind, prior=prior or {}, veto=veto,
        runner=runner or stub_runner(), max_budget_usd="0.40",
    ), eng  # fmt: skip


def decide(tmp_path, d):
    out = tmp_path / "rd"
    (out / "members").mkdir(parents=True, exist_ok=True)
    (out / "round.json").write_text("{}")
    return d.decide(out, {"time_utc": 1})


def final_of(res):
    t = res.extra["trend"]
    return t["final_bp"], t["coefficients"]


def test_the_veto_halves_or_zeroes_a_target_and_the_orders_follow(tmp_path):
    w = world(tmp_path)
    president = pres(("PF_XBTUSD", 0.5, "maintenance announced on the contract"), ("PF_ETHUSD", 0, "prices inconsistent between sources"))
    d, eng = decider(w, runner=stub_runner(president=president))
    res = decide(tmp_path, d)
    final, coeffs = final_of(res)
    assert final["PF_XBTUSD"] == TC.apply_coefficient(eng.target_bp["PF_XBTUSD"], 1) and final["PF_ETHUSD"] == 0
    assert coeffs["PF_XBTUSD"]["c"] == "0.5" and coeffs["PF_ETHUSD"]["why"] == "prices inconsistent between sources"
    assert coeffs["PF_ETHUSD"]["until_ts"] == T0 + 120 + 4 * 3600 or coeffs["PF_ETHUSD"]["until_ts"] == T0 + 14_400
    opened = {a["instrument"]: a for a in res.decision["actions"]}
    assert opened["PF_XBTUSD"]["size_pct"] * 100 == abs(final["PF_XBTUSD"])  # from flat: the final target
    assert "PF_ETHUSD" not in opened  # a zero target with no position: nothing to do
    for inst, t in eng.target_bp.items():  # no final target is farther from 0 than the engine's, none on the other side
        assert abs(final[inst]) <= abs(t) and final[inst] * t >= 0
    assert res.cost_uusd == 4 * 4000 and len(res.council) == 3  # three members and the President, 0.004 $ each


def test_any_failure_of_the_council_leaves_every_coefficient_at_1(tmp_path):
    w = world(tmp_path)
    _, eng = decider(w)
    proposals = {"news_watcher": [("PF_XBTUSD", 0, "announcement")]}
    for fail in (("president",), ("president", "news_watcher", "controller", "risk_advocate")):
        d, _ = decider(w, runner=stub_runner(proposals, pres(("PF_XBTUSD", 0, "x")), fail=fail))
        res = decide(tmp_path, d)
        final, coeffs = final_of(res)
        assert coeffs == {} and final == TC.final_targets(eng.target_bp, {})  # the engine alone
        assert res.extra["trend"]["president_ok"] is False and res.extra["trend"]["president_error"]
    # an invalid President output (not the schema): same
    d, _ = decider(w, runner=stub_runner(president={"coefficients": "all at zero", "validity_h": 4, "justification": ""}))
    assert final_of(decide(tmp_path, d))[1] == {}
    # a member that fails is left out, the President still decides
    d, _ = decider(w, runner=stub_runner(president=pres(("PF_SOLUSD", 0.5, "Kraken announcement")), fail=("controller",)))
    res = decide(tmp_path, d)
    assert res.extra["council"]["members_failed"] == ["controller"] and "PF_SOLUSD" in final_of(res)[1]
    # a crash of the runner itself
    def boom(*a):
        raise OSError("no cli")
    d, _ = decider(w, runner=boom)
    assert final_of(decide(tmp_path, d))[1] == {}


def test_nothing_to_brake_means_no_llm_call(tmp_path):
    w = world(tmp_path)
    flat = TC.EngineTarget(T0 - 60, T0, dict.fromkeys(INSTRUMENTS, 0), {}, {}, {}, {})
    calls: list[str] = []
    d, _ = decider(w, engine=flat, runner=stub_runner(calls=calls))
    res = decide(tmp_path, d)
    assert calls == [] and res.cost_uusd == 0 and res.extra["trend"]["council_off"] == "nothing_to_brake"
    assert res.decision["actions"] == []
    d, _ = decider(w, veto=False, runner=stub_runner(calls=calls))
    res = decide(tmp_path, d)
    assert calls == [] and res.decision["actions"]  # veto off (budget, league): the engine alone still trades


def test_a_veto_round_only_lowers_and_a_restoration_lifts_expired_brakes(tmp_path):
    w = world(tmp_path)
    now = T0 + 3600
    prior = {"PF_XBTUSD": TC.Brake(0, now + 3600, "contrat en maintenance"), "PF_ETHUSD": TC.Brake(1, now + 3600, "announcement"),
             "PF_SOLUSD": TC.Brake(1, now - 10, "expired")}  # fmt: skip
    # the President wants XBT back at 1, ETH at 0.5 (not lower), SOL at 0 (lower than 1: the new brake counts)
    president = pres(("PF_XBTUSD", 1, ""), ("PF_ETHUSD", 0.5, "x"), ("PF_LTCUSD", 0, "nouvel incident"))
    d, eng = decider(w, kind="veto", prior=prior, now=now, runner=stub_runner(president=president))
    res = decide(tmp_path, d)
    c = final_of(res)[1]
    assert c["PF_XBTUSD"]["c"] == "0" and c["PF_ETHUSD"]["c"] == "0.5" and c["PF_LTCUSD"]["c"] == "0"
    assert "PF_SOLUSD" not in c  # its validity ended: back to 1
    assert res.extra["trend"]["final_bp"]["PF_XBTUSD"] == 0  # a veto round can never raise what was braked
    # when the President fails in a veto round, the coefficients in force stay
    d, _ = decider(w, kind="veto", prior=prior, now=now, runner=stub_runner(fail=("president",)))
    assert set(final_of(decide(tmp_path, d))[1]) == {"PF_XBTUSD", "PF_ETHUSD"}
    # restoration: no LLM, the expired brake is lifted, the valid ones stay
    calls: list[str] = []
    d, _ = decider(w, kind="restoration", prior=prior, now=now, veto=False, runner=stub_runner(calls=calls))
    res = decide(tmp_path, d)
    assert calls == [] and set(final_of(res)[1]) == {"PF_XBTUSD", "PF_ETHUSD"}


def test_the_prompts_are_neutral_and_hashed():
    text = " ".join(TC.member_prompt(m) for m in TC.MEMBERS).lower()
    for banned in ("double the stake", "double your", "target ×2", "aggress"):
        assert banned not in text
    assert "brake" in text and "coefficient" in text and "can neither increase a target" in text
    assert len({TC.member_sha256(m) for m in TC.MEMBERS}) == 4 and len(TC.prompts_sha256()) == 64


# ---------------------------------------------------------------------- the rounds


def test_a_bar_round_journals_the_engine_first_then_trades_the_council_and_its_shadow_alike(tmp_path):
    calls: list[str] = []
    w = world(tmp_path, runner=stub_runner(calls=calls))
    rep = bar0(w)
    assert not rep.problems, rep.problems
    assert f"trend:bar:{T0}" in rep.rounds and sorted(calls) == ["controller", "news_watcher", "president", "risk_advocate"]
    ev = w.w.journal.events()
    kinds = [e["type"] for e in ev]
    eng = [e for e in ev if e["type"] == "trend_engine_target"]
    assert {e["payload"]["portfolio"] for e in eng} == {NAME, BENCH}
    p = eng[0]["payload"]
    assert p["bar_end_ts"] == T0 and p["bar_ts"] == T0 - 60 and p["engine_version"] and len(p["params_sha256"]) == 64
    assert set(p["targets_bp"]) == set(SYMBOLS) and set(p["z"]) == set(SYMBOLS) and p["scale"] == "1.0"
    assert p["params_sha256"] == TC.params_sha256(trend_lab.TrendParams(scale=1.0)) != TC.params_sha256()  # axis 10: 1x, not 2x
    assert kinds.index("trend_engine_target") < kinds.index("council_opinion") < kinds.index("agent_decision")
    states = replay(ev)
    assert set(states[NAME].positions) == set(states[BENCH].positions) and states[NAME].positions
    assert fills(w, NAME) == fills(w, BENCH)  # all coefficients 1: the shadow trades exactly like the council
    for pf in (NAME, BENCH):
        assert all(p.stop_uusd is not None for p in states[pf].positions.values()) and states[pf].invariant_ok()
        assert all(e["payload"]["status"] == "filled" for e in w.events("perp_execution") if e["payload"]["portfolio"] == pf)
    # the council's decision carries the engine's numbers and its (empty) coefficients
    dec = [e["payload"] for e in ev if e["type"] == "agent_decision"][0]
    assert dec["portfolio"] == NAME and dec["trend"]["kind"] == "bar" and dec["trend"]["coefficients"] == {}
    assert dec["trend"]["targets_bp"] == p["targets_bp"] and dec["parsed"]["actions"]
    assert dec["council"]["president_model"] == "claude-opus-5-5" and dec["council"]["prompts_version"] == "v4"
    # the second tick of the same bar does nothing, and the 10-minute cadence plays no round for the council
    n = len(w.events())
    w.advance(T0 + 900)
    rep2 = w.w.tick(T0 + 900)
    assert not any(r.startswith("trend") for r in rep2.rounds) and len([e for e in w.events("agent_decision")]) == 1
    assert len(w.events("trend_engine_target")) == len(eng) and len(w.events()) > n


def test_the_shadow_follows_the_engine_when_the_council_brakes(tmp_path):
    president = pres(("PF_XBTUSD", 0, "contract in maintenance announced by Kraken"), ("PF_SOLUSD", 0.5, "macro release within the hour"))
    w = world(tmp_path, runner=stub_runner(president=president))
    bar0(w)
    c, b = fills(w, NAME), fills(w, BENCH)
    assert "PF_XBTUSD" not in c and "PF_XBTUSD" in b  # braked to zero: the council holds nothing, the shadow does
    assert abs(c["PF_SOLUSD"]) < abs(b["PF_SOLUSD"]) and c["PF_SOLUSD"] * b["PF_SOLUSD"] > 0
    assert abs(c["PF_ETHUSD"] - b["PF_ETHUSD"]) <= abs(b["PF_ETHUSD"]) // 50  # same target (the fees of XBT differ)
    dec = [e["payload"] for e in w.events("agent_decision")][0]["trend"]
    assert dec["coefficients"]["PF_XBTUSD"]["c"] == "0" and dec["president_ok"]


def test_the_council_is_not_a_generic_player_and_the_shadow_is_leveraged():
    assert [m.portfolio for m in LEAGUE.players] == [] and [c.portfolio for c in LEAGUE.trend_councils] == [NAME]
    assert leveraged(BENCH) and leveraged(NAME) and BENCH not in B.ALL


def test_the_halted_council_is_skipped(tmp_path):
    w = world(tmp_path, runner=stub_runner())
    bar0(w)
    w.w.sim.append_event("portfolio_halted", {"portfolio": NAME, "reason": "drawdown", "until_ts": 0}, T0 + 130)
    seed_history(w, end=T0 + 14_400 - 60)  # the data of the next bar are there
    w.advance(T0 + 14_400 + 420)
    w.w.tick(T0 + 14_400 + 420)
    assert any(e["payload"]["portfolio"] == NAME and e["payload"]["reason"] == "halted" for e in w.events("perp_llm_skipped"))


@pytest.mark.parametrize(("absent_s", "blocked"), [(7 * DAY - 1, False), (7 * DAY, True)])
def test_the_council_and_its_shadow_open_nothing_once_the_operator_is_absent_for_7_days(tmp_path, absent_s, blocked):
    w = world(tmp_path, runner=stub_runner())
    dormancy.write_ack(w.spot, T0 + 420 - absent_s)
    bar0(w)
    verdicts = [e["payload"] for e in w.events("perp_verdict") if e["payload"]["portfolio"] in (NAME, BENCH)]
    assert {v["portfolio"] for v in verdicts} == {NAME, BENCH}
    assert all(("KILL_SWITCH" in v["reasons"]) is blocked for v in verdicts)
    assert all(bool(fills(w, pf)) is not blocked for pf in (NAME, BENCH))


def test_an_engine_failure_keeps_the_open_positions_and_sends_no_order(tmp_path):
    w = world(tmp_path, runner=stub_runner())
    bar0(w)
    before = {pf: replay(w.events())[pf].positions for pf in (NAME, BENCH)}
    assert before[NAME] and before[BENCH]
    shutil.rmtree(w.store.root / "candles" / "trade" / "PF_LTCUSD")  # the next bar cannot be computed
    n = len(w.events("perp_fill"))
    w.advance(T0 + 14_400 + 420)
    rep = w.w.tick(T0 + 14_400 + 420)
    last = {e["payload"]["portfolio"]: e["payload"]["status"] for e in w.events("trend_engine_target")}
    assert last == {NAME: "error", BENCH: "error"} and any("trend engine" in p for p in rep.problems)
    assert [e["payload"]["portfolio"] for e in w.events("perp_fill")[n:] if e["payload"]["portfolio"] in before] == []
    assert {pf: replay(w.events())[pf].positions for pf in before} == before
    assert any(e["payload"]["code"] == "perp_trend_engine_failed" for e in w.events("alert"))


@pytest.mark.parametrize("during", [None, "_kill_and_dormancy", "write_equity"])
def test_a_council_resumed_after_its_halt_is_not_halted_again_and_may_trade(tmp_path, monkeypatch, during):
    """`during`: the operator resumes while a tick runs, just before this step of it (None: between two ticks)."""
    import arena.perp.council as C

    w = World(tmp_path, trend_days=0, llm=LEAGUE)
    w.w.trend_runner = stub_runner()
    w.w.sim.open_portfolio(NAME, "council", T0 + 100)
    w.w.tick(T0 + 120)
    quote, fx = (70_000_000_000, 70_001_000_000), (1_100_000, 1_100_100)
    w.w.sim.market_order("big", NAME, "PF_XBTUSD", 3_000_000, quote, fx, T0 + 130, marks=PRICES)
    w.w.sim.set_conditional(NAME, "PF_XBTUSD", "stop", 10_000_000_000, T0 + 130)
    w.advance(T0 + 420, dict(PRICES, PF_XBTUSD=PRICES["PF_XBTUSD"] * 65 // 100))  # about -67 %: over the 60 % halt
    w.w.tick(T0 + 420)
    acc = replay(w.events())[NAME]
    assert acc.halted and not acc.positions

    def resume(ts):
        with monkeypatch.context() as m:
            m.setattr(C.time, "time", lambda: ts)
            assert C.main(["resume", "--portfolio", NAME, "--var", str(w.var)]) == 0

    resumed_at = 500 if during is None else 722
    if during is None:
        resume(T0 + resumed_at)
    else:
        owner = w.w.sim if during == "write_equity" else w.w
        step = getattr(owner, during)

        def resumed_first(*args, **kw):
            if not w.events("portfolio_resumed"):
                resume(T0 + resumed_at)
            return step(*args, **kw)

        monkeypatch.setattr(owner, during, resumed_first)
    w.advance(T0 + 720)
    w.w.tick(T0 + 720)
    changes = [(e["type"], e["ts"] - T0) for e in w.events() if e["type"] in ("portfolio_halted", "portfolio_resumed")]
    assert changes == [("portfolio_halted", 420), ("portfolio_resumed", resumed_at)]
    view = market_view(w.store, SYMBOLS, T0 + 720)
    entry = PerpIntent(intent_id="i", portfolio=NAME, ts=T0 + 720, instrument="PF_XBTUSD", action="open_long",
                       size_bp=5_000, stop_bp=500, horizon_h=168, expected_move_bp=247)  # fmt: skip
    run_intents(w.w.sim, NAME, [entry], view, SPECS, COUNCIL.policy, T0 + 720, False)
    assert w.events("perp_verdict")[-1]["payload"]["approved"] is True, w.events("perp_verdict")[-1]


def test_riskd_refusal_for_size_retries_smaller_in_a_bounded_loop(tmp_path):
    w = world(tmp_path)
    sim = w.w.sim
    sim.open_portfolio(NAME, "council", T0 + 100)
    tight = dataclasses.replace(COUNCIL.policy, max_trade_loss_bp=1500)  # a 4x entry with a 5% stop loses ~24%
    view = market_view(w.store, SYMBOLS, T0 + 120)

    def intent(k, **kw):
        base = dict(intent_id=f"i{k}", portfolio=NAME, ts=T0 + 120, instrument="PF_XBTUSD", action="open_long",
                    size_bp=40_000, stop_bp=500, horizon_h=168, expected_move_bp=247)  # fmt: skip
        return PerpIntent(**{**base, **kw})

    run_intents(sim, NAME, [intent(1)], view, SPECS, tight, T0 + 120, False, shrink=True)
    vs = [e["payload"] for e in w.events("perp_verdict")]
    assert [v["approved"] for v in vs] == [False] * (len(vs) - 1) + [True] and len(vs) > 1
    assert all(v["reasons"] == ["MAX_TRADE_LOSS"] for v in vs[:-1]) and all(v["retry_of"] == "i1" for v in vs[1:])
    sizes = [40_000] + [v["size_bp"] for v in vs[1:]]
    assert sizes == sorted(sizes, reverse=True) and sizes[-1] == 40_000 * 3**(len(vs) - 1) // 4**(len(vs) - 1)
    ex = [e["payload"] for e in w.events("perp_execution")]
    assert len(ex) == 1 and ex[0]["status"] == "filled" and ex[0]["intent_id"] == vs[-1]["intent_id"]
    pos = replay(w.w.journal.events())[NAME].positions["PF_XBTUSD"]
    assert pos.stop_uusd is not None
    # without `shrink`, the same entry is simply refused, once
    sim.open_portfolio("council-perp:b", "council", T0 + 100)
    n = len(w.events("perp_verdict"))
    run_intents(sim, "council-perp:b", [intent(2, portfolio="council-perp:b")], view, SPECS, tight, T0 + 120, False)
    assert len(w.events("perp_verdict")) == n + 1 and len(w.events("perp_execution")) == 1
    # a refusal that a smaller size cannot cure (the edge rule) is never retried
    n = len(w.events("perp_verdict"))
    run_intents(sim, NAME, [intent(3, expected_move_bp=20)], view, SPECS, COUNCIL.policy, T0 + 120, False, shrink=True)
    assert len(w.events("perp_verdict")) == n + 1 and "EDGE_TOO_SMALL" in w.events("perp_verdict")[-1]["payload"]["reasons"]
    # the loop is bounded: a refusal that every size meets stops after SHRINK_TRIES tries
    frozen = dataclasses.replace(COUNCIL.policy, max_trade_loss_bp=100)
    sim.open_portfolio("council-perp:c", "council", T0 + 100)
    n = len(w.events("perp_verdict"))
    run_intents(sim, "council-perp:c", [intent(4, portfolio="council-perp:c")], view, SPECS, frozen, T0 + 120, False, shrink=True)
    assert len(w.events("perp_verdict")) - n <= 1 + 8


def test_the_edge_rule_passes_the_engines_measured_move_and_the_aggressive_policy_is_the_v4_one(tmp_path):
    p = COUNCIL.policy
    assert p.profile == AGGRESSIVE and p.max_order_bp == 40_000 and p.max_leverage_bp == 100_000
    assert (p.max_trade_loss_bp, p.drawdown_halt_bp, p.max_opens_per_day, p.min_interval_same_open_s) == (2500, 6000, 48, 0)
    assert p.max_open_risk_bp < p.drawdown_halt_bp
    # an entry of the engine, as the code builds it, passes the edge rule at the measured move
    w = world(tmp_path)
    w.w.sim.open_portfolio(NAME, "council", T0 + 100)
    view = market_view(w.store, SYMBOLS, T0 + 120)
    act = TC.plan_actions({"PF_XBTUSD": 20_000}, {}, {}, SETTINGS)
    _, err, intents = __import__("arena.perp.agent", fromlist=["parse_decision"]).parse_decision(
        {"actions": act, "justification": "x"}, NAME, 1, T0 + 120, max_size_pct=400, max_actions=12)
    assert err is None and intents[0].expected_move_bp == 247 and intents[0].stop_bp == 500
    run_intents(w.w.sim, NAME, intents, view, SPECS, p, T0 + 120, False)
    assert w.events("perp_verdict")[-1]["payload"]["approved"] is True


# ---------------------------------------------------------------------- the cadence


def test_due_at_bar_close_only_and_ignores_the_ten_minute_cadence(tmp_path):
    cadenced = dataclasses.replace(LEAGUE, cadence_min=10)
    w = world(tmp_path, runner=stub_runner(), league=cadenced)
    assert TC.bar_close(T0 + 119) == T0 and TC.bar_close(T0 - 1) == T0 - 14_400 and TC.bar_close(T0 + 14_399) == T0
    assert not TC.bar_played(w.w.journal.events(), NAME, T0)
    bar0(w)
    assert TC.bar_played(w.w.journal.events(), NAME, T0) and not TC.bar_played(w.w.journal.events(), NAME, T0 + 14_400)
    for k in range(1, 6):  # an hour of ticks: no more round (10 minutes would have called a model again)
        w.advance(T0 + 420 + 600 * k)
        assert not any(r.startswith("trend") for r in w.w.tick(T0 + 420 + 600 * k).rounds)
    assert len(w.events("agent_decision")) == 1
    seed_history(w, end=T0 + 14_400 - 60)  # the next bar: its candles
    w.advance(T0 + 14_400 + 420)
    rep = w.w.tick(T0 + 14_400 + 420)
    assert f"trend:bar:{T0 + 14_400}" in rep.rounds and len(w.events("agent_decision")) == 2


def test_a_market_move_of_two_percent_calls_a_veto_round_that_can_only_brake(tmp_path):
    calls: list[str] = []
    w = world(tmp_path, runner=stub_runner(calls=calls))
    bar0(w)
    before = fills(w, NAME)
    calls.clear()
    w.advance(T0 + 3600)
    assert not any(r.startswith("trend") for r in w.w.tick(T0 + 3600).rounds)  # a quiet hour: no round
    t1 = T0 + 3600 + 900
    crash = {s: p * 97 // 100 for s, p in PRICES.items()}  # -3% within the hour
    w.advance(t1, crash)
    president = pres(("PF_XBTUSD", 0.5, "3% move in one hour on the contract"))
    w.w.trend_runner = stub_runner(president=president, calls=calls)
    rep = w.w.tick(t1)
    assert any(r.startswith("trend:veto") for r in rep.rounds), rep.rounds
    assert sorted(calls) == ["controller", "news_watcher", "president", "risk_advocate"]
    dec = [e["payload"] for e in w.events("agent_decision")][-1]
    assert dec["kind"] == "veto" and dec["trend"]["coefficients"]["PF_XBTUSD"]["c"] == "0.5"
    assert dec["trend"]["targets_bp"] == [e["payload"] for e in w.events("trend_engine_target")][0]["targets_bp"]
    assert before  # the bar's targets are the same: a veto round recomputes nothing
    bench = [e for e in w.events("perp_fill") if e["payload"]["portfolio"] == BENCH]
    assert all(e["ts"] <= T0 + 500 for e in bench)  # the shadow plays the bars only


def test_the_brake_of_a_short_event_is_lifted_by_a_restoration_round_without_llm(tmp_path):
    president = pres(("PF_XBTUSD", 0, "maintenance announced from 14:00 to 15:00"), validity=1)
    w = world(tmp_path, runner=stub_runner(president=president))
    bar0(w)
    assert not TC.expired_brakes(w.w.journal.events(), NAME, T0 + 3000)
    assert TC.expired_brakes(w.w.journal.events(), NAME, T0 + 4200)
    calls: list[str] = []
    w.w.trend_runner = stub_runner(calls=calls)
    w.advance(T0 + 4200)
    rep = w.w.tick(T0 + 4200)
    assert f"trend:restoration:{T0}" in rep.rounds and calls == []
    dec = [e["payload"] for e in w.events("agent_decision")][-1]
    assert dec["kind"] == "restoration" and dec["trend"]["coefficients"] == {}
    assert "PF_XBTUSD" in fills(w, NAME)  # the engine reopens what the brake had closed (or never opened)
    assert not TC.expired_brakes(w.w.journal.events(), NAME, T0 + 4800)


# ---------------------------------------------------------------------- configuration


def test_the_v4_config_is_valid_strict_and_the_old_councils_still_load(tmp_path):
    assert COUNCIL.kind == TREND_KIND and COUNCIL.enabled and COUNCIL.daily_budget_uusd == 5_000_000
    assert COUNCIL.model == "claude-haiku-5-5" and COUNCIL.president_model == "claude-opus-5-5"
    assert isinstance(SETTINGS, TrendSettings) and SETTINGS.expected_move_bp == 247 and "TRAIN" in SETTINGS.expected_move_source
    league = load_councils_league()
    assert league.enabled and [c.portfolio for c in league.councils] == [NAME] and league.errors == ()
    old = load_council(Path("config/perp-council.toml"))
    assert old.kind == "council-v3" and old.trend is None and load_council(Path("config/perp-council-opus.toml")).trend is None
    raw = CONFIG.read_text()
    for old_s, new_s in (
        ('president_model = "claude-opus-5-5"', 'president_model = "claude-haiku-5-5"'),
        ("rebalance_band_bp = 500", "rebalance_band_bp = 5"),
        ('stop_pct = "5"', "stop_pct = 5"),
        ("expected_move_bp = 247", "expected_move_bp = 0"),
        ("horizon_h = 168", "horizon_h = 400"),
        ('kind = "trend-v4"', 'kind = "other"'),
        ('benchmark = "benchmark-perp:trend-engine-1x"', 'benchmark = "benchmark-perp:x"'),
        ('engine_scale = "1.0"', 'engine_scale = "3.0"'),
        ("horizon_h = 168", "x = 1"),
    ):
        f = tmp_path / "c.toml"
        f.write_text(raw.replace(old_s, new_s, 1))
        with pytest.raises(CouncilConfigError):
            load_council(f)
    # a v3 file with the v4 keys, or a v4 file with the v3 shape, is refused
    f.write_text(Path("config/perp-council.toml").read_text() + '\nbenchmark = "x"\n')
    with pytest.raises(CouncilConfigError):
        load_council(f)
    pol = Path("config/policy-perp-council-trend-1x.toml").read_text()
    assert load_perp_policy(Path("config/policy-perp-council-trend-1x.toml"), profile=AGGRESSIVE).sha256
    assert "TRAIN" in pol and "MEASURED" in pol


# ---------------------------------------------------------------------- the site


def test_the_site_shows_the_council_its_shadow_and_each_round_line(tmp_path):
    import re

    from arena.risk.policy import load_policy
    from arena.site import build
    from tests.test_site import ROOT, synthetic_journal
    from tests.test_site import _cfg as _config

    president = pres(("PF_XBTUSD", 0.5, "maintenance announcement on the contract"))
    w = world(tmp_path, runner=stub_runner(president=president))
    bar0(w)
    w.advance(T0 + 1200)
    w.w.tick(T0 + 1200)
    spot = synthetic_journal(tmp_path / "var" / "journal" / "events.jsonl")
    out = tmp_path / "site"
    build(spot.path, out, config=_config(), policy=load_policy(ROOT / "config" / "policy.toml"),
          now_ts=T0 + 1500, public=True, root_path="/arena/", perp_journal=w.var / "journal" / "events.jsonl")  # fmt: skip

    def clean(h: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace(" ", " ").replace("\xa0", " ")

    html = (out / "councils.html").read_text(encoding="utf-8")
    assert "Trend Council" in clean(html) and "Benchmark engine only" in clean(html) and "council-perp-trend-1x.html" in html
    page = (out / "councils" / "council-perp-trend-1x.html").read_text(encoding="utf-8")
    ptxt = clean(page)
    assert "target: 1%/day · realized:" in ptxt
    assert "Engine targets" in ptxt and "Council coefficients" in ptxt and "Orders" in ptxt
    assert "BTC ×0.5" in ptxt and "maintenance announcement on the contract" in ptxt and "The News Watcher" in ptxt
    assert "4 h bar close" in ptxt
    assert (out / "councils" / "benchmark-perp-trend-engine-1x.html").exists()
    derivatives = (out / "derivatives.html").read_text(encoding="utf-8")
    assert "trend-engine" not in derivatives and "Benchmark engine only" not in derivatives  # a benchmark of the councils' league only


# ---------------------------------------------------------------------- audit fixes (council audit §4)
def timed_runner(timeouts, **kw):
    inner = stub_runner(**kw)

    def run(cmd, stdin, env, cwd, timeout):
        timeouts.append(timeout)
        return inner(cmd, stdin, env, cwd, timeout)

    return run


def test_the_bar_round_starts_before_the_spot_cycle_with_its_calls_cut_at_a_deadline(tmp_path, monkeypatch):
    """The bar closes 5 min before a spot cycle: the round plays at HH:03:30, not at HH:08, its calls ending
    before HH:05 (10 s of margin); with under a minute left it waits. The time the process took to reach its tick
    counts."""
    from arena.perp import watcher as W

    assert W.spot_cycle_soon(T0 + 210) and W.spot_cycle_left_s(T0 + 210) == 90
    timeouts: list[float] = []
    w = world(tmp_path, runner=timed_runner(timeouts))
    w.advance(T0 + 250)
    rep = w.w.tick(T0 + 250)  # 50 s left: the bar waits
    assert not any(r.startswith("trend") for r in rep.rounds) and timeouts == []
    assert "spot league cycle soon: the council v4 waits for the next tick" in rep.notes
    (tmp_path / "b").mkdir()
    w2 = world(tmp_path / "b", runner=timed_runner(timeouts))
    w2.advance(T0 + 210)
    rep = w2.w.tick(T0 + 210)
    assert f"trend:bar:{T0}" in rep.rounds, rep.notes
    assert len(timeouts) == 4 and all(t <= 80 for t in timeouts)  # 90 s left minus the 10 s margin
    assert max(timeouts[:3]) <= 40 < float(COUNCIL.member_timeout_s)  # the members: half of the time left
    assert fills(w2, NAME) and fills(w2, NAME) == fills(w2, BENCH)
    dec = [e["payload"] for e in w2.events("agent_decision")][-1]
    assert dec["trend"]["president_ok"] and dec["trend"]["council_off"] is None
    # the process reached its tick 15 s after `now_ts` was read: 15 s less for the calls
    timeouts.clear()
    (tmp_path / "c").mkdir()
    w3 = world(tmp_path / "c", runner=timed_runner(timeouts))
    w3.advance(T0 + 210)
    real = W.time.time
    monkeypatch.setattr(W.time, "time", lambda: T0 + 225)
    w3.w.tick(T0 + 210)
    monkeypatch.setattr(W.time, "time", real)
    assert len(timeouts) == 4 and all(t <= 65 for t in timeouts) and max(timeouts[:3]) <= 33
    # 40 s late: 50 s left, under the minute: the bar waits
    (tmp_path / "d").mkdir()
    w4 = world(tmp_path / "d", runner=timed_runner(timeouts))
    w4.advance(T0 + 210)
    monkeypatch.setattr(W.time, "time", lambda: T0 + 250)
    rep = w4.w.tick(T0 + 210)
    monkeypatch.setattr(W.time, "time", real)
    assert not any(r.startswith("trend") for r in rep.rounds)


def test_the_bar_waits_for_the_next_tick_when_this_one_could_be_killed_during_the_calls(tmp_path, monkeypatch):
    from arena.perp import watcher as W

    calls: list[str] = []
    w = world(tmp_path, runner=stub_runner(calls=calls))
    with monkeypatch.context() as late:
        late.setattr(W.time, "time", lambda: T0 + 420 + 650)  # 250 s left of the 900 s
        rep = bar0(w)
    assert calls == [] and any(p.startswith("council v4: models not called") for p in rep.problems)
    assert not any(r.startswith("trend") for r in rep.rounds)
    w.advance(T0 + 720)
    rep = w.w.tick(T0 + 720)
    assert f"trend:bar:{T0}" in rep.rounds and len(calls) == 4
    # without its models the engine plays alone: nothing to lose, nothing to wait for
    (tmp_path / "b").mkdir()
    w2 = world(tmp_path / "b", league=dataclasses.replace(LEAGUE, enabled=False))
    with monkeypatch.context() as late:
        late.setattr(W.time, "time", lambda: T0 + 420 + 650)
        rep = bar0(w2)
    assert f"trend:bar:{T0}" in rep.rounds and not rep.problems


def test_a_retired_council_is_left_out_of_the_tick_even_if_still_listed(tmp_path):
    calls: list[str] = []
    w = world(tmp_path, runner=stub_runner(calls=calls))
    w.w.sim.open_portfolio(COUNCIL.portfolio, "council", T0)
    gone = {"portfolio": COUNCIL.portfolio, "ts": T0, "reason": "archive", "note": ""}
    w.w.sim.append_event("portfolio_retired", gone, T0)
    rep = bar0(w)
    assert calls == [] and not any(r.startswith("trend") for r in rep.rounds) and not rep.problems, rep


def test_a_deadline_too_close_calls_no_model_and_the_engine_plays_alone(tmp_path):
    w = world(tmp_path)
    calls: list[str] = []
    import time as _t

    d, eng = decider(w, runner=stub_runner(calls=calls))
    d.deadline = _t.monotonic() + 30  # 15 s for the members: under MIN_CALL_S
    res = decide(tmp_path, d)
    assert calls == [] and res.extra["trend"]["council_off"] == "spot_cycle"
    assert final_of(res) == (TC.final_targets(eng.target_bp, {}), {})
    assert "the engine alone" in res.decision["justification"]
    d, _ = decider(w, runner=stub_runner(calls=calls))
    d.deadline = _t.monotonic() + 50  # the members get 25 s, the President what is left (about 50 s)
    res = decide(tmp_path, d)
    assert res.extra["trend"]["president_ok"] and sorted(calls) == ["controller", "news_watcher", "president", "risk_advocate"]


def test_a_move_in_the_positions_favor_calls_no_veto_round(tmp_path):
    calls: list[str] = []
    w = world(tmp_path, runner=stub_runner(calls=calls))
    bar0(w)
    held = fills(w, NAME)
    assert held and all(q > 0 for q in held.values())  # the synthetic trend rises: the engine is long
    calls.clear()
    w.advance(T0 + 3600)
    w.w.tick(T0 + 3600)  # a quiet hour at the base prices
    t1 = T0 + 3600 + 300
    w.advance(t1, {s: p * 103 // 100 for s, p in PRICES.items()})  # +3% in the last 5 minutes: the longs' favor
    rep = w.w.tick(t1)
    pend = [e["payload"] for e in w.events("perp_wake_pending") if e["ts"] >= t1 - 300]
    assert pend and all(p["move_bp"] > 0 for p in pend)  # the move was seen...
    assert not any(r.startswith("trend:veto") for r in rep.rounds) and calls == []  # ...and calls no veto
    w.advance(t1 + 300, dict(PRICES))
    w.w.tick(t1 + 300)  # back to the base prices: under 2% on the hour (a crossing is a new one)
    assert calls == []
    t2 = t1 + 900
    w.advance(t2, {s: p * 97 // 100 for s, p in PRICES.items()})  # -3% on the hour: against the longs
    rep = w.w.tick(t2)
    assert any(r.startswith("trend:veto") for r in rep.rounds), rep.rounds
    trig = [e["payload"] for e in w.events("agent_decision")][-1]
    assert trig["kind"] == "veto"


def test_the_round_line_says_no_brake_when_the_council_decided_and_engine_alone_otherwise(tmp_path):
    w = world(tmp_path)
    res = decide(tmp_path, decider(w)[0])
    assert "no brake, following the engine" in res.decision["justification"]
    assert "the engine alone" not in res.decision["justification"]
    res = decide(tmp_path, decider(w, runner=stub_runner(fail=("president",)))[0])
    assert "the engine alone (the council did not decide)" in res.decision["justification"]


@pytest.mark.parametrize("during", [None, "_kill_and_dormancy", "write_equity"])
def test_a_resumed_council_plays_again_and_halts_only_on_a_new_fall(tmp_path, monkeypatch, during):
    """`during`: the operator resumes while the next tick runs, just before this step of its controls (None:
    between two ticks). The tick keeps the time of its start."""
    from arena.perp import council as C

    def halts():
        return [e["ts"] - T0 for e in w.events("portfolio_halted") if e["payload"]["portfolio"] == NAME]

    def fall_to(percent, ts):
        w.w.sim.market_order(f"big-{ts}", NAME, "PF_XBTUSD", qty, quote, (1_100_000, 1_100_100), ts - 200, marks=PRICES)
        w.w.sim.set_conditional(NAME, "PF_XBTUSD", "stop", 10_000_000_000, ts - 200)
        w.advance(ts, dict(PRICES, PF_XBTUSD=PRICES["PF_XBTUSD"] * percent // 100))
        w.w.tick(ts)

    w = World(tmp_path, trend_days=0, llm=LEAGUE)
    w.w.trend_runner = stub_runner()
    w.w.sim.open_portfolio(NAME, "council", T0 + 100)
    w.w.tick(T0 + 120)
    quote = (PRICES["PF_XBTUSD"], PRICES["PF_XBTUSD"] + 1_000_000)
    qty = 3_000_000
    fall_to(65, T0 + 420)  # about -67 % of the equity: over the 60 % halt
    assert halts() == [420]

    def resume(ts):
        with monkeypatch.context() as m:
            m.setattr(C.time, "time", lambda: ts)
            assert C.main(["resume", "--portfolio", NAME, "--var", str(w.var)]) == 0

    w.advance(T0 + 720, dict(PRICES))
    if during is None:
        resume(T0 + 500)
        w.w.tick(T0 + 720)
    else:
        owner = w.w.sim if during == "write_equity" else w.w
        step = getattr(owner, during)

        def resumed_first(*args, **kw):
            if not w.events("portfolio_resumed"):
                resume(T0 + 722)
            return step(*args, **kw)

        with monkeypatch.context() as m:
            m.setattr(owner, during, resumed_first)
            w.w.tick(T0 + 720)
        assert w.events("portfolio_resumed")
    assert halts() == [420]  # not halted again by the same fall
    entry = PerpIntent(intent_id="i", portfolio=NAME, ts=T0 + 720, instrument="PF_ETHUSD", action="open_long",
                       size_bp=5_000, stop_bp=500, horizon_h=168, expected_move_bp=247)  # fmt: skip
    run_intents(w.w.sim, NAME, [entry], market_view(w.store, SYMBOLS, T0 + 720), SPECS, COUNCIL.policy, T0 + 720, False)
    verdict = w.events("perp_verdict")[-1]["payload"]
    assert verdict["approved"] is True, verdict
    qty = 1_000_000
    fall_to(65, T0 + 1020)  # a new fall of more than 60 %, from the equity of the resume
    assert halts() == [420, 1020]
