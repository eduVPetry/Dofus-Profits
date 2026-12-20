"""Reading prices in the game's market: input, screen capture and OCR.

What to click and where the prices are is found on a screenshot
(``app/services/market_screen.py``); what the text means is decided by pure rules
(``app/services/market_reading.py``). Every input goes through an automation checkpoint,
so the player can always take back control: the abort key, the mouse in the top-left corner or the
game losing the focus stops it.

Setting ``DOFUS_PROFITS_OCR_DEBUG`` to a directory saves, for every item read,
the screenshot and the text OCR found, to diagnose a bad reading.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from random import randint, random, uniform
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from pytesseract import TesseractError, image_to_string

from ..models.config import ReadingOptions
from ..models.i18n import N_, _
from . import automation, kwin_focus, uinput_input
from .automation import pause
from .display_server import wayland_session
from .image import png, to_gray
from .market_reading import (
    Outcome,
    Reading,
    equipment_reading,
    lots_reading,
    parse_lot,
    says_not_for_sale,
    title_matches,
    wrong_item,
)
from .market_screen import (
    Box,
    Img,
    Target,
    digit_count,
    find_price_rows,
    find_result_list,
    first_result,
    has_offer,
    lot_cell,
    prepare_for_ocr,
    price_cell,
    search_box,
    title_cells,
)

if TYPE_CHECKING:
    from pynput.keyboard import Key
    from pynput.mouse import Button

OCR_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789.,"  # one line of digits and separators
TITLE_CONFIG = "--psm 7"  # one line of text
# Enlargement before reading a title: the second is tried when the first does not match
# ("Machado Vôr'Om" reads as "Machado Vôr'0Om" at 3 and exactly at 4, Windows run)
TITLE_SCALES = (3, 4)
PAGE_CONFIG = "--psm 11"  # scattered text
NOTICE_READS = 2  # reads in a row before believing the notice while waiting: the window may still be loading
# Tesseract's language for each game language: accents read correctly. Without its data installed,
# English is used (accents are ignored anyway when names are compared)
OCR_LANGUAGES = {"pt": "por", "en": "eng", "fr": "fra", "es": "spa", "de": "deu"}
OCR_FALLBACK = "eng"
# A click is sent only with the cursor on its target, which the player's hand may have moved it off
POINTER_MARGIN = 3  # how far outside the target's spread still counts, in pixels: the correction movement, and rounding
POINTER_WAIT_SECONDS = 0.3  # how long to wait for the cursor to be reported there: KWin's report may come late
CLICK_TRIES = 3  # how many times to move to a target, before the item is given up
SEARCH_MOVE_SECONDS = (0.4, 0.75)  # how long moving to the search box takes, drawn from this range
# Pauses around the search, each drawn from its range. Too short a one can lose a key, and the search then finds
# nothing or another item, which the title check refuses: a reading is lost, no wrong price is saved
SEARCH_CLICK_WAIT = (0.33, 0.5)  # with the cursor on the search box, before the click
SEARCH_FOCUS_WAIT = (0.2, 0.3)  # after the click, before selecting the previous search
SEARCH_SELECT_WAIT = (0.08, 0.15)  # after selecting it, before the paste
PANEL_POLL_SECONDS = 0.25
SEARCH_POLL_SECONDS = 0.25
# The lot and price cells of an item are read at once, each by its own Tesseract process: starting one
# takes most of a cell's ~45 ms, and an item has up to 4 lots. Read one after another, a resource
# with 4 lots took about 350 ms, against 65 ms in parallel
OCR_WORKERS = 8
OCR_SECONDS = 10  # how long one Tesseract process may take (normally well under 1 s)
DEBUG_DIR_ENV = "DOFUS_PROFITS_OCR_DEBUG"
_USUAL = ReadingOptions()  # for a reading asked for without the player's own options


class Mouse(Protocol):
    """The mouse calls this module makes. pynput's controller and app/services/uinput_input.py's (Wayland) both have them."""

    @property
    def position(self) -> tuple[int, int]:
        """Where the cursor is, in screen pixels; setting it moves the cursor."""
        ...

    @position.setter
    def position(self, value: tuple[int, int]) -> None: ...
    def click(self, button: Button) -> None:
        """Press and release ``button``."""
        ...


class Keyboard(Protocol):
    """The keyboard calls this module makes, met by pynput's controller and app/services/uinput_input.py's."""

    def press(self, key: Key | str) -> None:
        """Press ``key``."""
        ...

    def release(self, key: Key | str) -> None:
        """Release ``key``."""
        ...

    def pressed(self, *keys: Key | str) -> AbstractContextManager[None]:
        """Hold ``keys`` down while the block runs."""
        ...


@dataclass(frozen=True)
class _Gui:
    """GUI handles, created on first use.

    pyautogui and pynput connect to the display server when they are imported,
    so they must not be imported at module load: the program, and its tests,
    could then not be imported without a graphical session.
    """

    mouse: Mouse  # pynput's controllers, or app/services/uinput_input.py's under Wayland
    keyboard: Keyboard
    key: type[Key]
    button: type[Button]
    screenshot: Callable[..., Any]
    screen_width: int
    screen_height: int


_gui: _Gui | None = None


def _get_gui() -> _Gui:
    """The mouse, keyboard and screen capture, imported on first use (they need a desktop)."""
    global _gui
    if _gui is None:  # pragma: no cover - needs a desktop session; faked in tests/services/test_auto.py
        # On Windows, importing pyautogui (``_screen_size``) makes the process DPI-aware, so mouse
        # coordinates and screenshots are both in physical pixels (this happens
        # at import, before any capture).
        # Screenshots come from Pillow directly: pyautogui's own screenshot needs
        # gnome-screenshot on Linux, which KDE does not have. Pillow reads the
        # screen through X (XWayland included); on Windows it is the call
        # pyautogui makes anyway.
        from PIL.ImageGrab import grab

        width, height = _screen_size()  # first: see above
        from pynput.keyboard import Controller as KeyboardController
        from pynput.keyboard import Key
        from pynput.mouse import Button
        from pynput.mouse import Controller as MouseController

        mouse: Mouse = MouseController()
        keyboard: Keyboard = KeyboardController()
        if wayland_session():
            # X input (pynput) does not move the compositor's pointer under Wayland: use
            # kernel virtual devices instead. Where the cursor is comes from KWin when it can tell
            # (X's position is stale there: moves started from it made the cursor jump), else from X.
            mouse, keyboard = uinput_input.create(
                width,
                height,
                start=lambda: MouseController().position,
                where=lambda: kwin_focus.cursor(width, height),
            )
        _gui = _Gui(
            mouse=mouse,
            keyboard=keyboard,
            key=Key,
            button=Button,
            screenshot=grab,
            screen_width=width,
            screen_height=height,
        )
    return _gui


def _screen_size() -> tuple[int, int]:  # pragma: no cover - needs a desktop session
    """The screen's width and height now, in the mouse's coordinates."""
    if sys.platform.startswith("linux"):
        # A new connection each time: X tells the size as a connection opens, and pyautogui keeps
        # the one it opened first, so its answer never changes
        from Xlib.display import Display

        display = Display()
        try:
            screen = display.screen()
            return int(screen.width_in_pixels), int(screen.height_in_pixels)
        finally:
            display.close()
    else:
        from pyautogui import size

        width, height = size()
        return int(width), int(height)


def refresh_screen_size() -> None:
    """Called as a session starts: when the resolution changed, the handles are made again at their next use
    (under Wayland, the virtual mouse covers the screen size it was created with)."""
    global _gui
    if _gui is not None and _screen_size() != (_gui.screen_width, _gui.screen_height):
        _gui = None


def capture_screen() -> Img:
    """The whole screen, in BGR order."""
    shot = np.array(_get_gui().screenshot())
    return np.ascontiguousarray(shot[:, :, 2::-1]).astype(np.uint8)


def _on_screen(target: Target, img: Img) -> Target:
    """Screenshot pixels -> mouse coordinates (they differ if the screenshot is scaled)."""
    gui = _get_gui()
    fx = gui.screen_width / img.shape[1]
    fy = gui.screen_height / img.shape[0]
    return Target(
        round(target.x * fx),
        round(target.y * fy),
        max(1, round(target.jitter_x * fx)),
        max(1, round(target.jitter_y * fy)),
    )


# ---------------------------------------------------------------- input
def click_on(target: Target, *, duration: tuple[float, float], wait: tuple[float, float] = (0.0, 0.0)) -> bool:
    """Move to ``target``, wait and left-click; both times are drawn from a range, in seconds.

    The player may move the mouse meanwhile, and the click would land wherever they left it, maybe in
    another program. A cursor still on the target is clicked; one off it is moved back. False, with
    nothing clicked, when it is off the target every time. A cursor already on the target as this
    starts (``_leave_item``) is not moved again.
    """
    for attempt in range(CLICK_TRIES):
        if attempt > 0 or not _cursor_on(target):
            move_mouse_with_randomness(target, duration=uniform(*duration))
        pause(uniform(*wait))
        if _click_if_on(target):
            return True
    return False


def _cursor_on(target: Target) -> bool:
    """True when the cursor is on ``target``, with ``POINTER_MARGIN`` to spare."""
    x, y = _get_gui().mouse.position  # the last position set, where the system cannot tell it
    return (
        abs(x - target.x) <= target.jitter_x + POINTER_MARGIN and abs(y - target.y) <= target.jitter_y + POINTER_MARGIN
    )


def _click_if_on(target: Target) -> bool:
    """Left-click if the cursor is on ``target``, or gets there in a moment."""
    gui = _get_gui()
    waited = 0.0
    while True:
        automation.checkpoint()
        if _cursor_on(target):
            gui.mouse.click(gui.button.left)
            return True
        if waited >= POINTER_WAIT_SECONDS:
            return False
        pause(automation.POLL_SECONDS)
        waited += automation.POLL_SECONDS


def press_ctrl_a() -> None:
    """Select all the text in the focused field, so a paste replaces it."""
    automation.checkpoint()
    keyboard = _get_gui().keyboard
    with keyboard.pressed(_get_gui().key.ctrl):
        keyboard.press("a")
        keyboard.release("a")


def press_ctrl_v() -> None:
    """Simulate Ctrl+V (paste) using the keyboard."""
    automation.checkpoint()
    keyboard = _get_gui().keyboard
    with keyboard.pressed(_get_gui().key.ctrl):
        keyboard.press("v")
        keyboard.release("v")


def press_esc() -> None:
    """Simulate ESC using the keyboard."""
    automation.checkpoint()
    gui = _get_gui()
    gui.keyboard.press(gui.key.esc)
    gui.keyboard.release(gui.key.esc)


def move_mouse_with_randomness(target: Target, duration: float) -> None:
    """Move the mouse to a target with added human-like randomness."""
    target_x = target.x + randint(-target.jitter_x, target.jitter_x)
    target_y = target.y + randint(-target.jitter_y, target.jitter_y)
    mouse = _get_gui().mouse
    start_x, start_y = mouse.position

    # Calculate steps for smooth movement
    steps = max(1, int(duration * 100))  # Assume 100 steps per second
    for i in range(1, steps + 1):
        automation.checkpoint()
        intermediate_x = start_x + (target_x - start_x) * (i / steps)
        intermediate_y = start_y + (target_y - start_y) * (i / steps)
        mouse.position = (int(intermediate_x), int(intermediate_y))
        sleep(duration / steps)  # Small delay for smoothness

    # Introduce slight over-correction to mimic human imprecision
    if random() > 0.8:  # 20% chance to add a correction movement
        correction_x = target_x + randint(-2, 2)
        correction_y = target_y + randint(-2, 2)
        automation.checkpoint()
        mouse.position = (correction_x, correction_y)
        pause(uniform(0.05, 0.1))
    else:
        automation.checkpoint()
        mouse.position = (target_x, target_y)


# ---------------------------------------------------------------- one item
# Why no price was read; told to the player in the interface's language (``_not_found``)
MARKET_NOT_FOUND = N_("market not found on screen")
NO_SEARCH_RESULT = N_("the search found no item")
NO_PRICE_PANEL = N_("the item's price window did not open")
NOT_FOR_SALE = N_("the item is not for sale at the moment")
UNREADABLE_PRICES = N_("unreadable prices")
NO_OFFERS = N_("no offer in any lot")
ONE_DIGIT_PRICE = N_("price unreadable or of one digit")
OCR_TOO_SLOW = N_("reading the text took too long")
MOUSE_MOVED = N_("the mouse was moved during the reading")


def _open_item(language: str, options: ReadingOptions) -> tuple[Img, str | None]:
    """Search the market for the name on the clipboard and open the first result; notices are read
    in the game's ``language``;
    ``options`` says how long to wait for the results and for the price panel.

    Returns the last screenshot taken and, when the price panel is not on it, the
    reason (for the user and the debug output). Nothing is clicked where nothing
    was found, nor where the player moved the mouse to.
    """
    # Before the first capture: with the game in the background, the capture shows another window and the
    # item was reported as "market not found" instead of the automation stopping (Osso de Chafer, Windows run).
    automation.checkpoint()
    begun = monotonic()
    shot = capture_screen()
    result_list = find_result_list(shot)
    if result_list is None:
        return shot, MARKET_NOT_FOUND
    if not _search_clipboard(_on_screen(search_box(result_list), shot), begun):
        return shot, MOUSE_MOVED
    shot, result = _wait_for_result(result_list, options.search_wait_seconds)
    if result is None:
        return shot, NO_SEARCH_RESULT
    if not click_on(_on_screen(result, shot), duration=(0.5, 0.75)):
        return shot, MOUSE_MOVED
    pause(uniform(0.6, 0.75))
    return _wait_for_prices(result_list, language, options.panel_wait_seconds)


def _search_clipboard(box: Target, begun: float) -> bool:
    """Paste the name on the clipboard into the search ``box``, in place of the previous search. The
    item was ``begun`` at that time. False, with nothing typed, when the player moved the mouse off the box."""
    # After the first item the cursor is already there (``_leave_item``): it was waiting during the capture too
    waited = monotonic() - begun if _cursor_on(box) else 0.0
    shortest, longest = (max(0.0, seconds - waited) for seconds in SEARCH_CLICK_WAIT)
    if not click_on(box, duration=SEARCH_MOVE_SECONDS, wait=(shortest, longest)):
        return False
    pause(uniform(*SEARCH_FOCUS_WAIT))
    # The box keeps the previous search: without selecting it first, the paste was appended
    # to it (seen on Fedora: "MangualMartelo Martel") and the search found nothing.
    press_ctrl_a()
    pause(uniform(*SEARCH_SELECT_WAIT))
    press_ctrl_v()
    pause(uniform(0.75, 1.0))
    return True


def _wait_for_result(result_list: Box, seconds: float) -> tuple[Img, Target | None]:
    """The last screenshot taken and the search's first result on it, or None when none came in ``seconds``."""
    # The results take a moment to appear: on Windows a capture 0.75-1 s after the paste still showed
    # the market's empty "choose a category" state or "no element matches", for items that exist.
    # By the clock: on KDE each capture takes longer than the pause between two of them.
    begun = monotonic()
    while True:
        shot = capture_screen()
        result = first_result(shot, result_list)
        if result is not None or monotonic() - begun >= seconds:
            return shot, result
        pause(SEARCH_POLL_SECONDS)


