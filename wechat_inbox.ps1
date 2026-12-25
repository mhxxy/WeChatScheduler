# Loaded only for an enabled inbox check or a guarded automatic reply.
function Get-InboxFrame {
    Assert-Background
    $frame=[Drawing.Bitmap]::new(($rect.Right-$rect.Left),($rect.Bottom-$rect.Top))
    $g=[Drawing.Graphics]::FromImage($frame)
    try {
        $dc=$g.GetHdc()
        try { $ok=[WeChatScreen]::PrintWindow($handle,$dc,2) } finally { $g.ReleaseHdc($dc) }
        if (-not $ok) { throw '无法读取微信窗口。' }
        return $frame
    } catch { $frame.Dispose(); throw } finally { $g.Dispose() }
}

function Get-ReplyHash([byte[]]$Bytes) {
    $sha=[Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Test-WatchName([string]$Name,$Watch) {
    if ($Name -ceq $Watch.target) { return $true }
    if (-not $Watch.titleKey) { return $false }
    $prefix=Get-MatchName $Watch.target
    return ($prefix.Length -ge 3 -and (Get-MatchName $Name).StartsWith($prefix.Substring(0,3)))
}

function Assert-ReplyTitle([string]$Target,[string]$Kind,[Drawing.Bitmap]$Frame,[string]$Bound=$request.titleKey) {
    if ($Kind -notin @('friend','group')) { throw '未知的会话类型。' }
    if ($Bound) {
        $title=Get-CurrentTitle -Query $Target -AllowGroup
        if ($title.target -cne $Target -or $title.titleKey -cne $Bound -or $title.group -ne ($Kind -eq 'group')) {
            throw '自动回复会话标题已变化。'
        }
        return
    }
    $pattern='^'+[regex]::Escape($Target)
    if ($Kind -eq 'group') { $pattern+='\s*[(（]\s*\d+\s*[)）]' }
    $titles=@(Read-Zone 250 33 340 45 -Frame $Frame)
    if ($titles.Count -ne 1 -or $titles[0].X -gt 304 -or $titles[0].Right -gt 565 -or
        $titles[0].Text -cnotmatch ($pattern+'$')) { throw '聊天标题或会话类型不匹配。' }
}

function Get-Incoming {
    $frame=Get-InboxFrame
    try {
        if ($request.link -and $request.link.proof) {
            # A blank frame is not a new conversation baseline.
            Assert-LinkIdentity $request.link
            if (-not [WeChatScreen]::HasDetail($frame)) {Stop-LinkCheck '独立窗口当前画面为空，已跳过本轮。'}
            Get-LinkHeader $request.link $frame
        }
        $box=if ($request.link) { [WeChatScreen]::Incoming($frame,$scale,246) }
             else { [WeChatScreen]::Incoming($frame,$scale) }
        if ($box.IsEmpty) { return }
        $bytes=$null
        $x=[int]($box.Left/$scale); $y=[int]($box.Top/$scale)
        $w=[int]($box.Width/$scale); $h=[int]($box.Height/$scale)
        # The gray bubble's lower contrast can leave the OCR result empty.
        # Only change the OCR input. The digest always uses the original pixels.
        $text=''
        foreach ($cfg in @(@(3,1,0),@(5,1,0),@(2,1.35,-0.08),@(4,1.7,-0.32),@(1,1,0),@(3,1.25,0))) {
            if ($cfg[0]*$w -gt 4096) {continue}
            $rows=@(Read-Zone $x $y $w $h -Zoom $cfg[0] -Gain $cfg[1] -Bias $cfg[2] -Frame $frame -Snapshot ([ref]$bytes))
            $text=(($rows | ForEach-Object {$_.Text}) -join ' ').Trim()
            if ($text) {break}
        }
        if (-not $text -or -not $bytes) { return }
        [pscustomobject]@{text=$text; key=(Get-ReplyHash $bytes)}
    } finally { $frame.Dispose() }
}

function Assert-Incoming {
    $last=Get-Incoming
    if (-not $last -or $last.key -cne $request.incomingKey) {
        throw '最新收到的消息已变化，未自动回复。请核对会话及草稿。'
    }
    Confirm-Chat $request.target
    Assert-Background
}

function Get-RowPreview($Frame,$Row) {
    $lines=@(Read-Zone 123 ($Row.Y+10) 117 22 -Zoom 3 -Gain 2 -Bias -1 -Frame $Frame)
    if (-not $lines.Count) {
        $lines=@(Read-Zone 123 ($Row.Y+8) 117 22 -Zoom 3 -Gain 1 -Bias 0 -Frame $Frame)
    }
    if ($lines.Count -ne 1) { return '' }
    return ($lines[0].Text -replace '\s','')
}

function Test-Preview([string]$Preview,[string]$Text,[string]$Kind) {
    $part=$Preview -replace '^[\[【]\d+条[\]】]',''
    if ($Kind -eq 'group') {
        if ($part -notmatch '^.+?[:：](.+)$') { return $false }
        $part=$Matches[1]
    }
    $body=$Text -replace '\s',''
    if ($part -ceq $body) { return $true }
    $part=$part -replace '[.…]+$',''
    return ($part.Length -ge 2 -and $body.StartsWith($part,[StringComparison]::Ordinal))
}

function Read-Inbox {
    $items=@()
    $frame=Get-InboxFrame
    try {
        $names=@(Read-RecentNames -Frame $frame)
        if (@($request.watches | Where-Object { $_.titleKey }).Count) {
            $names+=@(Read-RecentNames -Frame $frame -Extra)
        }
        $candidates=@()
        foreach ($watch in $request.watches) {
            $entry=@{id=$watch.id;target=$watch.target;kind=$watch.kind;info='请将目标会话置顶并显示完整名称'}
            $items+=$entry
            $rows=@()
            foreach ($name in $names) {
                if ((Test-WatchName $name.Text $watch) -and
                    -not @($rows | Where-Object {[Math]::Abs($_.Y-$name.Y) -lt 6}).Count) { $rows+=$name }
            }
            if ($rows.Count -gt 1) { $entry.info='同名会话，已跳过'; continue }
            if ($rows.Count -ne 1 -or $rows[0].Y -gt $height-36) { continue }
            $row=$rows[0]
            $preview=Get-RowPreview $frame $row
            if (-not $preview) { $entry.info='未读到消息预览'; continue }
            $entry.seen=Get-ReplyHash ([Text.Encoding]::UTF8.GetBytes($preview))
            $entry.info='等待新消息'
            if (-not $watch.seen -or $watch.seen -ceq $entry.seen -or $watch.cooling) { continue }
            $current=$true
            try { Assert-ReplyTitle $watch.target $watch.kind $frame $watch.titleKey } catch { $current=$false }
            $entry.info='未确认是新收到的消息，已跳过'
            if (-not $current -and -not [WeChatScreen]::Unread($frame,$row.Y,$scale)) { continue }
            $candidates+=[pscustomobject]@{entry=$entry;row=$row;preview=$preview;current=$current;watch=$watch}
        }
    } finally { $frame.Dispose() }
    # One chat at a time. Leave other changed previews unconsumed until the next tick.
    $picked=$false
    foreach ($candidate in ($candidates | Sort-Object current -Descending)) {
        $entry=$candidate.entry
        if ($picked) { $entry.seen=$candidate.watch.seen; continue }
        try {
            $row=$candidate.row
            if (-not $candidate.current) {
                $fresh=Get-InboxFrame
                try {
                    if (-not [WeChatScreen]::Unread($fresh,$row.Y,$scale) -or
                        (Get-RowPreview $fresh $row) -cne $candidate.preview) { continue }
                    $again=@(Read-RecentNames -Frame $fresh | Where-Object {Test-WatchName $_.Text $candidate.watch})
                    if ($candidate.watch.titleKey) {
                        $again+=@(Read-RecentNames -Frame $fresh -Extra | Where-Object {Test-WatchName $_.Text $candidate.watch})
                    }
                    if (-not $again.Count -or @($again | Where-Object {[Math]::Abs($_.Y-$row.Y) -ge 6}).Count) { continue }
                } finally { $fresh.Dispose() }
                Click-Local $row.X $row.Y
                Start-Sleep -Milliseconds 550
            }
            Assert-ReplyTitle $entry.target $entry.kind -Bound $candidate.watch.titleKey
            $last=Get-Incoming
            if (-not $last -or -not (Test-Preview $candidate.preview $last.text $entry.kind)) { continue }
            Assert-ReplyTitle $entry.target $entry.kind -Bound $candidate.watch.titleKey
            $entry.incomingKey=$last.key
            $entry.incoming=$true
            $entry.text=$last.text
            $entry.info='已核对新收到的文字'
            $picked=$true
        } catch { $entry.info='会话或消息未能核对，未回复' }
    }
    Assert-Background
    return @{items=$items}
}
