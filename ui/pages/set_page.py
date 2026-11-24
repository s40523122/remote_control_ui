"""JoyStick page – virtual joystick / gamepad control (stub)."""
# from PySide6.QtWidgets import QLabel
# from PySide6.QtCore import Qt
# from .base_page import BasePage


# class JoyStickPage(BasePage):
#     def __init__(self, parent=None):
#         super().__init__("JoyStick", parent)
#         placeholder = QLabel("Virtual joystick interface will be placed here.")
#         placeholder.setAlignment(Qt.AlignTop | Qt.AlignLeft)
#         placeholder.setStyleSheet("color: #7fb8cc; font-size: 13px;")
#         self.content_layout.addWidget(placeholder)



# ==========================================
import json
import os
import random

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QLabel,
    QPushButton,
    QInputDialog,
    QMessageBox,
    QFrame,
    QAbstractItemView,
    QStackedWidget
)

from PySide6.QtCore import Qt, Signal

from .base_page import BasePage
from ui.list_item_delegate import ListItemDelegate
from src import data_refs
from ros.choreo_manager import STOPPED_MESSAGE


SETS_FILE = os.path.join(
    os.path.dirname(
        os.path.dirname(
            os.path.dirname(__file__)
        )
    ),
    "sets.json"
)

ACTIONS_FILE = os.path.join(
    os.path.dirname(
        os.path.dirname(
            os.path.dirname(__file__)
        )
    ),
    "actions.json"
)

# 底部按鈕列的獨立底框（同 Action 頁）
BOTTOM_STYLE = "background-color: #0b2938; border-radius: 4px;"



