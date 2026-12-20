"""The window's look: the Ivory (light) and Ebony (dark) palettes, the stylesheet made from them, the
scales of sizes and spaces, the program's fonts, and the player's choice between the palettes
(``Config.theme``) and of the text's size (``Config.font_size``). ``docs/DESIGN.md`` says how to use them.

Ebony is the Ebony Dofus, "as dark as darkness can be and as solid as a rock", the egg the black
dragon Grougalorasalar made to keep him company. Ivory is the Ivory Dofus it clashed with, the egg of
Dardondakal, the white dragon. Each mode's header band (``header_band.py``) wears its own dragon's
scales: ebony with a violet sheen, or ivory shaded in the egg's olive gold.

Colour says something, never decorates: amber, the dragon's eye, marks the main action, the focus,
the tab shown, the sort and the progress; green and red money, and what was saved or refused; the muted
ink what is unknown or secondary. Every text colour is checked against its background, and every edge
that shows where a field is (``tests/views/test_theme.py``, WCAG AA).

Grenze, carved and angular, sets the titles; Alegreya Sans everything else, its figures tabular in
the tables so the kamas line up. Both come with the program (``app/fonts``, SIL Open Font Licence).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, fields

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from ..models.path_utils import CHEVRONS, FONTS_DIR, ICONS_DIR

logger = logging.getLogger(__name__)

# The arrows of boxes and level fields (app/icons/chevron-*.svg), one grey for both modes: at least
# 3:1 on every field it is drawn on (tests/views/test_theme.py)
CHEVRON_COLOUR = "#8A8296"

TITLE_FAMILY = "Grenze"
TEXT_FAMILY = "Alegreya Sans"
# The type scale at 100 %, in points: 12 (16 pixels at 96 dpi), each step 1.2 times the one below.
# Notes and the log; text; titles (tabs, the parts of a dialog); the wordmark, three steps up.
# The table's group rows are as tall as its other rows: the text's size, in the titles' font
CAPTION_PT, TEXT_PT, TAB_PT, WORDMARK_PT = 10, 12, 14.4, 20.7
GROUP_PT = TEXT_PT

# The spaces between things, in pixels: inside a group, between two that go together, between groups,
# around a dialog's or the window's contents
TIGHT, NEAR, APART, MARGIN = 4, 8, 16, 16


@dataclass(frozen=True, slots=True)
class Palette:
    """The colours of one mode, as #rrggbb."""

    name: str
    page: str  # the window's background
    surface: str  # tables, fields, buttons
    alternate: str  # every other row of a table
    edge: str  # hairlines, and the borders of buttons and tables
    outline: str  # the borders that show where a field, a check box or a switch is: 3:1 at least
    ink: str  # text
    ink_muted: str  # secondary text, and what is unknown
    sheen: str  # what is selected: the scales' violet sheen
    eye: str  # amber, the dragon's eye: focus, the tab shown, the sort arrow
    action: str  # the main button's face
    on_action: str  # its text
    action_hover: str
    action_focused: str  # its face while it has the focus: no ring stands out from both the amber and the page
    action_ring: str  # the ring around that face
    progress: str  # the progress bar's fill, under its text in ``ink``
    profit: str
    loss: str
    # The header band, in the hide of the mode's dragon
    band: str
    band_raised: str  # its fields
    band_edge: str  # their borders
    band_ink: str
    band_muted: str
    band_scale: str  # the scales' lines
    band_glint: str  # the light on each scale's tip


EBONY = Palette(
    name="dark",
    page="#16121B",
    surface="#221C29",
    alternate="#271F2F",
    edge="#3A3145",
    outline="#756A88",
    ink="#E6E0D4",
    ink_muted="#A39AB1",
    sheen="#3B2F52",
    eye="#E3A63B",
    action="#E3A63B",
    on_action="#16121B",
    action_hover="#EDB858",
    action_focused="#B57A1A",
    action_ring="#FFF7E6",
    progress="#74501A",
    profit="#62C27E",
    loss="#F47F70",
    band="#0F0C13",
    band_raised="#211A28",
    band_edge="#756A88",
    band_ink="#E6E0D4",
    band_muted="#A79FB5",
    band_scale="#33294A",
    band_glint="#1B1523",
)

