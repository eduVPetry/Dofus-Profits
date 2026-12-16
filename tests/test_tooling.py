"""Guards against tooling drift between CI, pre-commit and local development."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _pinned(package: str) -> str:
    """The version of ``package`` pinned in constraints.txt."""
    text = (ROOT / "constraints.txt").read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(package)}==([^\s;]+)", text, flags=re.MULTILINE)
    assert match, f"{package} is not pinned in constraints.txt"
    return match.group(1)


def test_pre_commit_ruff_matches_constraints() -> None:
    config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    match = re.search(r"ruff-pre-commit\s*\n\s*rev:\s*v?(\S+)", config)
    assert match, "ruff-pre-commit rev not found"
    assert match.group(1) == _pinned("ruff")


def test_single_mypy_configuration() -> None:
    # mypy reads mypy.ini before pyproject.toml; two configs silently disable one of them.
    assert not (ROOT / "mypy.ini").exists()
    assert "[tool.mypy]" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_old_xlib_fork_is_never_installed() -> None:
    # python3-xlib (required by pyautogui) overwrites part of python-xlib (pynput's): both install "Xlib".
    overrides = (ROOT / "overrides.txt").read_text(encoding="utf-8")
    assert re.search(r"^python3-xlib ; sys_platform == \"never\"", overrides, flags=re.MULTILINE)
    constraints = (ROOT / "constraints.txt").read_text(encoding="utf-8")
    assert re.search(r"^python3-xlib==\S+ ; sys_platform == 'never'", constraints, flags=re.MULTILINE)
    assert _pinned("python-xlib")


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs the git repository")
def test_every_tracked_text_file_uses_lf() -> None:
    # One line ending, so diffs show only real changes. .gitattributes makes git store and
    # check out LF on every system; this catches a file committed before it, or an editor's CRLF.
    assert "* text=auto eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    listing = subprocess.run(
        ["git", "ls-files", "--eol"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    # Each line: "i/<index> w/<working tree> attr/...\t<path>"; a file with some CRLF lines is "mixed"
    not_lf = [
        line.split("\t")[-1]
        for line in listing
        if any(state.split("/")[1] in ("crlf", "mixed") for state in line.split()[:2])
    ]
    assert not_lf == [], f"CRLF line endings in: {not_lf}"


# Decision codes, phase numbers, who decided and when belong in the Git log and the pull requests.
# A comment or docstring says the reason itself, so a reader needs no other document to follow it.
_HISTORY = re.compile(
    r"\b(?:D|R|Q|BL|ARC|PER|CFG|INT|REL|UI|TST|DEP)-\d+\b|\bPhases? \d+|\b[Oo]wner\b|\b20\d\d-\d\d-\d\d\b|\b[Oo]ptions? \d"
)


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs the git repository")
def test_comments_and_docstrings_give_the_reason_not_a_reference() -> None:
    found: list[str] = []
    files = subprocess.run(["git", "ls-files", "*.py", "*.pyi"], cwd=ROOT, capture_output=True, text=True, check=True)
    for name in files.stdout.split():
        source = (ROOT / name).read_text(encoding="utf-8")
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            prose = token.type == tokenize.COMMENT or (
                token.type == tokenize.STRING and token.string.lstrip("rbuRBU").startswith(('"""', "'''"))
            )
            for match in _HISTORY.finditer(token.string) if prose else ():
                line = token.start[0] + token.string.count("\n", 0, match.start())
                found.append(f"{name}:{line}: {match.group()}")
    assert not found, "say the reason instead:\n" + "\n".join(found)


def test_notices_name_every_package_the_program_uses() -> None:
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    packages = re.findall(r"^[A-Za-z][\w.-]*", requirements, flags=re.MULTILINE)
    assert "pyside6-essentials" in packages
    # The wheel's name; the notices call it PySide6
    names = ["PySide6" if package == "pyside6-essentials" else package for package in packages]
    assert [name for name in names if name.lower() not in notices.lower()] == []


def test_notices_give_the_pinned_qt() -> None:
    # The LGPL asks for the source code of the Qt distributed: the links must be of that version
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    version = _pinned("pyside6-essentials")
    assert _pinned("shiboken6") == version
    assert f"qt/{version.rpartition('.')[0]}/{version}/" in notices
    assert set(re.findall(r"\b6\.\d+\.\d+\b", notices)) == {version}


def test_notices_link_to_files_that_exist() -> None:
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    links = [link for link in re.findall(r"\]\(([^)]+)\)", notices) if not link.startswith("http")]
    assert links
    assert [link for link in links if not (ROOT / link).exists()] == []


def test_readme_tree_lists_every_module() -> None:
    # The README draws the project as a tree: each level is four characters wide
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    tree = readme.split("```text\nDofus-Profits/\n", 1)[1].split("```", 1)[0]
    listed: list[str] = []
    folders: list[str] = []
    for line in tree.splitlines():
        match = re.match(r"((?:│   |    )*)[├└]── (\S+)", line)
        assert match, f"not a line of the tree: {line!r}"
        depth, name = len(match.group(1)) // 4, match.group(2)
        folders[depth:] = [name.rstrip("/")]
        if folders[0] == "app" and name.endswith(".py"):
            listed.append("/".join(folders))
    modules = [path.relative_to(ROOT).as_posix() for path in (ROOT / "app").rglob("*.py") if path.name != "__init__.py"]
    assert sorted(listed) == sorted(modules)
