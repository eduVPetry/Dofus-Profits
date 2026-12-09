"""The game servers a player keeps prices for: what makes a server's name, and how it is shown.

Each server's prices are in a folder named after it (``data/prices/<server>/``), so a name must be a
good folder name on every system. Names are kept in lower case, as the folders always were, so two
names that differ only in case (one folder on Windows) cannot both be added."""

from __future__ import annotations

import re

from .i18n import _

# Letters and digits, words joined by one space or one hyphen: no path, dot or sign a system refuses
_NAME = re.compile(r"[^\W_]+(?:[ -][^\W_]+)*")
MAX_NAME_LENGTH = 30
# Names Windows keeps for its devices: a folder cannot have them
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ServerRefused(ValueError):
    """A server that cannot be added or removed; the message, in the interface's language, says why."""


def server_name(text: str) -> str:
    """The server's name as kept: ``text`` without spaces around it, in lower case. Raises
    ``ServerRefused`` when it cannot name a folder."""
    name = text.strip().lower()
    if not name or len(name) > MAX_NAME_LENGTH or _NAME.fullmatch(name) is None:
        raise ServerRefused(
            _(
                "Invalid server name: use letters and digits, with one space or hyphen between words, up to "
                "{max} characters."
            ).format(max=MAX_NAME_LENGTH)
        )
    if name in _RESERVED:
        raise ServerRefused(_("The name {0} cannot be used: Windows reserves it.").format(text.strip()))
    return name


def server_label(server: str) -> str:
    """How a server is shown: each word capitalized ("Hell Mina")."""
    return "-".join(" ".join(word.capitalize() for word in part.split(" ")) for part in server.split("-"))
