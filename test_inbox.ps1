# Reuse the isolated OCR fixture with no Windows input or window handles.
. (Join-Path $PSScriptRoot 'test_title.ps1')
. (Join-Path $PSScriptRoot 'wechat_inbox.ps1')
function Get-InboxFrame { return $fixture.Clone() }
function Click-Local { throw 'test must not click' }
$fixture=[Drawing.Bitmap]::new($width,$height)
$draw=[Drawing.Graphics]::FromImage($fixture)
$draw.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$font=[Drawing.Font]::new('Microsoft YaHei UI',13)
$gray=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(245,245,245))
$out=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(140,230,120))
try {
    $draw.Clear($gray.Color)
    $draw.DrawString('模拟好友',$font,[Drawing.Brushes]::Black,264,40)
    $draw.DrawString('模拟好友',$font,[Drawing.Brushes]::Black,124,91)
    $draw.DrawString('HELLO',$font,[Drawing.Brushes]::DimGray,124,112)
    $draw.FillRectangle([Drawing.Brushes]::White,319,590,99,38)
    $draw.DrawString('HELLO',$font,[Drawing.Brushes]::Black,330,596)
    $watch=@{id=1;target='模拟好友';kind='friend';seen='';cooling=$false}
    $request=@{background=$true;mode='inbox';watches=@($watch)}
    $last=Get-Incoming
    if (($last.text -replace '\s','') -cne 'HELLO') { throw "unexpected incoming '$($last.text)'" }
    Assert-ReplyTitle '模拟好友' 'friend'
    Test-Rejected { Assert-ReplyTitle '模拟好友' 'group' }
    $baseline=(Read-Inbox).items[0]
    if (-not $baseline.seen -or $baseline.incoming) { throw "baseline $($baseline.info)" }
    $watch.seen='b'*64
    $event=(Read-Inbox).items[0]
    if (-not $event.incoming -or ($event.text -replace '\s','') -cne 'HELLO') { throw "not received $($event.info)" }
    $watch.seen=$event.seen
    if ((Read-Inbox).items[0].incoming) { throw 'replayed' }
    $request=@{background=$true;mode='send';autoKind='friend';target='模拟好友';incomingKey=$event.incomingKey}
    Assert-Incoming
    $draw.FillRectangle($out,900,632,114,16)
    Test-Rejected { Assert-Incoming }
    if (Get-Incoming) { throw 'own message' }
    if ([WeChatScreen]::Unread($fixture,103,1)) { throw 'unexpected unread badge' }
    $draw.FillEllipse([Drawing.Brushes]::Red,110,87,14,14)
    if (-not [WeChatScreen]::Unread($fixture,103,1)) { throw 'missed badge' }
    if (-not (Test-Preview '张三：HELLO' 'HELLO' 'group') -or (Test-Preview '小林：其他' 'HELLO' 'group')) {throw 'group preview'}
    $draw.FillRectangle($gray,250,33,340,45)
    $draw.DrawString('模拟好友 (12)',$font,[Drawing.Brushes]::Black,264,40)
    Assert-ReplyTitle '模拟好友' 'group'
    Test-Rejected { Assert-ReplyTitle '模拟好友' 'friend' }
    $request=@{background=$true;mode='inbox';watches=@($watch)}
    $watch.kind='group'
    $watch.seen='b'*64
    $draw.FillRectangle($gray,900,632,114,16)
    $draw.FillRectangle($gray,123,112,122,28)
    $draw.DrawString('林：HELLO',$font,[Drawing.Brushes]::DimGray,124,112)
    $draw.FillRectangle($gray,250,33,340,45)
    $script:clickCount=0
    function Click-Local($X,$Y) {
        $script:clickCount++
        $draw.DrawString('模拟好友 (12)',$font,[Drawing.Brushes]::Black,264,40)
    }
    $groupEvent=(Read-Inbox).items[0]
    if ($script:clickCount -ne 1 -or -not $groupEvent.incoming -or $groupEvent.kind -ne 'group') { throw 'unread group' }
    'PASS inbox OCR, baseline, matching, chat types, unread, newer outgoing and duplicate guards'
    $request=@{background=$true;mode='inbox';link=@{kind='friend'}}
    $gray.Color=[Drawing.Color]::FromArgb(237,237,237)
    $draw.Clear([Drawing.Color]::FromArgb(250,250,250))
    $draw.FillRectangle($gray,71,$height-203,178,36)
    $draw.DrawString('模拟新消息',$font,[Drawing.Brushes]::Black,84,$height-196)
    $last=Get-Incoming
    if (-not $last -or -not $last.text) {throw 'missed light gray incoming'}
    $draw.FillRectangle($out,$width-134,$height-190,65,32)
    if (Get-Incoming) {throw 'older gray bubble was not suppressed'}
    $draw.Clear($gray.Color)
    if (Get-Incoming) {throw 'accepted gray page'}
    'PASS gray incoming on light background, later outgoing, solid gray'
} finally { $draw.Dispose(); $font.Dispose(); $fixture.Dispose(); $gray.Dispose(); $out.Dispose() }
