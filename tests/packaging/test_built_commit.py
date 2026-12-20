"""The commit a package is built from (packaging/built_commit.py): none if a file it depends on was changed."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.models.path_utils import REPOSITORY_ROOT


@pytest.fixture
def built_commit(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "packaging"))
    monkeypatch.delitem(sys.modules, "built_commit", raising=False)
    return importlib.import_module("built_commit")


def _git(folder: Path, *arguments: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    hooks = ["-c", f"core.hooksPath={folder / 'no-hooks'}"]
    done = subprocess.run(["git", *identity, *hooks, *arguments], cwd=folder, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository with one commit. A git hook running the tests must not point git at the project's."""
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    _git(tmp_path, "init", "--quiet")
    for file in ("app/code.py", "docs/notes.md"):
        (tmp_path / file).parent.mkdir()
        (tmp_path / file).write_text("first\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "--quiet", "--message", "First")
    return tmp_path


def test_it_is_the_commit_checked_out(built_commit: Any, checkout: Path) -> None:
    assert built_commit.built_commit(checkout) == _git(checkout, "rev-parse", "HEAD")


@pytest.mark.parametrize("file", ["app/code.py", "app/new.py"])
def test_none_with_a_change_not_committed(built_commit: Any, checkout: Path, file: str) -> None:
    (checkout / file).write_text("second\n", encoding="utf-8")
    assert built_commit.built_commit(checkout) == ""


@pytest.mark.parametrize("file", ["docs/notes.md", "docs/new.md"])
def test_a_file_the_package_does_not_depend_on_does_not_count(built_commit: Any, checkout: Path, file: str) -> None:
    (checkout / file).write_text("second\n", encoding="utf-8")
    assert built_commit.built_commit(checkout) == _git(checkout, "rev-parse", "HEAD")


def test_none_outside_a_repository(built_commit: Any, checkout: Path) -> None:
    (checkout / ".git").rename(checkout / "moved")
    assert built_commit.built_commit(checkout) == ""


def test_none_without_git(built_commit: Any, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_git(*_arguments: object, **_options: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert built_commit.built_commit(checkout) == ""


def test_the_tag_is_the_highest_version_on_the_commit(built_commit: Any, checkout: Path) -> None:
    assert built_commit.built_tag(checkout) == ""
    for tag in ("v1.9.0", "v1.10.0", "vnext", "tried"):
        _git(checkout, "tag", "--annotate", tag, "--message", tag)
    assert built_commit.built_tag(checkout) == "v1.10.0"

    (checkout / "app/code.py").write_text("second\n", encoding="utf-8")
    assert built_commit.built_tag(checkout) == ""  # not what was tagged
    _git(checkout, "commit", "--quiet", "--all", "--message", "Second")
    assert built_commit.built_tag(checkout) == ""


def test_all_that_is_copied_to_the_container_counts(built_commit: Any) -> None:
    script = (REPOSITORY_ROOT / "packaging" / "linux" / "build.sh").read_text(encoding="utf-8")
    copied = [line for line in script.splitlines() if line.startswith("cp ")]
    files = {word.split("/")[0] for line in copied for word in line.split()[1:-1] if not word.startswith("-")}
    assert files
    assert files <= set(built_commit.BUILD_FILES)
