# 钉图（截图悬浮置顶窗口）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 选区工具条新增"钉图"按钮，把标注后的截图变成无边框置顶悬浮窗口，可拖动、滚轮缩放、Esc/双击关闭、右键菜单（复制/保存/重置大小/关闭）。

**Architecture:** 新增独立窗口类 `src/ui/pinned.py::PinnedImage`；Selector 增加 `on_pin` 回调（与 `on_copy`/`on_save` 同样走 `_finish()`）；app.py 创建窗口并用模块级列表持有引用（同 `_selector_holder` 的 GC 原因）。图标沿用 `tb_icons.py` 矢量线稿风格。

**Tech Stack:** Python 3.14 + PySide6（offscreen 测试）+ PIL + pytest + ruff。不新增依赖。

**Spec:** `docs/superpowers/specs/2026-12-02-pin-screenshot-design.md`

## Global Constraints

- 不新增第三方依赖；`src/core/` 保持无 Qt 依赖
- 测试全部走 conftest 的 Qt offscreen 平台（`qt_app` fixture），不弹真实窗口
- 每个任务收尾：`python -m pytest -q` 全绿 + `ruff check src tests` 干净
- 图标为 QPainter 单色线稿（签名 `(p, s, c)`，16% 安全边距，风格见 tb_icons.py）
- 高 DPI：截图为物理像素，显示按 `devicePixelRatio` 缩放；100% 钉图显示尺寸 = 选区逻辑尺寸

## Review Focus

计划各任务的测试未覆盖、但真会用到的输入/失效模式（每条已把测试加进负责任务）：

1. **高 DPI（150%）**：钉图 100% 时显示尺寸必须等于选区在屏幕上的逻辑尺寸，不能被 DPR 放大 → Task 1 `test_initial_geometry_at_100_percent`（dpr=2）
2. **缩放顶到边界**：10%/500% 处继续滚轮不得越界、不得移动窗口 → Task 1 `test_zoom_clamped_at_bounds`
3. **重复关闭**：已关闭窗口再次 `close()` 不得二次触发 `on_close`（否则 holder.remove 抛 ValueError）→ Task 2 `test_on_close_fires_once`
4. **钉图保存不卡界面**：另存为对话框在主线程、PNG 编码在工作线程（复用 `_on_save` 的既有模式）→ Task 5 `test_pin_save_uses_async_save`
5. **双击关闭不误拖**：未按住左键的 move 事件不得移动窗口 → Task 1 `test_move_without_button_does_not_move`

---

### Task 1: PinnedImage 基础窗口（定位/渲染/拖动/缩放）

**Files:**
- Create: `src/ui/pinned.py`
- Create: `tests/test_pinned.py`

**Interfaces:**
- Consumes: `src.ui.qtutil._pil_to_qpixmap(img) -> QPixmap`
- Produces:
  - `src.ui.pinned.PinnedImage(img, pos, on_copy=None, on_save=None, on_close=None)`
    - `img`: PIL Image（物理像素）；`pos = (x, y, dpr)`：虚拟桌面逻辑左上角 + 物理/逻辑比
    - 回调：`on_copy(img)`、`on_save(img)`、`on_close(window)`
  - 类常量 `ZOOM_MIN = 0.1`、`ZOOM_MAX = 5.0`、`ZOOM_STEP = 1.1`
  - 方法 `_zoom_at(anchor: QPoint, direction: int)`（direction>0 放大）、`_logical_size() -> (w, h)`
  - 本任务不含关闭/菜单（Task 2 补）

- [ ] **Step 1: 写失败测试 `tests/test_pinned.py`**

