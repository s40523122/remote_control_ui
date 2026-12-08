"""Action page – 編排各 group 各自時間軸的編舞，試播、發佈到機器人並依名稱播放。"""
import copy
import json
import os
import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QStackedWidget, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget
)

from .base_page import BasePage
from ui.choreo_timeline import ChoreoTimeline
from ui.list_item_delegate import ListItemDelegate, STATUS_ROLE
from src import choreo_script, data_refs, motion_csv, pose_store
from ros.choreo_manager import STOPPED_MESSAGE

POSES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "poses")
ACTIONS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "actions.json")
SETS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "sets.json")
MOTION_CSV_CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "config", "motion_csv.json")

CSV_FILE_FILTER = "CSV files (*.csv);;All files (*)"
# 匯入 / 匯出對話框 fps、lead-in 輸入框的範圍
CSV_FPS_RANGE = (1.0, 1000.0)
CSV_LEAD_IN_MAX_SEC = 60.0

INVALID_NAME_MESSAGE = (
    "Action name may only contain a-z, 0-9, '_' and '-' (1-64 characters), "
    "because it is published to the robot under this name.")

# Action 列表的同步狀態標記（本地腳本 vs 機器人舞曲庫）
STATUS_SYNCED = "✓"        # 已發佈且內容一致
STATUS_MODIFIED = "●"      # 已發佈，但本地有修改（含引用的 pose 被修改）
STATUS_UNPUBLISHED = "○"   # 尚未發佈
STATUS_INVALID = "✗"       # 名稱不符合舞曲庫規則或腳本無法組出，無法發佈

# keyframe 表格欄位
COL_POSE, COL_TIME, COL_INTERP = range(3)
INTERP_LABELS = {'': 'default', 'linear': 'linear', 'cubic': 'cubic', 'quintic': 'quintic'}

# t 輸入框的範圍與調整步進（秒）
TIME_MAX_SEC = 3600.0
TIME_STEP_SEC = 0.1
TIME_DECIMALS = 2

SPINBOX_STYLE = """
    QDoubleSpinBox {
        background-color: #0e3a4a;
        color: #ffffff;
        border: 1px solid #1a6a7a;
        border-radius: 3px;
        padding: 2px 4px;
    }
"""

# 唯讀欄位的 item flags；預先算好，逐列做 Python enum 位元運算在列數多時有可觀成本
_READONLY_ITEM_FLAGS = Qt.ItemIsSelectable | Qt.ItemIsEnabled

# interp 欄位存放實際值的 role（顯示文字用 DisplayRole）
INTERP_ROLE = Qt.UserRole


class _KeyframeDelegate(QStyledItemDelegate):
    """
    keyframe 表格 t / interp 欄位的編輯器。

    只在編輯時建立輸入框，而不是每列常駐 QDoubleSpinBox / QComboBox：
    常駐元件在 keyframe 多時（上百列）開啟編輯頁要建立數百個 widget，Orin 上需約半秒。
    編輯完成（Enter / 離開焦點）才寫回 item，觸發表格的 itemChanged。
    """

    def createEditor(self, parent, option, index):
        if index.column() == COL_TIME:
            spin = QDoubleSpinBox(parent)
            spin.setRange(0.0, TIME_MAX_SEC)
            spin.setDecimals(TIME_DECIMALS)
            spin.setSingleStep(TIME_STEP_SEC)
            spin.setSuffix(" s")
            spin.setAlignment(Qt.AlignCenter)
            spin.setStyleSheet(SPINBOX_STYLE)
            return spin
        if index.column() == COL_INTERP:
            combo = QComboBox(parent)
            for value, label in INTERP_LABELS.items():
                combo.addItem(label, value)
            return combo
        return None

    def setEditorData(self, editor, index):
        if index.column() == COL_TIME:
            editor.setValue(float(index.data(Qt.EditRole) or 0.0))
        elif index.column() == COL_INTERP:
            editor.setCurrentIndex(max(0, editor.findData(index.data(INTERP_ROLE) or "")))

    def setModelData(self, editor, model, index):
        if index.column() == COL_TIME:
            editor.interpretText()
            model.setData(index, round(editor.value(), TIME_DECIMALS), Qt.EditRole)
        elif index.column() == COL_INTERP:
            # 先寫值再寫顯示文字；兩次 itemChanged 的處理都以 INTERP_ROLE 為準，結果相同
            model.setData(index, editor.currentData(), INTERP_ROLE)
            model.setData(index, editor.currentText(), Qt.DisplayRole)

    def displayText(self, value, locale):
        # t 以 float 存放，顯示成與編輯器一致的格式
        if isinstance(value, float):
            return f"{value:.{TIME_DECIMALS}f} s"
        return super().displayText(value, locale)


# TODO(dep-event): 舊版每一步有 Dep. 欄位（到達時在 joint_events 發布事件），
# 改為各 group 獨立時間軸後先移除；之後可改成 action 層級的獨立事件列表（t / 事件名稱）。

