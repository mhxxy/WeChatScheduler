"""Check the hidden, control-only path against an isolated WPF test window."""
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import patch

import wechat_agent as agent
from test_tray_flow import user, owner


WINDOW = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,WindowsBase,PresentationCore
$view=[Windows.Markup.XamlReader]::Parse(@'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        Width="900" Height="700" Left="-18000" Top="-18000"
        ShowInTaskbar="False" ShowActivated="False" WindowStartupLocation="Manual">
    <StackPanel>
        <TextBlock AutomationProperties.AutomationId="current_chat_name_label" Text="模拟联系人" />
        <TextBox Name="composer" AutomationProperties.AutomationId="chat_input_field" />
        <Button Name="submit" IsEnabled="False" Content="发送" />
    </StackPanel>
</Window>
'@)
$composer=$view.FindName('composer')
$submit=$view.FindName('submit')
$composer.Add_TextChanged({$submit.IsEnabled=($composer.Text.Length -gt 0)})
$submit.Add_Click({
    [IO.File]::AppendAllText((Join-Path $PSScriptRoot 'output'), $composer.Text+[Environment]::NewLine)
    $composer.Clear()
})
$view.Add_Activated({[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'active'),'active')})
$view.Show()
$view.UpdateLayout()
$hwnd=[Windows.Interop.WindowInteropHelper]::new($view).Handle
$view.Hide()
$view.Add_IsVisibleChanged({[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'visible'),'changed')})
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'handle'), [string]$hwnd.ToInt64())
[Windows.Threading.Dispatcher]::Run()
"""


def check():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        window = folder / "fixture.ps1"
        window.write_text(WINDOW, encoding="utf-8-sig")
        cmd = [str(agent.POWERSHELL), "-NoProfile", "-NonInteractive", "-STA", "-File", str(window)]
        process = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            pointer = folder / "handle"
            for _ in range(100):
                assert process.poll() is None
                if pointer.exists() and pointer.stat().st_size:
                    break
                time.sleep(.1)
            hwnd = int(pointer.read_text())

            def hidden():
                assert process.poll() is None and owner(hwnd) == process.pid
                assert not user.IsWindowVisible(hwnd) and user.GetForegroundWindow() != hwnd
                assert not (folder / "active").exists() and not (folder / "visible").exists()

            hidden()
            source = agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
            start = source.index("    $processes = @(Get-Process -Name Weixin")
            end = source.index("    if ($windows.Count -gt 1)", start)
            source = source[:start] + f"""
    $windows=@([pscustomobject]@{{Id={process.pid};MainWindowHandle=[IntPtr]{hwnd}}})
    if (-not $request.background -or [WeChatScreen]::IsWindowVisible([IntPtr]{hwnd})) {{ throw 'not hidden' }}
""" + source[end:]
            assert "Get-Process" not in source and "::TrayWindows(" not in source
            script = folder / "isolated.ps1"
            script.write_text(source, encoding="utf-8-sig")
            # The fixture is a WPF Window, with WeChat-style test identifiers.
            backend = (agent.RESOURCES / "wechat_background.ps1").read_text(encoding="utf-8-sig")
            backend = backend.replace("'mmui::MainWindow'", "'Window'")
            (folder / "wechat_background.ps1").write_text(backend, encoding="utf-8-sig")
            helper = (agent.RESOURCES / "QuietControls.cs").read_text(encoding="utf-8-sig")
            (folder / "QuietControls.cs").write_text(helper.replace('"mmui::MainWindow"', '"Window"'),encoding="utf-8-sig")
            (folder / "tray.optin").touch()
            with (patch.object(agent,"HOME",folder), patch.object(agent,"VISION_SCRIPT",script),
                  patch.object(agent,"DESKTOP_SCRIPT",folder / "never-run.ps1")):
                code, info = agent.desktop({"mode":"inspect"})
                assert code == 0 and "标题 1 个、输入框 1 个" in info, (code, info)
                preview = agent.recipient_preview("联系人")
                assert preview == {"target":"模拟联系人", "controls":True}, preview
                assert agent.current_chat(allow_controls=True) == preview
                hidden()
                assert agent.check_chat("模拟")[0] != 0
                wrong = agent.send_now(target="同名模拟", message="不会提交")
                assert wrong["status"]=="failed" and "完整标题不匹配" in wrong["info"], wrong
                assert not (folder / "output").exists()
                result = agent.send_now(target=preview["target"], message="模拟正文")
                assert result["status"] == "submitted", result
                assert (folder / "output").read_text(encoding="utf-8").splitlines() == ["模拟正文"]
                hidden()
                print("PASS hidden WPF controls, preview, mismatch blocked, single submission, no activation")
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    check()
