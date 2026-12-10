"""Points the program at an empty temporary data folder, as soon as it is imported.

``conftest.py`` and ``fakes.py`` import it before anything of the program, so the player's data is out
of reach from the first line on: while the tests are collected, in the programs they start, and in a
script run by hand with the tests' fakes. Each test then gets a folder of its own (``conftest.py``).
"""

import os
import tempfile

# Kept here so the folder lasts as long as the process. Set even when the player has set the
# variable: their own data folder is real data too
_FOLDER = tempfile.TemporaryDirectory(prefix="dofus-profits-tests-", ignore_cleanup_errors=True)
os.environ["DOFUS_PROFITS_DATA"] = _FOLDER.name