BTN_STYLE = """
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
BTN_STYLE_SMALL = BTN_STYLE.replace("padding: 10px;", "padding: 6px;").replace("font-size: 14px;", "font-size: 12px;")
BTN_STYLE_PLAY = """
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
BTN_STYLE_DANGER = """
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
BTN_STYLE_SAVE = """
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
BTN_STYLE_ARROW = """
    QPushButton {
        background-color: transparent;
        color: #2acaea;
        font-size: 36px;
        border: none;
    }
    QPushButton:hover { color: #4ba3e3; }
    QPushButton:pressed { color: #1a6a7a; }
"""
PANEL_STYLE = "background-color: #0f3548; border-radius: 4px;"
BOTTOM_STYLE = "background-color: #0b2938; border-radius: 4px;"
TEXT_STYLE = "color: #e8f4f8; font-size: 14px;"
COMBO_STYLE = """
    QComboBox {
        background-color: #0e3a4a;
        color: #e8f4f8;
        border: 1px solid #1a6a7a;
        border-radius: 4px;
        padding: 4px 8px;
        font-size: 13px;
    }
    QComboBox:focus { border: 1px solid #2acaea; }
    QComboBox QAbstractItemView {
        background-color: #0e3a4a;
        color: #e8f4f8;
        selection-background-color: #4ba3e3;
    }
"""
# Pose List session 篩選的「全部」選項
ALL_SESSIONS_LABEL = "All Sessions"


def _new_action():
    return {"interruptible": True, "tracks": {}}


def _action_duration(action):
    """所有軌道最後一個 t 的最大值；t 不合法的 keyframe 略過。"""
    times = []
    for keyframes in action.get("tracks", {}).values():
        for keyframe in keyframes:
            try:
                times.append(choreo_script.keyframe_time(keyframe))
            except ValueError:
                continue
    return max(times, default=0.0)


def _name_from_filename(path):
    """檔名 → 合法的 action 名稱建議值（a-z0-9_-，最長 64）；轉不出來時回傳空字串。"""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return re.sub(r'[^a-z0-9_-]+', '_', stem).strip('_-')[:64]


class _CsvImportDialog(QDialog):
    """匯入 CSV 的參數：action 名稱（同時作為 pose session 名稱）、fps、lead-in。"""

    def __init__(self, name, fps, lead_in_sec, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import CSV")
        layout = QFormLayout(self)

        self.name_edit = QLineEdit(name)
        self.name_edit.setToolTip("Also used as the session name of the created poses.")
        layout.addRow("Action / session name:", self.name_edit)

        self.fps_spin = QDoubleSpinBox()
        self.fps_spin.setRange(*CSV_FPS_RANGE)
        self.fps_spin.setDecimals(2)
        self.fps_spin.setValue(fps)
        layout.addRow("Frame rate (fps):", self.fps_spin)

        self.lead_in_spin = QDoubleSpinBox()
        self.lead_in_spin.setRange(0.0, CSV_LEAD_IN_MAX_SEC)
        self.lead_in_spin.setDecimals(TIME_DECIMALS)
        self.lead_in_spin.setSingleStep(TIME_STEP_SEC)
        self.lead_in_spin.setSuffix(" s")
        self.lead_in_spin.setValue(lead_in_sec)
        self.lead_in_spin.setToolTip(
            "Time to move from the current position to the first frame.\n"
            "0 means the robot must already be at the first frame, otherwise playback is rejected.")
        layout.addRow("Lead-in:", self.lead_in_spin)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self):
        return self.name_edit.text().strip(), self.fps_spin.value(), self.lead_in_spin.value()


