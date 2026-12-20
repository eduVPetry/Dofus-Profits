"""The few image operations the program needs to read the screen, on NumPy and Pillow.

They give what OpenCV gives, which the tests check (tests/services/test_image.py). OpenCV itself is not used:
its wheel brings code that cannot be given out with a GPL program (Intel IPP, OpenSSL 1.1.1), and is
half the size of the package.
"""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

_CUBIC = -0.75  # the cubic curve OpenCV uses; Pillow's, -0.5, gives the OCR slightly different letters


def to_gray(img: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """A BGR image in shades of gray."""
    blue, green, red = (img[..., channel].astype(np.int32) for channel in range(3))
    # The usual 0.114, 0.587 and 0.299, as OpenCV rounds them: in units of 1 / 2**15
    return ((blue * 3735 + green * 19235 + red * 9798 + (1 << 14)) >> 15).astype(np.uint8)


def enlarge(gray: NDArray[np.uint8], scale: int) -> NDArray[np.uint8]:
    """A gray image ``scale`` times larger, smoothed (bicubic)."""
    tall = _stretch(gray.astype(np.float64), scale)
    both = _stretch(tall.T, scale).T
    return np.clip(np.rint(both), 0, 255).astype(np.uint8)


def _stretch(img: NDArray[np.float64], scale: int) -> NDArray[np.float64]:
    """The image with ``scale`` times the rows, each a mix of the four nearest."""
    count = img.shape[0]
    where = (np.arange(count * scale) + 0.5) / scale - 0.5  # each new row, in the old ones' positions
    below = np.floor(where).astype(np.intp)
    far = where - below
    weights = [_cubic_weight(far + 1), _cubic_weight(far), _cubic_weight(1 - far), _cubic_weight(2 - far)]
    out = np.zeros((count * scale, *img.shape[1:]), dtype=np.float64)
    for offset, weight in enumerate(weights, start=-1):
        out += img[np.clip(below + offset, 0, count - 1)] * weight[:, np.newaxis]  # the edge rows repeat outside
    return out


def _cubic_weight(distance: NDArray[np.float64]) -> NDArray[np.float64]:
    """How much a row ``distance`` rows away (0 to 2) counts."""
    near = ((_CUBIC + 2) * distance - (_CUBIC + 3)) * distance**2 + 1
    further = ((_CUBIC * distance - 5 * _CUBIC) * distance + 8 * _CUBIC) * distance - 4 * _CUBIC
    return np.where(distance <= 1, near, further)


def otsu_threshold(gray: NDArray[np.uint8]) -> int:
    """The shade that best parts the image in dark (up to it) and light (above it): Otsu's method."""
    counts = np.bincount(gray.ravel(), minlength=256)
    share = counts / counts.sum()
    dark = np.cumsum(share)  # the share of pixels up to each shade
    mean = np.cumsum(share * np.arange(256))
    both = (dark > 1e-7) & (dark < 1 - 1e-7)  # shades with pixels on both sides
    spread = np.zeros(256)
    spread[both] = (mean[-1] * dark[both] - mean[both]) ** 2 / (dark[both] * (1 - dark[both]))
    return int(spread.argmax())


def close_gaps(mask: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """The mask with its gaps of up to two pixels filled."""
    grown = _neighbours(mask, np.maximum, outside=0)
    return _neighbours(grown, np.minimum, outside=1)


def _neighbours(mask: NDArray[np.uint8], choose: Callable[[Any, Any], Any], outside: int) -> NDArray[np.uint8]:
    """Each pixel replaced by the one ``choose`` picks of the 3x3 around it."""
    height, width = mask.shape
    padded = np.pad(mask, 1, constant_values=outside)
    rows = choose(choose(padded[:height], padded[1 : height + 1]), padded[2:])
    result: NDArray[np.uint8] = choose(choose(rows[:, :width], rows[:, 1 : width + 1]), rows[:, 2:])
    return result


def areas(mask: NDArray[np.uint8]) -> list[tuple[int, int, int, int, int]]:
    """The connected areas of a mask of 0 and 1: (x, y, width, height, pixels) of each.

    Pixels that touch at a corner are connected. Each row is cut in runs of 1, and runs that touch
    in neighbouring rows are joined.
    """
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    row, start = np.nonzero(edges == 1)
    end = np.nonzero(edges == -1)[1]  # one past the run's last pixel
    joined = _join_runs(row, start, end, mask.shape[0])

    names, group = np.unique(joined, return_inverse=True)
    left, top = np.full(len(names), mask.shape[1]), np.full(len(names), mask.shape[0])
    right, bottom, pixels = (np.zeros(len(names), dtype=np.intp) for _ in range(3))
    np.minimum.at(left, group, start)
    np.minimum.at(top, group, row)
    np.maximum.at(right, group, end)
    np.maximum.at(bottom, group, row + 1)
    np.add.at(pixels, group, end - start)
    columns = (left, top, right - left, bottom - top, pixels)
    return list(zip(*(column.tolist() for column in columns), strict=True))


def _join_runs(row: NDArray[np.intp], start: NDArray[np.intp], end: NDArray[np.intp], height: int) -> list[int]:
    """The first run of the area each run is in. The runs come sorted by row, then by column."""
    parent = list(range(len(row)))

    def first(run: int) -> int:
        while parent[run] != run:
            parent[run] = parent[parent[run]]
            run = parent[run]
        return run

    starts, ends = start.tolist(), end.tolist()
    of_row = np.searchsorted(row, np.arange(height + 1)).tolist()  # where each row's runs begin
    for y in range(1, height):
        above, here = of_row[y - 1], of_row[y]
        while above < of_row[y] and here < of_row[y + 1]:
            if starts[above] <= ends[here] and starts[here] <= ends[above]:  # they touch, if only at a corner
                one, other = first(above), first(here)
                parent[max(one, other)] = min(one, other)
            if ends[above] < ends[here]:
                above += 1
            else:
                here += 1
    return [first(run) for run in range(len(parent))]


def png(img: NDArray[np.uint8]) -> bytes:
    """A BGR image as the bytes of a PNG file."""
    out = BytesIO()
    Image.fromarray(np.ascontiguousarray(img[..., ::-1])).save(out, "PNG")
    return out.getvalue()