```python
"""钉图悬浮窗口 PinnedImage 测试（实现见 src/ui/pinned.py）。"""
from PIL import Image

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent

from src.ui.pinned import PinnedImage


def _win(qt_app, size=(100, 50), dpr=1.0, pos=(10, 20), **kw):
    img = Image.new("RGB", size, (200, 30, 30))
    w = PinnedImage(img, (pos[0], pos[1], dpr), **kw)
    w.show()
    qt_app.processEvents()
    return w


def _mouse(ev_type, local, glob, button, buttons):
    return QMouseEvent(ev_type, QPointF(*local), QPointF(*glob),
                       button, buttons, Qt.NoModifier)


def test_window_flags_topmost_frameless(qt_app):
    w = _win(qt_app)
    flags = w.windowFlags()
    assert flags & Qt.WindowStaysOnTopHint
    assert flags & Qt.FramelessWindowHint
    w.close()


def test_initial_geometry_at_100_percent(qt_app):
    """100%：窗口位置 = pos，逻辑尺寸 = 物理尺寸 ÷ dpr（高 DPI 不放大）。"""
    w = _win(qt_app, size=(100, 50), dpr=2.0)
    assert (w.pos().x(), w.pos().y()) == (10, 20)
    assert (w.width(), w.height()) == (50, 25)
    w.close()


def test_drag_moves_window(qt_app):
    w = _win(qt_app)
    top = w.pos()
    # 按下点全局 (105,25) = 窗口左上 (10,20) + 局部 (5,5)
    w.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, (5, 5), (105, 25),
                             Qt.LeftButton, Qt.LeftButton))
    w.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, (45, 25), (145, 45),
                            Qt.NoButton, Qt.LeftButton))
    assert w.pos() == QPoint(top.x() + 40, top.y() + 20)
    w.close()


def test_move_without_button_does_not_move(qt_app):
    """未按住左键的 move（含双击后的残留）不得移动窗口。"""
    w = _win(qt_app)
    top = w.pos()
    w.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, (5, 5), (200, 200),
                            Qt.NoButton, Qt.NoButton))
    assert w.pos() == top
    w.close()


def test_zoom_step_keeps_anchor(qt_app):
    """滚轮一格 ×1.1；锚点在左上角时窗口位置不动。"""
    w = _win(qt_app, size=(100, 100))
    top = w.pos()
    w._zoom_at(QPoint(0, 0), +1)
    assert w.width() == round(100 * PinnedImage.ZOOM_STEP)
    assert w.pos() == top
    w.close()


def test_zoom_clamped_at_bounds(qt_app):
    """顶到 ZOOM_MAX/ZOOM_MIN 后继续缩放：不越界、不移动窗口。"""
    w = _win(qt_app, size=(100, 100))
    for _ in range(60):
        w._zoom_at(QPoint(0, 0), +1)
    assert w.width() == round(100 * PinnedImage.ZOOM_MAX)
    top = w.pos()
    for _ in range(120):
        w._zoom_at(QPoint(0, 0), -1)
    assert w.width() == max(1, round(100 * PinnedImage.ZOOM_MIN))
    assert w.pos() == top
    w.close()
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_pinned.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.ui.pinned'`

- [ ] **Step 3: 实现 `src/ui/pinned.py`**

类骨架与关键算法（拖动/按键/菜单留空或最小实现，Task 2 补全）：

```python
class PinnedImage(QWidget):
    ZOOM_MIN = 0.1
    ZOOM_MAX = 5.0
    ZOOM_STEP = 1.1

    def __init__(self, img, pos, on_copy=None, on_save=None, on_close=None):
        super().__init__()
        self._img = img                       # 原图（物理像素），复制/保存用
        self._dpr = max(1.0, float(pos[2]))
        self._zoom = 1.0
        self._pixmap = _pil_to_qpixmap(img)   # from .qtutil import _pil_to_qpixmap
        self._pixmap.setDevicePixelRatio(self._dpr)
        self._drag_offset = None
        self._closed = False
        self._on_copy, self._on_save, self._on_close = on_copy, on_save, on_close
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setGeometry(pos[0], pos[1], *self._logical_size())

    def _logical_size(self):
        return (max(1, round(self._pixmap.width() / self._dpr * self._zoom)),
                max(1, round(self._pixmap.height() / self._dpr * self._zoom)))

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.SmoothPixmapTransform, self._zoom != 1.0)
            p.drawPixmap(self.rect(), self._pixmap)
        finally:
            p.end()
```

