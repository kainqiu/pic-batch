"""Small widgets and the style sheet."""
from __future__ import annotations

from PySide6.QtCore import QDir, QPointF, QRect, QRectF, QSize, Qt, QTemporaryDir, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QSlider, QStyle, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget,
)

BLUE = "#2f7fd6"
THUMB = 132
TILE = QSize(156, 188)
PixmapRole = Qt.UserRole + 1


def _drawing(draw) -> QPixmap:
    pixmap = QPixmap(60, 60)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(3, 3)
    draw(painter)
    painter.end()
    return pixmap


def _line(points, color: str, width: float = 2) -> QPixmap:
    def draw(painter: QPainter):
        painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))
    return _drawing(draw)


def lock_icon(locked: bool) -> QIcon:
    def draw(painter: QPainter):
        color = QColor("white" if locked else "#555")
        painter.setPen(QPen(color, 1.8))
        painter.drawArc(QRectF(6 if locked else 10, 3, 8, 10), 0, 180 * 16)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(4.5, 9, 11, 8), 1.5, 1.5)
    return QIcon(_drawing(draw))


def make_style(folder: QTemporaryDir) -> str:
    """Style sheets take images only from files, so draw them into `folder`."""
    arrow = QDir.fromNativeSeparators(folder.filePath("arrow.png"))
    check = QDir.fromNativeSeparators(folder.filePath("check.png"))
    _line([(5, 8), (10, 13), (15, 8)], "#555").save(arrow)
    _line([(4, 10.5), (8.5, 15), (16, 6)], "white", 2.6).save(check)
    return f"""
    * {{ font-size: 16px; color: #24262b; }}
    QMainWindow, #page, #page QScrollArea, #settings {{ background: #f3f4f6; }}
    #section {{ background: white; border: 1px solid #d9dce1; border-radius: 8px; }}
    QLabel {{ background: transparent; }}
    #note {{ color: #7a7f88; font-size: 14px; }}
    #title {{ font-size: 17px; font-weight: bold; }}
    QToolButton#title {{ border: none; background: transparent; padding: 0; margin-left: -5px; }}
    QToolButton#title:disabled {{ color: #a6aab1; }}
    QListWidget {{ background: white; border: none; outline: none; }}
    QPushButton {{ background: white; border: 1px solid #c3c7ce; border-radius: 6px; padding: 7px 12px; }}
    QPushButton:hover {{ border-color: {BLUE}; }}
    QPushButton:pressed {{ background: #e6f0fb; }}
    QPushButton:focus {{ border-color: {BLUE}; }}
    QPushButton:disabled {{ color: #a6aab1; background: #f7f8f9; border-color: #dcdfe4; }}
    QPushButton#crop:checked {{ background: #dcebfb; border-color: {BLUE}; color: #1b5fa8; }}
    QPushButton#lock {{ padding: 0; }}
    QPushButton#lock:checked {{ background: {BLUE}; border-color: {BLUE}; }}
    QPushButton#primary {{ background: {BLUE}; color: white; font-size: 18px; font-weight: bold;
                           border: none; padding: 12px; }}
    QPushButton#primary:hover {{ background: #286fbd; }}
    QPushButton#primary:disabled {{ background: #b9cfe8; }}
    QLineEdit, QComboBox {{ background: white; border: 1px solid #c3c7ce; border-radius: 6px;
                            padding: 6px 6px 6px 12px; }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {BLUE}; }}
    QLineEdit:disabled, QComboBox:disabled {{ background: #f0f1f3; color: #a6aab1; }}
    QLineEdit[invalid="true"] {{ border-color: #d23b3b; }}
    QComboBox::drop-down {{ border: none; width: 28px; }}
    QComboBox::down-arrow {{ image: url("{arrow}"); width: 16px; height: 16px; }}
    QComboBox QAbstractItemView {{ background: white; selection-background-color: #d6e7fa;
                                   selection-color: #24262b; }}
    QRadioButton, QCheckBox {{ spacing: 8px; background: transparent; }}
    QRadioButton:disabled, QCheckBox:disabled {{ color: #a6aab1; }}
    QRadioButton::indicator:unchecked {{ width: 16px; height: 16px; border: 1px solid #aeb3bb;
                                         border-radius: 9px; background: white; }}
    QRadioButton::indicator:checked {{ width: 8px; height: 8px; border: 5px solid {BLUE};
                                       border-radius: 9px; background: white; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #aeb3bb; border-radius: 4px;
                            background: white; }}
    QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; image: url("{check}"); }}
    QSlider {{ background: transparent; min-height: 22px; }}
    QSlider::groove:horizontal {{ height: 4px; background: #d5d8dd; border-radius: 2px; }}
    QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
                                  background: {BLUE}; }}
    QSlider::handle:horizontal:disabled {{ background: #b9bdc5; }}
    QScrollBar:vertical {{ width: 10px; background: transparent; margin: 0; }}
    QScrollBar::handle:vertical {{ background: #c3c7ce; border-radius: 4px; min-height: 32px; margin: 1px; }}
    QScrollBar::handle:vertical:hover {{ background: #a3a8b1; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QProgressBar {{ border: 1px solid #c3c7ce; border-radius: 6px; background: white; text-align: center; }}
    QProgressBar::chunk {{ background: #a9cdf3; border-radius: 5px; }}
    """


