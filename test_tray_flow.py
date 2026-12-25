"""Use a blank tray form and a readable off-screen form, never real chats."""
import ctypes as ct
from ctypes import wintypes as win
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

import wechat_agent as agent
import wechat_resident


user = ct.WinDLL("user32", use_last_error=True)
user.GetForegroundWindow.restype = win.HWND
user.GetWindowThreadProcessId.argtypes = (win.HWND, ct.POINTER(win.DWORD))
user.GetWindowThreadProcessId.restype = win.DWORD
user.IsWindowVisible.argtypes = (win.HWND,)
user.IsWindowVisible.restype = win.BOOL
user.IsIconic.argtypes = (win.HWND,)
user.IsIconic.restype = win.BOOL


def owner(hwnd):
    pid = win.DWORD()
    user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
    return pid.value


FORM = r"""
param([switch]$Readable)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing,System.Windows.Forms
Add-Type -ReferencedAssemblies System.Drawing,System.Windows.Forms -TypeDefinition @'
using System;
using System.Drawing;
using System.Windows.Forms;
public class MockTray : Form {
    protected override CreateParams CreateParams {
        get { var p=base.CreateParams; p.Style|=0x20000; p.ExStyle|=0x08000080; p.ExStyle&=~0x40000; return p; }
    }
    public bool Readable;
    private string draft="", bubble="";
    public string Log, ShowMarker, InputMarker;
    protected override void WndProc(ref Message m) {
        if (m.Msg==0x18 && ShowMarker!=null)
            System.IO.File.AppendAllText(ShowMarker,m.WParam+"\n");
        // Draw into the device context marshalled by PrintWindow.
        if ((m.Msg==0x317 || m.Msg==0x318) && m.WParam!=IntPtr.Zero) {
            using(var g=Graphics.FromHdc(m.WParam)) DrawChat(g);
            return;
        }
        if (m.Msg==0x102 || m.Msg==0x201 || m.Msg==0x202) {
            System.IO.File.AppendAllText(InputMarker,m.Msg+"\n");
            if (!Readable || m.Msg==0x201) return;
        }
        if (m.Msg==0x102) {
            draft+=(char)m.WParam.ToInt32(); Invalidate(); return;
        }
        if (m.Msg==0x202 && (m.LParam.ToInt32() & 65535)>815 &&
            (m.LParam.ToInt32() >> 16)>610 && draft.Length>0) {
            bubble=draft; draft="";
            System.IO.File.AppendAllText(Log,bubble+"\n");
            Invalidate(); return;
        }
        base.WndProc(ref m);
    }
    public string ActivationMarker;
    protected override void OnActivated(EventArgs e) {
        System.IO.File.WriteAllText(ActivationMarker,"activated");
        base.OnActivated(e);
    }
    protected override bool ShowWithoutActivation {get{return true;}}
    protected override void OnPaint(PaintEventArgs e) { DrawChat(e.Graphics); }
    private void DrawChat(Graphics g) {
        g.Clear(Color.White);
        if (!Readable) return;
        g.TextRenderingHint=System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        using(var font=new Font("Microsoft YaHei UI",12)){
            g.DrawString("搜索",font,Brushes.Black,90,45);
            using(var heading=new Font("Microsoft YaHei UI",13)){
                g.DrawString("模拟好友",heading,Brushes.Black,264,40);
            }
            if(draft.Length>0) {
                g.DrawString(draft,font,Brushes.Black,280,535);
                g.FillRectangle(Brushes.LimeGreen,815,616,70,40);
            }
            g.DrawString("发送",font,draft.Length>0?Brushes.White:Brushes.Black,830,624);
            if(bubble.Length>0) {
                using(var brush=new SolidBrush(Color.FromArgb(143,232,118))){
                    g.FillRectangle(brush,757,460,74,38);
                }
                g.DrawString(bubble,font,Brushes.Black,770,468);
            }
        }
    }
}
'@
$f=[MockTray]::new()
$f.Readable=[bool]$Readable
$f.ActivationMarker=(Join-Path $PSScriptRoot 'activated')
$f.InputMarker=(Join-Path $PSScriptRoot 'input')
$f.Log=(Join-Path $PSScriptRoot 'dummy-log')
$f.ShowInTaskbar=$true
$f.FormBorderStyle=[Windows.Forms.FormBorderStyle]::None
$f.StartPosition=[Windows.Forms.FormStartPosition]::Manual
$f.Location=[Drawing.Point]::new(-18000,-18000)
$f.Size=[Drawing.Size]::new(910,680)
$f.BackColor=[Drawing.Color]::White
if ($Readable) { $f.Show() }
$f.ShowMarker=(Join-Path $PSScriptRoot 'visibility')
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'mock-handle'),[string]$f.Handle.ToInt64())
while (-not $f.IsDisposed) {
    [Windows.Forms.Application]::DoEvents()
    [Threading.Thread]::Sleep(8)
}
"""