IVORY = Palette(
    name="light",
    page="#EBEAE4",
    surface="#F7F6F2",
    alternate="#EFEDE7",
    edge="#CFCBC1",
    outline="#857F72",
    ink="#1D1724",
    ink_muted="#5E566A",
    sheen="#DCD2EA",
    eye="#8F5E0E",
    action="#1D1724",
    on_action="#F7F6F2",
    action_hover="#3A3045",
    action_focused="#1D1724",
    action_ring="#B57A1A",
    progress="#DDB874",
    profit="#176B2F",
    loss="#AB2C26",
    band="#EFE6CB",
    band_raised="#FBF7E9",
    band_edge="#8A7B48",
    band_ink="#1D1724",
    band_muted="#5C5136",
    band_scale="#CDBE8C",
    band_glint="#FBF6E6",
)

PALETTES = {"light": IVORY, "dark": EBONY}

_current = IVORY
_scale = 1.0  # the text's size, as the player chose it: 1 is the type scale above


def current() -> Palette:
    """The palette in use: Ivory until ``apply`` chooses."""
    return _current


def scaled(pixels: float) -> int:
    """``pixels`` at the text's size: what must grow with the text it holds or stands beside."""
    return round(pixels * _scale)


def contrast(a: str, b: str) -> float:
    """The WCAG contrast ratio of two colours: 1 (the same) to 21 (black on white)."""

    def luminance(colour: str) -> float:
        channels = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def chosen_palette(choice: str, system_dark: bool) -> Palette:
    """The palette for the player's choice: light, dark, or as the system is (``system``)."""
    if choice in PALETTES:
        return PALETTES[choice]
    return EBONY if system_dark else IVORY


def system_is_dark() -> bool:
    """True when the desktop asks for dark windows."""
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def apply(app: QApplication, choice: str, font_size: int) -> Palette:
    """Dress the whole application in the palette ``choice`` stands for, its dialogs included, with
    its text at ``font_size`` percent. Returns the palette, which ``current`` gives from now on.
    Fonts a widget set for itself are its own to set again."""
    global _current, _scale
    _scale = font_size / 100
    hints = app.styleHints()
    schemes = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
    # The parts the system draws (title bars on some desktops) follow too; "system" lets it decide
    hints.setColorScheme(schemes.get(choice, Qt.ColorScheme.Unknown))
    palette = chosen_palette(choice, system_is_dark())
    _current = palette
    app.setStyle("Fusion")  # draws the same everywhere, from the palette below (which it would reset)
    app.setPalette(qt_palette(palette))
    app.setFont(text_font())  # before the stylesheet, which hands it to the widgets
    app.setStyleSheet(stylesheet(palette))
    return palette


def qt_palette(p: Palette) -> QPalette:
    """The palette as Qt's, for what the stylesheet leaves to the style: message boxes, check
    boxes, the arrows of boxes and headers."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: p.page,
        QPalette.ColorRole.WindowText: p.ink,
        QPalette.ColorRole.Base: p.surface,
        QPalette.ColorRole.AlternateBase: p.alternate,
        QPalette.ColorRole.Text: p.ink,
        QPalette.ColorRole.PlaceholderText: p.ink_muted,
        QPalette.ColorRole.Button: p.surface,
        QPalette.ColorRole.ButtonText: p.ink,
        QPalette.ColorRole.Highlight: p.sheen,
        QPalette.ColorRole.HighlightedText: p.ink,
        QPalette.ColorRole.ToolTipBase: p.surface,
        QPalette.ColorRole.ToolTipText: p.ink,
        QPalette.ColorRole.Link: p.eye,
        QPalette.ColorRole.BrightText: p.loss,
        QPalette.ColorRole.Light: p.surface,
        QPalette.ColorRole.Midlight: p.alternate,
        QPalette.ColorRole.Mid: p.edge,
        QPalette.ColorRole.Dark: p.edge,
        QPalette.ColorRole.Shadow: p.edge,
        QPalette.ColorRole.Accent: p.eye,
    }
    for role, colour in roles.items():
        palette.setColor(role, QColor(colour))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(p.ink_muted))
    return palette


# The stylesheet, its colours named as the palette's fields. Fonts are left to the code: a font set
# here would replace the table's tabular figures (``table_font``)
_STYLESHEET = """
QMainWindow, QDialog {{ background: {page}; }}
QToolTip {{ background: {surface}; color: {ink}; border: 1px solid {outline}; padding: 4px 8px; }}

