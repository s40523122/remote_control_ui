"""
Base page widget – all pages inherit from this.
Provides a consistent background, padding, and a page-title label.
"""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


class BasePage(QWidget):
    """
    Base class for all content pages.

    Sub-classes should call super().__init__(title) and then populate
    self.content_layout (a QVBoxLayout that sits below the title).
    """

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("pageBase")

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(24, 20, 24, 20)
        self._root_layout.setSpacing(16)

        if title:
            lbl = QLabel(title)
            font = QFont("Segoe UI", 15, QFont.Bold)
            lbl.setFont(font)
            lbl.setStyleSheet("color: #e8f4f8; margin-bottom: 4px;")
            self._root_layout.addWidget(lbl)

        # Sub-classes add their widgets to content_layout
        self.content_layout = QVBoxLayout()
        self.content_layout.setSpacing(12)
        self._root_layout.addLayout(self.content_layout)
        self._root_layout.addStretch()
