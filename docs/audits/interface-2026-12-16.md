# Interface audit, 2026-12-16

> A record of the window before its redesign, not of how it is now.

The window and every dialog at `864696b`, audited against the `qt-ui-design` skill (its sections 1, 2 and 5) before the redesign of the same day. How the interface is designed now is in [`DESIGN.md`](../DESIGN.md).

**How it was looked at:** the code of `app/views/`, and every screen rendered off-screen with real data on a scratch copy: light and dark, 80 % to 150 % text, 900 to 1366 pixels wide, in five languages. Widths, contrast, the Tab order and the first focus were measured, not judged by eye.

**Context assumed:** a desktop window (Linux and Windows) with a mouse and a keyboard, at about 60 cm; Qt Widgets with the project's own Ivory and Ebony palettes; left-to-right languages only. Most important on screen: what to craft (item, profit, ROI). Then: the filters and the update. Last: counts and the log.

**What was already good, and is kept:** palettes by role with tested contrast, both themes, one font pair, texts and numbers in the player's language, a locked window and a clear stop during updates, errors said with the file and what to do.

## Critical

| ID | Finding | Evidence |
|---|---|---|
| U-01 | **Edit prices opens with the focus on Close**, not on the first price: the player has to click or press Tab before typing | The button was made before the fields, so it is first in the Tab order |
| U-02 | **Nothing says the search found nothing**, or why the table is empty (bad level range, recipes loading, damaged file): the table is just blank | The reason is only in the small grey status bar, or nowhere |
| U-03 | **Sort by is an empty box** whenever a column's title sorts the table, which is how the window opens | It looks broken, or not chosen yet |
| U-04 | **Edges of fields, check boxes and switches are nearly invisible**: 1.3 to 1.5 : 1, where WCAG 1.4.11 asks for 3 : 1. In dark, an unticked check box has no visible box | `edge` on `page` and `surface` |
| U-05 | **Body text is 14 px** (10.5 pt), in a font with small letters; the skill asks for 16 px at this distance | `TEXT_PT` |

## Warning

| ID | Finding |
|---|---|
| U-06 | Numbers are centred: the kamas of a column do not line up, so their sizes cannot be compared at a glance, though the font's figures were made tabular for that |
| U-07 | *unknown* is as strong as a known price, so incomplete rows are as loud as useful ones |
| U-08 | A long Missing list widens the table past the window and brings a horizontal scroll bar, while most rows leave half the table empty |
| U-09 | The sort arrow points up when the highest is on top |
| U-10 | Whether the program will click in the game, the window's most consequential choice, is explained only by pointing at the switch |
| U-11 | The update row mixes what starts an update, what stops it and its settings; Stop is always there, off. The item being read is in another corner than its progress bar, and a long reading never says how long is left |
| U-12 | Errors and confirmations look the same in the status bar |
| U-13 | Questions are answered Yes or No under one dense paragraph; Yes is the default even when removing a server. A refused server name has to be typed again |
| U-14 | No dialog marks its main button; notes look like labels; a box for two digits is as wide as the dialog |
| U-15 | Only Ctrl+, exists as a shortcut. Labels are not tied to their fields, and the server's + and − have no name for a screen reader |
| U-16 | The window cannot be narrower than its longest row: 1339 pixels in French at 150 %, nearly all of a 1366-pixel screen, and the text goes up to 160 % |
| U-17 | In light mode the band is the black dragon's, not the ivory one's (the roadmap's open item) |

## Opportunity and technical debt

| ID | Finding |
|---|---|
| U-18 | No icons: + and − are letters, and search, errors and Stop have no landmark |
| U-19 | Margins and gaps are numbers typed where they are used; level fields are taller than boxes |
| U-20 | `window.py` (1,374 lines) also lays out the update row and words every question |
