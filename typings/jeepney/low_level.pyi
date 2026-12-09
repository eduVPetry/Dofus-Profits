# Only what the application calls (app/services/desktop.py). Checked against the library: scripts/check_stubs.py

from enum import Enum, IntEnum, IntFlag
from typing import Any

# Enums in full, as the library has them: a stub with some members would let mypy
# conclude that a value can only be one of those (scripts/check_stubs.py compares them)

class MessageType(Enum):
    method_call = 1
    method_return = 2
    error = 3
    signal = 4

class MessageFlag(IntFlag):
    no_reply_expected = 1
    no_auto_start = 2
    allow_interactive_authorization = 4

class HeaderFields(IntEnum):
    path = 1
    interface = 2
    member = 3
    error_name = 4
    reply_serial = 5
    destination = 6
    sender = 7
    signature = 8
    unix_fds = 9

class Header:
    message_type: MessageType
    flags: MessageFlag
    fields: dict[HeaderFields, Any]
    def __init__(
        self,
        endianness: Any,
        message_type: MessageType,
        flags: MessageFlag,
        protocol_version: int,
        body_length: int,
        serial: int,
        fields: dict[HeaderFields, Any],
    ) -> None: ...

class Message:
    header: Header
    body: tuple[Any, ...]
    def __init__(self, header: Header, body: tuple[Any, ...]) -> None: ...
