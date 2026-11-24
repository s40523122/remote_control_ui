"""Setting page – application settings."""
import os
import json
import subprocess
import platform
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QSizePolicy, QAbstractButton, QLineEdit,
    QPushButton, QDialog, QDialogButtonBox, QPlainTextEdit
)
from PySide6.QtCore import Qt, QSize, QPointF, Property, QPropertyAnimation, QEasingCurve, QRect, QTimer
from PySide6.QtGui import QPainter, QColor, QIntValidator, QDoubleValidator
from .base_page import BasePage
import time

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "cmd_config.json")

class SwitchButton(QAbstractButton):
    def __init__(self, parent=None, track_radius=11, thumb_radius=9):
        super().__init__(parent)
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        
        self._track_radius = track_radius
        self._thumb_radius = thumb_radius
        
        # Color tokens matching UI themes
        self._track_color_on = QColor("#1a9a8a")     # Active accent teal
        self._track_color_off = QColor("#0e3a4a")    # Unselected nav button
        self._thumb_color = QColor("#e8f4f8")        # Primary light text
        self._thumb_color_disabled = QColor("#7fb8cc") # Muted text
        
        self._thumb_position = 0.0
        self._anim = QPropertyAnimation(self, b"thumb_position", self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.InOutQuad)
        
    @Property(float)
    def thumb_position(self):
        return self._thumb_position
        
    @thumb_position.setter
    def thumb_position(self, pos):
        self._thumb_position = pos
        self.update()
        
    def sizeHint(self):
        return QSize(52, 24)
        
    def hitButton(self, pos):
        return self.rect().contains(pos)
        
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        rect = self.rect()
        track_height = self._track_radius * 2
        track_y = (rect.height() - track_height) // 2
        track_rect = QRect(0, track_y, rect.width(), track_height)
        
        color = self._track_color_on if self.isChecked() else self._track_color_off
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(track_rect, self._track_radius, self._track_radius)
        
        margin = (track_height - self._thumb_radius * 2) // 2
        start_x = track_rect.x() + self._thumb_radius + margin
        end_x = track_rect.x() + track_rect.width() - self._thumb_radius - margin
        thumb_x = start_x + (end_x - start_x) * self._thumb_position
        thumb_y = track_rect.y() + self._track_radius
        
        painter.setBrush(self._thumb_color if self.isEnabled() else self._thumb_color_disabled)
        painter.drawEllipse(QPointF(thumb_x, thumb_y), self._thumb_radius, self._thumb_radius)
        
    def nextCheckState(self):
        super().nextCheckState()
        self._anim.stop()
        if self.isChecked():
            self._anim.setStartValue(self._thumb_position)
            self._anim.setEndValue(1.0)
        else:
            self._anim.setStartValue(self._thumb_position)
            self._anim.setEndValue(0.0)
        self._anim.start()
        
    def setChecked(self, checked):
        super().setChecked(checked)
        self._anim.stop()
        self._thumb_position = 1.0 if checked else 0.0
        self.update()


