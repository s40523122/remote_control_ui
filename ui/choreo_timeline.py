"""Choreo timeline – 唯讀的時間軸總覽，每個 group 一列顯示各自的 keyframe。"""
import math

from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from src import choreo_script


class ChoreoTimeline(QWidget):
    """
    set_action(action, groups) 後繪製：
        - 每個 group 一列，左側為名稱
        - keyframe 以菱形標示並寫上 pose 名稱，相鄰 keyframe 之間的連線代表移動中的區段
    點擊某一列會送出 group_clicked(group)。
    """

    group_clicked = Signal(str)

    LABEL_WIDTH = 110
    ROW_HEIGHT = 40
    AXIS_HEIGHT = 24
    MARGIN = 12
    DIAMOND = 6
    MIN_DURATION_SEC = 1.0

    COLOR_BG = QColor("#0f3548")
    COLOR_ROW_ALT = QColor("#0e3a4a")
    COLOR_HIGHLIGHT = QColor("#1b4b5e")
    COLOR_TEXT = QColor("#7fb8cc")
    COLOR_AXIS = QColor("#1a6a7a")
    COLOR_SEGMENT = QColor("#4ba3e3")
    COLOR_KEYFRAME = QColor("#2acaea")
    COLOR_INVALID = QColor("#ff4444")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._groups = []
        self._tracks = {}   # group → [(t, pose)]，t 不合法的 keyframe 不顯示
        self._duration = self.MIN_DURATION_SEC
        self._highlight = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    # ------------------------------------------------------------------ #
    #  Data
    # ------------------------------------------------------------------ #

    def set_action(self, action, groups=None):
        """groups：要顯示的列；None 時只顯示有 keyframe 的 group。"""
        tracks = {}
        if choreo_script.is_action(action):
            for group, keyframes in action['tracks'].items():
                points = []
                for keyframe in keyframes:
                    try:
                        points.append((choreo_script.keyframe_time(keyframe), keyframe.get('pose', '')))
                    except ValueError:
                        continue
                tracks[group] = sorted(points)

        if groups is None:
            groups = [g for g, points in tracks.items() if points]
        else:
            groups = list(groups) + [g for g, pts in tracks.items() if pts and g not in groups]

        self._groups = groups
        self._tracks = tracks
        last_t = max((pts[-1][0] for pts in tracks.values() if pts), default=0.0)
        # 右側留一點空間，最後一個 keyframe 不會貼齊邊界
        self._duration = max(self.MIN_DURATION_SEC, math.ceil(last_t * 1.1 * 2) / 2)
        self.setMinimumHeight(self._content_height())
        self.updateGeometry()
        self.update()

    def set_highlight(self, group):
        self._highlight = group
        self.update()

    def _content_height(self):
        return self.AXIS_HEIGHT + self.ROW_HEIGHT * max(1, len(self._groups)) + self.MARGIN

    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(self._content_height())
        return size

    # ------------------------------------------------------------------ #
    #  Geometry
    # ------------------------------------------------------------------ #

    def _plot_left(self):
        return self.LABEL_WIDTH

    def _plot_width(self):
        return max(1, self.width() - self.LABEL_WIDTH - self.MARGIN)

    def _x(self, t):
        return self._plot_left() + t / self._duration * self._plot_width()

    def _row_top(self, index):
        return self.AXIS_HEIGHT + index * self.ROW_HEIGHT

    def _tick_step(self):
        """讓刻度數量維持在約 10 個以內。"""
        for step in (0.5, 1, 2, 5, 10, 20, 30, 60):
            if self._duration / step <= 10:
                return step
        return 120

    # ------------------------------------------------------------------ #
    #  Paint
    # ------------------------------------------------------------------ #

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), self.COLOR_BG)

        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        self._paint_axis(painter)

        if not self._groups:
            painter.setPen(self.COLOR_TEXT)
            painter.drawText(QRectF(0, self.AXIS_HEIGHT, self.width(), self.ROW_HEIGHT),
                             Qt.AlignCenter, "No keyframes")
            return

        for index, group in enumerate(self._groups):
            self._paint_row(painter, index, group)

    def _paint_axis(self, painter):
        step = self._tick_step()
        painter.setPen(QPen(self.COLOR_AXIS, 1))
        bottom = self._row_top(max(1, len(self._groups)))
        t = 0.0
        while t <= self._duration + 1e-9:
            x = self._x(t)
            painter.drawLine(QPointF(x, self.AXIS_HEIGHT - 4), QPointF(x, bottom))
            painter.setPen(self.COLOR_TEXT)
            painter.drawText(QRectF(x - 20, 2, 40, self.AXIS_HEIGHT - 6), Qt.AlignCenter, f"{t:g}s")
            painter.setPen(QPen(self.COLOR_AXIS, 1))
            t += step

    def _paint_row(self, painter, index, group):
        top = self._row_top(index)
        rect = QRectF(0, top, self.width(), self.ROW_HEIGHT)
        if group == self._highlight:
            painter.fillRect(rect, self.COLOR_HIGHLIGHT)
        elif index % 2:
            painter.fillRect(rect, self.COLOR_ROW_ALT)

        points = self._tracks.get(group, [])
        painter.setPen(self.COLOR_TEXT)
        painter.drawText(QRectF(8, top, self.LABEL_WIDTH - 12, self.ROW_HEIGHT),
                         Qt.AlignVCenter | Qt.AlignLeft, f"{group} ({len(points)})")

        if not points:
            return

        mid = top + self.ROW_HEIGHT * 0.4
        # 從 t = 0（隱含起點）到第一個 keyframe 也是移動區段，用虛線區分
        painter.setPen(QPen(self.COLOR_SEGMENT, 2, Qt.DashLine))
        painter.drawLine(QPointF(self._x(0.0), mid), QPointF(self._x(points[0][0]), mid))
        painter.setPen(QPen(self.COLOR_SEGMENT, 2))
        for (t0, _), (t1, _) in zip(points, points[1:]):
            painter.drawLine(QPointF(self._x(t0), mid), QPointF(self._x(t1), mid))

        previous_t = None
        for t, pose in points:
            x = self._x(t)
            # 同一軌道 t 重複時 choreo 會拒絕，用紅色標出
            color = self.COLOR_INVALID if t == previous_t else self.COLOR_KEYFRAME
            previous_t = t
            d = self.DIAMOND
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([
                QPointF(x, mid - d), QPointF(x + d, mid), QPointF(x, mid + d), QPointF(x - d, mid)]))
            painter.setPen(self.COLOR_TEXT)
            painter.drawText(QRectF(x - 40, mid + d, 80, top + self.ROW_HEIGHT - (mid + d)),
                             Qt.AlignHCenter | Qt.AlignTop, pose)
        painter.setBrush(Qt.NoBrush)

    # ------------------------------------------------------------------ #
    #  Input
    # ------------------------------------------------------------------ #

    def mousePressEvent(self, event):
        y = event.position().y()
        index = int((y - self.AXIS_HEIGHT) // self.ROW_HEIGHT)
        if y >= self.AXIS_HEIGHT and 0 <= index < len(self._groups):
            self.group_clicked.emit(self._groups[index])
        super().mousePressEvent(event)
