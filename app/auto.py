from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from random import randint, random, uniform
from re import sub
from time import sleep
from typing import TYPE_CHECKING, Any, Callable, TypeAlias

import numpy as np
from cv2 import (
    COLOR_BGR2GRAY,
    INTER_CUBIC,
    THRESH_BINARY,
    THRESH_OTSU,
    cvtColor,
    resize,
    threshold,
)
from numpy.typing import NDArray
from pytesseract import image_to_string

from . import automation
from .automation import pause

if TYPE_CHECKING:
    from pynput.keyboard import Controller as KeyboardController
    from pynput.keyboard import Key
    from pynput.mouse import Button
    from pynput.mouse import Controller as MouseController

Img: TypeAlias = NDArray[np.uint8]


REFERENCE_WIDTH = 1360
REFERENCE_HEIGHT = 768

BASE_SEARCH_BOX = {
    "x": 491 / REFERENCE_WIDTH,
    "y": 186 / REFERENCE_HEIGHT,
    "x_offset": 55 / REFERENCE_WIDTH,
    "y_offset": 4 / REFERENCE_HEIGHT,
}

BASE_FIRST_ITEM = {
    "x": 761 / REFERENCE_WIDTH,
    "y": 228 / REFERENCE_HEIGHT,
    "x_offset": 153 / REFERENCE_WIDTH,
    "y_offset": 20 / REFERENCE_HEIGHT,
}

BASE_EQUIPMENT_PRICE_REGION = (
    235 / REFERENCE_WIDTH,
    265 / REFERENCE_HEIGHT,
    84 / REFERENCE_WIDTH,
    20 / REFERENCE_HEIGHT,
)
BASE_EQUIPMENT_PRICE_REGION_FALLBACK = (
    235 / REFERENCE_WIDTH,
    253 / REFERENCE_HEIGHT,
    84 / REFERENCE_WIDTH,
    20 / REFERENCE_HEIGHT,
)  # prev[1] -= 12
BASE_RESOURCE_PRICE_REGION = (
    220 / REFERENCE_WIDTH,
    254 / REFERENCE_HEIGHT,
    98 / REFERENCE_WIDTH,
    102 / REFERENCE_HEIGHT,
)
BASE_RESOURCE_PRICE_REGION_FALLBACK = (
    220 / REFERENCE_WIDTH,
    264 / REFERENCE_HEIGHT,
    98 / REFERENCE_WIDTH,
    102 / REFERENCE_HEIGHT,
)  # prev[1] += 10
BASE_CONSUMABLE_PRICE_REGION = (
    222 / REFERENCE_WIDTH,
    252 / REFERENCE_HEIGHT,
    96 / REFERENCE_WIDTH,
    100 / REFERENCE_HEIGHT,
)


@dataclass(frozen=True)
class _Gui:
    """GUI handles, created on first use (ARC-04).

    pyautogui and pynput connect to the display server when they are imported,
    so they must not be imported at module load: that made ``import main``
    impossible without a graphical session.
    """

    mouse: MouseController
    keyboard: KeyboardController
    key: type[Key]
    button: type[Button]
    screenshot: Callable[..., Any]
    screen_width: int
    screen_height: int


_gui: _Gui | None = None


def _get_gui() -> _Gui:
    global _gui
    if _gui is None:
        from pyautogui import screenshot, size
        from pynput.keyboard import Controller as KeyboardController
        from pynput.keyboard import Key
        from pynput.mouse import Button
        from pynput.mouse import Controller as MouseController

        width, height = size()
        _gui = _Gui(
            mouse=MouseController(),
            keyboard=KeyboardController(),
            key=Key,
            button=Button,
            screenshot=screenshot,
            screen_width=width,
            screen_height=height,
        )
    return _gui


def capture_screen(region: tuple[int, int, int, int] | None = None) -> Img:
    """Capture a screenshot of the defined region using OpenCV."""
    shot = _get_gui().screenshot(region=region)  # region = (x1, y1, width, height)
    np_shot = np.array(shot)
    # Convert RGB to BGR for OpenCV compatibility
    return np_shot[:, :, ::-1]


