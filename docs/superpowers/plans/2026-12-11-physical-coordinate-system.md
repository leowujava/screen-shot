# 物理坐标系重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 禁用 Qt DPI 缩放，用物理像素作为统一坐标系，消除混合 DPI 多屏下的选区坐标死区错位。

**Architecture:** 设置 `QT_ENABLE_HIGHDPI_SCALING=0` 使 Qt 坐标变为物理像素；移除 ScreenMapping 逐屏映射层（坐标已是物理，映射退化为恒等）；工具栏/钉图按所在屏幕 DPR 手动缩放保持视觉一致。

**Tech Stack:** Python 3.14, PySide6 (Qt 6), mss, Pillow, pytest, ruff

**Spec:** `docs/superpowers/specs/2026-12-11-physical-coordinate-system-design.md`

## Global Constraints

- Python 3.14（ruff target-version）
- 仅 Windows（Win32 API）
- 依赖版本：`mss>=10,<11`, `PySide6>=6.5,<7`, `Pillow`, `pynput`, `pystray`, `pywin32`
- ruff: E/W/F/B 规则，line-length 100，E501/E741 ignored
- 测试：`QT_QPA_PLATFORM=offscreen`（conftest.py 强制）
- 不引入新依赖
- 保持现有功能：区域截图、全屏截图、OCR、钉图、工具栏

## Review Focus

1. **混合 DPI 双屏选区裁剪**：左屏 4K@150% + 右屏 1080p@100%，在右屏框选后裁剪结果必须与选区视觉位置一致。→ Task 3 测试覆盖。
2. **虚拟桌面原点为负值**：副屏在主屏左侧时，物理原点为负（如 -1920），overlay 窗口定位和裁剪坐标必须正确。→ Task 3 测试覆盖。
3. **屏幕高度不一致**：左屏 1440 逻辑高、右屏 1080 逻辑高，overlay 覆盖右屏下方空白区域时不应崩溃。→ Task 3 测试覆盖。
4. **工具栏跨屏定位**：选区在两屏交界处时，工具栏应落在选区所在屏幕，DPR 缩放正确。→ Task 4 测试覆盖。
5. **单屏高 DPI 回归**：单屏 150% 缩放下行为不变（选区、裁剪、保存）。→ Task 5 回归测试覆盖。

---

### Task 1: 基础设施 — Win32 DPR 函数 + 禁用 Qt DPI 缩放

**Files:**
- Modify: `src/core/screenmap.py`（新增 `get_monitor_dpi_for_rect`）
- Modify: `src/app.py`（`main()` 中禁用 DPI 缩放）
- Test: `tests/test_screenmap.py`（新增 DPR 测试）

**Interfaces:**
- Consumes: 无（独立基础设施）
- Produces:
  - `screenmap.get_monitor_dpi_for_rect(rect: tuple[int,int,int,int]) -> float`：按物理矩形查 DPI（如 144.0 = 150%）
  - app.py 中 `QT_ENABLE_HIGHDPI_SCALING=0` 在 QApplication 创建前设置

- [ ] **Step 1: 在 screenmap.py 顶部添加模块级 `import ctypes`**

当前 `ctypes` 仅在 `_win32_monitors()` 内局部导入。在文件顶部加 `import ctypes` 和 `from ctypes import wintypes`，使测试可以通过 `screenmap.ctypes.windll` mock Win32 调用。`_win32_monitors` 内的局部导入保留（无害冗余）。

- [ ] **Step 2: 写失败测试 — `get_monitor_dpi_for_rect`**

```python
# tests/test_screenmap.py 新增
def test_get_monitor_dpi_for_rect(monkeypatch):
    """MonitorFromPoint + GetDpiForMonitor 返回显示器 DPI。"""
    # Mock MonitorFromPoint: 返回一个假 HMONITOR
    monkeypatch.setattr(screenmap.ctypes.windll.user32, "MonitorFromPoint",
                        lambda point, flags: 12345)
    # Mock GetDpiForMonitor: 写入 144 (150%)
    def fake_get_dpi(hmon, dpi_type, pdpi, pdpi_x):
        pdpi._value = 144
        return 0  # S_OK
    monkeypatch.setattr(screenmap.ctypes.windll, "shcore",
                        type("obj", (), {"GetDpiForMonitor": fake_get_dpi})())
    dpi = screenmap.get_monitor_dpi_for_rect((0, 0, 3840, 2160))
    assert dpi == 144.0


def test_get_monitor_dpi_for_rect_fallback(monkeypatch):
    """MonitorFromPoint 失败时返回 96.0（100%）。"""
    monkeypatch.setattr(screenmap.ctypes.windll.user32, "MonitorFromPoint",
                        lambda point, flags: None)
    dpi = screenmap.get_monitor_dpi_for_rect((0, 0, 100, 100))
    assert dpi == 96.0
```

