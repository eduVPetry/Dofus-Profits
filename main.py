from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from sys import exit
from typing import cast

from app import automation, clock
from app.auto import fetch_consumable_price, fetch_equipment_price, fetch_resource_price
from app.automation import AutomationAborted, AutomationUnavailable
from app.clipboard import copy
from app.config import Config, load_config, save_state
from app.dofus_types import RecipeEntry
from app.io_utils import (
    DataFileError,
    load_csv_data,
    load_recipes,
    save_data,
)
from app.mailer import SMTPConfig, send_email_in_background, wait_for_pending_emails
from app.market_reading import Reading, normalize_name
from app.path_utils import (
    get_game_data_consumables_path,
    get_game_data_equipment_path,
    get_game_data_resources_path,
    get_profession_path,
    get_recipes_path,
    get_resources_path,
)
from app.price_book import PriceBook
from app.pricing import Valuation, is_fresh, value_item
from app.ranking import XP_SORTS, Entry, rank
from app.refresh import OPTION4_POLICY, OPTION5_POLICY, RefreshIO, enter_manually, option1_policy, refresh_prices
from app.render import format_price, render_items, render_ranking
from app.scraping import ScrapeError, scrape
from app.ui import (
    display_items,
    get_bool_input,
    get_integer_input,
    get_level_interval_input,
    get_names_input,
    get_price_input,
    get_profession_input,
    get_quantities_input,
    get_ready_input,
)

# Market price readers by category (app/auto.py): each returns a Reading.
FetchPrice = Callable[[str], Reading]

# Notify by email when more than this many prices were read by OCR in one category.
NOTIFY_AFTER_READS = 20


# ----------------------------------------------------------------------------- shared helpers
def automation_backend() -> automation.Backend:
    """The desktop adapter. Imported lazily: it needs a graphical session (tests replace this function)."""
    from app.desktop import DesktopBackend

    return DesktopBackend()


def confirm_unverifiable_focus() -> bool:
    print(
        "Atenção: neste sistema não é possível verificar qual janela está em foco (por exemplo, em Wayland).\n"
        "A automação enviará cliques e teclas para a janela que estiver em foco. Para interromper: tecla F8 ou "
        "mouse no canto superior esquerdo da tela."
    )
    return get_bool_input("Deseja continuar mesmo assim? [S/N] ")


def automated_reading() -> AbstractContextManager[automation.Session]:
    """A checked automation session (Q-09). Raises AutomationUnavailable before any input if it cannot run."""
    return automation.session(automation_backend(), confirm_unverifiable_focus)


def report_unavailable(error: AutomationUnavailable) -> None:
    print("A leitura automática de preços não está disponível:")
    for problem in error.problems:
        print(f"  - {problem}")
    print("Nenhum clique ou tecla foi enviado. Os preços podem ser informados manualmente.\n")


def prompt_recipe(item_name: str) -> RecipeEntry:
    """Ask the user for a recipe. The level is not asked: it stays unknown (owner decision D-9)."""
    recipe_resources: list[str] = get_names_input(f'Recursos ("[rec1] [rec2] [rec3] ...) da receita de [{item_name}]: ')

    quantities = get_quantities_input(
        f"Quantidades (separadas por espaço) de recursos da receita de [{item_name}]: ", len(recipe_resources)
    )

    return {
        "recipe": dict(zip(recipe_resources, quantities, strict=True)),
    }


def valuation_of(name: str, recipes: dict[str, RecipeEntry], items: PriceBook, resources: PriceBook) -> Valuation:
    entry = recipes.get(name)
    recipe = entry.get("recipe") if isinstance(entry, dict) else None
    return value_item(recipe, resources.price, items.price(name))


def level_of(name: str, recipes: dict[str, RecipeEntry]) -> int | None:
    entry = recipes.get(name)
    return entry.get("level") if isinstance(entry, dict) else None


def item_rows(
    names: Iterable[str], recipes: dict[str, RecipeEntry], items: PriceBook, resources: PriceBook
) -> list[tuple[str, int | None, Valuation]]:
    return [(name, level_of(name, recipes), valuation_of(name, recipes, items, resources)) for name in names]


def refresh_io(fetch: FetchPrice) -> RefreshIO:
    """The CLI's side effects for the refresh service, looked up at call time (tests replace them here)."""
    return RefreshIO(
        copy=copy,
        ask_price=lambda: get_price_input(end=""),
        read_price=fetch,
        session=automated_reading,
        report_unavailable=report_unavailable,
    )


