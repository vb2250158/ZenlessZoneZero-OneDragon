"""真实 SDK 分支回放，所有操作系统输入替换为惰性桩。"""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from one_dragon.base.controller import pc_controller_base as pc
from one_dragon.base.geometry.point import Point
from one_dragon.base.matcher.match_result import MatchResult, MatchResultList
from one_dragon.base.operation.operation import Operation
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_loader import ScreenContext
from zzz_od.operation.enter_game.enter_game import EnterGame
from zzz_od.operation.readonly_navigation import ReadonlyNavigation


@pytest.fixture
def ctx():
    screens = ScreenContext()
    screens.reload()
    screens.enter_scope('reward_status_inspection')
    return SimpleNamespace(
        screen_loader=screens, controller=Mock(screenshot_method='test'),
        game_account_config=SimpleNamespace(game_region='cn', has_login_info=False),
        game_config=SimpleNamespace(type_input_way='keyboard'),
        one_dragon_config=SimpleNamespace(current_instance_should_force_login=False,
                                         current_instance_force_login=False),
        is_game_window_ready=True, current_instance_idx=1,
        run_context=SimpleNamespace(is_context_stop=False, is_context_pause=False,
                                    event_bus=Mock()),
    )


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr('one_dragon.base.operation.operation.time.sleep', lambda _: None)


def update_operation(ctx, message='游戏数据已更新', confirm='确定'):
    ctx.controller.click.return_value = True
    ctx.ocr_service = SimpleNamespace(get_ocr_result_list=lambda image, rect, **kw: [
        SimpleNamespace(data=message if rect.y1 == 520 else confirm, center=Point(900, 640))])
    op = EnterGame(ctx, readonly_navigation=True)
    op.last_screenshot = object()
    op._after_round_wait = Mock()
    return op


@pytest.mark.parametrize('message', ['游戏数据更新失败', '游戏数据已损坏', '游戏数据未更新',
    '游戏数据已更新失败', '游戏数据已更新请修复', '版本校验异常', '游戏数据已更新确定'])
@pytest.mark.parametrize('entry', ['check_screen', 'check_enter_click_status'])
def test_unknown_update_is_terminal_without_input(ctx, message, entry):
    op = update_operation(ctx, message)
    assert getattr(op, entry)().is_fail
    ctx.controller.click.assert_not_called()


@pytest.mark.parametrize('confirm', ['', '取消', '确定删除', '重新登录', '确定取消'])
def test_update_requires_exact_control(ctx, confirm):
    op = update_operation(ctx, confirm=confirm)
    assert op.check_game_data_updated(op.last_screenshot, False).is_fail
    ctx.controller.click.assert_not_called()


def test_exact_update_whitespace_and_real_click(ctx):
    op = update_operation(ctx, '游戏数据\n已更新', ' 确 定 ')
    assert op.check_game_data_updated(op.last_screenshot, False).status == EnterGame.STATUS_GAME_DATA_UPDATED
    assert ctx.controller.click.call_count == 1
    assert callable(ctx.controller.click.call_args.kwargs['before_input'])


@pytest.mark.parametrize('state', ['is_context_stop', 'is_context_pause'])
@pytest.mark.parametrize('stage', ['message', 'button'])
def test_update_stop_during_ocr(ctx, state, stage):
    op = update_operation(ctx)
    original = ctx.ocr_service.get_ocr_result_list
    def words(image, rect, **kwargs):
        if (rect.y1 == 520) == (stage == 'message'):
            setattr(ctx.run_context, state, True)
        return original(image, rect, **kwargs)
    ctx.ocr_service.get_ocr_result_list = words
    assert op.check_game_data_updated(op.last_screenshot, False).is_fail
    ctx.controller.click.assert_not_called()


