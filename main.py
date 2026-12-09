"""Dofus Profits in the terminal: the menu and its options.

The window (``window.py``) offers the same features; both share the update steps
(``app/controllers/``) and must always give the same results.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import replace
from sys import exit

from app.controllers.refresh import RefreshIO
from app.controllers.updates import (
    Notification,
    Stage,
    UpdateIO,
    blacklists,
    update_items,
    update_profits,
    update_resources,
)
from app.models import clock
from app.models.catalogue import names_by_market
from app.models.config import Config, load_config, save_state
from app.models.dofus_types import RecipeEntry
from app.models.io_utils import DataFileError
from app.models.names import normalize_name
from app.models.path_utils import DataNotMovedError, check_data_moved, get_resources_path
from app.models.price_book import PriceBook
from app.models.pricing import is_fresh
from app.models.profession import Profession
from app.models.ranking import SORTS, sort_by_number
from app.services import automation
from app.services.auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price
from app.services.automation import AutomationAborted, AutomationUnavailable
from app.services.clipboard import copy
from app.services.game_api import ApiError, download_from_api
from app.services.mailer import SMTPConfig, send_email_in_background, wait_for_pending_emails
from app.services.market_reading import Reading
from app.views import refresh_cli
from app.views.render import format_price, render_items, render_ranking
from app.views.ui import (
    display_items,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_profession_input,
    get_quantities_input,
    get_ready_input,
)

# Market price readers by category (app/services/auto.py): each returns a Reading.
FetchPrice = Callable[[str], Reading]


# ----------------------------------------------------------------------------- shared helpers
def automation_backend() -> automation.Backend:
    """The desktop adapter. Imported lazily: it needs a graphical session (tests replace this function)."""
    from app.services.desktop import DesktopBackend

    return DesktopBackend()


def confirm_unverifiable_focus() -> bool:
    """Warn that the focused window cannot be checked here, and ask whether to go on."""
    print(
        "Atenção: neste sistema não é possível verificar qual janela está em foco (por exemplo, em Wayland).\n"
        "A automação enviará cliques e teclas para a janela que estiver em foco. Para interromper: tecla F8 ou "
        "mouse no canto superior esquerdo da tela."
    )
    return get_bool_input("Deseja continuar mesmo assim? [S/N] ")


def automated_reading() -> AbstractContextManager[automation.Session]:
    """A checked automation session, so no input reaches another window. Raises AutomationUnavailable before any input if it cannot run."""
    return automation.session(automation_backend(), confirm_unverifiable_focus)


def report_unavailable(error: AutomationUnavailable) -> None:
    """Say why reading from the game is not possible; the prices can still be typed."""
    print("A leitura automática de preços não está disponível:")
    for problem in error.problems:
        print(f"  - {problem}")
    print("Nenhum clique ou tecla foi enviado. Os preços podem ser informados manualmente.\n")


def prompt_recipe(item_name: str) -> RecipeEntry:
    """Ask the user for a recipe. The level is not asked: it stays unknown, and only the level filters and sorts leave the item out."""
    recipe_resources: list[str] = get_names_input(f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{item_name}]: ')

    quantities = get_quantities_input(
        f"Quantidades (separadas por espaço) de recursos da receita de [{item_name}]: ", len(recipe_resources)
    )

    return {
        "recipe": dict(zip(recipe_resources, quantities, strict=True)),
    }


def refresh_io(fetch: FetchPrice, *, automated: bool = True) -> RefreshIO:
    """The CLI's side effects for the refresh service, looked up at call time (tests replace them here).
    ``automated``: the player's choice to read prices from the game; False: every price is typed."""
    return RefreshIO(
        copy=copy,
        ask_prices=lambda label, requests: refresh_cli.ask_prices(requests, copy),
        progress=refresh_cli.show,
        read_price=fetch,
        session=automated_reading,
        report_unavailable=report_unavailable,
        automated=automated,
    )


