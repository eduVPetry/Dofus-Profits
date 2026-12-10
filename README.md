# 🪙 Dofus Profits

[![CI](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml/badge.svg)](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.15-blue)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](./LICENSE)

**Dofus Profits** calculates **crafting profit** in *Dofus*: what an item costs to craft at the current resource prices, and what it earns when sold at the market. It has a terminal menu and a desktop window (in development); both give the same results from the same files.

Prices are read from the game's market by automation (mouse, keyboard and OCR) or typed by hand. Recipes come from the public [dofusdu.de](https://api.dofusdu.de) API.

The program speaks English, Portuguese, French, Spanish and German (**Program language**, below; the translations are new, and corrections are welcome). The game may be played in any of the five languages (**Game language**). This README quotes the program's labels and messages as they appear in English.

> A tool for personal use. Automating the game may break *Dofus*'s terms of use; use it at your own risk.

---

## ⚙️ Requirements

- **Python 3.15.** CI tests only 3.15, on Linux and Windows; older versions are not supported.
  - Fedora: the system Python is already 3.15. Also run `sudo dnf install python3-devel gcc`: `evdev` (the keyboard on Linux, used by `pynput`) is compiled when it is installed.
  - Windows: the [python.org](https://www.python.org/downloads/) installer (3.15). If other versions are installed, create the environment with `py -3.15` (below).
- **Tesseract OCR**, to read prices off the screen, with the **model of the game's language** (it reads item names with accents). Portuguese is shown below; for French use `fra`, for Spanish `spa`, for German `deu` (English comes with Tesseract):
  - Fedora: `sudo dnf install tesseract tesseract-langpack-por`
  - Debian/Ubuntu: `sudo apt install tesseract-ocr tesseract-ocr-por`
  - Windows: the [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki) installer; under *Additional language data*, tick **Portuguese** (or French, Spanish, German). Add the installation folder to `PATH`.
  - Without the game language's model, English is used. Accents are ignored when names are compared, but names are read less reliably.
- **Linux: the clipboard.** Install **`xclip`** (Fedora: `sudo dnf install xclip`). On Wayland it is required: the game runs through XWayland and only pastes what is on the X clipboard, so `wl-clipboard` alone is not enough (the name searched for never reaches the game).

Without Tesseract, or without access to the mouse, keyboard and screen, the program still works: prices are typed by hand (see [Automation](#-automation)).

## 📦 Installation

```bash
git clone https://github.com/eduVPetry/Dofus-Profits.git
cd Dofus-Profits

# With uv (recommended on Linux, see below)
uv venv --python 3.15 .venv
uv pip install -r requirements.txt -c constraints.txt --override overrides.txt

# Or with pip
python3 -m venv .venv          # Linux/macOS
py -3.15 -m venv .venv         # Windows
source .venv/bin/activate      # Linux/macOS
.venv\Scripts\activate         # Windows
pip install -r requirements.txt -c constraints.txt
```

The tested versions are pinned in `constraints.txt`.

**Linux with pip:** `pyautogui` still requires `python3-xlib`, an old fork that installs the same `Xlib` package as `python-xlib` (used by `pynput`) and overwrites part of it. Automation then stops working ("module 'Xlib.X' has no attribute …"). uv avoids this with `--override overrides.txt`. pip has no such option; after installing, run:
```bash
pip uninstall -y python3-xlib && pip install --force-reinstall --no-deps -c constraints.txt python-xlib
```
On Windows neither is installed.

## ▶️ Usage

```bash
uv run python main.py          # with uv, without activating the environment
python main.py                 # with the environment activated
```

At start, the recipes are updated from the API (at most once every `api_update_hours`). Without internet, a warning is shown and the local data is used.

**The first start after upgrading** converts your prices: they are now saved by the game's item id instead of the item's name (see [Where the data is kept](#where-the-data-is-kept)). The program explains what it will do and asks before changing anything.

| Option | What it does |
|---|---|
| 1. Update prices and work out profits | Choose items (by name or by level range); the prices that are out of date are read, then cost, profit and ROI are shown |
| 2. See the item ranking | Lists a profession's items, sorted by profit, level, ROI, cost, min(sell, cost), cost/XP or profit/XP |
| 3. See resource prices | Lists the resources, in alphabetical order (ignoring case and accents) or by price |
| 4. Reread item sell prices | **Manual correction**: reads the given items' prices again, even recent ones |
| 5. Reread resource buy prices | Reads the given resources' prices again, even recent ones |
| 6. Choose, add or remove a server | Changes the server. **Add server** asks for its name: letters and digits, with a space or hyphen between words. **Remove server** takes a server off the list, after asking; its prices are **not deleted**: they stay in `data/prices/<server>/` and come back if you add it again. The list is saved for next time |
| 7. Automatic price reading | Turns reading prices from the game on or off (see [Automation](#-automation)). When it is off, every price is typed. The choice is saved for next time |
| 8. Game language | The language you play the game in: Portuguese, English, French, Spanish or German. It is English until you choose another (Portuguese if you used a version from before this choice). Nothing is downloaded: every language's names come with each recipe update. Your prices are kept. The choice is saved for next time. Automatic reading needs that language's Tesseract model (see *Requirements*) |
| 9. Program language | The language of the program's own menus and messages: Portuguese, English, French, Spanish or German, apart from the game's. It is English until you choose another; it changes at once and is saved for next time |
| 10. Settings | **Freshness thresholds**: how many hours an item's sell price, a resource's buy price and the recipes stay recent (the recipes at least 12). **Blacklist**: the names of the game's language whose price is always typed (see [Blacklist](#-blacklist)). **Update the recipes from the API now**, after a game update: at most once every 12 hours, since the API is free and shared by every player. **Restore the default settings**: `config.yaml`'s thresholds and blacklist come back. Everything is saved for next time |
| 11. Quit | Quits |

Item names are typed in square brackets, as the game's language writes them: `[Caracape] [Twiggy Sword]`. Prices accept plain digits (`1500`) or thousands grouped as the program's language or the game's writes them: `1.500` in Portuguese, Spanish and German, `1,500` in English, `1 500` in French. Leave a price empty to skip it. Prices and ROI are shown in the program's language.

Each name typed is looked up in the game's catalogue: as written, or else ignoring case, accents and punctuation (`[twiggy sword]` is Twiggy Sword). A name that is not in it is skipped with a warning. Some items share a name, such as the two cloaks called "Caracape", of levels 60 and 94. The program then keeps those the chosen profession crafts (options 1 and 4) or that some recipe uses (option 5, and the resources of a typed recipe). If several are left, it asks which one, by level and type, with a last choice to skip the name.

**Ctrl+C** during an operation returns to the menu. The prices already obtained stay saved.

### The window (in development)

```bash
uv run python window.py        # with uv
python window.py               # with the environment activated
```

On Linux, the window can also be opened from the application menu and the launcher, and pinned to the taskbar:

```bash
uv run python scripts/install_desktop_entry.py            # adds Dofus Profits to the menu
uv run python scripts/install_desktop_entry.py --remove   # takes it out
```

The entry starts the window with the Python that ran the script, from the repository's folder, so run it again after moving the repository or making the environment again.

The server (with **+** and **−** to add a server or remove the one chosen, as in the terminal's option 6), **Game language**, **Program language** (as in the terminal: every text of the window changes at once) and **Reload** are at the top; below are three tabs, one for each kind of item: **Equipment**, **Consumables** and **Resources**. Every item is on one of them, by the market that sells it (runes count as resources, soul stones as consumables). Each tab chooses its own profession, sort and level range, and its **Profession** list offers only the professions that have items of that kind, with **All professions** when there are several. All of them show item and resource names in brackets, `[Caracape]`, as the terminal does.

Each tab shows the **option 2 ranking** of its kind of item. Choose the profession, the sort and the level range (or your level in the profession, for the XP sorts), and the table updates at once, with **the best item on top**. To sort by **Item, Level, Sell price, Craft cost, Profit or ROI**, click the column's title. The first click puts the best on top (A to Z; the highest level, sell price, profit and ROI; the lowest cost), and another click on the same column reverses the order. The other sorts (min(sell, cost), cost/XP, profit/XP) are in **Sort by**, which is empty while the table is sorted by a column. Choosing the same sort again reverses it, like clicking a column again; the box then shows "(reversed)". The window opens sorted by profit. Items with an incomplete calculation and items of unknown level are in separate groups, as in the terminal.

**Resources** ranks the resources the professions craft (planks, alloys, keys, oils…) and, in a group of their own, lists the **ingredients nobody crafts** with their buy prices, like **option 3**: those of the chosen profession's recipes, or, with **All professions**, every resource of the server. Its **Price** column holds the sell price of what is crafted and the buy price of what is bought. The ingredients follow the **Item**, **Level** and **Price** columns (from A, from the highest level, from the dearest; another click reverses the order), and are listed from A under the other sorts. Alphabetical order ignores case, accents and punctuation, like the search. Ingredients with an unknown level or price are always last. **Show only craftable** hides the ingredients.

**Typing prices:** double-click an item (or select it and click **Edit prices…**) to enter its sell price and the buy price of each ingredient. In the Resources tab, double-click an ingredient bought (or select several and click **Edit prices…**) to enter their buy prices in one form. Both work as in the terminal:

- each price is saved as soon as it is confirmed, with Enter (which moves to the next) or by leaving the field;
- an empty field keeps the current price; prices accept `1500` or thousands grouped as the program's or the game's language writes them (`1.500`, `1,500`, `1 500`);
- an invalid price is refused with a message, and the other prices are not affected;
- closing the dialog saves what was typed but not confirmed;
- the name of the current item or resource goes to the clipboard, to paste into the market's search.

When the dialog closes, the ranking and the resources update. The window and the terminal can be open at the same time: a price saved by one does not undo the other's.

**Update prices…** does **option 1** with what the window shows: the items of the chosen profession and level range (for the XP sorts, the items within reach of your level), after you confirm how many there are. As in the terminal, it goes through the items first, then the ingredients, market by market, and recent prices are kept. In the Resources tab, the ingredients nobody crafts listed there have their buy prices read too, in the same visit to each market.

- The window says which market to open in the game; click **Ready** when it is open, or **Stop**.
- With **Read prices from the game automatically** ticked, reading starts when you click the Dofus window (see [Automation](#-automation)). Unticked, no click or key is sent and you type the prices. It is the same setting as the terminal's option 7, and it is saved.
- The prices to type come in **one list per market**, with a field per item: the blacklisted names and the [names two items share](#-blacklist) (before reading), the items that could not be read (at the end of the market, if you want), or every item when reading is off. Each field copies its name for the market's search; an empty field keeps the current price; closing the list keeps what was typed.
- The progress appears below the table, one line per name, as in the terminal.
- **Stop** stops before the next reading, market or question. Clicking the window during reading also stops it (the game loses the focus), as do F8 and the screen corner. The prices already obtained stay saved. Closing the window during an update stops the update first.
- While the update runs, the rest of the window is locked; at the end, the ranking updates.

**Search:** each tab has a search field that shows only the names containing the text typed, ignoring case, accents and punctuation ("wand" finds "Iron Wand"). It also finds items by their set: the name of a set, or part of it, shows the set's items ("gobball" finds every item of the Gobball Set), and pointing at an item names its set. The sets come with the recipe download, so they show up after the next one (once a day). The search only changes what is shown: **Update prices…** still uses the level range (and, in the Resources tab, every ingredient listed), and an item hidden by the search is neither read again nor edited.

**Reread selected prices** does **options 4 and 5** with what is selected (Ctrl or Shift selects several). It reads the items' sell prices again, and the buy prices of the ingredients bought selected in the Resources tab; **Update selected** reads those ingredients' buy prices too, keeping the recent ones. It reads even recent prices again, as in the terminal, without the ingredients. The rest works as in **Update prices…**: the market to open, the list of names not read, **Stop**. The selection is kept after the update.

**Every item of the profession** also lists the items that have a recipe but no price yet, and in the Resources tab the profession's ingredients without a price; this is the terminal's "choose items by name" in options 1 and 4. Search for the item, select it and click **Update selected** (option 1: its sell price and its ingredients' prices, keeping recent ones) or **Reread selected prices** (option 4). An updated item stays listed, even without a price. Recipes are not typed in the window, so only items with a recipe appear.

At start, the window updates the recipes from the API as the terminal does (at most once every `api_update_hours`). The window is locked and empty until the download ends; without internet, the download's warning appears below the table and the local data is used. Closing the window during the download closes it once the download ends.

The menu bar's **Settings** does **option 10**: **Freshness thresholds…** and **Blacklist…** open one dialog (as the field is typed, the market's names are offered; **Restore defaults** puts `config.yaml`'s values back; nothing is saved before **Save**), and **Update the recipes from the API now** downloads the recipes as at start. While the last download is recent, that entry is off and says how long is left.

Items that share a name are shown with their level, in the tables and in the price dialogs, so you can tell them apart: "Caracape (level 60)" and "Caracape (level 94)".

A damaged data file is explained below the table: the file, the problem and how to restore it from a backup. The file is not changed, and the window stays open: the other professions are still shown, and you can choose another server.

---

## 📐 Pricing rules

- **Sale tax:** 2 % of the sell price, rounded up.
  `profit = (sell − tax) − craft cost`; `ROI = profit / cost × 100`.
- **Craft cost:** the sum of `quantity × price` over the recipe's resources. An ingredient the profession crafts too (a trophy's lesser trophy) counts at the cheaper of its price and its own craft cost; the terminal names the ingredients counted as crafted under the craft cost; the window marks that craft cost with ⚒ and names them when you point at it. Ingredients crafted by another profession count this way only with **All professions**. The price update reads the ingredients' own ingredients for this, and reads an ingredient sold in the items' market while that market is open.
- **Resource, consumable, rune and soul stone prices:** the market shows lots of ×1, ×10, ×100 and ×1000. The **lowest price per unit** among the lots read is used.
- **An unknown price is not zero.** If the sell price, a resource's price or the recipe is missing, the item is shown as **"incomplete calculation"**, with a list of what is missing. No misleading cost, profit or ROI is shown.
  - In option 2, incomplete items are in a separate block ("Incomplete calculation") and stay out of the sorts that depend on the missing value. In the sort by level they appear in their usual place.
  - Items with no known level are in an "Unknown level" block, outside the level filters and sorts.
- **A failed reading (OCR)** is never saved and never replaces a saved price.
- **A price under 10 kamas per unit** (resources, consumables, runes and soul stones): OCR sometimes loses digits ("7.000" read as "7"), so such a price is only accepted if **another lot also gives less than 10 per unit** (a real 6 comes with a ×10 lot near 60). Without that confirmation the reading is **suspicious**: it is not saved, it is not asked for by hand, and the item's calculation is **incomplete** (out of the rankings) until a trusted reading or a typed price. The old price stays in the file but is not used. Under 1 kama per unit, the price counts as 1.
- **Equipment:** the first listing (the cheapest) is used. A one-digit price is treated as a failed reading.
- **The XP sorts (6 and 7)** only consider items up to 24 levels below your level in the profession.

## 🚫 Blacklist

Some names cannot be searched for safely at the market. For example, searching for "Iron" also shows "Iron Wand", and the first result may be the wrong item. The prices of the names on the blacklist **are always typed by hand**. It starts as `blacklists` in `config/config.yaml`; add or remove names in **Settings** (option 10, or the window's menu bar), which keeps your list in `config/state.yaml`. There is one list per game language (`pt`, `en`, `fr`, `es`, `de`), each with `resources`, `equipment`, `consumables`, `runes` and `souls`, since the names OCR misreads differ by language; for now only Portuguese has names. The name is copied to the clipboard to make the search easier.

**Names that two items of the same market share** (a few dozen in each game language, such as the two cloaks called "Caracape", of levels 60 and 94) are typed by hand too, without being on the blacklist: the market's search would show either of them. They are shown with the item's level, so you know which one's price to type.

## ✏️ Option 4: manual correction

Use option 4 when a saved price is wrong. It reads the price of each given item again, even a recent one, and sends no notifications. The program asks you to open the market for each kind of item (equipment, resources, consumables, runes or souls), as the catalogue says: Smithmagic runes, shards, gems, potions, orbs and engravings, and astral and transcendence runes, are sold in the rune market; soul stones in the soul market. If a reading fails, the program says so and **keeps the previous price**. As in options 1 and 5, the prices that could not be read are only asked for **after every item of the market has been read**; the program asks whether you want to type them:
- a positive integer is saved;
- an empty answer keeps the previous price (or leaves the price unknown, if there was none).

If an item has no recipe, options 1 and 4 ask for its resources and quantities and save the recipe. Each resource must be an item of the game's catalogue, typed once; the item's level is the catalogue's. A later API update may replace the recipe.

---

## 🤖 Automation

Automatic price reading is **turned on or off with option 7** of the menu, or with **Read prices from the game automatically** in the window; the choice is saved in `config/state.yaml`. For now it starts **on**; in the first version for players it will start off. When it is off, the program sends no click or key to the game: it says which market to open, copies each name to the clipboard (for the market's search) and asks for the price. Recent prices are still kept in option 1.

With reading on, before sending any click or key, the program:
1. **Checks** that the mouse, keyboard, screen capture, Tesseract and clipboard are available. If something is missing, it lists the problem, **sends nothing** and asks for the prices by hand.
2. **Waits for you to click the Dofus window.** No input is sent to another window, nor to the terminal (even if its title contains "Dofus"). Where the system tells each window's process (Windows; KDE on Wayland), the game is recognised **only by its process** (`Dofus.exe`, `Dofus.x64`): another window with "Dofus" in its title (another terminal, a browser tab) is never taken for the game. If you have already clicked the game when the automation begins, it starts at once.

**To stop it** at any moment:
- press **F8**;
- move the mouse to the **top-left corner** of the screen;
- click **another window**: the game loses the focus.

The clipboard is put back as it was at the end.

| System | Status |
|---|---|
| Windows | **Tested with the game** (Windows 11, 2560 × 1440). The game is recognised by its process, `Dofus.exe`, because the Dofus 3 window's title does not contain "Dofus". F8, the mouse corner and stopping when the focus is lost all worked |
| Linux X11 | Supported: the focused window is found with python-xlib. **Not yet tested with the game** |
| Linux Wayland | The game must run through **XWayland** (on Fedora/KDE it does). X keeps reporting the game as active even while the terminal has the focus, so **on KDE the focus is asked of the window manager (KWin)**. During automation, a small KWin script reports each change of focus and the cursor's position to the program over D-Bus, and it is removed at the end. So the program starts as soon as you click the game and **stops if the game loses the focus**, as on Windows (the game's process is `Dofus.x64`). **On other Wayland desktops** (GNOME and others) there is no way to know which window has the focus or where the cursor is: the program asks for confirmation, gives you 5 seconds to click the game, and stops neither when the focus is lost nor at the mouse corner; use F8. On those desktops the cursor may jump to another spot on the screen at the start of a movement. The mouse and the keyboard are simulated with the kernel's virtual devices (`/dev/uinput`; on Fedora the user already has access), because the mouse simulated through X does not move the real cursor on Wayland. **Price reading tested with the game** on Fedora/KDE; F8 and the mouse corner worked |

Where there is no way to know which window has the focus, the program asks for confirmation and gives you 5 seconds to click the game.

**How the prices are found on the screen.** Leave the market open. The program finds the market's list of results and the price rows by their colour, instead of using fixed screen positions: the game draws its interface at different sizes depending on the system (at 2560 × 1440 with 125 % scaling, it is 1.25 times larger on Windows than on Fedora). After searching, the program waits for the result to appear; if nothing appears within a few seconds, no click is made. If the item opens with the game's notice that it is not for sale at the moment ("This item is not currently for sale" in an English game), that is the reason given and the item's window is closed.

After opening the item, the program **reads the title of the item's window** and checks that it is the name searched for (ignoring case, accents and punctuation): the first result may be another item ("Iron" also finds "Iron Wand"). If the title is another name or cannot be read, the price **is not saved** and the previous price stays. This is a failed reading like the others: options 1, 4 and 5 offer to type it at the end of the market. The line shown says which item was opened.

The size of each lot is read from its own row, so missing lots (for example, no ×1000) do not get in the way. Since a game update, a lot with no sellers shows a "no offer" notice instead of a price and has no buy button. That row is not read, because its text could be mistaken for a price.

Tested with the game on Fedora and on Windows at 2560 × 1440; other resolutions and scalings have not been tested yet.

**Diagnostics.** Set `DOFUS_PROFITS_OCR_DEBUG` to a folder (`export DOFUS_PROFITS_OCR_DEBUG=~/ocr-debug`, or `$env:DOFUS_PROFITS_OCR_DEBUG="C:\ocr-debug"` in PowerShell). For each item read, the program saves the screen capture and the text OCR found. The capture shows the whole screen: do not share it if anything private is on it.

---

## 🔧 Configuration

The files are in `config/`:

| File | Contents | Tracked in Git |
|---|---|---|
| `config.yaml` | Servers (the list you start with), professions, update intervals (`thresholds`), blacklists | Yes. **The program never changes it** |
| `local.yaml` | Your personal settings: the ntfy topic for notifications | No (`.gitignore`) |
| `state.yaml` | Written by the program: the time of the last API update (and of the last attempt), whether prices are read from the game, the game's and the program's languages, and your list of servers, thresholds and blacklists once you change them (from then on, `config.yaml`'s are not used) | No (`.gitignore`) |

The configuration is checked at start. If there is a problem, the program shows the file and the reason, and changes nothing.

### Notifications on your phone (optional)

A price update (option 1, or **Update prices…** in the window) can notify your phone when it has read more than 20 prices in one market, so you can leave the program reading. Notifications go through [ntfy](https://ntfy.sh), which needs no account and no password:

1. Install the ntfy app on your phone (Android or iOS; see [ntfy.sh](https://ntfy.sh)) and subscribe to a topic whose name nobody could guess: anyone who knows it can read your notifications. To make one up:
   ```bash
   python -c "import secrets; print('dofus-profits-' + secrets.token_hex(8))"
   ```
2. Copy `config/local.example.yaml` to `config/local.yaml` and set `topic` to that name. To use your own ntfy server instead of `ntfy.sh`, also set `server` (it must start with `https://`).

Each notification says how many prices were read, kept, not read and suspicious, then whether the program is waiting for you: to type the prices it could not read, or to open the next market in the game. Those that wait for you make the phone alert you. When the update is over, it names the most profitable items instead:

```text
Smith: update finished
Smith resources of levels 1-50: 23 prices read, 4 recent ones kept.
Most profitable:
• Twiggy Sword: 4,650 profit (ROI 1860%)
• Iron Wand: 632 profit (ROI 253%)
1 item with an incomplete calculation.
```

**A reading that stops while you may be away is notified too**, in every update (options 1, 4 and 5, and the window). That happens when the game loses the focus (another window came to the front) or an error stops it; the notification names the market, says how many prices were saved before the stop, and alerts the phone. The error's own text stays on the computer. A stop of your own (F8, the mouse corner, **Stop**, Ctrl+C) sends nothing; clicking another window yourself does, since the program cannot tell it from a window that took the focus.

Without `local.yaml`, nothing is sent. Notifications pass through the ntfy server. A failure to send is shown as a warning and does not stop the program.

### Where the data is kept

The data is in the repository's `data/` folder, whatever folder the program is started from:
- `data/prices/<server>/`: prices, by the game's item id;
- `data/game/`: the item catalogue (each item's name, market, level and type) in every game language, and the recipes, by item id.

To use another folder (with the same layout, `config/` included), set `DOFUS_PROFITS_DATA`:

```bash
DOFUS_PROFITS_DATA=/path/to/data python main.py     # Linux
```
```powershell
$env:DOFUS_PROFITS_DATA = "C:\path\to\data"; python main.py   # Windows (PowerShell)
```

### Backup

```bash
python scripts/backup_data.py                # creates ~/DofusProfits-backups/<date-time>
python scripts/backup_data.py --dest /another/place
python scripts/backup_data.py --help              # how to run it
```

The backup speaks the program language you chose. It copies the prices, recipes, catalogue and settings, checks each file (SHA-256) and never overwrites an existing backup. **Make a backup before updating the program.**

---

## 🩺 Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Error in a data file" at start | A JSON or YAML file is corrupt or has an unexpected format. The message shows the file and the problem. Fix the file or restore it from a backup; the program does not change it |
| "the recipes could not be updated from the API" | No internet, or the API is down. The local data is used; the program tries again at the next start |
| "Automatic price reading is not available" | See the list shown: Tesseract not on the `PATH`, `xclip` not installed (Linux), or a Wayland session without XWayland |
| "the Dofus window did not get the focus" | You did not click the game within 30 s |
| An item with "incomplete calculation" | A price or the recipe is missing. The message says which; use option 1, 4 or 5 |
| "suspicious reading" | A one-digit price that no other lot confirms. Check it in the game. If the price is right and there is only one lot, put the item on the blacklist, or read it again when there are more lots |
| "not found (item opened: …)" | The first search result was another item, or the title was not read. If it always happens with the same name, put it on the blacklist. Long names that wrap onto two lines in the item's window have not been tested yet |
| "the item is not for sale at the moment" or "no offer in any lot" | Nobody is selling the item now. Type a reference price, or read it again later: option 4 for craftable items, option 5 for resources (option 5 saves a **buy** price, even if the name is a piece of equipment) |
| A price read wrong, or "not found" with the item at the market | Use `DOFUS_PROFITS_OCR_DEBUG` (see [Automation](#-automation)) and look at the saved capture |
| No notification arrives | `config/local.yaml` is missing, or its `topic` differs from the one you subscribed to in the app. See the warnings in the terminal |

## ✅ Manual test (before using a new version)

1. Make a backup (`python scripts/backup_data.py`).
2. Start the program and choose the server. Check that the menu appears.
3. **Option 5** with a resource you know, with the resources market open:
   - click the game when asked;
   - compare the price read with the game.
4. Do it again and, in the middle of the reading, move the mouse to the top-left corner:
   - "Automation stopped" should appear;
   - the prices already read stay saved.
5. Do it again with **F8**, and by clicking the terminal during the reading.
6. **Option 4** with an item whose price cannot be read, followed by one that can: the program reads both, and only then asks whether you want to type the missing price.
7. **Option 2**, sorted by profit: incomplete items appear in the separate block.

---

## 🧹 Development

To understand how the code is organized (layers, how a price update runs, the data, a glossary), see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). To contribute (setup, checks, the code's rules, how to send a change), see [`CONTRIBUTING.md`](CONTRIBUTING.md). To report a vulnerability, see [`SECURITY.md`](SECURITY.md).

```bash
uv pip install -r requirements.txt -r dev-requirements.txt -c constraints.txt --override overrides.txt

pytest                 # tests in parallel + coverage (at least 95 %)
ruff check .           # lint
ruff format .          # formatting
mypy --platform linux . # types (strict mode), as on Linux
mypy --platform win32 . # the same, as on Windows (each system's code is only checked this way)
deptry .               # dependencies declared vs. used
python scripts/check_stubs.py  # typings/ vs. the installed libraries
pre-commit install     # ruff and mypy before each commit, pytest before each push
```

The tests never touch real data: each test runs in a temporary folder (`DOFUS_PROFITS_DATA`), and the run fails if any real file was changed.

**Game captures as tests.** Reading an item (`app/services/auto.py`) is tested with a fake screen, mouse, keyboard and clock. To replay a real reading, copy the `.png` and `.txt` pair saved by `DOFUS_PROFITS_OCR_DEBUG` to the folder of its market: `screenshots/replay/equipment/`, `screenshots/replay/resources/`, `screenshots/replay/consumables/`, `screenshots/replay/runes/` or `screenshots/replay/souls/`. `pytest` then runs the whole reading again on the capture, with Tesseract, and checks that it reads what the `.txt` recorded. The `screenshots/` folder is not tracked: the captures show the chat and the character's name.

```text
Dofus-Profits/
├── main.py              # Opens the terminal menu
├── window.py            # Opens the window
├── app/                 # Four packages; each imports only those it may (see tests/test_layers.py)
│   ├── models/              # Data and rules, with no screen or game; imports no other package
│   │   ├── pricing.py       # Price rules: sale tax, unknown prices, an item's valuation
│   │   ├── numbers.py       # Numbers as each language writes them, shown and typed
│   │   ├── ranking.py       # Option 2's sorts (XP formula)
│   │   ├── names.py         # Names compared ignoring case, accents and punctuation (search and order)
│   │   ├── languages.py     # The game languages, and the default
│   │   ├── i18n.py          # The program's language: _() and the translations
│   │   ├── professions.py   # Each profession's item types
│   │   ├── profession.py    # A profession's data on a server, and its ranking
│   │   ├── price_book.py    # Saved prices, by item id (each price written at once)
│   │   ├── dofus_types.py   # The format of the saved records
│   │   ├── game_items.py    # The game's catalogue by item id: name, market, level; how each item is shown
│   │   ├── game_recipes.py  # Every profession's recipes by item id, and their ingredients
│   │   ├── backup.py        # Backups of the data, each file checked
│   │   ├── config.py        # Configuration (config.yaml, local.yaml, state.yaml)
│   │   ├── servers.py       # What makes a server's name, and how it is shown
│   │   ├── io_utils.py      # Safe reading and writing of JSON
│   │   ├── path_utils.py    # Where the data is
│   │   └── clock.py         # The clock (replaced in the tests)
│   ├── services/            # The outside world: the game, the API, notifications, the clipboard; imports only models
│   │   ├── auto.py          # Mouse, keyboard, screen capture and OCR
│   │   ├── automation.py    # Automation safety (focus, F8, the mouse corner)
│   │   ├── market_screen.py # Where the search, the result and the prices are in a capture
│   │   ├── market_reading.py # Text read -> price (lots, suspicious readings)
│   │   ├── desktop.py       # One adapter per system (Windows, X11, KDE on Wayland)
│   │   ├── kwin_focus.py    # The focused window on KDE under Wayland, asked of KWin
│   │   ├── uinput_input.py  # Virtual mouse and keyboard on Wayland (/dev/uinput)
│   │   ├── display_server.py # Detects a Wayland session
│   │   ├── clipboard.py     # The clipboard (xclip on Wayland)
│   │   ├── game_api.py      # Recipes and catalogue from the API
│   │   └── notifier.py      # Notifications on the phone, through ntfy
│   ├── controllers/         # How price updates run; imports models and services
│   │   ├── recipes.py       # The recipe update at start (terminal and window)
│   │   ├── refresh.py       # The price update (the rules of options 1, 4 and 5)
│   │   ├── servers.py       # Adding and removing servers (terminal and window)
│   │   ├── settings.py      # Thresholds and blacklists the player sets (terminal and window)
│   │   ├── updates.py       # The steps of options 1, 4 and 5, market by market (terminal and window)
│   │   └── window_update.py # The window's price update, in the background
│   ├── locale/              # The translations of the program's texts (.po, compiled to .mo)
│   └── views/               # What the user sees: the window and the terminal; imports any of them
│       ├── window.py        # The window (PySide6)
│       ├── market_tab.py    # A window tab: one kind of item, its profession, sort and levels
│       ├── ranking_table.py # The window's ranking table
│       ├── price_dialogs.py # Dialogs for typing prices
│       ├── settings_dialog.py # The window's settings: thresholds and blacklist
│       ├── colors.py        # The window's colours
│       ├── update_log.py    # The window's log of an update, line by line
│       ├── ui.py            # Reading and checking the user's input
│       ├── render.py        # Formatting the terminal's output
│       ├── refresh_cli.py   # Shows an update's progress in the terminal
│       ├── terminal_options.py # The terminal menu's options, and the item a typed name means
│       ├── terminal_settings.py # The terminal menu's Settings
│       └── terminal_update.py  # The terminal's side of price updates
├── config/              # Configuration (see above)
├── data/                # Your data: prices/ and game/ (not tracked; see DOFUS_PROFITS_DATA)
├── docs/                # ARCHITECTURE.md (how the code fits together) and ROADMAP.md (what is still open)
├── packaging/           # A packaging test: a PySide6 window with Tesseract, bundled with PyInstaller
├── scripts/             # backup_data.py (backs up the data), install_desktop_entry.py (the Linux application menu), check_stubs.py (checks typings/), translations.py (updates the translation files)
├── tests/
├── typings/             # Types for libraries with neither their own nor a types-* package: only what the app uses, checked by scripts/check_stubs.py
├── .github/             # CI, the issue forms and the pull request template
├── CONTRIBUTING.md      # How to contribute
└── SECURITY.md          # How to report a vulnerability
```

---

## 📜 License
Distributed under the [GNU GPL v3](./LICENSE).

## 💡 Credits
Developed by **Eduardo Petry**, BSc in Computer Science (UFSC).
Inspired by the economy of the *Dofus* universe.