`_zoom_at` 锚点算法（保持锚点下的图像点不动，再改几何）：

```python
    def _zoom_at(self, anchor, direction):
        factor = self.ZOOM_STEP if direction > 0 else 1 / self.ZOOM_STEP
        new = min(self.ZOOM_MAX, max(self.ZOOM_MIN, self._zoom * factor))
        if new == self._zoom:
            return
        ratio = new / self._zoom
        gx = self.pos().x() + round(anchor.x() * ratio)
        gy = self.pos().y() + round(anchor.y() * ratio)
        self._zoom = new
        self.setGeometry(gx, gy, *self._logical_size())
```

拖动：`mousePressEvent` 左键记录 `self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()`；`mouseMoveEvent` 仅在 `e.buttons() & Qt.LeftButton` 时 `self.move(e.globalPosition().toPoint() - self._drag_offset)`。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_pinned.py -v`
Expected: PASS（7 个测试）

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -q && ruff check src tests`
Expected: 全绿

```bash
git add src/ui/pinned.py tests/test_pinned.py
git commit -m "feat: 钉图悬浮窗口基础（置顶/定位/拖动/滚轮缩放）"
```

---

### Task 2: PinnedImage 关闭与右键菜单

**Files:**
- Modify: `src/ui/pinned.py`
- Modify: `tests/test_pinned.py`

**Interfaces:**
- Consumes: Task 1 的 `PinnedImage` 构造与 `_zoom_at`
- Produces:
  - `_build_menu() -> QMenu`（动作标题依次为：复制、保存、重置大小、关闭；无对应回调时省略复制/保存）
  - `_show_menu(global_pos: QPoint)`（`_build_menu().exec(global_pos)`）
  - `keyPressEvent` Esc → `close()`；`mouseDoubleClickEvent` 左键 → `close()`
  - `closeEvent`：首次触发调 `on_close(self)`，重复 close 不再触发

- [ ] **Step 1: 追加失败测试到 `tests/test_pinned.py`**

```python
from PySide6.QtGui import QKeyEvent  # 文件头已有则跳过


def test_esc_closes(qt_app):
    w = _win(qt_app)
    w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert not w.isVisible()


def test_double_click_closes(qt_app):
    w = _win(qt_app)
    w.mouseDoubleClickEvent(_mouse(QEvent.Type.MouseButtonDblClick, (5, 5),
                                   (105, 25), Qt.LeftButton, Qt.LeftButton))
    assert not w.isVisible()


def test_menu_actions(qt_app):
    copied, saved = [], []
    w = _win(qt_app, on_copy=copied.append, on_save=saved.append)
    menu = w._build_menu()
    by = {a.text(): a for a in menu.actions()}
    assert list(by) == ["复制", "保存", "重置大小", "关闭"]
    by["复制"].trigger()
    assert copied and copied[0].size == (100, 50)
    by["保存"].trigger()
    assert saved and saved[0].size == (100, 50)
    w._zoom_at(QPoint(0, 0), +1)
    zoomed = w.width()
    by["重置大小"].trigger()
    assert w.width() != zoomed
    by["关闭"].trigger()
    assert not w.isVisible()


def test_menu_without_callbacks_omits_copy_save(qt_app):
    w = _win(qt_app)
    assert [a.text() for a in w._build_menu().actions()] == ["重置大小", "关闭"]
    w.close()


def test_on_close_fires_once(qt_app):
    """重复 close 只触发一次 on_close（holder.remove 二次调用会 ValueError）。"""
    closed = []
    w = _win(qt_app, on_close=closed.append)
    w.close()
    w.close()
    assert closed == [w]
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_pinned.py -v`
Expected: 新增测试 FAIL（`AttributeError: _build_menu` 等）