def parked_main(folder, process, hwnd, preview):
    """Drive the actual minimized mock. Stub the OS taskbar and enumerate only this handle."""
    assert user.IsIconic(hwnd) and owner(hwnd)==process.pid
    src=(agent.RESOURCES/"wechat_vision.ps1").read_text(encoding="utf-8-sig")
    start=src.index("    $processes = @(Get-Process -Name Weixin")
    end=src.index("    if ($request.mode -eq 'probe')",start)
    src=src[:start]+f"""
    $processes=@([pscustomobject]@{{Id={process.pid};MainWindowHandle=[IntPtr]::Zero;MainWindowTitle=''}})
    if (-not $request.background -or -not [WeChatScreen]::IsIconic([IntPtr]{hwnd})) {{throw 'wrong state'}}
""" + src[end:]
    stub='[DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr data);'
    src=src.replace(stub,"private static bool EnumWindows(WindowCallback callback, IntPtr data) {"
                    +f"callback(new IntPtr({hwnd}),data);return true;}}")
    src=src.replace("GetClassName(h,cls,128);",'cls.Append("QtMockQWindowIcon");')
    src=src.replace("GetWindowText(h,caption,128);",'caption.Append("微信");')
    src=src.replace("(WindowStyle(h,-20)&0x80)!=0","false")
    src=src.replace("GetWindowThreadProcessId(GetForegroundWindow(), out active);","active=uint.MaxValue;")
    assert "Get-Process" not in src and "extern bool EnumWindows" not in src
    agent.VISION_SCRIPT.write_text(src,encoding="utf-8-sig")
    links=(agent.RESOURCES/"wechat_link.ps1").read_text(encoding="utf-8-sig")
    start=links.index("function Get-LinkOwners")
    end=links.index("function Test-SingleClass",start)
    links=links[:start]+f"function Get-LinkOwners {{ {process.pid} }}\n"+links[end:]
    start=links.index("    static void Taskbar(")
    end=links.index('    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId',start)
    links=links[:start]+f"""
    static void Taskbar(IntPtr h,bool add) {{
        if(h.ToInt64()!={hwnd})throw new Exception("wrong target");
        System.IO.File.AppendAllText(@"{folder}/taskbar",add?"A":"D");
    }}
"""+links[end:]
    links=links.replace("string cls=Class(h),name=CleanName(Title(h));",'string cls="QtMockQWindowIcon",name="微信";')
    links=links.replace("(GetWindowLongW(h,-20)&Tool)!=0","false")
    links=links.replace("GetClassName(h,b,256);","b.Append(\"QtMockQWindowIcon\");")
    assert "Get-Process" not in links and "Activator.CreateInstance" not in links
    (folder/"wechat_link.ps1").write_text(links,encoding="utf-8-sig")
    for name in ("wechat_inbox.ps1","wechat_instant.ps1","LegacyChat.cs"):
        shutil.copyfile(agent.RESOURCES/name,folder/name)
    tray=wechat_resident.MainTray()
    assert tray.park() and tray.status() and (folder/"taskbar").read_text()=="D"
    from wechat_instant import Tickets
    start_input=(folder/"input").read_bytes()
    # A native iconic form can lose its content entirely, leaving only a
    # 160x28 collapsed title strip. Never claim this is a verified chat.
    try:
        view=agent.prepare_from_ui(dict(target=preview["target"],titleKey=preview["titleKey"],immediate=True),Tickets())
    except ValueError as error:
        assert "微信保持最小化。" in str(error) and "输入框 0 个" in str(error), error
        print("PASS unavailable minimized surface, independent control check, no duplicate")
    else:
        assert view["titleKey"]==preview["titleKey"] and tray.status()
    assert (folder/"input").read_bytes()==start_input
    assert (folder/"dummy-log").read_text(encoding="utf8").splitlines()==["123"]
    assert tray.status() and not tray.restore() and (folder/"taskbar").read_text()=="DA"
    assert user.IsIconic(hwnd) and not (folder/"activated").exists()
    print("PASS parked minimized mock, re-discovery, guarded preview, button restore, no activation")


