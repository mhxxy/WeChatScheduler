# Window-local backend. Never fall back to physical keyboard, mouse or clipboard input.
function Assert-Background {
    if ($request.manualMain -and (-not [WeChatScreen]::IsWindowVisible($handle) -or
        [WeChatScreen]::IsIconic($handle) -or -not [ChatBinding]::MainWindow($handle,$windows[0].Id))) {
        throw '主窗口状态已改变，已停止本次操作。'
    }
    if (-not [WeChatScreen]::Background($handle,$windows[0].Id)) {
        throw '微信正在前台使用或窗口状态已变化。请在其他应用中继续工作，稍后再试。'
    }
    $nowRect=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::FrameRect($handle,[ref]$nowRect) -or
        $nowRect.Left -ne $rect.Left -or $nowRect.Right -ne $rect.Right -or
        $nowRect.Top -ne $rect.Top -or $nowRect.Bottom -ne $rect.Bottom) {
        throw '微信窗口位置已变化，已停止后台操作。'
    }
}

function Get-PageFrame {
    $frame=[Drawing.Bitmap]::new(($rect.Right-$rect.Left),($rect.Bottom-$rect.Top),[Drawing.Imaging.PixelFormat]::Format32bppRgb)
    $g=[Drawing.Graphics]::FromImage($frame)
    try {
        $dc=$g.GetHdc()
        try { $ok=[WeChatScreen]::PrintWindow($handle,$dc,2) } finally { $g.ReleaseHdc($dc) }
        if (-not $ok) { throw '窗口未返回画面。' }
        return $frame
    } catch { $frame.Dispose(); throw } finally { $g.Dispose() }
}

function Test-PageMarkers($Frame) {
    # Windows OCR can split 搜 into its two radicals. This exception applies
    # only to the search hint in its fixed zone, never to a recipient or draft.
    $searchPattern='^(?:Q\s*)?(?:搜索|扌叟索|搜尋|Search)$'
    foreach ($cfg in @(@(2,3.2,-2,37,38),@(3,1,0,37,38),@(4,1,0,37,38),@(3,1.5,-0.5,18,52))) {
        $hits=@(Read-Zone 67 $cfg[3] 136 $cfg[4] -Zoom $cfg[0] -Gain $cfg[1] -Bias $cfg[2] -Frame $Frame |
            Where-Object { $_.Text -cmatch $searchPattern })
        if ($hits.Count -eq 1) { return $true }
    }
    # A blank search hint alone does not invalidate a conversation. Accept
    # a stable chat header together with the send label, never a title alone.
    $button=@(Read-Zone ($width-115) ($height-68) 110 55 -Zoom 3 -Gain 1 -Bias 0 -Frame $Frame |
        Where-Object { ($_.Text -replace '\s','') -cmatch '^(?:发送|傳送|Send)(?:\(S\))?$' })
    if ($button.Count -ne 1) { return $false }
    $first=Get-CurrentTitle -AllowGroup
    $second=Get-CurrentTitle -AllowGroup
    return ($first.titleKey -ceq $second.titleKey -and $first.target -ceq $second.target)
}

function Test-BackgroundPage {
    $script:pageStats=@{frames=0;detail=0;errors=0}
    # Prefer a fresh WM_PRINT. A full-content frame can retain the previous
    # button and composer after the off-screen form has already repainted.
    foreach ($flags in @(0,2)) {
        Assert-Background
        [WeChatScreen]::CaptureFlags=$flags
        $frame=$null
        try {
            $frame=Get-PageFrame
            $script:pageStats.frames++
            if (-not [WeChatScreen]::HasDetail($frame)) { continue }
            $script:pageStats.detail++
            if (Test-PageMarkers $frame) { Assert-Background; return $true }
        } catch {
            if ($frame) { $script:pageStats.errors++ }
            Assert-Background
        } finally { if ($frame) { $frame.Dispose() } }
    }
    return $false
}

