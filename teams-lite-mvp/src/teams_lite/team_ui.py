"""The Equipo card of Configuración: the shared team folder, which organizations share their tasks, and who else
is there (team.py)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .people import person_key
from .speakers import load_local_name
from .storage import Storage
from .team import (
    TEAM_FILE,
    TeamSettings,
    find_shared_folder,
    leave,
    load_team_settings,
    read_members,
    save_team_settings,
)

NO_FOLDER_TEXT = "Sin carpeta: elige una para compartir tareas con tu equipo."
NO_NAME_TEXT = ("Escribe «Tu nombre en la transcripción» en Grabar: así sabe Zenith Meet qué tareas del equipo son "
                "tuyas.")


def _member_text(member: dict) -> str:
    """A colleague and when their Zenith Meet last wrote its file, e.g. "Ana (03/12 10:00)"."""
    try:
        when = datetime.fromisoformat(member["updated"]).astimezone()
    except (ValueError, OverflowError, OSError):
        return member["name"]
    return f"{member['name']} ({when:%d/%m %H:%M})"


class TeamCard(QFrame):
    """Shows and changes data/team.json; nothing is kept until a folder is chosen."""

    status = Signal(str, str)  # message, tone: what the app's status line should say
    changed = Signal()  # the folder or the shared organizations changed: Tareas re-reads them

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("card")
        # Replaced in tests: the folder picker is a modal dialog.
        self.choose_folder = lambda: QFileDialog.getExistingDirectory(self, "Carpeta del equipo",
                                                                    self.settings.folder or "")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(8)
        title = QLabel("Equipo")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.hint = QLabel("Si tus compañeros también usan Zenith Meet, elijan la misma carpeta compartida y "
                           "sincronizada, como una de SharePoint o OneDrive. Cada Zenith Meet escribe solo su propio "
                           "archivo ahí y lee los de los demás: cada uno ve en Tareas las tareas que le dan las "
                           "minutas compartidas, y puede marcarlas hechas, moverlas y escribir la solución. En "
                           "OneDrive, haz clic derecho en la carpeta y elige «Mantener siempre en este dispositivo», "
                           "para que los archivos del equipo estén siempre descargados.")
        self.hint.setObjectName("fieldHint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        row = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        row.addWidget(self.folder_label, 1)
        self.change_button = QPushButton("Elegir carpeta…")
        self.change_button.setObjectName("ghostButton")
        row.addWidget(self.change_button)
        self.leave_button = QPushButton("Dejar de compartir")
        self.leave_button.setObjectName("ghostButton")
        self.leave_button.setToolTip("Quita tu archivo de la carpeta: tus compañeros dejan de ver tus tareas")
        row.addWidget(self.leave_button)
        layout.addLayout(row)
        self.members_label = QLabel()
        self.members_label.setObjectName("sectionMeta")
        self.members_label.setWordWrap(True)
        layout.addWidget(self.members_label)
        self.sync_label = QLabel()
        self.sync_label.setObjectName("sectionMeta")
        self.sync_label.setWordWrap(True)
        layout.addWidget(self.sync_label)
        self.organizations_caption = QLabel()
        self.organizations_caption.setObjectName("detailCaption")
        self.organizations_caption.setWordWrap(True)
        layout.addWidget(self.organizations_caption)
        self.organization_list = QListWidget()
        self.organization_list.setObjectName("adminList")  # the dark list of Organización
        self.organization_list.setMaximumHeight(160)
        layout.addWidget(self.organization_list)
        self.name_label = QLabel()
        self.name_label.setObjectName("fieldHint")
        self.name_label.setWordWrap(True)
        layout.addWidget(self.name_label)

        self.change_button.clicked.connect(self._change_folder)
        self.leave_button.clicked.connect(self._leave)
        self.organization_list.itemChanged.connect(self._organization_toggled)
        self.reload()

    def _load(self) -> TeamSettings:
        """The saved settings; before any folder was chosen, empty ones and no file made."""
        return load_team_settings(self.store.root) if (self.store.root / TEAM_FILE).is_file() else TeamSettings()

    def reload(self) -> None:
        """Re-read the settings, the organizations, this person's name and who else is in the folder."""
        self.settings = self._load()
        chosen = bool(self.settings.folder)
        self.folder_label.setText(f"Carpeta: {self.settings.folder}" if chosen else NO_FOLDER_TEXT)
        self.leave_button.setEnabled(chosen)
        self.organization_list.setEnabled(chosen)  # there is nowhere to share them until a folder is chosen
        self.organizations_caption.setText(
            "Organizaciones que comparten sus tareas (las demás quedan privadas)" if chosen
            else "Organizaciones que comparten sus tareas. Elige primero la carpeta del equipo, con «Elegir carpeta…».")
        self.change_button.setObjectName("ghostButton" if chosen else "primaryButton")  # the next step stands out
        self.change_button.style().unpolish(self.change_button)
        self.change_button.style().polish(self.change_button)
        self.organization_list.blockSignals(True)
        self.organization_list.clear()
        for organization in self.store.list_organizations():
            item = QListWidgetItem(organization["name"])
            item.setData(Qt.ItemDataRole.UserRole, organization["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            shared = organization["id"] in self.settings.organizations
            item.setCheckState(Qt.CheckState.Checked if shared else Qt.CheckState.Unchecked)
            self.organization_list.addItem(item)
        self.organization_list.blockSignals(False)
        names = [_member_text(member) for member in read_members(self.settings)] if chosen else []
        self.members_label.setVisible(chosen)
        self.members_label.setText(f"También en la carpeta: {', '.join(names)}." if names
                                   else "Todavía no hay nadie más en la carpeta.")
        self.sync_label.setVisible(chosen and bool(self.sync_label.text()))
        name = load_local_name(self.store.root)
        self.name_label.setText(
            f"Tus compañeros te ven como «{name}». Sus minutas deben nombrarte así para que veas tus tareas "
            "(Personas, en Tareas, ayuda a unificar cómo te escriben)." if person_key(name) else NO_NAME_TEXT)

    def set_sync_status(self, when: datetime, error: str) -> None:
        """What the last team sync did: when, and why it failed if it did."""
        stamp = f"{when.astimezone():%d/%m %H:%M}"
        self.sync_label.setText(f"No se pudo sincronizar ({stamp}): {error}" if error
                                else f"Última sincronización: {stamp}")
        self.sync_label.setObjectName("cardMetaOverdue" if error else "sectionMeta")  # the red of overdue tasks
        self.sync_label.style().unpolish(self.sync_label)
        self.sync_label.style().polish(self.sync_label)
        self.sync_label.show()

    def _save(self, settings: TeamSettings) -> None:
        save_team_settings(self.store.root, settings)
        self.reload()
        self.changed.emit()

    def _change_folder(self) -> None:
        folder = self.choose_folder()
        if not folder:
            return
        settings = load_team_settings(self.store.root)  # makes this PC's member id on first use
        settings.folder = find_shared_folder(str(Path(folder)), settings.member_id)
        self._save(settings)
        self.status.emit(f"Carpeta del equipo: {settings.folder}", "success")

    def _organization_toggled(self, _item: QListWidgetItem) -> None:
        settings = load_team_settings(self.store.root)
        settings.organizations = [item.data(Qt.ItemDataRole.UserRole)
                                  for item in (self.organization_list.item(row)
                                               for row in range(self.organization_list.count()))
                                  if item.checkState() == Qt.CheckState.Checked]
        save_team_settings(self.store.root, settings)  # no reload: the list must not be rebuilt in its own signal
        self.settings = settings
        self.changed.emit()

    def _leave(self) -> None:
        try:
            leave(self.store.root, load_team_settings(self.store.root))
        except OSError as exc:
            self.status.emit(f"No se pudo quitar tu archivo de la carpeta del equipo: {exc}", "error")
            return
        self.reload()
        self.changed.emit()
        self.status.emit("Dejaste de compartir tareas con el equipo.", "success")
