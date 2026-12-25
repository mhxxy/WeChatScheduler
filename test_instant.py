"""Exercise the tray path only on synthetic, off-screen WPF fixtures."""
import shutil
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import wechat_agent as agent
from wechat_instant import Tickets
from test_tray_window import WINDOW, user, owner


@contextmanager
def mock_window(independent=False, blank=False, legacy=None, captions="none"):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        xaml = WINDOW.replace('<TextBlock ', '''
        <ListBox Name="recent" AutomationProperties.AutomationId="session_list">
            <ListBoxItem Content="示例粉儿🍼" />
            <ListBoxItem Content="示例二" />
        </ListBox>
        <TextBlock Name="heading" ''')
        xaml = xaml.replace('$view.Show()', '''
$list=$view.FindName('recent')
$heading=$view.FindName('heading')
$list.Add_SelectionChanged({
    $heading.Text=$list.SelectedItem.Content
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'selected'),$heading.Text)
})
$view.Title='模拟联系人'
$view.Show()''')
        if blank:
            xaml = xaml.replace('current_chat_name_label', 'missing').replace('session_list', 'other_list')
        fixture = root / "fixture.ps1"
        fixture.write_text(legacy or xaml, encoding="utf-8-sig")
        cmd = [str(agent.POWERSHELL), "-NoProfile", "-NonInteractive", "-STA", "-File", str(fixture)]
        proc = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            pointer = root / "handle"
            for _ in range(100):
                assert proc.poll() is None
                if pointer.exists() and pointer.stat().st_size:
                    break
                time.sleep(.1)
            handle = int(pointer.read_text())
            assert owner(handle) == proc.pid and not user.IsWindowVisible(handle)
            source = agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
            start = source.index("    $processes = @(Get-Process -Name Weixin")
            end = source.index("    if ($request.mode -eq 'probe')", start)
            # Feed the real discovery code a single fake process with *no*
            # MainWindowHandle. Only the fixture HWND can be enumerated.
            source = source[:start] + f"""
    $processes=@([pscustomobject]@{{Id={proc.pid};MainWindowHandle=[IntPtr]::Zero;MainWindowTitle=''}})
    if (-not $request.background -or [WeChatScreen]::IsWindowVisible([IntPtr]{handle})) {{throw 'not hidden'}}
""" + source[end:]
            native = "QtMockQWindowIcon" if legacy else "mmui::ChatSingleWindow" if independent else "mmui::MainWindow"
            extra = []
            if legacy:
                extra = [int(x) for x in (root / "extra").read_text().split()]
                assert len(extra) in (2,3) and all(owner(h)==proc.pid and not user.IsWindowVisible(h) for h in extra)
            calls = "".join(f"callback(new IntPtr({h}),data);" for h in [handle]+extra)
            stub = '[DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr data);'
            assert stub in source
            source = source.replace(stub, "private static bool EnumWindows(WindowCallback callback, IntPtr data) {"
                                   + calls + "return true;}")
            source = source.replace("GetClassName(w, name, 128);",f'name.Append("{native}");')
            fake_caption = {"none":"// No native main title in tray", "all":'title.Append("微信");',
                            "shell":f'if (w == new IntPtr({extra[0] if extra else 0})) title.Append("微信");'}
            source = source.replace("GetWindowText(w, title, 128);",fake_caption[captions])
            source = source.replace("GetWindowThreadProcessId(GetForegroundWindow(), out active);",
                                    "active=uint.MaxValue;")
            assert "Get-Process" not in source and "::TrayWindows(" in source and "extern bool EnumWindows" not in source
            vision = root / "isolated.ps1"
            vision.write_text(source, encoding="utf-8-sig")
            for name in ("wechat_background.ps1", "wechat_inbox.ps1", "wechat_instant.ps1", "LegacyChat.cs"):
                shutil.copyfile(agent.RESOURCES / name, root / name)
            links = (agent.RESOURCES / "wechat_link.ps1").read_text(encoding="utf-8-sig")
            start = links.index("function Get-LinkOwners")
            end = links.index("function Test-LinkOwner", start)
            links = links[:start] + f"""
function Get-LinkOwners {{ {proc.pid} }}
function Test-SingleClass([IntPtr]$Hwnd) {{ return $Hwnd.ToInt64() -eq {handle if independent else -1} }}
""" + links[end:]
            assert "Get-Process" not in links
            if legacy:
                links=links.replace("var b=new StringBuilder(256); GetClassName(h,b,256); return b.ToString();",
                                    'return "QtMockQWindowIcon";')
                assert 'return "QtMockQWindowIcon";' in links
                code=(root / "LegacyChat.cs").read_text(encoding="utf-8-sig")
                code=code.replace("GetWindowThreadProcessId(GetForegroundWindow(),out front);","front=uint.MaxValue;")
                (root / "LegacyChat.cs").write_text(code,encoding="utf-8-sig")
            (root / "wechat_link.ps1").write_text(links, encoding="utf-8-sig")
            helper = (agent.RESOURCES / "QuietControls.cs").read_text(encoding="utf-8-sig")
            cls = 'mmui::ChatSingleWindow' if independent else 'mmui::MainWindow'
            (root / "QuietControls.cs").write_text(helper.replace(cls, 'Window'),encoding="utf-8-sig")
            with (patch.object(agent,"HOME",root),patch.object(agent,"VISION_SCRIPT",vision),
                  patch.object(agent,"DESKTOP_SCRIPT",root / "do-not-run.ps1")):
                yield root
            assert not user.IsWindowVisible(handle)
            assert all(not user.IsWindowVisible(h) for h in extra)
            assert all(not (root / f).exists() for f in ("active","visible","tray-links.json"))
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def rejected(func, expected):
    try:
        func()
    except ValueError as exc:
        assert expected in str(exc), exc
    else:
        raise AssertionError(expected)


