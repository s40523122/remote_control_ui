from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
    QFrame, QSlider, QLineEdit, QButtonGroup, QStackedWidget,
    QPlainTextEdit
)
from PySide6.QtCore import Qt, Signal, QTimer
from .base_page import BasePage
#from robot_description_parser import RobotDescriptionParser
from src.motion_controller import MotionController
import rclpy
import math

# 關節數值的畫面更新頻率（Hz）。關節快取由 ROS 執行緒高頻寫入，UI 只以此頻率拉取並重繪，
# 避免 /joint_states 的每則訊息都觸發重繪（Orin 等效能較弱的平台上會明顯卡頓）。
JOINT_DISPLAY_RATE_HZ = 30

class JointControlWidget(QWidget):
    def __init__(self, name, min_val, max_val, index, controller: MotionController = None, parent=None):
        """
        Args:
            controller: 注入的運動控制器。按下 + / - 時會呼叫
                        controller.joint_plus(name, target_deg, duration) /
                        controller.joint_minus(name, target_deg, duration)。
                        若未傳入則按鈕無動作（方便 UI 獨立預覽）。
        """
        super().__init__(parent)
        self.name = name
        self.index = index
        self._controller = controller

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 8)
        main_layout.setSpacing(10)
        
        # Left side: VBox for Name+Value and Slider
        left_layout = QVBoxLayout()
        left_layout.setSpacing(0)
        
        # Top row
        top_row = QHBoxLayout()
        self.name_lbl = QLabel(name)
        self.name_lbl.setStyleSheet("color: white; font-weight: bold; font-size: 11px;")
        
        self.val_lbl = QLabel("0")
        self.val_lbl.setAlignment(Qt.AlignCenter)
        self.val_lbl.setStyleSheet("background-color: #407590; color: white; font-weight: bold; border-radius: 2px; min-width: 25px; padding: 2px;")
        
        top_row.addWidget(self.name_lbl)
        top_row.addStretch()
        top_row.addWidget(self.val_lbl)
        
        # Bottom row (slider)
        bot_row = QHBoxLayout()
        bot_row.setSpacing(5)
        
        min_lbl = QLabel(str(min_val))
        min_lbl.setStyleSheet("color: #7fb8cc; font-size: 8px;")
        
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setMinimum(int(min_val * 100))
        self.slider.setMaximum(int(max_val * 100))
        self.slider.setValue(0)
        self.slider.setStyleSheet("""
            QSlider {
                min-height: 12px;
            }
            QSlider::groove:horizontal {
                background: #555;
                height: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #4bb5e8;
            }
            QSlider::handle:horizontal {
                background: #a0c0d0;
                width: 6px;
                margin: -4px 0;
            }
        """)
        
        max_lbl = QLabel(str(max_val))
        max_lbl.setStyleSheet("color: #7fb8cc; font-size: 8px;")
        
        bot_row.addWidget(min_lbl)
        bot_row.addWidget(self.slider)
        bot_row.addWidget(max_lbl)
        
        left_layout.addLayout(top_row)
        left_layout.addLayout(bot_row)
        
        # Right side: +, - buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(5)
        
        plus_btn = QPushButton("+")
        minus_btn = QPushButton("-")
        btn_style = """
            QPushButton {
                background-color: transparent;
                border: 1px solid #4bb5e8;
                color: #4bb5e8;
                font-size: 16px;
                font-weight: bold;
                border-radius: 4px;
                min-width: 22px;
                max-width: 22px;
                min-height: 22px;
                max-height: 22px;
                padding-bottom: 2px;
            }
            QPushButton:pressed {
                background-color: #4bb5e8;
                color: white;
            }
        """
        plus_btn.setStyleSheet(btn_style)
        minus_btn.setStyleSheet(btn_style)

        # --- 事件綁定（透過 controller 解耦）---
        # 從 ControlPage 讀取 step 與目前選中的 group_name
        def _get_context():
            page = self._find_control_page()
            step = 1.0
            group = ""
            if page:
                try:
                    step = float(page.step_val.text())
                except ValueError:
                    pass
                group = page.current_group
            return group, step

        if self._controller:
            plus_btn.clicked.connect(
                lambda: self._send_command(1)
            )
            minus_btn.clicked.connect(
                lambda: self._send_command(-1)
            )
        
        btn_layout.addWidget(plus_btn)
        btn_layout.addWidget(minus_btn)
        
        main_layout.addLayout(left_layout, 1)
        main_layout.addLayout(btn_layout)

    def update_value(self, value_rad):
        """
        供外部調用，用來更新拉桿與數值標籤。
        value_rad: float (機器人回傳的真實關節弧度)
        """
        # 轉換為角度
        value_deg = math.degrees(value_rad)

        # 1. 更新文字顯示 (取小數點後兩位)；文字相同時不重設，避免 QLabel 觸發重新排版
        text = f"{value_deg:.2f}"
        if text != self.val_lbl.text():
            self.val_lbl.setText(text)

        # 2. 更新 Slider（setValue 在值相同時本身就不會重繪）
        self.slider.blockSignals(True)
        self.slider.setValue(int(value_deg * 100))
        self.slider.blockSignals(False)

    def clear_value(self):
        """尚未收到關節值時顯示 --，避免把預設的 0 誤認為實際角度。"""
        self.val_lbl.setText("--")
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)

    def _send_command(self, direction):
        page = self._find_control_page()
        if not page or not self._controller: return

        try:
            step = float(page.step_val.text())
            duration = float(page.run_val.text())
        except ValueError:
            page.add_log("Invalid step or running time value", "#ff4444")
            return
        if step <= 0 or duration <= 0:
            page.add_log("Step and running time must be positive", "#ff4444")
            return

        # 只控制被按下的關節；尚未收到狀態時不送出，避免以 0.0 為基準把關節拉走
        curr_pos_rad = page.ros.robot_info_manager.get_joint(self.name)
        if curr_pos_rad is None:
            page.add_log(f"Joint {self.name} state not received yet", "#ff4444")
            return

        target_pos_deg = math.degrees(curr_pos_rad) + step * direction

        # 呼叫控制器 (其內部會將角度轉回弧度發送)
        if direction == 1:
            self._controller.joint_plus(self.name, target_pos_deg, duration)
        else:
            self._controller.joint_minus(self.name, target_pos_deg, duration)

    def _find_control_page(self):
        """向上遍歷 parent 找到 ControlPage 以讀取 step_val。"""
        widget = self.parent()
        while widget is not None:
            if isinstance(widget, ControlPage):
                return widget
            widget = widget.parent()
        return None


