"""Home page – dashboard / overview (stub)."""
from PySide6.QtWidgets import QLabel
from PySide6.QtCore import Qt
from .base_page import BasePage


class HomePage(BasePage):
    def __init__(self, parent=None):
        super().__init__("Home", parent)
        placeholder = QLabel("Dashboard overview will be placed here.")
        placeholder.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        placeholder.setStyleSheet("color: #7fb8cc; font-size: 13px;")
        self.content_layout.addWidget(placeholder)
