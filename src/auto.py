from cv2 import cvtColor, imwrite, resize, threshold, COLOR_BGR2GRAY, INTER_CUBIC, THRESH_BINARY, THRESH_OTSU
from pytesseract import image_to_string
from numpy import array
from random import randint, uniform, random
from re import sub
from time import sleep
from pyautogui import screenshot
from pynput.mouse import Controller as MouseController, Button
from pynput.keyboard import Controller as KeyboardController, Key


def capture_screen(region=None):
    """Capture a screenshot of the defined region using OpenCV."""
    _screenshot = screenshot(region=region)  # region = (x1, y1, width, height)
    screenshot_np = array(_screenshot)
    # Convert RGB to BGR for OpenCV compatibility
    return screenshot_np[:, :, ::-1]

def preprocess_image(image):
    """Preprocess the image for better OCR results."""
    # Upscale the image by a factor (e.g., 2x)
    upscale_factor = 2  # Adjust this factor as needed
    height, width = image.shape[:2]
    upscaled_image = resize(image, (width * upscale_factor, height * upscale_factor), interpolation=INTER_CUBIC)

    # Convert to grayscale
    gray = cvtColor(upscaled_image, COLOR_BGR2GRAY)

    # Binarize the image
    _, thresh = threshold(gray, 0, 255, THRESH_BINARY + THRESH_OTSU)

    return thresh

def extract_numbers(image) -> int:
    """Use Tesseract to extract numbers from the image and remove dots."""
    custom_config = r'--oem 3 --psm 6 -c tessedit_char_whitelist=0123456789.'
    text = image_to_string(image, config=custom_config)
    cleaned_text = sub(r'\.', '', text)  # Remove all dots
    try:
        return int(cleaned_text)  # Convert to integer
    except ValueError:
        return 0  # Handle cases where conversion to integer fails

def extract_text(image) -> str:
    """Use Tesseract to extract text from the image."""
    custom_config = (
        r'--oem 3 '
        r'--psm 7 '
        r'-l por '
        # remove or modify whitelist if needed
        # r'-c tessedit_char_whitelist="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789- /áéíóúãõâêôç"'
    )
    text = image_to_string(image, config=custom_config)
    return text.strip()


# Initialize mouse and keyboard controllers
mouse = MouseController()
keyboard = KeyboardController()

def click_mouse():
    """Perform a left click with the mouse."""
    mouse.click(Button.left)

def double_click(interval=0.1):
    """Perform a double-click at the specified coordinates."""
    mouse.click(Button.left)  # First click
    sleep(interval)  # Short delay between clicks
    mouse.click(Button.left)  # Second click

def double_click_with_hold(hold_duration=0.05, interval=0.1):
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

def press_ctrl_v():
    """Simulate Ctrl+V (paste) using the keyboard."""
    with keyboard.pressed(Key.ctrl):
        keyboard.press('v')
        keyboard.release('v')

def move_mouse_with_randomness(x, y, x_lower_offset, x_upper_offset, y_lower_offset, y_upper_offset, duration):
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


STORES = {
    'Bonta': {
        'resource': {
            'x_center': 1475,
            'y_center': 447,
            'x_lower_offset': 53,
            'x_upper_offset': 53,
            'y_lower_offset': 55,
            'y_upper_offset': 55
        },
        'equipment': {
            'x_center': 605,
            'y_center': 301,
            'x_lower_offset': 88,
            'x_upper_offset': 88,
            'y_lower_offset': 54,
            'y_upper_offset': 27
        }
    },
    'Brakmar': {
        'resource': {
            'x_center': 1229,
            'y_center': 240,
            'x_lower_offset': 30,
            'x_upper_offset': 30,
            'y_lower_offset': 60,
            'y_upper_offset': 60
        },
        'equipment': {
            'x_center': 1140,
            'y_center': 612,
            'x_lower_offset': 35,
            'x_upper_offset': 35,
            'y_lower_offset': 75,
            'y_upper_offset': 75
        }
    }
}

