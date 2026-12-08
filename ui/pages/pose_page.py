"""Pose page – 依 session 分類管理 pose（存檔格式見 src/pose_store.py）。"""
import json
import os
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QLabel, QPushButton, QTextEdit, QInputDialog, QMessageBox, QFrame, QAbstractItemView,
    QLineEdit
)
from PySide6.QtCore import Qt, Signal
from .base_page import BasePage
from ui.list_item_delegate import ListItemDelegate, STATUS_ROLE
from src import choreo_script, data_refs, pose_store
from ros.choreo_manager import STOPPED_MESSAGE

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
POSES_DIR = os.path.join(PROJECT_ROOT, "poses")
ACTIONS_FILE = os.path.join(PROJECT_ROOT, "actions.json")
DEFAULT_GOTO_TIME_SEC = 3.0

PANEL_STYLE = """
    QFrame {
        background-color: #0f3548;
        border-radius: 4px;
    }
"""
TITLE_STYLE = """
    background-color: #a4c8e1;
    color: black;
    font-size: 16px;
    padding: 8px 12px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
"""
LIST_STYLE = """
    QListWidget {
        background-color: transparent;
        border: none;
        padding: 10px;
        outline: 0;
    }
"""
BTN_STYLE = """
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
BTN_STYLE_SMALL = BTN_STYLE.replace("padding: 10px;", "padding: 6px;").replace("font-size: 14px;", "font-size: 12px;")


class PosePage(BasePage):
    # 播放結果由 ROS executor thread 回傳，經 signal 轉回 UI thread 顯示
    play_finished = Signal(bool, str)

    def __init__(self, ros_context=None, parent=None):
        super().__init__("Pose", parent)
        self.ros_context = ros_context
        self.store = pose_store.PoseStore(POSES_DIR)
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

    # ------------------------------------------------------------------ #
    #  UI building
    # ------------------------------------------------------------------ #

    @staticmethod
    def _create_panel(title):
        panel = QFrame()
        panel.setStyleSheet(PANEL_STYLE)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        label = QLabel(title)
        label.setStyleSheet(TITLE_STYLE)
        layout.addWidget(label)
        return panel, layout

    @staticmethod
    def _create_list(on_rename, on_delete):
        """列表項目以 ListItemDelegate 自繪，每列內嵌更名 / 刪除圖示"""
        list_widget = QListWidget()
        list_widget.setStyleSheet(LIST_STYLE)
        list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        delegate = ListItemDelegate(list_widget, show_index=False, show_actions=True)
        delegate.rename_requested.connect(lambda index: on_rename(index.data()))
        delegate.delete_requested.connect(lambda index: on_delete(index.data()))
        list_widget.setItemDelegate(delegate)
        return list_widget

    @staticmethod
    def _button(text, style, slot):
        button = QPushButton(text)
        button.setStyleSheet(style)
        button.clicked.connect(slot)
        return button

    def _build_ui(self):
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(15)

        # --- Session List ---
        session_panel, session_layout = self._create_panel("Session List")
        self.session_list_widget = self._create_list(self.on_rename_session, self.on_delete_session)
        self.session_list_widget.itemSelectionChanged.connect(self.on_session_selected)
        session_layout.addWidget(self.session_list_widget)
        session_buttons = QHBoxLayout()
        session_buttons.setContentsMargins(10, 5, 10, 10)
        session_buttons.addWidget(self._button("+ New Session", BTN_STYLE_SMALL, self.on_new_session))
        session_layout.addLayout(session_buttons)
        top_layout.addWidget(session_panel, 1)

        # --- Pose List ---
        pose_panel, pose_layout = self._create_panel("Pose List")
        self.pose_list_widget = self._create_list(self.on_rename_pose, self.on_delete_pose)
        self.pose_list_widget.itemSelectionChanged.connect(self.on_pose_selected)
        pose_layout.addWidget(self.pose_list_widget)
        top_layout.addWidget(pose_panel, 1)

        # --- Pose Information ---
        info_panel, info_layout = self._create_panel("Pose Information")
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
        info_layout.addWidget(self.pose_info_text)
        top_layout.addWidget(info_panel, 2)

        main_layout.addLayout(top_layout, 1)

        # --- Bottom Panel: Buttons ---
        bottom_panel = QFrame()
        bottom_panel.setStyleSheet("background-color: #0b2938; border-radius: 4px;")
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(20, 15, 20, 15)
        bottom_layout.setSpacing(20)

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

        bottom_layout.addWidget(self._button("Add Current Pose", BTN_STYLE, self.on_add_pose))
        bottom_layout.addWidget(self._button("Update Pose", BTN_STYLE, self.on_update_pose))
        bottom_layout.addWidget(self._button("Move To Session", BTN_STYLE, self.on_move_pose))
        bottom_layout.addWidget(lbl_time)
        bottom_layout.addWidget(self.goto_time_input)
        bottom_layout.addWidget(self._button("Go To Pose", BTN_STYLE, self.on_goto_pose))
        bottom_layout.addWidget(self._button("Stop", BTN_STYLE.replace("#1b4b5e", "#8b2500"), self.on_stop))

        main_layout.addWidget(bottom_panel)

        self.content_layout.addLayout(main_layout)

    # ------------------------------------------------------------------ #
    #  Data / lists
    # ------------------------------------------------------------------ #

    def load_poses(self):
        self.store.load()
        self.update_session_list()

    @staticmethod
    def _selected_text(list_widget):
        items = list_widget.selectedItems()
        return items[0].text() if items else None

    def current_session(self):
        return self._selected_text(self.session_list_widget)

    def current_pose(self):
        return self._selected_text(self.pose_list_widget)

    @staticmethod
    def _select_text(list_widget, text):
        items = list_widget.findItems(text, Qt.MatchExactly) if text else []
        if items:
            list_widget.setCurrentItem(items[0])
        return bool(items)

    def update_session_list(self, select=None):
        select = select or self.current_session()
        self.session_list_widget.blockSignals(True)
        self.session_list_widget.clear()
        for session in self.store.session_names():
            item = QListWidgetItem(session)
            item.setData(STATUS_ROLE, str(len(self.store.poses(session))))
            self.session_list_widget.addItem(item)
        if not self._select_text(self.session_list_widget, select) and self.session_list_widget.count():
            self.session_list_widget.setCurrentRow(0)
        self.session_list_widget.blockSignals(False)
        self.on_session_selected()

    def _refresh_session_counts(self):
        for row in range(self.session_list_widget.count()):
            item = self.session_list_widget.item(row)
            item.setData(STATUS_ROLE, str(len(self.store.poses(item.text()))))

    def on_session_selected(self):
        # 換 session 時不沿用前一個 session 的 pose 選取
        self.pose_list_widget.clear()
        self.update_pose_list()

    def update_pose_list(self, select=None):
        select = select or self.current_pose()
        self.pose_list_widget.blockSignals(True)
        self.pose_list_widget.clear()
        for pose_name in self.store.poses(self.current_session()):
            self.pose_list_widget.addItem(QListWidgetItem(pose_name))
        self._select_text(self.pose_list_widget, select)
        self.pose_list_widget.blockSignals(False)
        self.on_pose_selected()

    def on_pose_selected(self):
        session, pose_name = self.current_session(), self.current_pose()
        pose_data = self.store.get(session, pose_name) if pose_name else None
        if pose_data is None:
            self.pose_info_text.clear()
            return

        # 完整名稱是 action keyframe 實際引用的名稱
        text = (f"<span style='color: #7fb8cc;'>Full name:</span> "
                f"<span style='color: #ffffff;'>{pose_store.full_name(session, pose_name)}</span><br><br>")
        for group, joints in pose_data.items():
            text += f"<span style='color: #4ba3e3;'>{group}:</span><br>"
            for joint, value in joints.items():
                text += f"&nbsp;&nbsp;&nbsp;&nbsp;<span style='color: #4ba3e3;'>{joint}</span> : <span style='color: #7fb8cc;'>{value:.2f}</span><br>"
        self.pose_info_text.setHtml(text)

    def _run(self, operation):
        """執行 store 操作，回傳 (是否成功, 結果)；名稱不合法或衝突時提示，寫檔失敗時顯示錯誤"""
        try:
            return True, operation()
        except ValueError as e:
            QMessageBox.warning(self, "Warning", str(e))
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Failed to save poses: {e}")
            self.load_poses()   # 以檔案內容為準重新同步畫面
        return False, None

    # ------------------------------------------------------------------ #
    #  Session operations
    # ------------------------------------------------------------------ #

    def on_new_session(self):
        name, ok = QInputDialog.getText(self, "New Session", "Enter session name:")
        name = name.strip()
        if ok and name and self._run(lambda: self.store.add_session(name))[0]:
            self.update_session_list(select=name)

    def on_rename_session(self, old_name):
        """更名 session，其中所有 pose 的完整名稱跟著改變，同步更新 actions.json 的引用"""
        self._select_text(self.session_list_widget, old_name)
        new_name, ok = QInputDialog.getText(self, "Rename Session", "Enter new session name:", text=old_name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == old_name:
            return
        ok, mapping = self._run(lambda: self.store.rename_session(old_name, new_name))
        if not ok:
            return
        self.update_session_list(select=new_name)
        self._apply_renames(mapping, f"Session renamed to '{new_name}'.")

    def on_delete_session(self, name):
        self._select_text(self.session_list_widget, name)
        count = len(self.store.poses(name))
        message = f"Are you sure you want to delete session '{name}'"
        message += f" and its {count} pose(s)?" if count else "?"
        reply = QMessageBox.question(self, "Delete Session", message,
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes and self._run(lambda: self.store.delete_session(name))[0]:
            self.update_session_list()

    # ------------------------------------------------------------------ #
    #  Pose operations
    # ------------------------------------------------------------------ #

    def _capture_current_pose(self):
        """讀取目前所有 group 的 joint 值；無法取得時提示並回傳 None"""
        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return None

        groups = self.ros_context.get_all_groups()
        if not groups:
            QMessageBox.warning(self, "Warning", "No groups found from robot description.")
            return None

        pose_data = {}
        all_joints_current = self.ros_context.robot_info_manager.get_all_joints()
        for group in groups:
            joints_info = self.ros_context.get_group_joints_with_limits(group)
            if not joints_info:
                continue
            # 取不到 joint state 的 joint 以 0.0 代替
            group_data = {j_name: all_joints_current.get(j_name, 0.0) for j_name in joints_info}
            if group_data:
                pose_data[group] = group_data

        if not pose_data:
            QMessageBox.warning(self, "Warning", "Failed to get joint data for any group.")
            return None
        return pose_data

    def on_add_pose(self):
        session = self.current_session()
        if not session:
            QMessageBox.warning(self, "Warning", "Please select or create a session first.")
            return
        name, ok = QInputDialog.getText(
            self, "Add Pose", f"Enter pose name (session '{session}'):")
        name = name.strip()
        if not ok or not name:
            return
        # 先檢查名稱再讀取 joint，避免名稱衝突時白讀一次
        if self.store.get(session, name) is not None:
            QMessageBox.warning(self, "Warning", "Pose name already exists.")
            return
        pose_data = self._capture_current_pose()
        if pose_data is None:
            return
        if self._run(lambda: self.store.add_pose(session, name, pose_data))[0]:
            self._refresh_session_counts()
            self.update_pose_list(select=name)

    def on_rename_pose(self, old_name):
        """更名 pose，並同步更新 actions.json 中引用它的 keyframe"""
        session = self.current_session()
        self._select_text(self.pose_list_widget, old_name)
        new_name, ok = QInputDialog.getText(self, "Rename Pose", "Enter new pose name:", text=old_name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == old_name:
            return
        ok, mapping = self._run(lambda: self.store.rename_pose(session, old_name, new_name))
        if not ok:
            return
        self.update_pose_list(select=new_name)
        self._apply_renames(mapping, f"Pose renamed to '{new_name}'.")

    def on_move_pose(self):
        """把選取的 pose 搬到另一個 session，完整名稱改變，同步更新 actions.json 的引用"""
        session, pose_name = self.current_session(), self.current_pose()
        if not pose_name:
            QMessageBox.warning(self, "Warning", "Please select a pose to move.")
            return
        targets = [s for s in self.store.session_names() if s != session]
        if not targets:
            QMessageBox.warning(self, "Warning", "No other session to move to. Create one first.")
            return
        target, ok = QInputDialog.getItem(
            self, "Move To Session", f"Move pose '{pose_name}' to session:", targets, 0, False)
        if not ok:
            return
        ok, mapping = self._run(lambda: self.store.move_pose(session, pose_name, target))
        if not ok:
            return
        self._refresh_session_counts()
        self.update_pose_list()
        self._apply_renames(mapping, f"Pose moved to session '{target}'.")

    def _apply_renames(self, mapping, done_message):
        """依完整名稱對照更新 actions.json，並告知需要重新發佈的 action 數"""
        changed = self._rename_pose_references(mapping)
        if changed:
            QMessageBox.information(
                self, "Pose References",
                f"{done_message}\n"
                f"Updated references in {changed} action(s); republish them to sync the robot.")

    def _rename_pose_references(self, mapping):
        """回傳更新的 action 數；讀寫失敗時顯示錯誤並回傳 0"""
        if not mapping or not os.path.exists(ACTIONS_FILE):
            return 0
        try:
            with open(ACTIONS_FILE, 'r', encoding='utf-8') as f:
                actions = json.load(f)
            changed = data_refs.rename_poses_in_actions(actions, mapping)
            if changed:
                with open(ACTIONS_FILE, 'w', encoding='utf-8') as f:
                    json.dump(actions, f, indent=4, ensure_ascii=False)
            return changed
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to update pose references in actions: {e}")
            return 0

    def on_delete_pose(self, pose_name):
        session = self.current_session()
        self._select_text(self.pose_list_widget, pose_name)

        reply = QMessageBox.question(
            self, "Delete Pose",
            f"Are you sure you want to delete pose '{pose_name}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes and self._run(lambda: self.store.delete_pose(session, pose_name))[0]:
            self._refresh_session_counts()
            self.update_pose_list()

    def on_update_pose(self):
        """Update the selected pose with the robot's current joint values."""
        session, pose_name = self.current_session(), self.current_pose()
        if not pose_name:
            QMessageBox.warning(self, "Warning", "Please select a pose to update.")
            return

        reply = QMessageBox.question(
            self, "Update Pose",
            f"Are you sure you want to update pose '{pose_name}' with the current joint values?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        pose_data = self._capture_current_pose()
        if pose_data is not None and self._run(lambda: self.store.update_pose(session, pose_name, pose_data))[0]:
            self.on_pose_selected()

    def on_goto_pose(self):
        session, pose_name = self.current_session(), self.current_pose()
        if not pose_name:
            QMessageBox.warning(self, "Warning", "Please select a pose to execute.")
            return

        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return

        pose_data = self.store.get(session, pose_name) or {}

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
