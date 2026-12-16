"""The window's look: the Ivory and Ebony palettes are readable, the stylesheet is whole, the fonts
load, and the band and the switch draw."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QTreeWidgetItem

from app.models.path_utils import CHEVRONS, ICONS_DIR
from app.views import theme
from app.views.header_band import HeaderBand, scales
from app.views.ranking_table import PROFIT, RankingTable
from app.views.switch import Switch
from app.views.theme import EBONY, IVORY, Palette, contrast

AA_TEXT, AA_SHAPE = 4.5, 3.0  # WCAG AA: text, and the shapes that say something (a focus ring, an arrow)


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    """The Qt application, made once for the module."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def plain(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[QApplication]:
    """The application as the other tests know it once the test is over: no stylesheet, Qt's own
    palette, Ivory current."""
    monkeypatch.setattr(theme, "_current", IVORY)
    monkeypatch.setattr(theme, "_scale", 1.0)
    font = qt.font()
    yield qt
    qt.setFont(font)
    qt.setStyleSheet("")
    qt.setPalette(QPalette())
    qt.styleHints().setColorScheme(Qt.ColorScheme.Unknown)


# ---------------------------------------------------------------- the palettes
def _text_pairs(p: Palette) -> list[tuple[str, str]]:
    """Every text colour of ``p`` on every background it is drawn on."""
    pairs = [
        (text, ground) for text in ("ink", "ink_muted", "profit", "loss") for ground in ("page", "surface", "alternate")
    ]
    pairs += [(text, "sheen") for text in ("ink", "ink_muted", "profit", "loss")]  # a selected row keeps them
    pairs += [("ink", "progress")]
    pairs += [("on_action", face) for face in ("action", "action_hover", "action_focused")]
    pairs += [(text, ground) for text in ("band_ink", "band_muted") for ground in ("band", "band_raised")]
    return pairs


@pytest.mark.parametrize("palette", [IVORY, EBONY], ids=lambda p: p.name)
def test_every_text_colour_is_readable_on_its_background(palette: Palette) -> None:
    low = {
        f"{text} on {ground}": round(contrast(getattr(palette, text), getattr(palette, ground)), 2)
        for text, ground in _text_pairs(palette)
        if contrast(getattr(palette, text), getattr(palette, ground)) < AA_TEXT
    }
    assert low == {}


@pytest.mark.parametrize("palette", [IVORY, EBONY], ids=lambda p: p.name)
def test_the_focus_ring_and_the_arrows_stand_out(palette: Palette) -> None:
    for ground in (palette.page, palette.surface):
        assert contrast(palette.eye, ground) >= AA_SHAPE
        assert contrast(theme.CHEVRON_COLOUR, ground) >= AA_SHAPE
    assert contrast(theme.CHEVRON_COLOUR, palette.band_raised) >= AA_SHAPE
    for ground in (palette.band, palette.band_raised):
        assert contrast(palette.eye, ground) >= AA_SHAPE  # the band's focus ring
    for ground in (palette.page, palette.action_focused):
        assert contrast(palette.action_ring, ground) >= AA_SHAPE  # the main button's, around its own face


@pytest.mark.parametrize("palette", [IVORY, EBONY], ids=lambda p: p.name)
def test_the_edges_that_show_where_a_field_is_stand_out(palette: Palette) -> None:
    for ground in (palette.page, palette.surface):
        assert contrast(palette.outline, ground) >= AA_SHAPE
    for ground in (palette.band, palette.band_raised):
        assert contrast(palette.band_edge, ground) >= AA_SHAPE


def test_the_arrows_are_drawn_in_the_colour_checked() -> None:
    for path in CHEVRONS.values():
        assert f'stroke="{theme.CHEVRON_COLOUR}"' in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("palette", [IVORY, EBONY], ids=lambda p: p.name)
