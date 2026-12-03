"""独立只读应用工厂；不提供领奖运行记录。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.application.application_factory import ApplicationFactory
from zzz_od.application.reward_status_inspection import reward_status_inspection_const
from zzz_od.application.reward_status_inspection.reward_status_inspection_app import (
    RewardStatusInspectionApp,
)

if TYPE_CHECKING:
    from one_dragon.base.operation.application_base import Application
    from zzz_od.context.zzz_context import ZContext


class RewardStatusInspectionFactory(ApplicationFactory):
    """正式启动器可显式选择日常或城募页面，默认独立工具查看日常。"""

    def __init__(self, ctx: ZContext, page: str = 'daily') -> None:
        """冻结本次页面选择，不修改用户配置。"""
        if page not in {'daily', 'city-fund'}:
            raise ValueError('不支持的奖励检查页面')
        ApplicationFactory.__init__(self, reward_status_inspection_const)
        self.ctx: ZContext = ctx
        self.page: str = page

    def create_application(self, instance_idx: int, group_id: str) -> Application:
        """为当前实例创建检查应用，不创建原领奖记录。"""
        return RewardStatusInspectionApp(self.ctx, self.page)
