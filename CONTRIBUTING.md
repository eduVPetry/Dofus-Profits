# Contributing to Dofus Profits

Thank you for helping. This guide covers setting up, the checks a change must pass, and the rules the code follows. For how the code fits together, read [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) first: it describes the packages, how a price update runs, where the data lives, and the game's terms.

The [README](README.md), the code, comments, commit messages and the documents for contributors are in English, and they quote the interface as it appears in English. Identifiers are English too, including the names in the data and settings (`smith`, `resources`). The interface's texts are written in the code in English and translated into Portuguese, French, Spanish and German; see [Languages](docs/ARCHITECTURE.md#languages).

Everyone taking part, in issues, pull requests and reviews, follows the [code of conduct](CODE_OF_CONDUCT.md).

## Setting up

You need Python 3.15. On Linux, `evdev` is compiled when it is installed, so you also need the Python headers and a C compiler. On Fedora, that is `sudo dnf install python3-devel gcc`. The README's *Requirements* section lists Tesseract and `xclip`. You only need them to read prices from the game; the tests run without them.

```bash
git clone https://github.com/eduVPetry/Dofus-Profits.git
cd Dofus-Profits
uv venv --python 3.15 .venv
uv pip install -r requirements.txt -r dev-requirements.txt -c constraints.txt --override overrides.txt
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pre-commit install              # ruff, mypy, deptry and the stub check before each commit, pytest before each push
```

