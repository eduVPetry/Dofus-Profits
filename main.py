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
from app.models.config import Config, load_config, save_state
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
    return "ligada" if config.automation else "desligada"


def toggle_automation(config: Config) -> None:
    """Switch reading prices from the game on or off (the player's choice). Saved for the next runs (state.yaml)."""
    config.automation = not config.automation
    save_state(config)
    if config.automation:
        print("Leitura automática de preços ligada: os preços são lidos do jogo.")
    else:
        print("Leitura automática de preços desligada: os preços serão digitados. Nenhum clique ou tecla é enviado.")


def choose_game_language(config: Config) -> None:
    """Ask the game's language; another one is saved for the next runs (state.yaml). Nothing is
    downloaded: every language's names came with the last download. Prices are kept, by item id."""
    languages = list(GAME_LANGUAGES)
    print("========== Idioma do jogo ==========")
    for i, language in enumerate(languages, start=1):
        current = " (atual)" if language == config.game_language else ""
        print(f"{i}. {GAME_LANGUAGES[language]}{current}")
    back = len(languages) + 1
    print(f"{back}. Voltar\n")
    choice = get_integer_input("", low=1, high=back)
    if choice == back or languages[choice - 1] == config.game_language:
        return
    chosen = GAME_LANGUAGES[languages[choice - 1]]
    if change_game_language(config, languages[choice - 1]):
        print(f"Idioma do jogo: {chosen}. Os nomes dos itens estão nesse idioma; os preços foram mantidos.")
    else:
        print(
            f"\nOs nomes em {chosen} ainda não foram baixados: eles vêm com a próxima atualização das receitas, "
            f"ao iniciar com internet. O idioma continua {GAME_LANGUAGES[config.game_language]}.\n"
        )


def quit(config: Config) -> None:
    """Leave the program (the menu's Encerrar)."""
    print("Encerrando...")
    exit(0)


def choose_server(config: Config) -> None:
    """Ask which server's prices to use; the last entry leaves the program."""
    print("========== Servidor ==========")
    for i, server in enumerate(config.servers, start=1):
        print(f"{i}. {server.capitalize()}")
    print(f"{len(config.servers) + 1}. Encerrar\n")
    server_option = get_integer_input("", low=1, high=len(config.servers) + 1)
    if server_option == len(config.servers) + 1:
        quit(config)
    config.current_server = config.servers[server_option - 1]


def menu(config: Config) -> int:
    """Show the menu and return the option chosen."""
    print(f"\n<Servidor: {config.current_server.capitalize()}>")
    print(
        "========== Menu ==========\n"
        "1. Atualizar preços e calcular lucros\n"
        "2. Ver classificação de itens\n"
        "3. Ver preços de recursos\n"
        "4. Reler preços de venda de itens\n"
        "5. Reler preços de compra de recursos\n"
        "6. Escolher servidor\n"
        f"7. Leitura automática de preços: {automation_label(config)}\n"
        f"8. Idioma do jogo: {GAME_LANGUAGES[config.game_language]}\n"
        "9. Encerrar\n"
    )
    return get_integer_input("", low=1, high=9)


# Type alias
MenuFunc = Callable[[Config], None]

PRICES_SAVED = "Os preços obtidos até aqui foram salvos."
INTERRUPTED_MESSAGE = f"\nOperação interrompida. {PRICES_SAVED}"


def report_data_file_error(error: DataFileError) -> None:
    """Explain a data-file problem in Portuguese. The problematic file itself is never written."""
    print(
        "\nErro em um arquivo de dados. A operação foi interrompida e o arquivo abaixo não foi alterado.\n"
        f"Arquivo: {error.path}\n"
        f"Problema: {error.detail}\n"
        "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py).",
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
        print("\nEncerrando...")
        exit(130)
    finally:
        wait_for_pending_notifications(NOTIFY_EXIT_TIMEOUT_SECONDS)


def run() -> None:
    """Check the data, convert the prices still saved by name, refresh the recipes when old, choose
    a server, then run the menu until Encerrar."""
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
                f"\nAviso: não foi possível atualizar as receitas pela API: {error}.\n"
                "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução.\n"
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
        quit,
    ]

    while True:
        choice: int = menu(config)
        handler: MenuFunc = options[choice - 1]
        try:
            handler(config)
        except KeyboardInterrupt:
            # Ctrl+C during an operation returns to the menu; every price already obtained was saved as it came.
            print(INTERRUPTED_MESSAGE)
        except AutomationAborted as abort:
            print(f"\nAutomação interrompida: {abort.reason}. {PRICES_SAVED}")


if __name__ == "__main__":
    main()
