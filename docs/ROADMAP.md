# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Features and wording

- Integrate with [DofusDB](https://dofusdb.fr/), [DofusBook](https://www.dofusbook.net/desktop/) and [DofusCreator](https://dofuscreator.com/): a player gives the link of an exported build, and the equipment shown is filtered to it.

## Project

- A Windows installer, if players have trouble with the folder they extract now. Building the program oneself is covered in [`packaging/README.md`](../packaging/README.md).

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## Not tested

- Reading prices on Linux under X11 or on GNOME, and at resolutions other than 2560×1440 and 1920×1080. On GNOME under Wayland, the focus check (`_x_tells_the_focus` in `app/services/desktop.py`) needs a manual try: focus the game, then a native Wayland window, and compare what `xprop -root _NET_ACTIVE_WINDOW` says.
