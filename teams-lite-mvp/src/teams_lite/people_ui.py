"""Personas: gather the spellings task owners use ("luis", "Luis P.") under one person's name."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .people import (
    canonical_owner,
    known_attendees,
    load_people,
    merge_people,
    person_key,
    remove_person,
    save_people,
    suggest_name,
)
from .storage import Storage
from .tasks import list_tasks

_ROLE = Qt.ItemDataRole.UserRole
_NOBODY = {"no indicado", "sin responsable", "todos", "equipo"}  # not a person to gather


class PeopleDialog(QDialog):
    """Pick spellings, name the person they belong to, and merge; or separate a person again."""

    changed = Signal()

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("peopleDialog")  # the app's dark theme (app.py)
        self.setWindowTitle("Personas")
        self.resize(620, 520)
        layout = QVBoxLayout(self)
        hint = QLabel("Elige cómo aparece una misma persona en las minutas y únelas bajo un nombre. "
                      "Las tareas conservan si están hechas.")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.spelling_list = QListWidget()
        self.spelling_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.spelling_list.setAccessibleName("Nombres en las minutas")
        layout.addWidget(self.spelling_list, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("Nombre de la persona"))
        self.name_combo = QComboBox()
        self.name_combo.setEditable(True)
        self.name_combo.setAccessibleName("Nombre de la persona")
        row.addWidget(self.name_combo, 1)
        self.merge_button = QPushButton("Unir")
        self.merge_button.setObjectName("primaryButton")
        row.addWidget(self.merge_button)
        layout.addLayout(row)

        layout.addWidget(QLabel("Personas"))
        self.people_list = QListWidget()
        self.people_list.setAccessibleName("Personas")
        layout.addWidget(self.people_list, 1)
        buttons = QHBoxLayout()
        self.separate_button = QPushButton("Separar")
        self.separate_button.setObjectName("ghostButton")
        close = QPushButton("Cerrar")
        close.clicked.connect(self.close)
        buttons.addWidget(self.separate_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self.spelling_list.itemSelectionChanged.connect(self._suggest)
        self.merge_button.clicked.connect(self.merge_selected)
        self.separate_button.clicked.connect(self.separate_selected)
        self.attendees = known_attendees(store)
        self.reload()

    def reload(self) -> None:
        people = load_people(self.store.root)
        counts = Counter(task.owner_said for task in list_tasks(self.store) if task.owner_said.strip())
        spellings: dict[str, tuple[str, int]] = {}
        for said, count in counts.items():
            key = person_key(said)
            if key in _NOBODY:
                continue
            first, total = spellings.get(key, (said, 0))
            spellings[key] = (first, total + count)
        self.spelling_list.clear()
        for key in sorted(spellings):
            said, count = spellings[key]
            person = canonical_owner(said, people)
            label = f"{said} → {person} ({count})" if person != said else f"{said} ({count})"
            item = QListWidgetItem(label)
            item.setData(_ROLE, said)
            self.spelling_list.addItem(item)
        self.people_list.clear()
        for person in people:
            item = QListWidgetItem(f"{person.name} ← {', '.join(person.aliases)}" if person.aliases else person.name)
            item.setData(_ROLE, person.name)
            self.people_list.addItem(item)
        self.name_combo.clear()
        self.name_combo.addItems([person.name for person in people] + [
            name for name in self.attendees if person_key(name) not in {person_key(p.name) for p in people}])
        self.name_combo.setCurrentText("")
        self.merge_button.setEnabled(False)

    def _selected_spellings(self) -> list[str]:
        return [item.data(_ROLE) for item in self.spelling_list.selectedItems()]

    def _suggest(self) -> None:
        spellings = self._selected_spellings()
        self.merge_button.setEnabled(bool(spellings))
        if spellings:
            self.name_combo.setCurrentText(suggest_name(spellings, self.attendees))

    def merge_selected(self) -> None:
        spellings, name = self._selected_spellings(), self.name_combo.currentText().strip()
        if not spellings or not name:
            return
        save_people(self.store.root, merge_people(load_people(self.store.root), name, spellings))
        self.reload()
        self.changed.emit()

    def separate_selected(self) -> None:
        names = [item.data(_ROLE) for item in self.people_list.selectedItems()]
        if not names:
            return
        people = load_people(self.store.root)
        for name in names:
            people = remove_person(people, name)
        save_people(self.store.root, people)
        self.reload()
        self.changed.emit()
