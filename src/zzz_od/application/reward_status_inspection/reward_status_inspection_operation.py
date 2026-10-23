"""复用官方导航查看奖励页，不调用领取或购买操作。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from zzz_od.application.reward_status_inspection.recognition_inputs import (
    native_ocr_input,
)
from zzz_od.operation.back_to_normal_world import BackToNormalWorld
from zzz_od.operation.goto.goto_menu import GotoMenu
from zzz_od.operation.readonly_navigation import WORLD_SCREENS, ReadonlyNavigation

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext


def header_levels(hits: list[dict]) -> set[int]:
    """只读取奖励列标题中的实际档位，不读取左侧等级或物品数量。"""
    return {
        int(hit['text'])
        for hit in hits
        if hit.get('inputRegion') == 'reward-level-header'
        and hit['text'].isascii()
        and hit['text'].isdecimal()
        and 1 <= int(hit['text']) <= 60
        and 550 <= hit['bbox'][0] < hit['bbox'][2] <= 1920
        and 100 <= hit['bbox'][1] < hit['bbox'][3] <= 240
    }


class RewardStatusInspectionOperation(Operation):
    """保存账号前后闭合输入和可读奖励页，领取判定由独立验收完成。"""

    def __init__(self, ctx: ZContext, page: str = 'daily') -> None:
        """冻结目标页面与有限历史检查次数。"""
        if page not in {'daily', 'city-fund'}:
            raise ValueError('不支持的奖励检查页面')
        Operation.__init__(
            self,
            ctx,
            op_name='奖励状态只读检查',
            timeout_seconds=240,
            need_check_game_win=False,
        )
        self.page: str = page
        self.history_index: int = 0
        self.seen_levels: set[int] = set()
        self.previous_levels: set[int] = set()
        self._readonly_policy: ReadonlyNavigation = ReadonlyNavigation()

    def handle_init(self) -> None:
        """每次检查从空历史开始，复用应用时不继承上次页面进度。"""
        super().handle_init()
        self.history_index = 0
        self.seen_levels.clear()
        self.previous_levels.clear()
        self._readonly_policy.reset()

    @operation_node(name='返回大世界', is_start_node=True)
    def back_at_first(self) -> OperationRoundResult:
        """复用官方恢复导航，不创建游戏控制器。"""
        return self.round_by_op_result(BackToNormalWorld(self.ctx, readonly_navigation=True).execute())

    @node_from(from_name='返回大世界')
    @operation_node(name='读取前置账号')
    def account_before(self) -> OperationRoundResult:
        """使用实际原图进行 OCR，仅封存本次原生识别输入。"""
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, WORLD_SCREENS)
        if blocked is not None:
            return blocked
        self._read_input('account-before', WORLD_SCREENS)
        return self.round_success()

    @node_from(from_name='读取前置账号')
    @operation_node(name='打开奖励页面')
    def open_page(self) -> OperationRoundResult:
        """日常进入快捷手册，城募复用菜单入口。"""
        if self.page == 'daily':
            return self._readonly_policy.navigate(self, self.last_screenshot, '快捷手册-日常')
        return self.round_by_op_result(GotoMenu(self.ctx, readonly_navigation=True).execute())

    @node_from(from_name='打开奖励页面')
    @operation_node(name='导航城募页')
    def open_city_fund(self) -> OperationRoundResult:
        """只点击菜单的城募入口；日常页不执行此动作。"""
        if self.page == 'daily':
            return self.round_success()
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, ('菜单',))
        if blocked is not None:
            return blocked
        area = self.ctx.screen_loader.get_area('菜单', '底部列表')
        if area is None:
            return self.round_fail('只读城募入口区域未配置')
        return self.round_by_ocr_and_click(
            self.last_screenshot, '丽都城募', area=area, success_wait=1, retry_wait=1
        )

    @node_from(from_name='导航城募页')
    @operation_node(name='查看等级回馈')
    def open_level_rewards(self) -> OperationRoundResult:
        """仅切换免费轨所在页，不调用开启、购买、确认或领取按钮。"""
        if self.page == 'daily':
            return self.round_success()
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, ('丽都城募',))
        if blocked is not None:
            return blocked
        return self.round_by_find_and_click_area(
            self.last_screenshot, '丽都城募', '等级回馈', success_wait=1, retry_wait=1
        )

    @node_from(from_name='查看等级回馈')
    @node_from(from_name='历史上一页')
    @operation_node(name='读取奖励状态')
    def inspect_page(self) -> OperationRoundResult:
        """原生 OCR 只判断页面和档位可读，不断言奖励已领取。"""
        expected = ('快捷手册-日常',) if self.page == 'daily' else ('丽都城募',)
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, expected)
        if blocked is not None:
            return blocked
        node = (
            'daily-status'
            if self.page == 'daily'
            else f'city-status-{self.history_index}'
        )
        hits = self._read_input(node, expected)
        texts = {''.join(hit['text'].split()) for hit in hits}
        if self.page == 'daily':
            if '今日最大活跃度' not in texts or '日常' not in texts:
                return self.round_fail('日常奖励页面不可读')
            return self.round_success('完整')
        if '等级回馈' not in texts or '基础方案' not in texts:
            return self.round_fail('免费等级回馈页面不可读')
        levels = header_levels(hits)
        if not levels or (
            self.history_index > 0 and min(levels) >= min(self.previous_levels)
        ):
            return self.round_fail('历史奖励档位缺失或翻页未前进')
        self.seen_levels.update(levels)
        self.previous_levels = levels
        if 1 in levels:
            return self.round_success('完整')
        self.history_index += 1
        return (
            self.round_success('继续')
            if self.history_index < 12
            else self.round_fail('历史奖励检查次数已达上限')
        )

    @node_from(from_name='读取奖励状态', status='继续')
    @operation_node(name='历史上一页')
    def previous_page(self) -> OperationRoundResult:
        """用官方控制器向右拖动标题带，下一节点必须识别到较早档位。"""
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, ('丽都城募',))
        if blocked is not None:
            return blocked
        area = self.ctx.screen_loader.get_area('丽都城募', '只读-历史标题拖动')
        if area is None:
            return self.round_fail('历史标题拖动区域未配置')
        # 两端都在标题带，避开免费奖励、成长计划和所有购买入口。
        self.ctx.controller.drag_to(
            start=Point(area.x1, area.center.y),
            end=Point(area.x2, area.center.y),
            duration=1,
        )
        return self.round_success('只读-历史标题拖动', wait=1)

    @node_from(from_name='读取奖励状态', status='完整')
    @operation_node(name='检查后返回大世界')
    def back_afterwards(self) -> OperationRoundResult:
        """复用官方返回操作，不改变原领奖应用记录。"""
        return self.round_by_op_result(BackToNormalWorld(self.ctx, readonly_navigation=True).execute())

    @node_from(from_name='检查后返回大世界')
    @operation_node(name='读取后置账号')
    def account_after(self) -> OperationRoundResult:
        """封存同次账号复核输入，终态只表示检查流程结束。"""
        blocked = self._readonly_policy.require_screen(self, self.last_screenshot, WORLD_SCREENS)
        if blocked is not None:
            return blocked
        self._read_input('account-after', WORLD_SCREENS)
        return self.round_success('只读检查完成，未执行奖励领取')

    def _read_input(self, node: str, expected: tuple[str, ...]) -> list[dict]:
        """验证实际未遮挡 OCR 输入，避免上一帧检查与本次取图之间页面变化。"""
        def validate(image: MatLike) -> None:
            blocked = self._readonly_policy.require_screen(self, image, expected)
            if blocked is not None:
                raise ValueError(blocked.status)

        return native_ocr_input(self.ctx, self.page, node, validate_input=validate)
