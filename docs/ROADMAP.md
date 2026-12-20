# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Features and wording

- Integrate with [DofusDB](https://dofusdb.fr/), [DofusBook](https://www.dofusbook.net/desktop/) and [DofusCreator](https://dofuscreator.com/): a player gives the link of an exported build, and the equipment shown is filtered to it.

## Project

- Let tech-savvy users build the program themselves, and also ship installers or executables (see "First release").

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

- Try the package (`packaging/README.md`) on Windows, on a computer without Python or Tesseract. It has been built on Windows (PR #123); no such try is recorded.
- Make the release by pushing a tag (`packaging/README.md`): the workflow puts in it the packages and the sources files the builds make. It is how the source code of Qt, PySide6, pynput, python-xlib and the libraries under the GPL or LGPL that come with Tesseract is offered.
- The first tag pushed is also the first run of the workflow's signing step, which pull requests do not run: check the draft before publishing it.
- Done when a player installs it on Windows and on Linux without Python, and their prices survive an update of the program.

## Not tested

- Reading prices on Linux under X11, and at resolutions other than 2560×1440 and 1920×1080.