def _wait_for_prices(result_list: Box, language: str, seconds: float) -> tuple[Img, str | None]:
    """The last screenshot taken and, when the price rows are not on it, the reason: the notice that
    nobody sells the item, read in the game's ``language``, or no rows in ``seconds``."""
    begun = monotonic()
    notices = 0
    while True:
        shot = capture_screen()
        if find_price_rows(shot):
            return shot, None
        out_of_time = monotonic() - begun >= seconds
        # An item nobody sells never shows price rows: look for its notice instead of waiting it out. At the
        # end, on the whole side of the screen, in case the notice is not where it was expected
        area = shot[:, : _left_of_market(result_list)] if out_of_time else _notice_area(shot, result_list)
        try:
            notices = notices + 1 if _not_for_sale(area, language) else 0
        except OcrTimeout:
            return shot, OCR_TOO_SLOW
        if notices >= (1 if out_of_time else NOTICE_READS):
            return shot, NOT_FOR_SALE
        if out_of_time:
            # The list may still have shown the previous search's results when it was checked:
            # if it is empty now, the search found nothing (seen on Fedora).
            return shot, NO_SEARCH_RESULT if first_result(shot, result_list) is None else NO_PRICE_PANEL
        pause(PANEL_POLL_SECONDS)


class OcrTimeout(Exception):
    """Tesseract did not answer in time."""


