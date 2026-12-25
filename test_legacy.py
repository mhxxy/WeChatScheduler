"""Real oleacc calls on private hidden mock windows. No Weixin access."""
import time
import wechat_agent as agent
from wechat_instant import Tickets
from test_instant import mock_window, rejected


FORM = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$windows=@()
foreach($i in 0..2) {
    $f=[Windows.Forms.Form]::new()
    $f.ShowInTaskbar=$false
    $f.StartPosition='Manual'
    $f.Location=[Drawing.Point]::new(-18000,-18000)
    $f.ClientSize=[Drawing.Size]::new(950,700)
    $f.Add_VisibleChanged({[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'visible'),'changed')})
    $f.Add_Activated({[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'active'),'activated')})
    $windows+=$f
    $null=$f.Handle
    $p=[Windows.Forms.Panel]::new()
    $p.Dock='Fill'
    $f.Controls.Add($p)
    $null=$p.Handle
    if ($i -ne 0 -or $false) {continue}
    $title=[Windows.Forms.Label]::new()
    $title.SetBounds(270,34,174,27)
    $title.Text='模拟好友甲'
    $box=[Windows.Forms.TextBox]::new()
    $box.Multiline=$true
    $box.AccessibleName='消息输入框'
    $box.SetBounds(270,510,640,110)
    $button=[Windows.Forms.Button]::new()
    $button.SetBounds(840,635,75,34)
    $button.Text='发送'
    $button.Enabled=$false
    $recent=[Windows.Forms.ListBox]::new()
    $recent.AccessibleName='会话'
    $recent.SetBounds(70,90,150,580)
    $null=$recent.Items.Add('示例粉儿')
    $null=$recent.Items.Add('示例群')
    foreach ($c in @($title,$box,$button,$recent)) {$p.Controls.Add($c);$null=$c.Handle}
    $button.Add_Click({
        [IO.File]::AppendAllText((Join-Path $PSScriptRoot 'sent'),$box.Text+[Environment]::NewLine)
        $box.Clear()
    })
}
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=100
$timer.Add_Tick({
    # A never-shown WinForms parent can suppress change notifications. Let
    # the fixture react to the actual control values changed through MSAA.
    if($box) {
        $button.Enabled=($box.Text.Length -gt 0)
        if ($button.Enabled -and $script:lastValue -ne $box.Text) {
            $script:lastValue=$box.Text
            [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'typed'),$box.Text)
        }
        if ($recent.SelectedIndex -ge 0 -and $script:lastIndex -ne $recent.SelectedIndex) {
            $script:lastIndex=$recent.SelectedIndex
            $title.Text=$recent.SelectedItem
            [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'selected'),$title.Text)
        }
    }
    if([IO.File]::Exists((Join-Path $PSScriptRoot 'switch'))) { $title.Text='无关会话' }
})
$timer.Start()
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'extra'),"$($windows[1].Handle) $($windows[2].Handle)")
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'handle'),[string]$windows[0].Handle)
[Windows.Forms.Application]::Run()
"""


def four_windows(role):
    return (FORM.replace("0..2", "0..3")
            .replace("$($windows[2].Handle)", "$($windows[2].Handle) $($windows[3].Handle)")
            .replace("$p.Dock='Fill'", "$p.AccessibleRole=[Windows.Forms.AccessibleRole]::"+role+"\n    $p.Dock='Fill'"))


def check_nested():
    for role in ("PageTabList", "PageTab", "ToolBar"):
        with mock_window(legacy=four_windows(role)) as root:
            info=agent.current_chat("模拟好友",lookup=True,allow_controls=True,discover=True)
            assert info==dict(target="模拟好友甲",controls=True,trayRoute="current",trayProvider="MSAA"),info
            assert not any((root/k).exists() for k in ("selected","sent","typed"))
            tickets=Tickets()
            preview=agent.prepare_from_ui({"target":"示例粉","immediate":True},tickets)
            assert preview["trayRoute"]=="recent" and preview["target"]=="示例粉儿"
            assert not any((root/k).exists() for k in ("selected","sent","typed"))
            result=agent.send_now(target=preview["target"],message="层级模拟",instant=tickets,ticket=preview["trayTicket"])
            assert result["status"]=="submitted",result
            assert (root/"sent").read_text(encoding="utf-8").splitlines()==["层级模拟"]
        print("PASS four hidden windows, MSAA",role,"read-only lookup, one confirmed mock submission",flush=True)
    for role in ("Document", "ListItem", "TitleBar"):
        with mock_window(legacy=four_windows(role)) as root:
            rejected(lambda: agent.current_chat("模拟好友",lookup=True,allow_controls=True,discover=True),"4 个窗口")
            assert not any((root/k).exists() for k in ("selected","sent","typed"))
    print("PASS document, untrusted list item and system title bar excluded",flush=True)


def check_diagnostics():
    empty=four_windows("Pane").replace(" -or $false"," -or $true")
    incomplete=empty.replace("$null=$f.Handle","$null=$f.Handle\n    if ($i -eq 1) { $f.Enabled=$false }")
    search=four_windows("PageTabList").replace("消息输入框","搜索").replace("$recent.AccessibleName='会话'", "$recent.AccessibleName='其他'")
    for form,expected in ((empty, ("只读到了窗口结构","4 个窗口","文本框 0 个")),
                          (incomplete, ("1 个隐藏窗口未读完整","4 个窗口")),
                          (search, ("搜索框","文本框 1 个","输入框 0 个"))):
        with mock_window(legacy=form) as root:
            try:
                agent.prepare_from_ui({"target":"模拟好友","immediate":True},Tickets())
            except ValueError as exc:
                reason=str(exc)
                assert all(part in reason for part in expected),reason
                assert len(reason.splitlines())==3 and "模拟好友" not in reason,reason
            else:
                raise AssertionError("incomplete controls must not authorize a send")
            assert not any((root/k).exists() for k in ("selected","sent","typed"))
    print("PASS structure only, partially readable windows and search-only box distinguished",flush=True)


def check():
    tickets = Tickets()
    def preview(query):
        return agent.prepare_from_ui({"target":query,"immediate":True},tickets)
    def send(info,message):
        return agent.send_now(target=info["target"],message=message,instant=tickets,ticket=info["trayTicket"])
    with mock_window(legacy=FORM.replace(' -or $false',' -or $true')) as root:
        rejected(lambda: preview("模拟好友"),"3 个窗口")
        rejected(lambda: agent.current_chat("模拟好友",lookup=True,allow_controls=True,discover=True),"输入框 0 个")
        assert not (root/"typed").exists() and not (root/"sent").exists()
    print("PASS three hidden shells, no title or native controls, no action",flush=True)
    with mock_window(legacy=FORM.replace("$button.Text='发送'","$button.Text='其他'")) as root:
        rejected(lambda: preview("模拟好友"),"发送按钮 0 个")
        assert not any((root/k).exists() for k in ("selected","sent","typed"))
    with mock_window(legacy=FORM.replace("$recent.AccessibleName=","$recent.Enabled=$false\n    $recent.AccessibleName=")) as root:
        rejected(lambda: preview("示例粉"),"选中")
        assert not any((root/k).exists() for k in ("selected","sent","typed"))
    print("PASS missing submit and disabled recent list refused",flush=True)
    with mock_window(legacy=FORM) as root:
        first=preview("模拟好友")
        assert first["target"]=="模拟好友甲" and first.get("trayProvider")=="MSAA",first
        assert not (root/"typed").exists() and not (root/"sent").exists()
        first_result=send(first,"模拟一")
        assert first_result["status"]=="submitted",first_result
        assert (root/"sent").read_text(encoding="utf-8").splitlines()==["模拟一"]
        print("PASS current via native MSAA only, one submit, no focus",flush=True)
        rejected(lambda: preview("示例"),"多个会话")
        other=preview("示例粉")
        assert other["trayRoute"]=="recent" and not (root/"selected").exists()
        second_result=send(other,"模拟二")
        assert second_result["status"]=="submitted",second_result
        assert (root/"selected").read_text(encoding="utf-8")=="示例粉儿"
        stale=preview("示例粉")
        (root/"switch").touch()
        time.sleep(.3)
        assert send(stale,"已变化")["status"]=="failed"
        assert (root/"sent").read_text(encoding="utf-8").splitlines()==["模拟一","模拟二"]
    print("PASS MSAA selection after confirmation, stale recipient refused, no visibility change",flush=True)
    with mock_window(legacy=FORM.replace("if ($i -ne 0 -or $false)", "if ($i -gt 1)")) as root:
        rejected(lambda: preview("模拟好友"),"多个会话")
        assert not any((root/k).exists() for k in ("selected","sent","typed"))
    print("PASS ambiguous recipient in different hidden windows refused",flush=True)
    with mock_window(legacy=FORM.replace("$box.Multiline=$true","$box.Multiline=$true\n    $box.Text='原有草稿'")) as root:
        rejected(lambda: preview("示例粉"),"草稿")
        result=send(preview("模拟好友"),"不要写入")
        assert result["status"]=="failed" and "草稿" in result["info"],result
        assert (root/"typed").read_text(encoding="utf-8")=="原有草稿"
        assert not (root/"selected").exists() and not (root/"sent").exists()
    print("PASS existing draft preserved, no selection or send")
    for captions in ("all","shell"):
        with mock_window(legacy=FORM,captions=captions) as root:
            lookup=agent.current_chat("示例粉",lookup=True,allow_controls=True,discover=True)
            assert lookup==dict(target="示例粉儿",controls=True,trayRoute="recent",trayProvider="MSAA"),lookup
            assert not any((root/k).exists() for k in ("selected","sent","typed"))
            result=send(preview("模拟好友"),"模拟托盘")
            assert result["status"]=="submitted",result
            assert (root/"sent").read_text(encoding="utf-8").splitlines()==["模拟托盘"]
        print("PASS lookup without a ticket or input, confirmed submit via correct hidden client, captions",captions,flush=True)


if __name__=="__main__":
    check_diagnostics()
    check_nested()
    check()