def classify_by_market(names: set[str]) -> dict[str, set[str]]:
    """Split names by the in-game market that sells them, using the catalogue CSVs."""
    return {
        "equipamentos": names & set(load_csv_data(get_game_data_equipment_path())),
        "recursos": names & set(load_csv_data(get_game_data_resources_path())),
        "consumíveis": names & set(load_csv_data(get_game_data_consumables_path())),
    }


def catalogue_spelling(names: Iterable[str]) -> list[str]:
    """Typed names as the catalogue writes them: recipes look prices up by the exact name, while the
    market search and the title check ignore case and accents. Unknown or ambiguous names are left
    out with a message. Without a catalogue (never downloaded) the names are kept as typed.
    The order is kept and repeats are dropped."""
    catalogue = {
        name
        for path in (get_game_data_equipment_path(), get_game_data_resources_path(), get_game_data_consumables_path())
        for name in load_csv_data(path)
    }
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


def one_market_per_name(names: list[str]) -> dict[str, list[str]]:
    """Like classify_by_market, but each name goes to one market only, keeping the order. A name sold in
    two markets counts as equipment, and so does any name when there is no catalogue."""
    markets = classify_by_market(set(names))
    grouped: dict[str, list[str]] = {}
    for name in names:
        category = next((c for c, sold in markets.items() if name in sold), "equipamentos")
        grouped.setdefault(category, []).append(name)
    return grouped


def fetcher(category: str) -> FetchPrice:
    """OCR price reader for a market category (resolved at call time, so tests can replace the readers)."""
    return {
        "equipamentos": fetch_equipment_price,
        "recursos": fetch_resource_price,
        "consumíveis": fetch_consumable_price,
    }[category]


def notify(config: Config, *, subject: str, text: str) -> None:
    """E-mail the configured recipients. Without config/local.yaml there is no recipient and nothing is sent."""
    settings = config.notifications
    if settings is None:
        print("(Notificação por e-mail não enviada: nenhum destinatário configurado em config/local.yaml.)")
        return
    send_email_in_background(config=SMTPConfig(), to=list(settings.recipients), subject=subject, text=text)


def blacklist_by_category(config: Config) -> dict[str, set[str]]:
    return {
        "equipamentos": set(config.equipment_blacklist),
        "recursos": set(config.resources_blacklist),
        "consumíveis": set(config.consumables_blacklist),
    }


# ----------------------------------------------------------------------------- menu options
def option1(config: Config) -> None:
    """
    (1) Calculate profits.
    """
    thresholds = config.thresholds

    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    profession_path = get_profession_path(config.current_server, profession)
    recipes_path = get_recipes_path(profession)

    items = PriceBook.items(profession_path)
    recipes: dict[str, RecipeEntry] = load_recipes(recipes_path)
    resources = PriceBook.resources(get_resources_path(config.current_server))

    # Prompt user for option
    input_option = get_integer_input(
        "========== Entrada ==========\n1. Manual\n2. Intervalo de nível\n3. Voltar\n\n",
        low=1,
        high=3,
    )
    if input_option == 3:
        return  # User chose to go back to main menu

    if input_option == 1:
        # Ask user for item names
        item_names: list[str] = get_names_input('Itens ("[item1] [item2] [item3] ...") para calcular: ')
    else:  # input_option == 2
        # Ask user for level interval
        start_level, end_level = get_level_interval_input()
        item_names = []
        unknown_level = 0
        for item_name in recipes:
            level = level_of(item_name, recipes)
            if level is None:
                unknown_level += 1
            elif start_level <= level <= end_level:
                item_names.append(item_name)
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
        if item_name not in recipes:
            print(f"A receita de [{item_name}] está faltando. É necessário adicionar sua receita.")
            print(
                f"Pode ser que a profissão selecionada ({profession}) seja incorreta para este item. Neste caso, volte e tente novamente.\n"
            )
            recipes[item_name] = prompt_recipe(item_name)
            save_data(recipes, recipes_path)
            print()

    # Keep every selected item listed, even while its price is unknown (Q-01)
    for item_name in item_names:
        items.ensure_record(item_name)

    blacklists = blacklist_by_category(config)

    def refresh(book: PriceBook, names: set[str], label: str, max_age_hours: int, mail_subject: str) -> None:
        for category, to_extract in classify_by_market(names).items():
            if not to_extract:
                continue

            print(f"Vá para o mercado de {category}.")
            get_ready_input(f"Pronto para iniciar a extração de preços dos {category}? [Entre com s/S] ")

            io = refresh_io(fetcher(category))
            report = refresh_prices(
                book,
                to_extract,
                blacklists[category],
                label=label,
                category=category,
                policy=option1_policy(max_age_hours),
                io=io,
            )

            # Send mail notifying success of the extraction
            subject_category = mail_subject.format(category=category)
            mail_text = f"Os preços dos {subject_category} de {profession} foram extraídos com sucesso."
            if input_option == 2:
                mail_text = f"Os preços dos {subject_category} de {profession} dos níveis {start_level}-{end_level} foram extraídos com sucesso."
            if not report.automation_unavailable and len(report.read) > NOTIFY_AFTER_READS:
                notify(
                    config,
                    subject=f"[Dofus Profits] Preços de {subject_category} de {profession} extraídos com sucesso",
                    text=mail_text,
                )

            # Ask user to manually input the prices that could not be read
            if report.not_found and get_bool_input(
                f"Os preços de alguns {category} não foram encontrados. Deseja atualizá-los manualmente? [S/N] "
            ):
                enter_manually(book, report.not_found, label, io)
                print()

    # Extract item prices
    print("Iniciando a extração de preços de itens craftáveis.", end="\n\n")
    refresh(items, set(item_names), "Preço de venda", thresholds.item_update_hours, "{category} craftáveis")

    # Extract ingredient prices
    target_resources = {resource for item_name in item_names for resource in recipes[item_name]["recipe"]}
    print("Iniciando a extração de preços de recursos para o craft.", end="\n\n")
    refresh(resources, target_resources, "Preço de compra", thresholds.resource_update_hours, "{category}")

    # Display results: derived values are always computed from current prices (BL-02)
    display_items(render_items(item_rows(item_names, recipes, items, resources)))


