"""Putting a package in a release (packaging/release.py): never without the file with its source code, or from another commit."""

from __future__ import annotations

import importlib
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_TAGGED = "a" * 40  # the commit of the tag v1


@pytest.fixture
def release(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(_ROOT / "packaging"))
    for name in ("bundle_licences", "bundle_sources", "release"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("release")


class _GitHub:
    """``gh``, with a release of this state: "draft", "published", "missing" or "unreachable"."""

    def __init__(self, state: str) -> None:
        self.state = state
        self.changes: list[list[str]] = []

    def run(self, command: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
        if command[:2] == ["gh", "api"]:
            if "/commits/refs/tags/v1" not in command[2]:
                return subprocess.CompletedProcess(command, 1, "", "No commit found\n")
            return subprocess.CompletedProcess(command, 0, f"{_TAGGED}\n", "")
        if command[:3] == ["gh", "release", "view"]:
            return {
                "draft": subprocess.CompletedProcess(command, 0, "true\n", ""),
                "published": subprocess.CompletedProcess(command, 0, "false\n", ""),
                "missing": subprocess.CompletedProcess(command, 1, "", "release not found\n"),
                "unreachable": subprocess.CompletedProcess(command, 1, "", "no connection\n"),
            }[self.state]
        self.changes.append(command[2:])
        return subprocess.CompletedProcess(command, 0, "", "")


def _package(folder: Path, system: str = "linux", commit: str = _TAGGED) -> Path:
    """A package as the build leaves it, with its sources file; its notice is the build's own."""
    notice = importlib.import_module("bundle_sources").sources_notice
    package = folder / "DofusProfits"
    package.mkdir()
    sources = folder / f"DofusProfits-{system}-sources.tar"
    sources.write_bytes(b"sources")
    (package / "SOURCES.txt").write_text(notice(sources.name, ["Qt 6"], commit), encoding="utf-8")
    return package


@pytest.mark.parametrize(("state", "made"), [("missing", True), ("draft", False)])
def test_the_package_goes_in_a_draft_after_its_sources(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, made: bool
) -> None:
    github = _GitHub(state)
    monkeypatch.setattr(subprocess, "run", github.run)
    release.put_in_release("v1", _package(tmp_path))
    created = [change for change in github.changes if change[0] == "create"]
    assert len(created) == made
    assert all("--draft" in change and "--verify-tag" in change for change in created)
    uploaded = [Path(change[2]).name for change in github.changes if change[0] == "upload"]
    assert uploaded == ["DofusProfits-linux-sources.tar", "DofusProfits-linux.tar.xz"]


@pytest.mark.parametrize("missing", ["DofusProfits-linux-sources.tar", "DofusProfits/SOURCES.txt"])
def test_a_package_without_its_sources_is_refused(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    github = _GitHub("draft")
    monkeypatch.setattr(subprocess, "run", github.run)
    package = _package(tmp_path)
    (tmp_path / missing).unlink()
    with pytest.raises(release.CannotRelease):
        release.put_in_release("v1", package)
    assert github.changes == []


@pytest.mark.parametrize(("tag", "commit"), [("v1", "b" * 40), ("v1", ""), ("not-pushed", _TAGGED)])
def test_a_package_not_built_from_the_tag_is_refused(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tag: str, commit: str
) -> None:
    github = _GitHub("draft")
    monkeypatch.setattr(subprocess, "run", github.run)
    with pytest.raises(release.CannotRelease):
        release.put_in_release(tag, _package(tmp_path, commit=commit))
    assert github.changes == []


@pytest.mark.parametrize("state", ["published", "unreachable"])
def test_only_a_draft_is_changed(release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    github = _GitHub(state)
    monkeypatch.setattr(subprocess, "run", github.run)
    with pytest.raises(release.CannotRelease):
        release.put_in_release("v1", _package(tmp_path))
    assert github.changes == []


def test_the_whole_folder_is_in_the_archive(release: Any, tmp_path: Path) -> None:
    package = _package(tmp_path)
    with tarfile.open(release.archive_package(package, release.sources_file(package))) as archive:
        assert "DofusProfits/SOURCES.txt" in archive.getnames()


def test_the_windows_package_is_a_zip(release: Any, tmp_path: Path) -> None:
    package = _package(tmp_path, "windows")
    with zipfile.ZipFile(release.archive_package(package, release.sources_file(package))) as archive:
        assert "DofusProfits/SOURCES.txt" in archive.namelist()
