"""screenmap 测试：显示器枚举 + DPI 查询（映射层已移除）。"""
from src.core import screenmap


def test_get_monitor_dpi_for_rect(monkeypatch):
    """MonitorFromPoint + GetDpiForMonitor 返回显示器 DPI。"""
    monkeypatch.setattr(screenmap.ctypes.windll.user32, "MonitorFromPoint",
                        lambda point, flags: 12345)

    class FakeShcore:
        def GetDpiForMonitor(self, hmon, dpi_type, ptr, ptr_x):
            ptr[0] = 144  # 150%
            return 0

    monkeypatch.setattr(screenmap.ctypes.windll, "shcore", FakeShcore())
    dpi = screenmap.get_monitor_dpi_for_rect((0, 0, 3840, 2160))
    assert dpi == 144.0


def test_get_monitor_dpi_for_rect_fallback(monkeypatch):
    """MonitorFromPoint 失败时返回 96.0（100%）。"""
    monkeypatch.setattr(screenmap.ctypes.windll.user32, "MonitorFromPoint",
                        lambda point, flags: None)
    dpi = screenmap.get_monitor_dpi_for_rect((0, 0, 100, 100))
    assert dpi == 96.0


def test_screenmap_no_mapping_api():
    """映射层已移除，只保留显示器枚举 + DPR。"""
    assert not hasattr(screenmap, "ScreenMapping")
    assert not hasattr(screenmap, "build_mappings")
    assert not hasattr(screenmap, "qt_virtual_origin")
    assert hasattr(screenmap, "_win32_monitors")
    assert hasattr(screenmap, "get_monitor_dpi_for_rect")
