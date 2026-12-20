# Interface design

How the window looks and behaves, and what to use when adding to it. The code is `app/views/`; the values are in `theme.py`, the shared parts in `parts.py`. The audit that led here is [`audits/interface-2026-12-16.md`](audits/interface-2026-12-16.md).

## Principles

1. **What to craft comes first.** The table has most of the window, and in it the item, the profit and the ROI. Filters sit above it, the update below; counts and the log are last.
2. **Colour says something.** It marks an action, the focus, money or an error, never decorates, and is never the only sign: an error has an icon, a loss has its minus, a turned sort says "(reversed)".
3. **One bold mark:** the header band. Everything under it stays quiet.
4. **Say it where it is needed.** An empty table says why, a field says what is wrong with it, a switch that sends clicks to the game says so beside it and not only in a tooltip.

## Colours

Two palettes with the same roles (`Palette`): **Ivory** in light, **Ebony** in dark, after the two Dofus. Use a role, never a colour's value.

| Role | Use |
|---|---|
| `page`, `surface`, `alternate` | The window; what stands on it (tables, fields, buttons); every other row |
| `edge` | Hairlines, and the borders of buttons and tables |
| `outline` | The borders that show where a field, check box or switch is: at least 3:1 |
| `ink`, `ink_muted` | Text; secondary text and what is unknown |
| `eye` | Amber: the focus, the tab shown, the sort's arrow, a switch that is on |
| `action`, `on_action`, `action_hover`, `action_focused`, `action_ring` | The main button, as it is, pointed at and focused |
| `sheen`, `progress` | What is selected; the progress bar's fill |
| `profit`, `loss` | Money gained or lost; also what was saved, and what is wrong (`set_tone`) |
| `band…` | The header band only |

The band wears the hide of its mode's dragon. In light, the Ivory Dofus, the egg of the white dragon Dardondakal: pale ivory, each scale shaded in olive gold and white at its tip. In dark, the Ebony Dofus, the egg of Grougalorasalar, with a violet sheen. The scales fade out behind the name and before the server, so no text is read across them.

`tests/views/test_theme.py` checks every text on every background it is drawn on (4.5:1), and every edge, arrow and focus ring (3:1). A new pair goes there.

## Text

Alegreya Sans for text, Grenze for titles. Four sizes, each 1.2 times the one below (the wordmark, three steps up), in points, so that they follow the system's resolution, and times the player's **Font size**:

| Size | At 100 % | Use |
|---|---|---|
| `CAPTION_PT` | 10 pt | Notes, the log |
| `TEXT_PT` | 12 pt (16 px at 96 dpi) | Everything read, tables included |
| `TAB_PT` | 14.4 pt | Tabs, the parts of a dialog, an empty table's first line |
| `WORDMARK_PT` | 20.7 pt | The program's name |

Numbers in the table are aligned right, with figures of one width, so that their digits line up.

A mark on a number, such as the hammer, stands right before it: on the left, so that the digits still line up, and close, so that it is read with the number.

An age stands after the number it dates. It is `ink_muted` while recent, and `ink` and bolder past the player's threshold: an old price is something to notice, not an error, so it does not take `loss`. In a narrow window, the number columns give up their spare room before the names and Missing are cut further.

## Spaces and sizes

`TIGHT` 4, `NEAR` 8, `APART` 16, `MARGIN` 16: inside a group, between two things that go together, between groups, around the contents. Corners are 4 pixels round. Fields and buttons are as tall as each other. What holds text grows with it: give its size through `theme.scaled`.

## Parts

| Need | Use |
|---|---|
| The main action of a window or dialog | `make_primary`: one at most |
| A field with its name | `field_group` in a row, `form_layout` in a dialog: they tie the label to the field |
| A field that needs explaining | `add_explained`, or a `note` under the form |
| A row of choices | `FlowLayout`: it wraps. Texts grow by a third in translation |
| A dialog | `dialog_layout`; its main button, then Cancel, at the bottom right; Restore defaults at the left |
| A yes-or-no question | `confirm`: the button says what it does (Update, Remove). `safe=False` when it takes something away: Enter then cancels |
| An error after an action | `StatusBar.show_error`; in a dialog, a text beside what is wrong, with `set_tone` |
| An empty table | `RankingTable.explain_empty`: what, then what to do |
| Something that takes over a second | `UpdatePanel.show_busy`, or `show_step` when it can be counted |
| A button with only an icon | `name_button`: its tooltip is also its name for a screen reader |

## Icons

Line drawings on a 24-pixel grid, in `app/icons`, drawn in one grey that `icons.py` replaces with the colour asked for. They go beside a text or have a name of their own. The ticks (`check-light.svg`, `check-dark.svg`) are read by the stylesheet as they are: their colour is their palette's `on_action`, and a test says so.

## Keyboard

Tab follows the reading order, the focus always shows, and Escape closes a dialog. A dialog opens on its first field, or on its tabs. Ctrl+F searches, Ctrl+R updates, Ctrl+Shift+R updates what is selected, Enter edits the selected item's prices, Ctrl+1 to Ctrl+3 change tabs, Ctrl+L shows the log, Ctrl+, opens Preferences. A shortcut is said in its button's tooltip and in **Help > Tips**. The table's titles are reached with Tab too, after the table: the arrows go from one to the next, and Enter or Space sorts by it.

## What is left to the system

Title bars and window frames. Nothing moves but the progress bar, so there is nothing to turn off for players who want less motion.
