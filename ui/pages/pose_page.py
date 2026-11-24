"""Pose page – robot end-effector / joint pose control."""
import json
import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem, 
    QLabel, QPushButton, QTextEdit, QInputDialog, QMessageBox, QFrame, QAbstractItemView,
    QLineEdit
)
from PySide6.QtCore import Qt, Signal
from .base_page import BasePage
from ui.list_item_delegate import ListItemDelegate
from src import choreo_script, data_refs
from ros.choreo_manager import STOPPED_MESSAGE

POSES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "poses.json")
ACTIONS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "actions.json")
DEFAULT_GOTO_TIME_SEC = 3.0

class PosePage(BasePage):
    # 播放結果由 ROS executor thread 回傳，經 signal 轉回 UI thread 顯示
    play_finished = Signal(bool, str)

    def __init__(self, ros_context=None, parent=None):
        super().__init__("Pose", parent)
        self.ros_context = ros_context
        self.play_finished.connect(self._on_play_finished)
        
        # Remove stretch from _root_layout so our layout can fill the screen
        if self._root_layout.count() > 0:
            item = self._root_layout.itemAt(self._root_layout.count() - 1)
            if item.spacerItem():
                self._root_layout.removeItem(item)

        # Clear existing layout in content_layout if any
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
                
        self._build_ui()
        self.load_poses()

    def _build_ui(self):
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)
        
        # Splitter or just QHBoxLayout for top part
        top_layout = QHBoxLayout()
        top_layout.setSpacing(15)
        
        # --- Left Panel: Pose List ---
        left_panel = QFrame()
        left_panel.setStyleSheet("""
            QFrame {
                background-color: #0f3548;
                border-radius: 4px;
            }
        """)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)
        
        lbl_pose_list = QLabel("Pose List")
        lbl_pose_list.setStyleSheet("""
            background-color: #a4c8e1;
            color: black;
            font-size: 16px;
            padding: 8px 12px;
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
        """)
        left_layout.addWidget(lbl_pose_list)
        
        self.pose_list_widget = QListWidget()
        self.pose_list_widget.setStyleSheet("""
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
        self.pose_list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.pose_list_widget.itemSelectionChanged.connect(self.on_pose_selected)
        # 每列內嵌更名 / 刪除圖示
        pose_delegate = ListItemDelegate(self.pose_list_widget, show_index=False, show_actions=True)
        pose_delegate.rename_requested.connect(lambda index: self.on_rename_pose(index.data()))
        pose_delegate.delete_requested.connect(lambda index: self.on_delete_pose(index.data()))
        self.pose_list_widget.setItemDelegate(pose_delegate)
        left_layout.addWidget(self.pose_list_widget)
        
        top_layout.addWidget(left_panel, 1) # width ratio 1
        
        # --- Right Panel: Pose Information ---
        right_panel = QFrame()
        right_panel.setStyleSheet("""
            QFrame {
                background-color: #0f3548;
                border-radius: 4px;
            }
        """)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        
        lbl_pose_info = QLabel("Pose Information")
        lbl_pose_info.setStyleSheet("""
            background-color: #a4c8e1;
            color: black;
            font-size: 16px;
            padding: 8px 12px;
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
        """)
        right_layout.addWidget(lbl_pose_info)
        
        self.pose_info_text = QTextEdit()
        self.pose_info_text.setReadOnly(True)
        self.pose_info_text.setStyleSheet("""
            QTextEdit {
                background-color: transparent;
                color: #4ba3e3;
                border: none;
                padding: 10px;
                font-family: monospace;
                font-size: 14px;
            }
        """)
        right_layout.addWidget(self.pose_info_text)
        
        top_layout.addWidget(right_panel, 2) # width ratio 2
        
        main_layout.addLayout(top_layout, 1)
        
        # --- Bottom Panel: Buttons ---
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
            QPushButton:hover {
                background-color: #24637a;
            }
            QPushButton:pressed {
                background-color: #143745;
            }
        """
        
        self.btn_add = QPushButton("Add Current Pose")
        self.btn_add.setStyleSheet(btn_style)
        self.btn_add.clicked.connect(self.on_add_pose)
        
        self.btn_update = QPushButton("Update Pose")
        self.btn_update.setStyleSheet(btn_style)
        self.btn_update.clicked.connect(self.on_update_pose)

        self.btn_goto = QPushButton("Go To Pose")
        self.btn_goto.setStyleSheet(btn_style)
        self.btn_goto.clicked.connect(self.on_goto_pose)

        lbl_time = QLabel("Time (s)")
        lbl_time.setStyleSheet("color: #e8f4f8; font-size: 14px;")
        self.goto_time_input = QLineEdit(str(DEFAULT_GOTO_TIME_SEC))
        self.goto_time_input.setAlignment(Qt.AlignCenter)
        self.goto_time_input.setFixedWidth(70)
        self.goto_time_input.setStyleSheet("""
            QLineEdit {
                background-color: #0e3a4a;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 8px;
                font-size: 14px;
            }
        """)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setStyleSheet(btn_style.replace("#1b4b5e", "#8b2500"))
        self.btn_stop.clicked.connect(self.on_stop)

        bottom_layout.addWidget(self.btn_add)
        bottom_layout.addWidget(self.btn_update)
        bottom_layout.addWidget(lbl_time)
        bottom_layout.addWidget(self.goto_time_input)
        bottom_layout.addWidget(self.btn_goto)
        bottom_layout.addWidget(self.btn_stop)
        
        main_layout.addWidget(bottom_panel)
        
        self.content_layout.addLayout(main_layout)
        
        self.poses = {}

    def load_poses(self):
        if os.path.exists(POSES_FILE):
            try:
                with open(POSES_FILE, 'r', encoding='utf-8') as f:
                    self.poses = json.load(f)
            except Exception as e:
                print(f"Error loading poses: {e}")
                self.poses = {}
        else:
            self.poses = {}
        self.update_pose_list()
        
    def save_poses(self):
        try:
            with open(POSES_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.poses, f, indent=4)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save poses: {e}")

    def update_pose_list(self):
        self.pose_list_widget.clear()
        for pose_name in self.poses.keys():
            self.pose_list_widget.addItem(QListWidgetItem(pose_name))
            
    def on_pose_selected(self):
        items = self.pose_list_widget.selectedItems()
        if not items:
            self.pose_info_text.clear()
            return
            
        pose_name = items[0].text()
        pose_data = self.poses.get(pose_name, {})
        
        # Format text to match the image
        text = ""
        for group, joints in pose_data.items():
            text += f"<span style='color: #4ba3e3;'>{group}:</span><br>"
            for joint, value in joints.items():
                text += f"&nbsp;&nbsp;&nbsp;&nbsp;<span style='color: #4ba3e3;'>{joint}</span> : <span style='color: #7fb8cc;'>{value:.2f}</span><br>"
        self.pose_info_text.setHtml(text)

    def on_add_pose(self):
        name, ok = QInputDialog.getText(self, "Add Pose", "Enter pose name:")
        if ok and name:
            if name in self.poses:
                QMessageBox.warning(self, "Warning", "Pose name already exists.")
                return
                
            if not self.ros_context:
                QMessageBox.warning(self, "Error", "ROS Context not available.")
                return
                
            groups = self.ros_context.get_all_groups()
            if not groups:
                QMessageBox.warning(self, "Warning", "No groups found from robot description.")
                return
                
            pose_data = {}
            all_joints_current = self.ros_context.robot_info_manager.get_all_joints()
            
            for group in groups:
                joints_info = self.ros_context.get_group_joints_with_limits(group)
                if not joints_info:
                    continue
                    
                group_data = {}
                for j_name in joints_info.keys():
                    # Get current value from joint states, default to 0.0 if not found
                    val = all_joints_current.get(j_name, 0.0)
                    group_data[j_name] = val
                    
                if group_data:
                    pose_data[group] = group_data
            
            if not pose_data:
                QMessageBox.warning(self, "Warning", "Failed to get joint data for any group.")
                return
                
            self.poses[name] = pose_data
            self.save_poses()
            self.update_pose_list()
            
            # Select the newly added item
            items = self.pose_list_widget.findItems(name, Qt.MatchExactly)
            if items:
                self.pose_list_widget.setCurrentItem(items[0])

    def _select_pose(self, pose_name):
        items = self.pose_list_widget.findItems(pose_name, Qt.MatchExactly)
        if items:
            self.pose_list_widget.setCurrentItem(items[0])

    def on_rename_pose(self, old_name):
        """更名 pose，並同步更新 actions.json 中引用它的 keyframe"""
        if old_name not in self.poses:
            return
        self._select_pose(old_name)

        new_name, ok = QInputDialog.getText(self, "Rename Pose", "Enter new pose name:", text=old_name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == old_name:
            return
        if new_name in self.poses:
            QMessageBox.warning(self, "Warning", "Pose name already exists.")
            return

        self.poses = data_refs.rename_key(self.poses, old_name, new_name)
        self.save_poses()
        changed = self._rename_pose_references(old_name, new_name)
        self.update_pose_list()
        self._select_pose(new_name)

        if changed:
            QMessageBox.information(
                self, "Rename Pose",
                f"Pose renamed to '{new_name}'.\n"
                f"Updated references in {changed} action(s); republish them to sync the robot.")

    def _rename_pose_references(self, old_name, new_name):
        """回傳更新的 action 數；讀寫失敗時顯示錯誤並回傳 0"""
        if not os.path.exists(ACTIONS_FILE):
            return 0
        try:
            with open(ACTIONS_FILE, 'r', encoding='utf-8') as f:
                actions = json.load(f)
            changed = data_refs.rename_pose_in_actions(actions, old_name, new_name)
            if changed:
                with open(ACTIONS_FILE, 'w', encoding='utf-8') as f:
                    json.dump(actions, f, indent=4, ensure_ascii=False)
            return changed
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to update pose references in actions: {e}")
            return 0

    def on_delete_pose(self, pose_name):
        if pose_name not in self.poses:
            return
        self._select_pose(pose_name)

        reply = QMessageBox.question(
            self, "Delete Pose",
            f"Are you sure you want to delete pose '{pose_name}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            del self.poses[pose_name]
            self.save_poses()
            self.update_pose_list()
            self.pose_info_text.clear()

    def on_update_pose(self):
        """Update the selected pose with the robot's current joint values."""
        items = self.pose_list_widget.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select a pose to update.")
            return

        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return

        pose_name = items[0].text()

        reply = QMessageBox.question(
            self, "Update Pose",
            f"Are you sure you want to update pose '{pose_name}' with the current joint values?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        groups = self.ros_context.get_all_groups()
        if not groups:
            QMessageBox.warning(self, "Warning", "No groups found from robot description.")
            return

        pose_data = {}
        all_joints_current = self.ros_context.robot_info_manager.get_all_joints()

        for group in groups:
            joints_info = self.ros_context.get_group_joints_with_limits(group)
            if not joints_info:
                continue

            group_data = {}
            for j_name in joints_info.keys():
                val = all_joints_current.get(j_name, 0.0)
                group_data[j_name] = val

            if group_data:
                pose_data[group] = group_data

        if not pose_data:
            QMessageBox.warning(self, "Warning", "Failed to get joint data for any group.")
            return

        self.poses[pose_name] = pose_data
        self.save_poses()
        # Refresh the info panel to show the updated values
        self.on_pose_selected()

    def on_goto_pose(self):
        items = self.pose_list_widget.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select a pose to execute.")
            return
            
        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return
            
        pose_name = items[0].text()
        pose_data = self.poses.get(pose_name, {})

        try:
            duration = float(self.goto_time_input.text())
            content = choreo_script.serialize(choreo_script.build_pose_script(pose_data, duration))
        except ValueError as e:
            QMessageBox.warning(self, "Warning", f"Cannot go to pose '{pose_name}': {e}")
            return

        # 試播（帶內容），從目前位置在 duration 秒內走到該 pose
        self.ros_context.choreo_manager.play(
            content=content,
            on_done=lambda ok, msg: self.play_finished.emit(ok, msg),
        )

    def on_stop(self):
        if self.ros_context:
            self.ros_context.choreo_manager.stop()

    def _on_play_finished(self, success, message):
        if not success and message != STOPPED_MESSAGE:
            QMessageBox.warning(self, "Go To Pose Failed", message)
