"""选区几何：物理坐标裁剪 / 坐标换算 / 撤销快照预算。

从 selector.py 拆出的 RegionMixin：方法全部操作 Selector 实例状态
（self._region / self.full_img / self.undo 等，
定义见 selector.Selector.__init__），通过多重继承组合，不反向依赖 selector。

物理坐标系重构后，所有坐标均为物理像素，无需逻辑↔物理映射。
"""
from PIL import Image, ImageChops


# 标注层二值化 LUT（0 → 0，其余 → 255）。
# .point() 传 LUT 走 C 级查表，替代逐像素 Python lambda
# （选区移动重定基时对整张选区图执行，lambda 版百万像素级耗时）。
_THRESHOLD_LUT = (0,) + (255,) * 255

# 撤销快照内存预算：每份快照 ≈ 选区宽 × 高 × 3 字节（RGB），
# 快照总数按选区尺寸动态计算（见 Selector._undo_maxlen_for）。
_UNDO_MEMORY_BUDGET = 256 * 1024 * 1024
_UNDO_MAXLEN = 50
_UNDO_MINLEN = 5


class RegionMixin:
    """选区 crop 与坐标换算（与 Selector 组合使用，见模块 docstring）。"""

    def _crop_region(self, region):
        """按物理选区从整屏截图裁出选区图（直接物理裁剪，无缩放）。"""
        if self.full_img is None:
            return None
        l, t, r, b = region
        return self.full_img.crop((l, t, r, b))

    def _init_region_img(self):
        """从 full_img crop 出 region_img，并按选区尺寸调整撤销快照上限。"""
        if self.full_img is None:
            return
        img = self._crop_region(self._region)
        if img is None:
            return
        self._region_img = img
        self.undo.maxlen = self._undo_maxlen_for(img.width, img.height)

    def _region_point(self, x, y):
        """overlay 物理坐标 → 选区图局部坐标（越界自动 clamp）。"""
        l, t, r, b = self._region
        rx = x - l
        ry = y - t
        max_x = max(0, (r - l) - 1)
        max_y = max(0, (b - t) - 1)
        return max(0, min(rx, max_x)), max(0, min(ry, max_y))

    @staticmethod
    def _undo_maxlen_for(w, h):
        """撤销快照份数上限：min(_UNDO_MAXLEN, 预算 // 单份字节数)，下限 _UNDO_MINLEN。"""
        per = max(1, w * h * 3)
        return max(_UNDO_MINLEN, min(_UNDO_MAXLEN, _UNDO_MEMORY_BUDGET // per))

    def _rebase_annotations(self, img, old_base, new_base):
        """选区移动（尺寸不变）：把 img 的标注层重新定基到新位置。

        标注层 = img 与旧位置底图 old_base 的像素差（含抗锯齿边缘）；
        贴到新位置底图 new_base 上——新位置的屏幕内容可见，标注跟随保留。
        无标注（纯白/原图）时返回 new_base 的副本（仅位置变化）。
        """
        if img.size != new_base.size:
            return img
        # C 级 LUT 二值化（任意非零差 → 255），替代逐像素 Python lambda
        mask = ImageChops.difference(img, old_base).convert("L").point(
            _THRESHOLD_LUT)
        if mask.getbbox() is None:
            return new_base.copy()
        base = new_base.copy()
        base.paste(img, (0, 0), mask)
        return base

    def _adjust_region(self):
        """调整选区后重新 crop、清空标注和撤销栈。"""
        if self._region is None:
            return
        l, t, r, b = self._region
        W, H = self._actual_w, self._actual_h
        l = max(0, min(l, W))
        t = max(0, min(t, H))
        r = max(0, min(r, W))
        b = max(0, min(b, H))
        if r - l < self.MIN_SIZE or b - t < self.MIN_SIZE:
            return
        self._init_region_img()
        self.undo.clear()
        self._render_moved_region()

    def _to_virtual(self, wx, wy):
        return (wx + self.origin_x, wy + self.origin_y)

    def _calc_region(self, wx1, wy1, wx2, wy2):
        vx1, vy1 = self._to_virtual(wx1, wy1)
        vx2, vy2 = self._to_virtual(wx2, wy2)
        left = min(vx1, vx2)
        top = min(vy1, vy2)
        w = abs(vx2 - vx1)
        h = abs(vy2 - vy1)
        if w < self.MIN_SIZE or h < self.MIN_SIZE:
            return None
        return (left, top, w, h)

    @staticmethod
    def _is_tiny_region(region):
        """region 是否仍是按下时的 1x1 占位框（纯点击、未拖出真实选区）。"""
        l, t, r, b = region
        return (r - l) <= 1 and (b - t) <= 1

    def _to_virtual_region(self):
        """当前选区 → mss 虚拟桌面坐标 (left, top, width, height)；无选区返回 None。

        物理坐标系下直接加 origin 偏移，无需映射。
        """
        if self._region is None:
            return None
        l, t, r, b = self._region
        return (l + self.origin_x, t + self.origin_y, r - l, b - t)

    def _normalize(self, region):
        l, t, r, b = region
        l, r = min(l, r), max(l, r)
        t, b = min(t, b), max(t, b)
        W, H = self._actual_w, self._actual_h
        if r < 0 or b < 0 or l >= W or t >= H:
            return None
        l = max(0, min(l, W))
        t = max(0, min(t, H))
        r = max(0, min(r, W))
        b = max(0, min(b, H))
        if r - l < self.MIN_SIZE or b - t < self.MIN_SIZE:
            return None
        return (l, t, r, b)

    def _handle_coords(self, l, t, r, b):
        return {
            "nw": (l, t), "n": ((l + r) // 2, t), "ne": (r, t),
            "e": (r, (t + b) // 2), "se": (r, b),
            "s": ((l + r) // 2, b), "sw": (l, b), "w": (l, (t + b) // 2),
        }