@pytest.mark.parametrize('entry', ['update', 'saved', 'enter'])
@pytest.mark.parametrize('response', [False, None])
def test_strict_boot_click_failure_is_terminal(ctx, entry, response):
    op = update_operation(ctx)
    ctx.controller.click.return_value = response
    if entry == 'update':
        result = op.check_game_data_updated(op.last_screenshot, False)
    elif entry == 'saved':
        op._save_login_decision = Mock()
        op.round_by_find_area = Mock(side_effect=lambda screen, name, area, **kw:
            op.round_success() if area in {'账号确认-进入游戏', '账号下拉-点击展开'} else op.round_retry())
        ctx.ocr_service.get_ocr_result_list = lambda **kw: [SimpleNamespace(data='进入游戏', center=Point(900, 640))]
        result = op.check_login_related(op.last_screenshot)
    else:
        op.check_game_data_updated = Mock(return_value=None)
        op._readonly_policy.guard = Mock(return_value=None)
        op._readonly_policy.classify = Mock(return_value=None)
        op.check_enter_click_status_text = Mock(return_value=('点击进入游戏', None))
        result = op.check_enter_click_status()
    assert result.is_fail, result.status
    assert '输入结果不明' in result.status
    assert ctx.controller.click.call_count == 1
    assert not op.already_login
    assert not op.after_first_enter_click
    assert not op.after_second_enter_click


@pytest.mark.parametrize('kind', ['coordinate', 'ocr', 'template'])
@pytest.mark.parametrize('response', [True, False, None])
def test_real_area_branches_propagate_final_result(ctx, kind, response):
    area = SimpleNamespace(is_text_area=kind == 'ocr', is_template_area=kind == 'template',
        can_match=True, rect=SimpleNamespace(left_top=Point(0, 0)), center=Point(900, 180),
        color_range=None, text='日常', lcs_percent=0.5, template_sub_dir='x', template_id='x',
        template_match_threshold=0.7, pc_alt=False, gamepad_key=None, goto_list=[])
    ctx.screen_loader = SimpleNamespace(get_area=lambda *args: area)
    ctx.ocr_service = SimpleNamespace(get_ocr_result_list=lambda **kw: [SimpleNamespace(data='日常', center=area.center)])
    matches = MatchResultList(only_best=True)
    matches.append(MatchResult(1, 850, 170, 100, 20))
    ctx.tm = SimpleNamespace(crop_and_match_template=lambda *args, **kw: matches)
    ctx.controller.click.return_value = response
    op = Operation(ctx)
    op._after_round_wait = Mock()
    result = ReadonlyNavigation()._click_navigation(op, object(), 'registered', 'area')
    assert result.is_fail == (response is not True)
    assert ctx.controller.click.call_count == 1


@pytest.mark.parametrize('kind', ['ocr', 'template'])
@pytest.mark.parametrize('state', ['is_context_stop', 'is_context_pause'])
def test_stop_after_real_target_recognition(ctx, kind, state):
    area = SimpleNamespace(is_text_area=kind == 'ocr', is_template_area=kind == 'template',
        can_match=True, rect=SimpleNamespace(left_top=Point(0, 0)), center=Point(900, 180),
        color_range=None, text='日常', lcs_percent=0.5, template_sub_dir='x', template_id='x',
        template_match_threshold=0.7, pc_alt=False, gamepad_key=None, goto_list=[])
    ctx.screen_loader = SimpleNamespace(get_area=lambda *args: area)
    def match(*args, **kwargs):
        setattr(ctx.run_context, state, True)
        if kind == 'ocr':
            return [SimpleNamespace(data='日常', center=area.center)]
        matches = MatchResultList(only_best=True)
        matches.append(MatchResult(1, 850, 170, 100, 20))
        return matches
    ctx.ocr_service = SimpleNamespace(get_ocr_result_list=match)
    ctx.tm = SimpleNamespace(crop_and_match_template=match)
    op = Operation(ctx)
    op._after_round_wait = Mock()
    assert ReadonlyNavigation()._click_navigation(op, object(), 'registered', 'area').is_fail
    ctx.controller.click.assert_not_called()


