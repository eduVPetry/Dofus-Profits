# Only what the application calls (app/services/desktop.py). Checked against the library: scripts/check_stubs.py
# Windows only: elsewhere the library refuses to be imported, so it is checked on Windows (CI)

class Win32Window:
    _hWnd: int
    def __init__(self, hWnd: int) -> None: ...
    @property
    def title(self) -> str: ...

def getActiveWindow() -> Win32Window | None: ...
