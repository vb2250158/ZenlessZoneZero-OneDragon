import ctypes
import hashlib
import time
from collections.abc import Callable
from threading import get_ident

import win32api
import win32con
import win32gui
import yaml
from pynput._util.win32 import INPUT, KEYBDINPUT, INPUT_union, SendInput

from one_dragon.base.config.basic_game_config import TypeInputWay
from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_round_result import (
    OperationRoundResult,
    OperationRoundResultEnum,
)
from one_dragon.utils import cv2_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from zzz_od.application.redemption_code import redemption_code_const
from zzz_od.application.redemption_code.redemption_code_run_record import (
    RedemptionCodeRunRecord,
)
from zzz_od.application.zzz_application import ZApplication
from zzz_od.context.zzz_context import ZContext
from zzz_od.operation.back_to_normal_world import BackToNormalWorld


class RedemptionCodeApp(ZApplication):

    """兑换码:逐个输入并领取兑换码奖励。无消耗。"""

    def __init__(self, ctx: ZContext):
        """
        兑换码兑换
        """
        ZApplication.__init__(
            self,
            ctx=ctx,
            app_id=redemption_code_const.APP_ID,
            op_name=redemption_code_const.APP_NAME,
        )
        self.run_record: RedemptionCodeRunRecord | None = self.ctx.run_context.get_run_record(
            app_id=redemption_code_const.APP_ID,
            instance_idx=self.ctx.current_instance_idx,
        )

        self.unused_code_list: list[str] = []
        self.code_idx: int = 0  # 当前输入兑换码的下标
        self._submitted: Callable[[], bool] | None = None
        self._receipt: str | None = None
        self._receipt_frame = None

    def handle_init(self) -> None:
        self._submitted = None
        self._receipt = None
        self._receipt_frame = None

    @staticmethod
    def _key(code: str) -> str:
        return hashlib.sha256(code.encode()).hexdigest()

    def _refresh_record(self) -> bool:
        """只同步当前账号的两项业务记录。文件异常时禁止覆盖已有回执。"""
        record = self.run_record
        try:
            with open(record.file_path, encoding='utf-8') as f:
                saved = yaml.safe_load(f)
        except FileNotFoundError:
            return not record.used_code_list and not record.get('redemption_outcomes')
        except (OSError, TypeError, ValueError, yaml.YAMLError):
            return False
        if not isinstance(saved, dict):
            return False
        states = saved.get('redemption_outcomes', {})
        used = saved.get('used_code_list', [])
        if not isinstance(states, dict) or not isinstance(used, list):
            return False
        record.update('redemption_outcomes', states, save=False)
        record.update('used_code_list', used, save=False)
        return True

    def _update_record_after_stop(self, result) -> None:
        # 应用退出也会保存运行记录，不能覆盖已更新的其他兑换状态。
        if self._refresh_record():
            super()._update_record_after_stop(result)

    def _pending_current(self) -> bool:
        record = self.run_record
        states = record.get('redemption_outcomes', {})
        return any(
            code not in record.used_code_list and states.get(self._key(code)) == 'pending'
            for code in record.get_unused_code_list(record.get_current_dt())
        )

    def _set_outcome(self, code: str, state: str | None) -> bool:
        """提交前先持久化待核。只有明确取消且尚未按下时才撤销。"""
        if not self._refresh_record():
            return False
        record = self.run_record
        key = self._key(code)
        updated = dict(record.get('redemption_outcomes', {}))
        if code in record.used_code_list:
            return False
        if state == 'pending':
            if key in updated or code not in record.get_unused_code_list(record.get_current_dt()):
                return False
        elif updated.get(key) != 'pending':
            return False
        used = list(record.used_code_list)
        if state in ('redeemed', 'already_used'):
            used.append(code)
            record.update('used_code_list', used, save=False)
        if state is None:
            del updated[key]
        else:
            updated[key] = state
        record.update('redemption_outcomes', updated)
        return (self._refresh_record() and record.get('redemption_outcomes') == updated
                and record.used_code_list == used)

    @operation_node(name='检测新兑换码', is_start_node=True)
    def check_new_code(self) -> OperationRoundResult:
        record = self.run_record
        if not self._refresh_record():
            return self.round_fail('未确认兑换记录')
        states = record.get('redemption_outcomes', {})
        unused = record.get_unused_code_list(record.get_current_dt())
        if not isinstance(states, dict) or any(not isinstance(code, str) for code in unused):
            return self.round_fail('兑换码或记录格式错误')
        self.unused_code_list = list(dict.fromkeys(
            code for code in unused if code not in record.used_code_list and self._key(code) not in states
        ))
        if self.unused_code_list:
            return self.round_success('有新的兑换码')
        if self._pending_current():
            return self.round_fail('兑换结果待核，未重复提交')
        return self.round_success('无新的兑换码')

    @node_from(from_name='检测新兑换码', status='有新的兑换码')
    @operation_node(name='打开菜单')
    def open_menu(self) -> OperationRoundResult:
        return self.round_by_goto_screen(screen_name='菜单')

    @node_from(from_name='打开菜单')
    @operation_node(name='点击更多')
    def click_more(self) -> OperationRoundResult:
        area = self.ctx.screen_loader.get_area('菜单', '底部列表')
        return self.round_by_ocr_and_click(self.last_screenshot, '更多', area=area,
                                           success_wait=1, retry_wait=1)

    @node_from(from_name='点击更多')
    @operation_node(name='点击兑换码')
    def click_code(self) -> OperationRoundResult:
        area = self.ctx.screen_loader.get_area('菜单', '更多功能区域')
        self.code_idx = 0
        return self.round_by_ocr_and_click(self.last_screenshot, '兑换码', area=area,
                                           success_wait=1, retry_wait=1)

    def _read_field(self, screen) -> str:
        """按配置读取一行原文。单行模式不推送调试图层，也不保留 OCR 原文日志。"""
        area = self.ctx.screen_loader.get_area('菜单', '兑换码输入框')
        image, _ = cv2_utils.crop_image(screen, area.rect)
        thread = get_ident()

        def other_messages(message):
            return message.thread != thread or not str(message.msg).startswith('OCR结果')

        log.addFilter(other_messages)
        try:
            return self.ctx.ocr.run_ocr_single_line(image, threshold=0.90)
        finally:
            log.removeFilter(other_messages)

    def _type_code(self, code: str, active: Callable[[], bool]) -> bool:
        """只在兑换处用 pynput 的 Unicode 键盘事件替代共享剪贴板，不改变全局设置。"""
        mode = self.ctx.game_config.type_input_way
        for char in code:
            if not active():
                return False
            if mode == TypeInputWay.INPUT.value.value:
                self.ctx.controller.keyboard_controller.keyboard.type(char)
            elif mode == TypeInputWay.CLIPBOARD.value.value:
                events = (INPUT * 2)(*(
                    INPUT(INPUT.KEYBOARD, INPUT_union(ki=KEYBDINPUT(
                        wScan=ord(char), dwFlags=KEYBDINPUT.UNICODE | flags,
                    ))) for flags in (0, KEYBDINPUT.KEYUP)
                ))
                if SendInput(2, events, ctypes.sizeof(INPUT)) != 2:
                    return False
            else:
                return False
        return active()

    @node_from(from_name='点击兑换码')
    @node_from(from_name='兑换后确认')
    @operation_node(name='输入兑换码', screenshot_before_round=False)
    def input_code(self) -> OperationRoundResult:
        if self.code_idx >= len(self.unused_code_list):
            return self.round_success('全部兑换完毕')
        if self._submitted is not None:
            return self.round_fail('兑换结果待核，未重复提交')

        idx = self.code_idx
        code = self.unused_code_list[idx]
        record = self.run_record
        if (not self._refresh_record() or not isinstance(code, str) or not code.isascii() or not code.isalnum()
                or code in record.used_code_list or code not in record.get_unused_code_list(record.get_current_dt())
                or self._key(code) in record.get('redemption_outcomes', {})):
            return self.round_fail('兑换码无效或已处理')
        controller = self.ctx.controller
        win = controller.game_win
        hwnd = win.get_hwnd()
        run = self.ctx.run_context
        account = win.account

        def active() -> bool:
            return bool(
                hwnd and self.ctx.controller is controller and controller.game_win is win
                and self.ctx.run_context is run and not controller.background_mode
                and win.account is account and self.ctx.current_instance_idx == record.instance_idx
                and self.run_record is record and self.code_idx == idx
                and self.unused_code_list[idx] == code and win.get_hwnd() == hwnd
                and win32gui.GetForegroundWindow() == hwnd
                and not any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (
                    win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                    win32con.VK_LWIN, win32con.VK_RWIN,
                ))
                and not run.is_context_stop and not run.is_context_pause
            )

        def matching_input(frame) -> bool:
            return (frame is not None and active()
                    and self.round_by_find_area(frame, '菜单', '兑换码兑换').is_success
                    and self._read_field(frame) == code and active())

        try:
            if not active():
                return self.round_fail('兑换窗口未就绪')
            screen = controller.get_screenshot(independent=True)
            if (screen is None or not active()
                    or not self.round_by_find_area(screen, '菜单', '兑换码兑换').is_success
                    or self._read_field(screen) != gt('请输入兑换码', 'game')):
                return self.round_fail('未确认空白兑换框')
            if not self.round_by_click_area('菜单', '兑换码输入框', before_input=active).is_success:
                return self.round_fail('未选中兑换框')
            time.sleep(1)
            if not active():
                return self.round_fail('兑换窗口已变化')
            focused = controller.get_screenshot(independent=True)
            if (focused is None or not active()
                    or not self.round_by_find_area(focused, '菜单', '兑换码兑换').is_success):
                return self.round_fail('兑换面板已变化')
            if not self._type_code(code, active):
                return self.round_fail('兑换码输入中断')
            time.sleep(6 if self.previous_node.name == '兑换后确认' else 1)

            if not active():
                return self.round_fail('兑换窗口已变化')
            screen = controller.get_screenshot(independent=True)
            if not matching_input(screen):
                return self.round_fail('输入结果不符，未提交')
            armed = cancelled = False

            def before_submit() -> bool:
                nonlocal armed, cancelled
                if cancelled or not active():
                    cancelled = True
                    return False
                fresh = controller.get_screenshot(independent=True)
                if fresh is screen or not matching_input(fresh):
                    cancelled = True
                    return False
                if not armed:
                    armed = self._set_outcome(code, 'pending')
                cancelled = not armed or not active()
                return not cancelled

            result = self.round_by_find_and_click_area(
                screen, '菜单', '兑换码兑换', success_wait=0.3, before_input=before_submit,
            )
            if not result.is_success:
                # 点击点归属丢失会在调用 before_submit 前短路。严格前台入口仅在
                # 按下前返回点击失败，按下或释放异常走 FAIL，不能撤回待核。
                declined = cancelled or (
                    result.result == OperationRoundResultEnum.RETRY
                    and result.status == '点击失败 兑换码兑换'
                )
                if armed and declined and not self._set_outcome(code, None):
                    return self.round_fail('未确认撤销，兑换结果待核')
                return self.round_fail('兑换按下前已取消' if declined else '兑换结果待核，未重复提交')
            if not armed:
                return self.round_fail('未确认兑换记录，结果待核')
            self._submitted = active
            self._receipt = None
            self._receipt_frame = None
            return result
        except Exception:
            return self.round_fail('兑换输入异常，未重复提交')

    @node_from(from_name='输入兑换码', status='兑换码兑换')
    @node_notify(when=NotifyTiming.CURRENT_SUCCESS, send_image=False)
    @operation_node(name='兑换后确认', node_max_retry_times=10, screenshot_before_round=False)
    def confirm_code(self) -> OperationRoundResult:
        """只观察，无确认按钮点击。原页未消失、回执不明确或账号变化时保留待核。"""
        active = self._submitted
        try:
            if not active or not active():
                return self.round_fail('兑换上下文变化，结果待核')
            record = self.run_record
            code = self.unused_code_list[self.code_idx]
            if (not self._refresh_record()
                    or record.get('redemption_outcomes', {}).get(self._key(code)) != 'pending'):
                return self.round_fail('未找到对应兑换记录')
            frame = self.ctx.controller.get_screenshot(independent=True)
            status = None
            if frame is not None and active():
                old = self.round_by_find_area(frame, '菜单', '兑换码兑换')
                if not old.is_success and not old.is_fail:
                    status = {
                        gt('兑换成功', 'game'): 'redeemed',
                        gt('兑换码已使用', 'game'): 'already_used',
                        gt('兑换码已过期', 'game'): 'expired',
                    }.get(self._read_field(frame))
            if not active():
                return self.round_fail('兑换上下文变化，结果待核')
            if not status or status != self._receipt or frame is self._receipt_frame:
                self._receipt = status
                self._receipt_frame = frame if status else None
                return self.round_retry('兑换结果待核', wait=0.4)
            if not self._set_outcome(code, status):
                return self.round_fail('兑换结果未确认保存')
            self._submitted = self._receipt_frame = None
            self.code_idx += 1
            return self.round_success({
                'redeemed': '兑换成功', 'already_used': '已兑换', 'expired': '兑换码已过期',
            }[status], wait=1)
        except Exception:
            return self.round_fail('兑换结果待核，未重复提交')

    @node_from(from_name='输入兑换码', status='全部兑换完毕')
    @operation_node(name='返回大世界')
    def back(self) -> OperationRoundResult:
        op = BackToNormalWorld(self.ctx)
        result = self.round_by_op_result(op.execute())
        if result.is_success and (not self._refresh_record() or self._pending_current()):
            return self.round_fail('仍有兑换结果待核')
        return result


def __debug():
    ctx = ZContext()
    ctx.init()
    ctx.run_context.run_application(
        app_id=redemption_code_const.APP_ID,
        instance_idx=ctx.current_instance_idx,
        group_id=application_const.DEFAULT_GROUP_ID,
    )


if __name__ == '__main__':
    __debug()