- [ ] **Step 3: 实现关闭与菜单**

要点：`_build_menu` 用 `QMenu(self)`，`addAction(...).triggered.connect(...)`；复制/保存分别调 `self._on_copy(self._img)` / `self._on_save(self._img)`；重置大小 = `_reset_zoom()`（`self._zoom = 1.0` 后 `setGeometry` 保持左上角不动）；关闭 = `self.close()`。`mousePressEvent` 右键分支调 `_show_menu(e.globalPosition().toPoint())`。`closeEvent` 用 `self._closed` 幂等保护（Task 1 已初始化该字段）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_pinned.py -v`
Expected: PASS（12 个测试）

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -q && ruff check src tests`

```bash
git add src/ui/pinned.py tests/test_pinned.py
git commit -m "feat: 钉图窗口关闭（Esc/双击/菜单）与右键菜单"
```

---

### Task 3: 钉图矢量图标

**Files:**
- Modify: `src/ui/tb_icons.py`（新增 `_paint_icon_pin`）
- Modify: `src/ui/selector.py`（tb_icons 重导出列表加 `_paint_icon_pin`）
- Modify: `tests/test_module_split.py:32-38`（图标名单加 `"pin"`，docstring 14→15）
- Modify: `tests/test_selector.py`（`test_all_icon_painters_produce_non_null_qicons` 名单加 `s._paint_icon_pin`、断言 `len == 15`；新增图钉形状测试）

**Interfaces:**
- Produces: `_paint_icon_pin(p, s, c)`——tb_icons 定义、selector 重导出（`selector._paint_icon_pin`）

- [ ] **Step 1: 更新既有测试 + 新增失败测试**

`tests/test_selector.py` 新增：

```python
def test_pin_icon_is_pushpin(sel_env):
    """钉图图标 = 圆形钉头（左上）+ 指向右下的斜针。"""
    lum = _icon_lum(sel_mod._tb_icon(sel_mod._paint_icon_pin))
    assert lum(0.40, 0.20) < 100, "钉图图标应有钉头上缘"
    assert lum(0.76, 0.78) < 100, "钉图针尖应指向右下"
    assert lum(0.80, 0.25) > 150, "钉图图标右上应为空白"
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_selector.py::test_pin_icon_is_pushpin tests/test_module_split.py -v`
Expected: FAIL — `AttributeError: ... _paint_icon_pin`

- [ ] **Step 3: 实现图标并重导出**

`tb_icons.py` 追加（风格对齐其他图标）：

```python
def _paint_icon_pin(p, s, c):
    """钉图：圆形钉头（左上）+ 指向右下的斜针。"""
    pen = QPen(c, max(1.5, s * 0.08))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(s * 0.22, s * 0.20, s * 0.36, s * 0.36))
    p.drawLine(QPointF(s * 0.47, s * 0.49), QPointF(s * 0.76, s * 0.78))
```

