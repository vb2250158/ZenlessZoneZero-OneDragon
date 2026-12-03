from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

from one_dragon.launcher.runtime_launcher import RuntimeLauncher
from one_dragon.version import __version__

# src/ 目录检查
_SRC_DIR = Path(sys.executable).parent / "src"
if not _SRC_DIR.is_dir():
    ctypes.windll.user32.MessageBoxW(
        None,
        f"缺少 src 目录：\n{_SRC_DIR}\n\n请重新解压完整的 WithRuntime 压缩包。",
        "OneDragon 集成启动器",
        0x10,  # MB_ICONERROR
    )
    sys.exit(1)


class ZLauncher(RuntimeLauncher):
    """绝区零启动器"""

    def __init__(self) -> None:
        RuntimeLauncher.__init__(self, "绝区零 一条龙 启动器", __version__)

    def add_custom_arguments(self, parser: argparse.ArgumentParser) -> None:
        """显式的只读参数由正式集成启动器转交应用启动器。"""
        super().add_custom_arguments(parser)
        parser.add_argument(
            '--reward-status', choices=('daily', 'city-fund'),
            help='独立查看奖励状态；必须同时指定 --onedragon',
        )

    def build_launch_args(self, args: argparse.Namespace) -> list[str]:
        """只读入口不接受会关闭游戏或电源的后续动作。"""
        arguments = super().build_launch_args(args)
        if args.reward_status is not None:
            if args.close_game or args.shutdown is not None or args.hibernate or args.sleep:
                raise ValueError('只读奖励检查不接受关机或关闭游戏参数')
            arguments.extend(['--reward-status', args.reward_status])
        return arguments

    def main(self, args: argparse.Namespace) -> None:
        """拒绝把只读参数误用于 GUI，避免静默进入普通每日。"""
        if args.reward_status is not None and not args.onedragon:
            raise ValueError('只读奖励检查必须指定 --onedragon')
        super().main(args)

    def _do_run_onedragon(self, launch_args: list[str]) -> None:
        from zzz_od.application.zzz_application_launcher import main
        main(launch_args)

    def _do_run_gui(self) -> None:
        from zzz_od.gui.app import main
        main()


if __name__ == '__main__':
    launcher = ZLauncher()
    launcher.run()
