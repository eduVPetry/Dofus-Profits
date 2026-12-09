"""The terminal's side of the switch of the saved prices to the game's item ids, at start
(``app/controllers/conversion.py``): what will happen, the question, and how it went.

The window asks and reports the same, in its own dialogs and log (``app/views/window.py``).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from sys import exit

from ..controllers.conversion import Conversion, Converted, NeedsInternet, conversion_needed, convert
from ..models import backup
from ..models.backup import BackupError
from ..models.config import Config
from ..models.i18n import _
from ..models.price_copy import CopyError, LeftOut
from ..models.servers import server_label
from .ui import get_bool_input


def conversion_text(conversion: Conversion) -> str:
    """What converting the prices means and involves, before the player is asked."""
    servers = ", ".join(server_label(server) for server in conversion.servers)
    steps = [_("make a backup of your data in {0};").format(backup.DEFAULT_BACKUP_ROOT)]
    if conversion.download:
        steps.append(_("download the game's item catalogue from the API (an internet connection is needed);"))
    steps.append(
        _("copy the prices to data/prices/. The old files, in data/servers/, are neither changed nor deleted.")
    )
    listed = "\n".join(f"  {number}. {step}" for number, step in enumerate(steps, start=1))
    return _(
        "Prices are now kept by each item's id in the game, no longer by name: two items may have "
        "the same name, and names change with the game's language.\n"
        "The prices of these servers are still kept by name: {0}.\n"
        "To go on, the program will:\n"
        "{1}\n"
        "A price whose name is not in the game's catalogue, or is the name of more than one item, "
        "is not copied: the program says which, so you can read or type them again."
    ).format(servers, listed)


def left_out_text(left: LeftOut) -> str:
    """Why a saved price was not copied: its name is no item's, or several items'."""
    if left.matches == 0:
        return _("{0}: [{1}] is not in the game's catalogue").format(left.file, left.name)
    return _("{0}: [{1}] is the name of {2} items").format(left.file, left.name, left.matches)


def converted_text(converted: Converted) -> str:
    """How the conversion went: the backup, each server, and the prices not copied."""
    lines = [_("Backup made in {0}.").format(converted.backup)]
    for server, left_out in converted.left_out.items():
        if not left_out:
            lines.append(_("Prices of {0} converted.").format(server_label(server)))
            continue
        lines.append(
            _("Prices of {0} converted, except {1} that could not be copied:").format(
                server_label(server), len(left_out)
            )
        )
        lines.extend(f"  {left_out_text(left)}" for left in left_out)
    if any(converted.left_out.values()):
        lines.append(_("Read or type these prices again. They are still in the old files, in data/servers/."))
    return "\n".join(lines)


def convert_prices(config: Config, download: Callable[[], None]) -> None:
    """Convert the prices still saved by name, once the player agrees. The program cannot go on
    without them: answering no, or a conversion that fails, ends it, and the next start asks again.
    A damaged data file is raised, for the caller to explain."""
    conversion = conversion_needed()
    if conversion is None:
        return
    print(conversion_text(conversion), end="\n\n")
    if not get_bool_input(_("Convert the prices now? [Y/N] ")):
        print(_("Nothing was changed. The program needs the prices converted to go on, and will ask again next time."))
        exit(0)
    print(_("Converting the prices…"))
    try:
        converted = convert(config, conversion, download)
    except BackupError as error:
        print(
            "\n" + _("The backup could not be made: {0}\nNo price was converted. Nothing was changed.").format(error),
            file=sys.stderr,
        )
        exit(1)
    except NeedsInternet as error:
        print(
            "\n"
            + _(
                "An internet connection is needed once to convert the prices: the game's item catalogue "
                "could not be downloaded ({0}).\n"
                "No price was converted. Try again with internet access."
            ).format(error),
            file=sys.stderr,
        )
        exit(1)
    except CopyError as error:
        print(
            "\n"
            + _("The prices could not be converted: {0}. The conversion will be tried again next time.").format(error),
            file=sys.stderr,
        )
        exit(1)
    print(converted_text(converted), end="\n\n")