`selector.py` 的 `from .tb_icons import (...)` 列表加 `_paint_icon_pin`。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_selector.py tests/test_module_split.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/ui/tb_icons.py src/ui/selector.py tests/test_selector.py tests/test_module_split.py
git commit -m "feat: 钉图工具条矢量图标"
```

---

### Task 4: Selector 钉图动作与工具条按钮

**Files:**
- Modify: `src/ui/selector.py`（`__init__` 加 `on_pin=None` 参数与 `self.on_pin`；新增 `_pin()`）
- Modify: `src/ui/selector_toolbar.py`（import `_paint_icon_pin`；"保存"与"取消"之间加按钮）
- Modify: `tests/test_selector.py`（按钮集合测试加 `"pin"`；图标按钮测试加 `"pin"`、docstring 14→15；尾部顺序测试改 `("copy", "save", "pin", "cancel", "confirm")`；新增 `_pin` 动作测试）

**Interfaces:**
- Consumes: Task 3 的 `_paint_icon_pin`
- Produces:
  - `Selector(..., on_pin=None)`；`Selector._pin()`
  - 回调签名 `on_pin(region, img, pos)`：`region` = mss 物理坐标 `(l, t, w, h)`；`img` = 标注后 PIL 图；`pos = (逻辑x, 逻辑y, self._region_scale)`
  - 工具条按钮 key `"pin"`，位于 `save` 之后、`cancel` 之前

- [ ] **Step 1: 更新既有测试 + 新增失败测试**

`tests/test_selector.py` 新增：

```python
def test_pin_action_calls_on_pin(sel_env):
    """钉图：on_pin 收到 (region, img, pos)，选区窗口正常退出。"""
    pinned = []
    full = Image.new("RGB", (200, 200), (255, 255, 255))
    sel = _make(sel_env, full_img=full,
                on_pin=lambda r, i, p: pinned.append((r, i, p)))
    sel._mode = "adjust"
    sel._region = (10, 20, 60, 80)
    sel._init_region_img()
    sel._pin()
    assert len(pinned) == 1
    region, img, pos = pinned[0]
    assert region == (10, 20, 50, 60)      # mss 物理坐标（scale=1）
    assert img.size == (50, 60)
    assert pos == (sel._logical_origin_x + 10, sel._logical_origin_y + 20, 1.0)
    assert sel._finished and not sel.isVisible()


def test_pin_without_callback_does_nothing(sel_env):
    """未传 on_pin（默认 None）时点钉图不报错、不结束选区。"""
    sel = _make(sel_env)
    sel._mode = "adjust"
    sel._region = (10, 20, 60, 80)
    sel._init_region_img()
    sel._pin()
    assert not sel._finished
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_selector.py -v -k "pin or toolbar"`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'on_pin'` / 缺按钮

- [ ] **Step 3: 实现**

`selector.py`：`__init__` 签名在 `on_save` 后加 `on_pin=None`，存 `self.on_pin = on_pin`；docstring 补一行说明。新增方法（放在 `_save` 旁）：

```python
    def _pin(self):
        region = self._to_virtual_region()
        if region is None:
            self._cancel()
            return
        if self.on_pin is None:
            return
        self.result = region
        l, t, r, b = self._region
        pos = (self._logical_origin_x + l, self._logical_origin_y + t,
               self._region_scale)
        self._finish(lambda: self.on_pin(region, self._region_img, pos))
```

`selector_toolbar.py`：`_tb_icon_btn(bar, "save", ...)` 之后插入

```python
        self._tb_icon_btn(bar, "pin", _paint_icon_pin, "钉图", self._pin)
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_selector.py -q`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -q && ruff check src tests`

```bash
git add src/ui/selector.py src/ui/selector_toolbar.py tests/test_selector.py
git commit -m "feat: 选区工具条钉图按钮与 on_pin 回调"
```

---

### Task 5: app 接线（创建钉图窗口）+ 文档

**Files:**
- Modify: `src/app.py`（`_pinned_holder`、`_save_async`、`_on_save` 瘦身、`_on_pin`、`open_region_selector` 传 `on_pin`）
- Modify: `tests/test_app_integration.py`
- Modify: `README.md`（工具条按钮列表加"钉图"；新增"钉图"小节）

**Interfaces:**
- Consumes: Task 1/2 的 `PinnedImage(img, pos, on_copy=..., on_save=..., on_close=...)`；Task 4 的 `on_pin(region, img, pos)`
- Produces: `app._pinned_holder: list`、`app._on_pin(region, img, pos)`、`app._save_async(img)`

- [ ] **Step 1: 写失败测试（追加到 `tests/test_app_integration.py`）**

```python
def test_on_pin_creates_topmost_window(qt_app):
    """_on_pin 创建置顶钉图窗口并登记 holder；关闭后释放，重复关闭不报错。"""
    from PySide6.QtCore import Qt
    from src import app

    app._pinned_holder.clear()
    img = Image.new("RGB", (40, 30), (1, 2, 3))
    app._on_pin((0, 0, 40, 30), img, (5, 5, 1.0))
    assert len(app._pinned_holder) == 1
    w = app._pinned_holder[0]
    assert w.isVisible()
    assert w.windowFlags() & Qt.WindowStaysOnTopHint
    w.close()
    assert app._pinned_holder == []
    w.close()  # 二次关闭不崩（on_close 幂等，见 pinned.closeEvent）


