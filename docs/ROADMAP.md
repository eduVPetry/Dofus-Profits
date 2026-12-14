# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Interface

- The profit and loss colours disappear when a row is selected.
- Centre the text in the tables instead of aligning it to the right.
- Size dialogs to their content, in height and width.
- Show a small icon of an item when hovering over it, perhaps in a tooltip. Estimate first how heavy it would be to have the API's icons for all items.
- In light mode, base the dragon scales of the header band on the ivory Dofus or dragon.

## Reading prices

- The background colour of other cities probably interferes with OCR. The code is calibrated for Astrub; check and improve Brakmar, Bonta, Sufokia and Otomai.
- OCR fails when the inventory also shows the resources stored at the bank.
- OCR fails when an item name is split over two lines (in Portuguese, for example: "Nobreza de Jahash Jurgen", "Pestilência de Corrupção" and "Bravura de Rykke Errel").
- OCR fails when an item name is so long that the game cuts its end off with an ellipsis.

## Features and wording

- Add a tips section with useful information for players.
- Make fetching ingredient prices recursively an option: off by default for typed prices, on by default for automatic reading.
- Remove the blacklists: the program already detects when the first item of the search results is the wrong one, and items with the same name are a negligible edge case (today they are typed by hand, like blacklisted ones).
- Use one term, "price", for both the sell price and the buy price, and one term for "craft cost".
- In Portuguese, say "manufaturáveis" instead of "craftáveis", in English "manufacturable" instead of "craftable", and likewise for related words.
- Integrate with [DofusDB](https://dofusdb.fr/), [DofusBook](https://www.dofusbook.net/desktop/) and [DofusCreator](https://dofuscreator.com/): a player gives the link of an exported build, and the equipment shown is filtered to it.
- Credit [dofusdu.de](https://dofusdu.de/) for providing the API (the README names the API it uses, without thanking it).

## Project

- Let tech-savvy users build the program themselves, and also ship installers or executables (see "First release").
- Translate `config/local.example.yaml`, which is in Portuguese, into English.
- Find out whether the functions of `app/models/backup.py` are needed, and remove them if not. The app does not call them; `scripts/backup_data.py`, `scripts/restore_data.py` and their tests do.

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

- Try the package (`packaging/README.md`) on Windows, on a computer without Python or Tesseract. It has been built on Windows (PR #123); no such try is recorded.
- Put each package in the release with `packaging/release.py`, which adds the sources file the build makes: it is how the source code of Qt, PySide6, pynput, python-xlib and the libraries under the GPL or LGPL that come with Tesseract is offered.
- Build the packages from a tagged commit: `packaging/release.py` refuses any other.
- Done when a player installs it on Windows and on Linux without Python, and their prices survive an update of the program.

## Questions to answer before publishing

- What do Ankama's current terms say about reading prices automatically? Players could risk their accounts; the answer words the warning shown when the option is turned on.
- Is the Git history safe to publish (personal data, e-mail addresses on commits)? Any rewrite of the history needs the owner's explicit approval.
- Who reviews the translations (see above)?

## Not tested

- Reading prices in the game since OpenCV was replaced (`app/services/image.py`): only the automatic tests compare the two.
- Reading prices on Linux under X11, and at resolutions other than 2560×1440.
- Two programs saving the same price file at the same instant can still lose one price: `PriceBook` reads the file again before each change, but there is no lock.
