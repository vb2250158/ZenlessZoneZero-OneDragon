"""从实际标题带分隔线定位奖励列，排除被侧栏截断的窄列。"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cv2.typing import MatLike


def header_columns(image: MatLike) -> list[tuple[int, int]]:
    """只接受贯穿标题带的暗分隔线和相邻亮边，不猜测 OCR 数字。"""
    if image.shape[:2] != (1080, 1920):
        raise ValueError('奖励标题检查需要 1920x1080 输入')
    samples = image[104:335:7]
    groups: list[list[int]] = []
    for x in range(560, 1707):
        dark = samples[:, x].max(axis=1).astype('int16')
        bright = samples[:, x + 2].min(axis=1).astype('int16')
        if ((dark < 140) & (bright - dark > 60)).mean() < 0.96:
            continue
        if groups and x == groups[-1][-1] + 1:
            groups[-1].append(x)
        else:
            groups.append([x])
    lines = [sum(group) // len(group) for group in groups if len(group) <= 4]
    if not 4 <= len(lines) <= 6 or any(not 202 <= b-a <= 210 for a,b in zip(lines, lines[1:], strict=False)):
        raise ValueError('奖励标题分隔线不可读')
    edges = [559, *lines, 1708]
    columns = [(left+3, right-3) for left,right in zip(edges, edges[1:], strict=False)
               if 180 <= right-left <= 220]
    return [*columns, (1711, 1917)]
