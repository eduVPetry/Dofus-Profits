"""Dofus Profits in the terminal: start-up and the menu.

The menu's options are in ``app/views/terminal_options.py``. The window (``window.py``) offers the
same features; both share the update steps (``app/controllers/``) and must always give the same results.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from sys import exit

from app.controllers.recipes import change_game_language, recipes_outdated, update_recipes
from app.models.config import Config, load_config, save_state, saved_interface_language
from app.models.i18n import INTERFACE_LANGUAGES, N_, _, set_language
from app.models.io_utils import DataFileError
from app.models.languages import GAME_LANGUAGES
from app.models.path_utils import DataNotMovedError, check_data_moved
from app.services.automation import AutomationAborted
from app.services.game_api import download_from_api
from app.services.notifier import wait_for_pending_notifications
from app.views.terminal_conversion import convert_prices
from app.views.terminal_options import option1, option2, option3, option4, option5
from app.views.ui import get_integer_input

# ----------------------------------------------------------------------------- the menu


def automation_label(config: Config) -> str:
    """How the menu shows the automatic-reading switch: on or off."""
    return _("ligada") if config.automation else _("desligada")


def toggle_automation(config: Config) -> None:
    """Switch reading prices from the game on or off (the player's choice). Saved for the next runs (state.yaml)."""
    config.automation = not config.automation
    save_state(config)
    if config.automation:
        print(_("Leitura automática de preços ligada: os preços são lidos do jogo."))
    else:
        print(_("Leitura automática de preços desligada: os preços serão digitados. Nenhum clique ou tecla é enviado."))


def choose_game_language(config: Config) -> None:
    """Ask the game's language; another one is saved for the next runs (state.yaml). Nothing is
    downloaded: every language's names came with the last download. Prices are kept, by item id."""
    language = choose_language(_("========== Idioma do jogo =========="), GAME_LANGUAGES, config.game_language)
    if language is None:
        return
    chosen = GAME_LANGUAGES[language]
    if change_game_language(config, language):
        print(
            _("Idioma do jogo: {language}. Os nomes dos itens estão nesse idioma; os preços foram mantidos.").format(
                language=chosen
            )
        )
    else:
        print(
            "\n"
            + _(
                "Os nomes em {language} ainda não foram baixados: eles vêm com a próxima atualização das receitas, "
                "ao iniciar com internet. O idioma continua {current}."
            ).format(language=chosen, current=GAME_LANGUAGES[config.game_language])
            + "\n"
        )


def choose_interface_language(config: Config) -> None:
    """Ask the language the program speaks; another one is used at once and saved for the next runs
    (state.yaml). The game's language does not change."""
    language = choose_language(
        _("========== Idioma do programa =========="), INTERFACE_LANGUAGES, config.interface_language
    )
    if language is None:
        return
    config.interface_language = language
    set_language(language)
    save_state(config)
    print(_("Idioma do programa: {language}.").format(language=INTERFACE_LANGUAGES[language]))


def choose_language(title: str, languages: dict[str, str], current: str) -> str | None:
    """Ask for one of ``languages`` (code -> name in itself), the ``current`` one marked; None to go
    back, or when the current one is chosen again."""
    codes = list(languages)
    print(title)
    for i, code in enumerate(codes, start=1):
        mark = _(" (atual)") if code == current else ""
        print(f"{i}. {languages[code]}{mark}")
    back = len(codes) + 1
    print(f"{back}. {_('Voltar')}\n")
    choice = get_integer_input("", low=1, high=back)
    if choice == back or codes[choice - 1] == current:
        return None
    return codes[choice - 1]


def quit(config: Config) -> None:
    """Leave the program (the menu's Encerrar)."""
    print(_("Encerrando..."))
    exit(0)


def choose_server(config: Config) -> None:
    """Ask which server's prices to use; the last entry leaves the program."""
    print(_("========== Servidor =========="))
    for i, server in enumerate(config.servers, start=1):
        print(f"{i}. {server.capitalize()}")
    print(f"{len(config.servers) + 1}. {_('Encerrar')}\n")
    server_option = get_integer_input("", low=1, high=len(config.servers) + 1)
    if server_option == len(config.servers) + 1:
        quit(config)
    config.current_server = config.servers[server_option - 1]


def menu(config: Config) -> int:
    """Show the menu and return the option chosen."""
    print("\n" + _("<Servidor: {server}>").format(server=config.current_server.capitalize()))
    labels = [_(label) for label in MENU_LABELS]
    labels[6] = labels[6].format(state=automation_label(config))
    labels[7] = labels[7].format(language=GAME_LANGUAGES[config.game_language])
    labels[8] = labels[8].format(language=INTERFACE_LANGUAGES[config.interface_language])
    options = "".join(f"{number}. {label}\n" for number, label in enumerate(labels, start=1))
    print(_("========== Menu ==========") + "\n" + options)
    return get_integer_input("", low=1, high=len(MENU_LABELS))


# The menu's options, in order (``run`` lists what each does)
MENU_LABELS = (
    N_("Atualizar preços e calcular lucros"),
    N_("Ver classificação de itens"),
    N_("Ver preços de recursos"),
    N_("Reler preços de venda de itens"),
    N_("Reler preços de compra de recursos"),
    N_("Escolher servidor"),
    N_("Leitura automática de preços: {state}"),
    N_("Idioma do jogo: {language}"),
    N_("Idioma do programa: {language}"),
    N_("Encerrar"),
)


# Type alias
MenuFunc = Callable[[Config], None]

PRICES_SAVED = N_("Os preços obtidos até aqui foram salvos.")


def interrupted_message() -> str:
    """What Ctrl+C during an operation says, back at the menu."""
    return "\n" + _("Operação interrompida. {saved}").format(saved=_(PRICES_SAVED))


def report_data_file_error(error: DataFileError) -> None:
    """Explain a data-file problem in the interface's language. The problematic file itself is never written."""
    print(
        "\n"
        + _(
            "Erro em um arquivo de dados. A operação foi interrompida e o arquivo abaixo não foi alterado.\n"
            "Arquivo: {path}\n"
            "Problema: {problem}\n"
            "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
        ).format(path=error.path, problem=error.detail),
        file=sys.stderr,
    )


# Time background notifications get to finish when the application exits.
NOTIFY_EXIT_TIMEOUT_SECONDS = 15


def main() -> None:
    """Run the terminal program; a damaged data file, data left in app/ or Ctrl+C ends it with a message."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    try:
        run()
    except DataFileError as error:
        report_data_file_error(error)
        exit(1)
    except DataNotMovedError as error:
        print(f"\n{error}", file=sys.stderr)
        exit(1)
    except KeyboardInterrupt, EOFError:
        # Ctrl+C outside an operation, or input closed (Ctrl+D / Ctrl+Z): leave cleanly.
        print("\n" + _("Encerrando..."))
        exit(130)
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)


def run() -> None:
    """Check the data, convert the prices still saved by name, refresh the recipes when old, choose
    a server, then run the menu until Encerrar."""
    set_language(saved_interface_language())  # first, so that even a problem with the files is told in it
    print("======================== Dofus Profits ========================\n")
    check_data_moved()  # before anything is read or downloaded: data left in app/ would not be seen
    config: Config = load_config()

    # Prices saved by item name are copied to the files by item id, after a backup and the player's yes
    convert_prices(config, download_from_api)

    # Update the recipes from the API when they are older than the threshold
    if recipes_outdated(config):
        error = update_recipes(config, download_from_api)
        if error is not None:  # work offline with the local data; the next start retries
            print(
                "\n"
                + _(
                    "Aviso: não foi possível atualizar as receitas pela API: {error}.\n"
                    "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução."
                ).format(error=error)
                + "\n"
            )

    choose_server(config)

    options: list[MenuFunc] = [
        option1,
        option2,
        option3,
        option4,
        option5,
        choose_server,
        toggle_automation,
        choose_game_language,
        choose_interface_language,
        quit,
    ]

    while True:
        choice: int = menu(config)
        handler: MenuFunc = options[choice - 1]
        try:
            handler(config)
        except KeyboardInterrupt:
            # Ctrl+C during an operation returns to the menu; every price already obtained was saved as it came.
            print(interrupted_message())
        except AutomationAborted as abort:
            print(
                "\n" + _("Automação interrompida: {reason}. {saved}").format(reason=abort.reason, saved=_(PRICES_SAVED))
            )


if __name__ == "__main__":
    main()
