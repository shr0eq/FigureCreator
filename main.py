import sys

from PySide6.QtWidgets import QApplication

from app import i18n
from app.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("Figure Creator v7")
    i18n.load_saved_language()
    window = MainWindow()
    window.resize(1560, 920)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
