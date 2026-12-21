"""Finding the market and the price rows on a screenshot.

Synthetic images test the rules everywhere. Real screenshots (git-ignored, kept on the developer's machine,
``screenshots/``) are checked too when they are present, with Tesseract when it is
installed: they are the evidence for the geometry and the OCR settings.
"""

from __future__ import annotations

import ast
import io
import re
import shutil
import tokenize
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.models.path_utils import REPOSITORY_ROOT
from app.services import market_screen as ms
from app.services.market_reading import (
    Lot,
    Reading,
    equipment_reading,
    lots_reading,
    parse_amount,
    parse_lot,
)

PANEL_BGR = (40, 120, 150)  # game scenery: unlike every colour the detection looks for


def _canvas(width: int = 1600, height: int = 1000) -> ms.Img:
    """An empty screen of the item panel's colour."""
    img = np.zeros((height, width, 3), np.uint8)
    img[:] = PANEL_BGR
    return img


def _band(img: ms.Img, box: ms.Box, bgr: tuple[int, int, int] = ms.ROW_BGR) -> None:
    """Paint a rectangle of ``bgr`` on the image."""
    img[box.y : box.y + box.h, box.x : box.x + box.w] = bgr


def _price_rows(img: ms.Img, count: int, x: int = 100, w: int = 400, h: int = 36) -> list[ms.Box]:
    """Paint ``count`` price rows, one under the other, and return where they are."""
    rows = [ms.Box(x, 100 + i * (h + 6), w, h) for i in range(count)]
    for row in rows:
        _band(img, row)
        _band(img, ms.Box(row.x + 50, row.y + 6, 60, row.h - 12), (65, 38, 36))  # the lot box
    return rows


# ---------------------------------------------------------------- price rows
def test_a_lot_row_without_a_buy_button_has_no_offer() -> None:
    # "Nenhuma oferta" (since a game update in December 2026): the text, but no COMPRAR button
    img = _canvas()
    offer, unsold = _price_rows(img, 2)
    span = offer.part(ms.BUY_BUTTON)
    _band(img, ms.Box(span.x, offer.y + 7, span.w, offer.h - 14), (107, 74, 72))  # the button, as on a real capture
    _band(img, ms.Box(unsold.x + 260, unsold.y + 15, 120, 6), (230, 230, 230))  # "Nenhuma oferta"

    assert ms.find_price_rows(img) == [offer, unsold]  # still a price row: the title is placed from it
    assert ms.has_offer(img, offer)
    assert not ms.has_offer(img, unsold)


def test_a_buy_button_partly_covered_by_text_is_still_a_button() -> None:
    img = _canvas()
    (row,) = _price_rows(img, 1)
    button = row.part(ms.BUY_BUTTON)
    _band(img, ms.Box(button.x, row.y + 7, button.w, row.h - 14), (107, 74, 72))
    _band(img, ms.Box(button.x + 10, row.y + 14, button.w - 20, 8), (240, 240, 240))  # "COMPRAR"
    assert ms.has_offer(img, row)


def test_finds_the_price_rows_top_to_bottom() -> None:
    img = _canvas()
    rows = _price_rows(img, 4)
    assert ms.find_price_rows(img) == rows


def test_an_icon_across_the_row_does_not_move_its_left_edge() -> None:
    # The item's icon covers the band's whole height near its left edge, cutting off a sliver
    # (Nobreza de Jahash Jurgen): the row, and its cells and title, must still start at the edge
    img = _canvas()
    rows = _price_rows(img, 3)
    for row in rows:
        _band(img, ms.Box(row.x + 12, row.y, 6, row.h), (200, 220, 230))  # the icon's widest part
        _band(img, ms.Box(row.x + 9, row.y + 4, 15, row.h - 8), (200, 220, 230))  # and around it
    assert ms.find_price_rows(img) == rows


def test_no_panel_no_rows() -> None:
    assert ms.find_price_rows(_canvas()) == []


def test_market_rows_and_the_quest_tracker_are_not_price_rows() -> None:
    img = _canvas()
    rows = _price_rows(img, 2)
    _band(img, ms.Box(700, 100, 490, 70))  # a market result row, about 7:1
    _band(img, ms.Box(0, 600, 277, 53))  # the quest tracker, about 5:1
    assert ms.find_price_rows(img) == rows


@pytest.mark.parametrize("count", [4, 0])
def test_the_strip_between_two_tracked_quests_is_not_a_price_row(count: int) -> None:
    # On a Fedora capture with two quests tracked, it has the rows' colour and shape: no price was read
    img = _canvas()
    rows = _price_rows(img, count)
    _band(img, ms.Box(700, 200, 532, 657), ms.LIST_BGR)  # the market's result list
    _band(img, ms.Box(2, 700, 276, 21))  # 13:1, like a price row, but lower
    assert ms.find_price_rows(img) == rows