def test_on_pin_none_region_does_nothing(qt_app):
    from src import app
    app._pinned_holder.clear()
    app._on_pin(None, None, None)
    assert app._pinned_holder == []


def test_pin_save_uses_async_save():
    """钉图"保存"：对话框在主线程、编码在工作线程（与 _on_save 同模式）。"""
    import threading
    import time
    from unittest.mock import patch
    from src import app

    info = {}

    def fake_save(img, path):
        info["t"] = threading.get_ident()

    with patch.object(app, "_ask_save_path", return_value="C:\\p\\x.png"), \
         patch.object(app, "save_image_as", fake_save):
        app._save_async(Image.new("RGB", (2, 2)))
        deadline = time.time() + 5
        while "t" not in info and time.time() < deadline:
            time.sleep(0.02)
    assert info.get("t") != threading.main_thread().ident
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_app_integration.py -v`
Expected: FAIL — `AttributeError: ... _pinned_holder` / `_on_pin` / `_save_async`

- [ ] **Step 3: 实现 app.py 接线**

- 顶部 import：`from .ui.pinned import PinnedImage`
- 模块级：`_pinned_holder = []`（注释同 `_selector_holder`：防 GC 提前销毁窗口）
- 抽出 `_save_async(img)`：现 `_on_save` 的"对话框 → 工作线程保存"主体原样搬入；`_on_save` 改为判空后调 `_save_async(annotated_img)`（既有 `_on_save` 测试 patch `app.save_image_as`/`_ask_save_path`，行为不变应继续通过）
- 新增：

```python
def _on_pin(region, img, pos):
    """选区"钉图"回调：创建置顶悬浮图片窗口，holder 持有引用。"""
    if region is None or img is None:
        return
    w = PinnedImage(img, pos, on_copy=_safe_copy_to_clipboard,
                    on_save=_save_async, on_close=_pinned_holder.remove)
    _pinned_holder.append(w)
    w.show()
```

- `open_region_selector` 的 `Selector(...)` 调用加 `on_pin=_on_pin,`

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_app_integration.py tests/test_app.py -v`
Expected: PASS（含既有 `_on_save` 系列）

- [ ] **Step 5: 更新 README**

- 第 76-81 行工具条按钮列表："复制 / 保存 / 取消 / 确认" → "复制 / 保存 / 钉图 / 取消 / 确认"
- "## 剪贴板" 小节前新增：

```markdown
## 钉图

选区工具条"钉图"按钮：标注后的图片以无边框悬浮窗口钉在屏幕上——

- 始终置顶、不被其他程序盖住；可同时钉多张
- 初始位置 = 选区原位置，100% 比例（高 DPI 下显示尺寸与屏幕一致）
- 左键按住拖动移动；滚轮缩放（10%–500%，以鼠标位置为锚点）
- Esc 或双击关闭；右键菜单：复制 / 保存 / 重置大小 / 关闭
- 钉图不自动进剪贴板（复制走右键菜单）
```

- [ ] **Step 6: 全量回归 + 提交**

Run: `python -m pytest -q && ruff check src tests`
Expected: 全绿

```bash
git add src/app.py tests/test_app_integration.py README.md
git commit -m "feat: 钉图端到端接线（app 创建悬浮窗口）+ README"
```
