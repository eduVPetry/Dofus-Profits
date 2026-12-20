# 🪙 Dofus Profits

[![CI](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml/badge.svg)](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.15-blue)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](./LICENSE)

**Dofus Profits** calculates **manufacturing profit** in *Dofus*: what an item costs to manufacture at the current resource prices, and what it earns when sold at the market, in a desktop window.

Prices are typed by hand or, if you turn it on, read from the game's market by automation (mouse, keyboard and OCR). Recipes come from the public [dofusdu.de](https://api.dofusdu.de) API.

The program speaks English, Portuguese, French, Spanish and German (**Program language**, in **View > Preferences**; the translations are new, and corrections are welcome). The game may be played in any of the five languages (**Game language**). This README quotes the program's labels and messages as they appear in English.

> [!WARNING]
> **Automation may go against Ankama's terms of service**, and could lead to action against your account. It is **off by default**: the program sends clicks and keys to the game only if you turn on **Read prices from the game automatically**. If you do, **you use it at your own risk**.
>
> **You don't need it to use the program.** With automation off, you type the prices yourself, and no click or key is sent to the game.
>
> Dofus Profits is a fan project, not affiliated with or endorsed by Ankama.

---

## ⬇️ Download

For players: no Python or Tesseract needed. From the latest release on the [Releases page](https://github.com/eduVPetry/Dofus-Profits/releases), download the file for your system, extract the whole folder and open the program in it:

- **Windows:** `DofusProfits-windows.zip`, then `DofusProfits.exe`.
- **Linux:** `DofusProfits-linux.tar.xz`, then `DofusProfits`. It needs glibc 2.36 or newer (Debian 12, Ubuntu 23.04, Fedora 37; not Ubuntu 22.04), and `xclip` to copy names to the clipboard.

The first start downloads the recipes, so it needs the internet. On Windows, a warning about an unknown publisher may appear: the program has no Windows code signature.

The `-sources.tar` files are the source code of libraries the program uses; you don't need them to use it. Nor do you need `provenance.sigstore.json`, the signed proof of which commit the files were built from; to check a download with it, see [Provenance](packaging/README.md#provenance).

When a newer version is published, **Download version …** appears in the menu bar and opens its page. For that, the program asks GitHub for the latest version's number each time it starts; it sends nothing about you, and downloads or installs nothing by itself. Version 1.0.1 and earlier do not have this.

**To update,** replace the whole folder with the new version's. Your prices and settings are kept [in another folder](#where-the-data-is-kept).

To run the program from its source code instead, follow the next two sections.

## ⚙️ Requirements

- **Python 3.15.** CI tests only 3.15, on Linux and Windows; older versions are not supported.
  - macOS is not supported: the program is not tested there. Started from the source code it may work with prices typed by hand, but it does not read them from the game.
  - Fedora: the system Python is already 3.15. Also run `sudo dnf install python3-devel gcc`: `evdev` (the keyboard on Linux, used by `pynput`) is compiled when it is installed.
  - Windows: the [python.org](https://www.python.org/downloads/) installer (3.15). If other versions are installed, create the environment with `py -3.15` (below).
- **Tesseract OCR** (the packaged program brings its own), only to read prices off the screen, with the **model of the game's language** (it reads item names with accents). Portuguese is shown below; for French use `fra`, for Spanish `spa`, for German `deu` (English comes with Tesseract):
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
python3 -m venv .venv          # Linux
py -3.15 -m venv .venv         # Windows
source .venv/bin/activate      # Linux
.venv\Scripts\activate         # Windows
pip install -r requirements.txt -c constraints.txt    # Windows
pip install --no-deps -r constraints.txt               # Linux (see below)
```

The tested versions are pinned in `constraints.txt`, with the hashes of their files: a download that does not match is refused.

**Linux with pip:** `pyautogui` still requires `python3-xlib`, an old fork that installs the same `Xlib` package as `python-xlib` (used by `pynput`) and overwrites part of it. Automation then stops working ("module 'Xlib.X' has no attribute …"). uv avoids this with `--override overrides.txt`. pip has no such option, so on Linux it installs exactly what `constraints.txt` lists, which leaves `python3-xlib` out but adds the development tools. On Windows neither is installed.

## ▶️ Usage

```bash
uv run python window.py        # with uv, without activating the environment
python window.py               # with the environment activated
```

On Linux, the window can also be opened from the application menu and the launcher, and pinned to the taskbar:

```bash
uv run python scripts/install_desktop_entry.py            # adds Dofus Profits to the menu
uv run python scripts/install_desktop_entry.py --remove   # takes it out
```

The entry starts the window with the Python that ran the script, from the repository's folder, so run it again after moving the repository or making the environment again.

The packaged program does it itself: tick **View > Show in the application menu**. Linux programs cannot carry an icon, so the file manager shows a plain one for `DofusProfits`; the menu and the taskbar show the program's. After moving the program's folder, tick it again.

The server (with **+** and **−** to add a server or remove the one chosen) is at the top; below are three tabs, one for each kind of item: **Equipment**, **Consumables** and **Resources**. Every item is on one of them, by the market that sells it (runes count as resources, soul stones and everything from the creature market as consumables). Each tab chooses its own profession, sort and level range, and its **Profession** list offers only the professions that have items of that kind, in alphabetical order, with **All professions** last when there are several. All of them show item and resource names in brackets, `[Caracape]`.

- **Server:** **+** asks for a new server's name: letters and digits, with a space or hyphen between words. **−** takes the chosen server off the list, after asking; its prices are **not deleted**: they stay in `data/prices/<server>/` and come back if you add it again. The list is saved for next time.
- **Game language** (in **View > Preferences**): the language you play the game in: Portuguese, English, French, Spanish or German. It is English until you choose another. The item names in that language are downloaded when you choose it, which takes a few seconds and needs the internet; without it, the language stays as it was. Your prices are kept. The choice is saved for next time. Automatic reading needs that language's Tesseract model: the packaged program brings all five, and from the source code you install it (see *Requirements*).
- **Program language** (in **View > Preferences**): the language of the program's own texts, apart from the game's. It is English until you choose another; every text of the window changes when you click **Save**, and the choice is saved for next time.

The window remembers its size and place, and each tab's profession, sort and level range, for next time. (On Wayland, the desktop chooses where the window opens.)

Each tab ranks its kind of item. Choose the profession, the sort and the level range (or your level in the profession, for the XP sorts), and the table updates at once, with **the best item on top**. To sort by **Item, Level, Price, Manufacturing cost, Profit, ROI or either Age**, click the column's title. The first click puts the best on top (A to Z; the highest level, price, profit and ROI; the lowest cost; the oldest price, the one to update), and another click on the same column reverses the order. The other sorts (min(price, cost), cost/XP, profit/XP) are in **Sort by**, which is empty while the table is sorted by a column. Choosing the same sort again reverses it, like clicking a column again; the box then shows "(reversed)". The first time, the window opens sorted by profit. Items with an incomplete calculation and items of unknown level are in separate groups.

Profits are only as good as the prices behind them, so an **Age** column follows **Price** and **Manufacturing cost**: how long ago the price was read or typed, and how old the oldest ingredient price in the cost is. An age past your threshold (**Settings > Freshness thresholds…**) is darker and bolder than a recent one. Point at an age to see the date and, for a cost, which ingredient has the oldest price.

**Resources** ranks the resources the professions manufacture (planks, alloys, keys, oils…) and, in a group of their own, lists the **ingredients nobody manufactures** with their prices: those of the chosen profession's recipes, or, with **All professions**, every resource of the server. Its **Price** column holds the price of what is manufactured and of what is bought. The ingredients follow the **Item**, **Level**, **Price** and the price's **Age** columns (from A, from the highest level, from the dearest, from the oldest; another click reverses the order), and are listed from A under the other sorts. Alphabetical order ignores case, accents and punctuation, like the search. Ingredients with an unknown level or price are always last. **Show only manufacturable** hides the ingredients.

**Typing prices:** double-click an item (or select it and click **Edit prices…**) to enter its price and the price of each ingredient. In the Resources tab, double-click an ingredient bought (or select several and click **Edit prices…**) to enter their prices in one form. In both:

- each price is saved as soon as it is confirmed, with Enter (which moves to the next) or by leaving the field;
- an empty field keeps the current price; prices accept `1500` or thousands grouped as the program's or the game's language writes them (`1.500`, `1,500`, `1 500`);
- an invalid price is refused with a message, and the other prices are not affected;
- closing the dialog saves what was typed but not confirmed;
- the name of the current item or resource goes to the clipboard, to paste into the market's search.

When the dialog closes, the ranking and the resources update.

**Update prices…** updates the prices that are out of date, for what the window shows: the items of the chosen profession and level range (for the XP sorts, the items within reach of your level), after you confirm how many there are. It goes through the items first, then the ingredients, market by market, and recent prices read from the game are kept. A price you type (a [name two items share](#-names-two-items-share), or every price with reading off) is always asked, even a recent one: an empty field keeps it. In the Resources tab, the ingredients nobody manufactures listed there have their prices updated too, in the same visit to each market.

- The window says which market to open in the game; click **Ready** when it is open, or **Stop**.
- With **Read prices from the game automatically** unticked, as it is at first, no click or key is sent and you type the prices. Ticked, reading starts when you click the Dofus window (see [Automation](#-automation)). The choice is saved for next time.
- The prices to type come in **one list per market**, with a field per item: the [names two items share](#-names-two-items-share) (before reading), the items that could not be read (at the end of the market, if you want), or every item when reading is off. Each field copies its name for the market's search; an empty field keeps the current price; each price is saved when you press Enter or move to another field, and closing the list keeps what was typed.
- While it runs, a progress bar below the table says how many names of the market are done, which one is being read and, after some ten seconds, about how long is left in that market; the log under it has one line per name.
- **Stop** stops before the next reading, market or question. Clicking the window during reading also stops it (the game loses the focus), as do F8 (or the stop key you chose) and the screen corner. The prices already obtained stay saved. Closing the window during an update stops the update first.
- While the update runs, the rest of the window is locked; at the end, the ranking updates.

**Search:** each tab has a search field that shows only the names containing the text typed, ignoring case, accents and punctuation ("wand" finds "Iron Wand"). It also finds items by their set: the name of a set, or part of it, shows the set's items ("gobball" finds every item of the Gobball Set), and pointing at an item names its set. The sets come with the recipe download, so they show up after the next one (once a day). The search only changes what is shown: **Update prices…** still uses the level range (and, in the Resources tab, every ingredient listed), and an item hidden by the search is neither read again nor edited.

**Update selected** does the same for what is selected (Ctrl or Shift selects several): the items' prices, then their ingredients' prices, with those of the ingredients bought selected in the Resources tab. The rest works as in **Update prices…**: recent prices read from the game kept, the market to open, the list of names not read, **Stop**. The selection is kept after the update.

**Every item of the profession** also lists the items that have a recipe but no price yet, and in the Resources tab the profession's ingredients without a price; to update an item by name. Search for the item, select it and click **Update selected** (its price and its ingredients' prices, keeping recent ones). An updated item stays listed, even without a price. Recipes are not typed in the window, so only items with a recipe appear.

At start, the window updates the recipes from the API (at most once every `api_update_hours`, or at once when a new version adds a profession). The window is locked and empty until the download ends; without internet, the download's warning appears below the table and the local data is used. Closing the window during the download closes it once the download ends.

The menu bar's **Settings**: **Freshness thresholds…** (how many hours an item's price, a resource's price and the recipes stay recent; the recipes at least 12) **Notifications…** (see [Notifications on your phone](#notifications-on-your-phone-optional)) **Sale tax…** (the tax the profits are computed with, 2 % by default) **XP sorts…** (how many levels below yours the XP sorts reach, 24 by default) and **Reading from the game…** (the key that stops the reading, F8 by default, any of F1 to F12; and the longest waits for the search results, 7 s, and for an item's price window, 6 s, each 1 to 30 s: raise them on a slow computer or connection) open one dialog (**Restore defaults** puts `config.yaml`'s thresholds, the game's tax, the 24-level window, the F8 key and the usual waits back; nothing is saved before **Save**), and **Update the recipes from the API now** downloads the recipes as at start, after a game update: at most once every 12 hours, since the API is free and shared by every player. While the last download is recent, that entry is off and says how long is left.

The menu bar's **View**: **Theme** (light, dark or as the system is), a quick switch, and **Preferences…** (**Ctrl+,**; **Cmd+,** on macOS), with the **Theme** (shown as you choose it, and put back on **Cancel**), the **Font size** of the window's text, from 80% to 160%, the **Program language** and the **Game language**. **Restore defaults** puts the theme and the size back, not the languages; apart from the theme's preview, nothing changes before **Save**. All are kept in `config/state.yaml` for the next runs. At large sizes the rows of choices wrap onto more lines. Preferences is locked while prices are updated. The Linux package also has **Show in the application menu** here.

The menu bar's **Help > Tips…** gathers advice for players; see [Tips](#-tips).

Items that share a name are shown with their level, in the tables and in the price dialogs, so you can tell them apart: "Caracape (level 60)" and "Caracape (level 94)".

A damaged data file is explained below the table: the file, the problem and what to do about it. The file is not changed, and the window stays open: the other professions are still shown, and you can choose another server.

---

## 🧭 Tips

Also in the window, in **Help > Tips…**.

- Prioritize items with an ROI of at least 100%.
- Always check in the game how many sales the item had in the last 30 days: do not craft items that no longer sell.
- When leveling a manufacturing profession, sort by the lowest **Manufacturing cost/XP** or the highest **Profit/XP**.
- When choosing items to level a smithmagic profession, sort by **min(Price, Manufacturing cost)**.
- Freshness thresholds set too high (**Settings > Freshness thresholds…**) make the profits unreliable: they are computed from prices that are too old.
- Shortcuts: **Ctrl+F** searches, **Ctrl+R** updates the prices, **Ctrl+Shift+R** updates what is selected, **Enter** edits the prices of the selected item, **Ctrl+1** to **Ctrl+3** change tabs and **Ctrl+L** shows the log.
- Enjoy a cup of coffee while you wait for your results.

---

## 📐 Pricing rules

- **Sale tax:** 2 % of the price, rounded up. If the game changes it, set the new one in **Settings > Sale tax…** (a whole percentage).
  `profit = (price − tax) − manufacturing cost`; `ROI = profit / cost × 100`.
- **Manufacturing cost:** the sum of `quantity × price` over the recipe's resources. With **Update the ingredients of ingredients** on, an ingredient that any profession manufactures (a trophy's lesser trophy, a smith's plank) counts at the cheaper of its price and its own manufacturing cost, and so on down every recipe, whether you chose one profession or **All professions**; the window marks that manufacturing cost with a hammer and names those ingredients when you point at it. The price update then reads the ingredients' own ingredients too. With the switch off, every ingredient counts at its price, and only the recipes' own ingredients are read. The switch is not saved: at start, and whenever you turn **Read prices from the game automatically** on or off, it goes back to on when prices are read from the game and off when you type them. The price update reads an ingredient sold in the items' market while that market is open. An item sells for what it costs to buy, so the price read or typed for an ingredient that any profession manufactures is saved as its price too, in that profession's prices, whether manufacturing it is cheaper or not.
- **Resource, consumable, rune, soul stone and creature market prices:** (except pets and mounts, which are sold one by one and read like equipment) the market shows lots of ×1, ×10, ×100 and ×1000. The **lowest price per unit** among the lots read is used: rounded up when you buy, so manufacturing never looks cheaper than it is, and to the nearest kama when you sell.
- **An unknown price is not zero.** If the item's price, a resource's price or the recipe is missing, the item is shown as **"incomplete calculation"**, with a list of what is missing. No misleading cost, profit or ROI is shown.
  - In the ranking, incomplete items are in a separate group ("Incomplete calculation") and stay out of the sorts that depend on the missing value. In the sort by level they appear in their usual place.
  - Items with no known level are in an "Unknown level" group, outside the level filters and sorts.
- **A failed reading (OCR)** is never saved and never replaces a saved price.
- **A price under 10 kamas per unit** (everything sold in lots): OCR sometimes loses digits ("7.000" read as "7"), so such a price is only accepted if **another lot also gives less than 10 per unit** (a real 6 comes with a ×10 lot near 60). Without that confirmation the reading is **suspicious**: it is not saved, it is not asked for by hand, and the item's calculation is **incomplete** (out of the rankings) until a trusted reading or a typed price. The old price stays in the file but is not used. Under 1 kama per unit, the price counts as 1.
- **Other suspicious readings**, treated the same way: the cheapest lot is at least **5 times cheaper** per unit than the next one (unless both are under 10), a lot size is read twice, or the price is at least **10 times below the saved one**. If such a price is real, type it.
- **Equipment:** the first listing (the cheapest) is used. A one-digit price is treated as a failed reading.
- **The XP sorts (cost/XP and profit/XP)** only consider items up to 24 levels below your level in the profession. You can set another number of levels (0 to 100) in **Settings > XP sorts…**.

## 👥 Names two items share

When the market's search shows another item first (searching for "Iron" also shows "Iron Wand"), the reading sees that the item opened is not the one searched for, and offers its price for typing at the end of the market ("not found (item opened: …)").

**Names that two items of the same market share** (a few dozen in each game language, such as the two cloaks called "Caracape", of levels 60 and 94) cannot be told apart that way: the market's search would show either of them. Their prices are **always typed by hand**, before the market is read. They are shown with the item's level, so you know which one's price to type, and the name is copied to the clipboard to make the search easier.

## ✏️ Manual correction

When a saved price is wrong, type the right one with **Edit prices…** (or double-click the row). To type many prices again, turn **Read prices from the game automatically** off and run **Update prices…** or **Update selected**: every price you type is asked, even a recent one, and an empty field keeps it.

During an update, the program asks you to open the market for each kind of item (equipment, resources, consumables, runes, souls or creatures), as the catalogue says: Smithmagic runes, shards, gems, potions, orbs and engravings, astral and transcendence runes, and dracorunes and their fragments, are sold in the rune market; soul stones in the soul market; capturing nets, pets, petsmounts, mounts (dragoturkeys, rhineetles, seemyools and tamed mounts), mount potions, pet food, makinas and paddock fuels in the creature market. If a reading fails, the program says so and **keeps the previous price**. The prices that could not be read are only asked for **after every item of the market has been read**, in one list you may fill in or close:
- a positive integer is saved;
- an empty field keeps the previous price (or leaves the price unknown, if there was none).

---

## 🤖 Automation

Automatic price reading is **turned on or off with Read prices from the game automatically** in the window; the choice is saved in `config/state.yaml`. It starts **off**, and prices are read from the game only once you turn it on. When it is off, the program sends no click or key to the game: it says which market to open, copies each name to the clipboard (for the market's search) and asks for the price. Every price is asked then, even a recent one: an empty field keeps it.

With reading on, before sending any click or key, the program:
1. **Checks** that the mouse, keyboard, screen capture, Tesseract and clipboard are available. If something is missing, it lists the problem, **sends nothing** and asks for the prices by hand.
2. **Waits for you to click the Dofus window.** No input is sent to another window, nor to the program's own (even though its title contains "Dofus"). On Windows and Linux, the game is recognised **only by its process** (`Dofus.exe`, `Dofus.x64`): another window with "Dofus" in its title (a terminal, a browser tab) is never taken for the game, and a window whose process is unknown is not either. If you have already clicked the game when the automation begins, it starts at once.

**To stop it** at any moment:
- press **F8**, or the key chosen in **Settings > Reading from the game**;
- move the mouse to the **top-left corner** of the screen;
- click **another window**: the game loses the focus.

The clipboard is put back as it was at the end.

| System | Status |
|---|---|
| Windows | **Tested with the game** (Windows 11, 2560 × 1440). The game is recognised by its process, `Dofus.exe`, because the Dofus 3 window's title does not contain "Dofus". F8, the mouse corner and stopping when the focus is lost all worked |
| Linux X11 | Supported: the focused window is found with python-xlib. **Not yet tested with the game** |
| Linux Wayland | The game must run through **XWayland** (on Fedora/KDE it does). X keeps reporting the game as active even while a native Wayland window has the focus, so **on KDE the focus is asked of the window manager (KWin)**. During automation, a small KWin script reports each change of focus and the cursor's position to the program over D-Bus, and it is removed at the end. So the program starts as soon as you click the game and **stops if the game loses the focus**, as on Windows (the game's process is `Dofus.x64`). **On GNOME** the focus is asked of X, after checking that X notices when a Wayland window has it: click the game only when the program asks, or the check fails and nothing is sent. F8 and losing the focus stop the reading; the mouse corner does not. **Not yet tested on GNOME.** **On other Wayland desktops** the focus cannot be checked, so the program sends nothing and asks you to type the prices. On GNOME the cursor may jump to another spot on the screen at the start of a movement. The mouse and the keyboard are simulated with the kernel's virtual devices (`/dev/uinput`; on Fedora the user already has access), because the mouse simulated through X does not move the real cursor on Wayland. **Price reading tested with the game** on Fedora/KDE; F8 and the mouse corner worked |
| macOS | **Not supported**: the program sends nothing and asks you to type the prices |

**How the prices are found on the screen.** Leave the market open. The program finds the market's list of results and the price rows by their colour, instead of using fixed screen positions: the game draws its interface at different sizes depending on the system (at 2560 × 1440 with 125 % scaling, it is 1.25 times larger on Windows than on Fedora). After searching, the program waits for the result to appear; if nothing appears within a few seconds, no click is made. If the item opens with the game's notice that it is not for sale at the moment ("This item is not currently for sale" in an English game), that is the reason given and the item's window is closed.

After opening the item, the program **reads the title of the item's window** and checks that it is the name searched for (ignoring case, accents and punctuation): the first result may be another item ("Iron" also finds "Iron Wand"). If the title is another name or cannot be read, the price **is not saved** and the previous price stays. This is a failed reading like the others: every update offers to type it at the end of the market. The line shown says which item was opened.

The size of each lot is read from its own row, so missing lots (for example, no ×1000) do not get in the way. Since a game update, a lot with no sellers shows a "no offer" notice instead of a price and has no buy button. That row is not read, because its text could be mistaken for a price.

Tested with the game on Fedora and on Windows, at 2560 × 1440 and 1920 × 1080; other resolutions have not been tested yet.

**Diagnostics.** Set `DOFUS_PROFITS_OCR_DEBUG` to a folder (`export DOFUS_PROFITS_OCR_DEBUG=~/ocr-debug`, or `$env:DOFUS_PROFITS_OCR_DEBUG="C:\ocr-debug"` in PowerShell). For each item read, the program saves the screen capture and the text OCR found. The capture shows the whole screen: do not share it if anything private is on it.

---

## 🔧 Configuration

The files are in `config/`:

| File | Contents | Tracked in Git |
|---|---|---|
| `config.yaml` | Servers (the list you start with), professions, update intervals (`thresholds`) | Yes. **The program never changes it** |
| `local.yaml` | Optional: an ntfy topic for notifications, which wins over the one set in the window | No (`.gitignore`) |
| `state.yaml` | Written by the program: the time of the last API update (and of the last attempt), whether prices are read from the game, the game's and the program's languages, the theme and font size, the sale tax, the XP sorts' level window, the notifications' numbers, the stop key and the waits if you change them, the ntfy topic set in the window, the window's size and place, each tab's choices, and your list of servers and thresholds once you change them (from then on, `config.yaml`'s are not used). Deleting it loses these choices | No (`.gitignore`) |

The configuration is checked at start. If there is a problem, the program shows the file and the reason, and changes nothing.

### Notifications on your phone (optional)

A price update (**Update prices…**) can notify your phone when it has read more than 20 prices in one market (a number you can change), so you can leave the program reading. Notifications go through [ntfy](https://ntfy.sh), which needs no account and no password:

1. Install the ntfy app on your phone (Android or iOS; see [ntfy.sh](https://ntfy.sh)).
2. In the window, open **Settings > Notifications…** and click **Generate topic**, which makes up a name nobody could guess: anyone who knows it can read your notifications. To use your own ntfy server instead of `ntfy.sh`, also fill in **Server** (it must start with `https://`).
3. Subscribe to that topic in the app, click **Send test notification** to check that it arrives, then **Save**.

The topic is saved in `config/state.yaml`. It may also be written in `config/local.yaml` (copy `config/local.example.yaml`); a topic there wins over the window's, which then only shows it.

Each notification says how many prices were read, kept, not read and suspicious, then whether the program is waiting for you: to type the prices it could not read, or to open the next market in the game. Those that wait for you make the phone alert you. When the update is over, it names the most profitable items instead (3 unless you set another number). Both numbers are in **Settings > Notifications…**: how many prices read in one market it takes for a notification (more than a number from 0 to 1000; 0 notifies after any reading) and how many items are named (1 to 20):

```text
Smith: update finished
Smith resources of levels 1-50: 23 prices read, 4 recent ones kept.
Most profitable:
• Twiggy Sword: 4,650 profit (ROI 1860%)
• Iron Wand: 632 profit (ROI 253%)
1 item with an incomplete calculation.
```

**A reading that stops while you may be away is notified too**, in every update. That happens when the game loses the focus (another window came to the front) or an error stops it; the notification names the market, says how many prices were saved before the stop, and alerts the phone. The error's own text stays on the computer. A stop of your own (F8, the mouse corner, **Stop**) sends nothing; clicking another window yourself does, since the program cannot tell it from a window that took the focus.

Without a topic, nothing is sent. Notifications pass through the ntfy server. A failure to send is shown as a warning and does not stop the program.

### Where the data is kept

Run from the source code, the program keeps your data in the repository's `data/` folder, whatever folder it is started from:
- `data/prices/<server>/`: prices, by the game's item id;
- `data/game/`: the item catalogue (each item's name, market, level and type) in the game's language (and in others you changed to since the last recipe update), and the recipes, by item id;
- `data/icons/`: the items' pictures, each downloaded the first time you point at the item.

The packaged program (see [`packaging/`](packaging/README.md)) keeps `data/`, `config/local.yaml` and `config/state.yaml` in a folder of your own instead, so replacing the program to update it keeps your prices and settings:

- Windows: `%LOCALAPPDATA%\dofus-profits`
- Linux: `~/.local/share/dofus-profits` (or in `$XDG_DATA_HOME`, if set)

Its `config.yaml` stays with the program, and an update replaces it. Data from a copy run from the source code is not brought over: copy its `data/` folder, `config/local.yaml` and `config/state.yaml` there yourself.

To use another folder (with the same layout, `config/` included, with a copy of `config.yaml`), set `DOFUS_PROFITS_DATA`:

```bash
DOFUS_PROFITS_DATA=/path/to/data python window.py     # Linux
```
```powershell
$env:DOFUS_PROFITS_DATA = "C:\path\to\data"; python window.py   # Windows (PowerShell)
```

---

## 🩺 Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Error in a data file" at start | A JSON or YAML file is corrupt or has an unexpected format. The message shows the file and the problem. Fix the file, or put back a copy of it if you kept one; the program does not change it |
| "the recipes could not be updated from the API" | No internet, or the API is down. The local data is used; the program tries again at the next start |
| "Automatic price reading is not available" | See the list shown: Tesseract not on the `PATH` (only when run from the source code), `xclip` not installed (Linux), or a Wayland session without XWayland |
| "the Dofus window did not get the focus" | You did not click the game within 30 s |
| An item with "incomplete calculation" | A price or the recipe is missing. The **Missing** column says which; use **Update prices…**, **Update selected** or **Edit prices…** |
| "suspicious reading" | The price is too low or inconsistent to trust: a one-digit price that no other lot confirms, lots that disagree, or a price at least 10 times below the saved one. Check it in the game, and if it is right, type it with **Edit prices…**. |
| "not found (item opened: …)" | The first search result was another item, or the title was not read. Its price is offered for typing at the end of the market. Long names that wrap onto two lines in the item's window have not been tested yet |
| "the item is not for sale at the moment" or "no offer in any lot" | Nobody is selling the item now. Type a reference price, or read it again later with **Update selected** |
| A price read wrong, or "not found" with the item at the market | Use `DOFUS_PROFITS_OCR_DEBUG` (see [Automation](#-automation)) and look at the saved capture |
| No notification arrives | No topic is set in **Settings > Notifications…** (or `config/local.yaml`), or it differs from the one you subscribed to in the app; **Send test notification** checks it. A notification that could not be sent is said in the window's log |
| "An unexpected error happened" | An error the program does not know, probably a bug. Report it with the text under the message's details button, taking out anything private, such as your user name in a folder |

## ✅ Manual test (before using a new version)

1. Start the window, choose the server and tick **Read prices from the game automatically**. Check that the rankings appear.
2. In the Resources tab, select an ingredient you know whose price is not recent and click **Update selected**, with the resources market open:
   - click the game when asked;
   - compare the price read with the game.
3. Do it again and, in the middle of the reading, move the mouse to the top-left corner:
   - "Automation stopped" should appear;
   - the prices already read stay saved.
4. Do it again with **F8**, and by clicking the program's window during the reading.
5. **Update selected** with an item whose price cannot be read and one that can (neither recent): the program reads both, and only then asks for the missing price.
6. In the Equipment tab, sort by **Profit**: incomplete items appear in the separate group.

---

## 🧹 Development

To understand how the code is organized (layers, how a price update runs, the data, a glossary), see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). To contribute (setup, checks, the code's rules, how to send a change), see [`CONTRIBUTING.md`](CONTRIBUTING.md); everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). To report a vulnerability, see [`SECURITY.md`](SECURITY.md).

```bash
uv pip install -r requirements.txt -r dev-requirements.txt -c constraints.txt --override overrides.txt

pytest                 # tests in parallel + coverage (at least 95 %)
ruff check .           # lint
ruff format .          # formatting
mypy --platform linux . # types (strict mode), as on Linux
mypy --platform win32 . # the same, as on Windows (each system's code is only checked this way)
deptry .               # dependencies declared vs. used
python scripts/check_stubs.py  # typings/ vs. the installed libraries
pre-commit install     # ruff, mypy, deptry, stub check before each commit; pytest before each push
python scripts/check_updates.py  # newer versions of the pinned packages (a push runs it once a week)
```

The tests never touch real data: the data folder (`DOFUS_PROFITS_DATA`) is a temporary one from the moment they load, each test has its own, and the run fails if any real file was changed.

**Game captures as tests.** Reading an item (`app/services/auto.py`) is tested with a fake screen, mouse, keyboard and clock. To replay a real reading, copy the `.png` and `.txt` pair saved by `DOFUS_PROFITS_OCR_DEBUG` to the folder of its market: `screenshots/replay/equipment/`, `screenshots/replay/resources/`, `screenshots/replay/consumables/`, `screenshots/replay/runes/`, `screenshots/replay/souls/` or `screenshots/replay/creatures/`. `pytest` then runs the whole reading again on the capture, with Tesseract, and checks that it reads what the `.txt` recorded. The `screenshots/` folder is not tracked: the captures show the chat and the character's name.

```text
Dofus-Profits/
├── window.py            # Opens the window
├── app/                 # Four packages; each imports only those it may (see tests/test_layers.py)
│   ├── models/              # Data and rules, with no screen or game; imports no other package
│   │   ├── pricing.py       # Price rules: sale tax, unknown prices, an item's valuation
│   │   ├── numbers.py       # Numbers as each language writes them, shown and typed
│   │   ├── ranking.py       # The rankings' sorts (XP formula)
│   │   ├── names.py         # Names compared ignoring case, accents and punctuation (search and order)
│   │   ├── languages.py     # The game languages, and the default
│   │   ├── i18n.py          # The program's language: _() and the translations
│   │   ├── professions.py   # Each profession's item types
│   │   ├── profession.py    # A profession's data on a server, and its ranking
│   │   ├── price_book.py    # Saved prices, by item id (each price written at once)
│   │   ├── dofus_types.py   # The format of the saved records
│   │   ├── game_items.py    # The game's catalogue by item id: name, market, level; how each item is shown
│   │   ├── game_recipes.py  # Every profession's recipes by item id, and their ingredients
│   │   ├── config.py        # Configuration (config.yaml, local.yaml, state.yaml)
│   │   ├── servers.py       # What makes a server's name, and how it is shown
│   │   ├── io_utils.py      # Safe reading and writing of JSON
│   │   ├── path_utils.py    # Where the data is
│   │   └── clock.py         # The clock (replaced in the tests)
│   ├── services/            # The outside world: the game, the API, notifications, the clipboard; imports only models
│   │   ├── auto.py          # Mouse, keyboard, screen capture and OCR
│   │   ├── automation.py    # Automation safety (focus, F8, the mouse corner)
│   │   ├── market_screen.py # Where the search, the result and the prices are in a capture
│   │   ├── image.py         # The image operations the reading needs, on NumPy and Pillow
│   │   ├── market_reading.py # Text read -> price (lots, suspicious readings)
│   │   ├── desktop.py       # One adapter per system (Windows, X11, KDE on Wayland)
│   │   ├── kwin_focus.py    # The focused window on KDE under Wayland, asked of KWin
│   │   ├── uinput_input.py  # Virtual mouse and keyboard on Wayland (/dev/uinput)
│   │   ├── keyboard_layout.py # Where a letter is on the active keyboard layout (Wayland)
│   │   ├── display_server.py # Detects a Wayland session
│   │   ├── package_environment.py # Keeps the Linux package's libraries from the programs it starts
│   │   ├── desktop_entry.py # The program in the Linux application menu
│   │   ├── clipboard.py     # The clipboard (xclip on Wayland)
│   │   ├── game_api.py      # Recipes and catalogue from the API
│   │   ├── item_icons.py    # The items' pictures from the API, kept on disk
│   │   ├── https.py         # Sessions that refuse unencrypted connections
│   │   ├── new_version.py   # Whether a newer version was published on GitHub
│   │   └── notifier.py      # Notifications on the phone, through ntfy
│   ├── controllers/         # How price updates run; imports models and services
│   │   ├── downloads.py     # The downloads the window waits for, and how each went
│   │   ├── loaded_professions.py # Every profession's data on one server
│   │   ├── recipes.py       # The recipe update at start, or asked for
│   │   ├── refresh.py       # The price-reading loop for one market
│   │   ├── servers.py       # Adding and removing servers
│   │   ├── settings.py      # Thresholds and other settings the player sets
│   │   ├── updates.py       # The price updates' steps, market by market
│   │   └── window_update.py # The window's price update, in the background
│   ├── locale/              # The translations of the program's texts (.po, compiled to .mo)
│   └── views/               # The window; imports any of them
│       ├── startup.py       # The program's start
│       ├── window.py        # The window (PySide6)
│       ├── window_lock.py   # The lock that says the window is open
│       ├── menus.py         # The menu bar: Settings, View and Help
│       ├── package_entries.py # What the menus offer in a package alone
│       ├── market_tab.py    # A window tab: one kind of item, its profession, sort, levels and selection
│       ├── ranking_table.py # The window's ranking table
│       ├── item_icons.py    # The items' pictures, downloaded in the background
│       ├── price_dialogs.py # Dialogs for typing prices
│       ├── settings_choice.py # The settings chosen in Settings, saved
│       ├── settings_dialog.py # The window's settings: thresholds, notifications
│       ├── preferences_dialog.py # The window's preferences: theme, font size, languages
│       ├── tips_dialog.py     # Help > Tips: advice for players
│       ├── price_updates.py # The price updates: asked, run in the background and stopped
│       ├── update_panel.py  # Under the tables: what starts an update, its progress and the log
│       ├── update_questions.py # What an update asks: the question that starts it, and its dialogs
│       ├── status_bar.py    # The status bar, its errors marked as such
│       ├── questions.py     # The questions asked, and a new server's name
│       ├── parts.py         # What dialogs and rows are built from: forms, notes, main buttons
│       ├── flow.py          # A row that wraps when the window is narrow
│       ├── icons.py         # The window's icons, in the theme's colours
│       ├── theme.py         # The window's look: the Ivory and Ebony palettes, the fonts and the text's size
│       ├── appearance.py    # The theme and text size chosen, put on the window
│       ├── header_band.py   # The band on top: the program's name and the server
│       ├── server_choice.py # The server chosen, and the buttons that add or remove one
│       ├── switch.py        # A check box drawn as a switch
│       ├── update_log.py    # The window's log of an update, line by line
│       ├── error_reports.py # Unexpected errors and warnings, shown in the window
│       ├── qt_texts.py      # Qt's own texts, in the interface's language
│       └── texts.py         # How prices, names and missing values are worded
├── config/              # Configuration (see above)
├── data/                # Your data: prices/ and game/ (not tracked; see DOFUS_PROFITS_DATA)
├── docs/                # ARCHITECTURE.md (how the code fits together), DESIGN.md (how the window is designed) and ROADMAP.md (what is still open)
├── licenses/            # The licence texts THIRD_PARTY_NOTICES.md refers to
├── packaging/           # Builds the program as a folder for players, with PyInstaller and Tesseract, and the licences of all it holds (see its README)
├── scripts/             # install_desktop_entry.py (the Linux application menu), check_stubs.py (checks typings/), check_updates.py (lists dependency updates), translations.py (updates the translation files)
├── tests/               # The tests, in the same folders as app/, and those of packaging/
├── typings/             # Types for libraries with neither their own nor a types-* package: only what the app uses, checked by scripts/check_stubs.py
├── .github/             # CI, the release workflow, the issue forms and the pull request template
├── CODE_OF_CONDUCT.md   # How people treat each other here, and how to report a problem
├── CONTRIBUTING.md      # How to contribute
├── SECURITY.md          # How to report a vulnerability
└── THIRD_PARTY_NOTICES.md # The licences of the software the program uses
```

---

## 📜 License
Distributed under the [GNU GPL v3](./LICENSE). The software it uses, such as Qt and Tesseract, keeps its own licences: see [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md).

## 💡 Credits
Developed by **Eduardo Petry**, BSc in Computer Science (UFSC).
Inspired by the economy of the *Dofus* universe.
The recipes, the catalogue and the items' pictures come from [dofusdu.de](https://dofusdu.de/), a free API shared by every player: thanks to its makers for providing it.
