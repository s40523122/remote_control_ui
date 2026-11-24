"""
Header bar widget – displays logo, version badge, live date & time.
"""
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QLabel
from PySide6.QtCore import QTimer, QDateTime, Qt
from PySide6.QtGui import QFont, QPixmap, QPainter, QColor, QPen
from PySide6.QtSvgWidgets import QSvgWidget
import math

from version import __version__


class LogoWidget(QFrame):
    """Draws the hexagonal Graphen 'G' logo in teal."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 46)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Hexagon fill
        cx, cy, r = 23, 23, 21
        hex_pts = []
        for i in range(6):
            angle = math.radians(60 * i - 30)
            hex_pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))

        from PySide6.QtGui import QPolygonF
        from PySide6.QtCore import QPointF
        poly = QPolygonF([QPointF(x, y) for x, y in hex_pts])

        painter.setBrush(QColor("#1a7a8a"))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(poly)

        # Letter "G"
        painter.setPen(QPen(QColor("white"), 2))
        font = QFont("Segoe UI", 14, QFont.Bold)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignCenter, "G")


class HeaderBar(QFrame):
    """Top application header: logo + title on the left, datetime on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("headerBar")
        self._build_ui()
        self._start_clock()

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 0, 24, 0)
        root.setSpacing(0)

        # ── Left: logo + text ─────────────────────────────────────────────────
        left = QHBoxLayout()
        left.setSpacing(12)

        logo = LogoWidget()
        left.addWidget(logo)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)

        lbl_title = QLabel("Graphen")
        lbl_title.setObjectName("logoTitle")
        title_row.addWidget(lbl_title)

        badge = QLabel(f"V{__version__}")
        badge.setObjectName("versionBadge")
        badge.setFixedHeight(20)
        title_row.addWidget(badge)
        title_row.addStretch()

        lbl_sub = QLabel("Agents&Robotics")
        lbl_sub.setObjectName("logoSubtitle")

        text_col.addLayout(title_row)
        text_col.addWidget(lbl_sub)
        left.addLayout(text_col)

        root.addLayout(left)
        root.addStretch()

        # ── Right: date + time ────────────────────────────────────────────────
        right = QVBoxLayout()
        right.setSpacing(2)
        right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self._date_lbl = QLabel()
        self._date_lbl.setObjectName("dateLabel")
        self._date_lbl.setAlignment(Qt.AlignRight)

        self._time_lbl = QLabel()
        self._time_lbl.setObjectName("timeLabel")
        self._time_lbl.setAlignment(Qt.AlignRight)

        right.addWidget(self._date_lbl)
        right.addWidget(self._time_lbl)
        root.addLayout(right)

        self._refresh_clock()

    def _start_clock(self):
        timer = QTimer(self)
        timer.timeout.connect(self._refresh_clock)
        timer.start(1000)

    def _refresh_clock(self):
        now = QDateTime.currentDateTime()
        self._date_lbl.setText(now.toString("yyyy/MM/dd"))
        self._time_lbl.setText(now.toString("HH:mm:ss"))