# The packaged program has no console, so Windows would open one for Tesseract: a black window that takes the
# focus from the game and covers it. pytesseract hides it when it reads an image, but not when it asks for the
# version or the languages, nor does it limit how long those take: ``ask_tesseract`` is used for them instead
if sys.platform == "win32":
    NO_CONSOLE = subprocess.CREATE_NO_WINDOW
else:
    NO_CONSOLE = 0


def ask_tesseract(option: str) -> str:
    """What Tesseract prints for ``option``, with no console window; OcrTimeout when it takes too long."""
    try:
        done = subprocess.run(
            ["tesseract", option],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=OCR_SECONDS,
            check=True,
            creationflags=NO_CONSOLE,
        )
    except subprocess.TimeoutExpired:
        raise OcrTimeout from None
    return done.stdout.decode(errors="replace")  # the languages come after their folder, in Windows' own encoding


def _tesseract(img: Img, config: str, lang: str | None = None) -> str:
    """The text Tesseract finds in an image; OcrTimeout when it takes too long."""
    try:
        return str(image_to_string(img, lang=lang, config=config, timeout=OCR_SECONDS))
    except TesseractError:  # a RuntimeError too
        raise
    except RuntimeError as error:  # how pytesseract reports a timeout, having ended the process
        raise OcrTimeout from error


