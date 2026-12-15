$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase

function Find-Controls($Root, $Property, [string]$Value, $Scope = 'Descendants') {
    $condition = [System.Windows.Automation.PropertyCondition]::new($Property, $Value)
    foreach ($control in $Root.FindAll([System.Windows.Automation.TreeScope]$Scope, $condition)) {
        if (-not $control.Current.IsOffscreen) { $control }
    }
}

function Get-EditText($Edit) {
    $pattern = $null
    if ($Edit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
        return $pattern.Current.Value
    }
    if ($Edit.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$pattern)) {
        return $pattern.DocumentRange.GetText(-1).TrimEnd("`r", "`n")
    }
    throw '无法读取微信输入框。'
}

function Set-EditText($Edit, [string]$Text) {
    $pattern = $null
    if (-not $Edit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern) -or
        $pattern.Current.IsReadOnly) {
        throw '当前微信输入框不支持通过 UI Automation 设置文字。'
    }
    $Edit.SetFocus()
    $pattern.SetValue($Text)
}

function Click-VerifiedControl($Control, $Window) {
    if (-not ('WeChatDesktopInput' -as [type])) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class WeChatDesktopInput {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, int x, int y, uint data, UIntPtr extra);
}
'@
    }
    $Window.SetFocus()
    $xy = $Control.GetClickablePoint()
    $x = [int][Math]::Round($xy.X)
    $y = [int][Math]::Round($xy.Y)
    $atPoint = [System.Windows.Automation.AutomationElement]::FromPoint([System.Windows.Point]::new($x, $y))
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    while ($null -ne $atPoint -and -not $atPoint.Equals($Control) -and -not $atPoint.Equals($Window)) {
        $atPoint = $walker.GetParent($atPoint)
    }
    if ($null -eq $atPoint -or -not $atPoint.Equals($Control) -or
        [WeChatDesktopInput]::GetForegroundWindow() -ne [IntPtr]$Window.Current.NativeWindowHandle) {
        throw '微信窗口或目标控件被遮挡。'
    }
    if (-not [WeChatDesktopInput]::SetCursorPos($x, $y)) { throw '当前桌面不可交互。' }
    [WeChatDesktopInput]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
    [WeChatDesktopInput]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
}

function Get-VerifiedComposer($Window, [string]$Target) {
    $id = [System.Windows.Automation.AutomationElement]::AutomationIdProperty
    $titleId = 'content_view.top_content_view.title_h_view.left_v_view.left_content_v_view.left_ui_.big_title_line_h_view.current_chat_name_label'
    $titles = @(Find-Controls $Window $id $titleId)
    if ($titles.Count -ne 1 -or
        $titles[0].Current.Name -cnotmatch ('^' + [regex]::Escape($Target) + '(?:\s*[(（]\d+[)）])?$')) {
        throw '聊天标题与目标名称不一致，或微信未提供可验证的标题。'
    }
    $composers = @(Find-Controls $Window $id 'chat_input_field')
    if ($composers.Count -ne 1) { throw '找不到唯一的微信聊天输入框。' }
    $composers[0]
}

