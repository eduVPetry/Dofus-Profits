"""Adding and removing servers, shared by the terminal and the window.

The player's list is saved in state.yaml (``save_state``); config.yaml's list is only where a new
player starts. Removing a server only takes it off the list: its prices stay in
``data/prices/<server>/``, and adding it again brings them back. A change that cannot be saved is
undone, so the list shown is always the one saved, and the error goes on to the interface.
"""

from __future__ import annotations

from pathlib import Path

from ..models.config import Config, save_state
from ..models.i18n import _
from ..models.path_utils import get_prices_dir
from ..models.servers import ServerRefused, server_label, server_name


def server_prices_dir(server: str) -> Path:
    """Where a server's prices are kept, whether it is on the list or not."""
    return get_prices_dir() / server


def add_server(config: Config, text: str) -> str:
    """Add the server named ``text`` to the end of the list and save it; returns its name as kept.
    Raises ``ServerRefused`` for a name that cannot be used or is already on the list."""
    name = server_name(text)
    if name in (server.lower() for server in config.servers):
        raise ServerRefused(_("{0} já está na lista de servidores.").format(server_label(name)))
    config.servers.append(name)
    try:
        save_state(config)
    except Exception:
        config.servers.remove(name)
        raise
    return name


def remove_server(config: Config, server: str) -> None:
    """Take ``server`` off the list and save it; its prices are left where they are. Raises
    ``ServerRefused`` for the only server left: the program needs one."""
    if len(config.servers) <= 1:
        raise ServerRefused(_("O único servidor da lista não pode ser removido."))
    position = config.servers.index(server)
    config.servers.remove(server)
    try:
        save_state(config)
    except Exception:
        config.servers.insert(position, server)
        raise
