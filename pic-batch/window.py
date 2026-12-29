"""Main window."""
from __future__ import annotations

import io
import sys
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageCms
from PySide6.QtCore import (
    QLocale, QObject, QSettings, QSize, QStandardPaths, Qt, QTemporaryDir, QTimer, QUrl, Signal,
)
from PySide6.QtGui import QDesktopServices, QDoubleValidator, QImage, QIntValidator, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QRadioButton, QScrollArea, QVBoxLayout, QWidget,
)

import core
from about import AUTHOR, __version__
from preview import PreviewWidget
from widgets import (
    THUMB, TILE, BottomBar, Combo, PhotoDelegate, PixmapRole, Section, Slider, lock_icon, make_style,
)

PREVIEW = 1800
PREVIEW_CACHE = 6
UNITS = [("像素", "px"), ("厘米", "cm"), ("毫米", "mm"), ("英寸", "in")]
PER_INCH = {"cm": 2.54, "mm": 25.4, "in": 1.0}


@dataclass
class Photo:
    path: Path
    edit: core.Edit = core.Edit()
    size: tuple[int, int] | None = None
    file_ppi: float | None = None
    file_bytes: int | None = None
    thumb: Image.Image | None = None
    error: str | None = None

    @property
    def ppi(self) -> float:
        return self.edit.ppi or self.file_ppi or core.DEFAULT_PPI


class Bridge(QObject):
    """Carries results from worker threads to the UI thread."""

    thumbReady = Signal(object, object, object, object, str)
    previewReady = Signal(object, object, str)
    exported = Signal(object, object, str)
    exportFinished = Signal()


def shrink(image: Image.Image, limit: int) -> Image.Image:
    """Small copy that keeps the photo's own colours and colour profile."""
    image, icc = core._normalise_mode(image)
    if image.mode == "L":
        image, icc = image.convert("RGB"), None
    small = image.copy()
    small.thumbnail((limit, limit), Image.Resampling.LANCZOS, reducing_gap=2.0)
    small.info = {"icc_profile": icc} if icc else {}
    return small


@lru_cache(maxsize=16)
def _to_srgb(icc: bytes, mode: str):
    try:
        return ImageCms.buildTransform(
            ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), mode, mode)
    except ImageCms.PyCMSError:
        return None


def for_screen(small: Image.Image, edit: core.Edit) -> QImage:
    """Apply an edit the way export does, then convert to sRGB for display.

    iPhone photos are Display P3 and look dull without that last step.
    """
    icc = small.info.get("icc_profile")
    image = small
    x, y = edit.scale
    if x != y:  # show the stretch of an unlocked resize
        most = max(x, y)
        image = image.resize((max(1, round(image.width * x / most)), max(1, round(image.height * y / most))))
    image = edit.color.apply(core.apply_edit(image, edit))
    transform = _to_srgb(icc, image.mode) if icc else None
    if transform:
        image = ImageCms.applyTransform(image, transform)
    image = image.convert("RGBA")
    # copy() so that the QImage owns its pixels
    return QImage(image.tobytes(), image.width, image.height, image.width * 4, QImage.Format_RGBA8888).copy()


def number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def disk_size(count: int | None, step: int = 1024 if sys.platform == "win32" else 1000) -> str:
    """File size as the system's own file manager shows it.

    Finder counts 1000 bytes to a KB, Windows Explorer 1024.
    """
    if count is None:
        return ""
    if count < step * step:
        return f"{max(1, round(count / step))} KB"
    return f"{count / step / step:.1f} MB"


