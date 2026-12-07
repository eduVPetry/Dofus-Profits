"""Reading prices in the game's market: input, screen capture and OCR.

What to click and where the prices are is found on a screenshot
(``app/market_screen.py``); what the text means is decided by pure rules
(``app/market_reading.py``). Every input goes through an automation checkpoint
(Q-09): F8, the mouse in the top-left corner or the game losing the focus stops it.

Setting ``DOFUS_PROFITS_OCR_DEBUG`` to a directory saves, for every item read,
the screenshot and the text OCR found, to diagnose a bad reading.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from random import randint, random, uniform
from time import sleep
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
from pytesseract import get_languages, image_to_string

from . import automation, uinput_input
from .automation import pause
from .display_server import wayland_session
from .market_reading import (
    Outcome,
    Reading,
    equipment_reading,
    lots_reading,
    parse_lot,
    title_matches,
    wrong_item,
)
from .market_screen import (
    Box,
    Img,
    Target,
    find_price_rows,
    find_result_list,
    first_result,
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
TITLE_LANGUAGE = "por"  # accents read correctly; without it, English is used (accents are ignored anyway)
PANEL_WAIT_SECONDS = 2.0  # how long to wait for the item's price panel to appear
PANEL_POLL_SECONDS = 0.25
SEARCH_WAIT_SECONDS = 3.0  # how long to wait for the search results, after the first check
SEARCH_POLL_SECONDS = 0.25
DEBUG_DIR_ENV = "DOFUS_PROFITS_OCR_DEBUG"


@dataclass(frozen=True)
class _Gui:
    """GUI handles, created on first use (ARC-04).

    pyautogui and pynput connect to the display server when they are imported,
    so they must not be imported at module load: that made ``import main``
    impossible without a graphical session.
    """

    mouse: Any  # pynput's controllers, or app/uinput_input.py's under Wayland (same calls)
    keyboard: Any
    key: type[Key]
    button: type[Button]
    screenshot: Callable[..., Any]
    screen_width: int
    screen_height: int


_gui: _Gui | None = None


def _get_gui() -> _Gui:
    global _gui
    if _gui is None:
        # Importing pyautogui makes the process DPI-aware on Windows, so mouse
        # coordinates and screenshots are both in physical pixels (this happens
        # at import, before any capture).
        # Screenshots come from Pillow directly: pyautogui's own screenshot needs
        # gnome-screenshot on Linux, which KDE does not have. Pillow reads the
        # screen through X (XWayland included); on Windows it is the call
        # pyautogui makes anyway.
        from PIL.ImageGrab import grab
        from pyautogui import size
        from pynput.keyboard import Controller as KeyboardController
        from pynput.keyboard import Key
        from pynput.mouse import Button
        from pynput.mouse import Controller as MouseController

        width, height = size()
        mouse: Any = MouseController()
        keyboard: Any = KeyboardController()
        if wayland_session():
            # X input (pynput) does not move the compositor's pointer under Wayland: use
            # kernel virtual devices instead. The X pointer still tells where the cursor starts.
            mouse, keyboard = uinput_input.create(width, height, start=lambda: MouseController().position)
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


def capture_screen() -> Img:
    """The whole screen, in OpenCV's BGR order."""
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
def click_mouse() -> None:
    """Perform a left click with the mouse."""
    automation.checkpoint()
    gui = _get_gui()
    gui.mouse.click(gui.button.left)


def double_click_with_hold(hold_duration: float = 0.05, interval: float = 0.1) -> None:
    """Perform a double-click with a hold duration."""
    automation.checkpoint()
    gui = _get_gui()
    # First click with hold
    gui.mouse.press(gui.button.left)
    sleep(hold_duration)  # not abortable on purpose: never leave the button held down
    gui.mouse.release(gui.button.left)
    pause(interval)
    # Second click with hold
    gui.mouse.press(gui.button.left)
    sleep(hold_duration)
    gui.mouse.release(gui.button.left)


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
MARKET_NOT_FOUND = "mercado não encontrado na tela"
NO_SEARCH_RESULT = "a busca não encontrou nenhum item"
NO_PRICE_PANEL = "a janela de preços do item não abriu"
UNREADABLE_PRICES = "preços ilegíveis"


