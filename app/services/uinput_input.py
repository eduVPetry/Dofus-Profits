"""Mouse and keyboard through kernel virtual devices (Linux ``/dev/uinput``), for Wayland.

Under a Wayland session the game runs on XWayland, but X input injection (XTest,
used by pynput) only moves XWayland's own pointer: the compositor keeps the real
one. Seen on Fedora with KDE: the cursor jumped between two places and the
search box was never clicked, while keys did arrive. A uinput device is seen by
the compositor like a real mouse and keyboard, so the cursor really moves and the
click lands where it is.

The pointer is an absolute device (like a virtual machine's tablet) whose range
is the screen in pixels; the compositor maps it to the screen. The keyboard is a
standard keyboard device; its keys are positions, so letters are looked up in the active layout
(``app/services/keyboard_layout.py``). Only the calls ``app/services/auto.py`` makes are provided.

Access to ``/dev/uinput`` is needed: Fedora grants it to the user at the seat.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from ..models.i18n import _
from . import keyboard_layout

DEVICE_NAME = "Dofus Profits"
SETTLE_SECONDS = 2.0  # time for the compositor to pick up new devices (1 s lost the first click once)
UINPUT_PATH = "/dev/uinput"

# Linux input event codes (linux/input-event-codes.h)
EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
SYN_REPORT = 0
ABS_X, ABS_Y = 0x00, 0x01
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
KEY_ESC, KEY_LEFTCTRL, KEY_A, KEY_V = 1, 29, 30, 47  # A and V: their QWERTY positions


def uinput_missing() -> str:
    """Why the virtual mouse and keyboard cannot be made: no access to the kernel's device."""
    return _(
        "no access to {path}: on Wayland the mouse and keyboard are simulated by a virtual kernel "
        "device (on Fedora the user at the computer already has access)"
    ).format(path=UINPUT_PATH)


class Device(Protocol):
    """The writes this module makes to an ``evdev.UInput`` device."""

    def write(self, etype: int, code: int, value: int) -> None:
        """Queue one input event."""
        ...

    def syn(self) -> None:
        """Send the queued events as one report."""
        ...


def problem() -> str | None:
    """Why the virtual devices cannot be created here, or None when they can."""
    if not os.access(UINPUT_PATH, os.W_OK):
        return uinput_missing()
    return None


def _key_code(key: object, letter_code: Callable[[str], int | None]) -> int:
    """pynput's names for the keys auto.py uses -> Linux key codes. Letters are where ``letter_code``
    says the active layout has them, or at their QWERTY positions when it cannot tell."""
    name = key if isinstance(key, str) else getattr(key, "name", None)
    codes = {"a": KEY_A, "v": KEY_V, "esc": KEY_ESC, "ctrl": KEY_LEFTCTRL, "ctrl_l": KEY_LEFTCTRL}
    if name not in codes:
        raise ValueError(f"key not supported by the virtual keyboard: {key!r}")
    if len(name) == 1:
        found = letter_code(name)
        if found is not None:
            return found
    return codes[name]


class Mouse:
    """The subset of pynput's mouse Controller used by auto.py.

    A device cannot tell where the cursor is. ``where`` asks the compositor (KWin, through
    ``app/services/kwin_focus.py``), so a move starts where the cursor really is, even after the user moved it;
    when it cannot tell (None), the last position written is used, or ``start`` before the first one.
    """

    def __init__(
        self,
        device: Device,
        start: Callable[[], tuple[int, int]],
        where: Callable[[], tuple[int, int] | None] = lambda: None,
    ) -> None:
        self._device = device
        self._start = start  # where the cursor is before the first move
        self._where = where
        self._position: tuple[int, int] | None = None

    @property
    def position(self) -> tuple[int, int]:
        """Where the cursor is: the compositor's position when known, else the last one written."""
        real = self._where()
        if real is not None:
            return real
        if self._position is None:
            self._position = self._start()
        return self._position

    @position.setter
    def position(self, xy: tuple[int, int]) -> None:
        x, y = int(xy[0]), int(xy[1])
        self._device.write(EV_ABS, ABS_X, x)
        self._device.write(EV_ABS, ABS_Y, y)
        self._device.syn()
        self._position = (x, y)

    def press(self, button: object) -> None:
        """Press ``button`` (left, right or middle)."""
        self._button(button, 1)

    def release(self, button: object) -> None:
        """Release ``button``."""
        self._button(button, 0)

    def click(self, button: object) -> None:
        """Press and release ``button``."""
        self.press(button)
        self.release(button)

    def _button(self, button: object, value: int) -> None:
        """Send ``button``'s press (1) or release (0); other buttons raise ValueError."""
        name = getattr(button, "name", button)
        code = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}.get(str(name))
        if code is None:
            raise ValueError(f"button not supported: {button!r}")
        self._device.write(EV_KEY, code, value)
        self._device.syn()


