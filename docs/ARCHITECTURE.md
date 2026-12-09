# Architecture

How Dofus Profits is put together, for anyone reading or changing the code. It describes the code as it is now. The history of how it got here, and the reasons behind each decision, are in [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) and [`CODEBASE_AUDIT.md`](CODEBASE_AUDIT.md). How to install, use and test the program is in the [README](../README.md).

## What the program does

Dofus Profits tells a *Dofus* player which items are worth crafting. For each item a profession can craft, it compares what the item sells for in the game's market with what its ingredients cost there. Then it ranks the items by profit, return on investment, level or experience.

Recipes come from a public API ([dofusdu.de](https://api.dofusdu.de)). Market prices come from the game itself. They are either read off the screen, by moving the mouse, typing in the market's search box and reading the result with OCR, or typed in by the player. Reading from the screen is the player's choice, switched in the menu or the window. It is on by default until the first public release; from then on, typing the prices will be the default.

There are two interfaces over the same code: a **terminal menu** (`main.py`) and a **desktop window** (`window.py`, built on Qt). Both give the same results from the same files.

## The repository

```text
main.py             Terminal menu: starts the program in the terminal
window.py           Starts the desktop window
app/
  models/           Data and rules: no screen, no game, no network
  services/         The outside world: the game's screen, mouse and keyboard, the API, notifications
  controllers/      The flows shared by both interfaces: price updates, the recipe update at start
  views/            What the player sees: the window, and the terminal's input and output
  locale/           The translations of the interface's texts (gettext .po files, compiled to .mo)
config/             config.yaml (shared settings, in git); local.yaml and state.yaml (per user, git-ignored)
data/               The player's prices, recipes and the game's catalogue (git-ignored; see Data)
tests/              pytest suite; flow_harness.py drives the terminal menu end to end
typings/            Type stubs for libraries that ship none (checked by scripts/check_stubs.py)
scripts/            backup_data.py (backs up your data), check_stubs.py, translations.py (keeps the translation files in step)
docs/               This file, the implementation plan (with the decision log) and the codebase audit
packaging/          A proof that the window can be packaged with PyInstaller (its own environment)
```

## Layers

`app/` is split into four packages. Each may use only the ones above it in this list, and `tests/test_layers.py` fails on any import that goes the other way:

| Package | May use | Holds |
|---|---|---|
| `models` | nothing else in `app/` | Prices and recipes, the pricing and ranking rules, reading and writing the data files, configuration |
| `services` | `models` | The game's screen, mouse, keyboard and clipboard, OCR, the recipe API, notifications, which window has the focus |
| `controllers` | `models`, `services` | The steps of a price update, and running them from the window in a background thread |
| `views` | everything | The Qt window, the terminal's prompts and output |

The rules are plain functions over small immutable records (dataclasses). Objects are used where there is state to keep or a system to wrap: `PriceBook` (a price file), `Profession` (one profession's data), `GameItems` (the game's catalogue), `automation.Session` (an automation run), and the Qt widgets.

**Items are known by the game's id** (`ItemId`, the API's `ankama_id`): it is the same in every language and never shared, while two items may have the same name. Everything stored, compared or looked up uses the id. Names are only for what the player sees (`GameItems.label`: the name, with the item's level when another item of the same market has that name too), types, and searches in the game's market.

### Modules

**models**

| Module | Purpose |
|---|---|
| `pricing.py` | The money rules: sale tax, what counts as a known price, freshness, `value_item` → `Valuation` (craft cost, profit, ROI, or *incomplete* with what is missing) |
| `numbers.py` | Numbers as each language writes them: `format_kamas` and `format_decimal` in the interface's language (`1.500`, `1,500`, `1 500`), and `parse_price`, a typed price written as the interface's language or the game's writes it |
| `ranking.py` | The sort orders (`SORTS`): profit, level, ROI, craft cost, the two experience-based sorts, name, sell price |
| `profession.py` | `Profession`: one profession on one server, with its items, recipes and the server's resource prices, and the catalogue that names them, loaded once; `ranking()` |
| `price_book.py` | `PriceBook`: one price file (items or resources), keyed by item id; every price is written to disk as soon as it is set |
| `price_copy.py` | The copy of a server's prices from the files keyed by name to new ones keyed by item id: each name to the one item it means, the rest listed; the old files only read |
| `backup.py` | Backups of the data and settings to a new folder, each file checked (`scripts/backup_data.py` and the program call it) |
| `professions.py` | Which item types each profession crafts, by the type's id in the API (the same in every language) |
| `names.py` | Comparing names the way a player means them: case, accents and punctuation ignored |
| `languages.py` | The game languages the program knows, and the default |
| `i18n.py` | The interface's language: `_()`, `ngettext`, `pgettext` and `N_()` over Python's `gettext` |
| `dofus_types.py` | The shapes of the saved records (`ItemEntry`, `ResourceEntry`, `GameItem`, `IdRecipeEntry`) |
| `game_items.py` | `GameItems`: the game's catalogue by item id (name, market, level, type); how each item is shown (`label`) and ordered (`order`), the items a typed name may mean (`matching`), and the names one market's search cannot tell apart (`shared_in_market`) |
| `game_recipes.py` | Every profession's recipes by item id, and every ingredient some recipe uses |
| `io_utils.py` | Reading and writing JSON safely: atomic writes, and a clear error instead of an empty file when one is damaged |
| `config.py` | `Config`: the settings from `config/*.yaml` |
| `servers.py` | A server's name: `server_name` (kept in lower case, refused when it cannot name a folder on every system) and `server_label` (how it is shown) |
| `path_utils.py` | Where each data file is |
| `english_names.py` | The rename at start of the files older versions named in Portuguese |
| `clock.py` | The current time, replaceable in tests |

**services**

| Module | Purpose |
|---|---|
| `auto.py` | Reading one price in the game's market: search the name, open the item, capture the screen, OCR (`fetch_equipment_price`, `fetch_resource_price`, `fetch_consumable_price`) |
| `market_screen.py` | Where the search box, the results and the price rows are on a screenshot |
| `market_reading.py` | From the text read in each row to a price (`Reading`): lot sizes, the cheapest unit price, suspicious readings |
| `automation.py` | The safety rules around automated input (see [Automation safety](#automation-safety)) |
| `desktop.py` | The platform adapter for `automation.py`: which window has the focus, the abort key, the pointer |
| `kwin_focus.py` | The focused window on KDE Plasma under Wayland, asked of KDE's window manager over D-Bus |
| `uinput_input.py` | Mouse and keyboard through Linux virtual devices, for Wayland |
| `display_server.py` | Whether the session is Wayland |
| `clipboard.py` | Copying and pasting text (the names searched in the market go through it) |
| `game_api.py` | Downloading the recipes and the game's catalogue from the API |
| `notifier.py` | Notifications on the player's phone through ntfy, sent in the background |

**controllers**

| Module | Purpose |
|---|---|
| `conversion.py` | The switch of the saved prices to item ids at start: `conversion_needed` (the servers whose prices are still saved by name) and `convert` (reads every old file first, backs up, downloads the catalogue when it never was, then copies each server's prices) |
| `recipes.py` | The recipe update at start: `recipes_outdated` (older than `api_update_hours`, never downloaded, or the catalogue by item id missing in some game language), `update_recipes` (downloads, every language at once, then records the time in `state.yaml`; returns the API's error, so each interface words it) and `change_game_language` (saves the new language; downloads nothing, and refuses a language whose catalogue was never downloaded) |
| `servers.py` | `add_server` and `remove_server`, for both interfaces: the player's list saved in `state.yaml`, a change that cannot be saved undone; a removed server's prices stay in `data/prices/<server>/` |
| `refresh.py` | The price-reading loop for one market (`refresh_prices`), with a `RefreshPolicy` saying which prices to reuse. It reports each step as an event and asks for typed prices through `RefreshIO` |
| `updates.py` | The three price updates, market by market: `update_profits` (stale prices of the items shown and their ingredients), `update_items` and `update_resources` (reread the items chosen); `typed_by_hand` (the items whose price is typed). The interface supplies `UpdateIO` |
| `window_update.py` | `PriceUpdate`: runs those updates from the window in a background thread; `Bridge` carries calls back to the window's thread |

**views**

| Module | Purpose |
|---|---|
| `window.py` | `RankingWindow`: the conversion of the prices and the recipe update at start (`start_up`), the choices at the top, the two tabs, and the price updates with their questions |
| `ranking_table.py` | `RankingTable`: the ranked items in groups, their search and selection |
| `resource_table.py` | `ResourceTable`: the resource prices, in the order the headers choose |
| `price_dialogs.py` | `PriceDialog` (one item's prices) and `PriceListDialog` (a list an update asks for) |
| `colors.py` | The window's colours |
| `update_log.py` | The window's log of an update, worded as the terminal prints it |
| `ui.py` | The terminal's prompts and input checks |
| `render.py` | The terminal's output (Rich markup) and price formatting |
| `refresh_cli.py` | The terminal's side of a price update: shows its events, asks for prices |
| `terminal_conversion.py` | The terminal's side of the switch to item ids at start: what will happen, the question, how it went |
| `terminal_options.py` | The terminal menu's options 1–5, and the item a typed name means (`choose_item`: the player chooses when several items match) |
| `terminal_update.py` | The terminal's side of the update steps: questions, the game's readers, the desktop, notifications |

## Starting up

**Terminal** (`python main.py`): `main.run()` stops if data is left in `app/`, renames the files older versions named in Portuguese (see [Data](#data)), and loads the configuration. If some server's prices are still saved by item name (`data/servers/`), it explains the change to item ids and asks to convert them (`views/terminal_conversion.py`, `controllers/conversion.py`): every old file is read first, then the data is backed up, the catalogue by item id is downloaded if it never was (the internet is needed once), and each server's prices are copied to `data/prices/`; the prices whose name is no item's, or several items', are listed. Answering no ends the program with nothing changed; a conversion that fails ends it too, and the next start asks again. Then, if the recipes are older than `api_update_hours` or the catalogue by item id is missing, it downloads them from the API (`controllers/recipes.py`); on failure it carries on with the local copy and tries again next time. It then asks for the server and loops over the menu.

**Window** (`python window.py`): `app/views/window.main()` makes the same checks and renames, loads the configuration, opens `RankingWindow` and calls `start_up`. It asks the terminal's question in a dialog, with the same words; on no, the program ends. The conversion, and then the recipe update, run in a background thread with the window locked and empty; then the files are read again. A conversion that fails is explained in a dialog, and the window closes. Closing the window meanwhile waits for the conversion or the download to end, so no file is left half replaced.

## The terminal menu

The menu (`main.py`) calls `option1` to `option5` (`app/views/terminal_options.py`), then `choose_server`, `toggle_automation`, `choose_game_language`, `choose_interface_language` and `quit` (`main.py`). This is what each does, and where it is in the window:

| Option | Menu text (in English) | What it does | In the window |
|---|---|---|---|
| 1 | Update prices and work out profits | Updates the stale prices of a profession's items in a level range, then of their ingredients, then shows the results | **Update prices…**, and **Update selected** with **Every item of the profession** |
| 2 | See the item ranking | Ranks the items by one of the sorts | The **Items** tab |
| 3 | See resource prices | Lists the resource prices | The **Resources** tab |
| 4 | Reread item sell prices | Reads the sell prices of the items named again, even recent ones (to fix a wrong price) | **Reread selected prices**, Items tab |
| 5 | Reread resource buy prices | The same for resources | **Reread selected prices**, Resources tab |
| 6 | Choose, add or remove a server | Switches server, or changes the player's list of servers | The server list, with **+** and **−** |
| 7 | Automatic price reading | Turns reading prices from the game on or off | The **Read prices from the game automatically** switch |
| 8 | Game language | Chooses the game's language: its names are shown, from the catalogue the last download brought; nothing is downloaded, and the prices are kept (by item id) | The **Game language** list, next to the server |
| 9 | Program language | Chooses the language of the program's own texts, apart from the game's: used at once, and saved | The **Program language** list, next to the game's |
| 10 | Quit | Quits | Closing the window |

## How a price update runs

Options 1, 4 and 5 share one path, whichever interface starts them:

1. The interface calls `update_profits`, `update_items` or `update_resources` (`controllers/updates.py`) with an `UpdateIO`. This is how the steps ask questions and show messages without knowing which interface they are in. `terminal_update.update_io` builds it for the terminal, and `PriceUpdate` builds it for the window.
2. The items are grouped by the market that sells them (`GameItems.by_market`), in the order equipment, resources, consumables. For each market, `update_market` tells the player which market to open and waits until it is ready.
3. `refresh_prices` (`controllers/refresh.py`) goes through the items, by name, then level:
   - **Recent prices** are kept, in option 1 only.
   - **Blacklisted names, and names another item of the same market has** (`typed_by_hand`), are left for the player to type: the market's search could open the other item. They are asked by the item's label, so the level tells them apart.
   - **Every other item** is read from the game inside an `automation.Session`, through `auto.fetch_*_price`, searched by its name. Each price is saved the moment it is known.
   - **With reading off**, no session is opened and the whole market is typed.
4. Each step is reported as an event (`ItemStarted`, `PriceRead`, `PriceNotFound`, …). The terminal prints the events (`views/refresh_cli.py`), and the window writes them to its log (`views/update_log.py`) and progress bar.
5. Names that could not be read are offered for typing at the end, once the whole market is done, so the player can leave the program reading and come back to it. A price update (option 1) also notifies the player's phone after more than 20 prices read in one market: what was read, whether the program now waits for the player (to type prices, or to open the next market), and, at the end, the most profitable items. A reading that stops while the player may be away (the game lost the focus, or an error) is notified in every update; a stop of the player's own is not (`AutomationAborted.cause`, `StoppedByPlayer`).

In the window, the update runs in a background thread. Every question to the player and every line of the log crosses to the window's thread through `Bridge`. **Stop** stops the update at the next step.

## Pricing rules

The full list, as the player sees it, is in the README's *Pricing rules*. The ones that shape the code:

- **An unknown price is `None`, never 0.** An item missing its sell price, an ingredient's price or its recipe is *incomplete*. It lists what is missing, shows no cost, profit or ROI, and stays out of the sorts that need the missing value.
- **Profit uses net revenue:** the sell price minus a 2 % sale tax, rounded up.
- **Resources and consumables are sold in lots** of ×1, ×10, ×100 and ×1000. The price is the cheapest *unit* price among the lots read.
- **Suspicious readings.** OCR sometimes drops digits ("7.000" read as "7"), so a unit price under 10 is only accepted when another lot backs it up. Otherwise the reading is suspicious: it is not saved, and the item is incomplete until a trusted price is read or typed.
- **A failed reading is never saved** and never replaces a saved price.
- **Blacklisted names** (`config/config.yaml`), and names shared by two items of one market, are always typed, because searching for them can open the wrong item.

## Automation safety

Automated input only runs inside `automation.Session`, which enforces, on every platform:

- a capability check first. If the screen, mouse, keyboard, OCR or clipboard is missing, nothing is sent and the prices are typed instead;
- no input until the game has the focus. Where the focused window can be known (Windows, X11, KDE under Wayland), the session waits for the player to click the game; elsewhere it asks the player to confirm;
- a check before every mouse or keyboard action (`checkpoint()`): the abort key (F8), the mouse in the top-left corner of the screen, or the game losing the focus all stop the run with `AutomationAborted`;
- the clipboard put back as it was at the end.

## Data

All paths go through `models/path_utils.py`, relative to a *data root*. That's the repository itself, or the folder named by the `DOFUS_PROFITS_DATA` environment variable.

| File | Holds | In git |
|---|---|---|
| `data/prices/<server>/<profession>.json` (such as `smith.json`) | Item id → sell price and when it was read (`ItemEntry`) | No |
| `data/prices/<server>/resources.json` | Resource id → price and when it was read (`ResourceEntry`), for all professions | No |
| `data/game/items.json` | The game's catalogue in Portuguese: every item's id → name, market, level and type (`GameItem`), from the API. The market is `equipment`, `resources` or `consumables`. The other game languages' are `items.en.json`, `items.fr.json`, `items.es.json` and `items.de.json`, downloaded with it | No |
| `data/game/recipes/<profession>.json` | Item id → its ingredients' ids and quantities (`IdRecipeEntry`), from the API or typed | No |
| `data/servers/`, `data/recipes/`, `data/game_data/` | The old form, keyed by item name, with the professions' old Portuguese file names (`ferreiro.json`, `recursos.json`). `data/servers/` is only read, to convert a server's prices at start (`price_copy.py`); the other two are no longer read or written. None is ever deleted or renamed | No |
| `config/config.yaml` | Servers (a new player's list), professions, freshness thresholds, blacklists | Yes |
| `config/local.yaml` | The player's ntfy topic for notifications | No |
| `config/state.yaml` | When the recipes were last downloaded, the reading switch, the game's and the interface's languages, and the player's servers once they changed `config.yaml`'s list | No |

**Older layouts.** Until December 2026 the data folders were inside `app/`. Data still found there would not be seen, so both interfaces refuse to start and name the folders to move (`path_utils.check_data_moved`), rather than carry on as if the player had no data. The backup script copies both places.

Older versions also named the professions and the markets in Portuguese, in the file names (`ferreiro.json`, `recursos.json`) and in the catalogue (`"market": "recursos"`). Both interfaces call `english_names.rename_to_english` at start, before anything is read: it renames those files and rewrites the catalogues' markets, changing nothing else. If a file is there under both names (an older version ran after this one), it changes nothing and the program does not start, naming both files. `config.yaml` may still list the professions by their Portuguese names; they are read as the English ones.

A damaged file is never overwritten. Loading it raises a `DataFileError` naming the file, and the program stops and says so; `scripts/backup_data.py` makes backups.

## Testing

- **Tests never touch real data.** Every test runs in its own temporary folder, with `DOFUS_PROFITS_DATA` pointing at it, and backs up into a folder of its own (`tests/conftest.py`). The run fails if any file under the real data folders changed, or a backup appeared in the player's backup folder.
- **The game is faked.** The flow tests (`tests/flow_harness.py`) drive the real terminal menu with scripted input, a fake market, a fake desktop and a fake clock. The real safety session runs on the fake windows. The window's tests drive the real Qt widgets off-screen. Tests write and read the data by name: the harness gives each name an id in the catalogue it writes; items that share a name are given by their ids.
- **Real captures, when available.** Screenshots of the game saved by a real run can be replayed through the whole reading path (`tests/test_auto.py`, `tests/test_market_screen.py`). They show the player's chat and character, so they are git-ignored and those tests are skipped without them.
- **Checks beyond tests:** strict mypy (on Linux and as Windows), ruff (which also requires a docstring on every public module, class and function), deptry (dependencies declared vs. used), the layer test, and `scripts/check_stubs.py`. CI runs them all: the tests and the stub check on Linux and on Windows, the rest on Linux.

## Languages

- **English:** every document, the code, comments and commit messages, and the interface's texts as the code writes them (the `msgid`s that `_()` translates).
- **English identifiers:** professions (`smith`, `tailor`) and markets (`equipment`, `resources`, `consumables`) are named in English in the code, `config.yaml` and the data files. Each is marked for translation as it is, and shown through `profession_label` and `market_label`, in the interface's language.
- **Portuguese, in the code only:** the old names of the professions and markets, to rename the files older versions wrote and to read an older `config.yaml`; the old files by item name keep them.
- **The interface's language** (`models/i18n.py`): every text the player reads, in the window, the terminal and the shared code, goes through `_()` (Python's `gettext`); a constant is marked with `N_()` and translated where it is shown. The translations, Portuguese among them, are in `app/locale/<language>/LC_MESSAGES/dofus_profits.po`, compiled to the `.mo` beside it, and a text without one shows in English, the language it is written in. A new player starts in English too (`INTERFACE_LANGUAGE_DEFAULT`). `scripts/backup_data.py`, which players run, speaks the language saved, with its own help and errors instead of Python's argument parser, which only speaks English. `tests/test_translations.py` fails while any language lacks a translation. `scripts/translations.py` extracts the texts and compiles the files; `tests/test_translations.py` fails while they are out of step, or while a text the player reads is not marked. Qt's own buttons (Yes, No) come from the translations Qt ships with.
- **Numbers** (`models/numbers.py`) are shown in the interface's language too: thousands grouped with `.`, `,` or a no-break space, decimals with its mark. A typed price is accepted written as the interface's language or the game's writes it, since the player copies it from the game; prices are whole, so a separator between groups of three is never a decimal mark. Both interfaces show and read numbers only through it.
- **The game's language** (`models/languages.py`) is a separate setting: the names downloaded, typed and read on screen. A new player plays in English (`GAME_LANGUAGE_DEFAULT`); Portuguese, the only language before the setting (`ORIGINAL_GAME_LANGUAGE`), is still what a `state.yaml` without one, the old files by name and the old blacklists mean, and its catalogue keeps the name `items.json`.

## Glossary

| Term | Meaning |
|---|---|
| Kamas | The game's currency; every price is a whole number of kamas |
| Profession | A crafting job (smith, tailor, …); each crafts certain item types |
| Server | A game world; each has its own market and prices |
| Market | The in-game marketplace. The program uses three: equipment, resources and consumables |
| Recipe | The ingredients and quantities that craft an item |
| Lot | Resources and consumables are sold in lots of 1, 10, 100 or 1000 |
| Sell price | The cheapest offer for an item in the market |
| Craft cost | The sum of each ingredient's unit price × quantity |
| Net revenue | Sell price minus the 2 % sale tax |
| Profit, ROI | Net revenue − craft cost; profit ÷ craft cost |
| Incomplete | An item whose profit cannot be computed, with the list of what is missing |
| Suspicious reading | A single-digit unit price that no other lot backs up: not trusted, not saved |
| Blacklist | Names whose price is always typed, because the search may open the wrong item |
| Stale, fresh | A price older or younger than the threshold in `config.yaml` (`item_update_hours`, `resource_update_hours`) |
| Catalogue | The game's list of items: each one's id, name, level, type and the market that sells it (`data/game/items.json`) |
| Item id | The game's number for an item (`ankama_id`): the same in every language, never shared. Prices and recipes are stored by it |
| Label | How an item is shown: its name, with its level when another item of the same market has that name too (and its id when the level is the same as well) |
| XP window | The experience sorts only consider items up to 24 levels below the player's level |

## Comments and codes

A comment or docstring says the reason itself, in plain words. It does not cite a decision code, a phase, a menu number, who decided or when: `tests/test_tooling.py` fails if one does (D-33). Those references live in `IMPLEMENTATION_PLAN.md` and `CODEBASE_AUDIT.md`, where you will meet these codes:

- **`D-n`** is a decision by the project's owner. The table in `IMPLEMENTATION_PLAN.md` ("Decisions") has the full text.
- **`R-n`** is a risk listed in the plan.
- **Audit codes** come from `CODEBASE_AUDIT.md`: `Q-n` (questions, answered in the plan), `BL` (business logic), `ARC` (architecture), `PER` (persistence), `CFG` (configuration), `INT` (external integrations), `REL` (reliability), `UI`, `TST` (tests), `DEP` (dependencies), `CQ` (code quality).

The decisions that shape the code:

| Code | Decision |
|---|---|
| D-1 | The 2 % sale tax is rounded up |
| D-2 | A price of 0 in an old file means unknown |
| D-4 | Data is found from the code's location; `DOFUS_PROFITS_DATA` overrides it |
| D-5, D-11 | A single-digit unit price needs another lot to back it up; otherwise the reading is suspicious and not saved |
| D-7 | Items a sort cannot rank are listed apart, as incomplete |
| D-8 | Prices that could not be read are offered for typing after the whole market is read |
| D-9 | A missing recipe can be typed; a missing level is shown as unknown and never blocks a calculation |
| D-10 | Esc is pressed only when an item window opened |
| D-13 | Python 3.15 is the minimum |
| D-20 | The interface will be translated (English, French, Spanish); Portuguese stays the default |
| D-22 | Reading prices from the game is the player's choice; from the first release, typing the prices is the default |
| D-23 | The window behaves exactly like the terminal |
| D-27 | The terminal menu stays |
| D-28 | Recipes come from an API; nothing is scraped |
| D-29 | The four packages and their import rule |
| D-30 | Documents for contributors are in English |
| D-31 | Every text file uses LF line endings |
| D-32 | The player's data is in `data/`, not inside `app/`; data left in the old place stops the program from starting |
| D-33 | Comments and docstrings give the reason, not a code; every public name has a docstring |
| D-34 | The README is in English |
| D-35 | Notifications go to the player's phone through ntfy; there is no e-mail and no password |
| D-36 | Prices are stored by the game's item id. Prices still saved by name are converted at start, after a backup and the player's yes; the old files are never changed or deleted |
| D-37 | A saved price whose name matches several items is not converted, but listed |
| D-38 | Names shared by two items of one market are always typed, shown with the item's level |
| D-39 | The first start after the change needs the internet once; without it nothing is converted |
| D-41 | English, French and Spanish texts drafted in the project, reviewed by the owner |
| D-42 | The interface's language and the game's language are two settings |
| D-43 | The game's language is done before the interface's |
| D-44 | A blacklist per game language, editable by the player |
| D-45 | Every game language's names downloaded at once, on the usual schedule; changing the language downloads nothing |
| D-47 | The player adds and removes servers; a removed server's prices are kept |
| D-48 | German is a fifth language, for the game and the interface alike |
| D-49 | The code, the settings and the data files name professions and markets in English; files with the old Portuguese names are renamed at start |
| D-50 | The interface's texts are written in English in the code; Portuguese is a translation like the others |
| D-51 | English is the interface's default language; every text a player reads is translated, the backup script's too |
| D-52 | English is the game's default language too, and the tests read the program in English |