- [ ] **Step 3: 运行测试确认失败**

Run: `python -m pytest tests/test_screenmap.py::test_get_monitor_dpi_for_rect tests/test_screenmap.py::test_get_monitor_dpi_for_rect_fallback -v`
Expected: FAIL — `get_monitor_dpi_for_rect` 不存在

- [ ] **Step 4: 实现 `get_monitor_dpi_for_rect` 在 `src/core/screenmap.py`**

```python
def get_monitor_dpi_for_rect(rect):
    """按物理矩形 (left, top, right, bottom) 查显示器有效 DPI。失败返回 96.0。"""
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
        ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi), ctypes.byref(dpi))
        return float(dpi.value) if dpi.value > 0 else 96.0
    except Exception:
        return 96.0
```

用 `MonitorFromPoint`（rect 中心点）找 HMONITOR，再调 `shcore.GetDpiForMonitor`（MDT_EFFECTIVE_DPI=0）。失败返回 96.0（100%）。

- [ ] **Step 5: 运行测试确认通过**

Run: `python -m pytest tests/test_screenmap.py::test_get_monitor_dpi_for_rect tests/test_screenmap.py::test_get_monitor_dpi_for_rect_fallback -v`
Expected: PASS

- [ ] **Step 6: 在 `src/app.py` `main()` 禁用 DPI 缩放**

在 `app = QApplication(sys.argv)` 之前加：
```python
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
```
（`os` 已导入）。这必须在 QApplication 创建前设置。

- [ ] **Step 7: 验证语法 + 提交**

Run: `python -c "import ast; ast.parse(open('src/app.py',encoding='utf-8').read()); ast.parse(open('src/core/screenmap.py',encoding='utf-8').read()); print('OK')"`
Expected: OK

```bash
git add src/core/screenmap.py src/app.py tests/test_screenmap.py
git commit -m "feat: add Win32 per-monitor DPI function, disable Qt DPI scaling"
```

---

### Task 2: 移除 screenmap 映射层

**Files:**
- Modify: `src/core/screenmap.py`（移除 ScreenMapping/build_mappings/qt_virtual_origin/_qt_screens/_match_*）
- Modify: `src/ui/selector.py`（移除 build_mappings/qt_virtual_origin 导入）
- Test: `tests/test_screenmap.py`（移除映射测试，保留 DPR 测试）

**Interfaces:**
- Consumes: Task 1 的 `get_monitor_dpi_for_rect`
- Produces:
  - `screenmap._win32_monitors() -> list[tuple[int,int,int,int]]`（保留）
  - `screenmap.get_monitor_dpi_for_rect(rect) -> float`（保留）
  - screenmap 不再有 `ScreenMapping`, `build_mappings`, `qt_virtual_origin`, `_qt_screens`

- [ ] **Step 1: 写失败测试 — screenmap 不再有映射 API**

```python
# tests/test_screenmap.py 新增
def test_screenmap_no_mapping_api():
    """映射层已移除，只保留显示器枚举 + DPR。"""
    assert not hasattr(screenmap, "ScreenMapping")
    assert not hasattr(screenmap, "build_mappings")
    assert not hasattr(screenmap, "qt_virtual_origin")
    assert hasattr(screenmap, "_win32_monitors")
    assert hasattr(screenmap, "get_monitor_dpi_for_rect")
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_screenmap.py::test_screenmap_no_mapping_api -v`
Expected: FAIL — ScreenMapping 仍存在

- [ ] **Step 3: 精简 `src/core/screenmap.py`**

移除：`ScreenMapping` dataclass、`build_mappings`、`qt_virtual_origin`、`_qt_screens`、`_match_monitors`、`_match_monitors_by_size`、`_near`、`_same_rect`。
保留：`_win32_monitors`、`get_monitor_dpi_for_rect`（Task 1 新增）。
更新模块 docstring：说明本模块只提供 Win32 显示器枚举 + DPR 查询。

- [ ] **Step 4: 更新 `src/ui/selector.py`（保持可运行状态）**

移除 `from ..core.screenmap import build_mappings, qt_virtual_origin` 导入。

在 `Selector.__init__` 中，用 fallback 值替换被移除的调用（Task 3 会彻底重写这些）：
- `self._screens, self._mapping_exact = build_mappings(...)` → `self._screens = []; self._mapping_exact = False`
- `self._logical_origin_x/y = qt_virtual_origin() or (x, y)` → `self._logical_origin_x, self._logical_origin_y = x, y`