def option2(config: Config) -> None:
    """
    (2) Ver equipamentos
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    items = PriceBook.items(get_profession_path(config.current_server, profession))
    recipes: dict[str, RecipeEntry] = load_recipes(get_recipes_path(profession))
    resources = PriceBook.resources(get_resources_path(config.current_server))

    # Ask for sort option
    sort_option = get_integer_input(
        "========== Ordenar por ==========\n"
        "1. Lucro\n"
        "2. Nível\n"
        "3. Retorno sobre investimento (ROI)\n"
        "4. Custo de Craft\n"
        "5. min(Preço de Venda, Custo de Craft)\n"
        "6. Custo de Craft/XP\n"
        "7. Lucro*XP\n"
        "8. Voltar\n\n",
        low=1,
        high=8,
    )
    if sort_option == 8:
        return  # User chose to go back to main menu

    # Items with an unknown level cannot be placed by a level filter, the level sort or the XP sorts:
    # they are listed in their own block instead (owner decision D-9).
    entries: list[Entry] = []
    unknown_level: list[tuple[str, int | None, Valuation]] = []
    for name in items.names():
        level = level_of(name, recipes)
        valuation = valuation_of(name, recipes, items, resources)
        if level is None:
            unknown_level.append((name, None, valuation))
        else:
            entries.append(Entry(name, level, valuation))

    user_level: int | None = None
    if sort_option in XP_SORTS:
        user_level = get_integer_input(f"Qual é seu nível de {profession}? ", low=1, high=200)
    else:
        # Filter by level interval
        start_level, end_level = get_level_interval_input()
        entries = [e for e in entries if start_level <= e.level <= end_level]

    ranked, unrankable = rank(entries, sort_option, user_level)
    display_items(
        render_ranking(
            [(e.name, e.level, e.valuation) for e in ranked],
            [(e.name, e.level, e.valuation) for e in unrankable],
            unknown_level,
        )
    )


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
    if sort_option == 1:
        names = sorted(resources.names())
    else:  # sort_option == 2
        # Unknown prices cannot be ordered by price: list them last (D-7). Ties keep the file order, as before.
        names = sorted(
            (n for n in resources.names() if resources.price(n) is not None),
            key=lambda n: cast(int, resources.price(n)),
        )
        names += [n for n in resources.names() if resources.price(n) is None]

    for name in names:
        print(f"[{name}]: {format_price(resources.price(name))}")


def option4(config: Config) -> None:
    """
    (4) Atualizar itens — manual correction workflow (Q-05).

    Unlike option 1 it does not reuse fresh prices and sends no notification.
    When OCR fails, the stored price is kept and the user is asked for the
    price right away (D-8).
    """
    profession = get_profession_input(config.professions)
    if profession is None:
        return  # User chose to go back to main menu

    # Load data
    items = PriceBook.items(get_profession_path(config.current_server, profession))
    recipes: dict[str, RecipeEntry] = load_recipes(get_recipes_path(profession))
    resources = PriceBook.resources(get_resources_path(config.current_server))

    # Ask for the items to update
    item_names = catalogue_spelling(get_names_input('Itens ("[item1] [item2] [item3] ...") a serem atualizados: '))
    if not item_names:
        return

    # Ensure that the item recipe exists; a typed recipe is saved (BL-04). A later API refresh may replace it (D-9).
    for item_name in item_names:
        if item_name not in recipes:
            print(f"A receita de {item_name} está faltando. É necessário adicionar sua receita.\n")
            recipes[item_name] = prompt_recipe(item_name)
            save_data(recipes, get_recipes_path(profession))
        print()

    for name in item_names:
        items.ensure_record(name)

    # Update the prices, one market at a time: potions, planks etc. are not sold with the equipment
    blacklists = blacklist_by_category(config)
    for category, names in one_market_per_name(item_names).items():
        print(f"Vá para o mercado de {category}.")
        get_ready_input(f"Pronto para iniciar a extração de preços dos {category}? [Entre com s/S] ")
        refresh_prices(
            items,
            names,
            blacklists[category],
            label="Preço de venda",
            category=category,
            policy=OPTION4_POLICY,
            io=refresh_io(fetcher(category)),
        )

    display_items(render_items(item_rows(item_names, recipes, items, resources)))


def option5(config: Config) -> None:
    """
    (5) Atualizar recursos
    """
    resources = PriceBook.resources(get_resources_path(config.current_server))

    resources_to_update: set[str] = set(get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: '))
    resources_to_update = set(catalogue_spelling(sorted(resources_to_update)))
    if not resources_to_update:
        return

    io = refresh_io(fetcher("recursos"))
    report = refresh_prices(
        resources,
        resources_to_update,
        config.resources_blacklist,
        label="Preço de compra",
        category="recursos",
        policy=OPTION5_POLICY,
        io=io,
    )

    if report.not_found and get_bool_input(
        "O preço de alguns recursos não foi encontrado. Deseja atualizá-los manualmente? [S/N] "
    ):
        enter_manually(resources, report.not_found, "Preço de compra", io)
        print()
    # Items that use these resources are revalued whenever they are displayed (BL-02).


def quit(config: Config) -> None:
    print("Encerrando...")
    exit(0)


def choose_server(config: Config) -> None:
    print("========== Servidor ==========")
    for i, server in enumerate(config.servers, start=1):
        print(f"{i}. {server.capitalize()}")
    print(f"{len(config.servers) + 1}. Encerrar\n")
    server_option = get_integer_input("", low=1, high=len(config.servers) + 1)
    if server_option == len(config.servers) + 1:
        quit(config)
    config.current_server = config.servers[server_option - 1]


def menu(config: Config) -> int:
    print(f"\n<Servidor: {config.current_server.capitalize()}>")
    print(
        "========== Menu ==========\n"
        "1. Calcular lucros\n"
        "2. Ver preços de itens\n"
        "3. Ver preços de recursos\n"
        "4. Atualizar preços de itens\n"
        "5. Atualizar preços de recursos\n"
        "6. Escolher servidor\n"
        "7. Encerrar\n"
    )
    return get_integer_input("", low=1, high=7)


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
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    try:
        run()
    except DataFileError as error:
        report_data_file_error(error)
        exit(1)
    except KeyboardInterrupt, EOFError:
        # Ctrl+C outside an operation, or input closed (Ctrl+D / Ctrl+Z): leave cleanly.
        print("\nEncerrando...")
        exit(130)
    finally:
        wait_for_pending_emails(EMAIL_EXIT_TIMEOUT_SECONDS)


def run() -> None:
    print("======================== Dofus Profits ========================\n")
    config: Config = load_config()

    # Perform scraping if threshold is reached
    thresholds = config.thresholds
    if not is_fresh(config.last_scraped, thresholds.scraping_update_hours, clock.now()):
        try:
            scrape()
        except ScrapeError as error:
            # REL-01: work offline with the local data; last_scraped is unchanged, so the next start retries
            print(
                f"\nAviso: não foi possível atualizar as receitas pela API: {error}.\n"
                "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução.\n"
            )
        else:
            config.last_scraped = clock.now()
            save_state(config)

    choose_server(config)

    options: list[MenuFunc] = [
        option1,
        option2,
        option3,
        option4,
        option5,
        choose_server,
        quit,
    ]

    while True:
        choice: int = menu(config)
        handler: MenuFunc = options[choice - 1]
        try:
            handler(config)
        except KeyboardInterrupt:
            # Ctrl+C during an operation returns to the menu; every price already obtained is saved (REL-02).
            print(INTERRUPTED_MESSAGE)
        except AutomationAborted as abort:
            print(f"\nAutomação interrompida: {abort.reason}. {PRICES_SAVED}")


if __name__ == "__main__":
    main()