class Keyboard:
    """The subset of pynput's keyboard Controller used by auto.py.

    ``letter_code`` gives the key code of a letter on the active layout (None when unknown).
    """

    def __init__(self, device: Device, letter_code: Callable[[str], int | None] = lambda letter: None) -> None:
        self._device = device
        self._letter_code = letter_code
        self._held: dict[object, int] = {}  # so the key released is the one pressed, even if the layout changed

    def press(self, key: object) -> None:
        """Press ``key`` (a pynput key or a character)."""
        code = _key_code(key, self._letter_code)
        self._held[key] = code
        self._device.write(EV_KEY, code, 1)
        self._device.syn()

    def release(self, key: object) -> None:
        """Release ``key``."""
        code = self._held.pop(key, None)
        if code is None:
            code = _key_code(key, self._letter_code)
        self._device.write(EV_KEY, code, 0)
        self._device.syn()

    @contextmanager
    def pressed(self, *keys: object) -> Iterator[None]:
        """Hold ``keys`` down while the block runs, released in reverse order even on error."""
        for key in keys:
            self.press(key)
        try:
            yield
        finally:
            for key in reversed(keys):
                self.release(key)


def write_only(uinput: type[Any]) -> type[Any]:
    """``evdev.UInput`` without the read-back of the device it creates.

    After creating a device, evdev opens its ``/dev/input/event*`` node for reading, retrying for up
    to 2 s until the permissions allow it. Only the ``input`` group may read those nodes, so for a user
    outside it every device cost the full 2 s (measured on Fedora: 4 s of the 6.7 s before the
    automation could start). The devices are only written to, so the read-back is
    skipped: ``device`` is then None, which evdev documents for a node it cannot open.
    ``tests/services/test_uinput_input.py`` checks that evdev still works this way.
    """

    class WriteOnlyUInput(uinput):  # type: ignore[misc]  # a subclass of type[Any] (evdev is absent on Windows)
        def _find_device(self, fd: int) -> None:
            return None

    return WriteOnlyUInput


_devices: list[Any] = []  # the virtual devices in use


def _close_devices() -> None:
    """Remove the virtual devices in use."""
    while _devices:
        _devices.pop().close()


def create(
    width: int,
    height: int,
    start: Callable[[], tuple[int, int]],
    where: Callable[[], tuple[int, int] | None],
) -> tuple[Mouse, Keyboard]:  # pragma: no cover
    """Create the two virtual devices, in place of any made for an earlier screen size (needs /dev/uinput; exercised in the game, not in tests)."""
    import evdev  # Linux only (installed there with pynput, which needs it too)

    # Absolute axes take (code, AbsInfo) pairs, as evdev documents; its annotation says int only
    capabilities: dict[int, Any] = {
        EV_KEY: [BTN_LEFT, BTN_RIGHT, BTN_MIDDLE],
        EV_ABS: [
            (ABS_X, evdev.AbsInfo(value=0, min=0, max=width - 1, fuzz=0, flat=0, resolution=0)),
            (ABS_Y, evdev.AbsInfo(value=0, min=0, max=height - 1, fuzz=0, flat=0, resolution=0)),
        ],
    }
    _close_devices()
    uinput = write_only(evdev.UInput)
    pointer = uinput(capabilities, name=f"{DEVICE_NAME} mouse")
    keyboard = uinput(name=f"{DEVICE_NAME} keyboard")  # default: a full keyboard
    _devices.extend((pointer, keyboard))
    import atexit
    import time

    atexit.unregister(_close_devices)  # registered once, however many times devices are made
    atexit.register(_close_devices)
    time.sleep(SETTLE_SECONDS)
    return Mouse(pointer, start, where), Keyboard(keyboard, keyboard_layout.key_code)
