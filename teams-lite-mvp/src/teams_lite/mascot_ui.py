"""Geko, the floating pixel-art chameleon, and the Mascota settings section."""
from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QPoint, QPropertyAnimation, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .astro import AstroMachine, AstroState
from .astro_sprites import DEFAULT_CHARACTER, MASCOTS_DIR, Animation, list_characters, scale_pixels
from .library_ui import PlacementPicker
from .mascot import DEFAULT_TITLE, SCALES, MascotSettings
from .moments import format_offset
from .room import SectionHeader, title_row
from .storage import Storage

DRAG_THRESHOLD = 4  # pixels: a smaller movement is a click that unfolds the actions
ACTIONS_SECONDS = 6  # unfolded actions fold back on their own
PROMPT_SECONDS = 30  # "¿Quieres grabar?" stays up longer: the call has just started
FADE_MS = 160
BUBBLE_SECONDS = 4.0
BUBBLE_MIN_WIDTH, BUBBLE_MAX_WIDTH = 60, 240
POLL_MS = 400  # reactions (capture, success, error) expire on their own; checked this often
SIZE_LABELS = {2: "Pequeña", 3: "Mediana", 4: "Grande", 5: "Muy grande"}
PREVIEW_PX = 128  # the Mascota section's preview box: 64 px frames at 2x, the 32 px placeholder at 4x


