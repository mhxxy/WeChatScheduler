# Exercise only the background dispatch block. All window and control access
# below is simulated. No processes, desktop handles or task database are used.
$ErrorActionPreference='Stop'
Add-Type 'public static class WeChatScreen {
    public static bool IsWindowVisible(System.IntPtr h) { return false; }
    public static bool IsIconic(System.IntPtr h) { return false; }
}'
$vision=Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wechat_vision.ps1')
$include=$vision.IndexOf('. (Join-Path $PSScriptRoot ''wechat_background.ps1'')')
if ($include -lt 0) { throw 'missing background include' }
$start=$vision.IndexOf('$readable=Test-BackgroundPage',$include)
$end=$vision.IndexOf('} elseif (@(Read-Zone 67',$include)
if ($start -lt 0 -or $end -le $start) { throw 'missing background dispatch' }
$body=$vision.Substring($start,$end-$start)
if ($body -match 'ShowWindow|SetWindowPos|SetForegroundWindow|Get-Process|Start-Process|::FromHandle') {
    throw 'unexpected desktop access in background dispatch'
}
$dispatch=[scriptblock]::Create(($body -replace '\bexit\s+(\d+)\b','return $1'))

# Use the production eligibility check so a bound title, @ or inbox request
# cannot silently downgrade to an unbound text-only control submission.
$backend=Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wechat_background.ps1')
$start=$backend.IndexOf('function Test-ControlRoute(')
$end=$backend.IndexOf('function Find-ChatControls(')
if ($start -lt 0 -or $end -le $start) { throw 'missing control eligibility check' }
. ([scriptblock]::Create($backend.Substring($start,$end-$start)))

$handle=[IntPtr]42
$windows=@(@{Id=123;MainWindowHandle=$handle})
$hidden=$windows
function Assert-Background {}
function Test-BackgroundPage {
    $calls.frames++
    $script:pageStats=@{frames=2;detail=0;errors=0}
    return $false
}
function Get-PageFailure { 'mock blank frame' }
function Get-PageHelp { 'mock page help' }
function Test-MinimizedPage([bool]$Readable) {
    if ($Readable -or -not $request.minimize -or $request.mode -ne 'inspect') {
        throw 'unexpected minimize request'
    }
    $calls.minimized++
    'mock minimize'
}
function Get-PassiveReport([bool]$Readable) {
    if ($Readable) { throw 'unexpected readable frame' }
    $calls.reports++
    'mock report'
}
function Get-ChatControls($Target,[switch]$Preview) {
    $calls.matches++
    if ($Target -cne $request.target -or $Preview.IsPresent -ne ($request.mode -eq 'lookup')) {
        throw 'incorrect control lookup'
    }
    if ($Missing) { throw 'mock missing controls' }
    return @{name='mock friend';identity='mock controls'}
}
function Invoke-ControlRoute($Initial) {
    if ($Initial.identity -cne 'mock controls') { throw 'unverified control route' }
    $calls.routes++
    "mock $($request.mode)"
}
function Test-HiddenBranch([string]$Mode,[hashtable]$Options=@{},[switch]$Missing,[switch]$Blocked) {
    # Simulate a previous installation that opted into the R5 wake path.
    $request=@{background=$true;allowTray=$true;mode=$Mode;target='mock friend';message='fixture'}
    foreach ($key in $Options.Keys) { $request[$key]=$Options[$key] }
    $calls=@{frames=0;reports=0;matches=0;routes=0;minimized=0}
    $output=@(& $dispatch)
    $expectedCode=if ($Missing -or $Blocked) { 2 } else { 0 }
    if (-not $calls.frames -or $output.Count -ne 2 -or $output[-1] -ne $expectedCode) {
        throw "unexpected hidden $Mode response ($output)"
    }
    $inspect=$Mode -eq 'inspect'
    $minimize=$inspect -and $request.minimize
    $eligible=-not ($inspect -or $Blocked)
    if ($calls.reports -ne [int]($inspect -and -not $minimize) -or
        $calls.minimized -ne [int]$minimize -or $calls.matches -ne [int]$eligible -or
        $calls.routes -ne [int]($eligible -and -not $Missing)) {
        throw "bad $Mode dispatch counts ($($calls | ConvertTo-Json -Compress))"
    }
    if ($Missing -and $output[0] -notlike '*mock missing controls*') { throw 'missing control error lost' }
    if ($calls.reports -and $output[0] -cne 'mock report') { throw 'missing passive report' }
    if ($calls.minimized -and $output[0] -cne 'mock minimize') { throw 'missing minimize report' }
    if ($calls.routes -and $output[0] -cne "mock $Mode") { throw 'missing control result' }
}

Test-HiddenBranch inspect
Test-HiddenBranch inspect @{minimize=$true}
Test-HiddenBranch check
Test-HiddenBranch send
Test-HiddenBranch lookup @{allowControls=$true;target='mock'}
Test-HiddenBranch send -Missing
Test-HiddenBranch lookup @{allowControls=$true} -Missing
Test-HiddenBranch lookup -Blocked
Test-HiddenBranch send @{titleKey=('a'*64)} -Blocked
Test-HiddenBranch send @{mention='mock member'} -Blocked
Test-HiddenBranch send @{autoKind='direct'} -Blocked
Test-HiddenBranch inbox -Blocked
'PASS hidden window, legacy tray flag, passive report, control dispatch, missing controls and protected routes'