def preprocess_image(img: Img, upscale_factor: int = 2) -> Img:
    """Preprocess the image for better OCR results."""
    height, width = img.shape[:2]
    upscaled_image = resize(img, (width * upscale_factor, height * upscale_factor), interpolation=INTER_CUBIC)

    # Convert to grayscale
    gray = cvtColor(upscaled_image, COLOR_BGR2GRAY)

    # Binarize the image
    _, thresh = threshold(gray, 0, 255, THRESH_BINARY + THRESH_OTSU)

    return thresh.astype(np.uint8)


def extract_numbers(img: Img) -> int:
    """Use Tesseract to extract numbers from the image and remove dots."""
    custom_config = r"--oem 3 --psm 6 -c tessedit_char_whitelist=0123456789."
    text = image_to_string(img, config=custom_config)
    cleaned_text = sub(r"\.", "", text)  # Remove all dots
    try:
        return int(cleaned_text)  # Convert to integer
    except ValueError:
        return 0  # Handle cases where conversion to integer fails


def denorm_x(x: float, screen_w: int | None = None) -> int:
    return round(x * (screen_w if screen_w is not None else _get_gui().screen_width))


def denorm_y(y: float, screen_h: int | None = None) -> int:
    return round(y * (screen_h if screen_h is not None else _get_gui().screen_height))


def denorm_click_target(
    target: dict[str, float], screen_w: int | None = None, screen_h: int | None = None
) -> dict[str, int]:
    return {
        "x": denorm_x(target["x"], screen_w),
        "y": denorm_y(target["y"], screen_h),
        "x_offset": max(1, denorm_x(target["x_offset"], screen_w)),
        "y_offset": max(1, denorm_y(target["y_offset"], screen_h)),
    }


def denorm_region(
    x: float,
    y: float,
    w: float,
    h: float,
    screen_w: int | None = None,
    screen_h: int | None = None,
) -> tuple[int, int, int, int]:
    return (
        denorm_x(x, screen_w),
        denorm_y(y, screen_h),
        max(1, denorm_x(w, screen_w)),
        max(1, denorm_y(h, screen_h)),
    )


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


def move_mouse_with_randomness(
    x: int,
    y: int,
    x_offset: int,
    y_offset: int,
    duration: float,
) -> None:
    """Move the mouse to a position with added human-like randomness."""
    target_x = x + randint(-x_offset, x_offset)
    target_y = y + randint(-y_offset, y_offset)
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


def search_store() -> None:
    """Perform the search actions using pynput."""
    search_box = denorm_click_target(BASE_SEARCH_BOX)
    first_item = denorm_click_target(BASE_FIRST_ITEM)

    # Move to the search box and click
    move_mouse_with_randomness(
        x=search_box["x"],
        y=search_box["y"],
        x_offset=search_box["x_offset"],
        y_offset=search_box["y_offset"],
        duration=uniform(0.4, 0.75),
    )
    pause(uniform(0.33, 0.5))
    click_mouse()
    pause(uniform(0.5, 0.75))
    press_ctrl_v()
    pause(uniform(0.75, 1.0))

    # Move to the item in the store and click
    move_mouse_with_randomness(
        x=first_item["x"],
        y=first_item["y"],
        x_offset=first_item["x_offset"],
        y_offset=first_item["y_offset"],
        duration=uniform(0.5, 0.75),
    )
    click_mouse()
    pause(uniform(0.6, 0.75))


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)  # Overwrites invalid characters
    return name


def fetch_equipment_price(equipment_name: str, city: str) -> int:
    search_store()
    price = _read_equipment_price()
    press_esc()  # Close item window
    return price