这样代码仍可运行（退化为 fallback 行为），不会因 AttributeError 崩溃。其他方法（`_build_base_pixmap`、`_crop_region` 等）引用 `self._screens`/`self._mapping_exact` 时走 fallback 分支，行为与之前 `exact=False` 时一致。

- [ ] **Step 5: 移除旧映射测试**

删除 `tests/test_screenmap.py` 中 `test_fallback_uniform_scale`、`test_exact_mixed_dpi_mapping`、`test_size_based_matching_when_logical_positions_differ`、`test_mismatched_physical_size_falls_back`、`test_same_size_monitors_paired_by_position`、`test_same_size_monitors_vertical_pairing`。保留 Task 1 的 DPR 测试 + 新增的 no_mapping_api 测试。

- [ ] **Step 6: 运行测试 + 提交**

Run: `python -m pytest tests/test_screenmap.py -v`
Expected: PASS（DPR 测试 + no_mapping_api 测试）

```bash
git add src/core/screenmap.py src/ui/selector.py tests/test_screenmap.py
git commit -m "refactor: remove screenmap mapping layer, keep monitor enum + DPI"
```

---

### Task 3: Selector + Region 物理坐标重写

**Files:**
- Modify: `src/ui/selector.py`（__init__、_build_base_pixmap、_paint_all、_freeze_selection、_pin、诊断日志移除）
- Modify: `src/ui/selector_region.py`（_crop_region、_region_point、_to_virtual_region、_normalize、_init_region_img、_region_scale_for、_local_to_full 移除）
- Modify: `src/ui/selector_mouse.py`（移除 _region_scale 引用）
- Test: `tests/test_selector.py`（坐标测试重写）

**Interfaces:**
- Consumes: Task 2 精简后的 screenmap（只用 `_win32_monitors`）
- Produces:
  - `Selector.__init__(x, y, width, height, ...)`：x/y/width/height 为物理坐标
  - `Selector._region`：物理像素 (l, t, r, b)
  - `Selector._crop_region(region) -> PIL.Image`：直接物理裁剪
  - `Selector._to_virtual_region() -> (left, top, w, h)`：物理坐标 + origin
  - `Selector._region_point(x, y) -> (x-l, y-t)`：简单偏移

- [ ] **Step 1: 写失败测试 — 物理坐标裁剪**

```python
# tests/test_selector.py 新增
def test_crop_region_physical_direct(sel_env):
    """物理坐标下 _crop_region 直接裁剪，无缩放。"""
    from PIL import Image
    sel = _make(sel_env, width=5760, height=2160)
    sel.full_img = Image.new("RGB", (5760, 2160), (128, 128, 128))
    # 右屏区域填红
    sel.full_img.paste(Image.new("RGB", (1920, 1080), (255, 0, 0)), (3840, 0))
    sel._region = (4000, 200, 4500, 600)
    img = sel._crop_region(sel._region)
    assert img.size == (500, 400)
    assert img.getpixel((250, 200)) == (255, 0, 0)  # 红色 = 右屏内容
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_selector.py::test_crop_region_physical_direct -v`
Expected: FAIL — 当前 _crop_region 需要 scale 参数

- [ ] **Step 3: 重写 `Selector.__init__`（selector.py）**

- 移除 `_virtual_screen_size()` 调用：`_actual_w/_actual_h` 直接用传入的 `width/height`（物理）
- 移除 `_scale_x/_scale_y`、`_region_scale`、`_screens`、`_mapping_exact`
- 移除 `build_mappings` 调用
- 移除 `qt_virtual_origin` 调用：`_logical_origin_x/y` 不再需要
- `setGeometry(x, y, width, height)`：直接用物理原点/尺寸
- 移除诊断日志（调试阶段添加的临时日志，见 selector.py __init__ 和 selector_region.py）

- [ ] **Step 4: 重写 `_build_base_pixmap`（selector.py）**

物理坐标下底图就是 full_img 本身（无需缩放/拼接）：
```python
def _build_base_pixmap(self, img):
    return _pil_to_qpixmap(img)
```
移除逐屏裁剪/缩放逻辑。

- [ ] **Step 5: 重写 `selector_region.py` 坐标方法**

