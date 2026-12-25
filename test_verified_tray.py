"""Run the production PowerShell control flow with a synthetic window/taskbar."""
from pathlib import Path
import subprocess
import tempfile

import wechat_agent as agent


DEFS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
public class WeChatScreen {
  public static bool iconic, hidden, changed, denied;
  public static int moves=0, checks=0;
  public struct RECT {public int Left, Top, Right, Bottom;}
  public static IntPtr[] VisibleWindows(uint p){return hidden?new IntPtr[0]:new[]{new IntPtr(12)};}
  public static bool BindPassive(IntPtr h,uint p){return h.ToInt32()==12 && p==34 && !hidden && !changed;}
  public static bool Background(IntPtr h,uint p){return BindPassive(h,p);}
  public static bool IsWindowVisible(IntPtr h){return !hidden;}
  public static bool IsIconic(IntPtr h){return iconic;}
  public static bool FrameRect(IntPtr h,out RECT r){r=new RECT();r.Right=980;r.Bottom=750;return true;}
  public static int GetDpiForWindow(IntPtr h){return 96;}
  public static bool MinimizeForTest(IntPtr h,uint p){
    if(iconic||hidden||denied||!BindPassive(h,p))return false;
    moves++;iconic=true;return true;
  }
}
public class ChatBinding {
  public static int parked=0;
  public static bool MainWindow(IntPtr h,uint p){return WeChatScreen.BindPassive(h,p);}
  public static bool MainButton(IntPtr h,uint p,string ticket,bool remove){
    if(!WeChatScreen.iconic || !MainWindow(h,p) || !remove)throw new Exception("wrong window");
    parked++;return true;
  }
}
'@
function Get-LinkOwners {34}
function Get-PassiveReport {return "unreadable"}
function Test-BackgroundPage {
  [WeChatScreen]::checks++
  if ([WeChatScreen]::IsIconic($handle)) {
    if ($scenario -eq 'race') {[WeChatScreen]::changed=$true}
    return $scenario -ne 'blankAfter'
  }
  return $scenario -ne 'blankBefore'
}
function Start-Sleep {}
"""

CHECKS = r"""
$request=[pscustomobject]@{mode="mainTray";operation="verifiedPark";ticket=("a"*32);background=$true}
foreach ($scenario in @("normal","alreadyMinimized","hidden","race","blankBefore","blankAfter","denied")) {
  [WeChatScreen]::hidden=$scenario -eq 'hidden'
  [WeChatScreen]::iconic=$scenario -eq 'alreadyMinimized'
  [WeChatScreen]::denied=$scenario -eq 'denied'
  [WeChatScreen]::changed=$false
  [WeChatScreen]::moves=0
  [WeChatScreen]::checks=0
  [ChatBinding]::parked=0
  $ok=$false
  try {
    $r=Invoke-MainTray | ConvertFrom-Json
    $ok=$r.hwnd -eq 12 -and $r.pid -eq 34
  } catch {
    if ($scenario -in @('normal','alreadyMinimized')) {throw}
    if ($_.Exception.Message -notmatch "未找到|状态|未隐藏|变化|minimized|未最小化|正在前台") {throw}
  }
  $pass=$scenario -in @('normal','alreadyMinimized')
  if ($ok -ne $pass -or [ChatBinding]::parked -ne [int]$pass) {throw "unexpected button change: $scenario"}
  if ([WeChatScreen]::moves -ne [int]($scenario -in @('normal','race','blankAfter'))) {throw "unexpected minimize: $scenario"}
  if ([WeChatScreen]::checks -ne @{normal=2;alreadyMinimized=1;hidden=0;race=2;blankAfter=2;blankBefore=1;denied=1}[$scenario]) {throw "unexpected checks: $scenario"}
  "PASS $scenario"
}
"""


def part(name, start, end):
    text = (agent.RESOURCES/name).read_text(encoding="utf-8-sig")
    return text[text.index(start):text.index(end,text.index(start))]


def run():
    code = DEFS + part("wechat_background.ps1","function Assert-Background","function Get-PageFrame")
    code += part("wechat_background.ps1","function Test-MinimizedPage","function Test-ControlRoute")
    code += part("wechat_link.ps1","function Confirm-TrayPage","function Invoke-LinkCommand")
    code = code.replace("[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()", "$true") + CHECKS
    assert "DllImport" not in code and "Get-Process" not in code
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp)/"verify.ps1"
        test.write_text(code,encoding="utf-8-sig")
        run=subprocess.run([str(agent.POWERSHELL),"-NoProfile","-NonInteractive","-File",str(test)],
                       capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
        output=run.stdout.decode('utf-8','replace')
        print(output)
        assert run.returncode==0 and output.count('PASS')==7,run.stderr.decode('utf-8','replace')


if __name__=="__main__":
    run()