def test_a_ticked_boxs_mark_is_drawn_in_its_palettes_colour(palette: Palette) -> None:
    # The stylesheet shows this file as it is: its colour is written in it
    drawing = (ICONS_DIR / f"check-{palette.name}.svg").read_text(encoding="utf-8")
    assert f'stroke="{palette.on_action}"' in drawing
    assert contrast(palette.on_action, palette.action) >= AA_SHAPE


def test_contrast_runs_from_one_to_twenty_one() -> None:
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21)
    assert contrast("#777777", "#777777") == pytest.approx(1)
    assert contrast("#FFFFFF", "#000000") == contrast("#000000", "#FFFFFF")


def test_each_modes_band_is_its_own_dragons_hide() -> None:
    assert contrast(IVORY.band, "#000000") > 15  # ivory: the white dragon's, under a dark text
    assert contrast(EBONY.band, "#FFFFFF") > 15  # ebony: the black dragon's, under a light one
    for palette in (IVORY, EBONY):
        assert contrast(palette.band_ink, palette.band) > 10
        assert 1.1 < contrast(palette.band_scale, palette.band) < AA_SHAPE  # seen, and quieter than any text


def test_the_stylesheet_fills_every_colour() -> None:
    for palette in (IVORY, EBONY):
        css = theme.stylesheet(palette)
        assert re.search(r"\{[a-z_]+\}", css) is None
        assert palette.page in css and palette.eye in css
        assert CHEVRONS["down"].as_posix() in css


def test_the_choice_picks_the_palette() -> None:
    assert theme.chosen_palette("light", system_dark=True) is IVORY
    assert theme.chosen_palette("dark", system_dark=False) is EBONY
    assert theme.chosen_palette("system", system_dark=True) is EBONY
    assert theme.chosen_palette("system", system_dark=False) is IVORY


# ---------------------------------------------------------------- applying it
def test_apply_dresses_the_application(plain: QApplication) -> None:
    assert theme.apply(plain, "dark", 100) is EBONY

    assert theme.current() is EBONY
    assert EBONY.page in plain.styleSheet()
    assert plain.palette().color(QPalette.ColorRole.Window).name().upper() == EBONY.page
    disabled = plain.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
    assert disabled.name().upper() == EBONY.ink_muted

    theme.apply(plain, "light", 100)

    assert theme.current() is IVORY and IVORY.page in plain.styleSheet()


def test_the_texts_size_scales_every_font(plain: QApplication) -> None:
    theme.apply(plain, "light", 150)

    assert plain.font().pointSizeF() == theme.TEXT_PT * 1.5
    assert theme.table_font().pointSizeF() == theme.TEXT_PT * 1.5
    assert theme.title_font(theme.WORDMARK_PT).pointSizeF() == theme.WORDMARK_PT * 1.5
    assert f"font-size: {theme.TAB_PT * 1.5}pt" in plain.styleSheet()
    assert "max-height: 30px" in plain.styleSheet()  # the progress bar holds its text


def test_a_tone_colours_a_text_and_is_taken_away(plain: QApplication) -> None:
    label = QLabel("saved")
    theme.set_tone(label, "profit")
    assert label.property("tone") == "profit"
    theme.set_tone(label, "profit")  # the same again: nothing to do
    theme.set_tone(label, None)
    assert label.property("tone") is None


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_a_selected_row_keeps_its_profit_and_loss_colours(plain: QApplication, mode: str) -> None:
    palette = theme.apply(plain, mode, 100)
    table = RankingTable()
    table.resize(900, 200)
    for colour in (palette.profit, palette.loss):
        item = QTreeWidgetItem(table, [""] * table.columnCount())
        item.setText(PROFIT, "████")  # solid blocks: pixels of the text's colour alone
        item.setForeground(PROFIT, QBrush(QColor(colour)))
        item.setSelected(True)
        table.show()
        plain.processEvents()

        image = table.viewport().grab(table.visualItemRect(item)).toImage()

        left = table.columnViewportPosition(PROFIT)
        drawn = {
            image.pixelColor(x, y).name().upper()
            for x in range(left, left + table.columnWidth(PROFIT))
            for y in range(image.height())
        }
        assert {colour, palette.sheen} <= drawn