def test_two_columns_of_rows_are_ambiguous() -> None:
    img = _canvas()
    _price_rows(img, 2, x=100)
    _price_rows(img, 2, x=900)
    assert ms.find_price_rows(img) == []


def test_cells_scale_with_the_row() -> None:
    row = ms.Box(449, 520, 399, 36)
    assert ms.lot_cell(row) == ms.Box(493, 520, 64, 36)
    assert ms.price_cell(row) == ms.Box(569, 520, 152, 36)
    assert ms.price_cell(row).crop(_canvas()).shape == (36, 152, 3)


def test_title_is_above_the_first_row_and_scales_with_it() -> None:
    assert ms.title_cell(ms.Box(449, 520, 399, 36)) == ms.Box(521, 354, 343, 36)
    assert ms.title_cell(ms.Box(241, 471, 499, 45)) == ms.Box(331, 264, 429, 45)


def test_set_items_have_their_title_one_line_higher() -> None:
    # Boonihime (Fedora): rows 20 px lower than a plain item's, title at the same height
    plain, set_item, *_ = ms.title_cells(ms.Box(449, 540, 399, 36))
    assert plain == ms.Box(521, 374, 343, 36)  # reads "Nív. 1 · Espada": the line under the title
    assert set_item == ms.Box(521, 354, 343, 36)  # where a plain item's title is


def test_items_never_sold_have_their_title_lower_from_the_rows() -> None:
    # Gorro do Gluende (a Fedora capture), "Preço médio: 0" without its chart button: rows at 531
    # instead of 540, title at the same height on the screen. It reads from y 349 to 362.
    _, _, _, plain, set_item, _ = ms.title_cells(ms.Box(449, 531, 399, 36))
    assert set_item == ms.Box(521, 354, 343, 36)
    assert plain == ms.Box(521, 374, 343, 36)  # a plain item never sold: a line lower


def test_bank_quantity_line_puts_the_title_one_more_line_higher() -> None:
    # Cinto Fungas (Fedora), a set item with the inventory also showing the bank ("Quantidade no
    # banco"): rows at 560, the title reads from y 371 to 386, two lines above the rows' usual place. They are
    # found 35 high, not 36. Cacpacete's title, at the same place, has a hat's icon under it from y 394.
    plain, set_item, set_and_bank, *_ = ms.title_cells(ms.Box(449, 560, 399, 35))
    assert plain == ms.Box(521, 394, 343, 36)  # reads "Preço médio: 920.666"
    assert set_and_bank == ms.Box(521, 354, 343, 36)  # where a plain item's title is


def test_title_places_above_the_screen_are_left_out() -> None:
    # Rows near the top: a title with more lines under it would start above the screen, and a
    # negative position would cut another part of it
    every = ms.title_cells(ms.Box(449, 540, 399, 36))
    near_top = ms.title_cells(ms.Box(449, 170, 399, 36))

    assert len(every) == 6
    assert near_top == [ms.Box(521, 4, 343, 36), ms.Box(521, 13, 343, 36)]  # no extra line, with and without the chart
    assert ms.title_cells(ms.Box(449, 100, 399, 36)) == []


def test_prepare_for_ocr_gives_dark_text_on_white() -> None:
    cell = np.zeros((20, 40, 3), np.uint8)
    cell[:] = PANEL_BGR
    cell[5:15, 10:30] = (255, 255, 255)  # light "text"
    out = ms.prepare_for_ocr(cell, scale=2)
    assert out.dtype == np.uint8 and out.shape == (20 * 2 + 40, 40 * 2 + 40)
    assert set(np.unique(out).tolist()) == {0, 255}
    assert out[0, 0] == 255 and out[20 + 20, 20 + 40] == 0  # white margin, dark text


def _price_cell(text: str, height: int) -> ms.Img:
    """A price cell showing ``text``, its digits and dots as blocks sized as on the real captures."""
    cell = np.zeros((height, height * 4, 3), np.uint8)
    cell[:] = ms.ROW_BGR
    digit, dot, bottom, x = round(height * 0.31), round(height * 0.08), round(height * 0.65), height
    for char in text:
        width, tall = (dot, dot) if char == "." else (round(height * 0.2), digit)
        cell[bottom - tall : bottom, x : x + width] = (230, 230, 230)
        x += width + 2
    return cell


