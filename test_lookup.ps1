# Synthetic results only. Never load any real chat.
. (Join-Path $PSScriptRoot 'test_title.ps1')
$script:selected=''
function Read-Zone($X,$Y,$Width,$Height,$Zoom,$Gain,$Bias,[ref]$Snapshot,$Frame) {
    if ($X -eq 123) {
        if ($onlyLowContrast -and $Gain -gt 1.25) {return}
        [pscustomobject]@{Text='示例备注🍼';X=128;Y=103}
        if ($two) { [pscustomobject]@{Text='示例备注二';X=128;Y=165} }
        return
    }
    $Snapshot.Value=[Text.Encoding]::UTF8.GetBytes($script:selected)
    [pscustomobject]@{Text=$script:selected;X=282;Right=425;Y=55}
}
function Click-Local($X,$Y) {
    if ($Y -ne 103) { throw 'wrong row' }
    $script:selected='示例备注🍼'
}
$request=@{mode='lookup';background=$true}
$two=$true
Test-Rejected { Resolve-PartialChat '示例' }
if ($script:selected) { throw 'ambiguous click' }
$two=$false
$onlyLowContrast=$true
Test-Rejected { Resolve-PartialChat '示' }
Test-Rejected { Resolve-PartialChat '其他' }
$result=Resolve-PartialChat '例备'
if ($result.target -cne '示例备注🍼') { throw 'wrong candidate' }
$request.titleKey=$result.titleKey
Confirm-Chat $result.target
$script:selected='示例备注二'
Test-Rejected { Confirm-Chat $result.target }
$request.Remove('titleKey')
$script:selected='Team-A 项目群 (12)'
$group=Resolve-PartialChat 'teama'
if ($group.target -cne 'Team-A 项目群' -or -not $group.titleKey.StartsWith('g:')) { throw 'group' }
$request.titleKey=$group.titleKey
Confirm-Chat $group.target
'PASS partial, ambiguous, mismatch, one character, punctuation, mixed case, groups, title binding'
