from __future__ import annotations

from contextlib import AbstractContextManager
from typing import TypedDict, cast

from cv2 import (
    boundingRect,
    findNonZero,
    resize,
    cvtColor,
    split,
    inRange,
    bitwise_or,
    bitwise_and,
    subtract,
    max as cv_max,
    threshold,
    morphologyEx,
    getStructuringElement,
    copyMakeBorder,
    countNonZero,
    imwrite,
    BORDER_CONSTANT,
    MORPH_CLOSE,
    COLOR_BGR2HSV,
    INTER_LINEAR,
    THRESH_BINARY,
    THRESH_OTSU,
)
from pytesseract import image_to_string
import numpy as np
from os import makedirs
from random import randint, uniform, random
from re import sub
from time import sleep
from pyautogui import screenshot
from pynput.mouse import Controller as MouseController, Button
from pynput.keyboard import Controller as KeyboardController, Key


# Type aliases
from numpy.typing import NDArray
Img = NDArray[np.uint8]

class StoreData(TypedDict):
    x_center: int
    y_center: int
    x_lower_offset: int
    x_upper_offset: int
    y_lower_offset: int
    y_upper_offset: int

class StoreEntry(TypedDict):
    resource: StoreData
    equipment: StoreData


def capture_screen(region: tuple[int, int, int, int] | None = None) -> Img:
    """Capture a screenshot of the defined region using OpenCV."""
    shot = screenshot(region=region)  # region = (x1, y1, width, height)
    np_shot = np.array(shot)
    # Convert RGB to BGR for OpenCV compatibility
    return np_shot[:, :, ::-1]


