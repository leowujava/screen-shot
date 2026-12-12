# 物理坐标系重构设计

## 意图与原因

当前架构使用 Qt 逻辑坐标（DIP）作为选区/鼠标的统一坐标系。在混合 DPI 多屏环境下（如 4K@150% + 1080p@100%），Qt 逻辑坐标存在**死区**：左屏逻辑区域 0-2560，右屏逻辑区域 3840-5760，中间 1280px 不对应任何物理屏幕。这导致选区坐标与物理截图的对应关系错位。

**根因**：Qt 逻辑坐标系在混合 DPI 下不连续。物理桌面是连续的（两屏紧邻），但 Qt 逻辑坐标中出现了间隙。

**解决方案**：禁用 Qt 自动 DPI 缩放，使用物理像素作为统一坐标系。物理坐标是连续的，与物理桌面一一对应，彻底消除死区。

## 目标

- 选区坐标在所有屏幕配置下连续（无死区）
- 适用于所有多屏配置：同 DPI、混合 DPI、不同分辨率、横排/竖排
- 裁剪输出与视觉选区精确一致
- 简化坐标映射代码（移除 ScreenMapping 逐屏映射）
- 保持现有功能完整：区域截图、全屏截图、OCR、钉图、工具栏

## 非目标

- 不改变截图机制（mss 不变）
- 不改变标注工具的绘制逻辑（它们在 region-local 物理坐标中工作）
- 不改变工具栏的视觉设计
- 不引入新依赖

## 反目标

- 不破坏单屏高 DPI 行为
- 不破坏现有测试（测试需更新但应通过）
- 不引入新的全局状态或线程问题

## 约束

- Qt 6 (PySide6)：必须与 Qt 的 DPI 处理兼容
- 仅 Windows（Win32 API 获取显示器信息）
- 性能：overlay 在拖拽期间必须流畅渲染
- 工具栏/钉图窗口需要手动 DPR 缩放以保持视觉一致性

## 方案

### 方案 1（已选）：物理坐标系 + 禁用 DPI 缩放

禁用 Qt 自动 DPI 缩放（`QT_ENABLE_HIGHDPI_SCALING=0` 或 `Qt::AA_DisableHighDpiScaling`），所有坐标使用物理像素。

- Overlay 窗口尺寸/位置使用物理像素
- 坐标系连续，无死区
- 鼠标坐标直接是物理像素
- `_crop_region` 直接从物理截图裁剪，无需逐屏映射
- 工具栏/钉图/对话框手动按 DPR 缩放

**优点**：坐标系连续且与物理桌面一致；彻底消除死区；代码大幅简化
**代价**：影响整个应用的 DPI 处理；UI 元素需要手动缩放

### 方案 2（已排除）：修复当前架构（死区 workaround）

保持 Qt 逻辑坐标 + 逐屏映射，显式处理死区。

**排除原因**：死区是 Qt 的根本行为，workaround 脆弱；其他混合 DPI 配置可能再次出问题；不解决根本问题。

## 设计决策

### 1. DPI 缩放禁用方式

使用环境变量 `QT_ENABLE_HIGHDPI_SCALING=0`（在 QApplication 创建前设置），或 `QApplication.setAttribute(Qt.ApplicationAttribute.AA_DisableHighDpiScaling)`。

**注意**：进程仍需保持 per-monitor DPI aware（Qt 默认设置），这样 Win32 API 和 mss 返回物理坐标。禁用 Qt 缩放后，Qt 将所有坐标视为物理像素。

**Builder 需验证**：具体 API 在 Qt 6/PySide6 中的行为；如果两种方式都不生效，需要其他方案。

### 2. Overlay 窗口

