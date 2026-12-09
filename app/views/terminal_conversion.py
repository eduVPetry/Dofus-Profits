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
from ..models.price_copy import CopyError, LeftOut
from .ui import get_bool_input


def conversion_text(conversion: Conversion) -> str:
    """What converting the prices means and involves, before the player is asked."""
    servers = ", ".join(server.capitalize() for server in conversion.servers)
    steps = [f"fazer um backup dos seus dados em {backup.DEFAULT_BACKUP_ROOT};"]
    if conversion.download:
        steps.append("baixar o catálogo de itens do jogo pela API (é preciso estar conectado à internet);")
    steps.append(
        "copiar os preços para data/prices/. Os arquivos antigos, em data/servers/, não são alterados nem apagados."
    )
    listed = "\n".join(f"  {number}. {step}" for number, step in enumerate(steps, start=1))
    return (
        "Os preços agora são guardados pelo código de cada item no jogo, e não mais pelo nome: "
        "dois itens podem ter o mesmo nome, e os nomes mudam com o idioma do jogo.\n"
        f"Os preços destes servidores ainda estão guardados pelo nome: {servers}.\n"
        f"Para continuar, o programa vai:\n{listed}\n"
        "Um preço cujo nome não está no catálogo do jogo, ou é o de mais de um item, não é copiado: "
        "o programa diz quais, para você lê-los ou digitá-los de novo."
    )


def left_out_text(left: LeftOut) -> str:
    """Why a saved price was not copied: its name is no item's, or several items'."""
    why = "não está no catálogo do jogo" if left.matches == 0 else f"é o nome de {left.matches} itens"
    return f"{left.file}: [{left.name}] {why}"


def converted_text(converted: Converted) -> str:
    """How the conversion went: the backup, each server, and the prices not copied."""
    lines = [f"Backup feito em {converted.backup}."]
    for server, left_out in converted.left_out.items():
        if not left_out:
            lines.append(f"Preços de {server.capitalize()} convertidos.")
            continue
        lines.append(
            f"Preços de {server.capitalize()} convertidos, menos {len(left_out)} que não puderam ser copiados:"
        )
        lines.extend(f"  {left_out_text(left)}" for left in left_out)
    if any(converted.left_out.values()):
        lines.append("Leia ou digite esses preços de novo. Eles continuam nos arquivos antigos, em data/servers/.")
    return "\n".join(lines)


NOT_CONVERTED = "Nenhum preço foi convertido."


def convert_prices(config: Config, download: Callable[[], None]) -> None:
    """Convert the prices still saved by name, once the player agrees. The program cannot go on
    without them: answering no, or a conversion that fails, ends it, and the next start asks again.
    A damaged data file is raised, for the caller to explain."""
    conversion = conversion_needed()
    if conversion is None:
        return
    print(conversion_text(conversion), end="\n\n")
    if not get_bool_input("Converter os preços agora? [S/N] "):
        print(
            "Nada foi alterado. O programa precisa dos preços convertidos para continuar, "
            "e vai perguntar de novo na próxima vez."
        )
        exit(0)
    print("Convertendo os preços…")
    try:
        converted = convert(config, conversion, download)
    except BackupError as error:
        print(f"\nNão foi possível fazer o backup: {error}\n{NOT_CONVERTED} Nada foi alterado.", file=sys.stderr)
        exit(1)
    except NeedsInternet as error:
        print(
            "\nÉ preciso estar conectado à internet uma vez para converter os preços: o catálogo de itens do jogo "
            f"não pôde ser baixado ({error}).\n{NOT_CONVERTED} Tente de novo com acesso à internet.",
            file=sys.stderr,
        )
        exit(1)
    except CopyError as error:
        print(
            f"\nNão foi possível converter os preços: {error}. A conversão será tentada de novo na próxima vez.",
            file=sys.stderr,
        )
        exit(1)
    print(converted_text(converted), end="\n\n")
