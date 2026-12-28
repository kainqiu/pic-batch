import sys

from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
from PySide6.QtWidgets import QApplication

from pic_batch.window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("pic_batch")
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
