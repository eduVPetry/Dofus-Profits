# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Interface

- In light mode, base the dragon scales of the header band on the ivory Dofus or dragon.

## Reading prices

- The background colour of other cities probably interferes with OCR. The code is calibrated for Astrub; check and improve Brakmar, Bonta, Sufokia and Otomai.
- OCR fails when the inventory also shows the resources stored at the bank.
- OCR fails when an item name is split over two lines (in Portuguese, for example: "Nobreza de Jahash Jurgen", "Pestilência de Corrupção" and "Bravura de Rykke Errel").
- OCR fails when an item name is so long that the game cuts its end off with an ellipsis.

## Features and wording

- Add a tips section with useful information for players.
- Integrate with [DofusDB](https://dofusdb.fr/), [DofusBook](https://www.dofusbook.net/desktop/) and [DofusCreator](https://dofuscreator.com/): a player gives the link of an exported build, and the equipment shown is filtered to it.

## Project

- Let tech-savvy users build the program themselves, and also ship installers or executables (see "First release").

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

- Try the package (`packaging/README.md`) on Windows, on a computer without Python or Tesseract. It has been built on Windows (PR #123); no such try is recorded.
- Put each package in the release with `packaging/release.py`, which adds the sources file the build makes: it is how the source code of Qt, PySide6, pynput, python-xlib and the libraries under the GPL or LGPL that come with Tesseract is offered.
- Build the packages from a tagged commit: `packaging/release.py` refuses any other.
- Done when a player installs it on Windows and on Linux without Python, and their prices survive an update of the program.

## Not tested

- Reading prices on Linux under X11, and at resolutions other than 2560×1440.
