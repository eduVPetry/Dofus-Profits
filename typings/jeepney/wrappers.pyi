# Only what the application calls (app/services/desktop.py). Checked against the library: scripts/check_stubs.py

from typing import Any

from .low_level import Message

class DBusAddress:
    def __init__(self, object_path: str, bus_name: str | None = None, interface: str | None = None) -> None: ...

def new_method_call(
    remote_obj: DBusAddress, method: str, signature: str | None = None, body: tuple[Any, ...] = ()
) -> Message: ...
def new_method_return(parent_msg: Message, signature: str | None = None, body: tuple[Any, ...] = ()) -> Message: ...
def unwrap_msg(msg: Message) -> tuple[Any, ...]: ...
