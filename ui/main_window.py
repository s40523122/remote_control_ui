"""
MainWindow – assembles HeaderBar + Sidebar + QStackedWidget content area.
"""
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QMessageBox
)
from PySide6.QtCore import Qt
import rclpy

from .styles import MAIN_STYLESHEET
from .header_bar import HeaderBar
from .sidebar import (
    Sidebar,
    PAGE_CONTROL, PAGE_POSE, PAGE_ACTION,
    PAGE_SET, PAGE_IO_CONTROL, PAGE_HISTORY, PAGE_HOME, PAGE_SETTING,
)
from .pages.control_page    import ControlPage
from .pages.pose_page       import PosePage
from .pages.action_page     import ActionPage
from .pages.set_page        import SetPage
from .pages.io_control_page import IOControlPage
from .pages.history_page    import HistoryPage
from .pages.home_page       import HomePage
from .pages.setting_page    import SettingPage

# 延遲匯入或延遲實體化 ROS 模組
from ros.ros_context import RosContext
from ros.choreo_manager import DEFAULT_PLAY_ACTION
from ros.controller_probe import ControllerProbe

# 偵測 switch_group_controller 是否就緒的輪詢間隔
CONTROLLER_POLL_INTERVAL_MS = 500

class MainWindow(QMainWindow):
    """Top-level application window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Graphen Agents & Robotics – Controller UI")
        self.resize(1024, 576)
        self.setMinimumSize(800, 480)

        # 1. 系統啟動狀態與 ROS Context 初始化為 None (避免卡住 UI 啟動)
        self._is_started = False
        self.ros_context = None

        # Apply global stylesheet
        self.setStyleSheet(MAIN_STYLESHEET)
            
        self._build_ui()

        # 2. 背景偵測控制器，就緒後才建立 ROS Context 並解鎖其他頁面
        self._probe = ControllerProbe(
            DEFAULT_PLAY_ACTION, CONTROLLER_POLL_INTERVAL_MS, parent=self
        )
        self._probe.ready.connect(self._on_system_started)
        self._start_probe()

    # ── UI construction ────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1) Header bar
        self._header = HeaderBar()
        root_layout.addWidget(self._header)

        # 2) Body
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self._sidebar = Sidebar()
        self._sidebar.page_changed.connect(self._switch_page)
        body_layout.addWidget(self._sidebar)

        # Content stack
        self._stack = QStackedWidget()
        self._stack.setObjectName("contentStack")
        self._build_pages()
        body_layout.addWidget(self._stack, 1)

        root_layout.addLayout(body_layout, 1)

    def _build_pages(self):
        """完全不啟動 ROS2，僅實體化純 UI 的 SettingPage。"""
        # 用空白 QWidget 佔據 0~6 的位置
        for _ in range(7):
            self._stack.addWidget(QWidget())

        # 實體化 SettingPage (此時不傳入 ros_context 或傳入 None)
        self._setting_page = SettingPage(ros_context=None)

        self._stack.addWidget(self._setting_page)  # 索引為 PAGE_SETTING (7)

        # 預設開啟 SettingPage
        self._stack.setCurrentIndex(PAGE_SETTING)
        self._sidebar.select_page(PAGE_SETTING)

    # ── Slots & Logic ──────────────────────────────────────────────────────────

    def _start_probe(self):
        try:
            self._probe.start()
        except Exception as e:
            print(f"[MainWindow] Failed to start controller probe: {e}")
            QMessageBox.critical(self, "ROS 2 Error", f"無法偵測控制器:\n{str(e)}")

    def _on_system_started(self):
        """偵測到 switch_group_controller 就緒後觸發"""
        if self._is_started:
            return
        print("[MainWindow] Controller detected, creating ROS 2 context...")

        try:
            # 1. 在這裡才真正初始化 ROS 2 資源
            self.ros_context = RosContext()

            # 連接 Action Server 警告 Signal
            if hasattr(self.ros_context, "action_server_manager"):
                self.ros_context.action_server_manager.alert_triggered.connect(
                    self._show_alert_dialog,
                    Qt.QueuedConnection  # 改用 QueuedConnection 防止 UI 鎖死
                )

            # 2. ROS 2 初始化成功後，才定義其他頁面的 Factory (傳入有效的 self.ros_context)
            self._pages_factory = {
                PAGE_CONTROL: lambda: ControlPage(self.ros_context),
                PAGE_POSE: lambda: PosePage(self.ros_context),
                PAGE_ACTION: lambda: ActionPage(self.ros_context),
                PAGE_SET: lambda: SetPage(self.ros_context),
                PAGE_IO_CONTROL: lambda: IOControlPage(),
                PAGE_HISTORY: lambda: HistoryPage(self.ros_context),
                PAGE_HOME: lambda: HomePage(),
            }

            self._is_started = True
            print("[MainWindow] ROS 2 Context 初始化完成，開始載入分頁...")

            # 3. 實體化其餘頁面
            for idx in self._pages_factory.keys():
                self._load_page_if_needed(idx)

            # 4. 顯示其他頁面並切換至 Control 主頁面
            self._sidebar.set_ready(True)
            self._setting_page.set_controller_status(True)
            self._switch_page(PAGE_CONTROL)
            self._sidebar.select_page(PAGE_CONTROL)

        except Exception as e:
            print(f"[MainWindow] ROS 2 initialization failed: {e}")
            self._is_started = False
            self._release_ros_context()
            QMessageBox.critical(self, "ROS 2 Error", f"無法啟動 ROS 2 通訊環境:\n{str(e)}")
            # 重新偵測，控制器重啟後可再次嘗試初始化
            self._start_probe()

    def _release_ros_context(self):
        """初始化失敗時釋放已建立的 ROS 資源，讓下次偵測到控制器時可重新 rclpy.init()"""
        try:
            if self.ros_context is not None:
                self.ros_context.shutdown()
        except Exception as e:
            print(f"[MainWindow] Failed to shut down ROS 2 context: {e}")
        finally:
            self.ros_context = None
            # RosContext 可能在 rclpy.init() 之後才失敗，此時 ros_context 仍為 None
            rclpy.try_shutdown()

    def _switch_page(self, page_idx: int):
        """限制切換邏輯：若 ROS 2 未啟動，不允許切換到其他頁面"""
        if not self._is_started and page_idx != PAGE_SETTING:
            print("[MainWindow] Controller not ready yet, staying on Setting page")
            self._stack.setCurrentIndex(PAGE_SETTING)
            return

        self._load_page_if_needed(page_idx)
        self._stack.setCurrentIndex(page_idx)

    def _load_page_if_needed(self, page_idx: int):
        """動態載入頁面"""
        if page_idx == PAGE_SETTING or not hasattr(self, "_pages_factory"):
            return

        current_widget = self._stack.widget(page_idx)
        if type(current_widget) is QWidget and page_idx in self._pages_factory:
            print(f"[MainWindow] 正在初始化頁面索引 {page_idx}...")
            new_page = self._pages_factory[page_idx]()
            self._stack.removeWidget(current_widget)
            current_widget.deleteLater()
            self._stack.insertWidget(page_idx, new_page)

    def _show_alert_dialog(self, message):
        """顯示警告視窗"""
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Action Execution Alert / 動作執行警告")
        msg_box.setText(message)
        msg_box.setIcon(QMessageBox.Critical)
        msg_box.setStyleSheet("""
            QLabel { color: #ff3b30; font-size: 14px; font-weight: bold; min-width: 320px; }
            QPushButton { background-color: #ff3b30; color: white; border: none; border-radius: 4px; padding: 6px 16px; font-weight: bold; }
            QPushButton:hover { background-color: #ff453a; }
        """)
        msg_box.exec()

    def closeEvent(self, event):
        """視窗關閉事件"""
        print("[MainWindow] 正在關閉，通知分頁釋放資源...")
        if hasattr(self, "_probe"):
            self._probe.stop()
        if hasattr(self, "_stack"):
            for i in range(self._stack.count()):
                page = self._stack.widget(i)
                if hasattr(page, "shutdown"):
                    page.shutdown()
        
        # 僅在 ros_context 存在時進行 shutdown
        if getattr(self, "ros_context", None) is not None:
            print("[MainWindow] 正在關閉中央 ROS2 Context...")
            self.ros_context.shutdown()

        event.accept()