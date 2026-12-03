"""Organización › Secciones de la minuta: the selected organization's own minutes sections."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from .minutes_templates import DEFAULT_SECTIONS, load_sections, save_sections
from .storage import Storage


class MinutesTemplateCard(QFrame):
    status = Signal(str, str)  # message, tone: what the app's status line should say

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("card")
        self._organization: tuple[str, str] | None = None  # id, name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(8)
        title = QLabel("Secciones de la minuta")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.hint = QLabel()
        self.hint.setObjectName("fieldHint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("sectionsInput")
        self.editor.setAccessibleName("Secciones de la minuta")
        self.editor.setPlaceholderText("Una sección por línea, como «Riesgos: riesgos y su mitigación»")
        self.editor.setMinimumHeight(150)
        layout.addWidget(self.editor)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Guardar secciones")
        self.save_button.setObjectName("primaryButton")
        self.reset_button = QPushButton("Usar las de siempre")
        self.reset_button.setObjectName("ghostButton")
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.save_button.clicked.connect(self.save)
        self.reset_button.clicked.connect(self.reset)
        self.show_organization(None)

    def show_organization(self, organization: tuple[str, str] | None) -> None:
        """Show the sections of the organization chosen above, or nothing to edit without one."""
        self._organization = organization
        for widget in (self.editor, self.save_button, self.reset_button):
            widget.setEnabled(organization is not None)
        if organization is None:
            self.hint.setText("Elige una organización arriba para darle sus propias secciones.")
            self.editor.clear()
            return
        self.hint.setText(f"Las minutas de {organization[1]} usan estas secciones, en este orden. Escribe una por "
                          "línea; tras «:» puedes decir qué debe incluir. Decisiones y Tareas siempre se incluyen.")
        self._show(load_sections(self.store.root, organization[0]))

    def _show(self, sections: list[str]) -> None:
        self.editor.setPlainText("\n".join(sections or DEFAULT_SECTIONS))

    def save(self) -> None:
        if self._organization is None:
            return
        organization_id, name = self._organization
        sections = save_sections(self.store.root, organization_id, self.editor.toPlainText().splitlines())
        self._show(sections)
        if sections:
            self.status.emit(f"Secciones de la minuta guardadas para {name}. Decisiones y Tareas siempre se "
                             "incluyen, porque Tareas las lee.", "success")
        else:
            self.status.emit(f"{name} usa las secciones de siempre.", "success")

    def reset(self) -> None:
        if self._organization is None:
            return
        organization_id, name = self._organization
        save_sections(self.store.root, organization_id, [])
        self._show([])
        self.status.emit(f"{name} vuelve a las secciones de siempre.", "success")
