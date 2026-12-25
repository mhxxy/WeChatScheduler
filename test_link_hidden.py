"""Mock a chat that loses both WS_VISIBLE and its pixels with the main window."""
import ctypes as ct
from contextlib import closing
from ctypes import wintypes as win
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

import wechat_agent as agent
import wechat_link
from test_tray_window import WINDOW
from test_tray_flow import user, owner


def check():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        form = WINDOW.replace('Width="900"', 'WindowStyle="ToolWindow" Title="模拟联系人" Width="900"')
        (root / "fixture.ps1").write_text(form, encoding="utf-8-sig")
        proc = subprocess.Popen([str(agent.POWERSHELL), "-NoProfile", "-NonInteractive",
                                 "-STA", "-File", str(root / "fixture.ps1")],
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            pointer = root / "handle"
            for _ in range(120):
                if pointer.exists() and pointer.stat().st_size:
                    break
                assert proc.poll() is None
                time.sleep(.1)
            hwnd = int(pointer.read_text())
            assert owner(hwnd) == proc.pid and not user.IsWindowVisible(hwnd)
            user.SetPropW.argtypes = (win.HWND, win.LPCWSTR, ct.c_void_p)
            user.SetPropW.restype = win.BOOL
            ticket = "e" * 32
            assert user.SetPropW(hwnd, "OrcaWeChat.Single." + ticket, 1)
            text = agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
            start = text.index("    $processes = @(Get-Process -Name Weixin")
            end = text.index("    $windows = @($processes", start)
            text = text[:start] + "    throw 'unexpected main window access'\n" + text[end:]
            # The fixture has no active desktop. Model another program in focus.
            text = text.replace("GetWindowThreadProcessId(GetForegroundWindow(), out active);",
                                "active=uint.MaxValue;")
            # Even if Windows supplies cached WPF pixels, the case being tested
            # is a totally blank frame. Make window-local clicks impossible.
            text = text.replace("return Capture(window,device,window==passive?CaptureFlags:flags);",
                                "return true;")
            text = text.replace("static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);",
                                "static extern bool UnexpectedPostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);")
            text = text.replace("PostMessage(h,", "UnexpectedPostMessage(h,")
            assert "Get-Process" not in text and "return Capture(" not in text
            path = root / "isolated.ps1"
            path.write_text(text, encoding="utf-8-sig")
            for item in ("wechat_background.ps1", "wechat_inbox.ps1"):
                shutil.copyfile(agent.RESOURCES / item, root / item)
            script = (agent.RESOURCES / "wechat_link.ps1").read_text(encoding="utf-8-sig")
            start = script.index("function Get-LinkOwners")
            end = script.index("function Test-LinkOwner", start)
            script = script[:start] + f"""
function Get-LinkOwners {{ {proc.pid} }}
function Test-SingleClass([IntPtr]$Hwnd) {{ return $Hwnd.ToInt64() -eq {hwnd} }}
""" + script[end:]
            assert "Get-Process" not in script
            (root / "wechat_link.ps1").write_text(script, encoding="utf-8-sig")
            helper = (agent.RESOURCES / "QuietControls.cs").read_text(encoding="utf-8-sig")
            (root / "QuietControls.cs").write_text(
                helper.replace('"mmui::ChatSingleWindow"', '"Window"'), encoding="utf-8-sig")
            with (patch.object(agent, "HOME", root), patch.object(agent, "VISION_SCRIPT", path),
                  patch.object(agent, "DESKTOP_SCRIPT", root / "never-run.ps1")):
                name = "模拟联系人"
                entry = dict(target=name, kind="friend", ticket=ticket, hwnd=hwnd, process=proc.pid,
                             state="unavailable", checkedInfo="模拟临时失败", proof="1" * 64)
                def bind(**change):
                    wechat_link.write({name: dict(entry, **change)})

                bind(ticket="0" * 32)
                code, info = agent.check_chat(name)
                assert code and "失效" in info, (code, info)
                bind()
                code, info = agent.check_chat(name)
                assert not code and "仅支持文字发送" in info, (code, info)
                info = wechat_link.manage(dict(op="inspect", target=name, ticket=ticket, confirmed=True))
                assert info[0]["state"] == "sendonly", info
                watch = dict(id=1, target=name, kind="friend", seen="f"*64)
                code, raw = agent.desktop(dict(mode="inbox", watches=[watch]))
                event = json.loads(raw)["items"][0]
                assert not code and "新消息" in event["info"] and event["transient"], raw
                code, raw = agent.desktop(dict(mode="send", target=name, autoKind="friend",
                                               incomingKey="a"*64, message="禁止无来信回复"))
                assert code == 2 and not (root / "output").exists(), (code,raw)
                bind()
                result = agent.send_now(target=name, message="收到")
                assert result["status"] == "submitted", result
                assert (root / "output").read_text(encoding="utf-8").splitlines() == ["收到"]
                with closing(agent.database()) as db:
                    with db:
                        job = db.execute("INSERT INTO jobs(target,message,due,repeat_seconds) VALUES(?,?,?,0)",
                                         (name, "模拟定时消息", int(time.time()))).lastrowid
                    # Remove only the fixture's controls adapter. First tick
                    # cannot write, the next can, the third must not repeat.
                    adapter = root / "QuietControls.cs"
                    code = adapter.read_bytes()
                    adapter.write_text('public sealed class MissingAdapter {}', encoding="utf-8-sig")
                    agent.run(db)
                    status = lambda: tuple(db.execute("SELECT status,last_result FROM jobs WHERE id=?", (job,)).fetchone())
                    assert status()[0] == "pending" and "没有提供" in status()[1], status()
                    adapter.write_bytes(code)
                    agent.run(db)
                    assert status()[0] == "submitted", status()
                    agent.run(db)
                    assert (root / "output").read_text(encoding="utf-8").splitlines() == ["收到", "模拟定时消息"]
                assert not user.IsWindowVisible(hwnd)
                assert not (root / "active").exists() and not (root / "visible").exists()
                print("PASS hidden linked chat, stale state recovery, one submission, no popup or blind reply")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    check()