# ---------------------------------------------------------------- the fonts
def test_the_fonts_come_with_the_program(plain: QApplication) -> None:
    theme.load_fonts(plain)

    families = QFontDatabase.families()
    assert theme.TITLE_FAMILY in families and theme.TEXT_FAMILY in families
    assert plain.font().family() == theme.TEXT_FAMILY


def test_a_font_that_cannot_be_read_is_left_out(
    plain: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "Broken.ttf").write_bytes(b"not a font")
    monkeypatch.setattr(theme, "FONTS_DIR", tmp_path)

    theme.load_fonts(plain)

    assert "Broken.ttf could not be loaded" in caplog.text


def test_the_tables_figures_line_up() -> None:
    font = theme.table_font()
    for feature in ("tnum", "lnum"):
        assert font.featureValue(QFont.Tag(feature)) == 1


def test_titles_are_set_in_grenze_at_the_weight_asked() -> None:
    font = theme.title_font(theme.WORDMARK_PT, 640)
    assert font.family() == theme.TITLE_FAMILY
    assert font.pointSizeF() == theme.WORDMARK_PT
    assert font.variableAxisValue(QFont.Tag("wght")) == 640


# ---------------------------------------------------------------- the band and the switch
def test_scales_cover_the_band_row_by_row() -> None:
    drawn = scales(100, 30, 20)

    tops = [path.boundingRect().top() for path in drawn]
    assert tops == sorted(tops)  # the rows from the top down: each covers the one above
    covered = drawn[0].boundingRect()
    for path in drawn:
        covered = covered.united(path.boundingRect())
    assert covered.left() <= 0 and covered.right() >= 100 and covered.bottom() >= 30


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_band_draws_its_scales_between_the_name_and_the_choices(plain: QApplication, mode: str) -> None:
    palette = theme.apply(plain, mode, 100)
    band = HeaderBand([QLabel("Server"), 18, QLabel("Language")])
    band.resize(900, 60)

    image = band.grab().toImage()

    def colours(left: int, right: int) -> set[str]:
        return {image.pixelColor(x, y).name().upper() for x in range(left, right) for y in range(3, 12)}

    assert colours(2, band.wordmark.geometry().right()) == {palette.band}  # no scale behind the name
    assert colours(890, 899) == {palette.band}  # nor behind the choices
    assert len(colours(400, 450)) > 5  # shaded scales between them
    assert band.objectName() == "band" and band.wordmark.objectName() == "wordmark"


def test_the_switch_is_a_check_box_that_clicks_anywhere(plain: QApplication) -> None:
    switch = Switch("Read prices from the game automatically")
    switch.resize(switch.sizeHint())
    switch.show()

    QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(switch.width() - 4, switch.height() // 2))

    assert switch.isChecked()  # a click on its text switches it too
    assert switch.minimumSizeHint() == switch.sizeHint()
    assert switch.sizeHint().width() > switch.fontMetrics().horizontalAdvance(switch.text())


@pytest.mark.parametrize("on", [False, True])
def test_the_switch_draws_on_and_off_with_its_focus_ring(plain: QApplication, on: bool) -> None:
    switch = Switch("Read")
    switch.setChecked(on)
    switch.resize(switch.sizeHint())
    switch.show()
    switch.setFocus()
    plain.processEvents()

    image = switch.grab().toImage()

    beside_knob = 10 if on else 28  # the knob is on the right when on, on the left when off
    track = image.pixelColor(beside_knob, image.height() // 2).name().upper()
    assert track == (IVORY.eye if on else IVORY.edge)
    switch.setEnabled(False)
    assert not switch.grab().toImage().isNull()  # drawn faded, still drawn