Use [uv](https://docs.astral.sh/uv/), as CI does. `constraints.txt` pins every version CI tests, with the hashes of its files. `overrides.txt` keeps out `python3-xlib`, an old fork that pyautogui still requires on Linux and that breaks `python-xlib`. pip cannot skip it; the README explains how to install with pip.

## Running it without game data

A fresh checkout has the shared settings (`config/config.yaml`) but no prices, recipes or catalogue.

- **The window** (`python window.py`) downloads the recipes and the catalogue from the API when it starts, with its tables empty until the download ends. Without a network connection it says so and carries on with what is on disk.
- **Prices** come from the game, or are typed. With *Read prices from the game automatically* unticked (the default), every price is typed, and nothing is sent to the game. You can try every feature this way without the game.

The data goes to `data/` in the repository, which git ignores. To keep a separate set, set `DOFUS_PROFITS_DATA` to another folder, with a copy of `config/config.yaml` in its `config/` subfolder:

```bash
mkdir -p ~/dofus-profits-sandbox/config
cp config/config.yaml ~/dofus-profits-sandbox/config/
DOFUS_PROFITS_DATA=~/dofus-profits-sandbox python window.py
```

## Where to start

Four files, read in this order, show how the program works:

1. `app/models/pricing.py`: the money rules, as plain functions.
2. `app/models/profession.py`: a profession's items, recipes and prices, and their ranking.
3. `app/controllers/refresh.py`: how one market's prices are kept, read or typed.
4. `app/views/window.py`: the window, which puts the parts together.

The tests beside each, such as `tests/models/test_pricing.py`, show how it is used. Common changes, and the files they touch:

- **A translation:** correct it in `app/locale/<language>/LC_MESSAGES/dofus_profits.po`, then run `python scripts/translations.py`.
- **A sort:** add it to `SORTS` in `app/models/ranking.py`, and the window's *Sort by* box offers it. For a sort chosen by clicking a column's title, add it to `SORT_COLUMNS` in `app/views/ranking_table.py` too, and to `COLUMN_ONLY_SORTS` instead of `SORTS` if the box should not offer it.
- **A setting:** follow an existing one, such as `sale_tax_percent`, with `git grep sale_tax_percent`. It is read and saved in `app/models/config.py`, checked in `app/controllers/settings.py`, and shown by `app/views/settings_dialog.py` and `settings_choice.py`. How the program looks and which languages it uses go in View > Preferences; the rules for the data, the notifications and the reading from the game go in Settings.
- **Something in the window:** read [`docs/DESIGN.md`](docs/DESIGN.md) first.

## Checks

CI runs all of them: the tests and the stub check on Linux and on Windows, the rest on Linux. A pull request is merged only when they all pass.

```bash
pytest                          # the tests in parallel, with coverage (the run fails below 95 %)
ruff check .                    # lint, including a docstring on every public name
ruff format .                   # formatting
mypy --platform linux .         # strict types, as on Linux
mypy --platform win32 .         # and as on Windows: each system's code is only checked this way
deptry .                        # the dependencies declared match the imports
python scripts/check_stubs.py   # the hand-written types in typings/ match the libraries
python scripts/translations.py  # after changing an interface text: the translation files follow
```

`pytest` runs one worker per CPU (pytest-xdist). For a single file or test, `pytest -n0 --no-cov tests/models/test_game_items.py` is quicker: starting the workers takes about a second.

`mutmut run` (mutation testing) is not part of CI. It is worth running on a change to pricing, ranking or market reading: it checks that the tests would notice a broken rule. It mutates only the critical code, listed in `only_mutate` in `pyproject.toml` (about 7 minutes); empty that list for a run on the whole of `app/`.

## Updating dependencies

Dependabot opens two pull requests a week when there are updates (`.github/dependabot.yml`): one for the Python packages, with ruff's version in `.pre-commit-config.yaml`, and one for the GitHub Actions. It changes each version and its hashes in `constraints.txt` without checking that the packages still accept each other's versions. If CI cannot install them, regenerate the file on that branch as below. If Qt changed, update `THIRD_PARTY_NOTICES.md` on that branch too.

To update by hand instead:

`python scripts/check_updates.py` lists the newer versions of the packages pinned in `constraints.txt`, and changes nothing. The pre-push hook runs it once a week; it never stops a push. It does not say which updates fix a vulnerability.

`pip-audit` does: `.github/workflows/audit.yml` runs it on the pinned versions every day, and on a pull request that changes them. It fails on a known vulnerability and gives the version that fixes it, if there is one. If none does, and the vulnerability does not affect this project, add `--ignore-vuln <ID>` there with a comment saying why.

To apply them, run the *Regenerate* command at the top of `constraints.txt` with `--upgrade` added (or `--upgrade-package <name>` for a single one), and put the file's first three lines back, as uv removes them. Install the new versions with the *Install* command below it, then run the checks. If ruff changed, give its version to `.pre-commit-config.yaml` too; if Qt did, update `THIRD_PARTY_NOTICES.md`. The tests fail if either is forgotten.

## Rules the code follows

- **Four layers, one direction.** `app/models` imports no other package of the app; `app/services` imports only models; `app/controllers` imports models and services; `app/views` may import any of them. `tests/test_layers.py` fails on an import that goes the other way. See [Layers](docs/ARCHITECTURE.md#layers).
- **Comments say why, in plain words.** Write the reason itself, not a decision code (`D-8`), a phase, a menu number, who decided or when. `tests/test_tooling.py` fails on those. The history lives in the Git log and the pull requests. See [Comments](docs/ARCHITECTURE.md#comments).
- **Docstrings** on every public module, class, method and function; ruff checks them. Test functions need none: their names say what they check.
- **Interface texts in English, through `_()`** (`app/models/i18n.py`), in the window and the shared code alike: `_("Price: {price}").format(price=...)`, never an f-string, so the whole sentence is translated. A constant is marked with `N_()` and shown with `_()`. Then run `python scripts/translations.py`: it adds the text to every other language's `.po` file, empty: write its Portuguese, French, Spanish and German there and run the script again. A test fails on a text the player reads that is not marked, on a text left untranslated, on a placeholder a translation renames, and on files out of step.
- **A new module gets a line** in the [module tables](docs/ARCHITECTURE.md#modules) of `docs/ARCHITECTURE.md`; a test fails without it.
- **LF line endings** in every file. `.gitattributes` handles it, and a test checks it.
- **The price rules** are in `app/models/pricing.py`. An unknown price is `None`, never 0, and a calculation that lacks a price is incomplete rather than partly computed. See [Pricing rules](docs/ARCHITECTURE.md#pricing-rules).
- **Automated input stays inside an automation session.** Every click and key goes through a checkpoint, so the stop key (F8 by default), the mouse in the top-left corner, or the game losing the focus stops it. See [Automation safety](docs/ARCHITECTURE.md#automation-safety). Reading from the game is the player's choice, since automating the game client may break the game's terms of service.

## Tests

- **Tests never touch real data.** Each test runs in its own temporary folder (`tests/conftest.py`; `tests/isolation.py` protects the real data before the first test starts), and the run fails if anything under the real `data/` or `config/` changed. Keep it that way: never point a test at the repository's own folders. A script of your own that tries the program out needs the same: put `import isolation` (or `import fakes`) before the program's imports, or set `DOFUS_PROFITS_DATA`.
- **The game is faked.** `tests/fakes.py` gives the tests a fake market, a fake desktop and a fake clock, and writes the data files by item name. The window's tests drive the real Qt widgets off-screen; `tests/window_harness.py` and `tests/update_harness.py` open the window, act on it and read what it shows, and the fixtures in `tests/views/conftest.py` keep them away from your clipboard and your phone.
- **Real captures**, when you have them, can be replayed through the whole reading path. Copy the `.png` and `.txt` pair saved by `DOFUS_PROFITS_OCR_DEBUG` to the folder of its market in `screenshots/replay/`: `equipment/`, `resources/`, `consumables/`, `runes/`, `souls/` or `creatures/`. `pytest` then reads the capture again, with Tesseract, and checks that it gets what the `.txt` recorded. Captures show the player's chat and character, so `screenshots/` is git-ignored. Never commit them.
- **A module's tests go in the file named after it**, in the folder of its layer: those of `app/views/menus.py` are in `tests/views/test_menus.py`. When one file gets too long, split it by topic (`test_market_tab_sorting.py`). A module split out of another takes its tests along.
- A bug fix comes with a test that fails without it.

## Sending a change

1. For anything beyond a small fix, open an issue first to agree on what to do. This matters most for a new behaviour.
2. Work on a branch, one change per pull request.
3. Keep unrelated formatting and renames out of it, so the diff shows only the change.
4. Run the checks above.
5. Fill in the pull request template: what changed, why, and how you checked it.

**Never commit** prices, recipes, game captures, `config/local.yaml`, `config/state.yaml`, ntfy topics, e-mail addresses, passwords or other credentials. `.gitignore` covers the usual places; look at `git status` before each commit.

## Packages and releases

The packages players download are built by GitHub Actions from a pushed tag, not by hand. How to build one yourself, and how a release is made, is in [`packaging/README.md`](packaging/README.md).

## Reporting a bug

For a vulnerability, do not open an issue: follow [`SECURITY.md`](SECURITY.md).

Use the bug report template. Say which version (the release, or the commit if you run the source code), which system and desktop, and whether prices are read from the game. If a price was read wrong, the capture saved with `DOFUS_PROFITS_OCR_DEBUG` (see the README's [Automation](README.md#-automation)) shows what the program saw. Crop out the chat and your character's name before attaching it.

## Licence

Dofus Profits is distributed under the [GNU GPL v3](LICENSE). By contributing, you agree that your contribution is distributed under the same licence.
