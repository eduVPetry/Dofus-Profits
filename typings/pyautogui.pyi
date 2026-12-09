# Only what the application calls (app/services/auto.py). Checked against the library: scripts/check_stubs.py
from typing import NamedTuple

class Size(NamedTuple):
    width: int
    height: int

def size() -> Size: ...