function Get-PageFailure([switch]$Readable) {
    $state=if (-not [WeChatScreen]::IsWindowVisible($handle)) { '微信已隐藏到托盘' }
        elseif ([WeChatScreen]::IsIconic($handle)) { '微信已最小化' } else { '微信窗口在后台' }
    $reason=if ($Readable) { '能识别聊天页' }
        elseif (-not $script:pageStats.frames) { '窗口未返回画面' }
        elseif (-not $script:pageStats.detail) { '只读到空白画面' }
        elseif ($script:pageStats.errors -ge $script:pageStats.detail) { '读取到画面，文字或标题核对失败' }
        else { '有画面，但未识别到聊天页' }
    return "$state，$reason。"
}

function Get-PageHelp {
    if (-not [WeChatScreen]::IsWindowVisible($handle)) {
        return ' 请在顶部「托盘会话」绑定对应的独立聊天。仅检测到微信进程无法核对消息。'
    }
    if ([WeChatScreen]::IsIconic($handle)) {
        return ' 可在顶部「托盘会话」单独绑定需要托管的聊天。'
    }
    if (-not $script:pageStats.detail) {
        return ' 若窗口是灰色，请手动打开微信，看到聊天后切回助手，点「主窗口自检」。'
    }
    return ''
}

# This is a user-requested diagnostic. It neither opens a window from
# the tray nor submits any work. Rebind geometry only for this read-only test.
function Test-MinimizedPage([bool]$Readable,[switch]$ForTray) {
    Assert-Background
    $explicit=if ($ForTray) {
        $request.mode -eq 'mainTray' -and $request.operation -eq 'verifiedPark'
    } else {
        $request.mode -eq 'inspect' -and $request.minimize
    }
    if (-not $explicit -or -not $request.background) {
        throw '请在电脑端选择「最小化自检」。'
    }
    if (-not [WeChatScreen]::IsWindowVisible($handle) -or [WeChatScreen]::IsIconic($handle)) {
        if ($ForTray -and $Readable -and [WeChatScreen]::IsWindowVisible($handle) -and [WeChatScreen]::IsIconic($handle)) { return $true }
        Get-PassiveReport $Readable
        return
    }
    if (-not $Readable) {
        '未最小化。'+(Get-PassiveReport $false)
        return
    }
    $ownerId=$windows[0].Id
    if (-not [WeChatScreen]::MinimizeForTest($handle,$ownerId)) {
        '已识别聊天页，未最小化。请检查桌面是否解锁、前台窗口是否稳定，以及微信是否置顶或有弹窗。'
        return
    }
    for ($i=0; $i -lt 15; $i++) {
        Start-Sleep -Milliseconds 80
        if ([WeChatScreen]::IsIconic($handle) -or -not [WeChatScreen]::IsWindowVisible($handle)) { break }
    }
    Start-Sleep -Milliseconds 450
    if (-not [WeChatScreen]::IsIconic($handle) -or -not [WeChatScreen]::IsWindowVisible($handle) -or
        -not [WeChatScreen]::BindPassive($handle,$ownerId)) {
        '微信未保持在任务栏最小化状态。请检查窗口后再点「后台自检」。'
        return
    }
    $rect=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::FrameRect($handle,[ref]$rect)) { throw '无法核对最小化后的窗口。' }
    $scale=[WeChatScreen]::GetDpiForWindow($handle)/96.0
    if ($scale -le 0) { throw '无法核对最小化后的显示比例。' }
    $width=[int](($rect.Right-$rect.Left)/$scale)
    $height=[int](($rect.Bottom-$rect.Top)/$scale)
    $after=Test-BackgroundPage
    if ($ForTray -and $after) { Assert-Background; return $true }
    Get-PassiveReport $after
}

# The UI Automation route is restricted to the exact current chat. It never
# selects another conversation, sets focus, or downgrades a bound title.
function Test-ControlRoute($Task) {
    if (-not $Task.background -or $Task.titleKey -or $Task.mention -or $Task.autoKind) { return $false }
    if ($Task.mode -eq 'current') { return ($Task.allowControls -and -not $Task.target) }
    return (-not [string]::IsNullOrWhiteSpace($Task.target) -and
        ($Task.mode -in @('check','send') -or ($Task.mode -eq 'lookup' -and $Task.allowControls)))
}

