# Immediate, interactive sends only. The caller loads wechat_link.ps1 first.
# Never restore the main window, even if it provides no automation tree.
function Test-InstantName([string]$Name,[string]$Query) {
    return ($Name.Length -le 120 -and $Name -notmatch '…|\.\.\.|[\x00-\x1f]' -and
        ($Name.Equals($Query) -or (-not $request.exactOnly -and $Query.Length -ge 2 -and $Name.Contains($Query))))
}

function Find-InstantChat($OwnerIds,[IntPtr]$Main,[string]$Query) {
    foreach ($ownerId in $OwnerIds) {
        foreach ($h in [WeChatScreen]::ProcessWindows($ownerId,$false)) {
            if ($h -eq $Main -or -not (Test-SingleClass $h)) {continue}
            $label=[ChatBinding]::CleanName([ChatBinding]::Title($h))
            if (-not $label -or $label -cin @('微信','Weixin','WeChat')) {continue}
            $group=$label -match '\s*[(（]\s*\d+\s*[)）]$'
            $name=if ($group) { $label.Substring(0,$label.Length-$Matches[0].Length) } else { $label }
            if (Test-InstantName $name $Query) {
                [pscustomobject]@{handle=$h;owner=$ownerId;name=$name;group=$group;label=$label}
            }
        }
    }
}

function New-InstantPreview($Route,$Name,$Proof,$Kind='friend',$Png='') {
    Assert-Background
    if ($request.mode -eq 'check') {
        if ($Route -eq 'recent') {return "在托盘的最近会话中找到「$Name」。未切换会话，确认发送后再核对输入框。"}
        if ($Route -eq 'current') {return "已核对隐藏主窗口中的「$Name」和发送控件。"}
        return "已核对独立聊天「$Name」，主窗口保持隐藏。"
    }
    $ref=@{route=$Route;target=$Name;proof=$Proof;kind=$Kind;visible=$visible;
        hwnd=$handle.ToInt64();pid=[int]$ownerId}
    if ($legacyMode -and $Route -ne 'picture') {$ref.legacy=$true}
    if ($visible -and $Route -in @('current','recent')) {
        if (-not [WeChatScreen]::IsIconic($handle)) {throw $changed}
        $ref.minimized=$true
    }
    $result=@{instant=$ref;target=$Name;controls=$true}
    if ($Png) { $result.png=$Png }
    $result | ConvertTo-Json -Depth 4 -Compress
}

function Invoke-InstantPicture($Single) {
    # This branch can only operate on a separate, named chat, never the main
    # window. Reuse the existing independent title, draft and button guards.
    $instantPicture=$true
    $ocr=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $ocr -or $width -lt 480 -or $height -lt 540) {
        throw '独立聊天控件不可用。请确认窗口至少为 480 × 540，且 Windows 已安装文字识别语言。'
    }
    $link=@{hwnd=$handle.ToInt64();process=$ownerId;target=$Single.name;kind='friend'}
    if ($confirmed) {
        $link.kind=$confirmed.kind
        $link.proof=$confirmed.proof
        if ($confirmed.route -ne 'picture' -or -not $link.target.Equals($query) -or
            ($Single.group -and $link.kind -ne 'group')) { throw $changed }
        Assert-LinkReady $link
        $request | Add-Member -NotePropertyName link -NotePropertyValue $link
        Invoke-Background
        return
    }
    if ($Single.group) { $link.kind='group' }
    Assert-LinkIdentity $link
    foreach ($flags in @(0,2)) {
        $frame=$null
        try {
            [WeChatScreen]::CaptureFlags=$flags
            try { $frame=Get-PageFrame } catch {continue}
            if (-not [WeChatScreen]::HasDetail($frame)) {continue}
            $null=Get-LinkButton $frame
            try { $view=Get-LinkHeader $link $frame -Preview }
            catch {
                if ($Single.group) {throw}
                # Some group windows include the member count only in the header.
                $link.kind='group'
                $view=Get-LinkHeader $link $frame -Preview
            }
            Assert-LinkIdentity $link
            New-InstantPreview 'picture' $view.target $view.proof $link.kind $view.png
            return
        } finally {if ($frame) {$frame.Dispose()}}
    }
    # No usable frame in either capture mode. Only the discovery phase may
    # still examine the same full name in the hidden main window.
    if ($main -ne [IntPtr]::Zero -and -not $confirmed) {
        $request | Add-Member -NotePropertyName exactOnly -NotePropertyValue $true -Force
        Invoke-InstantCandidate $null $Single.name
        return
    }
    throw '独立聊天没有提供可读取的控件或画面，未发送。请确认独立窗口仍在运行。'
}

