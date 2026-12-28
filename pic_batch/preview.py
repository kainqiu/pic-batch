"""Large preview with a draggable crop frame."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .core import FULL, Rect

GRAB = 12  # how close, in screen pixels, counts as touching an edge
MIN_SIDE = 16  # smallest crop frame on screen
MARGIN = 20
HINT_SPACE = 44  # kept free under the photo while cropping


class PreviewWidget(QWidget):
    cropChanged = Signal(tuple)
    cropFinished = Signal()
    dragEnded = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(360, 300)
        self._image: QImage | None = None
        self._message = ""
        self._cropping = False
        self._crop: Rect = FULL
        self._drag: str | None = None  # letters from "ltrb", or "move"
        self._press = QPointF()
        self._start: Rect = FULL
        self.ratio: float | None = None  # width / height, None for freeform

    # -- content -------------------------------------------------------------
    def show_message(self, text: str) -> None:
        self._image = None
        self._message = text
        self._drag = None
        self.update()

    def show_image(self, image: QImage, cropping: bool, crop: Rect = FULL) -> None:
        self._image = image
        self._cropping = cropping
        self._crop = crop
        if not cropping:
            self._drag = None
            self.unsetCursor()
        self.update()

    # -- geometry ------------------------------------------------------------
    def image_rect(self) -> QRectF:
        if self._image is None:
            return QRectF()
        area = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        if self._cropping:
            area.setBottom(area.bottom() - HINT_SPACE)
        w, h = self._image.width(), self._image.height()
        scale = min(area.width() / w, area.height() / h)
        shown = QRectF(0, 0, w * scale, h * scale)
        shown.moveCenter(area.center())
        return shown

    def crop_rect(self) -> QRectF:
        shown = self.image_rect()
        left, top, right, bottom = self._crop
        return QRectF(
            QPointF(shown.left() + left * shown.width(), shown.top() + top * shown.height()),
            QPointF(shown.left() + right * shown.width(), shown.top() + bottom * shown.height()),
        )

    def _hit(self, pos: QPointF) -> str | None:
        box = self.crop_rect()
        if not box.adjusted(-GRAB, -GRAB, GRAB, GRAB).contains(pos):
            return None
        # On a small frame both sides can be in reach, so take the nearer one.
        part = ""
        dl, dr = abs(pos.x() - box.left()), abs(pos.x() - box.right())
        dt, db = abs(pos.y() - box.top()), abs(pos.y() - box.bottom())
        if min(dl, dr) <= GRAB:
            part += "l" if dl <= dr else "r"
        if min(dt, db) <= GRAB:
            part += "t" if dt <= db else "b"
        return part or "move"

    # -- mouse and keyboard ----------------------------------------------------
    def mousePressEvent(self, event):
        if self._cropping and self._image is not None and event.button() == Qt.LeftButton:
            self._drag = self._hit(event.position())
            self._press = event.position()
            self._start = self._crop

    def mouseMoveEvent(self, event):
        if not self._cropping or self._image is None:
            return
        if self._drag is None:
            self._update_cursor(self._hit(event.position()))
            return
        shown = self.image_rect()
        dx = (event.position().x() - self._press.x()) / shown.width()
        dy = (event.position().y() - self._press.y()) / shown.height()
        left, top, right, bottom = self._start
        if self._drag == "move":
            dx = min(max(dx, -left), 1 - right)
            dy = min(max(dy, -top), 1 - bottom)
            crop = (left + dx, top + dy, right + dx, bottom + dy)
        else:
            min_w = min(1.0, MIN_SIDE / shown.width())
            min_h = min(1.0, MIN_SIDE / shown.height())
            if "l" in self._drag:
                left = max(0.0, min(left + dx, right - min_w))
            if "r" in self._drag:
                right = min(1.0, max(right + dx, left + min_w))
            if "t" in self._drag:
                top = max(0.0, min(top + dy, bottom - min_h))
            if "b" in self._drag:
                bottom = min(1.0, max(bottom + dy, top + min_h))
            crop = (left, top, right, bottom)
            if self.ratio:
                crop = self._keep_ratio(crop, shown)
        if crop != self._crop:
            self._crop = crop
            self.cropChanged.emit(crop)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._drag:
                self._drag = None
                self.dragEnded.emit()

    def mouseDoubleClickEvent(self, event):
        if self._cropping and self._hit(event.position()):
            self._drag = None
            self.cropFinished.emit()

    def keyPressEvent(self, event):
        if self._cropping and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.cropFinished.emit()
        else:
            super().keyPressEvent(event)

    def _keep_ratio(self, wanted: Rect, shown: QRectF) -> Rect:
        """Largest frame of the fixed ratio for this drag, inside the photo."""
        ratio = self.ratio * shown.height() / shown.width()  # in 0..1 units
        left, top, right, bottom = self._start
        cx, cy = (left + right) / 2, (top + bottom) / 2
        # The side or corner opposite the mouse stays put; an untouched axis
        # grows evenly around its centre.
        room_w = right if "l" in self._drag else 1 - left if "r" in self._drag else 2 * min(cx, 1 - cx)
        room_h = bottom if "t" in self._drag else 1 - top if "b" in self._drag else 2 * min(cy, 1 - cy)
        w, h = wanted[2] - wanted[0], wanted[3] - wanted[1]
        if len(self._drag) == 2:
            w = max(w, h * ratio)
        elif self._drag in "tb":
            w = h * ratio
        smallest = max(MIN_SIDE / shown.width(), MIN_SIDE / shown.height() * ratio)
        w = min(max(w, smallest), room_w, room_h * ratio)
        h = w / ratio
        x = right - w if "l" in self._drag else left if "r" in self._drag else cx - w / 2
        y = bottom - h if "t" in self._drag else top if "b" in self._drag else cy - h / 2
        return max(0.0, x), max(0.0, y), min(1.0, x + w), min(1.0, y + h)

    def fit_ratio(self, base: Rect) -> Rect:
        """Largest frame of the fixed ratio centred inside `base`."""
        shown = self.image_rect()
        if not self.ratio or shown.isEmpty():
            return base
        ratio = self.ratio * shown.height() / shown.width()
        w = min(base[2] - base[0], (base[3] - base[1]) * ratio)
        h = w / ratio
        x, y = (base[0] + base[2] - w) / 2, (base[1] + base[3] - h) / 2
        return x, y, x + w, y + h

    def _update_cursor(self, part: str | None) -> None:
        shapes = {
            "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
            "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
            "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor,
            "rt": Qt.SizeBDiagCursor, "lb": Qt.SizeBDiagCursor,
            "move": Qt.SizeAllCursor,
        }
        self.setCursor(shapes.get(part, Qt.ArrowCursor))

    # -- painting --------------------------------------------------------------
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#26282c"))
        if self._image is None:
            painter.setPen(QColor("#b9bdc5"))
            painter.drawText(self.rect(), Qt.AlignCenter, self._message)
            return
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        shown = self.image_rect()
        painter.drawImage(shown, self._image)
        if not self._cropping:
            return

        box = self.crop_rect()
        shade = QColor(0, 0, 0, 150)
        painter.fillRect(QRectF(shown.topLeft(), QPointF(shown.right(), box.top())), shade)
        painter.fillRect(QRectF(QPointF(shown.left(), box.bottom()), shown.bottomRight()), shade)
        painter.fillRect(QRectF(QPointF(shown.left(), box.top()), box.bottomLeft()), shade)
        painter.fillRect(QRectF(box.topRight(), QPointF(shown.right(), box.bottom())), shade)

        # Black under white dashes stays visible on light and dark photos.
        painter.setPen(QPen(QColor(0, 0, 0, 200), 1.5))
        painter.drawRect(box)
        dashes = QPen(QColor("white"), 1.5, Qt.CustomDashLine)
        dashes.setDashPattern([4, 4])
        painter.setPen(dashes)
        painter.drawRect(box)

        painter.setPen(QPen(QColor("#1f2023"), 1))
        painter.setBrush(QColor("white"))
        cx, cy = box.center().x(), box.center().y()
        for x in (box.left(), cx, box.right()):
            for y in (box.top(), cy, box.bottom()):
                if (x, y) != (cx, cy):
                    painter.drawRect(QRectF(x - 4, y - 4, 8, 8))

        hint = "Enter 完成　Esc 取消"
        painter.setRenderHint(QPainter.Antialiasing)
        width = painter.fontMetrics().horizontalAdvance(hint) + 28
        pill = QRectF((self.width() - width) / 2, self.height() - 46, width, 34)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 170))
        painter.drawRoundedRect(pill, 6, 6)
        painter.setPen(QColor("white"))
        painter.drawText(pill, Qt.AlignCenter, hint)