def _ocr_page(img: Img, language: str) -> str:
    """The text of an area read as a page, in the game's language."""
    return _tesseract(to_gray(img), PAGE_CONFIG, _ocr_language(language))


def _left_of_market(result_list: Box) -> int:
    """The item window opens left of the market window."""
    return max(1, result_list.x - result_list.w // 3)


def _notice_area(shot: Img, result_list: Box) -> Img:
    """Where an item window without offers shows its notice: a small area, read quickly."""
    top = max(0, result_list.y - result_list.h // 8)
    left = max(0, result_list.x - result_list.w * 3 // 2)
    return shot[top : result_list.y + result_list.h // 3, left : _left_of_market(result_list)]


def _not_for_sale(area: Img, language: str) -> bool:
    """True when the item window says, in the game's language, that nobody sells the item."""
    return says_not_for_sale(_ocr_page(area, language), language)


def _ocr(cell: Img) -> str:
    """The digits of a price or lot cell.

    OCR can lose digits ("17.500" read as "17"), and the price would look valid. When the cell shows
    another number of digits, both are told instead: not a number, so the cell counts as unreadable.
    """
    image = prepare_for_ocr(cell)
    text = _tesseract(image, OCR_CONFIG).strip()
    shown = digit_count(image)
    if sum(char.isdigit() for char in text) != shown:
        return f"{text} (of {shown} digits)"
    return text


def _ocr_cells(cells: Sequence[Img]) -> list[str]:
    """The digits of each cell, in the order given, read in parallel (``OCR_WORKERS``)."""
    with ThreadPoolExecutor(max_workers=max(1, min(len(cells), OCR_WORKERS))) as pool:
        return list(pool.map(_ocr, cells))


_installed_languages: list[str] | None = None  # Tesseract's, asked once


def _ocr_language(language: str) -> str:
    """Tesseract's language for the game's ``language`` when its data is installed, else English."""
    global _installed_languages
    if _installed_languages is None:
        _installed_languages = [line.strip() for line in ask_tesseract("--list-langs").splitlines()]
    wanted = OCR_LANGUAGES[language]
    return wanted if wanted in _installed_languages else OCR_FALLBACK


def _ocr_title(cell: Img, language: str, scale: int = TITLE_SCALES[0]) -> str:
    """The item window's title, read at ``scale`` in the game's ``language``."""
    image = prepare_for_ocr(cell, scale)
    return _tesseract(image, TITLE_CONFIG, _ocr_language(language)).strip()


def _read_title(name: str, language: str, shot: Img, first_row: Box) -> tuple[str, bool]:
    """The item window's title, and whether it is the name searched for.

    Both places a title can be are read (set items have one more line), at each scale until
    one matches; the exact-match rule decides, so trying again cannot accept another item.
    """
    first: str | None = None
    for scale in TITLE_SCALES:
        for cell in title_cells(first_row):
            title = _ocr_title(cell.crop(shot), language, scale)
            if title_matches(name, title):
                return title, True
            first = title if first is None else first
    return first or "", False


def _not_found(reason: str) -> Reading:
    """A reading that found no usable price, with why (one of the reasons above, told in the interface's language)."""
    return Reading(Outcome.NOT_FOUND, note=_(reason))


def safe_filename(name: str) -> str:
    """``name`` with accents and anything else unsafe in a file name replaced."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def _debug_save(name: str, shot: Img, texts: list[tuple[str, str]], reading: Reading) -> None:
    """Save the screenshot and the texts read for ``name`` when ``DOFUS_PROFITS_OCR_DEBUG`` is set."""
    directory = os.environ.get(DEBUG_DIR_ENV)
    if not directory:
        return
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}_{safe_filename(name)}"
    # Always: the capture shows why nothing was found
    (folder / f"{stem}.png").write_bytes(png(shot))
    lines = [f"{lot!r} {price!r}" for lot, price in texts] + [repr(reading)]
    (folder / f"{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


# What a market's price rows say: (the OCR texts, for the debug file; the reading)
PriceRule = Callable[[Img, list[Box]], tuple[list[tuple[str, str]], Reading]]


def _read_shot(name: str, language: str, shot: Img, read_prices: PriceRule) -> tuple[list[tuple[str, str]], Reading]:
    """What a screenshot of an open item window says about ``name``: the texts read (for the debug
    file) and the reading. Raises ``OcrTimeout`` when Tesseract takes too long."""
    rows = find_price_rows(shot)
    title, matches = _read_title(name, language, shot, rows[0])
    price_texts, prices = read_prices(shot, rows)
    # Another item opened (or the title was not read): its prices are not this one's
    return [("title", title), *price_texts], prices if matches else wrong_item(title)


def _leave_item(shot: Img) -> None:
    """Close the item window, then move to the search box, where the next item starts. ``shot`` is the
    screenshot its prices are read from meanwhile: the window itself is no longer needed.

    An abort is not raised here, so that the price being read is still saved. The session stays
    aborted: nothing more is sent, and the next item's first checkpoint raises it.
    """
    try:
        press_esc()
        result_list = find_result_list(shot)
        if result_list is not None:
            move_mouse_with_randomness(
                _on_screen(search_box(result_list), shot), duration=uniform(*SEARCH_MOVE_SECONDS)
            )
    except automation.AutomationAborted:
        pass


def _read_item(name: str, language: str, options: ReadingOptions, read_prices: PriceRule) -> Reading:
    """Search ``name``, open the first result and read its price with ``read_prices``. The title
    and the notices are read in the game's ``language``.

    The same steps for every market; only how the price rows are read differs. OCR runs in the
    background while the item window is closed and the mouse goes back to the search box.
    """
    shot, problem = _open_item(language, options)
    texts: list[tuple[str, str]] = []
    if problem is not None:
        reading = _not_found(problem)
    else:
        with ThreadPoolExecutor(max_workers=1) as background:
            ocr = background.submit(_read_shot, name, language, shot, read_prices)
            _leave_item(shot)
            try:
                texts, reading = ocr.result()
            except OcrTimeout:
                reading = _not_found(OCR_TOO_SLOW)  # this item only: the next one may well be read
    _debug_save(name, shot, texts, reading)
    if problem == NOT_FOR_SALE:
        # Its window is open too. Esc is sent only when one opened: with none open, it closes the
        # market itself, and the next search would type into nothing. Nothing is clicked when the
        # search finds nothing, so no window opens then.
        press_esc()
    return reading


def _equipment_prices(shot: Img, rows: list[Box]) -> tuple[list[tuple[str, str]], Reading]:
    """Equipment, and pets and mounts: the first row's price; a single-digit price is treated as an OCR failure."""
    text = _ocr(price_cell(rows[0]).crop(shot))
    reading = equipment_reading(text)
    if reading.outcome is Outcome.NOT_FOUND:
        reading = _not_found(ONE_DIGIT_PRICE)
    return [("1", text)], reading


def _lot_prices(shot: Img, rows: list[Box]) -> tuple[list[tuple[str, str]], Reading]:
    """Items sold in lots: every lot on offer is read and cross-checked, since OCR can drop digits.
    A lot nobody sells ("Nenhuma oferta") is not read: its text could be misread as a price."""
    offered = [row for row in rows if has_offer(shot, row)]
    if not offered:
        return [("lots", "no offer")], _not_found(NO_OFFERS)
    read = _ocr_cells([cell(row).crop(shot) for row in offered for cell in (lot_cell, price_cell)])
    texts = list(zip(read[::2], read[1::2], strict=True))  # (lot, price) of each row
    lots = [lot for lot in (parse_lot(size, total) for size, total in texts) if lot is not None]
    reading = lots_reading(lots)
    if reading.outcome is Outcome.NOT_FOUND:
        reading = _not_found(UNREADABLE_PRICES)
    return texts, reading


def fetch_equipment_price(equipment_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the open market for ``equipment_name`` and read its price, the game in ``language``. The
    creature market's pets and mounts are read with it too: they are sold one by one, like equipment."""
    return _read_item(equipment_name, language, options, _equipment_prices)


def fetch_resource_price(resource_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the resources market for ``resource_name`` and read its cheapest unit price, the game in ``language``."""
    return _read_item(resource_name, language, options, _lot_prices)


def fetch_consumable_price(consumable_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the consumables market for ``consumable_name`` and read its cheapest unit price, the game in ``language``."""
    return _read_item(consumable_name, language, options, _lot_prices)


def fetch_rune_price(rune_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the runes market for ``rune_name`` and read its cheapest unit price, the game in ``language``."""
    return _read_item(rune_name, language, options, _lot_prices)


def fetch_soul_price(soul_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the souls market for the soul stone ``soul_name`` and read its cheapest unit price, the game in ``language``."""
    return _read_item(soul_name, language, options, _lot_prices)


def fetch_creature_price(creature_name: str, language: str, options: ReadingOptions = _USUAL) -> Reading:
    """Search the creatures market for ``creature_name`` (a capturing net, a makina…) and read its cheapest unit price, the game in ``language``."""
    return _read_item(creature_name, language, options, _lot_prices)
