# Window-local backend. Never fall back to physical keyboard, mouse or clipboard input.
function Assert-Background {
    if (-not [WeChatScreen]::Background($handle,$windows[0].Id)) {
        throw '微信正在前台使用或窗口状态已变化。请在其他应用中继续工作，稍后再试。'
    }
    $nowRect=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::GetWindowRect($handle,[ref]$nowRect) -or
        $nowRect.Left -ne $rect.Left -or $nowRect.Right -ne $rect.Right -or
        $nowRect.Top -ne $rect.Top -or $nowRect.Bottom -ne $rect.Bottom) {
        throw '微信窗口位置已变化，已停止后台操作。'
    }
}

function Click-Local([int]$X,[int]$Y,[IntPtr]$Window=$handle) {
    Assert-Background
    if (-not [WeChatScreen]::LocalClick($Window,$windows[0].Id,($rect.Left+[int]($X*$scale)),($rect.Top+[int]($Y*$scale)))) {
        throw '微信没有接收后台操作。'
    }
}

function Test-SendButton {
    $image=[Drawing.Bitmap]::new(($rect.Right-$rect.Left),($rect.Bottom-$rect.Top))
    $graphics=[Drawing.Graphics]::FromImage($image)
    try {
        $dc=$graphics.GetHdc()
        try { $ok=[WeChatScreen]::PrintWindow($handle,$dc,2) } finally { $graphics.ReleaseHdc($dc) }
        if (-not $ok) { throw '后台无法读取微信发送按钮。' }
        return [WeChatScreen]::GreenButton($image,$scale)
    } finally { $graphics.Dispose(); $image.Dispose() }
}

function Read-LocalDraft([int]$Zoom=2) {
    $rows=@(Read-Zone 259 ($height-163) ($width-289) 94 -Zoom $Zoom -Gain 1 -Bias 0)
    return (($rows | ForEach-Object { $_.Text }) -join ' ')
}

function Test-LocalDraft([string]$Expected) {
    foreach ($zoom in @(2,3,4)) {
        if ((Read-LocalDraft $zoom) -ceq $Expected) { return $true }
    }
    return $false
}

function Find-Recent([string]$Target) {
    $found=@()
    foreach ($span in @(102,86,121)) {
        $rows=@(Read-Zone 123 76 $span ($height-95))
        foreach ($row in $rows) {
            # Only try a truncated name for the built-in file assistant. Always verify the full title.
            if ($row.X -gt 140 -or ($row.Text -cne $Target -and
                -not ($Target -ceq '文件传输助手' -and $row.Text -cmatch '^文件传(?:输助?)?[.…\s]*$'))) { continue }
            if (-not @($found | Where-Object { [Math]::Abs($_.Y-$row.Y) -lt 6 }).Count) { $found+=$row }
        }
    }
    return $found
}

function Read-LocalPanel([IntPtr]$Window,[int]$W,[int]$H) {
    $handle=$Window
    $rect=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::GetWindowRect($handle,[ref]$rect)) { throw '成员列表已关闭。' }
    Read-Zone 36 0 ($W-38) $H
}

function Write-Local([string]$Value) {
    Assert-Background
    if (-not [WeChatScreen]::LocalText($handle,$windows[0].Id,$Value)) {
        throw '微信未接收完整内容，请检查会话草稿。'
    }
    Start-Sleep -Milliseconds 400
}

function Select-LocalMember([string]$Member) {
    $previous=[WeChatScreen]::VisibleWindows($windows[0].Id)
    Write-Local '@'
    Write-Local ($Member -split '\s+')[0]
    $panels=@(Get-MentionPanel $previous)
    if ($panels.Count -ne 1) { throw '后台无法确认唯一的群成员选择框，请检查群聊草稿。' }
    $panel=$panels[0]
    $candidate=Get-MentionCandidate $panel $Member
    $destination=if ($panel.Window -eq [IntPtr]::Zero) { $handle } else { $panel.Window }
    Click-Local $candidate.X $candidate.Y $destination
    Start-Sleep -Milliseconds 400
    if (@(Get-MentionPanel $previous).Count -or -not (Test-LocalDraft ('@'+$Member))) {
        throw '未能在后台确认微信已插入群成员提醒，请检查草稿。'
    }
}

