# Dofus Profits — Implementation Plan

Living document. It is updated as each phase progresses. The source of the findings is `CODEBASE_AUDIT.md` (audit of `da0a496`). Finding IDs (BL-01, PER-01, …) refer to that report.

> **Names changed (D-28, owner, 2026-12-08):** nothing is scraped; the program uses the dofusdu.de API. The names that said scraping were renamed, and this document uses the new ones throughout, also in past sections: `app/scraping.py` → `app/game_api.py`, `tests/test_scraping.py` → `tests/test_game_api.py`, `scrape()` → `download_from_api()`, `ScrapeError` → `ApiError`, `last_scraped` → `last_api_update`, `thresholds.scraping_update_hours` → `thresholds.api_update_hours`. Where the text quotes the line old versions left in `config.yaml`, the old name stays.

> **Modules moved (D-29, owner, 2026-12-08):** `app/` is split into four packages. `app/models/`: `pricing`, `ranking`, `names`, `profession`, `price_book`, `catalogue`, `dofus_types`, `config`, `io_utils`, `path_utils`, `clock`; `app/views/`: `window`, `ui`, `render`, `refresh_cli`; `app/controllers/`: `refresh`, `updates`, `window_update`; `app/services/`: `auto`, `automation`, `market_screen`, `market_reading`, `desktop`, `kwin_focus`, `uinput_input`, `display_server`, `clipboard`, `game_api`, `mailer`. Past sections keep the paths of their time (`app/auto.py` is now `app/services/auto.py`, and so on).

---

## 1. Verified current state (2026-12-07)

*This section is the state **before** the work started. What happened since is in the progress log (§6).*

| Item | Verified state |
|---|---|
| Branch / HEAD | `main` @ `da0a496` (the audited revision) |
| Working tree | Clean before this work. Only untracked files: `CODEBASE_AUDIT.md` and this plan |
| Code vs. audit | `git diff da0a496` is empty for tracked files. **Every audit finding is still present exactly as described** |
| Runtime data on this machine | `app/servers/`, `app/recipes/`, `app/game_data/` **do not exist** (an earlier check in this session wrongly reported them as existing but empty). `config/config.yaml` is tracked. **The real runtime data lives on another machine** (the one used to play) and must be backed up there with `scripts/backup_data.py` before running a version that includes these changes |
| Python | Tests and mypy pass on **3.10.22** and **3.11.18** (scratch virtualenvs outside the repo). All runtime and dev dependencies resolve for 3.10–3.13. The only version splits are `numpy` (2.2.6 on 3.10) and `pillow` (12.3.0 on 3.10). **Decision: keep Python 3.10+** and test 3.10–3.13 in CI |
| Dev session used for this work | Fedora, `XDG_SESSION_TYPE=wayland` (XWayland available). No game client. GUI automation cannot be exercised here |

### Automation capability investigation (inputs to Phases 4 and 7)

Established by reading the installed library sources (pynput 1.8.2, pyautogui 0.9.54, pyscreeze 1.0.1, pygetwindow 0.0.9):

| Capability | Windows | Linux X11 | Linux Wayland (native session) |
|---|---|---|---|
| Mouse/keyboard injection (`pynput`) | `win32` backend (SendInput): works | `xorg` backend (XTest): works | Only the `xorg` backend for the mouse. It talks to **XWayland**, so input can reach XWayland windows only. Whether the compositor accepts XTest events depends on the compositor and its version (**unverified**). The keyboard-only `uinput` backend needs root |
| Global hotkey listener (`pynput`) | Works. Reports `injected` | Works | Sees keys only while an XWayland window has focus (**unverified per compositor**) |
| Screenshots (`pyscreeze` → Pillow `ImageGrab`) | Works. **DPI scaling** can make logical and physical pixels disagree | Works (xcb) | Falls back to the `gnome-screenshot` CLI (one subprocess per shot, flash effect). Otherwise an X11 grab of the XWayland root, which does not include native Wayland windows |
| Window detection / focus (`pygetwindow`) | Supported | **Not implemented** (`NotImplementedError`). Feasible with `python-xlib` (already installed as a pynput dependency) via `_NET_ACTIVE_WINDOW` | Not possible for native Wayland windows. Possible only if the game runs under XWayland |
| Screen size (`pyautogui.size`) | Primary monitor | X root window (all monitors combined) | XWayland root (affected by fractional scaling) |

**Conclusion.** On Windows, and on Linux X11 (or a game running under XWayland), the current approach is supportable with explicit capability checks. **Native Wayland cannot be supported reliably with the current libraries.** The practical paths there are: (a) run the game under XWayland and verify on the owner's actual compositor; (b) use an X11 session where the distribution still ships one; (c) fall back to manual price entry. Calling the xdg-desktop-portal RemoteDesktop/Screenshot APIs would need new dependencies and per-session user consent. That is **not** proposed unless (a) fails on the owner's setup.

---

## 2. Audit findings: status after the owner's decisions

| Finding | Status | Notes |
|---|---|---|
| BL-01 unknown prices → 0 | **Fixed (Phase 3)** | Q-01, D-2, D-8 |
| BL-02 option1 lost update | **Fixed (Phase 3)** | Values computed on read |
| BL-03 option4 `KeyError` | **Fixed (Phase 3)** | |
| BL-04 recipes/levels not saved | **Fixed (D-9)** | Option 4 saves a typed recipe. Levels are no longer asked; missing levels are "unknown" |
| BL-05 names as identity | **Reopened: Phase 14** (D-16, D-36 to D-39) | Was deferred by the owner while the program had two users. Prices are to be stored by `ankama_id`, the existing data copied after a backup and the owner's confirmation |
| BL-06 OCR assumptions | **Fixed (Phase 7 and the title check)** | The lot size is read from the row; `price > 9` replaced by the D-5/D-11 cross-check; the opened item's title must match. Q-02: the cheapest-unit-price rule is kept |
| BL-07 market fees | **Fixed (Phase 3)** | 2 % sale tax, rounded up (Q-03, D-1) |
| BL-08 XP ranking | **Semantics preserved** (Q-04) | Moved to `app/ranking.py` with characterization tests |
| BL-09 minor inconsistencies | **Fixed (Phases 3 and 8)** | Unknown ROI is `None`, derived values are computed on read, refreshes run in sorted order |
| ARC-01/02 god module, duplication | **Fixed (Phases 3–5)** | One refresh service with a policy per option; option 4 keeps its own policy (Q-05). `main.py` keeps only menus and orchestration |
| ARC-03 domain depends on paths/Rich | **Fixed (Phases 3–5)** | `pricing`/`ranking` import only the standard library; Rich only in `render`/`ui` |
| ARC-04 import-time GUI init | **Fixed (Phase 2)** | |
| ARC-05 dead automation code | **Fixed (Phases 7 and 8)** | `STORES`/`open_store`, the commented debug lines and the `city` parameter removed; `safe_filename` now names the debug files |
| PER-01 non-atomic, corrupt → `{}` | **Fixed (Phase 1)** | |
| PER-02 reads write files | **Fixed (Phase 1)** | |
| PER-03 API update erases user recipes | **Accepted (D-9)** | The owner accepts that an API refresh may overwrite a typed recipe. No override store or migration |
| PER-04/05, CFG-01/02/04 | **Fixed (Phase 6)** | D-4 as decided |
| CFG-03 hard-coded email addresses | **Fixed (Phase 4)** | Addresses only in git-ignored `config/local.yaml`; no default recipient |
| REL-01 offline startup | **Fixed (Phase 4)** | |
| REL-02 no incremental saves | **Fixed (Phase 3)** | |
| INT-01 unvalidated API refresh | **Fixed (Phase 4)** | |
| INT-02 automation safety/portability | **Fixed (Phases 4 and 7)** | Tested with the game on Fedora/KDE Wayland and Windows 11 (see §6). F8 works on both (confirmed by the owner); the mouse corner is confirmed in the game on both (owner, 2026-12-08); Linux X11 not tested |
| INT-03 mailer | **Fixed (Phase 4)** | |
| UI-01 input validation | **Fixed (Phases 3 and 8)** | |
| UI-02 Rich markup escaping | **Fixed (Phase 3)** | Item names escaped in `render.py` |
| TST-01 tests write real data | **Fixed (Phase 0)** | |
| TST-02 coverage excludes `main.py` | **Fixed (Phases 2 and 8)** | Threshold 95 % |
| TST-03 conflicting mypy configs | **Fixed (Phase 0)** | |
| TST-04 no flow tests | **Fixed (Phase 2)** | `tests/test_flows.py` |
| TST-05 OCR untestable | **Fixed (Phase 7)** | `app/market_reading.py`, `app/market_screen.py`; `app/auto.py` tested with a faked desktop |
| TST-06 test nits | **Fixed (Phases 0, 1 and 3)** | |
| DEP-01 unpinned dependencies | **Fixed (Phase 0)** | Universal constraints file |
| DEP-02 CI/pre-commit drift | **Fixed (Phase 0)** | |
| DEP-03 history bloat | **Won't do** | Rewriting history is prohibited |
| DOC-01/02/03 | **Fixed (Phase 8)** | README rewritten in Portuguese |
| Audit roadmap 5.4 (packaging/console script) | **Dropped** | Private two-user tool (Q-07). Reopened by D-16: see §7 |

---

## 3. Phases, dependencies and required tests

```
Phase 0 ─► Phase 1 ─► Phase 2 ─► Phase 3 ─► Phase 5 ─► Phase 8
                         │           └────► Phase 4 ─► Phase 7
                         └─────────────────► Phase 6 (after 3.5)
```

### Phase 0 — Safe baseline
- `scripts/backup_data.py`: timestamped copy **outside the repository**. Refuses to overwrite an existing backup and refuses a destination inside the repository. Verifies every file by SHA-256 and writes a manifest.
- TST-01: an autouse fixture runs every test in its own `tmp_path` as CWD. Fix the API test so both output directories are redirected.
- TST-03: a single mypy configuration (`pyproject.toml`; `mypy.ini` deleted). `ignore_missing_imports = false`, so the existing stubs stay enforced.
- DEP-01: universal `constraints.txt` (Windows + Linux + macOS markers, Python ≥ 3.10) generated with `uv pip compile`. Installs: `pip install -r requirements.txt -r dev-requirements.txt -c constraints.txt`.
- DEP-02: CI installs the same constrained tools as local development, adds `ruff format --check`, and runs tests on a 3.10–3.13 matrix. The pre-commit Ruff `rev` matches the constrained Ruff version, enforced by a test.
- **Tests:** backup script (copies, verifies, refuses overwrite, refuses in-repo destination, handles absent directories); a guard test that the real repo `app/` data directories are untouched by the suite; the Ruff version-consistency test.

### Phase 1 — Persistence and data integrity (PER-01, PER-02)
- Atomic writes (temp file in the same directory → flush → `fsync` → `os.replace`, with a short retry for Windows sharing violations) for JSON, CSV and config.
- Reads never create files. Distinct outcomes: missing file → empty; empty/whitespace JSON file → **corrupt** (that is what a truncated legacy write looks like); invalid JSON or non-object root → corrupt; `OSError` → read error. All failures raise `DataFileError` subclasses that carry the path. `main()` reports them in Portuguese and exits **without writing anything**.
- Structural validation of items, resources and recipes on load. Every problem is reported with its key.
- **Tests:** normal round trip, corrupt, truncated, empty, non-object root, missing file, missing parent directory, permission denied (POSIX only), Unicode, failure during serialisation/write/replace (original file intact, no temp file left), CSV and config equivalents, validation errors.

### Phase 2 — Testability (ARC-04, TST-02, TST-04)
- Lazy GUI initialisation in `auto.py`, so `import main` works headless.
- Seams: input (`builtins.input` / `ui` helpers), clipboard, price-source callables, data root (CWD for now, see Phase 6), clock.
- Characterization tests for options 1, 4 and 5 that drive the real `main.py` functions. Where current behaviour contradicts the owner's rules, the test is written for the **intended** behaviour, marked `xfail(strict=True)` with the finding ID, and turned into a normal test by the fix.
- Coverage includes `main.py`.

### Phase 3 — Calculation correctness
- 3.1 Q-01: a `Price`/valuation domain type with an explicit unknown state. No `.get(..., 0)`, `or 0`, `-1` sentinels, or defaulting on deserialisation. Incomplete valuations list every missing input and are rendered as incomplete.
- 3.2 Q-03: a single `SALE_TAX_RATE` and `net_revenue()`. Integer arithmetic; rounding rule per D-1.
- 3.3 BL-02: one recalculation path (valuations computed from the inputs, not trusted from stored derived fields).
- 3.4 BL-03/BL-04: option 4 creates missing records and persists prices, recipes and levels.
- 3.5 PER-03: `recipes/<prof>.json` (API) plus `recipes/<prof>.overrides.json` (user), merged with overrides winning. **Existing hand-entered recipes in the current files cannot be told apart from API ones.** They will survive until the next API refresh rewrites the file, as they do today. See risk R-3.
- 3.6 REL-02: persist each observed or entered price immediately. Clean exit on `KeyboardInterrupt`/`EOFError`.
- **Tests:** the regression list in §6 of the brief (missing sell price, missing ingredient price, OCR failure then a second run, valid zero, ranking exclusion, tax boundaries, lot pricing, shared ingredient, option 4 on a new item, manual recipe then refresh, Ctrl+C during a batch, blacklisted items).

### Phase 4 — External integrations (REL-01, INT-01, INT-02, INT-03, CFG-03)
- Startup refresh failure → warning, keep local data, `last_api_update` unchanged. Validate all three payloads before writing. Stage to a temp directory and swap per file atomically.
- Automation: `finally` closes the item window; global abort (hotkey **plus** a mouse-in-corner check, because hotkeys are unreliable on Wayland); the abort saves collected prices; focus check (Windows: pygetwindow; X11/XWayland: python-xlib; otherwise reported as "unverifiable" and the user must confirm); save and restore the clipboard; capability probe at batch start with a manual fallback.
- Mailer: sender and recipient from per-user config, no default recipient; exceptions caught and logged; the thread is joined, with a timeout, at exit; `bool` return value.
- **Tests:** offline startup, invalid payload keeps the old data, abort mid-batch keeps the prices, capability-unavailable → manual fallback, mailer failure does not crash, no recipient → no send.

### Phase 5 — Consolidation (ARC-01, ARC-02, ARC-03, UI-02)
- `refresh_prices(...)` with a `PriceSource` callable and explicit policy objects for option 1, option 4 and option 5. Returns a `RefreshReport` (cached / OCR / manual / not found / skipped).
- Shared recipe-entry function. Pure pricing, freshness and ranking modules (XP tables unchanged). Rendering moved to a CLI module with Rich escaping.
- **Tests:** existing characterization tests stay green; unit tests for each policy; ranking characterization (all 7 sort options, byte-for-byte order on a fixed fixture).

### Phase 6 — Configuration, paths, portability (PER-04, PER-05, CFG-01, CFG-02, CFG-04)
- Defaults (tracked) vs. per-user file (git-ignored: `last_api_update`, notification addresses, city choice).
- One data root resolved independently of the CWD, overridable by an environment variable (location per D-4).
- Validation with Portuguese errors. The profession list is defined once.
- **Tests:** launch from another CWD, invalid config messages, legacy config still loads.

### Phase 7 — OCR correctness (TST-05, BL-06, INT-02)
- Pure functions: text normalisation (spaces, line breaks, `.`/`,`/thin-space separators), row parsing, `unit_price(rows)` keeping the cheapest-unit rule (Q-02), validation that keeps a failure distinct from 0.
- Replace `price > 9` with the D-5 lot cross-check (resources, consumables), applied to the **per-unit** values, and keep the cheapest-unit rule (Q-02) among the accepted lots.
- Window-relative regions instead of the full screen. Proportional-scaling assumptions verified with owner screenshots (D-6).
- Feasibility of OCR'ing the first search result's name (no identity change).
- **Tests:** table-driven for every case listed in the brief.

### Phase 8 — Quality and documentation
- Strict mypy, fix the pynput stub, coverage threshold, dead-code removal, deterministic ordering, input validation messages, mailer logging.
- README in Portuguese: structure, Python 3.10+, setup, Tesseract, Windows/Linux automation requirements and the Wayland limitation, clipboard backends, the option 4 correction workflow, the blacklist's purpose, configuration and keyring, business rules (2 % tax, cheapest unit lot, incomplete calculations), troubleshooting, manual smoke-test checklist.

---

## 4. Risks to existing runtime data and compatibility

| # | Risk | Mitigation |
|---|---|---|
| R-1 | The real data lives on another machine and has not been backed up | Run `python scripts/backup_data.py` there **before** pulling these changes |
| R-2 | Stricter loading (Phase 1) may reject existing files that the old code tolerated, either silently-corrupt files or unexpected field types | No silent repair. A clear error names the file and key, and the app does not write. Validation is limited to fields the code actually uses |
| R-3 | Legacy recipe files mix API and hand-entered recipes | Phase 3.5 cannot separate them retroactively. Option offered: before the first refresh under the new code, diff the current files against a fresh API build and move entries that do not come from the API into overrides (D-3) |
| R-4 | Legacy stored `0` prices are indistinguishable from OCR failures | Interpretation needs a decision (D-2) |
| R-5 | Stored derived fields (`craft_cost`, `profit`, `roi`) become stale or are computed without tax | Phase 3 recomputes on read and ignores stored derived values. They may be left in place or stripped on the next save (no information loss) |
| R-6 | Moving the data root (Phase 6) could make data "disappear" | Legacy location detected. Moving needs explicit confirmation, a backup first, and is reversible (copy, never move-delete) |
| R-7 | Windows: `os.replace` fails while antivirus or an editor holds the file | Short bounded retry, then a clear error. The original file is never truncated |

---

## 5. Decisions

### Decided by the owner (2026-12-07)

