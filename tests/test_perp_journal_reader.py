"""The perp league's journal reader: it parses a line once, and reads exactly what `Journal` reads."""

from __future__ import annotations

import os

import pytest

from arena.journal import Journal, JournalCorruptError
from arena.perp import journal_reader, watcher
from arena.perp.journal_reader import CachedJournal
from tests.test_perp_watcher import CFG, POLICY, SPECS, T0, World


@pytest.fixture
def parsed(monkeypatch):
    """The lines the cached reader parsed, in order."""
    lines: list[bytes] = []
    real = journal_reader._loads

    def spy(raw):
        lines.append(raw)
        return real(raw)

    monkeypatch.setattr(journal_reader, "_loads", spy)
    return lines


def fill(path, n, start=0, note="a"):
    j = Journal(path)
    for i in range(start, start + n):
        j.append("note", {"i": i, "note": note}, 1_000 + i)
    return j


def same(cached, path):
    assert cached.events() == Journal(path).events()


def outcome(journal, strict=True):
    """(records yielded, error message) of one read."""
    out = []
    try:
        out.extend(journal.iter_events(strict=strict))
    except JournalCorruptError as exc:
        return out, str(exc)
    return out, None


def test_only_appended_lines_are_parsed(tmp_path, parsed):
    path = tmp_path / "events.jsonl"
    other = fill(path, 3)
    j = CachedJournal(path)
    same(j, path)
    same(j, path)
    assert len(parsed) == 3
    other.append("note", {"i": 3}, 1_003)  # another writer
    j.append("note", {"i": 4}, 1_004)  # this one
    same(j, path)
    assert len(parsed) == 5


def test_missing_then_created(tmp_path):
    path = tmp_path / "events.jsonl"
    j = CachedJournal(path)
    assert j.events() == []
    fill(path, 2)
    same(j, path)
    path.unlink()
    assert j.events() == []
    fill(path, 1, note="again")
    same(j, path)


def test_the_returned_list_is_the_callers_own(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    events = j.events()
    for e in events:  # a caller appends to the journal while iterating
        j.append("seen", {"seq": e["seq"]}, 2_000)
    assert len(events) == 3 and len(j.events()) == 6
    events.clear()
    same(j, path)


def test_the_journal_growing_during_a_read_does_not_change_it(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    seen = []
    for e in j.iter_events():
        seen.append(e["seq"])
        if e["seq"] == 0:
            j.append("note", {"i": 3}, 1_003)
            assert len(j.events()) == 4
    assert seen == [0, 1, 2]


def test_half_written_last_line(tmp_path, parsed):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    j.events()
    whole = path.read_bytes()
    fill(path, 1, start=3)
    line = path.read_bytes()[len(whole):]
    path.write_bytes(whole + line[:20])
    for strict in (True, False):
        assert outcome(j, strict) == outcome(Journal(path), strict)
    assert outcome(j)[1].endswith("line 4: truncated")
    path.write_bytes(whole + line)
    same(j, path)
    assert len(parsed) == 4


def test_unreadable_line(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 2)
    j = CachedJournal(path)
    j.events()
    with open(path, "ab") as f:
        f.write(b"{not json}\n")
    for strict in (True, False, True):
        assert outcome(j, strict) == outcome(Journal(path), strict)
    assert "line 3: unreadable JSON" in outcome(j)[1]


def test_truncated_file_is_read_again(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    j.events()
    first = path.read_bytes().split(b"\n")[0] + b"\n"
    os.truncate(path, len(first))
    same(j, path)
    os.truncate(path, 0)
    assert j.events() == []


def test_rotated_file_is_read_again(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    j.events()
    path.rename(tmp_path / "events.jsonl.1")
    fill(path, 5, note="new")
    same(j, path)


def test_replaced_file_with_the_same_last_line_is_read_again(tmp_path):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    j.events()
    lines = path.read_bytes().splitlines(keepends=True)
    lines[0] = lines[0].replace(b'"note":"a"', b'"note":"b"')  # same length, the last line stays in place
    (tmp_path / "new.jsonl").write_bytes(b"".join(lines))
    os.replace(tmp_path / "new.jsonl", path)
    same(j, path)


@pytest.mark.parametrize("n", [3, 5])
def test_file_rewritten_in_place_is_read_again(tmp_path, n):
    path = tmp_path / "events.jsonl"
    fill(path, 3)
    j = CachedJournal(path)
    j.events()
    fill(tmp_path / "other.jsonl", n, note="b")
    inode = path.stat().st_ino
    path.write_bytes((tmp_path / "other.jsonl").read_bytes())
    assert path.stat().st_ino == inode
    same(j, path)


def test_a_tick_parses_each_line_once(tmp_path, parsed, monkeypatch):
    w = World(tmp_path)
    w.w.tick(T0 + 120)
    w.advance(T0 + 420)

    def full_read(self, *, strict=True):
        raise AssertionError("the watcher read the whole journal without the cache")

    monkeypatch.setattr(Journal, "iter_events", full_read)
    assert isinstance(w.w.journal, CachedJournal) and w.w.sim.journal is w.w.journal
    w.w.tick(T0 + 420)
    w.w.journal.events()  # the tick event, appended after the tick's last read
    n = w.w.journal.path.read_bytes().count(b"\n")
    assert len(parsed) == n and len(set(parsed)) == n


def test_the_command_builds_one_reader_for_the_tick(tmp_path, monkeypatch):
    w = World(tmp_path)
    built = []

    class Spy(CachedJournal):
        def __init__(self, path):
            built.append(path)
            super().__init__(path)

    monkeypatch.setenv("ARENA_VAR", str(w.spot.var))
    monkeypatch.setenv("ARENA_SECRETS", str(tmp_path / "secrets"))
    monkeypatch.setattr(watcher, "CachedJournal", Spy)
    monkeypatch.setattr(watcher.time, "time", lambda: T0 + 120)
    for name, value in (
        ("load_perp_config", CFG),
        ("load_perp_policy", POLICY),
        ("load_specs", SPECS),
        ("load_llm_league", None),
        ("load_news_config", None),
        ("load_hunter_config", None),
    ):
        monkeypatch.setattr(watcher, name, lambda *a, _value=value: _value)
    assert watcher.main(["tick", "--var", str(w.var)]) in (0, 3)
    assert built == [w.var.resolve() / "journal" / "events.jsonl"]
