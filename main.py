import os
import platform
import sys
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QFont
from src import pose_store
from ui.main_window import MainWindow

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
LEGACY_POSES_FILE = os.path.join(PROJECT_ROOT, "poses.json")
POSES_DIR = os.path.join(PROJECT_ROOT, "poses")
ACTIONS_FILE = os.path.join(PROJECT_ROOT, "actions.json")


def _is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def _migrate_poses():
    """舊版單一 poses.json 轉成依 session 分檔（只在尚未轉換時執行）"""
    try:
        renamed = pose_store.migrate_legacy(LEGACY_POSES_FILE, POSES_DIR, ACTIONS_FILE)
    except (OSError, ValueError) as e:
        QMessageBox.critical(None, "Pose Migration Failed",
                             f"Failed to split poses.json into sessions:\n{e}\n\n"
                             f"No pose will be shown until this is fixed.")
        return
    if renamed is None:
        return
    message = f"poses.json has been split into session files under '{POSES_DIR}'."
    if renamed:
        names = "\n".join(f"  {old} → {new}" for old, new in renamed.items())
        message += (f"\n\nRenamed poses (actions.json updated, republish affected actions):\n{names}")
    QMessageBox.information(None, "Pose Migration", message)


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

    _migrate_poses()

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
