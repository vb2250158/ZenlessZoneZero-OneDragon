"""保存独立检查实际使用的本机 OCR 输入，导出异常不改变识别结果。"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import cv2

from one_dragon.utils import gpu_executor
from one_dragon.utils.log_utils import log
from zzz_od.application.reward_status_inspection.header_geometry import header_columns

if TYPE_CHECKING:
    from collections.abc import Callable

    from cv2.typing import MatLike

    from one_dragon.base.matcher.match_result import MatchResultList
    from zzz_od.context.zzz_context import ZContext


def native_ocr_input(
    ctx: ZContext, page: str, node: str,
    *, validate_input: Callable[[MatLike], None] | None = None,
) -> list[dict]:
    """使用官方控制器原图作为本次独立 OCR 输入，默认不向磁盘导出。

    此检查需读取 UID，故使用控制器原图；普通截图的 UID 遮挡不变。
    输入只在本机保留，不向通知或日志输出账号文字。
    """
    image = ctx.controller.get_screenshot(independent=True)
    if image is None or image.shape[:2] != (1080, 1920):
        raise ValueError('奖励状态检查需要原生 1920x1080 游戏窗口输入')
    if validate_input is not None:
        validate_input(image)
    result = gpu_executor.submit(ctx.ocr.run_ocr, image).result(timeout=15)
    hits = ocr_hits(result)
    regions: list[dict] = []
    if page == 'city-fund' and node.startswith('city-status-'):
        # 大号档位在整屏检测时会合成一行；分列读取实际输入，不拆猜字符串。
        for left, right in header_columns(image):
            region = image[102:235, left:right]
            native = ocr_hits(gpu_executor.submit(ctx.ocr.run_ocr, region).result(timeout=15))
            mapped = [{**hit, 'inputRegion': 'reward-level-header', 'bbox': [hit['bbox'][0] + left, hit['bbox'][1] + 102,
                                     hit['bbox'][2] + left, hit['bbox'][3] + 102]}
                      for hit in native]
            hits.extend(mapped)
            regions.append({'inputRect': [left, 102, right, 235],
                            'inputRgbSha256': sha256(region.tobytes()).hexdigest(),
                            'result': native})
    observed_at = datetime.now(UTC).isoformat()
    export_input(image, hits, page, node, observed_at, regions)
    return hits


def ocr_hits(result: dict[str, MatchResultList]) -> list[dict]:
    """保留实际 OCR 文字、识别框与置信度，不替换数字。"""
    return [
        {
            'text': text,
            'bbox': [
                float(match.x),
                float(match.y),
                float(match.x + match.w),
                float(match.y + match.h),
            ],
            'confidence': float(match.confidence),
        }
        for text, matches in result.items()
        for match in matches
    ]


def export_input(
    image: MatLike, hits: list[dict], page: str, node: str, observed_at: str,
    regions: list[dict] | None = None,
) -> None:
    """显式设置本机输出目录时，写入同编号 PNG 和 JSON 原始识别记录。"""
    destination = os.environ.get('ZZZ_REWARD_STATUS_OUTPUT')
    if not destination:
        return
    try:
        root = Path(destination)
        if not root.is_absolute() or root.is_symlink():
            raise OSError('奖励检查输出目录必须为本机普通绝对目录')
        root.mkdir(parents=True, exist_ok=True)
        identifier = uuid4().hex
        leaf = f'zzz-reward-status-{identifier}.png'
        ok, encoded = cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
        if not ok:
            raise OSError('奖励检查 PNG 编码失败')
        content = encoded.tobytes()
        with (root / leaf).open('xb') as output:
            output.write(content)
        metadata = {
            'schemaVersion': 1,
            'method': 'official-onnxocr',
            'page': page,
            'node': node,
            'recognitionId': identifier,
            'inputImage': leaf,
            'inputImageSha256': sha256(content).hexdigest(),
            'imageSize': [1920, 1080],
            'coordinateSpace': 'recognition-input-pixels',
            'observedAt': observed_at,
            'frameCapturedAt': None,
            'frameCaptureTimeKnown': False,
            'diagnosticOnly': True,
            'localIdentityInspection': True,
            'result': hits,
            'regionInputs': regions or [],
        }
        with (root / f'zzz-reward-status-{identifier}.json').open(
            'x', encoding='utf-8'
        ) as output:
            json.dump(metadata, output, ensure_ascii=False)
    except (OSError, cv2.error):
        log.warning('奖励状态检查原生输入导出失败', exc_info=True)
