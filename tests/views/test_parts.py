"""What the window's forms are built from: each label names its field."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QLineEdit, QWidget

from app.views import parts


def test_labels_name_their_fields_to_a_screen_reader(qt: QApplication) -> None:
    label, field = QLabel("Levels"), QLineEdit()
    group = parts.field_group(label, field, QLabel("to"))
    assert label.buddy() is field and field.parentWidget() is group

    host = QWidget()
    form = parts.form_layout()
    host.setLayout(form)
    explained = QLineEdit()
    parts.add_explained(form, "Language", explained, "Of the program's texts")
    item = form.itemAt(0, QFormLayout.ItemRole.LabelRole)
    assert item is not None
    named = item.widget()
    assert isinstance(named, QLabel) and named.buddy() is explained
    assert "Of the program's texts" in {shown.text() for shown in host.findChildren(QLabel)}