def catalogue_spelling(names: Iterable[str]) -> list[str]:
    """Typed names as the catalogue writes them: recipes look prices up by the exact name, while the
    market search and the title check ignore case and accents. Unknown or ambiguous names are left
    out with a message. Without a catalogue (never downloaded) the names are kept as typed.
    The order is kept and repeats are dropped."""
    catalogue = set().union(*names_by_market().values())
    if not catalogue:
        return list(dict.fromkeys(names))
    by_key: dict[str, set[str]] = {}
    for known in catalogue:
        by_key.setdefault(normalize_name(known), set()).add(known)

    spelled: dict[str, None] = {}
    for name in names:
        matches = [name] if name in catalogue else sorted(by_key.get(normalize_name(name), ()))
        if len(matches) == 1:
            if matches[0] != name:
                print(f"[{name}] está no catálogo como [{matches[0]}].")
            spelled[matches[0]] = None
        elif matches:
            options = ", ".join(f"[{m}]" for m in matches)
            print(f"[{name}] pode ser {options}: escreva o nome exato. Ignorado.")
        else:
            print(f"[{name}] não está no catálogo do jogo: confira o nome. Ignorado.")
    return list(spelled)


def fetcher(category: str) -> FetchPrice:
    """OCR price reader for a market category (resolved at call time, so tests can replace the readers)."""
    return {
        "equipamentos": fetch_equipment_price,
        "recursos": fetch_resource_price,
        "consumíveis": fetch_consumable_price,
    }[category]


def notify(config: Config, notification: Notification) -> None:
    """E-mail the configured recipients. Without config/local.yaml there is no recipient and nothing is sent."""
    settings = config.notifications
    if settings is None:
        print("(Notificação por e-mail não enviada: nenhum destinatário configurado em config/local.yaml.)")
        return
    send_email_in_background(
        config=SMTPConfig(), to=list(settings.recipients), subject=notification.subject, text=notification.text
    )


STAGE_TEXT = {
    Stage.ITEMS: "Iniciando a extração de preços de itens craftáveis.",
    Stage.INGREDIENTS: "Iniciando a extração de preços de recursos para o craft.",
}


def go_to_market(category: str) -> None:
    """Tell the user which market to open, and wait until they say it is ready."""
    print(f"Vá para o mercado de {category}.")
    get_ready_input(f"Pronto para iniciar a extração de preços dos {category}? [Entre com s/S] ")


def offer_manual_entry(category: str) -> bool:
    """Ask whether to type the prices that could not be read."""
    return get_bool_input(
        f"Os preços de alguns {category} não foram encontrados. Deseja atualizá-los manualmente? [S/N] "
    )


def update_io(config: Config) -> UpdateIO:
    """The terminal's side of the shared update steps (app/controllers/updates.py)."""
    return UpdateIO(
        refresh=lambda category: refresh_io(fetcher(category), automated=config.automation),
        go_to_market=go_to_market,
        offer_manual_entry=offer_manual_entry,
        notify=lambda notification: notify(config, notification),
        stage=lambda stage: print(STAGE_TEXT[stage], end="\n\n"),
    )


