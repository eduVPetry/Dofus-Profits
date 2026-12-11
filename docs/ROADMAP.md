# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

- Try the package (`packaging/README.md`) on Windows, on a computer without Python or Tesseract: it has only been built on Linux. The packaging proof's Windows test (`packaging/proof/`) is still to be run too.
- Keep data and settings in a per-user folder, so that replacing the program to update it keeps the player's prices (and works where the program's folder is not writable, as on Windows).
- Attach the sources file the build makes (`packaging/README.md`) to the same release as each package: it is how the source code of Qt, PySide6, pynput, python-xlib and the libraries under the GPL or LGPL that come with Tesseract is offered.
- Offer the source code of the other software under the GPL or LGPL in the package too: MouseInfo, and the libraries inside NumPy.
- Done when a player installs it on Windows and on Linux without Python, and their prices survive an update of the program.

## Questions to answer before publishing

- What do Ankama's current terms say about reading prices automatically? Players could risk their accounts; the answer words the warning shown when the option is turned on.
- Is the Git history safe to publish (personal data, e-mail addresses on commits)? Any rewrite of the history needs the owner's explicit approval.
- Who reviews the translations (see above)?

## Not tested

- Reading prices on Linux under X11, at resolutions other than 2560×1440, and item names that wrap onto two lines.
- Two programs saving the same price file at the same instant can still lose one price: `PriceBook` reads the file again before each change, but there is no lock.
