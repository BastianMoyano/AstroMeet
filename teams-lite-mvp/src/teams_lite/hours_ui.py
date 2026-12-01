"""The Horas en reuniones card in Organización: time per client and project, exported for Excel."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .hours import PERIODS, PlaceHours, format_duration, hours_by_place, hours_csv, period_range
from .storage import Storage

COLUMNS = ("Organización", "Proyecto", "Reuniones", "Horas")


class HoursCard(QFrame):
    status = Signal(str, str)  # message, tone: what the app's status line should say

    def __init__(self, store: Storage, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("card")
        self.today = date.today  # replaced in tests
        # Replaced in tests: the save dialog is modal. Receives the suggested file name.
        self.choose_export_path = lambda suggested: QFileDialog.getSaveFileName(
            self, "Exportar horas", suggested, "CSV para Excel (*.csv)")[0]
        self._rows: list[PlaceHours] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(8)
        top = QHBoxLayout()
        title = QLabel("Horas en reuniones")
        title.setObjectName("sectionTitle")
        top.addWidget(title, 1)
        self.period_combo = QComboBox()
        self.period_combo.setAccessibleName("Período")
        for key, label in PERIODS:
            self.period_combo.addItem(label, key)
        self.period_combo.setCurrentIndex(self.period_combo.findData("mes"))
        top.addWidget(self.period_combo)
        self.export_button = QPushButton("Exportar…")
        self.export_button.setToolTip("Guarda estas horas en un archivo para Excel (CSV)")
        top.addWidget(self.export_button)
        layout.addLayout(top)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("tasksTable")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setMaximumHeight(220)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.total_label = QLabel()
        self.total_label.setObjectName("sectionMeta")
        layout.addWidget(self.total_label)

        self.period_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.export_button.clicked.connect(self.export)
        self.refresh()

    def refresh(self) -> None:
        start, end = period_range(str(self.period_combo.currentData()), self.today())
        self._rows = hours_by_place(self.store, start, end)
        self.table.setRowCount(0)
        for row in self._rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            for column, text in enumerate((row.organization, row.project, str(row.meetings),
                                           format_duration(row.seconds))):
                self.table.setItem(index, column, QTableWidgetItem(text))
        meetings = sum(row.meetings for row in self._rows)
        if meetings:
            noun = "reunión" if meetings == 1 else "reuniones"
            self.total_label.setText(
                f"Total: {meetings} {noun} · {format_duration(sum(row.seconds for row in self._rows))}")
        else:
            self.total_label.setText("Sin reuniones en este período.")
        self.export_button.setEnabled(bool(self._rows))

    def export(self) -> None:
        if not self._rows:
            return
        period = self.period_combo.currentText()
        path = self.choose_export_path(f"Horas en reuniones - {period} - {self.today():%Y-%m-%d}.csv")
        if not path:
            return
        try:
            Path(path).write_text(hours_csv(self._rows), encoding="utf-8-sig", newline="")
        except OSError as exc:
            self.status.emit(f"No se pudo exportar: {exc}", "error")
            return
        self.status.emit(f"Se exportaron las horas a {Path(path).name}.", "success")