class TCPControlWidget(QWidget):
    """TCP 單軸的 +/- 列；按下時交給 ControlPage.send_tcp_step 處理。"""

    def __init__(self, name, axis, parent=None):
        """
        Args:
            name: 顯示名稱（Tx、Ty、Tz、R、P、Y、E）
            axis: tcp_jog 的 axis 編號（0 Tx … 6 E）
        """
        super().__init__(parent)
        self.axis = axis
        self._offset = 0.0

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 5, 0, 5)

        name_lbl = QLabel(name)
        name_lbl.setStyleSheet("color: white; font-weight: bold; font-size: 14px; min-width: 60px;")

        # 自 reference 重置後，這個軸已成功走過的累計量（mm / deg）
        self.val_lbl = QLabel("0")
        self.val_lbl.setAlignment(Qt.AlignCenter)
        self.val_lbl.setStyleSheet("background-color: #407590; color: white; font-weight: bold; border-radius: 2px; min-width: 40px; padding: 4px;")

        self.plus_btn = QPushButton("+")
        self.minus_btn = QPushButton("-")
        btn_style = """
            QPushButton {
                background-color: transparent;
                border: 1px solid #4bb5e8;
                color: #4bb5e8;
                font-size: 18px;
                font-weight: bold;
                border-radius: 4px;
                min-width: 28px;
                max-width: 28px;
                min-height: 28px;
                max-height: 28px;
                padding-bottom: 2px;
            }
            QPushButton:pressed {
                background-color: #4bb5e8;
                color: white;
            }
            QPushButton:disabled {
                border-color: #555;
                color: #555;
            }
        """
        self.plus_btn.setStyleSheet(btn_style)
        self.minus_btn.setStyleSheet(btn_style)

        self.plus_btn.clicked.connect(lambda: self._send_command(1))
        self.minus_btn.clicked.connect(lambda: self._send_command(-1))

        main_layout.addWidget(name_lbl)
        main_layout.addStretch()
        main_layout.addWidget(self.val_lbl)
        main_layout.addSpacing(20)
        main_layout.addWidget(self.plus_btn)
        main_layout.addWidget(self.minus_btn)

    def add_offset(self, value):
        self._offset += value
        self.val_lbl.setText(f"{self._offset:g}")

    def reset_offset(self):
        self._offset = 0.0
        self.val_lbl.setText("0")

    def set_buttons_enabled(self, enabled):
        self.plus_btn.setEnabled(enabled)
        self.minus_btn.setEnabled(enabled)

    def _send_command(self, direction):
        page = self._find_control_page()
        if page:
            page.send_tcp_step(self, direction)

    def _find_control_page(self):
        """向上遍歷 parent 找到 ControlPage。"""
        widget = self.parent()
        while widget is not None:
            if isinstance(widget, ControlPage):
                return widget
            widget = widget.parent()
        return None


