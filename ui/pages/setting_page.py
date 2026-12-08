"""Setting page – application settings."""
import subprocess
import platform
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QSizePolicy, QAbstractButton, QLineEdit,
    QPushButton, QDialog, QDialogButtonBox, QComboBox, QFormLayout, QGridLayout, QScrollArea
)
from PySide6.QtCore import Qt, QSize, QPointF, Property, QPropertyAnimation, QEasingCurve, QRect, QTimer
from PySide6.QtGui import QPainter, QColor, QIntValidator, QDoubleValidator
from .base_page import BasePage
from ..launch_config import (
    PATH_KEYS, LaunchDefinition, LaunchSelection, build_command,
    load_definition, load_selection, save_selection,
)
import time

INPUT_STYLE = """
    QLineEdit, QComboBox {
        background-color: #0e3a4a;
        color: #e8f4f8;
        border: 1px solid #1a6a7a;
        border-radius: 4px;
        padding: 2px 6px;
        min-height: 22px;
        font-size: 13px;
    }
    QLineEdit:focus, QComboBox:focus {
        border: 1px solid #2acaea;
    }
    /* 全域 `*` 把文字設成淺色，但下拉清單的背景仍是系統預設的淺色，需明確指定 */
    QComboBox QAbstractItemView {
        background-color: #0e3a4a;
        color: #e8f4f8;
        border: 1px solid #1a6a7a;
        selection-background-color: #1a9a8a;
        selection-color: #ffffff;
        outline: none;
    }
"""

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


class LaunchPathsDialog(QDialog):
    """編輯本機的 setup 檔 / package / launch 檔；留空代表沿用 config/launch_config.json 的值。"""

    _LABELS = {
        "setup_file": "Setup file",
        "package": "Package",
        "launch_file": "Launch file",
    }

    def __init__(self, definition: LaunchDefinition, overrides: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Launch Paths / 編輯啟動路徑")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        hint = QLabel("Leave empty to use the value from config/launch_config.json.\n"
                      "留空則使用 config/launch_config.json 的預設值。")
        hint.setStyleSheet("color: #7fb8cc; font-size: 11px;")
        layout.addWidget(hint)

        form = QFormLayout()
        self._edits = {}
        for key in PATH_KEYS:
            edit = QLineEdit(overrides.get(key, ""))
            edit.setPlaceholderText(getattr(definition, key))
            form.addRow(self._LABELS[key], edit)
            self._edits[key] = edit
        layout.addLayout(form)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults
        )
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        btn_box.button(QDialogButtonBox.RestoreDefaults).clicked.connect(
            lambda: [edit.clear() for edit in self._edits.values()]
        )
        layout.addWidget(btn_box)

    def get_overrides(self) -> dict:
        return {k: e.text().strip() for k, e in self._edits.items() if e.text().strip()}


