# Only synthetic pixels. The frame is passed explicitly and PrintWindow is
# unreachable. Test both states without activating, finding or sending to a chat.
$ErrorActionPreference='Stop'
$source=Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wechat_vision.ps1')
$source=$source.Substring(0,$source.IndexOf('$sendAttempted ='))
$start=$source.IndexOf('        $captured = $false')
$end=$source.IndexOf('        $resize.InterpolationMode',$start)
if ($start -lt 0 -or $end -le $start) {throw 'missing capture stub'}
$source=$source.Substring(0,$start)+'        $capture.DrawImageUnscaled($Frame,0,0)'+[Environment]::NewLine+$source.Substring($end)
. ([scriptblock]::Create($source))
. (Join-Path $PSScriptRoot 'wechat_link.ps1')
$request=@{background=$true}
$ocr=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$width=520; $height=560
function Test-Toolbar([double]$scale,[bool]$active,[string]$label,[int]$inset=20,[int]$bottom=19) {
    $rect=[WeChatScreen+RECT]::new()
    $rect.Right=[int]($width*$scale)
    $rect.Bottom=[int]($height*$scale)
    $frame=[Drawing.Bitmap]::new($rect.Right,$rect.Bottom)
    $g=[Drawing.Graphics]::FromImage($frame)
    $font=[Drawing.Font]::new('Microsoft YaHei UI',[single](12*$scale),[Drawing.FontStyle]::Regular,[Drawing.GraphicsUnit]::Pixel)
    $fill=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(237,237,237))
    $ink=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(158,158,158))
    try {
        if ($active) {
            $fill.Color=[Drawing.Color]::FromArgb(7,193,96)
            $ink.Color=[Drawing.Color]::White
        }
        $x=$width-$inset-56; $y=$height-$bottom-24
        $g.Clear([Drawing.Color]::FromArgb(250,250,250))
        $g.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
        $g.FillRectangle($fill,[int]($x*$scale),[int]($y*$scale),[int](56*$scale),[int](24*$scale))
        $g.DrawString($label,$font,$ink,[int](($x+13)*$scale),[int](($y+4)*$scale))
        $g.DrawLine([Drawing.Pens]::LightGray,[int](($x-16)*$scale),[int](($y+4)*$scale),[int](($x-16)*$scale),[int](($y+20)*$scale))
        try { $btn=Get-LinkButton $frame }
        catch {
            if ($label -ceq '发送' -or $_.Exception.Message -notlike '*未能识别*') {throw "scale $scale active $active $($_.Exception.Message)"}
            return
        }
        if ($label -cne '发送') { throw "wrong button $label" }
        if ($btn.enabled -ne $active -or [Math]::Abs($btn.x-$x-28) -gt 1 -or [Math]::Abs($btn.y-$y-12) -gt 1) { throw "bad center or state, scale $scale" }
    } finally { $ink.Dispose();$fill.Dispose();$font.Dispose();$g.Dispose();$frame.Dispose() }
}
foreach($active in @($false,$true)){
    foreach($s in @(1,1.25,1.5,2)) { Test-Toolbar $s $active '发送' }
    Test-Toolbar 1 $active '发送' 28 26
    Test-Toolbar 1 $active '取消'
    Test-Toolbar 1 $active ''
}
'PASS compact, light gray, enabled, wrong label, solid fill, shifted button and 4 DPI settings'
$frame=[Drawing.Bitmap]::new(520,560)
$g=[Drawing.Graphics]::FromImage($frame)
$font=[Drawing.Font]::new('Microsoft YaHei UI',13)
try {
    $g.Clear([Drawing.Color]::FromArgb(250,250,250))
    $g.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $g.DrawString('小林',$font,[Drawing.Brushes]::Black,16,44)
    if (-not [ChatBinding]::ShortHeading($frame,1,32,365,42,'小林') -or
        [ChatBinding]::ShortHeading($frame,1,32,365,42,'小王')) {throw 'short heading'}
    'PASS two-character preview with incorrect name rejected'
}finally{$font.Dispose();$g.Dispose();$frame.Dispose()}
