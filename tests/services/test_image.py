"""The image steps the program does itself (app/services/image.py), checked against OpenCV.

OpenCV is installed for the tests only: the program does not use it, as the package cannot be given out
with the code inside it (Intel IPP, OpenSSL 1.1.1) that the GPL does not allow. Here it is the answer
key: random images everywhere, and the real captures under ``screenshots/`` when they are present
(git-ignored, kept on the developer's machine).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from app.models.path_utils import REPOSITORY_ROOT
from app.services import image, market_screen

ROUNDS = 300
SCALES = (2, 3, 4)
CAPTURES = sorted((REPOSITORY_ROOT / "screenshots").rglob("*.png"))
needs_captures = pytest.mark.skipif(not CAPTURES, reason="market screenshots not present (git-ignored)")


def _masks() -> Iterator[NDArray[np.uint8]]:
    """Random masks of every size and density, down to a single pixel."""
    rng = np.random.default_rng(1)
    for _ in range(ROUNDS):
        height, width = rng.integers(1, 60, 2)
        yield (rng.random((height, width)) < rng.random()).astype(np.uint8)


def _colour_images() -> Iterator[NDArray[np.uint8]]:
    """Random images: noise, and, like the game's, a few flat colours."""
    rng = np.random.default_rng(2)
    for turn in range(ROUNDS):
        height, width = rng.integers(2, 60, 2)
        noise = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
        palette = rng.integers(0, 256, (int(rng.integers(1, 5)), 3), dtype=np.uint8)
        yield noise if turn % 2 else palette[rng.integers(0, len(palette), (height, width))]


def _cv_gray(img: NDArray[np.uint8]) -> NDArray[np.uint8]:
    return np.asarray(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), dtype=np.uint8)


def _cv_enlarged(gray: NDArray[np.uint8], scale: int) -> NDArray[np.uint8]:
    return np.asarray(cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC), dtype=np.uint8)


def _cv_light_parts(gray: NDArray[np.uint8]) -> NDArray[np.bool_]:
    return np.asarray(cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]) > 0


def _cv_closed(mask: NDArray[np.uint8]) -> NDArray[np.uint8]:
    return np.asarray(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), dtype=np.uint8)


def _cv_areas(mask: NDArray[np.uint8]) -> list[tuple[int, ...]]:
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    return sorted(tuple(row) for row in stats[1:count].tolist())


def _cv_prepared(cell: NDArray[np.uint8], scale: int) -> NDArray[np.uint8]:
    """What prepare_for_ocr did when it used OpenCV."""
    binary = np.where(_cv_light_parts(_cv_enlarged(_cv_gray(cell), scale)), 0, 255).astype(np.uint8)
    margin = 10 * scale
    bordered = cv2.copyMakeBorder(binary, margin, margin, margin, margin, cv2.BORDER_CONSTANT, value=(255,))
    return np.asarray(bordered, dtype=np.uint8)


# ---------------------------------------------------------------- random images
def test_gray_is_opencv_s() -> None:
    for img in _colour_images():
        assert np.array_equal(image.to_gray(img), _cv_gray(img))


def test_enlarging_is_opencv_s_to_one_shade() -> None:
    # OpenCV rounds its weights to speed up; ours are exact
    for img in _colour_images():
        gray = _cv_gray(img)
        for scale in SCALES:
            ours, theirs = image.enlarge(gray, scale), _cv_enlarged(gray, scale)
            assert ours.shape == theirs.shape
            assert np.abs(ours.astype(int) - theirs.astype(int)).max() <= 1


def test_light_and_dark_are_told_apart_as_opencv_does() -> None:
    for img in _colour_images():
        gray = _cv_gray(img)
        assert np.array_equal(gray > image.otsu_threshold(gray), _cv_light_parts(gray))


def test_gaps_are_closed_as_opencv_does() -> None:
    for mask in _masks():
        assert np.array_equal(image.close_gaps(mask), _cv_closed(mask))


def test_areas_are_opencv_s() -> None:
    for mask in _masks():
        assert sorted(image.areas(mask)) == _cv_areas(mask)


# ---------------------------------------------------------------- edge cases
@pytest.mark.parametrize("value", [0, 1])
def test_areas_of_a_plain_mask(value: int) -> None:
    mask = np.full((4, 6), value, np.uint8)
    assert image.areas(mask) == ([(0, 0, 6, 4, 24)] if value else [])


def test_areas_that_touch_at_a_corner_are_one() -> None:
    assert image.areas(np.array([[1, 0], [0, 1]], np.uint8)) == [(0, 0, 2, 2, 2)]


def test_png_keeps_the_colours() -> None:
    img = np.zeros((3, 5, 3), np.uint8)
    img[:] = (10, 120, 250)
    img[1, 2] = (1, 2, 3)
    read = cv2.imdecode(np.frombuffer(image.png(img), np.uint8), cv2.IMREAD_COLOR)
    assert read is not None and np.array_equal(read, img)


# ---------------------------------------------------------------- real captures, when present
@needs_captures
@pytest.mark.parametrize("path", CAPTURES, ids=lambda p: p.stem)
def test_a_real_capture_is_seen_as_opencv_sees_it(path: Path) -> None:
    img = np.asarray(cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR), dtype=np.uint8)

    for colour, tolerance in (
        (market_screen.ROW_BGR, market_screen.COLOR_TOLERANCE),
        (market_screen.LIST_BGR, market_screen.LIST_TOLERANCE),
    ):
        distance = np.abs(img.astype(np.int16) - np.array(colour, dtype=np.int16)).max(axis=2)
        mask = (distance <= tolerance).astype(np.uint8)
        closed = image.close_gaps(mask)
        assert np.array_equal(closed, _cv_closed(mask))
        assert sorted(image.areas(mask)) == _cv_areas(mask)
        assert sorted(image.areas(closed)) == _cv_areas(closed)

    rows = market_screen.find_price_rows(img)
    boxes = [cell(row) for row in rows for cell in (market_screen.lot_cell, market_screen.price_cell)]
    if rows:
        boxes += market_screen.title_cells(rows[0])
    for cell in (box.crop(img) for box in boxes):
        if cell.size == 0:
            continue
        for scale in SCALES:
            ours, theirs = market_screen.prepare_for_ocr(cell, scale), _cv_prepared(cell, scale)
            # A pixel at the very threshold may fall on either side (see the enlarging above)
            assert ours.shape == theirs.shape and (ours != theirs).mean() < 0.001