def check(readable,manual=False):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "tray.optin").touch()
        form = folder / "dummy.ps1"
        form.write_text(FORM, encoding="utf-8-sig")
        cmd = [str(agent.POWERSHELL), "-NoProfile", "-NonInteractive", "-File", str(form)]
        if readable:
            cmd.append("-Readable")
        process = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            pointer = folder / "mock-handle"
            for _ in range(100):
                assert process.poll() is None, "dummy window exited"
                if pointer.exists() and pointer.stat().st_size:
                    break
                time.sleep(.1)
            hwnd = int(pointer.read_text())

            def assert_unchanged():
                assert process.poll() is None and owner(hwnd) == process.pid
                assert bool(user.IsWindowVisible(hwnd)) == readable
                assert not (folder / "visibility").exists(), "WM_SHOWWINDOW received"
                assert not (folder / "activated").exists(), "dummy was activated"
                # An unrelated application can take focus while OCR is running.
                assert user.GetForegroundWindow() != hwnd

            assert_unchanged()
            code = agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
            start = code.index("    $processes = @(Get-Process -Name Weixin")
            end = code.index("    if ($windows.Count -gt 1)",start)
            code = code[:start] + f"""
    if (-not $request.background -or $request.mode -notin @('inspect','current','check','send')) {{ throw 'unexpected fixture operation' }}
    if ($request.mode -eq 'send' -and $request.message -cne '123') {{ throw 'unexpected fixture payload' }}
    $mock=[pscustomobject]@{{Id={process.pid};MainWindowHandle=[IntPtr]{hwnd}}}
    $windows=@($mock)
    $hidden=@()
    if (-not [WeChatScreen]::IsWindowVisible($mock.MainWindowHandle)) {{ $hidden=@($mock) }}
""" + code[end:]
            assert "Get-Process" not in code and "::TrayWindows(" not in code
            # The fixture is the only eligible destination. Model a stable
            # unrelated foreground process without relying on the live shell.
            code=code.replace("GetWindowThreadProcessId(GetForegroundWindow(), out active);","active=uint.MaxValue;")
            if manual:
                # Preserve the manual branch and allow only the synthetic HWND.
                src=agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
                code=code.replace("    if ($windows.Count -gt 1)",
                    "    $processes=@($mock)\n"+src[src.index("    if ($request.manualMain) {"):src.index("    if ($windows.Count -gt 1)")]+"    if ($windows.Count -gt 1)")
                stub='[DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr data);'
                code=code.replace(stub,"private static bool EnumWindows(WindowCallback callback, IntPtr data) {"
                                +f"callback(new IntPtr({hwnd}),data);return true;}}")
                assert "Get-Process" not in code and "extern bool EnumWindows" not in code
                links=(agent.RESOURCES/"wechat_link.ps1").read_text(encoding="utf-8-sig")
                links=links[:links.index("function Get-LinkOwners")]
                links=links.replace("string cls=Class(h),name=CleanName(Title(h));",'string cls="QtMockQWindowIcon",name="微信";')
                links=links.replace("(GetWindowLongW(h,-20)&Tool)!=0","false")
                (folder/"wechat_link.ps1").write_text(links,encoding="utf-8-sig")
                shutil.copyfile(agent.RESOURCES/"wechat_inbox.ps1",folder/"wechat_inbox.ps1")
            script = folder / "test-vision.ps1"
            script.write_text(code, encoding="utf-8-sig")
            shutil.copyfile(agent.RESOURCES/"wechat_background.ps1",folder/"wechat_background.ps1")
            shutil.copyfile(agent.RESOURCES/"QuietControls.cs",folder/"QuietControls.cs")
            with (patch.object(agent, "HOME", folder), patch.object(agent, "VISION_SCRIPT", script),
                  patch.object(agent, "DESKTOP_SCRIPT", folder / "never-run.ps1")):
                assert user.GetForegroundWindow(), "session requires an active desktop"
                code, text = agent.desktop(dict(mode="inspect"))
                assert code == 0 and ("微信已隐藏" in text) == (not readable), (code, text)
                assert ("能识别聊天页" in text) == readable, (code, text)
                assert_unchanged()
                if manual:
                    import wechat_link as link
                    from wechat_instant import Tickets
                    tickets=Tickets()
                    name="模拟好友"
                    if readable:
                        name=agent.current_chat("好友")["target"]
                    old={name:dict(target=name,ticket="a"*32,state="unavailable",proof="b"*64,
                                   kind="friend",process=1,hwnd=3,checkedInfo="旧绑定")}
                    link.write(old)
                    if not readable:
                        try:
                            agent.main_preview(name,"123",tickets)
                            raise AssertionError("hidden window accepted")
                        except ValueError as e:
                            assert "可见" in str(e),e
                        assert_unchanged()
                        assert not (folder/"input").exists()
                        print("PASS manual preview rejected hidden main without input")
                        return
                    assert name in agent.main_preview(name,"",None)
                    view=agent.main_preview(name,"123",tickets)
                    assert view["trayRoute"]=="main" and "png" in view
                    assert not (folder/"input").exists()
                    result=agent.send_now(target=name,message="123",instant=tickets,ticket=view["trayTicket"])
                    assert result["status"]=="sent",result
                    assert (folder/"dummy-log").read_text(encoding="utf8").splitlines()==["123"]
                    assert link.read()==old
                    assert_unchanged()
                    print("PASS manual visible main, title recheck, one verified message, stale binding unchanged")
                    return
                stay=wechat_resident.Resident()
                agent.set_resident(True)
                result=stay.status()
                assert result["state"]==("ready" if readable else "tray"),result
                assert not (folder / "input").exists()
                assert_unchanged()
                with patch.object(agent,"desktop",side_effect=AssertionError("unexpected refresh")):
                    assert stay.status()==result
                print("PASS persistent passive residence",result["state"])
                if not readable:
                    code, text = agent.desktop(dict(mode="inspect", minimize=True))
                    assert code == 0 and "微信已隐藏" in text and not user.IsIconic(hwnd), (code,text)
                    assert_unchanged()
                    for mode in ("check", "send"):
                        code, text = agent.desktop(dict(mode=mode, target="模拟好友", message="123"))
                        assert code == 2 and "托盘" in text, (code, text)
                        assert_unchanged()
                    assert not (folder / "input").exists()
                    assert not (folder / "dummy-log").exists()
                    print("PASS blank tray form, inspect/check/send never showed, activated, typed or submitted")
                    return
                # Windows OCR sometimes splits Chinese characters into radicals.
                # On a partial lookup verify the unchanged original image, never
                # silently "correct" the recognized label or submit a message.
                preview = agent.current_chat("好友")
                assert "好友" in preview["target"] and len(preview["titleKey"]) == 64
                assert agent.current_chat(preview["target"]) == preview
                assert_unchanged()
                assert not (folder / "input").exists()
                code, text = agent.desktop(dict(mode="send", target=preview["target"],
                                                titleKey=preview["titleKey"], message="123"))
                assert code == 5 and "新消息气泡" in text, (code, text)
                assert (folder / "dummy-log").read_text(encoding="utf8").splitlines() == ["123"]
                assert_unchanged()
                print("PASS off-screen form, stable OCR, one local submission, verified new bubble, no activation")
                agent.set_resident(False)
                assert stay.status()["state"]=="off"
                code,text=agent.desktop(dict(mode="inspect",minimize=True))
                assert code==0 and "微信已最小化" in text, (code,text)
                assert user.IsIconic(hwnd) and not (folder/"activated").exists()
                assert (folder/"dummy-log").read_text(encoding="utf8").splitlines()==["123"]
                print("PASS manual minimize test, no activation or second submission")
                parked_main(folder,process,hwnd,preview)
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    check(False,manual=True)
    check(True,manual=True)
    check(False)
    check(True)