# Native IAccessible can expose children that UIA omits. This function only
# discovers and reads. It cannot select a chat, change a draft or click Send.
function Find-LegacyChat($OwnerIds,[IntPtr]$Only,[bool]$Independent,[string]$Query) {
    if (-not ('LegacyChat' -as [type])) {
        Add-Type -ReferencedAssemblies Accessibility,System.Windows.Forms -Path (Join-Path $PSScriptRoot 'LegacyChat.cs')
    }
    $tested=0; $nodes=0; $titles=0; $editors=0; $buttons=0; $sessions=0; $complete=0
    $rawLabels=0; $rawText=0; $rawButtons=0; $rawLists=0; $unknownRoles=0
    $result=$null; $chats=0
    foreach ($id in $OwnerIds) {
        $candidates=if ($Only -ne [IntPtr]::Zero) { $Only } else { [WeChatScreen]::ProcessWindows($id,$false) }
        foreach ($h in $candidates) {
            if (-not $Independent -and [WeChatScreen]::IsWindowVisible($h) -and
                ($h -ne $main -or -not $minimizedMain -or -not [WeChatScreen]::IsIconic($h))) { continue }
            if ($Only -eq [IntPtr]::Zero -and [ChatBinding]::Class($h) -cnotmatch '^(?:Qt[0-9A-Za-z_]*QWindowIcon|mmui::MainWindow)$') {continue}
            $tested++
            $reader=$null
            $ready=$false
            try {
                $reader=[LegacyChat]::new($h,$id,$Independent,([WeChatScreen]::GetDpiForWindow($h)/96.0))
                $reader.Read()
                $ready=$true
            } catch { if (-not $reader) {continue} }
            $nodes+=$reader.Nodes
            $rawLabels+=$reader.LabelRoles
            $rawText+=$reader.TextRoles
            $rawButtons+=$reader.ButtonRoles
            $rawLists+=$reader.ListRoles
            $unknownRoles+=$reader.UnknownRoles
            $titles+=$reader.Titles
            $editors+=$reader.Editors
            $buttons+=$reader.Buttons
            $sessions+=$reader.Sessions
            if (-not $reader.Complete) {continue}
            $complete++
            if ($ready) {$chats++}
            $found=$ready -and (Test-InstantName $reader.Name $Query)
            $matchesInList=$reader.FindSession($Query,[bool]$request.exactOnly)
            if (-not $found -and -not $matchesInList) {continue}
            if ($result -or $matchesInList -gt 1 -or ($matchesInList -and $found -and
                -not $reader.Name.Equals($reader.SessionName))) {throw $ambiguous}
            if (-not $ready -and $reader.Editors -gt 0) {
                throw "微信主窗口保持隐藏。当前聊天有 $($reader.Titles) 个标题、$($reader.Editors) 个输入框、$($reader.Buttons) 个发送按钮，无法安全切换会话。"
            }
            if (-not $found -and -not $reader.CanSelectSession()) {
                throw '微信主窗口保持隐藏。找到了最近会话，但微信没有提供可在后台选中它的控件。'
            }
            $result=@{handle=$h;owner=$id;reader=$reader;readable=$ready;count=$matchesInList}
        }
    }
    if ($result) {return $result}
    if ($confirmed) {throw $changed}
    if ($Independent) {return}
    if (-not $tested) {throw '微信主窗口保持隐藏。没有找到可供辅助接口读取的隐藏聊天窗口。'}
    # No names or message data in this breakdown. A raw text box could be
    # Search, and labels and buttons can be unrelated to chat.
    $detail="已检查 $tested 个窗口、$nodes 个子对象。标签 $rawLabels 个、文本框 $rawText 个、按钮 $rawButtons 个、列表 $rawLists 个。"
    if ($unknownRoles) { $detail+="无法识别类型 $unknownRoles 个。" }
    $matched="识别到聊天标题 $titles 个、输入框 $editors 个、发送按钮 $buttons 个、最近会话 $sessions 条。"
    if ($complete -lt $tested) {
        $reason="有 $($tested-$complete) 个隐藏窗口未读完整，无法确认目标聊天是否可用。下方仅统计已读取的部分。"
    } elseif ($chats -or $sessions) {
        $reason="可读取 $chats 个当前聊天和 $sessions 条最近会话，其中没有匹配项。请核对备注、昵称或群名。"
    } elseif (-not ($rawLabels -or $rawText -or $rawButtons -or $rawLists -or $unknownRoles)) {
        $reason='只读到了窗口结构，没读到聊天控件。当前无法在托盘中查找或发送，修改收件人也无效。'
    } elseif (-not $rawText -and -not $unknownRoles) {
        $reason='能读到部分界面，但找不到文本框，无法在托盘中输入消息。此时改昵称或正文无效。'
    } elseif ($editors -eq 0) {
        $reason='无法识别可写入消息的聊天输入框。搜索框、只读框和无法核对用途的控件都不能用于发送。'
    } elseif ($titles -eq 0 -or $buttons -eq 0) {
        $reason='读到了输入框，但缺少可核对的聊天标题或发送按钮，已停止操作。'
    } else {
        $reason='未能在同一个聊天窗口内核对唯一的标题、输入框和发送按钮，已停止操作。'
    }
    $state=if ($minimizedMain) {'微信保持最小化。'} else {'微信主窗口保持隐藏。'}
    throw ($state+$reason+[Environment]::NewLine+$detail+[Environment]::NewLine+$matched)
}

