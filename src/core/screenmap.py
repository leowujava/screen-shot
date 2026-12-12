"""Win32 显示器枚举与 DPI 查询。

物理坐标系重构后，本模块不再提供逻辑↔物理映射（坐标已是物理像素），
只提供两个工具函数：

- ``_win32_monitors()``：枚举物理显示器矩形（per-monitor DPI aware）。
- ``get_monitor_dpi_for_rect(rect)``：按物理矩形查显示器有效 DPI。

Selector 的工具栏/钉图窗口用 ``get_monitor_dpi_for_rect`` 获取所在屏幕
的 DPR，手动缩放 UI 元素以保持视觉一致。
"""
from __future__ import annotations

import ctypes
import sys


def _win32_monitors():
    """Win32 物理显示器矩形 [(left, top, right, bottom), ...]；失败返回 []。

    进程为 per-monitor DPI aware 时（Qt 启动后会设置），这些坐标是物理像素。
    """
    if sys.platform != "win32":
        return []
    try:
        from ctypes import wintypes
    except Exception:
        return []

    class _MonitorInfoEx(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    monitors = []
    enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def _callback(hmonitor, hdc, _rect, _lparam):
        info = _MonitorInfoEx()
        info.cbSize = ctypes.sizeof(_MonitorInfoEx)
        if ctypes.windll.user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append((r.left, r.top, r.right, r.bottom))
        return True

    try:
        user32 = ctypes.windll.user32
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.EnumDisplayMonitors.argtypes = [
            wintypes.HDC, ctypes.POINTER(wintypes.RECT),
            enum_proc, wintypes.LPARAM]
        user32.EnumDisplayMonitors.restype = wintypes.BOOL
        user32.EnumDisplayMonitors(None, None, enum_proc(_callback), 0)
    except Exception:
        return []
    return monitors


def get_monitor_dpi_for_rect(rect):
    """按物理矩形 (left, top, right, bottom) 查显示器有效 DPI。失败返回 96.0。

    用 MonitorFromPoint（rect 中心点）找 HMONITOR，再调
    shcore.GetDpiForMonitor（MDT_EFFECTIVE_DPI=0）。
    """
    if sys.platform != "win32":
        return 96.0
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        point = wintypes.POINT(cx, cy)
        hmon = user32.MonitorFromPoint(point, 1)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return 96.0
        dpi = wintypes.UINT()
        ptr = ctypes.pointer(dpi)
        ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ptr, ptr)
        return float(dpi.value) if dpi.value > 0 else 96.0
    except Exception:
        return 96.0
