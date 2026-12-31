import ctypes
import os
import stat
import time
from pathlib import Path

import pyautogui
import win32api
import win32gui
import win32process
import win32ts
from cv2.typing import MatLike
from pywintypes import error as Win32Error

from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.controller.pc_game_window import PcGameWindow
from one_dragon.utils import cv2_utils
from zzz_od.config.game_config import GameConfig
from zzz_od.const import game_const
from zzz_od.screen_area.screen_normal_world import ScreenNormalWorldEnum


class ZGameWindow(PcGameWindow):
    """只借用同一桌面中与本次配置一致的已开客户端。"""

    account = None
    _bound: tuple[int, int, int, Path, bool] | None = None
    _bound_file: tuple[int, int] | None = None

    @staticmethod
    def _process_info(pid: int) -> tuple[Path, int]:
        # OK-Manager 使用原始 FILETIME。转成 datetime 会丢最后一位。
        handle = win32api.OpenProcess(0x1000, False, pid)
        try:
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            ptr = ctypes.c_void_p(int(handle))
            image = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_ulong(len(image))
            stamps = [ctypes.c_ulonglong() for _ in range(4)]
            if not kernel.QueryFullProcessImageNameW(ptr, 0, image, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not kernel.GetProcessTimes(ptr, *(ctypes.byref(v) for v in stamps)):
                raise ctypes.WinError(ctypes.get_last_error())
            return Path(image.value), stamps[0].value
        finally:
            handle.Close()

    def _matches(self, hwnd: int) -> bool:
        try:
            if not self.account or not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindowText(hwnd) != self.win_title:
                return False
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if not pid or win32ts.ProcessIdToSessionId(pid) != win32ts.ProcessIdToSessionId(os.getpid()):
                return False
            path, stamp = self._process_info(pid)
            configured = Path(self.account.game_path)
            if not path.is_absolute() or path.name.lower() != 'zenlesszonezero.exe':
                return False
            image = path.stat()
            if not stat.S_ISREG(image.st_mode):
                return False
            # 账户可能保存启动器的目录别名。只允许解析到同一路径的同一文件，
            # 管家交接和窗口绑定仍使用进程报告的原始路径。
            if configured != path:
                if not configured.is_absolute() or configured.name.lower() != path.name.lower():
                    return False
                try:
                    if configured.resolve(strict=True) != path.resolve(strict=True) or not configured.samefile(path):
                        return False
                except RuntimeError:  # Python 3.11 解析循环链接
                    return False
            env = os.environ
            managed = 'OK_MANAGER_SCRIPT_ID' in env or any(k.startswith('OK_MANAGER_CLIENT_') for k in env)
            if managed and (
                env.get('OK_MANAGER_SCRIPT_ID') != 'zzz-od'
                or env.get('OK_MANAGER_CLIENT_PID') != str(pid)
                or env.get('OK_MANAGER_CLIENT_HWND') != str(hwnd)
                or env.get('OK_MANAGER_CLIENT_CREATED') != str(stamp)
                or Path(env.get('OK_MANAGER_CLIENT_IMAGE', '')) != path
                or self.win_title != '绝区零' or self.account.game_region != 'cn'
            ):
                return False
            if not stamp or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                return False
            identity = (hwnd, pid, stamp, path, managed)
            file_id = (image.st_dev, image.st_ino)
            if self._bound is None:
                self._bound = identity
                self._bound_file = file_id
            return self._bound == identity and self._bound_file == file_id
        except (OSError, Win32Error, TypeError, ValueError):
            return False

    def init_win(self) -> None:
        self._clear_cached_window()
        if not self.win_title or (self.managed and 'OK_MANAGER_SCRIPT_ID' not in os.environ):
            return
        try:
            if 'OK_MANAGER_SCRIPT_ID' in os.environ:
                # 受管助手会在基类上按本轮句柄绑定，保留其会话检查。
                super().init_win()
                if self._hWnd and self._matches(self._hWnd):
                    return
                self._clear_cached_window()
            expected = os.environ.get('OK_MANAGER_CLIENT_HWND')
            wins = [w for w in pyautogui.getWindowsWithTitle(self.win_title)
                    if w.title == self.win_title and expected in (None, str(w._hWnd))]
        except (OSError, Win32Error):
            return
        if len(wins) == 1 and self._matches(wins[0]._hWnd):
            self._win, self._hWnd = wins[0], wins[0]._hWnd

    def get_hwnd(self) -> int | None:
        hwnd = super().get_hwnd()
        if hwnd and self._win and self._win._hWnd == hwnd and self._matches(hwnd):
            return hwnd
        return None

    def get_win(self):
        return self._win if self.get_hwnd() is not None else None

    @property
    def is_win_valid(self) -> bool:
        return self.get_hwnd() is not None

    def active(self) -> bool:
        return self.is_win_valid and super().active()

    def begin_run(self) -> None:
        self._clear_cached_window()
        # 同一受管进程不能因下一轮缺少环境变量而退回独立模式。
        if not self.managed:
            self._bound = None
            self._bound_file = None

    @property
    def managed(self) -> bool:
        return self._bound is not None and self._bound[-1]

    @property
    def bound(self) -> bool:
        return self._bound is not None

    @property
    def binding(self) -> tuple | None:
        return self._bound


class ZPcController(PcControllerBase):
    game_window_class = ZGameWindow
    game_win: ZGameWindow

    def close_game(self) -> None:
        if self.game_win.bound and self.is_game_window_ready:
            super().close_game()

    def btn_tap(self, key: str) -> None:
        if self.is_game_window_ready:
            super().btn_tap(key)

    def btn_press(self, key: str, press_time: float | None = None) -> None:
        if self.is_game_window_ready:
            super().btn_press(key, press_time)

    def __init__(
            self,
            game_config: GameConfig,
            screenshot_method: str,
            standard_width: int = 1920,
            standard_height: int = 1080
    ):
        PcControllerBase.__init__(self,
                                  screenshot_method=screenshot_method,
                                  standard_width=standard_width,
                                  standard_height=standard_height)

        self.game_config: GameConfig = game_config
        self.action_keys = self.game_config.get_action_keys('keyboard')
        self.gamepad_action_keys = self.game_config.get_gamepad_action_keys()

        self.is_moving: bool = False  # 是否正在移动

    def sync_game_config(self, game_config: GameConfig) -> None:
        """切换实例后同步控制器持有的账号级配置"""
        self.game_config = game_config

        if self.game_config.background_mode:
            self.enable_background_mode(self.game_config.background_gamepad_type)
        else:
            self.enable_foreground_mode()

    def init_before_context_run(self) -> bool:
        """运行前根据配置启用后台/前台模式"""
        if self.game_config.background_mode:
            self.enable_background_mode(self.game_config.background_gamepad_type)
        else:
            self.enable_foreground_mode()
        self.game_win.begin_run()
        return PcControllerBase.init_before_context_run(self)

    def get_mouse_flash_duration(self) -> float:
        """从当前实例配置获取闪切键鼠模式时的单步等待时长"""
        return self.game_config.mouse_flash_duration

    def fill_uid_black(self, screen: MatLike) -> MatLike:
        """
        遮挡UID 由子类实现
        """
        rect = ScreenNormalWorldEnum.UID.value.rect

        return cv2_utils.mark_area_as_color(
            screen,
            pos=[rect.x1, rect.y1, rect.width, rect.height],
            color=game_const.YOLO_DEFAULT_COLOR,
            new_image=True
        )

    def enable_keyboard(self):
        PcControllerBase.enable_keyboard(self)
        self.action_keys = self.game_config.get_action_keys('keyboard')

    def enable_background_mode(self, gamepad_type: str = 'xbox') -> None:
        """启用后台模式并应用当前实例的按键时长配置"""
        PcControllerBase.enable_background_mode(self, gamepad_type)
        if not self.background_mode:
            return
        if gamepad_type == 'ds4':
            self.btn_controller.set_key_press_time(self.game_config.ds4_key_press_time)
        else:
            self.btn_controller.set_key_press_time(self.game_config.xbox_key_press_time)

    def enable_xbox(self):
        PcControllerBase.enable_xbox(self)
        self.action_keys = self.game_config.get_action_keys('xbox')
        self.gamepad_action_keys = self.game_config.get_gamepad_action_keys('xbox')

    def enable_ds4(self):
        PcControllerBase.enable_ds4(self)
        self.action_keys = self.game_config.get_action_keys('ds4')
        self.gamepad_action_keys = self.game_config.get_gamepad_action_keys('ds4')

    def _action_btn(self, key: str, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """通用按键动作：按下/释放/点按"""
        if press:
            self.btn_press(key, press_time)
        elif release:
            self.btn_release(key)
        else:
            self.btn_tap(key)

    def dodge(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """闪避"""
        self._action_btn(self.action_keys['dodge'], press, press_time, release)

    def switch_next(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """切换角色-下一个"""
        self._action_btn(self.action_keys['switch_next'], press, press_time, release)

    def switch_prev(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """切换角色-上一个"""
        self._action_btn(self.action_keys['switch_prev'], press, press_time, release)

    def switch_backup(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """切换后援"""
        self._action_btn(self.action_keys['switch_backup'], press, press_time, release)

    def normal_attack(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """普通攻击"""
        self._action_btn(self.action_keys['normal_attack'], press, press_time, release)

    def special_attack(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """特殊攻击"""
        self._action_btn(self.action_keys['special_attack'], press, press_time, release)

    def ultimate(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """终结技"""
        self._action_btn(self.action_keys['ultimate'], press, press_time, release)

    def chain_left(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """连携技-左"""
        self._action_btn(self.action_keys['chain_left'], press, press_time, release)

    def chain_right(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """连携技-右"""
        self._action_btn(self.action_keys['chain_right'], press, press_time, release)

    def move_w(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """向前移动"""
        self._action_btn(self.action_keys['move_w'], press, press_time, release)

    def move_s(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """向后移动"""
        self._action_btn(self.action_keys['move_s'], press, press_time, release)

    def move_a(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """向左移动"""
        self._action_btn(self.action_keys['move_a'], press, press_time, release)

    def move_d(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """向右移动"""
        self._action_btn(self.action_keys['move_d'], press, press_time, release)

    def interact(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """交互"""
        self._action_btn(self.action_keys['interact'], press, press_time, release)

    def lock(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """锁定敌人"""
        self._action_btn(self.action_keys['lock'], press, press_time, release)

    def chain_cancel(self, press: bool = False, press_time: float | None = None, release: bool = False) -> None:
        """取消连携"""
        self._action_btn(self.action_keys['chain_cancel'], press, press_time, release)

    def start_moving_forward(self) -> None:
        """
        开始向前移动
        """
        if self.is_moving:
            return
        self.is_moving = True
        self.move_w(press=True)

    def stop_moving_forward(self) -> None:
        """
        停止向前移动
        """
        self.is_moving = False
        self.move_w(release=True)

    def turn_by_distance(self, d: float):
        """
        横向转向 按距离转

        Args:
            d: 正数往右转 负数往左转
        """
        self.move_mouse_relative(d, 0)

    def turn_by_angle_diff(self, angle_diff: float) -> None:
        """
        按照给定角度偏移进行转向

        Args:
            angle_diff: 角度偏移 逆时针为正

        Returns:
            None
        """
        self.turn_by_distance(self.game_config.turn_dx * angle_diff)

    def turn_vertical_by_distance(self, d: float):
        """
        纵向转向 按距离转

        Args:
            d: 正数往下转 负数往上转
        """
        self.move_mouse_relative(0, d)

    def move_mouse_relative(self, dx: float, dy: float):
        """
        相对移动鼠标

        Args:
            dx: 横向移动距离，正数向右
            dy: 纵向移动距离，正数向下
        """
        if dx == 0 and dy == 0:
            return
        if self.background_mode:
            self._gamepad_turn(dx, dy)
        else:
            self._ensure_mouse_mode()
            ctypes.windll.user32.mouse_event(0x0001, int(dx), int(dy))

    def _gamepad_turn(self, dx: float, dy: float) -> None:
        """
        手柄右摇杆模拟鼠标转向

        将鼠标像素距离换算为右摇杆满偏转持续时间。
        Y 轴取反：鼠标向下(+dy)对应摇杆向下(-y)。

        Args:
            dx: 水平像素距离，正数向右
            dy: 垂直像素距离，正数向下
        """
        if dx == 0 and dy == 0:
            return
        gamepad_turn_speed = self.game_config.gamepad_turn_speed
        if gamepad_turn_speed <= 0:
            return

        self._ensure_gamepad_mode()

        max_d = max(abs(dx), abs(dy))
        stick_x = dx / max_d
        stick_y = -dy / max_d  # 鼠标下(+) → 摇杆下(-y)

        duration = max_d / gamepad_turn_speed

        pad = self.btn_controller.pad
        try:
            pad.right_joystick_float(stick_x, stick_y)
            pad.update()
            time.sleep(duration)
        finally:
            pad.right_joystick_float(0, 0)
            pad.update()
