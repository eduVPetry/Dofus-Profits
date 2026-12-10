# Only what the application calls (app/services/auto.py, desktop.py). Checked against the library: scripts/check_stubs.py
from typing import Any

from packaging.version import Version

class TesseractError(RuntimeError):
    status: int
    message: str
    def __init__(self, status: int, message: str) -> None: ...

def image_to_string(
    image: Any, lang: str | None = None, config: str = "", nice: int = 0, output_type: str = "string", timeout: int = 0
) -> str: ...
def get_tesseract_version() -> Version: ...
def get_languages(config: str = "") -> list[str]: ...
