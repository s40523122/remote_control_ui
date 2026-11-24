import json
import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QLabel, QPushButton, QInputDialog, QMessageBox, QFrame, QAbstractItemView,
    QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QBrush
from .base_page import BasePage

POSES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "poses.json")
ACTIONS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "actions.json")

class ActionPage(BasePage):
    def __init__(self, ros_context=None, parent=None):
        super().__init__("Action", parent)
        self.ros_context = ros_context
        
        # Clear existing layout in content_layout if any
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        # Remove stretch from _root_layout so our layout can fill the screen
        if self._root_layout.count() > 0:
            item = self._root_layout.itemAt(self._root_layout.count() - 1)
            if item.spacerItem():
                self._root_layout.removeItem(item)
                
        self.poses = {}
        self.actions = {}
        self.current_editing_action = None
        self.current_sequence = []
                
        self.stacked_widget = QStackedWidget()
        self.content_layout.addWidget(self.stacked_widget)
        
        self._build_main_view()
        self._build_edit_view()
        
        self.stacked_widget.addWidget(self.main_view)
        self.stacked_widget.addWidget(self.edit_view)
        
        self.load_data()

    def showEvent(self, event):
        super().showEvent(event)
        self.load_data()

    def load_data(self):
        # Load poses
        if os.path.exists(POSES_FILE):
            try:
                with open(POSES_FILE, 'r', encoding='utf-8') as f:
                    self.poses = json.load(f)
            except Exception as e:
                print(f"Error loading poses: {e}")
                self.poses = {}
        else:
            self.poses = {}
            
        # Load actions
        if os.path.exists(ACTIONS_FILE):
            try:
                with open(ACTIONS_FILE, 'r', encoding='utf-8') as f:
                    self.actions = json.load(f)
            except Exception as e:
                print(f"Error loading actions: {e}")
                self.actions = {}
        else:
            self.actions = {}
            
        self.update_action_list()
        self.update_pose_list()

    def save_actions(self):
        try:
            with open(ACTIONS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.actions, f, indent=4)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save actions: {e}")

    # --- UI Building ---
    
    def _create_styled_list_panel(self, title):
        panel = QFrame()
        panel.setStyleSheet("""
            QFrame {
                background-color: #0f3548;
                border-radius: 4px;
            }
        """)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("""
            background-color: #a4c8e1;
            color: black;
            font-size: 16px;
            padding: 8px 12px;
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
        """)
        layout.addWidget(lbl_title)
        
        list_widget = QListWidget()
        list_widget.setStyleSheet("""
            QListWidget {
                background-color: transparent;
                border: none;
                padding: 10px;
                outline: 0;
            }
            QListWidget::item {
                background-color: #0e3a4a;
                color: #7fb8cc;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 10px;
                margin-bottom: 5px;
            }
            QListWidget::item:selected {
                background-color: #4ba3e3;
                color: #ffffff;
                border: 1px solid #4ba3e3;
            }
        """)
        list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(list_widget)
        return panel, list_widget

    def _create_table(self):
        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["Pose", "Dep.", "Time"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        
        table.setStyleSheet("""
            QTableWidget {
                background-color: #0f3548;
                color: white;
                border: none;
                gridline-color: transparent;
            }
            QHeaderView::section {
                background-color: #0b2938;
                color: #2acaea;
                padding: 8px;
                border: none;
                font-weight: bold;
                font-size: 14px;
            }
            QTableWidget::item {
                padding: 5px;
            }
            QTableWidget::item:selected {
                background-color: #2b5536;
            }
        """)
        return table

    def _build_main_view(self):
        self.main_view = QWidget()
        main_layout = QVBoxLayout(self.main_view)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)
        
        top_layout = QHBoxLayout()
        top_layout.setSpacing(15)
        
        # Left Panel: Action List
        self.action_panel, self.action_list_widget = self._create_styled_list_panel("Action List")
        self.action_list_widget.itemSelectionChanged.connect(self.on_action_selected)
        top_layout.addWidget(self.action_panel, 1)
        
        # Right Panel: Action Details Table
        right_panel = QFrame()
        right_panel.setStyleSheet("background-color: #0f3548; border-radius: 4px;")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        
        self.main_table = self._create_table()
        self.main_table.setEditTriggers(QAbstractItemView.NoEditTriggers) # Read-only
        right_layout.addWidget(self.main_table)
        
        top_layout.addWidget(right_panel, 2)
        
        main_layout.addLayout(top_layout, 1)
        
        # Bottom Panel: Buttons
        bottom_panel = QFrame()
        bottom_panel.setStyleSheet("background-color: #0b2938; border-radius: 4px;")
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(20, 15, 20, 15)
        bottom_layout.setSpacing(20)
        
        btn_style = """
            QPushButton {
                background-color: #1b4b5e;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 10px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #24637a; }
            QPushButton:pressed { background-color: #143745; }
        """
        btn_style_play = """
            QPushButton {
                background-color: #d100a3;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 10px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #e600b3; }
            QPushButton:pressed { background-color: #b3008a; }
        """
        btn_style_delete = """
            QPushButton {
                background-color: #8b2500;
                color: #e8f4f8;
                border: 1px solid #7a1a1a;
                border-radius: 4px;
                padding: 10px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #a03010; }
            QPushButton:pressed { background-color: #601800; }
        """
        
        self.btn_add_action = QPushButton("Add New Action")
        self.btn_add_action.setStyleSheet(btn_style)
        self.btn_add_action.clicked.connect(self.on_add_new_action)
        
        self.btn_edit_action = QPushButton("Edit Action")
        self.btn_edit_action.setStyleSheet(btn_style)
        self.btn_edit_action.clicked.connect(self.on_edit_action)

        self.btn_delete_action = QPushButton("Delete Action")
        self.btn_delete_action.setStyleSheet(btn_style_delete)
        self.btn_delete_action.clicked.connect(self.on_delete_action)
        
        self.btn_play = QPushButton("Play")
        self.btn_play.setStyleSheet(btn_style_play)
        self.btn_play.clicked.connect(self.on_play_action)
        
        bottom_layout.addWidget(self.btn_add_action)
        bottom_layout.addWidget(self.btn_edit_action)
        bottom_layout.addWidget(self.btn_delete_action)
        bottom_layout.addWidget(self.btn_play)
        
        main_layout.addWidget(bottom_panel)

    def _build_edit_view(self):
        self.edit_view = QWidget()
        edit_layout = QVBoxLayout(self.edit_view)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        edit_layout.setSpacing(15)
        
        top_layout = QHBoxLayout()
        top_layout.setSpacing(15)
        
        # Left Panel: Pose List
        self.pose_panel, self.pose_list_widget = self._create_styled_list_panel("Pose List")
        top_layout.addWidget(self.pose_panel, 1)
        
        # Middle: Arrow buttons
        mid_layout = QVBoxLayout()
        mid_layout.setAlignment(Qt.AlignCenter)
        mid_layout.setSpacing(20)
        
        btn_arrow_style = """
            QPushButton {
                background-color: transparent;
                color: #2acaea;
                font-size: 36px;
                border: none;
            }
            QPushButton:hover { color: #4ba3e3; }
            QPushButton:pressed { color: #1a6a7a; }
        """
        
        self.btn_add_pose = QPushButton("▶")
        self.btn_add_pose.setStyleSheet(btn_arrow_style)
        self.btn_add_pose.clicked.connect(self.on_add_pose_to_sequence)
        
        self.btn_remove_pose = QPushButton("◀")
        self.btn_remove_pose.setStyleSheet(btn_arrow_style)
        self.btn_remove_pose.clicked.connect(self.on_remove_pose_from_sequence)
        
        mid_layout.addWidget(self.btn_add_pose)
        mid_layout.addWidget(self.btn_remove_pose)
        top_layout.addLayout(mid_layout)
        
        # Right Panel: Action Details Table (Editable)
        right_panel = QFrame()
        right_panel.setStyleSheet("background-color: #0f3548; border-radius: 4px;")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        
        self.edit_table = self._create_table()
        self.edit_table.itemChanged.connect(self.on_edit_table_item_changed)
        right_layout.addWidget(self.edit_table)
        
        top_layout.addWidget(right_panel, 2)
        edit_layout.addLayout(top_layout, 1)
        
        # Bottom Panel: Buttons
        bottom_panel = QFrame()
        bottom_panel.setStyleSheet("background-color: #0b2938; border-radius: 4px;")
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(20, 15, 20, 15)
        bottom_layout.setSpacing(20)
        
        btn_style = """
            QPushButton {
                background-color: #1b4b5e;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 10px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #24637a; }
            QPushButton:pressed { background-color: #143745; }
        """
        btn_style_save = """
            QPushButton {
                background-color: #ffc107;
                color: black;
                border: none;
                border-radius: 4px;
                padding: 10px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #ffca28; }
            QPushButton:pressed { background-color: #ffb300; }
        """
        
        self.btn_move_up = QPushButton("Move UP")
        self.btn_move_up.setStyleSheet(btn_style)
        self.btn_move_up.clicked.connect(self.on_move_up)
        
        self.btn_move_down = QPushButton("Move Down")
        self.btn_move_down.setStyleSheet(btn_style)
        self.btn_move_down.clicked.connect(self.on_move_down)
        
        self.btn_save = QPushButton("Save")
        self.btn_save.setStyleSheet(btn_style_save)
        self.btn_save.clicked.connect(self.on_save_action)
        
        bottom_layout.addWidget(self.btn_move_up)
        bottom_layout.addWidget(self.btn_move_down)
        bottom_layout.addWidget(self.btn_save)
        
        edit_layout.addWidget(bottom_panel)

    # --- Data & UI Updates ---
    
    def update_action_list(self):
        current_selection = self.action_list_widget.selectedItems()
        selected_text = current_selection[0].text() if current_selection else None
        
        self.action_list_widget.clear()
        for action_name in self.actions.keys():
            item = QListWidgetItem(action_name)
            item.setTextAlignment(Qt.AlignCenter)
            self.action_list_widget.addItem(item)
            if selected_text == action_name:
                self.action_list_widget.setCurrentItem(item)
            
    def update_pose_list(self):
        current_selection = self.pose_list_widget.selectedItems()
        selected_text = current_selection[0].text() if current_selection else None
        
        self.pose_list_widget.clear()
        for pose_name in self.poses.keys():
            item = QListWidgetItem(pose_name)
            item.setTextAlignment(Qt.AlignCenter)
            self.pose_list_widget.addItem(item)
            if selected_text == pose_name:
                self.pose_list_widget.setCurrentItem(item)

    def populate_table(self, table, sequence):
        table.blockSignals(True)
        table.setRowCount(0)
        for i, row_data in enumerate(sequence):
            table.insertRow(i)
            
            item_pose = QTableWidgetItem(row_data.get("pose", ""))
            item_pose.setTextAlignment(Qt.AlignCenter)
            item_pose.setFlags(item_pose.flags() & ~Qt.ItemIsEditable) # Read-only
            
            item_dep = QTableWidgetItem(str(row_data.get("dep", "-")))
            item_dep.setTextAlignment(Qt.AlignCenter)
            
            item_time = QTableWidgetItem(str(row_data.get("time", "3")))
            item_time.setTextAlignment(Qt.AlignCenter)
            
            # Match the image's row background
            bg_color = QColor("#18a0a8")
            item_pose.setBackground(bg_color)
            item_dep.setBackground(bg_color)
            item_time.setBackground(bg_color)
            
            table.setItem(i, 0, item_pose)
            table.setItem(i, 1, item_dep)
            table.setItem(i, 2, item_time)
            
        table.blockSignals(False)

    # --- Slots ---
    
    def on_action_selected(self):
        items = self.action_list_widget.selectedItems()
        if not items:
            self.main_table.setRowCount(0)
            return
        action_name = items[0].text()
        sequence = self.actions.get(action_name, [])
        self.populate_table(self.main_table, sequence)

    def on_add_new_action(self):
        name, ok = QInputDialog.getText(self, "New Action", "Enter action name:")
        if ok and name:
            if name in self.actions:
                QMessageBox.warning(self, "Warning", "Action name already exists.")
                return
            self.current_editing_action = name
            self.current_sequence = []
            self.populate_table(self.edit_table, self.current_sequence)
            self.stacked_widget.setCurrentWidget(self.edit_view)

    def on_delete_action(self):
        items = self.action_list_widget.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select an action to delete.")
            return
        action_name = items[0].text()
        
        reply = QMessageBox.question(
            self, "Confirm Delete", 
            f"Are you sure you want to delete action '{action_name}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            if action_name in self.actions:
                del self.actions[action_name]
                self.save_actions()
                self.update_action_list()
                self.main_table.setRowCount(0)

    def on_edit_action(self):
        items = self.action_list_widget.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select an action to edit.")
            return
        action_name = items[0].text()
        self.current_editing_action = action_name
        self.current_sequence = [dict(step) for step in self.actions.get(action_name, [])]
        self.populate_table(self.edit_table, self.current_sequence)
        self.stacked_widget.setCurrentWidget(self.edit_view)

    def on_add_pose_to_sequence(self):
        items = self.pose_list_widget.selectedItems()
        if not items:
            return
        pose_name = items[0].text()
        self.current_sequence.append({"pose": pose_name, "dep": "-", "time": "3"})
        self.populate_table(self.edit_table, self.current_sequence)
        self.edit_table.selectRow(len(self.current_sequence) - 1)

    def on_remove_pose_from_sequence(self):
        row = self.edit_table.currentRow()
        if row >= 0 and row < len(self.current_sequence):
            self.current_sequence.pop(row)
            self.populate_table(self.edit_table, self.current_sequence)
            if row < len(self.current_sequence):
                self.edit_table.selectRow(row)
            elif len(self.current_sequence) > 0:
                self.edit_table.selectRow(len(self.current_sequence) - 1)

    def on_move_up(self):
        row = self.edit_table.currentRow()
        if row > 0:
            self.current_sequence[row], self.current_sequence[row - 1] = self.current_sequence[row - 1], self.current_sequence[row]
            self.populate_table(self.edit_table, self.current_sequence)
            self.edit_table.selectRow(row - 1)

    def on_move_down(self):
        row = self.edit_table.currentRow()
        if row >= 0 and row < len(self.current_sequence) - 1:
            self.current_sequence[row], self.current_sequence[row + 1] = self.current_sequence[row + 1], self.current_sequence[row]
            self.populate_table(self.edit_table, self.current_sequence)
            self.edit_table.selectRow(row + 1)

    def on_edit_table_item_changed(self, item):
        row = item.row()
        col = item.column()
        if row < 0 or row >= len(self.current_sequence):
            return
            
        new_val = item.text()
        if col == 1:
            self.current_sequence[row]["dep"] = new_val
        elif col == 2:
            self.current_sequence[row]["time"] = new_val

    def on_save_action(self):
        if self.current_editing_action:
            self.actions[self.current_editing_action] = self.current_sequence
            self.save_actions()
            self.update_action_list()
            
            # Select the edited item in main view
            items = self.action_list_widget.findItems(self.current_editing_action, Qt.MatchExactly)
            if items:
                self.action_list_widget.setCurrentItem(items[0])
                
        self.stacked_widget.setCurrentWidget(self.main_view)

    def on_play_action(self):
        items = self.action_list_widget.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select an action to play.")
            return
            
        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return
            
        action_name = items[0].text()
        sequence = self.actions.get(action_name, [])
        if not sequence:
            QMessageBox.warning(self, "Warning", "Selected action has no poses.")
            return
            
        # Collect all joint names present in the sequence
        joint_names_set = []
        for step in sequence:
            pose_name = step.get("pose")
            pose_data = self.poses.get(pose_name, {})
            for group, joints in pose_data.items():
                for joint in joints.keys():
                    if joint not in joint_names_set:
                        joint_names_set.append(joint)
                        
        if not joint_names_set:
            QMessageBox.warning(self, "Warning", "Selected action poses contain no joint values.")
            return
            
        # Get current joint positions
        all_joints_current = self.ros_context.robot_info_manager.get_all_joints()
        current_positions = []
        for name in joint_names_set:
            val = all_joints_current.get(name, 0.0)
            current_positions.append(val)
            
        # Access trajectory manager
        traj_manager = self.ros_context.trajectory_execution_manager
        traj_manager.clear_points()
        traj_manager.set_joint_names(joint_names_set)
        
        # Add start point: current pose at time 0.0s
        traj_manager.add_point(current_positions, 0.0, "-")
        
        # Add consecutive poses
        current_time = 0.0
        last_positions = list(current_positions)
        
        for step in sequence:
            pose_name = step.get("pose")
            dep = step.get("dep", "-")
            try:
                duration = float(step.get("time", 3.0))
            except ValueError:
                duration = 3.0
                
            pose_data = self.poses.get(pose_name, {})
            
            step_positions = []
            for j_idx, name in enumerate(joint_names_set):
                found = False
                for group, joints in pose_data.items():
                    if name in joints:
                        step_positions.append(joints[name])
                        found = True
                        break
                if not found:
                    step_positions.append(last_positions[j_idx])
                    
            current_time += duration
            traj_manager.add_point(step_positions, current_time, dep)
            last_positions = step_positions
            
        # UI logging callback
        def ui_log(msg, color="#ffffff"):
            self.ros_context.get_logger().info(f"[ActionPage] {msg}")
            
        traj_manager.execute(log_callback=ui_log)
