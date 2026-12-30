"""docs/lead/axis-12-forward-plan/evaluate.py: refused orders are reported, levels are unchanged."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("axis12_evaluate", ROOT / "docs/lead/axis-12-forward-plan/evaluate.py")
EV = importlib.util.module_from_spec(spec)
spec.loader.exec_module(EV)

T0 = 1_795_861_165  # opening of the three portfolios


def _journal(path: Path, reasons: list[str]) -> str:
    events = []
    for pid in EV.IDS.values():
        events.append((T0, "portfolio_opened", {"portfolio": pid}))
        events.append((T0 + 60, "perp_equity", {"portfolio": pid, "equity_ueur": 10**9}))
    events.append((T0 + 120, "perp_verdict", {"portfolio": EV.IDS["shadow"], "approved": False, "reasons": reasons}))
    events.append((T0 + 3_600, "perp_equity", {"portfolio": EV.IDS["shadow"], "equity_ueur": 10**9}))
    path.write_text("".join(json.dumps({"ts": ts, "type": t, "payload": p}) + "\n" for ts, t, p in events), encoding="utf-8")
    return str(path)


def test_orders_refused_by_the_kill_switch_or_the_pause_raise_a_warning(tmp_path: Path) -> None:
    res = EV.evaluate(_journal(tmp_path / "e.jsonl", ["KILL_SWITCH", "MAX_OPEN_RISK"]))
    [warning] = res["shadow"]["warnings"]
    assert warning.startswith("1 order(s) refused with KILL_SWITCH")
    assert res["shadow"]["level"] == "CONTINUE" and res["shadow"]["reasons"] == ["no rule triggered"]
    assert res["council"]["warnings"] == [] and res["carry"]["warnings"] == []


def test_other_refusals_raise_no_warning(tmp_path: Path) -> None:
    res = EV.evaluate(_journal(tmp_path / "e.jsonl", ["MAX_OPEN_RISK"]))
    assert res["shadow"]["warnings"] == []