def _open_item() -> tuple[Img, str | None]:
    """Search the market for the name on the clipboard and open the first result.

    Returns the last screenshot taken and, when the price panel is not on it, the
    reason (for the user and the debug output). Nothing is clicked where nothing
    was found.
    """
    # Before the first capture: with the game in the background, the capture shows another window and the
    # item was reported as "market not found" instead of the automation stopping (Osso de Chafer, Windows run).
    automation.checkpoint()
    shot = capture_screen()
    result_list = find_result_list(shot)
    if result_list is None:
        return shot, MARKET_NOT_FOUND

    move_mouse_with_randomness(_on_screen(search_box(result_list), shot), duration=uniform(0.4, 0.75))
    pause(uniform(0.33, 0.5))
    click_mouse()
    pause(uniform(0.5, 0.75))
    # The box keeps the previous search: without selecting it first, the paste was appended
    # to it ("MangualMartelo Martel" in the owner's Fedora run) and the search found nothing.
    press_ctrl_a()
    pause(uniform(0.15, 0.3))
    press_ctrl_v()
    pause(uniform(0.75, 1.0))

    # The results take a moment to appear: on Windows a capture 0.75-1 s after the paste still showed
    # the market's empty "choose a category" state or "no element matches", for items that exist.
    waited = 0.0
    while True:
        shot = capture_screen()
        result = first_result(shot, result_list)
        if result is not None:
            break
        if waited >= SEARCH_WAIT_SECONDS:
            return shot, NO_SEARCH_RESULT
        pause(SEARCH_POLL_SECONDS)
        waited += SEARCH_POLL_SECONDS
    move_mouse_with_randomness(_on_screen(result, shot), duration=uniform(0.5, 0.75))
    click_mouse()
    pause(uniform(0.6, 0.75))

    waited = 0.0
    while True:
        shot = capture_screen()
        if find_price_rows(shot):
            return shot, None
        if waited >= PANEL_WAIT_SECONDS:
            # The list may still have shown the previous search's results when it was checked:
            # if it is empty now, the search found nothing (seen in the owner's Fedora run).
            return shot, NO_SEARCH_RESULT if first_result(shot, result_list) is None else NO_PRICE_PANEL
        pause(PANEL_POLL_SECONDS)
        waited += PANEL_POLL_SECONDS


def _ocr(cell: Img) -> str:
    return str(image_to_string(prepare_for_ocr(cell), config=OCR_CONFIG)).strip()


_title_language: str | None = None


def _ocr_title(cell: Img) -> str:
    global _title_language
    if _title_language is None:
        _title_language = TITLE_LANGUAGE if TITLE_LANGUAGE in get_languages(config="") else "eng"
    return str(image_to_string(prepare_for_ocr(cell), lang=_title_language, config=TITLE_CONFIG)).strip()


def _read_title(name: str, shot: Img, first_row: Box) -> tuple[str, bool]:
    """The item window's title, and whether it is the name searched for.

    Both places a title can be are read (set items have one more line); the exact-match
    rule decides, so trying two places cannot accept another item.
    """
    titles = [_ocr_title(cell.crop(shot)) for cell in title_cells(first_row)]
    for title in titles:
        if title_matches(name, title):
            return title, True
    return titles[0], False


def _not_found(reason: str) -> Reading:
    return Reading(Outcome.NOT_FOUND, note=reason)


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def _debug_save(name: str, shot: Img, texts: list[tuple[str, str]], reading: Reading) -> None:
    directory = os.environ.get(DEBUG_DIR_ENV)
    if not directory:
        return
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}_{safe_filename(name)}"
    cv2.imwrite(str(folder / f"{stem}.png"), shot)  # always: the capture shows why nothing was found
    lines = [f"{lot!r} {price!r}" for lot, price in texts] + [repr(reading)]
    (folder / f"{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def fetch_equipment_price(equipment_name: str) -> Reading:
    shot, problem = _open_item()
    texts: list[tuple[str, str]] = []
    if problem is not None:
        reading = _not_found(problem)
    else:
        rows = find_price_rows(shot)
        title, matches = _read_title(equipment_name, shot, rows[0])
        text = _ocr(price_cell(rows[0]).crop(shot))
        texts = [("título", title), ("1", text)]
        if not matches:
            reading = wrong_item(title)  # another item opened: its price is not this one's
        else:
            reading = equipment_reading(text)
            if reading.outcome is Outcome.NOT_FOUND:
                reading = _not_found("preço ilegível ou de um dígito")
    _debug_save(equipment_name, shot, texts, reading)
    if problem is None:
        # Close the item window. Only when one opened: with none open, Esc closes the market
        # (seen in the owner's first Fedora run). Before, the first result was always clicked,
        # so a window always opened; now nothing is clicked when the search finds nothing (D-10).
        press_esc()
    return reading


def _fetch_lots_price(name: str) -> Reading:
    """Resources and consumables: every lot is read and cross-checked (Q-02, D-5)."""
    shot, problem = _open_item()
    texts: list[tuple[str, str]] = []
    if problem is not None:
        reading = _not_found(problem)
    else:
        rows = find_price_rows(shot)
        title, matches = _read_title(name, shot, rows[0])
        texts = [("título", title)] + [
            (_ocr(lot_cell(row).crop(shot)), _ocr(price_cell(row).crop(shot))) for row in rows
        ]
        if not matches:
            reading = wrong_item(title)  # another item opened: its prices are not this one's
        else:
            lots = [lot for lot in (parse_lot(size, total) for size, total in texts[1:]) if lot is not None]
            reading = lots_reading(lots)
            if reading.outcome is Outcome.NOT_FOUND:
                reading = _not_found(UNREADABLE_PRICES)
    _debug_save(name, shot, texts, reading)
    if problem is None:
        press_esc()  # Close the item window; with no window open, Esc would close the market (D-10)
    return reading


def fetch_resource_price(resource_name: str) -> Reading:
    return _fetch_lots_price(resource_name)


def fetch_consumable_price(consumable_name: str) -> Reading:
    return _fetch_lots_price(consumable_name)