function Find-ChatControls($Root, $Property, $Value) {
    $filter=[System.Windows.Automation.PropertyCondition]::new($Property,$Value)
    foreach ($item in $Root.FindAll([System.Windows.Automation.TreeScope]::Descendants,$filter)) {
        if ($item.Current.ProcessId -eq $windows[0].Id) { $item }
    }
}

function Get-ChatParts($Root) {
    # Qt versions vary the prefix of AutomationId. Cache only identifiers,
    # never message text. Reject ambiguous matches across different prefixes.
    $ui=[System.Windows.Automation.AutomationElement]
    $cache=[System.Windows.Automation.CacheRequest]::new()
    $cache.Add($ui::AutomationIdProperty)
    $cache.Add($ui::ProcessIdProperty)
    $cache.Add($ui::ClassNameProperty)
    $cache.Add($ui::ControlTypeProperty)
    $titles=@();$fields=@()
    $scope=$cache.Activate()
    try {
        $nodes=$Root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($node in $nodes) {
            if ($node.Cached.ProcessId -ne $windows[0].Id) { continue }
            $id=$node.Cached.AutomationId
            if ($id -cmatch '(^|\.)current_chat_name_label$') { $titles+=$node }
            elseif ($id -cmatch '(^|\.)chat_input_field$' -or
                ($node.Cached.ClassName -ceq 'mmui::ChatInputField' -and
                 $node.Cached.ControlType -eq [System.Windows.Automation.ControlType]::Edit)) { $fields+=$node }
        }
    } finally { $scope.Dispose() }
    return @{titles=$titles;fields=$fields}
}

function Get-PassiveReport([bool]$Readable) {
    Assert-Background
    $report=Get-PageFailure -Readable:$Readable
    $hasControls=$false
    try {
        $root=[System.Windows.Automation.AutomationElement]::FromHandle($handle)
        if (-not $root -or $root.Current.ProcessId -ne $windows[0].Id -or
            [IntPtr]$root.Current.NativeWindowHandle -ne $handle) {throw 'root'}
        $parts=Get-ChatParts $root
        $report+=" 识别到标题 $($parts.titles.Count) 个、输入框 $($parts.fields.Count) 个。"
        $hasControls=($root.Current.IsEnabled -and $parts.titles.Count -eq 1 -and
            $parts.fields.Count -eq 1 -and $parts.fields[0].Current.IsEnabled)
        if (-not $root.Current.IsEnabled) { $report+=' 微信窗口已禁用，请检查是否有弹窗。' }
        elseif ($parts.fields.Count -eq 1 -and -not $parts.fields[0].Current.IsEnabled) { $report+=' 输入框已禁用。' }
    } catch { $report+=' 无法读取微信控件。' }
    Assert-Background
    if ($Readable) { $report+=' 可继续核对目标会话。' }
    elseif ($hasControls) { $report+=' 可按当前会话全名尝试「核对会话」。' }
    elseif (-not [WeChatScreen]::IsWindowVisible($handle) -or [WeChatScreen]::IsIconic($handle) -or
            -not $script:pageStats.detail) {
        $report+=Get-PageHelp
    } else { $report+=' 请确认微信处于聊天页并关闭资料卡或弹窗，再自检。' }
    return $report
}