def to_float(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("pic-batch")
        self.resize(1460, 900)
        self.style_files = QTemporaryDir()
        self.setStyleSheet(make_style(self.style_files))
        self.setAcceptDrops(True)
        self.settings = settings or QSettings("pic-batch", "pic-batch")

        self.photos: dict[Path, Photo] = {}
        self.items: dict[Path, QListWidgetItem] = {}
        self.previews: OrderedDict[Path, Image.Image] = OrderedDict()
        self.wanted: Path | None = None
        self.shown: Photo | None = None
        self.crop_before: core.Rect = core.FULL
        self.ratio_base: core.Rect = core.FULL
        self.batch_pixels = 1920
        self.filling = False
        self.render_timer = QTimer(self, singleShot=True, interval=15)
        self.render_timer.timeout.connect(self._render_draft)
        self.settle_timer = QTimer(self, singleShot=True, interval=200)
        self.settle_timer.timeout.connect(self._render_edit)
        self.draft: tuple[Image.Image, Image.Image] | None = None  # preview and its half-size copy
        self.cancel = threading.Event()
        self.exporting = False
        self.export_total = 0
        self.export_done = 0
        self.failures: list[tuple[Path, str]] = []

        self.bridge = Bridge()
        self.bridge.thumbReady.connect(self._thumb_ready)
        self.bridge.previewReady.connect(self._preview_ready)
        self.bridge.exported.connect(self._exported)
        self.bridge.exportFinished.connect(self._export_finished)
        self.thumb_pool = ThreadPoolExecutor(2)
        self.preview_pool = ThreadPoolExecutor(1)
        self.export_pool = ThreadPoolExecutor(1)

        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(12, 12, 12, 8)
        outer.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._build_list())
        row.addWidget(self._build_center(), 1)
        row.addWidget(self._build_settings())
        outer.addLayout(row, 1)
        outer.addWidget(self._note(f"pic-batch {__version__} · {AUTHOR}"))
        self.setCentralWidget(page)
        self._load_settings()
        self._refresh()

    # -- layout ----------------------------------------------------------------
    def _build_list(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(TILE.width() * 2 + 12)
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.add_button = QPushButton("添加图片…")
        self.add_folder_button = QPushButton("添加文件夹…")
        self.add_button.clicked.connect(self._pick_files)
        self.add_folder_button.clicked.connect(self._pick_folder)
        row.addWidget(self.add_button)
        row.addWidget(self.add_folder_button)
        box.addLayout(row)
        box.addWidget(self._note("支持 HEIC、JPG、PNG、WebP、TIFF、BMP 等"))

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setItemDelegate(PhotoDelegate(self.list))
        self.list.setGridSize(TILE)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.setAcceptDrops(False)  # let drops reach the window
        self.list.currentItemChanged.connect(self._selection_changed)
        self.list.itemSelectionChanged.connect(self._selection_changed)
        box.addWidget(self.list)

        row = QHBoxLayout()
        self.select_all_button = QPushButton("全选")
        self.remove_button = QPushButton("移除选中")
        self.clear_button = QPushButton("清空")
        self.select_all_button.clicked.connect(self.list.selectAll)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(lambda: self._remove(list(self.photos)))
        for button in (self.select_all_button, self.remove_button, self.clear_button):
            row.addWidget(button)
        box.addLayout(row)
        for key in (QKeySequence.Delete, QKeySequence(Qt.Key_Backspace)):
            shortcut = QShortcut(key, self.list, context=Qt.WidgetShortcut)
            shortcut.activated.connect(self._remove_selected)
        return panel

    def _build_center(self) -> QWidget:
        panel = QWidget()
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        self.preview = PreviewWidget()
        self.preview.cropChanged.connect(self._crop_changed)
        self.preview.cropFinished.connect(lambda: self.crop_button.setChecked(False))
        self.preview.dragEnded.connect(self._crop_drag_ended)
        box.addWidget(self.preview, 1)

        tools = QWidget()
        row = QHBoxLayout(tools)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.crop_button = QPushButton("裁切这张")
        self.crop_button.setObjectName("crop")
        self.crop_button.setCheckable(True)
        self.crop_button.toggled.connect(self._crop_toggled)
        self.ratio_w, self.ratio_h = QLineEdit(), QLineEdit()
        for edit in (self.ratio_w, self.ratio_h):
            edit.setFixedWidth(58)
            edit.setValidator(self._decimal(edit))
            edit.textChanged.connect(self._ratio_changed)
            edit.returnPressed.connect(self.preview.setFocus)
        self.ratio_clear_button = QPushButton("清空比例")
        self.ratio_clear_button.clicked.connect(self._ratio_clear)
        self.crop_reset_button = QPushButton("取消裁切")
        self.crop_reset_button.clicked.connect(self._crop_reset)
        row.addWidget(self.crop_button)
        row.addWidget(QLabel(" 比例"))
        row.addWidget(self.ratio_w)
        row.addWidget(QLabel("×"))
        row.addWidget(self.ratio_h)
        row.addWidget(self.ratio_clear_button)
        row.addSpacing(10)
        row.addWidget(self.crop_reset_button)
        self.info = QLabel()
        self.bar = BottomBar(tools, self.info)
        box.addWidget(self.bar)

        self.escape = QShortcut(QKeySequence(Qt.Key_Escape), self)
        self.escape.activated.connect(self._crop_escape)
        self.escape.setEnabled(False)
        return panel

    def _build_settings(self) -> QWidget:
        content = QWidget()
        content.setObjectName("settings")
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 0, 6, 0)
        box.setSpacing(10)
        self.size_section = self._build_image_size()
        self.color_section = self._build_color()
        for section in (self._build_scope(), self._build_rotate(), self._build_batch_size(),
                        self.size_section, self.color_section, self._build_export()):
            box.addWidget(section)
        box.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.progress = QProgressBar()
        self.progress.setFormat("%v / %m")
        self.progress.hide()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.open_button = QPushButton("打开导出文件夹")
        self.open_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.directory.text())))
        self.open_button.hide()
        self.export_selected_button = QPushButton()
        self.export_selected_button.clicked.connect(lambda: self._start_export(self._selected()))
        self.export_button = QPushButton()
        self.export_button.setObjectName("primary")
        self.export_button.clicked.connect(self._export_clicked)

        panel = QWidget()
        panel.setFixedWidth(410)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll, 1)
        for widget in (self.progress, self.status, self.open_button,
                       self.export_selected_button, self.export_button):
            outer.addWidget(widget)
        return panel

    @staticmethod
    def _note(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("note")
        return label

    @staticmethod
    def _decimal(parent) -> QDoubleValidator:
        validator = QDoubleValidator(0, 1_000_000, 3, parent)
        validator.setNotation(QDoubleValidator.StandardNotation)
        locale = QLocale(QLocale.C)
        locale.setNumberOptions(QLocale.RejectGroupSeparator)
        validator.setLocale(locale)
        return validator

    @staticmethod
    def _grid(section: Section) -> QGridLayout:
        grid = QGridLayout(section.body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        return grid

    def _build_scope(self) -> Section:
        section = Section("选择")
        grid = self._grid(section)
        self.scope_all, self.scope_selected = QRadioButton(), QRadioButton()
        self.scope_selected.setChecked(True)
        group = QButtonGroup(self)
        for column, button in enumerate((self.scope_all, self.scope_selected)):
            group.addButton(button)
            grid.addWidget(button, 0, column)
        group.buttonToggled.connect(lambda *_: self._refresh())
        return section

    def _build_rotate(self) -> Section:
        section = Section("旋转 / 翻转")
        grid = self._grid(section)
        self.edit_buttons = {}
        for index, (text, change) in enumerate([
            ("顺时针 90°", lambda e: e.rotated(1)),
            ("左右翻转", core.Edit.flipped_horizontal),
            ("逆时针 90°", lambda e: e.rotated(3)),
            ("上下翻转", core.Edit.flipped_vertical),
            ("180°", lambda e: e.rotated(2)),
            ("还原旋转和翻转", core.Edit.without_rotation),
        ]):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, c=change: self._apply_to_scope(c))
            grid.addWidget(button, index // 2, index % 2)
            self.edit_buttons[text] = button
        return section

    def _build_batch_size(self) -> Section:
        section = Section("尺寸（导出时统一调整）")
        grid = self._grid(section)
        self.resize_mode = Combo()
        for text, mode in [("保持原尺寸", "none"), ("设定宽度", "width"), ("设定高度", "height"),
                           ("设定长边", "long"), ("设定短边", "short")]:
            self.resize_mode.addItem(text, mode)
        self.resize_pixels = QLineEdit(str(self.batch_pixels))
        self.resize_pixels.setFixedWidth(120)
        self.resize_pixels.setValidator(QIntValidator(1, core.MAX_SIDE, self.resize_pixels))
        self.resize_pixels.textChanged.connect(self._batch_pixels_changed)
        self.resize_pixels.editingFinished.connect(
            lambda: self.resize_pixels.setText(str(self.batch_pixels)))
        self.enlarge = QCheckBox("允许放大比设定值小的图片")
        self.resize_mode.currentIndexChanged.connect(self._refresh)
        self.enlarge.toggled.connect(self._refresh)
        grid.setColumnStretch(0, 1)
        grid.addWidget(self.resize_mode, 0, 0)
        grid.addWidget(self.resize_pixels, 0, 1)
        grid.addWidget(QLabel("px"), 0, 2)
        grid.addWidget(self._note("另一边按每张图的原比例自动计算"), 1, 0, 1, 3)
        grid.addWidget(self.enlarge, 2, 0, 1, 3)
        return section

    def _build_image_size(self) -> Section:
        section = Section("图像大小", foldable=True)
        grid = self._grid(section)
        self.memory_label, self.disk_label, self.pixels_label = QLabel(), QLabel(), QLabel()
        self.memory_label.setToolTip("解压后的大小：宽 × 高 × 3 字节")
        self.disk_label.setToolTip("原文件在硬盘上的大小")
        self.width_edit, self.height_edit, self.ppi_edit = QLineEdit(), QLineEdit(), QLineEdit()
        for edit in (self.width_edit, self.height_edit, self.ppi_edit):
            edit.setValidator(self._decimal(edit))
            edit.textEdited.connect(lambda _text, e=edit: self._image_size_edited(e))
            edit.editingFinished.connect(self._fill_image_size)
        self.units = (Combo(), Combo())
        for combo in self.units:
            for text, unit in UNITS:
                combo.addItem(text, unit)
            combo.setFixedWidth(104)
            combo.currentIndexChanged.connect(self._unit_changed)
        self.lock_button = QPushButton()
        self.lock_button.setObjectName("lock")
        self.lock_button.setCheckable(True)
        self.lock_button.setChecked(True)
        self.lock_button.setIconSize(QSize(20, 20))
        self.lock_button.setFixedSize(32, 54)
        self.lock_button.toggled.connect(self._lock_toggled)
        self._lock_toggled(True)
        self.size_reset_button = QPushButton("还原大小")
        self.size_reset_button.clicked.connect(
            lambda: self._edit_current(lambda e: replace(e, scale=(1.0, 1.0), ppi=None)))

        grid.addWidget(QLabel("图像大小"), 0, 0)
        grid.addWidget(self.memory_label, 0, 1, 1, 3)
        grid.addWidget(QLabel("占用空间"), 1, 0)
        grid.addWidget(self.disk_label, 1, 1, 1, 3)
        grid.addWidget(QLabel("尺寸"), 2, 0)
        grid.addWidget(self.pixels_label, 2, 1, 1, 3)
        grid.addWidget(QLabel("宽度"), 3, 0)
        grid.addWidget(self.width_edit, 3, 1)
        grid.addWidget(self.lock_button, 3, 2, 2, 1)
        grid.addWidget(self.units[0], 3, 3)
        grid.addWidget(QLabel("高度"), 4, 0)
        grid.addWidget(self.height_edit, 4, 1)
        grid.addWidget(self.units[1], 4, 3)
        grid.addWidget(QLabel("分辨率"), 5, 0)
        grid.addWidget(self.ppi_edit, 5, 1)
        grid.addWidget(QLabel("像素/英寸"), 5, 2, 1, 2)
        grid.addWidget(self.size_reset_button, 6, 2, 1, 2, Qt.AlignRight)
        return section

    def _build_color(self) -> Section:
        section = Section("色彩", foldable=True)
        grid = self._grid(section)
        self.color_sliders: dict[str, Slider] = {}
        self.color_values: dict[str, QLabel] = {}
        for row, (text, name, limit) in enumerate([
            ("亮度", "brightness", 100), ("对比度", "contrast", 100),
            ("饱和度", "saturation", 100), ("色相", "hue", 180),
        ]):
            slider = self.color_sliders[name] = Slider(-limit, limit, 0)
            slider.valueChanged.connect(self._color_changed)
            value = self.color_values[name] = QLabel("0")
            value.setFixedWidth(44)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(QLabel(text), row, 0)
            grid.addWidget(slider, row, 1)
            grid.addWidget(value, row, 2)
        self.color_reset_button = QPushButton("还原色彩")
        self.color_reset_button.clicked.connect(
            lambda: self._edit_current(lambda e: replace(e, color=core.Color())))
        grid.addWidget(self.color_reset_button, 4, 1, 1, 2, Qt.AlignRight)
        return section

    def _build_export(self) -> Section:
        section = Section("导出")
        grid = self._grid(section)
        self.format = Combo()
        for text, fmt in [("JPG", "jpg"), ("PNG", "png"), ("HEIC", "heic")]:
            self.format.addItem(text, fmt)
        self.format.currentIndexChanged.connect(self._refresh)
        self.quality = Slider(50, 100, 92)
        self.quality_label = QLabel("92")
        self.quality.valueChanged.connect(lambda v: self.quality_label.setText(str(v)))
        self.metadata = QCheckBox("保留拍摄信息（时间、地点等）")
        self.metadata.setChecked(True)
        self.directory = QLineEdit()
        self.directory.setReadOnly(True)
        self.browse_button = QPushButton("选择…")
        self.browse_button.clicked.connect(self._pick_directory)
        grid.addWidget(QLabel("格式"), 0, 0)
        grid.addWidget(self.format, 0, 1, 1, 2)
        grid.addWidget(QLabel("质量"), 1, 0)
        grid.addWidget(self.quality, 1, 1)
        grid.addWidget(self.quality_label, 1, 2)
        grid.addWidget(self.metadata, 2, 0, 1, 3)
        grid.addWidget(QLabel("导出到"), 3, 0)
        grid.addWidget(self.directory, 3, 1)
        grid.addWidget(self.browse_button, 3, 2)
        return section

    # -- saved settings --------------------------------------------------------
    def _load_settings(self) -> None:
        get = self.settings.value
        directory = get("directory", "", str)
        if not directory or not Path(directory).is_dir():
            directory = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or str(Path.home())
        self._set_directory(directory)
        self.format.setCurrentIndex(max(0, self.format.findData(get("format", "jpg", str))))
        self.quality.setValue(get("quality", 92, int))
        self.metadata.setChecked(get("metadata", True, bool))

    def _save_settings(self) -> None:
        self.settings.setValue("format", self.format.currentData())
        self.settings.setValue("quality", self.quality.value())
        self.settings.setValue("metadata", self.metadata.isChecked())

    # -- adding and removing ---------------------------------------------------
    def _pick_files(self) -> None:
        patterns = " ".join(f"*{s} *{s.upper()}" for s in sorted(core.SUPPORTED))
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择图片", self.settings.value("input", "", str), f"图片 ({patterns})")
        if files:
            self.settings.setValue("input", str(Path(files[0]).parent))
            self.add_paths([Path(f) for f in files])

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择文件夹", self.settings.value("input", "", str))
        if folder:
            self.settings.setValue("input", folder)
            self.add_paths([Path(folder)])

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and not self.exporting:
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add_paths([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])

    def add_paths(self, paths: list[Path]) -> None:
        added = [p for p in core.collect_photos(paths) if p not in self.photos]
        for path in added:
            photo = self.photos[path] = Photo(path)
            item = QListWidgetItem(path.name)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.items[path] = item
            self.list.addItem(item)
            self.thumb_pool.submit(self._load_thumb, photo)
        self.status.setText(f"已添加 {len(added)} 张图片" if added else "没有找到新的图片")
        self.open_button.hide()
        if added and self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self._refresh()

    def _remove_selected(self) -> None:
        self._remove([p.path for p in self._selected()])

    def _remove(self, paths: list[Path]) -> None:
        if self.exporting:
            return
        for path in paths:
            self.photos.pop(path, None)
            self.previews.pop(path, None)
            item = self.items.pop(path, None)
            if item is not None:
                self.list.takeItem(self.list.row(item))
        self._refresh()

    # -- background loading ----------------------------------------------------
    def _load_thumb(self, photo: Photo) -> None:
        if self.photos.get(photo.path) is not photo:
            return
        try:
            photo.file_bytes = photo.path.stat().st_size
            image = core.open_upright(photo.path)
            self.bridge.thumbReady.emit(
                photo, image.size, core.source_ppi(image), shrink(image, THUMB * 2), "")
        except Exception as error:
            self.bridge.thumbReady.emit(photo, None, None, None, str(error) or type(error).__name__)

    def _load_preview(self, path: Path) -> None:
        if self.wanted != path:
            return
        try:
            self.bridge.previewReady.emit(path, shrink(core.open_upright(path), PREVIEW), "")
        except Exception as error:
            self.bridge.previewReady.emit(path, None, str(error) or type(error).__name__)

    def _thumb_ready(self, photo: Photo, size, ppi, thumb, error: str) -> None:
        if self.photos.get(photo.path) is not photo:
            return
        photo.size, photo.file_ppi, photo.thumb, photo.error = size, ppi, thumb, error or None
        if error:
            item = self.items[photo.path]
            item.setText("⚠ " + photo.path.name)
            item.setToolTip(f"{photo.path}\n无法读取：{error}")
        else:
            self._update_thumb(photo)
        if self._current() is photo:
            self._fill_panels()
            self._refresh()

    def _preview_ready(self, path: Path, image, error: str) -> None:
        if path not in self.photos:
            return
        if image is not None:
            self.previews[path] = image
            while len(self.previews) > PREVIEW_CACHE:
                self.previews.popitem(last=False)
        if self.wanted == path:
            if error:
                self.preview.show_message(f"无法读取这张图片\n{error}")
            else:
                self._show_current()
                self._apply_ratio()

    def _update_thumb(self, photo: Photo) -> None:
        if photo.thumb is not None:
            self.items[photo.path].setData(PixmapRole, QPixmap.fromImage(for_screen(photo.thumb, photo.edit)))

    # -- current photo ---------------------------------------------------------
    def _current(self) -> Photo | None:
        """The photo in the preview: the only selected one, else the last clicked."""
        chosen = self.list.selectedItems()
        item = chosen[0] if len(chosen) == 1 else self.list.currentItem()
        return self.photos.get(Path(item.data(Qt.UserRole))) if item else None

    def _selected(self) -> list[Photo]:
        chosen = {i.data(Qt.UserRole) for i in self.list.selectedItems()}
        return [p for p in self.photos.values() if str(p.path) in chosen]

    def _selection_changed(self, *_args) -> None:
        photo = self._current()
        if photo is not self.shown:
            self.shown = photo
            self.crop_button.setChecked(False)
            self._show_current()
            self._fill_panels()
        self._refresh()

    def _show_current(self) -> None:
        self.render_timer.stop()
        self.settle_timer.stop()
        photo = self._current()
        self.wanted = photo.path if photo else None
        if photo is None:
            self.preview.show_message("把图片或文件夹拖到这里")
            return
        base = self.previews.get(photo.path)
        if base is None:
            self.preview.show_message("正在读取…")
            self.preview_pool.submit(self._load_preview, photo.path)
            return
        self.previews.move_to_end(photo.path)
        cropping = self.crop_button.isChecked()
        edit = photo.edit.without_crop() if cropping else photo.edit
        self.preview.show_image(for_screen(base, edit), cropping, photo.edit.display_crop())

    def _fill_panels(self) -> None:
        self._fill_image_size()
        photo = self._current()
        color = photo.edit.color if photo else core.Color()
        self.filling = True
        for name, slider in self.color_sliders.items():
            slider.setValue(getattr(color, name))
        self.filling = False
        self._show_color_values()

    # -- edits -----------------------------------------------------------------
    def _apply_to_scope(self, change) -> None:
        targets = list(self.photos.values()) if self.scope_all.isChecked() else self._selected()
        for photo in targets:
            photo.edit = change(photo.edit)
            self._update_thumb(photo)
        self._show_current()
        if self.crop_button.isChecked():
            self.ratio_base = self._current().edit.display_crop()
            self._apply_ratio()
        self._fill_panels()
        self._refresh()

    def _edit_current(self, change) -> None:
        photo = self._current()
        if photo:
            photo.edit = change(photo.edit)
            self._fill_panels()
            self.render_timer.start()
            self._refresh()

    def _render_draft(self) -> None:
        """Half-size preview that keeps up with a moving slider."""
        photo = self._current()
        base = self.previews.get(photo.path) if photo else None
        if base is None or self.crop_button.isChecked():
            self._render_edit()
            return
        if self.draft is None or self.draft[0] is not base:
            half = base.reduce(2)
            half.info = base.info
            self.draft = (base, half)
        self.preview.show_image(for_screen(self.draft[1], photo.edit), False)
        self.settle_timer.start()

    def _render_edit(self) -> None:
        photo = self._current()
        if photo:
            self._update_thumb(photo)
            self._show_current()

    # -- crop ------------------------------------------------------------------
    def _crop_toggled(self, on: bool) -> None:
        self.crop_button.setText("完成裁切" if on else "裁切这张")
        self.escape.setEnabled(on)
        self._show_current()
        photo = self._current()
        if on and photo:
            self.crop_before = photo.edit.crop
            self.ratio_base = photo.edit.display_crop()
            self.preview.setFocus()
            self._apply_ratio()
        self._fill_panels()
        self._refresh()

    def _crop_changed(self, rect) -> None:
        photo = self._current()
        if photo:
            photo.edit = photo.edit.with_display_crop(rect)
            self._update_thumb(photo)
            self._fill_image_size()
            self._refresh()

    def _crop_drag_ended(self) -> None:
        photo = self._current()
        if photo:
            self.ratio_base = photo.edit.display_crop()

    def _crop_escape(self) -> None:
        """Drop this crop session and return to the crop from before it."""
        photo = self._current()
        if photo and self.crop_button.isChecked():
            photo.edit = replace(photo.edit, crop=self.crop_before)
            self._update_thumb(photo)
            self.crop_button.setChecked(False)

    def _crop_reset(self) -> None:
        photo = self._current()
        if photo:
            photo.edit = photo.edit.without_crop()
            self._update_thumb(photo)
            self.crop_button.setChecked(False)
            self._show_current()
            self._fill_panels()
            self._refresh()

    def _ratio(self) -> float | None:
        w, h = to_float(self.ratio_w.text()), to_float(self.ratio_h.text())
        return w / h if w and h else None

    def _ratio_changed(self, *_args) -> None:
        self.preview.ratio = self._ratio()
        self._apply_ratio()
        self._refresh()

    def _ratio_clear(self) -> None:
        self.ratio_w.clear()
        self.ratio_h.clear()

    def _apply_ratio(self) -> None:
        """Reshape the frame. Always from the last hand-drawn frame, so typing
        a ratio digit by digit does not shrink it step by step."""
        photo = self._current()
        if photo and self.crop_button.isChecked() and self.preview.ratio and photo.path in self.previews:
            self._crop_changed(self.preview.fit_ratio(self.ratio_base))
            self._show_current()

    # -- one photo's size --------------------------------------------------------
    def _unit(self) -> str:
        return self.units[0].currentData()

    def _unit_changed(self, index: int) -> None:
        for combo in self.units:
            combo.setCurrentIndex(index)
        self._fill_image_size()

    def _lock_toggled(self, on: bool) -> None:
        self.lock_button.setIcon(lock_icon(on))
        self.lock_button.setToolTip("已锁定宽高比例" if on else "宽和高可以分别设定")

    def _fill_image_size(self, skip: QLineEdit | None = None) -> None:
        """Show the current photo's size, leaving alone the box being typed in."""
        photo = self._current()
        edits = (self.width_edit, self.height_edit, self.ppi_edit)
        for edit in edits:
            if edit is not skip:
                self._mark(edit, True)
        if photo is None or photo.size is None:
            for widget in (*edits, self.memory_label, self.disk_label, self.pixels_label):
                widget.setText("")
            return
        w, h = core.output_size(photo.size, photo.edit, core.Resize())
        per_pixel = PER_INCH.get(self._unit(), photo.ppi) / photo.ppi
        for edit, value in zip(edits, (w * per_pixel, h * per_pixel, photo.ppi)):
            if edit is not skip:
                edit.setText(number(value))
        before = photo.size[0] * photo.size[1] * 3 / 2**20
        now = w * h * 3 / 2**20
        self.memory_label.setText(
            f"{now:.1f} MB" + (f"（原 {before:.1f} MB）" if (w * h) != photo.size[0] * photo.size[1] else ""))
        self.disk_label.setText(disk_size(photo.file_bytes))
        self.pixels_label.setText(f"{w} × {h} px")

    @staticmethod
    def _mark(edit: QLineEdit, valid: bool) -> None:
        if edit.property("invalid") != (not valid):
            edit.setProperty("invalid", not valid)
            edit.style().unpolish(edit)
            edit.style().polish(edit)

    def _image_size_edited(self, edit: QLineEdit) -> None:
        photo = self._current()
        value = to_float(edit.text())
        if photo is None or photo.size is None:
            return
        if value is None:
            self._mark(edit, False)
            return
        x, y = photo.edit.display_scale()
        full_w, full_h = core.edited_size(photo.size, photo.edit)
        ppi, new_ppi = photo.ppi, photo.edit.ppi
        if edit is self.ppi_edit:
            new_ppi = value
            # An untouched photo keeps its pixels and only prints smaller or
            # larger. Once a size on paper was chosen, that size is kept.
            if photo.edit.is_resized and self._unit() != "px":
                x, y = x * value / ppi, y * value / ppi
        else:
            pixels = value * ppi / PER_INCH.get(self._unit(), ppi)
            if edit is self.width_edit:
                new = pixels / full_w
                x, y = new, (y * new / x if self.lock_button.isChecked() else y)
            else:
                new = pixels / full_h
                x, y = (x * new / y if self.lock_button.isChecked() else x), new
        w, h = full_w * x, full_h * y
        fits = max(w, h) <= core.MAX_SIDE and w * h <= core.MAX_OUTPUT_PIXELS and value < 100_000
        self._mark(edit, fits)
        if fits:
            photo.edit = replace(photo.edit.with_display_scale(x, y), ppi=new_ppi)
            self._fill_image_size(skip=edit)
            self.render_timer.start()
            self._refresh()

    # -- one photo's colour ------------------------------------------------------
    def _color_changed(self, *_args) -> None:
        if not self.filling:
            color = core.Color(**{name: s.value() for name, s in self.color_sliders.items()})
            photo = self._current()
            if photo:
                photo.edit = replace(photo.edit, color=color)
                self.render_timer.start()
        self._show_color_values()
        self._refresh()

    def _show_color_values(self) -> None:
        for name, slider in self.color_sliders.items():
            value = slider.value()
            self.color_values[name].setText(f"{value:+d}" + ("°" if name == "hue" else "") if value else "0")

    def _batch_pixels_changed(self, text: str) -> None:
        if text.isdigit() and 1 <= int(text) <= core.MAX_SIDE:
            self.batch_pixels = int(text)
            self._refresh()

    # -- export ----------------------------------------------------------------
    def _pick_directory(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择导出文件夹", self.directory.text())
        if folder:
            self._set_directory(folder)
            self.settings.setValue("directory", folder)

    def _set_directory(self, folder: str) -> None:
        self.directory.setText(folder)
        self.directory.setToolTip(folder)
        self.open_button.hide()

    def _resize_options(self) -> core.Resize:
        return core.Resize(self.resize_mode.currentData(), self.batch_pixels, self.enlarge.isChecked())

    def _export_clicked(self) -> None:
        if self.exporting:
            self.cancel.set()
            self.status.setText("正在取消…")
        else:
            self._start_export(list(self.photos.values()))

    def _start_export(self, photos: list[Photo]) -> None:
        folder = Path(self.directory.text())
        if not photos:
            return
        if not folder.is_dir():
            QMessageBox.warning(self, "无法导出", f"导出文件夹不存在：\n{folder}\n\n请重新选择。")
            return
        self.crop_button.setChecked(False)
        self.resize_pixels.setText(str(self.batch_pixels))
        self._save_settings()
        options = core.ExportOptions(folder, self.format.currentData(), self.quality.value(),
                                     self._resize_options(), self.metadata.isChecked())
        jobs = [(p.path, p.edit) for p in photos]
        self.cancel.clear()
        self.failures = []
        self.export_done, self.export_total = 0, len(jobs)
        self.exporting = True
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.show()
        self.open_button.hide()
        self.status.setText("正在导出…")
        self._refresh()

        def run():
            try:
                core.export_all(
                    jobs, options,
                    lambda src, target, error: self.bridge.exported.emit(src, target, error or ""),
                    self.cancel)
            finally:
                self.bridge.exportFinished.emit()

        self.export_pool.submit(run)

    def _exported(self, source: Path, _target, error: str) -> None:
        self.export_done += 1
        self.progress.setValue(self.export_done)
        if error:
            self.failures.append((source, error))

    def _export_finished(self) -> None:
        self.exporting = False
        self.progress.hide()
        saved = self.export_done - len(self.failures)
        text = f"已导出 {saved} 张"
        if self.cancel.is_set() and self.export_done < self.export_total:
            text = f"已取消，取消前导出了 {saved} 张"
        if self.failures:
            text += f"，{len(self.failures)} 张失败"
        self.status.setText(text)
        self.open_button.setVisible(saved > 0)
        self._refresh()
        if self.failures and self.isVisible():
            box = QMessageBox(QMessageBox.Warning, "部分图片没有导出", text, parent=self)
            box.setDetailedText("\n".join(f"{p.name}：{e}" for p, e in self.failures))
            box.open()

    # -- state -----------------------------------------------------------------
    def _refresh(self, *_args) -> None:
        total, chosen = len(self.photos), len(self.list.selectedItems())
        photo = self._current()
        idle = not self.exporting
        self.scope_all.setText(f"全部（{total}）")
        self.scope_selected.setText(f"仅选中（{chosen}）")
        in_scope = total if self.scope_all.isChecked() else chosen
        for button in self.edit_buttons.values():
            button.setEnabled(idle and in_scope > 0)
        for widget in (self.add_button, self.add_folder_button, self.browse_button, self.format, self.metadata):
            widget.setEnabled(idle)
        self.select_all_button.setEnabled(total > 0)
        self.remove_button.setEnabled(idle and chosen > 0)
        self.clear_button.setEnabled(idle and total > 0)
        cropping = self.crop_button.isChecked()
        self.crop_button.setEnabled(idle and photo is not None and photo.size is not None)
        self.crop_reset_button.setEnabled(idle and photo is not None and (cropping or photo.edit.is_cropped))
        self.ratio_w.setEnabled(idle)
        self.ratio_h.setEnabled(idle)
        self.ratio_clear_button.setEnabled(idle and bool(self.ratio_w.text() or self.ratio_h.text()))
        single = chosen == 1 and photo is not None and photo.size is not None
        for section in (self.size_section, self.color_section):
            section.set_available(single, "仅限单张" if chosen > 1 else "")
            section.body.setEnabled(idle)
        if photo:
            self.size_reset_button.setEnabled(photo.edit.is_resized or photo.edit.ppi is not None)
            self.color_reset_button.setEnabled(photo.edit.color != core.Color())
        resizing = self.resize_mode.currentData() != "none"
        self.resize_mode.setEnabled(idle)
        self.resize_pixels.setEnabled(idle and resizing)
        self.enlarge.setEnabled(idle and resizing)
        self.quality.setEnabled(idle and self.format.currentData() != "png")
        self.export_button.setText(f"导出全部（{total}）" if idle else "取消导出")
        self.export_button.setEnabled(total > 0)
        self.export_selected_button.setText(f"只导出选中的（{chosen}）")
        self.export_selected_button.setEnabled(idle and chosen > 0)
        if photo and photo.size:
            w, h = core.output_size(photo.size, photo.edit, self._resize_options())
            self.bar.set_info(f"{photo.size[0]} × {photo.size[1]}　→　{w} × {h}")
        else:
            self.bar.set_info("")

    def closeEvent(self, event):
        self._save_settings()
        self.cancel.set()
        self.wanted = None
        for pool in (self.thumb_pool, self.preview_pool, self.export_pool):
            pool.shutdown(wait=True, cancel_futures=True)
        event.accept()
