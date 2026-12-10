"""The look around every section: the drawn blue background, the page headers and the empty states.

Everything here is painted in code (gradients, light waves, line icons in glass tiles), so it stays crisp
at any size. The only pictures are Geko's: a missing or broken file is simply not drawn.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

ROOM_DIR = Path(__file__).resolve().parent / "assets" / "room"
GEKO_DIR = Path(__file__).resolve().parent / "assets" / "geko"

ROOM_COLORS = {
    "navy": "#010A44",
    "navy_top": "#041457",
    "navy_deep": "#00062E",
    "accent": "#249FF1",
    "violet": "#6D3BFF",
}

# Section name (as in the side menu) -> (line icon, description, Geko's pose or None)
SECTIONS = {
    "Grabar": ("video", "Captura, transcribe y convierte tus reuniones en conocimiento.", "geko_laptop_waving.png"),
    "Biblioteca": ("book", "Explora reuniones, revisa sus momentos y conversa con la IA desde un mismo lugar.",
                   "geko_laptop_coffee.png"),
    "Tareas": ("list", "Las tareas que dejaron tus reuniones, en un solo lugar para marcarlas como hechas.", None),
    "Organización": ("network", "Organiza tus reuniones por organización y proyecto, y mantén todo en orden.", None),
    "Equipo": ("users", "Comparte tareas con tus compañeros que también usan Zenith Meet, en una carpeta sincronizada.",
               None),
    "Respaldos": ("archive", "Copia tus reuniones cada día a otra carpeta y recupéralas en un PC nuevo.", None),
    "Mascota": ("smile", "Configura cómo te acompaña Geko durante tus reuniones.", None),
}
HEADER_HEIGHT = 128  # room for Geko
PLAIN_HEADER_HEIGHT = 92  # icon tile, title and description only
ICON_TILE = 56
SIDEBAR_GEKO = "geko_laptop_coffee.png"
SIDEBAR_GEKO_WIDTH = 200


@lru_cache(maxsize=None)
def room_pixmap(name: str) -> QPixmap:
    """A picture from assets/room, or a null pixmap when it is missing or unreadable (the caller draws nothing)."""
    path = ROOM_DIR / name
    return QPixmap(str(path)) if path.is_file() else QPixmap()


@lru_cache(maxsize=None)
def geko_pixmap(name: str) -> QPixmap:
    """One of Geko's poses, or a null pixmap when it is missing or unreadable (the caller draws nothing)."""
    path = GEKO_DIR / name
    return QPixmap(str(path)) if path.is_file() else QPixmap()


def _fit(pixmap: QPixmap, *, height: int | None = None, width: int | None = None) -> QPixmap:
    if pixmap.isNull():
        return pixmap
    if height is not None and pixmap.height() > height:
        pixmap = pixmap.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)
    if width is not None and pixmap.width() > width:
        pixmap = pixmap.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    return pixmap