def _read_equipment_price() -> int:

    # Define the region to capture (x1, y1, width, height)
    region = denorm_region(*BASE_EQUIPMENT_PRICE_REGION)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_try1_{safe_filename(equipment_name)}.png", shot)

    # Preprocess the image
    processed_image = preprocess_image(shot)

    # Debug processed image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_processed_prices_try1_{safe_filename(equipment_name)}.png", processed_image)

    # Extract numbers from the region
    price = extract_numbers(processed_image)

    # Fallback
    if not price:
        # Define the region to capture (x1, y1, width, height)
        fallback_region = denorm_region(*BASE_EQUIPMENT_PRICE_REGION_FALLBACK)

        # Capture the screen once
        shot = capture_screen(fallback_region)

        # Debug image
        # makedirs("debug_images", exist_ok=True)
        # imwrite(f"debug_images/debug_prices_try2_{safe_filename(equipment_name)}.png", shot)

        # Preprocess the image
        processed_image = preprocess_image(shot)

        # Debug processed image
        # makedirs("debug_images", exist_ok=True)
        # imwrite(f"debug_images/debug_processed_prices_try2_{safe_filename(equipment_name)}.png", processed_image)

        # Extract numbers from the region
        price = extract_numbers(processed_image)

    return price if price > 9 else -1


def fetch_resource_price(resource_name: str, city: str) -> int:
    search_store()
    price = _read_resource_price(resource_name)
    if price != -1:
        press_esc()  # Close item window (not pressed when nothing was read, as before: see D-10)
    return price


def _read_resource_price(resource_name: str) -> int:

    # Define the region to capture (x1, y1, width, height)
    region_key: tuple[float, float, float, float] = BASE_RESOURCE_PRICE_REGION
    if resource_name in {
        "Fragmento de Anomalia",
        "Loop Atemporal",
        "Loop Temporal",
        "Relíquia de Bebemoth",
    } or resource_name.startswith("Essência d"):
        region_key = BASE_RESOURCE_PRICE_REGION_FALLBACK

    region = denorm_region(*region_key)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_{safe_filename(resource_name)}.png", shot)  # Save the full region

    # Split the screenshot into four subregions
    height = region[-1] // 4
    subregions: list[Img] = [shot[i : i + height, :] for i in range(0, 4 * height, height)]

    # Preprocess the images and save them for debugging
    processed_images: list[Img] = list(map(preprocess_image, subregions))

    # Debug processed images
    # for i in range(len(processed_images)):
    #     imwrite(f"debug_images/debug_prices_{safe_filename(resource_name)}_{i}.png", processed_images[i])

    # Extract prices from each region and calculate unitary price
    prices: list[float] = [extract_numbers(processed_images[i]) / 10**i for i in range(len(processed_images))]

    # Filter out non-positive values and perform rounding
    valid_prices: list[int] = list(map(round, filter(lambda price: price > 9, prices)))

    if not valid_prices:
        return -1

    return min(valid_prices)


def fetch_consumable_price(consumable_name: str, city: str) -> int:
    search_store()
    price = _read_consumable_price(consumable_name)
    if price != -1:
        press_esc()  # Close item window (not pressed when nothing was read, as before: see D-10)
    return price


def _read_consumable_price(consumable_name: str) -> int:

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = denorm_region(*BASE_CONSUMABLE_PRICE_REGION)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_{safe_filename(consumable_name)}.png", shot)  # Save the full region

    # Split the screenshot into four subregions
    height = region[-1] // 4
    subregions: list[Img] = [shot[i : i + height, :] for i in range(0, 4 * height, height)]

    # Preprocess the images and save them for debugging
    processed_images: list[Img] = list(map(preprocess_image, subregions))

    # Debug processed images
    # for i in range(len(processed_images)):
    #     imwrite(f"debug_images/debug_prices_{safe_filename(consumable_name)}_{i}.png", processed_images[i])

    # Extract prices from each region and calculate unitary price
    prices: list[float] = [extract_numbers(processed_images[i]) / 10**i for i in range(len(processed_images))]

    # Filter out non-positive values and perform rounding
    valid_prices = list(map(round, filter(lambda price: price > 9, prices)))

    if not valid_prices:
        return -1

    return min(valid_prices)