@pytest.mark.parametrize("height", [36, 45], ids=["fedora", "windows"])
@pytest.mark.parametrize(("text", "digits"), [("7", 1), ("17", 2), ("17.500", 5), ("1.234.567", 7)])
def test_the_digits_of_a_cell_are_counted_without_the_dots(text: str, digits: int, height: int) -> None:
    assert ms.digit_count(ms.prepare_for_ocr(_price_cell(text, height))) == digits


# ---------------------------------------------------------------- the market window
def _market(img: ms.Img, with_result: bool) -> ms.Box:
    """Paint the market's result list, with one result or empty, and return where it is."""
    result_list = ms.Box(800, 200, 531, 657)
    _band(img, result_list, ms.LIST_BGR)
    if with_result:
        _band(img, ms.Box(822, 251, 487, 70), (90, 60, 55))  # a selected row: any colour but the background
    return result_list


def test_finds_the_result_list_and_the_search_box() -> None:
    img = _canvas()
    result_list = _market(img, with_result=False)
    assert ms.find_result_list(img) == result_list
    assert ms.search_box(result_list) == ms.Target(649, 222, 58, 8)


def test_a_tooltip_over_the_list_and_a_see_through_background_do_not_move_it() -> None:
    img = _canvas()
    result_list = _market(img, with_result=True)
    rng = np.random.default_rng(0)
    shade = rng.integers(-4, 1, size=(result_list.h, result_list.w, 1))  # scenery seen through (Brakmar)
    inside = result_list.crop(img)
    inside[:] = np.clip(inside.astype(np.int16) + shade, 0, 255).astype(np.uint8)
    # A result's tooltip, of the list's colour, over its right edge and into the inventory beside it
    _band(img, ms.Box(1340, 230, 230, 700), ms.LIST_BGR)  # the inventory
    _band(img, ms.Box(1300, 250, 200, 300), ms.LIST_BGR)  # the tooltip
    assert ms.find_result_list(img) == result_list


def test_only_the_list_shape_is_the_list() -> None:
    img = _canvas()
    _band(img, ms.Box(800, 200, 531, 400), ms.LIST_BGR)  # too wide for its height: a list cut short
    assert ms.find_result_list(img) is None


def test_no_market_on_screen() -> None:
    assert ms.find_result_list(_canvas()) is None


def test_empty_search_has_no_first_result() -> None:
    img = _canvas()
    assert ms.first_result(img, _market(img, with_result=False)) is None


def test_first_result_is_found_whatever_its_colour() -> None:
    img = _canvas()
    target = ms.first_result(img, _market(img, with_result=True))
    assert target == ms.Target(1065, 285, 169, 20)


# ---------------------------------------------------------------- real screenshots, when present
SCREENSHOTS = REPOSITORY_ROOT / "screenshots"
SHOTS = sorted(SCREENSHOTS.glob("*.png")) if SCREENSHOTS.is_dir() else []
needs_shots = pytest.mark.skipif(not SHOTS, reason="market screenshots not present (git-ignored)")
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract not installed")

# Rows per screenshot, and where the controls are (screenshot pixels), measured by hand
EXPECTED_ROWS = {
    "busca_com_nenhum_resultado": 0,
    "equipamento_a_garra": 14,
    "recurso_carapaca_amarela": 3,
    "recurso_fragmento_de_anomalia": 3,
}
# The search box's text area, between the magnifier and the clear (x) button
SEARCH_BOX_SPAN = {"fedora": ((920, 1050), (411, 435)), "windows": ((835, 995), (334, 361))}
FIRST_RESULT_SPAN = {"fedora": ((1162, 1649), (451, 521)), "windows": ((1130, 1745), (385, 468))}


def _load(path: Path) -> ms.Img:
    """Load a screenshot, accented paths included."""
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)  # imread fails on accented paths
    assert img is not None, path
    return np.asarray(img, dtype=np.uint8)


def _kind(path: Path) -> tuple[str, str]:
    """The system and the situation a screenshot's name records."""
    system, _, rest = path.stem.partition("_")
    return system, rest


@needs_shots
@pytest.mark.parametrize("path", SHOTS, ids=lambda p: p.stem)
def test_screenshot_geometry(path: Path) -> None:
    img = _load(path)
    system, kind = _kind(path)

    assert len(ms.find_price_rows(img)) == EXPECTED_ROWS.get(kind, 4)

    result_list = ms.find_result_list(img)
    assert result_list is not None
    (x0, x1), (y0, y1) = SEARCH_BOX_SPAN[system]
    box = ms.search_box(result_list)
    assert x0 <= box.x - box.jitter_x and box.x + box.jitter_x <= x1
    assert y0 <= box.y - box.jitter_y and box.y + box.jitter_y <= y1

    first = ms.first_result(img, result_list)
    if kind == "busca_com_nenhum_resultado":
        assert first is None
    else:
        assert first is not None
        (x0, x1), (y0, y1) = FIRST_RESULT_SPAN[system]
        assert x0 <= first.x - first.jitter_x and first.x + first.jitter_x <= x1
        assert y0 <= first.y - first.jitter_y and first.y + first.jitter_y <= y1


