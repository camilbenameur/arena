"""ops/publish.py: the push goes where --repo says. Local bare repositories stand in for GitHub. No network."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ops"))
import publish


def test_push_follows_the_repo_argument_after_the_clone_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    remotes = tmp_path / "remotes"
    for name in ("first", "second"):
        subprocess.run(["git", "init", "-q", "--bare", str(remotes / "o" / f"{name}.git")], check=True)
    # https://github.com/<repo>.git is rewritten to the local bare repository
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(f'[user]\n\tname = tester\n[url "file://{remotes}/"]\n\tinsteadOf = https://github.com/\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text("#!/bin/sh\necho 1+tester\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    source = tmp_path / "source"
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    monkeypatch.setattr(publish, "REPO", source)
    monkeypatch.setattr(publish, "WORK", tmp_path / "work")
    site = tmp_path / "site"
    site.mkdir()

    def push(content: str, repo: str) -> None:
        (site / "index.html").write_text(content)
        publish.push(site, repo)

    def published(name: str) -> str:
        return publish.git("show", "gh-pages:index.html", cwd=remotes / "o" / f"{name}.git")

    with pytest.raises(subprocess.CalledProcessError):
        push("zero", "OWNER/arena")  # first install with the default: no such repository
    push("one", "o/first")
    assert published("first") == "one"
    push("two", "o/second")
    assert published("second") == "two"
    assert published("first") == "one"