function Invoke-Instant {
    $confirmed=$request.instantWindow
    $changed='会话、窗口或可用控件已变化，未继续操作。请重新点击「立即发送」核对。'
    $ambiguous='匹配到多个会话，未发送。请填写完整名称，若有重名请先设置唯一备注。'
    if (-not (Test-ControlRoute $request) -or $request.link -or
        ($confirmed -and ($request.mode -ne 'send' -or -not $request.immediate -or
          $request.target -cne $confirmed.target -or $request.instantProbe)) -or
        (-not $confirmed -and $request.mode -ne 'check' -and ($request.mode -ne 'lookup' -or -not $request.instantProbe))) {
        throw '托盘直发仅用于确认后的普通文字消息。'
    }
    $main=[IntPtr]::Zero
    $query=[string]$request.target
    $ownerIds=@($processes | ForEach-Object {$_.Id})
    if ($windows.Count -eq 1) {
        $main=[IntPtr]$windows[0].MainWindowHandle
        if ($windows[0].Id -notin $ownerIds -or ([WeChatScreen]::IsWindowVisible($main) -and
            (-not $minimizedMain -or -not [WeChatScreen]::IsIconic($main)))) {throw $changed}
        $ownerIds=@($windows[0].Id)
    }
    $single=$null
    if (-not $confirmed -or $confirmed.route -in @('picture','independent')) {
        $matchesFound=@(Find-InstantChat $ownerIds $main $query)
        if ($matchesFound.Count -gt 1) {throw $ambiguous}
        if ($matchesFound.Count) { $single=$matchesFound[0] }
        elseif ($confirmed) {throw $changed}
    }
    Invoke-InstantCandidate $single $query
}

