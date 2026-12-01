"""The Tareas section: the tasks of every meeting's minutes in one place, to mark them done."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .library_ui import NO_PROJECT_LABEL, VAULT_LABEL
from .room import EmptyState, SectionHeader, title_row
from .storage import ANY, Storage
from .tasks import DEFAULT_BUSINESS_DAYS, MeetingTask, list_tasks, set_done

_ALL = "__all__"
_NONE = "__none__"
_TASK_ROLE = Qt.ItemDataRole.UserRole
COLUMNS = ("Hecha", "Tarea", "Responsable", "Fecha", "Reunión")
OVERDUE_COLOR = "#F87171"  # the app's danger color
_WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _filter_value(data):
    return ANY if data == _ALL else None if data == _NONE else data


def due_label(task: MeetingTask, today: date) -> str:
    """The Fecha cell: "vie 04/12", the year only when it is not this one, marked when estimated or overdue."""
    if task.completed_in_meeting and task.done:
        return "Hecha en la reunión"
    day = task.due_date
    label = f"{_WEEKDAYS[day.weekday()]} {day:%d/%m}" + (f"/{day:%Y}" if day.year != today.year else "")
    if task.due_estimated:
        label += " (estimada)"
    return f"Vencida · {label}" if task.is_overdue(today) else label


def due_tooltip(task: MeetingTask) -> str:
    said = f"En la minuta: «{task.due}»." if task.due else "La minuta no da fecha."
    if task.due_estimated:
        said += f" Sin fecha: {DEFAULT_BUSINESS_DAYS} días hábiles después de la reunión."
    return said


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


class TasksPage(QWidget):
    """Lists the minutes' tasks, newest meeting first, filtered by organization and project."""

    open_meeting = Signal(str)

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.today = date.today  # replaced in tests to pin the day overdue tasks are counted on
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(32, 20, 32, 24)
        page_layout.setSpacing(14)
        self.header = SectionHeader("Tareas")
        page_layout.addWidget(self.header)
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        page_layout.addWidget(card, 1)

        title, _label = title_row("Tareas de las minutas", "list")
        self.summary = QLabel()
        self.summary.setObjectName("sectionMeta")
        title.addWidget(self.summary)
        layout.addLayout(title)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.organization_combo = QComboBox()
        self.organization_combo.setAccessibleName("Organización")
        self.project_combo = QComboBox()
        self.project_combo.setAccessibleName("Proyecto")
        for combo in (self.organization_combo, self.project_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            filters.addWidget(combo)
        self.hide_done = QCheckBox("Ocultar hechas")
        self.hide_done.setChecked(True)
        filters.addWidget(self.hide_done)
        filters.addStretch(1)
        layout.addLayout(filters)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("tasksTable")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(True)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setToolTip("Marca una tarea como hecha; doble clic abre la minuta de su reunión")
        self.empty_state = EmptyState("empty_projects.png", art_height=90)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.empty_state)
        layout.addWidget(self.stack, 1)

        self.organization_combo.currentIndexChanged.connect(lambda _index: self._organization_changed())
        self.project_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.hide_done.toggled.connect(lambda _checked: self.refresh())
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemActivated.connect(self._activated)
        self.reload_filters()

    def reload_filters(self) -> None:
        """Re-read organizations and projects, keeping the current choice when it still exists."""
        organization, project = self.organization_combo.currentData(), self.project_combo.currentData()
        self.organization_combo.blockSignals(True)
        self.organization_combo.clear()
        self.organization_combo.addItem("Todas las organizaciones", _ALL)
        self.organization_combo.addItem(VAULT_LABEL, _NONE)
        for row in self.store.list_organizations():
            self.organization_combo.addItem(row["name"], row["id"])
        self.organization_combo.setCurrentIndex(max(0, self.organization_combo.findData(organization)))
        self.organization_combo.blockSignals(False)
        self._organization_changed(project)

    def _organization_changed(self, project=None) -> None:
        organization = _filter_value(self.organization_combo.currentData())
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        self.project_combo.addItem("Todos los proyectos", _ALL)
        if organization not in (ANY, None):
            self.project_combo.addItem(NO_PROJECT_LABEL, _NONE)
            for row in self.store.list_projects(organization):
                self.project_combo.addItem(row["name"], row["id"])
        self.project_combo.setCurrentIndex(max(0, self.project_combo.findData(project)))
        self.project_combo.setEnabled(organization not in (ANY, None))
        self.project_combo.blockSignals(False)
        self.refresh()

    def refresh(self) -> None:
        organization = _filter_value(self.organization_combo.currentData())
        project = _filter_value(self.project_combo.currentData()) if organization not in (ANY, None) else ANY
        tasks = list_tasks(self.store, organization_id=organization, project_id=project)
        today = self.today()
        done = sum(task.done for task in tasks)
        overdue = sum(task.is_overdue(today) for task in tasks)
        summary = _count(len(tasks) - done, "pendiente", "pendientes")
        if overdue:
            summary += " · " + _count(overdue, "vencida", "vencidas")
        if done:
            summary += " · " + _count(done, "hecha", "hechas")
        self.summary.setText(summary)
        shown = [task for task in tasks if not (task.done and self.hide_done.isChecked())]
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for task in shown:
            row = self.table.rowCount()
            self.table.insertRow(row)
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            check.setCheckState(Qt.CheckState.Checked if task.done else Qt.CheckState.Unchecked)
            check.setData(_TASK_ROLE, (task.meeting_id, task.key))
            self.table.setItem(row, 0, check)
            overdue_task = task.is_overdue(today)
            for column, text in enumerate((task.text, task.owner, due_label(task, today), task.title), start=1):
                item = QTableWidgetItem(text)
                item.setData(_TASK_ROLE, (task.meeting_id, task.key))
                if overdue_task:
                    item.setForeground(QBrush(QColor(OVERDUE_COLOR)))
                self.table.setItem(row, column, item)
            self.table.item(row, 3).setToolTip(due_tooltip(task))
        self.table.blockSignals(False)
        if shown:
            self.stack.setCurrentWidget(self.table)
        else:
            self.empty_state.setText(
                "Todas las tareas de estas reuniones están hechas." if tasks else
                "No hay tareas aquí todavía. Aparecen cuando una minuta incluye la tabla de Tareas."
            )
            self.stack.setCurrentWidget(self.empty_state)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        meeting_id, key = item.data(_TASK_ROLE)
        set_done(self.store.root / meeting_id, key, item.checkState() == Qt.CheckState.Checked)
        self.refresh()

    def _activated(self, item: QTableWidgetItem) -> None:
        meeting_id, _key = item.data(_TASK_ROLE)
        self.open_meeting.emit(meeting_id)