def _alpha(color: str, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(alpha)
    return result


def title_row(text: str, icon: str, color: str | None = None, size: int = 22) -> tuple[QHBoxLayout, QLabel]:
    """A card title with its outline icon on the left, as in the mockups."""
    from .app import NAV_ICON_COLOR, _render_svg  # late: app imports this module
    row = QHBoxLayout()
    row.setSpacing(10)
    picture = QLabel()
    picture.setPixmap(_render_svg(icon, color or NAV_ICON_COLOR, size))
    row.addWidget(picture)
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    row.addWidget(label, 1)
    return row, label


def line_art(icon: str, width: int, height: int | None = None) -> QPixmap:
    """A large accent line icon inside a soft glass circle with a faint glow: the empty states' illustration."""
    from .app import _render_svg  # late: app imports this module
    height = height or width
    ratio = 2
    canvas = QPixmap(width * ratio, height * ratio)
    canvas.setDevicePixelRatio(ratio)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    center = QPointF(width / 2, height / 2)
    radius = min(width, height) / 2 - 2
    glow = QRadialGradient(center, radius)
    glow.setColorAt(0.0, _alpha(ROOM_COLORS["violet"], 70))
    glow.setColorAt(0.6, _alpha(ROOM_COLORS["accent"], 28))
    glow.setColorAt(1.0, _alpha(ROOM_COLORS["accent"], 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(center, radius, radius)
    disc = radius * 0.74
    glass = QLinearGradient(center.x(), center.y() - disc, center.x(), center.y() + disc)
    glass.setColorAt(0.0, QColor(36, 80, 170, 120))
    glass.setColorAt(1.0, QColor(10, 26, 92, 150))
    painter.setBrush(glass)
    painter.setPen(QPen(QColor(124, 196, 247, 110), 1.2))
    painter.drawEllipse(center, disc, disc)
    size = max(12, round(disc * 0.95))
    picture = _render_svg(icon, ROOM_COLORS["accent"], size)
    painter.drawPixmap(QRectF(center.x() - size / 2, center.y() - size / 2, size, size), picture,
                       QRectF(picture.rect()))
    painter.end()
    return canvas


def _paint_waves(painter: QPainter, width: float, height: float) -> None:
    """Three translucent light waves rising from the bottom-left corner of a width x height box."""
    bands = (
        (0.10, 0.62, ROOM_COLORS["violet"], 46),
        (0.30, 0.78, ROOM_COLORS["accent"], 40),
        (0.52, 0.92, ROOM_COLORS["accent"], 34),
    )
    for start, end, color, alpha in bands:
        edge = QPainterPath(QPointF(0, height * start))
        edge.cubicTo(width * 0.30, height * (start - 0.12), width * 0.62, height * end,
                     width, height * min(1.0, end + 0.08))
        band = QPainterPath(edge)
        band.lineTo(width, height)
        band.lineTo(0, height)
        band.closeSubpath()
        fill = QLinearGradient(0, height * start, width * 0.4, height)
        fill.setColorAt(0.0, _alpha(color, alpha))
        fill.setColorAt(1.0, _alpha(color, 0))
        painter.fillPath(band, fill)
        painter.strokePath(edge, QPen(_alpha("#7CC4F7", alpha + 30), 1.4))


class SectionHeader(QWidget):
    """Line icon in a glass tile, title and description on the left; Geko on the right in Grabar and Biblioteca."""

    def __init__(self, name: str, parent: QWidget | None = None):
        super().__init__(parent)
        from .app import _render_svg  # late: app imports this module
        icon, description, pose = SECTIONS[name]
        self.art = geko_pixmap(pose) if pose else QPixmap()
        # Never grows with the free space of a short section.
        self.setFixedHeight(HEADER_HEIGHT if pose else PLAIN_HEADER_HEIGHT)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(18)
        self.icon = QLabel()
        self.icon.setObjectName("headerIconTile")
        self.icon.setPixmap(_render_svg(icon, ROOM_COLORS["accent"], 28))
        self.icon.setFixedSize(ICON_TILE, ICON_TILE)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(6)
        self.title = QLabel(name)
        self.title.setObjectName("pageTitle")
        self.description = QLabel(description)
        self.description.setObjectName("roomDescription")
        self.description.setWordWrap(True)
        for label in (self.title, self.description):
            texts.addWidget(label)
        texts.addStretch(1)
        layout.addLayout(texts, 1)
        self.trailing = QVBoxLayout()  # room for a section's own status (e.g. the recording state)
        layout.addLayout(self.trailing)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.art.isNull():
            return
        height = self.height()
        width = round(self.art.width() * height / self.art.height())
        texts_right = max(label.geometry().x() + label.sizeHint().width()
                          for label in (self.title, self.description))
        right = self.width()
        trailing = self.trailing.geometry()
        if self.trailing.count() and trailing.width() > 0:
            right = trailing.left() - 8  # never under the section's own status
        width = min(width, right - texts_right - 16)  # Geko starts where the texts end
        if width < 120:
            return
        art_height = round(self.art.height() * width / self.art.width())
        art = self.art.scaled(round(width * self.devicePixelRatioF()), round(art_height * self.devicePixelRatioF()),
                              Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        art.setDevicePixelRatio(self.devicePixelRatioF())
        left, top = right - width, height - art_height
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(left + width / 2, top + art_height * 0.6)
        glow = QRadialGradient(center, width * 0.55)
        glow.setColorAt(0.0, _alpha(ROOM_COLORS["accent"], 60))
        glow.setColorAt(0.5, _alpha(ROOM_COLORS["violet"], 26))
        glow.setColorAt(1.0, _alpha(ROOM_COLORS["violet"], 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, width * 0.55, art_height * 0.55)
        painter.drawPixmap(round(left), round(top), art)
        painter.end()


class RoomStack(QStackedWidget):
    """The sections' stack over a deep blue gradient with blue and violet light waves in its bottom corners."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("roomStack")

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        base = QLinearGradient(rect.topLeft(), rect.bottomRight())
        base.setColorAt(0.0, QColor(ROOM_COLORS["navy_top"]))
        base.setColorAt(0.55, QColor(ROOM_COLORS["navy"]))
        base.setColorAt(1.0, QColor(ROOM_COLORS["navy_deep"]))
        painter.fillRect(rect, base)
        glow = QRadialGradient(QPointF(rect.right() - rect.width() * 0.15, rect.top()), max(rect.width(), 1) * 0.55)
        glow.setColorAt(0.0, _alpha(ROOM_COLORS["accent"], 38))
        glow.setColorAt(1.0, _alpha(ROOM_COLORS["accent"], 0))
        painter.fillRect(rect, glow)
        width = min(rect.width() * 0.5, 720.0)
        height = min(rect.height() * 0.42, 340.0)
        painter.save()
        painter.translate(0, rect.bottom() - height)
        _paint_waves(painter, width, height)
        painter.restore()
        painter.save()
        painter.translate(rect.right(), rect.bottom() - height * 0.9)
        painter.scale(-1, 1)  # a smaller mirror image in the bottom-right corner
        _paint_waves(painter, width * 0.85, height * 0.9)
        painter.restore()
        painter.end()


class SideRail(QFrame):
    """The side menu over a navy gradient, with Geko at its foot when there is room above the footer."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sideRail")
        self.geko = geko_pixmap(SIDEBAR_GEKO)
        self.menu: QWidget | None = None  # Geko never covers the menu's items...
        self.footer: QWidget | None = None  # ...nor the footer

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        background = QLinearGradient(0, 0, 0, self.height())
        background.setColorAt(0.0, QColor("#04114F"))
        background.setColorAt(1.0, QColor("#010733"))
        painter.fillRect(self.rect(), background)
        glow = QRadialGradient(QPointF(self.width() / 2, self.height()), self.width() * 1.1)
        glow.setColorAt(0.0, _alpha(ROOM_COLORS["violet"], 50))
        glow.setColorAt(1.0, _alpha(ROOM_COLORS["violet"], 0))
        painter.fillRect(self.rect(), glow)
        painter.end()
        super().paintEvent(event)  # the border from the stylesheet
        if self.geko.isNull():
            return
        bottom = self.footer.geometry().top() - 6 if self.footer is not None else self.height()
        top_limit = 0
        if self.menu is not None:
            top_limit = self.menu.geometry().top() + self._menu_items_height() + 12
        art = _fit(self.geko, width=min(SIDEBAR_GEKO_WIDTH, self.width() - 24), height=bottom - top_limit)
        if art.width() < 110:
            return  # too small to read: leave the foot of the menu empty
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap((self.width() - art.width()) // 2, bottom - art.height(), art)
        painter.end()

    def _menu_items_height(self) -> int:
        count = getattr(self.menu, "count", lambda: 0)()
        if not count:
            return 0
        last = self.menu.visualItemRect(self.menu.item(count - 1))
        return last.bottom() + 1


class EmptyState(QWidget):
    """An illustrated empty state (a line icon in a glass circle); text()/setText() behave like a label."""

    def __init__(self, icon: str, text: str = "", hint: str = "", *, art_height: int = 96,
                 parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addStretch(1)
        self.art = QLabel()
        self.art.setPixmap(line_art(icon, art_height))
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = QLabel(text)
        self.label.setObjectName("emptyState")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        self.hint = QLabel(hint)
        self.hint.setObjectName("emptyHint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        self.hint.setVisible(bool(hint))
        for widget in (self.art, self.label, self.hint):
            layout.addWidget(widget)
        layout.addStretch(1)

    def text(self) -> str:
        return self.label.text()

    def setText(self, text: str) -> None:  # noqa: N802 - mirrors QLabel
        self.label.setText(text)
