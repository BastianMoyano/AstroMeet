"""The Tareas section: the tasks of every meeting's minutes in one place, to mark them done."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .decisions import MeetingDecision, list_decisions, section_csv
from .library_ui import NO_PROJECT_LABEL, VAULT_LABEL
from .room import EmptyState, SectionHeader, title_row
from .storage import ANY, Storage
from .people import person_key
from .people_ui import PeopleDialog
from .tasks import DEFAULT_BUSINESS_DAYS, MeetingTask, list_tasks, set_done

_ALL = "__all__"
_NONE = "__none__"
_TASK_ROLE = Qt.ItemDataRole.UserRole
COLUMNS = ("Hecha", "Tarea", "Responsable", "Fecha", "Reunión")
DECISION_COLUMNS = ("Decisión", "Fecha", "Reunión")
OVERDUE_COLOR = "#F87171"  # the app's danger color
_WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _filter_value(data):
    return ANY if data == _ALL else None if data == _NONE else data


def _short_day(day: date, today: date) -> str:
    """ "vie 04/12", with the year only when it is not this one."""
    return f"{_WEEKDAYS[day.weekday()]} {day:%d/%m}" + (f"/{day:%Y}" if day.year != today.year else "")


def due_label(task: MeetingTask, today: date) -> str:
    """The Fecha cell: "vie 04/12", marked when estimated or overdue."""
    if task.completed_in_meeting and task.done:
        return "Hecha en la reunión"
    label = _short_day(task.due_date, today)
    if task.due_estimated:
        label += " (estimada)"
    return f"Vencida · {label}" if task.is_overdue(today) else label


owner_key = person_key  # owners match like people: ignoring case, accents and spacing


def teams_message(tasks: list[MeetingTask], today: date) -> str:
    """The pending tasks as plain lines to paste in a Teams chat, by owner and then by date.

    Each person keeps one spelling, the first seen, as in the owner filter.
    """
    names: dict[str, str] = {}
    for task in tasks:
        names.setdefault(owner_key(task.owner), task.owner)
    pending = sorted((task for task in tasks if not task.done), key=lambda task: (owner_key(task.owner), task.due_date))
    lines = ["Tareas pendientes:"]
    for task in pending:
        notes = [_short_day(task.due_date, today)]
        if task.is_overdue(today):
            notes.append("vencida")
        elif task.due_estimated:
            notes.append("estimada")
        lines.append(f"{names[owner_key(task.owner)]}: {task.text} ({', '.join(notes)})")
    return "\n".join(lines) + "\n"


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
    copied = Signal(str)  # what to tell the user after "Copiar para Teams"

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

        title, _label = title_row("Tareas y decisiones de las minutas", "list")
        self.summary = QLabel()
        self.summary.setObjectName("sectionMeta")
        title.addWidget(self.summary)
        self.tasks_button = QPushButton("Tareas")
        self.decisions_button = QPushButton("Decisiones")
        self._views = QButtonGroup(self)
        for button in (self.tasks_button, self.decisions_button):
            button.setCheckable(True)
            button.setObjectName("ghostButton")
            self._views.addButton(button)
            title.addWidget(button)
        self.tasks_button.setChecked(True)
        self.export_button = QPushButton("Exportar…")
        self.export_button.setToolTip("Guarda las tareas y decisiones de este filtro en un archivo para Excel (CSV)")
        title.addWidget(self.export_button)
        layout.addLayout(title)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.organization_combo = QComboBox()
        self.organization_combo.setAccessibleName("Organización")
        self.project_combo = QComboBox()
        self.project_combo.setAccessibleName("Proyecto")
        self.owner_combo = QComboBox()
        self.owner_combo.setAccessibleName("Responsable")
        for combo in (self.organization_combo, self.project_combo, self.owner_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            filters.addWidget(combo)
        self.hide_done = QCheckBox("Ocultar hechas")
        self.hide_done.setChecked(True)
        filters.addWidget(self.hide_done)
        filters.addStretch(1)
        self.people_button = QPushButton("Personas…")
        self.people_button.setObjectName("ghostButton")
        self.people_button.setToolTip("Une las distintas formas en que las minutas nombran a una misma persona")
        filters.addWidget(self.people_button)
        self.people_dialog: PeopleDialog | None = None
        self.copy_button = QPushButton("Copiar para Teams")
        self.copy_button.setToolTip("Copia las tareas pendientes de este filtro, una por línea, para pegarlas en un chat")
        filters.addWidget(self.copy_button)
        layout.addLayout(filters)
        self._tasks: list[MeetingTask] = []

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
        self.decisions_table = QTableWidget(0, len(DECISION_COLUMNS))
        self.decisions_table.setObjectName("tasksTable")
        self.decisions_table.setHorizontalHeaderLabels(DECISION_COLUMNS)
        self.decisions_table.verticalHeader().hide()
        self.decisions_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.decisions_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.decisions_table.setWordWrap(True)
        self.decisions_table.setFrameShape(QFrame.Shape.NoFrame)
        decisions_header = self.decisions_table.horizontalHeader()
        decisions_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            decisions_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.decisions_table.setToolTip("Doble clic abre la minuta de su reunión")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.empty_state)
        self.stack.addWidget(self.decisions_table)
        layout.addWidget(self.stack, 1)
        self._decisions: list[MeetingDecision] = []
        # Replaced in tests: the save dialog is modal. Receives the suggested file name.
        self.choose_export_path = lambda suggested: QFileDialog.getSaveFileName(
            self, "Exportar tareas y decisiones", suggested, "CSV para Excel (*.csv)")[0]

        self.organization_combo.currentIndexChanged.connect(lambda _index: self._organization_changed())
        self.project_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.owner_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.hide_done.toggled.connect(lambda _checked: self.refresh())
        self.copy_button.clicked.connect(self.copy_for_teams)
        self.people_button.clicked.connect(self.open_people)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemActivated.connect(self._activated)
        self.decisions_table.itemActivated.connect(self._activated)
        self._views.buttonClicked.connect(lambda _button: self.refresh())
        self.export_button.clicked.connect(self.export_section)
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
        owner = self._reload_owners(tasks)
        if owner != _ALL:
            tasks = [task for task in tasks if owner_key(task.owner) == owner]
        self._tasks = tasks
        today = self.today()
        self.copy_button.setEnabled(any(not task.done for task in tasks))
        done = sum(task.done for task in tasks)
        overdue = sum(task.is_overdue(today) for task in tasks)
        summary = _count(len(tasks) - done, "pendiente", "pendientes")
        if overdue:
            summary += " · " + _count(overdue, "vencida", "vencidas")
        if done:
            summary += " · " + _count(done, "hecha", "hechas")
        self._decisions = list_decisions(self.store, organization_id=organization, project_id=project)
        if self._decisions:
            summary += " · " + _count(len(self._decisions), "decisión", "decisiones")
        self.summary.setText(summary)
        self.export_button.setEnabled(bool(tasks or self._decisions))
        showing_decisions = self.decisions_button.isChecked()
        for control in (self.owner_combo, self.hide_done, self.copy_button, self.people_button):
            control.setEnabled(not showing_decisions and (control is not self.copy_button
                                                          or any(not task.done for task in tasks)))
        if showing_decisions:
            self._show_decisions(today)
            return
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

    def _show_decisions(self, today: date) -> None:
        self.decisions_table.setRowCount(0)
        for decision in self._decisions:
            row = self.decisions_table.rowCount()
            self.decisions_table.insertRow(row)
            for column, text in enumerate((decision.text, _short_day(decision.day, today), decision.title)):
                item = QTableWidgetItem(text)
                item.setData(_TASK_ROLE, (decision.meeting_id, ""))
                self.decisions_table.setItem(row, column, item)
        if self._decisions:
            self.stack.setCurrentWidget(self.decisions_table)
        else:
            self.empty_state.setText("No hay decisiones aquí todavía. Aparecen cuando una minuta tiene su sección "
                                     "de Decisiones.")
            self.stack.setCurrentWidget(self.empty_state)

    def _places(self) -> dict[str, str]:
        """Each meeting's "Organización › Proyecto", for the export."""
        organizations = {row["id"]: row["name"] for row in self.store.list_organizations()}
        projects = {row["id"]: row["name"] for organization in organizations
                    for row in self.store.list_projects(organization)}
        places = {}
        for meeting in self.store.list_meetings():
            names = [organizations.get(meeting["organization_id"]) or VAULT_LABEL]
            if meeting["project_id"] in projects:
                names.append(projects[meeting["project_id"]])
            places[meeting["id"]] = " › ".join(names)
        return places

    def export_section(self) -> None:
        """Save the tasks (done ones too) and decisions of the current filters as CSV for Excel."""
        today = self.today()
        place = " - ".join(combo.currentText() for combo in (self.organization_combo, self.project_combo)
                           if combo.isEnabled() and combo.currentData() != _ALL) or "Todo"
        path = self.choose_export_path(f"Tareas y decisiones - {place} - {today:%Y-%m-%d}.csv")
        if not path:
            return
        text = section_csv(self._tasks, self._decisions, today, self._places())
        try:
            Path(path).write_text(text, encoding="utf-8-sig", newline="")
        except OSError as exc:
            self.copied.emit(f"No se pudo exportar: {exc}")
            return
        self.copied.emit(f"Se exportaron {_count(len(self._tasks), 'tarea', 'tareas')} y "
                         f"{_count(len(self._decisions), 'decisión', 'decisiones')} a {Path(path).name}.")

    def _reload_owners(self, tasks: list[MeetingTask]) -> str:
        """List the owners of these tasks, keeping the chosen one when it is still there; returns its key."""
        chosen = self.owner_combo.currentData() or _ALL
        owners: dict[str, str] = {}
        for task in tasks:
            owners.setdefault(owner_key(task.owner), task.owner)  # the first spelling seen names the person
        self.owner_combo.blockSignals(True)
        self.owner_combo.clear()
        self.owner_combo.addItem("Todos los responsables", _ALL)
        for key in sorted(owners):
            self.owner_combo.addItem(owners[key], key)
        self.owner_combo.setCurrentIndex(max(0, self.owner_combo.findData(chosen)))
        self.owner_combo.blockSignals(False)
        return self.owner_combo.currentData()

    def open_people(self) -> None:
        """The Personas window; the list follows every merge or separation."""
        self.people_dialog = PeopleDialog(self.store, self)
        self.people_dialog.changed.connect(self.refresh)
        self.people_dialog.show()

    def copy_for_teams(self) -> None:
        """Put the pending tasks of the current filters on the clipboard, ready to paste in a Teams chat."""
        pending = sum(not task.done for task in self._tasks)
        if not pending:
            return
        QApplication.clipboard().setText(teams_message(self._tasks, self.today()))
        self.copied.emit(f"{pending} tarea copiada. Pégala en el chat de Teams." if pending == 1
                         else f"{pending} tareas copiadas. Pégalas en el chat de Teams.")

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        meeting_id, key = item.data(_TASK_ROLE)
        set_done(self.store.root / meeting_id, key, item.checkState() == Qt.CheckState.Checked)
        self.refresh()

    def _activated(self, item: QTableWidgetItem) -> None:
        meeting_id, _key = item.data(_TASK_ROLE)
        self.open_meeting.emit(meeting_id)
