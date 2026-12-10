"""The Tareas section: the minutes' tasks on a Kanban board, and their decisions as context cards.

Selecting a task or a decision opens its detail in a side panel, without leaving the section.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QDate, QFileSystemWatcher, QMimeData, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QDrag, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .decisions import MeetingDecision, list_decisions, section_csv
from .library_ui import NO_PROJECT_LABEL, VAULT_LABEL
from .people import load_people, person_key
from .people_ui import PeopleDialog
from .room import EmptyState, SectionHeader
from .speakers import load_local_name
from .team import TEAM_FILE, load_team_settings, read_members, record_change, team_tasks, watched_paths
from .team import sync as sync_team
from .storage import ANY, Storage
from .tasks import (
    BOARD_STATES,
    DEFAULT_BUSINESS_DAYS,
    MANUAL_DIR,
    PRIORITIES,
    PRIORITY_NAMES,
    MeetingTask,
    add_business_days,
    add_manual_task,
    delete_manual_task,
    list_tasks,
    set_description,
    set_done,
    set_owner,
    set_priority,
    set_solution,
    set_state,
    task_context,
)

_ALL = "__all__"
_NONE = "__none__"
_TEAM = "__team__"  # «Del equipo»: only colleagues' shared tasks
TEAM_FILTER_LABEL = "Del equipo"
NO_NAME_TEAM_TEXT = ("Para ver las tareas que te dan tus compañeros, escribe «Tu nombre en la transcripción» en "
                     "Grabar, tal como te nombran sus minutas.")
TASK_MIME = "application/x-astromeet-task"  # "<meeting id>\x1f<task key>", dragged between columns
COLUMN_TITLES = {"pending": "Pendientes", "progress": "En progreso", "blocked": "Bloqueadas", "done": "Hechas"}
STATE_NAMES = {"pending": "Pendiente", "progress": "En progreso", "blocked": "Bloqueada", "done": "Hecha"}
COLUMN_ICONS = {"pending": ("list", "#9CCBF5"), "progress": ("play", "#7DB7FF"), "blocked": ("alert", "#F87171"),
                "done": ("check", "#63D69A")}
OVERDUE_COLOR = "#F87171"  # the app's danger color
TEAM_SETTLE_MS = 1_500  # after a change in the team folder, wait this long for OneDrive to finish writing
COLUMN_MIN_WIDTH = 220  # narrower windows scroll the board sideways instead of squeezing the cards
DAY_MIN_WIDTH = 260  # a card needs about 230 px; Semana scrolls sideways instead of cutting its cards
_WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
# What Hechas shows, by the day each task was finished; the first one is the default. 0 means all of them.
DONE_RANGES = (("Últimos 7 días", 7), ("Últimos 30 días", 30), ("Todas", 0))


def _filter_value(data):
    return ANY if data in (_ALL, _TEAM) else None if data == _NONE else data


def _short_day(day: date, today: date) -> str:
    """ "vie 04/12", with the year only when it is not this one."""
    return f"{_WEEKDAYS[day.weekday()]} {day:%d/%m}" + (f"/{day:%Y}" if day.year != today.year else "")


def due_label(task: MeetingTask, today: date) -> str:
    """A card's date: "vie 04/12", marked when estimated or overdue."""
    if task.completed_in_meeting and task.done:
        return "Hecha en la reunión"
    label = _short_day(task.due_date, today)
    if task.due_estimated:
        label += " (estimada)"
    return f"Vencida · {label}" if task.is_overdue(today) else label


owner_key = person_key  # owners match like people: ignoring case, accents and spacing


def solved_message(tasks: list[MeetingTask], today: date, period: str) -> str:
    """The done tasks as plain lines to paste in a Teams chat, by owner and then by the day they were finished,
    each with its solution. `period` says which ones, as "últimos 7 días"; empty for all of them."""
    names: dict[str, str] = {}
    for task in tasks:
        names.setdefault(owner_key(task.owner), task.owner or "Sin responsable")
    solved = sorted((task for task in tasks if task.done),
                    key=lambda task: (owner_key(task.owner), task.done_on or date.min))
    lines = [f"Tareas resueltas ({period}):" if period else "Tareas resueltas:"]
    for task in solved:
        line = f"{names[owner_key(task.owner)]}: {task.text}"
        if task.done_on is not None:
            line += f" ({_short_day(task.done_on, today)})"
        if task.solution:
            line += f". Solución: {' '.join(task.solution.split())}"
        lines.append(line)
    return "\n".join(lines) + "\n"


TABLE_HEADER = ("Tarea", "Responsable", "Fecha", "Prioridad", "Estado", "Reunión")
_CELL = "border:1px solid #A9B4DE;padding:4px 8px;text-align:left"


def owner_names(tasks: list[MeetingTask]) -> dict[str, str]:
    """Each person's one spelling, the first seen, as in the owner filter."""
    names: dict[str, str] = {}
    for task in tasks:
        names.setdefault(owner_key(task.owner), task.owner)
    return names


def _by_owner(tasks: list[MeetingTask]) -> list[MeetingTask]:
    return sorted(tasks, key=lambda task: (owner_key(task.owner), task.due_date))


def teams_text(heading: str, tasks: list[MeetingTask], names: dict[str, str], today: date) -> str:
    """The tasks as plain lines to paste in a Teams chat, by owner and then by date."""
    lines = [heading]
    for task in _by_owner(tasks):
        if task.done:
            notes = ["hecha"]
        else:
            notes = [_short_day(task.due_date, today)]
            if task.is_overdue(today):
                notes.append("vencida")
            elif task.due_estimated:
                notes.append("estimada")
        lines.append(f"{names.get(owner_key(task.owner), task.owner)}: {task.text} ({', '.join(notes)})")
    return "\n".join(lines) + "\n"


def teams_message(tasks: list[MeetingTask], today: date) -> str:
    """The pending tasks as plain lines to paste in a Teams chat, by owner and then by date."""
    return teams_text("Tareas pendientes:", [task for task in tasks if not task.done], owner_names(tasks), today)


def _table_day(task: MeetingTask, today: date) -> str:
    if task.completed_in_meeting and task.done:
        return "Hecha en la reunión"
    day = _short_day(task.due_date, today)
    if task.is_overdue(today):
        return f"{day} (vencida)"
    return f"{day} (estimada)" if task.due_estimated else day


def teams_table(tasks: list[MeetingTask], names: dict[str, str], today: date) -> str:
    """The tasks as an HTML table, by owner and then by date: Teams pastes it as a table, which can then go
    into a Loop table. The tasks' own text is escaped, never read as HTML."""
    def row(cells, tag):
        return "<tr>" + "".join(f'<{tag} style="{_CELL}">{html.escape(cell)}</{tag}>' for cell in cells) + "</tr>"
    rows = [row(TABLE_HEADER, "th")]
    for task in _by_owner(tasks):
        rows.append(row((task.text, names.get(owner_key(task.owner), task.owner) or "Sin responsable",
                         _table_day(task, today), PRIORITY_NAMES[task.priority], STATE_NAMES[task.column],
                         task.title), "td"))
    return f'<table style="border-collapse:collapse">{"".join(rows)}</table>'


def _clipboard_table(text: str, table: str) -> None:
    """Put the table on the clipboard, with the plain lines for apps that cannot paste HTML.

    Chromium, and so Teams, ignores clipboard HTML that has no <html> tag and pastes the plain lines instead.
    Qt copies the HTML as given, so it goes as a whole page with the fragment marked, as browsers copy it.
    """
    data = QMimeData()
    data.setHtml(f"<html><body><!--StartFragment-->{table}<!--EndFragment--></body></html>")
    data.setText(text)
    QApplication.clipboard().setMimeData(data)