function Invoke-InstantCandidate($Single,[string]$Query,$LegacyMain=$null) {
    $legacyMode=$false
    $legacy=$null
    if ($single) {
        $handle=$single.handle
        $ownerId=$single.owner
    } elseif ($LegacyMain -or $main -eq [IntPtr]::Zero -or $confirmed.legacy) {
        if ($confirmed -and -not $confirmed.legacy) {throw $changed}
        # Some hidden Qt main windows have neither a native title nor normal
        # bounds. Only a unique semantic match can qualify one of them.
        $legacy=$LegacyMain
        if (-not $legacy) { $legacy=Find-LegacyChat $ownerIds ([IntPtr]::Zero) $false $Query }
        $handle=$legacy.handle
        $ownerId=$legacy.owner
    } else {
        $handle=$main
        $ownerId=$ownerIds[0]
    }
    $windows=@(@{Id=$ownerId;MainWindowHandle=$handle})
    $rect=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::FrameRect($handle,[ref]$rect) -or
        -not [WeChatScreen]::BindPassive($handle,$ownerId)) {
        throw '微信正在使用或窗口状态已变化，未发送。请切回助手再试。'
    }
    $visible=[WeChatScreen]::IsWindowVisible($handle)
    if (-not $single -and $visible -and ($handle -ne $main -or -not $minimizedMain -or
        -not [WeChatScreen]::IsIconic($handle) -or ($confirmed -and $confirmed.minimized -ne $true))) {throw $changed}
    if ($confirmed -and ($confirmed.hwnd -ne $handle.ToInt64() -or
        $confirmed.pid -ne $ownerId -or $confirmed.visible -ne $visible)) {throw $changed}
    Assert-Background
    $scale=[WeChatScreen]::GetDpiForWindow($handle)/96.0
    if ($scale -le 0) {throw $changed}
    $width=[int](($rect.Right-$rect.Left)/$scale)
    $height=[int](($rect.Bottom-$rect.Top)/$scale)
    if ($single -and $confirmed.route -eq 'picture') {Invoke-InstantPicture $single; return}

    $script:quiet=$null
    $readable=$false
    $count=0
    if (-not $legacy -and -not $confirmed.legacy) {
        try {
            if (-not ('QuietControls' -as [type])) {Add-Type -Path (Join-Path $PSScriptRoot 'QuietControls.cs')}
            $script:quiet=[QuietControls]::new($handle,$ownerId,[bool]$single)
            $script:quiet.Read()
            $readable=$true
        } catch { $readable=$false }
        if ($script:quiet -and -not $single) {
            try { $count=$script:quiet.FindSession($query,[bool]$request.exactOnly) }
            catch {
                if ($readable -or $confirmed) {throw '无法完整核对最近会话列表，本次已停止。'}
                $count=0
            }
        }
    }
    if (-not $legacy -and -not $readable -and $count -eq 0) {
        if ($confirmed -and -not $confirmed.legacy) {throw $changed}
        if (-not $single) {
            # The window with the WeChat caption can be an empty host.
            # Bind and verify the actual matched HWND, never the empty host.
            $candidate=Find-LegacyChat $ownerIds ([IntPtr]::Zero) $false $Query
            Invoke-InstantCandidate $null $Query $candidate
            return
        }
        $legacy=Find-LegacyChat @($ownerId) $handle $true $Query
        if (-not $legacy -and $single -and -not $confirmed) {Invoke-InstantPicture $single; return}
    }
    if ($legacy) {
        $legacyMode=$true
        $script:quiet=$legacy.reader
        $readable=$legacy.readable
        $count=$legacy.count
    }
    Assert-Background
    $current=$readable -and (Test-InstantName $script:quiet.Name $query)
    $route='current'
    if ($single) {
        if (-not $current -or -not $single.name.Equals($script:quiet.Name) -or
            -not $single.label.Equals([ChatBinding]::CleanName([ChatBinding]::Title($handle)))) {throw $changed}
        $route='independent'
    } else {
        if ($count -gt 1 -or ($count -eq 1 -and $current -and
                -not $script:quiet.Name.Equals($script:quiet.SessionName))) {throw $ambiguous}
        if (-not $current) {
            if ($count -ne 1) {
                if ($readable) {throw '当前会话和可读取的最近会话中没有匹配项。请核对完整备注或昵称，也可以使用独立聊天。'}
                throw $changed
            }
            if ($readable -and ($script:quiet.Draft -or $script:quiet.Enabled)) {
                throw '当前会话已有草稿，已保留原内容，未切换会话。'
            }
            $route='recent'
        }
    }
    if ($route -eq 'recent') {
        $name=$script:quiet.SessionName
        $identity=$script:quiet.SessionIdentity
    } else {
        $name=$script:quiet.Name
        $identity=$script:quiet.Identity
    }
    $proof=Get-ReplyHash ([Text.Encoding]::UTF8.GetBytes("$route|$ownerId|$handle|$name|$identity"))
    if (-not $confirmed) {
        $kind=if ($single -and $single.group) {'group'} else {'friend'}
        New-InstantPreview $route $name $proof $kind
        return
    }
    if ($confirmed.route -cne $route -or $confirmed.proof -cne $proof -or -not $name.Equals($query)) {throw $changed}
    Assert-Background
    if ($route -eq 'recent') {
        try { $script:quiet.SelectSession() } catch { throw '微信没有接受后台会话选择，未写入消息。' }
        $initial=$null
        for ($i=0;$i -lt 8;$i++) {
            Start-Sleep -Milliseconds 180
            Assert-Background
            try { $initial=Get-QuietChat $name; break } catch {continue}
        }
        if (-not $initial) { throw '选择后无法按完整名称核对聊天和输入框，未写入消息。' }
    } else {
        $initial=Get-QuietChat $name
        if ($initial.identity -cne $identity) {throw $changed}
    }
    Invoke-ControlRoute $initial
}