| ID | Decision | Consequence |
|---|---|---|
| D-1 | The 2 % sale tax is **rounded up**: `tax = (price * 2 + 99) // 100` | Never overstates profit. Phase 3.2 |
| D-2 | A `0` already stored in existing data (`sell_price: 0`, `price: 0`) is **unknown** | No data rewrite is needed. Loaders treat a stored 0 as "no price", so the next run reads it again. Phase 3.1 |
| D-6 | Setups: **owner on Fedora, Wayland session, 2560×1440**. **Boyfriend on Windows 11**. Screenshots to follow | Windows is the setup most likely to work fully (see §1). For the Fedora/Wayland setup the capability probe (Phase 4) must establish whether input, screenshots and focus detection work with the game under XWayland. Without screenshots, region scaling stays as is (Phase 7) |
| D-7 | Incomplete items under sorts whose key needs a missing value go into a separate **"Incomplete calculation"** block after the ranking. Sort 2 (level) keeps them in place, marked as incomplete | Phase 3.1 / 5 |
| D-8 | Option 4, OCR failure: report it, keep the stored price, ~~ask for the price at once~~ **offer manual entry once the whole market has been read, exactly as options 1 and 5 do (amended by the owner, 2026-12-08: the owner starts the automation and leaves the computer, and types the missing prices on coming back)**. Only a positive integer is accepted. An empty answer (or an abort) keeps the previous valid price, or leaves it unknown if there was none. No freshness rules and no notifications in option 4 | Done in Phase 3 |
| D-3 | **Rejected.** No legacy recipe migration. Hand-entered recipes are an obsolete feature, and a recipe missing from the API may have been removed or renamed upstream | See D-9 |
| D-9 | **Recipes:** keep manual recipe entry in options 1 and 4 when a recipe is missing; save and use it as before. An API refresh may overwrite it. No preservation system, migration or override layer. **Levels:** no manual level prompts. A missing level never blocks a calculation; it is shown as unknown and handled explicitly by level filters and level-based sorts | Done (before Phase 4) |
| D-4 | Data root: keep `<repo>/app/...`, resolved from the code location instead of the CWD, with a `DOFUS_PROFITS_DATA` override. No data move | Phase 6 |
| D-5 | **Corrected (owner, 2026-12-07).** A single reading cannot tell a real 7 from a misread, so a second signal is used. **Resources and consumables:** the ×1, ×10, ×100 and ×1000 lots are cross-checked. A single-digit unit price is **accepted when another lot backs it up** (a real 7 comes with ×10 ≈ 70, ×100 ≈ 700) and treated as **suspicious** when none does. The current code is wrong here: it divides each lot by its size and then applies `> 9` to the per-unit result, so a resource that really costs 5 is always rejected, even when the ×10 lot clearly reads 50. Details to settle in Phase 7 (D-11) | Phase 7 |
| D-10 | Esc asymmetry is **intentional**: equipment always closes the item window; resources and consumables press Esc only when a price was read. Kept as is. **Refined after the first Fedora run:** all three press Esc only when an item window opened (with none open, Esc closes the market; the old "always" relied on always clicking a result) | Done |
| D-11 | D-5 details, **decided (owner, 2026-12-07)**: (a) "backed up" means another lot's per-unit price is also single-digit (same order of magnitude). (b) A suspicious reading is **not stored and not offered for manual entry**: the item is marked incomplete and the batch carries on. (c) Equipment keeps rejecting single-digit prices as OCR failures. (d) **A suspicious reading overrides an older valid price**: the item becomes incomplete and leaves the rankings. Reason (owner): a lot that cannot be read reliably may simply be missing from the market, so the item cannot be bought and crafted now, and its calculation is not useful. Implementation note: the old price stays in the file (no data deleted) but is ignored while a newer suspicious reading is recorded; this is an exception to "an OCR failure never replaces a stored price", limited to suspicious lot readings | Phase 7 |
| D-13 | **Python 3.15 is the minimum (owner, 2026-12-07); supersedes Q-10 (3.10+).** Both machines run 3.15 (Fedora's system Python is 3.15.2; Windows installs it from python.org). One version to keep tested for two users. Pins, Ruff, mypy and CI target 3.15 only | Done |
| D-12 | The notification **sender is always `dofusprofits@gmail.com`** (a constant in `app/mailer.py`, the owner's explicit choice; this supersedes "no default sender" for the sender only). Its keyring entry (`dofusprofits.smtp` / `password`) **must not change**; a test pins both. `local.yaml` holds only `recipients`. A `sender` equal to the fixed address (from the earlier template) is accepted; any other is rejected with a message | Done |
| D-14 | **The city does not matter (owner, 2026-12-07):** prices are the same across a server's cities (the city once changed where the market was on screen). All city settings are removed | Done |
| D-15 | **The API is trusted (owner, 2026-12-07):** no guard against ingredients it fails to name | No change |
| D-16 | **Players are the future audience (owner, 2026-12-07):** the project is to be open sourced, mostly for players, with a **desktop window** instead of the terminal menu. The owner mostly browses rankings with different filters, and uses the level range to update prices. Tab completion of names is not wanted | In progress: §7 (Phases 9 to 11) |
| D-20 | **Translation (owner, 2026-12-07):** the interface and the game language are to support **English, French and Spanish** besides Portuguese. Portuguese stays the default. This extends Q-11 (code in English, interface in Portuguese) | Planned: Phase 15. Window texts are marked for translation from Phase 11 on, with gaps (§7, audit) |
| D-22 | **Automation is opt-in (owner, 2026-12-07):** when the project is open sourced, it ships with **manual price entry as the default**; automated price reading is an explicit opt-in, because it may break Ankama's terms of service. Applies **everywhere**, the owner's own setup included: the owner opts in like any player. **Confirmed (owner, 2026-12-07):** in the future the default is manual, and the player can opt in to automation, in the window too (D-24) | **The setting in the terminal: done** (Phase 12 c): main-menu option 7, saved in `config/state.yaml`, on by default. In the window: Phase 12. Manual by default at the latest from the release (Phase 16, `AUTOMATION_DEFAULT` in `app/config.py`). Until then automation stays on as today |
| D-23 | **The window behaves exactly like the terminal (owner, 2026-12-07):** same results, same rules, same files. Every difference is listed in §7 ("Differences from the terminal") and approved by the owner. **Typing prices works as in the terminal:** each price is saved as soon as it is confirmed; an invalid price is refused and asked again without affecting the others; nothing typed is thrown away; the name whose price is asked goes to the clipboard, for the market search | Typing prices: done (Phase 11). Enforced by shared code and by tests comparing both (§7, "Keeping the window and the terminal alike") |
| D-24 | **The window reads prices from the game too (owner, 2026-12-07):** everything the terminal can read by automation (OCR), the window can, with the same rules (Q-06, Q-08, Q-09, D-5, D-8, D-10, D-11). Off by default in the future, opt-in (D-22) | Phase 12 |
| D-25 | **An ingredient listed without a quantity counts 0 (owner, 2026-12-07):** if the game's website lists a recipe ingredient with no quantity, it is stored with quantity 0, so it adds nothing to the craft cost. The owner has never seen such an item | Kept as it was; pinned by `tests/test_game_api.py` |
| D-26 | **Every item and ingredient is in the game's catalogue (owner, 2026-12-08):** the catalogue comes from the game's API with the recipes, which is very reliable. So option 1 reading only the names the catalogue lists (a name it lacks is not read, and nothing says so) needs no change, nor option 4 putting such a name in the equipment market | Kept as it was |
| D-27 | **The terminal interface stays (owner, 2026-12-08):** it is not retired after Phase 13. It has sentimental value for the owner, and some players may still find it useful. The window gets the rest of the menu, and both keep behaving alike (D-23), sharing their steps (`app/updates.py`, `app/refresh.py`). **The release ships the terminal too, and it is translated later like the window (owner, 2026-12-08)** | Phase 13 no longer retires the menu; the flow tests keep driving `main.py`. Translating the terminal: Phase 15; shipping it: Phase 16 |
| D-28 | **API, not scraping (owner, 2026-12-08):** no web page is scraped; the program downloads the recipes from the dofusdu.de API. Every name that said scraping is renamed (`app/scraping.py` → `app/game_api.py`, `tests/test_scraping.py` → `tests/test_game_api.py`, `scrape()` → `download_from_api()`, `ScrapeError` → `ApiError`, `last_scraped` → `last_api_update`, `thresholds.scraping_update_hours` → `thresholds.api_update_hours`), in the code, the tests, `config/config.yaml`, the README and both documents. The two saved names are still read in their old form, so no file needs changing: `config.yaml` with the old threshold name, and `state.yaml` with the old time name, which gets the new name the next time the program writes it. A file with both uses the new one. The user's message on the startup update now reads "Atualizando as receitas pela API." | Code renamed in one change; the old names read by `OLD_NAMES` in `app/config.py` |
| D-29 | **Models, views, controllers and services (owner, 2026-12-08):** `app/` is four packages: `models` (data and rules, no screen nor game), `views` (the window and the terminal's input and output), `controllers` (the flow of the price updates) and `services` (the outside world: the game's screen, mouse and keyboard, the API, e-mail, the clipboard). Strict MVC has no place for the last, so it is its own package. **Folders only:** each module moved whole and only the imports changed, so the behaviour cannot change; the functional core stays as it is (no rewrite to classes, 2026-12-07). Files that mix layers (`app/views/window.py`, `main.py`'s menu) are split later, one at a time | `app/models/`: `pricing`, `ranking`, `names`, `profession`, `price_book`, `catalogue`, `dofus_types`, `config`, `io_utils`, `path_utils`, `clock`; `app/views/`: `window`, `ui`, `render`, `refresh_cli`; `app/controllers/`: `refresh`, `updates`, `window_update`; `app/services/`: `auto`, `automation`, `market_screen`, `market_reading`, `desktop`, `kwin_focus`, `uinput_input`, `display_server`, `clipboard`, `game_api`, `mailer` |
| D-30 | **Contributor documents in English (owner, 2026-12-08):** the project is to be open sourced (D-16), so the documents for people who read or change the code (`docs/ARCHITECTURE.md`, a future `CONTRIBUTING.md`) are in English, like the code and comments. The README stays in Portuguese for players | `docs/ARCHITECTURE.md` done; `CONTRIBUTING.md` planned |
| D-31 | **LF line endings everywhere (owner, 2026-12-08):** today most files are CRLF and a few LF, with no `.gitattributes`, so editors and Git settings make noisy diffs. Every text file uses LF: `.gitattributes` (`* text=auto eol=lf`) makes Git store and check out LF on every system, the 86 CRLF files were converted in one commit with no other change, and `tests/test_tooling.py` fails on any tracked file with CRLF or mixed endings | Done |
| D-32 | **The player's data moves to `data/` (owner, 2026-12-08):** `app/servers/`, `app/recipes/` and `app/game_data/` leave the source package for a top-level `data/` folder, so code and data no longer share folders. This supersedes D-4's "no data move" (the `DOFUS_PROFITS_DATA` override stays). The existing files must be moved without loss | Done in code: `path_utils` uses `data/`; data still in `app/servers`, `app/recipes` or `app/game_data` stops both interfaces at start with a message naming the folders to move, instead of a program that looks empty; `scripts/backup_data.py` copies both places; `.gitignore` covers both; the test guard watches both. The owner's files were moved on 2026-12-08, after a backup; every checksum matched |
| D-33 | **Comments say the reason, not a reference (owner, 2026-12-08):** a comment or docstring states why, in plain words, instead of citing a decision or audit code, a phase, a menu number, who decided or when; a reader needs no other document to follow the code. Codes, phases and dates stay in this plan and the audit. **Docstrings where lacking:** every module, package, public class, method and function has one, and private helpers whose purpose is not obvious from their name | Done: about 430 citations rewritten, about 300 docstrings added. `tests/test_tooling.py` fails on a code, a phase, "owner", an ISO date or "option N" in a comment or docstring; ruff's D100–D104 and D106 require the docstrings (test functions, methods and classes exempt: their names say what they check). Checked: with docstrings removed, every module's syntax tree is unchanged, except the guard test and two skip messages that said "owner" |
| D-34 | **The README in English (owner, 2026-12-08):** the project is to be open sourced (D-16), and its readers will not all read Portuguese, so the README is translated to English. This supersedes D-30's "the README stays in Portuguese for players". The program's interface stays in Portuguese (translation is D-20), so the README quotes its labels and messages in Portuguese, each with a translation. While translating, the README was checked against the code and corrected: the window and the terminal both send the e-mail, after more than 20 prices read in one market; option 8 quits; only Python 3.15 is supported; `pre-commit install` needs the push hook for pytest; the folder tree | Done |
| D-35 | **Notifications through ntfy, not e-mail (owner, 2026-12-09):** e-mail needed the project account's password in every player's keyring, and a password shipped with the program could be read out of it and used to send mail as the account. A desktop notification was rejected: the player is away from the computer when it matters. Instead, the player subscribes to a hard-to-guess topic in the ntfy app and writes it in `config/local.yaml` (`notifications.topic`, optional `server`, HTTPS only); the program publishes one HTTPS request per notification, with no account or password. This supersedes D-12 and answers D-18. A `local.yaml` that still has `recipients` or `sender` stops the program with a message saying what to change, rather than being ignored. `keyring` and the nine packages only it needed leave the dependencies | Done |
| D-36 | **Prices stored by the game's item id, copied at start after asking (owner, 2026-12-09):** both interfaces detect price files in the old, name-keyed form, explain what will happen, back up the data (as `scripts/backup_data.py` does), then write id-keyed copies next to them. The old files are never changed or deleted. Answering no closes the program with nothing changed; the next start asks again. Rejected: a separate script the player must run before the program starts | Phase 14 (c, d) |
| D-37 | **A saved price whose name matches several items is left out of the copy and listed (owner, 2026-12-09):** after narrowing by the profession's recipes (an item's price) or the resources market (a resource's), a name still matching several items is not copied. The copy names it; the old file keeps it, and the price is read or typed again. Rejected: copying the price to every match, as one of them may be wrong. None of the owner's 108 saved prices is affected | Phase 14 (c) |
| D-38 | **Names shared by several items in one market are always typed (owner, 2026-12-09):** the market search and OCR work by name, so a reading could return the other item's price. Such names are treated like the blacklist's: never read, always typed, with the level shown next to the name to tell them apart. The blacklist in `config.yaml` stays for other names. 35 names in the current catalogue (9 equipment, 26 consumables) | Phase 14 (d) |
| D-39 | **The first start after the change needs the internet once (owner, 2026-12-09):** the ids come only from the API, so the recipes and the catalogue are downloaded again in the new form before the prices are copied. If the API cannot be reached, nothing is copied: the program says it needs the internet once to convert, and closes; the next start tries again. Rejected: going on with the old files until a download works, which would keep two storage forms alive in the code | Phase 14 (d) |
| D-40 | **Two differences between the window and the terminal approved (owner, 2026-12-09):** a data-file error does not close the window (it explains, leaves the file, and another server or profession can be chosen), and the window does not log the recipe download step by step | Listed in §7, "Differences from the terminal" |
| D-41 | **Translations drafted by Claude, reviewed by the owner (owner, 2026-12-09):** the English, French and Spanish texts are written in this project, kept in translation files, and reviewed by the owner (or players who speak them) before the release; a fix later is one line | Phase 15 |
| D-42 | **Two language settings (owner, 2026-12-09):** the interface's language and the game's language are chosen apart (an English interface while playing in French), both saved in `state.yaml`, in the menu and in the window. Supersedes the proposal of one setting (§7, Languages) | Phase 15 |
| D-43 | **The game's language first (owner, 2026-12-09):** in Phase 15, the game's language (the API's names, the OCR language, the texts read on screen) comes before the interface's, as only it needs checks in the game, in each language | Phase 15 |
| D-44 | **A blacklist per game language, editable by the player (owner, 2026-12-09):** the names always typed are kept per game language, as the names OCR misreads differ by language; the current lists are Portuguese's. The player can edit them (where: with the per-user settings, Phase 16) | Phase 15 (c) |
| D-45 | **Every language at once (owner, 2026-12-09):** the game's data is downloaded once for all languages, respecting `api_update_hours` as before, instead of again whenever the player switches language: this avoids excessive API calls. Changing the language downloads nothing | Phase 15 (c) |
| D-46 | **gettext for both interfaces (owner, 2026-12-09):** the window, the terminal and the shared code mark their texts with `_()` (Python's `gettext`, `.po` files), instead of Qt's `tr()` and `.ts` files: the shared controllers and models write messages both interfaces show, and Qt's translator works only once a Qt application exists. One set of files; Qt's own buttons still come from Qt's translations | Phase 15 (e) |
| D-47 | **The player adds and removes servers (owner, 2026-12-09):** in both interfaces (the terminal's server menu, the window's + and − beside the server). The list is the player's, saved in `state.yaml` once they change it; `config.yaml`'s is only a new player's. A removed server's prices are kept in `data/prices/<server>/` and come back if it is added again: nothing is deleted. A name is typed, kept in lower case as the folders always were, and refused when it cannot name a folder on every system (Windows' reserved names too) or is already on the list, case aside; the last server cannot be removed | Done (this pull request) |
| D-48 | **German (owner, 2026-12-09):** a fifth language, for the game and the interface alike | Phase 15 (h) |
| D-49 | **English names in the code and the data (owner, 2026-12-09):** the documents use only English terms, quoting the interface as it appears in English; the professions and markets are named in English in the code, the settings and the data files (`smith.json`, `resources.json`, `"market": "resources"`). Both interfaces rename the files older versions wrote at start, before anything reads them; the files by item name are left as they were. The interface's source texts stay in Portuguese | Done (this pull request) |
| D-50 | **The interface's texts written in English (owner, 2026-12-09):** every text marked with `_()`, `N_()`, `ngettext` or `pgettext` is written in English in the code, taken from the English translations; Portuguese becomes a translation (`app/locale/pt/`), and the English one is gone. A new player still starts in Portuguese. Two Portuguese texts that were one in English ("Custo de Craft" and "Custo de craft") are now one. Three texts whose every translation held a dictionary of all the languages were repaired | Done (this pull request) |
| D-51 | **English by default, nothing untranslated (owner, 2026-12-09):** a new player's terminal and window start in English; a choice already saved is kept. Every text a player reads goes through a translation, `scripts/backup_data.py` included: it speaks the language saved, and its help and errors are its own, since Python's parser of arguments speaks only English. The tests still read the program in Portuguese (`TESTS_LANGUAGE`), so every text they check goes through a translation | Done; the tests' language superseded by D-52 |
| D-52 | **The game in English by default, the tests in English (owner, 2026-12-09):** a new player's game language is English too (`GAME_LANGUAGE_DEFAULT`). A `state.yaml` without a game language, written before the setting, still means Portuguese, the only language then, and so do the old files and the old blacklists (`ORIGINAL_GAME_LANGUAGE`); the Portuguese catalogue keeps its name, `items.json`. The tests read the program in English (`TESTS_LANGUAGE`); their catalogue still names the items in Portuguese. `tests/test_translations.py` checks that every language translates every text | Done (this pull request) |
| D-53 | **No legacy code (owner, 2026-12-09):** every player starts from a fresh clone, so nothing reads or converts an older version's files. Gone: the conversion of the prices saved by name (`conversion.py`, `price_copy.py`, `terminal_conversion.py` and the window's dialogs), the rename of the Portuguese file names (`english_names.py`), the refusal to start with data left in `app/`, the old names in `config.yaml` and `state.yaml` (`last_scraped`, `scraping_update_hours`, the Portuguese professions, the `*_blacklist` keys, the e-mail notifications' `recipients`), the fields older versions stored in price files (`craft_cost`, `profit`, `roi`) and `ORIGINAL_GAME_LANGUAGE`: a `state.yaml` without a game language means English, and every language's catalogue is `items.<language>.json`. The recipes are built from the default language's download. Supersedes the compatibility parts of D-14, D-28, D-32, D-36, D-49 and D-52 | Done (this pull request) |

### Still open

| ID | Question | Proposed default |
|---|---|---|
| ~~D-8~~ | *(decided, see above)* Option 4: when OCR fails for a non-blacklisted item, what should happen? Today it silently stores 0 (BL-01). Option 4 is the correction workflow (Q-05), so one option is: **keep the previous valid price, say that OCR failed, and ask for the price manually right away**. The alternative is to keep the previous price and only report the failure | Ask for the price manually right away (Q-01 forbids storing the failure; manual entry is option 4's purpose). **Needed for Phase 3.4** |

## 6. Progress log

*The paragraph below describes the first phases, on the Fedora machine. The work has since been committed and merged (pull requests #1 to #3).*

All commands below ran on this machine in throwaway virtualenvs under the session scratchpad (Python 3.11.18 and 3.10.22, dependencies at the versions in `constraints.txt`). Caches and coverage data went to the scratchpad, so the repository received no cache files. Nothing was installed system-wide. **No commits were made.** The deletion of `mypy.ini` is left unstaged.

### Phase 0 — Safe baseline — **done**

| Change | Finding | Files |
|---|---|---|
| Backup script: timestamped destination outside the repo, refuses to overwrite or to back up into the repo, SHA-256 verification, `MANIFEST.json` | Phase 0 / R-1 | `scripts/backup_data.py`, `tests/test_backup_data.py` |
| Autouse fixture: every test runs with its own `tmp_path` as CWD. Session guard: the run fails if anything under `app/servers`, `app/recipes`, `app/game_data` or `config/` is created, changed or deleted. The API test no longer monkeypatches `Path`, and now asserts that the CSVs land in `tmp_path` | TST-01 | `tests/conftest.py`, `tests/test_game_api.py` |
| `mypy.ini` deleted. `[tool.mypy]` in `pyproject.toml` is now the only config (`ignore_missing_imports = false`, so the stubs stay enforced). Test guards against a second config | TST-03 | `pyproject.toml`, `tests/test_tooling.py` |
| `constraints.txt`: universal lock (Windows/Linux/macOS markers, Python ≥ 3.10) generated by `uv pip compile` | DEP-01 | `constraints.txt` |
| `dev-requirements.txt` gains `pre-commit` and `types-requests` (previously installed ad hoc in CI) | DEP-02 | `dev-requirements.txt` |
| Pre-commit Ruff `v0.14.3` → `v0.17.6`, matching the constraints. Test guards against drift | DEP-02 | `.pre-commit-config.yaml`, `tests/test_tooling.py` |
| CI: every job installs `-r requirements.txt -r dev-requirements.txt -c constraints.txt`. Adds `ruff format --check`. Tests on Ubuntu with Python 3.10–3.13, plus Windows with 3.10 and 3.13 | DEP-02, Q-10 | `.github/workflows/ci.yml` |
| pytest `addopts`: dropped `--maxfail=1 --disable-warnings` so failures and warnings are fully visible. Dropped `pythonpath = ["app"]` (it made `app/` modules importable as top-level names) | TST-06 | `pyproject.toml` |

**Verification:**
- **Red check:** before the fixture, running the suite on a scratch copy failed the guard (`Tests modified real runtime data: added=[…app/game_data/…]`). Green after the fix.
- **Baseline:** `pytest` 56 passed. `ruff check` clean. `ruff format --check` clean. `mypy .` clean (with the stricter config). `deptry .` clean.

**Not verified:** the new CI workflow has not run on GitHub yet, so the Windows jobs are unexercised until the next push. Line endings: the repository mixes CRLF (most files) and LF. Every edited file kept its original endings, and new files use CRLF.

### Phase 1 — Persistence and data integrity — **done**

| Change | Finding |
|---|---|
| `atomic_write_text`: temp file in the destination directory → `flush` → `fsync` → `os.replace` → directory `fsync` (POSIX). Keeps the file mode of an existing file (0644 for new files). The temp file is removed on any failure, including `KeyboardInterrupt`. Bounded retry of `PermissionError` on Windows only | PER-01 |
| `save_data` serialises before touching the disk. `save_csv_data` builds the CSV in memory, with the same bytes as before (`\r\n` rows). `save_config` uses the same atomic path | PER-01 |
| `load_data`: missing → `{}` (no file created); empty/whitespace → `CorruptDataFileError`; invalid JSON / non-object root / non-UTF-8 → `CorruptDataFileError`; `OSError` → `DataFileReadError`. All carry `.path` and a Portuguese `.detail` | PER-01, PER-02 |
| `load_csv_data`: missing → `[]` with no file created. An empty file is still a valid empty catalogue | PER-02 |
| `load_items` / `load_recipes` / `load_resources` validate the fields the code uses: integer prices, costs, levels and quantities (`bool` rejected); numeric `roi`; ISO `time_updated`; `recipe` required. Unknown extra keys are tolerated. Up to 10 problems are reported per file | Phase 1 "validation", CQ-06 |
| `load_config`: no `mkdir`. A missing file raises `DataFileReadError`. Invalid YAML or a non-mapping raises `CorruptDataFileError` | PER-02, CFG-01 (partial) |
| `main()` → `run()`: any `DataFileError` is reported in Portuguese (file, problem, pointer to the backup script) and the program exits with status 1. The problematic file is never written | PER-01 |

**Tests:** `tests/test_io_utils.py` was rewritten, from 5 to 33 tests, and 3 tests were added to `tests/test_config.py`. Covered: normal read/write, corrupt, truncated, empty, whitespace, non-object root, invalid UTF-8, directory instead of file, permission denied (POSIX), missing parent directories, Unicode names, unserialisable data, `fsync` failure, `os.replace` failure, `KeyboardInterrupt` mid-write, same-directory replacement, permission preservation, Windows retry, no retry on POSIX, validation (8 malformed shapes plus the bounded report), and the legacy shapes still accepted. Two old tests that encoded the defects were changed on purpose: "load creates the file", and "loaders accept any shape". The latter now uses realistic shapes.

**Verification:**
- **Red check:** the new tests were run against the original `io_utils.py`/`config.py` on a scratch copy (only the exception names shimmed in). **31 failed**, covering every changed behaviour. The ones that pass both before and after are deliberate compatibility tests (round trip, Unicode, CSV bytes, permissions).
- **Green:** `pytest` **90 passed** on 3.11 and on 3.10. Coverage of `app/` is 99 %, but `main.py` is still not measured (TST-02 → Phase 2). `ruff check`, `ruff format --check`, `mypy .` and `deptry .` are all clean.

**Known limitations / deviations:**
- The new `main()` error path was not covered by a test at the end of Phase 1. *Phase 2 added it (`test_main_reports_corrupt_data_file_and_exits_without_writing`).*
- A data file that fails validation stops the flow that loads it. Combined with REL-02 (Phase 3.6), an error found late in option 1 (inside the cross-profession recompute) still loses that session's unsaved prices. The corrupt file itself is never overwritten.
- Validation rejects `level: null` in recipes (not present in the 2025 API snapshot). If the owner's real data has it, the app will name the file and entry rather than load it (R-2).
- `mypy --strict` still reports the existing `config.py:65` `no-any-return` (CQ-08 → Phase 8). The new code passes `--strict`.

### Phase 2 — Testability — **done**

| Change | Finding | Files |
|---|---|---|
| `pyautogui`/`pynput` are imported and their controllers created on first use (`_get_gui()`). Screen size is read lazily. `denorm_*` take an optional explicit size. Behaviour with a display is unchanged | ARC-04 | `app/auto.py` |
| Clock seam: `app.clock.now()` replaces the 13 `datetime.now()` calls in `main.py` and `logic.py` | Phase 2 "time" seam | `app/clock.py`, `main.py`, `app/logic.py`, `tests/test_logic.py` |
| `main.py` resolves `sys.stderr` when printing (it used to bind it at import, which also defeated output capture) | testability | `main.py` |
| Flow harness. Seams: scripted `input` (fails on any unexpected prompt), fake clipboard, fake market (`-1` for unreadable names, optional Ctrl+C on the N-th read), recorded notifications, fake clock, captured and parsed `display_items`, real persistence in the per-test CWD | TST-04 | `tests/flow_harness.py` |
| `main.py` is measured by coverage. `mypy_path` includes `tests/` for the harness | TST-02 | `pyproject.toml` |

**Tests added (35 passing plus 14 strict-xfail):**
- `tests/test_flows.py`, option 1:
  - fetches the item and ingredients;
  - reuses fresh prices without OCR;
  - re-reads only stale prices;
  - blacklisted names are priced manually;
  - an OCR failure can be entered manually;
  - level-range selection;
  - a missing recipe is prompted for and saved;
  - notification when more than 20 names are read;
  - items of other professions are recomputed.
- `tests/test_flows.py`, option 3: listing by name and by price.
- `tests/test_flows.py`, option 4:
  - reads the price even when fresh (Q-05 distinction);
  - blacklisted items are priced manually.
- `tests/test_flows.py`, option 5:
  - updates resources and dependent items in all professions;
  - blacklisted resources are priced manually;
  - an OCR failure can be entered manually.
- `tests/test_ranking_characterization.py`: the exact order of all seven option 2 sorts, the level filter and the XP level window. The data is chosen so the 2 % tax will not change any order.
- `tests/test_main_entry.py`:
  - headless import (subprocess with no `DISPLAY`/`WAYLAND_DISPLAY`; asserts `pyautogui`/`pynput` were not loaded);
  - startup skips a recent refresh;
  - startup refreshes when stale and records the time;
  - `main()` reports a corrupt config in Portuguese, exits 1 and leaves the file untouched (this covers the Phase 1 error path).

**Intended behaviour pinned as strict xfail (each one must flip when its fix lands):**

| Test | Finding | Current failure, verified with `--runxfail` |
|---|---|---|
| option 1 profit includes the tax | Q-03 | `600 == 580` |
| option 1 declined ingredient OCR failure not stored | BL-01 | stored `0` |
| option 1 retries an OCR failure on the next run | BL-01 | not re-read (cached 0 is "fresh") |
| option 1 declined item OCR failure not stored | BL-01 | stored `0` |
| option 1 legacy stored 0 is re-read | D-2 | not re-read |
| option 1 recomputes other items of the same profession | BL-02 | `110 == 210` (stale cost) |
| option 1 Ctrl+C keeps prices already read | REL-02 | nothing saved |
| option 1 manual recipe survives the API refresh | PER-03 | prompted for the recipe again |
| option 4 prices an item without a record | BL-03 | `KeyError: 'Sword'` |
| option 4 saves a recipe entered by the user | BL-04 | prompted for the recipe again |
| option 4 OCR failure not stored as 0 | BL-01 / D-8 | stored `0` |
| option 5 declined OCR failure not stored | BL-01 | stored `0` |
| option 5 Ctrl+C keeps prices already read | REL-02 | nothing saved |
| startup continues offline, `last_api_update` kept | REL-01 | `ConnectionError` |

**Verification:**
- **Red check:** the headless-import test, run against the original `auto.py` on a scratch copy, fails with `KeyError: 'DISPLAY'`.
- **Green:** `pytest` **119 passed, 14 xfailed** on 3.11 and on 3.10. Coverage: `main.py` 92 %, total 95 %. `ruff check`, `ruff format --check`, `mypy .` and `deptry .` are all clean.

**Remaining gaps:**
- Lines of `main.py` still uncovered: the "Voltar" (back) branches, "no items in that level range", a mismatched quantity count, fresh blacklisted names, accepting manual entry for an item whose OCR failed, option 2's missing-level prompt, and option 1's item-category notification. None of them is on a path the Phase 3 fixes depend on; they will be covered as those paths are touched.
- No test drives the real `app/auto.py` input or screenshot functions. That needs a display and the game, so it belongs in the manual smoke checklist (Phase 8).
- The new headless test is the first CI job that imports `cv2`. It works here. If the GitHub Ubuntu image lacks `libGL`, the fix is to switch to `opencv-python-headless` (the code uses no OpenCV GUI functions).

### Phase 3 — Calculation correctness — **done** (3.4 partially, 3.5 on hold: D-9)

| Change | Finding | Files |
|---|---|---|
| Domain module: `sale_tax` (2 %, rounded up), `net_revenue`, `known_price` (only a positive int is a price; `None`, legacy `0`, the `-1` sentinel, wrong types → unknown), `is_fresh`/`parse_timestamp`, and the `Valuation` value type. `value_item` returns an incomplete valuation (no craft cost, profit or ROI) whenever the recipe or any price is unknown, and lists the missing ingredients in sorted order | Q-01, D-1, D-2, BL-01, BL-07, BL-09 | `app/pricing.py` |
| `PriceBook`: write-through store over the existing JSON (same keys). Saves after every price (REL-02), refuses to store non-prices, "fresh" requires a known price. Legacy `craft_cost`/`profit`/`roi` fields are **left in the files and ignored** (no data deleted) | REL-02, BL-01, D-2, R-5 | `app/price_book.py` |
| Craft cost, profit and ROI are computed when displayed or sorted, never trusted from storage. `update_item` / `update_all_items_given_resources` are removed, which removes the lost update | BL-02 | `main.py`; `app/logic.py` deleted |
| Option 2 sort logic moved verbatim to `app/ranking.py` (XP tables, 24-level window, `user_level*20`, keys and directions unchanged; the characterization tests are unchanged and green). New: items without the value a sort needs are returned separately (D-7) | Q-04, D-7 | `app/ranking.py` |
| Rendering moved out of the domain: unknown values shown as "unknown"; incomplete items say "incomplete calculation (missing: sell price, recipe, price of X…)"; item names escaped for Rich; D-7 block "Incomplete calculation (not ranked)" | Q-01, UI-02, ARC-03 (partly) | `app/render.py` |
| `get_price_input`: positive integer, `1500` or `1.500`; rejects `0`, `1.5`, negatives and text with a message; an empty answer skips. Used for **every** manual price (blacklist, not-found, option 4) | D-8, UI-01 (prices) | `app/ui.py` |
| Flows. A shared `refresh_prices` serves option 1 (items and ingredients, with freshness) and option 5 (no freshness). Option 4 keeps its own loop: no freshness, no notification, D-8 on OCR failure. OCR failures print "not found" and are never stored. Iteration is sorted, so prompt order is deterministic | ARC-02 (partly), BL-03, D-8, Q-05, BL-09 | `main.py` |
| Ctrl+C during an operation returns to the menu ("The prices obtained so far were saved"). Ctrl+C at the menu, or closed input (`EOFError`), exits with code 130 and no traceback | REL-02 | `main.py` |

**Deliberate behaviour changes (all from owner decisions or findings):**
1. Profit and ROI are net of the 2 % tax.
2. Unknown inputs are shown as an incomplete calculation and excluded from rankings that need them.
3. An OCR failure is no longer saved as `0`.
4. Manual price entry rejects 0 and decimals and allows skipping. Before, a blank answer re-prompted forever, `0` was accepted, and `1.5` became `15`.
5. The not-found prompt for items now says "Sell price" (it said "Buy price").
6. Recipes typed in option 1 are saved immediately rather than at the end.
7. An item with no or empty recipe is "missing: recipe" instead of costing 0.
8. Prices stored with a time are now re-read when they are 0 (D-2).
9. Prompt order is alphabetical instead of random.

**Not changed:** prompts and menus otherwise; option 4 still asks for a recipe but does not save it (D-9); BL-05 (names as identity) deferred by the owner; the persisted format (same keys, nothing removed).

**Tests:**
- `tests/test_logic.py` was ported, not dropped:
  - freshness → `test_pricing.py`;
  - profit and ROI → tax-aware `Valuation` tests;
  - "missing price counts as 0" → "missing price makes the calculation incomplete";
  - formatting → `test_render.py`;
  - `update_all…` → covered by the flow tests that recompute on display (cross-profession and same-profession).
- New modules: `test_pricing.py` (tax boundaries 0, 1, 49, 50, 51, 99, 100, 101, 1000, 1 234 567; non-prices; valuations), `test_ranking.py` (D-7 per sort, XP window, the `xp_factor` formula), `test_render.py` (incomplete wording, escaping, D-7 block), `test_price_book.py` (immediate save, invalid prices refused, legacy 0, freshness, legacy fields untouched).
- `test_ui.py`: `get_price_input` (8 cases).
- `test_flows.py` / `test_main_entry.py`:
  - **10 xfails flipped to normal tests:** tax, three BL-01 cases, retry on the next run, legacy zero, BL-02, Ctrl+C in options 1 and 5, BL-03.
  - **The option 4 OCR-failure xfail was replaced** by the four D-8 cases the owner asked for: existing price kept when skipped; existing price replaced by a manual one; no record → unknown, with `0` and `1.5` rejected; no record → manual price saved. Also added: option 4 sends no notification.
  - **Also added:**
    - option 1 shows an incomplete calculation, and a skipped blacklisted price stays unknown;
    - D-7 in option 2 (sorts 1, 3, 5, 7 separate the incomplete item; sort 2 keeps it in place);
    - option 3 lists unknown prices last;
    - Ctrl+C returns to the menu, and closed input exits cleanly.

**Verification:**
- **Red check:** the 18 new tests that target changed behaviour fail against the original `main.py`/`logic.py` on a scratch copy. The option 4 no-notification test is characterization and passes on both, as intended.
- **Green:** `pytest` **206 passed, 3 xfailed** on 3.11 and on 3.10. Coverage: `main.py` 92 %, total 97 %. `ruff check`, `ruff format --check`, `mypy .` and `deptry .` are all clean.
- **Remaining xfails:** PER-03 and BL-04 (D-9), REL-01 (Phase 4).

**Limitations:**
- The 2 % tax and "incomplete" figures were verified with unit and flow tests only. No real-data comparison was possible (no runtime data on this machine).
- `main.py` still holds the hard-coded notification address (CFG-03 → Phase 4).

### D-9 (owner decision, applied before Phase 4)

| Change | Files |
|---|---|
| The recipe prompt no longer asks for the level. A typed recipe is saved as `{"recipe": {...}}` in options 1 **and 4** (BL-04) | `main.py` |
| Option 2 no longer asks for missing levels. Items with an unknown level are valued normally and listed in a separate block, "Unknown level (not ranked, not filtered by level)". This applies to any level filter, the level sort and the XP sorts | `main.py`, `app/render.py` |
| Option 1, level range: recipes without a level are not included, and the count is printed ("N recipe(s) … without a known level are left out of the range") | `main.py` |
| `RecipeEntry.level` is optional. `"level": null` (as older API refreshes could write) is accepted on load. The API refresh leaves an unknown level out instead of writing `null` | `app/dofus_types.py`, `app/io_utils.py`, `app/game_api.py` |
| Item titles always show the level: "(Unknown level)" when unknown | `app/render.py` |

PER-03 xfail test removed (behaviour accepted). BL-04 xfail turned into a normal test. Added tests: no level prompt in option 2, unknown-level block for sorts 1, 2 and 7, level range skipping recipes without level, API items without level, `null` level accepted on load.

### Phase 4 — External integrations — **done** (automation not yet tested with the game)

| Change | Finding | Files |
|---|---|---|
| The API refresh downloads and validates all three categories (object, non-empty `items` list, every item named) and requires at least one recipe **before writing anything**. Network, HTTP and JSON errors and invalid payloads raise `ApiError`. Each file is then written atomically (Phase 1) | INT-01 | `app/game_api.py` |
| Startup: when the refresh fails, a Portuguese warning is shown, local data is kept, `last_api_update` is not updated (so the next start retries), and the menu opens | REL-01 | `main.py` |
| Notification addresses are read only from the **git-ignored** `config/local.yaml` (`notifications.sender`, `notifications.recipients`). Template: `config/local.example.yaml`. No file means no notification and a one-line message. Invalid content is reported like any other data-file error. The addresses are never written to `config/config.yaml`. **Both hard-coded addresses were removed from the code** | CFG-03 | `app/config.py`, `main.py`, `.gitignore` |
| Mailer: no default sender; `send_email` returns `bool`; keyring, SMTP and network failures are logged (`logging`, Portuguese) and never raised; the password is checked before connecting; background sends are awaited for up to 15 s at exit | INT-03 | `app/mailer.py`, `main.py` |
| **Automation safety session** around every OCR batch (options 1, 4 and 5). See below | INT-02, Q-08, Q-09 | `app/automation.py` (logic, 100 % covered), `app/desktop.py` (platform adapter), `app/auto.py`, `main.py` |

**Automation safety session:**
1. **Capability probe** before any input: X server present on Linux, mouse, keyboard and a 1×1 screenshot, Tesseract, clipboard. If anything fails, the problems are listed, the message says nothing was sent, and the names go to the existing manual-entry prompts (option 4: the D-8 prompt for each item).
2. **Focus.** The window focused when the batch starts is the terminal. No input is sent until a *different* window whose title contains "Dofus" has the focus: the user clicks the game, with a 30 s limit. This excludes the terminal even when its title contains "Dofus-Profits". Where the focused window cannot be determined, the user must confirm, then gets 5 s to click the game.
3. **Before every click, key press and mouse step** (`automation.checkpoint()` in `app/auto.py`), the batch is aborted if F8 was pressed, the mouse is within 5 px of the top-left corner, or the game no longer has the focus. Waits in `auto.py` became abortable `pause()` calls. The 50 ms button hold stays uninterruptible so a button is never left pressed. Input outside a session raises an error.
4. **Abort** returns to the menu with "Automation stopped: <reason>. The prices obtained so far were saved." Prices are saved one by one (Phase 3), so they are kept.
5. **Option 4, D-8:** when OCR fails, the session pauses its focus check while the user types the price, then waits for the game to have the focus again before any further input.
6. **Clipboard:** the content from before the batch is restored afterwards (best effort).
7. **Esc behaviour unchanged** (see D-10).

**Platform status (honest):**
- **Fedora/Wayland (this machine):** checked read-only, with no input and no screenshot. With `DISPLAY` set (XWayland), `_NET_ACTIVE_WINDOW` reports an X window while the terminal has focus. So the "terminal first, then the game" logic can work here, **if the game runs under XWayland**. Not tested with the game: input injection, the F8 listener and screenshots under Wayland are still unverified.
- **Windows 11:** adapter written against pygetwindow's API. **Not run on Windows.**

**Tests (Phase 4):**
- `test_game_api.py`: refresh writes; 7 failure kinds (offline, HTTP, not JSON, not an object, empty, no `items`, unnamed items) leave every file byte-identical; no recipes → rejected.
- `test_main_entry.py`: REL-01 xfail turned into a normal test using the real `download_from_api()` with a failing network (recipes unchanged, `last_api_update` unchanged, warning shown); abort returns to the menu.
- `test_config.py`: no local file, no section, valid addresses, 5 invalid shapes, corrupt file, addresses never written to `config.yaml`.
- `test_mailer.py` (mailer now in coverage, 100 %): send path; no recipient; missing password (no connection); keyring error; no STARTTLS; auth, refused and timeout errors logged and not raised; exit waits with a timeout.
- `test_automation.py` (23 tests): probe failure sends nothing; waits for the game; terminal with "Dofus" in its title is not the game; focus timeout; unverifiable focus needs confirmation and then delays; F8; corner (and just outside it); loss of focus to another window, to the terminal, to nothing or to unknown; abortable pause; `user_turn`; clipboard restored after success and after an abort; unreadable clipboard not overwritten; unsupported hotkey announced; input outside a session refused; no nesting.
- `test_flows.py`: the harness runs the **real** session on a fake desktop, and the fake market calls `checkpoint()` as `auto.py` does. Unavailable automation → manual fallback with no reads (options 5 and 4); option 4 manual entry mid-batch; abort mid-batch keeps the prices already read, closes the session and restores the clipboard; fresh prices start no session; no recipient → no notification.

**Verification:**
- `pytest` **274 passed, 0 xfailed**, on Python 3.11 and 3.10. Coverage: total 97 %, `main.py` 93 %, `app/automation.py` and `app/mailer.py` 100 %.
- `ruff check`, `ruff format --check`, `mypy .` and `deptry .` are all clean. `pygetwindow` and `python-xlib` were already locked in `constraints.txt` as transitive dependencies; they are now declared in `requirements.txt` with platform markers.

**Owner action needed for notifications:** copy `config/local.example.yaml` to `config/local.yaml` on each machine and fill in the addresses. The SMTP password stays in the keyring as before.

### Owner decisions D-4, D-5, D-10 (recorded before Phase 5)
D-4 approved as proposed (Phase 6). D-5: first recorded as "keep `> 9`", then **corrected by the owner** to the lot cross-check (see §5). D-10: the Esc difference is intentional; unchanged.

### Phase 5 — Consolidation — **done**

Most of the planned Phase 5 work was already done in Phase 3: pure `pricing` and `ranking`, rendering with Rich escaping in `render`, a shared `prompt_recipe`, and the ranking characterization tests. What remained was ARC-02.

| Change | Finding | Files |
|---|---|---|
| One price refresh service for options 1, 4 and 5. What differs is a `RefreshPolicy`: `option1_policy(hours)` reuses fresh prices and collects failures; `OPTION4_POLICY` always reads and asks at once (D-8); `OPTION5_POLICY` always reads and collects failures. Side effects (clipboard, typed price, OCR, automation session) come in through `RefreshIO`, so the service is tested without the CLI. Returns a `RefreshReport` (cached / read / manual / skipped / not found / automated / automation unavailable) | ARC-01, ARC-02 | `app/refresh.py` (new, 100 % covered) |
| `main.py`: option 4's own loop and `enter_prices_manually`/`refresh_prices` were removed; options 1, 4 and 5 call the service. 579 lines (869 in the last commit) | ARC-01, ARC-02 | `main.py` |

**One behaviour change:** option 1 no longer e-mails "prices … read successfully" when automation was unavailable and nothing was read (introduced by the Phase 4 fallback). Everything else, including prompts and messages, is unchanged. All 274 earlier tests passed **unmodified** after the move.

**Tests:** `tests/test_refresh.py` (14): per policy (reuse versus re-read, collect versus ask now, no session when everything is fresh, unavailable automation), shared rules (blacklist always typed, for all three policies; fresh blacklisted reused in option 1; a failure never replaces a price; report contents), `enter_manually`. `test_flows.py`: no success notification when nothing could be read.

**Verification:** `pytest` **289 passed** on 3.11 and 3.10. Coverage: total 97 %, `main.py` 91 %. `ruff check`, `ruff format --check`, `mypy .` and `deptry .` are all clean.

### D-5 corrected by the owner (before Phase 6)
The first record ("keep `> 9`") was wrong. The decision is a **lot cross-check** for resources and consumables: accept a single-digit unit price when another lot backs it up, and treat it as suspicious when none does. See §5 D-5, and D-11 for the details to confirm before Phase 7.

### Phase 6 — Configuration, paths, portability — **done**

| Change | Finding | Files |
|---|---|---|
| **One data root** (D-4): the repository containing the code, found from `__file__`, so starting the program from another directory no longer creates an empty data tree there. `DOFUS_PROFITS_DATA` points everything (data **and** `config/`) at another directory with the same layout. Nothing is moved. `download_from_api()` used bare `Path("app/...")` relative to the CWD; it now uses the same helpers | PER-05 | `app/path_utils.py`, `app/game_api.py` |
| **The program no longer writes the tracked `config/config.yaml`** (it rewrote it on every API refresh, leaving a dirty working tree and dropping comments). The refresh time goes to `config/state.yaml` (git-ignored, written atomically). A `last_scraped` (now `last_api_update`) still in `config.yaml` is read as a fallback until `state.yaml` has one, so existing setups do not refresh again unnecessarily. Per-user settings stay in `config/local.yaml` (git-ignored), which may also set a different `default_city`, e.g. one city per player | PER-04 | `app/config.py`, `main.py`, `.gitignore` |
| **Validation** on load, every problem at once, in Portuguese, naming the file: non-empty `servers`/`cities`/`professions`; `default_city` in `cities`; `thresholds` with exactly the three keys as positive integers (the `cast(Thresholds, …)` in `main.py` is gone); blacklists as lists of text; ISO timestamps | CFG-01 | `app/config.py` |
| `last_api_update` is accepted quoted or unquoted (YAML turns an unquoted ISO date into a `datetime`) | CFG-02 | `app/config.py` |
| Professions are checked against the single list in `game_api.PROFESSION_TO_ITEM_TYPE` | CFG-04 | `app/config.py` |
| `scripts/backup_data.py` follows `DOFUS_PROFITS_DATA` and also backs up `config/local.yaml` and `config/state.yaml` | R-1 | `scripts/backup_data.py` |
| Removed `save_config`, `Config.to_dict`, `Config.from_dict` and `_serialize_dataclass` (nothing writes `config.yaml` any more) | PER-04 | `app/config.py` |

**Tests:**
- `test_config.py` was rewritten for the three-file model:
  - loads everything, including Unicode;
  - optional blacklists;
  - **the real tracked `config.yaml` is valid** (read-only);
  - missing or corrupt config;
  - 10 invalid shapes, each with its Portuguese message, plus all problems reported at once;
  - legacy `last_scraped` in `config.yaml`, unquoted timestamp, invalid timestamp;
  - `save_state` leaves `config.yaml` byte-identical, is atomic, and its value wins;
  - corrupt state;
  - local file: e-mail, `default_city`, and 7 invalid shapes;
  - the program never writes addresses.
- `test_path_utils.py` (new): resolution from another CWD; the override applies to every path; a relative override is resolved.
- The test isolation now also sets `DOFUS_PROFITS_DATA` to each test's temporary directory.

**Verification:** `pytest` **303 passed** on 3.11 and 3.10; ruff, format, mypy and deptry clean. `git status` shows `config/config.yaml` unchanged.

**Notes for the owner:**
- After this update, the first API refresh writes `config/state.yaml`. From then on `config/config.yaml` is not modified. The old `last_scraped` line in it can be deleted by hand whenever convenient; it is harmless if left.
- With `DOFUS_PROFITS_DATA` set, that directory needs its own `config/config.yaml`.

### Phase 8 — Quality and documentation — **done** (run before Phase 7, at the owner's request)

| Change | Finding | Files |
|---|---|---|
| `mypy` in **strict** mode for the application and the tests. Fixes: `fetch_json` returns `object` (the body is only trusted after `validate_payload`); the pynput stub declared `Controller.pressed()` as `bool`, but it is a context manager, so the `cast` in `auto.py` is gone; tests patch `os`/`time` directly instead of reaching through `app.io_utils` | CQ-08 | `pyproject.toml`, `app/game_api.py`, `typings/pynput/keyboard.pyi`, `app/auto.py`, tests |
| Coverage threshold: `fail_under = 95` (currently 97.5 %) | TST-02 | `pyproject.toml` |
| Dead code removed from `auto.py`: `STORES` (several coordinates off-screen), `open_store`, `StoreData`, `StoreEntry`. **Kept** for Phase 7: `safe_filename` with the commented OCR debug lines, and the unused `city` parameter of `fetch_*_price` | ARC-05 | `app/auto.py` |
| Input validation with explanations: integer prompts no longer strip dots (`1.5` used to become `15`) and say what range is expected; yes/no and `[nome]` prompts explain the expected form; recipe quantities are validated (positive integers, exactly one per resource, any spacing) instead of crashing on a non-number | UI-01 | `app/ui.py`, `main.py` |
| README rewritten in Portuguese: requirements (Tesseract, clipboard tools), installation with `constraints.txt`, the menu, business rules (2 % tax rounded up, cheapest unit lot, incomplete calculations, unknown levels, OCR failures), blacklist purpose, option 4 correction workflow, automation safety and the per-platform status (**stated as not yet tested with the game**), configuration files, e-mail with keyring, data root and `DOFUS_PROFITS_DATA`, backup, troubleshooting, a manual test checklist, development commands, module map. The licence text said MIT while `LICENSE` and the badge are GPL v3; corrected to GPL v3 | DOC-01/02/03 | `README.md` |

Deterministic ordering and mailer logging were already done (Phases 3 and 4).

**Tests:** `test_ui.py` (integer input explains and rejects `1.5`; open upper bound; yes/no; names; 6 quantity cases); `test_flows.py` (recipe entry survives bad quantities).

**Verification:** `pytest` **315 passed** on 3.11 and 3.10, coverage 97.5 % (threshold met). `ruff check`, `ruff format --check`, **`mypy .` (strict)** and `deptry .` are all clean.

### D-12 and D-11 (d) (owner, after Phase 8)
- Sender fixed (D-12): `app/mailer.py`, `app/config.py`, `main.py`, `config/local.example.yaml`, README. Tests: fixed sender and keyring entry pinned; old-template file with the fixed sender loads; a different sender is rejected. 317 passed on 3.11 and 3.10; all checks clean.
- `.gitignore`: `screenshots/` for the Phase 7 game screenshots (never committed).

### Phase 7 — OCR correctness — **done (offline; not yet run in the game)**

Evidence: 14 owner screenshots (`screenshots/`, git-ignored), Fedora and Windows 11, both 2560×1440 with 125 % system scaling, city Astrub, with the true prices in `screenshots/LEIAME.txt`. Tesseract 5.5.5 installed by the owner on Fedora.

**Findings from the screenshots**
- The proportional-scaling assumption is **false**. The game draws its interface 1.25× larger on Windows than on Fedora at the same screen size (market list 531×657 vs 665×821; price rows 399×36 vs 499×45). The old screen fractions (from a 1360×768 reference) matched neither price panel. Its search-box and first-result clicks happened to land on Windows but hit the market header on Fedora.
- `fedora_recurso_pepita.png` first showed Osso de Chafer (a mislabelled file); the owner replaced it and corrected LEIAME.txt. The new file reads correctly.

| Change | Finding | Files |
|---|---|---|
| **Pure reading rules** with explicit outcomes `PRICE` / `NOT_FOUND` / `SUSPICIOUS` (no `-1`, no 0): `parse_amount` accepts only one well-formed number (`17.500`, `17500`, `17,500`, spaces); malformed groups such as `17.50` are rejected, not guessed. `parse_lot` reads the lot size from the row (1, 10, 100, 1000), so missing lots (Fragmento de Anomalia has no ×1000) are handled. `lots_reading`: cheapest unit price (Q-02), D-5/D-11 cross-check on **per-unit** values; under 1 kama per unit counts as 1 (owner approved). `equipment_reading`: first row, single digit = failure (D-11 c) | TST-05, BL-06, D-5, D-11 | `app/market_reading.py` (new, 100 %) |
| **Geometry found on the screenshot, not fixed:** price rows by their background colour (one aligned column of wide 9–13.5:1 bands; anything ambiguous returns nothing); lot and price cells as fractions of each row. The market's result list by its background colour; the search box and the first-result slot relative to it. An empty search is detected **before** clicking, so no blind click. Screenshot pixels are converted to mouse coordinates by the screen/screenshot ratio | INT-02, D-6 | `app/market_screen.py` (new, 100 %) |
| OCR: each cell is upscaled, inverted to dark-on-white, padded, read with `--psm 7` and a digits/separators whitelist. **All 14 screenshots read exactly the prices in LEIAME.txt on both systems** (lots and equipment) | TST-05 | `app/auto.py` |
| `auto.py` rewritten around the above. All checkpoints, pauses, movement and the hold sleep kept. The old per-name region exceptions (Anomaly Fragment, the essences…) are gone: row detection covers them. After the click, it waits up to 2 s for the price panel. Removed: the fixed regions, `extract_numbers` (returned 0 on failure), `preprocess_image`, `denorm_*`, the commented debug lines and the unused `city` parameter. `DOFUS_PROFITS_OCR_DEBUG=<dir>` saves each screenshot and the text read | INT-02, Phase 7 plan | `app/auto.py`, `main.py` |
| D-10 refined, same intent: resources and consumables press Esc **when a price panel is open** (before: when a price was read). They differ only when a panel is open but unreadable or suspicious, which previously left the panel open. Equipment still always presses Esc | D-10 | `app/auto.py` |
| **D-11 (d):** a suspicious reading is not stored, not prompted (option 4 included) and recorded as `suspicious_reading` (time) on the record; `PriceBook.price()` ignores the stored price while it is set (the item is incomplete and leaves the rankings), and the next price set removes it. No data deleted; the validator accepts the new field; older files are unaffected | D-11 | `app/price_book.py`, `app/refresh.py`, `app/io_utils.py`, `app/dofus_types.py` |
| `RefreshIO.read_price` returns a `Reading`; `RefreshReport.suspicious` lists the suspicious names; the line says "leitura suspeita" | ARC-02 | `app/refresh.py`, `main.py`, `tests/flow_harness.py` |
| README: the cross-check rule, how the market is found, the debug option, troubleshooting rows, module list | Docs | `README.md` |

**Tests:** `test_market_reading.py` (table-driven: 20 parse cases, lot parsing, every screenshot's lots plus the D-5/D-11 edge cases, equipment, inconsistent readings refused); `test_market_screen.py` (synthetic images for every detection rule; with the owner's screenshots present, the geometry and, with Tesseract, the OCR of all 14 against LEIAME.txt; both skip when absent, e.g. in CI); `test_refresh.py` (suspicious reading under each policy: not stored, not asked, old price set aside; a later price clears it).

**Verification:** `pytest` **422 passed** on 3.11 and 3.10, coverage 97.8 %. `ruff check`, `ruff format --check`, `mypy .` (strict) and `deptry .` clean.

**Not verified (needs the game):** clicks and typing, screen capture under Wayland/XWayland and on Windows, the 2 s panel wait, Esc behaviour, OCR at other resolutions or interface sizes. The item-title follow-up was done next (below).

### Item title check (owner request, after Phase 7) — **done (offline)**

**Decision (owner):** when the opened item's title is not the searched name, or cannot be read, the reading is **not found**: the price is not stored and the old price stays (same handling as any OCR failure: option 4 asks at once, options 1 and 5 offer manual entry after the batch).

| Change | Files |
|---|---|
| The title is cut above the first price row, in row units (−4.6 to −3.6 row heights; 0.18 to 1.04 of the row width). On the screenshots it reads exactly from −4.65..−3.55 to −4.55..−3.65 on both systems; the middle is used | `app/market_screen.py` |
| OCR with Tesseract's Portuguese model (`por`), English when it is not installed. With `por`, all 12 titles read exactly, accents included | `app/auto.py`, `typings/pytesseract.pyi` |
| `title_matches`: equal after ignoring case, accents, punctuation and spacing. **No fuzzy match**: a single letter can be another item. `wrong_item(title)` is `NOT_FOUND` with a note; the line reads `not found (item opened: "…")` | `app/market_reading.py`, `app/refresh.py` |
| Checked for equipment, resources and consumables before any price is used; the title also goes to the `DOFUS_PROFITS_OCR_DEBUG` output. Esc behaviour unchanged | `app/auto.py` |
| README: Portuguese model in the requirements (Fedora `tesseract-langpack-por`, Debian `tesseract-ocr-por`, Windows installer option), the check, a troubleshooting row | `README.md` |

**Tests:** 10 title-matching cases (case, lost accents, punctuation, spacing, "Brainbox" vs "Major Brainbox", one-letter difference, unreadable); title position on both systems' row sizes; the title of every real screenshot matches its item; the refresh line shows which item opened and keeps the old price.

**Not verified:** names long enough to wrap onto two lines in the item window (none in the screenshots); the Windows Tesseract install with `por`.

### Screen capture on KDE, and the click spread (owner request) — **done**

Review of the human-like input (owner question): smooth movement at about 100 steps/s, random durations (0.4–0.75 s, 0.5–0.75 s), the 20 % chance of a ±2 px correction with its 0.05–0.1 s pause, every random wait (0.33–0.5, 0.5–0.75, 0.75–1.0, 0.6–0.75 s) and the 0.05 s hold are **unchanged** from `main`; pauses are now abortable but last the same. The checkpoint on every step measured 0.3 ms per call on the owner's Fedora machine (step: 10 ms).

| Change | Files |
|---|---|
| **Fedora/KDE: automation was unavailable.** pyautogui's screenshot needs `gnome-screenshot` on Linux, which KDE does not have, so the capability probe failed and every price would have gone to manual entry. Screenshots now come from Pillow's `ImageGrab.grab()` directly: through X (XWayland included) on Linux, and the same call pyautogui already made on Windows. Measured on the owner's machine: full 2560×1440 capture in about 0.4 s; the probe now reports no problem. `pillow` declared in `requirements.txt` (already pinned in `constraints.txt`). Not verified: that the game window appears in the capture | `app/auto.py`, `app/desktop.py`, `requirements.txt` |
| **Click spread widened** to the largest that keeps every click inside its target. The Phase 7 spread was smaller than on `main`, whose first-result spread (±37 px vertically on a 70 px row) could land on the header or the second result (a wrong item), and whose search-box spread exceeded the box. Now: search box ±74 × ±8 px (Fedora), ±93 × ±10 px (Windows), clear of the magnifier and the clear (x) button; first result ±169 × ±20 px (Fedora), ±212 × ±26 px (Windows). The screenshot test checks that the whole spread stays inside the target on both systems | `app/market_screen.py`, `tests/test_market_screen.py` |

**Verification:** 436 passed on 3.11 and 3.10, coverage 97.8 %; ruff, format, mypy (strict) and deptry clean.

### Python 3.15 (D-13) — **done**

Feasibility first: in a scratch virtualenv with a uv-managed Python 3.15.2, every dependency installed and all 436 tests passed with deprecation warnings as errors. Every compiled package (numpy 2.5.5, opencv-python 5.1.0.95, Pillow 13.0.0) has ready-made 3.15 builds for Windows and Linux. Fedora's own Python 3.15 could not build `evdev` (pulled in by `pynput` on Linux; source only) without `python3-devel`; this is true of any system Python and is now in the README.

| Change | Files |
|---|---|
| `constraints.txt` regenerated for 3.15 with `--upgrade`: the versions were already the latest; the pins that only existed for 3.10 (numpy 2.2.6, Pillow 12.3.0, backports, `tomli`, `exceptiongroup`, …) are gone. `evdev` 1.9.3 → 2.0.0 | `constraints.txt` |
| Ruff `target-version = "py315"`, mypy `python_version = "3.15"`. The rule set has no upgrade rules, so no mass rewrite. The formatter now writes one `except` without parentheses (`except KeyboardInterrupt, EOFError:`, valid from 3.14): one line in `main.py` | `pyproject.toml`, `main.py` |
| OpenCV 5's type hints: a separate variable for the filtered mask | `app/market_screen.py` |
| CI: every job on 3.15; tests on Ubuntu and Windows (3.15). Not run yet: needs a push | `.github/workflows/ci.yml` |
| README: Python 3.15+ badge and requirement, `python3-devel gcc` on Fedora, python.org installer and `py -3.15 -m venv` on Windows | `README.md` |
| **Dependency review (owner question):** every package in `requirements.txt` and `dev-requirements.txt` is used, nothing imported is missing, and nothing installed is outdated. **mutmut's configuration was stale:** written for mutmut 2, while 3.10 is installed, so `paths_to_mutate` was deprecated and eight settings were silently ignored, including `exclude`: the files meant to be skipped were mutated. Rewritten with mutmut 3's names and the same intent: `source_paths = ["app"]`; `do_not_mutate` for `auto.py`, `mailer.py`, `dofus_types.py` and now `desktop.py` (needs a desktop, as in the coverage omit list); tests in `tests/`; `--no-cov` so the coverage threshold does not apply to a mutant run; `timeout_constant = 20`. Checked: the configuration loads with warnings as errors, and mutmut selects exactly those four files to skip. Dropped with no mutmut 3 equivalent: `backup`, `dict_synonyms`, `use_coverage`, `exceptions_to_ignore`, `runner_timeout`. A full mutation run was not done | `pyproject.toml` |

**Verification:** 436 passed on 3.15.2, coverage 97.8 %; ruff, format, mypy (strict, 3.15) and deptry clean. On older Pythons `main.py` stops at once with a `SyntaxError` (the `except` line), so no partial run is possible.

### First in-game test on Fedora (owner) — two fixes

| Finding | Fix | Files |
|---|---|---|
| Automation unavailable: `module 'Xlib.X' has no attribute 'FamilyServerInterpreted'`. `pyautogui`/`mouseinfo` require `python3-xlib` 0.15, an old fork that installs the same `Xlib` package as `python-xlib` 0.33 (required by `pynput`) and overwrote part of it | `overrides.txt` (`python3-xlib ; sys_platform == "never"`), passed to uv as `--override`; `constraints.txt` regenerated with it. Verified with uv on 3.15: complete `Xlib`, pyautogui works, the probe reports no problem. README: uv install commands; for pip on Linux an after-install fix (**not verified**: the command approval check failed repeatedly). Windows unaffected (both are Linux-only). Test: `test_tooling.py` | `overrides.txt`, `constraints.txt`, `README.md`, `tests/test_tooling.py` |
| "the Dofus window did not get the focus within 30 s". On KDE Wayland, with the terminal (native Wayland) focused, X keeps reporting the game (last X window) as `_NET_ACTIVE_WINDOW`, as the X input focus and as `_NET_WM_STATE_FOCUSED`. The session took the game for the terminal and waited forever. (The Phase 4 check that "`_NET_ACTIVE_WINDOW` returns an X window while the terminal is focused" was this stale value, misread as working.) | In a Wayland session (`WAYLAND_DISPLAY` or `XDG_SESSION_TYPE=wayland`) the focused window is reported as unknown: the existing unverifiable path asks for confirmation and waits 5 s; F8 and the mouse corner still abort; loss of focus cannot. Checked in the owner's session: focus unknown, no problems. Possible follow-up: query KWin over D-Bus for the real active window | `app/desktop.py`, `main.py` (prompt), `README.md`, `tests/test_desktop.py` |

| Second run: every item "not found", about 1 s each, debug output with text only. The flow stopped at the first step (market result list not found in the capture) and sent no click; the debug option saved no image in that case, so the cause is not known yet. A capture taken later with the terminal in front was full size and not black | Each "not found" now says why: `market not found on screen`, `the search found no item`, `the item's price window did not open`, `unreadable prices`, `unreadable or one-digit price`, or `item opened: "…"`. The debug option always saves the last capture. Dry run of the whole flow on the 14 screenshots (capture faked, input stubbed): right clicks, prices, reasons and Esc on both systems | `app/auto.py` |

| Third run, with captures: the first item found the market but the search box was still empty (its "Search..." placeholder): **the name was never pasted**. Then equipment's Esc, sent although no item window had opened, **closed the market**; later Esc presses reopened it now and then (alternating "market not found" / "the search found no item"). Measured: pyperclip copies with `wl-copy` under Wayland, and X then has **no clipboard owner** (X sees nothing), while the game, on XWayland, pastes from X. The Esc reached the game, so injected keys work | New `app/clipboard.py`, used by the CLI and the automation: under Wayland with an X server, copies go through **xclip** (pyperclip's xclip backend, chosen once; `main.py` no longer keeps pyperclip's stub, which always re-picked wl-copy). Without xclip the capability probe says so ("Instale o xclip"), so nothing is sent. Equipment presses Esc only when an item window opened, like resources (the old "always" relied on always clicking a result). Not verified yet: the paste with xclip in the game (xclip not installed when written) | `app/clipboard.py`, `app/desktop.py`, `main.py`, `app/auto.py`, `typings/pyperclip.pyi`, `README.md`, `tests/test_clipboard.py` |

| Fourth run (xclip installed): the market stayed open (Esc fix works), but every search found nothing, the search box was never clicked, and the owner saw the cursor vanish and reappear at about the same places. Cause: pynput injects input through X (XTest), which under Wayland moves only XWayland's own pointer, not the compositor's; the click lands wherever the real cursor is. Keys reached the game (Esc worked) because the game had the keyboard focus | New `app/uinput_input.py`: under Wayland, mouse and keyboard are kernel virtual devices (`/dev/uinput`, via evdev, already installed with pynput and now declared): an absolute pointer whose range is the screen, and a keyboard. The compositor treats them like real devices, so the cursor moves smoothly along the same humanlike path. Only the calls `auto.py` makes are provided (move, left click, Ctrl+V, Esc); the events written are unit-tested. The capability probe reports missing access to `/dev/uinput`. New `app/display_server.py` holds the one Wayland check used by focus, clipboard and input. Verified here: both devices are created on the owner's machine (access granted by the seat); not yet verified in the game | `app/uinput_input.py`, `app/display_server.py`, `app/auto.py`, `app/desktop.py`, `app/clipboard.py`, `requirements.txt`, `tests/test_uinput_input.py`, `tests/test_desktop.py` |

| Fifth run (virtual devices): **21 of 37 prices read**, the cursor moved smoothly. Failures, from the captures: (a) the search box kept the previous search and the paste was appended (the previous name and the new one ran together in the box; the game answered that no item matched the search), which explains the runs of consecutive misses; (b) Bounihime, an item of a set, has an extra line (the set's name) that pushes the rows 0.56 row heights down, so the title cell read the level line ("Lvl. 1 · Sword") and the item was rejected as another one; (c) the first item's click did not reach the search box (devices just created) | (a) Ctrl+A before Ctrl+V, so the paste replaces the old search (not yet verified in the game). (b) The title is read at both places (`title_cells`); the exact-match rule still decides, so a second place cannot accept another item; verified: 26/26 titles of this run's opened windows match, Bounihime included (reads from -0.45 to -0.7). (c) Devices get 2 s instead of 1 s to settle (not yet verified) | `app/auto.py`, `app/market_screen.py`, `app/uinput_input.py`, `tests/test_market_screen.py`, `tests/test_uinput_input.py` |

| Sixth run: **34 of 37 prices read**; Ctrl+A works (no appended search), the first item's click landed, Bounihime read. The 3 misses (Weapon Curse, Enchanted Ore, Pointed Stone Fragment): the game itself answers that no item matches the search, with the exact name in the box; to be checked by the owner (name in the game, or the market's level filter 1–60). Two of them were reported as "the item's price window did not open": the list still showed the previous search's results when checked, and that stale result was clicked (the title check would reject it anyway) | When the panel does not open and the list is now empty, the reason is "the search found no item" (checked on both captures). Chestnut Wood = 4 is correct: lots 10 → 44 and 1000 → 4.998 back each other up (D-5) | `app/auto.py` |

**Verification:** 461 passed on 3.15.2; all checks clean. Dry run on the screenshots: same prices; Ctrl+A now precedes every paste.

### First in-game tests on Windows 11 (owner, 2026-12-07) — done

2560×1440, Dofus 3.7.14.18, Python 3.15.2, Tesseract with `por`.

| Finding | Fix | Files |
|---|---|---|
| "the Dofus window did not get the focus within 30 s": the window title is "Character - Class - version - Release", without "Dofus" | The focused window carries its process name on Windows; `Dofus.exe` identifies the game | `app/automation.py`, `app/desktop.py` |
| 30 of 37 prices read. Items on sale skipped without being opened: one capture 0.75–1 s after the paste came before the results | The results are polled for up to 3 s more. 3 of the 7 misses were then read; Weapon Curse, Enchanted Ore and Pointed Stone Fragment are not on sale (confirmed by the owner, which also settles the Fedora sixth run's question) | `app/auto.py` |
| With the terminal in front, an item was reported as "market not found" instead of the run stopping | Focus checkpoint before the first capture of each item | `app/auto.py` |
| Level 11–15 run: 28 of 31 read. "Vor'Om Axe" rejected: its title read as "Vor'0Om" | The title is read again at a larger scale; the match stays exact | `app/auto.py` |
| Same run: "Aclou Mallet" has no offers; reported as "the price window did not open", window left open | The "not for sale" notice is recognised, reported and the window closed. Confirmed in the game | `app/auto.py`, `app/market_reading.py` |
| That detection took about 4.4 s after the click | The notice is looked for during the wait (two reads in a row): 1.49 s measured on the saved capture; confirmed in the game by the owner on Fedora/KDE and Windows 11 (2026-12-08). A window that never opens now takes about 2 s longer to report | `app/auto.py` |
| Clicks sometimes landed just right of the search box: the spread passed the box's edge and covered its clear (x) button (the test's limits were wrong too) | Aim moved left and spread narrowed (Windows: 842 to 988 px; the box's text area is 835 to 995). **Not confirmed in the game**; the Fedora limits are scaled from Windows | `app/market_screen.py`, tests |
| `cv2.imwrite` / `imread` fail silently on Windows paths with accents | Images are encoded and written (read and decoded) through Python's file I/O | `app/auto.py`, tests |

**Tests for `app/auto.py`** (`tests/test_auto.py`): the whole flow with the screen, mouse, keyboard and clock faked. The module now counts towards coverage and mutation testing (this supersedes the earlier omit list). Debug captures in `screenshots/replay/` (git-ignored) are replayed with Tesseract; CI skips them.

**Verification:** 476 passed, 16 skipped on Windows, including 30 replays; coverage 97.7 %; CI (ruff, mypy, deptry, tests on Ubuntu and Windows) passed.

### Silent-bug review and removal of the cities (owner, 2026-12-07) — done (pull request #6)

| Change | Files |
|---|---|
| Option 5 stored a differently typed name (`[ferro]`) as a new entry, so recipes kept the old price. Typed names now take the catalogue's spelling; unknown or ambiguous ones are skipped with a message | `main.py` |
| The e-mail notification counted prices reused from the cache; it now counts only the prices read | `main.py` |
| D-14: the city menu, `cities` / `default_city` and the city in prompts are removed. Old files with those keys still load. Menu: 6 changes the server, 7 quits | `main.py`, `app/config.py`, `config/config.yaml`, `README.md` |

Reviewed and not changed: the API refresh replacing typed recipes (D-9) and unnamed ingredients (D-15).

**Verification:** 477 passed, 16 skipped on Windows, coverage 98.1 %; CI passed. Not run in the game.

### Do the tests check the business rules? Mutation testing (owner question, 2026-12-07) — done

Coverage shows which lines ran, not whether a test fails when a rule breaks. So mutmut planted 3,537 small bugs in `app/` and `main.py`, one at a time (`<` made `<=`, `continue` made `break`, a value replaced...), and ran the whole suite against each, on a copy of the project. Not mutated: the window and the desktop adapters (they need Qt or a desktop), as in the coverage omit list. The tests against the owner's screenshots are git-ignored, so they ran neither here nor in CI.

| Area | Planted bugs | Caught before | Caught now |
|---|---|---|---|
| Business rules (pricing, reading prices, ranking, price updates, automation safety) | 872 | 95 % | 97 % |
| Data files and settings | 610 | 80 % | 83 % |
| Terminal menus and prompts | 848 | 65 % | 72 % |
| Screen reading and game control | 825 | 78 % | 78 % |
| Website (recipes) | 217 | 66 % | 68 % |

The business rules were already well pinned: of the 43 bugs missed there, about 7 mattered. What is still missed changes no behaviour, or only wording: prompt texts, file encodings (UTF-8 is Python 3.15's default), placeholder values after an error is already recorded, CSV line-ending options, the HTTP retry settings. Every gap below now has a test; none of them found a bug in the code, so no program code changed.

| Gap (a bug that would have passed) | Test |
|---|---|
| Picking server 2 (every test had one server): prices would go to the other server's files | `test_flows.py`: prices saved for the chosen server; "Quit" and a number past it |
| A Windows file locked through every retry reported as saved | `test_io_utils.py`: an error, the old content intact, no temporary file left |
| An item left out of the recipe download (no recipe, unknown type, unknown ingredient) ending the whole list | `test_game_api.py` |
| D-11: a lot at exactly 10 per unit taken for a single-digit price | `test_market_reading.py` |
| The XP window's ends (levels 16 and 40 for a level-40 crafter) | `test_ranking.py` |
| A typed price of 1 kama; level ranges `1-1` and `200-200`; levels 0 and 201 | `test_ui.py` |
| A session that cannot start overwriting the user's clipboard | `test_automation.py` |
| The "more than 20 readings" e-mail at exactly 20; the e-mail's subject and text | `test_flows.py` |
| The confirmation when the focus cannot be checked (Wayland outside KDE): declining sends nothing | `test_flows.py` |
| Each menu's range and its "Voltar"; the main menu's 1 to 7; the user level 1 to 200 | `test_flows.py` |
| The catalogue's exact spelling winning over a look-alike; names kept as typed without a catalogue | `test_flows.py` |
| The current price in the "type the price" question; the `[1/2]` counters of names kept without reading; each progress line's wording | `test_refresh.py` |
| A zero profit shown green; the blank line between items; a listing with nothing ranked | `test_render.py` |
| Data files: a text ROI, a numeric timestamp (crashed instead of the message); the JSON layout; a new file's permissions | `test_io_utils.py` |
| Settings: no professions, a blank or non-text blacklist name (crashed instead of the message), a one-hour threshold | `test_config.py` |

**Question answered by the owner (D-25):** an ingredient the website lists without a quantity is stored with quantity 0, so it adds nothing to the craft cost. The owner has never seen such an item: keep 0. Now pinned by a test.

**To repeat:** `mutmut run` (configured in `pyproject.toml`, about 9 minutes; too slow for CI). `main.py` is not in its `source_paths` yet; this audit added it on the copy.

**Verification:** 617 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean. Each targeted planted bug rerun and caught.

### Option 4 asks for unread prices at the end (owner request, 2026-12-08) — done

The owner starts the automation and leaves the computer; option 4 stopped at the first price it could not read and waited for it to be typed. D-8 is amended: option 4 now works exactly like options 1 and 5. It collects its failed readings, and once a market has been read it asks whether to type them ("The prices of some equipment were not found. Do you want to update them by hand? [Y/N]"). The stored price is still kept until a valid price is typed, and an empty answer still keeps it.

| Change | Files |
|---|---|
| The refresh service has one way to handle an OCR failure: it is reported and collected. `OnReadFailure` and `PriceRequest.after_failed_read` are gone, and with them the terminal's at-once question ("The price of [X] could not be read. Type it by hand…") | `app/refresh.py`, `app/refresh_cli.py` |
| Option 4 asks after each market, with option 1's question | `main.py` |
| `Session.user_turn` (the pause that let the user type mid-session) had no other use and is removed | `app/automation.py` |
| Tests: option 4 collects failures without asking; the question comes only after every item of the market (checked at the moment it is asked), and after each market as in option 1; declining it keeps the stored price. They fail against the previous code | `tests/test_refresh.py`, `tests/test_flows.py`, `tests/test_automation.py` |

**Verification:** 646 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

### Missing ingredients listed by name alone (owner request, 2026-12-08) — done

An incomplete item listed each ingredient without a price as "price of X": "missing: price of Oats, price of Dose of Tasty Juice, price of Wild Mint". The owner asked for the names alone, in the terminal and in the window: "missing: Oats, Dose of Tasty Juice, Wild Mint". "sell price" and "recipe" are unchanged. One function (`missing_inputs` in `app/render.py`) builds the list for both, and the window's "Faltando" column shows it. A test pins the new list.

**Verification:** 647 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

### The cursor no longer jumps on KDE Wayland (owner report, 2026-12-08) — done

**Seen by the owner:** on Linux the cursor jumped to the middle of the screen when the automation started, and at other times. **Cause:** a virtual mouse cannot tell where the cursor is. Its first move started from X's position, and X knows the cursor only while it is over an XWayland window, so it kept a stale spot (measured: (1233, 512) on a 2560 × 1440 screen, with the cursor over the terminal). Later moves started from the last position the program wrote, also wrong once the user had moved the mouse. Each move went there first, then glided to its target. **The same cache made the mouse-corner stop blind on Wayland:** it read the program's own last position. The owner's corner test passed most likely through KDE's top-left hot corner, which opens the Overview and takes the focus from the game.

**Fix:** the KWin script that reports the focus also reports the cursor and the size of KWin's screen, at start and at every move (measured: about 180 reports a second while the mouse moves, none at rest). KWin counts in logical units (2048 × 1152 for the owner's 2560 × 1440 at 125 %), so positions are converted to pixels from the two sizes, for any scale. Each move now starts where the cursor really is, and the corner check reads KWin's cursor. Without KWin (other Wayland desktops) the cursor is unknown: the corner check is off there and the README says so; moves start from the last position written, as before.

| Change | Files |
|---|---|
| The script reports `pointer(x, y, screen width, screen height)` on `workspace.cursorPosChanged`; the tracker keeps the latest, converts it to pixels, forgets it when the reports stop, and `cursor()` gives the running tracker's | `app/kwin_focus.py` |
| The virtual mouse asks where the cursor is before each move; the corner check under Wayland asks KWin | `app/uinput_input.py`, `app/auto.py`, `app/desktop.py` |
| Tests: conversion at 125 % and 100 %, the far edge, odd reports ignored, the cursor forgotten when the reports stop or the tracker stops, a move starting at the reported cursor, the corner check under Wayland with and without KWin | `tests/test_kwin_focus.py`, `tests/test_uinput_input.py`, `tests/test_desktop.py` |

**Not handled:** several monitors with different scales (KWin reports one size for the whole desktop). **To check in the game (owner, Fedora/KDE):** no jump at the start or after moving the mouse during a pause; the corner stop with KDE's hot corner turned off.

**Verification:** 661 passed, 1 skipped (with main merged in); ruff, mypy (Linux and Windows) and deptry clean.

### The title of an item never sold is found (owner report, 2026-12-08) — done

**Seen by the owner:** "Gorro do Gluende" was refused as `item aberto: "Gorro do Eluende"`, although the right item was open. **Cause:** the title is read at fixed heights above the first price row (a plain item, and a set item one line higher). "Average price" has a chart button, taller than the text, except for an item never sold ("Average price: 0"). Without the button the lines above the rows are shorter, so the rows came up 9 px while the title stayed put. One title box then held the title cut off at the bottom, the other the title plus half of the next line, which the reader turned into "Eluende".

**Measured** on the 41 saved debug captures with price rows: the title of a plain item reads from −4.75 to −4.35 row heights above the first row, of a set item from −5.30 to −4.90, and of the set item without the button from −5.05 to −4.70: 0.23 lower. **Fix:** two more places are tried, after the usual two: a plain item and a set item, each without the button. The exact-match rule still decides, so an extra try cannot accept another item; it only costs time when the earlier ones fail. All 41 captures match their name again, the Gorro included (0.32 s).

| Change | Files |
|---|---|
| `NO_CHART_SHIFT = 0.23`; `title_cell(..., chart_button=False)`; `title_cells` gives the four places, most common first | `app/market_screen.py` |
| The Gorro's positions pinned | `tests/test_market_screen.py` |

**Confirmed in the game (owner, 2026-12-08):** a plain item never sold, Adagas Pontiagudas, was found and priced (79.900). Only the new place for a plain item without the button read its title; the usual one read "Adanae Dantianndae", so before this fix it would have been refused like the Gorro. Its computed place is now measured.

**Verification:** 662 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

### The time of the last API update only in `state.yaml` (owner report, 2026-12-08) — done

The tracked `config/config.yaml` still had `last_scraped: '2026-03-29T13:06:46'`, left from before Phase 6 moved the time to `state.yaml`. The program never wrote it there since, and read it only when `state.yaml` had no time: a stale duplicate, misleading in the file that will ship. **Decided with the owner:** the line is removed, and so is reading it (that fallback only moved existing setups over in Phase 6; the owner's has moved). A value an old version left in `config.yaml` is ignored. The owner's setup reads the same time as before (from `state.yaml`); a player without `state.yaml` gets the recipes from the API on the first run, as the March date already made happen.

| Change | Files |
|---|---|
| The line removed | `config/config.yaml` |
| `last_api_update` read from `state.yaml` only | `app/config.py` |
| Tests: a time left in `config.yaml` is ignored; the unquoted and invalid timestamps now in `state.yaml` | `tests/test_config.py` |

**Verification:** 730 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

### Lots nobody sells, "No offer" (owner report, 2026-12-08) — done; confirmed in the game

**After a game update**, the item window lists every lot size, and a lot nobody sells has its own row with a **"No offer"** notice where the price and the BUY button were (owner's capture: Worm-Ridden Wood, the lot of 1,000). Before, such a lot had no row.

**Run on the owner's capture:** the rows are found and the price is right (1.333, from 133.333 for 100); the unsold row's price cell OCR was empty. But the text starts at 0.65 of the row and the price cell runs to 0.68, so its first letters are inside the cell, read with a digits-only whitelist. A letter misread as "1" would give a lot of 1.000 for 1 kama: a lone single-digit unit price, so the whole reading would be **suspicious** (D-11) and the price lost, at random depending on the screen size.

**Fix:** a lot row without the BUY button is not read (`has_offer`): where the button sits, the unsold row shows the plain row background (0.69 of that place on the capture; 0.00 on the rows with offers; threshold 0.4). When no row has an offer, the reading says "no offer in any lot", instead of "unreadable prices". Equipment lists one row per offer, so it is unchanged. The unsold row still counts for placing the title, which is measured from the first row.

| Change | Files |
|---|---|
| `BUY_BUTTON`, `has_offer` | `app/market_screen.py` |
| Only rows with an offer are read; none: `NO_OFFERS` | `app/auto.py` |
| The README: how prices are found, and the troubleshooting row | `README.md` |
| Tests: an unsold row has no offer, a button under its own text still counts; the capture's case (the fourth row never read: on the old code the reading was suspicious); no offer in any lot; the synthetic screens now draw the button | `tests/test_market_screen.py`, `tests/test_auto.py` |

**Verification:** 730 passed, 1 skipped; `app/auto.py` and `app/market_screen.py` 100 % covered; `has_offer` on the owner's capture: rows 1–3 offered, row 4 not. ruff, mypy (Linux and Windows) and deptry clean. **Confirmed in the game by the owner (2026-12-08).** Checked on the run's debug captures: Multigely, Blugely, Rougely and Vergely read from their three lots on offer, the lot of 1,000 ("No offer") left out; Oak Log, Oak Sap, Bright Hop and Magic Briochette from their only lot on offer, the three others "No offer", as the captures show. Over all 51 captures of the day (before and after the fix): the 20 rows without a button never had a price in their price cell, and the 298 rows with one always had a readable price. Not seen yet: an item with no offer in any lot.

### Menu options renamed (owner request, 2026-12-08) — done

Options 1 and 4 looked alike ("Calculate profits", "Update item prices"), and option 2 ranks the items rather than listing prices. New names, in `main.py` and the README's table: 1. **Update prices and work out profits** (items and their ingredients, recent prices kept), 2. **See the item ranking**, 3. See resource prices, 4. **Reread item sell prices** and 5. **Reread resource buy prices** (the prices named, read again even when recent), 6. Choose server, 7. Quit. Only the labels changed: the numbers and what each option does are the same. The main menu test now pins the seven labels (`tests/test_flows.py`).

**Verification:** 662 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

### Next

- ~~In the game: the faster not-for-sale detection; the mouse-corner abort~~ both confirmed by the owner on Fedora/KDE and Windows 11 (2026-12-08). F8 works on both systems (confirmed by the owner).
- ~~mypy for both platforms~~ done: CI and pre-commit run `mypy --platform linux` and `--platform win32`, clean from either system (before, a Windows-only error passed locally in pull request #2).
- Not tested: Linux X11, resolutions other than 2560×1440, names that wrap onto two lines.

---

## 7. Desktop window for players (D-16) — in progress (Phases 9 to 11)

The goal (a desktop window, for players) is the owner's decision. The window behaves exactly like the terminal (D-23) and reads prices from the game too, as an opt-in (D-22, D-24). Phases 9 to 11 are done or waiting on a test (progress below); the order and the details of the later phases are a proposal to review.

### Toolkit

**PySide6 (Qt), packaged with PyInstaller**, so a player downloads a program and does not install Python.

- PySide6 6.12.1 (`pyside6-essentials`, pinned in `constraints.txt`) and PyInstaller 6.22.3. The window's tests run in CI on Linux and Windows (Qt's offscreen mode). The packaging proof was built and run on Fedora; **the Windows build is still to test** (Phase 9).
- PySide6's LGPL licence is compatible with the project's GPL-3.
- Rejected: **Textual** (still a terminal, which does not suit players); **a local web page** (adds a server and web code for no clear gain to players); **Typer/Click** (the app is not driven by commands).

### What the window does

- **Filters:** profession, level range, sort (the seven of option 2). The XP sorts ask for the profession level instead of a range, as today.
- **Ranking table** that updates when a filter changes. Best item **first** (the terminal puts it last, next to the prompt). Incomplete items and items of unknown level stay clearly separated (D-7, D-9).
- **The same behaviour as the terminal (D-23):** same results, rules and files; the differences are listed below and approved by the owner.
- **"Update prices"** for the same profession and level range, with progress and a stop button. **It reads prices from the game as the terminal does (D-24)** when the player has turned automation on, and asks for each price by hand otherwise (D-22). F8, the mouse corner and loss of focus still abort (Q-09). As in option 1, it covers every **recipe** in the range, including items with no stored price that the ranking does not list yet.
- **Later (owner, 2026-12-07):** a light/dark mode switch. Not in a phase yet.
- Then the rest of the menu: resource prices, updating chosen items and resources, manual price and recipe entry, server choice, notifications.

Unchanged: the business rules (unknown ≠ 0, cheapest unit lot, 2 % tax), the data files and their location, English code (Q-11). The interface stays in Portuguese until Phase 15 (D-20).

### Phases

Each one ends with a working program.

| Phase | Work | Done when |
|---|---|---|
| 9 | **Packaging proof:** a minimal PySide6 window that reads a saved image with Tesseract, built with PyInstaller | It runs on a Windows machine **without Python**. Linux is checked separately |
| 10 | **Separate the logic from the terminal:** the steps of each option move out of `print`/`input`. The menu keeps working | Existing tests pass; the moved logic is tested without faking `input` |
| 11 | **Ranking window**, and typing prices as in the terminal (D-23) | Same results as option 2 for the same data and filters, every value shown compared; prices typed as in the terminal |
| 12 | **Price updates in the window, with automation (D-24)** — **done** (below). First: (a) the in-game check of the shared reading routine (pull request #12: one equipment, one resource, one consumable), so a problem there is not first seen in the window (**done**, owner, 2026-12-07); (b) options 1, 4 and 5's steps move out of `main.py` into shared code that the terminal and the window both call, as `refresh_prices` did in Phase 10 (the confirmation with the item count, reusing recent prices, market by market, the offer to type what could not be read, the e-mail after more than 20 readings, items then resources) (**done**, below); (c) the automation setting (D-22), in both (**done in the terminal**, below; the window's switch comes with its update step). (d) Typed prices asked a list at a time, for the window's form (**done**, below). (e) The window's update: option 1 on what the window shows, in a background thread, with a form per list, progress, Stop and the switch (**done, confirmed in the game by the owner**, below). Then the window: OCR in a background thread, progress, stop. While an update runs, prices are not typed elsewhere in the window, or every save goes through one thread (`PriceBook` is not thread-safe) | The flow tests run through the shared code; tests for stop and for prices saved on abort; confirmed in the game on Windows and on Fedora, with automation on and off |
| 13 | **The rest of the menu, in the window** (the terminal stays, D-27). Includes the resource prices (option 3), rereading chosen items and resources (options 4 and 5), choosing items by name, also items not yet listed (in the window: every item with a recipe listed, then searched and selected; no recipe typed, owner 2026-12-08), the recipe update from the API at start (REL-01), and the data-file error message with how to restore a backup. The flow tests (`tests/test_flows.py`) keep driving `main.py`; the window's own tests check the same behaviour through the shared code | Every option behaves as in the terminal (D-23); both interfaces pass their tests |
| 14 | **Items stored by `ankama_id`** instead of by name (BL-05; lifts the deferral recorded in §2 once Phases 9–13 are stable). Needed so a player can change the game language without losing prices and recipes | Existing data is **copied** to the new form only after a backup and the owner's confirmation (R-6); nothing is deleted; old files still load |
| 15 | **Languages (D-20):** English, French and Spanish, besides Portuguese. Includes the number format, shown and typed (`1.500` today; `1,500` in English, `1 500` in French), the texts not marked yet (audit below), and the terminal's texts (D-27) | Each language listed below works, the game part confirmed in the game |
| 16 | **First release:** package the real program (Phase 9 packaged only a proof), **the window and the terminal** (D-27), with the translations (`app/locale/`'s `.mo` files, and Qt's `qtbase_*.qm` for its buttons); a per-user folder for data and settings, with existing data **copied** only after a backup and confirmation (R-6); licence notices (Qt's LGPL, Tesseract); D-17 to D-21 answered; manual entry the default (D-22); errors in the window shown to the player, since a packaged window has no console | A player installs it on Windows and on Linux without Python, and their prices survive an update of the program |

### Languages (D-20)

Two separate parts:

- **The interface.** Every text of the window, the terminal and the shared code is marked for translation with gettext (D-46, Phase 15 e); the terminal stays and is translated too (D-27).
- **The game's language.** Today the program assumes the game is in Portuguese:
  - recipes and names come from the API in Portuguese (`/pt/` in `app/game_api.py`);
  - Tesseract reads item titles with Portuguese data (`TITLE_LANGUAGE` in `app/auto.py`);
  - the "not on sale" notice is recognised by its Portuguese text (`app/auto.py`, `app/market_reading.py`);
  - prices and recipes are stored by item name, so a name in another language finds nothing (fixed by Phase 14).

  For each language: the API language code, the Tesseract data (`eng`, `fra`, `spa`) and the notice's text, each **checked in the game**. The screen positions may also change where a translation is longer (a title wrapping onto two lines is already untested).

The interface and the game language are two settings (D-42): a player may read the program in one language and play in another. The game's language comes first (D-43); the design and steps are under Phase 15 below.

### Code structure (owner, 2026-12-07)

The code follows "functional core, imperative shell": pricing, ranking and lot parsing are pure functions over frozen dataclasses; objects hold state or wrap the system (`PriceBook`, `automation.Session`, `DesktopBackend`, the uinput devices). **No general rewrite to classes:** the pure core is what makes it easy to test. Targeted changes, each in the phase that needs it:

| Phase | Change | Why |
|---|---|---|
| 10 | One object for **a profession on a server**: its items, recipes and resource prices, loaded once | Options 1, 2 and 4 each load the same three files and pass them around in loose variables; the window needs one place that holds what it shows |
| 10 | **Progress events (Observer)** from `refresh_prices` (`app/refresh.py`): each step is reported as an event ("item 12/37 read: 1.500", "not found", "suspicious") instead of being printed; the manual-entry prompt becomes a request the caller answers | Today the function decides what happens to each price and prints about it in about a dozen places. With events, the terminal prints them and the window shows a progress bar, from the same logic. Qt signals carry them from the OCR thread to the window. The largest of these simplifications |
| 10 | **One reading routine** in `app/auto.py`: `fetch_equipment_price` and `_fetch_lots_price` share open the item → read the title → read the prices → save debug images → Esc; only "read the prices" differs, so it is passed in as a function | A fix such as the "not on sale" one is made once. Only tested offline: check in the game afterwards (equipment, resources, consumables) |
| 10 | A **typed protocol for the mouse and keyboard** used by `app/auto.py`, met by pynput's controllers and by `Mouse`/`Keyboard` in `app/uinput_input.py` | `_Gui.mouse` and `_Gui.keyboard` are typed `Any`, so mypy cannot check that the Wayland devices offer the same calls as pynput. Independent of the window: can be done at any time |
| 11 | A small record per **sort**: label, key function, direction (replacing the numbers 1–7 in `app/ranking.py` and the labels written in the menu prompt) | The window fills a list from it, and the labels can be translated. A dataclass, not a class hierarchy |
| 15 | A **price reader object** created for one game language and screen | Today the OCR language is a module constant in `app/auto.py`, cached in module variables; several languages need it per reader |

The window itself is classes (Qt's widgets and table models), over the same pure functions.

**Packages (D-29, 2026-12-08):** the modules are now in `app/models`, `app/views`, `app/controllers` and `app/services`. A model imports no view, controller nor service; a service only models; a controller no view (`tests/test_layers.py` checks every import, also those inside functions). The move left five imports the wrong way; they were fixed by moving each definition to the layer that owns it, with no change of behaviour: the professions' item types to `app/models/professions.py` (the API client and the configuration both read them), the fixed sender (D-12) to `app/models/config.py` (the mailer reads it there), `normalize_name` to `app/models/names.py` (the search, the name order and the market title check use it), and the wording of an update's steps in the window's log to `app/views/update_log.py`: the controller `window_update` now posts each `refresh.Event` to the view, as the terminal's `refresh_cli` gets them. Next, one change at a time: the parts of `app/views/window.py` and `main.py` that are flow, not display, move to controllers.

#### The saved records' types (`app/dofus_types.py`, owner, 2026-12-08) — done (this pull request)

The TypedDicts of the saved items, recipes and resources stopped short of the code that uses them: the loaders' field rules (`app/io_utils.py`) repeated their fields, and `PriceBook` kept its records as `dict[str, Any]`, so mypy checked nothing there.

| Change | Files |
|---|---|
| `PriceEntry`: the fields items and resources share (`time_updated`, `suspicious_reading`), the base of `ItemEntry` and `ResourceEntry` | `app/dofus_types.py` |
| The loaders' rules typed (`Rules`); a missing required field taken from the TypedDict (`RecipeEntry.__required_keys__`), not written out | `app/io_utils.py` |
| A test that each loader's rules name exactly the fields of its TypedDict: a field added to one and not the other is caught | `tests/test_io_utils.py` |
| **`PriceBook` generic** over `ItemEntry` and `ResourceEntry` (`PriceBook.items()` gives `PriceBook[ItemEntry]`). A TypedDict takes no key held in a variable, so each kind passes the one function that writes its price field; everything else is checked. `AnyPriceBook` for the code that takes either (the price steps, the window's price dialog); `Profession` and `update_resources` name their kind | `app/price_book.py`, `app/profession.py`, `app/refresh.py`, `app/updates.py`, `app/window.py`, tests |

No behaviour changes: the loaders check the same fields with the same messages. Three planted mistakes, each passing mypy before, are now refused by it: a misspelled field, a resources book given the item price writer, a time stored as a `datetime` instead of text.

**Not done, decided (owner, 2026-12-08): the API's payload stays untyped.** The download checks only that each item has a name, and reads every other field defensively: an item with a missing or odd field is skipped, not fatal. Typing the payload would either state types nobody checks or need a stricter check under which one odd item fails the whole recipe download and the program starts offline. The owner rejected the latter, so the payload stays `dict[str, Any]`, checked where it is read.

#### The library types: typeshed's packages, and the rest checked (owner, 2026-12-08) — done (this pull request)

`typings/` held hand-written types for six libraries that ship none. Nothing compared them with the libraries, and mypy's `stubtest` found them drifted: unused functions with wrong parameters (`pyautogui.click`, pynput's `Controller.type`), pynput's `Key` and `Button` declared as plain classes (they are enums), `image_to_string`'s defaults wrong, and `pyautogui.size()` returning `Any`, so the screen size reached the code unchecked. None was a bug, since the wrong parts were the unused ones; nothing kept the next update from making one.

**Decided (owner, 2026-12-08): typeshed's packages where they exist.** typeshed (the stubs mypy and the other checkers share) publishes types for pyautogui, pynput, pyperclip and python-xlib, kept up to date and checked against each library with the same `stubtest`. Only what has none is written here.

| Change | Files |
|---|---|
| `types-pyautogui`, `types-pynput`, `types-pyperclip`, `types-python-xlib` added as dev dependencies (pinned; `types-pyscreeze` comes with `types-pyautogui`); our stubs for the first three deleted. mypy passes with no other change | `dev-requirements.txt`, `constraints.txt`, `typings/` |
| `pytest_mock.pyi` deleted: pytest-mock ships its own types, which the stub hid (every `mocker.patch` was `Any`) | `typings/` |
| `pytesseract.pyi` (no typeshed package) holds only what the application calls, as the library has it; `get_tesseract_version()` gives a `Version` | `typings/` |
| **`scripts/check_stubs.py`** runs `stubtest` on what `typings/` holds; CI runs it | `scripts/check_stubs.py`, `.github/workflows/ci.yml` |

Planted mistakes (a renamed parameter, a wrong default, a misspelt function, an enum declared as a class, a parameter added) were each refused. Under the project's mypy settings `stubtest` passed all of them, so the script gives it settings of its own. **Next (its own pull request):** `app/services/desktop.py` loads Xlib, jeepney and pygetwindow with `import_module`, so about ten calls there are unchecked, in a module only a real desktop runs. Xlib now has types; jeepney and pygetwindow need stubs here.

#### The desktop adapter typed (`app/services/desktop.py`, owner, 2026-12-08) — done (this pull request)

`desktop.py` asks the system which window has the focus: pygetwindow on Windows, Xlib on X11, jeepney (D-Bus, to KWin) on Wayland. It loaded the three with `import_module`, so every call on them was `Any`; the module runs only on a real desktop and is left out of coverage, so a typo there showed only in use.

| Change | Files |
|---|---|
| Plain imports inside the same functions (as lazy as before, and failing the same way: the import of pygetwindow stays inside its `try`) | `app/services/desktop.py` |
| Xlib through typeshed's `types-python-xlib`; the root window declared as Xlib's `Window`, since the screen's fields are untyped there | `app/services/desktop.py` |
| Stubs for pygetwindow and jeepney (neither has a typeshed package), only what the module calls; enums in full | `typings/pygetwindow/`, `typings/jeepney/` |
| `scripts/check_stubs.py` checks each library where it can be imported (pygetwindow on Windows, jeepney on Linux), and compares each enum, member by member, since stubtest does not; CI runs it on both systems | `scripts/check_stubs.py`, `.github/workflows/ci.yml` |
| deptry sees the three imports now, so its exceptions for them are gone | `pyproject.toml` |
| The jeepney bus tests fake the connection at `jeepney.io.blocking.open_dbus_connection` | `tests/test_desktop.py` |

Nine planted mistakes in `desktop.py` (four on Xlib calls, one on pygetwindow, four on jeepney: among them an atom's name given for its number, a timeout given as text, a misspelt header field, a name that may be None) are each refused by mypy on both systems; before, all passed. Writing the jeepney stub showed why enums are declared in full: with one member, mypy took the check for D-Bus signals as unreachable. **Not caught, by the library's design:** a misspelt method of Xlib's `Display`, which takes any name (Xlib adds methods at run time), and an attribute a stub invents on an object (stubtest cannot see attributes set in `__init__`).

#### CI installs as local development does (owner, 2026-12-08) — done (this pull request)

An audit of CI's packages against the pins (`constraints.txt`) and the local environment found one difference. CI installed with pip, which has no `--override`, and pip skips the `python3-xlib` pin, whose marker is never true. So every Linux job got `python3-Xlib 0.15`, the old fork `overrides.txt` keeps out because it overwrites part of `python-xlib`'s `Xlib` package (line 562 above), at a version nothing pinned. Nothing failed, since no test imports the real Xlib, but Linux CI was not the environment the program is developed and shipped with. Windows CI and the local environment matched the pins exactly.

| Change | Files |
|---|---|
| CI installs with uv (`astral-sh/setup-uv`, pinned to a release and to the local uv version), with the pins and `--override overrides.txt`, as the README's command; uv's cache is keyed on `constraints.txt` | `.github/workflows/ci.yml` |
| Each job installs only what it runs: ruff only ruff (1 package, was 78); mypy the application's and the tests' packages with the type packages (55); deptry the application's (42); the tests theirs and mypy for the stub check (51). mutmut and pre-commit are local tools, in no job | `.github/workflows/ci.yml` |

Checked before the change, in a fresh environment per job: each job's command passes with its own set and none has `python3-xlib`; the reduced deptry still reports a planted undeclared import and a planted unused requirement.

#### The window and the terminal menu split into modules (owner, 2026-12-08) — done (this pull request)

`app/views/window.py` (1,174 lines) held the window, its two price dialogs and the drawing of both tables, and its constructor built, placed and connected every widget in 235 lines. `main.py` (507 lines) held the start-up, the menu, the five options and the terminal's side of the update steps. Each now holds one of those, under the layer rule (D-29). No behaviour changes.

| Change | Files |
|---|---|
| The price dialogs (`PriceDialog`, `PriceListDialog`), moved unchanged | `app/views/price_dialogs.py` |
| `RankingTable`, a `QTreeWidget`: the groups, the rows and their colours, the search, the selection kept while it is filled again | `app/views/ranking_table.py` |
| `ResourceTable`, a `QTreeWidget`: the order chosen by the headers, the search, the selection | `app/views/resource_table.py` |
| The window's colours, shared by the table and the dialogs | `app/views/colors.py` |
| `RankingWindow` keeps the choices at the top, the price updates and their questions; its constructor is four steps (widgets, layout, signals, then loading). 744 lines | `app/views/window.py` |
| The five menu options, with `prompt_recipe` and `catalogue_spelling`, moved unchanged | `app/views/terminal_options.py` |
| The terminal's side of the update steps (`update_io`, the readers, the desktop, e-mail), the counterpart of `controllers/window_update.py`, moved unchanged | `app/views/terminal_update.py` |
| `main.py` keeps the start-up and the menu loop. 168 lines | `main.py` |
| The tests use the tables' own methods (`window.table.shown()`, `window.resources.selected()`…) and replace the terminal's seams in their new modules | `tests/` |

Checked: every line of the old `main.py` is in one of its three modules. The tables' methods keep the window's statements; what they read from the window before (the search text, whether the order is turned around, the resources' price book) is now passed to them, and the window still enables its buttons after a search. The same 17 lines are left uncovered as before (99.47 %); 825 tests pass (the six more are the layer test's checks of the new modules).

#### A guide for contributors (owner, 2026-12-08) — done (this pull request)

Before the repository is opened, a contributor needs to know how to set up, what a change must pass and which rules the code keeps. The documents for contributors are in English, as the code is (Q-11).

| Change | Files |
|---|---|
| **`CONTRIBUTING.md`**: setting up with uv, running without game data (a fresh checkout, the API at start, typed prices, a separate `DOFUS_PROFITS_DATA`), the checks CI runs, the rules (layers, the window and the terminal alike, comments, docstrings, LF, prices, automation safety), the tests' guard on real data, and what never to commit | `CONTRIBUTING.md` |
| Issue forms for a bug (interface, reading on or off, system, a cropped capture) and a suggestion; links to the architecture and the guide | `.github/ISSUE_TEMPLATE/` |
| A pull request template: what and why, how it was checked, and a checklist of the rules above | `.github/pull_request_template.md` |
| The README links the guide | `README.md` |

#### A security policy (owner, 2026-12-09) — done (this pull request)

`SECURITY.md` says which versions are supported (the latest `main`), how to report a vulnerability privately (GitHub's private vulnerability reporting), what to include and leave out, and what counts as a vulnerability for this program: input sent outside the game, the SMTP password or personal data leaking, files or API answers that do more than give data, and connections falling back to unencrypted. Code already running as the user, the game's terms and the dependencies' own flaws are out of scope. Each claim was checked against the code (the safe YAML loader, HTTPS with timeouts, STARTTLS required, captures only with `DOFUS_PROFITS_OCR_DEBUG`). The README, `CONTRIBUTING.md` and the issue forms link it.

**To do when the repository is made public:** turn on private vulnerability reporting (Settings → Code security). GitHub offers it only on public repositories, so until then the policy's link leads nowhere.

#### Notifications that tell the player what to do (owner, 2026-12-09) — done (this pull request)

A notification only said that a market's prices "were extracted successfully". The player, away from the computer, could not tell whether the program was waiting for them or had finished, nor what the update had found. Each notification now says:

| Part | Example |
|---|---|
| What was read in the market, with the profession and levels | "Smith resources of levels 1-50: 23 prices read, 4 recent ones kept, 2 not read, 1 suspicious." |
| What the program waits for, if anything | "Waiting for you to type 2 prices." or "Waiting for you to open the resources market in the game." |
| At the end, the most profitable of the chosen items (at most 3), with profit and ROI, and how many could not be valued | "• Axe: 4,650 profit (ROI 1860%)"; "No item makes a profit at the current prices."; "1 item with an incomplete calculation." |

The title says whether the player is needed ("Smith: craftable equipment read, waiting for you") or the update is over ("Smith: update finished"), and a notification that waits for the player is sent with ntfy's high priority, so the phone alerts them. When a notification is sent does not change (more than 20 prices read in one market, price update only). `format_kamas` moved from the terminal's view to `app/models/pricing.py`, so the update steps format kamas as the views do.

#### A notification when the reading stops while the player may be away (owner, 2026-12-09) — done (this pull request)

A player who leaves the program reading found out about a stop only on coming back. Now, when a reading stops in any update (options 1, 4 and 5, and the window), the phone is told which market stopped, why, and how many prices were saved before, with ntfy's high priority, and the stop then goes on as before:

| Stop | Notified | Why |
|---|---|---|
| The game lost the focus during the reading (another window, or the KDE focus tracker lost) | Yes | The player may be away; "Outra janela pode ter ficado na frente do jogo" |
| An error during the reading | Yes, without the error's text | The text may hold paths, which must not leave the computer |
| F8, the mouse corner, the window's Stop or a market not opened, Ctrl+C | No | The player did it, at the computer |
| The game not clicked within 30 s as the reading starts | No | The player has just started or confirmed the update |

Clicking another window oneself is a focus loss like any other: the program cannot tell them apart, so it is notified. `AutomationAborted` now carries its `cause` (`StopCause`), so the stops are told apart by kind rather than by their Portuguese wording; the window's `UpdateStopped` is a `StoppedByPlayer`. A failed notification is logged and never hides why the reading stopped.

### Phase 9 — Packaging proof — **built and passing on Fedora; Windows test postponed** (pull request #10)

| Change | Files |
|---|---|
| A minimal PySide6 window that renders a sample title (`Vor'Om Axe`, with an apostrophe) and price (`1.500`), saves them under an accented folder name, reads them back and runs Tesseract with the application's settings; `--self-test` prints the same checks without a window | `packaging/proof/proof.py` |
| Build script: PyInstaller folder build (`--windowed`) with Tesseract and only the `eng` and `por` models inside it. Windows: the Tesseract folder from `--tesseract`, the `PATH` or the UB Mannheim default; Linux: the `tesseract` on the `PATH`, with the libraries it links to | `packaging/proof/build.py` |
| Its own pinned environment: `pyside6-essentials` (Core, Gui, Widgets; the full `pyside6` adds the web engine), PyInstaller, and the application's `pytesseract` and `pillow` versions. The project's `mypy` and `deptry` skip `packaging/`; the proof passes `mypy --strict` for Linux and Windows against its own environment | `packaging/proof/requirements.txt`, `pyproject.toml` |
| Linux build for distribution inside a **Debian 12 container** (glibc 2.36, Tesseract 5.3; Python 3.15 from uv), with Podman or Docker. The image only builds if the checks pass inside it | `packaging/proof/linux/Dockerfile`, `packaging/proof/linux/build.sh`, `packaging/proof/.dockerignore` |
| Windows and Linux instructions, and what to report | `packaging/proof/README.md` |

**Verified on Fedora (Python 3.15.2, PySide6 6.12.1, PyInstaller 6.22.3, Tesseract 5.5.5):** the build passes every check; the bundled `tesseract` loads its own `libtesseract` and `libleptonica` (seen with `LD_DEBUG`) and the bundled models (`TESSDATA_PREFIX`). The window opens. Size: about 206 MB unpacked. The project's checks are unchanged: 490 passed, 1 skipped.

**Container build (Debian 12), checked in clean containers without Tesseract or Python:**

| System | glibc | Result |
|---|---|---|
| Fedora 45 (this machine) | 2.44 | All checks pass. Prints `Fontconfig warning` lines: the bundled font library (Debian 12's) is older than Fedora's font settings. Harmless here; to look at before a release |
| Debian 12, with `libGL`, `libEGL` and a font package | 2.36 | All checks pass |
| Ubuntu 24.04, with `libGL`, `libEGL` and a font package | 2.39 | All checks pass |
| Ubuntu 22.04 | 2.35 | Does not start: needs glibc 2.36 (expected) |

Size: about 237 MB unpacked.

**Findings:**
- A Linux build needs a `glibc` at least as new as the build system's: built on Fedora 45 it needs 2.44. Built in Debian 12 it needs 2.36, which covers Debian 12, Ubuntu 23.04, Fedora 37 and newer. Qt sets the floor anyway (PySide6 6.12 needs 2.34); Ubuntu 22.04 would need a build on Ubuntu 22.04 with Tesseract 5 from outside its repositories (it ships 4).
- `libGL` and `libEGL` are left out of the build on purpose (they belong to the graphics driver), and the system's fonts are used: every desktop has them, bare containers do not.
- **Later, for Linux players:** an **AppImage** or a **Flatpak** would be more familiar than a zipped folder. They are packaging formats and do not lift the glibc floor.

**Postponed (owner, 2026-12-07):** Phase 10 goes ahead first; it helps any interface, whatever toolkit the Windows test leads to. **Still to do:** build and run it on Windows following `packaging/proof/README.md`, on a machine or Windows Sandbox without Python or Tesseract; report the window's text, whether SmartScreen warned, and the size.

### Phase 10 — Separate the logic from the terminal — **the four planned steps done** (pull requests #11–#13 and #15)

Done in small pull requests, smallest first: the mouse and keyboard protocol, one reading routine, the profession object, progress events.

**Still in the terminal:** the option flows in `main.py` (choosing a profession, the level range, the market prompts, the notifications) still call `print` and `input` directly. They move when the window needs each one: the ranking in Phase 11, price updates in Phase 12.

| Change | Files |
|---|---|
| **Mouse and keyboard protocols:** `Mouse` and `Keyboard` in `app/auto.py` list the calls it makes; `_Gui.mouse` and `_Gui.keyboard` use them instead of `Any`. mypy now checks that pynput's controllers and the Wayland devices (`app/uinput_input.py`) both have those calls (shown by renaming `Mouse.click` in `uinput_input.py`: mypy reports it). The test's fake keyboard accepted only text keys; widened to match | `app/auto.py`, `tests/test_auto.py` |
| **One reading routine:** `_read_item` in `app/auto.py` does the steps every market shares (open the item, read the title, save the debug files, Esc); only reading the price rows differs, passed in as `_equipment_prices` or `_lot_prices`. Replaces `fetch_equipment_price`'s and `_fetch_lots_price`'s copies of those steps; the three `fetch_*_price` functions stay. **Checked in the game (owner, 2026-12-07):** equipment, resources and consumables read as before | `app/auto.py` |
| **Profession object:** `Profession` (`app/profession.py`) loads a profession's item prices, its recipes and the server's resource prices once, and answers what options 1, 2 and 4 asked of them in loose variables: an item's level and valuation, the recipes in a level range, the ingredients, the rows to show, the ranking entries. `main.py`'s `valuation_of`, `level_of` and `item_rows` move into it. No change in behaviour; the option tests run through it unchanged | `app/profession.py`, `main.py`, `tests/test_profession.py` |
| **Progress events (Observer):** `refresh_prices` and `enter_manually` print nothing. Each step is an event passed to `RefreshIO.progress` (`ItemStarted`, `PriceKept`, `PriceRead`, `ReadingSuspicious`, `PriceNotFound`, `BlacklistNotice`, `StepEnded`), and a typed price is asked with a `PriceRequest` (name, current price, whether a reading just failed) through `RefreshIO.ask_price`. `app/refresh_cli.py` prints them as before. **The terminal output is unchanged:** every test's printed output was recorded before the change and compared after it; the only difference was a temporary folder's name. New tests pin the event order a window will rely on | `app/refresh.py`, `app/refresh_cli.py`, `main.py`, `tests/test_refresh.py` |

**Verification:** 502 passed, 1 skipped (`app/auto.py`, `app/profession.py`, `app/refresh.py` and `app/refresh_cli.py` 100 % covered; `main.py` leaves the same 17 lines uncovered as before); ruff, mypy (Linux and Windows) and deptry clean. The protocols change no behaviour; the reading routine is meant not to either, but only the game can confirm it.

### Phase 11 — Ranking window — **the three planned steps done** (pull requests #16, #17 and this one)

Started before the Windows packaging test (Phase 9), on the owner's instruction (2026-12-07): assume for now that Qt and PyInstaller work for players on Windows. If that test fails, the window's toolkit is revisited.

Steps, each its own pull request:
1. **A record per sort** (this one).
2. **The window:** PySide6 becomes an application dependency; a separate entry point opens it, and `main.py` keeps the terminal menu. Profession, level range and sort; the table updates when they change, best item first; incomplete items and items of unknown level in their own groups (D-7, D-9). Texts marked for translation (D-20). Tested with the same data as option 2's characterization tests.
3. **Typing prices in the window,** as in the terminal (D-23).

| Change | Files |
|---|---|
| **A record per sort:** `Sort` (`app/ranking.py`) holds each sort's menu number, label, key and direction; `SORTS` lists the seven in menu order and `sort_by_number` finds one. `rank` takes a `Sort`. Option 2's menu is built from `SORTS` (its text checked identical to the old one) | `app/ranking.py`, `main.py`, `tests/test_ranking.py` |
| **The window:** `python window.py` opens it; `main.py` keeps the terminal menu. Server, profession, sort, and the level range (or the profession level for the XP sorts); the table updates when one changes, **best item first**, with incomplete items (D-7) and items of unknown level (D-9) in their own groups and what each incomplete item lacks. **Reload** reads the files again after prices change in the terminal. A broken data file is reported in the status bar and left alone. Texts go through Qt's `tr` (D-20). The results come from `Profession.ranking`, which option 2 now uses too, so both rank the same way by construction. `pyside6-essentials` 6.12.1 (and `shiboken6`) added to the requirements and pins; no other pin moved. The window does not refresh recipes from the API: `main.py` still does that at start. CI installs Qt's system libraries on Linux (`libEGL` was missing on the runner) | `window.py`, `app/window.py`, `app/profession.py`, `main.py`, `requirements.txt`, `constraints.txt`, `pyproject.toml`, `.github/workflows/ci.yml`, `tests/test_window.py`, `README.md` |
| **Typing prices in the window, as in the terminal (D-23):** double-click an item (or **Edit prices…**) to type its sell price and each ingredient's price, with the quantity and current price shown. Each price is saved as soon as it is confirmed (Enter, which goes on to the next price, or leaving the field; REL-02). An empty field keeps the price (Q-01). An invalid price is refused with a message and asked again; the others are not affected. Closing saves what was typed and not confirmed; if that refuses a price, the dialog stays open once to say so. The name whose price is asked goes to the clipboard, as in the terminal; a clipboard that cannot be used is reported and typing goes on. A price that cannot be saved is reported with the file, the problem and how to restore a backup. The ranking updates on closing. The terminal's price check moved into `parse_price` (`app/ui.py`), shared by both, with the terminal's behaviour unchanged | `app/window.py`, `app/ui.py`, `app/profession.py`, `typings/pyperclip.pyi`, `tests/test_window.py`, `tests/test_ui.py`, `README.md` |
| **Prices saved by another program are kept (audit, below):** each change of a `PriceBook` reads the file again and changes only its own entry, so the window and the terminal can be open together. A file that became unreadable meanwhile is reported and not written; memory follows the file only after a successful write. **One change for the terminal:** a data file broken while an option runs now stops it with the usual message, where before it was overwritten with the copy loaded at the start | `app/price_book.py`, `tests/test_price_book.py` |
| **Every value compared with option 2:** the window's tests compare each row's level, sell price, craft cost, profit, ROI and missing values with option 2's output, for the seven sorts over four level ranges and three profession levels (26 cases), on data with a missing ingredient price, a suspicious reading, an item without a recipe, an incomplete item and an unknown level | `tests/test_window.py` |

**Verification:** 567 passed, 1 skipped; every test's printed output unchanged (525 tests compared before and after the price book change); `app/ranking.py`, `app/profession.py` and `app/window.py` 100 % covered. The window's tests compare it with option 2 run through the menu, value by value; with every number in the table made wrong on purpose, the 26 comparisons fail (before the audit, every test still passed). They run without a screen (Qt's offscreen mode). The new price-book tests fail on the previous code. Rendered offscreen with sample data and looked at: the terminal's bright green was unreadable on white, so the window has darker colours. **Opened by the owner on a real desktop (2026-12-07): it renders correctly**, with the ranking and the price dialog. Not yet opened on Windows; ruff, mypy (Linux and Windows) and deptry clean.

### Phase 12 — Price updates in the window — **done** (steps a to e, confirmed in the game by the owner)

(a) The in-game check of the shared reading routine: **done** (owner, 2026-12-07). The first change below came from the owner's question: on Linux the automation took 5 s to start, where Windows starts as soon as the game is clicked.

| Change | Files |
|---|---|
| **The focus on KDE Wayland, from KDE's window manager:** X cannot be trusted under Wayland (it reports the game as active while the terminal has the focus), so the automation asked for a confirmation and waited 5 s blind, at the start and after each price typed during an update, and could not stop when the game lost the focus. On a KDE session the focus is now asked of KWin: for one automation run a small KWin script sends every focus change, with the window's process, to this program over D-Bus, and is unloaded at the end. Linux then behaves like Windows: it starts as soon as the game is clicked and stops when the game loses the focus. **Fail-safe:** if the reports stop, the focus becomes "no window" and the next checkpoint stops the automation. Other Wayland desktops keep the confirmation and the 5 s. The D-Bus connection uses `jeepney`, already installed and pinned on Linux for `keyring` (now listed as a direct dependency; no pin moved). Probe on the owner's Fedora (Plasma 6.8.4) with the game: every switch between the game, the terminal and a browser reported; the game is process `Dofus.x64`, title "Dofus" | `app/kwin_focus.py` (new), `app/desktop.py`, `app/automation.py`, `requirements.txt`, `pyproject.toml`, `tests/test_kwin_focus.py`, `tests/test_desktop.py`, `tests/flow_harness.py`, `README.md` |
| **The game is recognised by its process where that is known** (Windows: `Dofus`; Linux under KDE: `Dofus.x64`), and by its title only where it is not (X11). Before, any window with "Dofus" in its title counted: another terminal in the project folder ("Dofus-Profits : bash — Konsole", seen in the probe) or a browser tab about Dofus, and the automation would have sent its input there. On Windows nothing changes for the game: its title has no "Dofus" | `app/automation.py`, `tests/test_automation.py`, `README.md` |
| **The session releases the backend when it ends** (`Backend.close`), also when it could not start, so the KWin script never stays loaded | `app/automation.py`, `tests/test_automation.py` |
| **Owner's in-game check (2026-12-08): the automation waited 30 s for a game already clicked.** The session took the window focused when it began as the terminal, but only looked after its startup checks, which took 6.7 s on Linux; the owner clicked the game meanwhile, so the game was taken for the terminal and excluded. A diagnostic run showed KWin's reports right (every switch, the game as `Dofus.x64`). Now the session reads the focus **before** the checks, and where the process is known the game is recognised by it alone, even if it had the focus when the session began: the automation then starts at once. Where only the title is known (X11), the terminal is still excluded by its handle. Decided with the owner | `app/automation.py`, `tests/test_automation.py`, `tests/flow_harness.py`, `README.md` |
| **The automation starts 4 s sooner on Wayland:** creating the virtual mouse and keyboard took 2 s each, because evdev reads every new device back and waits until the user may (only the `input` group may read `/dev/input/event*`). The devices are only written to, so that read-back is skipped. The 2 s for KDE to pick up the devices stay. Startup checks measured on the owner's Fedora: 6.7 s → 2.7 s. A test fails if a new evdev works differently | `app/uinput_input.py`, `tests/test_uinput_input.py` |

**Verification:** 646 passed, 1 skipped (with main merged in); `app/kwin_focus.py` and `app/automation.py` 100 % covered (the tracker is tested with a fake KWin and bus on every platform; the fake accepts only KWin's real paths, interfaces and signatures, and each test waits until the tracker has handled a report before checking it. Mutation testing: 51 of 165 planted bugs were missed before, 21 now, none of which changes behaviour (file names, encodings, an error message, timeouts, and initial values never read); stopping after KWin is gone is now tested; the jeepney connection with real jeepney messages and a fake connection, on Linux). Checked on the owner's desktop without the game: KWin answered in 0.01 s with the terminal, and after the session the script was unloaded and its temporary folder removed. ruff, mypy (Linux and Windows) and deptry clean.

**To check in the game (owner, Fedora/KDE):** the automation starts as soon as the game is clicked, with no confirmation and no 5 s, also when the game is clicked right after answering (before the "Clique na janela do Dofus" message); clicking the terminal during a run stops it; F8 still stops it; a browser tab or another terminal with "Dofus" in the title is not taken for the game.

#### (b) The update steps, shared by the terminal and the window — done (this pull request)

Options 1, 4 and 5's update steps moved out of `main.py` into `app/updates.py`, so the window can call the same code instead of writing it again (D-23). For each market: the user is told which market to open, the prices are read with the option's policy, option 1 e-mails after more than 20 readings, and what could not be read is offered for typing once the market is read. Option 1 does the items, then their ingredients, keeping recent prices; option 4 reads each item again in one market; option 5 reads the resources again. The steps ask and say nothing themselves: the questions go through `UpdateIO`, which the terminal and later the window supply, as `refresh_prices` does with `RefreshIO`.

| Change | Files |
|---|---|
| `update_market`, `update_profits` (option 1), `update_items` (option 4), `update_resources` (option 5), `blacklists`, the e-mail's text, `UpdateIO` | `app/updates.py` |
| Which market sells each name, from the game's catalogue (`classify_by_market`, `one_market_per_name`) | `app/catalogue.py` |
| Options 1, 4 and 5 call the shared steps; `main.py` keeps the menus, the terminal's wording (option 5's question stays in the singular and names no market, as before) and the recipes typed for items without one. 141 lines removed, 58 added | `main.py` |
| Tests driving the steps without the terminal: the order of the steps in each option, the offer only after the whole market, declining it, the e-mail at 20 and 21 readings and its text with and without levels, recent prices kept (option 1) or read again (options 4 and 5) | `tests/test_updates.py` |

**Kept where they were:** choosing the items (by name, or by level range with the count and the confirmation) and typing missing recipes. They are questions to the user, built on `Profession`, which is already shared; the window's way of asking them is Phase 12's window step and Phase 13.

**Behaviour unchanged:** the flow tests pass without changes, and everything they print is the same, line for line (1,390 lines compared, old code against new). Six bugs planted in the new module: five caught. The sixth removed the "automation unavailable" condition before the e-mail, which changed nothing (when the automation cannot start nothing is read, so there are no readings to count), so the condition was removed.

**Found while moving the code (not changed):** option 1 reads only names the game's catalogue lists. An item or ingredient the catalogue does not have (or every name, before the catalogue is first downloaded) is not read and not offered for typing, and nothing says so; its price stays as it was. Option 4 puts such a name in the equipment market instead. **Answered by the owner (D-26):** every item and ingredient is in the catalogue (the API is very reliable), so both stay as they are.

**Verification:** 674 passed, 1 skipped; `app/updates.py` and `app/catalogue.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean.

#### (c) The automation setting (D-22) — done in the terminal (this pull request)

Reading prices from the game is now the player's choice. **The owner chose a menu option (2026-12-08)** over a line in `config/local.yaml`: main-menu option **7. Automatic price reading: on / off** switches it, and **Quit moved from 7 to 8**. The choice is saved in `config/state.yaml` (the per-player file the program writes; `config.yaml` is never written), so it lasts between runs. **On by default** until the first release, as D-22 says (`AUTOMATION_DEFAULT`); deleting `state.yaml` brings the default back.

**With reading off:** no automation session is opened, so nothing is sent to the game and nothing is checked (no Tesseract or focus needed). Each market is still named and confirmed, for the user's own search; the refresh says "Automatic price reading is off: type the … prices." and asks every price that is not recent, the name on the clipboard, as for blacklisted names (those still come first, with their own notice). Option 1 still keeps recent prices; options 4 and 5 ask them all. There is nothing to offer afterwards and no e-mail, since nothing was read.

| Change | Files |
|---|---|
| `RefreshIO.automated`; with it off, the names that are not blacklisted are typed like blacklisted ones, after a `TypingNotice`; `report.automated` is then empty | `app/refresh.py`, `app/refresh_cli.py` |
| `Config.automation`, read from and written to `state.yaml`; any value but `true` or `false` is refused with a message, as other settings are | `app/config.py` |
| Menu option 7 (`toggle_automation`), the label showing the current choice; every refresh gets the setting | `main.py` |
| README: the menu table and the Automation section | `README.md` |
| Tests: reading off (no session, every stale price typed, recent ones kept in option 1, all asked in options 4 and 5, the notices in order); the setting's default, saving, loading and a wrong value; option 1 with reading off through the terminal; the menu switch and its label; quitting is now 8 | `tests/test_refresh.py`, `tests/test_config.py`, `tests/test_flows.py`, `tests/test_main_entry.py` |

**Behaviour unchanged with reading on:** the flow tests as they were before this change print the same 1,346 lines on the old and the new code; only the menu test differs, as expected.

**Not done here:** a warning about Ankama's terms when reading is turned on: its wording waits for D-17 (the terms are not checked yet). The window's switch comes with the window's update step.

**Verification:** 685 passed, 1 skipped; ruff, mypy (Linux and Windows) and deptry clean.

#### (d) Typed prices asked a list at a time — done (this pull request)

**Owner's choices for the window's update (2026-12-08):** the window's first update is **option 1 on what the window shows** (its profession and level range, after a confirmation with the item count); rereading chosen items or resources (options 4 and 5) comes later. When prices must be typed, the window shows **a list per market**, a field per name, rather than one price at a time.

So the shared refresh asks typed prices a list at a time: `RefreshIO.ask_prices(label, requests)` replaces `ask_price(request)`. One call per step: a market's blacklisted names (before the reading), the names that could not be read (after it), or, with reading off, the whole market. The answers come back in order and may be given all at once (the window's form) or one at a time: the terminal asks each only when the service takes its answer, right after the name's `[3/12] … price of [X]:` line, so **its output is unchanged**. Putting the name on the clipboard for the user's own search moved to the interface: the terminal still copies each name just before asking it; the window will copy a name when its field is clicked. Which names are recent is decided once, when the list is made, so a price that turns old while the user types cannot shift the answers.

**With reading off, a market's blacklisted names are now in the same list as the others**, without the blacklist notice (since Phase 12 c they were asked first, apart): nothing is read, so the blacklist changes nothing.

| Change | Files |
|---|---|
| `ask_prices`; the answers taken one at a time; recent names decided once; reading off: one list per market | `app/refresh.py` |
| The terminal's `ask_prices`: copies, then asks, each name when its answer is taken | `app/refresh_cli.py`, `main.py` |
| Tests: one list per step, with the current prices; answers given all at once (as the window will) stored by name, also for manual entry; a price turning old while the list is filled; the terminal copies and asks each name only when taken; reading off as one list | `tests/test_refresh.py`, `tests/test_updates.py` |

**Behaviour unchanged in the terminal:** the flow and entry tests as committed print the same 1,392 lines on the old and the new code (163 of them automation messages and price lines).

**Verification:** 690 passed, 1 skipped; `app/refresh.py` and `app/refresh_cli.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean.

**Next:** the window's update: option 1 for the profession and level range shown, the reading in a background thread, a form per market for typed prices, progress, a stop, and the switch of (c). While it runs, prices are not typed elsewhere in the window (`PriceBook` is not thread-safe).

#### (e) The window's price update — done (this pull request); confirmed in the game

**Update prices…** runs option 1 on what the window shows (owner, 2026-12-08): the items of the chosen profession and level range (with an XP sort, the items within reach of the player's level, as the ranking keeps them), after a confirmation with the item count and, as in the terminal, how many recipes have no level. The steps are the terminal's (`update_profits`, Phase 12 b): the items, then the ingredients, market by market, recent prices kept, the e-mail after more than 20 readings.

- **Background thread:** the update runs in its own thread (`app/window_update.py`); the window keeps answering. Each question is asked in the window's thread while the update waits (`Bridge`: a blocking queued signal). The automation (its backend, the readings, the clipboard) runs wholly in that thread.
- **Questions:** a dialog per market (Ready / Stop); a question before typing what could not be read; the **form per list** (the owner's choice, 2026-12-08): a field per name, its current price shown, the name copied when the field gets the focus, empty keeps the price, closing keeps what was typed, an invalid price keeps the form open. The window flashes in the taskbar (`QApplication.alert`) at each question and at the end, since the player may be in the game.
- **Progress:** a bar (name n of m) and a log under the table, one line per name as in the terminal (`[2/3] Sell price of [Sword]: 1,050`), with the session's own messages (click the game window…) and the outcome.
- **Stopping:** Stop stops before the next reading, market or question; clicking the window during the reading stops it anyway (the game loses the focus), as do F8 and the corner. Prices obtained are kept (REL-02); a form already filled is saved first. Closing the window during an update stops it first and closes when it has stopped, so the session always ends cleanly (clipboard restored, KWin script unloaded).
- **Locked while it runs:** server, profession, sort, levels, Reload, Edit prices (and double-click), Update prices and the switch. Only the update writes the price files then (`PriceBook` is not thread-safe); the table is not re-ranked until the end.
- **The switch Read prices from the game** is the terminal's setting (`config.automation`, option 7), saved in `state.yaml`; fixed for the length of an update.
- **Errors:** a data-file error ends the update with the file and how to restore it (the file is not written); any other error ends it with a message and is logged; the window is unlocked whatever happens.
- Waiting for e-mails still being sent when the window closes, as the terminal does on exit.

| Change | Files |
|---|---|
| The update, its thread bridge, questions and progress | `app/window_update.py` (new) |
| Update prices, Stop, the switch, the progress bar and log, locking, the dialogs, `PriceListDialog`, stopping on close | `app/window.py` |
| `automation.session(…, say=…)`: the session's messages shown by the caller (the terminal prints them) | `app/automation.py` |
| README: the window's update; also a stale line said option 4 asks for unread prices at once (it asks at the end since 2026-12-08) | `README.md` |
| Tests (36): reading on and off, recent prices kept, blacklisted names typed first, unread prices offered, automation unavailable, unverifiable focus confirmed, e-mails, every way of stopping (market not opened, Stop mid-market with the price read saved, focus lost, closing the window), data-file and unexpected errors, the lock, the confirmation's text, XP-sort levels, the switch saved, a real background thread (questions in the window's thread, readings in another), the bridge across threads, the form, and the default dialogs | `tests/test_window_update.py` |

**Planted bugs:** the window not locked, the switch ignored, the window never unlocked: each caught. A stop check in the progress events was not caught, because the check before each reading already stops at the next name; it was removed (it could also have dropped prices just typed in a form).

**Verification:** 726 passed, 1 skipped; `app/window.py` and `app/window_update.py` 100 % covered; the threaded tests passed 5 runs in a row; ruff, mypy (Linux and Windows) and deptry clean. Looked at offscreen: the window during an update and the form.

**Confirmed in the game by the owner (2026-12-08): "everything is working perfectly".** The checks were, on Windows and on Fedora/KDE: `python window.py`, a small level range: (1) with Read prices from the game on: the market dialog, Ready, then clicking the game starts the reading; the log fills; the window flashes at the end and ranks again; (2) clicking the window during the reading stops it, and the prices read are kept; Stop between markets stops; (3) with the switch off: a form per market, the name copied when a field is clicked; (4) F8 still stops. The automation has only run in the terminal's main thread so far; here it runs in a background thread.

### Phase 13 — The rest of the menu, in the window — **done** (steps a to d; the two differences approved, D-40)

**The terminal stays (D-27, owner, 2026-12-08):** Phase 13 no longer retires the menu. Order of the steps: (a) the resource prices (option 3); (b) rereading chosen items and resources (options 4 and 5); (c) choosing items by name, also items not yet listed (no recipe typed in the window, owner 2026-12-08); (d) at start, the recipe update from the API (REL-01) and data-file errors shown in the window with how to restore a backup.

#### (a) The resource prices, in a tab — done (this pull request)

**The owner chose tabs (2026-12-08):** the window has two, **Items** (the ranking, as before) and **Resources** (option 3). The server and Reload moved above the tabs, since both use them; profession, sort, levels and Edit prices stay in Items. Resources lists every resource of the server with its buy price, alphabetically or by price, cheapest first, unknown prices last (D-7), ties in the file's order. The order is one function for both interfaces (`PriceBook.listing`), so the terminal's option 3 prints what it did and the window lists the same. The tab is shown again whenever prices change: Reload, the price dialog, the end of an update. Its sort is locked during an update, like the rest (`PriceBook` is not thread-safe).

| Change | Files |
|---|---|
| `PriceBook.listing`: option 3's order | `app/price_book.py`, `main.py` |
| The tabs; Resources with its sort; the server and Reload above the tabs | `app/window.py` |
| README: the two tabs | `README.md` |
| Tests: the tab lists what option 3 prints, by name and by price (ties, unknown last); read again with Reload; prices typed in the dialog and read by an update show there; locked during an update | `tests/test_window.py`, `tests/test_window_update.py` |

**Verification:** 734 passed, 1 skipped; `app/window.py` and `app/price_book.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean. Looked at offscreen: the prices next to their names.

#### (b) Rereading the selected items and resources (options 4 and 5), and a search in each tab — done (pull request #33)

**Reread selected prices**, in each tab, runs the terminal's option 4 on the items selected (`update_items`: their sell prices, read again even when recent, each name in its own market, no ingredients) or option 5 on the resources selected (`update_resources`). Both tables now allow several rows (Ctrl or Shift). The update is the same as Update prices (Phase 12 e): a confirmation with the count, the market to open, typed prices as a list, Stop, the window locked; `PriceUpdate` now runs any of the shared steps it is given.

What differs from the terminal, as the window works from what it lists: the names are selected, not typed, so they need no catalogue spelling and always have a recipe (choosing items by name, and typing a missing recipe, is step c). The window names the market for option 5 too (the terminal does not, the user being already at the resources), so every update in the window works alike.

**The selection stays** when the tables are shown again (after an update, a price typed, a new sort, Reload), with the item Edit prices acts on: a reread can be repeated, and before, any change cleared it. Also: the update buttons kept their size while the progress bar is hidden (they stretched across the window).

**A search in each tab (owner request, 2026-12-08):** a field that shows only the names containing the text, case, accents and punctuation not counting (`normalize_name`, the title check's rule: "wool" finds "Gobball Wool"). A group of the ranking with no match is hidden; otherwise its count reads "(2 de 3)". The search stays when the tables are shown again. It only changes what is shown: Update prices still covers the level range, and a selected row the search hides is not reread nor edited (the buttons follow). The window's minimum width went from 1100 to 1147 pixels (the Items row; the sort box, sized for its longest choice, takes most of it); step (c) splits that row in two.

| Change | Files |
|---|---|
| `PriceUpdate(work=…)`: any of the shared steps | `app/window_update.py` |
| Reread selected prices in both tabs, several rows selectable, the selection kept, the buttons' size; the search fields | `app/window.py` |
| Tests of the search: only the names with the text, the groups' counts; case, accents and punctuation; kept when shown again; hidden rows not acted on | `tests/test_window.py` |
| README | `README.md` |
| Tests: items and resources reread even when recent (no ingredients; unread resources typed at the end), blacklisted resources typed, reading off as one list, declined or nothing selected, the buttons locked during an update and back after, the selection kept across a new sort and Reload | `tests/test_window_update.py` |

**Verification:** 745 passed, 1 skipped; `app/window.py` and `app/window_update.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean. Looked at offscreen. **To confirm in the game:** rereading a few selected items and resources.

#### (c) Choosing items by name, also items not yet listed — done (pull request #34)

**Decided (owner, 2026-12-08):** no recipe is typed in the window, and items are chosen by listing them rather than in a dialog. **Every item of the profession**, a checkbox in Items, adds every item with a recipe and no price record yet (`Profession.ranking(every_recipe=True)`): without a sell price they rank as incomplete, or under unknown level, and the level filter and sorts apply as for the rest. The search of step (b) finds one by name; the catalogue's spelling is not needed, as the names come from the recipes and the search ignores case, accents and punctuation.

**Update selected** runs option 1 on the items selected (`update_profits` on those names: their sell prices, then their ingredients', recent prices kept), as the terminal's choice by name does. With Reread selected prices (option 4, step b) it covers what the terminal's options 1 and 4 do with typed names. **An item updated stays listed** even when no price was found, as in the terminal (`ensure_record`, Q-01), for the three updates on selected items; if the items file cannot be written, the update does not start and the status bar says why.

What the terminal still does alone: an item with no recipe in the file (typed with its recipe there; BL-04).

The Items filters are now two rows (profession, sort, levels; then the search, the checkbox and the buttons), so the window is 1100 pixels wide again.

| Change | Files |
|---|---|
| `ranking(every_recipe=…)`: also the items with a recipe and no record | `app/profession.py` |
| The checkbox, Update selected, items kept listed, the two rows | `app/window.py` |
| README | `README.md` |
| Tests: every recipe listed once, in the right group, and the level filter; the selected items and their ingredients updated (recent kept) and ranked after; an item reread without a price stays listed; an unwritable items file starts nothing; the new controls locked | `tests/test_window_update.py` |

**Verification:** 749 passed, 1 skipped; `app/profession.py`, `app/window.py` and `app/window_update.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean; planted bugs (a duplicate in the listing; a reread without keeping the item listed) are caught. Looked at offscreen. **To confirm in the game:** updating an item not yet listed.

#### Sorting by the column headers, and the reading switch (owner, 2026-12-08) — done (pull request #35)

**Sorting.** Profit, Level, ROI and Craft cost left the **Sort by** box: a click on the column's header sorts by it. The first click shows the best on top, as the window always has (the highest profit, ROI and level; the lowest cost); another click on the same header turns the ranked group around (the incomplete and unknown-level groups keep their order). The box keeps the other three sorts (min(sell, cost), cost/XP, profit×XP) and **is empty while the table is sorted by a header** (owner): choosing one of the three takes the arrow away, and a header click empties the box again. **Choosing the box's entry again turns the ranking around** (owner), as a header clicked again; the entry then reads "… (invertida)", as the box's sorts have no arrow. Qt reports a choice of the entry already chosen only through `activated`, not `currentIndexChanged`. Another entry, or a header, starts best on top. The window opens sorted by profit, as before, with the box empty. Faltando, the only header without a sort, changes nothing.

**Item and Sell price sort too** (owner), in the window only (`COLUMN_ONLY_SORTS`, numbers 8 and 9 after the terminal's seven; the terminal's menu accepts 1 to 8, 8 being Voltar, so it never reaches them). Item: from A on top, case and accents not counting ("Água" before "Bota"; the resources tab keeps option 3's plain order); every item has a name, so all are ranked. Sell price: the highest on top; an item without one is incomplete (D-7).

**Kept (owner, 2026-12-08):** with the sorts that do not need what an incomplete item lacks (Item, Level, Sell price, Craft cost, Craft cost/XP), such an item is ranked in place and the Incomplete calculation group is not shown, as in the terminal (D-7). The order is still the shared `SORTS` record of each sort, so it stays the terminal's option 2 order, the best shown first (the check against option 2 runs for every sort); only the turned-around order is the window's alone. The terminal keeps its seven options.

**The resources tab too (owner):** its Sort by box and label are gone; the headers sort. **Resource** from A (it opens so), **Buy price** from the cheapest: option 3's two orders (`PriceBook.listing`, so the first click still matches the terminal, checked for both). The same header again turns it around (`listing(reverse=True)`: from Z, or the dearest first, ties still in the file's order); unknown prices stay last either way (D-7), as the items' incomplete group keeps its place. Both search fields now have the same width (about 30 letters), as the resources' row lost its box.

**The reading switch.** Its label is now **Read prices from the game automatically** (owner: "Read prices from the game" was vague). Its tooltip, which only described the off state ("Off, no click…") and so read as wrong while the box was ticked, now says what the switch does in the state it is in, and changes with it.

| Change | Files |
|---|---|
| The Item and Sell price sorts | `app/ranking.py` |
| `listing(reverse=…)` | `app/price_book.py` |
| Sorting by the headers; the box with three sorts, empty while sorted by a header; the switch's label and tooltip | `app/window.py` |
| README | `README.md` |
| Tests: the two window sorts (what they need, not in the terminal's menu, the name order) | `tests/test_ranking.py` |
| Tests: opens sorted by profit, best on top, with the arrow and the box empty; a second click turns the ranked group around and a third back; Level, Sell price, ROI and Craft cost best on top first, then turned (by the column's numbers); Item from A, then turned; Faltando changes nothing; the box and the headers take turns, the box emptied by a header; the box's entry chosen again turns the ranking around and back, with "(invertida)", and another entry or a header starts best on top; the resources by their headers, each turned around by a second click, unknown prices last; the terminal check chooses its sorts by header or box | `tests/test_window.py` |
| Test: the tooltip follows the switch | `tests/test_window_update.py` |

**Verification:** 765 passed, 1 skipped; `app/ranking.py`, `app/price_book.py` and `app/window.py` 100 % covered; ruff, mypy (Linux and Windows) and deptry clean; planted bugs (a header from the box turned around; the arrow left where Qt moved it; the sell price lowest first; names case-sensitive; the box not emptied by a header; the box's last choice kept across a header; a turned order kept on another entry; unknown resource prices first when turned around; a resource header turned around when the other was clicked) are caught. Looked at offscreen.

#### Names in alphabetical order, case and accents not counting (owner, 2026-12-08) — done (this pull request)

The resources sorted by name with Python's plain order: capitals before small letters, and accented letters after "z" ("Água" after "Zinco"; "Lâmina" before "Lã de Rama", as "â" is a lower code than "ã": Portuguese names, where accents are common). One rule now serves both name orders, `name_order` (`app/names.py`): the search's `normalize_name` (case, accents and punctuation do not count), the name itself breaking ties so the file's order never decides. It is the Item sort's (which already ignored case and accents; it now ignores punctuation too) and option 3's alphabetical order, **in the terminal too**, so the window and the terminal still show the same (D-23; checked with accented and lowercase names).

| Change | Files |
|---|---|
| `name_order` | `app/names.py` (new) |
| The Item sort uses it | `app/ranking.py` |
| Option 3's alphabetical order (terminal and window) uses it | `app/price_book.py` |
| README | `README.md` |
| Tests: the listing (case, accents, punctuation, ties, reversed); the Item sort with punctuation; the window and the terminal's option 3 alike, from A and from Z; the search test's expected order | `tests/test_price_book.py`, `tests/test_ranking.py`, `tests/test_window.py` |

#### (d) The recipe update at start, and data-file errors explained — done (this pull request)

**The recipe update (REL-01):** the terminal's start-up step moved out of `main.py` into `app/controllers/recipes.py`, which both interfaces call: `recipes_outdated` (never downloaded, or older than `api_update_hours`) and `update_recipes` (downloads, then records the time in `state.yaml`; an unreachable API is returned, not raised, so each interface words its own warning). The terminal behaves and prints as before.

The window calls it once it is shown (`update_recipes_if_old`), in a background thread:
- **Locked and empty meanwhile,** so nothing is ranked or saved with the recipes being replaced. Stop stays off: a download stopped halfway would mix new and old recipe files. Then the files are read again, as the terminal reads them after its download.
- **The outcome in the log:** "Receitas atualizadas pela API.", or the terminal's warning word for word (the local data used, `last_api_update` unchanged so the next start retries), or the data-file message if `state.yaml` cannot be written. An unexpected error says so without its details, which go to the console's log, and the local data is used.
- **Closing the window during the download** waits for it to end, then closes.

**Data-file errors:** the window now explains them as the terminal does, in the log: the file, the problem, and "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)." One text (`data_file_error_text`) serves the window's four cases, each saying what did not happen: the data not loaded, an update interrupted or not started, the recipe update interrupted. A damaged configuration at start gets the same text in its dialog. The status bar keeps its short line.

| Change | Files |
|---|---|
| `recipes_outdated`, `update_recipes` | `app/controllers/recipes.py` (new) |
| The terminal's start-up calls them | `main.py` |
| `update_recipes_if_old`, the lock without Stop, closing during the download, the data-file messages | `app/views/window.py` |
| `data_file_error_text` | `app/controllers/window_update.py` |
| README, architecture | `README.md`, `docs/ARCHITECTURE.md` |
| Tests: the threshold (never, before, at the boundary); the time recorded after a download, kept after an unreachable API; an unwritable `state.yaml`; in the window: recent recipes not downloaded; old ones downloaded with the window locked and empty, then read again; the terminal's warning; the unwritable state; an unexpected error without its details; closing during the download; a damaged file after the download; the full message for a damaged file and for an update that could not start | `tests/test_recipes.py` (new), `tests/test_window.py`, `tests/test_window_update.py` |

**Approved by the owner (2026-12-09, D-40):** the two new rows in "Differences from the terminal" (the window stays open on a data-file error; the download's steps are not logged one by one).

#### The resources tab like the items tab, and names in brackets (owner, 2026-12-09) — done (this pull request)

Four requests, built on Phase 14 (d), as the window now works by id:

- **Edit prices… in Resources:** the buy prices of the resources selected, in one form (`ResourcePriceDialog`), or of one resource by double-clicking it. It types as the items' dialog does (D-23): saved as each is confirmed, empty keeps, invalid refused, closing saves, the name copied. Both dialogs now share that code (`_PriceForm`), and their prices scroll when there are more than about 24 (many resources can be selected), each field scrolled into view as Enter or Tab reaches it. The form lists the resources as the table does. Locked during an update, as the rest.
- **Every resource:** also lists every ingredient of every profession's recipes without a price record (owner's choice, 2026-12-09: the tab is the server's, shared by every profession, and the resources' price file holds exactly these). Read once per Reload (`every_ingredient`); a damaged recipe file is explained in the log and the resources priced are still listed. Listing writes nothing (`PriceBook.listing(also=…)`).
- **Level in Resources:** the catalogue's level; its header sorts as the items' Level, the highest first, then turned around (`GameItems.by_level`). Unknown levels stay last either way, as unknown prices do; ties alphabetical, as the price order's.
- **Names in brackets,** `[Sword]`, as the terminal shows them: both tables, the price dialogs (titles, fields, errors), the update form and the progress in the status bar (the log already had them). Group titles and the Missing column keep the terminal's plain text. The search ignores the brackets (punctuation does not count).

| Change | Files |
|---|---|
| `listing(also=…)` | `app/models/price_book.py` |
| `by_level` | `app/models/game_items.py` |
| `bracketed` | `app/views/render.py` |
| The level column, the extra resources, brackets, the selection in the table's order | `app/views/resource_table.py` |
| Brackets | `app/views/ranking_table.py`, `app/views/update_log.py` |
| `_PriceForm`, `ResourcePriceDialog`, the scrolling, brackets | `app/views/price_dialogs.py` |
| The checkbox, the button, the double-click | `app/views/window.py` |
| README | `README.md` |
| Tests: the level order and the extra ids; brackets in both tables (the option 2 check now compares them with the terminal's); the Level header both ways with its arrow; every ingredient once, not written, read again with Reload; a damaged recipe file; one form for the resources selected, in the table's order, the items ranked again; the double-click and a hidden row; typing in the form; a long form scrolls; locked during an update | `tests/test_game_items.py`, `tests/test_price_book.py`, `tests/test_window.py`, `tests/test_window_update.py`, `tests/test_update_log.py` |

**Verification:** 959 passed, 1 skipped; every changed file 100 % covered; ruff, mypy (Linux and Windows) and deptry clean; 22 planted bugs caught (among them: the level order not turned, unknown levels first, the extra ids ignored or listed twice, the arrow, the checkbox ignored or not locked, the ingredients never read again, the dialog opening during an update, a field not scrolled into view). Looked at offscreen.

### Phase 14 — Items stored by `ankama_id` — **built** (owner's decisions D-36 to D-39; steps b to e done; to confirm by the owner: the copy of their own prices, and a fresh start on their data)

**Why:** prices and recipes are stored by item name, but names are not unique (BL-05: 35 names are shared by several items in one market, 6 by items in two markets), and a name is only valid in one language. A player who changes the game's language (Phase 15) would find none of their prices. The game's id (`ankama_id`) is the same in every language and never shared.

**The new form.** New files, beside the old ones (which stay as they are):

| File | Holds |
|---|---|
| `data/game/items.json` | The catalogue: every item's id → its name, market (equipment, resources, consumables), level and type, from the API |
| `data/game/recipes/<profession>.json` | Item id → its ingredients' ids and quantities (typed recipes too, D-9: every item is in the catalogue, D-26, so it has an id and a level) |
| `data/prices/<server>/<profession>.json` | Item id → sell price and when it was read |
| `data/prices/<server>/resources.json` (`recursos.json` until D-49) | Resource id → buy price and when it was read |

The old `data/servers/`, `data/recipes/` and `data/game_data/` are no longer read or written once a server's prices are copied, and never deleted. Names are kept for what the player sees, types and searches in the game's market; everything stored, compared or looked up uses the id.

**Steps,** each a working program:

| Step | Work | Done when |
|---|---|---|
| (a) | This design, the owner's decisions and the approvals of Phase 13 (d) | Reviewed by the owner |
| (b) | **The catalogue and recipes with ids:** the download also writes `data/game/` (the old files still written and read, so nothing changes yet). A loader for it, checking every field as the other loaders do | Built from the API's own fields, tested on recorded payloads; the shared names counted from it |
| | *(b) done (this pull request):* `build_game_items` and `build_recipes_by_id` (`app/services/game_api.py`) from the API's own fields (confirmed on the API dump kept in Git history: every item has a unique id, a level and a type); `load_game_items` and `load_game_recipes`, every key and field checked; `GameItems` (`app/models/game_items.py`) with `shared_in_market`; the backup covers `data/game/`. Same-named items are now both kept, by id. Nothing reads the new files yet | 878 passed; planted bugs caught (an unknown ingredient kept, ingredient ids left as text, names shared across markets counted, any market accepted, the catalogue not saved) |
| (c) | **The copy:** a function turning a server's old price files and the new catalogue into id-keyed records, with the names left out (D-37) and those not in the catalogue listed; the backup moved from `scripts/backup_data.py` into `app/` so the program can make it (the script calls it). Not wired yet | Tested on throwaway data, never the owner's: every price copied with its time and suspicious mark, shared names left out and listed, old files byte-for-byte unchanged |
| | *(c) done (this pull request):* menu option **8. Game language** (Quit moved to 9) and a **Game language** list next to the server in the window, each language named in itself. **Each download brings every language at once (D-45):** the API is asked in Portuguese, English, French and Spanish (12 calls instead of 3, still at most once per `api_update_hours`); the recipes are written once (the same in every language, by type id) and a catalogue per language: `data/game/items.json` stays Portuguese's, the others are `items.en.json`, `items.fr.json`, `items.es.json`. Changing the language downloads nothing: it is saved and its catalogue read. A catalogue missing in some language counts as old, so an install from before this step downloads them all at its next start; until then, a language never downloaded is refused with a message, and nothing changes. The price conversion reads the Portuguese catalogue, the language of the old files' names. `config.yaml`'s blacklists are now `blacklists: {pt: {resources, equipment, consumables}}`; the old three keys are still read, as Portuguese's. Checked on a copy of the owner's data: one real download (12 calls) left the recipes byte for byte the same and brought the four catalogues; then, with the network blocked, switching through every language and back kept every price and game file the same, item 629 "Chapéu Pontudo" (Portuguese), "Pointed Hat", "Chapeau Pointu", "Sombrero Puntiagudo". **Until step (d), reading in another language still uses Portuguese OCR and the Portuguese "not for sale" text** | 991 passed; planted bugs caught (only Portuguese downloaded, every language saved as Portuguese, the age check on Portuguese only, a switch to a language never downloaded, the catalogue of options 1, 2, 3 and 4 and of the window in Portuguese, the conversion in the game's language) |
| (d) | **The switch:** both interfaces work by id: `PriceBook`, `Profession`, the ranking, the updates and both views; names only for display, typing and the market's search. At start, both detect old files, download the new catalogue if needed (D-39), explain, back up and copy after a yes (D-36). Shared names always typed, with their level (D-38). A name typed in the terminal that matches several items asks which one, by level and type | The flow tests and the window's tests pass on id-keyed data; the copy confirmed by the owner on their own data, after a backup |
| | *(d) built (this pull request):* **Everything by item id:** `PriceBook` (records keyed and saved by id), `Profession` (with the catalogue: an item's level is the catalogue's, so an item without a recipe, or with a typed one, has its level), the ranking (`Entry` and `Row` carry the id), the updates and both views. Names only for what the player sees, types and searches. `GameItems.label`: the name, with "(level N)" when another item of the same market has that name, and the id too when their levels are equal as well (such twins exist); `GameItems.order` for every list: by name, then level as a number, then id. An id the catalogue lacks is shown as "Item N (not in the catalogue)" and never read. **Shared names (D-38):** `typed_by_hand`: a blacklisted name, or one shared in the item's market; asked by its label, searched by its name. **Typed names (terminal):** the exact name, else case, accents and punctuation aside; narrowed to the profession's recipes (items) or to the recipes' ingredients (resources, and a typed recipe's ingredients); several left: the player chooses, by level and type (and id), or none. A typed recipe's ingredients are asked again until each is one item of the catalogue, once. **At start (D-36, D-39):** `app/controllers/conversion.py`: every old file read first (a damaged one stops it before anything is done, so no server's list of prices left out is lost), the backup, the catalogue downloaded only when it never was (`NeedsInternet` otherwise: nothing copied), each server copied, the prices left out listed. The terminal (`app/views/terminal_conversion.py`, before the recipe check) and the window (`RankingWindow.start_up`, in the background and locked, as the recipe download) ask and report with the same words (tests compare them); a no, or a failure, closes. `recipes_outdated` is also true while the catalogue by id is missing. `app/models/catalogue.py` removed; `app/models/game_recipes.py` added. **Orders, now that a file's order is the ids':** equal values in the ranking go from A, read from the best item; the incomplete and unknown-level blocks from A; equal resource prices by name; a level range from the highest level, by name within a level; prices read by name, then level. Rereading items goes through the markets in the price update's order (equipment, resources, consumables), no longer the order typed. **Tests:** the flow harness gives each name an id and writes the files by id, so the flow and window tests kept their names; tests of same-named items use ids. Tests back up into a folder of their own; the guard also watches `data/game/`, `data/prices/` and the player's backup folder | 949 passed; planted bugs caught (shared names read instead of typed, labels without the level or the twins' id, levels ordered as text, the first of several items taken without asking, no narrowing by profession, the backup skipped, old files not read first, a failed download ignored, a no taken as a yes in either interface, the window left open after a failure, recipes fresh without the catalogue, ties not alphabetical, the level not the catalogue's, a label copied for the market's search). **Still to do:** the owner converts their own data, after a backup, and checks the ranking and the prices listed as not copied |
| (e) | **The old files no longer written:** the download stops writing `data/recipes/` and `data/game_data/`, and what still reads them goes (`load_csv_data`, their paths). The backup already covers `data/game/` and `data/prices/`, and the README and architecture describe the new form (d) | The owner's data works after a fresh start; the old folders untouched |
| | *(e) done (this pull request):* the download writes only `data/game/` (`download_from_api`), and refuses a download with no recipe by id, as it refused one with none by name. Gone, as nothing read them: the recipes by name (`build_id_name_map`, `build_recipes`, `load_recipes`, `RecipeEntry`), the catalogue's CSV files (`load_csv_data`, `save_csv_data`, the `newline` of `atomic_write_text` only they used) and their paths. The rules only the old builder's tests checked (an item after those left out still read) moved to `build_recipes_by_id`'s. The old price paths stay: the conversion reads them. Old folders already on disk are left as they are (tested). README and architecture updated | 941 passed (the old form's tests removed); planted bugs caught (old recipes written again, the catalogue not saved, a download without recipes accepted, a missing quantity not 0). **To confirm by the owner:** a fresh start on their data, `data/recipes/` and `data/game_data/` unchanged |

### Phase 15 — Languages — **in progress** (D-20, D-41 to D-46; steps a to f done, g drafted and awaiting the owner's review)

**What depends on the game's language** (found in the code, 2026-12-09):

| What | Where | Today | In another language |
|---|---|---|---|
| Item names, typed in the market's search and checked against the title read | the catalogue (`/pt/` in `app/services/game_api.py`) | Portuguese | The API serves `en`, `fr` and `es` too, the same ids (checked: item 629 is "Chapéu Pontudo" in Portuguese, "Pointed Hat", "Chapeau Pointu", "Sombrero Puntiagudo") |
| Which profession crafts an item | `PROFESSION_TO_ITEM_TYPE` (`app/models/professions.py`), by the API's **type name** | Portuguese type names | Names differ ("Hat" in English), but the type's **id** does not (27 in every language): sort by type id, the names kept for reading |
| The OCR language of titles | `TITLE_LANGUAGE = "por"` (`app/services/auto.py`) | `por`, `eng` as fallback | `eng`, `fra`, `spa`: each needs its Tesseract data installed (Phase 16 ships them) |
| The "not for sale" notice, read on screen | `says_not_for_sale` (`app/services/market_reading.py`) | Portuguese, normalised | Each language's wording, **copied from the game** by the owner (a guess would make every unsold item a wrong reading) |
| The "No offer" notice, a lot row nobody sells | `has_offer` (`app/services/market_screen.py`) | Not read: the row is known by its missing BUY button | Nothing to change: the button is in the same place in every language (owner, 2026-12-09). The wording, from the owner: "No offers" (en), "Aucune offre" (fr), "Ninguna oferta" (es) |
| The blacklists (names always typed) | `config.yaml` | Portuguese names | The names a language's OCR misreads differ by language (accents in Portuguese): **a list per game language** (D-44), the current ones Portuguese's, editable by the player |
| The market's names ("equipment") | shown in questions | Portuguese | An interface text: translated with the interface, not the game |

Prices and recipes are by id since Phase 14, so changing the game's language keeps every price: only the names are downloaded again.

**Steps,** each a working program:

| Step | Work | Done when |
|---|---|---|
| (a) | This design and the owner's answers to its questions | Reviewed by the owner |
| | *(a) done (owner, 2026-12-09):* reviewed; the blacklists one list per game language, editable by the player (D-44); the "not for sale" texts of the other languages come from the owner later, so step (d) waits for them and OCR errors in other languages are not dealt with until then |
| (b) | **Professions by type id:** the download sorts recipes by the type's id (a table of ids per profession, built once from the API and kept with the names it replaces); the catalogue keeps the type's name in the game's language | The same recipes as today from a Portuguese download (checked on the owner's data); tested on recorded payloads in two languages |
| | *(b) done (this pull request):* `PROFESSION_TO_ITEM_TYPE` is keyed by the API's type id, each with its Portuguese name beside it for reading; the download sorts by it. Checked on full downloads: a Portuguese one gives the very recipes it gave before (the same digest), an English one gave **none** before and now the same, and both match the owner's `data/game/recipes/`. The handyman's "Crafting item" type had no id to keep: no item of the API has that type, so it matched nothing before either. The catalogue keeps each type's name in the game's language | 942 passed; planted bugs caught (sorted by name again, a wrong id in the table) |
| (c) | **The game's language setting:** `game_language` in `state.yaml` (`pt` by default; `en`, `fr`, `es`), in the menu and the window; each download brings every language's names, so a change downloads nothing (D-45; prices kept, by id); the blacklists per language | Switching language and back keeps every price; the names follow |
| | *(c) done (this pull request):* menu option **8. Game language** (Quit moved to 9) and a **Game language** list next to the server in the window, each language named in itself. A change is saved, then the recipes and the catalogue are downloaded in it at once, with the window locked and empty as at start. `state.yaml` also records the language of the last download (`catalogue_language`, Portuguese when absent, as every earlier download was): a download in another language than the game's counts as old, so a change made without the internet is downloaded at the next start. The price conversion still downloads in Portuguese, the language of the old files' names. `config.yaml`'s blacklists are now `blacklists: {pt: {resources, equipment, consumables}}`; the old three keys are still read, as Portuguese's. Checked on a copy of the owner's data with the real API: to English and back, every price file byte for byte the same and the same recipes, item 629 in Portuguese ↔ "Pointed Hat". **Until step (d), reading in another language still uses Portuguese OCR and the Portuguese "not for sale" text** | 984 passed; planted bugs caught (the language left out of the download, of the age check, of `state.yaml`, of the blacklist, and the conversion downloading in the game's language) |
| (d) | **Reading in that language:** the OCR language per game language, with a clear message when its Tesseract data is missing; the "not for sale" text per language, from the owner's copies | Confirmed in the game by the owner, in each language: a title read, a price read, an unsold item |
| | *(d) done (this pull request):* the readers take the game's language (`fetch_*_price(name, language)`), given by both interfaces from `config.game_language`. **OCR:** titles and notices in Tesseract's `por`, `eng`, `fra` or `spa` (`OCR_LANGUAGES`, `app/services/auto.py`); without that language's data, English, as Portuguese already did, instead of a refusal: names are compared without accents, so English still reads most titles, and Phase 16 ships the data. **"Not for sale"** (`NOT_FOR_SALE_TEXTS`, `app/services/market_reading.py`), from the owner's copies (2026-12-09): "This item is not currently for sale", "Cet objet n'est pas en vente actuellement", "Este objeto no está actualmente en venta"; a part of each is looked for, the French without "n'" (OCR may lose the apostrophe). README: the language models to install. **Confirmed in the game by the owner (2026-12-09, `DOFUS_PROFITS_OCR_DEBUG`):** 36 of 42 readings gave a price, in French, English and Spanish, equipment and resources: titles with accents and apostrophes ("Planche Agglomérée", "Relique d'Incarnam", "Esporma de champi champ"), prices in each language's grouping (`50 000`, `1,000`, `10.000`), the French "not for sale" notice ("Amulette du Sram"). None of the other six is this step's: a real 1-kama listing refused as a one-digit price ("Animulette"), a short name whose search opens another item first, refused as the wrong item ("Fer" opened "Avoine Aurifère"), a suspicious lot read alike in two languages ("Os de Chafer", "Chafer Bone"), and three French names searched while the game was already in English. No unsold item came up in English or Spanish: their notices are taken as working, as the French one did (owner). Long titles ("Poudre de Perlinpainpain", "Concentrado de matorral") fit on one line | All tests pass; planted bugs caught (the notice, the title or either interface's readers in Portuguese whatever the language, the French text needing the apostrophe) |
| (e) | **The interface's language:** the setting, Qt's translation files for the window; the terminal's texts marked (gettext or the same files: decided in this step) | Every text of both interfaces in the files; the Portuguese unchanged |
| | *(e) done (this pull request):* **gettext for both (D-46, owner).** `app/models/i18n.py` gives `_`, `ngettext`, `pgettext` and `N_` (a constant marked, translated where shown); every `tr()` of the window became `_()`, and every other text the player reads was marked: the terminal's, the shared steps' (the update's messages and notifications), the data-file and settings errors, the automation's messages and why a price was not read, the market and profession names (kept in Portuguese in the files, shown as `_(name)`), the sort names, the yes and no letters (`s`/`n` in Portuguese). 363 texts, the f-strings rewritten as `_("…{name}…").format(...)`, every one giving the same Portuguese as before. **The setting:** `interface_language` in `state.yaml` (`pt` by default), menu option **9. Program language** (Quit moved to 10) and a **Program language** list in the window, next to the game's; a change is used at once (the window sets every text again, keeping what is chosen, searched and logged) and saved. Both interfaces read it from `state.yaml` first, so even a problem with the files is told in it. Qt's own buttons (Yes, No, Cancel) follow it, from Qt's translations (`qtbase_pt_BR` and the others); before, they were in English. **The files:** `app/locale/dofus_profits.pot` and an `en`, `fr` and `es` `.po` each, every text there and none translated yet (step g), compiled to `.mo` and kept in git so a checkout runs; `scripts/translations.py` (Babel, a developer's tool) makes them. The conversion's texts are now the same in both interfaces, so they are translated once. **Not translated:** `scripts/backup_data.py`'s messages (a developer's tool, in Portuguese), the logs for developers. For step (g): sentences that put a market's name into a Portuguese sentence ("Some {0} are on the blacklist", in Portuguese) may need a sentence per market in French and Spanish, where the article changes with it | 1046 passed; planted bugs caught: a text left unmarked (in the terminal, a prompt, a window tooltip), a market, profession or price label shown untranslated inside a translated sentence (the terminal, the window's log, a notification), a widget not set again on a change, the tables not filled again, Qt's buttons not following, the choice not saved, the saved language not read at start (terminal and window), the files out of step with the code. The checks: a static one (every text the player reads is marked, `tests/test_translations.py`) and a pseudo-language that marks every translated text and what fills it, run through the terminal's menus and options, the window and its dialogs, and a whole update with its notifications |
| (f) | **Numbers in each language:** prices shown and typed as the language writes them (`1.500`, `1,500`, `1 500`) | Typed and shown alike in both interfaces, tested per language |
| | *(f) done (this pull request), the owner's answers (2026-12-09):* `app/models/numbers.py`, shared by both interfaces. **Shown** in the interface's language: prices grouped by `.` (Portuguese, Spanish, as the game writes them), `,` (English) or a no-break space (French, so a price never wraps); **ROI with the language's decimal mark too** (owner): in Portuguese `292,00%` instead of `292.00%`, and grouped above a thousand (`ROI 1.860 %` in a notification). **Typed:** plain digits, or grouped as the interface's language **or the game's** writes it (owner), since the player copies the price from the game, which may be in another language: an English program with a French game takes `1500`, `1,500` and `1 500` (any space: ordinary, no-break, narrow). One separator throughout; decimals, mixed separators and zero refused, as before. Prices are whole, so `1.500` and `1,500` are both 1500 wherever either is accepted. The refusal's example follows the language (`ex.: 1500 ou 1,500`). The game's language reaches the typing through the terminal's update (`refresh_io`) and the window's three price forms. `format_kamas` moved from `pricing.py`, `parse_price` from `app/views/ui.py`. The ROI's `%` is now a text to translate (French writes `12,34 %`) | 1106 passed; planted bugs caught: either language left out of the typing, the window's item form or price list or the terminal's update typing in Portuguese whatever the game's, prices shown or ROI written as before, the refusal's example fixed in Portuguese. Ten pairs of languages typed in both interfaces with the same cases (`TYPED_PRICES`, `tests/flow_harness.py`) |
| (g) | **The translations** (D-41): English, French and Spanish drafted here | Reviewed by the owner |
| | *(g) drafted (this pull request), to be reviewed by the owner:* every one of the 365 texts in English, French and Spanish (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`). **The game's names (owner, 2026-12-09):** the professions, checked against the owner's screenshots of the game in the four languages (kept locally), all as drafted (the artificer: "artificer", "façonneur", "fabricante"); the market is "Market", "Hôtel de vente" and "Mercadillo" (and "Mercado" in Portuguese). **Choices to review:** French says "craft" as its players do, Spanish "fabricación"; Spanish speaks to the player as *tú*, French as *vous*. French puts a no-break space before `:`, `?`, `;` and `%`. The yes letter is `y` in English and `o` in French, and every `[S/N]` question shows its language's letters (`[Y/N]`, `[O/N]`). **The market inside a sentence (the risk noted in step e)** needed no sentence per market: each sentence was written so the market's name agrees with nothing (French "des {0}" and "quelques {0}" for every market; the English "The blacklist holds some {0}", as "equipment" takes no plural verb); the update's summary puts the profession in brackets ("Craftable equipment (smith, levels 1-50): 3 prices read."). The JSON files' market names stay in Portuguese, as the note asks. **Also:** the profession box of the window now grows to a longer name after a language change ("Forgeron" was cut off), and the Portuguese prompt for a recipe's resources gained its missing closing quote. The number tests keep the texts as written (an empty catalogue of their own), so they test only the numbers. Seen in the window in each language: every column, title and number in it | 1113 passed; planted bugs caught: an English `[S/N]` question (its yes is `y`), a placeholder renamed, a text left untranslated, the profession box keeping its first width. The placeholder check now ignores a text in braces that is not a placeholder (`{id do ingrediente: quantidade inteira}`) |
| (h) | **German** (D-48, owner): a fifth language for the game and the interface | Its texts translated; its "not for sale" notice copied from the game |
| | *(h) built (this pull request):* `de` in `GAME_LANGUAGES` and `INTERFACE_LANGUAGES` ("Deutsch"): the API serves `/de/` with the same ids (checked: 3,552 resources), so each recipe update downloads it too. Numbers as Portuguese (`1.500`, `12,34`); Tesseract's `deu`; Qt's `qtbase_de`. Every one of the 382 texts drafted in German (*Sie*; yes is `j`, `[J/N]`). **The game's names (owner, 2026-12-09):** the market is the "Verkaufsstand"; the professions from the owner's screenshots: Bergmann, Schuhmacher, Schneider, Holzfäller, Bauer, Alchemist, Bastler, Fischer, Jäger, Juwelier, Schmied, Schnitzer, Werkstoffschmied. The three markets, from the game (owner): "Verkaufsstand für Ausrüstung", "Verkaufsstand für Ressourcen" and "Verkaufsstand für Konsumgüter". A market's name is always put after "für" or "aus", where no German ending changes ("Verkaufsstand für Ressourcen", "Einträge aus Ausrüstung"). The update's summary capitalised its first word with `capitalize()`, which lowered every other letter: German nouns would have been shown in lower case ("Herstellbare ausrüstung"); now only the first letter changes. The "not for sale" notice, from the game (owner): "Dieser Gegenstand steht derzeit nicht zum Verkauf", matched by its part "steht derzeit nicht zum Verkauf" | All tests pass |

**From the owner (2026-12-09):** the "not for sale" and "No offer" texts in English, French and Spanish, and the BUY button in the same place in each. Long titles do not wrap (seen in the game, step d).

### Keeping the window and the terminal alike (D-23) — audit, 2026-12-07

An audit of Phases 9 onwards (owner request) asked whether the window behaves exactly like the terminal. **Before it, only the ranking was held to that, and only partly:** which items, in which group and order. The problems below were confirmed on throwaway data, never on the owner's.

**How it is enforced now:**
- **Shared code:** the window calls what the terminal calls: `Profession.ranking`, `format_price` and `format_kamas`, `missing_inputs`, `parse_price`, `PriceBook`. From Phase 12 on, the options' steps too (Phase 12 b).
- **Tests comparing both:** every value of the ranking against option 2 (26 cases); typing prices against the terminal's rules (saved when confirmed, refused and asked again, empty keeps, nothing thrown away, the clipboard).
- **A rule for each phase:** Phases 12 and 13 are done only when their flows behave as in the terminal; each difference is listed below.

| Finding | Status |
|---|---|
| A save in the window **undid prices the terminal had saved meanwhile**: each save wrote the whole file from the copy loaded when the window opened. Resource prices are shared by every profession on a server | **Fixed** (Phase 11): `PriceBook` reads the file again before each change |
| A **failed save was invisible** (the error went to the console only, which a packaged window lacks) and partial, and the window went on ranking with the unsaved price | **Fixed**: the dialog shows the file, the problem and how to restore a backup; memory follows the file only after a successful write. Errors elsewhere in the window: Phase 16 |
| The window's tests compared **only names and order**: with every number in the table wrong, all of them still passed | **Fixed**: every value compared, 26 cases |
| **Typing prices differed** from the terminal: all prices saved together on Save, nothing saved if one was invalid, Cancel threw them away, no clipboard | **Fixed** (D-23) |
| Options 1, 4 and 5's steps are still in `main.py`: the window would have to write them again, and the two would drift apart | **Fixed**: Phase 12 (b), `app/updates.py` |
| D-22 had no phase; the terminal still reads by automation by default | **The setting: done** (Phase 12 c, menu option 7). The default becomes manual in Phase 16 |
| The window cannot add an item: it lists only items with a saved price, so a new player sees an empty table | Phase 12 (the update covers every recipe in the range) and Phase 13 (choosing items) |
| The window does not update recipes from the API; Phase 13's list did not include it, nor the spelling of typed names | **Fixed** (Phase 13 d): the window runs the terminal's step at start (`app/controllers/recipes.py`). No recipe is typed in the window (Phase 13 c) |
| Retiring the terminal would drop the behaviour it is tested against (`tests/test_flows.py` drives `main.py`) | Phase 13: the flow tests move first |
| No phase packaged the real program. Its data root is the code's folder (D-4): replacing the program to update it would delete a player's prices, and on Windows it may not be writable | Phase 16 |
| Phase 12 runs OCR in a thread, and `PriceBook` is not thread-safe | Phase 12 |
| The shared reading routine (pull request #12) is not yet checked in the game | **Done (owner, 2026-12-07):** price updates in the terminal with automation and the OCR debug output on worked in all three markets (equipment, resources, consumables). Phase 12 (a) is done |
| **Translations:** Qt's extractor (`pyside6-lupdate`) finds 32 texts in the window, but not the seven sort names (passed as a variable), "unknown" in the price cells, the words of the "Missing" column, or error details. Number formats are not planned: an English player typing `1,500` is refused | **Fixed:** texts (Phase 15 e, gettext for every text, checked by a test), numbers (Phase 15 f, typed and shown per language) |
| Out-of-date text: §7's title, the toolkit paragraph, the status of D-16, D-20 and D-22 | **Fixed** in this update |

### Differences from the terminal

Each one needs the owner's approval (D-23); any other difference is a bug. Answers from the owner on 2026-12-07.

| Difference | Status |
|---|---|
| The best item first (the terminal puts it last, next to the prompt) | In the plan since D-16 ("What the window does") |
| ~~A level range typed backwards is accepted and turned around~~ | **Not approved:** now refused as in the terminal. The window shows nothing and says why, with the two levels in red, until the first level is at most the last |
| Item counts in the group headings and in the status bar | Approved |
| Darker colours: the terminal's are made for a dark background | Approved. A light/dark mode switch is planned for later |
| The filters start already chosen (sort Profit, levels 1–200, profession level 200), so a ranking shows as soon as the window opens; the terminal shows nothing until you have answered its three questions (sort, then range or profession level) | Approved |
| The window opens on the first server in `config/config.yaml`; the terminal asks for the server first | Approved |
| The price dialog shows each ingredient's quantity and current price, and marks each price "saved" or "invalid, not saved" | Approved |
| ~~The window does not update recipes from the API at start~~ | **Fixed** (Phase 13 d) |
| A data-file error does not end the window: the log says which file, the problem and how to restore a backup, the file is left as it is, and another server or profession can be chosen. The terminal ends with the same message | **Approved** (owner, 2026-12-09, D-40) |
| During the recipe download, the window logs one line as it starts and one with the outcome; the terminal also prints each step (downloading, building the recipes, saving) | **Approved** (owner, 2026-12-09, D-40) |

### Risks

- **Two programs saving the same file in the same instant** can still lose one price: `PriceBook` reads the file again before each change, but there is no lock.
- **Packaging** is the largest unknown, which is why it comes first: bundling Tesseract and its Portuguese data, the Linux input libraries, the download size, and Windows warnings about an unsigned program.
- **Focus:** the window takes focus when the player clicks it, so an update must give the player time to switch to the game before any input is sent. On one monitor the progress is hidden while the game is in front.
- **Data location:** a packaged program cannot keep data under `<repo>/app/` (D-4). A per-user folder is needed, and existing data must be **copied** to it only with confirmation and a backup (R-6). Phase 16.
- **Configuration:** `config/config.yaml` and `config/local.yaml` need a per-user place too, and the e-mail sender (D-12) depends on a password in each machine's keyring, which other players will not have. Phase 16.

### Open questions (before publishing)

| ID | Question | Proposed default |
|---|---|---|
| D-17 | What do Ankama's current terms say about price-reading automation? **Not checked.** Players could risk their accounts | Read them before publishing, to word the opt-in warning (manual entry by default is decided: D-22) |
| ~~D-18~~ | ~~What happens to e-mail notifications for other players?~~ | **Answered (D-35):** notifications go through ntfy; each player configures their own topic, and nothing is sent without one |
| D-19 | Is the Git history safe to publish (personal data, e-mail addresses on commits)? | Review before making the repository public; any history rewrite needs the owner's explicit approval |
| D-21 | Who writes and checks the English, French and Spanish texts? | Translations reviewed by a speaker before release; the game texts copied from the game itself |

