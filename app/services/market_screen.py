"""Where the prices are on a screenshot of the market.

The game draws its interface at a size that does not follow the screen size: on
screenshots of a 2560x1440 screen at 125 % system scaling it is 1.25 times larger
on Windows than on Fedora. Fixed screen fractions therefore cannot work.
Instead, the price rows of the item panel are found by their colour, and the
lot and price cells are cut at fixed fractions of each row, which do scale with
the interface (checked on both systems).

Pure image functions: no screen capture, no input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

import numpy as np
from numpy.typing import NDArray

from .image import areas, close_gaps, enlarge, otsu_threshold, to_gray

Img: TypeAlias = NDArray[np.uint8]

ROW_BGR = (76, 45, 42)  # background of a price row (RGB 42, 45, 76)
COLOR_TOLERANCE = 6
# A price row is a wide, short band: 399x36 on Fedora, 499x45 on Windows. The
# market list rows (about 7:1) and the quest tracker (about 5:1) are excluded.
ROW_ASPECT = (9.0, 13.5)
ROW_MIN_HEIGHT = 20
# A price row's height as a fraction of the result list's: 0.053 to 0.055 on every capture of both
# systems. The strip between two tracked quests has the rows' colour and shape (276x21 on Fedora,
# 13:1), but is only 0.032 of it.
ROW_LIST_HEIGHT = (0.045, 0.065)
ROW_MIN_FILL = 0.55  # text, icons and buttons cover part of the band
ALIGN_TOLERANCE = 3
EDGE_GAP = 0.25  # columns without the row's colour, as a fraction of its height, that still join a sliver to it

LOT_CELL = (0.11, 0.27)  # horizontal span within the row
PRICE_CELL = (0.30, 0.68)  # right-aligned digits, before the kama icon
# The shapes in a cell at least this tall, as a fraction of its height, are digits. On the captures of
# both systems the digits are 0.31 of it and the dots 0.08
DIGIT_MIN_HEIGHT = 0.25
OCR_MARGIN = 10  # white around a cell prepared for OCR, in pixels before it is enlarged
# A price row's height as a fraction of its width, on both systems (399x36, 499x45). The rows of an
# item with two extra lines are found 35 high: 1 pixel less, which over the 5 rows up to the title
# put its place 6 pixels too low, on the icon of the line under it ("Cacpacete" read "Cacpacete o").
# The width is found exactly, so the title's place is measured with it.
ROW_HEIGHT = 36 / 399
# The item window's title, above the first price row: horizontal span as fractions
# of the row width, vertical span in row heights from the row's top. The title
# reads exactly from -4.65..-3.55 to -4.55..-3.65 on both systems; the middle is used.
TITLE_SPAN_X = (0.18, 1.04)
TITLE_SPAN_Y = (-4.6, -3.6)
# Each line under the title pushes the rows down: their title is this many row heights higher
# still per line (reads from -0.45 to -0.7 on a Fedora capture of Boonihime). Items of a set have
# one ("Conjunto do Boon"), and so does the inventory when it also shows what is in the bank (the
# setting of the coins button under the inventory): "Quantidade no banco". A set item there has two.
LINE_SHIFT = -0.56
MAX_EXTRA_LINES = 2
NO_CHART_SHIFT = 0.23
# A lot nobody sells has its own row (since a game update in December 2026), with "Nenhuma
# oferta" where the price and the COMPRAR button would be. The text starts at 0.65 of the row,
# inside the price cell, so a digit could be misread there. Such a row has no button: where the
# button sits, it shows the plain row background. On a capture of Madeira carcomida (a
# lot of 1.000) that was 0.69 of the button's place, against 0.00 for the rows with offers.
BUY_BUTTON = (0.77, 0.95)  # horizontal span of the COMPRAR button within the row
NO_OFFER_MIN_PLAIN = 0.4  # share of plain row background there above which the row has no offer


@dataclass(frozen=True)
class Box:
    """A rectangle on the screenshot, in pixels."""

    x: int
    y: int
    w: int
    h: int

    def crop(self, img: Img) -> Img:
        """The part of ``img`` inside the box."""
        return img[self.y : self.y + self.h, self.x : self.x + self.w]

    def part(self, span: tuple[float, float]) -> Box:
        """The horizontal slice of the box between two fractions of its width."""
        left, right = span
        return Box(self.x + round(left * self.w), self.y, round((right - left) * self.w), self.h)


def _widen(mask: Img, x: int, y: int, w: int, h: int) -> tuple[int, int]:
    """The band's true left edge and width. The item's icon near a row's left edge can cover
    the whole height of the band, cutting off a sliver at its edge: on Fedora captures of
    Nobreza de Jahash Jurgen the band was found from 468 instead of 449, and every cell (the
    title included, which lost its first letter) was cut that much too far right. The columns
    of the row's lines that still show its colour, with gaps under ``EDGE_GAP`` of the row's
    height, belong to the band.
    """
    columns = mask[y : y + h].any(axis=0)
    gap = max(1, round(EDGE_GAP * h))
    left, right = x, x + w  # right: one past the last column
    while True:
        found = np.flatnonzero(columns[max(0, left - gap) : left])
        if not found.size:
            break
        left = max(0, left - gap) + int(found[0])
    while True:
        found = np.flatnonzero(columns[right : right + gap])
        if not found.size:
            break
        right += int(found[-1]) + 1
    return left, right - left


def _row_candidates(img: Img) -> list[Box]:
    """Every band of the price rows' colour on the screenshot, unfiltered."""
    distance = np.abs(img.astype(np.int16) - np.array(ROW_BGR, dtype=np.int16)).max(axis=2)
    mask = (distance <= COLOR_TOLERANCE).astype(np.uint8)
    closed = close_gaps(mask)  # joins gaps in the band
    boxes = []
    for x, y, w, h, area in areas(closed):
        if h < ROW_MIN_HEIGHT or area < ROW_MIN_FILL * w * h:
            continue
        x, w = _widen(closed, x, y, w, h)
        box = Box(x, y, w, h)
        # The sliver an icon cut off widens into the same row: once is enough
        if ROW_ASPECT[0] <= w / h <= ROW_ASPECT[1] and box not in boxes:
            boxes.append(box)
    return boxes


