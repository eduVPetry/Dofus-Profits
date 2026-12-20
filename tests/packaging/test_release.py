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

from app.models.path_utils import REPOSITORY_ROOT

_TAGGED = "a" * 40  # the commit of the tag v1


@pytest.fixture
def release(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "packaging"))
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


def _package(folder: Path, system: str = "linux", commit: str = _TAGGED, version: str = "v1") -> Path:
    """A package as the build leaves it, with its sources file; its notice is the build's own."""
    notice = importlib.import_module("bundle_sources").sources_notice
    package = folder / "DofusProfits"
    package.mkdir()
    (package / "_internal" / "app").mkdir(parents=True)
    (package / "_internal" / "app" / "version.txt").write_text(f"{version}\n", encoding="utf-8")
    sources = folder / f"DofusProfits-{system}-sources.tar"
    sources.write_bytes(b"sources")
    (package / "SOURCES.txt").write_text(notice(sources.name, ["Qt 6"], commit), encoding="utf-8")
    return package


def _release_files(release: Any, folder: Path) -> Path:
    """A folder with all that a release holds."""
    for name in release.RELEASE_FILES:
        (folder / name).write_bytes(b"file")
    return folder


@pytest.mark.parametrize(("state", "made"), [("missing", True), ("draft", False)])
def test_the_packages_go_in_a_draft_after_their_sources(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, made: bool
) -> None:
    github = _GitHub(state)
    monkeypatch.setattr(subprocess, "run", github.run)
    release.put_in_release("v1", _release_files(release, tmp_path))
    created = [change for change in github.changes if change[0] == "create"]
    assert len(created) == made
    assert all("--draft" in change and "--verify-tag" in change for change in created)
    uploaded = [Path(change[2]).name for change in github.changes if change[0] == "upload"]
    assert uploaded == [
        "DofusProfits-linux-sources.tar",
        "DofusProfits-windows-sources.tar",
        "DofusProfits-linux.tar.xz",
        "DofusProfits-windows.zip",
        "provenance.sigstore.json",
    ]


@pytest.mark.parametrize("missing", ["DofusProfits-linux-sources.tar", "provenance.sigstore.json"])
def test_a_release_without_one_of_its_files_is_refused(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    github = _GitHub("draft")
    monkeypatch.setattr(subprocess, "run", github.run)
    (_release_files(release, tmp_path) / missing).unlink()
    with pytest.raises(release.CannotRelease, match=missing):
        release.put_in_release("v1", tmp_path)
    assert github.changes == []


@pytest.mark.parametrize("system", ["linux", "windows"])
def test_a_release_holds_the_files_the_build_makes(release: Any, tmp_path: Path, system: str) -> None:
    package = _package(tmp_path, system)
    assert release.make_archive(package, None).name in release.RELEASE_FILES
    assert release.sources_file(package).name in release.RELEASE_FILES


@pytest.mark.parametrize("missing", ["DofusProfits-linux-sources.tar", "DofusProfits/SOURCES.txt"])
def test_a_package_without_its_sources_is_refused(release: Any, tmp_path: Path, missing: str) -> None:
    package = _package(tmp_path)
    (tmp_path / missing).unlink()
    with pytest.raises(release.CannotRelease):
        release.make_archive(package, None)


def test_a_package_built_from_the_tag_is_archived(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", _GitHub("draft").run)
    assert release.make_archive(_package(tmp_path), "v1").is_file()


@pytest.mark.parametrize(("tag", "commit"), [("v1", "b" * 40), ("v1", ""), ("not-pushed", _TAGGED)])
def test_a_package_not_built_from_the_tag_is_refused(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tag: str, commit: str
) -> None:
    monkeypatch.setattr(subprocess, "run", _GitHub("draft").run)
    with pytest.raises(release.CannotRelease):
        release.make_archive(_package(tmp_path, commit=commit), tag)
    assert not (tmp_path / "DofusProfits-linux.tar.xz").exists()


@pytest.mark.parametrize("version", ["", "v2", None])
def test_a_package_of_another_version_is_refused(
    release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str | None
) -> None:
    monkeypatch.setattr(subprocess, "run", _GitHub("draft").run)
    package = _package(tmp_path, version=version or "")
    if version is None:
        (package / release.VERSION_FILE).unlink()
    with pytest.raises(release.CannotRelease, match="version"):
        release.make_archive(package, "v1")


@pytest.mark.parametrize("state", ["published", "unreachable"])
def test_only_a_draft_is_changed(release: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    github = _GitHub(state)
    monkeypatch.setattr(subprocess, "run", github.run)
    with pytest.raises(release.CannotRelease):
        release.put_in_release("v1", _release_files(release, tmp_path))
    assert github.changes == []


def test_the_whole_folder_is_in_the_archive(release: Any, tmp_path: Path) -> None:
    package = _package(tmp_path)
    with tarfile.open(release.archive_package(package, release.sources_file(package))) as archive:
        assert "DofusProfits/SOURCES.txt" in archive.getnames()


def test_the_windows_package_is_a_zip(release: Any, tmp_path: Path) -> None:
    package = _package(tmp_path, "windows")
    with zipfile.ZipFile(release.archive_package(package, release.sources_file(package))) as archive:
        assert "DofusProfits/SOURCES.txt" in archive.namelist()