QMenuBar {{ background: {page}; color: {ink}; border-bottom: 1px solid {edge}; }}
QMenuBar::item {{ background: transparent; padding: 4px 12px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {sheen}; }}
QMenu {{ background: {surface}; color: {ink}; border: 1px solid {edge}; padding: 4px 0; }}
QMenu::item {{ padding: 6px 24px 6px 28px; }}
QMenu::item:selected {{ background: {sheen}; }}
QMenu::item:disabled {{ color: {ink_muted}; }}
QMenu::separator {{ height: 1px; background: {edge}; margin: 4px 12px; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {edge}; top: -1px; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{
    font-family: "{title_family}"; font-size: {tab_pt}pt;
    color: {ink_muted}; background: transparent;
    padding: 4px 16px 4px 16px; margin-right: 4px;
    border: none; border-bottom: 3px solid transparent;
}}
QTabBar::tab:selected {{ color: {ink}; border-bottom-color: {eye}; }}
QTabBar::tab:hover:!selected {{ color: {ink}; border-bottom-color: {edge}; }}
QTabBar::tab:selected:focus {{
    border: 2px solid {eye}; border-bottom-width: 3px; border-radius: 4px; padding: 2px 14px 4px 14px;
}}
QTabBar::tab:disabled {{ color: {edge}; }}

QPushButton {{
    background: {surface}; color: {ink};
    border: 1px solid {edge}; border-radius: 4px; padding: 4px 12px; min-height: {control_px}px;
}}
QPushButton:hover {{ border-color: {outline}; }}
QPushButton:pressed {{ background: {sheen}; }}
QPushButton:focus {{ border: 2px solid {eye}; padding: 3px 11px; }}
QPushButton:disabled {{ color: {ink_muted}; background: {page}; border-color: {edge}; }}
QPushButton[role="primary"] {{ background: {action}; color: {on_action}; border-color: {action}; font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: {action_hover}; border-color: {action_hover}; }}
QPushButton[role="primary"]:focus {{ background: {action_focused}; border: 2px solid {action_ring}; }}
QPushButton[role="primary"]:disabled {{ background: {edge}; color: {ink_muted}; border-color: {edge}; }}

QToolButton {{
    background: transparent; color: {ink}; border: 1px solid transparent; border-radius: 4px;
    padding: 4px 8px; min-height: {control_px}px;
}}
QToolButton:hover {{ border-color: {edge}; }}
QToolButton:focus {{ border-color: {eye}; }}
QToolButton:checked {{ background: transparent; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{
    background: {surface}; color: {ink};
    border: 1px solid {outline}; border-radius: 4px; padding: 4px 8px;
    selection-background-color: {sheen}; selection-color: {ink};
}}
QLineEdit, QComboBox, QSpinBox {{ min-height: {control_px}px; }}
/* Less padding, as the field inside brings its own: as tall as the others in the end */
QSpinBox {{ min-width: {number_px}px; min-height: {spin_px}px; max-height: {spin_px}px;
    padding-top: 2px; padding-bottom: 2px; }}
QSpinBox:focus {{ padding-top: 1px; padding-bottom: 1px; }}
/* The field inside a level field, and the buttons inside a search: their own box is the one around them */
QSpinBox QLineEdit, QSpinBox QLineEdit:focus, QSpinBox QLineEdit:disabled {{
    border: none; padding: 0; min-height: 0; background: transparent;
}}
QLineEdit QToolButton, QLineEdit QToolButton:hover, QLineEdit QToolButton:focus {{ border: none; padding: 0; min-height: 0; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border: 2px solid {eye}; padding: 3px 7px;
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QLineEdit:read-only {{
    color: {ink_muted}; background: {page}; border-color: {edge};
}}
/* A plain list under the box, with a scroll bar when long. Fusion's menu-like one comes out too short
   when the box has the focus, as once clicked: the last entry hides behind a scroll arrow */
QComboBox {{ combobox-popup: 0; }}
QComboBox QAbstractItemView {{
    background: {surface}; color: {ink}; border: 1px solid {edge};
    selection-background-color: {sheen}; selection-color: {ink}; outline: 0;
}}
QComboBox QAbstractItemView::item {{ padding: 4px 8px; }}
QComboBox QAbstractItemView::item:disabled {{ color: {ink_muted}; }}
QComboBox, QSpinBox {{ padding-right: 24px; }}
QComboBox:focus, QSpinBox:focus {{ padding-right: 23px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: none; }}
QComboBox::down-arrow {{ image: url("{chevron_down}"); width: 10px; height: 10px; }}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border; width: 20px; border: none; border-left: 1px solid {edge}; background: transparent;
}}
QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 4px; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 4px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {sheen}; }}
QSpinBox::up-arrow {{ image: url("{chevron_up}"); width: 8px; height: 8px; }}
QSpinBox::down-arrow {{ image: url("{chevron_down}"); width: 8px; height: 8px; }}
QSpinBox[tone="loss"], QLineEdit[tone="loss"] {{ color: {loss}; border-color: {loss}; }}
QPlainTextEdit, QPlainTextEdit:focus {{ color: {ink_muted}; padding: 4px 8px; }}
QPlainTextEdit {{ border-color: {edge}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: {box_px}px; height: {box_px}px; background: {surface}; border: 1px solid {outline}; border-radius: 3px;
}}
QCheckBox::indicator:hover {{ border-color: {ink}; }}
QCheckBox::indicator:focus {{ border: 2px solid {eye}; width: {box_focus_px}px; height: {box_focus_px}px; }}
QCheckBox::indicator:checked {{ background: {action}; image: url("{check}"); }}
QCheckBox::indicator:checked:!focus {{ border-color: {action}; }}
QCheckBox::indicator:disabled {{ background: {page}; border-color: {edge}; }}
QCheckBox::indicator:checked:disabled {{ background: {ink_muted}; border-color: {ink_muted}; }}
QCheckBox:disabled {{ color: {ink_muted}; }}

