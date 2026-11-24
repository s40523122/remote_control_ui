"""ListItemDelegate – 列表項目以方塊樣式自繪。

每列由左而右：
    [編號方塊]（show_index）  [名稱方塊：名稱 …… 附註文字  ✏ ✕]
- 編號直接取列號（列表順序即編號）。
- 名稱取 DisplayRole；附註文字（例如同步狀態）由呼叫端以 STATUS_ROLE 設定。
- show_actions 開啟時，hover 或選取的那一列會顯示更名（鉛筆）與刪除（叉叉）圖示，
  點擊後發出 rename_requested / delete_requested。
"""
from PySide6.QtCore import QEvent, QModelIndex, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QStyle, QStyledItemDelegate

# 名稱方塊右側附註文字的 data role
STATUS_ROLE = Qt.UserRole + 1


class ListItemDelegate(QStyledItemDelegate):

    rename_requested = Signal(QModelIndex)
    delete_requested = Signal(QModelIndex)

    def __init__(self, parent=None, *,
                 show_index=True, show_actions=False,
                 index_width=44, row_height=44, spacing=6, vertical_gap=5,
                 radius=4, text_padding=10, icon_size=16, icon_spacing=12,
                 bg_color="#0e3a4a", border_color="#1a6a7a", text_color="#7fb8cc",
                 hover_border_color="#2acaea",
                 selected_bg_color="#4ba3e3", selected_text_color="#ffffff",
                 icon_color="#cce8f0", icon_hover_color="#2acaea",
                 delete_hover_color="#ff6b6b"):
        super().__init__(parent)
        self.show_index = show_index
        self.show_actions = show_actions
        self.index_width = index_width
        self.row_height = row_height
        self.spacing = spacing
        self.vertical_gap = vertical_gap
        self.radius = radius
        self.text_padding = text_padding
        self.icon_size = icon_size
        self.icon_spacing = icon_spacing
        self.bg_color = QColor(bg_color)
        self.border_color = QColor(border_color)
        self.text_color = QColor(text_color)
        self.hover_border_color = QColor(hover_border_color)
        self.selected_bg_color = QColor(selected_bg_color)
        self.selected_text_color = QColor(selected_text_color)
        self.icon_color = QColor(icon_color)
        self.icon_hover_color = QColor(icon_hover_color)
        self.delete_hover_color = QColor(delete_hover_color)

        # hover 狀態需要 view 追蹤滑鼠移動，否則圖示不會隨滑鼠出現/消失
        if isinstance(parent, QAbstractItemView):
            parent.setMouseTracking(True)
            parent.viewport().setAttribute(Qt.WA_Hover, True)

    # ------------------------------------------------------------------ #
    #  Geometry
    # ------------------------------------------------------------------ #

    def sizeHint(self, option, index):
        # 寬度不指定：交由列表撐滿 viewport，避免出現多餘的水平捲軸
        return QSize(0, self.row_height)

    def _layout(self, rect):
        """回傳 (index_rect 或 None, name_rect, rename_rect 或 None, delete_rect 或 None)"""
        # 0.5 位移讓 1px 邊框落在像素上，避免模糊
        rect = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5 - self.vertical_gap)

        index_rect = None
        name_left = rect.left()
        if self.show_index:
            index_rect = QRectF(rect.left(), rect.top(), self.index_width, rect.height())
            name_left = index_rect.right() + self.spacing
        name_rect = QRectF(name_left, rect.top(), rect.right() - name_left, rect.height())

        rename_rect = delete_rect = None
        if self.show_actions:
            top = name_rect.center().y() - self.icon_size / 2
            delete_rect = QRectF(name_rect.right() - self.text_padding - self.icon_size,
                                 top, self.icon_size, self.icon_size)
            rename_rect = delete_rect.translated(-(self.icon_size + self.icon_spacing), 0)
        return index_rect, name_rect, rename_rect, delete_rect

    # ------------------------------------------------------------------ #
    #  Paint
    # ------------------------------------------------------------------ #

    def paint(self, painter, option, index):
        # 不呼叫 base paint：方塊完全自繪，QSS 的 ::item 樣式不會疊在下面
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)

        if selected:
            bg, fg, border = self.selected_bg_color, self.selected_text_color, self.selected_bg_color
        else:
            bg, fg = self.bg_color, self.text_color
            border = self.hover_border_color if hovered else self.border_color

        index_rect, name_rect, rename_rect, delete_rect = self._layout(option.rect)

        painter.setPen(QPen(border, 1))
        painter.setBrush(bg)
        if index_rect is not None:
            painter.drawRoundedRect(index_rect, self.radius, self.radius)
        painter.drawRoundedRect(name_rect, self.radius, self.radius)

        painter.setFont(option.font)
        painter.setPen(fg)
        if index_rect is not None:
            painter.drawText(index_rect, Qt.AlignCenter, str(index.row()))

        text_rect = name_rect.adjusted(self.text_padding, 0, -self.text_padding, 0)

        # 圖示區固定保留，名稱與狀態文字不會因 hover 而左右跳動
        if rename_rect is not None:
            text_rect.setRight(rename_rect.left() - self.icon_spacing)
            if selected or hovered:
                self._paint_icons(painter, option, rename_rect, delete_rect, selected)

        status = index.data(STATUS_ROLE)
        if status:
            status = str(status)
            painter.setPen(fg)
            painter.drawText(text_rect, Qt.AlignRight | Qt.AlignVCenter, status)
            text_rect.setRight(text_rect.right()
                               - option.fontMetrics.horizontalAdvance(status) - self.text_padding)

        name = option.fontMetrics.elidedText(
            str(index.data(Qt.DisplayRole) or ""), Qt.ElideRight, int(text_rect.width()))
        painter.setPen(fg)
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, name)

        painter.restore()

    def _paint_icons(self, painter, option, rename_rect, delete_rect, selected):
        cursor = self._cursor_pos(option)
        base = self.selected_text_color if selected else self.icon_color

        rename_color = self.icon_hover_color if cursor and rename_rect.contains(cursor) else base
        delete_color = self.delete_hover_color if cursor and delete_rect.contains(cursor) else base

        self._draw_pencil(painter, rename_rect, rename_color)
        self._draw_cross(painter, delete_rect, delete_color)

    @staticmethod
    def _cursor_pos(option):
        widget = option.widget
        if widget is None:
            return None
        viewport = widget.viewport() if isinstance(widget, QAbstractItemView) else widget
        return QPointF(viewport.mapFromGlobal(viewport.cursor().pos()))

    @staticmethod
    def _draw_pencil(painter, rect, color):
        """斜放的鉛筆：筆身（平行四邊形）＋ 筆尖三角形"""
        s = rect.width()
        x, y = rect.left(), rect.top()

        # 筆身沿 45° 斜線，從右上到左下
        body = QPainterPath()
        body.moveTo(x + s * 0.72, y + s * 0.08)
        body.lineTo(x + s * 0.92, y + s * 0.28)
        body.lineTo(x + s * 0.36, y + s * 0.84)
        body.lineTo(x + s * 0.16, y + s * 0.64)
        body.closeSubpath()

        tip = QPainterPath()
        tip.moveTo(x + s * 0.16, y + s * 0.64)
        tip.lineTo(x + s * 0.36, y + s * 0.84)
        tip.lineTo(x + s * 0.06, y + s * 0.94)
        tip.closeSubpath()

        pen = QPen(color, 1.6)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(body)
        painter.setBrush(color)
        painter.drawPath(tip)
        # 筆身與橡皮擦的分隔線
        painter.drawLine(QPointF(x + s * 0.60, y + s * 0.20), QPointF(x + s * 0.80, y + s * 0.40))

    @staticmethod
    def _draw_cross(painter, rect, color):
        pen = QPen(color, 2.0)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        inset = rect.width() * 0.18
        r = rect.adjusted(inset, inset, -inset, -inset)
        painter.drawLine(r.topLeft(), r.bottomRight())
        painter.drawLine(r.topRight(), r.bottomLeft())

    # ------------------------------------------------------------------ #
    #  Interaction
    # ------------------------------------------------------------------ #

    def editorEvent(self, event, model, option, index):
        if not self.show_actions or event.type() not in (
                QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return super().editorEvent(event, model, option, index)
        if event.button() != Qt.LeftButton:
            return super().editorEvent(event, model, option, index)

        _, _, rename_rect, delete_rect = self._layout(option.rect)
        pos = event.position()
        target = None
        if rename_rect.contains(pos):
            target = self.rename_requested
        elif delete_rect.contains(pos):
            target = self.delete_requested
        if target is None:
            return super().editorEvent(event, model, option, index)

        # 圖示區的 press / double click 一律吃掉，只在 release 時觸發，避免重複動作
        if event.type() == QEvent.MouseButtonRelease:
            target.emit(QModelIndex(index))
        return True