def close_store():
    keyboard.press(Key.esc)
    keyboard.release(Key.esc)

def open_store(store_data, duration):
    move_mouse_with_randomness(
        store_data['x_center'],
        store_data['y_center'],
        store_data['x_lower_offset'],
        store_data['x_upper_offset'],
        store_data['y_lower_offset'],
        store_data['y_upper_offset'],
        duration
    )
    double_click_with_hold()


def is_bugged_store(item_name, city, is_resource) -> bool:
    """Detects when the store is bugged and reopens it."""
    # Define the region to capture (x1, y1, width, height)
    region = (609, 333, 263, 33)

    # Capture the screen
    screenshot = capture_screen(region)
    # imwrite(f"debug_images/debug_{item_name}.png", screenshot)

    # Preprocess the image
    processed_image = preprocess_image(screenshot)
    # imwrite(f"debug_images/debug_processed_{item_name}.png", processed_image)

    extracted_name = extract_text(processed_image).rstrip(".")

    # Item was not detected or it is not for sale
    if not extracted_name:
        return False

    # Check if the store is bugged, if true, reopen the store
    if not item_name.startswith(extracted_name):
        close_store()

        store_type = 'resource' if is_resource else 'equipment'
        store_data = STORES[city][store_type]

        open_store(store_data, duration=uniform(0.33, 0.75))
        return True

    return False

def search_store():
    """Perform the search actions using pynput."""

    # Move to the search box and click
    move_mouse_with_randomness(414, 261,
                               x_lower_offset=80,
                               x_upper_offset=80,
                               y_lower_offset=0,
                               y_upper_offset=1,
                               duration=uniform(0.4, 0.75))
    sleep(uniform(0.33, 0.5))
    click_mouse()
    sleep(uniform(0.5, 0.75))
    press_ctrl_v()
    sleep(uniform(0.5, 0.75))

    # Move to the item in the store and click
    move_mouse_with_randomness(889, 307,
                               x_lower_offset=284,
                               x_upper_offset=284,
                               y_lower_offset=15,
                               y_upper_offset=15,
                               duration=uniform(0.33, 0.75))
    click_mouse()
    sleep(uniform(0.33, 0.75))

def fetch_price(item_name, city, is_resource) -> int:
    search_store()
    if is_bugged_store(item_name, city, is_resource):
        search_store()

    # Define the entire region to capture (x1, y1, width, height)
    full_region = (913, 335, 153, 96)  # Captures the entire column containing all three prices

    # Capture the screen once
    full_screenshot = capture_screen(full_region)
    # imwrite(f"debug_images/debug_prices_{item_name}.png", full_screenshot)  # Save the full region

    # Split the image into three subregions (manually define y-coordinates for each price)
    price1_region = full_screenshot[0:32, :]  # Top region (height = 32px)
    if is_resource:
        price2_region = full_screenshot[32:64, :]  # Middle region
        price3_region = full_screenshot[64:96, :]  # Bottom region

    # Preprocess the images
    processed_image1 = preprocess_image(price1_region)
    if is_resource:
        processed_image2 = preprocess_image(price2_region)
        processed_image3 = preprocess_image(price3_region)

    # Save preprocessed images for debugging
    # imwrite(f"debug_images/debug_prices_{item_name}_1.png", processed_image1)
    # if is_resource:
        # imwrite(f"debug_images/debug_prices_{item_name}_2.png", processed_image2)
        # imwrite(f"debug_images/debug_prices_{item_name}_3.png", processed_image3)

    # Extract numbers from each region
    prices = [extract_numbers(processed_image1)]

    if is_resource:
        prices.append(extract_numbers(processed_image2) / 10)
        prices.append(extract_numbers(processed_image3) / 100)

    # Filter out non-positive values and perform rounding
    valid_prices = list(map(round, filter(lambda price: price > 0, prices)))

    if not valid_prices:
        return -1

    min_price = min(valid_prices)

    if min_price == 1:
        return -1

    return min_price
