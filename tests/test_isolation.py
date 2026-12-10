"""The real data is out of reach before any test starts, not only during one."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.models.path_utils import DATA_ROOT_ENV, REPOSITORY_ROOT, data_root

# While the tests are collected: no fixture has run yet
_ROOT_AT_IMPORT = data_root()


def test_the_data_folder_is_temporary_while_the_tests_are_collected() -> None:
    assert not _ROOT_AT_IMPORT.is_relative_to(REPOSITORY_ROOT)


@pytest.mark.parametrize("module", ["isolation", "fakes", "conftest"])
@pytest.mark.parametrize("set_by_the_player", [False, True])
def test_a_program_started_outside_pytest_does_not_reach_the_real_data(
    tmp_path: Path, module: str, set_by_the_player: bool
) -> None:
    players = tmp_path / "players"
    env = {key: value for key, value in os.environ.items() if key != DATA_ROOT_ENV}
    if set_by_the_player:
        env[DATA_ROOT_ENV] = str(players)
    code = (
        "import sys; sys.path[:0] = sys.argv[1:]\n"
        f"import {module}\n"
        "from app.models.config import Config, save_state\n"
        "from app.models.path_utils import data_root\n"
        "from pathlib import Path\n"
        "assert not data_root().is_relative_to(Path(sys.argv[1])), data_root()\n"  # before it writes anything
        "save_state(Config())\n"
        "print(data_root())\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(REPOSITORY_ROOT), str(REPOSITORY_ROOT / "tests")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert not players.exists()
    assert not Path(result.stdout.strip()).exists()  # the temporary folder is gone with the program
