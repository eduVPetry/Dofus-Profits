"""Virtual mouse and keyboard for Wayland: the events written for each call auto.py makes."""

from __future__ import annotations

import inspect
import os

import pytest

from app.services import uinput_input as ui
from app.services.uinput_input import ABS_X, ABS_Y, BTN_LEFT, EV_ABS, EV_KEY, KEY_A, KEY_ESC, KEY_LEFTCTRL, KEY_V


class FakeDevice:
    """Records every event written to the virtual device."""

    def __init__(self) -> None:
        self.events: list[tuple[int, int, int] | str] = []

    def write(self, etype: int, code: int, value: int) -> None:
        """Record an event."""
        self.events.append((etype, code, value))

    def syn(self) -> None:
        """Record the end of a report."""
        self.events.append("syn")


class Named:
    """Stands for pynput's Key/Button members, which are matched by name."""

    def __init__(self, name: str) -> None:
        self.name = name


def test_moving_writes_an_absolute_position_and_remembers_it() -> None:
    device = FakeDevice()
    mouse = ui.Mouse(device, start=lambda: (100, 200))

    assert mouse.position == (100, 200)  # where the cursor was before the first move
    mouse.position = (1007.6, 423)  # type: ignore[assignment]  # auto.py may pass floats

    assert device.events == [(EV_ABS, ABS_X, 1007), (EV_ABS, ABS_Y, 423), "syn"]
    assert mouse.position == (1007, 423)


def test_a_move_starts_where_the_compositor_says_the_cursor_is() -> None:
    # Seen on KDE: the cursor jumped to the middle of the screen when a move started from
    # X's stale position, or from the last position written after the user had moved the mouse
    device = FakeDevice()
    real: list[tuple[int, int] | None] = [(300, 40)]
    mouse = ui.Mouse(device, start=lambda: (1233, 512), where=lambda: real[0])

    assert mouse.position == (300, 40)  # not X's (1233, 512)
    mouse.position = (1000, 700)
    real[0] = (5, 900)  # the user moved the mouse
    assert mouse.position == (5, 900)

    real[0] = None  # the compositor cannot tell (the reports stopped): the last position written
    assert mouse.position == (1000, 700)


def test_click_presses_and_releases_the_left_button() -> None:
    device = FakeDevice()
    ui.Mouse(device, start=lambda: (0, 0)).click(Named("left"))
    assert device.events == [(EV_KEY, BTN_LEFT, 1), "syn", (EV_KEY, BTN_LEFT, 0), "syn"]


def test_unknown_button_is_refused() -> None:
    with pytest.raises(ValueError, match="button"):
        ui.Mouse(FakeDevice(), start=lambda: (0, 0)).press(Named("x1"))


def test_ctrl_v_holds_ctrl_around_v() -> None:
    device = FakeDevice()
    keyboard = ui.Keyboard(device)

    with keyboard.pressed(Named("ctrl")):
        keyboard.press("v")
        keyboard.release("v")

    keys = [event for event in device.events if event != "syn"]
    assert keys == [(EV_KEY, KEY_LEFTCTRL, 1), (EV_KEY, KEY_V, 1), (EV_KEY, KEY_V, 0), (EV_KEY, KEY_LEFTCTRL, 0)]


def test_ctrl_is_released_even_if_the_body_fails() -> None:
    device = FakeDevice()
    with pytest.raises(RuntimeError), ui.Keyboard(device).pressed(Named("ctrl")):
        raise RuntimeError
    assert device.events[-2:] == [(EV_KEY, KEY_LEFTCTRL, 0), "syn"]


def test_ctrl_a_selects_all() -> None:
    device = FakeDevice()
    keyboard = ui.Keyboard(device)
    with keyboard.pressed(Named("ctrl")):
        keyboard.press("a")
        keyboard.release("a")
    keys = [event for event in device.events if event != "syn"]
    assert keys == [(EV_KEY, KEY_LEFTCTRL, 1), (EV_KEY, KEY_A, 1), (EV_KEY, KEY_A, 0), (EV_KEY, KEY_LEFTCTRL, 0)]


@pytest.mark.parametrize("letter, code", [("a", 16), ("v", 47)])
def test_letters_are_typed_where_the_layout_has_them(letter: str, code: int) -> None:
    # AZERTY: A is at QWERTY's Q (16), so KEY_A would be received as Ctrl+Q
    device = FakeDevice()
    keyboard = ui.Keyboard(device, letter_code={"a": 16, "v": 47}.get)
    with keyboard.pressed(Named("ctrl")):
        keyboard.press(letter)
        keyboard.release(letter)
    keys = [event for event in device.events if event != "syn"]
    assert keys == [(EV_KEY, KEY_LEFTCTRL, 1), (EV_KEY, code, 1), (EV_KEY, code, 0), (EV_KEY, KEY_LEFTCTRL, 0)]


def test_the_key_pressed_is_the_one_released_when_the_layout_changes() -> None:
    device = FakeDevice()
    layouts = iter([16, 30])
    keyboard = ui.Keyboard(device, letter_code=lambda letter: next(layouts))
    keyboard.press("a")
    keyboard.release("a")
    assert [e for e in device.events if e != "syn"] == [(EV_KEY, 16, 1), (EV_KEY, 16, 0)]


def test_esc() -> None:
    device = FakeDevice()
    keyboard = ui.Keyboard(device)
    keyboard.press(Named("esc"))
    keyboard.release(Named("esc"))
    assert [e for e in device.events if e != "syn"] == [(EV_KEY, KEY_ESC, 1), (EV_KEY, KEY_ESC, 0)]


def test_unknown_key_is_refused() -> None:
    with pytest.raises(ValueError, match="key"):
        ui.Keyboard(FakeDevice()).press("b")


def test_problem_without_access(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    assert ui.problem() == ui.uinput_missing()
    monkeypatch.setattr(os, "access", lambda path, mode: True)
    assert ui.problem() is None


def test_the_virtual_devices_skip_evdevs_read_back() -> None:
    # write_only (app/services/uinput_input.py) saves 2 s per device by overriding the step that evdev's
    # constructor uses to open the new device for reading. Fails if a new evdev works differently.
    evdev = pytest.importorskip("evdev")  # Linux only
    assert "self._find_device(self.fd)" in inspect.getsource(evdev.UInput.__init__)
    assert "if self.device is not None" in inspect.getsource(evdev.UInput.close)  # None is closed safely
    for used in (evdev.UInput.write, evdev.UInput.syn):  # what Mouse and Keyboard call
        assert "self.device" not in inspect.getsource(used)

    uinput = ui.write_only(evdev.UInput)

    assert issubclass(uinput, evdev.UInput)
    assert uinput._find_device(object.__new__(uinput), 3) is None
