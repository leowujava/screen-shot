"""验证 process_region_selection 确认后只复制到剪贴板，不自动保存、不打开 Editor。"""
from unittest.mock import patch
from PIL import Image


def test_process_region_selection_copies_only():
    """确认后应只复制到剪贴板，不自动保存。"""
    from src import app

    full = Image.new("RGB", (100, 100), (255, 255, 255))
    region = (10, 10, 50, 50)
    annotated = full.crop((10, 10, 60, 60))

    with patch.object(app, "_safe_copy_to_clipboard") as mock_copy, \
         patch.object(app, "save_image") as mock_save:
        app.process_region_selection(region, annotated)
        mock_copy.assert_called_once_with(annotated)
        mock_save.assert_not_called()


def test_process_region_selection_none_region_does_nothing():
    """region 为 None 时不做任何事。"""
    from src import app

    with patch.object(app, "_safe_copy_to_clipboard") as mock_copy, \
         patch.object(app, "save_image") as mock_save:
        app.process_region_selection(None, None)
        mock_copy.assert_not_called()
        mock_save.assert_not_called()


def test_on_pin_holds_window_until_closed(qt_app):
    """钉图窗口由模块列表持有，关闭后移除引用。"""
    from src import app

    app._pinned_holder.clear()
    image = Image.new("RGB", (20, 10), (255, 0, 0))
    try:
        app._on_pin((0, 0, 20, 10), image, (12, 34, 1.0))
        qt_app.processEvents()
        assert len(app._pinned_holder) == 1
        window = app._pinned_holder[0]
        assert window.isVisible()
        assert window.pos().x() == 12 and window.pos().y() == 34
        window.close()
        assert app._pinned_holder == []
    finally:
        app._pinned_holder.clear()
