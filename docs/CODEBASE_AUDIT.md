# Dofus Profits — Codebase Audit

| | |
|---|---|
| **Audited revision** | `da0a496` (branch `main`, clean working tree) |
| **Audit date** | 2026-12-06 |
| **Scope** | Every tracked file: `main.py`, `app/*.py`, `tests/*.py`, `typings/**`, `config/config.yaml`, `pyproject.toml`, `mypy.ini`, `requirements*.txt`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `README.md`, `LICENSE`, `.gitignore`, plus a read-only look at the git history |
| **Not inspected / not executable** | Live GUI automation (`app/auto.py`) against a running game client; real SMTP delivery; the live `api.dofusdu.de` API (no network calls were made to it); the user's runtime data (`app/servers/`, `app/recipes/`, `app/game_data/` are git-ignored and absent from this checkout) |
| **Mode** | Audit only. No source, config or Git state was modified. The only file added is this report. |

> **Names changed since (owner, 2026-12-08):** the program never scraped web pages; it uses the dofusdu.de API (as this audit found, §1). The names that said scraping were renamed in the code and, to match, in this report: `app/scraping.py` → `app/game_api.py`, `tests/test_scraping.py` → `tests/test_game_api.py`, `scrape()` → `download_from_api()`, `ScrapeError` → `ApiError`, `last_scraped` → `last_api_update`, `thresholds.scraping_update_hours` → `thresholds.api_update_hours`. The finding about the word itself (§1 and the README section) and the path of an old commit (`src/scraping/*.json`) keep the old words; line numbers are those of the audited revision.

> **Modules moved since (owner, 2026-12-08):** `app/` is now four packages (`models`, `views`, `controllers`, `services`; D-29 in the plan). The paths in this report are those of the audited revision.

### How the checks were run

The quality checks ran in a **throwaway copy** of the repository (`git archive HEAD`) with a temporary Python 3.11.18 virtualenv, both in the session scratchpad and outside the repository. The copy was needed because the test suite writes into the working tree (finding **TST-01**). Dependencies were installed unpinned from `requirements.txt` and `dev-requirements.txt`, which is what CI does too (see **DEP-01**).

| Check | Command | Result |
|---|---|---|
| Tests | `pytest` (project `addopts`) | **50 passed**, reported coverage 95 % (see TST-02 for why this number misleads) |
| Lint | `ruff check .` (ruff 0.17.6) | All checks passed |
| Format | `ruff format --check .` | 26 files already formatted |
| Types | `mypy .` (mypy 2.4.1, uses `mypy.ini`) | Success, no issues |
| Types (strict, info only) | `mypy --strict main.py app` | 4 errors (`no-any-return` ×3, `type-arg` ×1) |
| Dependencies | `deptry .` | No issues |
| Complexity (info only) | `ruff --select C901,PLR0912,PLR0915` | `option1`: cyclomatic complexity 41, 45 branches, 151 statements; `option2`: 13; `option4`: 12 / 51 statements |
| Headless import | `python -c "import app.auto"` without `DISPLAY` | `KeyError: 'DISPLAY'` at import time |

Some behaviours were checked with a small probe script against the real functions; those findings are marked **[reproduced]**. The rest come from code reading and are marked **[code-confirmed]** when the faulty path is unambiguous, or **[potential]** when they depend on runtime or game conditions that could not be observed.

---

## 1. Executive Summary

### Overall assessment

Dofus Profits is a small (~1,950 LOC of application code), single-user, interactive CLI. It combines three quite different concerns:

1. **Recipe and catalogue acquisition** from a public REST API (`api.dofusdu.de`). The README calls this "web scraping", but it is not HTML scraping.
2. **Market price acquisition** by driving the game client with simulated mouse and keyboard input and reading prices off the screen with OCR (`app/auto.py`). The README does not mention this, and it is the most fragile part of the system.
3. **Profit calculation and reporting.** The arithmetic is simple (`craft_cost = Σ price × qty`, `profit = sell − cost`, `ROI = profit / cost`).

