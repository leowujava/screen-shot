"""截图钉图：可拖动、缩放的无边框置顶图片窗口。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

from .qtutil import _pil_to_qpixmap
from .theme import BORDER_INNER


class PinnedImage(QWidget):
    """保持原始截图像素，可拖动、滚轮缩放并通过右键菜单操作。"""

    ZOOM_MIN = 0.1
    ZOOM_MAX = 5.0
    ZOOM_STEP = 1.1
    RESIZE_MARGIN = 8

    def __init__(self, img, pos, on_copy=None, on_save=None, on_close=None):
        super().__init__()
        self._img = img
        dpr = float(pos[2])
        self._dpr = dpr if dpr > 0 else 1.0
        self._zoom = 1.0
        self._pixmap = _pil_to_qpixmap(img)
        self._pixmap.setDevicePixelRatio(self._dpr)
        self._drag_offset = None
        self._resize_start = None
        self._resize_direction = None
        self._closed = False
        self._on_copy = on_copy
        self._on_save = on_save
        self._on_close = on_close

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setGeometry(pos[0], pos[1], *self._logical_size())

    def _logical_size(self):
        return (
            max(1, round(self._pixmap.width() / self._dpr * self._zoom)),
            max(1, round(self._pixmap.height() / self._dpr * self._zoom)),
        )

    def _zoom_at(self, anchor, direction):
        """以窗口内 anchor 为锚点缩放，保持其对应图像位置不动。"""
        if not direction:
            return
        factor = self.ZOOM_STEP if direction > 0 else 1 / self.ZOOM_STEP
        zoom = min(self.ZOOM_MAX, max(self.ZOOM_MIN, self._zoom * factor))
        if zoom == self._zoom:
            return

        old_width, old_height = self.width(), self.height()
        self._zoom = zoom
        new_width, new_height = self._logical_size()
        ratio_x = new_width / old_width if old_width else 1
        ratio_y = new_height / old_height if old_height else 1
        x = self.x() + round(anchor.x() * (1 - ratio_x))
        y = self.y() + round(anchor.y() * (1 - ratio_y))
        self.setGeometry(x, y, new_width, new_height)
        self.update()

    def _reset_size(self):
        self._zoom = 1.0
        self.resize(*self._logical_size())
        self.update()

    def _resize_handle(self, pos):
        x, y = pos.x(), pos.y()
        margin = self.RESIZE_MARGIN
        left = x < margin
        right = x >= self.width() - margin
        top = y < margin
        bottom = y >= self.height() - margin
        if top and left:
            return "nw"
        if top and right:
            return "ne"
        if bottom and left:
            return "sw"
        if bottom and right:
            return "se"
        if left:
            return "w"
        if right:
            return "e"
        if top:
            return "n"
        if bottom:
            return "s"
        return None

    def _update_resize_cursor(self, handle):
        cursors = {
            "nw": Qt.SizeFDiagCursor,
            "se": Qt.SizeFDiagCursor,
            "ne": Qt.SizeBDiagCursor,
            "sw": Qt.SizeBDiagCursor,
            "w": Qt.SizeHorCursor,
            "e": Qt.SizeHorCursor,
            "n": Qt.SizeVerCursor,
            "s": Qt.SizeVerCursor,
        }
        self.setCursor(cursors.get(handle, Qt.ArrowCursor))

    def _resize_from_drag(self, global_pos):
        direction = self._resize_direction
        start = self._resize_start
        dx = global_pos.x() - start.x()
        dy = global_pos.y() - start.y()
        width, height = self._resize_geometry.width(), self._resize_geometry.height()

        if direction in ("e", "w"):
            factor = (width + dx if direction == "e" else width - dx) / width
        elif direction in ("n", "s"):
            factor = (height - dy if direction == "n" else height + dy) / height
        else:
            fx = (width + (dx if "e" in direction else -dx)) / width
            fy = (height + (dy if "s" in direction else -dy)) / height
            factor = fx if abs(fx - 1) >= abs(fy - 1) else fy

        self._zoom = min(self.ZOOM_MAX, max(self.ZOOM_MIN,
                                            self._resize_zoom * factor))
        new_width, new_height = self._logical_size()
        old = self._resize_geometry
        if "w" in direction:
            x = old.right() - new_width + 1
        elif "e" in direction:
            x = old.x()
        else:
            x = round(old.x() + old.width() / 2 - new_width / 2)
        if "n" in direction:
            y = old.bottom() - new_height + 1
        elif "s" in direction:
            y = old.y()
        else:
            y = round(old.y() + old.height() / 2 - new_height / 2)
        self.setGeometry(x, y, new_width, new_height)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, self._zoom != 1.0)
            painter.drawPixmap(self.rect(), self._pixmap)
            painter.setPen(QPen(QColor(BORDER_INNER), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        finally:
            painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self._resize_handle(event.position().toPoint())
            if handle:
                self._resize_direction = handle
                self._resize_start = event.globalPosition().toPoint()
                self._resize_geometry = self.geometry()
                self._resize_zoom = self._zoom
            else:
                self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._resize_direction is not None:
            self._resize_from_drag(event.globalPosition().toPoint())
            event.accept()
            return
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        if not event.buttons():
            self._update_resize_cursor(
                self._resize_handle(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = None
            self._resize_start = None
            self._resize_direction = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self._zoom_at(event.position().toPoint(), 1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.close()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def _context_menu(self):
        menu = QMenu(self)
        if self._on_copy is not None:
            menu.addAction("复制", lambda: self._on_copy(self._img))
        if self._on_save is not None:
            menu.addAction("保存", lambda: self._on_save(self._img))
        if self._on_copy is not None or self._on_save is not None:
            menu.addSeparator()
        menu.addAction("重置大小", self._reset_size)
        menu.addAction("关闭", self.close)
        return menu

    def contextMenuEvent(self, event):
        self._context_menu().exec(event.globalPos())
        event.accept()

    def closeEvent(self, event):
        if not self._closed:
            self._closed = True
            if self._on_close is not None:
                self._on_close(self)
        event.accept()