# ----------------------------------------------------------------------------- menu options
def option1(config: Config) -> None:
    """
    (1) Atualizar preços e calcular lucros.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession)

    # Prompt user for option
    input_option = get_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de nível\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    levels: tuple[int, int] | None = None
    if input_option == 1:
        # Ask user for item names
        item_names: list[str] = get_names_input('Itens ("[item1] [item2] [item3] ...") para calcular: ')
    else:  # input_option == 2
        # Ask user for level interval
        levels = start_level, end_level = get_level_interval_input()
        item_names, unknown_level = data.recipes_in_levels(start_level, end_level)
        if unknown_level:
            print(f"{unknown_level} receita(s) de {profession} sem nível conhecido não entram no intervalo.")
        if not item_names:
            print(f"Não há itens de {profession} de nível {start_level}-{end_level}.")
            return  # No items in this level range
        print(f"Há {len(item_names)} itens de {profession} de nível {start_level}-{end_level}.")
        if not get_bool_input("Deseja prosseguir? [S/N] "):
            return  # User chose not to procceed

    # Ensure recipes exist
    for item_name in item_names:
        if not data.has_recipe(item_name):
            print(f"A receita de [{item_name}] está faltando. É necessário adicionar sua receita.")
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )
            data.add_recipe(item_name, prompt_recipe(item_name))
            print()

    # Keep every selected item listed, even while its price is unknown: it shows what is missing
    for item_name in item_names:
        data.items.ensure_record(item_name)

    # Items, then their ingredients, market by market (app/controllers/updates.py)
    update_profits(
        data,
        item_names,
        thresholds=config.thresholds,
        blacklists=blacklists(config),
        io=update_io(config),
        levels=levels,
    )

    # Display results: derived values are always computed from current prices, never stored
    display_items(render_items(data.rows(item_names)))


def option2(config: Config) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession)

    # Ask for sort option
    back = len(SORTS) + 1
    choices = "".join(f"{sort.number}. {sort.label}\n" for sort in SORTS)
    sort_option = get_integer_input(
        f"========== Ordenar por ==========\n{choices}{back}. Voltar\n\n",
        low=1,
        high=back,
    )
    if sort_option == back:
        return  # User chose to go back to main menu
    sort = sort_by_number(sort_option)

    if sort.uses_xp:
        user_level = get_integer_input(f"Qual é seu nível de {profession}? ", low=1, high=200)
        ranking = data.ranking(sort, user_level=user_level)
    else:
        ranking = data.ranking(sort, levels=get_level_interval_input())

    # Items with an unknown level are listed in their own block: no level sort can place them
    display_items(render_ranking(ranking.ranked, ranking.incomplete, ranking.unknown_level))


def option3(config: Config) -> None:
    """
    (3) Ver recursos
    """
    sort_option = get_integer_input(
        "========== Ordenar por ==========\n1. Ordem alfabética\n2. Preço\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if sort_option == 3:
        return  # User chose to go back to main menu

    resources = PriceBook.resources(get_resources_path(config.current_server))
    for name in resources.listing(by_price=sort_option == 2):  # the window lists them alike
        print(f"[{name}]: {format_price(resources.price(name))}")


def option4(config: Config) -> None:
    """
    (4) Reler preços de venda de itens: reread prices the player believes are wrong.

    Unlike the price update (1) it does not reuse fresh prices and sends no notification.
    When OCR fails, the stored price is kept; the prices that could not be read
    are offered for typing once the market is read.
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    data = Profession.load(config.current_server, profession)

    # Ask for the items to update
    item_names = catalogue_spelling(get_names_input('Itens ("[item1] [item2] [item3] ...") a serem atualizados: '))
    if not item_names:
        return

    # Ensure that the item recipe exists; a typed recipe is saved at once. A later API refresh may replace it.
    for item_name in item_names:
        if not data.has_recipe(item_name):
            print(f"A receita de {item_name} está faltando. É necessário adicionar sua receita.\n")
            data.add_recipe(item_name, prompt_recipe(item_name))
        print()

    for name in item_names:
        data.items.ensure_record(name)

    # One market at a time: potions, planks etc. are not sold with the equipment (app/controllers/updates.py)
    update_items(data, item_names, blacklists=blacklists(config), io=update_io(config))

    display_items(render_items(data.rows(item_names)))


def option5(config: Config) -> None:
    """
    (5) Reler preços de compra de recursos.
    """
    resources = PriceBook.resources(get_resources_path(config.current_server))

    resources_to_update: set[str] = set(get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))
    resources_to_update = set(catalogue_spelling(sorted(resources_to_update)))
    if not resources_to_update:
        return

    # Rereading resources names no market, since the player is already at the resources market,
    # and its question is about resources, not items
    io = replace(
        update_io(config),
        go_to_market=lambda category: None,
        offer_manual_entry=lambda category: get_bool_input(
            "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
        ),
    )
    update_resources(resources, resources_to_update, blacklist=config.resources_blacklist, io=io)
    # Items that use these resources are revalued whenever they are displayed: nothing derived is stored.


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
        "8. Encerrar\n"
    )
    return get_integer_input("", low=1, high=8)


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


# Time background e-mails get to finish when the application exits.
EMAIL_EXIT_TIMEOUT_SECONDS = 15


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
        wait_for_pending_emails(EMAIL_EXIT_TIMEOUT_SECONDS)


def run() -> None:
    """Check the data, refresh the recipes when old, choose a server, then run the menu until Encerrar."""
    print("======================== Dofus Profits ========================\n")
    check_data_moved()  # before anything is read or downloaded: data left in app/ would not be seen
    config: Config = load_config()

    # Update the recipes from the API when they are older than the threshold
    thresholds = config.thresholds
    if not is_fresh(config.last_api_update, thresholds.api_update_hours, clock.now()):
        try:
            download_from_api()
        except ApiError as error:
            # Work offline with the local data; last_api_update is unchanged, so the next start retries
            print(
                f"\nAviso: não foi possível atualizar as receitas pela API: {error}.\n"
                "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução.\n"
            )
        else:
            config.last_api_update = clock.now()
            save_state(config)

    choose_server(config)

    options: list[MenuFunc] = [
        option1,
        option2,
        option3,
        option4,
        option5,
        choose_server,
        toggle_automation,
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