The tooling foundation is better than usual for a project this size: type hints throughout, TypedDicts for the persisted data, Ruff, mypy, a 4-job CI, pre-commit, pytest with mocks, and even mutation-testing configuration. The pure helper modules (`logic.py`, `config.py`, `game_api.py`'s builders, `ui.py`) are small, readable and tested.

That foundation does not reach where the risk is. **Nearly all real behaviour lives in `main.py`** (869 lines, 5 menu handlers, untested and excluded from the coverage figure). That is also where the most serious defects are:

- **Unknown prices become `0`, and are cached as fresh data.** When OCR fails, the price is stored as `0` with a current timestamp and then trusted for the whole freshness window (2–12 h). Missing ingredient prices also count as `0` in cost calculations. Profit figures can be silently and badly wrong, and that is the application's core output. (**BL-01**, Critical)
- **The JSON persistence can wipe user data.** A corrupt or truncated JSON file is silently read as `{}` and then overwritten on the next save, and writes are not atomic. (**PER-01**, Critical)
- **Several flows lose updates or user input.** The main "Calculate profits" flow overwrites the recalculation it just did for other items of the same profession (**BL-02**, reproduced). The daily recipe refresh deletes recipes the user entered by hand (**PER-03**). Recipes and levels entered in options 2 and 4 are never saved (**BL-04**).
- **A routine network failure blocks the whole application at startup** (**REL-01**). Ctrl+C, an input error, or a crash in the middle of a long OCR session loses every price collected in that session (**REL-02**).
- **Item identity is the display name, but names are not unique.** 103 names are shared by more than one item in a historical API snapshot (**BL-05**).

### Architectural maturity

**Low-to-moderate.** Leaf modules are separated reasonably well, but there is no application or service layer. Orchestration, business rules, I/O and presentation are mixed together in `main.py`, which repeats the same "refresh prices for a set of names" algorithm in five places with small differences (**ARC-02**). That repetition is where the inconsistencies behind BL-01, BL-02 and BL-04 come from.

### Most important strengths

- Small, cohesive leaf modules with clear names (`path_utils`, `io_utils`, `config`, `game_api`, `mailer`).
- The API logic is cleanly split into a pure transform (`build_id_name_map`, `build_recipes`) and the I/O step (`fetch_json`, `download_from_api`), and it is tested.
- Safe YAML loading (`YAML(typ="safe")`), STARTTLS enforcement, and the SMTP password kept in the OS keyring rather than in code.
- An HTTP session with retry and backoff, and explicit timeouts.
- UTF-8 is used explicitly for every file operation, which matters for Portuguese item names.
- Strong intent on quality tooling (CI, mypy, Ruff, mutation testing).

### Most significant weaknesses

- Unknown values are represented as `0`, so a missing price and a real price cannot be told apart (BL-01).
- Persistence is not atomic and silently swallows corruption (PER-01).
- `main.py` is a god module with copy-paste control flow, and it has no tests (ARC-01, ARC-02, TST-02).
- There is no defined failure behaviour: one exception anywhere ends the session and loses its data (REL-01, REL-02).
- The quality gates look stronger than they are: the strict mypy block is never read, coverage skips the riskiest code, and a test damages the developer's data (TST-01…TST-03).

### General recommendation

**Do not rewrite.** The leaf modules are worth keeping. Work in four steps:

1. Put a thin characterization-test harness around the `main.py` flows, with OCR, clipboard and input faked.
2. Fix the Critical and High data-integrity and correctness issues while those tests protect you.
3. Extract a single, tested price-refresh service and a calculation module out of `main.py`.
4. Only then reorganise packages.

The recommended starting point is in §11.

---

## 2. Current Architecture

### 2.1 Actual repository structure

The README's structure section is out of date. The real tree:

```text
Dofus-Profits/
├── main.py                 # 869 LOC — entry point AND all use-case orchestration (not in README)
├── app/
│   ├── __init__.py         # empty
│   ├── auto.py             # 440 LOC — GUI automation + OCR price reader (not in README)
│   ├── config.py           # Config dataclass, YAML load/save
│   ├── dofus_types.py      # TypedDicts: ItemEntry, RecipeEntry, ResourceEntry
│   ├── io_utils.py         # JSON/CSV load/save
│   ├── logic.py            # freshness, craft cost/profit/ROI, cross-profession recompute, rich-markup formatting
│   ├── mailer.py           # SMTP notifications (background thread)
│   ├── path_utils.py       # CWD-relative data paths (not in README)
│   ├── game_api.py         # dofusdu.de REST client + recipe/catalogue builder
│   └── ui.py               # input prompts + rich console output
├── config/config.yaml      # committed: user preferences AND runtime state (last_api_update)
├── tests/                  # 6 test modules, 50 tests (README says tests are a "future improvement")
├── typings/                # hand-written stubs: pyautogui, pynput, pyperclip, pytesseract, pytest_mock
├── pyproject.toml          # ruff, mypy (unused, see TST-03), pytest, coverage, deptry, mutmut
├── mypy.ini                # the mypy config actually used
├── requirements.txt        # 11 runtime deps, all unpinned
├── dev-requirements.txt    # 7 dev deps, all unpinned (not in README)
├── .pre-commit-config.yaml
└── .github/workflows/ci.yml

Runtime data (git-ignored, created on demand relative to the CWD):
app/recipes/<profession>.json        # generated by download_from_api(); also hand-edited by the user via menus
app/servers/<server>/<profession>.json  # per-server item prices + derived craft_cost/profit/roi
app/servers/<server>/recursos.json   # per-server resource prices
app/game_data/{equipments,resources,consumables}.csv  # item-name catalogue per market category
```

### 2.2 Module responsibilities (as implemented)

| Module | Responsibility | Depends on | Notes |
|---|---|---|---|
| `main.py` | Menu loop. The five use cases: calculate profits (`option1`), view items (`option2`), view resources (`option3`), update item prices (`option4`), update resource prices (`option5`). Also server and city selection, the startup API update and the email triggers. | every `app` module, `pyperclip` | Business rules, I/O, presentation and orchestration all mixed together |
| `app/auto.py` | Screen geometry, mouse/keyboard simulation, screenshot capture, OpenCV preprocessing, Tesseract OCR, and per-category price parsing | `numpy`, `cv2`, `pyautogui`, `pynput`, `pytesseract` | Grabs the display and creates input controllers **at import time** |
| `app/game_api.py` | Downloads the three `…/items/{category}/all` endpoints, builds the id→name map and per-profession recipes, writes recipe JSON and catalogue CSVs | `requests`, `urllib3`, `io_utils` | Holds the profession → item-type mapping (domain knowledge) |
| `app/logic.py` | `ensure_fresh`, `update_item` (cost/profit/ROI), `update_all_items_given_resources`, `calculate_profit`/`calculate_roi`, and the formatted output string with Rich colour markup | `path_utils`, `dofus_types` | Mixes domain rules, path resolution and presentation |
| `app/io_utils.py` | Generic JSON and CSV read/write | `dofus_types` | Typed loaders are just `cast()`; no validation |
| `app/config.py` | `Config`/`Thresholds` dataclasses, YAML read/write with custom formatting | `ruamel.yaml`, `path_utils` | No validation |
| `app/path_utils.py` | Builds absolute paths from `Path.cwd()` | — | Depends on the CWD |
| `app/ui.py` | Blocking prompts (`input()`), Rich console wrapper | `rich` | Pure input/output, tested |
| `app/mailer.py` | Sends email over SMTP with STARTTLS on a daemon thread; password from keyring | `smtplib`, `keyring` | Sender account is hard-coded |
| `app/dofus_types.py` | TypedDicts for the persisted JSON | — | `total=False` means every field is optional |

### 2.3 Dependency graph

There are no circular imports. The dependency direction is mostly acceptable at module level. The problems are *what* sits where: domain logic depends on path resolution, presentation lives in `logic.py`, and orchestration lives in the entry point.

**Legend:** solid arrow = Python import between project modules. Dotted arrow = runtime interaction with an external resource, or a dependency that no import statement shows. Third-party libraries are left out, except where they stand for an external resource. Red = untested, high-risk modules.

```mermaid
graph TD
    main[main.py<br/>menus + all use cases] --> ui[app/ui.py]
    main --> logic[app/logic.py]
    main --> io[app/io_utils.py]
    main --> paths[app/path_utils.py]
    main --> config[app/config.py]
    main --> game_api[app/game_api.py]
    main --> auto[app/auto.py]
    main --> mailer[app/mailer.py]
    main --> types[app/dofus_types.py]

    logic --> paths
    logic --> types
    io --> types
    config --> paths
    game_api --> io

    logic -.calls injected load_data and save_data.-> io
    main -.pyperclip copy of item name.-> clip[(system clipboard)]
    auto -.Ctrl+V pastes it into the game.-> clip

    game_api -.HTTPS.-> api[(api.dofusdu.de)]
    auto -.screenshots, mouse and keyboard.-> game[(Dofus client window)]
    auto -.pytesseract subprocess.-> tess[(Tesseract binary)]
    mailer -.SMTP STARTTLS.-> smtp[(smtp.gmail.com)]
    mailer -.-> keyring[(OS keyring)]
    io -.-> fs[(app/servers, app/recipes, app/game_data)]
    config -.-> yaml[(config/config.yaml)]

    classDef hot fill:#fdd,stroke:#c00
    class main,auto hot
```

Notes:
- **`logic` → `io_utils` happens only at runtime.** `logic.py` never imports `io_utils`, but `main.py` passes `load_data`/`save_data` into `update_all_items_given_resources` (`main.py:359-366`). `logic.py` still builds the file paths itself through `path_utils`, so the injection is only half done (ARC-03).
- **`main` and `auto` are coupled through the clipboard, and no import shows it.** `auto.search_store()` presses Ctrl+V on the assumption that the caller has just copied the right item name. Any other clipboard write in between (by the user or another app) makes the game search for the wrong text (INT-02).
- **`game_api` doesn't use `path_utils`.** It builds its own relative `app/...` paths (`app/game_api.py:194`, `201`), so there are two inconsistent ways of locating data (PER-05).

### 2.4 Execution flow

The diagram shows startup and menu option 1 ("Calcular lucros"), the main use case. Options 2–5 are shorter variants of the same steps. Line references are to `main.py` unless stated otherwise.

```mermaid
sequenceDiagram
    participant U as User
    participant M as main.py
    participant S as game_api
    participant A as auto (OCR)
    participant L as logic
    participant FS as JSON/CSV/YAML

    M->>FS: load_config()
    alt last_api_update missing or older than api_update_hours (24h)
        M->>S: download_from_api() - 3 HTTP GETs, about 12 MB in the 2025 snapshot
        S->>FS: overwrite app/recipes/*.json and app/game_data/*.csv
        M->>FS: save_config(last_api_update=now)
    end
    M->>U: choose server (or quit)
    loop menu - option 1 shown
        U->>M: option 1 (Calcular lucros)
        M->>FS: load items, recipes, resources (profession, server)
        M->>U: item names or level range, then prompt for missing recipes (kept in memory)
        M->>FS: load catalogue CSVs (classify names by market category)
        loop per category (equipment, resources, consumables) - items first, then ingredients
            M->>U: "go to the X market", wait for "s"
            Note over M: names still fresh (time_updated within threshold) are reused, no prompt or OCR
            M->>U: manual price for stale blacklisted names
            M->>A: fetch_*_price(name) for the other stale names (clipboard, Ctrl+V, click, screenshot, OCR)
            Note over M: OCR failure (-1) is stored as 0 with time_updated=now (BL-01)
            opt more than 20 non-blacklisted names
                M-)U: background email notification (mailer)
            end
            M->>U: optional manual entry for not-found prices
        end
        M->>L: update_item() for the selected items (in memory)
        M->>L: update_all_items_given_resources()
        L->>FS: load every profession file and its recipes from disk
        L->>FS: save only professions with an item using an updated resource
        M->>FS: save items (overwrites the save above for this profession, BL-02), recipes, resources
        M->>U: render result (rich markup)
    end
```

Everything the session collects stays in memory until the final save (lines 369–371). The only earlier writes are the cross-profession saves inside `update_all_items_given_resources` (`app/logic.py:76-77`). That is why an interruption loses the session's prices (REL-02).

### 2.5 Data model

All persisted data is name-keyed JSON:

- `recipes/<profession>.json`: `{ item_name: { "level": int, "recipe": { ingredient_name: qty } } }`
- `servers/<server>/<profession>.json`: `{ item_name: { sell_price, craft_cost, profit, roi, time_updated } }`. Derived values (`craft_cost`, `profit`, `roi`) are stored next to their inputs.
- `servers/<server>/recursos.json`: `{ resource_name: { price, time_updated } }`
- `game_data/*.csv`: a single `name` column, used only to decide which in-game market a name belongs to.

---

## 3. Detailed Technical Findings

Severity: **Critical / High / Medium / Low**. Type: **Confirmed** (reproduced or unambiguous in code), **Potential** (needs runtime or game confirmation), **Opportunity** (architectural improvement), **Subjective** (preference). Each finding appears once; later sections only cross-reference IDs.

### 3.A Business logic and calculation correctness

#### BL-01 — Unknown prices are stored as `0` and treated as valid, fresh data
- **Severity:** Critical · **Type:** Confirmed [code-confirmed]
- **Where:** `main.py` `option1` lines 203–209 (items) and 312–319 (ingredients); `option4` lines 704–709; `option5` lines 753–760; `app/logic.py` `update_item` line 34 (`resources.get(res, {}).get("price", 0)`) and lines 36–37 (`sell_price` defaults to `0`); `app/auto.py` returns the `-1` sentinel at lines 353, 396, 435.
- **Problem:** When OCR cannot read a price, `fetch_*_price` returns `-1`. Every caller turns it into `price = 0` and **saves `0` with `time_updated = now`**. If the user declines the optional manual-entry prompt (and `option4` never offers one), that `0` passes `ensure_fresh` for the next 12 h (items) or 2 h (resources) and is reused without any further prompt. Separately, `update_item` prices any ingredient missing from `recursos.json` at `0`, and any item with no sell price at `0`.
- **Evidence:** `if price == -1: price = 0 … items[item_name]["sell_price"] = price; items[item_name]["time_updated"] = datetime.now().isoformat()` (lines 204–209). `tests/test_logic.py::test_update_item_handles_missing_resource_price` *locks in* `2*0` for a missing ingredient as the expected behaviour.
- **Why it matters:**
  - An ingredient with an unread price makes craft cost **too low** and profit **too high**. The tool would then recommend crafting unprofitable items, which is the opposite of what it exists for.
  - An item with an unread sell price shows a large negative profit, which hides profitable items.
  - Nothing in the output marks these figures as incomplete.
- **Recommendation:** Represent "unknown" explicitly (`None` / absent), never as `0`. Do not write a timestamp for a price that was not observed. In `update_item`, treat a missing input as "cost unknown": either leave `craft_cost`/`profit` unset or keep a list of missing ingredients, and show that in the output ("profit: ? — missing price for X, Y"). Ask the owner what the intended rule is (Q-01).
- **Regression risk:** Medium. Sorting and display code assume the numeric fields are always present (`main.py` 556–575, `logic.get_item_info_str`), so they need `None`-aware handling. The test above has to change on purpose.

#### BL-02 — "Calculate profits" discards its own recalculation for the current profession — **[reproduced]**
- **Severity:** High · **Type:** Confirmed
- **Where:** `main.py` `option1` lines 354–371.
- **Problem:** The flow runs in this order:
  1. `update_item` for the *selected* items, on the in-memory `items` dict.
  2. `update_all_items_given_resources(...)`, which **loads every profession file from disk again** (including the current one), recalculates every item that uses an updated resource, and saves.
  3. `save_data(items, profession_path)` writes the step-1 in-memory dict, which **overwrites what step 2 wrote** for the current profession.

  The result: other items of the *same* profession that share an updated ingredient keep their old `craft_cost`/`profit`/`roi`. Step 2 also loaded the pre-session version of the current profession file, so it worked from stale sell prices before being overwritten.
- **Evidence:** Probe: two items A and B share ingredient `wood`. After running steps 1–3 exactly as `main.py` does, with `wood` changing from 10 to 50, B on disk is still `{'craft_cost': 10, 'profit': 90, 'roi': 900.0}`.
- **Why it matters:** Option 2 ("view item prices") later shows those stale profits as current.
- **Recommendation:** Save the in-memory profession data *before* the cross-profession recalculation, or exclude the current profession from it, or (better) recompute derived values when reading/displaying instead of storing them (see §8).
- **Regression risk:** Low once characterization tests exist (TST-04).

#### BL-03 — `option4` crashes on any item not already in the price file
- **Severity:** High · **Type:** Confirmed [code-confirmed]
- **Where:** `main.py` `option4` lines 688 and 708: `equipment[equipment_name]["sell_price"] = price`.
- **Problem:** `option1` creates empty entries first (lines 115–117). `option4` does not, so a name that has never been priced on this server raises `KeyError`. Because nothing is saved before that point, the whole interaction is lost (including recipes typed in at lines 637–665).
- **Recommendation:** Use `equipment.setdefault(name, {})`. Better, route this through the shared refresh service (ARC-02).
- **Regression risk:** Low.

#### BL-04 — Recipes and levels entered in `option2`/`option4` are never saved
- **Severity:** High · **Type:** Confirmed [code-confirmed]
- **Where:** `main.py` `option2` lines 394–401 (asks for missing levels; `recipes` is never saved); `option4` lines 637–665 (asks for full recipes; only `equipment` is saved at line 716).
- **Why it matters:** The user is asked again every time. In `option4` the typed recipe is used for that one calculation and then thrown away, so the stored `craft_cost` comes from a recipe that is not stored anywhere.
- **Recommendation:** Save user-entered recipes to a dedicated overrides store (see PER-03), in one place.
- **Regression risk:** Low.

#### BL-05 — The display name is used as the identity key, but names are not unique
- **Severity:** High · **Type:** Confirmed (data) / Potential (impact)
- **Where:** `app/game_api.py` `build_id_name_map` line 139 and `build_recipes` lines 164–171 (keyed by `name`); every JSON store; the CSV catalogues; `main.py` category classification lines 125–129 and 247–251.
- **Evidence:** In the raw API dump preserved in git history (`src/scraping/*.json`, commit `2201b88`, 2025-10-22), 103 names belong to more than one item. 4 of them span more than one market category, and 2 have several craftable variants. Example: `Astuto` is both a Wand (level 59, *escultor*) and a Trophy (level 100, *fabricante*). `Astuto` and `Sortudo` are both on `equipment_blacklist` in `config/config.yaml`, which suggests the blacklist is currently working around this.
- **Why it matters:**
  - `id_to_name` collisions mean an ingredient id can resolve to the wrong name.
  - Recipes for same-named items in one profession overwrite each other.
  - A name found in two catalogue CSVs is priced in **both** categories, with the last write winning.
  - A market search by name can return either item.
- **Recommendation:** Key stored data by `ankama_id` and keep the name as a display attribute. Keep name-based lookup only at the UI boundary, with explicit disambiguation. This is the most invasive data-model change, so do it after tests exist (Stage 3).
- **Regression risk:** High (changes the on-disk format). Needs a one-off migration script.

#### BL-06 — OCR price parsing embeds unverified market assumptions
- **Severity:** Medium · **Type:** Potential
- **Where:** `app/auto.py` `fetch_resource_price` lines 378–401, `fetch_consumable_price` lines 417–440, `fetch_equipment_price` line 353.
- **Assumptions found:**
  1. The resource and consumable price box always shows **exactly four rows in the order ×1, ×10, ×100, ×1000**. The code divides row `i` by `10**i` (line 390). If a row is missing, or the layout changes, the result is off by a factor of 10.
  2. `price > 9` (lines 353, 393) is used as the "valid read" check. That rejects any genuine unit price of 1–9 kamas, which then becomes `-1` → `0` (BL-01). After division, a ×1000 lot priced below 10,000 is also discarded.
  3. The **cheapest unit price across lot sizes** is used as the ingredient cost (line 401). That assumes buying in bulk is always possible and that leftover units have no cost.
  4. Thousands separators are assumed to be `.` (line 154). OCR text containing spaces or line breaks inside a number fails `int()` and is silently read as `0`.
  5. The **first search result** is assumed to be the item searched for (`search_store` lines 287–295). Nothing checks this. A partial-match search can return a different item and its price is recorded under the wrong name.
- **Why it matters:** Each assumption can produce a plausible-looking wrong number that goes straight into the profit calculation.
- **Recommendation:** Pull the pure parsing (`rows → unit price`) out of the screen-capture code so it can be tested with recorded screenshots (TST-05). Record which lot size produced the price. Consider OCR-checking the item title before accepting a price. Ask the owner about rule 3 (Q-02).
- **Regression risk:** Low for the extraction step. Validation changes need real screenshots as fixtures.

#### BL-07 — Profit ignores market fees and lot granularity
- **Severity:** Medium · **Type:** Potential (business rule unknown)
- **Where:** `app/logic.py` `calculate_profit` line 80 (`sell_price - craft_cost`).
- **Problem:** No sale tax, listing fee or other market cost is subtracted. Whether that is intended cannot be determined from the code (Q-03).
- **Recommendation:** If fees apply, add them in one place (`calculate_profit`) as a config parameter, with tests.

#### BL-08 — XP-based ranking: hard-coded tables and a multiplier that has no effect
- **Severity:** Low · **Type:** Confirmed (code) / Potential (rule)
- **Where:** `main.py` `option2` lines 420–543.
- **Observations:**
  - Three 25-entry tables are written inline, with no source or documentation. The nearest curve is chosen by `|level − {50,100,150}|`.
  - `xp_factor = table[user_level − eq_level] * (user_level * 20)`. The `user_level * 20` term is the same for every item in one sort, so it **cannot change the order**. It suggests a formula that is only partly implemented.
  - Option 7 sorts by `profit * xp`. For loss-making items, a larger XP gain makes the score *more negative*, which ranks good-XP loss-makers lower. That is probably the opposite of what "cost per XP" reasoning wants. Option 6 (`craft_cost / xp`) is consistent.
  - The comments contradict each other ("6 = descending, 7 = ascending" vs. "cost per XP → descending" on the option-7 branch). In practice every sort is arranged so the *best* item prints last, at the bottom of the terminal. That convention is not documented (Q-04).
- **Recommendation:** Move the tables and the ranking function into the domain module, cite their source, test the ordering, and confirm the option-7 rule with the owner.

#### BL-09 — Minor calculation and representation inconsistencies
- **Severity:** Low · **Type:** Confirmed
- `calculate_roi` returns `int 0` when `craft_cost <= 0` (`logic.py` line 85), although it is typed `float`. When the cost is unknown this displays "ROI: 0.00%" (see BL-01).
- Derived values (`craft_cost`, `profit`, `roi`) are stored instead of computed, so they can drift from their inputs (one root cause of BL-02).
- Iterating over `set`s (`main.py` 147–212, 255–352, 672–714, 729–763) makes the order of prompts and OCR **random from run to run** (string hash randomisation). That makes logs and screenshots hard to compare.
- No floating-point problems: prices are integers, and only ROI and per-unit division use floats, rounded with `round()` (banker's rounding; irrelevant at this scale).

### 3.B Architecture and design

#### ARC-01 — `main.py` is a god module that holds all use cases
- **Severity:** High · **Type:** Confirmed
- **Where:** `main.py` (869 LOC). `option1` alone is 335 lines, with complexity 41, 45 branches and 151 statements (ruff C901/PLR).
- **Problem:** Use-case orchestration, business rules (blacklists, freshness, not-found handling, email thresholds, XP ranking), the menu, I/O and formatting are all mixed in one file. That file cannot be imported without a display (ARC-04) and is therefore untested (TST-02).
- **Recommendation:** Extract the use cases into an application/service module that receives its collaborators (price source, prompt, store). Keep `main.py` as a thin composition root.
- **Regression risk:** High without characterization tests. Do this in Stage 3, after Stage 2.

#### ARC-02 — The "refresh prices for a set of names" algorithm is copy-pasted five times
- **Severity:** High · **Type:** Confirmed
- **Where:** `main.py` 145–242 (items in option1), 253–352 (ingredients in option1), 668–714 (option4), 733–779 (option5). The recipe-entry prompt is duplicated at 83–112 and 637–666.
- **Problem:** The copies have already diverged:
  - Only option1 checks freshness. Only option1 and option5 offer manual entry for not-found prices; option4 does not track them at all.
  - option4 handles only the equipment category and uses `fetch_equipment_price` even for consumables.
  - The manual-entry prompt for items says *"Preço de compra"* (purchase price) where it should say sale price (line 233).
  - Email notifications are sent only from option1.
  - Some copies replace the whole entry (`items[name] = {...}`, line 238). Others update single fields.
- **Why it matters:** This is the direct cause of BL-01's inconsistent handling, BL-03 and BL-04. Every fix currently has to be applied up to five times.
- **Recommendation:** Write one function, roughly `refresh_prices(names, store, source_for_category, blacklist, max_age, prompt) -> RefreshReport`. The report should list what was fresh, read by OCR, entered manually, or not found. Each menu option then reduces to a few lines.
- **Regression risk:** Medium. The divergences above must be resolved deliberately (Q-05).

#### ARC-03 — Domain logic depends on infrastructure and presentation
- **Severity:** Medium · **Type:** Confirmed
- **Where:**
  - `app/logic.py` imports `path_utils` and builds file paths inside `update_all_items_given_resources` (lines 59–60). Load and save are injected but path resolution is not, so the dependency injection is only partly done.
  - `get_item_info_str` (lines 88–120) produces Rich colour markup and Portuguese UI text.
  - `PROFESSION_TO_ITEM_TYPE` (domain knowledge) lives in `game_api.py`, and the list of professions is repeated in `config.yaml` (CFG-04).
- **Recommendation:** Keep calculation, freshness and ranking pure. Move formatting into the CLI layer. Inject a store object instead of three separate callables plus path helpers.
- **Regression risk:** Low.

#### ARC-04 — `app/auto.py` has import-time side effects
- **Severity:** Medium · **Type:** Confirmed **[reproduced]**
- **Where:** `app/auto.py` line 44 (`SCREEN_WIDTH, SCREEN_HEIGHT = size()`) and lines 124–125 (`MouseController()`, `KeyboardController()`).
- **Evidence:** `import app.auto` without `DISPLAY` raises `KeyError: 'DISPLAY'`. `main.py` imports it at module level, so `main.py` cannot be imported in CI or tests. That is why coverage excludes it (TST-02).
- **Recommendation:** Create the screen geometry and controllers lazily inside a small `MarketReader` object (or functions) that is constructed in `main()`.
- **Regression risk:** Low.

#### ARC-05 — Dead and obsolete code in `app/auto.py`
- **Severity:** Low · **Type:** Confirmed
- **Where:**
  - `STORES` (lines 93–122): several normalised coordinates are **greater than 1** (e.g. `1475 / 1360`), so they are off-screen.
  - `open_store` (257–265) is only called from commented-out lines.
  - `StoreData`/`StoreEntry` are only used by those.
  - `safe_filename` (299–302) is only referenced in comments.
  - The `city` parameter of the three `fetch_*_price` functions is unused.
  - About 40 lines of commented-out debug `imwrite` blocks.
- **Recommendation:** Remove them, or replace the debug blocks with one opt-in `DEBUG_OCR_DIR` setting.

### 3.C Persistence and configuration

#### PER-01 — Silent data loss: corrupt JSON is read as `{}` and later overwritten; writes are not atomic — **[reproduced]**
- **Severity:** Critical · **Type:** Confirmed
- **Where:** `app/io_utils.py` `load_data` lines 34–39 (`except (json.JSONDecodeError, OSError): return {}`) and `save_data` lines 42–49 (writes the target file in place).
- **Problem:** A process killed while `json.dump` is writing (Ctrl+C, a crash, power loss) leaves a truncated file. The next `load_data` returns `{}` without any message. Every flow then saves the in-memory dict, which **replaces months of price history and hand-entered data**. `update_all_items_given_resources` makes truncation more likely: each run rewrites, non-atomically, every profession file that contains an item using an updated resource, not just the one being worked on. `OSError` (for example a permissions problem) is swallowed the same way.
- **Evidence:** Probe: a file containing `{"a": 1,` → `load_data` returns `{}`.
- **Recommendation:**
  - Write to a temp file in the same directory, `fsync`, then `os.replace`. Optionally keep a `.bak` copy.
  - When the JSON cannot be read, **raise** (or move the corrupt file aside and warn). Never return `{}`.
  - Keep "file does not exist → `{}`" separate from "file is corrupt → error".
- **Regression risk:** Low. Tests in `tests/test_io_utils.py` cover the happy paths.

#### PER-02 — `load_data`/`load_csv_data` write to disk when reading
- **Severity:** Low · **Type:** Confirmed
- **Where:** `io_utils.py` lines 28–32 and 58–61. `config.load_config` also calls `mkdir` (line 96), even though `open` raises anyway if the file is missing.
- **Problem:** A read creates directories and empty files. A wrong server or profession name, or a wrong CWD (PER-05), leaves stray files behind instead of failing.
- **Recommendation:** Reads have no side effects. Create files on first save.

#### PER-03 — The daily recipe refresh deletes recipes entered by the user
- **Severity:** High · **Type:** Confirmed [code-confirmed]
- **Where:** `app/game_api.py` `download_from_api` lines 196–198 (`save_data(payload, recipe_filename)` replaces the whole file). `main.py` 107–111 writes user-entered recipes into that **same** file.
- **Problem:** Every `api_update_hours` (24 h), all hand-entered recipes and levels are replaced by whatever the API returns. Items the API does not cover lose their recipe, and the user is asked for it again.
- **Recommendation:** Store downloaded recipes and user overrides separately (e.g. `recipes/<prof>.json` and `recipes/<prof>.overrides.json`) and merge them on read, with overrides taking precedence.
- **Regression risk:** Low.

#### PER-04 — Committed `config/config.yaml` mixes user preferences with runtime state
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `config/config.yaml` (tracked), `main.py` lines 843–847, `config.save_config`.
- **Problem:** `last_api_update` is rewritten in the tracked file on startup (at most once a day), so the working tree regularly shows as dirty. The blacklists are personal tuning committed as if they were defaults. `save_config` rewrites the whole file: comments are not preserved, and the blank-line regex (line 124) is a formatting hack. Defaults and user overrides cannot be told apart.
- **Recommendation:** Commit `config/defaults.yaml`. Keep user overrides and runtime state (`last_api_update`) in a git-ignored user file, or a per-user directory (see PER-05).

#### PER-05 — Data paths depend on the CWD, and data lives inside the source package
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `app/path_utils.py` line 6 (`Path.cwd() / relative`), `app/game_api.py` lines 194 and 201 (bare relative `Path("app/...")`, a second inconsistent mechanism), `config.py` lines 95 and 126.
- **Problem:** Running from any directory other than the repository root silently creates a new, empty data tree there (PER-02). Mutable user data lives under `app/`, inside the code package.
- **Recommendation:** Resolve a single data root once: an environment variable or CLI flag, falling back to `Path(__file__).resolve().parent.parent / "data"` (or `platformdirs`). Pass it explicitly to every path helper.
- **Portability:** `pathlib` is used throughout and all I/O is explicitly UTF-8, which is good. File names with non-ASCII characters (`caçador.json`) work on all three major operating systems.

#### CFG-01 — No configuration validation; `Optional` fields are made non-optional with `cast`
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `config.py` `from_dict` lines 41–62: `thresholds` becomes `None` if missing, then `main.py` lines 44 and 843 do `cast(Thresholds, config.thresholds)`, which fails later with `AttributeError`. Unknown keys inside `thresholds` raise an unhelpful `TypeError`. Nothing checks that `default_city ∈ cities`, that `servers` is non-empty, or that every city has entries in `auto.STORES`.
- **Recommendation:** Validate at load time and raise one clear error per problem (a short hand-written validator is enough; a schema library is optional). Make `thresholds` required, with defaults.

#### CFG-02 — `last_api_update` relies on the value staying quoted in YAML
- **Severity:** Low · **Type:** Potential
- **Where:** `config.py` line 45 accepts `last_api_update` only when it is a `str`. YAML 1.1 timestamp resolution can turn an *unquoted* ISO timestamp into a `datetime` object, which `from_dict` would discard as `None`, causing an API update on every start. `save_config` happens to quote it today; a hand edit could remove the quotes.
- **Recommendation:** Accept both `str` and `datetime`.

#### CFG-03 — Hard-coded addresses and magic numbers
- **Severity:** Medium (privacy) / Low (the rest) · **Type:** Confirmed
- **Where:**
  - A **personal recipient email address** is hard-coded at `main.py` lines 222 and 333 (value deliberately not repeated here).
  - The sender account is hard-coded as the default in `app/mailer.py` line 15.
  - Other magic values: the email threshold `> 20` (lines 219 and 330), the level bounds `1..200` and the window `24` (lines 106, 397, 422, 425), the OCR threshold `9`, and the reference resolution `1360×768`.
- **Why it matters:** The repository is public (CI badge, GitHub URL in the README). The address is published, and anyone who clones the project would send notifications to it if they configured SMTP credentials.
- **Recommendation:** Move the recipient, the sender and the enable flag into user configuration (PER-04), with no default recipient. Give the thresholds names.

#### CFG-04 — The profession list is defined in two places
- **Severity:** Low · **Type:** Confirmed
- **Where:** `config/config.yaml` `professions` (13 entries) and `game_api.PROFESSION_TO_ITEM_TYPE` (13 keys). They match today. If they drift, either a profession has no recipes or recipes are downloaded for a profession that is never shown.
- **Recommendation:** Derive one from the other, or check at startup that they match.

### 3.D External integrations: REST API, OCR automation, email

#### INT-01 — Startup API update is blocking and unguarded *(see REL-01 for the failure path)*
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `app/game_api.py` `download_from_api` lines 176–208, `fetch_json` lines 124–127.
- **Good:** A shared `Session`, `Retry(total=5, backoff_factor=0.5, status_forcelist=(429, 5xx))` and a 30 s timeout.
- **Gaps:**
  - The response shape is not validated. `r.json()` can raise `JSONDecodeError`, and an unexpected payload silently produces empty recipes, which are then *written over the good ones*.
  - Writes are not atomic or transactional across the 13 recipe files and 3 CSVs.
  - `save_csv_data` silently keeps the old CSV when a category comes back empty, while the recipes are replaced, so the two can end up out of sync.
  - The API version and locale (`dofus3/v1/pt`) are hard-coded.
  - About 12 MB is downloaded on every refresh, with no conditional request or caching.
  - `PARAMS` (sort, min/max level) has no effect on correctness and is probably not needed.
- **Recommendation:** Validate the payload (non-empty `items`, expected keys) *before* replacing anything. Write to a staging directory and swap it in. Keep the previous data if the refresh fails.

#### INT-02 — OCR automation is fragile and has no stop mechanism
- **Severity:** High · **Type:** Confirmed (code) / Potential (field behaviour)
- **Where:** `app/auto.py` `search_store` lines 268–296, `fetch_*_price`; `main.py` `copy(name)` before every fetch.
- **Problems:**
  1. Clicks and Ctrl+V go to **whatever window is under the cursor or focused**. There is no check that the game window is in front. A long batch (`option1` over a level range can be hundreds of items) keeps clicking and pasting even if the user switches windows.
  2. **No stop mechanism.** pynput bypasses `pyautogui.FAILSAFE`, and Ctrl+C only reaches the terminal if the terminal has focus.
  3. On a failed read, `fetch_resource_price`/`fetch_consumable_price` return **before** `press_esc()` (lines 395–396 and 434–435), so the item window stays open. `fetch_equipment_price` always closes it. The next search starts from a different screen state.
  4. The user's clipboard is overwritten on every item.
  5. Scaling coordinates by both screen width and height assumes the game UI scales linearly on both axes. At aspect ratios other than the 1360×768 reference (16:10, ultrawide, multi-monitor, HiDPI), the regions may miss **[potential]**.
  6. pyautogui screenshots and pynput global input are limited or unavailable under native **Wayland** sessions (the default on current Fedora/GNOME/KDE). Expect them to work only under X11/XWayland **[potential]**.
  7. Fixed `sleep` timings assume a responsive client. Nothing waits for a UI state.
- **Recommendation:** These are recommendations for *reliability and safety* only:
  - Add a global abort hotkey (pynput `Listener`) that stops the batch cleanly and **saves what has been collected so far** (REL-02).
  - Always close the item window in a `finally` block.
  - Check that the game window is focused before each action.
  - Save and restore the clipboard.
  - Document the supported resolution and display server.
- **Note:** Automating the game client with simulated input may conflict with the game's terms of service. Whether that is acceptable is the owner's decision (Q-09).

#### INT-03 — Email notifications: thread errors go unhandled; return type is inconsistent
- **Severity:** Low · **Type:** Confirmed
- **Where:** `app/mailer.py`.
- **Good:** STARTTLS is required (lines 40–43), the password comes from `keyring` (line 45), and there is a timeout.
- **Gaps:**
  - The `smtplib.SMTP(...)` constructor (line 37) and `login`/`send_message` can raise inside the daemon thread. The traceback is then printed to stderr **in the middle of an interactive prompt**.
  - Daemon threads are killed when the process exits, so a mail queued just before "Encerrar" may never be sent.
  - The function returns `""` for "not sent" but `Message-ID | None` for success, typed `Any | None`.
  - Status is reported with `print()`. There is no logging anywhere in the project.
- **Recommendation:** Wrap the thread target in `try/except Exception` and route errors to a logger. Return `bool`/`Optional[str]`. Join the thread briefly (or send synchronously) before exit.

### 3.E Reliability and error handling

#### REL-01 — Any network failure at startup stops the application
- **Severity:** High · **Type:** Confirmed [code-confirmed]
- **Where:** `main.py` `main` lines 843–847. Nothing catches the `requests` exceptions raised by `download_from_api()`.
- **Problem:** If the 24 h threshold has passed and the API is down, offline, or rate-limited after retries, the program exits with a traceback **before the menu**. Viewing or updating local prices is impossible even though it needs no network.
- **Recommendation:** Catch the error, warn, keep the existing data, leave `last_api_update` unchanged, and continue. Optionally add a `--no-api-update` flag.
- **Regression risk:** Low.

#### REL-02 — Nothing is saved until the end of a flow, and there is no exception handling
- **Severity:** High · **Type:** Confirmed
- **Where:** `main.py` option1 saves only at lines 369–371, after all OCR; option5 saves at 789. There is no `try`, and no handling of `KeyboardInterrupt` or `EOFError`.
- **Problem:** A long OCR batch takes minutes to hours. Any of these loses the **entire session's prices**:
  - Ctrl+C;
  - Ctrl+D at a prompt (`EOFError` from `input()`);
  - a malformed quantity (UI-01);
  - a `KeyError` (BL-03);
  - an OCR or Tesseract error.
- **Recommendation:** Save each price as soon as it is observed, which is cheap with atomic writes (PER-01). Alternatively, wrap each flow in `try/finally` and save what is in memory. Add a top-level handler that ends cleanly on `KeyboardInterrupt`/`EOFError`.

#### UI-01 — Input validation crashes or silently changes values — **[reproduced]**
- **Severity:** Medium · **Type:** Confirmed
- **Where:**
  - `main.py` lines 96–111 and 646–660: quantities are only checked for count, then `int(qty)` runs. Any non-numeric token raises `ValueError` and the flow aborts (REL-02). `"1  2"` (two spaces) splits into `['1', '', '2']`. Zero and negative values are accepted. `zip(..., strict=False)` hides the mismatch the count check was meant to catch.
  - `app/ui.py` `get_integer_input` lines 17–18 removes every `.` before parsing, so **`"1.5"` becomes `15`** (and `"1,000"` is rejected). For price entry this turns a decimal-style typo into a ×10 error. Invalid input re-prompts with no message.
  - `get_names_input` needs `[name]` brackets and re-prompts with no message when they are missing.
- **Recommendation:** Add one parsing helper per input type that returns a value or an error message, show the reason on re-prompt, and test the edge cases.

#### UI-02 — Item names can be swallowed by Rich markup — **[reproduced]**
- **Severity:** Low · **Type:** Confirmed
- **Where:** `app/logic.py` `get_item_info_str` line 114 puts `[{item_name}]` inside markup and passes it to `console.print`.
- **Evidence:** A name that matches a Rich style (probe: `bold`) disappears from the output (`" (Nível 10)"`). Names with `[`/`]` could also break markup. Most Portuguese item names are not affected, so the real-world impact is small.
- **Recommendation:** Use `rich.markup.escape(name)`, or build `rich.text.Text` objects in the CLI layer (ARC-03).

### 3.F Code quality and maintainability

| ID | Severity | Location | Issue | Recommendation |
|---|---|---|---|---|
| CQ-01 | Medium | `main.py` 10×, `logic.py` 108/114/117 | The thousands formatting `f"{price:,}".replace(",", ".")` is repeated about 12 times | One `format_kamas()` helper in the CLI layer |
| CQ-02 | Low | `main.py` 169–170, 195–196, 277–278, 305–306 | The same "parse `time_updated` → `ensure_fresh`" snippet is repeated | Absorbed into the refresh service (ARC-02) |
| CQ-03 | Low | `main.py` 40, 378, 585, 614, 722, 792; `logic.py` 50 | Names such as `option1`…`option5` say nothing about what they do. `quit` shadows a builtin. `PROFESSIONS` is an upper-case parameter | Rename to `calculate_profits`, `view_items`, … |
| CQ-04 | Low | all | Docstrings, comments and identifiers mix Portuguese and English (e.g. `logic.py` 94–103 PT, 128–138 EN). UI text is Portuguese and hard-coded (the README lists i18n as a goal) | Pick one language for code. Collect UI strings in one module if i18n is planned |
| CQ-05 | Low | `typings/pynput/keyboard.pyi` line 12 | The stub declares `pressed() -> bool`, which is wrong (it is a context manager). That forces `cast(AbstractContextManager, …)` in `auto.py` line 216 | Fix the stub, or use the upstream `types-pynput` if available |
| CQ-06 | Low | `io_utils.py` 10–19 | `load_items`/`load_recipes`/`load_resources` are `cast()` only. The TypedDicts give **no runtime guarantee**, so a malformed entry fails far from where it was loaded | Light validation at load time (or dataclasses with `from_dict`) |
| CQ-07 | Low | `dofus_types.py` | `ItemEntry`/`ResourceEntry` are `total=False`, so every field is optional to the type checker. `main.py` then indexes `["sell_price"]`/`["price"]` freely, and mypy accepts it | Make the stored shape explicit: required fields, plus `None` for unknown (BL-01) |
| CQ-08 | Low | `mypy --strict` | 4 errors: `no-any-return` in `io_utils.py` 36, `game_api.py` 127, `config.py` 65, plus `type-arg` in `auto.py` 216 | Fix when tightening mypy (TST-03) |
| CQ-09 | Low | `main.py` 666 | `print()` inside the per-item loop prints a blank line for every item, including items that already have a recipe | Trivial |

Not flagged on purpose: line length, quoted annotations, and Ruff `UP`/`SIM` suggestions. These are stylistic and Ruff can handle them automatically later.

---

## 4. Business Logic Assessment

### 4.1 What the calculation actually does

```
craft_cost(item) = Σ over recipe ingredients:  price(ingredient) × qty     (missing price → 0)
profit(item)     = sell_price(item) − craft_cost(item)                    (missing sell_price → 0)
roi(item)        = 100 × profit / craft_cost   if craft_cost > 0 else 0
```

- **Price types:** integer kamas. Ingredient prices are the cheapest per-unit price across the ×1/×10/×100/×1000 lots, read by OCR and rounded to an integer. Item sell prices are the single price shown in the equipment market, or the cheapest per-unit lot for consumables.
- **Freshness:** a cached price is reused without asking if `now − time_updated < threshold` (12 h for items, 2 h for resources). The check uses naive local time. Daylight-saving changes can shift the window by an hour, which is harmless here.
- **Blacklists:** these names always need a manual price. They are presumably names OCR or search cannot handle reliably (see BL-05 for `Astuto`/`Sortudo`).

### 4.2 Correctness verdict

| Aspect | Verdict |
|---|---|
| Arithmetic of `update_item` / `calculate_profit` / `calculate_roi` | **Correct** for complete inputs, and tested |
| Missing or unreadable prices | **Incorrect / misleading.** They become 0 and are cached as fresh (BL-01) |
| Consistency of stored derived values | **Incorrect** in option1 (BL-02). Derived values can drift because they are stored |
| Ingredient name resolution | **Correct** in the inspected snapshot (0 unresolved components out of 23,228). Fragile because names are not unique (BL-05) |
| Recipe persistence | **Lossy** (PER-03, BL-04) |
| OCR → unit price | **Plausible but unverified**, with five embedded assumptions (BL-06) |
| Market fees, lot sizes | **Unknown business rule** (BL-07, Q-02, Q-03) |
| XP ranking | **Partly arbitrary.** A no-op multiplier and a questionable option-7 rule (BL-08) |
| Determinism | Calculations are deterministic. **Prompt/OCR order is not** (set iteration, BL-09) |

### 4.3 Edge cases to cover with tests (input to TST-04)

1. A recipe ingredient with no price record.
2. An ingredient whose OCR read failed, the user declined manual entry, and the app is re-run within the threshold.
3. Two items of the same profession sharing an ingredient; option1 run for only one of them (BL-02).
4. An item absent from the price file, updated through option4 (BL-03).
5. `craft_cost == 0` (all ingredients unknown or free).
6. Duplicate names across categories and professions (BL-05).
7. A resource price box with fewer than four rows, a unit price below 10, or OCR text with spaces.
8. A user-entered recipe followed by an API update (PER-03).
9. Freshness exactly at the boundary (already tested: `ensure_fresh` treats it as stale).

---

## 5. Security and Reliability Assessment

### 5.1 Confirmed issues

| ID | Issue | Severity |
|---|---|---|
| CFG-03 | A personal email address is hard-coded in public source (`main.py` 222, 333); the sender account is hard-coded (`mailer.py` 15). This is a privacy problem, not a credential leak. | Medium |
| PER-01 | Data-integrity loss through non-atomic writes and corruption being swallowed | Critical |
| INT-02 | Simulated input can go to an unintended window; there is no stop mechanism | High (safety and reliability) |

### 5.2 Checked and found sound

- **No secrets in code or history.** A history-wide search found no password, token or key literals. The SMTP password is read from the OS keyring.
- **YAML:** loading uses `YAML(typ="safe")`. Dumping only plain builtins. No deserialisation risk.
- **No shell or command execution** anywhere. `pytesseract` calls the Tesseract binary with a fixed config string.
- **HTTP:** HTTPS only, default certificate verification, timeouts set.
- **SMTP:** STARTTLS is required before login, and the code aborts if the server does not offer it.
- **Path traversal:** paths are built from config values and menu choices. Only the local user controls them, so there is no exploitable boundary in a single-user CLI.

### 5.3 Theoretical / supply-chain

- **DEP-01:** every runtime and dev dependency is unpinned (no versions, no lock file). Builds cannot be reproduced, and a compromised or breaking release would be picked up automatically. Nothing is known to be vulnerable today; no `pip-audit` was run, because that needs network access to an advisory database.
- Clipboard contents are overwritten during automation (INT-02). This is not a security issue as such, but users should know about it.

### 5.4 Reliability summary

The main reliability risks, in order:

1. Data loss (PER-01, PER-03, REL-02).
2. Startup blocked when offline (REL-01).
3. Crash paths on ordinary input (UI-01, BL-03).
4. OCR fragility (INT-02, BL-06).

None of these needs new infrastructure. They need atomic writes, early saving, a few `try/except` blocks at boundaries, and validation.

---

## 6. Testing Assessment

### 6.1 Current state (verified by running the suite)

- **50 tests, all passing** (0.48 s). The suite uses pytest-mock and monkeypatch well, and the API builders have good fixtures.
- **Reported coverage is 95 %**, but `coverage` only measures `app/` and `pyproject.toml` explicitly omits `app/auto.py` and `app/mailer.py`. **`main.py` (869 LOC, about 45 % of the application code and nearly all the defects above) is not measured and has no tests.**
- Tested: `logic.py` (arithmetic, freshness, cross-profession recompute with injected I/O), `config.py` (round trip, Unicode), `io_utils.py` (happy paths only), `path_utils.py`, `game_api.py` builders, `ui.py` prompts.
- Untested: every `main.py` flow, OCR parsing, `save_csv_data`/`load_csv_data`, corrupt-file handling, `mailer`.
- Mutation testing is configured (`[tool.mutmut]`) but not run in CI.

### 6.2 Findings

#### TST-01 — The test suite writes into the real working tree — **[reproduced]**
- **Severity:** High · **Type:** Confirmed
- **Where:** `tests/test_game_api.py::test_the_download_writes_one_file_per_profession` lines 141–190.
- **Problem:** The test monkeypatches `game_api.Path` so that only `"app/recipes"` is redirected to `tmp_path`. `Path("app/game_data")` falls through to the real `Path`, relative to the CWD. The test also does not `chdir`.
- **Evidence:** After `pytest` in the copy, `app/game_data/equipments.csv` contained only `Chapéu Teste`, and `resources.csv`/`consumables.csv` contained only `Lã de Papatudo`.
- **Why it matters:** In a developer's real checkout, `pytest` (and the **pre-push hook**) replaces the real market-category catalogues with fixture data. Because `last_api_update` does not change, the app will not update from the API again for up to 24 h. During that time `option1` cannot place any real item in a market category, so **no prices are fetched and profits are computed from zeros** (BL-01).
- **Recommendation:** `monkeypatch.chdir(tmp_path)` in the test, plus an autouse fixture that `chdir`s into `tmp_path` for every test. Longer term, inject the data root (PER-05).
- **Regression risk:** None.

#### TST-02 — The coverage metric leaves out the riskiest code
- **Severity:** High · **Type:** Confirmed
- **Where:** `pyproject.toml` `[tool.coverage.run]` (`source = ["app"]`, omits `auto.py` and `mailer.py`). `main.py` cannot be imported headless (ARC-04).
- **Recommendation:** Include `main.py` (or the extracted service module) in coverage. Report the real number. Add a `--cov-fail-under` ratchet once Stage 2 tests exist.

#### TST-03 — The strict mypy configuration in `pyproject.toml` is never used
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `mypy.ini` and `[tool.mypy]` in `pyproject.toml` both exist. mypy reads `mypy.ini` first and **ignores `pyproject.toml`**.
- **Effect:** CI, pre-commit and local runs all use the weaker `mypy.ini` (`check_untyped_defs` only). The `disallow_untyped_defs`, `warn_unreachable` and `no_implicit_optional` settings that look active are not. The two files also disagree (`ignore_missing_imports` True vs. False). `--strict` currently reports only 4 errors (CQ-08), so switching would be cheap.
- **Recommendation:** Delete one of the two files. Keep the stricter config in `pyproject.toml`.

#### TST-04 — No characterization tests for the use-case flows
- **Severity:** High · **Type:** Confirmed
- **Recommendation:** See §6.3. This is the key prerequisite for Stage 3.

#### TST-05 — OCR parsing cannot be tested in its current form
- **Severity:** Medium · **Type:** Confirmed
- **Where:** `auto.py`. Screen capture, slicing, preprocessing, OCR and lot arithmetic all happen inside one function.
- **Recommendation:** Split it into `capture(region) -> Img`, `split_rows(img) -> list[Img]`, `read_number(img) -> int | None` and `unit_price(rows: list[int | None]) -> int | None`. The last one is pure and easy to test. With Tesseract installed, the middle steps can be tested on a few saved screenshots.

#### TST-06 — Smaller test-quality issues
- **Severity:** Low · **Type:** Confirmed
- `test_io_utils.py::test_load_recipes_and_resources` uses data that does not match the `RecipeEntry`/`ResourceEntry` shapes. It only checks that `cast()` passes the data through.
- `test_logic.py::test_update_item_handles_missing_resource_price` turns BL-01 into expected behaviour.
- `pyproject.toml` `pythonpath = ["app"]` puts `app/` itself on `sys.path`, so `import config` resolves as a top-level module. This is not needed (`conftest.py` already adds the project root) and risks shadowing module names.
- `addopts` includes `--maxfail=1` and `--disable-warnings`, which hide the scope of failures and hide deprecation warnings.

### 6.3 Recommended testing strategy before refactoring

Testing priorities, in order:

1. **Fix TST-01 first** (autouse `tmp_path` + `chdir`), so tests are safe to run.
2. **Make `main.py` importable** (ARC-04: lazy controllers). This is the smallest change that unlocks the rest.
3. **Characterization tests for option1, option4 and option5.** Drive them through monkeypatched `input`, `copy` and `fetch_*_price` stubs, with a temporary data root. Assert on the JSON files written. Pin down current behaviour **including the bugs**, then flip each assertion when the bug is fixed. Scenarios: §4.3 items 1–4 and 8.
4. **Property and table tests** for the calculation (`update_item` with random recipes and prices; cost is monotonic in ingredient prices).
5. **Persistence tests:** corrupt file, truncated write, missing directory, Unicode names.
6. **Pure OCR arithmetic tests** after TST-05.
7. Add `ruff format --check`, a coverage threshold, and the unified mypy config to CI (DEP-02).

Not recommended: end-to-end tests that drive the real game client. They are too brittle for CI. A manual smoke checklist is the right tool there.

---

## 7. Technical Debt Inventory

| Priority | Component | IDs | Summary |
|---|---|---|---|
| **Critical** | calculation, persistence | BL-01, PER-01 | Unknown prices treated as 0 and cached; silent overwrite of corrupt JSON; non-atomic writes |
| **High** | `main.py` flows | BL-02, BL-03, BL-04, REL-01, REL-02 | Lost update; `KeyError` on new item; unsaved recipes; offline crash at startup; no saving during a session |
| **High** | data model | BL-05, PER-03 | Names used as identity; API update erases user recipes |
| **High** | architecture | ARC-01, ARC-02 | God module; five diverging copies of the price-refresh algorithm |
| **High** | automation | INT-02 | No stop mechanism, no focus check, window left open on failure |
| **High** | tests and tooling | TST-01, TST-02, TST-04 | Tests damage local data; misleading coverage; no flow tests |
| **Medium** | calculation rules | BL-06, BL-07 | Unverified OCR and lot assumptions; fees unknown |
| **Medium** | architecture | ARC-03, ARC-04 | Domain depends on paths and Rich; import-time side effects |
| **Medium** | config and persistence | PER-04, PER-05, CFG-01, CFG-03 | Committed runtime state; CWD-dependent data inside the package; no validation; hard-coded personal address |
| **Medium** | input/output | UI-01 | Crashes and silent ×10 errors on input |
| **Medium** | integration | INT-01 | Unvalidated payload replaces good data |
| **Medium** | tooling and docs | TST-03, TST-05, DEP-01, DEP-02, DOC-01, DOC-02 | Unused strict mypy config; OCR untestable; unpinned dependencies; CI/pre-commit drift; README inaccurate and missing system requirements |
| **Low** | various | BL-08, BL-09, ARC-05, PER-02, CFG-02, CFG-04, INT-03, UI-02, CQ-01…CQ-09, TST-06, DEP-03, DOC-03 | Dead code, naming, duplicated formatting, stubs, test nits, minor config fragility |

---

## 8. Recommended Target Architecture

The goal is **proportional** structure: about 12 small modules in 4 layers, with no frameworks. There is no need for a DI container, ORM, repository class hierarchy or plugin system. Protocols and plain functions are enough.

```text
dofus_profits/                 # rename of app/ (optional; can stay app/)
├── __main__.py                # composition root: load config, build adapters, run CLI
├── domain/
│   ├── models.py              # frozen dataclasses: Recipe, PriceQuote(value: int|None, observed_at, source), ItemValuation
│   ├── pricing.py             # craft_cost / profit / roi; explicit "unknown" propagation; fee rule
│   ├── freshness.py           # is_fresh(observed_at, max_age, now)  — `now` injected
│   └── ranking.py             # sort keys incl. XP tables (documented source)
├── services/
│   ├── price_refresh.py       # THE single refresh algorithm (ARC-02) → RefreshReport
│   └── valuation.py           # recompute valuations for a profession/server (replaces BL-02 path)
├── adapters/
│   ├── storage.py             # JsonStore: atomic write, corruption → error, data_root injected
│   ├── catalog.py             # recipes (downloaded + overrides merged), game-data categories, ankama_id keys
│   ├── dofusdude_api.py       # current game_api.py (validated payload, staged swap)
│   ├── market_ocr.py          # current auto.py: lazy init, abort hotkey, pure unit_price()
│   ├── notifier.py            # current mailer.py, errors logged, recipient from config
│   └── config.py              # defaults.yaml + user overrides + validation
└── cli/
    ├── prompts.py             # current ui.py + validated parsers
    ├── render.py              # formatting, rich escaping, format_kamas
    └── menus.py               # thin handlers: gather input → call service → render
```

**Dependency direction:** `cli → services → domain` and `services → adapters (via small Protocols: PriceSource, Store, Prompt, Notifier)`. `domain` imports nothing from the project. Only `__main__` knows the concrete adapters.

| Boundary | What it fixes |
|---|---|
| `domain` is pure and receives `now` as an argument | BL-01 (explicit unknowns), BL-07/08 (one place for rules), freshness tests without patching `datetime` |
| `services/price_refresh.py` with a `PriceSource` protocol | ARC-01, ARC-02, BL-03, BL-04; testable without a screen (fake source) |
| Valuations computed on read (not stored), or recomputed in one service | BL-02 and derived-value drift |
| `adapters/storage.py` with an injected data root | PER-01, PER-02, PER-05, TST-01 |
| Downloaded data and user overrides stored separately; ids as keys | PER-03, BL-05 |
| `market_ocr` adapter with lazy init and a pure parser | ARC-04, TST-05, INT-02 |
| `cli/render.py` | ARC-03, UI-02, CQ-01 |

**Keep as they are:** the `build_recipes`/`build_id_name_map` transforms, the `Retry` session, safe YAML, the keyring approach, the normalised coordinates, the `ui.py` prompt helpers (extend them, don't replace them), and the existing tests.

**Not recommended:** async/concurrency (the bottleneck is the human and the game UI), a database (JSON is adequate at this scale once writes are atomic), or a class-based repository hierarchy.

---

## 9. Prioritized Refactoring Roadmap

Effort is S (< ½ day), M (½–2 days) or L (> 2 days). Risk is the risk of causing a regression.

### Stage 0 — Preparation and baseline

| # | Task | Objective | Findings | Depends on | Effort | Risk |
|---|---|---|---|---|---|---|
| 0.1 | Back up the real data directories (`app/servers`, `app/recipes`, `app/game_data`) | Protect against data loss during the work | PER-01, TST-01 | — | S | None |
| 0.2 | Fix test isolation (autouse `tmp_path` + `chdir`; fix the `download_from_api` test) | Make tests safe to run | TST-01 | — | S | None |
| 0.3 | Use one mypy config (delete `mypy.ini` or the `[tool.mypy]` block) and pin the tool versions used by CI and pre-commit | Trustworthy gates | TST-03, DEP-02 | — | S | Low |
| 0.4 | Pin dependencies (constraints file, or `uv`/`pip-tools` lock) | Reproducible environments | DEP-01 | — | S | Low |
| 0.5 | Answer the business-rule questions Q-01…Q-05 | Decide the intended behaviour before changing it | §10 | — | S | — |

### Stage 1 — Critical correctness and reliability

These are mostly small, local changes. Where one touches `main.py` flows, write the matching Stage 2.2 characterization test first.

| # | Task | Objective | Findings | Depends on | Effort | Risk |
|---|---|---|---|---|---|---|
| 1.1 | Atomic `save_data`/`save_csv_data`/`save_config`; `load_data` raises (or moves the file aside and warns) on corrupt JSON | Remove the silent data-wipe path | PER-01, PER-02 | 0.1, 0.2 | S | Low |
| 1.2 | Stop storing `0` + timestamp for not-found prices; mark the valuation as incomplete when an input is missing; show it in the output | Profits are never silently wrong | BL-01, BL-09 | 0.5, 2.2 | M | Medium |
| 1.3 | Fix the option1 save order (or recompute after saving) | Consistent derived values | BL-02 | 2.2 | S | Low |
| 1.4 | `setdefault` in option4; save user-entered recipes and levels (option2/option4) | No crash or lost input | BL-03, BL-04 | 2.2 | S | Low |
| 1.5 | Separate recipe overrides from downloaded recipes, and merge on read | The API update no longer erases user data | PER-03 | 1.1 | S | Low |
| 1.6 | Catch network/API errors in the startup API update; validate the payload before replacing files | App usable offline; no bad data written | REL-01, INT-01 | 1.1 | S | Low |
| 1.7 | Save prices as they are observed; top-level `KeyboardInterrupt`/`EOFError` handler | Interruptions don't lose a session | REL-02 | 1.1 | S | Low |
| 1.8 | Safety in automation: always close the item window (`finally`), add an abort hotkey that ends the batch cleanly | Safe, recoverable OCR batches | INT-02 (1–3) | 1.7 | M | Low |
| 1.9 | Validate quantities and prices in input parsers (no `.` stripping into ×10 values) | No crashes or silent mis-entry | UI-01 | — | S | Low |
| 1.10 | Move the notification recipient and sender into user config; no default recipient | Privacy | CFG-03 | — | S | Low |

### Stage 2 — Testing infrastructure and regression protection

| # | Task | Objective | Findings | Depends on | Effort | Risk |
|---|---|---|---|---|---|---|
| 2.1 | Lazy initialisation in `auto.py` so `main.py` can be imported headless | Unblock flow tests | ARC-04 | — | S | Low |
| 2.2 | Characterization tests for option1/4/5 with fake input, clipboard, price source and data root (scenarios in §4.3) | Safety net for Stages 1 and 3 | TST-04 | 0.2, 2.1 | M | None |
| 2.3 | Split OCR parsing into pure functions; table tests for `unit_price` | Make the riskiest arithmetic testable | TST-05, BL-06 | 2.1 | M | Low |
| 2.4 | Include `main.py` in coverage; add a `--cov-fail-under` ratchet; add `ruff format --check` to CI; drop `--maxfail=1` | Honest gates | TST-02, DEP-02, TST-06 | 2.2 | S | None |
| 2.5 | Optionally run `mutmut` in CI on `domain/` | Check that tests actually detect changes | — | 3.2 | S | None |

*Stage 1 and Stage 2 overlap in practice:* do 2.1 and 2.2 before the `main.py`-touching tasks 1.2–1.4, and 1.7.

### Stage 3 — Architectural and structural refactoring

| # | Task | Objective | Findings | Depends on | Effort | Risk |
|---|---|---|---|---|---|---|
| 3.1 | Extract `services/price_refresh.py` (one algorithm, `PriceSource` protocol, `RefreshReport`) and rewrite option1/4/5 on top of it | Remove the five-way duplication | ARC-01, ARC-02 | 2.2 | L | Medium |
| 3.2 | Extract pure `domain/` (pricing, freshness with injected `now`, ranking + XP tables) | Testable business rules | ARC-03, BL-07, BL-08 | 2.2 | M | Low |
| 3.3 | `adapters/storage.py` with an injected data root; drop CWD dependence; move data out of the package | Portability, isolation | PER-05 | 1.1 | M | Medium |
| 3.4 | Config split: committed defaults vs. git-ignored user config and runtime state; validation | Clean repo state, clear errors | PER-04, CFG-01, CFG-02, CFG-04 | 3.3 | M | Low |
| 3.5 | Move to `ankama_id` identity, with a one-off migration script; disambiguate names at the UI | Correct handling of duplicate names | BL-05 | 3.1, 3.3 | L | High |
| 3.6 | Move rendering into `cli/render.py` (escaping, `format_kamas`) | Separate presentation from logic | ARC-03, UI-02, CQ-01 | 3.2 | S | Low |

### Stage 4 — Code quality and maintainability

| # | Task | Findings | Effort | Risk |
|---|---|---|---|---|
| 4.1 | Remove dead automation code and commented debug blocks; add an opt-in debug-image setting | ARC-05 | S | Low |
| 4.2 | Rename handlers; one language for code; collect UI strings in one place | CQ-03, CQ-04 | S | Low |
| 4.3 | Tighten types: required TypedDict/dataclass fields, fix the pynput stub, pass `mypy --strict` | CQ-05…CQ-08 | S | Low |
| 4.4 | Mailer: log errors from the thread, consistent return type, join before exit | INT-03 | S | Low |
| 4.5 | Deterministic ordering (sorted iteration) | BL-09 | S | Low |

### Stage 5 — Performance, documentation and developer experience

| # | Task | Findings | Effort | Risk |
|---|---|---|---|---|
| 5.1 | Rewrite the README: real structure, OCR/automation workflow, **system requirements** (Tesseract binary, X11/XWayland, clipboard backend on Linux, supported resolution), keyring setup for email, dev setup (`dev-requirements.txt`, pre-commit with mypy/pytest), license fix | DOC-01, DOC-02, DOC-03 | S | None |
| 5.2 | Document the business rules (cost/profit/ROI, lot rule, freshness, blacklists, XP ranking, sort direction) | DOC-02 | S | None |
| 5.3 | Conditional or cached API refresh (keep the raw payload; skip the download if it has not changed) | INT-01 | S | Low |
| 5.4 | Packaging: `[project]` table + console script, so the app runs from any directory | PER-05 | S | Low |
| 5.5 | Optionally purge the old raw API dumps from history (pack is only 3 MB; low value) | DEP-03 | S | Medium (history rewrite) |

Performance note: no performance problem was found that matters for users. Run time is dominated by deliberate `sleep`s and human interaction. `update_all_items_given_resources` re-reads 26 JSON files (each ≤ ~200 KB) per run, which is negligible. Do not optimise beyond 5.3.

---

## 10. Questions and Unknowns

| # | Question | Why it matters |
|---|---|---|
| Q-01 | When an ingredient or sell price is unknown, should the item be shown as "incomplete", excluded from rankings, or estimated? | BL-01 is the main correctness fix, and its design depends on this |
| Q-02 | Is "cheapest unit price across ×1/×10/×100/×1000 lots" the intended ingredient cost, even when the recipe needs fewer units than the lot? | BL-06 #3 |
| Q-03 | Should profit subtract market sale fees or taxes? If so, what is the rule? | BL-07 |
| Q-04 | Is "best item printed last" the intended order for every sort option? What is the source of the XP tables and the `user_level * 20` factor, and is option 7 (`profit × XP`) the intended metric for loss-making items? | BL-08 |
| Q-05 | Should option4 ("update item prices") honour freshness thresholds, handle consumables, offer manual entry for not-found prices, and send notifications like option1? | Resolving the ARC-02 divergences |
| Q-06 | Why is each blacklisted name blacklisted (OCR failure, duplicate name, search mismatch)? | Decides whether BL-05/BL-06 fixes can shrink the blacklists |
| Q-07 | Is the tool meant only for the owner, or for other players too? | Decides the scope of CFG-03, PER-04, PER-05, the README and packaging |
| Q-08 | Which OS, display server (X11 or Wayland) and screen resolutions must the automation support? | INT-02 #5/#6. The current setup could not be observed |
| Q-09 | Has the owner accepted the risk that automating the game client conflicts with the game's terms of service? | A project-level risk outside code quality |
| Q-10 | Is Python 3.10 really supported? The README says 3.10+, but CI, Ruff and mypy target only 3.11 | DOC-01. Add 3.10 to CI, or change the README |
| Q-11 | Is the README meant to be Portuguese only, and is i18n (listed as a future improvement) still planned? | CQ-04 |

### Documentation and dependency findings referenced above

- **DOC-01 (Medium):** The README is out of date in several places:
  - It says tests are a future improvement (there are 50).
  - The structure omits `main.py`, `auto.py`, `path_utils.py`, `tests/`, `dev-requirements.txt` and `mypy.ini`.
  - It describes "web scraping", but the app uses a REST API plus screen OCR.
  - It claims Python 3.10+ while only 3.11 is tested.
  - It says the license is **MIT**, while `LICENSE` and the badge are **GPL-3.0**.
- **DOC-02 (Medium):** Undocumented runtime requirements:
  - the Tesseract binary;
  - a graphical session with global input (X11/XWayland);
  - a Linux clipboard backend for `pyperclip` (xclip, xsel or wl-clipboard);
  - the expected game window layout and resolution;
  - the keyring entry `dofusprofits.smtp`/`password` for email;
  - the interactive "go to market X, type s" workflow;
  - the business rules in §4.1.
- **DOC-03 (Low):** No troubleshooting guidance (OCR returns 0, the window was left open, being offline at startup).
- **DEP-01 (Medium):** All 11 runtime and 7 dev dependencies are unpinned. There is no lock file.
- **DEP-02 (Medium):** Tool drift:
  - CI installs the latest Ruff, while pre-commit pins `v0.14.3` (0.17.6 was installed during this audit).
  - CI does not run `ruff format --check`.
  - CI re-lists test and type tools by hand instead of using `dev-requirements.txt`.
  - The pre-commit `mypy` and `pytest` hooks are `language: system`, so they depend on whatever environment is active.
- **DEP-03 (Low):** Raw API dumps (≈ 12 MB uncompressed) and old price files remain in Git history. The pack is only 3 MB, so this matters little.

---

## 11. Final Assessment

The project is a well-intentioned personal tool whose **tooling is ahead of its architecture**. The pure parts are clean and tested. The parts that decide whether the numbers are right are in `main.py` and `auto.py`, which are untested and duplicated.

The dangerous problems are **not** architectural style. They are:

- a few concrete **data-integrity and correctness defects**: price unknown treated as 0 and cached; silent overwrite of corrupt files; lost updates; erased recipes;
- a few **reliability gaps**: offline startup, no saving during a session.

Most of these can be fixed in small, low-risk changes. A rewrite is not justified. The target architecture in §8 can be reached step by step, mostly by moving code that already exists.

**Recommended starting point:**

1. **Stage 0.1–0.2:** back up the data, then fix test isolation (TST-01). This takes minutes and stops the test suite from damaging real data on every pre-push.
2. **Stage 1.1:** atomic writes, and fail loudly on corrupt JSON (PER-01). This is the cheapest fix for the most destructive failure.
3. **Stage 2.1–2.2:** make `main.py` importable and pin down option1/4/5 with characterization tests.
4. Then **Stage 1.2–1.7** under those tests, starting with BL-01 once Q-01 is answered.
5. Only after that, **Stage 3.1**: extract the single price-refresh service, which removes the duplication behind most of the remaining defects.