def find_price_rows(img: Img) -> list[Box]:
    """The price rows, top to bottom; [] when no price panel is open.

    The rows of one panel share their left edge and width. If candidates form
    more than one such column, the screen is ambiguous and nothing is returned
    (no guess). With the market on screen, bands of another height than its rows
    have (the quest tracker's) are left out first.
    """
    candidates = _row_candidates(img)
    result_list = find_result_list(img) if candidates else None
    if result_list is not None:
        low, high = ROW_LIST_HEIGHT
        candidates = [box for box in candidates if low <= box.h / result_list.h <= high]
    columns: list[list[Box]] = []
    for box in candidates:
        for column in columns:
            first = column[0]
            if abs(box.x - first.x) <= ALIGN_TOLERANCE and abs(box.w - first.w) <= ALIGN_TOLERANCE:
                column.append(box)
                break
        else:
            columns.append([box])
    if len(columns) != 1:
        return []
    return sorted(columns[0], key=lambda box: box.y)


def lot_cell(row: Box) -> Box:
    """Where a row shows its lot size (1, 10, 100 or 1.000)."""
    return row.part(LOT_CELL)


def price_cell(row: Box) -> Box:
    """Where a row shows its price."""
    return row.part(PRICE_CELL)


def has_offer(img: Img, row: Box) -> bool:
    """False for a lot row without offers ("Nenhuma oferta"): no COMPRAR button."""
    button = row.part(BUY_BUTTON)
    middle = Box(button.x, row.y + row.h // 4, button.w, row.h // 2).crop(img)  # the button's height
    distance = np.abs(middle.astype(np.int16) - np.array(ROW_BGR, dtype=np.int16)).max(axis=2)
    return bool((distance <= COLOR_TOLERANCE).mean() <= NO_OFFER_MIN_PLAIN)


def title_cell(first_row: Box, extra_lines: int = 0, chart_button: bool = True) -> Box:
    """Where the item window's title is, from its first price row. Lines under the title (a set's
    name, the quantity in the bank) and an item never sold having no chart button move the rows.
    """
    left, right = TITLE_SPAN_X
    top, bottom = TITLE_SPAN_Y
    shift = extra_lines * LINE_SHIFT + (0.0 if chart_button else NO_CHART_SHIFT)
    height = ROW_HEIGHT * first_row.w
    return Box(
        first_row.x + round(left * first_row.w),
        first_row.y + round((top + shift) * height),
        round((right - left) * first_row.w),
        round((bottom - top) * height),
    )


def title_cells(first_row: Box) -> list[Box]:
    """Where the title can be: with no, one or two extra lines under it, then the same for an
    item never sold (no chart button). The most common first: each is read until one matches.
    Places that start above the screen are left out: a negative position would cut another part of it."""
    cells = [
        title_cell(first_row, lines, chart_button)
        for chart_button in (True, False)
        for lines in range(MAX_EXTRA_LINES + 1)
    ]
    return [cell for cell in cells if cell.y >= 0]


def prepare_for_ocr(cell: Img, scale: int = 3) -> Img:
    """Light text on a dark background -> large dark text on white, with a margin."""
    gray = enlarge(to_gray(cell), scale)
    binary = np.where(gray > otsu_threshold(gray), 0, 255).astype(np.uint8)
    return np.pad(binary, OCR_MARGIN * scale, constant_values=255)


def digit_count(prepared: Img, scale: int = 3) -> int:
    """How many digits a lot or price cell shows, counted by their shapes in the image that
    ``prepare_for_ocr`` made of it at ``scale``: what OCR read can be checked against it."""
    tallest = prepared.shape[0] - 2 * OCR_MARGIN * scale  # the cell's height, without the margin
    ink = (prepared == 0).astype(np.uint8)
    return sum(height >= DIGIT_MIN_HEIGHT * tallest for _, _, _, height, _ in areas(ink))


# ---------------------------------------------------------------- the market window
LIST_BGR = (51, 32, 31)  # background of the market's result list (RGB 31, 32, 51)
# The list is slightly see-through: over Brakmar's lava it reads 27..31, 29..31, 49..51 and shows
# the scenery's outline (Astrub's grey scenery leaves it at its colour). 3 broke it into pieces.
LIST_TOLERANCE = 6
LIST_ASPECT = (0.76, 0.86)  # 531x657 on Fedora, 665x821 on Windows: 0.81
LIST_MIN_HEIGHT = 300
# Edges are read this many pixels inside the list, past the antialiased border
LIST_EDGE_INSET = 2
FIRST_RESULT_SLOT = (0.045, 0.078, 0.955, 0.182)  # left, top, right, bottom, as fractions of the list
EMPTY_SLOT_BACKGROUND = 0.5  # share of plain background above which the slot is empty
# Click targets as fractions of the result list (measured on both systems)
# Jitter: the widest random spread that keeps every click inside its target
# (the search box's clear button and the neighbouring rows stay out of reach).
SEARCH_BOX = (-0.285, 0.033, 0.11, 0.012)  # centre x, centre y, jitter x, jitter y
FIRST_RESULT_JITTER = (0.35, 0.3)  # fraction of the slot


@dataclass(frozen=True)
class Target:
    """A point to click, with the random spread allowed around it."""

    x: int
    y: int
    jitter_x: int
    jitter_y: int


def _longest_run(line: Img) -> tuple[int, int]:
    """Where the longest run of 1 in a line of 0 and 1 starts, and its length."""
    edges = np.diff(np.pad(line.astype(np.int8), 1))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    if not starts.size:
        return 0, 0
    longest = int((ends - starts).argmax())
    return int(starts[longest]), int(ends[longest] - starts[longest])


def _run_from(line: Img, start: int) -> int:
    """How many 1 follow each other in a line of 0 and 1 from ``start`` on."""
    zeros = np.flatnonzero(line[start:] == 0)
    return int(zeros[0]) if zeros.size else len(line) - start


def find_result_list(img: Img) -> Box | None:
    """The market's result list (fixed outline, whatever it shows); None if the market is not open.

    A result's tooltip has the list's colour and covers its right edge, joining it to the inventory
    behind (on Brakmar, Ardonita's search: the list was cut at its first result, and the search box
    clicked was "CATEGORIAS DE RECUR..." under it). The tooltip opens to the right of the result and
    below the list's top, so the list is measured from its left edge (its height) and its top edge
    (its width), which stay clear.
    """
    distance = np.abs(img.astype(np.int16) - np.array(LIST_BGR, dtype=np.int16)).max(axis=2)
    mask = close_gaps((distance <= LIST_TOLERANCE).astype(np.uint8))
    found = []
    for x, y, w, h, _ in areas(mask):
        if h < LIST_MIN_HEIGHT or w <= LIST_EDGE_INSET:
            continue
        top, height = _longest_run(mask[y : y + h, x + LIST_EDGE_INSET])
        if height < LIST_MIN_HEIGHT:
            continue
        top += y
        width = _run_from(mask[top + LIST_EDGE_INSET], x)
        if LIST_ASPECT[0] <= width / height <= LIST_ASPECT[1]:
            found.append(Box(x, top, width, height))
    return max(found, key=lambda box: box.w * box.h) if found else None


def search_box(result_list: Box) -> Target:
    """Where to click to type in the market's search box, from the result list's outline."""
    cx, cy, jx, jy = SEARCH_BOX
    return Target(
        result_list.x + round(cx * result_list.w),
        result_list.y + round(cy * result_list.h),
        max(1, round(jx * result_list.w)),
        max(1, round(jy * result_list.h)),
    )


def first_result(img: Img, result_list: Box) -> Target | None:
    """The first search result's slot, or None when the search found nothing.

    The slot sits at a fixed place in the list. It is empty when it shows only
    the list background; a result row (in any of its colours: normal, hovered,
    selected) covers it.
    """
    left, top, right, bottom = FIRST_RESULT_SLOT
    slot = Box(
        result_list.x + round(left * result_list.w),
        result_list.y + round(top * result_list.h),
        round((right - left) * result_list.w),
        round((bottom - top) * result_list.h),
    )
    distance = np.abs(slot.crop(img).astype(np.int16) - np.array(LIST_BGR, dtype=np.int16)).max(axis=2)
    if float((distance <= LIST_TOLERANCE).mean()) > EMPTY_SLOT_BACKGROUND:
        return None
    jx, jy = FIRST_RESULT_JITTER
    return Target(slot.x + slot.w // 2, slot.y + slot.h // 2, max(1, round(jx * slot.w)), max(1, round(jy * slot.h)))