function Get-ChatControls([string]$Target,[switch]$Preview) {
    Assert-Background
    # Don't create a managed AutomationElement or pattern in the submitting
    # process. Its default focus policy can persist even for a second client.
    if ($request.mode -eq 'send') { return Get-QuietChat $Target }
    $ui=[System.Windows.Automation.AutomationElement]
    $root=$ui::FromHandle($handle)
    if (-not $root -or $root.Current.ProcessId -ne $windows[0].Id -or
        [IntPtr]$root.Current.NativeWindowHandle -ne $handle) {
        throw '无法核对后台控件所属的微信窗口。'
    }
    if (-not $root.Current.IsEnabled) { throw '微信窗口当前不可操作，可能有待处理的对话框。' }
    # A Qt host may expose a native root above the mmui conversation. Require
    # the same process and HWND, then verify the chat-specific descendants.
    if ($root.Current.ClassName -cne 'mmui::MainWindow' -and
        $root.Current.ClassName -cnotmatch '^Qt[0-9A-Za-z_]*QWindowIcon$') {
        throw '微信没有提供支持的聊天窗口类型。'
    }
    $parts=Get-ChatParts $root
    $titles=$parts.titles
    $fields=$parts.fields
    if ($titles.Count -ne 1 -or $fields.Count -ne 1) {
        throw "识别到标题 $($titles.Count) 个、输入框 $($fields.Count) 个，无法唯一核对。"
    }
    if (-not $fields[0].Current.IsEnabled) { throw '已找到聊天标题，但微信输入框已禁用。' }
    $actual=$titles[0].Current.Name
    if ([string]::IsNullOrWhiteSpace($actual) -or $actual -match '…|\.\.\.|[\x00-\x1f]') {
        throw '当前聊天标题不完整。'
    }
    $readCurrent=($request.mode -eq 'current' -and $request.allowControls -and -not $Target -and -not $request.titleKey)
    if (-not $readCurrent -and -not [string]::Equals($actual,$Target,[StringComparison]::Ordinal) -and
        -not ($Preview -and $request.mode -eq 'lookup' -and $request.allowControls -and
            $Target.Length -ge 2 -and $actual.Contains($Target))) {
        throw '后台控件只支持当前会话的完整标题，名称未匹配。'
    }
    $value=$null
    if (-not $fields[0].TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$value) -or
        $value.Current.IsReadOnly) { throw '微信未提供可核对的后台输入框。' }
    $buttons=@(Find-ChatControls $root $ui::ControlTypeProperty ([System.Windows.Automation.ControlType]::Button) |
        Where-Object { $_.Current.Name -cin @('发送(S)','发送','傳送','Send','Send(S)') })
    $invoke=$null
    if ($buttons.Count -ne 1 -or
        -not $buttons[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$invoke)) {
        throw '微信未提供唯一的后台发送按钮。'
    }
    Assert-Background
    if (-not [string]::Equals($actual,$titles[0].Current.Name,[StringComparison]::Ordinal)) {
        throw '核对期间聊天标题变化。'
    }
    $fieldId=$fields[0].GetRuntimeId()
    $buttonId=$buttons[0].GetRuntimeId()
    [pscustomobject]@{name=$actual;
        identity=($titles[0].GetRuntimeId() -join '.')+'/'+($fieldId -join '.')+'/'+($buttonId -join '.')}
}

function Confirm-ChatControls($Initial) {
    $expected=if ($request.mode -in @('lookup','current')) { $Initial.name } else { $request.target }
    $fresh=if ($request.link) { Get-LinkControls $request.link } else { Get-ChatControls $expected }
    if ($Initial.identity -cne $fresh.identity -or -not $fresh.identity -or
        ($request.link -and $Initial.label -cne $fresh.label) -or
        -not [string]::Equals($fresh.name,$expected,[StringComparison]::Ordinal)) {
        throw '会话或输入框已变化，已停止操作。'
    }
    return $fresh
}

function Get-QuietChat([string]$Target) {
    try {
        if (-not $script:quiet) {
            if (-not ('QuietControls' -as [type])) {
                Add-Type -Path (Join-Path $PSScriptRoot 'QuietControls.cs')
            }
            $script:quiet=[QuietControls]::new($handle,$windows[0].Id)
        }
        $script:quiet.Read()
    } catch {
        throw '无法唯一核对聊天控件。'
    }
    if (-not [string]::Equals($script:quiet.Name,$Target,[StringComparison]::Ordinal) -or
        $Target -match '…|\.\.\.|[\x00-\x1f]') { throw '当前会话的完整标题不匹配。' }
    Assert-Background
    [pscustomobject]@{name=$script:quiet.Name;identity=$script:quiet.Identity;
        draft=$script:quiet.Draft;enabled=$script:quiet.Enabled;actions=$script:quiet}
}