def _expected_prices() -> dict[str, list[int]]:
    """screenshots/LEIAME.txt: per file, the lot prices (or the lowest equipment price)."""
    expected: dict[str, list[int]] = {}
    current = ""
    for line in (SCREENSHOTS / "LEIAME.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.endswith(".png"):
            current = line
            expected[current] = []
        elif current and line:
            value = parse_amount(line.split(":")[-1])
            if value is not None:
                expected[current].append(value)
    return expected


@needs_shots
@needs_tesseract
@pytest.mark.parametrize("path", SHOTS, ids=lambda p: p.stem)
def test_screenshot_ocr_matches_the_owner_notes(path: Path) -> None:
    from app.services.auto import _ocr, _read_title

    img = _load(path)
    rows = ms.find_price_rows(img)
    _, kind = _kind(path)
    texts = [(_ocr(ms.lot_cell(row).crop(img)), _ocr(ms.price_cell(row).crop(img))) for row in rows]
    if rows:  # the item window's title is the searched name (the file name, without accents)
        searched = kind.split("_", 1)[1].replace("_", " ")
        assert _read_title(searched, "pt", img, rows[0])[1]  # wherever lines under it put it
    want = _expected_prices()[path.name]

    reading: Reading
    if kind.startswith("equipamento"):
        reading = equipment_reading(texts[0][1])
        assert reading.price == want[0]
    else:
        lots = [parse_lot(size, total) for size, total in texts]
        assert [lot.total for lot in lots if lot] == want
        assert all(re.fullmatch(r"[\d.]+", size) for size, _ in texts)
        reading = lots_reading([lot for lot in lots if isinstance(lot, Lot)])
        if want:
            assert reading.price is not None


# ---------------------------------------------------------------- cities, when present
# Each city's scenery shows through the market differently. screenshots/cities/<city>/ holds what
# DOFUS_PROFITS_OCR_DEBUG saved there, each checked against the game by eye: the screenshot, and beside it the texts
# read and the reading. The shot's name is "<time>_<searched name, without accents>".
CITY_SHOTS = sorted((SCREENSHOTS / "cities").glob("*/*.png")) if SCREENSHOTS.is_dir() else []
needs_city_shots = pytest.mark.skipif(not CITY_SHOTS, reason="city screenshots not present (git-ignored)")
LOT_ROWS = 4  # resources and the like: one row per lot size; equipment lists one row per offer
READING_LINE = re.compile(r"Reading\(outcome=<Outcome\.\w+: '(\w+)'>, price=(\w+), rounded_up=(\w+), note=.*\)")


def _debug_record(path: Path) -> tuple[list[tuple[str, str]], tuple[str, int | None, int | None]]:
    """The texts and the reading (outcome, price, rounded up) a debug file next to ``path`` holds."""
    *text_lines, reading_line = path.with_suffix(".txt").read_text(encoding="utf-8").splitlines()
    texts = []
    for line in text_lines:  # two string reprs, side by side
        strings = [t.string for t in tokenize.generate_tokens(io.StringIO(line).readline) if t.type == tokenize.STRING]
        first, second = (ast.literal_eval(s) for s in strings)
        texts.append((first, second))
    match = READING_LINE.fullmatch(reading_line)
    assert match, reading_line
    outcome, value, rounded = match.groups()
    return texts, (outcome, ast.literal_eval(value), ast.literal_eval(rounded))


@needs_city_shots
@needs_tesseract
@pytest.mark.parametrize("path", CITY_SHOTS, ids=lambda p: f"{p.parent.name}-{p.stem.split('_', 1)[1]}")
def test_city_screenshot_reads_as_the_owner_checked(path: Path) -> None:
    from app.services.auto import _equipment_prices, _lot_prices, _read_shot

    img = _load(path)
    assert ms.find_result_list(img) is not None
    searched = path.stem.split("_", 1)[1].replace("_", " ")
    rule = _lot_prices if len(ms.find_price_rows(img)) == LOT_ROWS else _equipment_prices
    texts, reading = _read_shot(searched, "pt", img, rule)

    want_texts, want_reading = _debug_record(path)
    assert texts == want_texts
    assert (reading.outcome.value, reading.price, reading.rounded_up) == want_reading
