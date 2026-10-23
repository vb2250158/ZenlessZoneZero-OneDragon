"""只读入口沿原生节点和页面路径运行；所有输入均为本地桩。"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from one_dragon.base.operation import operation as operation_module
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum
from one_dragon.base.screen.screen_loader import ScreenContext, ScreenRouteNode
from zzz_od.application.reward_status_inspection import recognition_inputs
from zzz_od.application.reward_status_inspection.reward_status_inspection_app import (
    RewardStatusInspectionApp,
)
from zzz_od.application.reward_status_inspection.reward_status_inspection_operation import (
    RewardStatusInspectionOperation,
)
from zzz_od.operation.back_to_normal_world import BackToNormalWorld
from zzz_od.operation.enter_game.enter_game import EnterGame
from zzz_od.operation.enter_game.open_and_enter_game import OpenAndEnterGame
from zzz_od.operation.goto.goto_menu import GotoMenu
from zzz_od.operation.readonly_navigation import BLOCKED_AREAS, ReadonlyNavigation


@pytest.fixture
def screens() -> ScreenContext:
    value = ScreenContext()
    value.reload(from_separated_files=True)
    return value


def context(screens: ScreenContext) -> SimpleNamespace:
    return SimpleNamespace(
        screen_loader=screens, controller=Mock(screenshot_method='test'),
        game_account_config=SimpleNamespace(game_region='cn', has_login_info=False),
        game_config=SimpleNamespace(type_input_way='keyboard'),
        one_dragon_config=SimpleNamespace(current_instance_should_force_login=False,
                                         current_instance_force_login=False),
        is_game_window_ready=True, current_instance_idx=1,
        run_context=SimpleNamespace(is_context_stop=False, is_context_pause=False,
                                    event_bus=Mock(), get_run_record=Mock(return_value=None)),
        dispatch_event=Mock(), unlisten_all_event=Mock(),
    )


def wire(op: Operation, current: str | None = '大世界-普通',
         blocked: tuple[str, str] | None = None) -> Operation:
    op.last_screenshot = object()
    op.check_and_update_current_screen = Mock(return_value=current)
    op._after_round_wait = Mock()

    def find(screen: object, name: str, area: str, **kwargs: object):
        if (name, area) == blocked:
            return op.round_success(area)
        return op.round_retry(area)

    op.round_by_find_area = Mock(side_effect=find)
    op.round_by_find_and_click_area = Mock(return_value=op.round_success())
    op.round_by_click_area = Mock(return_value=op.round_success())
    op.round_by_ocr_and_click = Mock(return_value=op.round_success())
    return op


@pytest.mark.parametrize('blocked', BLOCKED_AREAS)
@pytest.mark.parametrize('kind', ['back', 'menu', 'startup'])
def test_modals_override_home_underlay(screens, blocked, kind):
    ctx = context(screens)
    cls = {'back': BackToNormalWorld, 'menu': GotoMenu, 'startup': EnterGame}[kind]
    op = wire(cls(ctx, readonly_navigation=True), blocked=blocked)
    op.is_gray_loading_screen = Mock(return_value=False)
    result = op.wait_loading() if kind == 'startup' else op.check_screen_and_run()
    assert result.is_fail, result.status
    op.round_by_find_and_click_area.assert_not_called()
    op.round_by_click_area.assert_not_called()
    assert not ctx.controller.method_calls


@pytest.mark.parametrize('current', [None, '战斗画面', '未知剧情', '空洞内部'])
def test_unknown_or_gameplay_has_no_fallback(screens, current):
    op = wire(BackToNormalWorld(context(screens), readonly_navigation=True), current)
    assert op.check_screen_and_run().is_fail
    op.round_by_find_and_click_area.assert_not_called()
    op.round_by_click_area.assert_not_called()


@pytest.mark.parametrize('current,target', [('大世界-普通', '菜单'),
    ('大世界-普通', '快捷手册-日常'), ('快捷手册-日常', '大世界-普通'),
    ('菜单', '大世界-普通'), ('大世界-勘域', '菜单')])
def test_original_routes_are_usable(screens, current, target):
    op = wire(Operation(context(screens)), current)
    policy = ReadonlyNavigation()
    result = policy.navigate(op, op.last_screenshot, target)
    assert result.result == OperationRoundResultEnum.WAIT, result.status
    op.round_by_find_and_click_area.assert_called_once()
    assert policy.action_count == 1


def test_all_route_edges_checked_before_first_click(screens):
    op = wire(Operation(context(screens)))
    route = SimpleNamespace(can_go=True, node_list=[
        ScreenRouteNode('大世界-普通', '按钮-菜单', '菜单'),
        ScreenRouteNode('菜单', '领取', '快捷手册-日常'),
    ])
    screens.get_screen_route = Mock(return_value=route)
    assert ReadonlyNavigation().navigate(op, op.last_screenshot, '快捷手册-日常').is_fail
    op.round_by_find_and_click_area.assert_not_called()


def test_navigation_budget_and_failed_action_stop(screens):
    op = wire(Operation(context(screens)))
    policy = ReadonlyNavigation()
    for _ in range(12):
        assert policy.navigate(op, op.last_screenshot, '菜单').result == OperationRoundResultEnum.WAIT
    assert policy.navigate(op, op.last_screenshot, '菜单').is_fail
    assert op.round_by_find_and_click_area.call_count == 12
    policy.reset()
    op.round_by_find_and_click_area.return_value = op.round_retry('no click')
    assert policy.navigate(op, op.last_screenshot, '菜单').is_fail
    op.round_by_click_area.assert_not_called()


def test_missing_recognizer_stops_before_input(screens):
    op = wire(Operation(context(screens)))
    screens.get_area = Mock(return_value=None)
    assert ReadonlyNavigation().navigate(op, op.last_screenshot, '菜单').is_fail
    op.round_by_find_and_click_area.assert_not_called()


@pytest.mark.parametrize('method', ['account_before', 'account_after', 'open_city_fund',
                                    'open_level_rewards', 'inspect_page', 'previous_page'])
def test_reward_stages_recheck_current_page(screens, method, monkeypatch):
    op = wire(RewardStatusInspectionOperation(context(screens), 'city-fund'), None)
    reader = Mock()
    module = __import__(RewardStatusInspectionOperation.__module__, fromlist=['native_ocr_input'])
    monkeypatch.setattr(module, 'native_ocr_input', reader)
    assert getattr(op, method)().is_fail
    reader.assert_not_called()
    op.round_by_find_and_click_area.assert_not_called()
    op.round_by_ocr_and_click.assert_not_called()
    assert not op.ctx.controller.method_calls


def test_actual_ocr_frame_checked_before_ocr_or_export(monkeypatch):
    image = np.zeros((1080, 1920, 3), dtype=np.uint8)
    ctx = SimpleNamespace(controller=SimpleNamespace(get_screenshot=Mock(return_value=image)), ocr=Mock())
    submit = Mock()
    export = Mock()
    monkeypatch.setattr(recognition_inputs.gpu_executor, 'submit', submit)
    monkeypatch.setattr(recognition_inputs, 'export_input', export)
    validator = Mock(side_effect=ValueError('页面改变'))
    with pytest.raises(ValueError, match='页面改变'):
        recognition_inputs.native_ocr_input(ctx, 'daily', 'daily-status', validate_input=validator)
    assert validator.call_args.args[0] is image
    submit.assert_not_called()
    export.assert_not_called()


def test_readonly_app_selects_strict_bootstrap_without_run_record(screens):
    app = RewardStatusInspectionApp(context(screens))
    assert isinstance(app.op_to_enter_game, OpenAndEnterGame)
    assert app.op_to_enter_game.readonly_navigation
    assert app.run_record is None
    assert not OpenAndEnterGame(context(screens)).readonly_navigation
    assert not BackToNormalWorld(context(screens)).readonly_navigation


@pytest.mark.parametrize('method', ['check_screen', 'check_enter_click_status'])
def test_bootstrap_guard_precedes_login_input(screens, method):
    op = wire(EnterGame(context(screens), readonly_navigation=True), blocked=('打开游戏', '标题-退出登录'))
    op.check_game_data_updated = Mock(return_value=None)
    assert getattr(op, method)().is_fail
    op.round_by_find_and_click_area.assert_not_called()
    op.round_by_click_area.assert_not_called()


def test_readonly_generic_handlers_never_ocr_or_click(screens):
    op = wire(EnterGame(context(screens), readonly_navigation=True))
    assert op.match_login_error(op.last_screenshot).is_fail
    assert op.check_screen_to_interact(op.last_screenshot).is_fail
    op.round_by_find_and_click_area.assert_not_called()
    assert not op.ctx.controller.method_calls


def test_saved_account_confirmation_remains_single_action(screens):
    op = wire(EnterGame(context(screens), readonly_navigation=True), None)
    op._save_login_decision = Mock()
    op.round_by_find_area.side_effect = lambda frame, group, name, **kwargs: (
        op.round_success(name) if name in {'账号确认-进入游戏', '账号下拉-点击展开'}
        else op.round_retry(name))
    assert op.check_login_related(op.last_screenshot).status == '已保存账号进入游戏'
    assert op.check_login_related(op.last_screenshot).status == '等待已保存账号登录'
    op.round_by_find_and_click_area.assert_called_once()
    assert op.round_by_find_and_click_area.call_args.args[2] == '账号确认-进入游戏'


def test_readonly_enter_click_is_bounded_to_two(screens):
    op = wire(EnterGame(context(screens), readonly_navigation=True), None)
    op.check_game_data_updated = Mock(return_value=None)
    op.check_enter_click_status_text = Mock(return_value=('点击进入游戏', None))
    for _ in range(2):
        assert op.check_enter_click_status().result == OperationRoundResultEnum.WAIT
    assert op.check_enter_click_status().is_fail
    assert op.round_by_click_area.call_count == 2
    assert op.timeout_seconds == 1440
    assert EnterGame(context(screens)).timeout_seconds == -1


def test_repeated_typed_update_confirmation_stops_at_budget(screens):
    op = wire(EnterGame(context(screens), readonly_navigation=True), None)
    op.round_by_find_area.return_value = op.round_success()
    op.round_by_find_area.side_effect = None
    op.ctx.ocr_service = SimpleNamespace(get_ocr_result_list=lambda image, rect, **kw: [
        SimpleNamespace(data='游戏数据已更新' if rect.y1 == 520 else '确定')])
    for _ in range(12):
        assert op.check_game_data_updated(op.last_screenshot, False).result == OperationRoundResultEnum.WAIT
    assert op.check_game_data_updated(op.last_screenshot, False).is_fail
    assert op.round_by_click_area.call_count == 12


def test_readonly_force_login_refuses_before_any_input(screens):
    op = wire(EnterGame(context(screens), readonly_navigation=True), None)
    op.force_login = True
    assert op.check_screen().is_fail
    assert op.check_enter_click_status().is_fail
    op.round_by_find_and_click_area.assert_not_called()
    op.round_by_click_area.assert_not_called()


def test_merged_assets_support_every_guard_and_navigation(screens):
    screens.reload()
    screens.enter_scope('reward_status_inspection')
    for group, name in BLOCKED_AREAS:
        assert screens.get_area(group, name).can_match, (group, name)
    for name in ('大世界-普通', '大世界-勘域', '菜单', '快捷手册-日常', '快捷手册-训练'):
        assert screens.is_screen_active(name)
        assert screens.get_screen(name) is not None


def test_native_daily_graph_closes_identity_without_claim(screens, monkeypatch):
    ctx = context(screens)
    state = ['大世界-普通']
    actions = []
    readings = []
    frame = object()
    rounds = [0]
    clock = [1000.0]
    monkeypatch.setattr(operation_module.time, 'time', lambda: clock[0])
    monkeypatch.setattr(operation_module.time, 'sleep', lambda x: clock.__setitem__(0, clock[0] + x))
    monkeypatch.setattr(operation_module, 'send_node_notify', lambda *args: None)
    monkeypatch.setattr(Operation, '_after_round_wait', lambda *args, **kwargs: None)
    for name in ('_emit_debug_round_trace', '_emit_debug_round_perf', '_emit_debug_timeline'):
        monkeypatch.setattr(Operation, name, lambda *args, **kwargs: None)

    def screenshot(op):
        rounds[0] += 1
        assert rounds[0] <= 30, '操作图未在预算内退出'
        op.last_screenshot = frame
        return frame

    def click(op, image, group, area, **kwargs):
        actions.append((group, area))
        allowed = {('大世界-普通', '快捷手册'): '快捷手册-训练',
                   ('快捷手册-训练', 'TAB-日常'): '快捷手册-日常',
                   ('快捷手册-日常', '按钮-关闭'): '大世界-普通'}
        assert (group, area) in allowed
        state[0] = allowed[group, area]
        return op.round_success()

    def read(context, page, node, *, validate_input):
        validate_input(frame)
        readings.append(node)
        return [{'text': '今日最大活跃度'}, {'text': '日常'}]

    monkeypatch.setattr(Operation, 'screenshot', screenshot)
    monkeypatch.setattr(Operation, 'check_and_update_current_screen', lambda *args: state[0])
    monkeypatch.setattr(Operation, 'round_by_find_area', lambda op, *args, **kwargs: op.round_retry())
    monkeypatch.setattr(Operation, 'round_by_find_and_click_area', click)
    module = __import__(RewardStatusInspectionOperation.__module__, fromlist=['native_ocr_input'])
    monkeypatch.setattr(module, 'native_ocr_input', read)
    result = RewardStatusInspectionOperation(ctx).execute()
    assert result.success, result.status
    assert readings == ['account-before', 'daily-status', 'account-after']
    assert len(actions) == 3
    assert state[0] == '大世界-普通'
    assert not ctx.controller.method_calls


@pytest.mark.parametrize('end', ['大世界-普通', None])
def test_real_back_operation_graph_rechecks_next_frame(screens, monkeypatch, end):
    op = wire(BackToNormalWorld(context(screens), readonly_navigation=True), '菜单')
    frames = iter(['菜单', end])
    clock = [1000.0]
    monkeypatch.setattr(operation_module.time, 'time', lambda: clock[0])
    monkeypatch.setattr(operation_module.time, 'sleep', lambda x: clock.__setitem__(0, clock[0] + x))
    monkeypatch.setattr(operation_module, 'send_node_notify', lambda *args: None)
    for name in ('_emit_debug_round_trace', '_emit_debug_round_perf', '_emit_debug_timeline'):
        monkeypatch.setattr(Operation, name, lambda *args, **kwargs: None)

    def screenshot():
        frame = next(frames)
        op.last_screenshot = object()
        op.check_and_update_current_screen.return_value = frame
        return op.last_screenshot

    op.screenshot = screenshot
    result = op.execute()
    assert result.success is (end == '大世界-普通'), result.status
    assert op.round_by_find_and_click_area.call_count == 1
    op.round_by_click_area.assert_not_called()
