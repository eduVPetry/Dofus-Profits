from cv2 import bilateralFilter, bitwise_not, copyMakeBorder, cvtColor, imwrite, resize, BORDER_CONSTANT, COLOR_BGR2GRAY, INTER_LINEAR
from pytesseract import image_to_string
from numpy import array
from os import makedirs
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

def preprocess_image(img, upscale=2):
    # Upscale gently (linear avoids overshoot artifacts from cubic)
    h, w = img.shape[:2]
    img = resize(img, (w*upscale, h*upscale), interpolation=INTER_LINEAR)

    # Grayscale + light denoise (don’t thicken strokes)
    gray = cvtColor(img, COLOR_BGR2GRAY)
    gray = bilateralFilter(gray, d=5, sigmaColor=25, sigmaSpace=25)

    # Ensure black text on white helps Tesseract; if your digits are white-on-dark,
    # invert to make digits dark:
    mean = gray.mean()
    # heuristic: if background is darker than text, invert
    if mean < 128:  
        gray = bitwise_not(gray)

    # Add padding so '1' tails aren’t clipped
    gray = copyMakeBorder(gray, 8, 8, 8, 8, BORDER_CONSTANT, value=255)
    return gray

def extract_numbers(img) -> int:
    # Tenta PSM 7 (linha única), cai para PSM 6 se vier vazio.
    cfgs = [
        r'--oem 3 --psm 7 -c user_defined_dpi=300 -c tessedit_char_whitelist=0123456789.,',
        r'--oem 3 --psm 6 -c user_defined_dpi=300 -c tessedit_char_whitelist=0123456789.,',
    ]
    text = ""
    for cfg in cfgs:
        text = image_to_string(img, config=cfg)
        if text.strip():
            break

    # Mantém apenas dígitos e separadores, depois remove todos separadores
    s = sub(r'[^0-9\.,]', '', text)  # remove tudo que não é dígito/ponto/vírgula
    s = s.replace('.', '').replace(',', '')  # remove milhar (ponto e vírgula)
    return int(s) if s.isdigit() else 0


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

def press_esc():
    """Simulate ESC using the keyboard."""
    keyboard.press(Key.esc)
    keyboard.release(Key.esc)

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

def search_store():
    """Perform the search actions using pynput."""

    # Move to the search box and click
    move_mouse_with_randomness(687, 260,
                               x_lower_offset=75,
                               x_upper_offset=75,
                               y_lower_offset=7,
                               y_upper_offset=7,
                               duration=uniform(0.4, 0.75))
    sleep(uniform(0.33, 0.5))
    click_mouse()
    sleep(uniform(0.5, 0.75))
    press_ctrl_v()
    sleep(uniform(0.5, 0.75))

    # Move to the item in the store and click
    move_mouse_with_randomness(1070, 320,
                               x_lower_offset=215,
                               x_upper_offset=215,
                               y_lower_offset=25,
                               y_upper_offset=25,
                               duration=uniform(0.33, 0.75))
    click_mouse()
    sleep(uniform(0.6, 0.75))

def fetch_equipment_price(equipment_name, city) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region = (320, 340, 115, 30)

    # Capture the screen once
    screenshot = capture_screen(region)

    # Debug image
    makedirs("debug_images", exist_ok=True)
    imwrite(f"debug_images/debug_prices_{equipment_name}.png", screenshot)

    # Preprocess the image
    processed_image = preprocess_image(screenshot)

    # Debug processed image
    makedirs("debug_images", exist_ok=True)
    imwrite(f"debug_images/debug_processed_prices_{equipment_name}.png", processed_image)

    # Extract numbers from the region
    price = extract_numbers(processed_image)

    press_esc()  # Close item window
    open_store(STORES[city]['equipment'], uniform(0.33, 0.5))

    return price if price > 0 else -1

def fetch_resource_price(resource_name, city) -> int:
    search_store()

    # Define the region to capture (x1, y1, width, height)
    region = (320, 320, 116, 144)  # Captures the entire column containing all four prices

    # Capture the screen once
    screenshot = capture_screen(region)

    # Debug image
    makedirs("debug_images", exist_ok=True)
    imwrite(f"debug_images/debug_prices_{resource_name}.png", screenshot)  # Save the full region

    # Split the screenshot into four subregions (manually define y-coordinates for each price)
    height = 36
    subregions = [screenshot[i:i+height, :] for i in range(0, 4*height, height)]

    # Preprocess the images and save them for debugging
    processed_images = list(map(preprocess_image, subregions))

    # Debug processed images
    for i in range(len(processed_images)):
        imwrite(f"debug_images/debug_prices_{resource_name}_{i}.png", processed_images[i])

    # Extract prices from each region and calculate unitary price
    prices = [extract_numbers(processed_images[i]) / 10**i for i in range(len(processed_images))]
    print("Prices: ", prices)

    # Filter out non-positive values and perform rounding
    valid_prices = list(map(round, filter(lambda price: price > 0, prices)))
    print("Valid prices: ", valid_prices)

    if not valid_prices:
        return -1

    # if min_price == 1:
    #     return -1

    press_esc()  # Close item window
    open_store(STORES[city]['resource'], uniform(0.33, 0.5))

    return min(valid_prices) 
