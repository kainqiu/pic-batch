import time

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QSettings, QStandardPaths, Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from main import ICONS
from pic_batch.window import MainWindow, disk_size
from test_core import make_heic


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def wait(condition, seconds=20):
    end = time.time() + seconds
    while not condition():
        assert time.time() < end, "timed out"
        QTest.qWait(10)


@pytest.fixture
def window(app, tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    for index in range(3):
        make_heic(source / f"IMG_{index}.HEIC")
    (tmp_path / "out").mkdir()
    window = MainWindow(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    window.show()
    window._set_directory(str(tmp_path / "out"))
    window.add_paths([source])
    wait(lambda: all(p.size for p in window.photos.values()) and window.preview._image)
    yield window
    window.close()


def drag(widget, start, end):
    QTest.mousePress(widget, Qt.LeftButton, pos=start)
    QTest.mouseMove(widget, end)
    QTest.mouseRelease(widget, Qt.LeftButton, pos=end)


def test_batch_rotate_resize_and_single_crop(window, tmp_path):
    window.scope_all.click()
    window.edit_buttons["顺时针 90°"].click()  # everything clockwise: 400x300 -> 300x400
    window.crop_button.click()
    preview = window.preview
    box = preview.crop_rect()
    shown = preview.image_rect()
    drag(preview, box.topLeft().toPoint(), (box.topLeft() + QPoint(int(shown.width() / 2), 0)).toPoint())
    box = preview.crop_rect()
    drag(preview, QPoint(int(box.center().x()), int(box.bottom())), box.center().toPoint())
    left, top, right, bottom = window._current().edit.display_crop()
    assert (left, top, right, bottom) == pytest.approx((0.5, 0, 1, 0.5), abs=0.01)
    # moving the frame keeps its size and stops at the photo's edge
    center = preview.crop_rect().center().toPoint()
    drag(preview, center, center - QPoint(2000, 0))
    assert window._current().edit.display_crop() == pytest.approx((0, 0, right - left, bottom), abs=0.01)
    window.crop_button.click()

    window.resize_mode.setCurrentIndex(window.resize_mode.findData("width"))
    window.resize_pixels.setText("120")
    window.export_button.click()
    wait(lambda: not window.exporting)
    sizes = [Image.open(p).size for p in sorted((tmp_path / "out").iterdir())]
    assert sizes[1:] == [(120, 160)] * 2
    assert sizes[0][0] == 120 and abs(sizes[0][1] - 160) <= 2


def test_selected_scope_and_selected_export(window, tmp_path):
    window.list.clearSelection()
    window.list.item(1).setSelected(True)
    window.edit_buttons["顺时针 90°"].click()
    assert [p.edit.turns for p in window.photos.values()] == [0, 1, 0]
    window.export_selected_button.click()
    wait(lambda: not window.exporting)
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["IMG_1.jpg"]


def test_remove_and_clear(window):
    window.list.item(0).setSelected(True)
    window.remove_button.click()
    assert len(window.photos) == 2
    window.clear_button.click()
    assert not window.photos and not window.export_button.isEnabled()


def type_into(edit, text):
    edit.selectAll()
    QTest.keyClicks(edit, text)


def rect_ratio(window):
    box = window.preview.crop_rect()
    return box.width() / box.height()


def test_defaults(window, tmp_path):
    fresh = MainWindow(QSettings(str(tmp_path / "new.ini"), QSettings.IniFormat))
    assert fresh.directory.text() == QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
    assert fresh.scope_selected.isChecked()
    fresh.close()


def test_click_selects_and_modifier_click_adds(window):
    def click(row, modifier=Qt.NoModifier):
        center = window.list.visualItemRect(window.list.item(row)).center()
        QTest.mouseClick(window.list.viewport(), Qt.LeftButton, modifier, center)

    click(1)
    assert [p.path.name for p in window._selected()] == ["IMG_1.HEIC"]
    assert window._current().path.name == "IMG_1.HEIC"
    window.size_section.toggle()
    window.color_section.toggle()
    assert window.size_section.body.isVisible() and window.color_section.body.isVisible()
    click(2, Qt.ControlModifier)
    assert len(window._selected()) == 2
    assert not window.size_section.is_open() and not window.color_section.is_open()
    click(0)
    assert window.size_section.is_open() and window.color_section.is_open()


def test_escape_restores_previous_crop(window):
    preview = window.preview
    window.crop_button.click()
    drag(preview, preview.crop_rect().topLeft().toPoint(), preview.crop_rect().center().toPoint())
    assert window._current().edit.is_cropped
    QTest.keyClick(preview, Qt.Key_Escape)
    assert not window.crop_button.isChecked() and not window._current().edit.is_cropped

    window.crop_button.click()
    drag(preview, preview.crop_rect().topLeft().toPoint(), preview.crop_rect().center().toPoint())
    QTest.keyClick(preview, Qt.Key_Return)
    kept = window._current().edit.crop
    assert not window.crop_button.isChecked() and kept != (0, 0, 1, 1)
    window.crop_button.click()
    drag(preview, preview.crop_rect().center().toPoint(), preview.crop_rect().center().toPoint() - QPoint(40, 40))
    window.ratio_w.setFocus()  # Esc works from the ratio boxes too
    QTest.keyClick(window.ratio_w, Qt.Key_Escape)
    assert window._current().edit.crop == kept


def test_crop_ratio(window):
    preview = window.preview
    window.crop_button.click()
    type_into(window.ratio_w, "3")
    assert window._current().edit.display_crop() == (0, 0, 1, 1)  # one box is not enough
    type_into(window.ratio_h, "4")
    assert rect_ratio(window) == pytest.approx(0.75, abs=0.01)
    assert preview.crop_rect().height() == pytest.approx(preview.image_rect().height(), abs=1)
    box = preview.crop_rect()
    starts = {
        "lt": box.topLeft(), "rb": box.bottomRight(), "rt": box.topRight(), "lb": box.bottomLeft(),
        "l": QPoint(box.left(), box.center().y()), "r": QPoint(box.right(), box.center().y()),
        "t": QPoint(box.center().x(), box.top()), "b": QPoint(box.center().x(), box.bottom()),
    }
    for name in starts:
        for offset in (QPoint(30, 50), QPoint(-70, -20), QPoint(900, 900), QPoint(-900, -900)):
            box = preview.crop_rect()
            x = box.left() if "l" in name else box.right() if "r" in name else box.center().x()
            y = box.top() if "t" in name else box.bottom() if "b" in name else box.center().y()
            drag(preview, QPoint(round(x), round(y)), QPoint(round(x), round(y)) + offset)
            assert rect_ratio(window) == pytest.approx(0.75, abs=0.02), (name, offset)
            left, top, right, bottom = window._current().edit.display_crop()
            assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
        window._ratio_clear()
        window.preview.show_image(window.preview._image, True, (0, 0, 1, 1))
        window._crop_changed((0, 0, 1, 1))
        window._crop_drag_ended()
        type_into(window.ratio_w, "3")
        type_into(window.ratio_h, "4")
    window.ratio_clear_button.click()
    assert window.preview.ratio is None and not window.ratio_clear_button.isEnabled()


def test_image_size_panel(window):
    window.size_section.toggle()
    photo = window._current()
    assert (window.width_edit.text(), window.height_edit.text()) == ("400", "300")
    type_into(window.width_edit, "200")
    assert window.height_edit.text() == "150"
    assert photo.edit.scale == pytest.approx((0.5, 0.5))
    window.units[1].setCurrentIndex(3)  # inches; both boxes follow
    assert window.units[0].currentText() == "英寸"
    type_into(window.ppi_edit, "144")  # a size was chosen, so paper size stays
    assert window.pixels_label.text() == "400 × 300 px"
    window.lock_button.click()
    type_into(window.width_edit, "1")
    assert window.pixels_label.text() == "144 × 300 px"
    window.edit_buttons["顺时针 90°"].click()
    assert window.pixels_label.text() == "300 × 144 px"
    type_into(window.width_edit, "99999")
    assert window.width_edit.property("invalid")
    window.size_reset_button.click()
    assert window.pixels_label.text() == "300 × 400 px" and not photo.edit.is_resized


def test_color_panel_and_heic_export(window, tmp_path):
    window.color_section.toggle()
    before = window.preview._image.copy()
    window.color_sliders["saturation"].setValue(-100)
    window.color_sliders["hue"].setValue(30)
    window.color_sliders["brightness"].setValue(40)
    wait(lambda: not window.render_timer.isActive() and not window.settle_timer.isActive())
    assert window.preview._image != before
    window.list.setCurrentRow(1)
    assert window.color_sliders["brightness"].value() == 0
    assert window._current().edit.color == type(window._current().edit.color)()
    window.list.setCurrentRow(0)
    assert window.color_sliders["brightness"].value() == 40
    window.format.setCurrentIndex(window.format.findData("heic"))
    window.export_button.click()
    wait(lambda: not window.exporting)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [f"IMG_{i}.heic" for i in range(3)]
    window.color_reset_button.click()
    assert window.color_sliders["brightness"].value() == 0


def test_resolution_and_paper_size_in_either_order(window):
    window.size_section.toggle()
    window.units[0].setCurrentIndex(3)
    type_into(window.ppi_edit, "300")  # untouched photo keeps its pixels
    assert window.pixels_label.text() == "400 × 300 px" and window.width_edit.text() == "1.33"
    type_into(window.width_edit, "2")
    assert window.pixels_label.text() == "600 × 450 px"
    window.size_reset_button.click()
    type_into(window.width_edit, "2")
    type_into(window.ppi_edit, "300")
    assert window.pixels_label.text() == "600 × 450 px"


def test_disk_size_matches_the_file(window):
    photo = window._current()
    assert window.disk_label.text() == disk_size(photo.path.stat().st_size)
    type_into(window.width_edit, "200")  # it describes the original, so edits leave it
    assert window.disk_label.text() == disk_size(photo.path.stat().st_size)
    assert disk_size(2_100_000, 1000) == "2.1 MB" and disk_size(2_100_000, 1024) == "2.0 MB"
    assert disk_size(156_055, 1000) == "156 KB" and disk_size(0) == "1 KB"


def test_author_is_shown(window):
    assert any("EveryThing Studio by Kain" in label.text() for label in window.findChildren(QLabel))


def test_icons_load(app):
    for name in ("icon.png", "icon.ico"):
        assert not QIcon(str(ICONS / name)).pixmap(32, 32).isNull()