def due_tooltip(task: MeetingTask) -> str:
    if task.manual:
        return "La fecha que se le puso al agregarla."
    said = f"En la minuta: «{task.due}»." if task.due else "La minuta no da fecha."
    if task.due_estimated:
        said += f" Sin fecha: {DEFAULT_BUSINESS_DAYS} días hábiles después de la reunión."
    return said


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


def _icon(name: str, color: str = "#A9B4DE", size: int = 14) -> QPixmap:
    from .app import _render_svg  # late: app imports this module
    return _render_svg(name, color, size)


def _icon_label(name: str, color: str = "#A9B4DE", size: int = 14) -> QLabel:
    label = QLabel()
    label.setPixmap(_icon(name, color, size))
    label.setFixedWidth(size + 4)
    return label


def _meta_row(layout: QVBoxLayout, icon: str, text: str) -> QLabel:
    """A small line under a card's title: an outline icon and its text."""
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(_icon_label(icon), 0, Qt.AlignmentFlag.AlignTop)
    label = QLabel(text)
    label.setObjectName("cardMeta")
    label.setWordWrap(True)
    row.addWidget(label, 1)
    layout.addLayout(row)
    return label


def _restyle(widget: QWidget) -> None:
    """Apply a changed dynamic property to the stylesheet."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class _ClickableCard(QFrame):
    """A card that tells a click (select it) from a double click (open its minutes)."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("selected", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        _restyle(self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.double_clicked.emit()


def team_caption(task: MeetingTask, *, place: bool = False) -> str:
    """Where a colleague's shared task comes from, e.g. "Del equipo · de Bastián", with its place on their PC
    ("· Zenith › CRM") when asked."""
    caption = f"Del equipo · de {task.team_from}"
    return f"{caption} · {task.team_place}" if place and task.team_place else caption


def _team_place_matches(task: MeetingTask, organization: str, project: str | None) -> bool:
    """Whether a colleague's task is filed, on their PC, in an organization (and project) named like this one's:
    case, accents and spacing aside. `project` None means no project; ANY, any project."""
    names = task.team_place.split(" › ", 1)
    if person_key(names[0]) != person_key(organization):
        return False
    if project is ANY:
        return True
    team_project = names[1] if len(names) > 1 else ""  # "" when it has no project, like `project` None
    return person_key(team_project) == person_key(project or "")


