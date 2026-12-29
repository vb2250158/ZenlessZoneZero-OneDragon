from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from zzz_od.context.zzz_context import ZContext


class OpenGame(Operation):
    """连接当前客户端。新进程仅由官方启动器创建。"""

    def __init__(self, ctx: ZContext):
        self.ctx: ZContext = ctx
        Operation.__init__(self, ctx, op_name=gt('连接游戏'), need_check_game_win=False)

    @operation_node(name='打开游戏', is_start_node=True, screenshot_before_round=False)
    def open_game(self) -> OperationRoundResult:
        if not self.ctx.controller.init_game_win():
            return self.round_fail('未找到匹配的绝区零窗口。请检查游戏路径并从官方启动器进入游戏')
        return self.round_success()

    @node_from(from_name='打开游戏')
    @operation_node(name='等待游戏打开', screenshot_before_round=False)
    def wait_game(self) -> OperationRoundResult:
        controller = self.ctx.controller
        if not controller.is_game_window_ready:
            return self.round_fail('本轮绝区零窗口已经退出或变化')
        controller.active_window()
        if not controller.is_game_window_ready:
            return self.round_fail('本轮绝区零窗口已经退出或变化')
        return self.round_success(status='已连接绝区零窗口，未检查登录状态', data='attached')
