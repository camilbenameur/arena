"""The gate of ops/publish.py: what must never leave the host blocks the publication, and nothing is pushed then."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "ops"))
import publish

PATH, KEY, CLI, DOC, MAIL, HOST = (label for _, label in publish.FORBIDDEN)


@pytest.fixture(autouse=True)
def _no_owner_patterns(tmp_path, monkeypatch):
    """The owner's private list of the machine running the tests is never read."""
    monkeypatch.setenv("ARENA_PUBLISH_DENY", str(tmp_path / "absent.txt"))


def _site(tmp_path: Path, name: str, text: str) -> Path:
    f = tmp_path / "site" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return tmp_path / "site"


# One sample per alternative of the patterns: each must be caught by its own pattern, whatever the others do.
@pytest.mark.parametrize(
    ("leak", "label"),
    [
        ("see /home/someone/x", PATH),
        ("in ~/.config of the host", PATH),
        ("in .config/arena there", PATH),
        ("read from secrets/ntfy", PATH),
        ("read from secret/ntfy", PATH),
        ("sk-ant-" + "a" * 10, KEY),
        *((f"gh{kind}_" + "a" * 20, KEY) for kind in "pousr"),
        ("AKIA" + "A" * 16, KEY),
        ("on a Claude subscription", CLI),
        ("with Claude Code", CLI),
        ("runs claude -p", CLI),
        ("see the RUNBOOK", DOC),
        ("see docs/SPEC", DOC),
        ("write to someone@example.org", MAIL),
        ("http://100.101.102.103:8787", HOST),
    ],
)
def test_each_kind_of_leak_is_reported_with_its_file(tmp_path, leak, label):
    site = _site(tmp_path, "data/x.json", f'{{"note": "{leak}"}}')
    (violation,) = publish.verify(site)
    assert violation.startswith(f"data/x.json: {label} (")


@pytest.mark.parametrize("name", ["index.html", "data/x.json", "assets/x.js", "assets/x.css", "robots.txt"])
def test_every_text_file_of_the_site_is_checked(tmp_path, name):
    assert publish.verify(_site(tmp_path, name, "/home/someone"))


def test_an_ordinary_page_passes(tmp_path):
    assert publish.verify(_site(tmp_path, "index.html", "Short BTC@65000.5, stop 100.5; docs of the league, 10.0.0.1")) == []


def test_the_owner_patterns_block_too(tmp_path, monkeypatch):
    deny = tmp_path / "deny.txt"
    deny.write_text("# names|words\n\nzorglub\n")  # a comment and an empty line are no patterns
    site = _site(tmp_path, "index.html", "by ZorGlub, in other words")
    assert publish.verify(site) == []
    monkeypatch.setenv("ARENA_PUBLISH_DENY", str(deny))
    assert publish.verify(site) == ["index.html: private pattern ('ZorGlub')"]


@pytest.mark.parametrize(
    ("text", "options", "code", "pushes"),
    [("a clean page", [], 0, 1), ("a clean page", ["--dry-run"], 0, 0), ("/home/someone", [], 1, 0), ("/home/someone", ["--dry-run"], 1, 0)],
)
def test_only_a_clean_site_is_pushed(tmp_path, monkeypatch, capsys, text, options, code, pushes):
    pushed = []
    monkeypatch.setattr(publish, "WORK", tmp_path)
    monkeypatch.setattr(publish, "build", lambda dest, root_path: _site(tmp_path, "index.html", text))
    monkeypatch.setattr(publish, "push", lambda site, repo: pushed.append((site, repo)))
    monkeypatch.setattr(sys, "argv", ["publish.py", "--repo", "o/r", "--root-path", "/arena/", *options])
    assert publish.main() == code
    assert pushed == [(tmp_path / "site", "o/r")] * pushes
    assert ("publication blocked" in capsys.readouterr().err) is (code == 1)