class TaskCard(_ClickableCard):
    """One task on the board: check it to finish it, click it for its detail, drag it to another column."""

    move_requested = Signal(str)  # board state
    done_toggled = Signal(bool)
    open_requested = Signal()
    delete_requested = Signal()  # a task added by hand
    dragging = False  # a card is being dragged right now

    def __init__(self, task: MeetingTask, today: date, parent: QWidget | None = None):
        super().__init__(parent)
        self.task = task
        self.setObjectName("taskCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 12)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.check = QCheckBox()
        self.check.setChecked(task.done)
        self.check.setToolTip("Marcar como pendiente" if task.done else "Marcar como hecha")
        self.check.toggled.connect(self.done_toggled.emit)
        top.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        self.title = QLabel(task.text)
        self.title.setObjectName("cardTitle")
        self.title.setWordWrap(True)
        top.addWidget(self.title, 1)
        self.menu_button = QToolButton()
        self.menu_button.setObjectName("cardMenu")
        self.menu_button.setText("⋯")
        self.menu_button.setToolTip("Mover a otra columna" if task.team_id else "Mover a otra columna o ver la minuta")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.menu_button)
        for state in BOARD_STATES:
            action = self.menu.addAction(f"Mover a {COLUMN_TITLES[state]}")
            action.setEnabled(state != task.column)
            action.triggered.connect(lambda _checked=False, state=state: self.move_requested.emit(state))
        if task.manual:
            self.menu.addSeparator()
            self.menu.addAction("Eliminar tarea").triggered.connect(lambda _checked=False: self.delete_requested.emit())
        elif not task.team_id:  # a colleague's minutes are on their PC
            self.menu.addSeparator()
            self.menu.addAction("Ver minuta").triggered.connect(lambda _checked=False: self.open_requested.emit())
        self.menu_button.setMenu(self.menu)
        top.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        self.owner_label = _meta_row(layout, "user", task.owner or "Sin responsable")
        self.priority_label = _meta_row(layout, "flag", f"Prioridad {PRIORITY_NAMES[task.priority].lower()}")
        self.priority_label.setObjectName(f"cardPriority_{task.priority}")
        self.due_label = _meta_row(layout, "calendar", due_label(task, today))
        self.due_label.setToolTip(due_tooltip(task))
        if task.is_overdue(today):
            self.due_label.setObjectName("cardMetaOverdue")
        self.meeting_label = _meta_row(layout, "video", task.title)
        self.team_label = _meta_row(layout, "network", team_caption(task, place=True)) if task.team_id else None
        if not (task.manual or task.team_id):  # it has no minutes to open here
            self.double_clicked.connect(self.open_requested.emit)
        self._press: QPoint | None = None

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (self._press is None or not event.buttons() & Qt.MouseButton.LeftButton
                or (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance()):
            super().mouseMoveEvent(event)
            return
        self._press = None
        mime = QMimeData()
        mime.setData(TASK_MIME, f"{self.task.meeting_id}\x1f{self.task.key}".encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QPoint(24, 18))
        TaskCard.dragging = True  # the board must not be rebuilt under the drag (the team sync waits)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            TaskCard.dragging = False


class KanbanColumn(QFrame):
    """A board column: its title and count, then its cards, scrolling on their own; cards are dropped here.

    Hechas also picks how far back it shows finished tasks, so years of them do not pile up.
    """

    task_dropped = Signal(str, str)  # meeting id, task key
    range_changed = Signal()

    def __init__(self, state: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.state = state
        self.setObjectName("kanbanColumn")
        self.setProperty("dropTarget", False)
        self.setAcceptDrops(True)
        self.setMinimumWidth(COLUMN_MIN_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setContentsMargins(6, 0, 4, 0)
        header.setSpacing(8)
        icon, color = COLUMN_ICONS[state]
        header.addWidget(_icon_label(icon, color, 18))
        self.title = QLabel(COLUMN_TITLES[state])
        self.title.setObjectName("columnTitle")
        header.addWidget(self.title, 1)
        self.count_label = QLabel("0")
        self.count_label.setObjectName("countBadge")
        header.addWidget(self.count_label)
        layout.addLayout(header)
        self.range_combo: QComboBox | None = None
        if state == "done":
            self.range_combo = QComboBox()
            self.range_combo.setAccessibleName("Hechas a mostrar")
            self.range_combo.setToolTip("Qué tareas hechas mostrar, según el día en que se terminaron")
            for text, days in DONE_RANGES:
                self.range_combo.addItem(text, days)
            self.range_combo.currentIndexChanged.connect(lambda _index: self.range_changed.emit())
            layout.addWidget(self.range_combo)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("pageViewport")
        body = QWidget()
        body.setObjectName("pageContent")
        self._cards_layout = QVBoxLayout(body)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(10)
        self.empty_label = QLabel("Sin tareas")
        self.empty_label.setObjectName("columnEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cards_layout.addWidget(self.empty_label)
        self._cards_layout.addStretch(1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.hidden_label = QLabel()
        self.hidden_label.setObjectName("columnHidden")
        self.hidden_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hidden_label.setToolTip("Elige «Todas» arriba para verlas")
        self.hidden_label.hide()
        layout.addWidget(self.hidden_label)
        self.cards: list[TaskCard] = []

    def since(self, today: date) -> date | None:
        """The first finishing day Hechas shows; None shows them all (and in any other column)."""
        days = self.range_combo.currentData() if self.range_combo is not None else 0
        return today - timedelta(days=days) if days else None

    def set_cards(self, cards: list[TaskCard], hidden: int = 0) -> None:
        """Show these cards; `hidden` more are left out by the column's range."""
        for card in self.cards:
            self._cards_layout.removeWidget(card)
            card.hide()
            card.deleteLater()  # it may be the card whose signal is running
        self.cards = list(cards)
        for index, card in enumerate(self.cards):
            self._cards_layout.insertWidget(index, card)
        self.empty_label.setVisible(not self.cards)
        self.count_label.setText(str(len(self.cards)))
        self.hidden_label.setText(_count(hidden, "más antigua oculta", "más antiguas ocultas"))
        self.hidden_label.setVisible(hidden > 0)

    def _highlight(self, on: bool) -> None:
        self.setProperty("dropTarget", on)
        _restyle(self)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.mimeData().hasFormat(TASK_MIME):
            event.acceptProposedAction()
            self._highlight(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._highlight(False)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._highlight(False)
        if not event.mimeData().hasFormat(TASK_MIME):
            return
        meeting_id, _, key = bytes(event.mimeData().data(TASK_MIME)).decode("utf-8").partition("\x1f")
        event.acceptProposedAction()
        self.task_dropped.emit(meeting_id, key)


class DecisionCard(_ClickableCard):
    """One agreement, with its context: the meeting, its day and where it is filed. Never a checkbox."""

    def __init__(self, decision: MeetingDecision, today: date, place: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.decision = decision
        self.setObjectName("decisionCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        self.text = QLabel(decision.text)
        self.text.setObjectName("cardTitle")
        self.text.setWordWrap(True)
        layout.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.context_labels: list[QLabel] = []
        for icon, text in (("video", decision.title), ("calendar", _short_day(decision.day, today)), ("folder", place)):
            row.addWidget(_icon_label(icon))
            label = QLabel(text)
            label.setObjectName("cardMeta")
            row.addWidget(label)
            self.context_labels.append(label)
        row.addStretch(1)
        layout.addLayout(row)

    def context(self) -> str:
        return " · ".join(label.text() for label in self.context_labels)


class DayColumn(QFrame):
    """A day of Semana (or its Atrasadas): its title and count, then its cards, scrolling on their own."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("kanbanColumn")
        self.setProperty("today", False)
        self.setMinimumWidth(DAY_MIN_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setContentsMargins(6, 0, 4, 0)
        header.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("columnTitle")
        header.addWidget(self.title, 1)
        self.count_label = QLabel("0")
        self.count_label.setObjectName("countBadge")
        header.addWidget(self.count_label)
        layout.addLayout(header)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("pageViewport")
        body = QWidget()
        body.setObjectName("pageContent")
        self._cards_layout = QVBoxLayout(body)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(10)
        self.empty_label = QLabel("Sin tareas")
        self.empty_label.setObjectName("columnEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cards_layout.addWidget(self.empty_label)
        self._cards_layout.addStretch(1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.cards: list[TaskCard] = []

    def show_day(self, title: str, cards: list[TaskCard], *, today: bool = False) -> None:
        for card in self.cards:
            self._cards_layout.removeWidget(card)
            card.hide()
            card.deleteLater()  # it may be the card whose signal is running
        self.title.setText(title)
        self.setProperty("today", today)
        _restyle(self)
        self.cards = list(cards)
        for index, card in enumerate(self.cards):
            self._cards_layout.insertWidget(index, card)
        self.empty_label.setVisible(not self.cards)
        self.count_label.setText(str(len(self.cards)))


def week_start(day: date) -> date:
    """The Monday of the week of `day`."""
    return day - timedelta(days=day.weekday())


class DetailPanel(QFrame):
    """The side panel: a task's or a decision's detail, next to the board."""

    open_requested = Signal(str)  # meeting id
    move_requested = Signal(str)  # board state of the task shown
    priority_requested = Signal(str)  # priority of the task shown
    astro_requested = Signal(str)  # what Astro says about the task shown
    copy_requested = Signal()  # «Copiar para Teams» of the task shown
    save_requested = Signal(str, str, str)  # the task's owner, description and solution, as edited
    closed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("detailPanel")
        self.setFixedWidth(340)
        self._meeting_id = ""
        self._task_id: tuple[str, str] | None = None  # (meeting id, key) of the task shown
        self._saved = ("", "", "")  # its owner, description and solution as saved, to tell edits apart
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.heading_icon = QLabel()
        top.addWidget(self.heading_icon)
        self.heading = QLabel()
        self.heading.setObjectName("sectionTitle")
        top.addWidget(self.heading, 1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("panelClose")
        self.close_button.setIcon(_icon("x", "#D6DEF7", 16))
        self.close_button.setToolTip("Cerrar")
        top.addWidget(self.close_button)
        layout.addLayout(top)
        # The detail scrolls on its own in a short window; the title bar and Ver minuta stay in place.
        body = QWidget()
        body.setObjectName("pageContent")
        fields = QVBoxLayout(body)
        fields.setContentsMargins(0, 0, 4, 0)
        fields.setSpacing(12)
        self.title = QLabel()
        self.title.setObjectName("detailTitle")
        self.title.setWordWrap(True)
        fields.addWidget(self.title)
        self.state_pill = QLabel()
        self.state_pill.setObjectName("statePillSmall")
        fields.addWidget(self.state_pill, 0, Qt.AlignmentFlag.AlignLeft)
        self.state_row, self.state_combo = self._field(fields, "Columna", QComboBox())
        for state in BOARD_STATES:
            self.state_combo.addItem(COLUMN_TITLES[state], state)
        self.state_combo.setAccessibleName("Columna")
        self.priority_row, self.priority_combo = self._field(fields, "Prioridad", QComboBox(), icon="flag")
        for priority in PRIORITIES:
            self.priority_combo.addItem(PRIORITY_NAMES[priority], priority)
        self.priority_combo.setAccessibleName("Prioridad")
        self.owner_row, self.owner_combo = self._field(fields, "Responsable", QComboBox(), icon="user")
        self.owner_combo.setEditable(True)  # someone from the list, or a new name
        self.owner_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.owner_combo.setAccessibleName("Responsable")
        self.owner_combo.lineEdit().setPlaceholderText("El de la minuta")
        self.due_row, self.due_value = self._field(fields, "Fecha estimada", icon="calendar")
        self.description_row, self.description_input = self._field(fields, "Descripción", QPlainTextEdit(), icon="list")
        self.description_input.setObjectName("solutionInput")
        self.description_input.setAccessibleName("Descripción")
        self.description_input.setPlaceholderText("Más detalle de la tarea…")
        self.description_input.setFixedHeight(80)
        self.solution_row, self.solution_input = self._field(fields, "Solución", QPlainTextEdit(), icon="check")
        self.solution_input.setObjectName("solutionInput")
        self.solution_input.setAccessibleName("Solución")
        self.solution_input.setPlaceholderText("Cómo se resolvió…")
        self.solution_input.setFixedHeight(96)
        self.save_button = QPushButton("Guardar")
        self.save_button.setToolTip("Guarda el responsable, la descripción y la solución de esta tarea")
        self.solution_row.layout().addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignRight)
        self.context_row, self.context_value = self._field(fields, "Geko dice", icon="cat")
        self.astro_button = QPushButton("Que lo diga Geko")
        self.astro_button.setObjectName("ghostButton")
        self.astro_button.setToolTip("Geko lo dice en su burbuja (o la barra de estado, si está oculto)")
        self.context_row.layout().addWidget(self.astro_button, 0, Qt.AlignmentFlag.AlignRight)
        self.meeting_row, self.meeting_value = self._field(fields, "Reunión", icon="video")
        self.place_row, self.place_value = self._field(fields, "Lugar", icon="folder")
        self.others_row, self.others_value = self._field(fields, "Otras decisiones de esa reunión", icon="list")
        fields.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("pageViewport")
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.open_button = QPushButton("Ver minuta")
        self.open_button.setObjectName("primaryButton")
        self.open_button.setIcon(_icon("book", "#FFFFFF", 16))
        self.open_button.setToolTip("Abre la minuta de su reunión en Grabar")
        self.copy_button = QPushButton("Copiar para Teams")
        self.copy_button.setIcon(_icon("copy", "#D6DEF7", 16))
        self.copy_button.setToolTip("Copia esta tarea como tabla, para pegarla en un chat de Teams o en una tabla de Loop")
        buttons = QHBoxLayout()
        buttons.addWidget(self.copy_button, 1)
        buttons.addWidget(self.open_button, 1)
        layout.addLayout(buttons)
        self.copy_button.clicked.connect(self.copy_requested.emit)
        self.close_button.clicked.connect(self.closed.emit)
        self.open_button.clicked.connect(lambda: self.open_requested.emit(self._meeting_id))
        self.state_combo.activated.connect(lambda _index: self.move_requested.emit(self.state_combo.currentData()))
        self.astro_button.clicked.connect(lambda: self.astro_requested.emit(self.context_value.text()))
        self.priority_combo.activated.connect(
            lambda _index: self.priority_requested.emit(self.priority_combo.currentData()))
        self.owner_combo.editTextChanged.connect(lambda _text: self._update_save())
        self.description_input.textChanged.connect(self._update_save)
        self.solution_input.textChanged.connect(self._update_save)
        self.save_button.clicked.connect(lambda: self.save_requested.emit(*self._edited()))
        self.hide()

    def _edited(self) -> tuple[str, str, str]:
        return (" ".join(self.owner_combo.currentText().split()), self.description_input.toPlainText().strip(),
                self.solution_input.toPlainText().strip())

    def has_changes(self) -> bool:
        return self._task_id is not None and self._edited() != self._saved

    def _update_save(self) -> None:
        self.save_button.setEnabled(self.has_changes())

    def drop_edits(self) -> None:
        """Forget the edits: the next task shown fills the fields from what is saved."""
        self._task_id = None

    @staticmethod
    def _field(layout: QVBoxLayout, caption: str, value: QWidget | None = None, icon: str | None = None):
        row = QWidget()
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)
        caption_row = QHBoxLayout()
        caption_row.setSpacing(6)
        if icon:
            caption_row.addWidget(_icon_label(icon, "#9CCBF5", 16))
        label = QLabel(caption)
        label.setObjectName("detailCaption")
        caption_row.addWidget(label, 1)
        row_layout.addLayout(caption_row)
        if value is None:
            value = QLabel()
            value.setObjectName("detailValue")
            value.setWordWrap(True)
        row_layout.addWidget(value)
        layout.addWidget(row)
        return row, value

    def _show_rows(self, *, task: bool) -> None:
        for row in (self.state_row, self.priority_row, self.owner_row, self.due_row, self.description_row,
                    self.solution_row, self.context_row):
            row.setVisible(task)
        self.others_row.setVisible(not task)

    def show_task(self, task: MeetingTask, today: date, place: str, owners: list[str], context: list[str]) -> None:
        """Show a task; unsaved edits of the same task stay while the board around it changes."""
        keep = (task.meeting_id, task.key) == self._task_id and self.has_changes()
        saved = (task.owner, task.description, task.solution)
        owner, description, solution = self._edited() if keep else saved
        self._task_id, self._saved = (task.meeting_id, task.key), saved
        self.owner_combo.blockSignals(True)
        self.owner_combo.clear()
        self.owner_combo.addItems(owners)
        self.owner_combo.setEditText(owner)
        self.owner_combo.blockSignals(False)
        self.owner_combo.setToolTip(f"En la minuta: {task.owner_said or 'sin responsable'}. "
                                    "Déjalo en blanco para volver a ese.")
        for field_input, text in ((self.description_input, description), (self.solution_input, solution)):
            if field_input.toPlainText() != text:
                field_input.setPlainText(text)
        self.priority_combo.setCurrentIndex(self.priority_combo.findData(task.priority))
        self.context_value.setText(" ".join(context))
        self._update_save()
        self._meeting_id = task.meeting_id
        team = bool(task.team_id)
        self.heading.setText(team_caption(task) if team else "Detalle de tarea")
        self.heading_icon.setPixmap(_icon("network" if team else "list", "#9CCBF5", 18))
        self.owner_combo.setEnabled(not team)  # a colleague's task: only its column and solution are hers to change
        self.priority_combo.setEnabled(not team)
        self.description_input.setReadOnly(team)
        self.title.setText(task.text)
        self.state_pill.setText(STATE_NAMES[task.column])
        self.state_pill.setProperty("state", task.column)
        _restyle(self.state_pill)
        self.state_combo.setCurrentIndex(self.state_combo.findData(task.column))
        self.due_value.setText(due_label(task, today))
        self.due_value.setToolTip(due_tooltip(task))
        day = f" · {_short_day(task.meeting_day, today)}" if task.meeting_day else ""
        self.meeting_value.setText(task.title + day)
        self.place_value.setText(place)
        self._show_rows(task=True)
        self.open_button.setVisible(not (task.manual or team))
        self.copy_button.show()
        self.show()

    def show_decision(self, decision: MeetingDecision, today: date, place: str, others: list[str]) -> None:
        self._task_id = None
        self._meeting_id = decision.meeting_id
        self.heading.setText("Detalle de decisión")
        self.heading_icon.setPixmap(_icon("flag", "#9CCBF5", 18))
        self.title.setText(decision.text)
        self.state_pill.setText("Acuerdo")
        self.state_pill.setProperty("state", "decision")
        _restyle(self.state_pill)
        self.meeting_value.setText(f"{decision.title} · {_short_day(decision.day, today)}")
        self.place_value.setText(place)
        self.others_value.setText("\n".join(f"• {text}" for text in others) or "Es la única de esa reunión.")
        self._show_rows(task=False)
        self.open_button.show()
        self.copy_button.hide()
        self.show()


class AddTaskDialog(QDialog):
    """«Añadir tarea»: something that came up outside a meeting, filed where the filters point."""

    added = Signal(dict)  # text, owner, due, priority, description, organization_id, project_id

    def __init__(self, store: Storage, owners: list[str], today: date, organization_id: str | None,
                 project_id: str | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("addTaskDialog")  # the app's dark theme (app.py)
        self.setWindowTitle("Añadir tarea")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)
        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("Qué hay que hacer")
        form.addRow("Tarea", self.text_input)
        self.owner_combo = QComboBox()
        self.owner_combo.setEditable(True)
        self.owner_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.owner_combo.addItems(owners)
        self.owner_combo.setEditText("")
        self.owner_combo.lineEdit().setPlaceholderText("Sin responsable")
        form.addRow("Responsable", self.owner_combo)
        self.due_input = QDateEdit()
        self.due_input.setCalendarPopup(True)
        self.due_input.setDisplayFormat("dd/MM/yyyy")
        self.due_input.setDate(QDate(add_business_days(today, DEFAULT_BUSINESS_DAYS)))
        form.addRow("Fecha", self.due_input)
        self.priority_combo = QComboBox()
        for priority in PRIORITIES:
            self.priority_combo.addItem(PRIORITY_NAMES[priority], priority)
        self.priority_combo.setCurrentIndex(self.priority_combo.findData("normal"))
        form.addRow("Prioridad", self.priority_combo)
        self.organization_combo = QComboBox()
        self.organization_combo.addItem(VAULT_LABEL, None)
        for row in store.list_organizations():
            self.organization_combo.addItem(row["name"], row["id"])
        self.organization_combo.setCurrentIndex(max(0, self.organization_combo.findData(organization_id)))
        form.addRow("Organización", self.organization_combo)
        self.project_combo = QComboBox()
        form.addRow("Proyecto", self.project_combo)
        self._fill_projects(project_id)
        self.description_input = QPlainTextEdit()
        self.description_input.setObjectName("solutionInput")
        self.description_input.setPlaceholderText("Más detalle (opcional)")
        self.description_input.setFixedHeight(80)
        form.addRow("Descripción", self.description_input)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.setObjectName("ghostButton")
        buttons.addWidget(self.cancel_button)
        self.add_button = QPushButton("Añadir")
        self.add_button.setObjectName("primaryButton")
        self.add_button.setEnabled(False)
        buttons.addWidget(self.add_button)
        layout.addLayout(buttons)
        self.text_input.textChanged.connect(lambda text: self.add_button.setEnabled(bool(text.strip())))
        self.organization_combo.currentIndexChanged.connect(lambda _index: self._fill_projects(None))
        self.cancel_button.clicked.connect(self.reject)
        self.add_button.clicked.connect(self._add)

    def _fill_projects(self, project_id: str | None) -> None:
        organization = self.organization_combo.currentData()
        self.project_combo.clear()
        self.project_combo.addItem(NO_PROJECT_LABEL, None)
        if organization is not None:
            for row in self.store.list_projects(organization):
                self.project_combo.addItem(row["name"], row["id"])
        self.project_combo.setCurrentIndex(max(0, self.project_combo.findData(project_id)))
        self.project_combo.setEnabled(organization is not None)  # a project belongs to an organization

    def _add(self) -> None:
        if not self.text_input.text().strip():
            return
        self.added.emit({"text": self.text_input.text(), "owner": self.owner_combo.currentText(),
                         "due": self.due_input.date().toPython(), "priority": self.priority_combo.currentData(),
                         "description": self.description_input.toPlainText(),
                         "organization_id": self.organization_combo.currentData(),
                         "project_id": self.project_combo.currentData()})
        self.accept()


class TasksPage(QWidget):
    """The minutes' tasks on a Kanban board, or their decisions, filtered by organization, project and owner."""

    open_meeting = Signal(str)
    astro_says = Signal(str)  # «Que lo diga Astro» in a task's panel
    copied = Signal(str)  # what to tell the user after "Copiar para Teams" or an export
    team_synced = Signal(object, str)  # when the team folder was synced (aware datetime) and its error, if any

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.today = date.today  # replaced in tests to pin the day overdue tasks are counted on
        self.now = lambda: datetime.now(timezone.utc)  # when a change to a colleague's task is made
        self._team: list[MeetingTask] = []  # colleagues' shared tasks that are this person's
        self._team_name = ""
        self._synced_team: list[MeetingTask] | None = None  # just synced by the timer, for the next refresh
        # A colleague's file arriving in the team folder syncs a moment later, not at the next periodic sync.
        self._team_watcher = QFileSystemWatcher(self)
        self._team_watcher.directoryChanged.connect(self._team_folder_changed)
        self._team_watcher.fileChanged.connect(self._team_folder_changed)
        self._team_soon = QTimer(self)
        self._team_soon.setSingleShot(True)
        self._team_soon.setInterval(TEAM_SETTLE_MS)
        self._team_soon.timeout.connect(self.sync_team)
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(32, 20, 32, 24)
        page_layout.setSpacing(14)
        self.header = SectionHeader("Tareas")
        page_layout.addWidget(self.header)
        page_layout.addWidget(self._build_toolbar())
        page_layout.addLayout(self._build_filters())

        body = QHBoxLayout()
        body.setSpacing(16)
        self.columns = {state: KanbanColumn(state) for state in BOARD_STATES}
        board = QWidget()
        board.setObjectName("pageContent")
        board_layout = QHBoxLayout(board)
        board_layout.setContentsMargins(0, 0, 0, 0)
        board_layout.setSpacing(12)
        for column in self.columns.values():
            board_layout.addWidget(column, 1)
            column.task_dropped.connect(lambda meeting_id, key, state=column.state: self._dropped(meeting_id, key, state))
            column.range_changed.connect(self.refresh)
        self.board = self._scroll(board, sideways=True)
        self.empty_state = EmptyState("check", art_height=90)
        self._decisions_body = QWidget()
        self._decisions_body.setObjectName("pageContent")
        self._decisions_layout = QVBoxLayout(self._decisions_body)
        self._decisions_layout.setContentsMargins(0, 0, 8, 0)
        self._decisions_layout.setSpacing(10)
        self._decisions_layout.addStretch(1)
        self.decisions_view = self._scroll(self._decisions_body, sideways=False)
        self.week_view = self._build_week_view()
        self.stack = QStackedWidget()
        for widget in (self.board, self.empty_state, self.decisions_view, self.week_view):
            self.stack.addWidget(widget)
        body.addWidget(self.stack, 1)
        self.detail = DetailPanel()
        body.addWidget(self.detail)
        page_layout.addLayout(body, 1)

        self._tasks: list[MeetingTask] = []
        self._decisions: list[MeetingDecision] = []
        self.decision_cards: list[DecisionCard] = []
        self._place: dict[str, str] = {}
        self._owner_names: list[str] = []  # everyone a task can be given to: the owners and the people
        self._scope_tasks: list[MeetingTask] = []  # the tasks of this organization and project, any owner
        self._selection: tuple[str, str, str] | None = None  # ("task", meeting, key) or ("decision", meeting, text)
        self._week: date | None = None  # the Monday Semana shows; None follows today
        # Replaced in tests: the save dialog is modal. Receives the suggested file name.
        self.choose_export_path = lambda suggested: QFileDialog.getSaveFileName(
            self, "Exportar tareas y decisiones", suggested, "CSV para Excel (*.csv)")[0]
        # Replaced in tests: the question is modal. Receives the task's text; True deletes it.
        self.confirm_delete = lambda text: QMessageBox.question(
            self, "Eliminar tarea", f"¿Eliminar «{text}»? No se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
        self.add_dialog: AddTaskDialog | None = None

        self.organization_combo.currentIndexChanged.connect(lambda _index: self._organization_changed())
        self.project_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.owner_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.copy_button.clicked.connect(self.copy_for_teams)
        self.copy_solved_button.clicked.connect(self.copy_solved)
        self.add_button.clicked.connect(self.open_add_task)
        self.people_button.clicked.connect(self.open_people)
        self._views.buttonClicked.connect(lambda _button: self.refresh())
        self.export_button.clicked.connect(self.export_section)
        self.detail.closed.connect(self.close_detail)
        self.detail.open_requested.connect(self.open_meeting.emit)
        self.detail.move_requested.connect(self._move_selected)
        self.detail.save_requested.connect(self._save_selected)
        self.detail.priority_requested.connect(self._prioritize_selected)
        self.detail.astro_requested.connect(self.astro_says.emit)
        self.detail.copy_requested.connect(self.copy_selected_for_teams)
        self.reload_filters()

    def _build_toolbar(self) -> QFrame:
        """The counts and the Tareas/Semana/Decisiones switch, in one bar; its actions go in the filters row."""
        bar = QFrame()
        bar.setObjectName("statsBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)
        self.pending_chip, self.overdue_chip, self.done_chip, self.decisions_chip = (QLabel() for _ in range(4))
        for chip in (self.pending_chip, self.overdue_chip, self.done_chip, self.decisions_chip):
            chip.setObjectName("statChip")
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)  # a count is never cut
            row.addWidget(chip)
        self.overdue_chip.setObjectName("statChipWarning")
        divider = QFrame()
        divider.setObjectName("statDivider")
        row.addWidget(divider)
        self.tasks_button = QPushButton("Tareas")
        self.week_button = QPushButton("Semana")
        self.week_button.setToolTip("Las tareas de este filtro por día, de lunes a viernes")
        self.decisions_button = QPushButton("Decisiones")
        self._views = QButtonGroup(self)
        for button, icon in ((self.tasks_button, "list"), (self.week_button, "calendar"),
                             (self.decisions_button, "flag")):
            button.setCheckable(True)
            button.setObjectName("ghostButton")
            button.setIcon(_icon(icon, "#D6DEF7", 16))
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self._views.addButton(button)
            row.addWidget(button)
        self.tasks_button.setChecked(True)
        row.addStretch(1)
        # The actions are icons beside «Añadir tarea»; each tooltip says what it does.
        self.export_button = self._toolbar_action(
            "download", "Exportar…",
            "Exportar…: guarda las tareas y decisiones de este filtro en un archivo para Excel (CSV)")
        self.copy_button = self._toolbar_action(
            "copy", "Copiar para Teams",
            "Copiar para Teams: copia las tareas pendientes de este filtro como tabla, para pegarlas en un chat "
            "de Teams o en una tabla de Loop")
        self.copy_solved_button = self._toolbar_action(
            "check", "Copiar resueltas",
            "Copiar resueltas: copia las tareas que muestra Hechas, con su solución, para pegarlas en un chat")
        return bar

    @staticmethod
    def _toolbar_action(icon: str, name: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("iconButton")
        button.setProperty("toolbar", True)  # framed, like the filters beside it
        button.setIcon(_icon(icon, "#D6DEF7", 18))
        button.setAccessibleName(name)
        button.setToolTip(tooltip)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return button

    def _build_week_view(self) -> QWidget:
        """Semana: the week's days from Monday to Friday, with Atrasadas first in the current week."""
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.previous_week_button = QPushButton("‹ Anterior")
        self.this_week_button = QPushButton("Esta semana")
        self.next_week_button = QPushButton("Siguiente ›")
        self.week_label = QLabel()
        self.week_label.setObjectName("sectionTitle")
        bar.addWidget(self.week_label, 1)
        for button, step in ((self.previous_week_button, -1), (self.this_week_button, 0), (self.next_week_button, 1)):
            button.setObjectName("ghostButton")
            button.clicked.connect(lambda _checked=False, step=step: self.show_week(step))
            bar.addWidget(button)
        layout.addLayout(bar)
        days = QWidget()
        days.setObjectName("pageContent")
        row = QHBoxLayout(days)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.day_columns = [DayColumn() for _ in range(6)]  # Atrasadas, then Monday to Friday
        for column in self.day_columns:
            row.addWidget(column, 1)
        layout.addWidget(self._scroll(days, sideways=True), 1)
        return view

    def show_week(self, step: int) -> None:
        """Move Semana a week back (-1) or ahead (1), or back to this week (0)."""
        current = self._week or week_start(self.today())
        self._week = None if step == 0 else current + timedelta(weeks=step)
        self.refresh()

    def _show_week(self, today: date) -> None:
        monday = self._week or week_start(today)
        friday = monday + timedelta(days=4)
        self.week_label.setText(f"Semana del {_short_day(monday, today)} al {_short_day(friday, today)}")
        tasks = sorted(self._tasks, key=lambda task: PRIORITIES.index(task.priority))  # stable within a level
        late = [task for task in tasks if not task.done and task.due_date < monday] \
            if monday == week_start(today) else []
        atrasadas = self.day_columns[0]
        atrasadas.show_day("Atrasadas", [self._task_card(task, today) for task in late])
        atrasadas.setVisible(bool(late))
        for offset, column in enumerate(self.day_columns[1:]):
            day = monday + timedelta(days=offset)
            last = monday + timedelta(days=6) if offset == 4 else day  # the weekend's go on Friday
            shown = [task for task in tasks if day <= task.due_date <= last]
            column.show_day(_short_day(day, today), [self._task_card(task, today) for task in shown],
                            today=day == today)
        self.stack.setCurrentWidget(self.week_view)

    def _build_filters(self) -> QHBoxLayout:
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
        filters.addStretch(1)
        for button in (self.export_button, self.copy_button, self.copy_solved_button):
            filters.addWidget(button)
        self.add_button = QPushButton("Añadir tarea")
        self.add_button.setObjectName("primaryButton")
        self.add_button.setIcon(_icon("plus", "#FFFFFF", 16))
        self.add_button.setToolTip("Anota una tarea que surgió fuera de una reunión")
        filters.addWidget(self.add_button)
        self.people_button = QPushButton("Personas…")
        self.people_button.setObjectName("ghostButton")
        self.people_button.setToolTip("Une las distintas formas en que las minutas nombran a una misma persona")
        filters.addWidget(self.people_button)
        self.people_dialog: PeopleDialog | None = None
        return filters

    @staticmethod
    def _scroll(widget: QWidget, *, sideways: bool) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        if not sideways:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("pageViewport")
        scroll.setWidget(widget)
        return scroll

    def reload_filters(self) -> None:
        """Re-read organizations and projects, keeping the current choice when it still exists."""
        organization, project = self.organization_combo.currentData(), self.project_combo.currentData()
        self.organization_combo.blockSignals(True)
        self.organization_combo.clear()
        self.organization_combo.addItem("Todas las organizaciones", _ALL)
        self.organization_combo.addItem(VAULT_LABEL, _NONE)
        for row in self.store.list_organizations():
            self.organization_combo.addItem(row["name"], row["id"])
        if self._team_settings() is not None:
            self.organization_combo.addItem(TEAM_FILTER_LABEL, _TEAM)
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

    def summary(self) -> str:
        """The bar's counts as one line, e.g. "3 pendientes · 1 vencida · 2 hechas · 5 decisiones"."""
        chips = (self.pending_chip, self.overdue_chip, self.done_chip, self.decisions_chip)
        return " · ".join(chip.text() for chip in chips if not chip.isHidden())

    def _team_settings(self):
        """The team settings once a team folder was chosen; None before (and no settings file is made)."""
        if not (self.store.root / TEAM_FILE).is_file():
            return None
        settings = load_team_settings(self.store.root)
        return settings if settings.folder else None

    def _sync_team(self) -> tuple[list[MeetingTask], list]:
        """Publish this PC's shared tasks, apply colleagues' changes and read theirs: (my team tasks, applied).

        Nothing happens until a team folder is chosen in Configuración. A sync that fails never breaks Tareas:
        the team tasks stay as they could be read, and Configuración › Equipo shows the error.
        """
        settings = self._team_settings()
        if settings is None:
            self._watch_team(None)
            return [], []
        self._team_name = load_local_name(self.store.root)
        now, error = self.now(), ""
        try:
            members, applied = sync_team(self.store, settings, self._team_name, now)
        except Exception as exc:  # noqa: BLE001 - a shared folder must never break the board
            error = str(exc) or type(exc).__name__
            members, applied = [], []
            try:
                members = read_members(settings)
            except Exception:  # noqa: BLE001
                pass
        try:
            team = team_tasks(members, settings, self._team_name)
        except Exception as exc:  # noqa: BLE001
            team, error = list(self._team), error or str(exc) or type(exc).__name__
        self._watch_team(settings)
        self.team_synced.emit(now, error)
        return team, applied

    def _watch_team(self, settings) -> None:
        """Watch the team folder as it is now: a colleague's file replaced by OneDrive drops out of the watch."""
        try:
            wanted = {Path(path) for path in watched_paths(settings)} if settings else set()
        except OSError:
            wanted = set()
        watcher = self._team_watcher
        watched = watcher.directories() + watcher.files()
        if {Path(path) for path in watched} == wanted:
            return
        if watched:
            watcher.removePaths(watched)
        if wanted:
            watcher.addPaths([str(path) for path in sorted(wanted)])

    def _team_folder_changed(self, _path: str) -> None:
        self._team_soon.start()  # restarted by every step of a write: one sync once the folder settles

    def sync_team(self) -> None:
        """The periodic team sync: show what changed, never while a task is being edited or dragged."""
        if self.detail.has_changes() or TaskCard.dragging:
            return
        team, applied = self._sync_team()
        if applied or team != self._team:
            self._synced_team = team  # refresh shows it without syncing again
            self.refresh()

    def refresh(self) -> None:
        team_only = self.organization_combo.currentData() == _TEAM
        organization = _filter_value(self.organization_combo.currentData())
        project = _filter_value(self.project_combo.currentData()) if organization not in (ANY, None) else ANY
        tasks = [] if team_only else list_tasks(self.store, organization_id=organization, project_id=project)
        self._team = self._synced_team if self._synced_team is not None else self._sync_team()[0]
        self._synced_team = None
        if organization is ANY and project is ANY:  # «Todas las organizaciones» or «Del equipo»
            tasks = tasks + self._team
        elif organization is not None:  # one of this PC's organizations: also the team's of the same name
            project_name = ANY if project is ANY else None if project is None else self.project_combo.currentText()
            tasks = tasks + [task for task in self._team
                             if _team_place_matches(task, self.organization_combo.currentText(), project_name)]
        self._scope_tasks = tasks
        owner = self._reload_owners(tasks)
        if owner != _ALL:
            tasks = [task for task in tasks if owner_key(task.owner) == owner]
        self._tasks = tasks
        self._decisions = [] if team_only else list_decisions(self.store, organization_id=organization,
                                                                  project_id=project)
        self._place = self._places()
        today = self.today()
        done = sum(task.done for task in tasks)
        overdue = sum(task.is_overdue(today) for task in tasks)
        self.pending_chip.setText(_count(len(tasks) - done, "pendiente", "pendientes"))
        self.overdue_chip.setText(_count(overdue, "vencida", "vencidas"))
        self.overdue_chip.setHidden(not overdue)
        self.done_chip.setText(_count(done, "hecha", "hechas"))
        self.decisions_chip.setText(_count(len(self._decisions), "decisión", "decisiones"))
        self.export_button.setEnabled(bool(tasks or self._decisions))
        showing_decisions = self.decisions_button.isChecked()
        self.owner_combo.setEnabled(not showing_decisions)
        self.people_button.setEnabled(not showing_decisions)
        self.copy_button.setEnabled(not showing_decisions and done < len(tasks))
        self.copy_solved_button.setEnabled(not showing_decisions and bool(self._solved(today)))
        if showing_decisions:
            self._show_decisions(today)
        elif self.week_button.isChecked():
            self._show_week(today)
        else:
            self._show_board(today)
        self._show_selection(today)

    def _show_board(self, today: date) -> None:
        for state, column in self.columns.items():
            cards = []
            tasks = sorted((task for task in self._tasks if task.column == state),
                           key=lambda task: PRIORITIES.index(task.priority))  # stable: same order within a level
            since = column.since(today)
            shown = [task for task in tasks if since is None or task.done_on is None or task.done_on >= since]
            for task in shown:
                cards.append(self._task_card(task, today))
            column.set_cards(cards, hidden=len(tasks) - len(shown))
        if self._tasks:
            self.stack.setCurrentWidget(self.board)
        else:
            self.empty_state.setText(self._empty_text())
            self.stack.setCurrentWidget(self.empty_state)

    def _empty_text(self) -> str:
        if self.organization_combo.currentData() != _TEAM:
            return ("No hay tareas aquí todavía. Aparecen cuando una minuta incluye la tabla de Tareas, o con "
                    "«Añadir tarea».")
        if not person_key(self._team_name):
            return NO_NAME_TEAM_TEXT
        return (f"No hay tareas del equipo para {self._team_name}. Aparecen cuando las minutas que comparte un "
                "compañero te nombran como responsable.")

    def _task_card(self, task: MeetingTask, today: date) -> TaskCard:
        """A task's card, wired to the page: select it, open its minutes, move, finish or delete it."""
        card = TaskCard(task, today)
        card.clicked.connect(lambda task=task: self.select(("task", task.meeting_id, task.key)))
        card.open_requested.connect(lambda task=task: self.open_meeting.emit(task.meeting_id))
        card.move_requested.connect(lambda state, task=task: self.move_task(task, state))
        card.done_toggled.connect(lambda done, task=task: self._set_done(task, done))
        card.delete_requested.connect(lambda task=task: self.delete_task(task))
        return card

    def _show_decisions(self, today: date) -> None:
        for card in self.decision_cards:
            self._decisions_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.decision_cards = []
        for index, decision in enumerate(self._decisions):
            card = DecisionCard(decision, today, self._place.get(decision.meeting_id, VAULT_LABEL))
            card.clicked.connect(lambda decision=decision: self.select(("decision", decision.meeting_id, decision.text)))
            card.double_clicked.connect(lambda decision=decision: self.open_meeting.emit(decision.meeting_id))
            self._decisions_layout.insertWidget(index, card)
            self.decision_cards.append(card)
        if self._decisions:
            self.stack.setCurrentWidget(self.decisions_view)
        else:
            self.empty_state.setText("No hay decisiones aquí todavía. Aparecen cuando una minuta tiene su sección "
                                     "de Decisiones.")
            self.stack.setCurrentWidget(self.empty_state)

    def select(self, selection: tuple[str, str, str]) -> None:
        """Open a task's or a decision's detail in the side panel."""
        self._selection = selection
        self._show_selection(self.today())

    def close_detail(self) -> None:
        self._selection = None
        self._show_selection(self.today())

    def _selected_task(self) -> MeetingTask | None:
        if self._selection is None or self._selection[0] != "task":
            return None
        _kind, meeting_id, key = self._selection
        return next((task for task in self._tasks if (task.meeting_id, task.key) == (meeting_id, key)), None)

    def _selected_decision(self) -> MeetingDecision | None:
        if self._selection is None or self._selection[0] != "decision":
            return None
        _kind, meeting_id, text = self._selection
        return next((item for item in self._decisions if (item.meeting_id, item.text) == (meeting_id, text)), None)

    def _show_selection(self, today: date) -> None:
        """Show the selected item in the panel and mark its card; nothing selected or gone closes the panel."""
        showing_decisions = self.decisions_button.isChecked()
        task = None if showing_decisions else self._selected_task()
        decision = self._selected_decision() if showing_decisions else None
        for column in [*self.columns.values(), *self.day_columns]:
            for card in column.cards:
                card.set_selected(task is not None and card.task.key == task.key
                                  and card.task.meeting_id == task.meeting_id)
        for card in self.decision_cards:
            card.set_selected(card.decision == decision)
        if task is not None:
            self.detail.show_task(task, today, self._place.get(task.place_key, VAULT_LABEL), self._owner_names,
                                  task_context(task, self._scope_tasks, today))
        elif decision is not None:
            others = [item.text for item in self._decisions
                      if item.meeting_id == decision.meeting_id and item.text != decision.text]
            self.detail.show_decision(decision, today, self._place.get(decision.meeting_id, VAULT_LABEL), others)
        else:
            self.detail.hide()

    def _change_team_task(self, task: MeetingTask, state: str, solution: str) -> None:
        """Keep a change to a colleague's task in this PC's team file; it reaches them on the next sync."""
        record_change(self.store.root, load_team_settings(self.store.root), task, state=state, solution=solution,
                      now=self.now())

    def move_task(self, task: MeetingTask, state: str) -> None:
        """Move a task to a board column and keep it there (tasks.json, or the team file for a colleague's)."""
        if state == task.column:
            return
        if task.team_id:
            self._change_team_task(task, state, task.solution)
        else:
            set_state(self.store.root / task.meeting_id, task.key, state, on=self.today())
        self.refresh()

    def _move_selected(self, state: str) -> None:
        task = self._selected_task()
        if task is not None:
            self.move_task(task, state)

    def _dropped(self, meeting_id: str, key: str, state: str) -> None:
        task = next((task for task in self._tasks if (task.meeting_id, task.key) == (meeting_id, key)), None)
        if task is not None:
            self.move_task(task, state)

    def _set_done(self, task: MeetingTask, done: bool) -> None:
        if task.team_id:
            self._change_team_task(task, "done" if done else "pending", task.solution)
        else:
            set_done(self.store.root / task.meeting_id, task.key, done, on=self.today())
        self.refresh()

    def _prioritize_selected(self, priority: str) -> None:
        task = self._selected_task()
        if task is not None and not task.team_id and priority != task.priority:
            set_priority(self.store.root / task.meeting_id, task.key, priority)
            self.refresh()

    def _save_selected(self, owner: str, description: str, solution: str) -> None:
        """Keep the selected task's new owner, description and solution; its minutes' owner needs no copy."""
        task = self._selected_task()
        if task is None:
            return
        if task.team_id:  # only the solution is hers to change
            if solution != task.solution:
                self._change_team_task(task, task.column, solution)
            self.detail.drop_edits()
            self.refresh()
            return
        folder = self.store.root / task.meeting_id
        if owner_key(owner) != owner_key(task.owner):
            set_owner(folder, task.key, "" if owner_key(owner) == owner_key(task.owner_said) else owner)
        if description != task.description:
            set_description(folder, task.key, description)
        if solution != task.solution:
            set_solution(folder, task.key, solution)
        self.detail.drop_edits()
        self.refresh()

    def _places(self) -> dict[str, str]:
        """Each meeting's, and each task added by hand's, "Organización › Proyecto" (by `place_key`), for the
        export, the decision cards and the panel."""
        organizations = {row["id"]: row["name"] for row in self.store.list_organizations()}
        projects = {row["id"]: row["name"] for organization in organizations
                    for row in self.store.list_projects(organization)}

        def place(organization_id, project_id) -> str:
            names = [organizations.get(organization_id) or VAULT_LABEL]
            if project_id in projects:
                names.append(projects[project_id])
            return " › ".join(names)

        places = {meeting["id"]: place(meeting["organization_id"], meeting["project_id"])
                  for meeting in self.store.list_meetings()}
        places.update((task.place_key, place(task.organization_id, task.project_id))
                      for task in self._tasks if task.manual)
        places.update((task.place_key, task.team_place) for task in self._tasks if task.team_id)
        return places

    def open_add_task(self) -> None:
        """«Añadir tarea», filed by default where the organization and project filters point."""
        organization = _filter_value(self.organization_combo.currentData())
        project = _filter_value(self.project_combo.currentData()) if organization not in (ANY, None) else None
        self.add_dialog = AddTaskDialog(self.store, self._owner_names, self.today(),
                                        None if organization is ANY else organization,
                                        None if project is ANY else project, self)
        self.add_dialog.added.connect(self._add_task)
        self.add_dialog.show()

    def _add_task(self, values: dict) -> None:
        key = add_manual_task(self.store, values["text"], values["owner"], values["due"],
                              organization_id=values["organization_id"], project_id=values["project_id"],
                              today=self.today())
        folder = self.store.root / MANUAL_DIR
        if values["priority"] != "normal":
            set_priority(folder, key, values["priority"])
        if values["description"].strip():
            set_description(folder, key, values["description"])
        self._selection = ("task", MANUAL_DIR, key)  # show what was added
        self.refresh()

    def delete_task(self, task: MeetingTask) -> None:
        """Delete a task added by hand, once confirmed; the minutes' tasks come and go with their minutes."""
        if not task.manual or not self.confirm_delete(task.text):
            return
        delete_manual_task(self.store, task.key)
        self.refresh()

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
        people = {owner_key(person.name): person.name for person in load_people(self.store.root)}
        self._owner_names = [name for key, name in sorted({**people, **owners}.items()) if key]
        self.owner_combo.blockSignals(True)
        self.owner_combo.clear()
        self.owner_combo.addItem("Todos los responsables", _ALL)
        for key in sorted(owners):
            self.owner_combo.addItem(owners[key], key)
        self.owner_combo.setCurrentIndex(max(0, self.owner_combo.findData(chosen)))
        self.owner_combo.blockSignals(False)
        return self.owner_combo.currentData()

    def open_people(self) -> None:
        """The Personas window; the board follows every merge or separation."""
        self.people_dialog = PeopleDialog(self.store, self)
        self.people_dialog.changed.connect(self.refresh)
        self.people_dialog.show()

    def _solved(self, today: date) -> list[MeetingTask]:
        """The done tasks Hechas shows, by its range."""
        since = self.columns["done"].since(today)
        return [task for task in self._tasks
                if task.done and (since is None or task.done_on is None or task.done_on >= since)]

    def copy_solved(self) -> None:
        """Put what Hechas shows on the clipboard, with each solution, ready to paste in a Teams chat."""
        today = self.today()
        solved = self._solved(today)
        if not solved:
            return
        combo = self.columns["done"].range_combo
        period = combo.currentText().lower() if combo.currentData() else ""
        QApplication.clipboard().setText(solved_message(solved, today, period))
        self.copied.emit("1 tarea resuelta copiada. Pégala en el chat de Teams." if len(solved) == 1
                         else f"{len(solved)} tareas resueltas copiadas. Pégalas en el chat de Teams.")

    def copy_for_teams(self) -> None:
        """Put the pending tasks of the current filters on the clipboard, ready to paste in a Teams chat."""
        pending = sum(not task.done for task in self._tasks)
        if not pending:
            return
        today, names = self.today(), owner_names(self._tasks)
        _clipboard_table(teams_message(self._tasks, today),
                         teams_table([task for task in self._tasks if not task.done], names, today))
        self.copied.emit(f"{pending} tarea copiada. Pégala en el chat de Teams." if pending == 1
                         else f"{pending} tareas copiadas. Pégalas en el chat de Teams.")

    def copy_selected_for_teams(self) -> None:
        """Put only the selected task on the clipboard, as a one-row table, done or not."""
        task = self._selected_task()
        if task is None:
            return
        today, names = self.today(), owner_names(self._tasks)
        _clipboard_table(teams_text("Tarea:", [task], names, today), teams_table([task], names, today))
        self.copied.emit("Tarea copiada como tabla. Pégala en el chat de Teams.")
