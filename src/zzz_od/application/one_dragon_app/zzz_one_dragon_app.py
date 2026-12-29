from one_dragon.base.config.one_dragon_config import InstanceRun
from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.one_dragon_app import OneDragonApp
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from zzz_od.application.zzz_application import ZApplication
from zzz_od.context.zzz_context import ZContext
from zzz_od.operation.enter_game.open_and_enter_game import OpenAndEnterGame
from zzz_od.operation.enter_game.switch_account import SwitchAccount


class ZOneDragonApp(OneDragonApp, ZApplication):

    """一条龙:按已启用顺序串跑各 app 的完整循环。会触发所有已启用玩法的副作用(含消耗体力/周限等)。"""

    def __init__(self, ctx: ZContext):
        op_to_enter_game = OpenAndEnterGame(ctx)
        op_to_switch_account = SwitchAccount(ctx)

        ZApplication.__init__(
            self,
            ctx=ctx,
            app_id=application_const.ONE_DRAGON_APP_ID,
        )
        OneDragonApp.__init__(
            self,
            ctx=ctx,
            op_to_enter_game=op_to_enter_game,
            op_to_switch_account=op_to_switch_account,
        )

    def _enter_ready_window(self) -> bool:
        return self.ctx.is_game_window_ready and self.ctx.controller.game_win.managed is True

    def handle_init(self) -> None:
        config = self.ctx.one_dragon_config
        if config.instance_run == InstanceRun.ALL.value.value:
            selected = config.instance_list_in_od
            if selected and (config.current_active_instance not in selected
                             or (len(selected) > 1 and self.ctx.controller.game_win.managed)):
                raise RuntimeError('当前窗口与所选实例不符，已保留原账号')
        super().handle_init()
        self.ctx.prepare_auto_close()

    @node_from(from_name='运行应用组')
    @operation_node(name='切换实例配置', screenshot_before_round=False)
    def switch_instance(self) -> OperationRoundResult:
        current = self._instance_list[self._instance_idx]
        target = self._instance_list[(self._instance_idx + 1) % len(self._instance_list)]
        if current.idx != target.idx:
            cfg = self.ctx.game_account_config
            other = type(cfg)(target.idx)
            if (not self.ctx.is_game_window_ready or self.ctx.controller.game_win.managed
                    or not cfg.game_path or cfg.game_path != other.game_path
                    or cfg.game_client != other.game_client or not other.has_login_info):
                return self.round_fail('已保留当前游戏。请从官方启动器打开下一实例后再运行')
        return super().switch_instance()


def __debug():
    ctx = ZContext()
    ctx.init()
    ctx.run_context.start_running()
    app = ZOneDragonApp(ctx)
    app.execute()

if __name__ == '__main__':
    __debug()
