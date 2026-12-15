# Test category and name recognition without operating Weixin.
$ErrorActionPreference = 'Stop'
$source = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot 'wechat_vision.ps1')
$begin = $source.IndexOf('function Find-SearchResult')
$end = $source.IndexOf('function Test-SearchEmpty')
. ([scriptblock]::Create($source.Substring($begin, $end - $begin)))
$height = 820
function Read-Zone($X, $Y, $Width, $Height, [switch]$OnScreen, $Zoom=2, $Gain, $Bias) {
    if ($X -eq 80 -or $X -eq 83) {
        [pscustomobject]@{Text=$label; X=94; Y=89}
        if ($X -eq 80) { [pscustomobject]@{Text='聊天记录'; X=94; Y=220} }
    } elseif ($X -eq 87 -and $Zoom -eq $neededZoom) {
        [pscustomobject]@{Text=$corrected; X=94; Y=89}
    } elseif ($X -eq 132 -or ($X -eq 127 -and $confirmedName)) {
        [pscustomobject]@{Text=$targetName; X=138; Y=137}
        if ($X -eq 132 -and $duplicate) { [pscustomobject]@{Text=$targetName; X=138; Y=190} }
    }
}
$confirmedName = $true
$duplicate = $false
$targetName = '模拟昵称'
$label = '联累人'
$corrected = '联系人'
$neededZoom = 5
if (@(Find-SearchResult $targetName).Count -ne 1) { throw 'contact' }
if (@(Find-SearchResult $targetName -GroupOnly).Count) { throw 'not a group' }
if (@(Find-SearchResult '模拟').Count) { throw 'partial' }
$label = '最常便用'
$corrected = '最常使用'
$neededZoom = 3
if (@(Find-SearchResult $targetName).Count -ne 1) { throw 'frequent' }
$confirmedName = $false
if (@(Find-SearchResult $targetName).Count) { throw 'unconfirmed' }
$confirmedName = $true
$duplicate = $true
$blocked = $false
try { Find-SearchResult $targetName } catch { $blocked = $_.Exception.Message.Contains('同名') }
if (-not $blocked) { throw 'ambiguous' }
$duplicate = $false
$label = '聊天记录'
if (@(Find-SearchResult $targetName).Count) { throw 'history' }
$label = '功能'
$targetName = '文件传输助手'
if (@(Find-SearchResult $targetName).Count -ne 1) { throw 'feature' }
$label = '联系人'
if (@(Find-SearchResult $targetName).Count) { throw 'fake feature' }
'PASS contacts, frequent, feature, ambiguity, history, exact match, group restriction'