class CommandConfigDialog(QDialog):
    """彈出式對話框：編輯 SIM 與 REAL 的指令"""
    def __init__(self, sim_cmd="", real_cmd="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Mode Commands / 編輯執行指令")
        self.setMinimumSize(480, 320)
        self.setStyleSheet("""
            QDialog {
                background-color: #0f3548;
                color: #e8f4f8;
            }
            QLabel {
                color: #e8f4f8;
                font-weight: bold;
            }
            QPlainTextEdit {
                background-color: #0e3a4a;
                color: #2acaea;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                font-family: Consolas, Monaco, monospace;
            }
            QPushButton {
                background-color: #1a6a7a;
                color: white;
                border-radius: 4px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a9a8a;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # SIM Command Input
        layout.addWidget(QLabel("SIM Mode Command:"))
        self.txt_sim = QPlainTextEdit()
        self.txt_sim.setPlainText(sim_cmd)
        layout.addWidget(self.txt_sim)

        # REAL Command Input
        layout.addWidget(QLabel("REAL Mode Command:"))
        self.txt_real = QPlainTextEdit()
        self.txt_real.setPlainText(real_cmd)
        layout.addWidget(self.txt_real)

        # OK / Cancel Buttons
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def get_commands(self):
        return self.txt_sim.toPlainText().strip(), self.txt_real.toPlainText().strip()


class SettingPage(BasePage):

    def __init__(self, ros_context=None, parent=None):
        super().__init__("Setting", parent)
        self.ros_context = ros_context
        
        # --------------------------------------------------------- 
        # Mode & Commands state (與讀取設定)
        # --------------------------------------------------------- 
        self._sim_cmd = "echo 'Starting SIM Mode...' && ros2 launch my_pkg sim.launch.py"
        self._real_cmd = "echo 'Starting REAL Mode...' && ros2 launch my_pkg real.launch.py"
        self._load_cmd_config()
        
        # --------------------------------------------------------- 
        # Log monitor state 
        # --------------------------------------------------------- 
        self._last_log_time = None 
        self._log_timeout_triggered = False 
        self._log_timeout_timer = QTimer(self) 
        self._log_timeout_timer.setInterval(200) 
        self._log_timeout_timer.timeout.connect( 
            self._check_log_timeout 
        )
        
        # Remove stretch from _root_layout so our layout can fill the screen
        if self._root_layout.count() > 0:
            item = self._root_layout.itemAt(self._root_layout.count() - 1)
            if item.spacerItem():
                self._root_layout.removeItem(item)

        # Clear existing placeholder
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        # Build main layout
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(20)

        # Create settings card frame
        card = QFrame()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QFrame#settingsCard {
                background-color: #0f3548;
                border-radius: 6px;
                border: 1px solid #133a4c;
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(15)

        # =========================================================
        # Top Bar: Mode Switcher & Edit Commands Button
        # =========================================================
        top_bar_layout = QHBoxLayout()
        
        lbl_mode_title = QLabel("Execution Mode / 執行模式:")
        lbl_mode_title.setStyleSheet("color: #e8f4f8; font-size: 14px; font-weight: bold;")
        
        self.btn_mode_switch = SwitchButton()
        self.lbl_mode_status = QLabel("SIM")
        self.lbl_mode_status.setStyleSheet("color: #2acaea; font-size: 14px; font-weight: bold;")
        
        self.btn_mode_switch.toggled.connect(self._on_mode_toggled)

        self.btn_config_cmd = QPushButton("⚙️ Edit Commands")
        self.btn_config_cmd.setStyleSheet("""
            QPushButton {
                background-color: #0e3a4a;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 4px 12px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a6a7a;
                color: #ffffff;
            }
        """)
        self.btn_config_cmd.clicked.connect(self._open_cmd_dialog)

        top_bar_layout.addWidget(lbl_mode_title)
        top_bar_layout.addWidget(self.btn_mode_switch)
        top_bar_layout.addWidget(self.lbl_mode_status)
        top_bar_layout.addStretch()
        top_bar_layout.addWidget(self.btn_config_cmd)

        card_layout.addLayout(top_bar_layout)

        # =========================================================
        # Second Row: Execute Command Button (Opens Terminal)
        # =========================================================
        exec_bar_layout = QHBoxLayout()

        self.btn_run_terminal = QPushButton("🚀 Run Command in Terminal")
        self.btn_run_terminal.setStyleSheet("""
            QPushButton {
                background-color: #1a9a8a;
                color: #ffffff;
                font-size: 13px;
                font-weight: bold;
                border-radius: 4px;
                padding: 8px 16px;
            }
            QPushButton:hover {
                background-color: #2acaea;
                color: #0f3548;
            }
        """)
        self.btn_run_terminal.clicked.connect(self._run_command_in_terminal)

        # 控制器連線狀態：由 MainWindow 偵測到 switch_group_controller 後更新
        self.lbl_controller_status = QLabel()
        self.set_controller_status(False)

        exec_bar_layout.addWidget(self.btn_run_terminal)
        exec_bar_layout.addWidget(self.lbl_controller_status)
        exec_bar_layout.addStretch()

        card_layout.addLayout(exec_bar_layout)

        # Separator Line after Mode Setup
        top_sep = QFrame()
        top_sep.setFrameShape(QFrame.HLine)
        top_sep.setStyleSheet("background-color: #133a4c; max-height: 1px; border: none;")
        card_layout.addWidget(top_sep)

        # =========================================================
        # Original Settings Rows
        # =========================================================

        # Section Header Label
        lbl_header = QLabel("Action Execution Settings / 動作執行設定")
        lbl_header.setStyleSheet("""
            color: #2acaea;
            font-size: 16px;
            font-weight: bold;
            margin-bottom: 8px;
            border-bottom: 1px solid #133a4c;
            padding-bottom: 8px;
        """)
        card_layout.addWidget(lbl_header)

        # Row 1: Retry Setting
        row_layout = QHBoxLayout()
        row_layout.setContentsMargins(0, 5, 0, 5)
        row_layout.setSpacing(15)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(4)

        lbl_title = QLabel("Auto-Retry Failed Actions / 失敗自動重試")
        lbl_title.setStyleSheet("color: #e8f4f8; font-size: 14px; font-weight: 600;")
        
        lbl_desc = QLabel(
            "Automatically retry execution if action server trigger result is not 1, "
            "withholding final result until success.\n"
            "當 Action Server 執行結果不為 1 時，自動重新執行且不先回傳結果。"
        )
        lbl_desc.setStyleSheet("color: #7fb8cc; font-size: 11px;")
        lbl_desc.setWordWrap(True)

        text_layout.addWidget(lbl_title)
        text_layout.addWidget(lbl_desc)

        # Switch SwitchButton
        self.btn_retry = SwitchButton()
        
        # Get initial value
        initial_val = False
        if self.ros_context and hasattr(self.ros_context, "action_server_manager"):
            initial_val = self.ros_context.action_server_manager.retry_on_failure
        self.btn_retry.setChecked(initial_val)
        self.btn_retry.toggled.connect(self.on_retry_toggled)

        row_layout.addLayout(text_layout, 1)
        row_layout.addWidget(self.btn_retry, 0, Qt.AlignVCenter)
        
        card_layout.addLayout(row_layout)
        
        # Add a subtle horizontal separator line between setting rows
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setStyleSheet("background-color: #133a4c; max-height: 1px; border: none;")
        card_layout.addWidget(separator)

        # Row 2: Max Retry Count Setting
        row2_layout = QHBoxLayout()
        row2_layout.setContentsMargins(0, 5, 0, 5)
        row2_layout.setSpacing(15)

        text2_layout = QVBoxLayout()
        text2_layout.setSpacing(4)

        lbl_title2 = QLabel("Maximum Retry Count / 最多嘗試次數")
        lbl_title2.setStyleSheet("color: #e8f4f8; font-size: 14px; font-weight: 600;")
        
        lbl_desc2 = QLabel(
            "Maximum number of execution attempts when failures occur.\n"
            "當 Action Server 執行失敗時，自動重試的最大嘗試次數。"
        )
        lbl_desc2.setStyleSheet("color: #7fb8cc; font-size: 11px;")
        lbl_desc2.setWordWrap(True)

        text2_layout.addWidget(lbl_title2)
        text2_layout.addWidget(lbl_desc2)

        # QLineEdit
        self.txt_max_retry = QLineEdit()
        self.txt_max_retry.setValidator(QIntValidator(1, 99, self))
        self.txt_max_retry.setFixedWidth(60)
        self.txt_max_retry.setAlignment(Qt.AlignCenter)
        self.txt_max_retry.setStyleSheet("""
            QLineEdit {
                background-color: #0e3a4a;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 4px;
                font-size: 13px;
                font-weight: bold;
            }
            QLineEdit:focus {
                border: 1px solid #2acaea;
            }
        """)

        # Get initial value
        initial_max_retry = 3
        if self.ros_context and hasattr(self.ros_context, "action_server_manager"):
            initial_max_retry = self.ros_context.action_server_manager.max_retry_count
        self.txt_max_retry.setText(str(initial_max_retry))
        self.txt_max_retry.editingFinished.connect(self.on_max_retry_changed)

        row2_layout.addLayout(text2_layout, 1)
        row2_layout.addWidget(self.txt_max_retry, 0, Qt.AlignVCenter)

        card_layout.addLayout(row2_layout)

        # Separator
        separator2 = QFrame()
        separator2.setFrameShape(QFrame.HLine)
        separator2.setStyleSheet("background-color: #133a4c; max-height: 1px; border: none;")
        card_layout.addWidget(separator2)

        # Row 3: Log Timeout Command
        row3_layout = QHBoxLayout()
        row3_layout.setContentsMargins(0, 5, 0, 5)
        row3_layout.setSpacing(15)

        text3_layout = QVBoxLayout()
        text3_layout.setSpacing(4)

        lbl_title3 = QLabel("Log Timeout Command / Log 超時命令")
        lbl_title3.setStyleSheet("color: #e8f4f8; font-size: 14px; font-weight: 600;")

        lbl_desc3 = QLabel(
            "Send a command when no log update is received for the specified number of seconds.\n"
            "當指定秒數內沒有收到新的 Log 更新時，發送命令。"
        )
        lbl_desc3.setStyleSheet("color: #7fb8cc; font-size: 11px;")
        lbl_desc3.setWordWrap(True)

        text3_layout.addWidget(lbl_title3)
        text3_layout.addWidget(lbl_desc3)

        # Controls
        controls3_layout = QHBoxLayout()
        controls3_layout.setSpacing(8)

        # Enable switch
        self.btn_log_timeout = SwitchButton()
        self.btn_log_timeout.setChecked(False)
        self.btn_log_timeout.toggled.connect(self.on_log_timeout_toggled)

        # Timeout seconds
        self.txt_log_timeout = QLineEdit()
        self.txt_log_timeout.setValidator(QDoubleValidator(0.1, 86400.0, 2, self))
        self.txt_log_timeout.setFixedWidth(65)
        self.txt_log_timeout.setAlignment(Qt.AlignCenter)
        self.txt_log_timeout.setText("5.0")

        self.txt_log_timeout.setStyleSheet("""
            QLineEdit {
                background-color: #0e3a4a;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 4px;
                font-size: 13px;
                font-weight: bold;
            }
            QLineEdit:focus {
                border: 1px solid #2acaea;
            }
        """)

        self.txt_log_timeout.editingFinished.connect(self.on_log_timeout_changed)

        lbl_seconds = QLabel("sec")
        lbl_seconds.setStyleSheet("color: #7fb8cc; font-size: 11px;")

        controls3_layout.addWidget(self.btn_log_timeout, 0, Qt.AlignVCenter)
        controls3_layout.addWidget(self.txt_log_timeout, 0, Qt.AlignVCenter)
        controls3_layout.addWidget(lbl_seconds, 0, Qt.AlignVCenter)

        text3_layout.addLayout(controls3_layout)
        row3_layout.addLayout(text3_layout, 1)

        card_layout.addLayout(row3_layout)
        card_layout.addStretch() # Push items to top

        main_layout.addWidget(card, 1)
        self.content_layout.addLayout(main_layout)

    # ---------------------------------------------------------
    # JSON Config Storage
    # ---------------------------------------------------------
    def _load_cmd_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._sim_cmd = data.get("sim_cmd", self._sim_cmd)
                    self._real_cmd = data.get("real_cmd", self._real_cmd)
            except Exception as e:
                print(f"Failed to load cmd_config.json: {e}")

    def _save_cmd_config(self):
        try:
            data = {
                "sim_cmd": self._sim_cmd,
                "real_cmd": self._real_cmd
            }
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"Failed to save cmd_config.json: {e}")

    # ---------------------------------------------------------
    # Mode & Terminal Handlers
    # ---------------------------------------------------------
    def _on_mode_toggled(self, checked):
        if checked:
            self.lbl_mode_status.setText("REAL")
            self.lbl_mode_status.setStyleSheet("color: #ff6b6b; font-size: 14px; font-weight: bold;")
        else:
            self.lbl_mode_status.setText("SIM")
            self.lbl_mode_status.setStyleSheet("color: #2acaea; font-size: 14px; font-weight: bold;")

    def _open_cmd_dialog(self):
        dialog = CommandConfigDialog(self._sim_cmd, self._real_cmd, self)
        if dialog.exec() == QDialog.Accepted:
            self._sim_cmd, self._real_cmd = dialog.get_commands()
            self._save_cmd_config()  # 編輯成功後寫入 JSON 儲存

    def _run_command_in_terminal(self):
        cmd = self._real_cmd if self.btn_mode_switch.isChecked() else self._sim_cmd
        if not cmd:
            return

        system_name = platform.system()
        if system_name == "Linux":
            try:
                # 加上 -fa monospace 防止特定字型缺少的報錯
                subprocess.Popen(["gnome-terminal", "--", "bash", "-c", f"{cmd}; exec bash"])
            except FileNotFoundError:
                try:
                    subprocess.Popen(["xterm", "-fa", "monospace", "-fs", "12", "-hold", "-e", f"{cmd}; exec bash"])
                except FileNotFoundError:
                    subprocess.Popen(["bash", "-c", f"{cmd}"])
        elif system_name == "Windows":
            subprocess.Popen(f'start cmd /k "{cmd}"', shell=True)
        elif system_name == "Darwin": # macOS
            subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{cmd}"'])

    def set_controller_status(self, connected: bool):
        if connected:
            self.lbl_controller_status.setText("● Controller connected")
            self.lbl_controller_status.setStyleSheet("color: #00ffaa; font-size: 13px; font-weight: bold;")
        else:
            self.lbl_controller_status.setText("● Waiting for controller...")
            self.lbl_controller_status.setStyleSheet("color: #f0ad4e; font-size: 13px; font-weight: bold;")

    # ---------------------------------------------------------
    # Original Handlers
    # ---------------------------------------------------------
    def on_retry_toggled(self, checked):
        if self.ros_context and hasattr(self.ros_context, "action_server_manager"):
            self.ros_context.action_server_manager.set_retry_on_failure(checked)

    def on_max_retry_changed(self):
        val_str = self.txt_max_retry.text()
        try:
            val = int(val_str)
            if val < 1:
                val = 1
                self.txt_max_retry.setText("1")
        except ValueError:
            val = 3
            self.txt_max_retry.setText("3")
            
        if self.ros_context and hasattr(self.ros_context, "action_server_manager"):
            self.ros_context.action_server_manager.set_max_retry_count(val)
    
    def on_log_timeout_toggled(self, checked):
        """Enable or disable log timeout monitoring."""
        if checked:
            self._last_log_time = None
            self._log_timeout_triggered = False

            self._connect_log_updated()
            self._log_timeout_timer.start()
        else:
            self._log_timeout_timer.stop()
            self._disconnect_log_updated()
            self._last_log_time = None
            self._log_timeout_triggered = False

    def on_log_timeout_changed(self):
        """Validate timeout value."""
        try:
            value = float(self.txt_log_timeout.text())
            if value <= 0:
                raise ValueError
        except (ValueError, TypeError):
            self.txt_log_timeout.setText("5.0")

    def _connect_log_updated(self):
        """Connect action_logger.log_updated signal."""
        if not self.ros_context:
            return

        action_logger = getattr(self.ros_context, "action_logger", None)
        if action_logger is None:
            return

        signal = getattr(action_logger, "log_updated", None)
        if signal is None:
            return

        if getattr(self, "_log_signal_connected", False):
            return

        signal.connect(self._on_log_updated)
        self._log_signal_connected = True

    def _disconnect_log_updated(self):
        """Disconnect action_logger.log_updated signal."""
        if not getattr(self, "_log_signal_connected", False):
            return

        if not self.ros_context:
            self._log_signal_connected = False
            return

        action_logger = getattr(self.ros_context, "action_logger", None)
        if action_logger is None:
            self._log_signal_connected = False
            return

        signal = getattr(action_logger, "log_updated", None)
        if signal is None:
            self._log_signal_connected = False
            return

        try:
            signal.disconnect(self._on_log_updated)
        except (TypeError, RuntimeError):
            pass

        self._log_signal_connected = False

    def _on_log_updated(self, *args, **kwargs):
        """Called whenever a new log is received."""
        self._last_log_time = time.monotonic()
        self._log_timeout_triggered = False

    def _check_log_timeout(self):
        """Check whether log update has timed out."""
        if not self.btn_log_timeout.isChecked():
            return

        try:
            timeout = float(self.txt_log_timeout.text())
        except (ValueError, TypeError):
            return

        if timeout <= 0:
            return

        if self._last_log_time is None:
            return

        elapsed = time.monotonic() - self._last_log_time

        if elapsed >= timeout and not self._log_timeout_triggered:
            self._log_timeout_triggered = True
            self._send_log_timeout_command()

    def _send_log_timeout_command(self):
        """Send command after log timeout."""
        print("Trigger idle action")
        if self.ros_context and hasattr(self.ros_context, "action_server_manager"):
            self.ros_context.action_server_manager.trigger_timeout_action(order=12)