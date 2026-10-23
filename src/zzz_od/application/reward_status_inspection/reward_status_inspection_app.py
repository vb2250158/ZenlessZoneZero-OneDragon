"""完成官方启动后再开始独立计时的奖励状态检查。"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from zzz_od.application.reward_status_inspection import reward_status_inspection_const
from zzz_od.application.reward_status_inspection.reward_status_inspection_operation import (
    RewardStatusInspectionOperation,
)
from zzz_od.application.zzz_application import ZApplication
from zzz_od.operation.enter_game.open_and_enter_game import OpenAndEnterGame

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext


class RewardStatusInspectionApp(ZApplication):
    """启动沿用官方边界，检查保留原 240 秒和最多 12 次历史页面上限。"""

    def __init__(self, ctx: ZContext, page: str = 'daily') -> None:
        """冻结目标页面，不改变原领奖运行记录或官方启动操作。"""
        if page not in {'daily', 'city-fund'}:
            raise ValueError('不支持的奖励检查页面')
        ZApplication.__init__(self, ctx, reward_status_inspection_const.APP_ID,
                              op_name='奖励状态检查启动',
                              op_to_enter_game=OpenAndEnterGame(ctx, readonly_navigation=True))
        self.page: str = page

    @operation_node(name='执行奖励状态只读检查', is_start_node=True, screenshot_before_round=False)
    def inspect_rewards(self) -> OperationRoundResult:
        """官方启动节点完成后创建新的检查操作，启动耗时不占检查预算。"""
        return self.round_by_op_result(RewardStatusInspectionOperation(self.ctx, self.page).execute())
