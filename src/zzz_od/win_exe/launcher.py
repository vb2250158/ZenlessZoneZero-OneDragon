from __future__ import annotations

import argparse

from one_dragon.devtools import python_launcher
from one_dragon.launcher.exe_launcher import ExeLauncher
from one_dragon.version import __version__


class ZLauncher(ExeLauncher):
    """绝区零启动器"""

    def __init__(self):
        ExeLauncher.__init__(self, "绝区零 一条龙 启动器", __version__)

    def add_custom_arguments(self, parser: argparse.ArgumentParser) -> None:
        """正式启动器显式接收独立只读检查参数。"""
        super().add_custom_arguments(parser)
        parser.add_argument('--reward-status', choices=('daily', 'city-fund'),
                            help='独立查看奖励状态；必须同时指定 --onedragon')

    def build_launch_args(self, args: argparse.Namespace) -> list[str]:
        """转交只读选择，不接受电源或关闭游戏动作。"""
        arguments = super().build_launch_args(args)
        if args.reward_status is not None:
            if args.close_game or args.shutdown is not None or args.hibernate or args.sleep:
                raise ValueError('只读奖励检查不接受关机或关闭游戏参数')
            arguments.extend(['--reward-status', args.reward_status])
        return arguments

    def main(self, args: argparse.Namespace) -> None:
        """拒绝 GUI 模式携带只读参数后静默进入其他流程。"""
        if args.reward_status is not None and not args.onedragon:
            raise ValueError('只读奖励检查必须指定 --onedragon')
        super().main(args)

    def run_onedragon_mode(self, launch_args) -> None:
        python_launcher.run_python(["zzz_od", "application", "zzz_application_launcher"], no_windows=False, args=launch_args, piped=True)

    def run_gui_mode(self) -> None:
        python_launcher.run_python(["zzz_od", "gui", "app"], no_windows=True)


if __name__ == '__main__':
    launcher = ZLauncher()
    launcher.run()
