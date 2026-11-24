import os
import platform
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
from ui.main_window import MainWindow


def _is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def main():
    # WSLg 的 Wayland compositor 有已知問題：Qt 以原生 Wayland 執行時，
    # 程式結束後其他 WSL 視窗的游標會消失。改走 XWayland (xcb) 可避開。
    # 使用者若已自行指定 QT_QPA_PLATFORM 則尊重其設定。
    if _is_wsl():
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")

    app = QApplication(sys.argv)
    app.setApplicationName("Graphen Controller UI")
    app.setOrganizationName("Graphen Agents & Robotics")

    font = QFont("Segoe UI", 10)
    app.setFont(font)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