class MascotWidget(QWidget):
    """Geko floats over Teams: its look follows the app's real state.

    A click unfolds its actions around it (Grabar/Detener on the left, Capturar on the right, OCR
    below) without moving Geko; a double click opens Zenith Meet; a drag moves it. Its settings live
    in the Mascota section, not on Geko.
    """

    record_requested = Signal()
    capture_requested = Signal()
    ocr_requested = Signal()
    open_requested = Signal()
    moved = Signal(int, int)

    def __init__(self, machine: AstroMachine, parent: QWidget | None = None):
        # WindowDoesNotAcceptFocus: clicking Geko never takes the keyboard away from Teams.
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Zenith Meet · Geko")
        self.machine = machine
        self._animations: dict[AstroState, Animation] = {}
        self._scale = 3
        self._motion = True
        self._frame = 0
        self._shown_state: AstroState | None = None
        self._last_message: str | None = None
        self._started: float | None = None
        self._press: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._fades: list[QPropertyAnimation] = []

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(2)
        self.bubble = QLabel()
        self.bubble.setObjectName("astroBubble")
        self.bubble.setWordWrap(True)
        self.bubble.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bubble.hide()
        layout.addWidget(self.bubble, 0, 0, 1, 3, Qt.AlignmentFlag.AlignHCenter)
        self.sprite = QLabel()
        self.sprite.setToolTip("Geko · clic: acciones · doble clic: abrir Zenith Meet · arrastrar: mover")
        self.sprite.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.sprite, 1, 1, Qt.AlignmentFlag.AlignCenter)
        self.timer_label = QLabel()
        self.timer_label.setObjectName("mascotTimer")
        self.timer_label.hide()
        layout.addWidget(self.timer_label, 2, 1, Qt.AlignmentFlag.AlignHCenter)

        self.record_button = QPushButton("Grabar")
        self.record_button.setObjectName("astroRecord")
        self.record_button.setToolTip("Graba al instante con el nombre, la organización y el proyecto por defecto")
        self.capture_button = QPushButton("Capturar")
        self.capture_button.setObjectName("astroAction")
        self.capture_button.setToolTip("Marca el momento con un pantallazo de la reunión (como Ctrl+Alt+M)")
        self.ocr_button = QPushButton("OCR")
        self.ocr_button.setObjectName("astroAction")
        self.ocr_button.setToolTip("Lee los asistentes visibles en Teams")
        layout.addWidget(self.record_button, 1, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.capture_button, 1, 2, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.ocr_button, 3, 1, Qt.AlignmentFlag.AlignHCenter)
        self._actions = (self.record_button, self.capture_button, self.ocr_button)
        for button, signal in zip(self._actions, (self.record_requested, self.capture_requested, self.ocr_requested)):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(signal.emit)
            button.clicked.connect(lambda _checked=False: self.set_actions_open(False))
            button.hide()

        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self._next_frame)
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self.refresh)
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(lambda: self._keep_sprite_still(self.bubble.hide))
        # A single click waits out the double-click interval: a double click must not unfold actions.
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(QApplication.doubleClickInterval())
        self._click_timer.timeout.connect(lambda: self.set_actions_open(not self.actions_open()))
        self._fold_timer = QTimer(self)
        self._fold_timer.setSingleShot(True)
        self._fold_timer.setInterval(ACTIONS_SECONDS * 1000)
        self._fold_timer.timeout.connect(lambda: self.set_actions_open(False))
        self.set_recording(False)

    # Actions around Geko ----------------------------------------------------------------------
    def actions_open(self) -> bool:
        return not self.record_button.isHidden()

    def set_actions_open(self, open_: bool) -> None:
        if open_ == self.actions_open():
            return

        def change() -> None:
            for button in self._actions:
                button.setVisible(open_)

        self._keep_sprite_still(change)
        if open_:
            self._fold_timer.start(ACTIONS_SECONDS * 1000)
            if self._motion:
                self._fade_in()
        else:
            self._fold_timer.stop()

    def say(self, message: str) -> None:
        """A notice in the bubble, longer than a reaction so it is not missed; the actions stay folded."""
        self._keep_sprite_still(lambda: self._show_bubble(message))
        self._bubble_timer.start(PROMPT_SECONDS * 1000)

    def ask_to_record(self, message: str) -> None:
        """Say the message and unfold the actions, so Grabar or Detener is one click away; ignoring it means no."""
        self._keep_sprite_still(lambda: self._show_bubble(message))
        self._bubble_timer.start(PROMPT_SECONDS * 1000)
        self.set_actions_open(True)
        self._fold_timer.start(PROMPT_SECONDS * 1000)

    def _fade_in(self) -> None:
        """A short, quiet fade: the buttons unfold instead of popping in."""
        self._fades = []
        for button in self._actions:
            effect = QGraphicsOpacityEffect(button)
            button.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b"opacity", self)
            fade.setDuration(FADE_MS)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.finished.connect(lambda button=button: button.setGraphicsEffect(None))
            fade.start()
            self._fades.append(fade)

    def _keep_sprite_still(self, change) -> None:
        """Apply a layout change and move the window so Geko stays exactly where it was on screen."""
        before = self.sprite.mapToGlobal(QPoint(0, 0))
        change()
        self.layout().activate()
        self.adjustSize()
        after = self.sprite.mapToGlobal(QPoint(0, 0))
        if after != before:
            self.move(self.pos() + before - after)

    # Appearance -------------------------------------------------------------------------------
    def set_animations(self, animations: dict[AstroState, Animation]) -> None:
        self._animations = animations
        self._shown_state = None
        self.refresh()

    def set_scale(self, scale: int) -> None:
        self._scale = scale if scale in SCALES else 3
        self._keep_sprite_still(self._render)

    def set_motion(self, enabled: bool) -> None:
        self._motion = enabled
        self._restart_frames()
        self._render()

    def refresh(self) -> None:
        """Show the machine's current state; called on every event and while a reaction is shown."""
        state = self.machine.state
        if state is not self._shown_state:
            self._shown_state = state
            self._frame = 0
            self._restart_frames()
        self._render()
        message = self.machine.message
        if message and message != self._last_message:
            self._keep_sprite_still(lambda: self._show_bubble(message))
            seconds = BUBBLE_SECONDS * (1.5 if state is AstroState.ERROR else 1)
            self._bubble_timer.start(int(seconds * 1000))
        self._last_message = message

    def _show_bubble(self, message: str) -> None:
        """Size the bubble for its text: a wrapped label in a frameless window does not grow by itself."""
        self.bubble.setText(message)
        self.bubble.ensurePolished()
        chrome = self.bubble.width() - self.bubble.contentsRect().width()  # padding and border
        natural = self.bubble.fontMetrics().horizontalAdvance(message) + chrome + 2
        width = max(BUBBLE_MIN_WIDTH, min(BUBBLE_MAX_WIDTH, natural))
        height = self.bubble.heightForWidth(width)
        self.bubble.setFixedSize(width, height if height > 0 else self.bubble.sizeHint().height())
        self.bubble.show()

    def _restart_frames(self) -> None:
        animation = self._animations.get(self._shown_state) if self._shown_state else None
        if self._motion and animation is not None and len(animation.frames) > 1 and self.isVisible():
            self.frame_timer.start(int(1000 / animation.fps))
        else:
            self.frame_timer.stop()

    def _next_frame(self) -> None:
        self._frame += 1
        self._render()

    def _render(self) -> None:
        animation = self._animations.get(self._shown_state) if self._shown_state else None
        if animation is None or not animation.frames:
            return
        frame = animation.frames[self._frame % len(animation.frames)] if self._motion else animation.frames[0]
        self.sprite.setPixmap(QPixmap.fromImage(scale_pixels(frame, self._scale)))

    def set_recording(self, recording: bool, started_monotonic: float | None = None) -> None:
        self.record_button.setText("Detener" if recording else "Grabar")
        self.record_button.setProperty("recording", recording)
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.capture_button.setEnabled(recording)
        self.ocr_button.setEnabled(recording)
        self._started = started_monotonic if recording else None
        if recording:
            self._tick()
            self._clock.start()
        else:
            self._clock.stop()
        self._keep_sprite_still(lambda: self.timer_label.setVisible(recording))

    def _tick(self) -> None:
        if self._started is not None:
            self.timer_label.setText(format_offset(max(0.0, time.monotonic() - self._started)))

    # Timers only run while Geko is on screen: nothing to draw, nothing to spend.
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._poll.start()
        self._restart_frames()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        self._poll.stop()
        self.frame_timer.stop()

    # Click: actions · double click: Zenith Meet · drag: move (MOVING while dragged) -------------
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._drag_offset = self._press - self.frameGeometry().topLeft()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            position = event.globalPosition().toPoint()
            if not self._dragging and (position - self._press).manhattanLength() >= DRAG_THRESHOLD:
                self._dragging = True
                self._click_timer.stop()
                self.machine.move_started()
            if self._dragging:
                self.move(position - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._press is not None:
            if self._dragging:
                self.machine.move_finished()
                self.moved.emit(self.x(), self.y())
            else:
                self._click_timer.start()
            self._press, self._dragging = None, False
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._click_timer.stop()
        self.open_requested.emit()
        super().mouseDoubleClickEvent(event)


class MascotPreview(QWidget):
    """Geko's (or the chosen character's) idle pixel art, shown large in the Mascota section."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._frames: list = []
        self._fps = 4
        self._frame = 0
        self._motion = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.sprite = QLabel()
        self.sprite.setObjectName("mascotPreview")
        self.sprite.setFixedSize(PREVIEW_PX, PREVIEW_PX)
        self.sprite.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sprite.setAccessibleName("Vista previa de la mascota")
        self.name = QLabel()
        self.name.setObjectName("sectionMeta")
        self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.sprite, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.name, 0, Qt.AlignmentFlag.AlignHCenter)
        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self._next_frame)

    def show_animation(self, name: str, animation: Animation) -> None:
        self._frames = list(animation.frames)
        self._fps = max(1, animation.fps)
        self._frame = 0
        self.name.setText(name)
        self._restart_frames()
        self._render()

    def set_motion(self, enabled: bool) -> None:
        if enabled == self._motion:
            return
        self._motion = enabled
        self._frame = 0
        self._restart_frames()
        self._render()

    def _restart_frames(self) -> None:
        if self._motion and len(self._frames) > 1 and self.isVisible():
            self.frame_timer.start(int(1000 / self._fps))
        else:
            self.frame_timer.stop()

    def _next_frame(self) -> None:
        self._frame += 1
        self._render()

    def _render(self) -> None:
        if not self._frames:
            return
        frame = self._frames[self._frame % len(self._frames)]
        scale = max(1, PREVIEW_PX // max(frame.width(), frame.height()))  # whole numbers keep pixels sharp
        self.sprite.setPixmap(QPixmap.fromImage(scale_pixels(frame, scale)))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._restart_frames()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        self.frame_timer.stop()


class MascotSettingsPage(QWidget):
    """The Mascota section: what Geko records with, how it looks and whether it is shown."""

    changed = Signal(object)  # MascotSettings

    def __init__(self, store: Storage, settings: MascotSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self._store = store
        self._settings = settings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 20, 32, 24)
        layout.setSpacing(14)
        self.header = SectionHeader("Mascota")
        layout.addWidget(self.header)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(14)
        right = QVBoxLayout()
        right.setSpacing(14)
        columns.addLayout(left, 3)
        columns.addLayout(right, 2)
        layout.addLayout(columns)

        recording = QFrame()
        recording.setObjectName("card")
        form = QVBoxLayout(recording)
        form.setContentsMargins(20, 18, 20, 18)
        form.setSpacing(10)
        form.addLayout(title_row("Grabación rápida", "zap", "#F7C948")[0])
        name_hint = QLabel("Nombre de las reuniones que inicia Geko")
        name_hint.setObjectName("fieldHint")
        form.addWidget(name_hint)
        self.title_input = QLineEdit(settings.title)
        self.title_input.setPlaceholderText(DEFAULT_TITLE)
        self.title_input.setAccessibleName("Nombre por defecto de la reunión")
        form.addWidget(self.title_input)
        placement_hint = QLabel("Dónde se guardan (sin organización van al Cofre de reuniones)")
        placement_hint.setObjectName("fieldHint")
        form.addWidget(placement_hint)
        self.placement_picker = PlacementPicker(store)
        self.placement_picker.set_placement(settings.organization_id, settings.project_id)
        form.addWidget(self.placement_picker)
        left.addWidget(recording)

        look = QFrame()
        look.setObjectName("card")
        options = QVBoxLayout(look)
        options.setContentsMargins(20, 18, 20, 18)
        options.setSpacing(10)
        look_row, self.look_title = title_row("Geko", "sparkle")
        options.addLayout(look_row)
        self.show_checkbox = QCheckBox("Mostrar a Geko sobre las demás ventanas")
        self.show_checkbox.setChecked(settings.enabled)
        self.sound_checkbox = QCheckBox("Efectos de sonido (aviso al capturar)")
        self.sound_checkbox.setChecked(settings.sound)
        self.motion_checkbox = QCheckBox("Animaciones y movimiento (desactívalo para una imagen fija)")
        self.motion_checkbox.setChecked(settings.motion)
        self.ask_on_call_checkbox = QCheckBox("Preguntar si quiero grabar cuando empieza una llamada")
        self.ask_on_call_checkbox.setToolTip(
            "Cuando Teams, Zoom, Webex, Slack, Discord o el navegador usan el micrófono unos segundos, "
            "Geko pregunta una vez por llamada"
        )
        self.ask_on_call_checkbox.setChecked(settings.ask_on_call)
        self.ask_on_call_end_checkbox = QCheckBox("Preguntar si termino la grabación cuando se corta la llamada")
        self.ask_on_call_end_checkbox.setToolTip(
            "Si grabas una llamada y la aplicación suelta el micrófono unos segundos, Geko pregunta una vez"
        )
        self.ask_on_call_end_checkbox.setChecked(settings.ask_on_call_end)
        self.recap_on_call_checkbox = QCheckBox("Repasar los pendientes del proyecto cuando empieza una llamada")
        self.recap_on_call_checkbox.setToolTip(
            "Geko reconoce el proyecto por el título de la reunión de Teams (una reunión anterior con el mismo "
            "título, o el nombre del proyecto en el título) y dice sus tareas pendientes y sus últimas decisiones"
        )
        self.recap_on_call_checkbox.setChecked(settings.recap_on_call)
        for checkbox in self._option_checkboxes():
            options.addWidget(checkbox)
        row = QHBoxLayout()
        row.setSpacing(8)
        size_hint = QLabel("Tamaño")
        size_hint.setObjectName("fieldHint")
        self.size_combo = QComboBox()
        for scale in SCALES:
            self.size_combo.addItem(SIZE_LABELS[scale], scale)
        self.size_combo.setCurrentIndex(max(0, self.size_combo.findData(settings.scale)))
        # Only shown when the user added characters of their own: with Geko alone there is nothing to pick.
        self.character_hint = QLabel("Personaje")
        self.character_hint.setObjectName("fieldHint")
        self.character_combo = QComboBox()
        self.character_combo.setAccessibleName("Personaje de la mascota")
        for widget in (size_hint, self.size_combo, self.character_hint, self.character_combo):
            row.addWidget(widget)
        row.addStretch(1)
        options.addLayout(row)
        buttons = QHBoxLayout()
        self.open_folder_button = QPushButton("Abrir carpeta de personajes")
        self.open_folder_button.setObjectName("ghostButton")
        self.open_folder_button.setToolTip(
            "Pon aquí una carpeta por personaje con sus 8 PNG; aparece en «Personaje» junto a Geko "
            "(ver docs/geko-sprites.md)"
        )
        self.reset_position_button = QPushButton("Volver a la posición inicial")
        self.reset_position_button.setObjectName("ghostButton")
        buttons.addWidget(self.open_folder_button)
        buttons.addWidget(self.reset_position_button)
        buttons.addStretch(1)
        options.addLayout(buttons)
        self.sprite_notice = QLabel()
        self.sprite_notice.setObjectName("fieldHint")
        self.sprite_notice.setWordWrap(True)
        options.addWidget(self.sprite_notice)
        left.addWidget(look)
        left.addStretch(1)

        how = QFrame()
        how.setObjectName("card")
        how_layout = QVBoxLayout(how)
        how_layout.setContentsMargins(20, 18, 20, 18)
        how_layout.setSpacing(10)
        how_layout.addLayout(title_row("¿Cómo funciona?", "info")[0])
        self.explanation = QLabel(
            "Geko flota sobre Teams y muestra lo que pasa: grabando, capturando, procesando o si algo falló."
        )
        self.explanation.setObjectName("roomDescription")
        self.explanation.setWordWrap(True)
        how_layout.addWidget(self.explanation)
        self.preview = MascotPreview()
        how_layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        right.addWidget(how)
        tip = QFrame()
        tip.setObjectName("tipCard")
        tip_layout = QHBoxLayout(tip)
        tip_layout.setContentsMargins(18, 14, 18, 14)
        tip_layout.setSpacing(12)
        from .app import COLORS, _render_svg  # late: app imports this module
        self.tip_icon = QLabel()
        self.tip_icon.setPixmap(_render_svg("lightbulb", COLORS["accent"], 28))
        tip_layout.addWidget(self.tip_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tip_text = QLabel("Tip: haz clic en Geko para desplegar sus acciones: Grabar, Detener, Capturar y OCR.")
        self.tip_text.setObjectName("tipText")
        self.tip_text.setWordWrap(True)
        self.tip_text.setToolTip(
            "Grabar o Detener salen a la izquierda (al instante, con los valores de esta sección), Capturar a la "
            "derecha y OCR abajo. Doble clic abre Zenith Meet."
        )
        tip_layout.addWidget(self.tip_text, 1)
        right.addWidget(tip)
        right.addStretch(1)
        self.preview.set_motion(settings.motion)
        self.reload_characters()

        for checkbox in self._option_checkboxes():
            checkbox.toggled.connect(lambda _checked: self._emit())
        self.title_input.editingFinished.connect(self._emit)
        self.placement_picker.organization_combo.currentIndexChanged.connect(lambda _index: self._emit())
        self.placement_picker.project_combo.currentIndexChanged.connect(lambda _index: self._emit())
        self.size_combo.currentIndexChanged.connect(lambda _index: self._emit())
        self.character_combo.currentIndexChanged.connect(lambda _index: self._emit())
        self.reset_position_button.clicked.connect(self._reset_position)
        self.open_folder_button.clicked.connect(self._open_folder)

    def settings(self) -> MascotSettings:
        return self._settings

    def reload_characters(self) -> None:
        """Geko plus the user's own characters; the picker only shows when there is more than Geko."""
        self.character_combo.blockSignals(True)
        self.character_combo.clear()
        for name in list_characters(self._store.root):
            self.character_combo.addItem(name.capitalize(), name)
        self.character_combo.setCurrentIndex(max(0, self.character_combo.findData(self._settings.character)))
        self.character_combo.blockSignals(False)
        several = self.character_combo.count() > 1
        self.character_hint.setVisible(several)
        self.character_combo.setVisible(several)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self.reload_characters()  # a folder added to data/mascots while the app runs appears here

    def set_sprite_problems(self, problems: list[str], custom: bool) -> None:
        if problems:
            self.sprite_notice.setText("Algunos dibujos no se pudieron usar: " + " ".join(problems))
        elif not custom:
            self.sprite_notice.setText(
                "Geko usa un dibujo provisional. Agrega tus PNG en la carpeta de personajes para reemplazarlo."
            )
        else:
            self.sprite_notice.setText("")

    def reload_placements(self) -> None:
        """Organizations or projects changed elsewhere: refresh the choices, keep the selection.

        When the default was deleted the picker falls back (to the Cofre or "Sin proyecto") and that is saved.
        """
        self.placement_picker.reload()
        self._emit()

    def _open_folder(self) -> None:
        folder = Path(self._store.root) / MASCOTS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _reset_position(self) -> None:
        self._settings.position = None
        self.changed.emit(self._settings)

    def _option_checkboxes(self) -> tuple[QCheckBox, ...]:
        return (self.show_checkbox, self.sound_checkbox, self.motion_checkbox, self.ask_on_call_checkbox,
                self.ask_on_call_end_checkbox, self.recap_on_call_checkbox)

    def _emit(self) -> None:
        self._settings.enabled = self.show_checkbox.isChecked()
        self._settings.sound = self.sound_checkbox.isChecked()
        self._settings.motion = self.motion_checkbox.isChecked()
        self._settings.ask_on_call = self.ask_on_call_checkbox.isChecked()
        self._settings.ask_on_call_end = self.ask_on_call_end_checkbox.isChecked()
        self._settings.recap_on_call = self.recap_on_call_checkbox.isChecked()
        self._settings.title = self.title_input.text().strip() or DEFAULT_TITLE
        self._settings.organization_id = self.placement_picker.organization_id()
        self._settings.project_id = self.placement_picker.project_id()
        self._settings.scale = int(self.size_combo.currentData() or 3)
        self._settings.character = str(self.character_combo.currentData() or DEFAULT_CHARACTER)
        self.preview.set_motion(self._settings.motion)
        self.changed.emit(self._settings)