- `_crop_region(region)`：移除 scale 参数，直接 `self.full_img.crop((l, t, r, b))`
- `_region_point(x, y)`：`return (x - l, y - t)`，clamp 到选区
- `_to_virtual_region()`：`return (l + self.origin_x, t + self.origin_y, r - l, b - t)`
- `_normalize(region)`：clamp 到 `_actual_w/_actual_h`（现在是物理尺寸）
- `_init_region_img()`：移除 `_region_scale_for`，scale 固定 1.0
- 移除 `_region_scale_for`、`_local_to_full`、`_region_img_size`（或简化）
- 移除 `get_logger` 导入和诊断日志

- [ ] **Step 6: 更新 `selector_mouse.py`**

- 移除所有 `self._region_scale` 引用（画笔宽度、patch margin 等直接用物理值）
- `_region_point` 调用签名不变（参数相同）
- 画笔 `width_attr * s` 改为 `width_attr`（s=1.0）
- mosaic `block=24 * s` 改为 `block=24`

- [ ] **Step 7: 更新 `_paint_all` / `_refresh_region_pixmap`（selector.py）**

- `_region_pixmap.setDevicePixelRatio(self._region_scale)` → 移除（物理 pixmap 直接绘制）
- 画笔 patch `l + ox / s` → `l + ox`（s=1.0）
- `_refresh_brush_patch` margin：`max(2 * self.width_attr, 8)`（移除 *_region_scale）

- [ ] **Step 8: 更新 `_pin`（selector.py，最小改动）**

`_pin` 中移除 `_logical_origin_x/y` 和 `_region_scale` 引用，改用物理坐标：
```python
def _pin(self):
    region = self._to_virtual_region()
    l, t, _, _ = self._region  # 物理坐标
    pos = (l + self.origin_x, t + self.origin_y, 1.0)  # DPR 暂用 1.0，Task 4 加真实 DPR
    self.on_pin(region, self._region_img, pos)
```
（Task 4 会把 `1.0` 替换为真实 DPR。）

- [ ] **Step 9: 运行测试确认通过**

Run: `python -m pytest tests/test_selector.py::test_crop_region_physical_direct -v`
Expected: PASS

- [ ] **Step 10: 提交**

```bash
git add src/ui/selector.py src/ui/selector_region.py src/ui/selector_mouse.py tests/test_selector.py
git commit -m "refactor: selector uses physical coordinates, remove mapping layer"
```

---

### Task 4: 工具栏 + 钉图 DPR 缩放

**Files:**
- Modify: `src/ui/selector_toolbar.py`（工具栏尺寸按 DPR 缩放）
- Modify: `src/ui/pinned.py`（钉图尺寸按 DPR 缩放）
- Modify: `src/ui/selector.py`（`_pin` 传物理坐标 + DPR）
- Test: `tests/test_selector.py`（工具栏定位测试更新）

**Interfaces:**
- Consumes: Task 3 的物理坐标 Selector；Task 1 的 `get_monitor_dpi_for_rect`
- Produces:
  - `selector_toolbar._tb_show(pos, size)`：物理坐标定位，尺寸 × DPR
  - `PinnedImage(img, pos)`：pos = (physical_x, physical_y, dpr)

- [ ] **Step 1: 写失败测试 — 工具栏 DPR 缩放**

```python
# tests/test_selector.py 新增
def test_toolbar_scales_by_dpr(sel_env, monkeypatch):
    """工具栏按所在屏幕 DPR 缩放，DPR 查询使用选区物理矩形。"""
    calls = []
    def fake_dpi(rect):
        calls.append(rect)
        return 144.0  # 150%
    monkeypatch.setattr("src.ui.selector_toolbar.get_monitor_dpi_for_rect", fake_dpi)
    sel = _make(sel_env, width=5760, height=2160)
    sel._tb_show((4000, 200, 4500, 600), (4000, 200, 500, 400))
    # DPR 查询被调用，且传入的矩形包含选区中心点
    assert len(calls) >= 1
    rect = calls[0]
    assert rect[0] <= 4250 <= rect[2]  # 选区中心 x 在查询矩形内
    assert rect[1] <= 400 <= rect[3]  # 选区中心 y 在查询矩形内
    # 工具栏已定位（_tb_pos 非 None）
    assert sel._tb_pos is not None
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_selector.py::test_toolbar_scales_by_dpr -v`
Expected: FAIL

- [ ] **Step 3: 更新 `selector_toolbar.py`**

- `_tb_show`：工具栏逻辑尺寸（按钮大小等）× DPR 得到物理尺寸
- 定位：物理坐标（选区下方/上方），clamp 到 overlay 范围
- 用 `get_monitor_dpi_for_rect` 获取选区所在屏幕的 DPR
- `_is_over_toolbar`：物理坐标 hit-test

- [ ] **Step 4: 更新 `pinned.py`**