def preprocess_image(img: Img, upscale: int = 2) -> Img:
    """
    Returns a binarized (black digits on white) single-channel image
    robust to white and reddish text on dark UI backgrounds.
    """
    # Upscale gently
    h, w = img.shape[:2]
    img = resize(img, (w * upscale, h * upscale), interpolation=INTER_LINEAR).astype(np.uint8)

    # HSV segmentation
    hsv = cvtColor(img, COLOR_BGR2HSV)
    _, S, V = split(hsv)
    B, G, R = split(img)

    # White text (tolerant to antialiasing): score = V - 0.66*S
    white_score = subtract(V, (2 * S) // 3)
    _, white_mask = threshold(white_score, 180, 255, THRESH_BINARY)

    # Red text: two hue bands + R-channel dominance (avoids orange leaks)
    lower_h1 = np.array((0, 80, 120), dtype=np.uint8)
    upper_h1 = np.array((10, 255, 255), dtype=np.uint8)
    red_h1 = inRange(hsv, lower_h1, upper_h1)
    lower_h2 = np.array((170, 80, 120), dtype=np.uint8)
    upper_h2 = np.array((180, 255, 255), dtype=np.uint8)
    red_h2 = inRange(hsv, lower_h2, upper_h2)
    red_h = bitwise_or(red_h1, red_h2)
    diff = subtract(R, cv_max(G, B))
    lower = np.full_like(diff, 20, dtype=np.uint8)
    upper = np.full_like(diff, 255, dtype=np.uint8)
    r_dom = inRange(diff, lower, upper)
    red_mask = bitwise_and(red_h, r_dom)

    # Combine + light cleanup (keep strokes sharp)
    mask = bitwise_or(white_mask, red_mask)
    k = getStructuringElement(0, (3, 3))  # MORPH_RECT == 0
    mask = morphologyEx(mask, MORPH_CLOSE, k, iterations=1)

    # Fallback: if too sparse (pale reds etc.), use fused luminance + Otsu
    if countNonZero(mask) < 20:
        lumin = ((R.astype(np.uint16) * 2 + G + B) // 4).astype(np.uint8)
        redness = np.clip(subtract(R, cv_max(G, B)), 0, 255).astype(np.uint8)
        fused = np.maximum(lumin, redness)
        _, mask = threshold(fused, 0, 255, THRESH_BINARY | THRESH_OTSU)

    # Black digits on white for Tesseract
    bin_img = 255 - mask
    bin_img = copyMakeBorder(bin_img, 8, 8, 8, 8, BORDER_CONSTANT, value=255).astype(np.uint8)
    return cast(Img, bin_img)


def tight_crop(bin_img: Img) -> Img:
    nz = findNonZero(255 - bin_img)  # black pixels
    if nz is None:
        return bin_img
    x, y, w, h = boundingRect(nz)
    cropped = bin_img[y : y + h, x : x + w]
    return copyMakeBorder(cropped, 4, 4, 4, 4, BORDER_CONSTANT, value=255).astype(np.uint8)


OCR_CFGS: list[str] = [
    # Try single word first; LSTM only; no auto-invert; no dictionaries
    (
        "--oem 1 --psm 8 -c user_defined_dpi=300 "
        "-c tessedit_do_invert=0 "
        "-c tessedit_char_whitelist=0123456789., "
        "-c classify_bln_numeric_mode=1 "
        "-c load_system_dawg=0 -c load_freq_dawg=0"
    ),
    # Fallback to single line
    (
        "--oem 1 --psm 7 -c user_defined_dpi=300 "
        "-c tessedit_do_invert=0 "
        "-c tessedit_char_whitelist=0123456789., "
        "-c classify_bln_numeric_mode=1 "
        "-c load_system_dawg=0 -c load_freq_dawg=0"
    ),
]


def extract_numbers(img: Img) -> int:
    img = tight_crop(img)
    text: str = ""
    for cfg in OCR_CFGS:
        text = image_to_string(img, config=cfg)
        if text.strip():
            break
    s = sub(r"[^0-9\.,]", "", text)
    s = s.replace(".", "").replace(",", "")
    return int(s) if s.isdigit() else 0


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
    x_lower_offset: int,
    x_upper_offset: int,
    y_lower_offset: int,
    y_upper_offset: int,
    duration: float
) -> None:
    """Move the mouse to a position with added human-like randomness."""
    target_x = x + randint(-x_lower_offset, x_upper_offset)
    target_y = y + randint(-y_lower_offset, y_upper_offset)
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
            "x_lower_offset": 53,
            "x_upper_offset": 53,
            "y_lower_offset": 55,
            "y_upper_offset": 55,
        },
        "equipment": {
            "x_center": 605,
            "y_center": 301,
            "x_lower_offset": 88,
            "x_upper_offset": 88,
            "y_lower_offset": 54,
            "y_upper_offset": 27,
        },
    },
    "Brakmar": {
        "resource": {
            "x_center": 1229,
            "y_center": 240,
            "x_lower_offset": 30,
            "x_upper_offset": 30,
            "y_lower_offset": 60,
            "y_upper_offset": 60,
        },
        "equipment": {
            "x_center": 1140,
            "y_center": 612,
            "x_lower_offset": 35,
            "x_upper_offset": 35,
            "y_lower_offset": 75,
            "y_upper_offset": 75,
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
        store_data["x_lower_offset"],
        store_data["x_upper_offset"],
        store_data["y_lower_offset"],
        store_data["y_upper_offset"],
        duration,
    )
    double_click_with_hold()


def search_store() -> None:
    """Perform the search actions using pynput."""

    # Move to the search box and click
    move_mouse_with_randomness(
        x= 465,
        y= 175,
        x_lower_offset=45,
        x_upper_offset=45,
        y_lower_offset=4,
        y_upper_offset=4,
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
        x_lower_offset=140,
        x_upper_offset=140,
        y_lower_offset=10,
        y_upper_offset=10,
        duration=uniform(0.33, 0.75),
    )
    click_mouse()
    sleep(uniform(0.6, 0.75))


def fetch_equipment_price(equipment_name: str, city: str) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = (230, 225, 75, 15)  # (320, 340, 115, 30)

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_try1_{equipment_name}.png", shot)

    # Preprocess the image
    processed_image = preprocess_image(shot)

    # Debug processed image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_processed_prices_try1_{equipment_name}.png", processed_image)

    # Extract numbers from the region
    price = extract_numbers(processed_image)

    if not price:
        # Define the region to capture (x1, y1, width, height)
        region = (235, 205, 70, 13)

        # Capture the screen once
        shot = capture_screen(region)

        # Debug image
        # makedirs("debug_images", exist_ok=True)
        # imwrite(f"debug_images/debug_prices_try2_{equipment_name}.png", shot)

        # Preprocess the image
        processed_image = preprocess_image(shot)

        # Debug processed image
        # makedirs("debug_images", exist_ok=True)
        # imwrite(f"debug_images/debug_processed_prices_try2_{equipment_name}.png", processed_image)

        # Extract numbers from the region
        price = extract_numbers(processed_image)

    press_esc()  # Close item window
    # open_store(STORES[city]['equipment'], uniform(0.33, 0.5))

    return price if price > 9 else -1


def fetch_resource_price(resource_name: str, city: str) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region: tuple[int, int, int, int] = (214, 214, 92, 92)  # Captures the entire column containing all four prices

    # Capture the screen once
    shot = capture_screen(region)

    # Debug image
    # makedirs("debug_images", exist_ok=True)
    # imwrite(f"debug_images/debug_prices_{resource_name}.png", shot)  # Save the full region

    # Split the screenshot into four subregions (manually define y-coordinates for each price)
    height = 23
    subregions: list[Img] = [shot[i : i + height, :] for i in range(0, 4 * height, height)]

    # Preprocess the images and save them for debugging
    processed_images: list[Img] = list(map(preprocess_image, subregions))

    # Debug processed images
    # for i in range(len(processed_images)):
    #     imwrite(f"debug_images/debug_prices_{resource_name}_{i}.png", processed_images[i])

    # Extract prices from each region and calculate unitary price
    prices: list[float] = [
        extract_numbers(processed_images[i]) / 10**i
        for i in range(len(processed_images))
    ]

    # Filter out non-positive values and perform rounding
    valid_prices = list(map(round, filter(lambda price: price > 9, prices)))

    if not valid_prices:
        return -1

    press_esc()  # Close item window
    # open_store(STORES[city]['resource'], uniform(0.33, 0.5))

    return min(valid_prices)
