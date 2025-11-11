from __future__ import annotations

import re
import unicodedata
from contextlib import AbstractContextManager
from random import randint, random, uniform
from re import sub
from time import sleep
from typing import TypeAlias, TypedDict, cast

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
from pyautogui import screenshot
from pynput.keyboard import Controller as KeyboardController
from pynput.keyboard import Key
from pynput.mouse import Button
from pynput.mouse import Controller as MouseController
from pytesseract import image_to_string

Img: TypeAlias = NDArray[np.uint8]


class StoreData(TypedDict):
    x_center: int
    y_center: int
    x_offset: int
    y_offset: int


class StoreEntry(TypedDict):
    resource: StoreData
    equipment: StoreData


def capture_screen(region: tuple[int, int, int, int] | None = None) -> Img:
    """Capture a screenshot of the defined region using OpenCV."""
    shot = screenshot(region=region)  # region = (x1, y1, width, height)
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


# Initialize mouse and keyboard controllers
mouse = MouseController()
keyboard = KeyboardController()


def click_mouse() -> None:
    """Perform a left click with the mouse."""
    mouse.click(Button.left)


def double_click_with_hold(hold_duration: float = 0.05, interval: float = 0.1) -> None:
    """Perform a double-click with a hold duration."""
    # First click with hold
    mouse.press(Button.left)
    sleep(hold_duration)
    mouse.release(Button.left)
    sleep(interval)
    # Second click with hold
    mouse.press(Button.left)
    sleep(hold_duration)
    mouse.release(Button.left)


def press_ctrl_v() -> None:
    """Simulate Ctrl+V (paste) using the keyboard."""
    with cast(AbstractContextManager, keyboard.pressed(Key.ctrl)):
        keyboard.press("v")
        keyboard.release("v")


def press_esc() -> None:
    """Simulate ESC using the keyboard."""
    keyboard.press(Key.esc)
    keyboard.release(Key.esc)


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
    start_x, start_y = mouse.position

    # Calculate steps for smooth movement
    steps = max(1, int(duration * 100))  # Assume 100 steps per second
    for i in range(1, steps + 1):
        intermediate_x = start_x + (target_x - start_x) * (i / steps)
        intermediate_y = start_y + (target_y - start_y) * (i / steps)
        mouse.position = (int(intermediate_x), int(intermediate_y))
        sleep(duration / steps)  # Small delay for smoothness

    # Introduce slight over-correction to mimic human imprecision
    if random() > 0.8:  # 20% chance to add a correction movement
        correction_x = target_x + randint(-2, 2)
        correction_y = target_y + randint(-2, 2)
        mouse.position = (correction_x, correction_y)
        sleep(uniform(0.05, 0.1))
    else:
        mouse.position = (target_x, target_y)


STORES: dict[str, StoreEntry] = {
    "Bonta": {
        "resource": {
            "x_center": 1475,
            "y_center": 447,
            "x_offset": 53,
            "y_offset": 55,
        },
        "equipment": {
            "x_center": 605,
            "y_center": 301,
            "x_offset": 88,
            "y_offset": 27,
        },
    },
    "Brakmar": {
        "resource": {
            "x_center": 1229,
            "y_center": 240,
            "x_offset": 30,
            "y_offset": 60,
        },
        "equipment": {
            "x_center": 1140,
            "y_center": 612,
            "x_offset": 35,
            "y_offset": 75,
        },
    },
}


def close_store() -> None:
    keyboard.press(Key.esc)
    keyboard.release(Key.esc)


def open_store(store_data: StoreData, duration: float) -> None:
    move_mouse_with_randomness(
        store_data["x_center"],
        store_data["y_center"],
        store_data["x_offset"],
        store_data["y_offset"],
        duration,
    )
    double_click_with_hold()


def search_store() -> None:
    """Perform the search actions using pynput."""

    # Move to the search box and click
    move_mouse_with_randomness(
        x=465,
        y=175,
        x_offset=45,
        y_offset=4,
        duration=uniform(0.4, 0.75),
    )
    sleep(uniform(0.33, 0.5))
    click_mouse()
    sleep(uniform(0.5, 0.75))
    press_ctrl_v()
    sleep(uniform(0.5, 0.75))

    # Move to the item in the store and click
    move_mouse_with_randomness(
        x=715,
        y=210,
        x_offset=140,
        y_offset=10,
        duration=uniform(0.33, 0.75),
    )
    click_mouse()
    sleep(uniform(0.6, 0.75))


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)  # Substitui caracteres inválidos
    return name


def fetch_equipment_price(equipment_name: str, city: str) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = (222, 230, 81, 18)  # (320, 340, 115, 30)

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
        region = (222, 218, 81, 18)

        # Capture the screen once
        shot = capture_screen(region)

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

    press_esc()  # Close item window
    # open_store(STORES[city]['equipment'], uniform(0.33, 0.5))

    return price if price > 9 else -1


def fetch_resource_price(resource_name: str, city: str) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = (222, 220, 81, 94)
    if resource_name in {
        "Fragmento de Anomalia",
        "Loop Atemporal",
        "Loop Temporal",
        "Relíquia de Bebemoth",
    } or resource_name.startswith("Essência d"):
        region = (222, 230, 81, 94)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_{safe_filename(resource_name)}.png", shot)  # Save the full region

    # Split the screenshot into four subregions
    height = region[3] // 4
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

    press_esc()  # Close item window
    # open_store(STORES[city]['resource'], uniform(0.33, 0.5))

    return min(valid_prices)


def fetch_consumable_price(consumable_name: str, city: str) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = (222, 218, 81, 94)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_{safe_filename(consumable_name)}.png", shot)  # Save the full region

    # Split the screenshot into four subregions
    height = region[3] // 4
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

    press_esc()  # Close item window
    # open_store(STORES[city]['resource'], uniform(0.33, 0.5))

    return min(valid_prices)