def check():
    tickets = Tickets()
    def preview(name):
        return agent.prepare_from_ui(dict(immediate=True,target=name),tickets)
    def submit(info, text):
        return agent.send_now(target=info["target"],message=text,instant=tickets,ticket=info["trayTicket"])

    with mock_window() as root:
        code, detail = agent.check_chat("示例粉")
        assert code == 0 and "示例粉儿🍼" in detail and "未切换" in detail, detail
        rejected(lambda: preview("示例"), "多个会话")
        rejected(lambda: preview("未出现"), "没有匹配项")
        first = preview("联系")
        assert first["target"] == "模拟联系人" and first["trayRoute"] == "current", first
        assert not {"hwnd","pid","proof","instant"}.intersection(first)
        assert not (root / "selected").exists() and not (root / "output").exists()
        rejected(lambda: submit(dict(first, target="其他好友"), "不发送"), "过期")
        with closing(agent.database()) as db:
            assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
        first = preview("联系")
        result = submit(first, "模拟正文")
        assert result["status"] == "submitted", result
        rejected(lambda: submit(first, "不重放"), "过期")
        print("PASS hidden current controls, no preview input, ambiguous and missing refused, one use",flush=True)
        old = preview("联系")
        recent = preview("示例粉")
        assert recent["target"] == "示例粉儿🍼" and recent["trayRoute"] == "recent", recent
        assert not (root / "selected").exists()
        result = submit(recent, "模拟第二条")
        assert result["status"] == "submitted", result
        assert (root / "selected").read_text(encoding="utf-8") == recent["target"]
        assert submit(old, "会话已变")["status"] == "failed"
        assert (root / "output").read_text(encoding="utf-8").splitlines() == ["模拟正文","模拟第二条"]
    print("PASS hidden recent item, exact name after selection, stale current rejected, never shown",flush=True)
    with mock_window(independent=True) as root:
        info = preview("联系")
        assert info["trayRoute"] == "independent", info
        assert not (root / "output").exists()
        result = submit(info, "模拟第三条")
        assert result["status"] == "submitted", result
        assert (root / "output").read_text(encoding="utf-8").splitlines() == ["模拟第三条"]
    print("PASS unbound hidden independent controls, no focus or layout change",flush=True)
    with mock_window(blank=True) as root:
        rejected(lambda: preview("联系"), "主窗口保持隐藏")
        assert not (root / "selected").exists() and not (root / "output").exists()
    print("PASS no usable controls or independent chat, no activation or output",flush=True)


if __name__ == "__main__":
    check()
