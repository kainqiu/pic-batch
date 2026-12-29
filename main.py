import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from pic_batch import __version__
from pic_batch.window import MainWindow


ICONS = Path(__file__).resolve().parent / "pic_batch" / "icon"


def main() -> int:
    if sys.platform == "win32":  # otherwise the taskbar shows Python's icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("pic_batch")
    app = QApplication(sys.argv)
    app.setApplicationName("pic_batch")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ICONS / ("icon.ico" if sys.platform == "win32" else "icon.png"))))
    # One look on Windows and Mac; the colours are made for a light window.
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    translator = QTranslator(app)  # Chinese text for Qt's own dialogs
    if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