class SetPage(BasePage):

    # 播放結果由 ROS executor thread 回傳，經 signal 轉回 UI thread 顯示
    play_finished = Signal(str, bool, str)  # action_name, success, message

    def __init__(self, ros_context=None, parent=None):

        super().__init__("Set", parent)

        self.ros_context = ros_context

        self.play_finished.connect(self._on_play_finished)


        # 清除 BasePage 原 layout
        while self.content_layout.count():

            item = self.content_layout.takeAt(0)

            widget = item.widget()

            if widget:
                widget.deleteLater()

        # 移除 BasePage 尾端的 stretch，讓內容撐滿整頁（否則列表只佔上半部）
        if self._root_layout.count() > 0:
            item = self._root_layout.itemAt(self._root_layout.count() - 1)
            if item.spacerItem():
                self._root_layout.removeItem(item)



        self.sets = {}

        self.actions = {}


        self.current_editing_set = None

        self.current_actions = []



        self.stacked_widget = QStackedWidget()

        self.content_layout.addWidget(
            self.stacked_widget
        )



        self._build_main_view()

        self._build_edit_view()



        self.stacked_widget.addWidget(
            self.main_view
        )

        self.stacked_widget.addWidget(
            self.edit_view
        )



        self.load_data()


    def showEvent(self, event):
        super().showEvent(event)
        # 其他頁面可能改過 actions.json / sets.json（例如 action 更名），回主畫面時重新載入；
        # 編輯中不重載，避免覆蓋尚未存檔的內容
        if self.stacked_widget.currentWidget() is self.main_view:
            self.load_data()



    # -------------------------------------------------
    # Data
    # -------------------------------------------------


    def load_data(self):

        # Load actions

        if os.path.exists(ACTIONS_FILE):

            try:

                with open(
                    ACTIONS_FILE,
                    "r",
                    encoding="utf-8"
                ) as f:

                    self.actions = json.load(f)

            except Exception:

                self.actions = {}

        else:

            self.actions = {}



        # Load sets

        if os.path.exists(SETS_FILE):

            try:

                with open(
                    SETS_FILE,
                    "r",
                    encoding="utf-8"
                ) as f:

                    self.sets = json.load(f)

            except Exception:

                self.sets = {}

        else:

            self.sets = {}



        self.update_set_list()

        self.update_action_source_list()



    def save_sets(self):

        try:

            with open(
                SETS_FILE,
                "w",
                encoding="utf-8"
            ) as f:

                json.dump(
                    self.sets,
                    f,
                    indent=4,
                    ensure_ascii=False
                )


        except Exception as e:

            QMessageBox.critical(
                self,
                "Error",
                f"Failed saving sets: {e}"
            )


    # -------------------------------------------------
    # UI Helper
    # -------------------------------------------------

    def _create_list_panel(self, title):

        panel = QFrame()

        panel.setStyleSheet("""
            QFrame {
                background-color:#0f3548;
                border-radius:4px;
            }
        """)


        layout = QVBoxLayout(panel)

        layout.setContentsMargins(
            0,0,0,0
        )

        layout.setSpacing(0)



        label = QLabel(title)

        label.setStyleSheet("""
            QLabel {
                background-color:#a4c8e1;
                color:black;
                font-size:16px;
                padding:8px 12px;
            }
        """)


        layout.addWidget(label)



        list_widget = QListWidget()


        list_widget.setSelectionMode(
            QAbstractItemView.SingleSelection
        )


        list_widget.setStyleSheet("""
            QListWidget {

                background-color:#0e3a4a;
                color:#7fb8cc;
                border:none;
                padding:10px;

            }


            QListWidget::item {

                background-color:#0e3a4a;

                border:1px solid #1a6a7a;

                border-radius:4px;

                padding:10px;

                margin-bottom:5px;

            }


            QListWidget::item:selected {

                background-color:#4ba3e3;

                color:white;

            }

        """)


        layout.addWidget(list_widget)


        return panel, list_widget




    def _bottom_bar(self, buttons):
        """底部按鈕列：獨立深色底框，置於頁面最下方"""
        panel = QFrame()
        panel.setStyleSheet(BOTTOM_STYLE)
        bar_layout = QHBoxLayout(panel)
        bar_layout.setContentsMargins(20, 15, 20, 15)
        bar_layout.setSpacing(20)
        for button in buttons:
            bar_layout.addWidget(button)
        return panel


    def _button_style(self):

        return """
        QPushButton {

            background-color:#1b4b5e;

            color:#e8f4f8;

            border:1px solid #1a6a7a;

            border-radius:4px;

            padding:10px;

            font-size:14px;

        }


        QPushButton:hover {

            background-color:#24637a;

        }


        QPushButton:pressed {

            background-color:#143745;

        }

        """




    # -------------------------------------------------
    # Main View
    # -------------------------------------------------

    def _build_main_view(self):


        self.main_view = QWidget()


        layout = QVBoxLayout(
            self.main_view
        )

        layout.setContentsMargins(0, 0, 0, 0)

        layout.setSpacing(15)



        top = QHBoxLayout()

        top.setSpacing(15)



        # ----------------------
        # Set List
        # ----------------------

        self.set_panel, self.set_list = (
            self._create_list_panel(
                "Set List"
            )
        )


        # 每列內嵌更名 / 刪除圖示
        set_delegate = ListItemDelegate(self.set_list, show_actions=True)
        set_delegate.rename_requested.connect(
            lambda index: self.on_rename_set(index.data(Qt.UserRole))
        )
        set_delegate.delete_requested.connect(
            lambda index: self.on_delete_set(index.data(Qt.UserRole))
        )
        self.set_list.setItemDelegate(set_delegate)

        self.set_list.itemSelectionChanged.connect(
            self.on_set_selected
        )

        # Set 順序即外部呼叫用的編號，排序按鈕放在列表下方（同 Action 頁）
        small_style = (
            self._button_style()
            .replace("padding:10px;", "padding:6px;")
            .replace("font-size:14px;", "font-size:12px;")
        )
        order_layout = QHBoxLayout()
        order_layout.setContentsMargins(10, 5, 10, 10)
        order_layout.setSpacing(10)
        for text, offset in (("▲ Move UP", -1), ("▼ Move Down", 1)):
            button = QPushButton(text)
            button.setStyleSheet(small_style)
            button.clicked.connect(
                lambda _=False, o=offset: self._move_set(o)
            )
            order_layout.addWidget(button)
        self.set_panel.layout().addLayout(order_layout)


        top.addWidget(
            self.set_panel,
            1
        )



        # ----------------------
        # Action List in Set
        # ----------------------

        self.set_action_panel, self.set_action_list = (
            self._create_list_panel(
                "Actions In Set"
            )
        )


        top.addWidget(
            self.set_action_panel,
            2
        )



        layout.addLayout(
            top,
            1
        )



        # ----------------------
        # Bottom buttons
        # ----------------------

        style = self._button_style()



        self.btn_add = QPushButton(
            "Add Set"
        )

        self.btn_add.setStyleSheet(style)

        self.btn_add.clicked.connect(
            self.on_add_set
        )



        self.btn_edit = QPushButton(
            "Edit Set"
        )

        self.btn_edit.setStyleSheet(style)

        self.btn_edit.clicked.connect(
            self.on_edit_set
        )



        self.btn_play = QPushButton(
            "Play Random"
        )


        self.btn_play.setStyleSheet("""
        QPushButton {

            background-color:#d100a3;

            color:white;

            border-radius:4px;

            padding:10px;

            font-size:14px;

        }

        QPushButton:hover {

            background-color:#e600b3;

        }

        """)


        self.btn_play.clicked.connect(
            self.on_play_set
        )



        layout.addWidget(self._bottom_bar([
            self.btn_add, self.btn_edit, self.btn_play,
        ]))





    # -------------------------------------------------
    # Edit View
    # -------------------------------------------------

    def _build_edit_view(self):


        self.edit_view = QWidget()


        layout = QVBoxLayout(
            self.edit_view
        )

        layout.setContentsMargins(0, 0, 0, 0)

        layout.setSpacing(15)


        top = QHBoxLayout()




        # Available Action

        self.available_panel, self.available_list = (
            self._create_list_panel(
                "Available Actions"
            )
        )


        top.addWidget(
            self.available_panel,
            1
        )



        # Arrow

        mid = QVBoxLayout()

        mid.setAlignment(
            Qt.AlignCenter
        )



        arrow_style = """

        QPushButton {

            background-color:transparent;

            color:#2acaea;

            font-size:36px;

            border:none;

        }


        QPushButton:hover {

            color:#4ba3e3;

        }

        """



        self.btn_add_action = QPushButton(
            "▶"
        )

        self.btn_add_action.setStyleSheet(
            arrow_style
        )


        self.btn_add_action.clicked.connect(
            self.add_action_to_set
        )



        self.btn_remove_action = QPushButton(
            "◀"
        )

        self.btn_remove_action.setStyleSheet(
            arrow_style
        )


        self.btn_remove_action.clicked.connect(
            self.remove_action_from_set
        )



        mid.addWidget(
            self.btn_add_action
        )

        mid.addWidget(
            self.btn_remove_action
        )


        top.addLayout(mid)




        # Current Set

        self.current_panel, self.current_list = (
            self._create_list_panel(
                "Set Actions"
            )
        )


        top.addWidget(
            self.current_panel,
            1
        )



        layout.addLayout(
            top,
            1
        )



        # Bottom

        style = self._button_style()



        self.btn_up = QPushButton(
            "Move UP"
        )

        self.btn_up.setStyleSheet(style)

        self.btn_up.clicked.connect(
            self.move_up
        )



        self.btn_down = QPushButton(
            "Move Down"
        )

        self.btn_down.setStyleSheet(style)

        self.btn_down.clicked.connect(
            self.move_down
        )



        self.btn_save = QPushButton(
            "Save"
        )

        self.btn_save.setStyleSheet("""
        QPushButton {

            background-color:#ffc107;

            color:black;

            border:none;

            border-radius:4px;

            padding:10px;

            font-size:14px;

            font-weight:bold;

        }

        QPushButton:hover {

            background-color:#ffca28;

        }
        """)


        self.btn_save.clicked.connect(
            self.save_edit
        )



        layout.addWidget(self._bottom_bar([
            self.btn_up, self.btn_down, self.btn_save,
        ]))
    # -------------------------------------------------
    # UI Update
    # -------------------------------------------------

    def update_set_list(self):

        current = None

        items = self.set_list.selectedItems()

        if items:

            current = items[0].data(
                Qt.UserRole
            )


        self.set_list.clear()


        for name in self.sets.keys():

            item = QListWidgetItem(
                name
            )


            item.setData(
                Qt.UserRole,
                name
            )


            self.set_list.addItem(
                item
            )


            if name == current:

                self.set_list.setCurrentItem(
                    item
                )





    def update_action_source_list(self):

        self.available_list.clear()


        for action in self.actions.keys():

            item = QListWidgetItem(
                action
            )

            item.setTextAlignment(
                Qt.AlignCenter
            )


            self.available_list.addItem(
                item
            )





    def update_current_action_list(self):

        self.current_list.clear()


        for action in self.current_actions:

            item = QListWidgetItem(
                action
            )

            item.setTextAlignment(
                Qt.AlignCenter
            )


            self.current_list.addItem(
                item
            )





    def update_main_set_actions(self):

        self.set_action_list.clear()


        items = self.set_list.selectedItems()

        if not items:

            return


        name = items[0].data(
            Qt.UserRole
        )


        for action in self.sets.get(
            name,
            []
        ):

            item = QListWidgetItem(
                action
            )


            item.setTextAlignment(
                Qt.AlignCenter
            )


            self.set_action_list.addItem(
                item
            )



    # -------------------------------------------------
    # Set Selection
    # -------------------------------------------------

    def on_set_selected(self):

        self.update_main_set_actions()



    # -------------------------------------------------
    # Add Set
    # -------------------------------------------------

    def on_add_set(self):

        name, ok = QInputDialog.getText(
            self,
            "New Set",
            "Set name:"
        )


        if not ok or not name:

            return


        if name in self.sets:

            QMessageBox.warning(
                self,
                "Warning",
                "Set already exists"
            )

            return



        self.current_editing_set = name

        self.current_actions = []


        self.update_current_action_list()


        self.stacked_widget.setCurrentWidget(
            self.edit_view
        )





    # -------------------------------------------------
    # Edit Set
    # -------------------------------------------------

    def on_edit_set(self):

        items = self.set_list.selectedItems()


        if not items:

            QMessageBox.warning(
                self,
                "Warning",
                "Select Set first"
            )

            return



        name = items[0].data(
            Qt.UserRole
        )


        self.current_editing_set = name


        self.current_actions = list(
            self.sets.get(
                name,
                []
            )
        )


        self.update_current_action_list()


        self.stacked_widget.setCurrentWidget(
            self.edit_view
        )





    # -------------------------------------------------
    # Delete Set
    # -------------------------------------------------

    def _select_set(self, name):
        for i in range(self.set_list.count()):
            if self.set_list.item(i).data(Qt.UserRole) == name:
                self.set_list.setCurrentRow(i)
                return


    def on_rename_set(self, old_name):
        """更名 set，保持原本順序（順序即外部呼叫用的編號）"""
        if old_name not in self.sets:
            return
        self._select_set(old_name)

        new_name, ok = QInputDialog.getText(
            self, "Rename Set", "Enter new set name:", text=old_name
        )
        new_name = new_name.strip()
        if not ok or not new_name or new_name == old_name:
            return
        if new_name in self.sets:
            QMessageBox.warning(self, "Warning", "Set already exists")
            return

        self.sets = data_refs.rename_key(self.sets, old_name, new_name)
        self.save_sets()
        self.update_set_list()
        self._select_set(new_name)


    def on_delete_set(self, name):
        if name not in self.sets:
            return
        self._select_set(name)

        reply = QMessageBox.question(
            self,
            "Delete",
            f"Delete Set {name}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            del self.sets[name]
            self.save_sets()
            self.update_set_list()
            self.set_action_list.clear()




    # -------------------------------------------------
    # Add Action into Set
    # -------------------------------------------------

    def add_action_to_set(self):

        items = self.available_list.selectedItems()


        if not items:

            return


        action = items[0].text()



        if action not in self.current_actions:

            self.current_actions.append(
                action
            )


        self.update_current_action_list()





    # -------------------------------------------------
    # Remove Action
    # -------------------------------------------------

    def remove_action_from_set(self):


        row = self.current_list.currentRow()


        if row < 0:

            return


        self.current_actions.pop(
            row
        )


        self.update_current_action_list()





    # -------------------------------------------------
    # Move
    # -------------------------------------------------

    def _move_set(self, offset):
        """調整 Set 在列表中的順序並立即存檔"""
        items = self.set_list.selectedItems()
        if not items:
            QMessageBox.warning(self, "Warning", "Please select a set to move.")
            return
        set_name = items[0].data(Qt.UserRole)
        keys = list(self.sets.keys())
        idx = keys.index(set_name)
        new_idx = idx + offset
        if not 0 <= new_idx < len(keys):
            return
        keys[idx], keys[new_idx] = keys[new_idx], keys[idx]
        self.sets = {k: self.sets[k] for k in keys}
        self.save_sets()
        # update_set_list 會依名稱保留原本的選取
        self.update_set_list()


    def move_up(self):

        row = self.current_list.currentRow()


        if row <= 0:

            return


        self.current_actions[row], \
        self.current_actions[row-1] = (

            self.current_actions[row-1],

            self.current_actions[row]

        )


        self.update_current_action_list()


        self.current_list.setCurrentRow(
            row-1
        )





    def move_down(self):

        row = self.current_list.currentRow()


        if row < 0:

            return


        if row >= len(
            self.current_actions
        )-1:

            return



        self.current_actions[row], \
        self.current_actions[row+1] = (

            self.current_actions[row+1],

            self.current_actions[row]

        )


        self.update_current_action_list()


        self.current_list.setCurrentRow(
            row+1
        )





    # -------------------------------------------------
    # Save
    # -------------------------------------------------

    def save_edit(self):

        if not self.current_editing_set:

            return



        self.sets[
            self.current_editing_set
        ] = list(
            self.current_actions
        )


        self.save_sets()


        self.update_set_list()



        self.stacked_widget.setCurrentWidget(
            self.main_view
        )
    # -------------------------------------------------
    # Play Random Action From Set
    # -------------------------------------------------

    def on_play_set(self):

        items = self.set_list.selectedItems()


        if not items:

            QMessageBox.warning(
                self,
                "Warning",
                "Please select a Set"
            )
            print("Warning： Please select a Set")
            return



        set_name = items[0].data(
            Qt.UserRole
        )



        action_candidates = self.sets.get(
            set_name,
            []
        )



        if not action_candidates:

            QMessageBox.warning(
                self,
                "Warning",
                "Set contains no Actions"
            )
            print("Warning： Set contains no Actions")
            return



        # Random choose

        action_name = random.choice(
            action_candidates
        )


        print(f"Random selected:\n{action_name}")
        # QMessageBox.information(
        #     self,
        #     "Play Set",
        #     f"Random selected:\n{action_name}"
        # )



        self.play_action(
            action_name
        )





    # -------------------------------------------------
    # Execute Action
    # -------------------------------------------------

    def play_action(self, action_name):


        if not self.ros_context:

            print(f"Error： ROS Context unavailable")
            QMessageBox.warning(
                self,
                "Error",
                "ROS Context unavailable"
            )

            return



        if action_name not in self.actions:

            print(f"Error： Action {action_name} not found")
            QMessageBox.warning(
                self,
                "Error",
                f"Action {action_name} not found"
            )

            return



        # 依名稱播放機器人舞曲庫中已發佈的版本
        self.ros_context.choreo_manager.play(
            name=action_name,
            history=(action_name, "Set(Random)"),
            on_done=lambda ok, msg: self.play_finished.emit(
                action_name, ok, msg
            )
        )

    def _on_play_finished(self, action_name, success, message):

        if not success and message != STOPPED_MESSAGE:

            QMessageBox.warning(
                self,
                "Play Failed",
                f"Action '{action_name}': {message}"
            )