@pytest.mark.parametrize('stop_at', ['before', 'ownership', 'move', 'alt', 'none'])
@pytest.mark.parametrize('state', ['is_context_stop', 'is_context_pause'])
def test_real_pc_controller_checks_at_each_press(ctx, monkeypatch, stop_at, state):
    controller = pc.PcControllerBase.__new__(pc.PcControllerBase)
    controller.background_mode = False
    controller.game_win = SimpleNamespace(game2win_pos=lambda pos: pos, get_hwnd=lambda: 1, active=Mock())
    keyboard = Mock()
    controller.keyboard_controller = SimpleNamespace(keyboard=keyboard)
    @contextmanager
    def owned(*args):
        if stop_at == 'ownership':
            setattr(ctx.run_context, state, True)
        yield lambda: True
    monkeypatch.setattr(pc, 'owned_foreground_click', owned)
    moved, down, up = Mock(), Mock(), Mock()
    def move(*args):
        moved(*args)
        if stop_at == 'move':
            setattr(ctx.run_context, state, True)
    def alt(*args):
        if stop_at == 'alt':
            setattr(ctx.run_context, state, True)
    keyboard.press.side_effect = alt
    monkeypatch.setattr(pc.pyautogui, 'moveTo', move)
    monkeypatch.setattr(pc.pyautogui, 'mouseDown', down)
    monkeypatch.setattr(pc.pyautogui, 'mouseUp', up)
    if stop_at == 'before':
        setattr(ctx.run_context, state, True)
    op = Operation(ctx)
    result = controller.click(Point(900, 180), pc_alt=True,
        before_input=lambda: ReadonlyNavigation.input_allowed(op))
    assert result == (stop_at == 'none')
    assert down.call_count == (1 if stop_at == 'none' else 0)
    assert up.call_count == down.call_count
    assert keyboard.release.call_count == keyboard.press.call_count
    if stop_at in {'before', 'ownership'}:
        keyboard.press.assert_not_called()
        moved.assert_not_called()


def test_guarded_background_rejected_without_mode_switch(ctx):
    controller = pc.PcControllerBase.__new__(pc.PcControllerBase)
    controller.background_mode = True
    controller._gamepad_click = Mock()
    controller._background_click = Mock()
    assert not controller.click(Point(900, 180), gamepad_key='compendium', before_input=lambda: True)
    controller._gamepad_click.assert_not_called()
    controller._background_click.assert_not_called()


def test_ordinary_click_uses_original_controller_signature(ctx):
    ctx.controller.click.return_value = True
    assert screen_utils.find_and_click_area(ctx, object(), '快捷手册-日常', '按钮-关闭') == screen_utils.OcrClickResultEnum.OCR_CLICK_SUCCESS
    assert 'before_input' not in ctx.controller.click.call_args.kwargs


@pytest.mark.parametrize('state', ['is_context_stop', 'is_context_pause'])
def test_saved_account_stop_in_final_ocr(ctx, state):
    op = update_operation(ctx)
    op._save_login_decision = Mock()
    op.round_by_find_area = Mock(side_effect=lambda screen, name, area, **kw:
        op.round_success() if area in {'账号确认-进入游戏', '账号下拉-点击展开'} else op.round_retry())
    def words(**kwargs):
        setattr(ctx.run_context, state, True)
        return [SimpleNamespace(data='进入游戏', center=Point(900, 640))]
    ctx.ocr_service.get_ocr_result_list = words
    assert op.check_login_related(op.last_screenshot).is_fail
    ctx.controller.click.assert_not_called()
    assert not op.already_login


@pytest.mark.parametrize('state', ['is_context_stop', 'is_context_pause'])
def test_coordinate_stop_during_pre_delay(ctx, monkeypatch, state):
    op = Operation(ctx)
    op._after_round_wait = Mock()
    monkeypatch.setattr('one_dragon.base.operation.operation.time.sleep',
        lambda _: setattr(ctx.run_context, state, True))
    result = ReadonlyNavigation()._click_navigation(op, object(), '快捷手册-日常', '按钮-关闭')
    assert result.is_fail
    ctx.controller.click.assert_not_called()


@pytest.mark.parametrize('kind', ['coordinate', 'area'])
def test_controller_exception_is_terminal_and_unknown(ctx, kind):
    op = Operation(ctx)
    op._after_round_wait = Mock()
    ctx.controller.click.side_effect = OSError('input backend failed after possible input')
    if kind == 'coordinate':
        result = op.round_by_click_area('打开游戏', '点击进入游戏', before_input=lambda: True)
    else:
        result = op.round_by_find_and_click_area(object(), '快捷手册-日常', '按钮-关闭', before_input=lambda: True)
    assert result.is_fail
    assert '输入结果不明' in result.status
    assert ctx.controller.click.call_count == 1


def test_ordinary_exception_keeps_original_contract(ctx):
    op = Operation(ctx)
    ctx.controller.click.side_effect = OSError('ordinary input backend error')
    with pytest.raises(OSError):
        op.round_by_find_and_click_area(object(), '快捷手册-日常', '按钮-关闭')