class ActionPage(BasePage):
    # ROS executor thread 的結果經 signal 轉回 UI thread
    play_finished = Signal(str, bool, str)        # title, success, message
    publish_finished = Signal(str, bool, str)     # name, success, message
    choreos_listed = Signal(bool, dict)           # success, {name: sha256}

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

        self.pose_store = pose_store.PoseStore(POSES_DIR)
        self.poses = {}              # 完整名稱 → pose data（keyframe 以完整名稱引用）
        self.actions = {}
        self.published = {}          # 機器人舞曲庫：{name: sha256}
        self._srdf_groups = None     # SRDF group 快取（get_all_groups 可能阻塞，只取一次）
        self._csv_dir = os.path.expanduser("~")   # CSV 匯入 / 匯出對話框上次使用的資料夾

        self.current_editing_action = None
        self.current_action = _new_action()
        self.group_tables = {}       # group → QTableWidget

        self.play_finished.connect(self._on_play_finished)
        self.publish_finished.connect(self._on_publish_finished)
        self.choreos_listed.connect(self._on_choreos_listed)

        self.stacked_widget = QStackedWidget()
        self.content_layout.addWidget(self.stacked_widget)

        self._build_main_view()
        self._build_edit_view()

        self.stacked_widget.addWidget(self.main_view)
        self.stacked_widget.addWidget(self.edit_view)

        self.load_data()

    def showEvent(self, event):
        super().showEvent(event)
        # 編輯中不重新載入，避免覆蓋尚未存檔的內容
        if self.stacked_widget.currentWidget() is self.main_view:
            self.load_data()
        self.refresh_published()

    # ------------------------------------------------------------------ #
    #  Data
    # ------------------------------------------------------------------ #

    @staticmethod
    def _load_json(path):
        if not os.path.exists(path):
            return {}
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading {path}: {e}")
            return {}

    def load_data(self):
        self.poses = self.pose_store.load().flatten()
        self.actions = self._load_json(ACTIONS_FILE)
        self.update_action_list()
        self.update_session_filter()

    def save_actions(self):
        try:
            with open(ACTIONS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.actions, f, indent=4, ensure_ascii=False)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save actions: {e}")

    def _all_groups(self):
        """編輯頁的分頁：SRDF group ＋ pose 中出現的 group ＋ action 已有的 group。"""
        if self._srdf_groups is None:
            self._srdf_groups = self.ros_context.get_all_groups() if self.ros_context else []
        groups = list(self._srdf_groups)
        for pose in self.poses.values():
            groups.extend(g for g in pose if g not in groups)
        groups.extend(g for g in self.current_action["tracks"] if g not in groups)
        return groups

    # ------------------------------------------------------------------ #
    #  UI building
    # ------------------------------------------------------------------ #

    def _create_styled_list_panel(self, title):
        panel = QFrame()
        panel.setStyleSheet("QFrame { background-color: #0f3548; border-radius: 4px; }")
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

    def _create_keyframe_table(self):
        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["Pose", "t (s)", "Interp"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        # 點一下就進入編輯，接近原本輸入框常駐的操作方式
        table.setEditTriggers(
            QAbstractItemView.CurrentChanged | QAbstractItemView.SelectedClicked
            | QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed)
        table.setItemDelegate(_KeyframeDelegate(table))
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
            QTableWidget::item { padding: 5px; }
            QTableWidget::item:selected { background-color: #2b5536; }
        """)
        return table

    def _bottom_bar(self, buttons):
        panel = QFrame()
        panel.setStyleSheet(BOTTOM_STYLE)
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(20, 15, 20, 15)
        layout.setSpacing(20)
        for button in buttons:
            layout.addWidget(button)
        return panel

    @staticmethod
    def _button(text, style, slot):
        button = QPushButton(text)
        button.setStyleSheet(style)
        button.clicked.connect(slot)
        return button

    def _build_main_view(self):
        self.main_view = QWidget()
        main_layout = QVBoxLayout(self.main_view)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(15)

        # Left: action list ＋ 排序按鈕
        self.action_panel, self.action_list_widget = self._create_styled_list_panel("Action List")
        # 每列內嵌更名 / 刪除圖示
        action_delegate = ListItemDelegate(self.action_list_widget, show_actions=True)
        action_delegate.rename_requested.connect(
            lambda index: self.on_rename_action(index.data(Qt.UserRole)))
        action_delegate.delete_requested.connect(
            lambda index: self.on_delete_action(index.data(Qt.UserRole)))
        self.action_list_widget.setItemDelegate(action_delegate)
        self.action_list_widget.itemSelectionChanged.connect(self.on_action_selected)

        order_layout = QHBoxLayout()
        order_layout.setContentsMargins(10, 5, 10, 10)
        order_layout.setSpacing(10)
        order_layout.addWidget(self._button("▲ Move UP", BTN_STYLE_SMALL, lambda: self._move_action(-1)))
        order_layout.addWidget(self._button("▼ Move Down", BTN_STYLE_SMALL, lambda: self._move_action(1)))
        self.action_panel.layout().addLayout(order_layout)
        top_layout.addWidget(self.action_panel, 1)

        # Right: 唯讀時間軸總覽
        right_panel = QFrame()
        right_panel.setStyleSheet(PANEL_STYLE)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)

        self.main_summary = QLabel("")
        self.main_summary.setStyleSheet(TEXT_STYLE)
        right_layout.addWidget(self.main_summary)

        self.main_timeline = ChoreoTimeline()
        right_layout.addWidget(self.main_timeline)
        right_layout.addStretch(1)

        top_layout.addWidget(right_panel, 2)
        main_layout.addLayout(top_layout, 1)

        main_layout.addWidget(self._bottom_bar([
            self._button("Add New Action", BTN_STYLE, self.on_add_new_action),
            self._button("Edit Action", BTN_STYLE, self.on_edit_action),
            self._button("Import CSV", BTN_STYLE, self.on_import_csv),
            self._button("Export CSV", BTN_STYLE, self.on_export_csv),
            self._button("Play", BTN_STYLE_PLAY, self.on_play_action),
            self._button("Stop", BTN_STYLE_DANGER, self.on_stop),
        ]))

    def _build_edit_view(self):
        self.edit_view = QWidget()
        edit_layout = QVBoxLayout(self.edit_view)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        edit_layout.setSpacing(15)

        # Top: 名稱、interruptible、時間軸總覽
        header = QFrame()
        header.setStyleSheet(PANEL_STYLE)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(10, 10, 10, 10)

        title_row = QHBoxLayout()
        self.edit_title = QLabel("")
        self.edit_title.setStyleSheet(TEXT_STYLE + " font-weight: bold;")
        title_row.addWidget(self.edit_title)
        title_row.addStretch(1)
        self.chk_interruptible = QCheckBox("Interruptible")
        self.chk_interruptible.setToolTip(
            "Unchecked: other playbacks are rejected while this action is playing (Stop still works).")
        self.chk_interruptible.setStyleSheet(TEXT_STYLE)
        self.chk_interruptible.toggled.connect(self._on_interruptible_toggled)
        title_row.addWidget(self.chk_interruptible)
        header_layout.addLayout(title_row)

        self.edit_timeline = ChoreoTimeline()
        self.edit_timeline.group_clicked.connect(self._select_group_tab)
        header_layout.addWidget(self.edit_timeline)
        edit_layout.addWidget(header)

        # Middle: pose 列表 / 箭頭 / group 分頁
        mid_layout = QHBoxLayout()
        mid_layout.setSpacing(15)

        self.pose_panel, self.pose_list_widget = self._create_styled_list_panel("Pose List")
        # 標題下方的 session 篩選
        self.session_filter = QComboBox()
        self.session_filter.setStyleSheet(COMBO_STYLE)
        self.session_filter.currentIndexChanged.connect(lambda _: self.update_pose_list())
        filter_layout = QHBoxLayout()
        filter_layout.setContentsMargins(10, 10, 10, 0)
        filter_layout.addWidget(self.session_filter)
        self.pose_panel.layout().insertLayout(1, filter_layout)
        mid_layout.addWidget(self.pose_panel, 1)

        arrow_layout = QVBoxLayout()
        arrow_layout.setAlignment(Qt.AlignCenter)
        arrow_layout.setSpacing(20)
        arrow_layout.addWidget(self._button("▶", BTN_STYLE_ARROW, self.on_add_keyframe))
        arrow_layout.addWidget(self._button("◀", BTN_STYLE_ARROW, self.on_remove_keyframe))
        mid_layout.addLayout(arrow_layout)

        self.group_tabs = QTabWidget()
        self.group_tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background-color: #0f3548; }
            QTabBar::tab {
                background-color: #0e3a4a;
                color: #7fb8cc;
                padding: 8px 12px;
                border: 1px solid #1a6a7a;
                border-bottom: none;
            }
            QTabBar::tab:selected { background-color: #4ba3e3; color: white; }
        """)
        self.group_tabs.currentChanged.connect(
            lambda _: self.edit_timeline.set_highlight(self._current_group()))
        mid_layout.addWidget(self.group_tabs, 2)
        edit_layout.addLayout(mid_layout, 1)

        edit_layout.addWidget(self._bottom_bar([
            self._button("Preview", BTN_STYLE, self.on_preview_action),
            self._button("Stop", BTN_STYLE_DANGER, self.on_stop),
            self._button("Cancel", BTN_STYLE, self.on_cancel_edit),
            self._button("Publish", BTN_STYLE_SAVE, self.on_publish_action),
            self._button("Save", BTN_STYLE_SAVE, self.on_save_action),
        ]))

    # ------------------------------------------------------------------ #
    #  Main view
    # ------------------------------------------------------------------ #

    def _selected_action_name(self):
        items = self.action_list_widget.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def _select_action(self, action_name):
        for i in range(self.action_list_widget.count()):
            item = self.action_list_widget.item(i)
            if item.data(Qt.UserRole) == action_name:
                self.action_list_widget.setCurrentItem(item)
                break

    def update_action_list(self):
        selected_name = self._selected_action_name()
        self.action_list_widget.blockSignals(True)
        self.action_list_widget.clear()
        for action_name in self.actions.keys():
            item = QListWidgetItem(action_name)
            item.setData(Qt.UserRole, action_name)
            item.setData(STATUS_ROLE, self._sync_status(action_name))
            self.action_list_widget.addItem(item)
        self._select_action(selected_name)
        self.action_list_widget.blockSignals(False)
        self.on_action_selected()

    def update_session_filter(self):
        """重建 session 篩選選項，保留原本選擇（該 session 已不存在時回到全部）"""
        selected = self.session_filter.currentData()
        self.session_filter.blockSignals(True)
        self.session_filter.clear()
        self.session_filter.addItem(ALL_SESSIONS_LABEL, None)
        for session in self.pose_store.session_names():
            self.session_filter.addItem(session, session)
        self.session_filter.setCurrentIndex(max(0, self.session_filter.findData(selected)))
        self.session_filter.blockSignals(False)
        self.update_pose_list()

    def _filtered_pose_names(self):
        session = self.session_filter.currentData()
        if session is None:
            return list(self.poses)
        return [pose_store.full_name(session, pose) for pose in self.pose_store.poses(session)]

    def update_pose_list(self):
        items = self.pose_list_widget.selectedItems()
        selected_text = items[0].text() if items else None
        self.pose_list_widget.clear()
        for pose_name in self._filtered_pose_names():
            item = QListWidgetItem(pose_name)
            item.setTextAlignment(Qt.AlignCenter)
            self.pose_list_widget.addItem(item)
            if selected_text == pose_name:
                self.pose_list_widget.setCurrentItem(item)

    def on_action_selected(self):
        action_name = self._selected_action_name()
        action = self.actions.get(action_name) if action_name else None
        if action is None:
            self.main_summary.setText("")
            self.main_timeline.set_action(None)
            return
        if not choreo_script.is_action(action):
            self.main_summary.setText("Unsupported (old) format – please recreate this action.")
            self.main_timeline.set_action(None)
            return

        interruptible = "yes" if action.get("interruptible", True) else "no"
        self.main_summary.setText(
            f"Duration {_action_duration(action):g} s   |   Interruptible: {interruptible}"
            f"   |   Status: {self._sync_status(action_name)}")
        self.main_timeline.set_action(action)

    def _move_action(self, offset):
        action_name = self._selected_action_name()
        if not action_name:
            QMessageBox.warning(self, "Warning", "Please select an action to move.")
            return
        keys = list(self.actions.keys())
        idx = keys.index(action_name)
        new_idx = idx + offset
        if not 0 <= new_idx < len(keys):
            return
        keys[idx], keys[new_idx] = keys[new_idx], keys[idx]
        self.actions = {k: self.actions[k] for k in keys}
        self.save_actions()
        self.update_action_list()
        self._select_action(action_name)

    def on_add_new_action(self):
        name, ok = QInputDialog.getText(self, "New Action", "Enter action name:")
        if not ok or not name:
            return
        if name in self.actions:
            QMessageBox.warning(self, "Warning", "Action name already exists.")
            return
        if not choreo_script.is_valid_name(name):
            QMessageBox.warning(self, "Warning", INVALID_NAME_MESSAGE)
            return
        self._open_editor(name, _new_action())

    def on_edit_action(self):
        action_name = self._selected_action_name()
        if not action_name:
            QMessageBox.warning(self, "Warning", "Please select an action to edit.")
            return
        action = self.actions.get(action_name)
        if not choreo_script.is_action(action):
            reply = QMessageBox.question(
                self, "Edit Action",
                f"'{action_name}' uses the old pose-sequence format, which is no longer supported.\n"
                "Start over with an empty action?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return
            action = _new_action()
        self._open_editor(action_name, copy.deepcopy(action))

    def on_rename_action(self, old_name):
        """更名 action，並同步更新 sets.json 中引用它的 set"""
        if old_name not in self.actions:
            return
        self._select_action(old_name)

        new_name, ok = QInputDialog.getText(self, "Rename Action", "Enter new action name:", text=old_name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == old_name:
            return
        if new_name in self.actions:
            QMessageBox.warning(self, "Warning", "Action name already exists.")
            return
        if not choreo_script.is_valid_name(new_name):
            QMessageBox.warning(self, "Warning", INVALID_NAME_MESSAGE)
            return

        self.actions = data_refs.rename_key(self.actions, old_name, new_name)
        self.save_actions()
        changed = self._rename_action_references(old_name, new_name)
        self.update_action_list()
        self._select_action(new_name)

        # 舞曲庫以名稱識別，舊名的已發佈版本不會自動移除
        message = f"Action renamed to '{new_name}'. Publish it again to use the new name on the robot."
        if changed:
            message += f"\nUpdated references in {changed} set(s)."
        QMessageBox.information(self, "Rename Action", message)

    def _rename_action_references(self, old_name, new_name):
        """回傳更新的 set 數；讀寫失敗時顯示錯誤並回傳 0"""
        sets = self._load_json(SETS_FILE)
        changed = data_refs.rename_action_in_sets(sets, old_name, new_name)
        if not changed:
            return 0
        try:
            with open(SETS_FILE, 'w', encoding='utf-8') as f:
                json.dump(sets, f, indent=4, ensure_ascii=False)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to update action references in sets: {e}")
            return 0
        return changed

    def on_delete_action(self, action_name):
        if action_name not in self.actions:
            return
        self._select_action(action_name)
        reply = QMessageBox.question(
            self, "Confirm Delete",
            f"Are you sure you want to delete action '{action_name}'?\n"
            "(The published copy on the robot is not removed.)",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes and action_name in self.actions:
            del self.actions[action_name]
            self.save_actions()
            self.update_action_list()

    # ------------------------------------------------------------------ #
    #  CSV import / export
    # ------------------------------------------------------------------ #

    def _load_csv_config(self):
        try:
            return motion_csv.load_config(MOTION_CSV_CONFIG)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Error", f"Invalid {MOTION_CSV_CONFIG}: {e}")
            return None

    def _group_joints(self):
        """{group: [joint]}：有 ROS 時以 SRDF 為準，否則取既有 pose 中該 group 出現過的 joint。"""
        result = {}
        for group in self._all_groups():
            joints = list(self.ros_context.get_group_joints_with_limits(group)) if self.ros_context else []
            if not joints:
                for pose in self.poses.values():
                    joints.extend(j for j in pose.get(group, {}) if j not in joints)
            if joints:
                result[group] = joints
        return result

    def _import_name_error(self, name):
        """匯入用的名稱同時是 action 與 pose session 名稱；可用時回傳 None。"""
        if not choreo_script.is_valid_name(name):
            return INVALID_NAME_MESSAGE
        if name in self.actions:
            return f"Action '{name}' already exists."
        if name in self.pose_store.session_names():
            return f"Pose session '{name}' already exists."
        return None

    def on_import_csv(self):
        """CSV 每個被選為 keyframe 的 frame 建成 pose（新 session），並建立引用它們的 action。"""
        config = self._load_csv_config()
        if config is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import CSV", self._csv_dir, CSV_FILE_FILTER)
        if not path:
            return
        self._csv_dir = os.path.dirname(path)
        try:
            table = motion_csv.read_csv(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import CSV", f"Cannot read {os.path.basename(path)}:\n{e}")
            return

        # 以磁碟上最新的 pose / action 檢查名稱衝突
        self.load_data()
        name, fps, lead_in = (_name_from_filename(path), float(config["default_fps"]),
                              float(config["lead_in_sec"]))
        while True:
            dialog = _CsvImportDialog(name, fps, lead_in, self)
            if dialog.exec() != QDialog.Accepted:
                return
            name, fps, lead_in = dialog.values()
            error = self._import_name_error(name)
            if error is None:
                break
            QMessageBox.warning(self, "Import CSV", error)

        try:
            result = motion_csv.build_import(
                table, self._group_joints(), fps=fps, lead_in_sec=lead_in, config=config,
                pose_ref=lambda pose: pose_store.full_name(name, pose))
            self.pose_store.add_session_with_poses(name, result.poses)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import CSV", f"Import failed: {e}")
            return

        self.actions[name] = result.action
        self.save_actions()
        self.poses = self.pose_store.flatten()
        self.update_action_list()
        self.update_session_filter()
        self._select_action(name)
        QMessageBox.information(self, "Import CSV", self._import_summary(name, table, result))

    @staticmethod
    def _import_summary(name, table, result):
        lines = [
            f"Created action '{name}' ({result.duration:g} s) from {len(table.frames)} frames,",
            f"with {len(result.poses)} poses in session '{name}'.",
            "",
            "Keyframes per group:",
        ]
        lines.extend(f"  {group}: {len(keyframes)}" for group, keyframes in result.action["tracks"].items())
        if result.ignored_columns:
            lines += ["", "Ignored columns (not in any group):", "  " + ", ".join(result.ignored_columns)]
        if result.missing_joints:
            lines += ["", "Joints missing from the CSV (not controlled):"]
            lines.extend(f"  {group}: {', '.join(joints)}" for group, joints in result.missing_joints.items())
        return "\n".join(lines)

    def on_export_csv(self):
        """依 fps 取樣選取的 action 輸出 CSV，keyframe 之間依各段 interp 計算。"""
        action_name = self._selected_action_name()
        if not action_name:
            QMessageBox.warning(self, "Warning", "Please select an action to export.")
            return
        config = self._load_csv_config()
        if config is None:
            return
        fps, ok = QInputDialog.getDouble(
            self, "Export CSV", "Frame rate (fps):", float(config["default_fps"]), *CSV_FPS_RANGE, 2)
        if not ok:
            return
        try:
            frame_count, values = motion_csv.sample_action(self.actions.get(action_name), self.poses, fps)
        except ValueError as e:
            QMessageBox.warning(self, "Export CSV", f"Cannot export '{action_name}': {e}")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", os.path.join(self._csv_dir, f"{action_name}.csv"), CSV_FILE_FILTER)
        if not path:
            return
        self._csv_dir = os.path.dirname(path)
        try:
            motion_csv.write_csv(path, motion_csv.export_columns(config, values), values, frame_count,
                                 int(config["export_decimals"]))
        except OSError as e:
            QMessageBox.critical(self, "Export CSV", f"Failed to write {path}: {e}")
            return
        QMessageBox.information(self, "Export CSV", f"Exported {frame_count} frames ({fps:g} fps) to\n{path}")

    # ------------------------------------------------------------------ #
    #  Edit view
    # ------------------------------------------------------------------ #

    def _open_editor(self, name, action):
        self.current_editing_action = name
        self.current_action = action
        self.current_action.setdefault("interruptible", True)
        self.current_action.setdefault("tracks", {})
        for group in self.current_action["tracks"]:
            self._sort_keyframes(group)

        self.edit_title.setText(f"Editing: {name}")
        self.chk_interruptible.blockSignals(True)
        self.chk_interruptible.setChecked(bool(self.current_action["interruptible"]))
        self.chk_interruptible.blockSignals(False)

        self._rebuild_group_tabs()
        self.stacked_widget.setCurrentWidget(self.edit_view)

    def _rebuild_group_tabs(self):
        self.group_tabs.blockSignals(True)
        self.group_tabs.clear()
        # 舊分頁的表格不再使用；先擋 signal 再刪除，避免開啟中的編輯器回寫到新的 action
        for table in self.group_tables.values():
            table.blockSignals(True)
            table.deleteLater()
        self.group_tables = {}
        for group in self._all_groups():
            table = self._create_keyframe_table()
            table.itemChanged.connect(lambda item, g=group: self._on_item_edited(g, item))
            self.group_tables[group] = table
            self.group_tabs.addTab(table, group)
            self._populate_group_table(group)
        self.group_tabs.blockSignals(False)
        self._refresh_edit_timeline()

    def _current_group(self):
        index = self.group_tabs.currentIndex()
        groups = list(self.group_tables.keys())
        return groups[index] if 0 <= index < len(groups) else None

    def _select_group_tab(self, group):
        groups = list(self.group_tables.keys())
        if group in groups:
            self.group_tabs.setCurrentIndex(groups.index(group))

    def _keyframes(self, group):
        return self.current_action["tracks"].setdefault(group, [])

    def _sort_keyframes(self, group):
        """依 t 排序；t 不合法的放最後，讓使用者看得到並修正。"""
        def key(keyframe):
            try:
                return (0, choreo_script.keyframe_time(keyframe))
            except ValueError:
                return (1, 0.0)
        self._keyframes(group).sort(key=key)

    @staticmethod
    def _new_item(editable):
        item = QTableWidgetItem()
        if not editable:
            item.setFlags(_READONLY_ITEM_FLAGS)
        item.setTextAlignment(Qt.AlignCenter)
        return item

    def _populate_group_table(self, group, select_keyframe=None):
        """就地更新表格內容：列以 index 對應 keyframe，數值存在 item 中，由 _KeyframeDelegate 編輯。"""
        table = self.group_tables[group]
        keyframes = self._keyframes(group)

        # 程式寫入不觸發 itemChanged，避免回寫資料
        table.blockSignals(True)
        table.setRowCount(len(keyframes))

        bg_color = QColor("#18a0a8")
        for row, keyframe in enumerate(keyframes):
            item_pose = table.item(row, COL_POSE)
            if item_pose is None:
                item_pose = self._new_item(editable=False)
                item_pose.setBackground(bg_color)
                table.setItem(row, COL_POSE, item_pose)
                table.setItem(row, COL_TIME, self._new_item(editable=True))
                table.setItem(row, COL_INTERP, self._new_item(editable=True))
            item_pose.setText(keyframe.get("pose", ""))

            try:
                t = choreo_script.keyframe_time(keyframe)
            except ValueError:
                t = 0.0
            table.item(row, COL_TIME).setData(Qt.EditRole, float(t))

            interp = keyframe.get("interp", "") or ""
            item_interp = table.item(row, COL_INTERP)
            item_interp.setData(INTERP_ROLE, interp)
            item_interp.setText(INTERP_LABELS.get(interp, interp))

            if keyframe is select_keyframe:
                table.selectRow(row)
        table.blockSignals(False)
        # 不會觸發 itemChanged 的寫入不會自動重繪
        table.viewport().update()

        index = list(self.group_tables.keys()).index(group)
        self.group_tabs.setTabText(index, f"{group} ({len(keyframes)})" if keyframes else group)

    def _refresh_edit_timeline(self):
        self.edit_timeline.set_action(self.current_action, list(self.group_tables.keys()))
        self.edit_timeline.set_highlight(self._current_group())

    def _on_item_edited(self, group, item):
        """使用者經 _KeyframeDelegate 編輯 t / interp 後寫回 keyframe。"""
        keyframes = self._keyframes(group)
        row = item.row()
        if not 0 <= row < len(keyframes):
            return
        keyframe = keyframes[row]

        if item.column() == COL_INTERP:
            keyframe["interp"] = item.data(INTERP_ROLE) or ""
            return
        if item.column() != COL_TIME:
            return

        keyframe["t"] = round(float(item.data(Qt.EditRole)), TIME_DECIMALS)
        order = list(keyframes)
        self._sort_keyframes(group)
        if any(a is not b for a, b in zip(keyframes, order)):
            # 順序改變：延到下一輪事件迴圈再更新表格，不在編輯器寫回的 signal 中改動它
            QTimer.singleShot(0, lambda: self._refresh_group_table(group, keyframe))
        self._refresh_edit_timeline()

    def _refresh_group_table(self, group, select_keyframe=None):
        # 延遲執行時分頁可能已被重建（Save / Cancel 後重新編輯），確認仍存在
        if group in self.group_tables:
            self._populate_group_table(group, select_keyframe=select_keyframe)

    def _on_interruptible_toggled(self, checked):
        self.current_action["interruptible"] = checked

    def on_add_keyframe(self):
        group = self._current_group()
        items = self.pose_list_widget.selectedItems()
        if not group or not items:
            return
        pose_name = items[0].text()
        if not self.poses.get(pose_name, {}).get(group):
            QMessageBox.warning(self, "Warning", f"Pose '{pose_name}' has no joints of group '{group}'.")
            return

        keyframes = self._keyframes(group)
        last_t = 0.0
        for kf in keyframes:
            try:
                last_t = max(last_t, choreo_script.keyframe_time(kf))
            except ValueError:
                continue
        keyframe = {"pose": pose_name, "t": round(last_t + choreo_script.DEFAULT_KEYFRAME_STEP_SEC, 3),
                    "interp": ""}
        keyframes.append(keyframe)
        self._sort_keyframes(group)
        self._populate_group_table(group, select_keyframe=keyframe)
        self._refresh_edit_timeline()

    def on_remove_keyframe(self):
        group = self._current_group()
        if not group:
            return
        table = self.group_tables[group]
        keyframes = self._keyframes(group)
        row = table.currentRow()
        if not 0 <= row < len(keyframes):
            return
        keyframes.pop(row)
        next_keyframe = keyframes[min(row, len(keyframes) - 1)] if keyframes else None
        self._populate_group_table(group, select_keyframe=next_keyframe)
        self._refresh_edit_timeline()

    def _cleaned_action(self):
        """存檔用：去掉沒有 keyframe 的 group。"""
        return {
            "interruptible": bool(self.current_action.get("interruptible", True)),
            "tracks": {g: kfs for g, kfs in self.current_action["tracks"].items() if kfs},
        }

    def _save_current_action(self):
        if not self.current_editing_action:
            return
        self.actions[self.current_editing_action] = copy.deepcopy(self._cleaned_action())
        self.save_actions()
        self.update_action_list()
        self._select_action(self.current_editing_action)

    def on_save_action(self):
        self._save_current_action()
        self.stacked_widget.setCurrentWidget(self.main_view)

    def on_cancel_edit(self):
        reply = QMessageBox.question(
            self, "Cancel", "Discard unsaved changes?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.stacked_widget.setCurrentWidget(self.main_view)
            self.load_data()

    # ------------------------------------------------------------------ #
    #  Choreo
    # ------------------------------------------------------------------ #

    def _build_content(self, action):
        """組出腳本文字；失敗時顯示原因並回傳 None。"""
        try:
            return choreo_script.serialize(choreo_script.build_action_script(action, self.poses))
        except ValueError as e:
            QMessageBox.warning(self, "Warning", f"Invalid action: {e}")
            return None

    def _local_sha(self, action_name):
        try:
            script = choreo_script.build_action_script(self.actions.get(action_name), self.poses)
        except ValueError:
            return None
        return choreo_script.sha256(choreo_script.serialize(script))

    def _sync_status(self, action_name):
        if not choreo_script.is_valid_name(action_name):
            return STATUS_INVALID
        local_sha = self._local_sha(action_name)
        if local_sha is None:
            return STATUS_INVALID
        published_sha = self.published.get(action_name)
        if published_sha is None:
            return STATUS_UNPUBLISHED
        return STATUS_SYNCED if published_sha == local_sha else STATUS_MODIFIED

    def refresh_published(self):
        if not self.ros_context:
            return
        self.ros_context.choreo_manager.list_choreos(
            lambda ok, listing: self.choreos_listed.emit(ok, listing))

    def _on_choreos_listed(self, success, listing):
        if success:
            self.published = listing
        self.update_action_list()

    def _check_ros(self):
        if not self.ros_context:
            QMessageBox.warning(self, "Error", "ROS Context not available.")
            return False
        return True

    def on_preview_action(self):
        """試播編輯中的內容（不存檔、不發佈）。"""
        if not self._check_ros():
            return
        content = self._build_content(self._cleaned_action())
        if content is None:
            return
        self.ros_context.choreo_manager.play(
            content=content,
            on_done=lambda ok, msg: self.play_finished.emit("Preview", ok, msg),
        )

    def on_publish_action(self):
        """存檔後發佈到機器人舞曲庫（同名覆寫）。"""
        if not self._check_ros() or not self.current_editing_action:
            return
        name = self.current_editing_action
        if not choreo_script.is_valid_name(name):
            QMessageBox.warning(
                self, "Warning",
                f"'{name}' cannot be published: names may only contain a-z, 0-9, '_' and '-'.")
            return
        content = self._build_content(self._cleaned_action())
        if content is None:
            return

        self._save_current_action()
        self.ros_context.choreo_manager.publish(
            name, content,
            on_done=lambda ok, msg, sha: self.publish_finished.emit(name, ok, msg),
        )

    def _on_publish_finished(self, name, success, message):
        if success:
            QMessageBox.information(self, "Publish", f"Action '{name}' published.")
        else:
            QMessageBox.warning(self, "Publish Failed", message)
        self.refresh_published()

    def on_play_action(self):
        """正式播放：依名稱播放機器人舞曲庫中已發佈的版本。"""
        action_name = self._selected_action_name()
        if not action_name:
            QMessageBox.warning(self, "Warning", "Please select an action to play.")
            return
        if not self._check_ros():
            return

        status = self._sync_status(action_name)
        if status == STATUS_INVALID:
            QMessageBox.warning(self, "Warning", f"Action '{action_name}' cannot be published or played.")
            return
        if status == STATUS_UNPUBLISHED:
            QMessageBox.warning(self, "Warning", f"Action '{action_name}' is not published yet.")
            return
        if status == STATUS_MODIFIED:
            reply = QMessageBox.question(
                self, "Play",
                f"Action '{action_name}' has local changes that are not published.\n"
                "Play the published version anyway?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return

        self.ros_context.choreo_manager.play(
            name=action_name,
            history=(action_name, "Manual (Play)"),
            on_done=lambda ok, msg: self.play_finished.emit("Play", ok, msg),
        )

    def on_stop(self):
        if self.ros_context:
            self.ros_context.choreo_manager.stop()

    def _on_play_finished(self, title, success, message):
        if not success and message != STOPPED_MESSAGE:
            QMessageBox.warning(self, f"{title} Failed", message)
