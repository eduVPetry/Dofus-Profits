# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Features and wording

- Integrate with [DofusDB](https://dofusdb.fr/), [DofusBook](https://www.dofusbook.net/desktop/) and [DofusCreator](https://dofuscreator.com/): a player gives the link of an exported build, and the equipment shown is filtered to it.

## Project

- Installers, besides the folder players extract now. Building the program oneself is covered in [`packaging/README.md`](../packaging/README.md).

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

v1.0.0 is tagged. The workflow built and signed the packages of both systems on 2026-12-20, and they wait in a draft release. Before publishing it:

- Try the draft's Windows package on a computer without Python or Tesseract, and the Linux one on a system without them: open it, let it download the recipes, type a price, and read prices from the game.
- Check that prices and settings survive replacing the program's folder.
- If a fault is found, fix it and tag the next version: the tag cannot be moved ([`packaging/README.md`](../packaging/README.md#release)).

After publishing it, take out the notes that say it is not out yet, in the README's *Download* section and at the top of `packaging/README.md`, and this section.

## Not tested

- Reading prices on Linux under X11 or on GNOME, and at resolutions other than 2560×1440 and 1920×1080.
