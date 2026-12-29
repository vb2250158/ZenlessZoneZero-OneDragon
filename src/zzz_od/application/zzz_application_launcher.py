import argparse
import sys

from one_dragon.launcher.application_launcher import ApplicationLauncher
from zzz_od.context.zzz_context import ZContext


class ZApplicationLauncher(ApplicationLauncher):
    """绝区零应用启动器"""

    def __init__(self):
        ApplicationLauncher.__init__(self)

    def create_context(self):
        return ZContext()

    def add_custom_arguments(self, parser: argparse.ArgumentParser) -> None:
        """显式进入独立奖励检查；默认每日启动参数不变。"""
        parser.add_argument(
            '--reward-status',
            choices=('daily', 'city-fund'),
            help='只查看奖励状态，不领取、购买或修改原领奖记录',
        )

    def set_temp_instance_config(self, instance_indices: list[int]) -> bool:
        if self.ctx.current_instance_idx not in instance_indices:
            return False
        return super().set_temp_instance_config(instance_indices)

    def run_application(self, args: argparse.Namespace) -> None:
        """通过现有运行上下文执行独立应用，不重放每日领取。"""
        if args.reward_status is None:
            self.ctx.cli_close_game = args.close_game
            return super().run_application(args)
        from one_dragon.utils.log_utils import log
        from zzz_od.application.reward_status_inspection.reward_status_inspection_factory import (
            RewardStatusInspectionFactory,
        )

        try:
            if args.shutdown is not None or args.close_game or args.hibernate or args.sleep:
                raise ValueError('只读奖励检查不接受关机或关闭游戏参数')
            # 正常初始化仍由官方上下文完成；独立工厂不提供领奖记录。
            import time

            started = time.monotonic()
            while not self.ctx.ready_for_application:
                if time.monotonic() - started >= 60:
                    raise RuntimeError('奖励检查上下文初始化超时')
                time.sleep(0.1)
            factory = RewardStatusInspectionFactory(self.ctx, args.reward_status)
            self.ctx.run_context.registry_application(factory, default_group=False)
            self.ctx.run_context.run_application(
                factory.app_id,
                self.ctx.current_instance_idx,
                'reward-status-inspection',
            )
            result = self.ctx.run_context.last_application_result
            if result is None or not result.success:
                raise RuntimeError('奖励状态只读检查失败')
            log.info(
                'reward-status.inspection.completed page=%s; no reward collection executed',
                args.reward_status,
            )
        finally:
            self.ctx.after_app_shutdown()


def main(args: list[str] | None = None) -> None:
    if args is not None:
        sys.argv = [sys.argv[0]] + args
    launcher = ZApplicationLauncher()
    launcher.run()


if __name__ == '__main__':
    main()
