# Architecture

How Dofus Profits is put together, for anyone reading or changing the code. It describes the code as it is now. What is still to be done is in [`ROADMAP.md`](ROADMAP.md); the history of how the code got here is in the Git log and the pull requests. How to install, use and test the program is in the [README](../README.md).

## What the program does

Dofus Profits tells a *Dofus* player which items are worth manufacturing. For each item a profession can manufacture, it compares what the item sells for in the game's market with what its ingredients cost there. Then it ranks the items by profit, return on investment, level or experience.

Recipes come from a public API ([dofusdu.de](https://api.dofusdu.de)). Market prices come from the game itself. They are either read off the screen, by moving the mouse, typing in the market's search box and reading the result with OCR, or typed in by the player. Reading from the screen is the player's choice, switched in the window. It is off by default: the prices are typed.

The program is a **desktop window** (`window.py`, built on Qt).

## The repository

```text
window.py           Starts the desktop window
app/
  models/           Data and rules: no screen, no game, no network
  services/         The outside world: the game's screen, mouse and keyboard, the API, notifications
  controllers/      The flows behind the window: price updates, the recipe update, settings and servers
  views/            What the player sees: the window
  fonts/            The window's fonts (Grenze, Alegreya Sans; SIL Open Font Licence)
  icons/            The program's icon (icon.svg, exported to icon.png) and the window's icons
  locale/           The translations of the interface's texts (gettext .po files, compiled to .mo)
config/             config.yaml (shared settings, in git); local.yaml and state.yaml (per user, git-ignored)
data/               The player's prices, recipes and the game's catalogue (git-ignored; see Data)
tests/              pytest suite, in the folders of what it tests: models/, services/, controllers/ and views/, as app/, and
                    packaging/; beside them, the tests of the whole repository (the layers, the translations, the
                    tools). fakes.py fakes the game, the desktop and the clock, and writes the data by name;
                    window_harness.py and update_harness.py open the window and drive it
typings/            Type stubs for libraries that ship none (checked by scripts/check_stubs.py)
scripts/            install_desktop_entry.py (the Linux application menu), check_stubs.py, check_updates.py (lists dependency updates), translations.py (keeps the translation files in step)
docs/               This file, the interface's design (DESIGN.md), the roadmap (what is still open) and the audits (of the code, AUDIT.md; of the interface, UI-AUDIT-2026-12-16.md)
licenses/           Licence texts that go with the program (see THIRD_PARTY_NOTICES.md)
packaging/          Packages the program with PyInstaller (its own environment): build.py, and bundle_licences.py,
                    which puts the licences of all it bundles in the package; bundle_sources.py, which gathers
                    the source code to publish with it; qt_licences.py, which takes from that source code the
                    licences of the code by others inside Qt; built_commit.py, which finds the commit the
                    package is built from; tesseract_files.py, which finds the
                    Tesseract to bundle, downloads its language models, and on Windows copies it into the package; release.py, which puts the
                    packages, their source code and their provenance in a draft release, for the workflow
                    .github/workflows/release.yml; licence_texts/, the licences no package brings;
                    linux/, the container that builds it for Linux
```

## Layers

`app/` is split into four packages. Each may use only the ones above it in this list, and `tests/test_layers.py` fails on any import that goes the other way:

| Package | May use | Holds |
|---|---|---|
| `models` | nothing else in `app/` | Prices and recipes, the pricing and ranking rules, reading and writing the data files, configuration |
| `services` | `models` | The game's screen, mouse, keyboard and clipboard, OCR, the recipe API, notifications, which window has the focus |
| `controllers` | `models`, `services` | The steps of a price update, and running them from the window in a background thread |
| `views` | everything | The Qt window |

The rules are plain functions over small immutable records (dataclasses). Objects are used where there is state to keep or a system to wrap: `PriceBook` (a price file), `Profession` (one profession's data), `GameItems` (the game's catalogue), `automation.Session` (an automation run), and the Qt widgets.

**Items are known by the game's id** (`ItemId`, the API's `ankama_id`): it is the same in every language and never shared, while two items may have the same name. Everything stored, compared or looked up uses the id. Names are only for what the player sees (`GameItems.label`: the name, with the item's level when another item of the same market has that name too), types, and searches in the game's market.

### Modules

**models**

| Module | Purpose |
|---|---|
| `pricing.py` | The money rules: sale tax, what counts as a known price, freshness, `value_item` → `Valuation` (manufacturing cost, profit, ROI, or *incomplete* with what is missing) |
| `numbers.py` | Numbers as each language writes them: `format_kamas` and `format_decimal` in the interface's language (`1.500`, `1,500`, `1 500`), and `parse_price`, a typed price written as the interface's language or the game's writes it |
| `ranking.py` | The sort orders (`SORTS`, and the columns' `COLUMN_ONLY_SORTS`), each named by an id (`sort_named`): profit, level, ROI, manufacturing cost, the two experience-based sorts, name, price, and the ages of the price and of the cost (the oldest first). `rank` puts the best item first |
| `profession.py` | `Profession`: one profession on one server, with its items, recipes and the server's resource prices, and the catalogue that names them, loaded once; `ranking()` |
| `price_book.py` | `PriceBook`: one price file (items or resources), keyed by item id; every price is written to disk as soon as it is set |
| `professions.py` | Which item types each profession manufactures, by the type's id in the API (the same in every language) |
| `names.py` | Comparing names the way a player means them: case, accents and punctuation ignored |
| `languages.py` | The game languages the program knows, and the default |
| `i18n.py` | The interface's language: `_()`, `ngettext`, `pgettext` and `N_()` over Python's `gettext` |
| `dofus_types.py` | The shapes of the saved records (`ItemEntry`, `ResourceEntry`, `GameItem`, `IdRecipeEntry`) |
| `game_items.py` | `GameItems`: the game's catalogue by item id (name, market, level, type, set); how each item is shown (`label`) and ordered (`order`), the items a typed name may mean (`matching`), and the names one market's search cannot tell apart (`shared_in_market`) |
| `game_recipes.py` | Every profession's recipes by item id, and every ingredient some recipe uses |
| `io_utils.py` | Reading and writing JSON safely: atomic writes, and a clear error instead of an empty file when one is damaged |
| `config.py` | `Config`: the settings from `config/*.yaml` |
| `servers.py` | A server's name: `server_name` (kept in lower case, refused when it cannot name a folder on every system) and `server_label` (how it is shown) |
| `path_utils.py` | Where each data file is |
| `clock.py` | The current time, replaceable in tests |

**services**

| Module | Purpose |
|---|---|
| `auto.py` | Reading one price in the game's market: search the name, open the item, capture the screen, OCR (`fetch_equipment_price`, `fetch_resource_price`, `fetch_consumable_price`, `fetch_rune_price`, `fetch_soul_price`, `fetch_creature_price`) |
| `market_screen.py` | Where the search box, the results and the price rows are on a screenshot |
| `market_reading.py` | From the text read in each row to a price (`Reading`): lot sizes, the cheapest unit price, suspicious readings |
| `automation.py` | The safety rules around automated input (see [Automation safety](#automation-safety)) |
| `desktop_entry.py` | The window in the Linux application menu: the `.desktop` entry that `scripts/install_desktop_entry.py` writes, or View > Show in the application menu in the package, and the name (`APP_ID`) the window gives itself so the taskbar matches it to the entry |
| `new_version.py` | Whether a newer version was published: `package_version` (the release's tag the build put in the package; none in the source code, where nothing is asked) and `newer_version` (GitHub's latest release) |
| `desktop.py` | The platform adapter for `automation.py`: which window has the focus, the abort key, the pointer |
| `kwin_focus.py` | The focused window on KDE Plasma under Wayland, asked of KDE's window manager over D-Bus |
| `uinput_input.py` | Mouse and keyboard through Linux virtual devices, for Wayland |
| `image.py` | The image operations of `market_screen.py`, instead of OpenCV (why: in the module) |
| `keyboard_layout.py` | Where a letter is on the active keyboard layout (AZERTY, Dvorak…), for the virtual keyboard |
| `display_server.py` | Whether the session is Wayland |
| `package_environment.py` | Keeps the Linux package's libraries from the programs it starts (Spectacle, xclip) |
| `clipboard.py` | Copying and pasting text (the names searched in the market go through it) |
| `game_api.py` | Downloading the recipes and the game's catalogue from the API. A recipe with an ingredient missing from the catalogue, or without a positive whole quantity, is left out whole: the item is then incomplete, never too cheap |
| `item_icons.py` | The items' pictures: one downloaded from the API and kept in `data/icons/` |
| `https.py` | HTTP sessions that refuse unencrypted connections, even by a redirect |
| `notifier.py` | Notifications on the player's phone through ntfy, sent in the background |

**controllers**

| Module | Purpose |
|---|---|
| `downloads.py` | `Downloads`: the recipes' download and that of the names in another game language, run in the background: at start when the recipes are old (`update_recipes_if_old`), when the player asks (`request_recipes_update`), and when the game language chosen is not on disk (`choose_game_language`); tells the window when one begins and, worded for the player, how it ended |
| `loaded_professions.py` | `LoadedProfessions`: every profession's data on one server, read together and sharing its resource prices; the damaged files left out; the player's settings the ranking uses; the ingredients nobody manufactures |
| `recipes.py` | The recipe update at start: `recipes_outdated` (older than `api_update_hours`, or a file missing: the catalogue in the game's language, or a profession's recipes, as when a new version adds a profession), `update_recipes` (downloads, in the game's language, then records the time in `state.yaml`, and the attempt either way; returns the API's error, for the window to word it); the update the player asks for, `update_recipes_on_request`, refused while `recipes_update_wait` is not over (see [The recipe API's cooldown](#the-recipe-apis-cooldown)); `change_game_language` (saves the new language; downloads nothing, and refuses a language whose catalogue is not on disk); and `download_game_language` (downloads that catalogue, then changes the language) |
| `settings.py` | The thresholds, the notifications and the other settings the player sets: `change_settings` (all at once), `notification_settings` (checks the topic and server typed), `new_topic`. Saved in `state.yaml` once they differ from `config.yaml`; a change that cannot be saved undone |
| `servers.py` | `add_server` and `remove_server`: the player's list saved in `state.yaml`, a change that cannot be saved undone; a removed server's prices stay in `data/prices/<server>/` |
| `refresh.py` | The price-reading loop for one market (`refresh_prices`), with `max_age_hours` saying which prices read from the game to reuse (typed prices are always asked). It reports each step as an event and asks for typed prices through `RefreshIO` |
| `updates.py` | The price updates, market by market: `update_profits` (stale prices of the items shown and their ingredients, each market opened once with `visit_market`) and `update_resources` (stale prices of the resources chosen); `typed_by_hand` (the items whose price is typed). The window supplies `UpdateIO` (`window_update.py`) |
| `window_update.py` | `PriceUpdate`: runs those updates from the window in a background thread; `Bridge` carries calls back to the window's thread |

**views**

| Module | Purpose |
|---|---|
| `startup.py` | `main`: the program's start, from the language and the window lock to the error reports |
| `window.py` | `RankingWindow`: puts the parts below together, gives each tab its data (`load_data`) and has it show its ranking again when the data or the settings change, and locks the window while a price update or a download runs (`_lock`). Also Preferences (`open_preferences`) and the program's language, the keyboard shortcuts, and what it remembers for the next run (its size and place, each tab's choices) |
| `menus.py` | `Menus`: the menu bar's entries, their texts and keys, and which ones an update locks; the window connects them, but for the two only a package has |
| `package_entries.py` | `PackageEntries`: what the menus offer in a package alone, the program in the Linux application menu (`show_in_application_menu`) and a newer version to download (`look_for_new_version`, `open_download_page`) |
| `price_updates.py` | `PriceUpdates`: the price updates of what a tab lists (`update_listed`) or of what is selected in it (`update_selected`), asked first, then run in the background, shown in the panel and stopped (`stop`); tells the window when one begins and, worded for the player, how it ended |
| `update_panel.py` | `UpdatePanel`, under the tables: the update's button and switches, each saying what it does as it is now (switching the reading puts the ingredients of ingredients back to their default), or, while one runs, its progress, what it is at, about how long is left (`Pace`) and Stop; and the log, folded away until something is written in it |
| `update_questions.py` | What a price update asks: the question that starts it, worded with what it covers and how the prices come (`levels_question`, `selection_question`), and the dialogs it opens while it runs (`UpdateDialogs`) |
| `status_bar.py` | `StatusBar`: the status bar, whose errors (`show_error`) have a sign and a colour |
| `questions.py` | `confirm` and `question_box`, message boxes whose buttons say what they do; `ServerNameDialog` |
| `window_lock.py` | The lock an open window holds, so that a second one does not open |
| `market_tab.py` | `MarketTab`: one kind of item's tab (equipment, consumables, resources), its profession (only those with items of that kind), sort, levels, search and buttons; ranks the data the window gives it with those choices (`show_ranking`) and words what it lists (`summary`); opens the dialog that types the prices of what is selected (`open_price_dialog`) and tells the window when any was saved |
| `settings_choice.py` | `SettingsChoice`: opens Settings, saves what is chosen there (`ChosenSettings`) and says which settings changed; the window ranks and shows the tables again |
| `settings_dialog.py` | `SettingsDialog`: the thresholds, the notifications (with a test one) and the other settings, saved together with Save |
| `preferences_dialog.py` | `PreferencesDialog`: the theme (previewed), the font size and the two languages, saved with Save |
| `tips_dialog.py` | `TipsDialog`: Help > Tips, advice for players; the sorts it names come from `ranking.SORTS` |
| `ranking_table.py` | `RankingTable`: the ranked items in groups, and in the Resources tab the ingredients bought; how old each price and each cost's oldest ingredient price are, counted again every minute; their search (by the item's name or its set's) and selection; pointing at a name shows the item's picture and set |
| `item_icons.py` | `IconLoader`: downloads an item's picture in a background thread the first time its name is pointed at, each picture asked for once a run, whether it comes or not |
| `price_dialogs.py` | `PriceDialog` (one item's prices) and `PriceListDialog` (a list an update asks for) |
| `theme.py` | The window's look: the Ivory (light) and Ebony (dark) palettes, after the Ivory and Ebony Dofus; the stylesheet made from them (`stylesheet`, `apply`); the fonts in `app/fonts` (Grenze for titles, Alegreya Sans with tabular figures for the rest); the scales of sizes and spaces; `set_tone`, a text in the profit or loss colour. `apply` also scales every font by the player's size; widgets with a font of their own set it again (`set_fonts`). `tests/views/test_theme.py` checks every text colour's contrast, and every field's edge. How to use it: [`DESIGN.md`](DESIGN.md) |
| `appearance.py` | `Appearance`: the theme and font size chosen, put on the application at once, a theme previewed, and the system's light or dark followed; the window saves the choice and sets its widgets' own fonts and icons again |
| `parts.py` | What rows and dialogs are built from: `make_primary`, `note`, `heading`, `field_group`, `form_layout`, `dialog_layout`; `destroyed_after`, which destroys a dialog as soon as it closes |
| `flow.py` | `FlowLayout`: a row that wraps what does not fit |
| `icons.py` | The icons of `app/icons`, coloured as the theme says |
| `header_band.py` | `HeaderBand`: the band on top, with the program's name and the server, and between them the scales of the mode's dragon: the Ivory Dofus' in light, the Ebony one's in dark |
| `server_choice.py` | `ServerChoice`, on the band: the server chosen, and the buttons that add one to the list or remove it, with their questions |
| `switch.py` | `Switch`: a check box drawn as a switch, for Read prices from the game automatically |
| `update_log.py` | The window's log of an update, one line per name |
| `error_reports.py` | `ErrorReports`: shows the errors nobody handled (a message box) and the program's warnings (the window's log), since a packaged window has no console |
| `qt_texts.py` | Qt's own texts in the interface's language (`translate_qt`) |
| `texts.py` | How prices, names and what a calculation lacks are worded (`format_price`, `bracketed`, `missing_inputs`…) |

## Starting up

`python window.py`: `app/views/startup.main()` loads the configuration, opens `RankingWindow` and calls `Downloads.update_recipes_if_old`: when the recipes are older than `api_update_hours`, or the catalogue or a profession's recipe file is missing, it downloads them from the API (`controllers/recipes.py`); on failure it carries on with the local copy and tries again next time. The recipe update runs in a background thread with the window locked and empty; then the files are read again. Closing the window meanwhile waits for the download to end, so no file is left half replaced.

### The recipe API's cooldown

One download asks the API for the whole catalogue in the game's language, each category in one request (3 in all), and the player cannot make it run often:

- `api_update_hours` is never below `API_COOLDOWN_HOURS` (12, `app/models/config.py`), in `config.yaml` or `state.yaml`; the window's field refuses less.
- A download the player asks for (Settings) is refused within `API_COOLDOWN_HOURS` of the last download that ended well, and within `API_RETRY_MINUTES` (30) of a failed one: the API may be refusing too many requests. The refusal says how long is left, and the window's menu entry is off until then.
- The wait is never longer than the cooldown, even when the computer's clock was set back. It does not apply while the catalogue in the game's language or a profession's recipe file is missing, since they cannot be shown. The download at start follows the threshold only, as before: a failed one is tried again at the next start.
- Changing the game's language downloads that language's catalogue (3 requests), with no wait, only when it is not on disk. The recipes and the time of their last download stay as they are. The catalogue is kept until the next recipe update, so changing back and forth asks the API nothing more.

## How a price update runs

**Update prices…** and **Update selected** share one path:

1. Once the player confirms, `PriceUpdates` (`views/price_updates.py`) calls `update_profits` or `update_resources` (`controllers/updates.py`) through `PriceUpdate` (`controllers/window_update.py`), which builds an `UpdateIO`: how the steps ask questions and show messages, kept apart from Qt so the steps can be tested without it.
2. The items are grouped by the market that sells them (`GameItems.by_market`), in the order equipment, resources, consumables, runes, souls, creatures. For each market, `visit_market` tells the player which market to open and waits until it is ready. `update_profits` opens each market once: first the markets of the items, where it reads the items and then the ingredients sold there too (a trophy's lesser trophy), then the markets of the other ingredients. An ingredient that is one of the items is read once, as an item. The price of every item read that some profession's recipe uses is copied to the server's resource prices (the market's lowest price is both), which every profession's recipes share.
3. `refresh_prices` (`controllers/refresh.py`) goes through the items, by name, then level:
   - **Recent prices read from the game** are kept. A price the player types is always asked, recent or not: the player is there anyway, so a wrong price is fixed by typing it (or with Edit prices), and there is no separate reread.
   - **Names another item of the same market has** (`typed_by_hand`) are left for the player to type: the market's search could open the other item. They are asked by the item's label, so the level tells them apart.
   - **Every other item** is read from the game inside an `automation.Session`, through `auto.fetch_*_price`, searched by its name. Each price is saved the moment it is known.
   - **With reading off**, no session is opened and the whole market is typed, recent prices included.
4. Each step is reported as an event (`ItemStarted`, `PriceRead`, `PriceNotFound`, …). The window writes them to its log (`views/update_log.py`) and progress bar.
5. Names that could not be read are offered for typing at the end, once the whole market is done (items and ingredients in one offer), so the player can leave the program reading and come back to it. `update_profits` also notifies the player's phone after more prices read in one market than the player set (20 by default): what was read, whether the program now waits for the player (to type prices, or to open the next market), and, at the end, the most profitable items. A reading that stops while the player may be away (the game lost the focus, or an error) is notified in every update; a stop of the player's own is not (`AutomationAborted.cause`, `StoppedByPlayer`).

The update runs in a background thread. Every question to the player and every line of the log crosses to the window's thread through `Bridge`. **Stop** stops the update at the next step.

## Pricing rules

The full list, as the player sees it, is in the README's *Pricing rules*. The ones that shape the code:

- **An unknown price is `None`, never 0.** An item missing its price, an ingredient's price or its recipe is *incomplete*. It lists what is missing, shows no cost, profit or ROI, and stays out of the sorts that need the missing value.
- **A manufacturable ingredient costs the cheaper of buying and manufacturing it** (`Profession.valuation`), worked out down every level of the recipes, from any profession's recipe; a tie buys it. Either alone counts when the other is unknown. `Valuation.manufactured_ingredients` names those counted as manufactured. So that the comparison can be made, `Profession.ingredients` also gives the ingredients of the ingredients any profession manufactures, and an update reads their prices. All this only with `Profession.recursive` on, the window's switch Update the ingredients of ingredients, never saved: at start and whenever reading is switched, it goes back to on when prices are read from the game, off when typed; off, every ingredient costs its price and an update reads only the recipes' own ingredients.
- **Profit uses net revenue:** the price minus a 2 % sale tax, rounded up.
- **Resources, consumables, runes, soul stones and the creature market's items are sold in lots** of ×1, ×10, ×100 and ×1000, except pets, petsmounts and mounts (`SINGLE_TYPES`, marked `single` in the catalogue): the creature market sells them one by one, so they are read like equipment. The price is the cheapest *unit* price among the lots read, rounded up as a price to pay and to the nearest kama as a price earned.
- **Lost digits.** OCR sometimes drops digits ("17.500" read as "17"). The digits a price or lot cell shows are counted by their shapes, and a reading with another number of them counts as unreadable: equipment can be typed at the end, and a lot is left out.
- **Suspicious readings.** OCR sometimes drops digits ("7.000" read as "7"), so a unit price under 10 is only accepted when another lot backs it up. A price is also refused when the cheapest lot is at least 5 times below the next one, when a lot size is read twice, or when it is at least 10 times below the saved price (only a fall: a rise is how a wrong saved price gets corrected). Such a reading is suspicious: it is not saved, and the item is incomplete until a trusted price is read or typed.
- **A failed reading is never saved** and never replaces a saved price.
- **Names shared by two items of one market** are always typed, because searching for them can open the other item.

## Automation safety

Automated input only runs inside `automation.Session`, which enforces, on every platform:

- a capability check first. If the screen, mouse, keyboard, OCR or clipboard is missing, nothing is sent and the prices are typed instead;
- no input until the game has the focus. Where the focused window can be known (Windows, X11, KDE under Wayland, and GNOME under Wayland once X has shown it reports the focus there), the session waits for the player to click the game. On macOS, on any other Wayland desktop, and wherever the focus stays unknown for a second as the session starts, nothing is sent and the prices are typed;
- a check before every mouse or keyboard action (`checkpoint()`): the abort key (F8 unless the player chose another function key), the mouse in the top-left corner of the screen (except on GNOME under Wayland, where its position is unknown), or the game losing the focus all stop the run with `AutomationAborted`. A run once stopped stays stopped: every later checkpoint raises again;
- the clipboard put back as it was at the end.

Before each click, `auto.click_on()` also checks that the cursor is still on its target, with a few pixels to spare. If the player moved it off, it is moved back; after three tries nothing is clicked and that item alone is left to be typed. Where the system cannot tell the position (GNOME under Wayland), this check always passes.

OCR does not hold the mouse up: once the prices are on a screenshot, they are read from it in the background while Esc closes the item window and the mouse goes back to the search box. The click there waits for the reading, which is saved first, even when the run is stopped during that movement.

## Data

All paths go through `models/path_utils.py`, relative to a *data root*. Run from the source code, that's the repository itself. The package for players uses a per-user folder instead (`user_data_dir`: `%LOCALAPPDATA%\dofus-profits` on Windows, `~/.local/share/dofus-profits` on Linux), since an update replaces the package's own folder, and takes only `config/config.yaml` from that. The `DOFUS_PROFITS_DATA` environment variable names another data root for either, which then holds `config/config.yaml` too.

| File | Holds | In git |
|---|---|---|
| `data/prices/<server>/<profession>.json` (such as `smith.json`) | Item id → price and when it was read (`ItemEntry`); a file from before the key `sell_price` was renamed `price` is read as if it had the new name | No |
| `data/prices/<server>/resources.json` | Resource id → price and when it was read (`ResourceEntry`), for all professions | No |
| `data/game/items.<language>.json` (such as `items.en.json`) | The game's catalogue in one game language: every item's id → name, market, level, type, set, picture's id, and whether a market of lots sells it one by one (`GameItem`), from the API. The market is `equipment`, `resources`, `consumables`, `runes`, `souls` or `creatures`: an item's API category gives it, except the types the game sells in markets of their own (`TYPE_MARKETS`): Smithmagic runes, shards, gems, potions, orbs and engravings, astral and transcendence runes, and dracorunes and their fragments in the rune market; soul stones in the soul market; capturing nets, pets, petsmounts, mounts (dragoturkeys, rhineetles, seemyools and tamed mounts), mount potions, pet food, makinas and paddock fuels in the creature market. The API does not say which market sells an item, so this list is kept by hand. The game's language's is downloaded with the recipes, which removes the others; another's is downloaded when the player changes to it | No |
| `data/game/recipes/<profession>.json` | Item id → its ingredients' ids and quantities (`IdRecipeEntry`), from the API | No |
| `data/icons/<picture id>.png` | The items' pictures, each downloaded the first time its item's name is pointed at. Not backed up: they can be downloaded again. Several items may share a picture, so they are kept by the picture's id, not the item's | No |
| `config/config.yaml` | Servers (a new player's list), professions, freshness thresholds | Yes |
| `config/local.yaml` | Optional: an ntfy topic written by hand, which wins over the window's | No |
| `config/state.yaml` | When the recipes were last downloaded, and last tried; the reading switch, the game's and the interface's languages, the theme and font size; the ntfy topic set in Settings; the window's size and place and each tab's profession, sort and level range (`TabChoices`); and the player's servers and thresholds once they changed `config.yaml`'s | No |

A damaged file is never overwritten. Loading it raises a `DataFileError` naming the file, and the program stops and says so, leaving the file for the player to fix.

## Testing

- **Tests never touch real data.** Every test runs in its own temporary folder, with `DOFUS_PROFITS_DATA` pointing at it (`tests/conftest.py`); `tests/isolation.py` points it at an empty one before the program is even imported. The run fails if any file under the real data folders changed.
- **The game is faked.** `tests/fakes.py` gives the tests a fake market, a fake desktop and a fake clock. The real safety session runs on the fake windows. The window's tests drive the real Qt widgets off-screen. Tests write and read the data by name: the harness gives each name an id in the catalogue it writes; items that share a name are given by their ids.
- **One file per module.** A module's tests are in the file named after it, in the folder of its layer; a module with too many for one file has one per topic, named after the module first (`test_market_tab.py`, `test_market_tab_sorting.py`). `tests/views/test_window.py` holds only what belongs to no part of the window.
- **The window's tests share their setup.** `tests/window_harness.py` opens the window, acts on it as the player does and reads what it shows; `tests/update_harness.py` gives a window whose update reads from the fake market, with the player's answers. The fixtures in `tests/views/conftest.py` apply to that folder only: there, no test reaches the real clipboard, and an update's notifications are recorded instead of sent.
- **Programs outside `app/`** are not packages, so their tests load them by file: `load_script` (`tests/script_loader.py`) those of `scripts/`, and the `packaging_module` fixture (`tests/packaging/conftest.py`) those of `packaging/`, which import each other.
- **Real captures, when available.** Screenshots of the game saved by a real run can be replayed through the whole reading path (`tests/services/test_auto.py`, `tests/services/test_market_screen.py`). They show the player's chat and character, so they are git-ignored and those tests are skipped without them.
- **Checks beyond tests:** strict mypy (on Linux and as Windows), ruff (which also requires a docstring on every public module, class and function), deptry (dependencies declared vs. used), the layer test, and `scripts/check_stubs.py`. CI runs them all: the tests and the stub check on Linux and on Windows, the rest on Linux.

## Languages

- **English:** every document, the code, comments and commit messages, and the interface's texts as the code writes them (the `msgid`s that `_()` translates).
- **English identifiers:** professions (`smith`, `tailor`) and markets (`equipment`, `resources`, `consumables`, `runes`, `souls`, `creatures`) are named in English in the code, `config.yaml` and the data files. Each is marked for translation as it is, and shown through `profession_label` and `market_label`, in the interface's language.
- **The interface's language** (`models/i18n.py`): every text the player reads, in the window and the shared code, goes through `_()` (Python's `gettext`); a constant is marked with `N_()` and translated where it is shown. The translations, Portuguese among them, are in `app/locale/<language>/LC_MESSAGES/dofus_profits.po`, compiled to the `.mo` beside it, and a text without one shows in English, the language it is written in. A new player starts in English too (`DEFAULT_LANGUAGE`). `tests/test_translations.py` fails while any language lacks a translation. `scripts/translations.py` extracts the texts and compiles the files; `tests/test_translations.py` fails while they are out of step, or while a text the player reads is not marked. Qt's own buttons (Yes, No) come from the translations Qt ships with.
- **Numbers** (`models/numbers.py`) are shown in the interface's language too: thousands grouped with `.`, `,` or a no-break space, decimals with its mark. A typed price is accepted written as the interface's language or the game's writes it, since the player copies it from the game; prices are whole, so a separator between groups of three is never a decimal mark. The window shows and reads numbers only through it.
- **The game's language** is a separate setting: the names downloaded, typed and read on screen. A new player plays in English (`DEFAULT_LANGUAGE`), as does a `state.yaml` without one. Both settings choose from the same languages (`models/languages.py`).

## Glossary

| Term | Meaning |
|---|---|
| Kamas | The game's currency; every price is a whole number of kamas |
| Profession | A manufacturing job (smith, tailor, …); each manufactures certain item types |
| Server | A game world; each has its own market and prices |
| Market | The in-game marketplace. The program uses six: equipment, resources, consumables, runes (Smithmagic runes and the other Smithmagic items), souls (soul stones) and creatures (capturing nets, pets, mounts, and what is made for them) |
| Recipe | The ingredients and quantities that manufacture an item |
| Lot | Resources, consumables, runes, soul stones and the creature market's items (except pets and mounts) are sold in lots of 1, 10, 100 or 1000 |
| Price | The cheapest offer for an item in the market, whether it is sold or bought |
| Manufacturing cost | The sum of each ingredient's unit cost × quantity: its price, or its own manufacturing cost when the profession manufactures it for less |
| Net revenue | Price minus the 2 % sale tax |
| Profit, ROI | Net revenue − manufacturing cost; profit ÷ manufacturing cost |
| Incomplete | An item whose profit cannot be computed, with the list of what is missing |
| Suspicious reading | A price too low or inconsistent to trust (see Suspicious readings): not saved |
| Stale, fresh | A price older or younger than the threshold in `config.yaml` (`item_update_hours`, `resource_update_hours`) |
| Catalogue | The game's list of items: each one's id, name, level, type and the market that sells it (`data/game/items.<language>.json`) |
| Item id | The game's number for an item (`ankama_id`): the same in every language, never shared. Prices and recipes are stored by it |
| Label | How an item is shown: its name, with its level when another item of the same market has that name too (and its id when the level is the same as well) |
| XP window | The experience sorts only consider items up to 24 levels below the player's level (the default; set in Settings) |

## Comments

A comment or docstring says the reason itself, in plain words. It does not cite a decision code, a phase, a menu number, who decided or when: `tests/test_tooling.py` fails if one does. Every public name has a docstring.

## Design decisions

The decisions that shape the code:

- The 2 % sale tax is rounded up, so profit is never overstated.
- A price of 0, or none, is unknown; it never counts as free.
- Data is found from the code's location (`data/`, not inside `app/`) when run from the source code, and in a per-user folder in the package, so that an update keeps it; `DOFUS_PROFITS_DATA` overrides both.
- A single-digit unit price needs another lot to back it up; otherwise the reading is suspicious and not saved. So is a price far below the next lot's or the saved one.
- Items a sort cannot rank are listed apart, as incomplete.
- Prices that could not be read are offered for typing after the whole market is read.
- A missing level is shown as unknown and never blocks a calculation.
- Esc is pressed only when an item window opened.
- Python 3.15 is the minimum.
- Reading prices from the game is the player's choice; typing them is the default.
- Recipes come from an API; nothing is scraped.
- The four packages and their import rule (see Layers).
- Documents for contributors, and the README, are in English. Every text file uses LF line endings.
- Notifications go to the player's phone through ntfy; there is no e-mail and no password.
- Prices are stored by the game's item id. Names shared by two items of one market are always typed, shown with the item's level.
- The interface's language and the game's language are two settings: English (the default for both), Portuguese, French, Spanish and German. The interface's texts are written in English in the code; every other language is a translation, and every text a player reads is translated. The tests read the program in English.
- Only the names in the game's language are downloaded on the usual schedule; another language's are downloaded when the player changes to it.
- The recipe API is free and shared: it is asked at most every 12 hours, whether the player asks for a download or sets a shorter threshold (see below).
- The player adds and removes servers; a removed server's prices are kept.
- The code, the settings and the data files name professions and markets in English.
- No compatibility with older versions' files: every player starts from a fresh clone.
