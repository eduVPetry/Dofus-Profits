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
    steps = [_("fazer um backup dos seus dados em {0};").format(backup.DEFAULT_BACKUP_ROOT)]
    if conversion.download:
        steps.append(_("baixar o catálogo de itens do jogo pela API (é preciso estar conectado à internet);"))
    steps.append(
        _("copiar os preços para data/prices/. Os arquivos antigos, em data/servers/, não são alterados nem apagados.")
    )
    listed = "\n".join(f"  {number}. {step}" for number, step in enumerate(steps, start=1))
    return _(
        "Os preços agora são guardados pelo código de cada item no jogo, e não mais pelo nome: "
        "dois itens podem ter o mesmo nome, e os nomes mudam com o idioma do jogo.\n"
        "Os preços destes servidores ainda estão guardados pelo nome: {0}.\n"
        "Para continuar, o programa vai:\n{1}\n"
        "Um preço cujo nome não está no catálogo do jogo, ou é o de mais de um item, não é copiado: "
        "o programa diz quais, para você lê-los ou digitá-los de novo."
    ).format(servers, listed)


def left_out_text(left: LeftOut) -> str:
    """Why a saved price was not copied: its name is no item's, or several items'."""
    if left.matches == 0:
        return _("{0}: [{1}] não está no catálogo do jogo").format(left.file, left.name)
    return _("{0}: [{1}] é o nome de {2} itens").format(left.file, left.name, left.matches)


def converted_text(converted: Converted) -> str:
    """How the conversion went: the backup, each server, and the prices not copied."""
    lines = [_("Backup feito em {0}.").format(converted.backup)]
    for server, left_out in converted.left_out.items():
        if not left_out:
            lines.append(_("Preços de {0} convertidos.").format(server_label(server)))
            continue
        lines.append(
            _("Preços de {0} convertidos, menos {1} que não puderam ser copiados:").format(
                server_label(server), len(left_out)
            )
        )
        lines.extend(f"  {left_out_text(left)}" for left in left_out)
    if any(converted.left_out.values()):
        lines.append(_("Leia ou digite esses preços de novo. Eles continuam nos arquivos antigos, em data/servers/."))
    return "\n".join(lines)


def convert_prices(config: Config, download: Callable[[], None]) -> None:
    """Convert the prices still saved by name, once the player agrees. The program cannot go on
    without them: answering no, or a conversion that fails, ends it, and the next start asks again.
    A damaged data file is raised, for the caller to explain."""
    conversion = conversion_needed()
    if conversion is None:
        return
    print(conversion_text(conversion), end="\n\n")
    if not get_bool_input(_("Converter os preços agora? [S/N] ")):
        print(
            _(
                "Nada foi alterado. O programa precisa dos preços convertidos para continuar, "
                "e vai perguntar de novo na próxima vez."
            )
        )
        exit(0)
    print(_("Convertendo os preços…"))
    try:
        converted = convert(config, conversion, download)
    except BackupError as error:
        print(
            "\n"
            + _("Não foi possível fazer o backup: {0}\nNenhum preço foi convertido. Nada foi alterado.").format(error),
            file=sys.stderr,
        )
        exit(1)
    except NeedsInternet as error:
        print(
            "\n"
            + _(
                "É preciso estar conectado à internet uma vez para converter os preços: o catálogo de itens do jogo "
                "não pôde ser baixado ({0}).\nNenhum preço foi convertido. Tente de novo com acesso à internet."
            ).format(error),
            file=sys.stderr,
        )
        exit(1)
    except CopyError as error:
        print(
            "\n"
            + _("Não foi possível converter os preços: {0}. A conversão será tentada de novo na próxima vez.").format(
                error
            ),
            file=sys.stderr,
        )
        exit(1)
    print(converted_text(converted), end="\n\n")