function Invoke-ControlRoute($Initial) {
    if (-not (Test-ControlRoute $request)) { throw '此任务需要核对聊天画面。' }
    if ($request.link -and ($request.mode -ne 'send' -or -not $request.link.proof -or
            $request.target -cne $request.link.target -or -not $requireParked)) {
        throw '未确认独立会话，已停止。'
    }
    $chat=Confirm-ChatControls $Initial
    if ($request.mode -in @('lookup','current')) {
        return (@{target=$chat.name;controls=$true} | ConvertTo-Json -Compress)
    }
    if ($request.mode -eq 'check') { return '已通过后台控件核对当前会话全名、输入框和发送按钮。' }
    $message=$request.message
    if ([string]::IsNullOrWhiteSpace($message) -or $message -match '[\x00-\x1f]') { throw '仅支持单行纯文本。' }
    $draft=$chat.draft
    if ($null -eq $draft -or $draft.Length -ne 0 -or $chat.enabled) {
        throw '输入框已有草稿或状态不明确，已保留原内容。'
    }
    if ($request.link) { Assert-LinkIdentity $request.link } else { Assert-Background }
    try { $chat.actions.SetValue($message) }
    catch { throw '后台写入未完成，未提交，请检查微信草稿。' }
    Start-Sleep -Milliseconds 250
    try { Assert-Background } catch { throw '写入时微信窗口状态发生变化，未提交，请检查微信草稿。' }
    $chat=Confirm-ChatControls $Initial
    if (-not $chat.enabled -or
        -not [string]::Equals($chat.draft,$message,[StringComparison]::Ordinal)) {
        throw '后台正文或按钮未通过核对，未提交，请检查草稿。'
    }
    if ($request.link) { Assert-LinkIdentity $request.link } else { Assert-Background }
    $script:sendAttempted=$true
    $chat.actions.Invoke()
    for ($i=0;$i -lt 6;$i++) {
        Start-Sleep -Milliseconds 250
        $chat=Confirm-ChatControls $Initial
        if ([string]::Equals($chat.draft,'',[StringComparison]::Ordinal)) {
            return '已通过后台控件提交，输入框已清空。未核对消息气泡，请勿重复发送。'
        }
    }
    throw '已调用发送按钮，无法确认提交结果，请检查会话，避免重复。'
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
        if ($request.link) { return (Get-LinkButton $image).enabled }
        return [WeChatScreen]::GreenButton($image,$scale)
    } finally { $graphics.Dispose(); $image.Dispose() }
}

