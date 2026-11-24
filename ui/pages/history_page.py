"""History page – displays a log of executed actions and their results."""
import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QLabel, QPushButton, QMessageBox, QFrame, QAbstractItemView, QHeaderView
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor
from .base_page import BasePage

class HistoryPage(BasePage):
    def __init__(self, ros_context=None, parent=None):
        super().__init__("Action History", parent)
        self.ros_context = ros_context
        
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
        
        # Connect signal for live log updates
        if self.ros_context and hasattr(self.ros_context, "action_logger"):
            self.ros_context.action_logger.log_updated.connect(self.on_log_updated)
            
        self.load_history()

    def _build_ui(self):
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)
        
        # --- Top Panel: History Table Wrapper ---
        table_frame = QFrame()
        table_frame.setStyleSheet("""
            QFrame {
                background-color: #0f3548;
                border-radius: 4px;
            }
        """)
        table_layout = QVBoxLayout(table_frame)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        
        # Header Label (consistent with Pose and Action pages)
        lbl_header = QLabel("Execution Logs")
        lbl_header.setStyleSheet("""
            background-color: #a4c8e1;
            color: black;
            font-size: 16px;
            padding: 8px 12px;
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
            font-weight: bold;
        """)
        table_layout.addWidget(lbl_header)
        
        # Table Widget
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Time", "Action", "Trigger Source", "Result"])
        
        # Stretch columns
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        # Custom section widths for aesthetics (e.g., timestamps don't need as much space as source)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: transparent;
                color: white;
                border: none;
                gridline-color: transparent;
                padding: 5px;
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
                padding: 8px 5px;
                border-bottom: 1px solid #143d52;
            }
            QTableWidget::item:selected {
                background-color: #124a5c;
            }
        """)
        
        table_layout.addWidget(self.table)
        main_layout.addWidget(table_frame, 1)
        
        # --- Bottom Panel: Action Buttons ---
        bottom_panel = QFrame()
        bottom_panel.setStyleSheet("background-color: #0b2938; border-radius: 4px;")
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(20, 15, 20, 15)
        bottom_layout.setSpacing(20)
        
        btn_style_normal = """
            QPushButton {
                background-color: #1b4b5e;
                color: #e8f4f8;
                border: 1px solid #1a6a7a;
                border-radius: 4px;
                padding: 10px 20px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #24637a; }
            QPushButton:pressed { background-color: #143745; }
        """
        btn_style_delete = """
            QPushButton {
                background-color: #8b2500;
                color: #e8f4f8;
                border: 1px solid #7a1a1a;
                border-radius: 4px;
                padding: 10px 20px;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #a03010; }
            QPushButton:pressed { background-color: #601800; }
        """
        
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.setStyleSheet(btn_style_normal)
        self.btn_refresh.clicked.connect(self.load_history)
        
        self.btn_clear = QPushButton("Clear History")
        self.btn_clear.setStyleSheet(btn_style_delete)
        self.btn_clear.clicked.connect(self.on_clear_clicked)
        
        bottom_layout.addWidget(self.btn_refresh)
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.btn_clear)
        
        main_layout.addWidget(bottom_panel)
        self.content_layout.addLayout(main_layout)

    def load_history(self):
        if not self.ros_context or not hasattr(self.ros_context, "action_logger"):
            self.table.setRowCount(0)
            return

        logs = self.ros_context.action_logger.get_logs()
        
        # Display logs in reverse order (newest first)
        self.table.setRowCount(0)
        for i, entry in enumerate(reversed(logs)):
            self.table.insertRow(i)
            
            # 1. Timestamp
            item_time = QTableWidgetItem(entry.get("timestamp", ""))
            item_time.setTextAlignment(Qt.AlignCenter)
            
            # 2. Action Name
            item_action = QTableWidgetItem(entry.get("action_name", ""))
            item_action.setTextAlignment(Qt.AlignCenter)
            
            # 3. Source
            item_source = QTableWidgetItem(entry.get("source", ""))
            item_source.setTextAlignment(Qt.AlignCenter)
            
            # 4. Result (color-coded)
            res = entry.get("result", "")
            item_result = QTableWidgetItem(res)
            item_result.setTextAlignment(Qt.AlignCenter)
            
            # Apply color palette based on outcome
            if res == "Success":
                item_result.setForeground(QColor("#00ffaa")) # Vibrant success teal/green
            elif "Failed" in res or res == "Rejected":
                item_result.setForeground(QColor("#ff4444")) # Bright failure red
            elif res == "Executing":
                item_result.setForeground(QColor("#ffc107")) # Dynamic warning/progress yellow
            else: # Interrupted/other
                item_result.setForeground(QColor("#7fb8cc")) # Muted grey
                
            self.table.setItem(i, 0, item_time)
            self.table.setItem(i, 1, item_action)
            self.table.setItem(i, 2, item_source)
            self.table.setItem(i, 3, item_result)

    @Slot()
    def on_log_updated(self):
        self.load_history()

    def on_clear_clicked(self):
        if not self.ros_context or not hasattr(self.ros_context, "action_logger"):
            return
            
        reply = QMessageBox.question(
            self, "Clear History",
            "Are you sure you want to clear all action execution logs?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.ros_context.action_logger.clear_logs()
            self.load_history()