- `PinnedImage.__init__(img, pos)`：pos = (physical_x, physical_y, dpr)
- 窗口尺寸：`img.size / dpr × zoom`（物理像素 → 逻辑显示尺寸）
- 定位：物理坐标
- 移除 `setDevicePixelRatio`（物理 pixmap 直接显示，或按 dpr 缩放）

- [ ] **Step 5: 更新 `selector.py` `_pin`（加真实 DPR）**

在 selector.py 顶部添加 `from ..core.screenmap import get_monitor_dpi_for_rect`。

将 Task 3 Step 8 中 `_pin` 的 `1.0` 替换为真实 DPR：
```python
def _pin(self):
    region = self._to_virtual_region()
    l, t, r, b = self._region  # 物理坐标
    dpr = get_monitor_dpi_for_rect((l, t, r, b)) / 96.0  # 选区所在屏幕 DPR
    pos = (l + self.origin_x, t + self.origin_y, dpr)
    self.on_pin(region, self._region_img, pos)
```

- [ ] **Step 6: 运行测试 + 提交**

Run: `python -m pytest tests/test_selector.py -v`
Expected: PASS

```bash
git add src/ui/selector_toolbar.py src/ui/pinned.py src/ui/selector.py tests/test_selector.py
git commit -m "feat: toolbar and pin window scale by monitor DPR"
```

---

### Task 5: 测试套件更新 + 回归验证

**Files:**
- Modify: `tests/test_selector.py`（坐标相关测试全面更新）
- Modify: `tests/test_capture.py`（如有坐标断言）
- Modify: `tests/test_app.py`（如有坐标断言）
- Create: `tests/test_multiscreen.py`（多屏物理坐标集成测试）

**Interfaces:**
- Consumes: Task 1-4 的所有变更
- Produces: 完整通过的测试套件

- [ ] **Step 1: 写多屏物理坐标集成测试**

```python
# tests/test_multiscreen.py
def test_mixed_dpi_dual_screen_crop(monkeypatch):
    """混合 DPI 双屏：右屏选区裁剪内容与视觉位置一致。"""
    # 模拟：左屏 4K@150% (0,0,3840,2160)，右屏 1080p@100% (3840,0,5760,1080)
    # 物理坐标下无死区，右屏选区 (4000,200)-(4500,600) 直接裁剪
    ...

def test_negative_origin_selection(monkeypatch):
    """副屏在左：物理原点为负，选区坐标正确。"""
    ...

def test_uneven_height_overlay(monkeypatch):
    """屏幕高度不一致：overlay 覆盖空白区域不崩溃。"""
    ...
```

- [ ] **Step 2: 运行测试确认失败（如果实现有缺口）**

Run: `python -m pytest tests/test_multiscreen.py -v`
Expected: 视实现状态

- [ ] **Step 3: 更新现有测试**

- `test_selector.py`：移除所有 `_region_scale`、`_scale_x/y`、`_mapping_exact`、`_screens` 相关断言
- 坐标断言改为物理坐标（无缩放）
- `_make` helper 更新（移除 logical/physical 双尺寸参数）
- `test_capture.py`：`capture_region` 测试用物理坐标

- [ ] **Step 4: 运行完整测试套件**

Run: `python -m pytest -q`
Expected: 全部 PASS

- [ ] **Step 5: 运行 ruff**

Run: `ruff check .`
Expected: 无错误

- [ ] **Step 6: 提交**

```bash
git add tests/
git commit -m "test: update coordinate tests for physical coordinate system"
```

---

## 执行顺序与依赖

```
Task 1 (基础设施) ──┬──► Task 2 (移除映射层) ──► Task 3 (Selector 重写) ──► Task 4 (工具栏/钉图)
                    │                                                      │
                    └──────────────────────────────────────────────────────┴──► Task 5 (测试套件)
```

Task 1 → 2 → 3 → 4 是严格顺序依赖。Task 5 依赖所有前序任务。

## 风险缓解

- **Qt 6 可能不支持 `QT_ENABLE_HIGHDPI_SCALING=0`**：Task 1 Step 6 后需手动验证（运行 app.py 检查日志中的坐标值）。如不生效，备选方案：`QApplication.setAttribute(Qt.ApplicationAttribute.AA_DisableHighDpiScaling)` 或使用 `QWindow` 替代 `QWidget`。
- **工具栏在禁用缩放后过小**：Task 4 的 DPR 缩放解决。如 DPR 查询失败，回退到 1.0（100%）。
- **物理分辨率 overlay 性能**：5760×2160 pixmap 与之前逻辑分辨率差异不大（mss 截图本身就是物理分辨率），预期无性能回归。