- 位置：物理虚拟桌面原点（来自 `_virtual_screen_origin()` / mss `monitors[0]["left"/"top"]`）
- 尺寸：物理虚拟桌面尺寸（来自 `capture_virtual_screen_size()` / mss `monitors[0]["width"/"height"]`）
- 鼠标坐标：物理像素（`_event_pos(event)` 直接返回物理坐标）
- `_region`：物理像素 (l, t, r, b)
- 底图：物理截图全分辨率直接显示（无需缩放/拼接）

### 3. 坐标简化

移除 `ScreenMapping` 逐屏映射逻辑：
- `_crop_region`：直接 `full_img.crop((l, t, r, b))`，无需逐屏迭代
- `_local_to_full`：移除（坐标已是物理）
- `_to_virtual_region`：简化为 `(l + origin_x, t + origin_y, r - l, b - t)`
- `_region_point`：简化为 `(x - l, y - t)`
- `_region_scale`：移除（坐标已是物理，无需缩放）
- `_scale_x/_scale_y`：移除

### 4. 标注工具

- 笔宽/字号：保持物理像素（输出一致）
- `_region_scale` 相关的缩放逻辑全部移除
- 画笔 patch、超采样等逻辑不变（它们在 region-local 物理坐标中工作）

### 5. 工具栏

- 位置：物理坐标（选区下方/上方）
- 尺寸：手动按所在屏幕的 DPR 缩放，保持视觉一致性
- 工具栏窗口使用物理坐标定位，但内部元素尺寸乘以 DPR

**Builder 需决定**：工具栏 DPR 缩放的具体实现方式（是在创建时缩放，还是在定位时缩放）。

### 6. 钉图窗口

- 位置：物理坐标
- 尺寸：手动按 DPR 缩放（钉图图片是物理分辨率，显示时需要缩放到逻辑尺寸）
- 或者：钉图窗口也使用物理坐标，图片按物理分辨率显示

**Builder 需决定**：钉图窗口的缩放策略。

### 7. `screenmap.py` 处理

- `ScreenMapping` dataclass：移除或简化
- `build_mappings`：移除
- `_win32_monitors`：保留（用于获取物理显示器矩形）
- `_qt_screens`：**注意**：禁用 Qt DPI 缩放后，`QScreen::devicePixelRatio()` 可能返回 1.0。DPR 来源改用 Win32 `GetDpiForMonitor`（通过 `_win32_monitors` 扩展或新增函数）。
- `qt_virtual_origin`：移除（不再需要逻辑原点）

### 8. 测试更新

- 移除/重写 `test_screenmap.py`（映射逻辑已移除）
- 更新 `test_selector.py` 中的坐标相关测试
- 更新 `test_capture.py`（如果有坐标相关断言）
- 新增多屏物理坐标测试（模拟混合 DPI 配置）

## 留给 Builder 的部分

1. **Qt 6 禁用 DPI 缩放的确切 API**：验证 `QT_ENABLE_HIGHDPI_SCALING=0` 和 `AA_DisableHighDpiScaling` 在 PySide6 中的行为
2. **工具栏 DPR 缩放实现**：具体缩放方式（创建时 vs 定位时）
3. **钉图窗口缩放策略**：物理分辨率显示 vs 逻辑缩放显示
4. **`screenmap.py` 的最终处理**：完全移除 vs 保留部分工具函数
5. **边界情况处理**：虚拟桌面原点为负值时的窗口定位；屏幕高度不一致时的 overlay 覆盖
6. **性能验证**：物理分辨率 overlay（5760×2160）的渲染性能是否可接受

## 风险

- **Qt 6 可能不支持完全禁用 DPI 缩放**：如果 `QT_ENABLE_HIGHDPI_SCALING=0` 不生效，需要其他方案（如使用 `QWindow` 替代 `QWidget`，或手动处理坐标转换）
- **工具栏/对话框在禁用 DPI 缩放后可能过小**：需要手动缩放，增加复杂度
- **物理分辨率 overlay 的性能**：5760×2160 的 pixmap 渲染可能比逻辑分辨率慢（但 mss 截图本身就是这个分辨率，所以差异不大）