QLabel[tone="loss"] {{ color: {loss}; }}
QLabel[tone="profit"] {{ color: {profit}; }}
QLabel[role="note"] {{ color: {ink_muted}; }}

QTreeView {{
    background: {surface}; alternate-background-color: {alternate}; color: {ink};
    border: 1px solid {edge}; border-radius: 4px; outline: 0;
    selection-background-color: {sheen}; selection-color: {ink};
}}
QTreeView::item {{ padding: 0 5px; }}
QTreeView:focus {{ border-color: {eye}; }}
QHeaderView {{ background: {page}; border: none; }}
QHeaderView::section {{
    background: {page}; color: {ink_muted};
    border: none; border-bottom: 1px solid {edge};
    padding: 4px 8px; min-height: {control_px}px;
}}
QHeaderView::section:hover {{ color: {ink}; }}
/* The table's header draws its own (ranking_table.py): these would cut the titles short */
QHeaderView::up-arrow, QHeaderView::down-arrow {{ image: none; width: 0; height: 0; }}

QProgressBar {{
    background: {surface}; color: {ink}; border: 1px solid {outline}; border-radius: 4px;
    text-align: center; min-height: {bar_px}px; max-height: {bar_px}px;
}}
QProgressBar::chunk {{ background: {progress}; border-radius: 3px; }}

