# Roadmap

What is still open. How the code works now is in [`ARCHITECTURE.md`](ARCHITECTURE.md); the history of how it got here is in the Git log and the pull requests.

## Translations

- The English, French, Spanish and German texts (`app/locale/<language>/LC_MESSAGES/dofus_profits.po`) are drafted and await review by a speaker of each language. Choices to review: French says "craft", as its players do, and Spanish "fabricación"; Spanish addresses the player as *tú*, French and German as *vous* and *Sie*.
- The "not for sale" notice of each game language must be copied from the game itself: a guessed wording would make every unsold item a wrong reading.

## First release

- Package the real program, the window, with the translations (`app/locale/`'s `.mo` files, and Qt's `qtbase_*.qm` for its buttons) and Tesseract's data for every game language. `packaging/proof/` shows that this works; its Windows test is still to be run on a computer without Python or Tesseract.
- Keep data and settings in a per-user folder, so that replacing the program to update it keeps the player's prices (and works where the program's folder is not writable, as on Windows).
- Make typing the prices the default; reading them from the game stays an option the player turns on.
- Show errors in the window to the player, since a packaged window has no console.
- Put the licences in the package: `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/`, plus the licence files of everything bundled (Python, each Python package, and the libraries copied with Tesseract). Keep it a folder rather than a single file, so Qt's libraries can be replaced, as its LGPL asks.
- Done when a player installs it on Windows and on Linux without Python, and their prices survive an update of the program.

## Questions to answer before publishing

- What do Ankama's current terms say about reading prices automatically? Players could risk their accounts; the answer words the warning shown when the option is turned on.
- Is the Git history safe to publish (personal data, e-mail addresses on commits)? Any rewrite of the history needs the owner's explicit approval.
- Who reviews the translations (see above)?

## Not tested

- Reading prices on Linux under X11, at resolutions other than 2560×1440, and item names that wrap onto two lines.
- Two programs saving the same price file at the same instant can still lose one price: `PriceBook` reads the file again before each change, but there is no lock.
