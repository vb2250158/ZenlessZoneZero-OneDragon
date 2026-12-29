from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from zzz_od.context.zzz_context import ZContext
from zzz_od.operation.enter_game.open_game import OpenGame


class OpenAndEnterGame(Operation):

    def __init__(self, ctx: ZContext, *, readonly_navigation: bool = False):
        self.ctx: ZContext = ctx
        self.readonly_navigation: bool = readonly_navigation
        Operation.__init__(self, ctx, op_name=gt('连接并确认游戏画面'),
                           need_check_game_win=False)

    @operation_node(name='打开游戏', is_start_node=True, screenshot_before_round=False)
    def open_game(self) -> OperationRoundResult:
        """只连接已打开的客户端。"""
        op = OpenGame(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开游戏')
    @node_notify(when=NotifyTiming.CURRENT_FAIL, detail=True)
    @operation_node(name='进入游戏')
    def enter_game(self) -> OperationRoundResult:
        from zzz_od.operation.enter_game.enter_game import EnterGame
        from zzz_od.operation.readonly_navigation import (
            WORLD_SCREENS,
            ReadonlyNavigation,
        )

        if not self.ctx.is_game_window_ready:
            return self.round_fail('游戏窗口已变化，请重新确认')
        if self.ctx.controller.game_win.managed or self.readonly_navigation:
            # 已核交接沿用原生标题、资源更新和保留账号流程，禁止切换账号或输入密码。
            result = EnterGame(self.ctx, readonly_navigation=True).execute()
            if not result.success:
                return self.round_by_op_result(result)
        elif ReadonlyNavigation().require_screen(self, self.last_screenshot, WORLD_SCREENS) is not None:
            return self.round_fail('请先从官方启动器进入游戏并确认当前角色')
        if not self.ctx.is_game_window_ready:
            return self.round_fail('游戏窗口已变化，请重新确认')
        return self.round_success(status='已连接绝区零并确认游戏画面', data='attached')
