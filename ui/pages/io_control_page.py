"""External Interface page – 啟動與外部系統（Agent / VLA）連線所需的指令。"""
import subprocess
import platform
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout
from PySide6.QtCore import Qt
from .base_page import BasePage
from ..external_commands import (
    CommandOverrides, CommandSpec, SectionSpec,
    load_definition, load_overrides, save_overrides,
)

CARD_STYLE = """
    QFrame#connectCard {
        background-color: #0f3548;
        border-radius: 6px;
        border: 1px solid #133a4c;
    }
"""
HEADER_STYLE = """
    color: #2acaea;
    font-size: 16px;
    font-weight: bold;
    border-bottom: 1px solid #133a4c;
    padding-bottom: 8px;
"""
NAME_STYLE = "color: #e8f4f8; font-size: 14px; font-weight: 600;"
COMMAND_STYLE = """
    QLineEdit {
        background-color: #0e3a4a;
        color: #2acaea;
        border: 1px solid #1a6a7a;
        border-radius: 4px;
        padding: 4px 8px;
        min-height: 22px;
        font-family: Consolas, Monaco, monospace;
        font-size: 12px;
    }
    QLineEdit:focus {
        border: 1px solid #2acaea;
    }
"""
RESET_BUTTON_STYLE = """
    QPushButton {
        background-color: #0e3a4a;
        color: #e8f4f8;
        border: 1px solid #1a6a7a;
        border-radius: 4px;
        padding: 6px 10px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover {
        background-color: #1a6a7a;
        color: #ffffff;
    }
    QPushButton:disabled {
        color: #4a7a8c;
        border: 1px solid #133a4c;
    }
"""
ERROR_STYLE = "color: #ff6b6b; font-size: 13px;"
RUN_BUTTON_STYLE = """
    QPushButton {
        background-color: #1a9a8a;
        color: #ffffff;
        font-size: 13px;
        font-weight: bold;
        border-radius: 4px;
        padding: 6px 14px;
    }
    QPushButton:hover {
        background-color: #2acaea;
        color: #0f3548;
    }
"""


def run_command_in_terminal(cmd: str):
    """開一個新的 terminal 執行指令（與 SettingPage._run_command_in_terminal 相同邏輯）。"""
    system_name = platform.system()
    if system_name == "Linux":
        try:
            subprocess.Popen(["gnome-terminal", "--", "bash", "-c", f"{cmd}; exec bash"])
        except FileNotFoundError:
            try:
                # 加上 -fa monospace 防止特定字型缺少的報錯
                subprocess.Popen(["xterm", "-fa", "monospace", "-fs", "12", "-hold", "-e", f"{cmd}; exec bash"])
            except FileNotFoundError:
                subprocess.Popen(["bash", "-c", f"{cmd}"])
    elif system_name == "Windows":
        subprocess.Popen(f'start cmd /k "{cmd}"', shell=True)
    elif system_name == "Darwin":  # macOS
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{cmd}"'])


class IOControlPage(BasePage):
    def __init__(self, parent=None):
        super().__init__("External Interface", parent)
        self._overrides = load_overrides()

        try:
            sections = load_definition()
        except ValueError as e:
            lbl_error = QLabel(f"External interface config error: {e}")
            lbl_error.setWordWrap(True)
            lbl_error.setStyleSheet(ERROR_STYLE)
            self.content_layout.addWidget(lbl_error)
            return

        # 上下排列：實際指令通常很長（source ... && ros2 launch ...），並排會折行過多
        for section in sections:
            self.content_layout.addWidget(self._build_card(section))

    def _build_card(self, section: SectionSpec) -> QFrame:
        card = QFrame()
        card.setObjectName("connectCard")
        card.setStyleSheet(CARD_STYLE)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(15)

        lbl_header = QLabel(section.title)
        lbl_header.setStyleSheet(HEADER_STYLE)
        card_layout.addWidget(lbl_header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        for row, command in enumerate(section.commands):
            lbl_name = QLabel(command.name)
            lbl_name.setStyleSheet(NAME_STYLE)

            txt_cmd = QLineEdit(self._overrides.effective(section, command))
            txt_cmd.setStyleSheet(COMMAND_STYLE)
            txt_cmd.setPlaceholderText(command.default)
            txt_cmd.setToolTip(f"Default: {command.default}")

            btn_reset = QPushButton("↺ Reset")
            btn_reset.setStyleSheet(RESET_BUTTON_STYLE)
            btn_reset.setToolTip("Restore the default command")
            btn_reset.setEnabled(txt_cmd.text() != command.default)

            btn_run = QPushButton("🚀 Run")
            btn_run.setStyleSheet(RUN_BUTTON_STYLE)

            # 輸入時即更新記憶體中的覆寫，離開欄位時才寫檔，避免每打一個字就存一次
            txt_cmd.textChanged.connect(
                lambda text, s=section, c=command, b=btn_reset: self._on_command_edited(s, c, b, text)
            )
            txt_cmd.editingFinished.connect(lambda: save_overrides(self._overrides))
            btn_reset.clicked.connect(lambda _checked=False, s=section, c=command, t=txt_cmd: self._reset_command(s, c, t))
            btn_run.clicked.connect(lambda _checked=False, t=txt_cmd: self._run(t))

            grid.addWidget(lbl_name, row, 0, Qt.AlignVCenter)
            grid.addWidget(txt_cmd, row, 1)
            grid.addWidget(btn_reset, row, 2, Qt.AlignVCenter)
            grid.addWidget(btn_run, row, 3, Qt.AlignVCenter)

        card_layout.addLayout(grid)
        return card

    def _on_command_edited(self, section: SectionSpec, command: CommandSpec,
                           btn_reset: QPushButton, text: str):
        self._overrides.set(section, command, text)
        btn_reset.setEnabled(text != command.default)

    def _reset_command(self, section: SectionSpec, command: CommandSpec, txt_cmd: QLineEdit):
        txt_cmd.setText(command.default)  # 觸發 textChanged，覆寫會一併移除
        save_overrides(self._overrides)

    def _run(self, txt_cmd: QLineEdit):
        cmd = txt_cmd.text().strip()
        if not cmd:
            return
        # 直接按 Run 時欄位不一定已觸發 editingFinished，先存檔確保執行過的指令有被記住
        save_overrides(self._overrides)
        run_command_in_terminal(cmd)