$sendAttempted = $false
try {
    $request = [Console]::ReadLine() | ConvertFrom-Json
    $automation = [System.Windows.Automation.AutomationElement]
    $root = $automation::RootElement
    $wechatPids = @(Get-Process -Name Weixin -ErrorAction SilentlyContinue | ForEach-Object Id)
    $windows = @(Find-Controls $root $automation::ClassNameProperty 'mmui::MainWindow' 'Children' |
        Where-Object { $_.Current.ProcessId -in $wechatPids })
    if ($windows.Count -ne 1) {
        '找不到唯一的微信主窗口。请打开 Windows 电脑版微信，登录并保留主窗口。'
        exit 2
    }
    $window = $windows[0]
    $searchNames = @('搜索', '搜尋', 'Search')
    $search = @(Find-Controls $window $automation::ClassNameProperty 'mmui::XValidatorTextEdit' |
        Where-Object { $_.Current.Name -cin $searchNames })
    if ($search.Count -ne 1) {
        '微信主窗口已打开，但当前微信没有提供可唯一识别的搜索控件。'
        exit 2
    }
    if ($request.mode -eq 'probe') {
        '检测到微信主窗口和搜索框。'
        exit 0
    }

    $window.SetFocus()
    Set-EditText $search[0] $request.target
    $results = @()
    for ($attempt = 0; $attempt -lt 8; $attempt++) {
        Start-Sleep -Milliseconds 350
        $results = @(Find-Controls $window $automation::AutomationIdProperty 'search_list')
        if ($results.Count -eq 1) { break }
    }
    if ($results.Count -gt 1) { throw '微信显示多个搜索列表，请关闭多余窗口后再核对。' }
    $matches = @()
    if ($results.Count -eq 1) {
        for ($attempt = 0; $attempt -lt 4; $attempt++) {
            Start-Sleep -Milliseconds 400
            $matches = @(Find-Controls $results[0] $automation::NameProperty $request.target |
                Where-Object { $_.Current.ClassName -eq 'mmui::SearchContentCellView' })
            if ($matches.Count -gt 0) { break }
        }
    }
    if ($matches.Count -gt 1) { throw '找到多个同名会话，请先设置唯一备注或群名。' }
    if ($matches.Count -eq 0) {
        # Switch to OCR only before opening a result or touching a composer.
        if ((Get-EditText $search[0]) -ceq $request.target) {
            Set-EditText $search[0] ''
            Start-Sleep -Milliseconds 200
            if ($search[0].Current.HasKeyboardFocus) {
                Add-Type -AssemblyName System.Windows.Forms
                [System.Windows.Forms.SendKeys]::SendWait('{ESC}')
            }
        }
        '微信控件未返回匹配结果，改用屏幕识别核对。'
        exit 2
    }
    Click-VerifiedControl $matches[0] $window
    Start-Sleep -Milliseconds 600
    $composer = Get-VerifiedComposer $window $request.target
    if ($request.mode -eq 'check') {
        '已核对微信聊天标题和输入框。'
        exit 0
    }
    if ($request.mode -ne 'send' -or [string]::IsNullOrWhiteSpace($request.message)) { throw '发送参数无效。' }
    if ((Get-EditText $composer).Length -ne 0) { throw '目标会话已有草稿。' }
    Set-EditText $composer $request.message
    Start-Sleep -Milliseconds 300
    $composer = Get-VerifiedComposer $window $request.target
    $normalized = $request.message.Replace("`r`n", "`n")
    if ((Get-EditText $composer).Replace("`r`n", "`n") -cne $normalized) { throw '微信输入框的内容与待发送正文不一致。' }

    $buttonNames = @('发送(S)', '发送', '傳送', 'Send', 'Send(S)')
    $buttons = @(foreach ($name in $buttonNames) {
        Find-Controls $window $automation::NameProperty $name | Where-Object {
            $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and $_.Current.IsEnabled
        }
    })
    if ($buttons.Count -ne 1) { throw '无法确认唯一的微信发送按钮，正文仍在输入框。' }
    $null = Get-VerifiedComposer $window $request.target
    $sendAttempted = $true
    $invoke = $null
    if ($buttons[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invoke)) {
        $invoke.Invoke()
    } else {
        Click-VerifiedControl $buttons[0] $window
    }
    for ($attempt = 0; $attempt -lt 8; $attempt++) {
        Start-Sleep -Milliseconds 350
        $composer = Get-VerifiedComposer $window $request.target
        if ((Get-EditText $composer).Length -eq 0) {
            '已提交给微信客户端。'
            exit 0
        }
    }
    throw '已点击发送，但微信输入框未清空，请在会话中核对。'
} catch {
    $_.Exception.Message
    if ($sendAttempted) { exit 4 }
    exit 3
}