function Read-LocalDraft([int]$Zoom=2) {
    $left=if ($request.link) { 8 } else { 259 }
    $rows=@(Read-Zone $left ($height-163) ($width-$left-30) 94 -Zoom $Zoom -Gain 1 -Bias 0)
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
    if ($request.autoKind) { Assert-Incoming }
    $sendX=$width-60; $sendY=$height-43
    if ($request.link) {
        Assert-LinkIdentity $request.link
        $frame=Get-PageFrame
        try { $button=Get-LinkButton $frame } finally { $frame.Dispose() }
        if (-not $button.enabled) { throw '独立聊天的发送按钮未启用，未点击。' }
        $sendX=$button.x; $sendY=$button.y
        Assert-LinkIdentity $request.link
    }
    if (-not [WeChatScreen]::LocalTyping($handle,$windows[0].Id,$true)) { throw '微信窗口已变化。' }
    $script:sendAttempted=$true
    Click-Local $sendX $sendY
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

function Get-MatchName([string]$Value) {
    return ($Value.Normalize([Text.NormalizationForm]::FormKC).ToLowerInvariant() -replace '[^\p{L}\p{Nd}]','')
}

function Read-RecentNames([Drawing.Bitmap]$Frame=$null,[switch]$Extra) {
    # Small names and emoji lose strokes in the high-contrast frame. Vary both
    # the amount of trailing whitespace and the scaling, never the name itself.
    $configs=if ($Extra) {
        @(@(86,2,1.25,-0.25),@(102,3,1.25,-0.25),@(86,3,1,0),
          @(60,2,1.5,-0.5),@(102,4,1,0),@(121,2,1,0),@(72,2,2,-1),@(52,2,1.25,-0.25))
    } else { @(@(121,2,3.2,-2),@(102,2,3.2,-2),@(86,2,3.2,-2)) }
    foreach ($cfg in $configs) {
        if (($height-95)*$cfg[1] -gt 4096) { continue }
        Read-Zone 123 76 $cfg[0] ($height-95) -Zoom $cfg[1] -Gain $cfg[2] -Bias $cfg[3] -Frame $Frame |
            Where-Object { $_.X -le 140 }
    }
}

function Find-PartialChat([string]$Query) {
    $needle=Get-MatchName $Query
    if ($needle.Length -lt 2) { throw '模糊查找至少需要两个汉字、字母或数字。' }
    $found=@()
    foreach ($extra in @($false,$true)) {
        foreach ($row in @(Read-RecentNames -Extra:$extra)) {
            if (-not (Get-MatchName $row.Text).Contains($needle)) { continue }
            if (-not @($found | Where-Object { [Math]::Abs($_.Y-$row.Y) -lt 7 }).Count) { $found+=$row }
        }
    }
    if ($found.Count -gt 1) { throw '多个位置匹配此名称，已停止查找。请补充名称，或打开目标聊天后读取当前标题。' }
    return $found
}

function Get-CurrentTitle([string]$Query='', [switch]$AllowGroup) {
    Assert-Background
    $needle=Get-MatchName $Query
    $configs=@(@(3.2,-2.0,2),@(2,-1,2),@(1,0,2),@(1.6,-0.6,2))
    if ($Query) { $configs=@(@(2,-1,2),@(3.2,-2.0,2),@(1,0,2),@(1.6,-0.6,2)) }
    $configs+=@(@(1,0,3),@(1,0,4))
    $label=''
    foreach ($cfg in $configs) {
        $png=$null
        $rows=@(Read-Zone 250 33 340 45 -Gain $cfg[0] -Bias $cfg[1] -Zoom $cfg[2] -Snapshot ([ref]$png))
        if (-not $png -or $rows.Count -ne 1 -or $rows[0].X -gt 304 -or
            $rows[0].Right -gt 564 -or [string]::IsNullOrWhiteSpace($rows[0].Text) -or
            $rows[0].Text -match '…|\.{3}') { continue }
        $groupPattern='\s*[(（]\s*\d+\s*[)）]\s*$'
        $isGroup=$rows[0].Text -match $groupPattern
        if ($isGroup -and -not $AllowGroup) { throw '当前为群聊，请填写群名或使用模糊查找。' }
        $text=($rows[0].Text -replace $groupPattern,'').Trim()
        if ($Query -and $text -cne $Query -and ($request.titleKey -or -not $needle -or
              -not (Get-MatchName $text).Contains($needle))) { continue }
        $label=$text
        break
    }
    if (-not $label) { throw '无法确认完整聊天标题，请打开目标会话并关闭资料卡后重试。' }
    $sha=[Security.Cryptography.SHA256]::Create()
    try {
        $key=[BitConverter]::ToString($sha.ComputeHash($png)).Replace('-','').ToLowerInvariant()
    } finally { $sha.Dispose() }
    Assert-Background
    if ($isGroup) { $key='g:'+$key }
    [pscustomobject]@{target=$label; titleKey=$key; group=$isGroup; png=[Convert]::ToBase64String($png)}
}

function Resolve-PartialChat([string]$Query) {
    $choices=@(Find-PartialChat $Query)
    $result=$null
    try { $result=Get-CurrentTitle -Query $Query -AllowGroup } catch { Assert-Background }
    if (-not $result) {
        if ($choices.Count -ne 1) { throw '未在当前聊天和可见列表中识别到「'+$Query+'」。请在微信中打开对应聊天，关闭资料卡后切回助手，读取当前标题。' }
        Click-Local $choices[0].X $choices[0].Y
        Start-Sleep -Milliseconds 550
        $result=Get-CurrentTitle -Query $Query -AllowGroup
    }
    $again=Get-CurrentTitle -Query $Query -AllowGroup
    if ($result.titleKey -cne $again.titleKey -or $result.target -cne $again.target) {
        throw '会话标题发生变化，请重新查找。'
    }
    return $result
}

function Invoke-Background {
    if (-not [WeChatScreen]::Background($handle,$windows[0].Id)) {
        '微信正在前台使用。切到其他应用即可继续工作，后台不会接管微信。'
        exit 2
    }
    if ($request.mode -eq 'inbox') {
        Read-Inbox | ConvertTo-Json -Depth 5 -Compress
        exit 0
    }
    if ($request.mode -eq 'lookup') {
        Resolve-PartialChat $request.target | ConvertTo-Json -Compress
        exit 0
    }
    if ($request.mode -eq 'current') {
        $allowGroup=[bool]($request.titleKey -or $request.manualMain)
        $title=Get-CurrentTitle -Query $request.target -AllowGroup:$allowGroup
        $again=Get-CurrentTitle -Query $request.target -AllowGroup:$allowGroup
        if ($title.titleKey -cne $again.titleKey -or $title.target -cne $again.target) {
            throw '会话正在切换，请稍后再读取。'
        }
        if ($request.manualMain) {
            if ($title.target -cne $request.target -or @(Find-Recent $request.target).Count -gt 1) {
                throw '主窗口当前聊天不符或有重名。请在微信主窗口选中唯一的完整名称，再切回助手。'
            }
            $title | Add-Member -NotePropertyMembers @{pid=$windows[0].Id;hwnd=$handle.ToInt64()}
        }
        $title | ConvertTo-Json -Compress
        exit 0
    }
    if ($request.titleKey -and (($request.mention -and $request.titleKey -cnotmatch '^g:') -or $request.titleKey -cnotmatch '^(g:)?[a-f0-9]{64}$')) {
        throw '会话校验信息无效，请重新读取好友聊天标题。'
    }
    $target=[string]$request.target
    if ([string]::IsNullOrWhiteSpace($target)) { throw '请填写会话全名。' }
    if ($request.link) {
        Confirm-Chat $target
    } else {
        $recent=@(Find-Recent $target)
        if ($recent.Count -gt 1) { throw '最近会话有多个同名结果，请设置唯一备注。' }
        $current=$true
        try { Confirm-Chat $target } catch { $current=$false }
        if (-not $current) {
            if ($request.manualMain) { throw '主窗口的聊天已改变，未切换会话，未发送。' }
            if ($request.autoKind) { throw '已切换会话，取消本次自动回复。' }
            if ($request.titleKey -and -not $recent.Count) {
                # A partial name can only navigate. Confirm-Chat still requires the stored title image.
                $name=Get-MatchName $target
                if ($name.Length -ge 3) { $recent=@(Find-PartialChat $name.Substring(0,3)) }
            }
            if ($recent.Count -ne 1) {
                if ($request.titleKey) {
                    '没有找到选取时的完整标题。请打开原会话后切回其他应用。若备注或显示比例已变，请重新读取。'
                } elseif ($target -cmatch '^[a-zA-Z][a-zA-Z0-9_-]{5,19}$|^\+?\d{7,15}$') {
                    '未匹配到聊天标题。若填写的是微信号或手机号，请改填备注，没有备注填昵称。电脑端也可打开聊天后点「读取当前会话」。'
                } else {
                    '后台只核对当前聊天和可见的最近会话。请打开目标聊天，按顶部完整备注、昵称或群名填写。含表情的好友可在电脑端点「读取当前会话」。'
                }
                exit 2
            }
            Click-Local $recent[0].X $recent[0].Y
            Start-Sleep -Milliseconds 550
        }
        Assert-Background
        Confirm-Chat $target
        if ($request.mode -eq 'recheck' -and $request.titleKey) {
            $preview=Get-CurrentTitle -Query $target -AllowGroup
            if ($preview.titleKey -cne $request.titleKey -or $preview.target -cne $target) { throw '标题已变化，请重新查找。' }
            $preview | ConvertTo-Json -Compress
            exit 0
        }
        if ($request.mention) {
            $group='^'+[regex]::Escape($target)+'\s*[(（]\s*\d+\s*[)）]$'
            if (-not $request.titleKey -and @(Read-Zone 250 33 340 45 | Where-Object { $_.Text -cmatch $group }).Count -ne 1) {
                throw '后台不能核对群聊名称和人数，未填写消息。'
            }
        }
    }
    if ($request.mode -eq 'check') { '已在后台核对完整会话标题。'; exit 0 }
    if ($request.autoKind) { Assert-Incoming }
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
        $composeLeft=if ($request.link) { 34 } else { 277 }
        Click-Local $composeLeft ($height-139)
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
