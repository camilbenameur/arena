"""The perp watcher's safety net: the locks. No network, no model."""

from __future__ import annotations

import fcntl

import pytest

from tests.test_perp_watcher import T0, World

# ---------------------------------------------------------------------- the locks


@pytest.mark.parametrize("lock", ["watcher.lock", "collect.lock"])
def test_a_tick_does_nothing_while_another_process_holds_a_lock(tmp_path, lock):
    w = World(tmp_path)
    with open(w.var / lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert w.w.tick(T0 + 120).skipped
        assert w.events() == []
    assert w.w.tick(T0 + 121).skipped is None and w.events("perp_tick")  # released: the tick runs
