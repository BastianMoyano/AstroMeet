"""The Respaldo card of the Respaldos section: daily backup without audio, back up now, restore on a new PC."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import threading
import uuid

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .backup import (
    DATABASE,
    BackupError,
    backup_due,
    load_backup_settings,
    now_utc,
    restore_backup,
    run_backup,
    save_backup_settings,
)
from .storage import Storage


class _Signals(QObject):
    finished = Signal(bool, str)  # ok, message; emitted from the backup thread


class BackupCard(QFrame):
    """Shows and changes data/backup.json; backs up off the UI thread."""

    status = Signal(str, str)  # message, tone: what the app's status line should say
    restored = Signal()

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("card")
        self._running = False
        self._signals = _Signals()
        self._signals.finished.connect(self._finished)
        # Replaced in tests: the folder picker and the restore confirmation are modal dialogs.
        self.choose_folder = lambda: QFileDialog.getExistingDirectory(self, "Carpeta del respaldo",
                                                                    self.settings.folder or "")
        self.confirm = self._confirm_restore

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(8)
        title = QLabel("Respaldo")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        hint = QLabel("Copia cada día las minutas, transcripciones, tareas y capturas (sin el audio) a otra carpeta, "
                      "como OneDrive. Si cambias de PC, restauras todo desde ahí.")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.enabled_checkbox = QCheckBox("Respaldar cada día (sin el audio)")
        layout.addWidget(self.enabled_checkbox)
        row = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        row.addWidget(self.folder_label, 1)
        self.change_button = QPushButton("Cambiar carpeta…")
        self.change_button.setObjectName("ghostButton")
        row.addWidget(self.change_button)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        self.status_label = QLabel()
        self.status_label.setObjectName("sectionMeta")
        buttons.addWidget(self.status_label, 1)
        self.now_button = QPushButton("Respaldar ahora")
        self.restore_button = QPushButton("Restaurar desde el respaldo…")
        self.restore_button.setObjectName("ghostButton")
        self.restore_button.setToolTip("Solo en un Zenith Meet sin reuniones, como una PC nueva: nunca reemplaza nada")
        buttons.addWidget(self.now_button)
        buttons.addWidget(self.restore_button)
        layout.addLayout(buttons)

        self.enabled_checkbox.toggled.connect(self._enabled_changed)
        self.change_button.clicked.connect(self._change_folder)
        self.now_button.clicked.connect(self.run_now)
        self.restore_button.clicked.connect(self.restore)
        self.reload()

    def reload(self) -> None:
        self.settings = load_backup_settings(self.store.root)
        if self.settings.install_id is None:  # first run: name this install, so its backups are its own
            save_backup_settings(self.store.root, replace(self.settings, install_id=uuid.uuid4().hex))
            self.settings = load_backup_settings(self.store.root)
        self.enabled_checkbox.blockSignals(True)
        self.enabled_checkbox.setChecked(self.settings.enabled)
        self.enabled_checkbox.blockSignals(False)
        self.folder_label.setText(f"Carpeta: {self.settings.folder}" if self.settings.folder
                                  else "Sin carpeta: elige una para respaldar.")
        self.status_label.setText(self._last_text())
        self.now_button.setEnabled(bool(self.settings.folder) and not self._running)
        folder = Path(self.settings.folder) if self.settings.folder else None
        self.restore_button.setEnabled(
            folder is not None and (folder / DATABASE).is_file() and not self.store.list_meetings())

    def _last_text(self) -> str:
        if not self.settings.last_utc:
            return "Todavía no se respaldó."
        try:
            when = datetime.fromisoformat(self.settings.last_utc).astimezone()
        except ValueError:
            return "Todavía no se respaldó."
        return f"Último respaldo: {when:%d/%m %H:%M}"

    def _save(self, **changes) -> None:
        save_backup_settings(self.store.root, replace(self.settings, **changes))
        self.reload()

    def _enabled_changed(self, enabled: bool) -> None:
        self._save(enabled=enabled)

    def _change_folder(self) -> None:
        folder = self.choose_folder()
        if folder:
            self._save(folder=str(Path(folder)))

    def run_if_due(self) -> None:
        """Called on start and every hour: backs up once per day."""
        self.reload()
        if not self.store.list_meetings():
            return  # nothing to back up yet; a new PC offers Restaurar instead
        if not self._running and backup_due(self.settings, datetime.now(timezone.utc)):
            self.run_now()

    def run_now(self) -> None:
        if self._running or not self.settings.folder:
            return
        self._running = True
        self.now_button.setEnabled(False)
        self.status_label.setText("Respaldando…")
        root, folder, install_id = self.store.root, Path(self.settings.folder), self.settings.install_id

        def work() -> None:
            try:
                result = run_backup(root, folder, install_id=install_id)
            except BackupError as exc:
                self._signals.finished.emit(False, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - a backup failure must never reach the UI thread raw
                self._signals.finished.emit(False, f"No se pudo respaldar: {exc}")
                return
            self._signals.finished.emit(True, f"Respaldo listo: {result.copied} archivos copiados de {result.files}.")

        threading.Thread(target=work, name="backup", daemon=True).start()

    def _finished(self, ok: bool, message: str) -> None:
        self._running = False
        if ok:
            self._save(last_utc=now_utc())
        else:
            self.reload()
            self.status_label.setText("El último respaldo falló.")
        self.status.emit(message, "success" if ok else "error")

    def _confirm_restore(self) -> bool:
        answer = QMessageBox.question(
            self, "Restaurar respaldo",
            f"Se copiarán las reuniones de {self.settings.folder} a este Zenith Meet, sin su audio. ¿Continuar?")
        return answer == QMessageBox.StandardButton.Yes

    def restore(self) -> None:
        if not self.settings.folder or not self.confirm():
            return
        try:
            count = restore_backup(self.settings.folder, self.store.root, install_id=self.settings.install_id)
        except BackupError as exc:
            self.status.emit(str(exc), "error")
            return
        self.reload()
        self.status.emit(f"Se restauró {count} reunión." if count == 1 else f"Se restauraron {count} reuniones.",
                         "success")
        self.restored.emit()
