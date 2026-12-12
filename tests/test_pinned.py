"""钉图悬浮窗口交互测试。"""
from PIL import Image

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPixmap, QWheelEvent

from src.ui.pinned import PinnedImage
from src.ui.theme import BORDER_INNER


def _window(qt_app, size=(100, 50), dpr=1.0, pos=(10, 20), **callbacks):
    img = Image.new("RGB", size, (200, 30, 30))
    window = PinnedImage(img, (pos[0], pos[1], dpr), **callbacks)
    window.show()
    qt_app.processEvents()
    return window


def _mouse(event_type, local, global_pos, button, buttons):
    return QMouseEvent(
        event_type, QPointF(*local), QPointF(*global_pos),
        button, buttons, Qt.NoModifier,
    )


def test_window_is_frameless_and_stays_on_top(qt_app):
    window = _window(qt_app)
    assert window.windowFlags() & Qt.WindowStaysOnTopHint
    assert window.windowFlags() & Qt.FramelessWindowHint
    window.close()


def test_initial_geometry_uses_physical_size(qt_app):
    """物理坐标系下窗口初始尺寸 = 图像物理像素 × zoom（无 DPR 换算）。

    物理坐标重构后 Qt 不做 DPI 缩放，钉图按物理分辨率显示，视觉尺寸与
    选区在屏幕上一致；pos 里的 dpr 不再改变窗口尺寸。
    """
    window = _window(qt_app, size=(100, 50), dpr=2.0)
    assert window.pos() == QPoint(10, 20)
    assert (window.width(), window.height()) == (100, 50)
    window.close()


def test_window_draws_border_around_image(qt_app):
    window = _window(qt_app, size=(20, 20))
    pixmap = QPixmap(window.size())
    window.render(pixmap)
    rendered = pixmap.toImage()
    assert rendered.pixelColor(0, 0) == QColor(BORDER_INNER)
    assert rendered.pixelColor(10, 10) == QColor(200, 30, 30)
    window.close()


def test_left_drag_moves_window(qt_app):
    window = _window(qt_app)
    initial = window.pos()
    window.mousePressEvent(_mouse(
        QEvent.Type.MouseButtonPress, (40, 20), (50, 40),
        Qt.LeftButton, Qt.LeftButton))
    window.mouseMoveEvent(_mouse(
        QEvent.Type.MouseMove, (80, 40), (90, 60),
        Qt.NoButton, Qt.LeftButton))
    assert window.pos() == initial + QPoint(40, 20)
    window.close()


def test_dragging_edge_resizes_proportionally(qt_app):
    window = _window(qt_app, size=(100, 50))
    start = window.geometry()
    window.mousePressEvent(_mouse(
        QEvent.Type.MouseButtonPress, (99, 25), (109, 45),
        Qt.LeftButton, Qt.LeftButton))
    window.mouseMoveEvent(_mouse(
        QEvent.Type.MouseMove, (119, 25), (129, 45),
        Qt.NoButton, Qt.LeftButton))
    assert (window.width(), window.height()) == (120, 60)
    assert window.x() == start.x()
    assert window.y() + window.height() // 2 == start.y() + start.height() // 2
    window.close()


def test_dragging_corner_resizes_from_opposite_corner(qt_app):
    window = _window(qt_app, size=(100, 50))
    start = window.geometry()
    window.mousePressEvent(_mouse(
        QEvent.Type.MouseButtonPress, (1, 1), (11, 21),
        Qt.LeftButton, Qt.LeftButton))
    window.mouseMoveEvent(_mouse(
        QEvent.Type.MouseMove, (-19, -9), (-9, 11),
        Qt.NoButton, Qt.LeftButton))
    assert (window.width(), window.height()) == (120, 60)
    assert window.geometry().bottomRight() == start.bottomRight()
    window.close()


def test_move_without_left_button_does_not_move(qt_app):
    window = _window(qt_app)
    initial = window.pos()
    window.mouseMoveEvent(_mouse(
        QEvent.Type.MouseMove, (5, 5), (200, 200),
        Qt.NoButton, Qt.NoButton))
    assert window.pos() == initial
    window.close()


def test_wheel_zoom_keeps_anchor_and_reset_restores_size(qt_app):
    window = _window(qt_app, size=(100, 100))
    initial_pos = window.pos()
    window.wheelEvent(QWheelEvent(
        QPointF(0, 0), QPointF(10, 20), QPoint(0, 0), QPoint(0, 120),
        Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert window.width() == round(100 * PinnedImage.ZOOM_STEP)
    assert window.pos() == initial_pos
    window._reset_size()
    assert (window.width(), window.height()) == (100, 100)
    assert window.pos() == initial_pos
    window.close()


def test_zoom_clamps_without_moving_at_bounds(qt_app):
    window = _window(qt_app, size=(100, 100))
    for _ in range(60):
        window._zoom_at(QPoint(0, 0), 1)
    assert window.width() == round(100 * PinnedImage.ZOOM_MAX)
    initial_pos = window.pos()
    for _ in range(120):
        window._zoom_at(QPoint(0, 0), -1)
    assert window.width() == round(100 * PinnedImage.ZOOM_MIN)
    assert window.pos() == initial_pos
    window.close()


def test_escape_and_double_click_close_once(qt_app):
    closed = []
    window = _window(qt_app, on_close=closed.append)
    window.keyPressEvent(QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    window.close()
    assert closed == [window]

    window = _window(qt_app, on_close=closed.append)
    window.mouseDoubleClickEvent(_mouse(
        QEvent.Type.MouseButtonDblClick, (5, 5), (15, 25),
        Qt.LeftButton, Qt.LeftButton))
    assert len(closed) == 2
    assert closed[-1] is window


def test_context_menu_actions_copy_save_reset_and_close(qt_app):
    copied = []
    saved = []
    window = _window(qt_app, size=(80, 60), on_copy=copied.append,
                     on_save=saved.append)
    actions = {action.text(): action for action in window._context_menu().actions()
               if action.text()}
    assert set(actions) == {"复制", "保存", "重置大小", "关闭"}

    actions["复制"].trigger()
    actions["保存"].trigger()
    assert copied == [window._img]
    assert saved == [window._img]
    window._zoom_at(QPoint(0, 0), 1)
    actions["重置大小"].trigger()
    assert (window.width(), window.height()) == (80, 60)
    actions["关闭"].trigger()
    assert not window.isVisible()


def test_context_menu_omits_unavailable_copy_and_save(qt_app):
    window = _window(qt_app)
    actions = [action.text() for action in window._context_menu().actions()]
    assert actions == ["重置大小", "关闭"]
    window.close()
