"""只读检查使用的导航约束；复用已登记画面和原有导航动作。"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.operation.operation import Operation
    from one_dragon.base.operation.operation_round_result import OperationRoundResult


WORLD_SCREENS: tuple[str, ...] = ('大世界-普通', '大世界-勘域')
COMPENDIUM_SCREENS: tuple[str, ...] = tuple(
    f'快捷手册-{name}' for name in ('目标', '日常', '训练', '作战', '战术')
)

# 这些是原有模板/OCR 区域。先识别遮罩，避免把对话后的主页误当安全起点。
BLOCKED_AREAS: tuple[tuple[str, str], ...] = (
    ('大世界', '对话框确认'),
    ('大世界', '对话框取消'),
    ('战斗画面', '按键-普通攻击'),
    ('战斗-菜单', '按钮-退出战斗'),
    ('战斗-菜单', '按钮-退出战斗-确认'),
    ('打开游戏', '一周年自选奖励'),
    ('打开游戏', '二周年自选奖励'),
    ('打开游戏', '标题-退出登录'),
    ('快捷手册', '活跃度奖励-确认'),
    ('丽都城募', '按钮-确认'),
)

# 严格入口只能使用原 screen_info 中的导航边，不能借可达路径进入其他玩法。
READONLY_EDGES: frozenset[tuple[str, str, str]] = frozenset({
    ('大世界-普通', '按钮-菜单', '菜单'),
    ('大世界-勘域', '勘域-菜单', '菜单'),
    ('大世界-普通', '快捷手册', '快捷手册-训练'),
    ('大世界-勘域', '快捷手册', '快捷手册-训练'),
    ('菜单', '按钮-返回', '大世界-普通'),
    *{(source, '按钮-关闭', target)
      for source in COMPENDIUM_SCREENS for target in ('菜单', '大世界-普通')},
    *{(source, f'TAB-{target.removeprefix("快捷手册-")}', target)
      for source in COMPENDIUM_SCREENS for target in COMPENDIUM_SCREENS},
})


class ReadonlyNavigation:
    """每次操作独立计数；拒绝不明画面，不调用通用恢复或选择对话。"""

    MAX_ACTIONS: ClassVar[int] = 12

    def __init__(self) -> None:
        self.action_count: int = 0

    def reset(self) -> None:
        """复用原生操作前重置本次导航预算。"""
        self.action_count = 0

    def guard(
        self, operation: Operation, screen: MatLike,
    ) -> OperationRoundResult | None:
        """检查原有对话/战斗/奖励区域，仅识别，不执行动作。"""
        if screen is None:
            return operation.round_fail('只读导航缺少当前截图')
        for screen_name, area_name in BLOCKED_AREAS:
            area = operation.ctx.screen_loader.get_area(screen_name, area_name)
            if area is None or not area.can_match:
                return operation.round_fail(f'只读导航缺少已登记识别区域：{screen_name}/{area_name}')
            result = operation.round_by_find_area(screen, screen_name, area_name)
            if result.is_success:
                return operation.round_fail(f'只读导航拒绝对话、选择或战斗：{screen_name}/{area_name}')
            if result.is_fail:
                return operation.round_fail(f'只读导航识别失败：{screen_name}/{area_name}')
        return None

    def navigate(
        self, operation: Operation, screen: MatLike, target: str,
        *, accept_world_variant: bool = False,
    ) -> OperationRoundResult:
        """执行一个已确认的原导航动作；每一步都用本轮截图重新识别。"""
        blocked = self.guard(operation, screen)
        if blocked is not None:
            return blocked
        if target not in ('大世界-普通', '菜单', '快捷手册-日常'):
            return operation.round_fail('只读导航目标未登记')
        current = self.classify(operation, screen)
        if current == target or (accept_world_variant and current in WORLD_SCREENS):
            return operation.round_success(current)

        # 城募没有独立的 id_mark；复用原有两个页签识别后，只允许已匹配的返回。
        if current == '丽都城募':
            return self._click_navigation(operation, screen, '菜单', '返回')
        if current not in (*WORLD_SCREENS, '菜单', *COMPENDIUM_SCREENS):
            return operation.round_fail('只读导航无法确认当前安全页面')
        route = operation.ctx.screen_loader.get_screen_route(current, target)
        if route is None or not route.can_go or not route.node_list:
            return operation.round_fail(f'只读导航没有已登记路径：{current} → {target}')
        if any((node.from_screen, node.from_area, node.to_screen) not in READONLY_EDGES
               for node in route.node_list):
            return operation.round_fail('只读导航路径包含未许可动作')
        step = route.node_list[0]
        if step.from_screen != current:
            return operation.round_fail('只读导航路径起点与当前截图不一致')
        return self._click_navigation(operation, screen, step.from_screen, step.from_area)

    def classify(self, operation: Operation, screen: MatLike) -> str | None:
        """复用完整画面识别；城募仅复用原来同时存在的两个页签。"""
        current = operation.check_and_update_current_screen(screen)
        if current is None and all(
            operation.round_by_find_area(screen, '丽都城募', name).is_success
            for name in ('等级回馈', '成长计划')
        ):
            return '丽都城募'
        return current

    def require_screen(
        self, operation: Operation, screen: MatLike, expected: tuple[str, ...],
    ) -> OperationRoundResult | None:
        """每个检查节点重新核实画面；无法确认则停止，不沿用上一节点状态。"""
        blocked = self.guard(operation, screen)
        if blocked is not None:
            return blocked
        if self.classify(operation, screen) not in expected:
            return operation.round_fail('只读检查当前页面与目标不一致')
        return None

    def _click_navigation(
        self, operation: Operation, screen: MatLike, area_screen: str, area_name: str,
    ) -> OperationRoundResult:
        """仅委托原生区域动作；次数耗尽或动作失败后不进入兜底恢复。"""
        exhausted = self.before_action(operation)
        if exhausted is not None:
            return exhausted
        result = operation.round_by_find_and_click_area(
            screen, area_screen, area_name, before_input=lambda: self.input_allowed(operation),
        )
        if not result.is_success:
            return operation.round_fail(f'只读导航动作失败，输入结果不明：{area_screen}/{area_name}')
        return operation.round_wait(f'只读导航：{area_screen}/{area_name}', wait=1)

    def before_action(self, operation: Operation) -> OperationRoundResult | None:
        """启动确认与页面导航共用本次动作预算；失败尝试也计数。"""
        if not self.input_allowed(operation):
            return operation.round_fail('只读任务已停止或暂停，取消输入')
        if self.action_count >= self.MAX_ACTIONS:
            return operation.round_fail('只读导航动作次数已达上限')
        self.action_count += 1
        return None

    @staticmethod
    def input_allowed(operation: Operation) -> bool:
        """读取原生任务状态；缺少状态也停止，防止不明运行上下文发出输入。"""
        context = operation.ctx.run_context
        return (getattr(context, 'is_context_stop', True) is False
                and getattr(context, 'is_context_pause', True) is False)