class SettingPage(BasePage):

    def __init__(self, ros_context=None, parent=None):
        super().__init__("Setting", parent)
        self.ros_context = ros_context
        
        # ---------------------------------------------------------
        # Launch 設定：參數定義（版控）+ 本機選擇
        # ---------------------------------------------------------
        self._launch_selection = load_selection()
        self._launch_error = None
        try:
            self._launch_def = load_definition()
        except ValueError as e:
            # 定義檔有誤時仍讓頁面正常顯示，只停用啟動功能並顯示錯誤
            print(f"[SettingPage] Invalid launch config: {e}")
            self._launch_def = LaunchDefinition("", "", "", [])
            self._launch_error = str(e)
        # 參數名稱 -> (ParamSpec, 控制項)
        self._param_widgets = {}
        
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

        self._build_launch_section(card_layout)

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

        # 設定項目增加後可能超出視窗高度，以卷軸包住 card；
        # widgetResizable 讓內容較少時 card 仍撐滿可視區域，維持原本外觀
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea#settingsScroll { background: transparent; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(card)

        main_layout.addWidget(scroll, 1)
        self.content_layout.addLayout(main_layout)

    # ---------------------------------------------------------
    # Launch Section UI
    # ---------------------------------------------------------
    def _build_launch_section(self, card_layout):
        # ---- Top Bar: Mode Switcher & Edit Paths Button ----
        top_bar_layout = QHBoxLayout()

        lbl_mode_title = QLabel("Execution Mode / 執行模式:")
        lbl_mode_title.setStyleSheet("color: #e8f4f8; font-size: 14px; font-weight: bold;")

        self.btn_mode_switch = SwitchButton()
        self.lbl_mode_status = QLabel()

        self.btn_config_cmd = QPushButton("⚙️ Edit Launch Paths")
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
        self.btn_config_cmd.clicked.connect(self._open_paths_dialog)

        top_bar_layout.addWidget(lbl_mode_title)
        top_bar_layout.addWidget(self.btn_mode_switch)
        top_bar_layout.addWidget(self.lbl_mode_status)
        top_bar_layout.addStretch()
        top_bar_layout.addWidget(self.btn_config_cmd)
        card_layout.addLayout(top_bar_layout)

        # ---- Launch 參數：依定義檔動態產生 ----
        params_grid = QGridLayout()
        params_grid.setHorizontalSpacing(12)
        params_grid.setVerticalSpacing(8)
        params_grid.setColumnStretch(1, 1)

        for row, spec in enumerate(self._launch_def.params):
            lbl = QLabel(spec.name)
            lbl.setStyleSheet("color: #7fb8cc; font-size: 13px; font-weight: 600;")
            if spec.type == "bool":
                widget = SwitchButton()
                widget.toggled.connect(lambda checked, s=spec: self._on_param_changed(s, checked))
                params_grid.addWidget(widget, row, 1, Qt.AlignLeft | Qt.AlignVCenter)
            else:
                widget = QComboBox()
                widget.setStyleSheet(INPUT_STYLE)
                widget.setMinimumWidth(180)
                widget.currentTextChanged.connect(lambda text, s=spec: self._on_param_changed(s, text))
                params_grid.addWidget(widget, row, 1, Qt.AlignLeft | Qt.AlignVCenter)
            params_grid.addWidget(lbl, row, 0)
            self._param_widgets[spec.name] = (spec, widget)

        extra_row = len(self._launch_def.params)
        lbl_extra = QLabel("Extra args")
        lbl_extra.setStyleSheet("color: #7fb8cc; font-size: 13px; font-weight: 600;")
        self.txt_extra_args = QLineEdit(
            self._launch_selection.effective_extra_args(self._launch_def)
        )
        self.txt_extra_args.setStyleSheet(INPUT_STYLE)
        self.txt_extra_args.setPlaceholderText("e.g. key:=value other_key:=value")
        self.txt_extra_args.textChanged.connect(self._on_extra_args_edited)
        self.txt_extra_args.editingFinished.connect(
            lambda: save_selection(self._launch_selection)
        )
        params_grid.addWidget(lbl_extra, extra_row, 0)
        params_grid.addWidget(self.txt_extra_args, extra_row, 1)

        card_layout.addLayout(params_grid)

        # ---- 指令預覽 ----
        self.lbl_command_preview = QLabel()
        self.lbl_command_preview.setWordWrap(True)
        self.lbl_command_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_command_preview.setStyleSheet("""
            background-color: #0e3a4a;
            color: #2acaea;
            border: 1px solid #1a6a7a;
            border-radius: 4px;
            padding: 6px 8px;
            font-family: Consolas, Monaco, monospace;
            font-size: 12px;
        """)
        card_layout.addWidget(self.lbl_command_preview)

        # ---- Execute Command Button (Opens Terminal) ----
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
            QPushButton:disabled {
                background-color: #0e3a4a;
                color: #7fb8cc;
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

        # 先還原上次的模式再接上訊號，避免初始化時觸發存檔
        self.btn_mode_switch.setChecked(self._launch_selection.mode == "real")
        self.btn_mode_switch.toggled.connect(self._on_mode_toggled)
        self._apply_mode()

        if self._launch_error:
            for widget in (self.btn_mode_switch, self.btn_config_cmd,
                           self.txt_extra_args, self.btn_run_terminal):
                widget.setEnabled(False)
            self.lbl_command_preview.setStyleSheet(
                self.lbl_command_preview.styleSheet() + "color: #ff6b6b;"
            )
            self.lbl_command_preview.setText(f"Launch config error: {self._launch_error}")

    def _apply_mode(self):
        """依目前模式更新標籤與各參數控制項（mode-dependent 參數的可選值會跟著換）。"""
        mode = self._launch_selection.mode
        if mode == "real":
            self.lbl_mode_status.setText("REAL")
            self.lbl_mode_status.setStyleSheet("color: #ff6b6b; font-size: 14px; font-weight: bold;")
        else:
            self.lbl_mode_status.setText("SIM")
            self.lbl_mode_status.setStyleSheet("color: #2acaea; font-size: 14px; font-weight: bold;")

        for spec, widget in self._param_widgets.values():
            value = self._launch_selection.get_value(spec)
            # 重建選項時暫停訊號，避免中間狀態被當成使用者的選擇寫回
            widget.blockSignals(True)
            if spec.type == "bool":
                widget.setChecked(value)
            else:
                widget.clear()
                widget.addItems(spec.options_for(mode))
                widget.setCurrentText(value)
            widget.blockSignals(False)

        self._update_command_preview()

    def _update_command_preview(self):
        if self._launch_error:
            return
        self.lbl_command_preview.setText(self._current_command())

    def _current_command(self) -> str:
        return build_command(self._launch_def, self._launch_selection)

    # ---------------------------------------------------------
    # Mode & Terminal Handlers
    # ---------------------------------------------------------
    def _on_mode_toggled(self, checked):
        self._launch_selection.mode = "real" if checked else "sim"
        self._apply_mode()
        save_selection(self._launch_selection)

    def _on_param_changed(self, spec, value):
        self._launch_selection.set_value(spec, value)
        self._update_command_preview()
        save_selection(self._launch_selection)

    def _on_extra_args_edited(self, text):
        # 與定義檔相同時記為 None，之後定義檔的預設值更新才會套用到這台機器
        self._launch_selection.extra_args = (
            None if text == self._launch_def.extra_args else text
        )
        self._update_command_preview()

    def _open_paths_dialog(self):
        dialog = LaunchPathsDialog(self._launch_def, self._launch_selection.path_overrides, self)
        if dialog.exec() == QDialog.Accepted:
            self._launch_selection.path_overrides = dialog.get_overrides()
            self._update_command_preview()
            save_selection(self._launch_selection)

    def _run_command_in_terminal(self):
        if self._launch_error:
            return
        cmd = self._current_command()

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