# No real Weixin process or windows. Extract just the probe branch, substituting
# a process list and replacing script exits with function returns.
$ErrorActionPreference='Stop'
$source=Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wechat_vision.ps1')
$start=$source.IndexOf('    if ($request.mode -eq ''probe'') {')
$end=$source.IndexOf('    $windows = @($processes',$start)
if ($start -lt 0 -or $end -le $start) { throw 'missing passive probe' }
$body=$source.Substring($start,$end-$start)
if ($body -match 'Get-Process|WeChatScreen|Read-Zone|Window|Start-Process') {throw 'active probe'}
$check=[scriptblock]::Create($body.Replace('exit ','return '))
$request=@{mode='probe'}
$processes=@()
if ((& $check)[-1] -ne 2) { throw 'offline' }
$processes=@([pscustomobject]@{MainWindowHandle=0})
if ((& $check)[-1] -ne 0) { throw 'running without window' }
$processes+=@([pscustomobject]@{MainWindowHandle=1})
if ((& $check)[-1] -ne 0) { throw 'multiple processes' }
. ([scriptblock]::Create($source.Substring(0,$source.IndexOf('$sendAttempted ='))))
$fixture=[Windows.Forms.Form]::new()
$fixture.ShowInTaskbar=$false
$fixture.StartPosition=[Windows.Forms.FormStartPosition]::Manual
$fixture.Location=[Drawing.Point]::new(-18000,-18000)
$fixture.Size=[Drawing.Size]::new(900,680)
try {
    $hwnd=$fixture.Handle
    $before=[WeChatScreen]::GetForegroundWindow()
    if ([WeChatScreen]::IsWindowVisible($hwnd)) { throw 'expected hidden' }
    if ([WeChatScreen]::BindPassive($hwnd,0)) { throw 'wrong process' }
    $bound=[WeChatScreen]::BindPassive($hwnd,$PID)
    if ($bound -ne ($before -ne [IntPtr]::Zero)) { throw 'active desktop check' }
    $r=[WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::FrameRect($hwnd,[ref]$r)) {throw 'hidden frame'}
    if ([WeChatScreen]::IsWindowVisible($hwnd)) {throw 'hidden window was shown'}
    if ([WeChatScreen]::GetForegroundWindow() -ne $before) { throw 'foreground changed during test' }
    if ($bound -or $before -eq [IntPtr]::Zero) {
        $frame=[Drawing.Bitmap]::new(900,680)
        $paint=[Drawing.Graphics]::FromImage($frame)
        try {
            [WeChatScreen]::CaptureFlags=2
            $dc=$paint.GetHdc()
            try {
                if (-not [WeChatScreen]::PrintWindow($hwnd,$dc,2)) {throw 'PrintWindow failed'}
            } finally {$paint.ReleaseHdc($dc)}
            if ([WeChatScreen]::IsWindowVisible($hwnd)) { throw 'PrintWindow exposed window' }
            if ([WeChatScreen]::GetForegroundWindow() -ne $before) { throw 'PrintWindow changed focus' }
            'PASS PrintWindow dummy without restoring or changing focus'
        } finally {$paint.Dispose(); $frame.Dispose()}
    }
    if ($bound) {
        if ([WeChatScreen]::MinimizeForTest($hwnd,$PID)) {throw 'hidden window should not be minimized'}
        $null=[WeChatScreen]::ShowWindowAsync($hwnd,8)
        [Windows.Forms.Application]::DoEvents()
        if (-not [WeChatScreen]::IsWindowVisible($hwnd)) {throw 'expected visible dummy'}
        if (-not [WeChatScreen]::BindPassive($hwnd,$PID)) {throw 'visible bind'}
        if ([WeChatScreen]::MinimizeForTest($hwnd,0)) {throw 'invalid owner'}
        $fixture.Enabled=$false
        if ([WeChatScreen]::MinimizeForTest($hwnd,$PID)) {throw 'disabled window'}
        $fixture.Enabled=$true
        if (-not [WeChatScreen]::MinimizeForTest($hwnd,$PID)) { throw 'expected requested minimize' }
        [Windows.Forms.Application]::DoEvents()
        if ([WeChatScreen]::Background($hwnd,$PID)) {throw 'state change not detected'}
        if (-not [WeChatScreen]::IsIconic($hwnd)) {throw 'expected iconic'}
        if (-not [WeChatScreen]::BindPassive($hwnd,$PID)) {throw 'minimized bind'}
        if ([WeChatScreen]::MinimizeForTest($hwnd,$PID)) {throw 'repeat minimize'}
        if (-not [WeChatScreen]::FrameRect($hwnd,[ref]$r) -or $r.Right-$r.Left -lt 680) {throw 'minimized size'}
        if (-not [WeChatScreen]::IsIconic($hwnd)) {throw 'restored minimized window'}
        if ([WeChatScreen]::GetForegroundWindow() -ne $before) {throw 'minimize focus'}
        'PASS dummy minimized frame, no activation or restore, visibility transition refused'
    }
    'PASS passive probe, owner check, hidden frame, no window shown'
} finally { $fixture.Dispose() }
