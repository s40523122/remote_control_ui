"""
Sidebar navigation widget.
Provides: Control, Pose, Action, Set, External Interface, History, Home, Setting.
Emits page_changed(int) when the user clicks a button.
"""
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QPushButton, QSizePolicy
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen, QBrush
import math


# Page index constants – used by MainWindow to switch QStackedWidget pages
PAGE_CONTROL    = 0
PAGE_POSE       = 1
PAGE_ACTION     = 2
PAGE_SET   = 3
PAGE_IO_CONTROL = 4
PAGE_HISTORY    = 5
PAGE_HOME       = 6
PAGE_SETTING    = 7


def _make_home_icon(size: int = 32) -> QIcon:
    """Draw a simple house icon and return it as QIcon."""
    px = QPixmap(size, size)
    px.fill(Qt.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.Antialiasing)

    w, h = size, size
    pen = QPen(QColor("#cce8f0"), 2.5)
    painter.setPen(pen)
    painter.setBrush(QBrush(QColor("#cce8f0")))

    # Roof triangle
    roof_pts = [
        (w * 0.5, h * 0.08),   # apex
        (w * 0.05, h * 0.50),  # left
        (w * 0.95, h * 0.50),  # right
    ]
    from PySide6.QtGui import QPolygonF
    from PySide6.QtCore import QPointF
    poly = QPolygonF([QPointF(x, y) for x, y in roof_pts])
    painter.drawPolygon(poly)

    # House body
    painter.drawRect(int(w * 0.18), int(h * 0.48),
                     int(w * 0.64), int(h * 0.44))

    # Door (knocked out)
    painter.setBrush(QBrush(QColor("#0e3a4a")))
    painter.setPen(Qt.NoPen)
    painter.drawRect(int(w * 0.36), int(h * 0.65),
                     int(w * 0.28), int(h * 0.27))

    painter.end()
    return QIcon(px)


class Sidebar(QFrame):
    """Left navigation sidebar."""

    page_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self._buttons: list[QPushButton] = []
        # 系統就緒前隱藏的按鈕（Setting 以外的所有頁面）
        self._gated_buttons: list[QPushButton] = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        nav_items = [
            ("Control",     PAGE_CONTROL),
            ("Pose",        PAGE_POSE),
            ("Action",      PAGE_ACTION),
            ("Set",    PAGE_SET),
            ("External Interface", PAGE_IO_CONTROL),
            ("History",     PAGE_HISTORY),
        ]

        for label, page_idx in nav_items:
            btn = self._make_nav_btn(label, page_idx)
            layout.addWidget(btn)

        # Home icon button
        home_btn = QPushButton()
        home_btn.setObjectName("homeButton")
        home_btn.setProperty("class", "navButton")
        home_btn.setCheckable(True)
        home_btn.setIcon(_make_home_icon(32))
        home_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        home_btn.clicked.connect(lambda: self._on_clicked(PAGE_HOME, home_btn))
        layout.addWidget(home_btn)
        self._buttons.append(home_btn)

        self._gated_buttons = list(self._buttons)

        # Setting
        setting_btn = self._make_nav_btn("Setting", PAGE_SETTING)
        layout.addWidget(setting_btn)

        layout.addStretch()

        # 啟動時預設顯示 Setting，其他頁面待系統就緒後才出現
        setting_btn.setChecked(True)
        self.set_ready(False)

    def set_ready(self, ready: bool):
        """系統就緒後顯示其他頁面按鈕；未就緒時只保留 Setting。"""
        for btn in self._gated_buttons:
            btn.setVisible(ready)

    def _make_nav_btn(self, label: str, page_idx: int) -> QPushButton:
        btn = QPushButton(label)
        btn.setProperty("class", "navButton")
        btn.setCheckable(True)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        btn.clicked.connect(lambda: self._on_clicked(page_idx, btn))
        self._buttons.append(btn)
        return btn

    def _on_clicked(self, page_idx: int, sender: QPushButton):
        for b in self._buttons:
            b.setChecked(False)
        sender.setChecked(True)
        self.page_changed.emit(page_idx)

    def select_page(self, page_idx: int):
        """Programmatically select a page by index."""
        for i, btn in enumerate(self._buttons):
            btn.setChecked(False)
        # Map page index → button index
        mapping = {
            PAGE_CONTROL: 0,
            PAGE_POSE: 1,
            PAGE_ACTION: 2,
            PAGE_SET: 3,
            PAGE_IO_CONTROL: 4,
            PAGE_HISTORY: 5,
            PAGE_HOME: 6,
            PAGE_SETTING: 7,
        }
        btn_idx = mapping.get(page_idx, 0)
        if btn_idx < len(self._buttons):
            self._buttons[btn_idx].setChecked(True)