function Submit-LocalMessage([string]$Target,[string]$Expected) {
    Assert-Background
    # Hide the blinking caret before OCR. On short Chinese words it merges with the last glyph.
    if (-not [WeChatScreen]::LocalTyping($handle,$windows[0].Id,$false)) { throw '微信窗口已变化。' }
    Start-Sleep -Milliseconds 180
    Confirm-Chat $Target
    if (-not (Test-SendButton)) { throw '微信发送按钮未就绪，未点击发送。' }
    $last=Get-OutgoingBubble
    if (-not (Test-LocalDraft $Expected)) {
        throw '无法在后台精确核对消息正文，已保留草稿，未点击发送。'
    }
    Confirm-Chat $Target
    Assert-Background
    if (-not [WeChatScreen]::LocalTyping($handle,$windows[0].Id,$true)) { throw '微信窗口已变化。' }
    $script:sendAttempted=$true
    Click-Local ($width-60) ($height-43)
    Start-Sleep -Milliseconds 1600
    Confirm-Chat $Target
    if ((Test-SendButton) -or (Read-LocalDraft)) {
        throw '已操作微信发送按钮，输入区仍有内容。请在会话中核对，避免重复发送。'
    }
    $latest=Get-OutgoingBubble
    if ($latest -and $latest -cne $last -and $latest -ceq ($Expected -replace '\s','')) {
        '后台已发送，已核对微信中的新消息气泡。'
        exit 5
    }
    '已在后台提交给微信，请在会话中核对最新气泡。'
    exit 0
}

function Invoke-Background {
    if (-not [WeChatScreen]::Background($handle,$windows[0].Id)) {
        '微信正在前台使用。切到其他应用即可继续工作，后台不会接管微信。'
        exit 2
    }
    $target=[string]$request.target
    if ([string]::IsNullOrWhiteSpace($target)) { throw '请填写会话全名。' }
    $recent=@(Find-Recent $target)
    if ($recent.Count -gt 1) { throw '最近会话有多个同名结果，请设置唯一备注。' }
    $current=$true
    try { Confirm-Chat $target } catch { $current=$false }
    if (-not $current) {
        if ($recent.Count -ne 1) {
            '后台未找到可核对的会话。请打开或置顶目标会话后切回其他应用。'
            exit 2
        }
        Click-Local $recent[0].X $recent[0].Y
        Start-Sleep -Milliseconds 550
    }
    Assert-Background
    Confirm-Chat $target
    if ($request.mention) {
        $group='^'+[regex]::Escape($target)+'\s*[(（]\d+[)）]$'
        if (@(Read-Zone 250 33 340 45 | Where-Object { $_.Text -cmatch $group }).Count -ne 1) {
            throw '后台不能核对群聊名称和人数，未填写消息。'
        }
    }
    if ($request.mode -eq 'check') { '已在后台核对完整会话标题。'; exit 0 }
    if ($request.mode -ne 'send' -or [string]::IsNullOrWhiteSpace($request.message) -or
        $request.message -match '[\x00-\x1f]') { throw '后台仅支持单行纯文本。' }
    $existing=(Test-SendButton) -or (Read-LocalDraft)
    if ($existing -and (-not $request.allowIdenticalDraft -or $request.mention -or
        (Read-LocalDraft 3) -cne $request.message -or (Read-LocalDraft 4) -cne $request.message)) {
        throw '已有草稿，已保留。请先在微信中处理草稿。'
    }
    $composeY=$height-163
    Assert-Background
    if (-not [WeChatScreen]::LocalTyping($handle,$windows[0].Id,$true)) { throw '无法在后台填写消息。' }
    try {
        Start-Sleep -Milliseconds 130
        if ($existing) {
            Submit-LocalMessage $target $request.message
            throw '未能核对已有草稿。'
        }
        Click-Local 277 ($height-139)
        Start-Sleep -Milliseconds 220
        Confirm-Chat $target
        if ((Test-SendButton) -or (Read-LocalDraft)) { throw '微信输入区已有内容，未写入消息。' }
        $prefix=''
        if ($request.mention) {
            Select-LocalMember $request.mention
            $prefix='@'+$request.mention+' '
        }
        Confirm-Chat $target
        Write-Local $request.message
        Submit-LocalMessage $target ($prefix+$request.message)
    } finally {
        $null=[WeChatScreen]::LocalTyping($handle,$windows[0].Id,$false)
    }
}