class ControlPage(BasePage):
    # 信號參數：(訊息內容, 顏色)
    log_signal = Signal(str, str)
    # TCP 單步結束（ROS executor thread → UI thread）：是否成功
    tcp_done_signal = Signal(bool)
    # SwitchMode 結果由 executor 執行緒回呼，經此信號轉回 GUI 執行緒：(要切換到的狀態, 是否成功)
    shadow_teach_done_signal = Signal(bool, bool)

    # TCP 軸：(顯示名稱, tcp_jog axis, 是否為平移軸)；平移軸 step 單位 mm，旋轉軸 deg
    TCP_AXES = (
        ("Tx", 0, True), ("Ty", 1, True), ("Tz", 2, True),
        ("R", 3, False), ("P", 4, False), ("Y", 5, False),
        ("E", 6, False),
    )

    def __init__(self, ros_context, parent=None):
        # We don't want the default BasePage title since our panels have their own titles
        super().__init__("", parent)

        self.ros = ros_context
        
        #self.ros2_node = RobotDescriptionParser()
        
        self.groups = []
        # 目前顯示中 group 的關節元件
        self.joint_widgets: dict[str, JointControlWidget] = {}
        # 各 group 的關節面板只在第一次顯示時建立，之後切換只換 QStackedWidget 的頁面；
        # 每次重建元件在 Orin 上需數十 ms。{group: (panel, {joint: widget})}
        self._joint_panels: dict[str, tuple[QWidget, dict[str, JointControlWidget]]] = {}
        # 最後一次套用到畫面的關節快取版本
        self._joint_revision = -1

        # try:
        #     while rclpy.ok():
        #         rclpy.spin_once(self.ros2_node, timeout_sec=1.0)
        #         if self.ros2_node.urdf_xml and self.ros2_node.srdf_xml:
        #             # 範例功能呼叫
        #             self.groups = self.ros2_node.get_all_groups()
        #             self.ros2_node.get_logger().info(f"所有群組: {self.groups}")

        #             # if self.groups:
        #             #     test_group = self.groups[0]
        #             #     limits = self.ros2_node.get_group_joints_with_limits(self.current_group, True)
        #             #     ros2_node.get_logger().info(f"群組 '{test_group}' 的關節極限: {limits}")
                    
        #             break # 測試完成後退出
        # except KeyboardInterrupt:
        #     pass

        self.groups = self.ros.robot_info_manager.get_all_groups()
        self.ros.get_logger().info(f"所有群組: {self.groups}")

        # 串接信號：當 log_signal 被 emit 時，執行 add_log
        self.log_signal.connect(self.add_log)
        self.tcp_done_signal.connect(self._on_tcp_step_done)
        self.shadow_teach_done_signal.connect(self._on_shadow_teach_switched)

        # 注入 ROS2 客戶端與信號發送函式
        self._controller = MotionController(
            log_callback=self.log_signal.emit,
            choreo_client=self.ros.choreo_manager,
            ik_client=self.ros.arm_ik_client,
            teach_client=self.ros.robot_info_manager,
        )
        self.tcp_widgets: list[TCPControlWidget] = []
        # 執行中的 TCP 單步：(widget, 顯示用增量)
        self._pending_tcp_step = None

        #self.groups = ["Right_hand", "Left_hand", "Right_leg", "Left_leg"]
        self.current_group = self.groups[0] if self.groups else "No group found"
        
        # 關節數值以固定頻率拉取；只在頁面可見時執行（見 showEvent / hideEvent）
        self._joint_timer = QTimer(self)
        self._joint_timer.setInterval(int(1000 / JOINT_DISPLAY_RATE_HZ))
        self._joint_timer.timeout.connect(self._poll_joint_state)

        self.ros.robot_info_manager.shadow_teach_changed.connect(self._on_shadow_teach_changed)

        self._build_ui()

    def _build_ui(self):
        # Top split (Left Panel + Right Panel)
        top_layout = QHBoxLayout()
        top_layout.setSpacing(20)
        
        # --- Left Panel ---
        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_panel.setStyleSheet("""
            QFrame#leftPanel {
                background-color: #133a4c;
                border-radius: 6px;
            }
        """)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)
        
        left_title = QLabel("Select Group")
        left_title.setAlignment(Qt.AlignCenter)
        left_title.setStyleSheet("""
            background-color: #a7d0e8;
            color: black;
            font-size: 16px;
            font-weight: 500;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
            padding: 8px;
        """)
        left_layout.addWidget(left_title)
        
        self.group_btn_group = QButtonGroup(self)
        self.group_btn_group.setExclusive(True)
        
        btn_vbox = QVBoxLayout()
        btn_vbox.setSpacing(8)
        btn_vbox.setContentsMargins(15, 15, 15, 15)
        
        for idx, group in enumerate(self.groups):
            btn = QPushButton(group)
            btn.setCheckable(True)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #5ab1ce;
                    border: 1px solid #2d6b88;
                    border-radius: 4px;
                    padding: 8px;
                    font-size: 14px;
                }
                QPushButton:checked {
                    background-color: #4ab8da;
                    color: #103040;
                    border: none;
                }
            """)
            self.group_btn_group.addButton(btn, idx)
            btn_vbox.addWidget(btn)
            if idx == 0:
                btn.setChecked(True)
                
        self.group_btn_group.idClicked.connect(self._on_group_selected)
        
        btn_vbox.addStretch()
        left_layout.addLayout(btn_vbox)
        
        # --- Right Panel ---
        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_panel.setStyleSheet("""
            QFrame#rightPanel {
                background-color: #133a4c;
                border-radius: 6px;
            }
        """)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        
        self.right_title = QLabel(self.current_group)
        self.right_title.setAlignment(Qt.AlignCenter)
        self.right_title.setStyleSheet("""
            background-color: #a7d0e8;
            color: black;
            font-size: 16px;
            font-weight: 500;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
            padding: 8px;
        """)
        right_layout.addWidget(self.right_title)
        
        # Container for content
        content_container = QWidget()
        content_vbox = QVBoxLayout(content_container)
        content_vbox.setContentsMargins(15, 10, 15, 10)
        
        # Stacked Widget for Joint / TCP
        self.right_stack = QStackedWidget()
        
        # Joint Page：每個 group 一頁，由 _show_joint_panel 按需建立
        self.joint_page = QStackedWidget()
        self.right_stack.addWidget(self.joint_page)
        
        # TCP Page
        self.tcp_page = QWidget()
        self.tcp_layout = QVBoxLayout(self.tcp_page)
        self.tcp_layout.setSpacing(5)
        self.tcp_layout.setContentsMargins(0, 0, 0, 0)
        for name, axis, _ in self.TCP_AXES:
            w = TCPControlWidget(name, axis)
            self.tcp_layout.addWidget(w)
            self.tcp_widgets.append(w)

        self.tcp_layout.addStretch()
        self.right_stack.addWidget(self.tcp_page)
        
        content_vbox.addWidget(self.right_stack)
        
        # Toggle buttons
        toggle_layout = QHBoxLayout()
        toggle_layout.setAlignment(Qt.AlignCenter)
        toggle_layout.setSpacing(0)
        
        self.mode_btn_group = QButtonGroup(self)
        self.mode_btn_group.setExclusive(True)
        
        self.joint_btn = QPushButton("Joint")
        self.tcp_btn = QPushButton("TCP")
        
        for i, btn in enumerate([self.joint_btn, self.tcp_btn]):
            btn.setCheckable(True)
            btn.setFixedSize(50, 26)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #5ab1ce;
                    border: 1px solid #2d6b88;
                    font-size: 12px;
                }
                QPushButton:checked {
                    background-color: #2d6b88;
                    color: white;
                }
            """)
            self.mode_btn_group.addButton(btn, i)
            toggle_layout.addWidget(btn)
            
        self.joint_btn.setChecked(True)
        self.mode_btn_group.idClicked.connect(self._on_mode_selected)
        
        content_vbox.addLayout(toggle_layout)
        
        right_layout.addWidget(content_container)
        
        # Setup proportions (Left panel narrower than Right panel if needed, or equal)
        top_layout.addWidget(left_panel, 1)
        top_layout.addWidget(right_panel, 1)
        
        self.content_layout.addLayout(top_layout, 1)
        
        # --- Bottom Panel ---
        bottom_panel = QFrame()
        bottom_panel.setObjectName("bottomPanel")
        bottom_panel.setStyleSheet("""
            QFrame#bottomPanel {
                background-color: #0b5e6b;
                border: 1px solid #133a4c;
            }
        """)
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(15, 8, 15, 8)
        
        step_lbl = QLabel("Step(mm/deg)")
        step_lbl.setStyleSheet("color: white; font-weight: bold; font-size: 14px;")
        
        self.step_val = QLineEdit("5")
        input_style = """
            QLineEdit {
                background-color: #00ffaa;
                color: black;
                font-weight: bold;
                font-size: 14px;
                border: none;
                padding: 4px;
                max-width: 50px;
            }
        """
        self.step_val.setStyleSheet(input_style)
        self.step_val.setAlignment(Qt.AlignCenter)
        
        run_lbl = QLabel("Running time")
        run_lbl.setStyleSheet("color: white; font-weight: bold; font-size: 14px;")
        
        self.run_val = QLineEdit("5")
        self.run_val.setStyleSheet(input_style)
        self.run_val.setAlignment(Qt.AlignCenter)
        
        bottom_layout.addWidget(step_lbl)
        bottom_layout.addWidget(self.step_val)
        bottom_layout.addSpacing(20)
        bottom_layout.addWidget(run_lbl)
        bottom_layout.addWidget(self.run_val)
        bottom_layout.addStretch()

        # 影子示教：切換關節來源為示教 topic（Control 顯示與 Pose 的 Add/Update 皆跟隨）
        self.shadow_teach_btn = QPushButton("Shadow Teach")
        self.shadow_teach_btn.setCheckable(True)
        self.shadow_teach_btn.setChecked(self.ros.robot_info_manager.is_shadow_teach())
        self.shadow_teach_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #5ab1ce;
                border: 1px solid #2d6b88;
                border-radius: 4px;
                font-size: 14px;
                font-weight: bold;
                padding: 4px 12px;
            }
            QPushButton:checked {
                background-color: #ffaa00;
                color: #103040;
                border: none;
            }
        """)
        # 先送 SwitchMode，控制器確認後才切換關節來源
        self.shadow_teach_btn.clicked.connect(self._request_shadow_teach)
        bottom_layout.addWidget(self.shadow_teach_btn)
        
        self.content_layout.addWidget(bottom_panel)
        
        # --- Log Panel ---
        log_panel = QFrame()
        log_panel.setObjectName("logPanel")
        log_panel.setStyleSheet("""
            QFrame#logPanel {
                background-color: #0d2a38;
                border: 1px solid #133a4c;
                border-top: 2px solid #2d6b88;
                border-radius: 4px;
                margin-top: 5px;
            }
        """)
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(10, 5, 10, 10)
        
        log_header = QHBoxLayout()
        log_title = QLabel("System Log")
        log_title.setStyleSheet("color: #7fb8cc; font-weight: bold; font-size: 11px;")
        
        clear_btn = QPushButton("Clear")
        clear_btn.setFixedSize(50, 18)
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a4a5e;
                color: #a7d0e8;
                border-radius: 2px;
                font-size: 9px;
            }
            QPushButton:hover { background-color: #2d6b88; }
        """)
        
        log_header.addWidget(log_title)
        log_header.addStretch()
        log_header.addWidget(clear_btn)
        log_layout.addLayout(log_header)

        self.log_display = QPlainTextEdit()
        self.log_display.setReadOnly(True)
        self.log_display.setStyleSheet("""
            QPlainTextEdit {
                background-color: transparent;
                color: #e0e0e0;
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: 11px;
                border: none;
            }
        """)
        # 自定義捲軸樣式
        self.log_display.verticalScrollBar().setStyleSheet("""
            QScrollBar:vertical {
                background: #0d2a38;
                width: 8px;
            }
            QScrollBar::handle:vertical {
                background: #2d6b88;
                border-radius: 4px;
                min-height: 20px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)
        
        log_layout.addWidget(self.log_display)
        self.content_layout.addWidget(log_panel, 0) # 0 means it won't stretch unnecessarily
        
        clear_btn.clicked.connect(self.log_display.clear)

        # Initialize right panel data
        self._show_joint_panel(self.current_group)
        self.add_log("System initialized and ready.", "#00ffaa")

    def _show_joint_panel(self, group_name):
        """切換到指定 group 的關節面板；第一次顯示時才建立。"""
        if group_name not in self._joint_panels:
            self._joint_panels[group_name] = self._build_joint_panel(group_name)
        panel, widgets = self._joint_panels[group_name]
        self.joint_page.setCurrentWidget(panel)
        self.joint_widgets = widgets

        # 其他 group 隱藏時沒有更新，立即套用快取值；示教 topic 也不是連續發布，不能等下一則訊息
        self._refresh_joint_widgets()

    def _build_joint_panel(self, group_name):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)

        widgets = {}
        for idx, (name, limits) in enumerate(self._get_joints_data(group_name).items()):
            w = JointControlWidget(
                name, limits['lower'], limits['upper'],
                index=idx,  # 傳入 index
                controller=self._controller
            )
            layout.addWidget(w)
            widgets[name] = w
        layout.addStretch()

        self.joint_page.addWidget(panel)
        return panel, widgets

    def _refresh_joint_widgets(self):
        """強制以目前快取重繪（切換 group / 關節來源時使用）。"""
        self._apply_joints(self.ros.robot_info_manager.get_all_joints())

    def _apply_joints(self, joints):
        for name, widget in self.joint_widgets.items():
            value = joints.get(name)
            if value is None:
                widget.clear_value()
            else:
                widget.update_value(value)

    def _get_joints_data(self, group_name):
        limits = {}
        if self.groups:
            #test_group = self.groups[0]
            #limits = self.ros2_node.get_group_joints_with_limits(group_name, True)
            limits = self.ros.robot_info_manager.get_group_joints_with_limits(group_name, True)
            
        return limits

    def _poll_joint_state(self):
        """定頻拉取關節快取；自上次之後沒有新資料就不重繪。"""
        revision, joints = self.ros.robot_info_manager.get_joints_if_changed(self._joint_revision)
        if joints is None:
            return
        self._joint_revision = revision
        self._apply_joints(joints)

    def showEvent(self, event):
        super().showEvent(event)
        # 隱藏期間沒有更新，顯示時先同步一次再開始定頻拉取
        self._joint_revision = -1
        self._poll_joint_state()
        self._joint_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._joint_timer.stop()

    def _request_shadow_teach(self, enabled: bool):
        cm = self.ros.choreo_manager
        mode = cm.teach_mode if enabled else cm.stop_mode
        # 等待結果期間鎖住按鈕，避免連點送出互相衝突的模式
        self.shadow_teach_btn.setEnabled(False)
        cm.switch_mode(
            mode,
            on_done=lambda success, _msg: self.shadow_teach_done_signal.emit(enabled, success),
        )

    def _on_shadow_teach_switched(self, enabled: bool, success: bool):
        self.shadow_teach_btn.setEnabled(True)
        if success:
            self.ros.robot_info_manager.set_shadow_teach(enabled)
            return
        # 控制器未切換成功：按鈕還原為目前實際狀態
        self.add_log(f"Failed to turn shadow teach {'ON' if enabled else 'OFF'}", "#ff4444")
        self.shadow_teach_btn.blockSignals(True)
        self.shadow_teach_btn.setChecked(self.ros.robot_info_manager.is_shadow_teach())
        self.shadow_teach_btn.blockSignals(False)

    def _on_shadow_teach_changed(self, enabled: bool):
        # 來源可能由其他地方切換，保持按鈕狀態同步
        self.shadow_teach_btn.blockSignals(True)
        self.shadow_teach_btn.setChecked(enabled)
        self.shadow_teach_btn.blockSignals(False)
        rim = self.ros.robot_info_manager
        if enabled:
            self.add_log(f"Shadow teach ON: joint source is {rim.shadow_teach_topic}", "#ffaa00")
        else:
            self.add_log(f"Shadow teach OFF: joint source is {rim.joint_states_topic}", "#00ffaa")
        # TCP 參考點以舊來源建立，切換後重設
        self._reset_tcp()
        # 切換時快取已清空，舊來源的數值不再有效
        self._refresh_joint_widgets()

    # def _get_model_info(args=None):
    #     rclpy.init(args=args)
    #     node = RobotDescriptionParser()

    #     # 簡單測試迴圈：等待資料接收後執行一次查詢
    #     try:
    #         while rclpy.ok():
    #             rclpy.spin_once(node, timeout_sec=1.0)
    #             if node.urdf_xml and node.srdf_xml:
    #                 # 範例功能呼叫
    #                 groups = node.get_all_groups()
    #                 node.get_logger().info(f"所有群組: {groups}")

    #                 if groups:
    #                     test_group = groups[0]
    #                     limits = node.get_group_joints_with_limits(test_group, True)
    #                     node.get_logger().info(f"群組 '{test_group}' 的關節極限: {limits}")
                    
    #                 break # 測試完成後退出
    #     except KeyboardInterrupt:
    #         pass

    #     node.destroy_node()
    #     rclpy.shutdown()

    def _on_group_selected(self, btn_id):
        btn = self.group_btn_group.button(btn_id)
        self.current_group = btn.text()
        self.right_title.setText(self.current_group)
        self._show_joint_panel(self.current_group)
        self._reset_tcp()

    def _on_mode_selected(self, btn_id):
        self.right_stack.setCurrentIndex(btn_id)
        # 切到 TCP 分頁時第一步以目前角度為基準（Joint 分頁可能已移動過手臂）
        if self.right_stack.currentWidget() is self.tcp_page:
            self._reset_tcp()

    # ------------------------------------------------------------------ #
    #  TCP 單步
    # ------------------------------------------------------------------ #

    def send_tcp_step(self, widget: TCPControlWidget, direction: int):
        if self._pending_tcp_step is not None:
            self.add_log("TCP step is still running", "#ffaa00")
            return

        try:
            step = float(self.step_val.text())
            duration = float(self.run_val.text())
        except ValueError:
            self.add_log("Invalid step or running time value", "#ff4444")
            return
        if step <= 0 or duration <= 0:
            self.add_log("Step and running time must be positive", "#ff4444")
            return

        is_linear = next(linear for _, axis, linear in self.TCP_AXES if axis == widget.axis)
        # tcp_jog 單位：平移 m、旋轉 rad
        delta = (step / 1000.0 if is_linear else math.radians(step)) * direction

        self._pending_tcp_step = (widget, step * direction)
        self._set_tcp_buttons_enabled(False)
        sent = self._controller.tcp_step(
            self.current_group, widget.axis, delta, duration,
            on_done=self.tcp_done_signal.emit,
        )
        if not sent:
            self._pending_tcp_step = None
            self._set_tcp_buttons_enabled(True)

    def _on_tcp_step_done(self, success: bool):
        pending = self._pending_tcp_step
        self._pending_tcp_step = None
        self._set_tcp_buttons_enabled(True)
        if success and pending is not None:
            widget, display_delta = pending
            widget.add_offset(display_delta)

    def _reset_tcp(self):
        self._controller.reset_tcp_reference()
        for w in self.tcp_widgets:
            w.reset_offset()

    def _set_tcp_buttons_enabled(self, enabled: bool):
        for w in self.tcp_widgets:
            w.set_buttons_enabled(enabled)

    def shutdown(self):
        """這是我們自定義的銷毀/熄火函式"""
        self.add_log("Shutting down resources...")
        print("[ControlPage] 收到熄火指令")
        
        # 資源現在由中央的 RosContext 統一管理，這裡不需要手動關閉執行緒或 rclpy
        print("[ControlPage] 資源釋放完畢")

    def add_log(self, message: str, color: str = "#e0e0e0"):
        """新增一條彩色且帶有時間戳記的 Log 訊息"""
        from datetime import datetime
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        # 使用 HTML 格式化
        html_msg = f'<span style="color: #7fb8cc;">[{timestamp}]</span> '
        html_msg += f'<span style="color: {color};">{message}</span>'
        
        self.log_display.appendHtml(html_msg)
        # 自動捲動到底部
        self.log_display.ensureCursorVisible()
