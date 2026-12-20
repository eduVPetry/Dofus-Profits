"""The parts the window and its dialogs are built from, so that a field, a note or a dialog's main
button looks and works the same everywhere. Their colours come from the stylesheet (``theme.py``), by
the ``role`` each is given; ``docs/DESIGN.md`` says when to use which."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import shiboken6
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


def make_primary(button: QPushButton) -> None:
    """Mark ``button`` as the main action of its window or dialog: one at most in each."""
    button.setProperty("role", "primary")
    style = button.style()
    style.unpolish(button)
    style.polish(button)


def note(text: str = "") -> QLabel:
    """A text that explains a field or a choice: smaller, muted, wrapped."""
    label = QLabel(text)
    label.setProperty("role", "note")
    label.setFont(theme.note_font())
    label.setWordWrap(True)
    return label


def heading(text: str) -> QLabel:
    """The title of a part of a dialog."""
    label = QLabel(text)
    label.setFont(theme.title_font(theme.TAB_PT))
    return label


def field_group(label: QLabel, *widgets: QWidget) -> QWidget:
    """``label`` and the fields it names, kept together when their row wraps. The first field is the
    label's: a click on the label goes to it, and a screen reader names it so."""
    group = QWidget()
    row = QHBoxLayout(group)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(theme.NEAR)
    row.addWidget(label)
    for widget in widgets:
        row.addWidget(widget)
    label.setBuddy(widgets[0])
    return group


def form_layout() -> QFormLayout:
    """A dialog's form, the same on every system: texts take the width there is, numbers and lists
    only what they need."""
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setHorizontalSpacing(theme.APART)
    form.setVerticalSpacing(theme.NEAR)
    return form


def add_explained(form: QFormLayout, label: str, field: QWidget, text: str) -> None:
    """A field of ``form`` with a note of its own under it, as wide as the field."""
    column = QVBoxLayout()
    column.setSpacing(theme.TIGHT)
    column.addWidget(field)
    column.addWidget(note(text))
    named = QLabel(label)
    named.setBuddy(field)
    form.addRow(named, column)


def dialog_layout(dialog: QDialog) -> QVBoxLayout:
    """``dialog``'s layout, with the margins and spaces every dialog has, and the width its texts need to
    be read in lines of some sixty letters."""
    layout = QVBoxLayout(dialog)
    layout.addStrut(dialog.fontMetrics().averageCharWidth() * 60)  # a least width: wider when a part needs it
    layout.setContentsMargins(theme.MARGIN, theme.MARGIN, theme.MARGIN, theme.MARGIN)
    layout.setSpacing(theme.APART)
    return layout


def name_button(button: QToolButton, tip: str) -> None:
    """Say what a button that shows only an icon does: in its tooltip, and to a screen reader."""
    button.setToolTip(tip)
    button.setAccessibleName(tip)


def with_keys(tip: str, button: QPushButton | QToolButton) -> str:
    """``tip``, followed by the keys that do the same as ``button``."""
    return f"{tip} ({button.shortcut().toString(button.shortcut().SequenceFormat.NativeText)})"


@contextmanager
def destroyed_after[D: QDialog](dialog: D) -> Iterator[D]:
    """Destroy ``dialog`` at the end of the block, also when it raises: read its answers inside.

    Now, not when Python's garbage collector finds it: exec() leaves the dialog to Python, and its
    fields may refer back to it. Collected while Qt goes through the window's children, as when the
    player clicks the game, it crashes the program; never collected, it takes memory and is dressed
    again at each theme change."""
    try:
        yield dialog
    finally:
        shiboken6.delete(dialog)
