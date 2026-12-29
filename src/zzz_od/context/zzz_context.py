from __future__ import annotations

from functools import cached_property

from one_dragon.base.operation.one_dragon_context import OneDragonContext


class ZContext(OneDragonContext):

    def __init__(self,):

        OneDragonContext.__init__(self)

        # 后续所有用到自动战斗的 都统一设置到这个里面
        from zzz_od.auto_battle.auto_battle_context import AutoBattleContext
        self.auto_battle_context: AutoBattleContext = AutoBattleContext(self)

    #------------------- 需要懒加载的都使用 @cached_property -------------------#

    #------------------- 以下是 游戏/脚本级别的 -------------------#

    @cached_property
    def model_config(self):
        from zzz_od.config.model_config import ModelConfig
        return ModelConfig(self.repo_config)

    @cached_property
    def map_service(self):
        from zzz_od.game_data.map_area import MapAreaService
        return MapAreaService()

    @cached_property
    def compendium_service(self):
        from zzz_od.game_data.compendium import CompendiumService
        return CompendiumService()

    @cached_property
    def world_patrol_service(self):
        from zzz_od.application.world_patrol.world_patrol_service import (
            WorldPatrolService,
        )
        return WorldPatrolService(self)

    @cached_property
    def telemetry(self):
        from zzz_od.telemetry.telemetry_manager import TelemetryManager
        return TelemetryManager(self)

    @cached_property
    def lost_void(self):
        from zzz_od.application.hollow_zero.lost_void.context.lost_void_context import (
            LostVoidContext,
        )
        return LostVoidContext(self)

    @cached_property
    def withered_domain(self):
        from zzz_od.application.hollow_zero.withered_domain.withered_domain_context import (
            WitheredDomainContext,
        )
        return WitheredDomainContext(self)

    #------------------- 以下是 账号实例级别的 需要在 reload_instance_config 中刷新 -------------------#

    @cached_property
    def game_config(self):
        from zzz_od.config.game_config import GameConfig
        return GameConfig(self.current_instance_idx)

    @cached_property
    def team_config(self):
        from zzz_od.config.team_config import TeamConfig
        return TeamConfig(self.current_instance_idx)

    @cached_property
    def battle_assistant_config(self):
        from zzz_od.application.battle_assistant.battle_assistant_config import (
            BattleAssistantConfig,
        )
        return BattleAssistantConfig(self.current_instance_idx)

    def reload_instance_config(self) -> None:
        OneDragonContext.reload_instance_config(self)

        to_clear_props = [
            'game_config',
            'team_config',
            'battle_assistant_config',
        ]
        for prop in to_clear_props:
            if prop in self.__dict__:
                del self.__dict__[prop]

    def _get_win_title(self) -> str:
        """获取当前配置对应的窗口标题"""
        if self.game_account_config.use_custom_win_title:
            return self.game_account_config.custom_win_title
        from one_dragon.base.config.game_account_config import GameRegionEnum
        if self.game_account_config.game_region == GameRegionEnum.CN.value.value \
                or self.game_account_config.game_region == GameRegionEnum.CNB.value.value:
            return '绝区零'
        else:
            return 'ZenlessZoneZero'

    cli_close_game: bool | None = None
    _close_token: tuple | None = None

    def _close_identity(self) -> tuple | None:
        """仅在自动关窗的首尾核对本轮角色，不记录画面或账号。"""
        import hashlib
        import re
        from logging import DEBUG

        import cv2

        from one_dragon.utils.log_utils import log

        try:
            if (not self.is_game_window_ready or self.controller.game_win.managed
                    or log.isEnabledFor(DEBUG)):
                return None
            def current():
                window = self.controller.game_win
                return self.controller, window, window.binding, self.current_instance_idx

            before = current()
            if not before[2]:
                return None
            frame = self.controller.get_screenshot(independent=True)
            if frame is None or frame.shape[:2] != (1080, 1920):
                return None
            # 仅支持已校验的九位布局。扩大到屏幕右边缘复读，避免首尾截断和数字前缀误判。
            seen = None
            for right in (1893, 1920):
                roi = frame[1047:1076, 1745:right]
                raw = self.ocr.run_ocr_single_line(cv2.resize(roi, None, fx=2, fy=2), threshold=0.95)
                match = re.fullmatch(r'UID[:：]?([0-9]{9})', re.sub(r'\s', '', raw), re.I)
                if not match or (seen is not None and seen != match[1]):
                    return None
                seen = match[1]
            if self.is_game_window_ready and current() == before:
                return before, hashlib.sha256(seen.encode('ascii')).digest()
        except Exception:
            # 识别异常不能中断应用，亦不向日志写入 OCR 输入。
            return None
        return None

    def prepare_auto_close(self) -> None:
        from one_dragon.base.config.one_dragon_config import AfterDoneOpEnum

        enabled = self.cli_close_game
        if enabled is None:
            enabled = self.one_dragon_config.after_done == AfterDoneOpEnum.CLOSE_GAME.value.value
        self._close_token = self._close_identity() if enabled else None

    def allow_auto_close(self, result) -> bool:
        from one_dragon.base.operation.application.application_run_context import (
            RunFinishReason,
        )
        from one_dragon.utils.log_utils import log

        if self.run_context.last_run_result is not result or not self.run_context.is_context_stop:
            return False
        token, self._close_token = self._close_token, None
        if (result.finish_reason == RunFinishReason.COMPLETED and token is not None
                and token == self._close_identity() and self.run_context.last_run_result is result
                and self.run_context.is_context_stop):
            return True
        log.warning('本轮未完成或未确认同一角色和窗口，已保留游戏')
        return False

    def on_switch_instance(self) -> None:
        """
        切换实例后更新 controller 的窗口标题和账号配置
        """
        from zzz_od.controller.zzz_pc_controller import ZPcController

        controller = self.controller
        if not isinstance(controller, ZPcController):
            return

        new_win_title = self._get_win_title()
        controller.game_win.account = self.game_account_config
        controller.set_window_title(new_win_title)
        controller.sync_game_config(self.game_config)

    def init_controller(self) -> None:
        from one_dragon.base.config.game_account_config import GamePlatformEnum
        if self.game_account_config.platform == GamePlatformEnum.PC.value.value:
            if self.controller is not None:
                self.controller.cleanup_after_app_shutdown()
            from zzz_od.controller.zzz_pc_controller import ZPcController
            self.controller: ZPcController = ZPcController(
                game_config=self.game_config,
                screenshot_method=self.env_config.screenshot_method,
                standard_width=self.project_config.screen_standard_width,
                standard_height=self.project_config.screen_standard_height
            )
            # 初始化窗口标题
            self.controller.game_win.account = self.game_account_config
            self.controller.set_window_title(self._get_win_title())

    def init_for_application(self) -> None:
        self.map_service.reload()  # 传送需要用的数据
        self.compendium_service.reload()  # 快捷手册
        self.auto_battle_context.init_screen_area()  # 自动战斗相关的区域 依赖 ScreenLoader

    def init_others(self) -> None:
        self.telemetry.initialize()  # 遥测

    def after_app_shutdown(self) -> None:
        """
        App关闭后进行的操作 关闭一切可能资源操作
        """
        if hasattr(self, 'telemetry') and self.telemetry:
            self.telemetry.shutdown()

        # 上层清理依赖框架服务(如 StateRecordService)，必须先于框架清理
        self.withered_domain.after_app_shutdown()
        self.auto_battle_context.after_app_shutdown()

        from zzz_od.auto_battle.auto_battle_operator import AutoBattleOperator
        AutoBattleOperator.after_app_shutdown()

        OneDragonContext.after_app_shutdown(self)