QStatusBar {{ background: {page}; color: {ink_muted}; border-top: 1px solid {edge}; }}
QStatusBar::item {{ border: none; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {outline}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {ink_muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

#band QLabel#wordmark {{ color: {band_ink}; background: transparent; }}
#band QLabel#server {{ color: {band_muted}; background: transparent; }}
#band QComboBox, #band QToolButton {{ background: {band_raised}; color: {band_ink}; border: 1px solid {band_edge}; }}
#band QComboBox:focus, #band QToolButton:focus {{ border: 2px solid {eye}; }}
#band QToolButton {{ padding: 4px; min-width: {control_px}px; }}
#band QToolButton:focus {{ padding: 3px; }}
#band QToolButton:hover, #band QComboBox:hover {{ border-color: {band_ink}; }}
#band QComboBox:disabled, #band QToolButton:disabled {{ color: {band_muted}; background: {band}; }}
#band QComboBox QAbstractItemView {{
    background: {band_raised}; color: {band_ink}; border: 1px solid {band_edge};
    selection-background-color: {sheen}; selection-color: {ink};
}}
"""


def stylesheet(p: Palette) -> str:
    """The application's stylesheet in ``p``'s colours."""
    colours = {field.name: getattr(p, field.name) for field in fields(p)}
    return _STYLESHEET.format(
        **colours,
        title_family=TITLE_FAMILY,
        chevron_down=CHEVRONS["down"].as_posix(),
        chevron_up=CHEVRONS["up"].as_posix(),
        check=(ICONS_DIR / f"check-{p.name}.svg").as_posix(),  # drawn in the palette's colours
        tab_pt=TAB_PT * _scale,
        control_px=scaled(20),  # inside the padding and the border: every field and button as tall
        spin_px=scaled(20) + 4,
        number_px=scaled(40),  # room for the largest number asked, the same for all
        box_px=scaled(16),
        box_focus_px=scaled(16) - 2,  # its border is thicker, not the box
        bar_px=scaled(20),
    )


def set_tone(widget: QWidget, tone: str | None) -> None:
    """Colour ``widget``'s text as ``tone`` says (``profit`` or ``loss``), or as any other text
    with None. The colour comes from the stylesheet, so it follows a change of mode."""
    if widget.property("tone") == tone:
        return
    widget.setProperty("tone", tone)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def load_fonts(app: QApplication) -> None:
    """Make the program's fonts known and set the text's: Alegreya Sans. A font that cannot be read
    is left out, and the system's is used in its place."""
    for path in sorted(FONTS_DIR.glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            logger.warning("the font %s could not be loaded", path.name)
    app.setFont(text_font())


def text_font(point_size: float = TEXT_PT) -> QFont:
    """Alegreya Sans, the interface's text."""
    font = QFont(TEXT_FAMILY)
    font.setPointSizeF(point_size * _scale)
    return font


def table_font() -> QFont:
    """The tables' text: lining, tabular figures, so the numbers of a column line up."""
    return _tabular(text_font())


def result_font() -> QFont:
    """The tables' profits, what the player looks for: their text, a little bolder."""
    font = table_font()
    font.setWeight(QFont.Weight.Medium)
    return font


def note_font() -> QFont:
    """What explains or comments: notes under fields, the log. Its figures line up too."""
    return _tabular(text_font(CAPTION_PT))


def _tabular(font: QFont) -> QFont:
    """``font`` with lining figures, all as wide."""
    for feature in ("lnum", "tnum"):
        font.setFeature(QFont.Tag(feature), 1)
    return font


def title_font(point_size: float, weight: int = 600) -> QFont:
    """Grenze at ``weight`` (100–900: the font is variable), for the wordmark and the group rows."""
    font = QFont(TITLE_FAMILY)
    font.setPointSizeF(point_size * _scale)
    font.setVariableAxis(QFont.Tag("wght"), weight)
    font.setWeight(QFont.Weight(weight))
    return font