class Slider(QSlider):
    """Ignores the wheel, so scrolling the panel never changes a value."""

    def __init__(self, low: int, high: int, value: int):
        super().__init__(Qt.Horizontal)
        self.setRange(low, high)
        self.setValue(value)

    def wheelEvent(self, event):
        event.ignore()


class Combo(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class Section(QFrame):
    """Titled box. A foldable one starts folded."""

    toggled = Signal(bool)

    def __init__(self, title: str, foldable: bool = False):
        super().__init__()
        self.setObjectName("section")
        self._foldable = foldable
        self._wanted_open = not foldable
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 12)
        box.setSpacing(9)
        row = QHBoxLayout()
        self.title = QToolButton() if foldable else QLabel()
        self.title.setObjectName("title")
        self.title.setText(title)
        if foldable:
            self.title.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.title.setIconSize(QSize(20, 20))
            self.title.setCursor(Qt.PointingHandCursor)
            self.title.clicked.connect(self.toggle)
        self.hint = QLabel()
        self.hint.setObjectName("note")
        row.addWidget(self.title)
        row.addStretch()
        row.addWidget(self.hint)
        box.addLayout(row)
        self.body = QWidget()
        self.body.setObjectName("body")
        box.addWidget(self.body)
        self._show()

    def toggle(self) -> None:
        self._wanted_open = not self._wanted_open
        self._show()

    def set_available(self, available: bool, hint: str = "") -> None:
        """Fold and lock while unavailable; reopen as the user left it."""
        self.hint.setText("" if available else hint)
        if self.title.isEnabled() != available:
            self.title.setEnabled(available)
            self._show()

    def is_open(self) -> bool:
        return self._wanted_open and self.title.isEnabled()

    def _show(self) -> None:
        self.body.setVisible(self.is_open())
        if self._foldable:
            points = [(5, 8), (10, 13), (15, 8)] if self.is_open() else [(8, 5), (13, 10), (8, 15)]
            self.title.setIcon(QIcon(_line(points, "#555" if self.title.isEnabled() else "#b3b7be")))
        self.toggled.emit(self.is_open())


class PhotoDelegate(QStyledItemDelegate):
    def sizeHint(self, _option, _index):
        return TILE

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        cell = QRectF(option.rect).adjusted(4, 4, -4, -4)
        if option.state & QStyle.State_Selected:
            painter.setPen(QPen(QColor(BLUE), 3))
            painter.setBrush(QColor("#d6e7fa"))
            painter.drawRoundedRect(cell, 6, 6)
        area = QRectF(cell.center().x() - THUMB / 2, cell.top() + 8, THUMB, THUMB)
        pixmap = index.data(PixmapRole)
        if pixmap is None:
            painter.fillRect(area, QColor("#e4e6ea"))
        else:
            size = QSize(pixmap.width(), pixmap.height()).scaled(THUMB, THUMB, Qt.KeepAspectRatio)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(area.center())
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        font = option.font
        font.setPixelSize(15)
        painter.setFont(font)
        painter.setPen(QColor("#24262b"))
        text = QRect(int(cell.left()) + 5, int(area.bottom()) + 6, int(cell.width()) - 10, 24)
        name = painter.fontMetrics().elidedText(index.data(Qt.DisplayRole), Qt.ElideMiddle, text.width())
        painter.drawText(text, Qt.AlignCenter, name)
        painter.restore()


class BottomBar(QWidget):
    """Tools on the left and info on the right, or below when space is short."""

    def __init__(self, tools: QWidget, info: QLabel):
        super().__init__()
        self._tools, self._info = tools, info
        tools.setParent(self)
        info.setParent(self)
        self._arrange()

    def _fits(self) -> bool:
        return self.width() >= self._tools.sizeHint().width() + self._info.sizeHint().width() + 16

    def _arrange(self) -> None:
        tools, info = self._tools.sizeHint(), self._info.sizeHint()
        beside = self._fits()
        self.setMinimumWidth(tools.width())
        self.setFixedHeight(tools.height() if beside else tools.height() + info.height() + 6)
        self._tools.setGeometry(0, 0, tools.width(), tools.height())
        if beside:
            self._info.setGeometry(self.width() - info.width(), 0, info.width(), tools.height())
        else:
            self._info.setGeometry(0, tools.height() + 6, self.width(), info.height())

    def resizeEvent(self, _event):
        self._arrange()

    def set_info(self, text: str) -> None:
        self._info.setText(text)
        self._arrange()
