"""Monitor only the last WeChat handle verified by the desktop worker.

No mouse, keyboard, foreground, visibility or window enumeration APIs here.
The desktop process forgets the handle on exit. Only the opt-in is persisted.
"""
import ctypes as ct
from ctypes import wintypes as win
import json
import secrets
import threading
import time
from contextlib import closing

import wechat_agent as agent


user = ct.WinDLL("user32")
user.GetWindowThreadProcessId.argtypes = (win.HWND, ct.POINTER(win.DWORD))
user.GetWindowThreadProcessId.restype = win.DWORD
user.GetForegroundWindow.restype = win.HWND
user.GetWindowLongW.argtypes = (win.HWND, ct.c_int)
user.GetWindow.argtypes = (win.HWND, win.UINT)
user.GetWindow.restype = win.HWND
for func in (user.IsWindowVisible, user.IsIconic, user.IsWindowEnabled):
    func.argtypes = (win.HWND,)
    func.restype = win.BOOL


def owner(handle):
    pid = win.DWORD()
    user.GetWindowThreadProcessId(handle, ct.byref(pid))
    return pid.value


def observe(handle, pid):
    if not handle or not pid or owner(handle) != pid:
        return "unknown"
    if not user.IsWindowVisible(handle):
        return "tray"
    if user.IsIconic(handle):
        return "minimized"
    if owner(user.GetForegroundWindow()) in (0, pid):
        return "using"
    if not user.IsWindowEnabled(handle) or user.GetWindowLongW(handle, -20) & 8 or user.GetWindow(handle,4):
        return "blocked"
    return "available"


class MainTray:
    """Desktop-only ownership of one minimized taskbar button, never a chat."""
    def __init__(self):
        self._receipt = None
        self._lock = threading.RLock()

    def _change(self, operation, **ref):
        code, text = agent._run_script(agent.VISION_SCRIPT, dict(
            mode="mainTray", operation=operation, background=True, **ref))
        if code:
            raise ValueError(text if code in (2,3) else "任务栏操作未完成，请检查微信窗口。")
        return text

    def restore(self):
        with self._lock:
            if self._receipt:
                self._change("restore", **self._receipt)
                self._receipt = None
            return False

    def status(self):
        with self._lock:
            if not self._receipt:
                return False
            r=self._receipt
            if observe(r["hwnd"],r["pid"])!="minimized":
                return self.restore()
            return True

    def park(self, *, verify=False):
        with self._lock:
            if self.status():
                if verify:
                    raise ValueError("已在托盘驻留。请点「核对会话」检查当前收件人。")
                return True
            if not agent.background_enabled():
                raise ValueError("请先在微信连接中启用后台发送。")
            ticket=secrets.token_hex(16)
            with closing(agent.database()), agent.worker_lock() as acquired:
                if not acquired:
                    raise ValueError("后台正在处理任务，请稍后再收进托盘。")
                result=json.loads(self._change("verifiedPark" if verify else "park",ticket=ticket))
                if not all(type(result.get(k)) is int and result[k]>0 for k in ("hwnd","pid")):
                    raise ValueError("无法核对微信主窗口。")
                self._receipt=dict(hwnd=result["hwnd"],pid=result["pid"],ticket=ticket)
                if not self.status():
                    raise ValueError("微信已离开最小化状态，本次没有驻留。")
                return True


MESSAGES = {
    "off": "开启后，离开微信时会把已打开的聊天窗口放到其他应用后方。",
    "unknown": "等待微信就绪。请手动打开唯一的电脑版微信，进入聊天后切回其他应用。",
    "tray": "等待手动打开微信。双击托盘图标，看到聊天后切回助手，驻留会自动继续。",
    "minimized": "微信已最小化。请从任务栏手动还原，再切到其他应用。",
    "using": "正在使用微信，驻留暂停。切到其他应用后自动继续。",
    "blocked": "微信被置顶、禁用或有弹窗。请取消置顶并关闭弹窗。",
    "checking": "等待后台检查，不会切换到微信。",
    "ready": "已驻留。聊天页可读，微信留在其他窗口后方。请保留任务栏窗口。",
    "unreadable": "暂时无法识别聊天页。进入目标聊天后切回助手，或点「重新检查」。"
}


class Resident:
    def __init__(self):
        self.clear()

    def clear(self):
        self.handle = self.pid = 0
        self.phase = "off"
        self.next_check = 0

    def status(self, force=False):
        if not agent.resident_enabled():
            self.clear()
        else:
            state = observe(self.handle, self.pid)
            if state in ("using","blocked","tray","minimized"):
                self.phase = state
            elif force or self._should_check(state):
                self._check()
        return {"enabled": self.phase != "off", "state": self.phase, "info": MESSAGES[self.phase]}

    def _should_check(self, state):
        if self.phase=="ready" and state=="available":
            return False
        if self.phase in ("unknown","unreadable") and time.monotonic() < self.next_check:
            return False
        return True

    def _check(self):
        # Verify the current process and layout again before lowering a window.
        # A different session must never inherit the previous readiness result.
        with closing(agent.database()), agent.worker_lock() as acquired:
            if not acquired:
                self.phase="checking"
                return
            code, raw = agent.desktop({"mode":"inspect", "stayCheck":True})
        self.next_check = time.monotonic()+45
        try:
            result = json.loads(raw) if code == 0 else {}
            handle, pid = result["handle"], result["pid"]
            phase = result["state"]
            if (type(handle) is not int or not 0<handle<2**63 or type(pid) is not int or not 0<pid<2**32
                    or phase not in MESSAGES or phase=="off"):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            self.handle = self.pid = 0
            self.phase = "unknown"
            return
        self.handle, self.pid, self.phase = handle, pid, phase
        current = observe(handle, pid)
        if current != "available":
            self.phase = current
